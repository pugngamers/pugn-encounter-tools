"""Read-only stage zero for an experimental Ally X internal-radio backend.

No driver installs, device takeover, packet injection, or network changes.
A successful inventory is not a working LDN backend.
"""
import json
import os
import platform
import subprocess
from radio_platform import inspect

# These requirements cannot be inferred from hardware identity alone.
GATES=("approved_driver_and_rollback","raw_24ghz_rx","raw_24ghz_tx_ack",
       "ldn_association_and_ccmp","pia_session","physical_trade","wifi_restoration")

def evaluate(info):
    matched=info.get("system")=="Windows" and info.get("ally_x") is True and any(
        item.get("chipset")=="MT7922 / RZ616" and str(item.get("status","")).upper()=="OK"
        for item in info.get("internal_wifi",[]))
    return {"candidate_hardware":matched,"backend":"experimental-mt7922-pcie",
            "internal_ldn_ready":False,"gates":{key:"not_verified" for key in GATES},
            "next_step":("Validate 2.4 GHz RX/TX and reversible device ownership in an isolated hardware test." if matched else "Confirm Ally X model and present MT7922 PCIe adapter."),
            "fallback":"ESP32-S3"}

def report():
    info=inspect()
    result=evaluate(info)
    result["hardware"]=info
    result["windows_version"]=platform.version()
    return result

if __name__=="__main__":print(json.dumps(report(),indent=2))
