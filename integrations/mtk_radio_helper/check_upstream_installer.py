"""Compare pinned upstream archive contents to read-only host audit observations.
Never executes or publishes extracted binaries. Equality establishes provenance
relative to the pinned archive, not a trusted Authenticode chain or safety.
"""
import hashlib
import json
from pathlib import Path
import sys

OBSERVED = {
    "nekodrop-radio-mtk.exe": "3869bc08ec833238eb9af874cf0c0ae153341448c13bea06a3bebaba7658de17",
    "winawdl_regproxy.cat": "c322b20028570e454be6cf93b811fbb8230027f9ca83c56c66a9c46659345f7a",
    "winawdl_regproxy.dll": "1e15b68c49dbd1d3697ebcb5cb80994352f2854a59f9cd5beef29ee164b46300",
    "WIFI_MT7922_patch_mcu_1_1_hdr.bin": "5356256c3a361ce6a06165f67cb01b55aecaac0e2f8d2d9cbde6312c4cf1a91c",
    "WIFI_RAM_CODE_MT7922_1.bin": "ae4dab06cc1849682e254fe97183ed093c51382baca9b3f8a00fd6809ab71884",
}

def compare(root):
    report={}
    for name,observed in OBSERVED.items():
        files=[p for p in root.rglob(name) if p.is_file() and not p.is_symlink()]
        hashes=sorted({hashlib.sha256(p.read_bytes()).hexdigest() for p in files})
        # Identical duplicate copies are acceptable; conflicting copies are not.
        report[name]={"copies":len(files),"archive_hashes":hashes,
                      "matches_observation":hashes==[observed]}
    return report

if __name__=="__main__":
    results=compare(Path(sys.argv[1]))
    print(json.dumps({"files":results,"hardware_launch_authorized":False},indent=2))
    sys.exit(0 if all(x["matches_observation"] for x in results.values()) else 1)
