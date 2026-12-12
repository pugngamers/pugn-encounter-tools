# Private RC, reuses already built/verified native engines and pinned PokeLDN.
param([ValidateSet('3.1.0','3.1.1')][string]$Version = '3.1.0')
$ErrorActionPreference = 'Stop'
$Setup = "dist-rc/PokeBot_Turbo_${Version}_Setup.exe"
Set-Location (Join-Path $PSScriptRoot '..')
function Check-Exit([string]$Task) {
    if ($LASTEXITCODE -ne 0) { throw "$Task failed (exit $LASTEXITCODE)" }
}
python -m pip install --disable-pip-version-check cryptography pycryptodome==3.24.1 trio==0.35.0
Check-Exit 'Release test dependencies'
python -m unittest discover -s release_tests -v
Check-Exit 'Complete release regressions'
New-Item -ItemType Directory -Path rc-native | Out-Null
Copy-Item build-modern/Release/pugn_frame_bench.exe rc-native/
Copy-Item build-legacy/Release/pugn_frame_bench.exe rc-native/pugn_frame_bench_0102.exe
Copy-Item mgba-reference/LICENSE rc-native/mGBA-0.10.5-LICENSE.txt
Copy-Item mgba-legacy/LICENSE rc-native/mGBA-0.10.2-LICENSE.txt
Copy-Item dist-checker/PugN.PKHeXCheck.exe rc-native/
Copy-Item upstream-pkhex/LICENSE rc-native/PKHeX-LICENSE.txt
Copy-Item engine3/vendor/pokefinder/LICENSE rc-native/PokeFinder-LICENSE.txt
python build_release.py --repo pugngamers/pugn-encounter-tools --version $Version --external-metadata --native-folder rc-native --pokeldn-archive third-party-stage/pokeldn-windows-x64.zip --pokeldn-source third-party-stage/pokeldn-source.zip --out dist-rc
Check-Exit 'Build 3.1 installer candidate'
python release_tests/verify_external_payload.py $Setup
Check-Exit 'Verify external metadata policy'
python release_tests/verify_31_candidate.py $Setup $Version
Check-Exit 'Verify complete USB companion and experimental exclusion'
$env:PBT_SETUP_TEST = (Resolve-Path $Setup).Path
Push-Location build
try {
    go test -count=1 ./installer
    Check-Exit 'Installer tests'
    $env:PBT_WINDOWS_PROVISION = '1'
    go test -timeout 30m -count=1 -run '^TestWindows(Provision|UninstallRegistry)OnDisposableRunner$' -v ./installer
    Check-Exit 'Windows provisioning and uninstall'
} finally {
    Pop-Location
    Remove-Item Env:PBT_WINDOWS_PROVISION -ErrorAction SilentlyContinue
    Remove-Item Env:PBT_SETUP_TEST -ErrorAction SilentlyContinue
}
# Source snapshots for review and matching release source. No secret material,
# ROMs or private signing key copied by this script.
git archive --format=zip "--prefix=PokeBot-Turbo-$Version/" "--output=dist-rc/PokeBot_Turbo_${Version}_Source.zip" HEAD
Check-Exit 'Archive exact candidate source'
git -C mgba-reference archive --format=zip --prefix=mgba-modern/ --output="$env:GITHUB_WORKSPACE/dist-rc/mGBA-modern-source.zip" HEAD
Check-Exit 'Archive modern engine source'
git -C mgba-legacy archive --format=zip --prefix=mgba-legacy/ --output="$env:GITHUB_WORKSPACE/dist-rc/mGBA-legacy-source.zip" HEAD
Check-Exit 'Archive legacy engine source'
git -C upstream-pkhex archive --format=zip --prefix=PKHeX/ --output="$env:GITHUB_WORKSPACE/dist-rc/PKHeX-source.zip" HEAD
Check-Exit 'Archive PKHeX source'
if ($Version -eq '3.1.1') { Copy-Item RELEASE_NOTES_3.1.1.md dist-rc/ } else { Copy-Item RELEASE_NOTES_3.1.md dist-rc/ }
git rev-parse HEAD | Set-Content -Encoding ascii dist-rc/SOURCE-COMMIT.txt
Check-Exit 'Record exact candidate revision'
Write-Host '3.1 RC staged. No public release, signature or update feed created.'
