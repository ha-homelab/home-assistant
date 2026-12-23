# LocalTuya cover position and reconnect hotfix

The [recovery kit](../patches/localtuya/README.md) contains the exact original-to-
installed diff, baseline hashes, a change-by-change explanation, and instructions
for testing and porting the behavior after a HACS update.

The office motor can return only `{"1":"open"}` over its working local Tuya
3.4 connection. LocalTuya 2026.10.0 attempts to invert the absent actual-position
DP3 with `100 - None`. Its state callback raises `TypeError`, leaving the cover
unavailable even though the device is connected. The configured local key matches
the current Tuya device key. DP2 is the requested target, not an observation.
Kitchen and Mishka curtains also showed a false `50%` after reconnect: the cover
fallback branch synthesized 50 for a moving boolean/string report, and the
device/entity status caches kept a stale position DP when the reconnect packet
omitted it. Both causes are removed by the 2026.10.0 hotfix.

`tools/patch_localtuya_cover.py` creates patched copies of `cover.py`,
`entity.py` and `coordinator.py`. It preserves the last observed position on
partial/invalid packets, starts absolute-position covers with an unknown
position, removes the synthetic 50 fallback, and replaces stale status caches on
reconnect. It handles absolute commands without inventing a starting position or
motion direction. Timed covers keep their existing initialization. No device
IDs, keys or HACS source are stored in this repository.

## Reproduce and validate

The supported upstream source is tag `2026.10.0`, commit
`7f3be1999f581863ffa984e86ed359857f8bcab1`. The tested SHA256 values are:

- `cover.py`: `e5a0f563de34a0252cd2f732f264deab9f6e9c9dc5d32fbf9ee4e34545424af9`
- `entity.py`: `0d8dd10ed6bae58d5a8d0ff693dba93c8b79f0eb3dd9dfdf69a0d6130f19784b`
- `coordinator.py`: `da2b6bac4ea47a168e32fb1093afca69454fce34958e1eb2dc2a62f8929b8585`

CI downloads those exact sources and verifies their checksums before testing
the patched classes and reconnect handler with mocked HA/device dependencies.
The tests do not contact HA or issue physical commands.

```bash
python tools/patch_localtuya_cover.py /private/localtuya /private/localtuya.patched
LOCAL_TUYA_COVER_SOURCE=/private/localtuya/cover.py \
  python -m unittest discover -s tests -p 'test_localtuya_cover_patch*.py' -v
```

Before deployment, retain the installed files as a backup and verify they still
match the tested inputs. Compile the outputs, replace only `cover.py`,
`entity.py` and `coordinator.py` in `/config/custom_components/localtuya`
atomically, and restart HA once when no automation/script, update or backup is
running. Rollback restores the backed-up files followed by the same restart. Do
not edit `.storage` or local keys.

This is a local HACS hotfix. A LocalTuya update can replace it. Inspect the new
upstream version before reapplying; the tool refuses unexpected source patterns.
The patch should be removed once the equivalent fix is present upstream.

## Live deployment, 2026-12-17

- Backup of the unmodified 2026.10.0 files:
  `/config/backups/localtuya_cover/20261217T211311Z/`.
- Deployed patched hashes match `patches/localtuya/baseline.json`.

## Hotfix v3, 2026-12-23

The Mishka motors ignored absolute DP104 targets and kept reporting 50 while
LocalTuya stayed in `closing`/`opening`, which disabled the opposite direction
button in the dashboard. The v3 patch clears a moving state when the device
reports `stop` and resets an unconfirmed moving state after 60 seconds. It also
replaces the v2 marker in the generator, diff and baseline hashes.

## Historical live verification, 2026-09-23 local time (v1, superseded)

- Old v1 installed output SHA256:
  `0849c2c0d2e78dd1a1778c44d9396d54040721a428fea899c3a1e6b0f15eea46`.
- Backup: `/config/backups/localtuya_cover/20260924T040730Z/cover.py`.
- After restart, the office entity loads with position `unknown` rather than
  failing as unavailable. A HA `cover.stop_cover` call was acknowledged by the
  motor's local `raw_state` changing from `open` to `stop`.
- Status queries, explicit DP queries and an update request still returned no
  actual position. No percentage is claimed as measured and no open/close or
  percentage movement was requested. The floorplan's office wrapper remains
  unavailable until a real percentage is received; physical direction and
  calibration require follow-up with the user.
- The user subsequently confirmed the office curtain is physically **fully
  closed** and explicitly prohibited opening it at night. No further motion
  commands are authorized for this test. The reported cloud DP3 value of zero
  agrees with that physical observation, but the local connection still supplies
  no DP3. Do not substitute the cloud target DP2 (53) for its actual position.
- Kitchen guard 1 retains its DHCP address and matches its cloud local key,
  but TCP 6668 remains in SYN_SENT even from the home router and Tuya reports
  it offline. It needs device/network recovery; no mapping change can establish
  a missing connection. Other curtain motors retain their existing mappings.

## Daytime follow-up, 2026-09-24

The user enabled the guards and explicitly authorized office movement after the
room became free. Kitchen connectivity recovered: a 50% target produced measured
97 → 86 → 69 → 57 → 49%, and the user confirmed partial closure.

The first office 25% attempt ended at a measured 0%; the user confirmed fully
closed. An ordinary Open command then produced DP3=100. A subsequent 50% command
was acknowledged as DP2=50 and completed with DP3=51 over the local connection.
The user confirmed that final partial opening physically: the office curtain is
approximately halfway open. After the HA restart, the map retained and displayed
the kitchen's 49% and office's 51%. These observations do not establish that every
motor's percentage direction is calibrated.

The office template now stays available when its active LocalTuya source reports a
valid command state without a percentage. Its position remains `none` until an
actual measurement arrives, rather than converting a missing value into an endpoint.
Restored and disconnected sources remain unavailable. A HA-runtime regression
renders the real templates for unknown, observed, restored and disconnected states.
Deploy `config/covers.yaml` to the existing template include and reload template
entities, or restart once alongside the floorplan update. Back up the old include
first; restoring it and reloading templates rolls back this template change.

See the [subsequent physical commissioning log](curtain-live-verification-2026-09-24.md)
for all-motor checks, corrected rear-bedroom inversion settings, and the real
power-cycle result. A completed reconnect countdown did not by itself restore
reliable office percentage control.
