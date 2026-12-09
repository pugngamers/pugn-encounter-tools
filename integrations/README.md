# RNG integration development branch

RC7 is the unchanged release-candidate baseline. This branch is a development branch in the public repository, not a public release. No installers, update feeds, or signed releases are published by its workflow.

## Implemented first integration
- Unmodified PokéFinder RNG/reverse-IV sources pinned at 98e82116b93ea7be5c77d45fcceef230e4cf8033, with copyright and GPL license retained. C++20 is scoped to the imported library, leaving the emulator target C++17.
- The native starter engine independently checks a selected Method 1 origin, reverse IV result, jump and distance against PokéFinder before replay. For tight profiles (up to 250,000 IV combinations), the engine also independently recovers every possible matching origin and compares the total count and earliest exact target with the existing full-cycle index, including zero-match results. It still uses the existing natural timing/calibration path, with no game memory writes.
- The native engine exports the actual verified starter party record as a separate diagnostic PK3 file. The PKHeX.Core companion reads such a file and reports checksum, trainer identity, PID, IVs, shiny and legality. It never writes saves or Pokémon data.
- PKHeX source is checked out at cd20cbed02fb817663cd52ee711418a5d4563a4c; upstream PKHeX.Core declares GPL-3.0-or-later. Source: https://github.com/kwsch/PKHeX. If distributing the companion, include applicable license, notices and corresponding source for the exact build.

## Gates before release
1. Both OS reverse recovery parity tests and native integration tests pass.
2. Compare real Balanced/Strict target logs with PokéFinder; verify PK3 export against native identity and PKHeX legality for all three starters and each supported FR/LG revision. Synthetic checks are not substitutes for these ROM tests.
3. Integrate the companion into the existing UI and packaging only after passing actual-record tests; require explicit opt-in for any non-natural RNG manipulation. Existing natural hunting remains fallback. No direct RNG writes implemented here.
4. Test wild hunts separately (encounter method/timing differs); protect cloud save, queue, and save integrity regressions. Validate any faster acquisition against actual emulator behavior. Legality does not prove natural acquisition.
