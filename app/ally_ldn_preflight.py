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
GATES=("approved_driver_and_rollback","device_dma_isolation","forced_teardown_safety",
       "approved_firmware","physical_firmware_response_schema","raw_24ghz_rx","raw_24ghz_tx_ack",
       "ldn_association_and_ccmp","pia_session","physical_trade","wifi_restoration")

def evaluate(info):
    radios=info.get("internal_wifi",[])
    matching=[item for item in radios if item.get("hardware")==r"PCI\VEN_14C3&DEV_0616"
              and item.get("chipset")=="MT7922 / RZ616" and str(item.get("status","")).upper()=="OK"]
    matched=info.get("system")=="Windows" and info.get("ally_x") is True and not info.get("device_query_error") and len(radios)==len(matching)==1
    oem_policy=matching[0].get("oem_dma_policy","unestablished") if matched else "unestablished"
    return {"candidate_hardware":matched,"backend":"experimental-mt7922-pcie",
            "internal_ldn_ready":False,"gates":{key:"not_verified" for key in GATES},
            "oem_dma_policy":oem_policy,"physical_activation_authorized":False,
            "next_step":("Establish device-scoped DMA isolation and teardown safety; obtain authentic firmware-response evidence. No driver activation authorized." if matched else "Confirm one healthy RC72LA / PCI 14C3:0616 device using read-only inventory."),
            "fallback":"ESP32-S3"}

def report():
    info=inspect()
    result=evaluate(info)
    result["hardware"]=info
    result["windows_version"]=platform.version()
    return result

if __name__=="__main__":print(json.dumps(report(),indent=2))
