# Household voice control through the existing Matter bridge

The existing **RiDDiX Home Assistant Matter Hub (HAMH)** exports selected Home
Assistant entities to its already paired controllers. This is separate from
Home Assistant's Matter integration and Matter Server, which import devices
into HA. No new bridge or controller fabric is needed to publish another light.

## Porch names and controls

The current controls are:

- `light.porch_two` → **Porch Light 2**, the remaining front-porch fixture
- `light.porch_light` → **Porch Light**, the helper group
- `light.backdoor_porch` → **Backdoor Porch Light**, the backdoor lamp

The group is a persistent HA UI helper, entry `01M5KDM0VX6RXZYRN83HX36VMJ`, with
`hide_members: false` and `all: false`. It was created once through the group
configuration flow. Preserve the existing helper and its entity ID; do not
recreate it during every YAML deployment. On an installation where it is missing,
create a Light Group helper and confirm its entity ID before applying the exposure
manifest. The publisher deliberately fails if a manifest entity is absent from the
bridge's filter preview.

On 2026-11-22 the group lost its second member: `light.porch_one` became
`light.backdoor_porch` when the owner moved that bulb to the backdoor fixture. The
helper now stores `["light.porch_two"]` only and stays `unavailable` while that
socket is empty. Removing the stale member mattered: a helper that still names a
deleted entity never becomes available, and `group.set` would only have changed the
in-memory group until the next restart. See the
[porch lamp migration record](porch-lamp-migration-2026-11-22.md) for the API calls,
the alias removal and the evidence.

The manifest now lists 44 controls: `light.porch_one` is gone, `light.backdoor_porch`
keeps its existing entry, the porch group lists one member and the **Guards**
group (`switch.guards`) was added on 2026-12-17. On 2026-12-18
`light.range_light` and `light.range_hood_light` were replaced by the single
`switch.samsung_range_hood_ahd_ww_tp1_22_common_lamp` (**Range Hood Light**),
which is currently unavailable after a Wi-Fi loss. `switch.range_hood` and
`light.living_wall_dimmer_l` were removed from the manifest. The counts in the
dated deployment record below describe the 2026-10-22 publication, not the
current manifest.

At that publication the individual HA names were aligned with the Matter names,
the existing Porch area was assigned, and the then-current HA voice aliases were
retained. On 2026-11-22 the `Porch One` and `Porch Light One` aliases were removed
from the renamed backdoor lamp, because they would otherwise keep steering voice
requests to the porch. Those aliases apply to HA Assist only. Matter has one name per endpoint; it does not carry
multiple voice aliases into Alexa or Google Home. Explicit HAMH `customName`
mappings keep names stable even when HA changes its generated `friendly_name`.
See the project's [name and alias explanation](https://riddix.github.io/home-assistant-matter-hub/faq).

Expected commands after each controller has accepted the endpoints include
“turn on Porch Light” and “turn on Porch Light 2”. The first controls the group,
the second controls the remaining individual light. “Porch Light 1” no longer
resolves: that endpoint was removed on 2026-11-22.

## Guards group

The **Guards** switch group is `switch.guards`. It contains `switch.living_guard`,
`switch.dining_guard`, `switch.mishka_guard`, `switch.kitchen_guard`,
`switch.bedroom_guard` and `switch.studio_guard`.
The group switches its members together and is exposed through the same Matter
bridge as **Guards**.

## Recorded deployment result — 2026-10-22

This section preserves the original deployment report. The source-only review
on 2026-10-25 did not contact HA, HAMH, Alexa or Google, and does not reconfirm
these counts, device availability or pending controller checks. Use a fresh
dry-run before applying this manifest to a current installation.

The reviewed [manifest](matter-household-exposure.json) added **46** household
controls to the **22** previously exported endpoints, producing **68** endpoints.
Live readback verified all 46 custom names, all 22 prior endpoint identities,
and all three existing controller fabrics. No factory reset, identity suffix
change, or new fabric was used.

At the initial readback, **36 of the 46 additions were reachable**. Ten were
unavailable: eight curtain endpoints whose supplies were off, Balcony Light,
and Living Wall Dimmer. Publication is not evidence that an offline physical
device can respond.

Alexa initially imported only part of the new catalog. A command for Porch
Light 1 incorrectly selected Backdoor Porch Light; that light was restored to
its initial off state. Logs showed a successful invoke followed by an initial
subscription-report timeout. After discovery and one bridge-scoped restart
with unchanged storage, Google completed its full subscription in about 11
seconds and Alexa in about 64 seconds. All 68 endpoint identities, three
fabrics and bridge configuration remained intact.

After the catalog updated, Alexa web commands to turn each numbered Porch
light on and off succeeded with a positive Alexa response. HA state readback
confirmed that only the requested bulb changed; Backdoor Porch Light stayed
off. This verifies Alexa text-command intent and the Matter control path, not
microphone speech recognition. Google Home app/voice acceptance remains a
separate check; a completed subscription alone is not that test.

