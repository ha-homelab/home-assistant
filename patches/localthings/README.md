# LocalThings refrigerator setpoint hotfix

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

The working contract is to send the matching compartment's item with all of its
cached fields, changing only `x.com.samsung.da.desired`. The other compartment
is omitted so a stale cached `desired` value is not echoed back.

## What the patch changes

- `_temperatures_item_write()` accepts the current vendor rep, finds the
  matching item by `x.com.samsung.da.id`, merges the new `desired` value with
  `common.merge_items_field`, and sends that one complete item.
- `_temp_setpoint_write()` passes `resources["/temperatures/vs/0"]` to that
  helper, and `_temp_item_write()` passes its cached rep at the second call
  site. When the cached rep has no matching item, the previous single partial
  item remains as a compatibility fallback.

This matches the final approach in
[PR #1114](https://github.com/mbillow/localthings/pull/1114).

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
