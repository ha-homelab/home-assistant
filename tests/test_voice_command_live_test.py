"""Offline checks for the reusable voice-command live-test script."""
import importlib.util
import json
import unittest
from pathlib import Path

MODULE = Path(__file__).resolve().parents[1] / 'tools/voice_command_live_test.py'
spec = importlib.util.spec_from_file_location('voice_command_live_test', MODULE)
voice = importlib.util.module_from_spec(spec)
spec.loader.exec_module(voice)


class VoiceCommandLiveTest(unittest.TestCase):
    def test_default_and_all_curtain_selection(self):
        self.assertEqual(
            voice.select_curtains(None),
            ['kitchen', 'living_sheer', 'mishka_one', 'mishka_two'],
        )
        self.assertEqual(voice.select_curtains(['all']), list(voice.CURTAINS))
        self.assertEqual(
            voice.select_curtains(['kitchen', 'kitchen', 'mishka_two']),
            ['kitchen', 'mishka_two'],
        )

    def test_command_text(self):
        self.assertEqual(
            voice.command_text(voice.CURTAINS['kitchen'], False),
            'close kitchen curtains',
        )
        self.assertEqual(
            voice.command_text(voice.CURTAINS['mishka_one'], True),
            'open mishka curtains 1',
        )

    def test_alexa_payload_contains_text_command(self):
        payload = voice.alexa_payload('close kitchen curtains', 'serial', 'type', 'customer')
        self.assertEqual(payload['behaviorId'], 'PREVIEW')
        sequence = json.loads(payload['sequenceJson'])
        node = sequence['startNode']['nodesToExecute'][0]
        self.assertEqual(node['type'], 'Alexa.TextCommand')
        self.assertEqual(node['operationPayload']['text'], 'close kitchen curtains')
        self.assertEqual(node['operationPayload']['deviceSerialNumber'], 'serial')
        self.assertNotIn('Cookie', json.dumps(payload))

    def test_google_service_calls(self):
        self.assertEqual(
            voice.google_service_call('sdk', 'close kitchen curtains'),
            ('google_assistant_sdk', 'send_text_command',
             {'command': 'close kitchen curtains'}),
        )
        self.assertEqual(
            voice.google_service_call('media_player', 'open kitchen curtains',
                                      'media_player.living_room_display_2'),
            ('media_player', 'play_media', {
                'entity_id': 'media_player.living_room_display_2',
                'media_content_type': 'custom',
                'media_content_id': 'okay google, open kitchen curtains',
            }),
        )
        with self.assertRaises(voice.LiveTestError):
            voice.google_service_call('media_player', 'open kitchen curtains')

    def test_normalize_history_record(self):
        record = voice.normalize_history_record({
            'timestamp': 123,
            'recordKey': 'a#b#c#SERIAL#d',
            'voiceHistoryRecordItems': [
                {'recordItemType': 'ASR_REPLACEMENT_TEXT', 'transcriptText': 'close kitchen curtains'},
                {'recordItemType': 'TTS_REPLACEMENT_TEXT', 'transcriptText': 'ok'},
            ],
        })
        self.assertEqual(record['ts'], 123)
        self.assertEqual(record['serial'], 'SERIAL')
        self.assertEqual(record['utterance'], 'close kitchen curtains')
        self.assertEqual(record['response'], 'ok')

    def test_filter_hamh_logs(self):
        lines = [
            'ProtocolService Invoke Kitchen_Curtains.windowCovering.goToLiftPercentage',
            'WindowCoveringServer handleLiftClose cover.curtain_voice_kitchen',
            'WindowCoveringServer handleLiftClose cover.curtain_voice_living',
            'unrelated line',
        ]
        self.assertEqual(
            voice.filter_hamh_logs(lines, 'curtain_voice_kitchen', 'Kitchen_Curtains'),
            [lines[0], lines[1]],
        )

    def test_curtain_state_matches_open_and_closed(self):
        open_snapshot = {
            'synthetic': {'state': 'open', 'position': 100},
            'physical': {'state': 'opening', 'position': 97, 'raw_state': 'open'},
            'helper': 'on',
            'guard': 'on',
        }
        closed_snapshot = {
            'synthetic': {'state': 'closed', 'position': 0},
            'physical': {'state': 'closed', 'position': 0, 'raw_state': 'close'},
            'helper': 'off',
            'guard': 'on',
        }
        self.assertTrue(voice.curtain_state_matches(open_snapshot, True))
        self.assertTrue(voice.curtain_state_matches(closed_snapshot, False))
        self.assertFalse(voice.curtain_state_matches(open_snapshot, False))
        self.assertFalse(voice.curtain_state_matches(
            dict(open_snapshot, guard='off'), True
        ))

    def test_validate_http_url(self):
        self.assertEqual(voice.validate_http_url('http://example.test:8123/', 'HA_URL'),
                         'http://example.test:8123')
        with self.assertRaises(voice.LiveTestError):
            voice.validate_http_url('http://user:pass@example.test', 'HA_URL')
        with self.assertRaises(voice.LiveTestError):
            voice.validate_http_url('http://example.test/?x=1', 'HA_URL')


if __name__ == '__main__':
    unittest.main()
