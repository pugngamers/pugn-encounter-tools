# Read-only final deployment audit. Never starts/stops a service or touches RF.
# No Wi-Fi names, credentials, MAC addresses, device instance IDs or keys printed.
param(
    [string]$Installer = (Join-Path $env:USERPROFILE 'Downloads\nekodrop-2.9.5-setup.exe'),
    [string]$BackupFolder = (Join-Path $env:USERPROFILE 'Desktop\AllyX-WiFi-Backup')
)
$ErrorActionPreference = 'Stop'
$root = Join-Path $env:ProgramFiles 'nekodrop'
$expectedInstaller = '1dc65350aaef0cbbc3cfbc808471fc296b1f4057ef44b08084c45cd9363da75a'
function Get-TrustSummary([string]$Path) {
    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) {
        return [ordered]@{ present=$false; authenticode='Missing'; sha256=$null }
    }
    $item=Get-Item -LiteralPath $Path -Force
    if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) {
        return [ordered]@{ present=$true; authenticode='ReparsePoint'; sha256=$null }
    }
    $sig=Get-AuthenticodeSignature -LiteralPath $Path
    [ordered]@{ present=$true; authenticode=[string]$sig.Status;
        sha256=(Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash.ToLowerInvariant() }
}
$installerState = Get-TrustSummary $Installer
$service = Get-CimInstance Win32_Service -Filter "Name='NekoDropService'"
$radio = Get-TrustSummary (Join-Path $root 'radio\nekodrop-radio-mtk.exe')
$proxy = Get-TrustSummary (Join-Path $root 'driver\winawdl_regproxy.cat')
$proxyDll = Get-TrustSummary (Join-Path $root 'driver\winawdl_regproxy.dll')
$backupCatalogs = @()
if (Test-Path -LiteralPath $BackupFolder -PathType Container) {
    $backupCatalogs = @(Get-ChildItem -LiteralPath $BackupFolder -Filter '*.cat' -File -Recurse |
        ForEach-Object { [ordered]@{ name=$_.Name; trust=(Get-TrustSummary $_.FullName) } })
}
$firmware = @()
foreach ($name in @('WIFI_MT7922_patch_mcu_1_1_hdr.bin','WIFI_RAM_CODE_MT7922_1.bin')) {
    $matches = @(Get-ChildItem -LiteralPath (Join-Path $root 'radio\firmware') -Filter $name -File -Recurse)
    $firmware += [ordered]@{ name=$name; count=$matches.Count;
        size=$(if ($matches.Count -eq 1) { $matches[0].Length } else { 0 });
        sha256=$(if ($matches.Count -eq 1) { (Get-FileHash -LiteralPath $matches[0].FullName -Algorithm SHA256).Hash.ToLowerInvariant() } else { $null }) }
}
$restorePoint = 'Unknown'
try {
    $points = @(Get-ComputerRestorePoint -ErrorAction Stop)
    $restorePoint = if ($points.Count -gt 0) { 'Present' } else { 'None' }
} catch {}
$otherLink = 'Unknown'
try {
    # A connected non-Wi-Fi physical NIC is only a candidate, not proof of Internet.
    $otherLink = [bool]@(Get-NetAdapter -Physical -ErrorAction Stop | Where-Object {
        $_.Status -eq 'Up' -and $_.InterfaceDescription -notmatch 'Wireless|Wi-Fi|802\.11|Bluetooth|MT7922|RZ616'
    }).Count
} catch {}
[ordered]@{
    mode='read_only_deployment_audit'
    official_installer_present=$installerState.present
    official_installer_hash_match=($installerState.sha256 -eq $expectedInstaller)
    official_installer_authenticode=$installerState.authenticode
    radio=$radio
    proxy_catalog=$proxy
    proxy_dll=$proxyDll
    original_backup_catalogs=$backupCatalogs
    firmware=$firmware
    recovery_shortcut_present=(Test-Path -LiteralPath (Join-Path $root 'restore.cmd') -PathType Leaf)
    recovery_script_present=(Test-Path -LiteralPath (Join-Path $root 'restore.ps1') -PathType Leaf)
    windows_restore_point=$restorePoint
    alternate_physical_link_candidate=$otherLink
    nekodrop_service_stopped=($null -ne $service -and $service.State -eq 'Stopped')
    nekodrop_start_mode=$(if ($service) { $service.StartMode } else { 'Missing' })
    hardware_launch_authorized=$false
} | ConvertTo-Json -Depth 6
