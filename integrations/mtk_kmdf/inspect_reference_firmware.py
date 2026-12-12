"""Read-only reference compatibility check. Never installs or executes firmware.

Pinned vendor-submitted linux-firmware snapshot; source identities independently
recorded from Gitiles. SHA-256 output is research evidence, not an activation
allowlist. Only ephemeral CI copies; no firmware or derived binaries published.
"""
import base64
import hashlib
from pathlib import Path
import subprocess
import sys
import tempfile
import urllib.request

REV = "2452612955cd7fd31f4cca30f129b9b9959c8da5"
BASE = "https://kernel.googlesource.com/pub/scm/linux/kernel/git/firmware/linux-firmware/+/" + REV + "/mediatek/"
FILES = (
    ("patch", "WIFI_MT7922_patch_mcu_1_1_hdr.bin", 137632,
     "60ae1f0829e8a5bcad1ca2ae57334265e64601a7"),
    ("ram", "WIFI_RAM_CODE_MT7922_1.bin", 1233748,
     "1b5b4020f29f94741d0b2225267ff25144d42a44"),
)

def main():
    exe = str(Path(sys.argv[1]).resolve(strict=True))
    failures = []
    with tempfile.TemporaryDirectory(prefix="pugn-firmware-inspection-") as work:
        for kind, name, size, blob in FILES:
            limit = ((size + 2) // 3) * 4 + 4096
            url = BASE + name + "?format=TEXT"
            with urllib.request.urlopen(url, timeout=30) as response:
                if response.geturl() != url:
                    raise ValueError("Unexpected firmware source redirect")
                encoded = response.read(limit + 1)
            if len(encoded) > limit:
                raise ValueError("Reference download exceeds bounded length")
            data = base64.b64decode(b"".join(encoded.split()), validate=True)
            if len(data) != size:
                raise ValueError("Reference length mismatch: " + name)
            actual = hashlib.sha1(f"blob {size}\0".encode("ascii") + data).hexdigest()
            if actual != blob:
                raise ValueError("Pinned source blob mismatch: " + name)
            print(f"REFERENCE {name} bytes={size} git_blob={actual} sha256={hashlib.sha256(data).hexdigest()}", flush=True)
            path = Path(work) / name
            path.write_bytes(data)
            result = subprocess.run([exe, kind, str(path)], timeout=10, check=False)
            if result.returncode:
                failures.append((kind, result.returncode))
        print("PHYSICAL_ACTIVATION_AUTHORIZED=false", flush=True)
    if failures:
        raise SystemExit("Structural reference inspection failed: " + repr(failures))

if __name__ == "__main__":
    main()
