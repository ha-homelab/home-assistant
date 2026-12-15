# LG laundry notifications

`config/packages/lg_laundry_notifications.yaml` adds four informational
notifications for the LG washer and dryer. All are read-only: they never start,
pause or stop an appliance.

## Cycle finished

The smartthinq_sensors integration reports completion through
`binary_sensor.washer_wash_completed` and `binary_sensor.dryer_dry_completed`.
The rule fires only on a known `off` to `on` edge. A restart, a cloud reconnect
or an attribute update cannot replay an old completion, and recovery from
`unknown` or `unavailable` directly into `on` is not a completion.

The message is **Laundry: Washing finished** or **Laundry: Drying finished**.
The text carries what the integration still knows at that moment:

> The washer cycle finished at 21:40. Program: Cotton.

The finish time comes from the `end_time` attribute of `sensor.washer` /
`sensor.dryer`; the program comes from `sensor.<machine>_current_course`, then
from the `current_course` attribute. When the integration has already reset a
value, that part is left out and the text falls back to plain **The washer
cycle finished.**

## LG cloud stopped updating

The minutes-left sensors in `lg_laundry_remaining_minutes.yaml` set the `stale`
attribute only while the machine runs and the LG cloud has sent no new value for
longer than the remaining cycle could last. The rule fires on the `false` to
`true` edge of that attribute and sends **Laundry: LG cloud stopped updating**
with the measured cloud age, for example:

> The washer cycle is running, but the LG cloud sent no new value for 42 minutes.
> The minutes left may be wrong.

Repeated attribute updates with `stale` still true do not send again. A later
`false` to `true` edge is a new silence period. An idle machine never reports
stale, so the rule stays quiet between cycles.

## Appliance error

`binary_sensor.washer_error_state` and `binary_sensor.dryer_error_state` report
a stopped appliance. The rule fires on a known `off` to `on` edge only, so a
restart or a cloud reconnect cannot replay an old error. The text from
`sensor.<machine>_error_message` is added when the integration has one.

> Laundry: Washer error — The washer stopped with an error: LE. Check the
> appliance before the load sits.

## LG cloud silent while idle

A working LG path rewrites the value, and with it `cloud_age_min`, on every
300 s poll, so a frozen value on an idle machine means the cloud path broke,
for example an expired LG token. Measured on the live instance: while the path
worked the age stayed near one minute; after a Home Assistant restart the value
froze and the age grew past eight hours with no error in the log. Without this
rule the failure stays silent until a cycle never reports.

The signal is `binary_sensor.lg_laundry_cloud_down`, which is `on` when an idle
machine carries a value older than 240 minutes. It is a state, not an edge, so
a restart that begins with an already frozen value still reports. The rule
checks it at :00 and :30 and uses its own `last_triggered` to keep one
message per six hours of silence; keep the automation alias, because that
condition reads the entity id derived from it. A test fails when the alias and
the condition drift apart:

> Laundry: LG cloud is silent — The LG cloud sent no new data about the washer
> and dryer for 8.7 hours while idle. Cycle notifications may stop arriving.

A running machine is left to the stale rule above, which has a cycle-aware
limit. The two rules therefore never report the same silence.

A machine switched off at the wall is close to this case: if the cloud stops
writing for it, the alert fires too. The threshold is deliberately high (four
hours) so a short outage stays quiet.

The check is a time trigger, so it is scheduled from the clock: loading or
reloading the automations sends nothing. A test loads the package, turns the
signal on and reloads the automations, then asserts that no message left.

`last_triggered` comes from the restored state, so a message is remembered for
six hours, also across a restart. After a restart that has no restored value,
the rule reports at the next full or half hour, not at startup.

## Delivery

Both rules call `script.notify_optional` once with `html5.send_message` and
`entity_id: notify.chrome`. The shared router creates exactly one Vitaly iPhone
Air copy (`notify.mobile_app_als_iphone_89310`) and no other destination. The
household mute `input_boolean.notifications_off` must be `off`; an unknown or
unavailable mute blocks delivery. There is no time-of-day restriction and no
critical-alert override.

These are cloud messages, not safety alarms. A cycle that finishes while Home
Assistant or the LG cloud is offline can be missed, and the stale alert depends
on the same cloud path.

## Dashboard card

Main dashboards are managed in the Home Assistant UI, so this package ships no
card. A minimal laundry card:

```yaml
- type: entities
  title: Laundry
  entities:
    - entity: sensor.washer_minutes_left
      name: Washer minutes left
    - entity: sensor.washer_finish_at
      name: Washer finish
    - entity: sensor.dryer_minutes_left
      name: Dryer minutes left
    - entity: sensor.dryer_finish_at
      name: Dryer finish
    - entity: binary_sensor.washer_wash_completed
    - entity: binary_sensor.dryer_dry_completed
```

`sensor.washer_minutes_left` and `sensor.dryer_minutes_left` carry `stale`,
`cloud_age_min`, `cloud_minutes` and `run_state` as attributes, so a Markdown
card can show a warning when `stale` is true.

## Proving the countdown

`tools/lg_laundry_watch.py` samples the sensors read-only (only
`GET /api/states`) and reports, per machine, how the value moved:

```sh
HOMEASSISTANT_URL=http://homeassistant.local:8123 HOMEASSISTANT_TOKEN=... \
  tools/lg_laundry_watch.py --interval 60 --out cycle.csv
```

Run it during a real cycle. `countdown confirmed` means the value only dropped
while the machine ran, never rose, and so the local tick-down between the 300 s
polls is real. The tool cannot start, pause or stop an appliance.

## Validation and deployment

Run the repository validator and `tests/test_lg_laundry_notifications.py` in the
installed Home Assistant version. The isolated test loads the shipped package,
the shared router and the notification availability script, with notification
providers mocked. It must not contact the LG cloud or operate an appliance.

Deploy the package file and reload automations during an idle window; a full
restart is not required. Confirm both automations are enabled and that existing
identities and enabled states are unchanged. Real delivery is confirmed on the
next ordinary cycle, not by starting an appliance for a test.

Rollback: disable the two automations, or remove only this package file and
reload automations. No integration, helper, credential or appliance setting is
changed.
