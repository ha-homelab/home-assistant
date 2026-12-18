# Voice-command live testing for curtains

This document records how to test curtain voice commands programmatically
through the existing Home Assistant Matter Hub (HAMH) bridge, what the curtain
code does, and the troubleshooting findings from the 2026-12-18 Alexa and
Google Home checks.

The goal is reliable open/close voice control for all eight curtains in both
Alexa and Google Home through one Matter bridge. The bridge must expose one
working endpoint per curtain, send the requested direction to the physical
motor, keep the guard-aware position helpers consistent, and leave the
physical curtains in their original state after a test.

## System model

The voice path is:

1. Alexa or Google Home sends a Matter `WindowCovering` command to HAMH.
2. HAMH maps the Matter endpoint to a synthetic Home Assistant template cover
   named `cover.curtain_voice_*`.
3. The template cover updates its persistent position helpers and runs the
   guard and motor action in `config/packages/curtain_voice_controls.yaml`.
4. The action powers the room guard when needed, waits for warm-up, and calls
   the physical `cover.*` motor entity with the correct inversion.
5. HAMH reports the synthetic cover state back to the controller.

The synthetic covers are the canonical voice entities. The physical motors and
internal action scripts are not exposed to Matter.

## Meaning of the code

- `config/packages/curtain_voice_controls.yaml`
  - Defines the eight template covers: Living Curtains, Living Sheer Curtains,
    Dining Curtains, Kitchen Curtains, Bedroom Curtains, Studio Curtains,
    Mishka Curtains 1 and Mishka Curtains 2.
  - Stores the last trusted position in
    `input_number.curtain_voice_*_position` and the open/closed helper in
    `input_boolean.curtain_voice_*_open`. These helpers survive Home Assistant
    restarts.
  - Applies the archived per-curtain calibration: direction inversion for
    Living, Dining and Bedroom; endpoint snapping (normally 1/99, Kitchen 3/97)
    and Kitchen's special handling of `opening`/`closing` at its endpoints.
  - Filters unavailable physical covers and the false 50 percent reading that
    LocalTuya can send together with a reconnect state change.
  - Implements `open_cover`, `close_cover` and `set_cover_position`. The action
    turns the room guard on when it is off, waits 40 seconds for warm-up, and
    then sends the motor command. Living-room covers also send the learned
    Dooya RF command through `esphome.rf_send_dooya_code`.
  - Leaves the guard on after movement. It does not change room/global Sticky
    rules, schedules or motor warm-up rules.
- `config/covers.yaml`
  - Keeps the old synthetic wrappers such as
    `cover.living_light_curtains_r` and `cover.kitchen_curtains_r` as thin
    compatibility delegates to the published covers.
- `docs/matter-household-exposure.json`
  - Lists the household entities exposed through HAMH, including the eight
    `cover.curtain_voice_*` entities and their controller-facing names.
- `tools/matter_exposure.py`
  - Applies the manifest additively to an existing running HAMH bridge.
  - Preserves existing filters, feature flags, endpoint identities and
    controller fabrics.
  - Merges `customName` into each current entity mapping. A mapping `PUT`
    replaces the whole mapping, so the tool reads the current mapping first and
    verifies the saved merge.
  - Refreshes the Home Assistant registry and the bridge, then verifies names,
    endpoint identities and reachability.
- `dependencies/scripts/config/media/ask_porch_temperature.yaml`
  - Existing repository example of sending text to a Google Home display or
    speaker through `media_player.play_media` with
    `media_content_type: custom` and a `media_content_id` that starts with
    `okay google, ...`. The stable entity is
    `script.living_room_display_2_temperature`.

## Prerequisites for a live test

Use private values from the deployment inventory. Do not put HA tokens, HAMH
URLs or bridge IDs, Alexa cookies, Echo serial numbers, customer IDs, Google
credentials or controller keys in Git.

- Home Assistant URL and a long-lived token.
- HAMH URL and bridge ID for the existing running bridge.
- An online Echo for Alexa text commands and an Alexa Media Player account with
  valid cookies in Home Assistant storage.
- The `google_assistant_sdk` integration loaded in Home Assistant for direct
  text commands. Alternatively, an online Google Home display or speaker for
  the `media_player.play_media` method.
