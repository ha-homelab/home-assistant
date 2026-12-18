#!/usr/bin/env python3
"""Live Alexa and Google curtain voice-command verification.

The script reads all connection details, tokens, cookies and controller IDs
from environment variables or a private cookie file. It never stores secrets
or private IDs in the repository.
"""
import argparse
import datetime
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from urllib import error, parse, request

DEFAULT_CURTAINS = ('kitchen', 'living_sheer', 'mishka_one', 'mishka_two')
CURTAINS = {
    'living': {
        'name': 'Living Curtains',
        'synthetic': 'cover.curtain_voice_living',
        'physical': 'cover.living_curtains_l',
        'helper': 'input_boolean.curtain_voice_living_open',
        'position': 'input_number.curtain_voice_living_position',
        'guard': 'switch.living_guard',
        'aggregator': 'Living_Curtains',
    },
    'living_sheer': {
        'name': 'Living Sheer Curtains',
        'synthetic': 'cover.curtain_voice_living_sheer',
        'physical': 'cover.living_light_curtains_l',
        'helper': 'input_boolean.curtain_voice_living_sheer_open',
        'position': 'input_number.curtain_voice_living_sheer_position',
        'guard': 'switch.living_guard',
        'aggregator': 'Living_Sheer_Curtains',
    },
    'dining': {
        'name': 'Dining Curtains',
        'synthetic': 'cover.curtain_voice_dining',
        'physical': 'cover.dining_curtains_l',
        'helper': 'input_boolean.curtain_voice_dining_open',
        'position': 'input_number.curtain_voice_dining_position',
        'guard': 'switch.dining_guard',
        'aggregator': 'Dining_Curtains',
    },
    'kitchen': {
        'name': 'Kitchen Curtains',
        'synthetic': 'cover.curtain_voice_kitchen',
        'physical': 'cover.kitchen_curtains_l',
        'helper': 'input_boolean.curtain_voice_kitchen_open',
        'position': 'input_number.curtain_voice_kitchen_position',
        'guard': 'switch.kitchen_guard',
        'aggregator': 'Kitchen_Curtains',
    },
    'bedroom': {
        'name': 'Bedroom Curtains',
        'synthetic': 'cover.curtain_voice_bedroom',
        'physical': 'cover.bedroom_curtains_l',
        'helper': 'input_boolean.curtain_voice_bedroom_open',
        'position': 'input_number.curtain_voice_bedroom_position',
        'guard': 'switch.bedroom_guard',
        'aggregator': 'Bedroom_Curtains',
    },
    'studio': {
        'name': 'Studio Curtains',
        'synthetic': 'cover.curtain_voice_studio',
        'physical': 'cover.studio_curtains',
        'helper': 'input_boolean.curtain_voice_studio_open',
        'position': 'input_number.curtain_voice_studio_position',
        'guard': 'switch.studio_guard',
        'aggregator': 'Studio_Curtains',
    },
    'mishka_one': {
        'name': 'Mishka Curtains 1',
        'synthetic': 'cover.curtain_voice_mishka_one',
        'physical': 'cover.mishka_curtains_one_l',
        'helper': 'input_boolean.curtain_voice_mishka_one_open',
        'position': 'input_number.curtain_voice_mishka_one_position',
        'guard': 'switch.mishka_guard',
        'aggregator': 'Mishka_Curtains_1',
    },
    'mishka_two': {
        'name': 'Mishka Curtains 2',
        'synthetic': 'cover.curtain_voice_mishka_two',
        'physical': 'cover.mishka_curtains_two_l',
        'helper': 'input_boolean.curtain_voice_mishka_two_open',
        'position': 'input_number.curtain_voice_mishka_two_position',
        'guard': 'switch.mishka_guard',
        'aggregator': 'Mishka_Curtains_2',
    },
}


class LiveTestError(Exception):
    """A sanitized error that is safe to print without private payloads."""


class AlexaRateLimited(LiveTestError):
    """Alexa asked the caller to slow down."""


class NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def require_env(name):
    value = os.environ.get(name)
    if not value:
        raise LiveTestError(f'Missing required environment variable: {name}')
    return value


