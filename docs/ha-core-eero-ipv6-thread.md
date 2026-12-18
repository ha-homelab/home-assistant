# HA Core on the eero IPv6 network: Thread border-router visibility plan

**Status:** proposed runbook; documentation only. No cluster, eero, Thread,
Zigbee or Z-Wave change was applied for this plan. Validate all names, addresses
and values against private deployment records before executing it. Keep
hostnames, addresses, datasets and credentials out of Git, chat and logs.

## Goal and current limitation

Home Assistant Core must reach the eero LAN over IPv6 and see the eero Thread
border routers advertised through mDNS as `_meshcop._udp.local.`. Today:

- HA Core (`homeassistant/home-assistant-0`) runs on `h7` with
  `hostNetwork: true`, but `h7` has only IPv6 link-local addresses, no IPv6
  default route from eero and no route to the eero Thread prefix. The HA pod
  sees no `_meshcop` or `_matter` mDNS services. An IPv4 route into the eero LAN
  does not carry mDNS or IPv6.
- Matter Server runs on `nuc`, has a secondary interface on the eero LAN with
  eero-provided IPv6 (including the Thread-prefix route), and holds the Thread
  operational dataset for the existing eero network. HA Core talks to Matter
  Server through the in-cluster service URL, so Matter/Thread devices work even
  though Core itself cannot discover eero.
- `nuc` is already on the eero LAN: it receives IPv6 from eero, has the route
  into the Thread prefix, runs `avahi-daemon`, and eero advertises two
  `_meshcop._udp` border-router services. A host-networked HA pod on `nuc`
  inherits that IPv6 and mDNS path.

## Chosen approach

Move the HA Core StatefulSet from `h7` to `nuc`, keeping `hostNetwork: true`,
one HA instance and the existing data, while preserving the old PVC and host
paths for rollback. Keep Matter Server, the Zigbee/Z-Wave/Bluetooth paths, MQTT,
recorder, ESPHome and eero unchanged.

**Why not keep Core on `h7` and route/reflect IPv6 and mDNS?** mDNS uses
link-local multicast and does not cross subnets; HA also needs a usable IPv6
default route and the Thread-prefix route. Extending the eero LAN to `h7` or
building an L3/mDNS-reflector design would be a separate network project. A
secondary-LAN attachment for a `hostNetwork` HA pod has not been validated for
this deployment. Moving HA to the host that already has the required path is
simpler and easier to roll back.

## Non-negotiable constraints

- Never run two HA Core instances against the same configuration or storage.
  Scale the old pod to 0 before the final sync and keep it stopped until
  validation and rollback are no longer needed.
- Do not modify or rotate the eero Thread network/dataset, the Matter Server
  dataset, or the existing Matter pairing for BILRESA. Do not factory-reset
  eero, the border routers or any Thread device.
- Keep ZHA on its network coordinator endpoint. The HA pod has no local USB
  radio and no `/dev/tty*` mounts; do not add USB passthrough to `nuc`.
- Keep Matter Server on its current placement/secondary interface. HA continues
  to connect to it through the service DNS name and port.
- Keep MQTT, recorder, ESPHome, Music Assistant, ingress and the RO NFS music
  mount on their current owners; HA only needs network reachability to them.
- Never print or commit passwords, PSKs, Thread TLVs, tokens, MACs, serials or
  live URLs in commands, logs or this repository.

## Dependency inventory and required outcome

| Dependency | Current binding | Requirement for the move |
|------------|-----------------|--------------------------|
| HA `/config` | `local-path` PVC pinned to `h7` (`home-assistant-home-assistant-0`) | New `local-path` PVC on `nuc`, seeded from a verified backup; keep old PVC intact until soak ends |
| `/share` | Host path on `h7` | Copy to the same path on `nuc`; preserve contents, permissions and symlinks |
| `/config/tmp_backups` | Host path `/data/ha-backup-tmp` on `h7` | Create `/data/ha-backup-tmp` on `nuc`; verify native backup can write there |
| Zigbee (ZHA) | Network coordinator `socket://<zigbee-coordinator>:6638`; database and quirks in `/config` | No USB move; preserve `/config`; verify TCP connectivity from `nuc`; control one device and confirm state reports |
| Z-Wave | No `zwave_js` entry or USB passthrough found in the current HA pod | Nothing to move today; keep any future Z-Wave radio/JS server network-attached, not USB-attached to HA |
| Bluetooth | ESPHome network proxies; no local adapter/dbus in HA | Keep proxies reachable; verify BLE device updates; no `dbus`/USB move |
| Matter / Thread | Matter Server on `nuc` with IPv6 secondary interface and eero dataset; HA uses service WebSocket URL | Leave Matter Server and dataset unchanged; verify its socket and BILRESA events after HA starts |
| MQTT | External broker on companion workload | Keep broker and credentials; test connectivity from `nuc` |
| Recorder | External MySQL HeatWave | Keep external database; test TCP 3306 from `nuc`; do not create a local recorder copy |
| ESPHome / Music Assistant | `hostAliases` in the HA pod point to `h7` ingress addresses | Preserve host aliases and verify name resolution/reachability from `nuc` |
| Music library | Separate RO NFS PVC `ha-music-library-ro` | Preserve chart mount; NFS must be reachable from `nuc` |
| External access | Private external/internal URLs, Homeway/reverse proxy/DNS/TLS | Audit the path; update the proxy/DNS/URL target when the HA pod IP changes; keep callbacks and Companion access working |
| eero TBR | Advertises `_meshcop._udp`; two services observed | HA pod on `nuc` must see the services and list eero border routers in the Thread integration |

