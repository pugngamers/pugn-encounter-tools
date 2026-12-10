# Validate the existing staged package; no rebuild or publishing.
param([string]$Version = '3.0.0')
$ErrorActionPreference = 'Stop'
Set-Location (Join-Path $PSScriptRoot '..')
function Check-Exit([string]$Task) {
    if ($LASTEXITCODE -ne 0) { throw "$Task failed (exit $LASTEXITCODE)" }
}
python -m pip install --disable-pip-version-check --only-binary=:all: cryptography==51.0.1
Check-Exit 'Signature dependency'
python -m unittest discover -s release_tests -v
Check-Exit 'Release regressions'
$env:PBT_SETUP_TEST = (Resolve-Path "dist-rc/PokeBot_Turbo_${Version}_Setup.exe").Path
Push-Location build
try {
    go test -count=1 ./installer
    Check-Exit 'Installer tests'
    $env:PBT_WINDOWS_PROVISION = '1'
    go test -timeout 30m -count=1 -run '^TestWindows(Provision|UninstallRegistry)OnDisposableRunner$' -v ./installer
    Check-Exit 'Disposable Windows provisioning and uninstall'
} finally {
    Pop-Location
    Remove-Item Env:PBT_WINDOWS_PROVISION -ErrorAction SilentlyContinue
    Remove-Item Env:PBT_SETUP_TEST -ErrorAction SilentlyContinue
}
