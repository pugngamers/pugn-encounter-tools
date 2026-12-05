# 2.6.0 — Unbound compatibility development

Target: Pokémon Unbound 2.1.1.1, exact local fingerprint in app/modules/unbound_identity.py.
Header BPRE / FireRed rev 0 does not identify the hack. The user-provided ROM is never committed, packaged, or transmitted. Identity uses both SHA-1 and SHA-256; only the exact target is recognized. Reference corroboration: https://github.com/lidor30/pokedaisy/blob/main/PLAN.md (version/fingerprint prefix and discussion of retained FireRed memory layout; no code copied). A matching header is not evidence for safe automation.

## Milestones

1. Exact identity, reject accidental vanilla execution even with the custom ROM allowlist; isolated mGBA boot smoke test. No support claim yet.
2. Separate Unbound ROM/profile identity and exact-build memory layout. Confirm party/enemy structures, battle state, species IDs, IV and shiny calculation against visible live encounters. Use read-only probes and synthetic fixtures; no game data redistribution.
3. Manual profile launch and save/state isolation; verify battery save and reopen against disposable profiles. Keep cloud/Celio and unsupported vanilla modes disabled until validated.
4. Read-only encounter monitor, then single-encounter stop, random encounters and shiny hunting; test normal, shiny, double battles and unknown IDs. No blind FireRed fallback.
5. Additional modes individually after map, script and item layouts are validated. Regression-test every existing game, test a clean install and the signed update path.

## Running the local probe

Use the existing installed Python runtime on Windows (mGBA already installed), and the source checkout of this development branch. Run app/unbound_probe.py with the path to the user's own ROM; --identity-only needs no emulator. It boots a temporary copy for 600 frames with no inputs, no profile, no battery save and no writes to game memory. A successful smoke test confirms core load/frame advancement only, not gameplay or encounter correctness.

Current release 2.5.91 remains stable. No release from this development branch until live validation and third-party rights review.

## Integrated preview

Manual session uses a distinct UBNE0 profile identity, locally derived species names, bounded read-only CFRU candidate buffers, provisional PID nature and shiny XOR (threshold 16), and separate local battery saves. The UI intentionally labels enemy buffer data as potentially stale. No input automation, cloud, Celio, save import or vanilla symbols. Sources for layout hypotheses: https://github.com/Skeli789/Complete-Fire-Red-Upgrade/blob/master/BPRE.ld and include/pokemon.h; https://github.com/Zannael/PUSE/blob/master/CHANGELOG.md documents CFRU shiny convention and party record size. Exact ROM static check found references to the five selected RAM addresses and a stride-11 species table at 0x166A98C ending before record 1294. No ROM-derived text tables are committed. Local test here had no mGBA library, so real Windows gameplay and RAM validation remain mandatory. A single preview installer is produced by the development workflow. Test on a disposable Windows account, create a new Unbound profile, play to a battle, save in-game, close/reopen, and use the monitor-report button during the battle. Do not publish or use an existing important save until verified.
