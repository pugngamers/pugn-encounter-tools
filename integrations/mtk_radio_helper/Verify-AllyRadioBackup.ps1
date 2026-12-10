# Read-only device inspection and temporary export of the currently bound driver.
# No driver binding, service changes, privilege grants, or RF operations.
# Run in an administrator PowerShell on an original Ally X.
param(
    [string]$BackupFolder = (Join-Path $env:USERPROFILE 'Desktop\AllyX-WiFi-Backup')
)
$ErrorActionPreference = 'Stop'
$principal = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw 'Run as administrator to export the active driver for comparison.'
}
$bios = Get-ItemProperty 'HKLM:\HARDWARE\DESCRIPTION\System\BIOS'
if ($bios.SystemManufacturer -notmatch 'ASUS' -or $bios.SystemProductName -notmatch 'RC72LA' -or $bios.SystemProductName -match 'Xbox|RC73') {
    throw 'This check is restricted to original RC72LA Ally X hardware.'
}
$devices = @(Get-PnpDevice -PresentOnly -Class Net | Where-Object {
    $_.InstanceId -match '^PCI\\VEN_14C3&DEV_(0616|7922)(?:&|\\|$)'
})
if ($devices.Count -ne 1 -or $devices[0].Status -ne 'OK') { throw 'Expected one healthy MT7922 adapter.' }
$drivers = @(Get-CimInstance Win32_PnPSignedDriver | Where-Object { $_.DeviceID -eq $devices[0].InstanceId })
if ($drivers.Count -ne 1) { throw 'Active driver could not be identified uniquely.' }
$d = $drivers[0]
if (-not $d.IsSigned -or $d.DriverProviderName -notmatch 'MediaTek' -or $d.InfName -notmatch '^oem[0-9]+\.inf$') {
    throw 'A signed MediaTek OEM driver must currently be bound.'
}

function Get-PackageManifest([string]$Folder) {
    $root = Get-Item -LiteralPath $Folder -Force
    if (-not $root.PSIsContainer -or ($root.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
        throw 'Package root must be a regular directory.'
    }
    # Enumerate one level at a time to reject junctions before following them.
    $pending = New-Object 'System.Collections.Generic.Stack[string]'
    $pending.Push($root.FullName)
    $rows = @{}
    while ($pending.Count -gt 0) {
        foreach ($item in Get-ChildItem -LiteralPath $pending.Pop() -Force) {
            if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'Reparse point in package.' }
            if ($item.PSIsContainer) { $pending.Push($item.FullName); continue }
            $name = $item.FullName.Substring($root.FullName.Length).TrimStart('\').Replace('\','/')
            if ($rows.ContainsKey($name)) { throw 'Duplicate package path.' }
            $rows[$name] = (Get-FileHash -LiteralPath $item.FullName -Algorithm SHA256).Hash
        }
    }
    return $rows
}
$reference = Join-Path ([IO.Path]::GetTempPath()) ('pugn-driver-audit-' + [Guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $reference | Out-Null
try {
    $null = & "$env:SystemRoot\System32\pnputil.exe" /export-driver $d.InfName $reference 2>&1
    if ($LASTEXITCODE -ne 0) { throw 'Active driver export failed.' }
    $expected = Get-PackageManifest $reference
    $observed = Get-PackageManifest $BackupFolder
    $missing = @($expected.Keys | Where-Object { -not $observed.ContainsKey($_) })
    $changed = @($expected.Keys | Where-Object { $observed.ContainsKey($_) -and $observed[$_] -ne $expected[$_] })
    $extra = @($observed.Keys | Where-Object { -not $expected.ContainsKey($_) })
    $matches = $expected.Count -gt 0 -and $missing.Count -eq 0 -and $changed.Count -eq 0 -and $extra.Count -eq 0
    $service = Get-Service -Name NekoDropService -ErrorAction SilentlyContinue
    $running = @(Get-Process -Name 'nekodrop-radio-mtk','awdld' -ErrorAction SilentlyContinue)
    [ordered]@{
        mode = 'read_only_backup_audit'
        driver_inf = $d.InfName
        driver_version = $d.DriverVersion
        windows_reports_signed = [bool]$d.IsSigned
        reference_files = $expected.Count
        backup_files = $observed.Count
        exact_backup_match = $matches
        missing_files = $missing
        changed_files = $changed
        extra_files = $extra
        nekodrop_stopped = ($null -ne $service -and $service.Status -eq 'Stopped')
        radio_processes_absent = ($running.Count -eq 0)
        recovery_verified = $false
        hardware_launch_authorized = $false
    } | ConvertTo-Json -Depth 4
} finally {
    Remove-Item -LiteralPath $reference -Recurse -Force
}
