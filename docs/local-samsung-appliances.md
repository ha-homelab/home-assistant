# Local Samsung appliances with LocalThings

LocalThings connects Home Assistant directly to supported Samsung appliances on the home network. It provides an alternative path to the official SmartThings cloud integration. It does not replace a SmartThings hub or make arbitrary devices registered in SmartThings locally controllable.

This installation uses the native Home Assistant Marketplace to manage LocalThings. Keep the existing Marketplace maintenance and automatic-update policy. Do not reinstall legacy HACS or disable unrelated updates to add this integration.

## Verified installation (updated December 17, 2026)

LocalThings **0.42.0** is installed through Marketplace on Home Assistant **2026.12.2**. The **Range hood Local**, **Range Local**, and **Family Hub refrigerator Local** entries are paired. The hood and range were initially verified on the November 6 v0.36.0 baseline and are assigned to the **Kitchen** area. Their connection-mode and last-response diagnostics are enabled. A short independent observation confirmed Observe mode, advancing responses and no unavailable local entities for the hood and range. This establishes current local communication; it is not long-duration reliability or an Internet-outage test.

LocalThings setup and credential import did not touch SmartThings. No SmartThings app setting, account state, Routine, Scene, cloud integration, cloud entity or existing automation consumer was changed. Existing automatic updates remain enabled under the installation's normal maintenance policy.

The `25K_REF_LCD_FHUB10.0` Family Hub refrigerator is now paired locally through LocalThings with an **OwnerPSK**. LocalThings accepted the credential, the configuration entry is loaded, and the appliance returned its expected identity over the authenticated session. The entry registered **31 entities**, and fresh protected readings were confirmed, including refrigerator and freezer temperatures, setpoints and energy counters.

The OwnerPSK was recovered from an encrypted local iPhone backup of the phone that onboarded the refrigerator. The owner had first removed and re-added the refrigerator in SmartThings so that phone would provision a fresh local OwnerPSK. The credential was read locally, imported as **Owner** using the owner UUID, and never printed, committed or published. Temporary decrypted copies were deleted after import; the backup password was entered with hidden input. This key-import work did not modify SmartThings.

Re-registration is risky and was a one-off owner action for credential recovery. Registration can fail or loop, and the appliance can be unusable in SmartThings until it succeeds. Removing registration can reset network settings when the appliance next contacts Samsung. Routines, Scenes and history tied to the appliance can be lost; restoring them was not tested. Re-adding can change the cloud device ID, although this unit retained the same OCF device UUID. Do not repeat removal/re-add as routine maintenance, reset the appliance, or run another model's onboarding sequence without a separate decision.

