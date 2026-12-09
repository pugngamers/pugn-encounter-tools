# PugN 3.0 — B80 RC1 release readiness

Feature freeze: B79.11 (7cbd0b9a9ad7c11ddbe9d041374f1a3c13886d4c). The maintainer reports B79.11 works perfectly, following starter competitive preset testing. Development CI run 48282257551 completed successfully in reference, UI-patch, and Windows jobs. This does not establish full clean-PC installer or real-ROM regression coverage.

## Candidate scope

- FireRed v1.1 and LeafGreen v1.1 wild/starter Intelligent Hunt; FireRed v1.0 starter-only. LeafGreen remains a development compatibility candidate until explicit real-ROM wild, shiny, automatic capture/save and starter regression results are recorded.
- Easy mode on launch, Advanced mode with editable competitive presets and search limits, theme selection, wheel scrolling, Shiny ON/OFF, route filtering, competitive queue and team acquisition, verified starter species targets.
- No new gameplay features during release freeze. Legacy hunt access remains intact.

## Staging and validation

- Previous installer-staging runs (including 48282254534) reported failure with no jobs returned by GitHub. Exact server-side cause not established. An explicit push trigger was attempted in d93b577 but the standalone workflow again failed before jobs started (48286805633). RC1 consolidates installer staging into the successful hybrid-engine Windows job after its development tests and artifacts, reusing the native binaries. The duplicate standalone workflow is retired from the development branch. No stable branch changes.
- Installer CI must complete native builds for both mGBA identities, native self-tests, WARP replay, complete Python regressions, external payload verification, and Windows disposable-runner installation/provisioning/uninstall tests.
- Verify clean Windows first launch and metadata preparation on a physical machine. Test migration from v2.5.91 only on a backed-up disposable profile; verify save collection, settings and profile integrity before and after. Record results.
- Test ordinary update check and signed update migration on a dedicated test channel before changing any live update feed. The private staging build intentionally emits no signed update manifest and is not a public installer.
- Physical multi-instance, team acquisition and FireRed/LeafGreen regression coverage must be documented; do not treat CI as actual game validation.
- Distribution review remains open: app/THIRD_PARTY_REVIEW.md. Confirm rights to metadata retrieval, map constants, branding, and notices/source obligations before publication. Public visibility is not clearance.
- Offline signing key stays on maintainer's machine. Once clearance and testing are complete, validate a publishable payload and sign its exact manifest offline. Never publish staging artifacts as a public release or weaken signature checks.

## Release status

B80 RC1 staging only. No release, tag, signed feed or production update is authorized by this commit. Stable channel remains unchanged.

- The first merged workflow (963c185, run 48287034795) failed before execution because the installer test regex suffix was corrupted by a string replacement. Restored the B79.11 workflow and inserted the installer steps literally, verifying the complete block and unchanged reference job. No gameplay changes.

- Run 48287945720 was also rejected before jobs started despite restoring the complete installer block. Preserve the exact B79.11 workflow and add only a PowerShell script invocation plus private staging artifact upload. Script retains full regression, payload, provisioning and uninstall checks; uses hosted runner's Python and Go, reports their versions. Underlying reason for second rejection is not available from job logs.

## B80 RC2 — physical migration finding

RC1 CI passed (48288152227), but maintainer physical installation reported an untracked collision at intelligent_engine/mGBA-0.10.2-LICENSE.txt. Earlier preview overlays added exact application files without recording ownership in the old installer marker. RC2 recognizes only exact known preview component paths when the new verified payload supplies a regular replacement; full original directory retained in transactional backup, unrelated custom collisions remain blocked, and no user data path is added to the exception. Adds synthetic migration regression plus real Windows staging regression. No gameplay changes. Physical retry and signing/distribution gates remain outstanding.

## B80 RC3 — installed cloud profile access

RC2 CI passed and the maintainer reached the installed app, but the historical local-test-only cloud flag guard prevented Intelligent Hunting from opening. Normal installed profiles now allow automatic startup download and shutdown upload settings; no settings are rewritten. Pending cloud restores/imports and Celio trades still block hunting at open/start/apply and queue launch. Isolated previews retain the original restriction. Cloud settings and shutdown are blocked during active capture as appropriate. Add regression tests for all cloud toggle combinations, pending operations, and isolated previews. Actual cloud-enabled hunt and save/export verification remain required. No RNG algorithm changes or public release.