## Before the maintenance window (preflight gates)

Do not start the cutover until every gate is recorded in the private operator
notes.

### 1. Record and back up

- [ ] Record current HA image/digest, StatefulSet placement/affinity,
  `hostNetwork`, Service endpoints, `hostAliases`, `additionalVolumes` and
  `additionalMounts`, PVC/PV node assignment, and the current private Helm
  values. Keep the records private.
- [ ] Take a fresh native HA backup and download it off-box. Keep its encryption
  key separately.
- [ ] Create an off-box, consistent copy of `/config` (including dotfiles such
  as `.storage`, `zigbee.db`, `secrets.yaml`, custom components and ZHA quirks)
  and `/share`. Include `/config/tmp_backups` only if it contains backups you
  need. Verify the archives can be listed and restored into a temporary
  location.
- [ ] Measure the size of `/config`, `/share` and backup staging data. Confirm
  `nuc` has enough free space on the local-path storage filesystem, under
  `/usr/share/hassio/share`, and under `/data/ha-backup-tmp`, plus headroom.
- [ ] Record all integration config entries (especially `zha`, any `zwave_js`,
  `matter`, `mqtt`, `esphome`, `thread`) and the external access path
  (proxy/tunnel/DNS/TLS/firewall). Do not dump secrets into logs.

### 2. Validate `nuc` networking and discovery

- [ ] On `nuc`, recheck immediately before cutover:
  `ip -6 addr`, `ip -6 route`. Require a global or ULA IPv6 address, a default
  IPv6 route through eero, and a route to the eero Thread prefix. This state is
  a gate: stop if the routes or addresses are missing or lease-dependent.
- [ ] `nuc` currently has more than one interface on the LAN. Confirm which
  interface/source the IPv6 default route and multicast use; duplicate routes or
  duplicate mDNS announcements must be understood before moving HA. Change
  interface configuration only as a separate reviewed network change.
- [ ] From `nuc`, confirm eero border-router advertisements are visible:
  `avahi-browse -rt _meshcop._udp` should return the eero services (two were
  observed during inventory). Confirm UDP 5353 multicast and ICMPv6/firewall
  rules allow them.
- [ ] Confirm host port 8123 has no listener on `nuc`; check UDP 5353 and the
  ports of existing workloads (Matter Server 5580, Music Assistant 8095 and any
  others) for conflicts. Do not stop `avahi-daemon` blindly: host services and
  the Matter Server may depend on it. HA's own zeroconf must coexist on UDP
  5353; verify discovery from the new HA pod after startup.
- [ ] Confirm `nuc` resources (CPU, memory, disk) and that the configured HA
  image digest contains a `linux/amd64` manifest for `nuc`. Pin the same known
  version; do not silently upgrade HA as part of the move.
- [ ] Confirm the existing `local-path` PVC binding mode is
  `WaitForFirstConsumer` and that a temporary pod pinned to `nuc` can provision
  a new PVC there.

### 3. Validate integration reachability from `nuc`

Run these checks from `nuc` (or a temporary pod pinned to `nuc` with
`hostNetwork: true`); record pass/fail without printing credentials.

- [ ] Zigbee coordinator TCP `<zigbee-coordinator>:6638` is reachable.
- [ ] If a Z-Wave endpoint exists in private inventory, its WebSocket/API port
  is reachable. Confirm no Z-Wave USB device is expected inside HA.
- [ ] Matter Server service/port (`5580`, WebSocket path) resolves and connects
  from the pod network; the service remains on `nuc`.
- [ ] MQTT broker port, recorder MySQL TCP 3306, Music Assistant and ESPHome
  hostnames/ports, and the RO NFS music library are reachable.
