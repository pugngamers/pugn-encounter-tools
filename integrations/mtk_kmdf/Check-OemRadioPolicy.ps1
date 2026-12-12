# Read-only OEM radio inventory. Run on Ally X in Windows PowerShell 5.1.
# No installation, elevation requirement, registry writes, rebind or MMIO.
$ErrorActionPreference = 'Stop'
$computer = Get-CimInstance Win32_ComputerSystem
$os = Get-CimInstance Win32_OperatingSystem
$devices = @(Get-PnpDevice -PresentOnly | Where-Object {
    $_.InstanceId -like 'PCI\VEN_14C3&DEV_0616*'
})
Write-Host "MODEL: $($computer.Model)"
Write-Host "WINDOWS: $($os.Version) build $($os.BuildNumber)"
Write-Host "MATCHING_DEVICES: $($devices.Count)"
foreach ($device in $devices) {
    Write-Host "DEVICE: $($device.FriendlyName); status=$($device.Status)"
    foreach ($key in @('DEVPKEY_Device_DriverInfPath','DEVPKEY_Device_DriverVersion','DEVPKEY_Device_DmaRemappingPolicy')) {
        try {
            $p = Get-PnpDeviceProperty -InstanceId $device.InstanceId -KeyName $key -ErrorAction Stop
            if ($key -eq 'DEVPKEY_Device_DmaRemappingPolicy') {
                Write-Host "${key}: type=$($p.Type); value=$($p.Data)"
                if ($p.Type -eq 'Int32' -and $p.Data -eq 2) {
                    Write-Host 'OEM_REMAP_CAPABILITY: reported-compatible'
                } else { Write-Host 'OEM_REMAP_CAPABILITY: unestablished' }
            } else { Write-Host "${key}: $($p.Data)" }
        } catch { Write-Host "${key}: unavailable" }
    }
}
try {
    $guard = Get-CimInstance -Namespace root\Microsoft\Windows\DeviceGuard -ClassName Win32_DeviceGuard
    Write-Host "VBS_STATUS: $($guard.VirtualizationBasedSecurityStatus)"
    Write-Host "SECURITY_SERVICES_RUNNING: $($guard.SecurityServicesRunning -join ',')"
 } catch { Write-Host 'DEVICE_GUARD: unavailable' }
try {
    $drivers = @(Get-CimInstance Win32_PnPSignedDriver | Where-Object {
        $_.DeviceID -like 'PCI\VEN_14C3&DEV_0616*'
    })
    foreach ($driver in $drivers) {
        Write-Host "OEM_DRIVER: provider=$($driver.DriverProviderName); version=$($driver.DriverVersion); signed=$($driver.IsSigned); inf=$($driver.InfName)"
    }
} catch { Write-Host 'OEM_DRIVER: unavailable' }
Write-Host 'PHYSICAL_ACTIVATION_AUTHORIZED: false'
Write-Host 'OEM driver capability is not proof of isolation for a replacement driver.'
