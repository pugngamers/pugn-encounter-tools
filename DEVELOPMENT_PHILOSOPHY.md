# PokeBot Turbo — Development Philosophy and Product Charter

Adopted December 11, 2026. Applies to future development across the application, installer, emulator, hunting, game integrations and local wireless backends.

## Mission

Hunt. Catch. Trade. One application, one installation, one seamless experience.
Less configuring. More playing.

PokeBot Turbo is a modular Pokémon gaming platform, not merely a shiny-hunting bot. Our competitive advantage is delivering a dependable end-to-end workflow without requiring the player to become an emulator, RNG, firmware or networking specialist.

## Permanent engineering principles

1. **Simplicity first.** Easy Mode is the default. Use plain-language choices, sensible defaults, touch-friendly controls and clear next actions. Advanced Mode exposes deeper controls without burdening beginners.
2. **One installation, one application.** Automatically prepare authorized, verified dependencies. Avoid separate apps, unnecessary windows, repeated prompts and manual driver or firmware configuration. Clearly disclose any prerequisites, permissions or external hardware still needed.
3. **Automation by default, control by choice.** Automate routine configuration, selection, hunting, saving and connection recovery where proven safe. Preserve explicit user consent for consequential operations, meaningful status and cancellation.
4. **Stability before expansion.** Protect existing working workflows. Use isolated development branches, regression tests, controlled hardware validation and recoverable failure paths. Do not confuse a successful build with a physically validated feature.
5. **Modular game support.** Keep reusable UI, installer, emulator abstraction, session management, hunting orchestration, Pokémon data handling and trading infrastructure separate from game-specific encounter logic, RNG, save format and legality/transfer rules. Adding a game should primarily mean implementing and testing a compatibility module, not duplicating the platform.
6. **Transport independence.** Keep PokeLDN integration and the game/transfer compatibility layer separate from the physical wireless backend. Retain the verified ESP32 workflow as a fallback. Native internal-radio support must be opt-in or automatically selected only on independently validated hardware, with safe recovery and no security bypass. Do not silently force experimental hardware acquisition.
7. **Respect security and distribution rights.** No bundled unauthorized ROMs, saves, assets or firmware. Verify dependencies, document licensing and attribution, and preserve OS security protections. Keep kernel radio research non-installable until DMA isolation, teardown, signing and physical safety gates are satisfied.
8. **Measure outcomes, not feature counts.** Evaluate the complete first-time player journey and regression behavior, not just feature presence or raw speed. Do not advertise unmeasured timings or unsupported game/hardware compatibility.

## User experience acceptance targets (not measured claims)

| Metric | Target |
| --- | --- |
| Initial setup on a supported, clean Windows PC | 1–2 minutes under documented network and hardware conditions |
| Configure a first hunt with a preset | Under 30 seconds |
| First successful trade from a prepared compatible save and console | Within 5–10 minutes of initial setup |
| Separate applications required for routine workflows | Zero |
| Manual dependency or driver configuration for supported paths | Zero |
| External radio hardware on a validated native-radio device | Zero |
| Existing supported ESP32 workflows | No regressions |

Record cold vs warm install, download conditions, hardware/OS/game versions, required game prerequisites, elapsed time, user interactions and errors. Include failure and recovery scenarios. Shiny RNG completion time varies; do not promise a specific Pokémon or trade outcome within these targets. If a prerequisite or permission cannot be automated safely, explain it clearly rather than bypass it.

## Development roadmap

- **Phase 1:** Finish and validate adapter-free trading on the target Ally X MT7922 Windows platform; retain ESP32 as the production path until then. The current firmware/driver research is not a live radio implementation.
- **Phase 2:** Safe hardware detection, backend selection, guided fallback and verified restoration of normal Wi-Fi functionality.
- **Phase 3:** Clean-install, performance, accessibility, touch navigation, reliability, support documentation and release-rights review.
- **Phase 4:** Expand official Generation III compatibility (Ruby, Sapphire, Emerald), with game-specific test matrices.
- **Phase 5:** Expand ROM hack compatibility individually where supported and authorized.
- **Phase 6:** Evaluate additional Pokémon generations and emulation platforms, respecting different game formats and transfer protocols.
- **Phase 7:** Expand supported handhelds and other hardware through validated device/backend profiles.

Expansion phases are priorities, not support announcements. Native radio support does not itself establish new-game compatibility. PokeLDN/PKHeX/upstream contributions remain independently attributable.

## Definition of done

For each feature or game, document the reusable and game-specific boundaries, user-visible workflow, safety and security constraints, supported configurations, failure modes, regression tests and measured acceptance results. Prefer coherent batches over repetitive speculative builds. Release only after relevant physical/clean-install testing, distribution review and accurate documentation.

When a proposed feature creates unnecessary setup burden, duplicates a subsystem, weakens stability or prevents a supported fallback, redesign it before shipping.

**The test of a good feature is whether it lets the player spend less time configuring and more time playing.**
