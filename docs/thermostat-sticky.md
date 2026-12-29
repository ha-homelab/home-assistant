# Thermostat Sticky: pause automatic heating setpoint changes

`input_boolean.thermostat_sticky` pauses both automatic climate rules for
`climate.thermostat_2` (Hallway · Nest). While Thermostat Sticky is anything
other than explicitly `off`, the rules leave the current setpoint alone. Missing,
`unknown` and `unavailable` helper states also block the commands. Manual
thermostat changes through Home Assistant, the Nest app or the device remain
available.

## Covered rules

- Rule 115 (`automation.thermostat_temperature_control`) lowers a setpoint above
  19°C that stays unchanged for six minutes to 17°C. It runs only while
  `input_boolean.thermostat_sticky` is `off`.
- Rule 116 (`automation.decrease_thermostat_temperature_gradually`) lowers the
  setpoint by 1°C after five minutes of active heating, keeps its five-minute
  cooldown and sends its notification. It also requires
  `input_boolean.thermostat_sticky` to be `off`.

Triggers, timing, targets, setpoint values, execution mode and stored traces are
unchanged. The dashboard Home view shows the Thermostat Sticky row directly
below the Nest climate card.

## Verification and deployment

`tests/test_thermostat_sticky.py` loads the real YAML in Home Assistant's
automation runtime with mocked climate and notification services. It checks that
`on`, `unknown`, `unavailable` and a missing helper block both setpoint commands,
and that `off` allows them again. The dashboard layout is not exercised by that
test.

Update the live `/config/input_boolean.yaml` and both automation files, validate
the complete Home Assistant configuration, then reload `input_boolean` and
`automation` only when their active actions are idle. No Home Assistant restart
or device reset is required.