- All room guards on, and a recorded baseline for every curtain before the
  test. Restore that baseline after the test.

The tests below send text commands through the controller APIs. They do not
prove microphone speech recognition. Record controller text-command success,
Matter invoke success and physical movement separately.

## Reusable live-test script

`tools/voice_command_live_test.py` implements the checks in this document. It
uses only the Python standard library and reads all secrets and private IDs
from environment variables or a private cookie file. No token, cookie, URL,
bridge ID, Echo serial or customer ID is stored in the repository.

Required environment variables:

- `HA_URL` and `HA_TOKEN` for Home Assistant.
- `ALEXA_COOKIE_FILE`, `ALEXA_ECHO_SERIAL`, `ALEXA_ECHO_DEVICE_TYPE` and
  `ALEXA_CUSTOMER_ID` when Alexa is tested.
- `GOOGLE_MEDIA_PLAYER` only when `--google-method media_player` is used.

Optional environment variables: `ALEXA_BASE_URL`, `ALEXA_RVH_URL`,
`HAMH_NAMESPACE`, `HAMH_DEPLOYMENT` and `KUBECTL`.

Example:

```bash
export HA_URL='http://home-assistant.example:8123'
export HA_TOKEN='...'
export ALEXA_COOKIE_FILE='/config/.storage/alexa_media.<account>.cookies'
export ALEXA_ECHO_SERIAL='...'
export ALEXA_ECHO_DEVICE_TYPE='...'
export ALEXA_CUSTOMER_ID='...'

python3 tools/voice_command_live_test.py \
  --controller both \
  --curtain kitchen \
  --curtain living_sheer \
  --curtain mishka_one \
  --curtain mishka_two \
  --hamh-logs
```

The script checks that the selected guards are on, records each curtain's
baseline, sends the opposite command, verifies the synthetic cover, helper and
physical direction, then sends the restore command and verifies the baseline.
It prints a JSON report and exits nonzero if any command fails. Use
`--dry-run` to print the plan without sending commands. Use `--curtain all` for
all eight curtains. Use `--google-method media_player` to use the repository's
`media_player.play_media` pattern instead of the Google Assistant SDK service.
The script can run inside the Home Assistant container or on a trusted host
that can read the private cookie file.

`tests/test_voice_command_live_test.py` covers the live branch offline with a
mock Home Assistant, Alexa preview/history API and Google service. It checks
both the Google Assistant SDK and `media_player.play_media` methods, including
state restore and Alexa reply matching.

## Alexa text-command test

Alexa Media Player stores the account cookies in Home Assistant. Use an online
Echo and send an `Alexa.TextCommand` through Alexa's own behavior preview
endpoint:

```python
# Run inside the Home Assistant container or another trusted host.
# Read cookies and CSRF from the existing Alexa Media Player storage.
import json
import urllib.request

text = "close kitchen curtains"
serial = "YOUR_ONLINE_ECHO_SERIAL"
device_type = "YOUR_ECHO_DEVICE_TYPE"
customer_id = "YOUR_ALEXA_CUSTOMER_ID"

cookies = json.load(open("ALEXA_COOKIE_STORAGE_FILE"))["cookies"]
cookie_header = "; ".join(f"{c['name']}={c['value']}" for c in cookies)
csrf = next(c["value"] for c in cookies if c["name"] == "csrf")

node = {
    "@type": "com.amazon.alexa.behaviors.model.OpaquePayloadOperationNode",
    "type": "Alexa.TextCommand",
    "operationPayload": {
        "deviceType": device_type,
        "deviceSerialNumber": serial,
        "locale": "en-US",
        "customerId": customer_id,
        "skillId": "amzn1.ask.1p.tellalexa",
        "text": text,
    },
}
sequence = {
    "@type": "com.amazon.alexa.behaviors.model.Sequence",
    "startNode": {
        "@type": "com.amazon.alexa.behaviors.model.SerialNode",
        "nodesToExecute": [node],
    },
}
body = json.dumps({
    "behaviorId": "PREVIEW",
    "sequenceJson": json.dumps(sequence),
    "status": "ENABLED",
}).encode()
headers = {
    "User-Agent": "AmazonWebView/Amazon Alexa/2.2.651540.0/iOS/18.3.1/iPhone",
    "Accept": "application/json",
    "Accept-Language": "en-US",
    "Content-Type": "application/json; charset=UTF-8",
    "Cookie": cookie_header,
    "csrf": csrf,
}
request = urllib.request.Request(
    "https://alexa.amazon.com/api/behaviors/preview",
    data=body,
    headers=headers,
    method="POST",
)
with urllib.request.urlopen(request, timeout=25) as response:
    print(response.status, response.read().decode())
```