The newly discovered group still produced an Alexa "unreachable" response
despite successful Matter invokes and physical state changes. One failed
off request was followed by an additional Alexa-originated on invoke. No
matching bridge timeout or dropped-state warning accompanied those group
commands. Do not assume that a spoken failure means the lights did not change.

Two controller-side routines were therefore saved and read back as a voice
fallback, without altering the existing routines:

- **Porch lights on via Matter**: phrase `turn on porch light`; turn on
  **Porch Light 1**, then **Porch Light 2**.
- **Porch lights off via Matter**: phrase `turn off porch light`; turn off
  **Porch Light 1**, then **Porch Light 2**.

They deliberately exclude the bridged group and Backdoor Porch Light. Alexa's
web interface confirmed the saved triggers/actions but does not expose their
enabled status or support running routines. An Echo or the Alexa mobile app
must verify enablement, execution and the spoken phrases; these checks remain
pending. The group remains available in HA and Matter for other controllers.
The user reported seeing the Porch entries in Google Home, but an observed
Google-originated control command is still required to complete that test.

## Apply or audit the manifest

`tools/matter_exposure.py` uses the Python standard library and the inspected
HAMH **2.0.56** API contract. It operates only on an existing running, commissioned
bridge. Obtain the URL and bridge ID from the private deployment inventory.
Never put them, HA tokens, controller keys, QR codes or pairing codes in Git.

```bash
export MATTER_HUB_URL='http://your-existing-hub:8482'
export MATTER_HUB_BRIDGE_ID='your-existing-bridge-id'
python3 tools/matter_exposure.py
```

The default is a **dry-run**: GET the existing configuration, mapping inventory
and endpoint graph, then POST to the read-only filter preview. It prints counts,
entity names to update and no raw bridge response. `--url` and `--bridge` are
also supported. An optional reverse-proxy bearer token can be supplied through
`MATTER_HUB_TOKEN`; there is no token command-line argument.

Review the plan, then explicitly apply it:

```bash
python3 tools/matter_exposure.py --apply
```

The publisher:

1. Accepts only exact entity IDs in the reviewed control domains. It rejects
   wildcards, duplicate names and names exceeding 32 UTF-8 bytes. The existing
   count and complete, unique preview must both fit the selected device limit;
   malformed counts and inconsistent or truncated previews stop before writes.
2. Appends missing exact `pattern` includes; preserves all existing includes,
   excludes, feature flags, port and identity settings.
3. Merges `customName` into each current mapping. HAMH's mapping PUT **replaces**
   the mapping, so sending only the new name would lose explicit types or other
   fields. The tool reads those fields first and verifies the saved merge.
4. Refreshes the HA registry and the bridge using their supported API actions.
5. Compares all previous endpoint identities and controller fabrics, checks the
   original HA entity bindings, exact configuration and final device-count
   limit, and verifies names and reachability of the requested endpoints for
   up to 60 seconds.

An ordinary repeat is idempotent: no duplicate filters or unnecessary mapping
PUTs. An unavailable endpoint produces a nonzero exit and an explicit
`unreachable` list even if configuration publication succeeded. A dropped HTTP
response may also follow a successful write. The tool never retries a failed
write or blindly rolls changes back: inspect readback, run a fresh dry-run, and
review before another `--apply`. It does not save snapshots or raw API payloads.

The default preview ceiling is **80 devices**, below the project's approximate
Alexa pairing limit of 80–100. `--max-devices` can set a reviewed ceiling up to
100; it does not make unsupported device types work. The manifest is additive,
not a complete replacement for private bridge configuration or identity storage.

## Exposure scope

The manifest contains household lights, deliberately assigned power relays,
guard-aware curtain covers and the thermostat. Infrastructure power,
unmapped spare outputs, duplicate wrappers and maintenance buttons are outside
this change. Existing previously published controls remain intact.

## Curtain voice controls

The eight live curtain cover endpoints in Matter were replaced by eight
guard-aware template covers named Living Curtains, Living Sheer Curtains,
Dining Curtains, Kitchen Curtains, Bedroom Curtains, Studio Curtains, Mishka
Curtains 1 and Mishka Curtains 2. A ninth cover, **All Curtains**
(`cover.curtain_voice_all`), sends open, close, stop and position commands to
all eight covers. Each template cover has `device_class: curtain` and is
exposed as a Matter WindowCovering, so Alexa and Google Home show curtains with
open/close commands instead of outlets. The underlying physical `cover.*`
entities and the internal action scripts are not exposed to Matter.

