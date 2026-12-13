"""Exercise LG laundry notifications in isolated HA with fake delivery services.

The shipped package, shared notify_optional sequence, HTML5 schema and
notification_service_available Python script run unchanged. No live HA instance,
LG cloud account, appliance or notification provider is used.

Covered behaviour:
  * a known off -> on edge of the washer or dryer completion sensor sends one
    Chrome delivery plus the router's single phone copy, with the right machine
    name in the text,
  * startup with a completed sensor already on, and recovery from unknown or
    unavailable, do not replay an old completion,
  * the household mute blocks both rules and unmuting does not replay,
  * stale false -> true sends one alert with the cloud age, repeated attribute
    updates with stale still true do not send again, and a later false -> true
    edge is a new silence period,
  * startup with stale already true does not replay.
"""
from copy import deepcopy
import os
from pathlib import Path
import shutil
import tempfile
import unittest

try:
    from homeassistant import loader
    from homeassistant.bootstrap import async_load_base_functionality
    from homeassistant.components.html5.services import SERVICE_SEND_MESSAGE_SCHEMA
    from homeassistant.config_entries import ConfigEntries
    from homeassistant.core import HomeAssistant
    from homeassistant.helpers import config_validation as cv
    from homeassistant.helpers.script import Script
    from homeassistant.setup import async_setup_component
    import yaml
except ImportError:
    if os.environ.get('REQUIRE_HA_RUNTIME') == '1':
        raise
    HA_AVAILABLE = False
else:
    HA_AVAILABLE = True

ROOT = Path(os.environ.get('LG_LAUNDRY_NOTIFICATION_ROOT',
                           Path(__file__).resolve().parents[1]))
PACKAGE = ROOT / 'config/packages/lg_laundry_notifications.yaml'
MUTE = 'input_boolean.notifications_off'
VITALY = 'notify.mobile_app_als_iphone_89310'
MARIA = 'notify.mobile_app_marias_iphone'
WASHER_DONE = 'binary_sensor.washer_wash_completed'
DRYER_DONE = 'binary_sensor.dryer_dry_completed'
WASHER_LEFT = 'sensor.washer_minutes_left'
DRYER_LEFT = 'sensor.dryer_minutes_left'
FINISHED_ID = 'ha_homelab_lg_laundry_cycle_finished_notifications'
SILENT_ID = 'ha_homelab_lg_laundry_cloud_silent_notifications'


