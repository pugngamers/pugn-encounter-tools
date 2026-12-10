# Read-only device inventory, optional local driver-package export.
# No driver replacement, privilege grants, network changes or RF traffic.
param([switch]$ExportDriver)
$ErrorActionPreference = 'Stop'
$pattern = '^PCI\\VEN_14C3&DEV_(0616|7922)(?:&|$)'
$devices = @(Get-PnpDevice -PresentOnly -Class Net | Where-Object { $_.InstanceId -match $pattern })
if ($devices.Count -ne 1) { throw "Expected exactly one present MT7922/RZ616 network device." }
$device = $devices[0]
$drivers = @(Get-CimInstance Win32_PnPSignedDriver | Where-Object { $_.DeviceID -eq $device.InstanceId })
if ($drivers.Count -ne 1) { throw "Could not uniquely identify the active driver package." }
$d = $drivers[0]
$inf = [string]$d.InfName
if ($inf -notmatch '^oem[0-9]+\.inf$') { throw "The active driver is not a uniquely exportable OEM package." }
$computer = Get-CimInstance Win32_ComputerSystem
if ($computer.Manufacturer -notmatch 'ASUS' -or $computer.Model -notmatch 'RC72LA|ROG Ally X' -or $computer.Model -match 'Xbox|RC73') {
    throw "This preflight is restricted to the original ROG Ally X."
}
$report = [ordered]@{
    model = $computer.Model
    adapter = $device.FriendlyName
    status = [string]$device.Status
    inf = $inf
    provider = $d.DriverProviderName
    version = $d.DriverVersion
    signed = [bool]$d.IsSigned
    signer = $d.Signer
    backup_exported = $false
    rollback_verified = $false
}
if ($ExportDriver) {
    $identity = [Security.Principal.WindowsIdentity]::GetCurrent()
    $principal = New-Object Security.Principal.WindowsPrincipal($identity)
    if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
        throw "Run PowerShell as administrator to export the existing driver. Inventory mode does not require elevation."
    }
    $folder = Join-Path $env:LOCALAPPDATA ("PokeBot Turbo\ally-driver-backups\" + [Guid]::NewGuid().ToString())
    New-Item -ItemType Directory -Path $folder | Out-Null
    $output = & "$env:SystemRoot\System32\pnputil.exe" /export-driver $inf $folder 2>&1
    $exitCode = $LASTEXITCODE
    $output | Out-File (Join-Path $folder 'export.log') -Encoding utf8
    if ($exitCode -ne 0) { throw "Driver export failed. No device changes made. See $folder." }
    $files = @(Get-ChildItem -LiteralPath $folder -Recurse -File | Where-Object { $_.Name -ne 'export.log' })
    if (-not @($files | Where-Object { $_.Extension -eq '.inf' }).Count -or -not @($files | Where-Object { $_.Extension -eq '.sys' }).Count) {
        throw "Export does not contain an INF and SYS file; backup not certified."
    }
    $hashes = @($files | ForEach-Object {
        [ordered]@{ path = $_.FullName.Substring($folder.Length + 1); sha256 = (Get-FileHash -LiteralPath $_.FullName -Algorithm SHA256).Hash }
    })
    $report.backup_exported = $true
    [ordered]@{ report = $report; files = $hashes } | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath (Join-Path $folder 'backup-manifest.json') -Encoding utf8
    Write-Host "Driver backup saved locally to: $folder"
}
$report | ConvertTo-Json -Depth 3
