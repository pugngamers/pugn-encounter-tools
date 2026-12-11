# PokeBot Turbo 3.1.0 — Release candidate

## Included
- True Trade, Copy Trade and Multi Trade for supported FireRed/LeafGreen local wireless sessions through the ESP32 receiver.
- Integrated receiver flashing and bundled pinned PokeLDN companion (v0.69.24); no separate companion download needed.
- Responsive fullscreen/windowed workspace and Ally X touchscreen navigation improvements.
- Intelligent Hunting and existing competitive target/queue features, including improved encounter search and controls.
- Existing backup, save-integrity and signed update protections retained.

## Requirements and limitations
- Supported ESP32 hardware and user-supplied lawful game files and local console keys are required for applicable trading features. No ROMs, saves or keys bundled.
- Windows internal Wi-Fi trading is not included. Ally X detection is informational; ESP32 is the supported Windows route.
- The experimental MT7922 helper, radio, driver and native transport are excluded from the installer.
- Internet is required for first-install support dependencies and compatible metadata preparation.
- Maintainer reported successful physical True Trade, Copy Trade, Multi Trade and flashing in preview. This does not establish clean-PC installation, migration or all-game coverage of this exact installer.
- Candidate only: review exact dependencies' redistribution/source obligations, test clean installation and migration, and sign the exact installer manifest offline using the existing enrolled publisher key before publishing. No live update feed generated in CI.
