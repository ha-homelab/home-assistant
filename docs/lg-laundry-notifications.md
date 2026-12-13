# LG laundry notifications

`config/packages/lg_laundry_notifications.yaml` adds two informational
notifications for the LG washer and dryer. Both are read-only: they never start,
pause or stop an appliance.

## Cycle finished

The smartthinq_sensors integration reports completion through
`binary_sensor.washer_wash_completed` and `binary_sensor.dryer_dry_completed`.
The rule fires only on a known `off` to `on` edge. A restart, a cloud reconnect
or an attribute update cannot replay an old completion, and recovery from
`unknown` or `unavailable` directly into `on` is not a completion.

The message is **Laundry: Washing finished** with **The washer cycle finished.**
or **Laundry: Drying finished** with **The dryer cycle finished.**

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
