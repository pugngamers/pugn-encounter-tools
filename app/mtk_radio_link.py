"""Offline MTKRadio v3 wire codec, not a live radio driver.

Protocol reference: src/common/radio_link.h (MIT), YiHoooong/mtkradio
commit 6d3e66bce5fe2561b13fdbf4e2d259acec5a3a8e.
NekoDrop 2.9.5 source b8173a9ac5766c9a1c46d295ccb93404c7dcbef2,
iwxradio/src/radio_shm.h: HELLO byte 6 advertises optional SHM capability.
This codec never opens SHM or marks client_ready; pipe fallback only.
No pipe opening, device ownership, driver changes or RF I/O.
"""
import struct
from dataclasses import dataclass

VERSION=3
CAP_SHM_GLOBAL=1
CAP_SHM_LOCAL=2
KNOWN_CAPABILITIES=CAP_SHM_GLOBAL | CAP_SHM_LOCAL
MAX_PAYLOAD=16384
RAW_REFERENCE_MARKER=0x4c
HEADER=struct.Struct("<HHI")
HELLO=1
RX=2
TX=3
SET_CHANNEL=4
SET_BSSID_FILTER=5
SET_ADDRESS=6
KINDS=frozenset((HELLO,RX,TX,SET_CHANNEL,SET_BSSID_FILTER,SET_ADDRESS))

@dataclass(frozen=True)
class RadioHello:
    version:int
    channel:int
    width_mhz:int
    capabilities:int=0
    raw_reference:bool=False

def parse_hello(payload, *, require_raw=False):
    if len(payload)!=8:
        raise ValueError("Invalid radio HELLO length")
    version,channel,width,r1,r2=struct.unpack("<IBBBB",payload)
    if version!=VERSION or (r1 & ~KNOWN_CAPABILITIES) or not 1<=channel<=196 or width not in (20,40,80):
        raise ValueError("Unsupported radio HELLO")
    if require_raw:
        if r2!=RAW_REFERENCE_MARKER or r1 or width!=20 or not 1<=channel<=11:
            raise ValueError("Expected isolated raw reference HELLO")
    elif r2:
        raise ValueError("Unexpected radio mode")
    return RadioHello(version,channel,width,r1,require_raw)

def split_radiotap(payload):
    """Separate the opaque radiotap metadata and 802.11 frame; no RX interpretation."""
    if len(payload)<10 or payload[0]!=0 or payload[1]!=0:
        raise ValueError("Invalid radiotap header")
    length=struct.unpack_from("<H",payload,2)[0]
    if not 8<=length<=len(payload)-2:
        raise ValueError("Truncated radiotap or wireless frame")
    # Check the mandatory presence bitmap and its extension chain.
    pos=4
    while True:
        if pos+4>length:
            raise ValueError("Truncated radiotap presence bitmap")
        present=struct.unpack_from("<I",payload,pos)[0]
        pos+=4
        if not present & (1<<31):
            break
    return payload[:length],payload[length:]

class ReceiveDecoder:
    """Bounded decoder for daemon-to-client messages, including partial reads.

    First message must be HELLO, later messages must be RX.
    A protocol error poisons the decoder; reconnect rather than resynchronize.
    """
    def __init__(self, *, require_raw=False):
        self.require_raw=require_raw
        self.pending=bytearray()
        self.hello=None
        self.failed=False

    def feed(self,chunk):
        if self.failed:
            raise ValueError("Radio stream already failed")
        messages=[]
        view=memoryview(chunk)
        pos=0
        try:
            while pos<len(view):
                if len(self.pending)<HEADER.size:
                    n=min(HEADER.size-len(self.pending),len(view)-pos)
                    self.pending.extend(view[pos:pos+n]);pos+=n
                    if len(self.pending)<HEADER.size:
                        break
                kind,reserved,length=HEADER.unpack_from(self.pending)
                if reserved or length>MAX_PAYLOAD or kind not in (HELLO,RX):
                    raise ValueError("Invalid daemon message header")
                if self.hello is None and (kind!=HELLO or length!=8):
                    raise ValueError("Expected radio HELLO")
                if self.hello is not None and (kind!=RX or length<10):
                    raise ValueError("Expected radio RX")
                n=min(HEADER.size+length-len(self.pending),len(view)-pos)
                self.pending.extend(view[pos:pos+n]);pos+=n
                if len(self.pending)<HEADER.size+length:
                    break
                payload=bytes(self.pending[HEADER.size:])
                self.pending.clear()
                if kind==HELLO:
                    self.hello=parse_hello(payload,require_raw=self.require_raw)
                    messages.append((kind,self.hello))
                else:
                    messages.append((kind,split_radiotap(payload)))
        except ValueError:
            self.failed=True
            self.pending.clear()
            raise
        return messages