def validate_http_url(url, label):
    parsed = parse.urlsplit(url)
    if (parsed.scheme not in {'http', 'https'} or not parsed.hostname
            or parsed.username or parsed.password or parsed.query or parsed.fragment):
        raise LiveTestError(f'{label} must be an HTTP(S) URL without credentials, query or fragment.')
    return url.rstrip('/')


def select_curtains(values):
    if not values:
        return list(DEFAULT_CURTAINS)
    if 'all' in values:
        return list(CURTAINS)
    result = []
    for value in values:
        if value not in CURTAINS:
            raise LiveTestError(f'Unknown curtain: {value}')
        if value not in result:
            result.append(value)
    return result


def command_text(spec, open_bool):
    return f"{'open' if open_bool else 'close'} {spec['name'].lower()}"


def alexa_payload(text, serial, device_type, customer_id):
    node = {
        '@type': 'com.amazon.alexa.behaviors.model.OpaquePayloadOperationNode',
        'type': 'Alexa.TextCommand',
        'operationPayload': {
            'deviceType': device_type,
            'deviceSerialNumber': serial,
            'locale': 'en-US',
            'customerId': customer_id,
            'skillId': 'amzn1.ask.1p.tellalexa',
            'text': text,
        },
    }
    sequence = {
        '@type': 'com.amazon.alexa.behaviors.model.Sequence',
        'startNode': {
            '@type': 'com.amazon.alexa.behaviors.model.SerialNode',
            'nodesToExecute': [node],
        },
    }
    return {
        'behaviorId': 'PREVIEW',
        'sequenceJson': json.dumps(sequence),
        'status': 'ENABLED',
    }


def google_service_call(method, command, media_player=None):
    if method == 'sdk':
        return 'google_assistant_sdk', 'send_text_command', {'command': command}
    if method == 'media_player':
        if not media_player:
            raise LiveTestError('GOOGLE_MEDIA_PLAYER is required for the media_player method.')
        return 'media_player', 'play_media', {
            'entity_id': media_player,
            'media_content_type': 'custom',
            'media_content_id': 'okay google, ' + command,
        }
    raise LiveTestError(f'Unsupported Google method: {method}')


def normalize_history_record(record):
    items = record.get('voiceHistoryRecordItems') or []
    texts = {
        item.get('recordItemType'): item.get('transcriptText')
        for item in items
        if item.get('transcriptText')
    }
    key = (record.get('recordKey') or '').split('#')
    return {
        'ts': record.get('timestamp'),
        'serial': key[3] if len(key) > 3 else None,
        'utterance': texts.get('ASR_REPLACEMENT_TEXT'),
        'response': texts.get('TTS_REPLACEMENT_TEXT'),
    }


def filter_hamh_logs(lines, entity, aggregator):
    result = []
    for line in lines:
        if ('WindowCoveringServer' in line and entity in line) or (
                'ProtocolService' in line and aggregator in line):
            result.append(line.strip())
    return result


def curtain_state_matches(snapshot, open_bool):
    synthetic = snapshot['synthetic']
    physical = snapshot['physical']
    expected_state = 'open' if open_bool else 'closed'
    expected_position = 100.0 if open_bool else 0.0
    try:
        synthetic_position = float(synthetic.get('position'))
    except (TypeError, ValueError):
        return False
    if synthetic.get('state') != expected_state or abs(synthetic_position - expected_position) >= 1:
        return False
    if snapshot.get('helper') != ('on' if open_bool else 'off'):
        return False
    if snapshot.get('guard') != 'on':
        return False
    physical_state = physical.get('state')
    raw_state = physical.get('raw_state')
    try:
        physical_position = float(physical.get('position'))
    except (TypeError, ValueError):
        physical_position = None
    if open_bool:
        return physical_state in ('open', 'opening') and (
            raw_state == 'open' or (physical_position is not None and physical_position >= 90))
    return physical_state in ('closed', 'closing') and (
        raw_state == 'close' or (physical_position is not None and physical_position <= 10))