@unittest.skipUnless(HA_AVAILABLE, 'Home Assistant runtime is not installed')
class LgLaundryNotificationsTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='lg-laundry-notification-test-')
        self.addCleanup(self.temp.cleanup)
        self.hass = HomeAssistant(self.temp.name)
        self.addAsyncCleanup(self.hass.async_stop, force=True)
        loader.async_setup(self.hass)
        self.hass.config_entries = ConfigEntries(self.hass, {})
        self.hass.config.skip_pip = True
        self.assertTrue(await async_load_base_functionality(self.hass))
        scripts = Path(self.temp.name) / 'python_scripts'
        scripts.mkdir()
        shutil.copyfile(ROOT / 'config/python_scripts/notification_service_available.py',
                        scripts / 'notification_service_available.py')
        self.assertTrue(await async_setup_component(self.hass, 'python_script',
                                                    {'python_script': {}}))
        self.deliveries = []
        self.router_calls = []
        self.warnings = []
        self.hass.services.async_register('html5', 'send_message', self.record,
                                          schema=SERVICE_SEND_MESSAGE_SCHEMA)
        for service in (VITALY, MARIA):
            domain, name = service.split('.')
            self.hass.services.async_register(domain, name, self.record)
        self.hass.services.async_register('system_log', 'write', self.record)
        package = yaml.safe_load((ROOT / 'config/packages/runtime_resilience.yaml').read_text())
        router = package['script']['notify_optional']
        self.router = Script(self.hass, cv.SCRIPT_SCHEMA(deepcopy(router['sequence'])),
                             'notify_optional', 'script',
                             script_mode=router.get('mode', 'single'),
                             max_runs=router.get('max', 10))
        # Observe the one caller boundary, then execute the actual shared router.
        self.hass.services.async_register('script', 'notify_optional', self.optional)
        self.hass.states.async_set(MUTE, 'off')

    async def optional(self, call):
        self.router_calls.append(deepcopy(dict(call.data)))
        await self.router.async_run(dict(call.data), context=call.context)

    async def record(self, call):
        service = f'{call.domain}.{call.service}'
        data = deepcopy(dict(call.data))
        if service == 'system_log.write':
            self.warnings.append(data)
            return
        self.deliveries.append((service, data))

    def set_laundry(self, done='off', stale=False, age=0.0, run_state='-'):
        for entity in (WASHER_DONE, DRYER_DONE):
            self.hass.states.async_set(entity, done)
        for entity in (WASHER_LEFT, DRYER_LEFT):
            self.hass.states.async_set(entity, '0', {
                'stale': stale, 'cloud_age_min': age, 'run_state': run_state})

    async def load(self, done='off', stale=False, age=0.0):
        self.set_laundry(done=done, stale=stale, age=age)
        package = yaml.safe_load(PACKAGE.read_text())
        self.assertEqual([rule['id'] for rule in package['automation']],
                         [FINISHED_ID, SILENT_ID])
        self.assertTrue(await async_setup_component(self.hass, 'automation', package))
        await self.hass.async_start()
        await self.hass.async_block_till_done()
        automations = {state.attributes['id']: state.entity_id
                       for state in self.hass.states.async_all('automation')}
        self.assertEqual(set(automations), {FINISHED_ID, SILENT_ID})
        for entity in automations.values():
            self.assertEqual(self.hass.states.get(entity).state, 'on')
        self.automations = automations

    async def state(self, entity, value, attributes=None):
        if value is None:
            self.hass.states.async_remove(entity)
        else:
            self.hass.states.async_set(entity, value, attributes)
        await self.hass.async_block_till_done()

    async def stale(self, entity, value, age):
        await self.state(entity, '0', {'stale': value, 'cloud_age_min': age,
                                       'run_state': 'Washing'})

    def assert_one_delivery_pair(self, title, message):
        self.assertEqual(self.router_calls, [{
            'notify_service': 'html5.send_message', 'notification_category': 'laundry',
            'notify_data': {'entity_id': 'notify.chrome', 'title': title,
                            'message': message, 'data': {'url': '/'}}}])
        self.assertEqual(self.deliveries, [
            ('html5.send_message', {'entity_id': ['notify.chrome'], 'title': title,
                                    'message': message, 'data': {'url': '/'}}),
            (VITALY, {'title': title, 'message': message, 'data': {'url': '/'}}),
        ])
        self.assertFalse(any(service == MARIA for service, _ in self.deliveries))

    async def test_washer_completion_sends_one_chrome_and_one_phone_copy(self):
        await self.load()
        await self.state(WASHER_DONE, 'on')
        self.assert_one_delivery_pair('Laundry: Washing finished',
                                      'The washer cycle finished.')

    async def test_dryer_completion_uses_dryer_text(self):
        await self.load()
        await self.state(DRYER_DONE, 'on')
        self.assert_one_delivery_pair('Laundry: Drying finished',
                                      'The dryer cycle finished.')

    async def test_startup_with_completed_state_does_not_replay(self):
        await self.load(done='on')
        self.assertEqual(self.router_calls, [])
        self.assertEqual(self.deliveries, [])

    async def test_recovery_from_unknown_or_unavailable_is_not_a_completion(self):
        await self.load()
        for previous in ('unknown', 'unavailable'):
            with self.subTest(previous=previous):
                await self.state(WASHER_DONE, previous)
                await self.state(WASHER_DONE, 'on')
                self.assertEqual(self.router_calls, [])
                self.assertEqual(self.deliveries, [])

    async def test_mute_blocks_both_rules_and_unmuting_does_not_replay(self):
        await self.load()
        for muted in ('on', 'unknown', 'unavailable', None):
            with self.subTest(mute=muted):
                await self.state(MUTE, muted)
                await self.state(WASHER_DONE, 'off')
                await self.state(WASHER_DONE, 'on')
                await self.stale(WASHER_LEFT, False, 0)
                await self.stale(WASHER_LEFT, True, 40)
                self.assertEqual(self.router_calls, [])
                self.assertEqual(self.deliveries, [])
        await self.state(MUTE, 'off')
        self.assertEqual(self.deliveries, [])
        await self.state(WASHER_DONE, 'off')
        await self.state(WASHER_DONE, 'on')
        self.assert_one_delivery_pair('Laundry: Washing finished',
                                      'The washer cycle finished.')

    async def test_stale_edge_sends_one_alert_and_does_not_repeat(self):
        await self.load()
        await self.stale(WASHER_LEFT, True, 42.4)
        self.assert_one_delivery_pair(
            'Laundry: LG cloud stopped updating',
            'The washer cycle is running, but the LG cloud sent no new value for '
            '42 minutes. The minutes left may be wrong.')

        # The attribute keeps changing while stale stays true: no second alert.
        await self.stale(WASHER_LEFT, True, 47.0)
        await self.stale(WASHER_LEFT, True, 52.0)
        self.assertEqual(len(self.router_calls), 1)

        # A later false -> true edge is a new silence period.
        await self.stale(WASHER_LEFT, False, 0)
        await self.stale(WASHER_LEFT, True, 61.0)
        self.assertEqual(len(self.router_calls), 2)
        self.assertEqual(self.router_calls[1]['notify_data']['message'],
                         'The washer cycle is running, but the LG cloud sent no new '
                         'value for 61 minutes. The minutes left may be wrong.')

    async def test_dryer_stale_uses_dryer_text(self):
        await self.load()
        await self.stale(DRYER_LEFT, True, 30.0)
        self.assert_one_delivery_pair(
            'Laundry: LG cloud stopped updating',
            'The dryer cycle is running, but the LG cloud sent no new value for '
            '30 minutes. The minutes left may be wrong.')

    async def test_startup_with_stale_already_true_does_not_replay(self):
        await self.load(stale=True, age=90.0)
        self.assertEqual(self.router_calls, [])
        self.assertEqual(self.deliveries, [])

    async def test_completion_and_stale_are_independent(self):
        await self.load()
        await self.state(WASHER_DONE, 'on')
        await self.stale(DRYER_LEFT, True, 25.0)
        self.assertEqual(len(self.router_calls), 2)
        self.assertEqual([call['notify_data']['title'] for call in self.router_calls],
                         ['Laundry: Washing finished',
                          'Laundry: LG cloud stopped updating'])


if __name__ == '__main__':
    unittest.main(verbosity=2)
