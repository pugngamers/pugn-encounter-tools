# 3.1 Local wireless development
Baseline: published v3.0.0 source (257c3e4206c6c365324e5c6c639ae37e3dd1ad83). No changes to stable release or updater.
## First milestone
USB enumeration and explicit idle-radio HELLO/INFO probe only. No automatic serial opening, no firmware writes, no console keys, no trading or emulator changes. The handshake may reset a board or interrupt a live radio session; close other radio apps first. A response proves serial communication only, not console connectivity.
The PokeLDN public hardware specification documents USB serial, COBS/CRC framing and INFO. Reference: https://decryptu.github.io/pokeldn/hardware_esp32.html . PokeLDN code is AGPLv3; no upstream implementation or firmware is bundled here. Evaluate obligations before integrating any upstream code. GB-Link Switch LDN is another reference, with distinct protocol and license. Do not assume interoperability.
## Physical test
Install pyserial in an isolated Python environment; run app/local_radio.py without args to list COM devices. Plug in one spare board and compare the list. Identify exact chip and USB interface before choosing any firmware. If compatible PokeLDN radio firmware is already installed, close other radio apps and run app/local_radio.py --port COMx. Otherwise do not probe a board controlling another project. Firmware choice and backup/restore will be a separate explicit step.
## Next gates
1. Confirm exact board and real USB handshake. Prefer ESP32-S3 native USB if available, classic WROOM-32E also a documented target.
2. Measure radio reliability, then implement isolated LDN discovery and session lifecycle with authorized local provisioning. Do not copy or collect console keys.
3. Use a separate game-specific backend for FRLG; confirm ordinary two-way trades and actual save persistence, no automatic save edits. Preserve Celio fallback. Reuse existing cloud save guard and snapshot/import journal concepts; do not import foreign save formats without explicit validation.
4. Add trade UI, cancellation, reconnection, and verification. No distribution until physical testing and upstream license review.
5. Share transport interfaces with separate Ally controller/emulator projects; actual HID and LDN remain different. Generic emulator multiplayer has separate latency and protocol requirements.

## Physical USB result (2026-12-09)
Maintainer confirmed ESP32-S3 revision v0.2, 16 MiB flash, 8 MiB PSRAM, COM5 native USB. Full original flash backup retained locally. PokeLDN v0.69.24 radio image flashed and verified. HELLO/INFO succeeded with protocol 1, firmware 1.13.0 (reported radio revision 0), exit 0. No console communication tested. New optional --port COM5 --health 30 checks repeated STATUS replies and counter deltas without joining or sending Wi-Fi packets. Native USB ignores baud setting. Reference: https://decryptu.github.io/pokeldn/hardware_esp32.html .

## Physical health result
30 STATUS responses passed; median host-observed 103.44 ms, max 116.59 ms (includes read timeout), all four error counter deltas zero. Next: --port COM5 --scan listens on 1, 6 and 11 twice, three seconds each, counts only vendor action advertisements and RSSI; no identifiers logged, no keys or association. Compare own console menu closed vs hosting. No advertisements is inconclusive; detection is not proof of device identity or connection.

## Physical reference trade result (2026-12-09)
Maintainer reports a completed FireRed/LeafGreen trade with a physical Nintendo Switch using separately installed PokeLDN v0.69.24 desktop and radio 1.13.0 on ESP32-S3 COM5. Hosting scan: 56 advertisements on channel 1, best RSSI -39 dBm; non-hosting scan: 0. Reference log confirms network join (2.1 s), connection (2.5 s), RFU handshake (10.8 s), trainer cards (18.8 s), trade room entry (19.9 s), seating (21.7 s). The maintainer confirmed trade completion; final trade log and persistence after save/restart have not been reviewed. This is a reference implementation test, not a PokeBot-native trade. No keys, trainer IDs, MAC addresses, saves or external executables are stored in this repository. Next: verify received Pokémon after normal save/reopen, review upstream interfaces/license, and test isolated trade handoff with explicit approval before any active profile writes.

## Persistence confirmation
Maintainer confirmed the received Pokémon remained present after normal save, game closure and reopening on the physical Switch. Reference trade end-to-end persistence gate passed by maintainer report. Native PokeBot profile integration and bidirectional collection accounting remain untested.

## First integrated preview
Batch includes tested 3.0.1 Direct RNG wild and single automatic capture changes (app and regression tests only; no 3.0.1 publication workflow). Trading menu opens a saved-collection selector, verifies and archives one explicit copy, launches a separately installed PokeLDN desktop, then checks an explicitly selected received PK3. No keys read, no upstream binaries or code bundled. Source save remains unchanged. This is a copy-only file handoff, not an atomic transfer; no automatic import, deletion, consecutive trade, or host/console selection automation. PokeLDN upstream LICENSE is AGPLv3 at v0.69.24; separate application launch avoids embedding upstream code, but distribution review remains. Preview only, no feed. Test on a disposable copied profile with ordinary Pokémon first.

## First-floor false-positive fix
User reproduced the trade-area warning at Viridian Pokémon Center 1F. Source inspection confirmed gReceivedRemoteLinkPlayers (bool8) and gLinkTransferringData (u8) were incorrectly read as four-byte words. Read exactly one byte for each flag and sLinkOpen, four for gLinkCallback. Preserve all map and active link guards; include map and active indicator names in errors. Automated tests cover adjacent nonzero bytes, 1F/2F/link rooms and active flags. Physical retest pending.