class HomeAssistant:
    def __init__(self, url, token, timeout=45):
        self.url = validate_http_url(url, 'HA_URL')
        self.token = token
        self.timeout = timeout
        self.opener = request.build_opener(NoRedirect())

    def _call(self, path, method='GET', data=None):
        headers = {
            'Authorization': 'Bearer ' + self.token,
            'Content-Type': 'application/json',
        }
        req = request.Request(
            self.url + path,
            method=method,
            headers=headers,
            data=None if data is None else json.dumps(data).encode(),
        )
        try:
            with self.opener.open(req, timeout=self.timeout) as response:
                body = response.read(4 * 1024 * 1024 + 1)
                if len(body) > 4 * 1024 * 1024:
                    raise LiveTestError('Home Assistant response exceeds the supported size.')
                return json.loads(body) if body else None
        except error.HTTPError as exc:
            raise LiveTestError(
                f'Home Assistant returned HTTP {exc.code} during {method} {path}; no request retried.'
            ) from None
        except (error.URLError, TimeoutError, OSError, ValueError):
            raise LiveTestError(
                f'Home Assistant {method} {path} failed or returned invalid JSON; no request retried.'
            ) from None

    def state(self, entity_id):
        return self._call('/api/states/' + parse.quote(entity_id, safe=''))

    def service(self, domain, service, data):
        return self._call(f'/api/services/{domain}/{service}', 'POST', data)


class AlexaClient:
    def __init__(self, cookie_file, echo_serial, device_type, customer_id,
                 base_url='https://alexa.amazon.com',
                 rvh_url='https://www.amazon.com/alexa-privacy/apd/rvh',
                 timeout=25):
        try:
            payload = json.loads(Path(cookie_file).read_text())
            cookies = payload['cookies']
            if not isinstance(cookies, list) or not cookies:
                raise ValueError
        except (OSError, ValueError, KeyError, TypeError):
            raise LiveTestError('Could not read the Alexa cookie file.') from None
        self.cookie_header = '; '.join(
            f"{cookie['name']}={cookie['value']}" for cookie in cookies
            if isinstance(cookie, dict) and 'name' in cookie and 'value' in cookie
        )
        self.csrf = next(
            (cookie.get('value') for cookie in cookies
             if isinstance(cookie, dict) and cookie.get('name') == 'csrf'),
            '',
        )
        if not self.cookie_header or not self.csrf:
            raise LiveTestError('Alexa cookie file is missing cookies or CSRF.')
        self.echo_serial = echo_serial
        self.device_type = device_type
        self.customer_id = customer_id
        self.base_url = validate_http_url(base_url, 'ALEXA_BASE_URL')
        self.rvh_url = validate_http_url(rvh_url, 'ALEXA_RVH_URL')
        self.timeout = timeout

    def send_text(self, text):
        body = json.dumps(alexa_payload(
            text, self.echo_serial, self.device_type, self.customer_id
        )).encode()
        headers = {
            'User-Agent': 'AmazonWebView/Amazon Alexa/2.2.651540.0/iOS/18.3.1/iPhone',
            'Accept': 'application/json',
            'Accept-Language': 'en-US',
            'Content-Type': 'application/json; charset=UTF-8',
            'Cookie': self.cookie_header,
            'csrf': self.csrf,
        }
        req = request.Request(
            self.base_url + '/api/behaviors/preview',
            data=body,
            headers=headers,
            method='POST',
        )
        try:
            with request.urlopen(req, timeout=self.timeout) as response:
                response.read(1024 * 1024)
                return response.status
        except error.HTTPError as exc:
            if exc.code == 429:
                raise AlexaRateLimited('Alexa returned HTTP 429; retry after a pause.') from None
            raise LiveTestError(f'Alexa returned HTTP {exc.code} during text command.') from None
        except (error.URLError, TimeoutError, OSError):
            raise LiveTestError('Alexa text command failed or timed out.') from None

    def latest_history(self, limit=1):
        headers = {
            'User-Agent': 'AmazonWebView/Amazon Alexa/2.2.651540.0/iOS/18.3.1/iPhone',
            'Accept': 'text/html,application/xhtml+xml',
            'Accept-Language': 'en-US',
            'Cookie': self.cookie_header,
        }
        try:
            with request.urlopen(
                request.Request(self.rvh_url, headers=headers), timeout=self.timeout
            ) as response:
                html = response.read(4 * 1024 * 1024).decode('utf-8', 'replace')
        except (error.URLError, TimeoutError, OSError):
            raise LiveTestError('Could not read Alexa Voice History page.') from None
        match = re.search(
            r'<meta[^>]+name=["\']csrf-token["\'][^>]+content=["\']([^"\']+)',
            html,
        )
        if not match:
            raise LiveTestError('Could not find the Alexa Voice History CSRF token.')
        now = int(time.time() * 1000)
        query = parse.urlencode({
            'startTime': now - 30 * 60 * 1000,
            'endTime': now + 60 * 1000,
            'recordType': 'VOICE_HISTORY',
            'maxRecordSize': limit,
        })
        headers = {
            'User-Agent': 'AmazonWebView/Amazon Alexa/2.2.651540.0/iOS/18.3.1/iPhone',
            'Accept': 'application/json',
            'Accept-Language': 'en-US',
            'Cookie': self.cookie_header,
            'anti-csrftoken-a2z': match.group(1),
            'Content-Type': 'application/json',
            'referer': 'https://www.amazon.com',
        }
        req = request.Request(
            self.rvh_url + '/customer-history-records-v2?' + query,
            data=json.dumps({'previousRequestToken': None}).encode(),
            headers=headers,
            method='POST',
        )
        try:
            with request.urlopen(req, timeout=self.timeout) as response:
                data = json.load(response)
        except (error.URLError, TimeoutError, OSError, ValueError):
            raise LiveTestError('Could not read Alexa Voice History records.') from None
        records = data.get('customerHistoryRecords') or []
        return [normalize_history_record(record) for record in records[:limit]]

    def wait_for_reply(self, text, start_ms, timeout):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            records = self.latest_history(1)
            if records:
                record = records[0]
                utterance = (record.get('utterance') or '').lower()
                if text.lower() in utterance and (record.get('ts') or 0) >= start_ms:
                    return record
            time.sleep(1.2)
        return None

    def send_with_retry(self, text, retries, retry_delay, reply_timeout):
        for attempt in range(retries + 1):
            start_ms = int(time.time() * 1000)
            try:
                status = self.send_text(text)
                reply = self.wait_for_reply(text, start_ms, reply_timeout)
                return {'status': status, 'reply': reply, 'attempts': attempt + 1}
            except AlexaRateLimited:
                if attempt >= retries:
                    raise
                time.sleep(retry_delay)
        raise LiveTestError('Alexa text command failed after retries.')


