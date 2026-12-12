# Compile kernel C objects against official WDK headers; no link/install/sign.
param([Parameter(Mandatory=$true)][string]$PackageRoot)
$ErrorActionPreference = 'Stop'
$kitVersion = '10.0.26100.0'
$wdkVersion = '10.0.26100.6584'
$root = (Resolve-Path $PackageRoot).Path
$wdk = Join-Path $root "Microsoft.Windows.WDK.x64.$wdkVersion\c\Include"
$km = Join-Path $wdk "$kitVersion\km"
$wdfRoot = Join-Path $wdk 'wdf\kmdf'
if (!(Test-Path "$km\ntddk.h") -or !(Test-Path $wdfRoot)) {
    throw 'Expected pinned WDK kernel and framework headers not found.'
}
$wdf = Get-ChildItem $wdfRoot -Directory |
    Where-Object { Test-Path (Join-Path $_.FullName 'wdf.h') } |
    Sort-Object { [version]$_.Name } -Descending | Select-Object -First 1
if (!$wdf) { throw 'KMDF headers not found.' }
$sdk = Join-Path "${env:ProgramFiles(x86)}" "Windows Kits\10\Include\$kitVersion"
if (!(Test-Path "$sdk\shared\ntdef.h")) {
    throw "Matching Windows SDK headers not found: $sdk"
}
$vswhere = Join-Path "${env:ProgramFiles(x86)}" 'Microsoft Visual Studio\Installer\vswhere.exe'
$vs = & $vswhere -products '*' -latest -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
if (!$vs) { throw 'MSVC x64 toolset not found.' }
$msvc = Get-ChildItem "$vs\VC\Tools\MSVC" -Directory |
    Sort-Object { [version]$_.Name } -Descending | Select-Object -First 1
$cl = Join-Path $msvc.FullName 'bin\Hostx64\x64\cl.exe'
if (!(Test-Path $cl)) { throw 'MSVC compiler not found.' }
$out = Join-Path $env:RUNNER_TEMP 'pugn-kmdf-objects'
if (!$env:RUNNER_TEMP) { throw 'Use a dedicated compile-only runner.' }
New-Item -ItemType Directory -Path $out | Out-Null
# Keep the system SDK/WDK from being silently replaced via INCLUDE.
$env:INCLUDE = ''
$env:CL = ''
$env:_CL_ = ''
$includes = @("/I$km", "/I$km\crt", "/I$($wdf.FullName)", "/I$sdk\shared",
              "/I$sdk\ucrt", "/I$($msvc.FullName)\include")
Write-Host "WDK $wdkVersion, SDK $kitVersion, KMDF $($wdf.Name), MSVC $($msvc.Name)"
foreach ($file in @('PugNDmaArena.c','PugNRingStorage.c','PugNStop.c','PugNStopMmio.c','PugNBenchDevice.c','PugNFirmware.c','PugNFwTransport.c','PugNReceipt.c')) {
    $obj = Join-Path $out ([IO.Path]::GetFileNameWithoutExtension($file)+'.obj')
    & $cl /nologo /c /TC /std:c11 /W4 /WX /kernel /Zl /GS /DPUGN_KERNEL_BUILD /D_AMD64_ /DAMD64 /D_WIN64 @includes "/Fo$obj" (Join-Path $PSScriptRoot $file)
    if ($LASTEXITCODE -ne 0 -or !(Test-Path $obj)) { throw "Kernel object compile failed: $file" }
}
Write-Host 'PUGN_WDK_OBJECT_COMPILE_PASS (no driver linked, signed, installed or executed)'
