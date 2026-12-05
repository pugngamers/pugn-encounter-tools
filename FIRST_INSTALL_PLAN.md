# 2.5.9 first-install acceptance criteria

- Fresh Windows user, no prior installation, no compatibility cache or imported backup.
- Obtain support data through a documented authorized source or implement a per-ROM local generator; no redistribution of uncleared data.
- Current extractor is not standalone: it requires six Emerald language variants, four other rev-1 games and symbol tables. Split generation by exact supported ROM and game-specific schema, remove dependence on unrelated games, audit source provenance, and verify generated data with semantic and regression fixtures before enabling gameplay.
- Verify actual fresh profile selection, battle encounter, shiny and IV decoding, save/reopen and update from 2.5.8. Synthetic fixtures and successful installer provisioning alone are insufficient.
- Maintain compatibility-cache validation and never write to input ROM or existing saves.
- Publish only a tested signed build once remaining rights and dependencies are addressed.

This patch improves authorized input and setup UI only. It deliberately does not claim ROM-only onboarding is solved.

Reference-source import candidate: the 48 original Git blobs match the original baseline at upstream revision d8c6a71378c2592e6e0dbf97790a99f913cc546d. Forty-five remained unchanged, and three had their localized descriptions cleared. Exact-byte normalization and local ZIP/folder import are now being tested. Still verify actual clean-PC import against the publisher manifest and resolve authorization; no ROM-only generation claim.

Maintainer reported successful first-time setup, authorized archive import and gameplay/save testing of commit 7290b2c. GitHub Actions verified 44 regression tests and all 48 support files from fresh folder and ZIP inputs. Final UI changes require new candidate testing; the earlier report is not a test of this new build.

Online preparation test candidate: the maintainer requests no manual ZIP download or import for ordinary users. Add an explicit, user-confirmed fetch of the pinned upstream reference, strict HTTPS endpoint, bounded temporary download, existing exact file verification, and offline fallback. Test network failure, invalid input, cached reuse, and actual clean Windows online onboarding. This is not ROM-only generation and not approval to redistribute or to offer the reference publicly; document authorization before publication, or replace it with a cleared endpoint/local generator.

Maintainer reported successful online preparation on commit 5990cd2. The next test candidate removes the separate support-download confirmation, manual import buttons and success popup. Installer choice text discloses automatic GitHub preparation and the internet requirement. Only Retry/Close appear after failure; a verified cache skips the preparation UI entirely. Manual import functions remain internal for tests and maintenance, not exposed in the normal setup. Automatic retrieval remains a test-only workflow until documented authorization and final clean-PC verification.