def read_curtain(ha, spec):
    synthetic = ha.state(spec['synthetic'])
    physical = ha.state(spec['physical'])
    helper = ha.state(spec['helper'])
    position = ha.state(spec['position'])
    guard = ha.state(spec['guard'])
    return {
        'synthetic': {
            'state': synthetic.get('state'),
            'position': synthetic.get('attributes', {}).get('current_position'),
        },
        'physical': {
            'state': physical.get('state'),
            'position': physical.get('attributes', {}).get('current_position'),
            'raw_state': physical.get('attributes', {}).get('raw_state'),
        },
        'helper': helper.get('state'),
        'stored_position': position.get('state'),
        'guard': guard.get('state'),
    }


def baseline_open(ha, spec):
    state = ha.state(spec['synthetic']).get('state')
    if state not in ('open', 'closed'):
        raise LiveTestError(f"{spec['synthetic']} is {state!r}; expected open or closed.")
    return state == 'open'


def wait_for_target(ha, spec, open_bool, timeout):
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        last = read_curtain(ha, spec)
        if curtain_state_matches(last, open_bool):
            return True, last
        time.sleep(1.5)
    return False, last


def hamh_logs_since(kubectl, namespace, deployment, since_time, entity, aggregator):
    command = [
        kubectl, '-n', namespace, 'logs', 'deploy/' + deployment,
        '--since-time=' + since_time,
    ]
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=40)
    except (OSError, subprocess.TimeoutExpired):
        raise LiveTestError('Could not read HAMH logs with kubectl.') from None
    if result.returncode != 0:
        raise LiveTestError('kubectl logs failed for the HAMH deployment.')
    return filter_hamh_logs(result.stdout.splitlines(), entity, aggregator)


def utc_now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat().replace('+00:00', 'Z')


