"""Thermostat Sticky blocks both automatic heating setpoint rules."""
import asyncio
import os
import tempfile
import unittest
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import yaml

try:
    from homeassistant import loader
    from homeassistant.bootstrap import async_load_base_functionality
    from homeassistant.config_entries import ConfigEntries
    from homeassistant.core import HomeAssistant
    from homeassistant.setup import async_setup_component
except ImportError:
    if os.environ.get('REQUIRE_HA_RUNTIME') == '1':
        raise
    HA_AVAILABLE = False
else:
    HA_AVAILABLE = True

ROOT = Path(__file__).resolve().parents[1]
CLIMATE = 'climate.thermostat_2'
STICKY = 'input_boolean.thermostat_sticky'
BLOCKING_STATES = ('on', None, 'unknown', 'unavailable')


@unittest.skipUnless(HA_AVAILABLE, 'Home Assistant runtime is not installed')
class ThermostatStickyTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='thermostat-sticky-test-')
        self.hass = HomeAssistant(self.temp.name)
        loader.async_setup(self.hass)
        self.hass.config_entries = ConfigEntries(self.hass, {})
        self.hass.config.skip_pip = True
        self.assertTrue(await async_load_base_functionality(self.hass))
        self.calls = []

        async def command(call):
            self.calls.append((call.domain, call.service, dict(call.data)))

        self.hass.services.async_register('climate', 'set_temperature', command)
        self.hass.services.async_register('script', 'notify', command)
        self.set_climate('heat', 'idle', 18.0)

    async def asyncTearDown(self):
        await self.hass.async_stop(force=True)
        self.temp.cleanup()

    def set_climate(self, state, hvac_action, temperature):
        self.hass.states.async_set(CLIMATE, state, {
            'temperature': temperature,
            'current_temperature': 19.0,
            'hvac_action': hvac_action,
        })

    def set_sticky(self, value):
        if value is None:
            self.hass.states.async_remove(STICKY)
        else:
            self.hass.states.async_set(STICKY, value)

    def rule(self, number):
        path = next((ROOT / 'dependencies/automations/config').glob(f'{number}_*.yaml'))
        config = deepcopy(yaml.safe_load(path.read_text())[0])
        config['triggers'][0]['for'] = {'milliseconds': 30}
        return config

    async def load(self, number):
        self.assertTrue(await async_setup_component(
            self.hass, 'automation', {'automation': [self.rule(number)]}))
        await self.hass.async_start()
        await self.hass.async_block_till_done()

    async def settle(self):
        await asyncio.sleep(.09)
        await self.hass.async_block_till_done()

    async def test_rule_115_blocks_unless_sticky_is_explicitly_off(self):
        await self.load(115)
        for sticky in BLOCKING_STATES:
            with self.subTest(sticky=sticky):
                self.set_sticky(sticky)
                self.set_climate('auto', 'idle', 18.0)
                await self.hass.async_block_till_done()
                self.set_climate('heat', 'idle', 21.0)
                await self.settle()
                self.assertEqual(self.calls, [])
        self.set_sticky('off')
        self.set_climate('auto', 'idle', 18.0)
        await self.hass.async_block_till_done()
        self.set_climate('heat', 'idle', 21.0)
        await self.settle()
        self.assertEqual(len(self.calls), 1)
        domain, service, data = self.calls[0]
        self.assertEqual((domain, service), ('climate', 'set_temperature'))
        self.assertEqual(data['entity_id'], [CLIMATE])
        self.assertEqual(float(data['temperature']), 17.0)

    async def test_rule_116_blocks_unless_sticky_is_explicitly_off(self):
        await self.load(116)
        for step, sticky in enumerate(BLOCKING_STATES, 1):
            with self.subTest(sticky=sticky):
                self.set_sticky(sticky)
                self.set_climate('auto', 'idle', 21.0)
                await self.hass.async_block_till_done()
                future = datetime.now(UTC) + timedelta(seconds=310 * step)
                with patch('homeassistant.util.dt.now', return_value=future):
                    self.set_climate('heat', 'heating', 21.0)
                    await self.settle()
                self.assertEqual(self.calls, [])
        self.set_sticky('off')
        self.set_climate('auto', 'idle', 21.0)
        await self.hass.async_block_till_done()
        future = datetime.now(UTC) + timedelta(seconds=310 * (len(BLOCKING_STATES) + 1))
        with patch('homeassistant.util.dt.now', return_value=future):
            self.set_climate('heat', 'heating', 21.0)
            await self.settle()
        self.assertEqual([(d, s) for d, s, _ in self.calls],
                         [('climate', 'set_temperature'), ('script', 'notify')])
        data = self.calls[0][2]
        self.assertEqual(data['entity_id'], [CLIMATE])
        self.assertEqual(float(data['temperature']), 20.0)


if __name__ == '__main__':
    unittest.main()
