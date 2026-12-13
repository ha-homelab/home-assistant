"""Exercise cooktop state edges in isolated HA with fake delivery services.

The shipped automation, shared notify_optional sequence, HTML5 schema and
notification_service_available Python script run unchanged. No live HA instance,
device integration, notification provider or production configuration is used.
COOKTOP_TEST_ROOT may point to a copied source bundle in the installed HA image.
"""
from copy import deepcopy
from datetime import timedelta
import unittest
from unittest.mock import patch

from notification_harness import MUTE, VITALY, NotificationHarnessCase

COOKTOP = 'binary_sensor.range_operating_state'
TITLE = 'Kitchen: cooktop on'
MESSAGE = 'At least one cooktop burner is on.'
PACKAGE = 'config/packages/cooktop_notifications.yaml'
AUTOMATION_ID = 'ha_homelab_cooktop_started_notifications'


class CooktopNotificationsTest(NotificationHarnessCase):
    root_env = 'COOKTOP_TEST_ROOT'
    temp_prefix = 'cooktop-notification-test-'

    async def load(self, initial='off'):
        if initial is not None:
            self.hass.states.async_set(COOKTOP, initial)
        package = self.load_package(self.root / PACKAGE)
        self.assertEqual(len(package['automation']), 1)
        config = package['automation'][0]
        self.assertEqual(config['alias'], 'Kitchen: notify when the cooktop starts')
        automations = await self.async_start_package(package, (AUTOMATION_ID,))
        self.automation = automations[AUTOMATION_ID]

    def last_triggered(self):
        return self.hass.states.get(self.automation).attributes.get('last_triggered')

    async def test_confirmed_start_sends_exactly_chrome_and_owner_phone_once(self):
        await self.load()
        self.assertIsNone(self.last_triggered())
        await self.state(COOKTOP, 'on')
        self.assert_one_delivery_pair('cooktop', TITLE, MESSAGE)
        self.assertIsNotNone(self.last_triggered())

    async def test_turning_off_does_not_send_even_after_cooldown(self):
        await self.load()
        await self.state(COOKTOP, 'on')
        with patch('homeassistant.util.dt.now', return_value=self.last_triggered() + timedelta(seconds=61)):
            await self.state(COOKTOP, 'off')
        self.assert_one_delivery_pair('cooktop', TITLE, MESSAGE)

    async def test_repeated_on_and_attribute_updates_do_not_send_after_cooldown(self):
        await self.load()
        await self.state(COOKTOP, 'on')
        with patch('homeassistant.util.dt.now', return_value=self.last_triggered() + timedelta(seconds=61)):
            await self.state(COOKTOP, 'on')
            await self.state(COOKTOP, 'on', {'friendly_name': 'Cooktop refreshed'})
        self.assert_one_delivery_pair('cooktop', TITLE, MESSAGE)

    async def test_missing_unknown_and_unavailable_recovery_are_not_starts(self):
        await self.load(initial=None)
        for previous in (None, 'unknown', 'unavailable'):
            with self.subTest(previous=previous):
                await self.state(COOKTOP, previous)
                await self.state(COOKTOP, 'on')
                self.assertEqual(self.router_calls, [])
                self.assertEqual(self.deliveries, [])
                self.assertIsNone(self.last_triggered())

    async def test_startup_with_existing_on_state_does_not_replay(self):
        await self.load(initial='on')
        self.assertEqual(self.router_calls, [])
        self.assertEqual(self.deliveries, [])
        self.assertIsNone(self.last_triggered())

    async def test_oven_changes_do_not_trigger_cooktop_message(self):
        await self.load()
        for entity, values in {
            'sensor.range_oven_machine_state': ['ready', 'running', 'ready'],
            'sensor.range_oven_mode': ['off', 'bake', 'off'],
            'sensor.range_temperature_measurement': ['20', '180', '20'],
        }.items():
            for value in values:
                await self.state(entity, value)
        self.assertEqual(self.router_calls, [])
        self.assertEqual(self.deliveries, [])
        self.assertIsNone(self.last_triggered())

    async def test_mute_requires_confirmed_off_and_unmuting_does_not_replay(self):
        await self.load()
        for muted in ('on', 'unknown', 'unavailable', None):
            with self.subTest(mute=muted):
                await self.state(MUTE, muted)
                await self.state(COOKTOP, 'off')
                await self.state(COOKTOP, 'on')
                self.assertEqual(self.router_calls, [])
                self.assertIsNone(self.last_triggered())
        await self.state(MUTE, 'off')
        self.assertEqual(self.deliveries, [])
        await self.state(COOKTOP, 'off')
        await self.state(COOKTOP, 'on')
        self.assert_one_delivery_pair('cooktop', TITLE, MESSAGE)

    async def test_rapid_off_on_is_suppressed(self):
        await self.load()
        await self.state(COOKTOP, 'on')
        first = self.last_triggered()
        await self.state(COOKTOP, 'off')
        await self.state(COOKTOP, 'on')
        self.assert_one_delivery_pair('cooktop', TITLE, MESSAGE)
        self.assertEqual(self.last_triggered(), first)

    async def test_cooldown_expires_at_exactly_sixty_seconds(self):
        await self.load()
        await self.state(COOKTOP, 'on')
        first = self.last_triggered()
        with patch('homeassistant.util.dt.now', return_value=first + timedelta(seconds=59)):
            await self.state(COOKTOP, 'off')
            await self.state(COOKTOP, 'on')
        self.assert_one_delivery_pair('cooktop', TITLE, MESSAGE)
        self.assertEqual(self.last_triggered(), first)
        expected = deepcopy(self.deliveries)
        with patch('homeassistant.util.dt.now', return_value=first + timedelta(seconds=60)):
            await self.state(COOKTOP, 'off')
            await self.state(COOKTOP, 'on')
        self.assertEqual(len(self.router_calls), 2)
        self.assertEqual(self.deliveries, expected + expected)

    async def test_browser_delivery_failure_still_sends_owner_phone_copy(self):
        self.fail_browser = True
        await self.load()
        await self.state(COOKTOP, 'on')
        self.assert_one_delivery_pair('cooktop', TITLE, MESSAGE)

    async def test_missing_browser_service_still_sends_owner_phone_copy(self):
        self.hass.services.async_remove('html5', 'send_message')
        await self.load()
        await self.state(COOKTOP, 'on')
        self.assertEqual(len(self.router_calls), 1)
        self.assertEqual(self.deliveries, [
            (VITALY, {'title': TITLE, 'message': MESSAGE, 'data': {'url': '/'}})])
        self.assertEqual(len(self.warnings), 1)
        self.assertIn('html5.send_message', self.warnings[0]['message'])


if __name__ == '__main__':
    unittest.main(verbosity=2)
