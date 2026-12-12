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
     "60ae1f0829e8a5bcad1ca2ae57334265e64601a7",
     "5356256c3a361ce6a06165f67cb01b55aecaac0e2f8d2d9cbde6312c4cf1a91c"),
    ("ram", "WIFI_RAM_CODE_MT7922_1.bin", 1233748,
     "1b5b4020f29f94741d0b2225267ff25144d42a44",
     "ae4dab06cc1849682e254fe97183ed093c51382baca9b3f8a00fd6809ab71884"),
)

def report_ram_layout(data):
    """Print only bounded structural metadata; no payload bytes or addresses."""
    if len(data) < 36:
        print("RAM_LAYOUT trailer too short", flush=True)
        return
    trailer = data[-36:]
    count = trailer[2]
    print(f"RAM_TRAILER regions={count} format_version={trailer[3]} format_flag={trailer[4]}", flush=True)
    if not 1 <= count <= 64 or count > (len(data) - 36) // 40:
        print("RAM_LAYOUT invalid_region_count", flush=True)
        return
    table = len(data) - 36 - count * 40
    total = 0
    downloads = 0
    overrides = 0
    for index in range(count):
        start = table + index * 40
        section = data[start:start + 40]
        length = int.from_bytes(section[20:24], "little")
        address = int.from_bytes(section[16:20], "little")
        flags = section[24]
        reasons = []
        if not length:
            reasons.append("zero_length")
        if total > table or length > table - total:
            reasons.append("payload_bounds")
        if flags & ~0x77:
            reasons.append("unsupported_feature_bits")
        if not flags & 0x40:
            downloads += 1
            if length and address + length > 2**32:
                reasons.append("address_overflow")
            if flags & 0x20:
                overrides += 1
                if overrides > 1 or not address:
                    reasons.append("invalid_override")
        elif flags & 0x20:
            reasons.append("non_download_override")
        print(f"RAM_REGION index={index} length={length} flags=0x{flags:02x} type={section[25]} checks={','.join(reasons) or 'ok'}", flush=True)
        total += length
    print(f"RAM_LAYOUT declared_payload={total} available_payload={table} difference={table-total} downloadable_regions={downloads} overrides={overrides}", flush=True)
    if 20 <= table - total <= 4096:
        envelope = data[total:table]
        length = int.from_bytes(envelope[16:18], "little")
        print(f"RAM_RELEASE_INFO bytes={len(envelope)} declared_records={length} available_records={len(envelope)-20} opaque_suffix={len(envelope)-20-length}", flush=True)
        if length <= len(envelope)-20:
            pos, end = 20, 20 + length
            while pos < end:
                if end-pos < 4:
                    print("RAM_RELEASE_INFO truncated_record_header", flush=True)
                    break
                size = int.from_bytes(envelope[pos:pos+2], "little")
                pad, tag = envelope[pos+2:pos+4]
                pos += 4
                print(f"RAM_RELEASE_RECORD tag={tag} length={size} pad={pad}", flush=True)
                if size > end-pos or pad > end-pos-size:
                    print("RAM_RELEASE_INFO record_out_of_bounds", flush=True)
                    break
                pos += size+pad

def main():
    exe = str(Path(sys.argv[1]).resolve(strict=True))
    rehearsal = str(Path(sys.argv[2]).resolve(strict=True))
    failures = []
    images = {}
    with tempfile.TemporaryDirectory(prefix="pugn-firmware-inspection-") as work:
        for kind, name, size, blob, expected_sha256 in FILES:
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
            sha256 = hashlib.sha256(data).hexdigest()
            if sha256 != expected_sha256:
                raise ValueError("Pinned research SHA-256 mismatch: " + name)
            print(f"REFERENCE {name} bytes={size} git_blob={actual} sha256={sha256}", flush=True)
            if kind == "ram":
                report_ram_layout(data)
            path = Path(work) / name
            path.write_bytes(data)
            images[kind] = path
            result = subprocess.run([exe, kind, str(path)], timeout=10, check=False)
            if result.returncode:
                failures.append((kind, result.returncode))
        if not failures:
            result = subprocess.run([rehearsal, str(images["patch"]), str(images["ram"])], timeout=30, check=False)
            if result.returncode:
                failures.append(("reference-transfer-rehearsal", result.returncode))
        print("PHYSICAL_ACTIVATION_AUTHORIZED=false", flush=True)
    if failures:
        raise SystemExit("Structural reference inspection failed: " + repr(failures))

if __name__ == "__main__":
    main()