The preview endpoint returns HTTP 200 when Alexa accepts the text command. It
can return HTTP 429 when commands are sent too quickly. Wait and retry after a
pause. Do not treat a 429 as a command result.

Read the spoken reply from Alexa Voice History. Match both the utterance and a
timestamp newer than the command start; otherwise a previous reply can be
mistaken for the new one:

```python
# GET the RVH page, read its csrf-token meta value, then POST to:
# https://www.amazon.com/alexa-privacy/apd/rvh/customer-history-records-v2
# with startTime/endTime/recordType=VOICE_HISTORY/maxRecordSize.
# The useful fields in each record are:
#   voiceHistoryRecordItems[].recordItemType
#   ASR_REPLACEMENT_TEXT  -> recognized utterance
#   TTS_REPLACEMENT_TEXT  -> Alexa reply
```

In the 2026-12-18 test, every accepted curtain command returned `ok` as the
Alexa reply.

### Inspect and clean Alexa smart-home endpoints

Use the Alexa smart-home GraphQL query (`GQL_SMARTHOME_QUERY` from `alexapy`)
with the same account cookies. For each endpoint, inspect:

- `friendlyName`
- `legacyAppliance.applianceTypes` (`INTERIOR_BLIND` is the curtain endpoint;
  old `SMARTPLUG` entries only have `Alexa.PowerController` and cannot handle
  open/close)
- `legacyAppliance.connectedVia` (which Echo/controller discovered the entry)
- `legacyAppliance.capabilities[].semantics.actionMappings` for
  `Alexa.RangeController`

A normal curtain endpoint has `Alexa.Actions.Close -> rangeValue 0` and
`Alexa.Actions.Open -> rangeValue 100`. An inverted endpoint has
`Open -> 0` and `Close -> 100`.

Remove a stale or duplicate endpoint through the Alexa Media Player service:

```yaml
action: alexa_media.forget_smart_home_device
data:
  endpoint_id: amzn1.alexa.endpoint.REPLACE_WITH_STALE_ENDPOINT_ID
```

Then query the inventory again and confirm that each curtain name has exactly
one `INTERIOR_BLIND` endpoint. A later Alexa discovery can add a new endpoint
after HAMH recreates endpoints; clean duplicates after every mapping or bridge
change.

## Google Home text-command test

### Method A: Google Assistant SDK service

This is the direct method used for the 2026-12-18 live checks. The service field
is `command`, not `text`:

```bash
curl -sS -X POST \
  -H "Authorization: Bearer $HA_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"command":"close kitchen curtains"}' \
  "$HA_URL/api/services/google_assistant_sdk/send_text_command"
```

The service returns HTTP 200 with an empty response list. The response text is
not proof of execution. Confirm the command through HAMH logs and Home
Assistant states. A payload with `text` instead of `command` returns HTTP 400.

### Method B: existing repository script pattern

The repository already contains a local Google Home text-command pattern in
`dependencies/scripts/config/media/ask_porch_temperature.yaml`:

```yaml
- service: media_player.play_media
  data:
    entity_id: media_player.living_room_display_2
    media_content_id: okay google, what is the temperature on the porch
    media_content_type: custom
```

Use an online Google Home display or speaker in `entity_id` and put the desired
phrase after `okay google, `. During the 2026-12-18 test,
`media_player.living_room_display_2` was unavailable, so the direct Google
Assistant SDK method was used. The repository script remains the reference for
sending text to a local Google Home device when that device is online.

## What to verify after each command

Read HAMH logs:

```bash
kubectl -n ha-infra logs deploy/home-assistant-matter-hub --since-time=...
```