def run_command(ha, alexa, spec, controller, command, open_bool, args):
    before = read_curtain(ha, spec)
    since = utc_now()
    result = {
        'controller': controller,
        'curtain': spec['name'],
        'command': command,
        'expected': 'open' if open_bool else 'closed',
        'before': before,
        'reply': None,
        'http_status': None,
        'logs': [],
        'warnings': [],
    }
    if controller == 'alexa':
        sent = alexa.send_with_retry(
            command, args.alexa_retries, args.alexa_retry_delay, args.reply_timeout
        )
        result['http_status'] = sent['status']
        result['reply'] = sent['reply']
        if not sent['reply']:
            result['warnings'].append('Alexa reply was not found in Voice History.')
    else:
        domain, service, data = google_service_call(
            args.google_method, command, args.google_media_player
        )
        response = ha.service(domain, service, data)
        result['http_status'] = 200
        result['google_response_count'] = len(response) if isinstance(response, list) else 0
    time.sleep(1.0)
    if args.hamh_logs:
        result['logs'] = hamh_logs_since(
            args.kubectl, args.hamh_namespace, args.hamh_deployment,
            since, spec['synthetic'].replace('cover.', ''), spec['aggregator'],
        )
        expected_action = 'cover.open_cover' if open_bool else 'cover.close_cover'
        result['action_seen'] = any(
            'calling action=' + expected_action in line for line in result['logs']
        )
        if not result['action_seen']:
            result['warnings'].append('Expected HAMH action was not found in logs.')
        if any('swapDispatch=true' in line for line in result['logs']):
            result['warnings'].append('HAMH logs show swapDispatch=true.')
    settled, after = wait_for_target(ha, spec, open_bool, args.settle_seconds)
    result['after'] = after
    result['settled'] = settled
    result['ok'] = settled
    return result


