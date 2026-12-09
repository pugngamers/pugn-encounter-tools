# Third-party provenance and publication gates

This is an engineering inventory, not a legal clearance. Keep the repository private until redistribution rights are confirmed. The root and app GPL-3.0 notices apply to the upstream bot and its modifications; they do not grant rights to third-party game material.

| Component | Provenance and status |
|---|---|
| PokéBot Gen3 | https://github.com/40Cakes/pokebot-gen3 — upstream GPL-3.0 notice and attribution retained. |
| Game-derived JSON tables | `modules/data/extract.py` reads supported game ROMs, including translated text. 2.5.6 omits all 4,540 nonempty localized ability, move and item descriptions, keeping the compatible schema and remaining numerical/name fields. Regression tests check that non-description fields are unchanged. Distribution rights for the remaining extracted content have not been established. Historical commits still contain the removed prose. |
| Symbol tables and map constants | `modules/data/symbols/Readme.md`, `fetch_symbols.py`, and `modules/data/get_pret_maps.py` identify pret projects. Separate rights review remains open. |
| Game sprites | Candidate uses neutral placeholders; original game artwork and ROMs are not intentionally bundled. Branding/icon still needs review. |
| Confetti | 2.5.5 removes the minified tsParticles bundle and its reference; replacement is original code distributed with this project. Earlier private Git history still contains the old bundle. Review history before any public visibility change. |
| Legacy web overlay | References jQuery 3.7.1 on CDNJS with integrity attribute; not bundled. Upstream https://jquery.org/license/ . |
| API documentation | References Swagger UI 5.11.0 on unpkg; not bundled. Upstream https://github.com/swagger-api/swagger-ui . Remote script provenance/integrity review remains open. |
| Ed25519 implementation | `cryptography==51.0.1` is downloaded via PyPI; upstream Apache-2.0 OR BSD-3-Clause license (see https://cryptography.io/en/stable/license/). The publisher key is enrolled separately. |
| Python, pip dependencies, libmGBA | Downloaded during installation, not bundled in the setup payload. Review exact versions, provenance and license terms, including https://github.com/hanzi/libmgba-py . |
| Celio | Optional user-supplied component, not redistributed. |

## Update security

The 2.5.5 candidate checks HTTPS destinations, repository-specific release paths, exact size and SHA-256, embedded archive hash, and release version/repository. 2.5.6 additionally verifies a signed Ed25519 manifest against the embedded publisher public key; first-install trust and runtime dependency integrity still require separate review. Protect repository access, require MFA and restrict release permissions. Private keys are kept offline from GitHub Actions. Authenticode signing, initial trust, dependency locking and live signed update tests remain open. 2.5.4 clients do not yet enforce the new redirect and embedded repository checks. Test migration on actual Windows; a private repository cannot serve the existing anonymous updater.

## RNG integration
- PokéFinder reverse RNG sources at 98e82116b93ea7be5c77d45fcceef230e4cf8033, GPL-3.0-or-later; notices retained in vendor directory. Linked engine distribution requires corresponding source, notices and build scripts.
- PKHeX.Core companion at cd20cbed02fb817663cd52ee711418a5d4563a4c, GPL-3.0-or-later; include license and corresponding source (including companion source and build instructions) for exact distributed version. Review .NET self-contained runtime notices and redistribution terms before shipping. No legal clearance asserted.
