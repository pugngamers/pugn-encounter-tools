# 2.5.9 first-install acceptance criteria

- Fresh Windows user, no prior installation, no compatibility cache or imported backup.
- Obtain support data through a documented authorized source or implement a per-ROM local generator; no redistribution of uncleared data.
- Current extractor is not standalone: it requires six Emerald language variants, four other rev-1 games and symbol tables. Split generation by exact supported ROM and game-specific schema, remove dependence on unrelated games, audit source provenance, and verify generated data with semantic and regression fixtures before enabling gameplay.
- Verify actual fresh profile selection, battle encounter, shiny and IV decoding, save/reopen and update from 2.5.8. Synthetic fixtures and successful installer provisioning alone are insufficient.
- Maintain compatibility-cache validation and never write to input ROM or existing saves.
- Publish only a tested signed build once remaining rights and dependencies are addressed.

This patch improves authorized input and setup UI only. It deliberately does not claim ROM-only onboarding is solved.
