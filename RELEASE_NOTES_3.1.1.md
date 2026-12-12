# PokeBot Turbo 3.1.1 — maintenance candidate

## Changes
- Remove summary-panel geometry feedback in Intelligent Hunting and Trading; preserve responsive layouts and touchscreen navigation.
- Default Direct RNG on for supported single shiny starter/wild hunts and eligible route queues; persist explicit per-profile preferences. Easy and Advanced modes share the preference. Incompatible manual hunts remain natural without changing requested filters.
- Display an explicit verified-result action, contextual starter/wild instructions, and a prominent load button. Preserve independent verification, confirmation, checkpoint and save guards, and previously approved automatic capture.
- No new native emulator, radio, driver, or trade protocol changes. USB ESP32 trading remains the supported Windows path.

## Acceptance and release gates
- Windows and Linux UI workflow 48904345706 passed 26 tests each at eadda5347e1a22d25029fbf755de2278c80a91b2.
- Maintainer reported the final three-file maintenance test patch worked on the Ally X; this is user-reported acceptance, not verification of every supported ROM or the packaged installer.
- This staging workflow rebuilds both pinned native engines, checks the pinned PokeLDN archive, runs full regressions, validates payload/exclusions and tests Windows provisioning/uninstall. Test the exact staged installer and migration on a backed-up profile before release.
- The external-metadata build intentionally emits no live manifest. Distribution/source/notice review remains open (app/THIRD_PARTY_REVIEW.md); an existing public release does not establish clearance. Only after clearance and exact-installer validation may the enrolled publisher sign the update manifest offline. Do not upload the private key or publish an unsigned update.
- No experimental MT7922 internal Wi-Fi code or native Windows driver is shipped. Stable v3.1.0 remains untouched.