For a correct command, the log should show the controller invoke, the movement
handler, and the HA action. Examples from the live test:

```text
ProtocolService Invoke ... Kitchen_Curtains.windowCovering.goToLiftPercentage ... liftPercent100thsValue: 10000
WindowCoveringServer handleMovement cover.curtain_voice_kitchen: type=Lift, direction=Close, target=10000, ... swapDispatch=false spaceInverted=true
WindowCoveringServer handleLiftClose cover.curtain_voice_kitchen: calling action=cover.close_cover, ...
```

Google commands use `upOrOpen` and `downOrClose`:

```text
ProtocolService Invoke ... Kitchen_Curtains.windowCovering.downOrClose ...
WindowCoveringServer handleLiftClose cover.curtain_voice_kitchen: calling action=cover.close_cover, ...
```

Then read Home Assistant states:

- Synthetic cover `cover.curtain_voice_*`: expected `open`/`closed` and
  `current_position` 100/0.
- Helper `input_boolean.curtain_voice_*_open`: `on` for open, `off` for close.
- Stored position `input_number.curtain_voice_*_position`: 100/0.
- Physical cover `cover.*_l`: expected direction or endpoint. Physical position
  and `raw_state` can lag or remain stale, especially for LocalTuya; wait for
  settle and record the observed value instead of assuming it. The live-test
  script accepts the physical state direction (`opening`/`open` or
  `closing`/`closed`) even when `raw_state` or `current_position` is stale.
- Room guard `switch.*_guard`: remains `on`.

Restore the original state after the test. For the 2026-12-18 baseline:
Kitchen and Living Sheer open, Mishka 1 and 2 closed.

## Troubleshooting findings

### Alexa says "doesn't support that"

Cause: duplicate Alexa entries with the same name. The old `SMARTPLUG` entries
only advertise `Alexa.PowerController` and have no open/close capability.
Remove those stale entries with `alexa_media.forget_smart_home_device`. Keep the
`INTERIOR_BLIND` endpoint.

### Alexa open/close is reversed

Cause: the Alexa endpoint has inverted action mappings (`Open -> 0`,
`Close -> 100`). HAMH then receives the opposite Matter command. This can happen
on old endpoints left behind after HAMH endpoint recreation.

Per-cover `coverSwapOpenClose` fixes Alexa on such an endpoint, but it swaps the
HA open/close action for every controller on the bridge. In the 2026-12-18
test, enabling it made Google `downOrClose` call `cover.open_cover`. Do not use
per-cover `coverSwapOpenClose` when Google Home also controls the same bridge.

Correct setup for both controllers:

- Keep one normal Alexa endpoint per curtain (`Close -> 0`, `Open -> 100`).
- Leave `coverSwapOpenClose` off in the entity mapping and at bridge level.
- Keep the default Matter percentage inversion (`spaceInverted=true`).
- Remove old inverted endpoints and duplicate endpoints.

### HAMH endpoint recreation creates new Alexa duplicates

Changing an entity mapping and refreshing the bridge recreates the endpoint.
Alexa controllers can discover the recreated endpoint and add a new entry while
keeping the old one. After a mapping change, inspect the Alexa inventory, keep
one normal endpoint per name, and forget the old entries. A mapping `PUT`
replaces the whole mapping, so preserve `customName` and any other fields.

### Google command returns HTTP 400

Use `{"command": "..."}` for
`google_assistant_sdk.send_text_command`. The field `text` is invalid.

### Google returns an empty response

The Google Assistant SDK service commonly returns HTTP 200 with an empty
response list. Verify the command through HAMH logs and HA states; do not use
the empty response text as a failure signal.

### Smart Life skill devices

Old Smart Life skill devices have different names such as `Kitchen Curtain`,
`Living Light Curtains` and `Mishka curtain one/two`. They are separate from
the MatterHub curtain endpoints. Disabling the Smart Life skill removes the
skill devices, but it does not remove duplicate MatterHub endpoints. The exact
duplicate names in this investigation were MatterHub endpoints.

### Alexa HTTP 429

Alexa's behavior preview endpoint can rate-limit repeated text commands. Wait
and retry. Match the voice-history reply by utterance and timestamp so a stale
reply is not counted as success.

### Physical position is stale

