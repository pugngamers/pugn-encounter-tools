"""Original geometric application mark. Generates PNG and ICO using stdlib only.

The mark is a dark rounded square with three ascending cyan/white bars,
not a ball, character, franchise emblem, or downloaded graphic.
"""
import argparse
import binascii
from pathlib import Path
import struct
import subprocess
import sys
import zlib


def chunk(kind, payload):
    return struct.pack(">I", len(payload)) + kind + payload + struct.pack(">I", binascii.crc32(kind + payload) & 0xffffffff)


def sample(x, y):
    # Normalized 100x100 design; outside the rounded square is transparent.
    dx, dy = max(abs(x-50)-36, 0), max(abs(y-50)-36, 0)
    if dx*dx+dy*dy > 12*12:
        return (0,0,0,0)
    if 18 <= x <= 31 and 57 <= y <= 78:
        return (63,218,208,255)
    if 39 <= x <= 52 and 42 <= y <= 78:
        return (63,218,208,255)
    if 60 <= x <= 76 and 20 <= y <= 78:
        return (241,249,252,255)
    # The diagonal cutout is an abstract rising signal; no game imagery.
    return (17,36,58,255)


def png(size):
    if size not in (16,24,32,48,64,128,256,512):
        raise ValueError("Unsupported icon size")
    raw = bytearray()
    for j in range(size):
        raw.append(0)
        for i in range(size):
            # Two-by-two supersampling for crisp small icons.
            pixels = [sample((i+a)*100/size,(j+b)*100/size) for a in (.25,.75) for b in (.25,.75)]
            raw.extend(sum(p[k] for p in pixels)//4 for k in range(4))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB",size,size,8,6,0,0,0)) + chunk(b"IDAT", zlib.compress(raw,9)) + chunk(b"IEND", b"")


def ico():
    sizes=(16,24,32,48,64,128,256)
    frames=[png(n) for n in sizes]
    header=bytearray(struct.pack("<HHH",0,1,len(sizes)))
    offset=6+16*len(sizes)
    for n,frame in zip(sizes,frames):
        header.extend(struct.pack("<BBBBHHII",n%256,n%256,0,0,1,32,len(frame),offset))
        offset+=len(frame)
    return bytes(header)+b"".join(frames)


def generate(build_dir, app_dir):
    build_dir=Path(build_dir).resolve()
    app_dir=Path(app_dir).resolve()
    app_dir.mkdir(parents=True,exist_ok=True)
    image=png(512)
    icon=ico()
    (app_dir/"turbo_icon.png").write_bytes(image)
    (app_dir/"turbo_icon.ico").write_bytes(icon)
    (build_dir/"splash"/"icon.ico").write_bytes(icon)
    subprocess.check_call([sys.executable, str(build_dir/"make_icon.py")],cwd=build_dir)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--build",type=Path,default=Path(__file__).resolve().parent)
    p.add_argument("--app",type=Path,default=Path(__file__).resolve().parents[1]/"app")
    a=p.parse_args()
    generate(a.build,a.app)