- [ ] ESPHome Bluetooth proxy devices and other LAN integrations are reachable;
  verify mDNS/network requirements for the specific integrations you use.
- [ ] External outbound access required by Homeway, cloud integrations and
  HACS works from the HA network path.
- [ ] Inventory the HA pod for `/dev/tty*` devices and USB mounts; none are
  required for the current ZHA setup. If a new USB/radio dependency appears,
  stop and design a network-attached bridge instead of moving USB into HA.

### 4. Prepare `nuc` host paths and the new PVC

- [ ] Create `/usr/share/hassio/share` and `/data/ha-backup-tmp` on `nuc` with
  ownership/permissions matching the HA container and old host paths. Both
  paths were absent during inventory; a pod with `hostPath` type `Directory`
  will not start correctly until they exist.
- [ ] Copy the initial `/share` contents from `h7` to `nuc` (preserving symlinks
  and permissions) and verify sizes/checksums. Do not touch `/share/ssd/Music/5`;
  that is the separate RO NFS PVC.
- [ ] Create a new PVC, for example `home-assistant-config-nuc`, in the
  `homeassistant` namespace with `storageClassName: local-path`, `ReadWriteOnce`
  and at least the current 10 GiB (more if usage requires headroom).
- [ ] Because `local-path` is `WaitForFirstConsumer`, use a short-lived,
  non-hostNetwork pod pinned to `nuc` that mounts the new PVC until it is
  `Bound`. Confirm the resulting PV has node affinity to `nuc`, then delete the
  helper pod. Do not delete or modify the old PVC/PV.
- [ ] Seed the new PVC from the verified backup using a temporary maintainer pod
  pinned to `nuc` mounted at `/config` (no `hostNetwork`, no privileged mode).
  Preserve dotfiles, ownership, permissions and symlinks. Confirm `.storage`,
  `zigbee.db`, `secrets.yaml`, custom components and ZHA quirks are present.
  Keep the old PVC and off-box backups untouched.

## Cutover (maintenance window)

1. **Freeze changes and announce downtime.** Stop editing automations/config and
   confirm the backup/restore check passed.
2. **Stop the old HA and take the final copy.** Scale the old HA StatefulSet to
   0 and confirm no HA pod remains. Take a final consistent copy of `/config`
   and `/share` now that HA has stopped; sync any delta into the new PVC and
   `nuc` `/share`. Verify contents and checksums. Do not start a second HA.
3. **Prepare private placement values.** Render reviewed values for placement on
   `nuc` (keep the existing excluded-nodes policy), preserving image digest,
   resources, probes, `hostNetwork: true`, DNS config, `hostAliases`,
   `additionalVolumes`/`additionalMounts`, init scripts, hostPaths and the RO
   music PVC. Set `persistence.existingClaim` to the new PVC name. Keep all
   private values outside Git.
4. **Confirm the StatefulSet storage shape.** Render the chart and verify the
   new pod refers to the new PVC and does not retain a conflicting
   `volumeClaimTemplates` entry. Kubernetes rejects most StatefulSet storage
   template changes; if needed, delete **only** the StatefulSet object with
   `--cascade=orphan` (old pod already at 0), then let the reviewed Helm upgrade
   recreate it against the existing PVC. Never delete the old PVC/PV or Service.
5. **Update private URLs in the new config copy.** Update `internal_url` for the
   new HA path. Audit `external_url`, reverse proxy/tunnel/DNS/TLS and any
   webhooks/OAuth/Companion URLs; if the old host forwarded directly to the old
   HA IP, repoint it to `nuc` or a stable Service target. Keep the old values
   recorded for rollback. Do not publish them.
6. **Start the new HA pod and watch it.** Apply the reviewed Helm change and
   watch scheduling on `nuc`, PVC mount, container startup and readiness.
   Confirm the `home-assistant` Service EndpointSlice points to `nuc` port 8123
   and the single pod is Ready with no error loop.
7. **Switch/verify external access.** Only after local readiness, verify/repoint
   DNS, proxy, TLS, firewall and Homeway targets so clients reach the new pod.
   Test UI/API from a client on the eero LAN and through the external path.
8. **Verify core integrations before importing anything Thread-related.** Use
   the checklist below; fix failures before touching Thread datasets.

## Thread border-router visibility

1. From the running HA pod/hostNetworking namespace, confirm IPv6 default and
   Thread-prefix routes and that `_meshcop._udp.local.` discovery returns the
   eero border-router services (two were observed).
2. Open the Thread integration in HA. It is self-registered at HA setup, so do
   not add a duplicate entry. Confirm it lists the discovered eero border
   routers. If not, check multicast/UDP 5353, IPv6 route, firewall and nuc
   interface selection first.