The template covers in `config/packages/curtain_voice_controls.yaml` are the
canonical synthetic curtains. They keep the archived per-curtain calibration:
direction inversion for Living Curtains, Dining Curtains and Bedroom Curtains,
and endpoint calibration that maps near-closed/near-open motor reports to 0/100.
Most covers snap 1 percent or less to 0 and 99 percent or more to 100. Kitchen
was measured live on 2026-12-17: full closed reported 2 to 3 percent and full
open reported 97 percent, so Kitchen snaps 3 or less to 0 and 97 or more to 100.
Mishka Curtains 1 and 2 were measured live in the same test; they reported
exactly 0 at full closed and 100 at full open. The old
`cover.office_curtains_r` wrapper keeps its inversion and the same 1/99 endpoint
snap. The same calibration is used by the position projection and the
save-position automation. They talk directly to the physical motors, and the
guard and RF logic lives in each cover action. For the kitchen, dining, bedroom,
studio and Mishka curtains, if the guard is not already on the action turns it
on and waits 40 seconds before sending the requested open or close command. For
the two living-room curtains, the action calls `esphome.rf_send_dooya_code` with
the existing learned RF profile 4 seconds after guard power-on, and the normal
Wi-Fi cover command repeats it at 40 seconds. If the guard is already on, the
command is sent without the warm-up delay. The guard is left on after movement;
these covers do not change the existing room or global Sticky policies,
schedules or motor warm-up rules.

Guard and target mappings:

- Living Curtains → `switch.living_guard`, `cover.living_curtains_l` (position inverted)
- Living Sheer Curtains → `switch.living_guard`, `cover.living_light_curtains_l`
- Dining Curtains → `switch.dining_guard`, `cover.dining_curtains_l` (position inverted)
- Kitchen Curtains → `switch.kitchen_guard`, `cover.kitchen_curtains_l`
- Bedroom Curtains → `switch.bedroom_guard`, `cover.bedroom_curtains_l` (position inverted)
- Studio Curtains → `switch.studio_guard`, `cover.studio_curtains`
- Mishka Curtains 1 and 2 → `switch.mishka_guard`,
  `cover.mishka_curtains_one_l` and `cover.mishka_curtains_two_l`

The template covers are always available. Each cover stores the last trusted
position in `input_number.curtain_voice_*_position` and the open/closed helper
in `input_boolean.curtain_voice_*_open`. These helpers restore after a Home
Assistant restart, so the published position survives a restart and guard-off
periods. When the guard is on, the physical cover is registered and reporting,
at least 50 seconds have passed since guard power-on, and its state is steady
`open` or `closed` (not `opening`/`closing`), the cover projects the physical
position (with inversion where needed). Kitchen also trusts an
`opening`/`closing` report when the calibrated value is at its full endpoint,
because Kitchen stays in `opening`/`closing` at its 97/3 endpoints. The Mishka
motors stay in `opening`/`closing` and keep reporting a placeholder 50, so for
them a moving report is trusted when it carries any other position; the
placeholder 50 is ignored and the stored position stays. Mishka `open_cover`,
`close_cover` and the scheduled closing automation use the direction command
DP101: a live test on 2026-12-23 showed that DP104 absolute targets did not move
these motors. Otherwise the cover keeps the stored position. Unavailable covers (for example while the Mishka
guard is off) are ignored. A 50 percent reading that arrives together with a
state change, as LocalTuya does on reconnect, is also ignored even after the
50-second warm-up; a 50 percent position update while the state stays unchanged
is accepted. The published cover keeps the last remembered position in these
filtered cases.

The automation `curtain_voice_save_position` also saves a trusted physical
position into the stored helpers when the guard is on and the reading passes the
same checks. Each template cover implements `set_cover_position`. For a requested
percentage between 1 and 99 it stores the requested position, turns the room
guard on when it was off, waits 40 seconds for warm-up, waits up to 180 seconds
for the physical cover to become registered in Home Assistant, and then sends
the exact percentage directly to the motor (with inversion where needed).
Intermediate positions use Wi-Fi only; the living-room RF command supports only
full open and full close. Full open (100) and full close (0) keep the fast path.

The former synthetic entities `cover.living_light_curtains_r`,
`cover.living_curtains_r`, `cover.dining_curtains_r`,
`cover.kitchen_curtains_r` and `cover.bedroom_curtains_r` in
`config/covers.yaml` are now thin compatibility delegates to the published
covers, so floorplan, dashboards and existing tools keep working with the same
saved positions. `cover.office_curtains_r` remains unchanged.

This is an additive exposure tool, not a schedule or a replacement for the
existing automations. It does not modify room/global Sticky rules, motion
timeouts or manual-opening policies. A voice command is an explicit controller
action: exposing Studio Curtains does not restore its retired automatic
morning-opening rule.

