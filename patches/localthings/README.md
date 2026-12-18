# LocalThings refrigerator setpoint RMW hotfix

This directory preserves the difference between unmodified LocalThings `0.42.0`
and the local hotfix for the Family Hub `25K_REF_LCD_FHUB10.0` refrigerator
setpoint write.

- [Unified diff](0.42.0-fridge-setpoint-rmw.patch): portable `a/` / `b/` change
  to `custom_components/localthings/registry/capabilities/fridge.py`.
- [Baseline metadata](baseline.json): upstream commit, source hashes and
  deployed path.
- Upstream report: <https://github.com/mbillow/localthings/issues/1113>.
- Upstream pull request: <https://github.com/mbillow/localthings/pull/1114>.

## Problem

LocalThings `0.42.0` sends a single partial item to `/temperatures/vs/0`:

```json
{"x.com.samsung.da.items":[{"x.com.samsung.da.id":"1","x.com.samsung.da.desired":"3"}]}
```

The `25K_REF_LCD_FHUB10.0` on firmware `20251031.075639` rejects that payload
with CoAP `4.00`. Direct OCF writes to `/temperature/desired/cooler/0` are
accepted with `2.04` but do not change the setpoint (`held: false`).

The working contract is a read-modify-write of the complete
`/temperatures/vs/0` `x.com.samsung.da.items` array. Keep every item and all
fields, change only the matching item's `x.com.samsung.da.desired`, and send
the full array.

## What the patch changes

- `_temperatures_item_write()` accepts the current vendor rep when available,
  updates the matching item in place and sends the complete `items` array.
- `_temp_setpoint_write()` passes `resources["/temperatures/vs/0"]` to that
  helper. When no vendor rep is available, the previous partial write remains
  as a compatibility fallback.
- Existing item fields (`current`, `minimum`, `maximum`, `unit`) and the other
  compartment's item are preserved.

## Live verification

On 2026-12-18, after deploying the patched `fridge.py` to the Home Assistant
container and restarting Home Assistant:

- `number.set_value` on `number.samsung_refrigerator_25k_ref_lcd_fhub10_0_fridge_setpoint` to `3` returned HTTP `200`; HA state became `3.0 °C`; live `/temperatures/vs/0` showed item `1` desired `"3"`; freezer stayed `-15 °C`.
- `number.set_value` back to `2` returned HTTP `200`; HA state became `2.0 °C`; live `/temperatures/vs/0` showed item `1` desired `"2"`; freezer stayed `-15 °C`.
- No LocalThings error was logged.

The upstream issue is still open. Remove this local hotfix after a release that
contains the equivalent fix.

## Apply and roll back

Use this patch only with LocalThings `0.42.0`. From `/config` in the Home
Assistant container, back up
`custom_components/localthings/registry/capabilities/fridge.py`, then apply
the diff with `patch -p1`. To roll back, apply it with `patch -R -p1` or restore
the backup. A Marketplace update can replace the file; check `baseline.json`
hashes before applying it again.
