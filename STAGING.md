# Private staging

Build: `python build_release.py --repo pugngamers/pugn-encounter-tools --version 2.5.8 --external-metadata --out dist`

Verify: `python release_tests/verify_external_payload.py dist/PokeBot_Turbo_2.5.8_Setup.exe`

Do not change visibility or attach releases yet. This is a private test candidate. A manually verified migration is required for existing users because the updater binds signatures to the old repository. Full dependency locking, clean onboarding, final signature and live public delivery are not verified.
