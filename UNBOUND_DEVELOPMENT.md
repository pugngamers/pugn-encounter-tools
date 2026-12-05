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