LocalTuya can report a stale position or a false 50 percent value after a
reconnect. The template covers filter those readings and keep the stored
position. For live verification, check the synthetic cover, the helper, the
HAMH action log and the physical direction. Do not claim a physical endpoint
from a cached HA number alone.

## Live verification record — 2026-12-18

Setup: all eight curtain mappings had no `coverSwapOpenClose`; Alexa had one
normal `INTERIOR_BLIND` endpoint per curtain; guards were on. Commands were
sent as Alexa TextCommand and Google Assistant SDK text commands, not
microphone speech.

| Curtain | Controller | Command | HAMH action | Result |
| --- | --- | --- | --- | --- |
| Kitchen | Alexa | `close kitchen curtains` | `goToLiftPercentage 10000` -> `cover.close_cover` | closed 0, physical closing |
| Kitchen | Alexa | `open kitchen curtains` | `goToLiftPercentage 0` -> `cover.open_cover` | open 100, physical opening |
| Kitchen | Google | `close kitchen curtains` | `downOrClose` -> `cover.close_cover` | closed 0, physical closing |
| Kitchen | Google | `open kitchen curtains` | `upOrOpen` -> `cover.open_cover` | open 100, physical opening |
| Living Sheer | Alexa | `close living sheer curtains` | `goToLiftPercentage 10000` -> `cover.close_cover` | closed 0, physical closing |
| Living Sheer | Alexa | `open living sheer curtains` | `goToLiftPercentage 0` -> `cover.open_cover` | open 100, physical opening |
| Living Sheer | Google | `close living sheer curtains` | `downOrClose` -> `cover.close_cover` | closed 0, physical closing |
| Living Sheer | Google | `open living sheer curtains` | `upOrOpen` -> `cover.open_cover` | open 100, physical opening |
| Mishka 1 | Alexa | `open mishka curtains 1` | `goToLiftPercentage 0` -> `cover.open_cover` | open 100, physical opening |
| Mishka 1 | Alexa | `close mishka curtains 1` | `goToLiftPercentage 10000` -> `cover.close_cover` | closed 0, physical closing |
| Mishka 1 | Google | `open mishka curtains 1` | `upOrOpen` -> `cover.open_cover` | open 100, physical opening |
| Mishka 1 | Google | `close mishka curtains 1` | `downOrClose` -> `cover.close_cover` | closed 0, physical closing |
| Mishka 2 | Alexa | `open mishka curtains 2` | `goToLiftPercentage 0` -> `cover.open_cover` | open 100, physical opening |
| Mishka 2 | Alexa | `close mishka curtains 2` | `goToLiftPercentage 10000` -> `cover.close_cover` | closed 0, physical closing |
| Mishka 2 | Google | `open mishka curtains 2` | `upOrOpen` -> `cover.open_cover` | open 100, physical opening |
| Mishka 2 | Google | `close mishka curtains 2` | `downOrClose` -> `cover.close_cover` | closed 0, physical closing |

Every Alexa command returned `ok`. Every HAMH log line showed
`swapDispatch=false spaceInverted=true`. Final state after the test:

- Kitchen: synthetic `open 100`, physical `opening 97`, helper `100/on`.
- Living Sheer: synthetic `open 100`, physical `opening 99`, helper `100/on`.
- Mishka 1: synthetic `closed 0`, physical `closed 0`, helper `0/off`.
- Mishka 2: synthetic `closed 0`, physical `closed 0`, helper `0/off`.
- Guards `living`, `kitchen`, `mishka`: `on`.

The temporary test scripts and result files were removed after the run.

## Live verification record — 2026-12-18 rerun

`tools/voice_command_live_test.py` was run against the real Home Assistant for
Kitchen, Mishka 1 and Mishka 2 with both Alexa and Google Assistant SDK. All 12
commands passed, including restore to the closed baseline. The Mishka guard was
turned on before the run. Mishka physical covers reported stale `raw_state` and
`current_position: 50` while their state showed the correct `opening` or
`closing` direction. The script was fixed to verify the physical state
direction instead of requiring a fresh raw state or position. HAMH logs showed
the expected `cover.open_cover`/`cover.close_cover` action for every command and
no `swapDispatch=true`.
