# LocalTuya position and reconnect hotfix

This directory preserves the exact difference between unmodified LocalTuya
2026.10.0 and the hotfix for missing or false cover positions. HACS can replace
the installed Python files during an update. Use this kit to recover the
**behavior** on the installed version; do not replace a newer integration with
an old complete file.

- [Unified diff](2026.10.0-localtuya-reconnect-position.patch): changes to
  `cover.py`, `entity.py` and `coordinator.py` with portable `a/` / `b/` paths.
- [Baseline metadata](baseline.json): upstream repository, tag `2026.10.0`,
  commit, source paths, original and patched SHA256 values.
- [Generator](../../tools/patch_localtuya_cover.py): reproduces the installed
  hotfix from a compatible unmodified component directory, writing separate
  output files.
- [Behavior regressions](../../tests/test_localtuya_cover_patch.py): exercise
  the actual cover class and entity reconnect handler with mocked HA and
  transport dependencies.
- [Patch round-trip regression](../../tests/test_localtuya_cover_patch_artifact.py):
  applies and reverses this diff, and verifies it matches the generator and hashes.

The older `2026.7.0-cover-missing-position.patch` is kept as a historical
artifact for the first missing-position incident. The current kit targets the
installed `2026.10.0` release.

## Original behavior and failures

The office motor uses local Tuya protocol 3.4. DP1 is the command state, DP2 is
the requested target, and DP3 is the measured position. A valid local status
packet may contain only `{"1":"open"}`. In the original implementation, an
inverted cover immediately evaluates `100 - curr_pos`, even when DP3 was absent
and `curr_pos` is `None`. The callback raises `TypeError`, preventing normal
entity updates despite a responding motor.

Kitchen and Mishka curtains showed a false `50%` after reconnect. LocalTuya had
two independent causes:

1. `cover.py` synthesized `curr_pos = 50` when a boolean/string position arrived
   while the command state changed (the fallback branch). A moving report is not
   a midpoint measurement.
2. `coordinator.py` merged fresh connection status into the previous device
   cache, and `entity.py` merged dispatches into the previous entity cache. When
   the reconnect packet omitted DP102, the old cached position DP survived and
   was treated as a new measurement.

Substituting DP2 or zero for absent DP3 would hide the exception but fabricate a
measurement. The invariant is: **unknown position is not closed, a requested
target is not an observation, a partial packet must not erase a real
observation, and a stale cached position must not survive reconnect.**

## What each change does and why

1. **`cover.py` constructor:** initialize measured absolute position to `None`
   only for `MODE_SET_POSITION` with a configured actual-position DP. Avoids
   claiming 0% closed before the first measurement. Timed covers keep their
   existing initialization.

2. **`cover.py` constructor:** initialize `_set_new_position` to `None`. The
   original `int | None` creates a Python union-type object, not an empty target.

3. **`cover.py` `_current_state`:** compare target and actual only when actual is
   known. Existing within-five-point completion logic is unchanged.

4. **`cover.py` `is_closed`:** return `None` for an unknown position.

5. **`cover.py` `status_updated`:** remove the synthetic `50` fallback. A moving
   boolean/string report keeps the last observed position during normal live
   updates. A stopped closed/open boolean/string report still maps to 0/100.
   Numeric measurements are validated in `[0, 100]` before inversion and storage;
   missing, invalid, NaN and infinite values leave the last measurement untouched
   during normal updates. On reconnect (`self._device.is_connecting`), the fresh
   packet replaces the previous-session state and clears the cached measured
   position, action and target if the packet has no valid measured position.
   Timed covers keep their original previous-state comparison. Missing DP3 is
   never replaced by the target DP.

6. **`cover.py` `update_state`:** accept an absolute target without a known
   starting position. `async_set_cover_position` still sends the normal target
   with inversion. Bookkeeping skips direction arithmetic if actual position is
   unknown, sends no extra Stop command, and does not claim measured motion.

7. **`coordinator.py` `_make_connection`:** clear the old device `_status` cache
   before dispatching the initial connection status. Fresh connection status
   cannot resurrect a stale position DP from the previous session.

8. **`entity.py` `_update_handler`:** when `self._device.is_connecting` is true,
   replace the entity `_status` cache with the fresh dispatch instead of merging
   it. An empty reconnect dispatch still calls `status_updated()` so the cover
   clears its stale position and action. Incremental live updates still merge
   normally. This removes stale cached DPs even after a short reconnect that
   happens before delayed unavailability.

9. **`cover.py` `status_updated` and `update_state`:** a reported stop command
   clears a stale moving state and target, because a motor may ignore an
   absolute target while the position stays at a placeholder. A moving state
   that receives no position update also resets to stopped after 60 seconds.
   This keeps the close/open buttons available when the motor never reports
   progress.

