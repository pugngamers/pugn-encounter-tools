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

## Live local validation (Linux mGBA 0.10.5, Python bindings 0.2.0)

Ran the exact uploaded ROM from new game through the opening and tutorial double battle using simulated GBA buttons, no memory writes. At frame 40461, player count changed to 1, species 398 resolved to Beldum, level 10, HP 29/29 and PID nature 21 (Gentle). In-game summary independently showed Beldum, level 10, Gentle, HP 29/29. At frame 46003, opponent party contained species 794 and 504 at level 7, resolving to Inkay and Skorupi, with HP 25 and 23 respectively and battler count 4. The battle screen displayed both correct species/levels. At frame 46821 gMain.inBattle byte was 0x02. At 52691, after victory and exit, the byte was 0x00 but flags (0x0040000d), count (4) and the enemy buffer persisted. Gate on gMain.inBattle and reject transitions/finished battles; opponent party is not necessarily the active battler list. Nature/HP/identity verified on Beldum; exact IV/EV values, shiny positives, wild hunting, save persistence and Windows UI remain unverified. The native Linux version differs from the Windows runtime; no ROM, save, raw RAM or game screenshots committed. Original uploaded ROM SHA256 unchanged.

## Further local validation and encounter assist

Advanced the disposable game through Shadow Base, the ice puzzle and a rival single battle in Frozen Heights. At frame 66504 the opponent was Gible (species 496, level 10, HP/maxHP 34), positions 0/1, slot index 0, 88-byte battle record matching species, PID, OT ID, level and all six IV fields from the separate 100-byte party record. Battle flags 0x0C identify a trainer battle; it must not count as a wild encounter. The exact ROM's Thumb shiny predicate at 0x0804449C XORs the high/low halves of the two inputs and compares to 15, accepting <=15. The predicate is verified statically; no naturally shiny specimen has yet been observed. The game then completed an in-game save at Frozen Heights. Battery file 131088 bytes (128 KiB plus 16-byte clock trailer), loaded into a fresh emulator process with no initial state; party count 1 and the same Beldum at level 11 were recovered. Preserve the full battery save and do not run vanilla flash validators over it. No ROM, raw save or screenshots are included in this commit.

The new read-only assist counts ordinary wild battles only after three stable active-record cross-checks, handles doubles, and pauses on a shiny or six perfect IVs. It never flees, catches, or walks automatically. Wild flag combinations 0/1/4/5 remain a conservative hypothesis pending a real grass encounter; synthetic tests cover boundaries, duplicate prevention, incomplete doubles, stale PID and trainer exclusion. Windows integrated UI still untested. Do not publish as full Unbound support yet.
