# PugN Encounter Tools

Private release staging candidate. Independent encounter automation, controller support and local cloud saves. Based on [PokéBot Gen3](https://github.com/40Cakes/pokebot-gen3), GPL-3.0. See LICENSE and app/UPSTREAM_README.md for upstream attribution. Not affiliated with Nintendo or The Pokémon Company.

No ROMs, original game art, personal saves or private signing keys are provided. The candidate needs a separately authorized matching compatibility metadata folder; a ROM by itself is not sufficient. Remaining game-specific source rights and trademark clearance have not been established.

The candidate build only produces a private metadata-free installer, with no release feed. Build and test before considering publication. Windows x64 only. Initial EXE is not Authenticode-signed.

## First-time installation limitation

Version 2.5.8 requires separately authorized matching support files, even on a clean PC. A ROM alone cannot produce them yet. The 2.5.9 development branch adds verified local ZIP/folder import, original-source table normalization and clearer setup status, but does not yet provide a ROM-only data generator. Do not use unofficial downloads or bypass the integrity checks. Full clean-PC automation onboarding remains a release gate.

### Compatibility source for the 2.5.9 candidate

The 48 original support files match the original private baseline at upstream revision [40Cakes/pokebot-gen3 `d8c6a71378c2592e6e0dbf97790a99f913cc546d`](https://github.com/40Cakes/pokebot-gen3/tree/d8c6a71378c2592e6e0dbf97790a99f913cc546d/modules/data). The importer can normalize LF/CRLF and remove descriptions from the three affected tables; all final bytes must match the existing manifest. The automatic preparation test candidate discloses the network requirement in Setup and retrieves the pinned reference directly from GitHub on first launch if no verified cache exists. It verifies every required file, deletes the temporary archive and opens the application without further prompts. Retry and Close are displayed only on failure. Manual ZIP/folder imports are no longer exposed in first-launch UI. Internet access is required for initial preparation. No ROMs, saves or support archive are uploaded or bundled. Public deployment of this retrieval option remains conditional on documented source authorization. This reference establishes technical provenance only, not permission for use or redistribution. Do not import files you are not authorized to use.
