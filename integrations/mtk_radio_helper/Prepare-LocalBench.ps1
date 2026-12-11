# SPDX-License-Identifier: GPL-2.0-only
# Local, non-elevated build only. No driver installation or hardware access.
[CmdletBinding()]
param([string]$OutputRoot = (Join-Path $env:LOCALAPPDATA 'PugN-Bench-Candidates'))
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$principal = [Security.Principal.WindowsPrincipal]::new([Security.Principal.WindowsIdentity]::GetCurrent())
if ($principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw 'Run in ordinary, non-administrator PowerShell.'
}
function Invoke-Checked([string]$Exe, [string[]]$Arguments) {
    & $Exe @Arguments | Out-Host
    if ($LASTEXITCODE -ne 0) { throw "$Exe failed with exit $LASTEXITCODE" }
}
$required = @('git','dotnet','cmake','python')
foreach ($name in $required) {
    if (-not (Get-Command $name -ErrorAction SilentlyContinue)) {
        throw "Missing build prerequisite: $name. No tools were installed."
    }
}
$dotnet = @( & dotnet --list-sdks )
if (-not ($dotnet | Where-Object { $_ -match '^8\.' })) { throw 'Install the .NET 8 SDK before building.' }
# Detect installed Visual Studio before downloading or building anything.
$vswhere = Join-Path ${env:ProgramFiles(x86)} 'Microsoft Visual Studio\Installer\vswhere.exe'
if (-not (Test-Path -LiteralPath $vswhere)) { throw 'Visual Studio C++ Build Tools not detected. Install Desktop development with C++.' }
$instances = @(& $vswhere -latest -products '*' -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -format json | ConvertFrom-Json)
if ($LASTEXITCODE -ne 0 -or $instances.Count -ne 1 -or -not $instances[0]) { throw 'No installed MSVC x64/x86 compiler found. Check the C++ workload in Visual Studio Installer.' }
$major = ([version]$instances[0].installationVersion).Major
$generator = switch ($major) { 17 {'Visual Studio 17 2022'} 18 {'Visual Studio 18 2026'} default {throw "Unsupported Visual Studio major version: $major"} }
$cmakeHelp = (& cmake --help | Out-String)
if (-not $cmakeHelp.Contains($generator)) { throw "Installed CMake does not support $generator." }
Write-Host "Using CMake generator: $generator"
$rev = 'b8173a9ac5766c9a1c46d295ccb93404c7dcbef2'
$repo = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$ownRev = (& git -C $repo rev-parse HEAD).Trim()
if ($LASTEXITCODE -ne 0 -or $ownRev -notmatch '^[0-9a-f]{40}$') { throw 'Cannot identify PugN source revision.' }
$dirty = @(& git -C $repo status --porcelain --untracked-files=normal -- integrations/mtk_radio_helper)
if ($LASTEXITCODE -ne 0 -or $dirty.Count -gt 0) { throw 'Use a clean committed helper source tree.' }
$root = Join-Path ([IO.Path]::GetFullPath($OutputRoot)) ("candidate-" + $ownRev.Substring(0,12) + "-" + [Guid]::NewGuid().ToString('N'))
[void](New-Item -ItemType Directory -Path $root)
$source = Join-Path $root 'source'
$candidate = Join-Path $root 'unsigned-candidate'
$build = Join-Path $root 'radio-build'
[void](New-Item -ItemType Directory -Path $candidate)
Invoke-Checked 'git' @('init',$source)
Invoke-Checked 'git' @('-C',$source,'fetch','--depth=1','https://github.com/zheznanohana/nekodrop.git',$rev)
Invoke-Checked 'git' @('-C',$source,'checkout','--detach','FETCH_HEAD')
$actual = (& git -C $source rev-parse HEAD).Trim()
if ($LASTEXITCODE -ne 0 -or $actual -ne $rev) { throw 'Upstream revision mismatch.' }
$service = Join-Path $source 'app\service'
$extensions = @('Supervisor.PugNBench.cs','PugNBenchPolicy.cs','PugNRecoveryGuard.cs',
    'PugNRestorationVerifier.cs','PugNPackageTrust.cs','PugNSupervisedSession.cs',
    'PugNRawPipe.cs','PugNDeploymentGate.cs','PugNDriverBackup.cs','PugNBenchCoordinator.cs')
foreach ($name in $extensions) { Copy-Item -LiteralPath (Join-Path $PSScriptRoot $name) -Destination $service }
$config = Join-Path $service 'Config.cs'
$cfg = [IO.File]::ReadAllText($config)
$old = 'Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.CommonApplicationData), "nekodrop");'
if ($cfg.IndexOf($old) -lt 0 -or $cfg.IndexOf($old) -ne $cfg.LastIndexOf($old)) { throw 'Pinned config anchor missing.' }
[IO.File]::WriteAllText($config,$cfg.Replace($old,$old.Replace('"nekodrop"','"PugN-MT7922-Bench"')))
# Replace, rather than extend, the stock service entrypoint. This candidate
# cannot start the stock service, call give-back, or invoke the hardware bench.
Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'LocalBench.Program.cs.in') -Destination (Join-Path $service 'Program.cs') -Force
Invoke-Checked 'python' @((Join-Path $PSScriptRoot 'patch_helper_reference.py'),(Join-Path $service 'Supervisor.Launch.cs'))
Invoke-Checked 'python' @((Join-Path $PSScriptRoot 'patch_raw_reference.py'),(Join-Path $source 'mtkradio\src\mtk_main.cpp'))
Invoke-Checked 'dotnet' @('publish',(Join-Path $service 'NekoDrop.Service.csproj'),'-c','Release','-r','win-x64','--self-contained','false','-p:AssemblyName=PugNBenchHelper','-o',$candidate)
Invoke-Checked 'cmake' @('-S',(Join-Path $source 'mtkradio'),'-B',$build,'-G',$generator,'-A','x64')
Invoke-Checked 'cmake' @('--build',$build,'--config','Release','--target','nekodrop-radio-mtk')
$radio = Join-Path $candidate 'radio'
[void](New-Item -ItemType Directory -Path $radio)
Copy-Item -LiteralPath (Join-Path $build 'Release\nekodrop-radio-mtk.exe') -Destination $radio
Copy-Item -LiteralPath (Join-Path $source 'LICENSE') -Destination (Join-Path $candidate 'LICENSE')
$note = @"
PugN local Windows bench candidate
PugN source: $ownRev
NekoDrop source: $rev
Unsigned build output. No proxy driver or firmware included.
Do not launch the radio, install a service, or bind a driver.
The helper entrypoint is self-test/read-only inspection only.
Source with local overlays is retained in the sibling source directory.
No hardware launch authorization. Not a production update.
"@
[IO.File]::WriteAllText((Join-Path $candidate 'CANDIDATE-NOTICE.txt'),$note)
$inventory = @(Get-ChildItem -LiteralPath $candidate -File -Recurse | Sort-Object FullName | ForEach-Object {
    [pscustomobject]@{ path=$_.FullName.Substring($candidate.Length+1).Replace('\','/'); sha256=(Get-FileHash -LiteralPath $_.FullName -Algorithm SHA256).Hash }
})
$inventory | ConvertTo-Json -Depth 3 | Set-Content -LiteralPath (Join-Path $root 'unsigned-build-inventory.json') -Encoding UTF8
Write-Host "UNSIGNED_CANDIDATE_READY: $root"
Write-Host 'No driver, firmware, service, signing key, trust store or Wi-Fi settings changed.'
