"""Check the laundry watch tool reads state and reports movement without HA.

The tool itself only calls GET /api/states; these tests feed it exported state
lists, so no Home Assistant instance, LG cloud or appliance is involved.
"""

import importlib.util
from pathlib import Path
import unittest

TOOL = Path(__file__).resolve().parents[1] / 'tools/lg_laundry_watch.py'
SPEC = importlib.util.spec_from_file_location('lg_laundry_watch', TOOL)
WATCH = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(WATCH)

WASHER_LEFT = 'sensor.washer_minutes_left'
DRYER_LEFT = 'sensor.dryer_minutes_left'
WASHER_RAW = 'sensor.washer_remaining_time'
DRYER_RAW = 'sensor.dryer_remaining_time'


def export(washer=47, dryer=0, run_state='Washing', dryer_state='Standby',
           stale=False, age=1.2):
    return [
        {'entity_id': WASHER_LEFT, 'state': str(washer), 'attributes': {
            'cloud_minutes': 50, 'cloud_age_min': age, 'run_state': run_state,
            'stale': stale}},
        {'entity_id': DRYER_LEFT, 'state': str(dryer), 'attributes': {
            'cloud_minutes': 0, 'cloud_age_min': age, 'run_state': dryer_state,
            'stale': False}},
        {'entity_id': WASHER_RAW, 'state': '0:50:00'},
        {'entity_id': DRYER_RAW, 'state': '0:00:00'},
    ]


def sample(minutes, minutes_dryer=0, run_state='Washing', stale=False, age=1.0):
    return ('2026-12-13T12:00:00+00:00',
            WATCH.parse_states(export(minutes, minutes_dryer, run_state=run_state,
                                      stale=stale, age=age)))


class WatchToolTest(unittest.TestCase):
    def test_reads_both_machines_and_their_attributes(self):
        rows = WATCH.parse_states(export(washer=47, dryer=12, dryer_state='Drying'))
        self.assertEqual([row['machine'] for row in rows], ['washer', 'dryer'])
        self.assertEqual(rows[0]['minutes_left'], 47)
        self.assertEqual(rows[0]['cloud_minutes'], 50)
        self.assertEqual(rows[0]['run_state'], 'Washing')
        self.assertIs(rows[0]['stale'], False)
        self.assertEqual(rows[1]['minutes_left'], 12)
        self.assertEqual(rows[1]['run_state'], 'Drying')
        self.assertEqual(rows[0]['remaining_time'], '0:50:00')

    def test_string_booleans_and_garbage_numbers_never_crash(self):
        states = export()
        states[0]['attributes']['stale'] = 'True'
        states[0]['attributes']['cloud_age_min'] = 'n/a'
        states[0]['state'] = 'unknown'
        rows = WATCH.parse_states(states)
        self.assertIs(rows[0]['stale'], True)
        self.assertIsNone(rows[0]['cloud_age_min'])
        self.assertIsNone(rows[0]['minutes_left'])

    def test_missing_sensor_and_invalid_export_are_errors(self):
        with self.assertRaisesRegex(ValueError, 'Missing sensor.washer_minutes_left'):
            WATCH.parse_states([{'entity_id': DRYER_LEFT, 'state': '0', 'attributes': {}}])
        with self.assertRaisesRegex(ValueError, 'JSON list'):
            WATCH.parse_states({'states': []})
        with self.assertRaisesRegex(ValueError, 'invalid entity record'):
            WATCH.parse_states([{'entity_id': 7}])

    def test_a_countdown_that_only_drops_is_confirmed(self):
        summary = WATCH.summarize([sample(47), sample(42), sample(38), sample(35)])
        self.assertEqual(summary['washer']['drops'], 3)
        self.assertEqual(summary['washer']['rises'], 0)
        self.assertEqual(summary['washer']['first'], 47)
        self.assertEqual(summary['washer']['last'], 35)
        self.assertEqual(summary['washer']['verdict'], 'countdown confirmed')

    def test_a_value_that_jumps_up_while_running_is_not_confirmed(self):
        summary = WATCH.summarize([sample(47), sample(52), sample(44)])
        self.assertEqual(summary['washer']['rises'], 1)
        self.assertEqual(summary['washer']['rises_while_running'], 1)
        self.assertEqual(summary['washer']['verdict'], 'countdown not confirmed')

    def test_idle_machine_reports_no_movement_and_no_confirmation(self):
        summary = WATCH.summarize([sample(0, run_state='Standby'),
                                   sample(0, run_state='Standby')])
        self.assertEqual(summary['washer']['running_samples'], 0)
        self.assertEqual(summary['washer']['drops'], 0)
        self.assertEqual(summary['washer']['verdict'], 'countdown not confirmed')

    def test_api_url_accepts_plain_http_and_https(self):
        self.assertEqual(WATCH.api_url({'HOMEASSISTANT_URL': 'http://ha.local:8123/'}),
                         'http://ha.local:8123/api/states')
        self.assertEqual(WATCH.api_url({'HOMEASSISTANT_URL': 'https://ha.example'}),
                         'https://ha.example/api/states')

    def test_api_url_rejects_missing_scheme_and_credentials(self):
        for base, message in [('', 'Set HOMEASSISTANT_URL'),
                              ('ha.local:8123', 'http or https URL'),
                              ('ftp://ha.local', 'http or https URL'),
                              ('http://user:pass@ha.local', 'must not carry credentials')]:
            with self.subTest(base=base):
                with self.assertRaisesRegex(ValueError, message):
                    WATCH.api_url({'HOMEASSISTANT_URL': base})

    def test_stale_and_missing_samples_are_counted(self):
        summary = WATCH.summarize([sample(44, stale=True), sample(39), sample(35)])
        self.assertEqual(summary['washer']['stale_samples'], 1)
        self.assertEqual(summary['washer']['samples'], 3)
        self.assertIn('countdown confirmed', WATCH.format_summary(summary))
        self.assertIn('washer: 3 samples', WATCH.format_summary(summary))


if __name__ == '__main__':
    unittest.main()