## B80 RC4 — extended starter horizon

Raise the native and Python starter limit from 262144 to 524288 frames; Maximum preset uses the new ceiling and Deep stays at 262144. Quick and wild limits unchanged. No competitive filter relaxation. Both installed engine variants must pass the new ROM-free starter limit check. GUI exact-target hunts skip replaying closest shinies that cannot be exported and report the next mathematically predicted exact delay, if any; the native verification gates remain unchanged. Actual extended replay needs physical validation. RC3 CI passed; no public release or signing changes.

## B80 RC5 — indexed competitive starter depth

Deep targets Balanced IVs with 536,870,912 frames; Maximum targets Strict IVs with 4,294,000,000 frames (near full 32-bit cycle, with counter safety margin). Quick, Extended and wild presets unchanged. Exact nature and IV gates remain intact. Full-period shiny indexing selects the earliest candidate, independently cross-checked over up to 524,288 frames; actual native execution and second replay are still mandatory and may take hours or days. No strict match is guaranteed for a specific trainer ID. Adds bounded progress output, confirmation, native safety checks and regression coverage. Private staging only; physical long-delay validation remains outstanding.

## B80 RC6 — mode-correct starter search presets

Maintainer screenshot showed a starter search at 8,388,608 (wild Deep), with a predicted exact Balanced match at 666,999,374. Deep starter is now 2,147,483,648; Maximum remains 4,294,000,000. Translate recognized preset values when switching encounter mode or restoring stale limits; preserve custom valid limits and automatic queue jobs. Applying a Balanced or Strict shiny starter recommendation raises the horizon without reducing a larger existing limit. Advanced launch displays actual starter horizon. Explain full-cycle infeasibility separately from execution-window misses. Private staging; native long-delay replay still unverified.

## B80 RC7 — Windows pointer-based wheel routing

Route real Windows wheel events using actual cursor position; pre-class modal forwarding on main-window widgets prevents focus-delivered events being consumed before reaching the hunt dialog. Empty margins and canvas space route to the visible scroll area, native lists retain their own scrolling. No application-wide bind_all or OS hooks. Main-window tags are removed after the last modal closes. Added synthetic margin, stale-coordinate, native-list and cleanup regressions; actual Windows mouse input still needs maintainer validation. No hunting algorithm or preset changes.

## RNG integration batch candidate
Maintainer confirmed Balanced Direct RNG starter, inspector and corrected scrolling. Strict no-match is expected for tested trainer identity. Wild verification and opt-in native entry RNG prototype are new and require real FireRed/LeafGreen checks. Public publication remains blocked by distribution review, physical installer/migration/queue testing and offline signing. Do not ship the experimental preview as a public installer.

## Maintainer acceptance and release freeze — 2026-12-09

Maintainer reports the latest wild Direct RNG preview worked perfectly and requests release. Record this as user-reported acceptance, not independent validation of every species, game, queue, capture or migration. Build 48409492505 at 958648417bd8af927321d2e40360847bd05dc5ed passed all six jobs and produced isolated preview artifact 16337831319 and staging installer artifact 16338306016. The latter includes starter Direct RNG and native wild hunts with PKHeX; direct wild remains preview-only. Freeze game logic at the tested commit. The next candidate adds installer test coverage and release documentation only. Existing v2.5.91 feed remains live; source/notice clearance, physical installer test, and offline signing are outstanding. No public release tag created.

## Physical installation acceptance
Maintainer reports the 3.0 staging installation runs correctly after the requested upgrade test. Record user-reported acceptance of the installed candidate, not proof of all save/cloud/queue cases. Run 48413703238 failed before jobs started: inspection found a malformed inline PowerShell regex caused by replacement-string interpolation. Restore the known passing workflow and invoke a separate validation script. No application or gameplay changes. Distribution clearance and offline signing remain open; stable feed unchanged.

## Production preparation
Maintainer explicitly confirms redistribution authorization. This is the maintainer's confirmation, not an independent legal determination. Final installer validation run 48414258449 passed all six jobs; maintainer also reports the update installed correctly. Package the identical tested EXE without changing app code, preserve external metadata exclusions, include exact corresponding source and notices, and generate an unsigned manifest bound to its SHA-256. Offline signing and public upload remain manual; do not publish unsigned manifest. Direct wild remains preview-only. Release tag should identify tested source commit 257c3e4206c6c365324e5c6c639ae37e3dd1ad83.
