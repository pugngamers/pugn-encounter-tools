# Private staging only; no publishing, signing or live update changes.
$ErrorActionPreference = 'Stop'
Set-Location (Join-Path $PSScriptRoot '..')
function Check-Exit([string]$Task) {
    if ($LASTEXITCODE -ne 0) { throw "$Task failed (exit $LASTEXITCODE)" }
}
python --version
Check-Exit 'Python version'
go version
Check-Exit 'Go version'
python -m pip install --disable-pip-version-check --only-binary=:all: cryptography==51.0.1
Check-Exit 'Signature test dependency'
python -m unittest discover -s release_tests -v
Check-Exit 'Complete release regressions'
New-Item -ItemType Directory -Force -Path rc-native | Out-Null
Copy-Item build-engine3/Release/pugn_frame_bench.exe rc-native/
Copy-Item build-legacy/Release/pugn_frame_bench.exe rc-native/pugn_frame_bench_0102.exe
Copy-Item mgba-reference/LICENSE rc-native/mGBA-0.10.5-LICENSE.txt
Copy-Item mgba-legacy/LICENSE rc-native/mGBA-0.10.2-LICENSE.txt
python build_release.py --repo pugngamers/pugn-encounter-tools --version 3.0.0 --external-metadata --native-folder rc-native --out dist-rc
Check-Exit 'Build private staging installer'
python release_tests/verify_external_payload.py dist-rc/PokeBot_Turbo_3.0.0_Setup.exe
Check-Exit 'Verify external payload'
$env:PBT_SETUP_TEST = (Resolve-Path dist-rc/PokeBot_Turbo_3.0.0_Setup.exe).Path
Push-Location build
try {
    go test -count=1 ./installer
    Check-Exit 'Installer tests'
    $env:PBT_WINDOWS_PROVISION = '1'
    go test -timeout 30m -count=1 -run '^TestWindows(Provision|UninstallRegistry)OnDisposableRunner$' -v ./installer
    Check-Exit 'Windows provisioning and uninstall tests'
} finally {
    Pop-Location
    Remove-Item Env:PBT_WINDOWS_PROVISION -ErrorAction SilentlyContinue
    Remove-Item Env:PBT_SETUP_TEST -ErrorAction SilentlyContinue
}
