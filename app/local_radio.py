"""First-contact USB diagnostics for an idle, explicitly selected LDN radio.

Independent implementation of the published PokeLDN wire format. No keys,
game data, Wi-Fi commands, flashing, or automatic port opening.
"""
from dataclasses import dataclass
import argparse
import json
import struct
import time
import zlib

MAX_FRAME = 4096
HELLO = 0x01
INFO = 0x81

def cobs_encode(raw):
    result = bytearray(b'\0')
    mark, count = 0, 1
    for byte in raw:
        if byte == 0:
            result[mark] = count
            mark = len(result)
            result.append(0)
            count = 1
        else:
            result.append(byte)
            count += 1
            if count == 255:
                result[mark] = count
                mark = len(result)
                result.append(0)
                count = 1
    result[mark] = count
    return bytes(result)

def cobs_decode(raw):
    if not raw or len(raw) > MAX_FRAME or 0 in raw:
        raise ValueError("Invalid COBS frame")
    result = bytearray()
    pos = 0
    while pos < len(raw):
        count = raw[pos]
        end = pos + count
        if end > len(raw):
            raise ValueError("Truncated COBS frame")
        result.extend(raw[pos+1:end])
        pos = end
        if count != 255 and pos < len(raw):
            result.append(0)
    return bytes(result)

def frame(kind, payload=b''):
    raw = bytes([kind]) + payload
    result = cobs_encode(raw + struct.pack('<I', zlib.crc32(raw)))
    if len(result) > MAX_FRAME:
        raise ValueError("Frame too large")
    return result + b'\0'

def decode(raw):
    data = cobs_decode(raw)
    if len(data) < 5 or zlib.crc32(data[:-4]) != struct.unpack('<I', data[-4:])[0]:
        raise ValueError("Invalid CRC")
    return data[0], data[1:-4]

class Decoder:
    def __init__(self):
        self.buf = bytearray()
        self.discard = False

    def feed(self, chunk):
        for byte in chunk:
            if byte == 0:
                if not self.discard and self.buf:
                    try:
                        yield decode(bytes(self.buf))
                    except ValueError:
                        pass
                self.buf.clear()
                self.discard = False
            elif not self.discard:
                if len(self.buf) >= MAX_FRAME:
                    self.buf.clear()
                    self.discard = True
                else:
                    self.buf.append(byte)

@dataclass(frozen=True)
class RadioInfo:
    protocol: int
    revision: int
    firmware: str

def parse_info(payload):
    if len(payload) < 15 or payload[0] != 1:
        raise ValueError("Unsupported radio protocol or incomplete INFO")
    firmware = payload[14:].rstrip(b'\0').decode('ascii', errors='strict')
    if not firmware or len(firmware) > 256 or any(not ch.isprintable() for ch in firmware):
        raise ValueError("Invalid firmware identification")
    # Hardware MAC addresses are not needed in diagnostic output.
    return RadioInfo(payload[0], payload[13], firmware)

def handshake(port, timeout=2.0, clock=time.monotonic):
    request = b'\0' + frame(HELLO)
    if port.write(request) != len(request):
        raise IOError("Incomplete USB write")
    decoder = Decoder()
    deadline = clock() + timeout
    while clock() < deadline:
        chunk = port.read(256)
        for kind, payload in decoder.feed(chunk):
            if kind == INFO:
                return parse_info(payload)
    raise TimeoutError("No compatible radio INFO response")

def list_ports():
    from serial.tools.list_ports import comports
    return [{"port": p.device, "description": p.description,
             "vid": None if p.vid is None else f"{p.vid:04x}",
             "pid": None if p.pid is None else f"{p.pid:04x}"}
            for p in sorted(comports(), key=lambda p:p.device)]

def probe(device, rates=(115200, 921600, 1500000)):
    import serial
    if device not in {p["port"] for p in list_ports()}:
        raise ValueError("Selected port is not currently enumerated")
    for baud in rates:
        port = serial.Serial(port=None, baudrate=baud, timeout=.1,
                             write_timeout=1)
        try:
            port.dtr = False
            port.rts = False
            port.port = device
            port.open()
            # Opening some boards causes a reset. Retry at the same rate.
            for _ in range(3):
                try:
                    info = handshake(port)
                    return {"port": device, "baud": baud,
                            "protocol": info.protocol, "revision": info.revision,
                            "firmware": info.firmware, "status": "radio_responded"}
                except TimeoutError:
                    continue
        finally:
            port.close()
    raise TimeoutError("No radio response. Confirm compatible firmware, USB data cable, and idle board.")

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", help="Explicit idle adapter port (may reset or end an active radio session)")
    args = parser.parse_args()
    try:
        if args.port:
            result = probe(args.port)
        else:
            result = {"status": "ports_listed", "ports": list_ports()}
        print(json.dumps(result, indent=2))
        return 0
    except Exception as exc:
        print(json.dumps({"status": "error", "message": str(exc)}, indent=2))
        return 1

if __name__ == "__main__":
    raise SystemExit(main())
