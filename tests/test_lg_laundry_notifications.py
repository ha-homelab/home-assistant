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
  * startup with stale already true does not replay,
  * an appliance error sends the integration's error text once per off -> on
    edge, and recovery from unknown is not an error,
  * an idle machine whose LG value is frozen sends one alert, remembered for six
    hours, also when there was no edge because Home Assistant started late,
    and a running machine is left to the stale rule,
  * loading the package, and reloading the automations, send nothing,
  * the dedup condition reads the automation entity id that Home Assistant
    derives from the rule alias, so renaming the alias fails a test,
  * the household mute blocks all four rules.
"""
from datetime import datetime, timedelta, timezone
import re
import unittest
from unittest.mock import patch

import yaml

from notification_harness import MUTE, NotificationHarnessCase

PACKAGE = 'config/packages/lg_laundry_notifications.yaml'
WASHER_DONE = 'binary_sensor.washer_wash_completed'
DRYER_DONE = 'binary_sensor.dryer_dry_completed'
WASHER_LEFT = 'sensor.washer_minutes_left'
DRYER_LEFT = 'sensor.dryer_minutes_left'
FINISHED_ID = 'ha_homelab_lg_laundry_cycle_finished_notifications'
SILENT_ID = 'ha_homelab_lg_laundry_cloud_silent_notifications'
ERROR_ID = 'ha_homelab_lg_laundry_error_notifications'
DEAD_ID = 'ha_homelab_lg_laundry_cloud_dead_notifications'


class LgLaundryNotificationsTest(NotificationHarnessCase):
    root_env = 'LG_LAUNDRY_NOTIFICATION_ROOT'
    temp_prefix = 'lg-laundry-notification-test-'

    def set_laundry(self, done='off', stale=False, age=0.0, run_state='-'):
        for entity in (WASHER_DONE, DRYER_DONE):
            self.hass.states.async_set(entity, done)
        for entity in (WASHER_LEFT, DRYER_LEFT):
            self.hass.states.async_set(entity, '0', {
                'stale': stale, 'cloud_age_min': age, 'run_state': run_state})

    async def load(self, done='off', stale=False, age=0.0):
        self.set_laundry(done=done, stale=stale, age=age)
        self.automations = await self.async_start_package(
            self.root / PACKAGE, (FINISHED_ID, SILENT_ID, ERROR_ID, DEAD_ID))

    async def stale(self, entity, value, age):
        await self.state(entity, '0', {'stale': value, 'cloud_age_min': age,
                                       'run_state': 'Washing'})

    async def cloud(self, entity, age, run_state='Standby', stale=False):
        await self.state(entity, '0', {'stale': stale, 'cloud_age_min': age,
                                       'run_state': run_state})

    async def cloud_down(self, value):
        await self.state('binary_sensor.lg_laundry_cloud_down', value)

    async def trigger(self, automation_id):
        # automation.trigger skips conditions unless asked, and these tests must
        # exercise them.
        await self.hass.services.async_call(
            'automation', 'trigger',
            {'entity_id': self.automations[automation_id], 'skip_condition': False},
            blocking=True)
        await self.hass.async_block_till_done()

    async def error(self, machine, value, detail='-'):
        await self.state(f'sensor.{machine}_error_message', detail)
        await self.state(f'binary_sensor.{machine}_error_state', value)

    async def test_washer_completion_sends_one_chrome_and_one_phone_copy(self):
        await self.load()
        await self.state(WASHER_DONE, 'on')
        self.assert_one_delivery_pair('laundry', 'Laundry: Washing finished',
                                      'The washer cycle finished.')

    async def test_dryer_completion_uses_dryer_text(self):
        await self.load()
        await self.state(DRYER_DONE, 'on')
        self.assert_one_delivery_pair('laundry', 'Laundry: Drying finished',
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
        self.assert_one_delivery_pair('laundry', 'Laundry: Washing finished',
                                      'The washer cycle finished.')

    async def test_stale_edge_sends_one_alert_and_does_not_repeat(self):
        await self.load()
        await self.stale(WASHER_LEFT, True, 42.4)
        self.assert_one_delivery_pair(
            'laundry', 'Laundry: LG cloud stopped updating',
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
            'laundry', 'Laundry: LG cloud stopped updating',
            'The dryer cycle is running, but the LG cloud sent no new value for '
            '30 minutes. The minutes left may be wrong.')

    async def test_startup_with_stale_already_true_does_not_replay(self):
        await self.load(stale=True, age=90.0)
        self.assertEqual(self.router_calls, [])
        self.assertEqual(self.deliveries, [])

    async def test_washer_error_sends_the_integration_text(self):
        await self.load()
        await self.error('washer', 'off')
        await self.error('washer', 'on', 'LE')
        self.assert_one_delivery_pair(
            'laundry', 'Laundry: Washer error',
            'The washer stopped with an error: LE. Check the appliance before the '
            'load sits.')

    async def test_dryer_error_without_text_still_reports(self):
        await self.load()
        await self.error('dryer', 'off')
        await self.error('dryer', 'on')
        self.assert_one_delivery_pair(
            'laundry', 'Laundry: Dryer error',
            'The dryer stopped with an error. Check the appliance before the load sits.')

    async def test_error_recovery_from_unknown_is_not_an_error(self):
        await self.load()
        for previous in ('unknown', 'unavailable'):
            with self.subTest(previous=previous):
                await self.error('washer', previous)
                await self.error('washer', 'on', 'IE')
                self.assertEqual(self.router_calls, [])
                self.assertEqual(self.deliveries, [])

    async def test_frozen_value_on_both_idle_machines_sends_one_named_alert(self):
        await self.load()
        await self.cloud(WASHER_LEFT, 500)
        await self.cloud(DRYER_LEFT, 520)
        await self.cloud_down('on')
        await self.trigger(DEAD_ID)
        self.assertEqual(len(self.router_calls), 1)
        self.assertEqual(self.router_calls[0]['notify_data']['title'],
                         'Laundry: LG cloud is silent')
        self.assertEqual(
            self.router_calls[0]['notify_data']['message'],
            'The LG cloud sent no new data about the washer and dryer for 8.7 hours '
            'while idle. Cycle notifications may stop arriving. Check the LG integration.')

        # One message per silence: a later check stays quiet.
        await self.trigger(DEAD_ID)
        self.assertEqual(len(self.router_calls), 1)

    async def test_only_the_affected_machine_is_named(self):
        await self.load()
        await self.cloud(WASHER_LEFT, 300)
        await self.cloud_down('on')
        await self.trigger(DEAD_ID)
        self.assertEqual(len(self.router_calls), 1)
        self.assertIn('about the washer for 5.0 hours',
                      self.router_calls[0]['notify_data']['message'])

    async def test_alert_repeats_after_six_hours_of_silence(self):
        await self.load()
        await self.cloud(WASHER_LEFT, 300)
        await self.cloud_down('on')
        await self.trigger(DEAD_ID)
        self.assertEqual(len(self.router_calls), 1)
        later = datetime.now(timezone.utc) + timedelta(hours=7)
        with patch('homeassistant.util.dt.now', return_value=later):
            await self.trigger(DEAD_ID)
        self.assertEqual(len(self.router_calls), 2)

    async def test_healthy_or_running_machine_does_not_alert(self):
        await self.load()
        await self.cloud(WASHER_LEFT, 30)
        await self.cloud_down('off')
        await self.trigger(DEAD_ID)
        await self.state('sensor.washer_run_state', 'Washing')
        await self.cloud(WASHER_LEFT, 300, run_state='Washing')
        await self.trigger(DEAD_ID)
        self.assertEqual(self.router_calls, [])
        self.assertEqual(self.deliveries, [])

    async def test_mute_blocks_error_and_idle_cloud_rules(self):
        await self.load()
        await self.state(MUTE, 'on')
        await self.error('washer', 'off')
        await self.error('washer', 'on', 'LE')
        await self.cloud(WASHER_LEFT, 300)
        await self.cloud_down('on')
        await self.trigger(DEAD_ID)
        self.assertEqual(self.router_calls, [])
        self.assertEqual(self.deliveries, [])
        await self.state(MUTE, 'off')
        await self.trigger(DEAD_ID)
        self.assertEqual(len(self.router_calls), 1)

    async def test_package_load_and_automation_reload_send_nothing(self):
        await self.load()
        await self.cloud(WASHER_LEFT, 500)
        await self.cloud(DRYER_LEFT, 520)
        await self.cloud_down('on')
        self.assertEqual(self.router_calls, [])
        self.make_automations_reloadable(self.root / PACKAGE)
        await self.hass.services.async_call('automation', 'reload', {}, blocking=True)
        await self.hass.async_block_till_done()
        self.assertEqual(self.router_calls, [])
        self.assertEqual(self.deliveries, [])

    async def test_idle_cloud_dedup_reads_the_automation_derived_from_the_alias(self):
        """A renamed alias changes the entity id and silently breaks the dedup."""
        await self.load()
        rule = next(rule for rule in self.load_package(self.root / PACKAGE)['automation']
                    if rule['id'] == DEAD_ID)
        referenced = set(re.findall(r'automation\.[a-z0-9_]+', yaml.safe_dump(rule)))
        self.assertEqual(referenced, {self.automations[DEAD_ID]})
        self.assertIsNotNone(self.hass.states.get(referenced.pop()))

    async def test_finished_message_carries_time_and_program(self):
        await self.load()
        await self.state('sensor.washer', 'off', {
            'end_time': '2026-12-13T21:40:00+00:00', 'current_course': 'Cotton'})
        await self.state(WASHER_DONE, 'on')
        self.assert_one_delivery_pair(
            'laundry', 'Laundry: Washing finished',
            'The washer cycle finished at 21:40. Program: Cotton.')

    async def test_finished_message_falls_back_to_the_course_sensor(self):
        await self.load()
        await self.state('sensor.dryer', 'off', {'end_time': None, 'current_course': '-'})
        await self.state('sensor.dryer_current_course', 'Bedding')
        await self.state(DRYER_DONE, 'on')
        self.assert_one_delivery_pair(
            'laundry', 'Laundry: Drying finished',
            'The dryer cycle finished. Program: Bedding.')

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