The leading version marker in each file identifies the hotfix. It is not a
substitute for comparing the full files or checking checksums.

## Reproduce the installed version

Run from this configuration repository with Python 3.10+ and Git. The commands
below create a temporary working directory; they do not contact a curtain or
modify Home Assistant.

```bash
localtuya_work=$(mktemp -d)
mkdir -p "$localtuya_work/source" "$localtuya_work/patched"
base="https://raw.githubusercontent.com/xZetsubou/hass-localtuya/7f3be1999f581863ffa984e86ed359857f8bcab1/custom_components/localtuya"
for file in cover.py entity.py coordinator.py; do
  curl --fail --location --retry 2 --max-time 30 \
    "$base/$file" --output "$localtuya_work/source/$file"
done
printf '%s  %s\n' \
  e5a0f563de34a0252cd2f732f264deab9f6e9c9dc5d32fbf9ee4e34545424af9 "$localtuya_work/source/cover.py" \
  0d8dd10ed6bae58d5a8d0ff693dba93c8b79f0eb3dd9dfdf69a0d6130f19784b "$localtuya_work/source/entity.py" \
  da2b6bac4ea47a168e32fb1093afca69454fce34958e1eb2dc2a62f8929b8585 "$localtuya_work/source/coordinator.py" \
  | sha256sum --check

LOCAL_TUYA_COVER_SOURCE="$localtuya_work/source/cover.py" \
  python3 -m unittest discover -s tests -p 'test_localtuya_cover_patch*.py' -v

python3 tools/patch_localtuya_cover.py \
  "$localtuya_work/source" "$localtuya_work/patched"
```

The artifact regression verifies the original hashes before applying the patch,
then checks all installed output hashes and exact reversal to the originals.
The generator alone checks expected source fragments, **not the entire upstream
version**. A successful generation or `git apply --check` on another version is
not evidence that it is compatible.

## Port the logic after a HACS update

1. Save the newly installed unmodified `cover.py`, `entity.py`,
   `coordinator.py` and `manifest.json` outside `custom_components/localtuya`,
   plus the current HA configuration backup. Record the HACS version, upstream
   commit and file SHA256 values. Preserve that **new-version original** for
   rollback.

2. Compare the pinned original and this diff with the new upstream files.
   Inspect the constructor, position storage, state/closed properties, packet
   handling, `_update_handler` cache behavior and `_make_connection` status
   dispatch. If upstream already handles these cases correctly, test it without
   adding the old patch.

3. If a bug remains, implement the eight behavioral requirements above on a copy
   of the **new** files. Keep new APIs, command transport, features and upstream
   fixes. Do not replace the whole integration with old files.

4. Test that candidate directly without running the old generator:

   ```bash
   LOCAL_TUYA_COVER_SOURCE=/private/new/cover.py \
   LOCAL_TUYA_COVER_CANDIDATE=/private/new/cover.ported.py \
     python3 -m unittest discover -s tests -p test_localtuya_cover_patch.py -v
   python3 -m py_compile /private/new/cover.ported.py
   ```

   For a new supported release, add a newly named diff and baseline metadata;
   retain this historical pair. Update the generator, pinned-source CI download
   and checksums, and artifact regression together.

5. Back up the deployed files, install the reviewed outputs atomically, run HA
   configuration validation, and restart once when no automation/script, update
   or backup is running. Verify that command-only packets load without
   exceptions, unknown stays unknown, partial packets retain the last
   measurement, reconnect does not reuse a stale position, and a newly reported
   position updates normally. Rollback restores the saved originals and
   restarts HA.

## Related logic that must remain consistent

- [Office template](../../config/covers.yaml), `office_curtains_r`: a valid
  `raw_state` from an active, non-restored motor keeps commands available even
  without a percentage. Missing actual position renders `none`; actual values
  retain the existing `100 - actual` transformation.
- [Curtain voice controls](../../config/packages/curtain_voice_controls.yaml):
  guard-aware synthetic covers persist the last trusted position, ignore
  unavailable and reconnect-50 readings, and calibrate Kitchen endpoints.
- Device mappings remain in LocalTuya runtime configuration. Office uses command
  DP1, actual DP3, target DP2, inverted positioning, and no stop-switch DP3.
  Kitchen uses command DP101, actual DP102, target DP104 and inverted positioning.
  These are device-specific observations, not defaults to impose on other motors.
  HACS normally replaces integration code rather than these mappings.

No full third-party source, local keys, cloud credentials or runtime storage is
included in this kit. Nothing here automatically patches future HACS releases.
