"""Read-only Windows device detection for PugN Link.
Model detection is not proof of LDN radio compatibility. Never modify drivers,
network state, registry, firmware, or adapter ownership here.
"""
import json
import os
import platform
import re
import subprocess

def identify(manufacturer,model,product):
    vendor=str(manufacturer).upper()
    identity=" ".join(str(v).upper() for v in (model,product))
    return ("ASUSTEK" in vendor or "ASUS" in vendor) and bool(
        re.search(r"\bRC72LA\b|\bROG ALLY X\b",identity)) and not bool(
        re.search(r"\bXBOX\b|\bRC73",identity))

def classify_pci(value):
    id=str(value).upper()
    if not id.startswith("PCI\\"):return ""
    if re.search(r"VEN_14C3&DEV_(?:0616|7922)(?:&|$)",id):return "MT7922 / RZ616"
    return ""

def model_identity():
    if platform.system()!="Windows":return ("","","")
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,r"HARDWARE\DESCRIPTION\System\BIOS") as k:
            def val(name):
                try:return str(winreg.QueryValueEx(k,name)[0])
                except OSError:return ""
            return val("SystemManufacturer"),val("SystemProductName"),val("BaseBoardProduct")
    except OSError:return ("","","")

# Fixed, read-only script. No user input interpolated into a shell command.
PNP_SCRIPT=r"""
$ErrorActionPreference='Stop'
$rows = @(Get-PnpDevice -PresentOnly -Class Net,Ports |
    Where-Object { $_.InstanceId -match '^PCI\\VEN_14C3&DEV_(0616|7922)(?:&|$)' -or $_.InstanceId -match '^USB\\VID_303A&PID_1001(?:&|\\|$)' } |
    ForEach-Object {
        $hardware = if ($_.InstanceId -match '^PCI\\VEN_[0-9A-F]{4}&DEV_[0-9A-F]{4}') { $Matches[0] }
                    elseif ($_.InstanceId -match '^USB\\VID_[0-9A-F]{4}&PID_[0-9A-F]{4}') { $Matches[0] }
                    else { '' }
        $policyType = 'Unavailable'
        $policyValue = $null
        if ($hardware -eq 'PCI\VEN_14C3&DEV_0616') {
            try {
                $policy = Get-PnpDeviceProperty -InstanceId $_.InstanceId -KeyName 'DEVPKEY_Device_DmaRemappingPolicy' -ErrorAction Stop
                $policyType = [string]$policy.Type
                if ($policyType -eq 'Int32' -and $null -ne $policy.Data) {
                    $policyValue = [int]$policy.Data
                }
            } catch { $policyType = 'Unavailable'; $policyValue = $null }
        }
        [pscustomobject]@{name=$_.FriendlyName; hardware=$hardware; status=$_.Status; dma_policy_type=$policyType; dma_policy_value=$policyValue}
    })
ConvertTo-Json -InputObject $rows -Compress
"""

def pnp_devices():
    if platform.system()!="Windows":return []
    # Use the built-in Windows PowerShell path; never resolve an arbitrary PATH command.
    exe=os.path.join(os.environ.get("SystemRoot",r"C:\Windows"),"System32","WindowsPowerShell","v1.0","powershell.exe")
    result=subprocess.run([exe,"-NoProfile","-NonInteractive","-Command",PNP_SCRIPT],
        capture_output=True,timeout=8,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    if result.returncode:raise OSError("Windows device query failed.")
    value=json.loads(result.stdout.decode("utf-8-sig",errors="replace"))
    if not isinstance(value,list):raise ValueError("Unexpected device query result.")
    return value

def dma_policy_status(kind, value):
    """The OEM property describes driver compatibility, never proven isolation."""
    if kind != "Int32" or type(value) is not int:
        return "unestablished"
    return {0: "not_declared", 1: "opted_out", 2: "reported_compatible"}.get(value, "unestablished")

def summarize(manufacturer,model,product,devices,system="Windows",error=""):
    ally=identify(manufacturer,model,product)
    chips=[]
    ports=[]
    for row in devices:
        hardware=str(row.get("hardware",""))
        chip=classify_pci(hardware)
        if chip:
            kind=row.get("dma_policy_type")
            value=row.get("dma_policy_value")
            chips.append({"chipset":chip,"hardware":hardware.upper(),
                "name":str(row.get("name","")),"status":str(row.get("status","")),
                "oem_dma_policy":dma_policy_status(kind,value)})
        if hardware.upper()=="USB\\VID_303A&PID_1001" and str(row.get("status","")).upper()=="OK":
            match=re.search(r"\((COM[1-9][0-9]*)\)",str(row.get("name","")),re.I)
            if match:ports.append(match.group(1).upper())
    return {"system":system,"manufacturer":manufacturer,"model":model,
        "ally_x":ally,"internal_wifi":chips,"esp32_ports":sorted(set(ports)),
        "internal_ldn_ready":False,
        "internal_status":("Windows internal PCIe LDN backend not implemented" if ally and system=="Windows"
            else "Internal LDN is not validated on this host"),
        "device_query_error":error}

def inspect():
    manufacturer,model,product=model_identity()
    try:devices=pnp_devices();error=""
    except (OSError,ValueError,subprocess.TimeoutExpired):
        devices=[];error="Device enumeration failed or timed out."
    return summarize(manufacturer,model,product,devices,platform.system(),error)

def route(info,ports):
    """Prefer native only after an actual native backend exists and is verified.
    This version supports exclusively the USB route. Never silently switch
    between radios during a live trade.
    """
    # No native backend is registered. A caller-provided flag is not runtime
    # capability evidence. Keep the route USB-only until an actual provider exists.
    ports=sorted({p.upper() for p in ports if isinstance(p,str) and re.fullmatch(r"COM[1-9][0-9]{0,3}",p,re.I)})
    if len(ports)==1:return {"kind":"esp32","port":ports[0],"reason":"ESP32 USB device type detected; firmware not yet verified"}
    if len(ports)>1:return {"kind":"select_usb","port":"","reason":"Multiple ESP32 ports; choose one"}
    return {"kind":"unavailable","port":"","reason":info["internal_status"] if info["ally_x"] else "Connect a supported ESP32 or specify its COM port"}

if __name__=="__main__":
    info=inspect()
    info["routing"]=route(info,info["esp32_ports"])
    print(json.dumps(info,indent=2))