3. **Visibility alone needs no dataset mutation.** Do not create a new Thread
   network and do not change eero's channel, credentials or dataset.
4. If HA also needs a copy of the existing eero operational dataset (for example
   for Thread credential/network operations), import the **exact** existing
   dataset as an additive copy:
   - Prefer importing from an existing trusted eero dataset export or the
     existing Matter Server store using an operator-only procedure; alternatively
     use the HA Companion import flow if this network is already present in
     Apple Home/Google.
   - Import through an admin HA WebSocket request using
     `thread/add_dataset_tlv` with `source` and `tlv`. Keep the TLV in memory or
     a `0600` temporary file; do not pass it on a logged command line, print it
     or paste it into chat/Git; remove the temporary file afterwards.
   - Check `thread/list_datasets` metadata only (network name, channel, source;
     no secret output). If the result is `discarded`, the store already has the
     same or newer dataset: stop and compare metadata; do not force another
     network. Set the preferred dataset only if it is the same eero network.
   - Never call `thread/delete_dataset` or overwrite the preferred eero dataset.
     Back up `/config/.storage` before the import. Keep Matter Server's dataset
     authoritative for existing devices.
5. Do not re-commission BILRESA or reset any Thread device. Verify its existing
   Matter path and button events still work through Matter Server. If the exact
   dataset cannot be imported safely, leave Thread visibility at borders-only
   and do not make destructive changes.

## Post-cutover verification

- [ ] **HA Core:** one Ready pod on `nuc`, Service endpoint correct, UI/API
      reachable locally and externally, logs free of setup errors, recorder
      history and new states written.
- [ ] **Thread:** HA sees `_meshcop._udp`; Thread integration lists eero border
      routers; if imported, dataset metadata matches the existing network;
      existing Matter/BILRESA events still arrive.
- [ ] **ZHA:** starts with preserved `zigbee.db` and quirks, connects to the
      network coordinator, one safe device command and state update succeed;
      no USB device is required.
- [ ] **Z-Wave:** no regression; if any Z-Wave integration is present in private
      inventory, it connects over its network endpoint and is not USB-attached
      to the HA pod.
- [ ] **Bluetooth/ESPHome:** proxies connected, BLE sensors update, ESPHome
      dashboard host alias works from HA.
- [ ] **MQTT/recorder:** broker reconnect succeeds, telemetry updates, HeatWave
      inserts work, no local DB created.
- [ ] **Companion workloads:** Music Assistant/RO NFS music mount, Tapo/go2rtc,
      SmartThings guard and startup scripts remain mounted/working; do not
      remove chart `additionalVolumes`/`additionalMounts`.
- [ ] **External access:** external URL, Homeway/tunnel, TLS/reverse proxy,
      Companion app, OAuth/webhooks and notifications work after the target
      change.
- [ ] **Backups:** native backup writes to `/config/tmp_backups` on `nuc`
      (`/data/ha-backup-tmp`) and an off-box copy completes.

## Rollback

Keep the old PVC, old PV, old `h7` host paths and off-box backups untouched until
the new deployment has soaked (at least 24–48 hours and one verified backup).

Rollback triggers include: Thread/eero still undiscovered after network
diagnosis; ZHA coordinator failure; MQTT/recorder failures; broken external
access with no quick fix; unexpected storage/data loss; or unstable HA.

1. Scale the new HA StatefulSet to 0 and confirm no pod is writing the new PVC.
2. Restore private placement values and external DNS/proxy/tunnel/firewall
   targets to `h7` and the old configuration. Recreate the StatefulSet against
   the old PVC with the reviewed old storage shape (including
   `--cascade=orphan` if a StatefulSet storage-shape change requires it).
3. Start the single old HA pod on `h7`; confirm it mounts the untouched old PVC
   and verify ZHA, MQTT, recorder, Matter Server connection and external access.
4. If the old PVC is unavailable, restore the off-box `/config` backup and
   `/share` copy into a recreated old PVC/path on `h7`, then start HA and accept
   the restore window.
5. Leave Matter Server, eero, ZHA coordinator, MQTT broker, recorder and radio
   hardware unchanged throughout rollback.

## Cleanup after soak

- [ ] Confirm new HA, Thread visibility, ZHA, MQTT, recorder, backups and
      external access have passed validation and soak.
- [ ] Save a fresh verified backup off-box and record the new placement, PVC,
      host paths, URLs and routing changes in private operator records.
- [ ] Only then remove the old HA PVC/PV and old `h7` host-path copies (keep an
      off-box backup), delete temporary helper pods/PVCs and clean up temporary
      Thread TLV files.
- [ ] Update the architecture/deployment notes if the placement becomes the new
      normal state. Do not commit private values or identifiers.