Bath 2 is outside these 46 additions. Its current HA control is `light.bath_2`,
backed by the hidden `switch.bath_2`; the old `switch.bath2` is retired. Do not add
both wrappers or reuse the old ID. Because the publisher preserves pre-existing
includes and endpoints, it cannot repair an old Bath 2 bridge binding by itself.
Review that binding separately before expanding this manifest.

Do not replace the manifest with `*` or broad `button.*`/`automation.*` filters.
Scripts, buttons, scenes and automations are not accepted by the manifest;
HAMH represents them as momentary outlets, which does not fit the curtain
switch controls. Controller support also varies for
sensors, appliances and media players. Full vacuum voice support can require
one-device server-mode bridges, so this manifest does not change the robot
vacuum topology. See [supported device mappings](https://riddix.github.io/home-assistant-matter-hub/supported-device-types).

## Alexa and Google Home acceptance

First inspect the existing bridge and newly added endpoints in each controller
app. Matter bridges update their endpoint lists without needing their fabrics
to be reset. Assign rooms or groups in each app where necessary; HAMH's HA area
labels do not automatically populate the controllers' room assignments.

If an ecosystem genuinely is not linked, open an additional-controller
commissioning window and use its current temporary code. In Alexa use
**Devices → + → Add Device → Matter**. In Google Home use **Add → Matter-enabled
device**. Keep the existing fabrics; do not reuse an expired code or reset the
bridge to obtain another one. An online Matter-capable hub is required in each
ecosystem. The publisher does not log into cloud accounts or perform pairing.

- [Amazon's Matter connection guide](https://developer.amazon.com/docs/alexaplus/smarthome/matter-support)
- [Google's setup and multi-admin guide](https://support.google.com/googlehome/answer/13127223?hl=en)
- [HAMH's multiple-controller guide](https://riddix.github.io/home-assistant-matter-hub/guides/connect-multiple-fabrics)

Verify a Porch light in each app, observe its HA state, then issue the spoken
command. Separately test the Porch Light group. A working group controls every
member it currently has; an individual command should affect only its member. The
helper has one member since the 2026-11-22 migration, so a group command and a
Porch Light 2 command now reach the same bulb.
Bridge endpoint reachability, app control and spoken-name recognition are three
different checks. Record them separately rather than declaring all controllers
working from a successful API request.

## Troubleshooting

- **Entity absent from preview:** confirm the canonical HA entity exists and is
  not excluded by an existing filter. Refresh the HA registry and recheck. Do not
  remove unrelated exclusions merely to make the preview larger.
- **New name absent in HAMH:** inspect the per-entity mapping and refresh support
  in the installed version. A global name-preference flag is unnecessary when
  explicit `customName` values are present.
- **HAMH name correct but Alexa still misunderstands:** inspect duplicate or
  stale names in Alexa and its room/group assignments. Rename only the affected
  controller entry if needed. Changing the bridge's Unique ID Suffix replaces
  every identity and is not a routine name repair.
- **Alexa says "doesn't support that" or reverses open/close:** inspect the
  Alexa smart-home inventory for duplicate `SMARTPLUG` entries and for multiple
  `INTERIOR_BLIND` entries with different `Alexa.RangeController` action
  mappings. Keep one normal endpoint per curtain and remove stale entries. Do
  not enable per-cover `coverSwapOpenClose` when Google Home also controls the
  same bridge: it swaps the HA action for every controller. See
  [voice-command live testing](voice-command-live-testing.md) for the test
  procedure, logs and the 2026-12-18 results.
- **Alexa controls a light but says it is offline:** correlate the command with
  the bridge log and the actual HA state. A successful invoke followed by a
  subscription timeout is a different problem from a failed device command.
  Partial discovery and rejected subscriptions are tracked upstream in
  [issue #500](https://github.com/RiDDiX/home-assistant-matter-hub/issues/500) and
  [issue #517](https://github.com/RiDDiX/home-assistant-matter-hub/issues/517).
  Let an active rediscovery complete; do not repeatedly reset identities or
  re-pair while the controller is still importing endpoints.
- **All devices offline in one controller:** inspect HAMH controller health and
  subscriptions, local IPv6 reachability and mDNS binding. An HTTP web interface
  responding does not prove that the Matter transport works. Keep the Alexa
  bridge on UDP 5540. See [connectivity diagnostics](https://riddix.github.io/home-assistant-matter-hub/guides/connectivity-issues).
- **Only one endpoint offline:** inspect its underlying HA integration and power
  first. Publishing an unavailable HA entity cannot make its device reachable.

## Offline regression checks

```bash
python3 -m unittest discover -s tests -p test_matter_exposure.py -v
```

The mock bridge exercises additive filters, mapping replacement semantics,
feature/identity preservation, idempotence, drift detection, endpoint/fabric
changes, unavailable devices, limits, unsafe manifests and secret-free errors.
These tests do not connect to hardware or prove Alexa/Google voice control.
