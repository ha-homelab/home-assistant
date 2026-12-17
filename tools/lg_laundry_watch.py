#!/usr/bin/env python3
"""Sample the LG laundry sensors and show whether the minutes count down.

The sensors behind sensor.washer_minutes_left and sensor.dryer_minutes_left tick
down between the 300 s cloud polls. This tool only calls GET /api/states, so it
cannot start, pause or stop an appliance. Run it when a cycle starts and let it
run; at the end it says, per machine, how the value moved.

Example:
    HOMEASSISTANT_URL=http://homeassistant.local:8123 HOMEASSISTANT_TOKEN=... \\
        tools/lg_laundry_watch.py --interval 60 --out cycle.csv

The URL and the token come from the environment only, so the token never shows
up in the process list, and a copy-pasted command cannot point the tool at
another host.

Columns in the CSV: timestamp, machine, minutes_left, cloud_minutes,
cloud_age_min, run_state, stale, remaining_time.
"""

import argparse
import csv
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

MACHINES = ('washer', 'dryer')
NOT_RUNNING = {'Standby', 'End', 'Paused', 'Error', 'Off', '-', 'Unknown',
               'unknown', 'unavailable', 'none', ''}
COLUMNS = ('timestamp', 'machine', 'minutes_left', 'cloud_minutes',
           'cloud_age_min', 'run_state', 'stale', 'remaining_time')


def as_int(value):
    if isinstance(value, bool) or value is None:
        return None
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


def as_float(value):
    if isinstance(value, bool) or value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def as_bool(value):
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() == 'true'
    return None


def parse_states(states, machines=MACHINES):
    """Return one row per machine from a /api/states export."""
    if not isinstance(states, list):
        raise ValueError('Expected a JSON list from the Home Assistant states API')
    by_id = {}
    for state in states:
        if not isinstance(state, dict) or not isinstance(state.get('entity_id'), str):
            raise ValueError('State export contains an invalid entity record')
        by_id[state['entity_id']] = state
    rows = []
    for machine in machines:
        entity_id = f'sensor.{machine}_minutes_left'
        state = by_id.get(entity_id)
        if state is None:
            raise ValueError(f'Missing {entity_id} in the state export')
        attributes = state.get('attributes')
        if not isinstance(attributes, dict):
            raise ValueError(f'{entity_id} has no attributes')
        raw = by_id.get(f'sensor.{machine}_remaining_time', {})
        rows.append({
            'machine': machine,
            'minutes_left': as_int(state.get('state')),
            'cloud_minutes': as_int(attributes.get('cloud_minutes')),
            'cloud_age_min': as_float(attributes.get('cloud_age_min')),
            'run_state': attributes.get('run_state'),
            'stale': as_bool(attributes.get('stale')),
            'remaining_time': raw.get('state'),
        })
    return rows


def summarize(samples, machines=MACHINES):
    """Describe how each machine's minutes left moved across the samples."""
    summary = {}
    for machine in machines:
        seen = [row for _, rows in samples for row in rows if row['machine'] == machine]
        values = [row['minutes_left'] for row in seen if row['minutes_left'] is not None]
        drops = 0
        rises = 0
        rises_while_running = 0
        previous = None
        for row in seen:
            current = row['minutes_left']
            if current is None:
                continue
            if previous is not None and current != previous:
                if current < previous:
                    drops += 1
                else:
                    rises += 1
                    if str(row['run_state']) not in NOT_RUNNING:
                        rises_while_running += 1
            previous = current
        running = [row for row in seen if str(row['run_state']) not in NOT_RUNNING]
        confirmed = bool(values) and drops > 0 and rises_while_running == 0
        summary[machine] = {
            'samples': len(seen),
            'running_samples': len(running),
            'first': values[0] if values else None,
            'last': values[-1] if values else None,
            'drops': drops,
            'rises': rises,
            'rises_while_running': rises_while_running,
            'stale_samples': sum(1 for row in seen if row['stale'] is True),
            'verdict': 'countdown confirmed' if confirmed else 'countdown not confirmed',
        }
    return summary


def format_summary(summary):
    lines = []
    for machine, stats in summary.items():
        lines.append(
            f'{machine}: {stats["samples"]} samples ({stats["running_samples"]} running), '
            f'{stats["first"]} -> {stats["last"]} min, drops={stats["drops"]}, '
            f'rises={stats["rises"]} (while running={stats["rises_while_running"]}), '
            f'stale={stats["stale_samples"]} -> {stats["verdict"]}')
    return '\n'.join(lines)


def api_url(environ):
    """Return the states URL, or raise ValueError for a missing or odd base URL."""
    base = (environ.get('HOMEASSISTANT_URL') or '').strip()
    if not base:
        raise ValueError('Set HOMEASSISTANT_URL')
    parts = urllib.parse.urlsplit(base)
    if parts.scheme not in ('http', 'https') or not parts.hostname:
        raise ValueError('HOMEASSISTANT_URL must be an http or https URL')
    if parts.username or parts.password:
        raise ValueError('HOMEASSISTANT_URL must not carry credentials')
    return base.rstrip('/') + '/api/states'


def fetch_states(url, token, timeout=30):
    request = urllib.request.Request(
        url,
        headers={'Authorization': f'Bearer {token}'})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode('utf-8'))


def write_row(writer, timestamp, rows):
    for row in rows:
        writer.writerow({**{column: row.get(column) for column in COLUMNS},
                         'timestamp': timestamp})


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--interval', type=float, default=60.0,
                        help='Seconds between samples (default: 60)')
    parser.add_argument('--duration', type=float, default=0.0,
                        help='Stop after this many seconds; 0 runs until Ctrl-C')
    parser.add_argument('--out', type=Path, help='Write every sample to this CSV file')
    args = parser.parse_args()
    token = (os.environ.get('HOMEASSISTANT_TOKEN') or '').strip()
    if not token:
        return parser.error('Set HOMEASSISTANT_TOKEN')
    try:
        url = api_url(os.environ)
    except ValueError as error:
        return parser.error(str(error))

    samples = []
    stream = args.out.open('w', newline='') if args.out else None
    writer = csv.DictWriter(stream, fieldnames=COLUMNS) if stream else None
    if writer:
        writer.writeheader()
    started = time.monotonic()
    try:
        while True:
            try:
                rows = parse_states(fetch_states(url, token))
            except (urllib.error.URLError, ValueError, json.JSONDecodeError) as error:
                print(f'sample failed: {error}', file=sys.stderr)
            else:
                timestamp = datetime.now(timezone.utc).isoformat(timespec='seconds')
                samples.append((timestamp, rows))
                if writer:
                    write_row(writer, timestamp, rows)
                    stream.flush()
                print(' '.join(
                    f'{row["machine"]}={row["minutes_left"]}min'
                    f'(state={row["run_state"]},age={row["cloud_age_min"]},stale={row["stale"]})'
                    for row in rows))
            if args.duration and time.monotonic() - started >= args.duration:
                break
            time.sleep(args.interval)
    except KeyboardInterrupt:
        print('stopped by user', file=sys.stderr)
    finally:
        if stream:
            stream.close()
    print(format_summary(summarize(samples)))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