One live write was confirmed on December 18, 2026: pressing **Start diagnosis** through LocalThings returned HTTP `200` and changed Home Assistant state. The temperature and setpoint stayed unchanged. The original LocalThings 0.42.0 entity setpoint write failed with CoAP `4.00` because it sent a partial item array, and direct OCF setpoint writes were accepted but ignored. A full-item read-modify-write vendor write to `/temperatures/vs/0` worked; the local hotfix `patches/localthings/0.42.0-fridge-setpoint-rmw.patch` now uses that format. After applying it and restarting Home Assistant, the built-in `number...fridge_setpoint` entity changed the live refrigerator `2 → 3 → 2 °C` (HA state and live `/temperatures/vs/0` agreed). The upstream bug is tracked in [issue #1113](https://github.com/mbillow/localthings/issues/1113). Other writes and controls, long-duration stability, recovery after appliance or Home Assistant restarts, and behavior during an Internet outage remain unverified. Keep the SmartThings entities and consumers until those checks are complete.

One clock-synchronization command completed without a Home Assistant service error. The user confirmed that the physical clock display now shows the correct time. Fan, lamp, heating, cooking, power and filter-reset controls were not exercised; their presence is not proof of physical operation.

### Local entities now registered

**Range hood Local** exposes the hood fan; lamp and lamp-brightness controls; alarm, energy, energy-saved, filter-usage and filter-status readings; automatic-operation and after-run status; a firmware-update-available indicator; and connection-mode/last-response diagnostics. It also registers filter-reset and cancel-after-run buttons. Filter capacity is disabled by the integration by default. Existence of these controls does not mean they were activated during installation.

**Range Local** exposes oven cavity state, temperature, machine state, progress, operation time and estimated finish; aggregate cooktop running state, warming-center state, active-burner count and five individual burner indicators; door, child-lock, Smart Control, running, cloud-connection and firmware-update-available status; and connection-mode/last-response diagnostics. Registered controls include power, lamp, sound, energy saving, cooktop-on alert, setpoint, cook time, cooking mode, sync clock and stop. Only clock synchronization has been physically confirmed. Other control effects remain untested, and the physical positions of the five burner indicators have not been mapped here.

### Range Local child lock check

On December 18, 2026, a direct local check on the `TP1X_DA-KS-RANGE-0101X` range tested whether child lock can be controlled. A write of `x.com.samsung.da.kidsLock = "Run"` to `/kidslock/vs/0` returned CoAP `4.05 Method Not Allowed`. A write of `x.com.samsung.da.lock = "Lock"` to `/doors/vs/0` also returned `4.05 Method Not Allowed`. Both resources advertise only `oic.if.baseline` and `oic.if.s`, and the range does not expose `/cooktop/status/vs/0`. Child-lock state remains visible through `binary_sensor.samsung_range_tp1x_da_ks_range_0101x_child_lock`, but control is available only from the physical range panel. LocalThings does not provide a child-lock control for this range.

**Family Hub refrigerator Local** registers **31 entities** covering refrigerator and freezer temperatures and setpoints, door, defrost and firmware-update status, ice-maker and flex/pantry-zone states, energy and power readings, filter status, diagnostics, and number, select, switch and button controls. Fresh protected reads were confirmed during setup. **Start diagnosis** is confirmed. The built-in setpoint entity now works with the local complete-matching-item hotfix (`patches/localthings/0.42.0-fridge-setpoint-rmw.patch`): live `2 → 3 → 2 °C` was verified. Upstream LocalThings 0.42.0 still sends a partial item array and gets `4.00` ([issue #1113](https://github.com/mbillow/localthings/issues/1113)); direct OCF setpoint writes were accepted but ignored. Other controls were not exercised.

### Family Hub live control check

On December 18, 2026, `button.samsung_refrigerator_25k_ref_lcd_fhub10_0_start_diagnosis` was pressed through the LocalThings entry. The service returned HTTP `200`. In Home Assistant the button changed from `unknown` to its press timestamp `2026-12-18T00:19:32.522145+00:00`, and `sensor.samsung_refrigerator_25k_ref_lcd_fhub10_0_diagnosis_status` changed from `ready` to `Start`. Refrigerator temperature and setpoint stayed at `2.0 °C`, and no LocalThings error was logged for this command.

A separate entity setpoint test (`2.0 → 3.0 °C`) was refused by the appliance: `The appliance refused the command to /temperatures/vs/0: 4.00`. Home Assistant therefore kept `2.0 °C`. LocalThings 0.42.0 chooses the vendor `/temperatures/vs/0` resource whenever it exists. This Family Hub exposes that resource with `temperature.unit.control: "false"` and rejects its partial item write with CoAP `4.00`.

A direct write to the OCF `/temperature/desired/cooler/0` resource was then tested through the LocalThings `write_resource` service. The write with `{"temperature": 3}` returned CoAP `2.04` accepted, but the immediate readback stayed `temperature: 2.0` (`held: false`). A second attempt with `{"temperature": 3.0, "units": "C"}` gave the same result: accepted `2.04`, readback `2.0`, `held: false`. Home Assistant stayed at `2.0 °C`, so the return-to-`2` write changed nothing. The direct OCF `/temperature/desired/cooler/0` and `/temperature/desired/freezer/0` resources exist, but the appliance ignores their setpoint writes in these tests. Switching LocalThings to the direct OCF resource is therefore not a working fix on this firmware.

A full-item read-modify-write to the vendor `/temperatures/vs/0` resource then worked. The payload kept both items and all fields, changed only `x.com.samsung.da.desired` for item `1` from `"2"` to `"3"`, and returned CoAP `2.04`. A live read showed `desired: "3"` and the Home Assistant setpoint entity changed to `3.0 °C`. The same full-item RMW back to `"2"` returned `2.04` and restored `2.0 °C`; the freezer stayed at `-15 °C`. LocalThings 0.42.0 `_temperatures_item_write()` sends only the single partial item `{"x.com.samsung.da.id":"1","x.com.samsung.da.desired":"3"}`, which this Family Hub rejects with `4.00`. This is a write-contract bug in LocalThings, not a PSK or connection failure; the accepted diagnosis write confirms authenticated writes work. The full test payload and suggested RMW fix are in [issue #1113](https://github.com/mbillow/localthings/issues/1113). Until an upstream release includes the fix, upstream LocalThings 0.42.0 still fails with `4.00`.

The local hotfix `patches/localthings/0.42.0-fridge-setpoint-rmw.patch` changes `_temperatures_item_write()` to send the one complete matching item from `resources["/temperatures/vs/0"]` via `common.merge_items_field`, with a partial-item fallback. After deploying it to `/config/custom_components/localthings/registry/capabilities/fridge.py` and restarting Home Assistant, the built-in `number.samsung_refrigerator_25k_ref_lcd_fhub10_0_fridge_setpoint` entity was tested. `number.set_value` `2 → 3 °C` returned HTTP `200`; HA showed `3.0 °C`, live `/temperatures/vs/0` showed item `1` desired `"3"`, and the freezer stayed `-15 °C`. `number.set_value` `3 → 2 °C` returned HTTP `200`; HA showed `2.0 °C`, live read showed item `1` desired `"2"`, and the freezer stayed `-15 °C`. No LocalThings error was logged. Other controls remain unqualified.

## What remains on the cloud path

Keep each appliance registered in the SmartThings app. Removing registration can reset its network settings when it next contacts Samsung. Retain existing cloud entities and automations while qualifying their local equivalents.

LocalThings can operate locally after setup, but that does not change the appliance's own Samsung connection. Some model families stop accumulating energy readings while disconnected from Samsung. Treat cloud independence of commands, status, energy counters and optional downloaded programs as separate capabilities.

## Install and add appliances

1. Open Settings → Devices & services → Marketplace and find **LocalThings** (`mbillow/localthings`). Install the reviewed stable release.
2. Follow Marketplace's result. The native Marketplace can discover a newly installed config-flow integration without restarting Core. Restart once only if it reports that a restart is required, after current update, backup and automation work is idle.
3. Add the **LocalThings** integration and enter one appliance's current private IP address. Avoid opening multiple setup or diagnostic sessions against the same appliance.
4. Follow the returned setup form. A normal certificate-compatible appliance can complete automatically. A credential-selection form means automatic authentication failed; it is not successful pairing. Do not guess a pre-shared key or publish private credentials.
5. Give the new entry a clear local-control name and retain its initial entities separately from the SmartThings ones. Confirm device identity and state meanings before changing any existing automation.

An IP address and successful ping are not proof of compatibility. LocalThings must reach and authenticate to an appliance's actual local API.

## Network requirements

CoAP devices advertise a secure UDP port, which may change. UDP 5684 is a fallback rather than the only possible destination. Discovery also uses standard plaintext CoAP and model-specific fallback ports. Use the actual discovered endpoint when diagnosing connectivity; do not expose these ports to the public Internet.

Older appliances may use HTTPS on TCP 8888 and return a setup token to Home Assistant on TCP 8889. That callback requires an appliance-to-Core route. Host networking alone does not guarantee it when Core runs on a remote node or behind a VPN. The older transport also needs legacy TLS settings confined to that connection.

Reserve appliance addresses in DHCP where practical. If an address changes and discovery cannot follow it, use **Reconfigure** on the existing entry. Deleting and recreating entries can change entity identities.

## Set and synchronize the range clock

The installed LocalThings release includes **Sync clock** for the installed `TP1X_DA-KS-RANGE-0101X` range. Open Settings → Devices & services → LocalThings → **Range Local**, then press **Sync clock**. Its current entity ID is:

```text
button.samsung_range_tp1x_da_ks_range_0101x_sync_clock
```

The button generates the time when pressed using Home Assistant's local clock. It sends `YYYY-MM-DDTHH:MM:SS` as `x.com.samsung.da.currentTime` to `/configuration/vs/0`. This installation uses **America/Los_Angeles**, so each synchronization uses the correct current daylight-saving offset. It does not make the appliance an NTP client or prove that the appliance will adjust itself at a future daylight-saving transition.

The clock command is explicitly marked as not requiring Smart Control by the integration. It does not change cooking mode, temperature, power or the global remote-control restriction. The resource is write-only: the appliance does not echo its clock on GET, and the button timestamp records a press rather than a verified clock reading. Confirm the physical display after the initial synchronization.

### Observed result

On November 6, 2026 at **02:37 PST**, the clock button completed without a service error while the range was idle and Smart Control was off. Home Assistant's configured time zone was verified. The user then confirmed the correct time on the physical display. This verifies one successful clock correction, not long-term clock accuracy or resistance to later power interruptions.

### Optional automatic synchronization

The following is a ready-to-adapt **example**, not an activated automation in this rollout. After confirming the physical clock, it can synchronize daily, after HA starts, and after the local clock entity returns from unavailable. It skips cooking; a skipped run waits for the next trigger. The 04:05 daily run occurs after the local daylight-saving transition hour.

```yaml
automation:
  - id: samsung_range_local_clock_sync
    alias: "Kitchen: synchronize the range clock"
    triggers:
      - trigger: time
        at: "04:05:00"
      - trigger: homeassistant
        event: start
      - trigger: state
        entity_id: button.samsung_range_tp1x_da_ks_range_0101x_sync_clock
        from: "unavailable"
        for: "00:01:00"
    conditions:
      - condition: state
        entity_id: sensor.samsung_range_tp1x_da_ks_range_0101x_machine_state
        state: "idle"
      - condition: state
        entity_id: binary_sensor.samsung_range_tp1x_da_ks_range_0101x_running
        state: "off"
      - condition: template
        value_template: >-
          {{ states('sensor.samsung_range_tp1x_da_ks_range_0101x_cooktop_running_state')
             | lower == 'ready' }}
      - condition: template
        value_template: >-
          {{ not is_state('button.samsung_range_tp1x_da_ks_range_0101x_sync_clock',
                          'unavailable') }}
    actions:
      - action: button.press
        target:
          entity_id: button.samsung_range_tp1x_da_ks_range_0101x_sync_clock
    mode: single
```

Use the actual entity IDs on another installation. A `Sync clock` button can legitimately be `unknown` before its first press; that does not itself mean the appliance is unavailable. If HA starts before the integration is ready, its startup run may skip and the later availability/daily trigger provides another opportunity. A brief power interruption that never marks the entity unavailable may likewise need the next daily run or a manual press.

If the display is still wrong, verify HA's time zone and host clock first, then inspect the LocalThings service error and connection diagnostics. A successful API response cannot replace a display check for this write-only resource. Do not change the whole HA time zone merely to compensate for one appliance.

References: [original request for this same range model](https://github.com/mbillow/localthings/issues/404), [clock support implementation](https://github.com/mbillow/localthings/pull/428), and [tagged range capability](https://github.com/mbillow/localthings/blob/v0.36.0/custom_components/localthings/registry/capabilities/range.py).

## Qualification before migration

Observe each local entity through naturally occurring operation before assigning it to an automation. Check:

- whether values change promptly rather than remaining plausible but stale;
- how on/off, ready/running, mode and alarm values correspond to the cloud entities;
- completion times, units and energy-counter behavior;
- availability and recovery after ordinary appliance and HA restarts;
- whether a phone app or another local client interferes with the connection.

A successful initial read does not establish reliable continuous updates. In particular, an upstream report for the `TP1X_DA-KS-RANGE-0101X` range family on firmware ending `40240205` describes silently stale burner state and rejected lamp commands. Do not promote such a range to the only automation input based on setup success alone.

For the `25K_REF_LCD_FHUB10.0` Family Hub on firmware `20251031.075639`, normal setup rejects the automatic certificate with `unknown_ca` and requires OwnerPSK import. The imported OwnerPSK authenticated and the appliance returned its expected identity over the authenticated session. The entry is loaded with 31 entities and initial protected reads are confirmed. **Start diagnosis** is confirmed. The built-in LocalThings setpoint entity works with the local complete-matching-item hotfix (`patches/localthings/0.42.0-fridge-setpoint-rmw.patch`) and changed the live refrigerator `2 → 3 → 2 °C`. Upstream LocalThings 0.42.0 still fails with `4.00` because it sends a partial item write ([issue #1113](https://github.com/mbillow/localthings/issues/1113)); direct OCF setpoint writes were accepted but not applied. Other controls were not exercised. Long-duration stability, restart recovery and Internet-outage behavior remain unqualified.

The `AHD-WW-TP1-22-COMMON` range-hood family has a fixture in the reviewed stable release and is a reasonable first candidate. A fixture confirms a supported resource map, not the current credentials or network behavior of every individual appliance.

## Family Hub credential and re-registration boundary

LocalThings 0.42.0 imports an already-provisioned OwnerPSK or pairwise peer credential. It does not acquire a key, take ownership, or write OCF security resources. Pairing is accepted only after the supplied credential authenticates and the appliance returns its device identity over that authenticated session.

For this `25K_REF_LCD_FHUB10.0` Family Hub, the OwnerPSK was recovered from an encrypted local iPhone backup of the phone that onboarded the refrigerator after the owner re-registered it in SmartThings. The key was read locally from the SmartThings credential store and imported as **Owner**. The key, owner identity, credential store and device UUIDs are not recorded here. Temporary decrypted copies were deleted after import, and the backup password was entered with hidden input. LocalThings setup and key import made no SmartThings changes.

Re-registration is a credential-rotation workaround, not routine maintenance. Registration can fail or loop, leaving the appliance unusable in SmartThings until it succeeds. Removing registration can reset network settings when the appliance next contacts Samsung. Routines, Scenes and history tied to the appliance can be lost, and restoration has not been tested. Re-adding can also change the cloud device ID, although this unit kept the same OCF device UUID. Re-registration was done once by the owner for this recovery; do not reset the appliance or run another model's onboarding sequence without a separate decision.

A normal cloud status response only verifies the SmartThings path. Keep the refrigerator registered in SmartThings and retain the existing cloud entities and consumers until local reads, write controls and recovery have been independently qualified. See the [tagged credential-acquisition documentation](https://github.com/mbillow/localthings/blob/v0.42.0/docs/credential-acquisition.md) for the supported import interface and the limits of the published recovery examples.

## Preserve existing automations

LocalThings creates its own unique entity identities. It does not automatically replace SmartThings entities or migrate device triggers. Keep a deliberate mapping of old entity, new entity, state meanings, units and consumers.

The Range's existing `binary_sensor.range_operating_state` and `sensor.range_operating_state` both represent aggregate **cooktop** activity. Their state vocabularies differ: `off`/`on` versus `ready`/`run`. Oven machine/job-state entities are separate. An entity name alone is insufficient to select a replacement.

Migrate one proven mapping at a time. Preserve existing sticky, notification, debounce and recovery conditions. Do not enable duplicate cloud and local automations that issue the same command. Keep the cloud alternative available until the local path is accepted.

## Troubleshooting

**Appliance cannot be found:** confirm its current address and power, then check targeted routing from the actual Core node. A fixed-port firewall assumption can hide a valid dynamically advertised endpoint.

**Authentication is rejected:** preserve the exact setup error and model/firmware. Follow the supported credential path; repeatedly retrying the same rejected certificate does not obtain a missing credential.

**States stop updating:** compare naturally changing values with the appliance or app. A connected session may still contain stale state. Check for competing local clients and relevant model-specific issues before relying on the values.

**Commands are refused:** keep the default remote-control restriction. Some appliances require physical Smart Control activation or prohibit particular remote starts. A rejected command is not a reason to bypass those limits globally.

**Old 8888 setup receives no token:** check the reverse route to Core TCP 8889 and the appliance's documented Smart Control state. Avoid overlapping token requests.

**Rollback:** disable the affected LocalThings entry under Settings → Devices & services. The retained cloud entities and existing consumers remain available. If any consumer is migrated later, restore its recorded cloud mapping first. Do not unpair the appliance from the Samsung account or restore an unrelated full configuration over current data.

**Credentials and diagnostics:** keep certificate keys, device tokens, pre-shared keys and config-entry backups in the protected private HA configuration and recovery storage. Do not put them in Git, this runbook, screenshots or public issue attachments. Inspect even automatically redacted diagnostics before sharing them. Public documentation should use device roles and model families rather than private endpoints, MAC addresses or entry UUIDs.

## Reviewed baseline and references

LocalThings **0.42.0** is currently installed through native Marketplace on Home Assistant **2026.12.2**. The hood and range were initially verified on the v0.36.0 baseline and returned local observations as described above. The Family Hub refrigerator now pairs locally with an imported OwnerPSK: its entry is loaded, it exposes 31 entities, and initial protected reads are confirmed. Only the range clock correction, the refrigerator **Start diagnosis** command, and the built-in refrigerator setpoint control with the local RMW hotfix (`2 → 3 → 2 °C`) are confirmed as control writes. Upstream LocalThings 0.42.0 still refuses the setpoint write with `4.00` because it sends a partial item array ([issue #1113](https://github.com/mbillow/localthings/issues/1113)); direct OCF setpoint writes are accepted but not applied. The local patch is tracked in `patches/localthings/0.42.0-fridge-setpoint-rmw.patch`. Other physical control effects, extended reliability and Internet-outage behavior have not been accepted.

- [LocalThings stable release](https://github.com/mbillow/localthings/releases/tag/v0.42.0)
- [Setup and known behavior](https://github.com/mbillow/localthings/blob/v0.42.0/README.md)
- [Range state-staleness report](https://github.com/mbillow/localthings/issues/738)
- [Family Hub authentication report](https://github.com/mbillow/localthings/issues/435#issuecomment-6675386050)
- [Range-hood resource fixture](https://github.com/mbillow/localthings/blob/v0.42.0/tests/fixtures/range_hood_device.json)
- [Family Hub OwnerPSK recovery report](https://github.com/mbillow/localthings/issues/1075)
