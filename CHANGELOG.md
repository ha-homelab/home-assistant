# Portable library changelog

## [0.1.8] - Unreleased

### Changed

- No commit has merged since `v0.1.7` was published.

### Upgrade

TODO(release-owner)

### Security

TODO(release-owner)

## [0.1.7] - 2026-12-20

### Changed

- Add the All Curtains group and update the Matter manifest (#176).
- Document the planned eero IPv6 Thread visibility path for HA Core.
- Document LocalThings 0.42.0 setup and Range Local child lock limits (#173).
- Add guard-aware curtain voice controls and the LocalTuya reconnect fix (#166).
- Sync live retained switches and range notifications (#165).
- Expose the Guards switch group to Matter (#164).
- Report LG laundry errors and a dead cloud path, and add a countdown probe (#150).
- Notify on a finished LG laundry cycle and a silent cloud (#149).
- Carry one authored release version and placeholders (#154), read the authored base in the release tests (#156), pin the toolkit revision that proves a single-source base (#157), adopt the generated bundles and record the lock (#153), and re-render the vendored toolkit pin through waves #158–#183.
- Preserve battery SOC when MQTT inputs disappear (#107).
- Fix Dining lights omitted from household shutdown (#103).
- Document isolated ESPHome builds and verified rollout (#106).
- Retire launcher shortcuts for repurposed outlets (#104).
- add a navigation index for docs/.
- bind maintainer review to trusted workflow events.
- Restore Living bookshelf occupancy control (#97).
- Correct Recliner strip power and align its entity name (#92).
- Allow TV inactivity cutoff when off or unavailable (#90).
- Document Recorder HeatWave and local database recovery (#95).

### Upgrade

- These automation fixes are source configuration changes. The wheel and source
  distribution contain only the portable `notification_frame_cache` library,
  whose implementation is unchanged; they do not install Home Assistant
  configuration or firmware. Publishing this release does not deploy or restart HA.
- Install the LG wake and Dining Media guard packages together so the timer,
  helper and shutdown guards are present. Follow their deployment guides for
  configuration validation and reloads; hardware acceptance is separate from CI.

### Security

- No credential, endpoint or private installation data is added to release
  payloads. Existing package inventory and provenance checks remain required.

## Unreleased

- Add a native Home Assistant Core update entity backed by the independent k3s
  updater. Install sends a captured version/candidate approval once; progress
  survives a Core restart and release notes include the prepared PR.
- Keep stable-only discovery and the existing notification/dashboard actions.
  No update is installed during integration setup or release discovery.

## [0.1.5] - 2026-10-26

### Fixed

- Source configuration: restore the Living TV outlet for an explicit LG power-on
  request, confirm outlet power, then allow cold startup before ESPHome Wake-on-LAN
  and the discrete Harmony `PowerOn` fallback.
- Protect manual LG wake from inactivity shutdown with a two-minute grace timer
  and require two minutes of continuous outlet power before automatic shutdown.
  Explicit wake leaves room Sticky overrides unchanged; automatic outlet control
  continues to honor them.
- Expose the Bath 2 ESPHome relay through `light.bath_2`; migrate motion, schedule
  and shutdown targets and exclude its state changes from screen notifications.
- Extend room Sticky to scheduled lighting, energy-selected lights and all
  automatic curtain commands, including RF, delayed Wi-Fi fallback and motor power.
  Retire the 06:15 override reset; preserve independent rooms and manual controls.
- Source configuration: honor Living room Sticky throughout presence lighting,
  including manual-state reconciliation and absence shutdown.
- Recheck room Sticky before every motion lighting command, including delayed
  camera fades; shared Dining/Lobby and Hallway/Mishka lights respect both rooms
  without pausing unrelated sibling lights.
- Preserve manual ON provenance, existing motion timeouts and explicit controls;
  exercise the changes with Home Assistant runtime regression tests.

### Upgrade

- These automation fixes are source configuration changes. The wheel and source
  distribution contain only the portable `notification_frame_cache` library,
  whose implementation is unchanged; they do not install Home Assistant
  configuration or firmware. Publishing this release does not deploy or restart HA.
- Install the LG wake and Dining Media guard packages together so the timer,
  helper and shutdown guards are present. Follow their deployment guides for
  configuration validation and reloads; hardware acceptance is separate from CI.

### Security

- No credential, endpoint or private installation data is added to release
  payloads. Existing package inventory and provenance checks remain required.

## [0.1.4] - 2026-10-20

### Source-only vacuum features

- Add native Roomba fleet cards with separate battery sensors, supported controls,
  network diagnostics and passive local telemetry through the existing HA connection.
- Add an experimental authenticated relative-path image from complete new poses
  within an identified cleaning mission. This is uncalibrated odometry, not a
  house map; physical trace acceptance remains a separate commissioning step.
- Add capability-aware QRevo map controls and guarded position provenance for
  separately calibrated 3D views. Empty room selections never fall back to
  whole-home cleaning.
- Preserve bundled custom components during staging and document source
  installation, unavailable-image pairing, model limits and troubleshooting.

These features are in the tagged repository source only. The published wheel
and Python source distribution still contain the portable notification cache,
not a Roomba or QRevo installer. See `docs/roomba-experience.md` in the repository
source for the separate installation and commissioning procedure.

### Fixed

- Preserve complete notification frames up to one MiB when their network chunk also contains part of the next frame.
- Consume larger incoming chunks in bounded segments and recover from oversized incomplete frames without losing a split next-frame start marker.
- Correct the documented package source inventory to include its existing `LICENSE` input.
- Keep the four source-only battery cell-extrema sensors unavailable when all readings are missing or non-finite, and preserve their partial-reading calculations and recovery.
- Enforce configuration and assembled-inventory validation under Python `-O`, `-OO` and `PYTHONOPTIMIZE`; invalid recorder retention and changed script identities cannot pass by disabling assertions.

### Upgrade

Install the chosen beta wheel or source archive into an isolated Python environment and keep the private cache directory explicit. The cache API, private frame permissions, lock ownership, write throttle and cleanup behavior remain unchanged. Preserve the previous package for rollback. Configuration and validation-tool changes are source-only and require the separate reviewed overlay workflow. This release does not deploy Home Assistant configuration or services.

### Validation

Synthetic regression cases cover exact-limit frames, coalesced chunks and recovery at split markers. Subprocess tests cover configuration and build rejection with Python optimization enabled; isolated HA tests cover invalid cell readings and sensor recovery. Package installation and source checks do not establish live camera or notification-delivery acceptance.

### Security

Source validation no longer depends on removable Python assertions. Keep the cache directory private and retain the published package checksums. Frame files remain owner-only, the parser buffer stays bounded to one MiB, and distribution assets exclude household configuration, credentials, and private state.

## [0.1.3] - 2026-10-18

### Changed

- Document the notification cache and host-side maintenance flow with updated architecture and operations guidance.
- Preserve owner-only snapshot permissions in the source-only camera helper, including existing snapshots retained during rotation.
- Publish the unchanged portable notification-frame cache implementation under a new reviewed source revision.

### Upgrade

Install the exact notification-frame cache wheel or source archive into an isolated Python environment, keep the private cache directory explicit, and preserve the previous package for rollback. The camera helper is excluded from these distribution assets: operators who adopt that source change must update their separately managed helper. Its snapshot contract assumes the helper and snapshot-serving process use the same operating-system owner. No household configuration or service is deployed by this release.

### Security

The source-only camera helper retains temporary files at mode 0600 and repairs a retained snapshot to owner-only permissions instead of preserving mode 0644. A focused regression covers snapshot rotation and its permissions. The portable package inventory and runtime behavior remain unchanged; it still excludes endpoint-bearing helpers, household configuration and private state. Offline tests do not establish live camera or notification-delivery acceptance.

## [0.1.2] - 2026-10-17

### Changed

- Move installation-specific device identifiers and notification endpoints out of bundled examples into explicit external bindings.
- Reduce installation presentation metadata, use portable source references and correct script and runner guidance.
- License the original configuration and cache package under MIT and add required source-security checks and maintenance policies.

### Upgrade

Install the exact notification-frame cache wheel or source archive into an isolated Python environment and keep the private cache directory explicit. Existing installations must provide their own external device and notification bindings when adopting the examples. Preserve existing private configuration and the previous package for rollback.

### Security

Published examples avoid installation-specific endpoints and identifiers; packages retain the existing allowlisted portable cache inventory. Synthetic validation does not establish live camera, notification-delivery or household deployment acceptance.

## [0.1.1] - 2026-10-14

### Changed

- Validate each public release candidate with bounded, network-isolated fuzz campaigns against its exact source revision.
- Require positive engine execution counts, instrumented production code and validated seed corpora; retain source-bound reports and diagnostic evidence.
- Run deterministic seed and configuration checks in ordinary CI without starting mutation campaigns on betas.

### Upgrade

Use the existing installation procedure, preserve local configuration and keep the previous accepted package for rollback. This maintenance release updates release validation and does not change the application configuration format. Deployment and applicable device or integration acceptance remain separate from publication.

### Security

RC publication rejects absent or invalid source-bound fuzz reports. The fuzz runner bounds corpus paths, file types and size. No application vulnerability or new target-device acceptance is claimed by these tooling changes.

## [0.1.0]

### Added

- Package the existing notification-frame cache as an installable Python wheel
  and source distribution using an explicit three-file build inventory.
- Bind beta/RC package metadata and receipts to frozen version plans; require
  the bounded Linux frame-parser campaign before RC publication.

### Upgrade

install the exact archive into an isolated Python environment and
  supply a private cache directory explicitly. Existing household deployment
  and configuration tooling is unchanged and is not invoked by publication.

### Security

packages exclude household configuration, endpoint-bearing helpers,
  private state and child libraries. Synthetic tests do not establish live
  camera, notification-delivery or installation acceptance.
