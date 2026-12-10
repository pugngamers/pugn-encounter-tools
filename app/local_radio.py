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
STATUS_REQUEST = 0x0B
STATUS_REPLY = 0x89
CHANNEL = 0x03
RESULT = 0x82
RX_MGMT = 0x84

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

def health_check(port, samples=30, clock=time.monotonic, pause=time.sleep):
    """Poll idle-radio counters; never send RF traffic or store frame contents."""
    if not 2 <= samples <= 120:
        raise ValueError("Health samples must be 2-120")
    import re
    import statistics
    decoder = Decoder()
    elapsed = []
    errors = {}
    keys = ("wire_dropped", "wire_rx_bad", "uart_overflow", "uart_frame_err")
    first = None
    last = None
    for _ in range(samples):
        start = clock()
        request = frame(STATUS_REQUEST)
        if port.write(request) != len(request):
            raise IOError("Incomplete STATUS write")
        found = None
        while clock() < start + 2.0 and found is None:
            for kind, payload in decoder.feed(port.read(4096)):
                if kind == STATUS_REPLY:
                    found = payload.decode("ascii", errors="strict")
        if found is None:
            raise TimeoutError("Missing STATUS response; USB health test stopped")
        counters = dict((k, int(v)) for k, v in re.findall(r"([a-zA-Z_][a-zA-Z_0-9]*)=(\d+)", found))
        if not all(key in counters for key in keys[:2]):
            raise ValueError("Required radio counters absent; inspect firmware compatibility")
        current = {k: counters[k] for k in keys if k in counters}
        if first is None:
            first = current
        if last is not None and (current.keys() != last.keys() or any(current[k] < last[k] for k in current)):
            raise ValueError("Radio counters reset or changed during test")
        last = current
        elapsed.append((clock() - start) * 1000)
        pause(.1)
    errors = {k: last[k] - first[k] for k in first}
    return {"status": "health_pass" if not any(errors.values()) else "health_warning",
            "samples": samples, "median_ms": round(statistics.median(elapsed), 2),
            "max_ms": round(max(elapsed), 2), "counter_deltas": errors,
            "initial_counters": first, "final_counters": last}


def advertisement_rssi(payload, channel):
    """Count only Nintendo vendor action frames, retaining no identifiers."""
    if len(payload) < 30 or payload[0] != channel:
        return None
    packet = payload[2:]
    if packet[0] & 0xfc != 0xd0 or packet[24:28] != b'\x7f\x00\x22\xaa':
        return None
    return struct.unpack("b", payload[1:2])[0]


def passive_scan(port, rounds=2, dwell=3.0, clock=time.monotonic):
    """Idle receive only. No SNIFF, join, transmit, keys or raw frame logging."""
    if not 1 <= rounds <= 5 or not 1 <= dwell <= 10:
        raise ValueError("Scan limits exceeded")
    channels = (1, 6, 11)
    stats = {ch: {"channel": ch, "advertisements": 0, "best_rssi_dbm": None} for ch in channels}
    decoder = Decoder()
    for _ in range(rounds):
        for ch in channels:
            request = frame(CHANNEL, bytes([ch]))
            if port.write(request) != len(request):
                raise IOError("Incomplete CHANNEL write")
            acknowledged = False
            deadline = clock() + 2.0
            while clock() < deadline:
                chunk = port.read(min(4096, max(1, port.in_waiting)))
                for kind, payload in decoder.feed(chunk):
                    if kind == RESULT and len(payload) == 5 and payload[0] == CHANNEL:
                        if acknowledged:
                            raise ValueError("Duplicate channel acknowledgement")
                        error = struct.unpack("<i", payload[1:])[0]
                        if error:
                            raise ValueError(f"Radio refused channel {ch}: {error}")
                        acknowledged = True
                        deadline = clock() + dwell
                    elif acknowledged and kind == RX_MGMT:
                        rssi = advertisement_rssi(payload, ch)
                        if rssi is not None:
                            row = stats[ch]
                            row["advertisements"] += 1
                            best = row["best_rssi_dbm"]
                            row["best_rssi_dbm"] = rssi if best is None else max(best, rssi)
            if not acknowledged:
                raise TimeoutError(f"No channel {ch} acknowledgement")
    total = sum(row["advertisements"] for row in stats.values())
    return {"status": "advertisements_detected" if total else "scan_no_advertisements",
            "rounds": rounds, "seconds_per_channel": dwell, "total_advertisements": total,
            "channels": list(stats.values())}


def probe(device, rates=(115200, 921600, 1500000), samples=None, scan=False):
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
                except TimeoutError:
                    continue
                result = {"port": device, "baud": baud,
                              "protocol": info.protocol, "revision": info.revision,
                              "firmware": info.firmware, "status": "radio_responded"}
                if samples is not None:
                    result.update(health_check(port, samples))
                if scan:
                    result.update(passive_scan(port))
                return result
        finally:
            port.close()
    raise TimeoutError("No radio response. Confirm compatible firmware, USB data cable, and idle board.")

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", help="Explicit idle adapter port (may reset or end an active radio session)")
    parser.add_argument("--health", type=int, metavar="SAMPLES", help="Poll idle status repeatedly (2-120)")
    parser.add_argument("--scan", action="store_true", help="Listen for LDN advertisements on 1, 6, 11; no association")
    args = parser.parse_args()
    try:
        if args.scan and (not args.port or args.health is not None):
            raise ValueError("--scan requires an explicit port and cannot be combined with --health")
        if args.health is not None and (not args.port or not 2 <= args.health <= 120):
            raise ValueError("--health requires an explicit port and 2-120 samples")
        if args.port:
            result = probe(args.port, samples=args.health, scan=args.scan)
        else:
            result = {"status": "ports_listed", "ports": list_ports()}
        print(json.dumps(result, indent=2))
        return 1 if result["status"] == "health_warning" else 0
    except Exception as exc:
        print(json.dumps({"status": "error", "message": str(exc)}, indent=2))
        return 1

if __name__ == "__main__":
    raise SystemExit(main())
