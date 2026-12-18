"""Offline checks for the reusable voice-command live-test script."""
import contextlib
import importlib.util
import io
import json
import os
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

MODULE = Path(__file__).resolve().parents[1] / 'tools/voice_command_live_test.py'
spec = importlib.util.spec_from_file_location('voice_command_live_test', MODULE)
voice = importlib.util.module_from_spec(spec)
spec.loader.exec_module(voice)


class MockVoiceServer:
    """Small HTTP server that acts as HA, Alexa and Google for live-branch tests."""

    def __init__(self):
        self.states = {
            'switch.kitchen_guard': {'state': 'on', 'attributes': {}},
            'cover.curtain_voice_kitchen': {
                'state': 'open', 'attributes': {'current_position': 100},
            },
            'cover.kitchen_curtains_l': {
                'state': 'open',
                'attributes': {'current_position': 100, 'raw_state': 'open'},
            },
            'input_boolean.curtain_voice_kitchen_open': {'state': 'on', 'attributes': {}},
            'input_number.curtain_voice_kitchen_position': {'state': '100', 'attributes': {}},
        }
        self.commands = []
        self.google_calls = []
        self.alexa_calls = []
        self.last_alexa = None
        server = self

        class Handler(BaseHTTPRequestHandler):
            def _json(self, status, payload):
                body = json.dumps(payload).encode()
                self.send_response(status)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def _body(self):
                length = int(self.headers.get('Content-Length', '0'))
                return json.loads(self.rfile.read(length) or b'{}')

            def do_GET(self):
                if self.path.startswith('/api/states/'):
                    if self.headers.get('Authorization') != 'Bearer test-token':
                        self._json(401, {'message': 'unauthorized'})
                        return
                    entity = self.path.rsplit('/', 1)[-1]
                    self._json(200, server.states[entity])
                    return
                if self.path == '/alexa-privacy/apd/rvh':
                    html = (
                        '<html><head><meta name="csrf-token" content="test-csrf">'
                        '</head></html>'
                    ).encode()
                    self.send_response(200)
                    self.send_header('Content-Type', 'text/html')
                    self.send_header('Content-Length', str(len(html)))
                    self.end_headers()
                    self.wfile.write(html)
                    return
                self._json(404, {'message': 'not found'})

            def do_POST(self):
                if self.path.startswith('/api/services/'):
                    if self.headers.get('Authorization') != 'Bearer test-token':
                        self._json(401, {'message': 'unauthorized'})
                        return
                    data = self._body()
                    server.google_calls.append((self.path, data))
                    if self.path == '/api/services/google_assistant_sdk/send_text_command':
                        if 'command' not in data:
                            self._json(400, {'message': 'command is required'})
                            return
                        server.apply_command(data['command'])
                    elif self.path == '/api/services/media_player/play_media':
                        if data.get('media_content_type') != 'custom':
                            self._json(400, {'message': 'custom is required'})
                            return
                        text = data.get('media_content_id', '')
                        if not text.startswith('okay google, '):
                            self._json(400, {'message': 'bad media_content_id'})
                            return
                        server.apply_command(text[len('okay google, '):])
                    else:
                        self._json(404, {'message': 'unknown service'})
                        return
                    self._json(200, [])
                    return
                if self.path == '/api/behaviors/preview':
                    data = self._body()
                    sequence = json.loads(data['sequenceJson'])
                    node = sequence['startNode']['nodesToExecute'][0]
                    text = node['operationPayload']['text']
                    server.alexa_calls.append((self.headers.get('csrf'), text))
                    server.apply_command(text)
                    server.last_alexa = {
                        'text': text,
                        'ts': int(voice.time.time() * 1000),
                    }
                    self._json(200, {})
                    return
                if self.path.startswith('/alexa-privacy/apd/rvh/customer-history-records-v2'):
                    if not server.last_alexa:
                        self._json(200, {'customerHistoryRecords': []})
                        return
                    record = {
                        'timestamp': server.last_alexa['ts'],
                        'recordKey': 'a#b#c#SERIAL#d',
                        'voiceHistoryRecordItems': [
                            {
                                'recordItemType': 'ASR_REPLACEMENT_TEXT',
                                'transcriptText': server.last_alexa['text'],
                            },
                            {
                                'recordItemType': 'TTS_REPLACEMENT_TEXT',
                                'transcriptText': 'ok',
                            },
                        ],
                    }
                    self._json(200, {'customerHistoryRecords': [record]})
                    return
                self._json(404, {'message': 'not found'})

            def log_message(self, *args):
                pass

        self.httpd = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    @property
    def url(self):
        return f'http://127.0.0.1:{self.httpd.server_port}'

    def apply_command(self, text):
        self.commands.append(text)
        opened = text.startswith('open ')
        state = 'open' if opened else 'closed'
        position = 100 if opened else 0
        self.states['cover.curtain_voice_kitchen'] = {
            'state': state, 'attributes': {'current_position': position},
        }
        self.states['cover.kitchen_curtains_l'] = {
            'state': state,
            'attributes': {
                'current_position': position,
                'raw_state': 'open' if opened else 'close',
            },
        }
        self.states['input_boolean.curtain_voice_kitchen_open'] = {
            'state': 'on' if opened else 'off', 'attributes': {},
        }
        self.states['input_number.curtain_voice_kitchen_position'] = {
            'state': str(position), 'attributes': {},
        }

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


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
        stale_open = dict(open_snapshot, physical={
            'state': 'opening', 'position': 50, 'raw_state': 'close',
        })
        stale_closed = dict(closed_snapshot, physical={
            'state': 'closing', 'position': 50, 'raw_state': 'open',
        })
        self.assertTrue(voice.curtain_state_matches(stale_open, True))
        self.assertTrue(voice.curtain_state_matches(stale_closed, False))

    def test_validate_http_url(self):
        self.assertEqual(voice.validate_http_url('http://example.test:8123/', 'HA_URL'),
                         'http://example.test:8123')
        with self.assertRaises(voice.LiveTestError):
            voice.validate_http_url('http://user:pass@example.test', 'HA_URL')
        with self.assertRaises(voice.LiveTestError):
            voice.validate_http_url('http://example.test/?x=1', 'HA_URL')

    def _run_live_branch(self, google_method='sdk'):
        server = MockVoiceServer()
        self.addCleanup(server.close)
        with tempfile.TemporaryDirectory() as tmp:
            cookie_file = Path(tmp) / 'cookies.json'
            cookie_file.write_text(json.dumps({
                'cookies': [
                    {'name': 'csrf', 'value': 'test-csrf'},
                    {'name': 'session', 'value': 'test-session'},
                ],
            }))
            env = {
                'HA_TOKEN': 'test-token',
                'ALEXA_COOKIE_FILE': str(cookie_file),
                'ALEXA_ECHO_SERIAL': 'test-serial',
                'ALEXA_ECHO_DEVICE_TYPE': 'test-type',
                'ALEXA_CUSTOMER_ID': 'test-customer',
                'ALEXA_BASE_URL': server.url,
                'ALEXA_RVH_URL': server.url + '/alexa-privacy/apd/rvh',
            }
            argv = [
                '--ha-url', server.url,
                '--controller', 'both',
                '--curtain', 'kitchen',
                '--google-method', google_method,
                '--google-media-player', 'media_player.test_display',
                '--settle-seconds', '2',
                '--reply-timeout', '2',
                '--pause', '0',
            ]
            output = io.StringIO()
            with mock.patch.dict(os.environ, env, clear=False), \
                    mock.patch.object(voice.time, 'sleep', lambda _: None), \
                    contextlib.redirect_stdout(output):
                code = voice.main(argv)
        return code, json.loads(output.getvalue()), server

    def test_live_branch_with_mock_ha_alexa_and_google_sdk(self):
        code, report, server = self._run_live_branch('sdk')
        self.assertEqual(code, 0)
        self.assertTrue(report['ok'])
        self.assertEqual(report['mode'], 'live')
        self.assertEqual(len(report['results']), 4)
        self.assertTrue(all(item['ok'] for item in report['results']))
        self.assertEqual(
            server.commands,
            [
                'close kitchen curtains',
                'open kitchen curtains',
                'close kitchen curtains',
                'open kitchen curtains',
            ],
        )
        self.assertEqual(len(server.alexa_calls), 2)
        self.assertEqual(server.alexa_calls[0][0], 'test-csrf')
        self.assertEqual(
            [call[0] for call in server.google_calls],
            ['/api/services/google_assistant_sdk/send_text_command'] * 2,
        )
        self.assertEqual(server.google_calls[0][1], {'command': 'close kitchen curtains'})
        self.assertEqual(report['results'][0]['reply']['response'], 'ok')
        self.assertEqual(report['results'][0]['http_status'], 200)
        self.assertEqual(report['results'][2]['google_response_count'], 0)
        self.assertEqual(server.states['cover.curtain_voice_kitchen']['state'], 'open')
        self.assertEqual(server.states['cover.curtain_voice_kitchen']['attributes']['current_position'], 100)

    def test_live_branch_with_mock_google_media_player(self):
        code, report, server = self._run_live_branch('media_player')
        self.assertEqual(code, 0)
        self.assertTrue(report['ok'])
        self.assertEqual(len(report['results']), 4)
        self.assertEqual(
            [call[0] for call in server.google_calls],
            ['/api/services/media_player/play_media'] * 2,
        )
        self.assertEqual(server.google_calls[0][1], {
            'entity_id': 'media_player.test_display',
            'media_content_type': 'custom',
            'media_content_id': 'okay google, close kitchen curtains',
        })
        self.assertEqual(server.states['cover.curtain_voice_kitchen']['state'], 'open')


if __name__ == '__main__':
    unittest.main()