def run(args):
    controllers = ['alexa', 'google'] if args.controller == 'both' else [args.controller]
    selected = select_curtains(args.curtain)
    ha = HomeAssistant(args.ha_url, require_env('HA_TOKEN'), args.timeout)

    baselines = {}
    for key in selected:
        spec = CURTAINS[key]
        guard = ha.state(spec['guard']).get('state')
        if guard != 'on':
            raise LiveTestError(
                f"{spec['guard']} is {guard!r}; turn the guard on before the live test."
            )
        baselines[key] = baseline_open(ha, spec)

    if args.dry_run:
        return {
            'mode': 'dry-run',
            'controllers': controllers,
            'curtains': [
                {
                    'key': key,
                    'name': CURTAINS[key]['name'],
                    'baseline': 'open' if baselines[key] else 'closed',
                    'guard': 'on',
                    'planned_commands': {
                        controller: [
                            command_text(CURTAINS[key], not baselines[key]),
                            command_text(CURTAINS[key], baselines[key]),
                        ]
                        for controller in controllers
                    },
                }
                for key in selected
            ],
            'ok': True,
        }

    alexa = None
    if 'alexa' in controllers:
        alexa = AlexaClient(
            args.alexa_cookie_file,
            require_env('ALEXA_ECHO_SERIAL'),
            require_env('ALEXA_ECHO_DEVICE_TYPE'),
            require_env('ALEXA_CUSTOMER_ID'),
            os.environ.get('ALEXA_BASE_URL', 'https://alexa.amazon.com'),
            os.environ.get('ALEXA_RVH_URL', 'https://www.amazon.com/alexa-privacy/apd/rvh'),
            args.timeout,
        )
    if 'google' in controllers and args.google_method == 'media_player':
        if not args.google_media_player:
            raise LiveTestError('GOOGLE_MEDIA_PLAYER is required for the media_player method.')

    results = []
    for controller in controllers:
        for key in selected:
            spec = CURTAINS[key]
            baseline = baselines[key]
            if baseline_open(ha, spec) != baseline:
                raise LiveTestError(
                    f"{spec['synthetic']} baseline changed before the {controller} test."
                )
            target_open = not baseline
            target_command = command_text(spec, target_open)
            restore_command = command_text(spec, baseline)
            try:
                target_result = run_command(
                    ha, alexa, spec, controller, target_command, target_open, args
                )
            except LiveTestError as exc:
                target_result = {
                    'controller': controller,
                    'curtain': spec['name'],
                    'command': target_command,
                    'expected': 'open' if target_open else 'closed',
                    'ok': False,
                    'error': str(exc),
                    'warnings': [],
                }
            results.append(target_result)
            time.sleep(args.pause)
            try:
                restore_result = run_command(
                    ha, alexa, spec, controller, restore_command, baseline, args
                )
            except LiveTestError as exc:
                restore_result = {
                    'controller': controller,
                    'curtain': spec['name'],
                    'command': restore_command,
                    'expected': 'open' if baseline else 'closed',
                    'ok': False,
                    'error': str(exc),
                    'warnings': [],
                }
            results.append(restore_result)
            time.sleep(args.pause)
    return {
        'mode': 'live',
        'controllers': controllers,
        'curtains': selected,
        'results': results,
        'ok': all(item['ok'] for item in results),
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--ha-url', default=os.environ.get('HA_URL'),
                        help='Home Assistant base URL (or HA_URL).')
    parser.add_argument('--alexa-cookie-file', default=os.environ.get('ALEXA_COOKIE_FILE'),
                        help='Alexa Media Player cookies JSON file (or ALEXA_COOKIE_FILE).')
    parser.add_argument('--controller', choices=('alexa', 'google', 'both'), default='both')
    parser.add_argument('--curtain', action='append', choices=tuple(CURTAINS) + ('all',),
                        help='Curtain key or all; repeatable. Default: the four documented curtains.')
    parser.add_argument('--google-method', choices=('sdk', 'media_player'), default='sdk')
    parser.add_argument('--google-media-player', default=os.environ.get('GOOGLE_MEDIA_PLAYER'),
                        help='Google Home media_player entity for the media_player method.')
    parser.add_argument('--hamh-logs', action='store_true',
                        help='Capture filtered HAMH logs with kubectl for each command.')
    parser.add_argument('--hamh-namespace', default=os.environ.get('HAMH_NAMESPACE', 'ha-infra'))
    parser.add_argument('--hamh-deployment',
                        default=os.environ.get('HAMH_DEPLOYMENT', 'home-assistant-matter-hub'))
    parser.add_argument('--kubectl', default=os.environ.get('KUBECTL', 'kubectl'))
    parser.add_argument('--dry-run', action='store_true',
                        help='Read baseline states and print the plan without sending commands.')
    parser.add_argument('--timeout', type=float, default=45,
                        help='Timeout per HTTP request in seconds (default 45).')
    parser.add_argument('--settle-seconds', type=float, default=20,
                        help='Timeout for synthetic and physical state verification (default 20).')
    parser.add_argument('--reply-timeout', type=float, default=12,
                        help='Timeout for the Alexa Voice History reply (default 12).')
    parser.add_argument('--pause', type=float, default=2,
                        help='Pause between commands in seconds (default 2).')
    parser.add_argument('--alexa-retries', type=int, default=3,
                        help='Retries after Alexa HTTP 429 (default 3).')
    parser.add_argument('--alexa-retry-delay', type=float, default=25,
                        help='Delay after Alexa HTTP 429 in seconds (default 25).')
    args = parser.parse_args(argv)
    if not args.ha_url:
        parser.error('--ha-url or HA_URL is required')
    if (not args.dry_run
            and 'alexa' in (['alexa', 'google'] if args.controller == 'both' else [args.controller])):
        if not args.alexa_cookie_file:
            parser.error('--alexa-cookie-file or ALEXA_COOKIE_FILE is required for Alexa')
    if not 0 < args.timeout <= 120:
        parser.error('--timeout must be in (0, 120]')
    if not 0 < args.settle_seconds <= 120:
        parser.error('--settle-seconds must be in (0, 120]')
    if not 0 < args.reply_timeout <= 60:
        parser.error('--reply-timeout must be in (0, 60]')
    if args.pause < 0 or args.alexa_retries < 0 or args.alexa_retry_delay < 0:
        parser.error('--pause, --alexa-retries and --alexa-retry-delay must be non-negative')
    try:
        result = run(args)
        print(json.dumps(result, indent=2))
        return 0 if result['ok'] else 1
    except LiveTestError as exc:
        print(str(exc), file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
