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
  * idle cloud age above 180 minutes sends one alert per crossing, and a running
    machine is left to the stale rule,
  * the household mute blocks all four rules.
"""
import unittest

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

    async def test_idle_cloud_silence_sends_one_alert_per_crossing(self):
        await self.load()
        await self.cloud(WASHER_LEFT, 190)
        self.assertEqual(len(self.router_calls), 1)
        self.assertEqual(self.router_calls[0]['notify_data']['title'],
                         'Laundry: LG cloud is silent')
        self.assertIn('no new washer value for 3.2 hours while it was idle',
                      self.router_calls[0]['notify_data']['message'])

        # Still above the limit, so no second alert for the same silence.
        await self.cloud(WASHER_LEFT, 240)
        await self.cloud(WASHER_LEFT, 300)
        self.assertEqual(len(self.router_calls), 1)

    async def test_dryer_idle_cloud_silence_uses_dryer_text(self):
        await self.load()
        await self.cloud(DRYER_LEFT, 181)
        self.assertEqual(len(self.router_calls), 1)
        self.assertIn('no new dryer value for 3.0 hours',
                      self.router_calls[0]['notify_data']['message'])

    async def test_running_machine_slow_cloud_is_left_to_the_stale_rule(self):
        await self.load()
        await self.state('sensor.washer_run_state', 'Washing')
        await self.cloud(WASHER_LEFT, 240, run_state='Washing')
        self.assertEqual(self.router_calls, [])
        self.assertEqual(self.deliveries, [])

    async def test_mute_blocks_error_and_idle_cloud_rules(self):
        await self.load()
        await self.state(MUTE, 'on')
        await self.error('washer', 'off')
        await self.error('washer', 'on', 'LE')
        await self.cloud(WASHER_LEFT, 200)
        self.assertEqual(self.router_calls, [])
        self.assertEqual(self.deliveries, [])
        await self.state(MUTE, 'off')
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
