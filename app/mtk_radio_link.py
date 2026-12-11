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
TX_RESULT=0x105  # Private raw-reference transmission evidence.
CHANNEL_RESULT=0x104  # Private raw-reference extension, not stock MTKRadio.
KINDS=frozenset((HELLO,RX,TX,SET_CHANNEL,SET_BSSID_FILTER,SET_ADDRESS))

@dataclass(frozen=True)
class RadioHello:
    version:int
    channel:int
    width_mhz:int
    capabilities:int=0
    raw_reference:bool=False

@dataclass(frozen=True)
class ChannelResult:
    requested:int
    reported:int
    width_mhz:int
    driver_ok:bool


def parse_channel_result(payload):
    """Driver-reported tuning outcome, never independent RF confirmation."""
    if len(payload)!=4:
        raise ValueError("Invalid channel result length")
    requested,reported,width,status=payload
    if not 1<=requested<=11 or status not in (0,1):
        raise ValueError("Invalid channel result")
    if status and (requested!=reported or width!=20):
        raise ValueError("Inconsistent successful channel result")
    return ChannelResult(requested,reported,width,bool(status))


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

    First message must be HELLO, later messages must be RX or (raw only)
    a channel result.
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
                if reserved or length>MAX_PAYLOAD or kind not in ((HELLO,RX,CHANNEL_RESULT,TX_RESULT) if self.require_raw else (HELLO,RX)):
                    raise ValueError("Invalid daemon message header")
                if self.hello is None and (kind!=HELLO or length!=8):
                    raise ValueError("Expected radio HELLO")
                if self.hello is not None and not ((kind==RX and length>=10) or
                                                   (self.require_raw and kind==CHANNEL_RESULT and length==4) or
                                                   (self.require_raw and kind==TX_RESULT and length==6)):
                    raise ValueError("Expected radio RX or raw channel result")
                n=min(HEADER.size+length-len(self.pending),len(view)-pos)
                self.pending.extend(view[pos:pos+n]);pos+=n
                if len(self.pending)<HEADER.size+length:
                    break
                payload=bytes(self.pending[HEADER.size:])
                self.pending.clear()
                if kind==HELLO:
                    self.hello=parse_hello(payload,require_raw=self.require_raw)
                    messages.append((kind,self.hello))
                elif kind==CHANNEL_RESULT:
                    messages.append((kind,parse_channel_result(payload)))
                elif kind==TX_RESULT:
                    messages.append((kind,parse_tx_result(payload)))
                else:
                    messages.append((kind,split_radiotap(payload)))
        except ValueError:
            self.failed=True
            self.pending.clear()
            raise
        return messages


    def finish(self):
        """Reject a truncated or empty transcript on end-of-stream."""
        if self.failed:
            raise ValueError("Radio stream already failed")
        if self.hello is None or self.pending:
            self.failed=True
            self.pending.clear()
            raise ValueError("Incomplete radio transcript")


def inspect_raw_capture(payload, expected_channel):
    """Offline radiotap evidence, not proof of channel tuning or TX ACK.

    Unknown or missing channel metadata remains unverified. Never strip FCS
    or rewrite an MPDU. This helper performs no radio or device I/O.
    """
    if type(expected_channel) is not int or not 1 <= expected_channel <= 11:
        raise ValueError("Expected US 2.4GHz channel 1-11")
    tap, frame = split_radiotap(payload)
    if len(frame) < 24:
        raise ValueError("Raw reference MPDU too short")
    present = struct.unpack_from("<I", tap, 4)[0]
    # All presence words precede the aligned field area.
    pos = 4
    while True:
        word = struct.unpack_from("<I", tap, pos)[0]
        pos += 4
        if not word & (1 << 31):
            break
    flags = frequency = None
    for bit, alignment, size in ((0,8,8),(1,1,1),(2,1,1),(3,2,4)):
        if not present & (1 << bit):
            continue
        pos = (pos + alignment - 1) & ~(alignment - 1)
        if pos + size > len(tap):
            raise ValueError("Truncated standard radiotap field")
        if bit == 1:
            flags = tap[pos]
        elif bit == 3:
            frequency = struct.unpack_from("<H", tap, pos)[0]
        pos += size
    return {
        "reported_frequency_mhz": frequency,
        "reported_channel_matches": None if frequency is None else frequency == 2407 + 5 * expected_channel,
        "reported_bad_fcs": None if flags is None else bool(flags & 0x40),
        "reported_includes_fcs": None if flags is None else bool(flags & 0x10),
        "mpdu": frame,
    }


class RawTuningSession:
    """Offline pre-TX state machine. No live transport or trade authorization.

    A caller supplies monotonic timestamps. One outstanding tune request is
    allowed, with a bounded deadline. The driver result is not an RF test.
    Frames during a tune are discarded, never attributed to the new channel.
    """
    def __init__(self, *, track_tx=False):
        self.decoder=ReceiveDecoder(require_raw=True)
        self.tx=TxEvidenceTracker() if track_tx else None
        self.state="await_hello"
        self.channel=None
        self.requested=None
        self.deadline=None
        self.last_time=None

    def _fail(self, reason):
        self.state="failed"
        self.requested=None
        self.deadline=None
        raise ValueError(reason)

    def _time(self, now):
        import math
        if self.state in ("failed","closed"):
            raise ValueError("Raw session is not usable")
        if type(now) not in (int,float) or not math.isfinite(now) or now<0:
            self._fail("Invalid monotonic timestamp")
        if self.last_time is not None and now<self.last_time:
            self._fail("Monotonic timestamp regressed")
        self.last_time=now
        if self.deadline is not None and now>=self.deadline:
            self._fail("Channel result timed out")
        if self.tx is not None:
            try:
                self.tx.tick(now)
            except ValueError:
                self._fail("TX outcome failed or unknown")

    def begin_tune(self, channel, now, timeout=2.0):
        """Record an intended request; never send it to a radio."""
        self._time(now)
        if self.state!="idle" or (self.tx is not None and (self.tx.state!="idle" or self.tx.seen)):
            self._fail("No new tune allowed in current state")
        if type(channel) is not int or not 1<=channel<=11:
            self._fail("Invalid raw channel")
        import math
        if type(timeout) not in (int,float) or not math.isfinite(timeout) or not 0<timeout<=5:
            self._fail("Invalid tune timeout")
        self.requested=channel
        self.deadline=now+timeout
        self.state="tuning"

    def begin_tx(self,now):
        self._time(now)
        if self.state!="idle" or self.tx is None:
            self._fail("TX evidence tracking unavailable")
        try:
            self.tx.begin(now)
        except ValueError:
            self._fail("Overlapping or exhausted TX request")

    def tick(self, now):
        self._time(now)

    def feed(self, chunk, now):
        self._time(now)
        accepted=[]
        try:
            for kind,value in self.decoder.feed(chunk):
                if kind==HELLO:
                    if self.state!="await_hello":
                        self._fail("Unexpected raw HELLO")
                    self.channel=value.channel
                    self.state="idle"
                elif kind==CHANNEL_RESULT:
                    if self.state!="tuning" or value.requested!=self.requested or not value.driver_ok:
                        self._fail("Unsolicited, mismatched or failed tune")
                    self.channel=value.reported
                    self.requested=None
                    self.deadline=None
                    self.state="idle"
                elif kind==TX_RESULT:
                    if self.state!="idle" or self.tx is None:
                        self._fail("TX evidence requires a dedicated transmission-aware client")
                    self.tx.observe(value,now)
                elif kind==RX and self.state=="idle":
                    evidence=inspect_raw_capture(value[0]+value[1],self.channel)
                    if evidence["reported_channel_matches"] is True and evidence["reported_bad_fcs"] is not True:
                        accepted.append(evidence)
        except ValueError:
            self.state="failed"
            self.requested=None
            self.deadline=None
            raise
        return accepted

    def close(self):
        if self.state=="closed":
            return
        if self.state=="failed":
            raise ValueError("Raw session failed")
        try:
            self.decoder.finish()
            if self.tx is not None:
                self.tx.finish()
            if self.state!="idle":
                self._fail("Raw session closed during unresolved operation")
        except ValueError:
            self.state="failed"
            self.requested=None
            self.deadline=None
            raise
        self.state="closed"


@dataclass(frozen=True)
class StationAssociationResult:
    phase:str
    status:int
    association_id:int|None=None


class StationAssociationObserver:
    """Offline observation of one explicitly selected station/peer exchange.

    Only open-system authentication responses and infrastructure association
    responses are modeled. No transmission, key handling, encryption,
    network authorization or PokeLDN registration is performed. A successful
    observation is not evidence of a working Nintendo session.
    """
    def __init__(self, station, peer):
        for addr in (station,peer):
            if not isinstance(addr,bytes) or len(addr)!=6 or addr[0]&1 or addr==bytes(6):
                raise ValueError("Expected individual MAC address")
        if station==peer:
            raise ValueError("Station and peer must differ")
        self.station=station
        self.peer=peer
        self.state="await_auth"
        self.association_id=None

    def observe(self, frame):
        if self.state in ("failed","closed"):
            raise ValueError("Association observation ended")
        if not isinstance(frame,bytes) or len(frame)<24:
            return None
        fc=struct.unpack_from("<H",frame)[0]
        if fc&0x000f or fc&0x0300:
            return None
        if (frame[4:10],frame[10:16],frame[16:22])!=(self.station,self.peer,self.peer):
            return None
        subtype=(fc>>4)&15
        if subtype not in (1,10,11,12):
            return None
        # Protected, fragmented or HT-control management frames are outside
        # this narrow parser. Do not interpret encrypted or shifted bodies.
        if fc&0xc400 or struct.unpack_from("<H",frame,22)[0]&15:
            return None
        body=frame[24:]
        if subtype in (10,12):
            if len(body)<2:
                return None
            self.state="closed"
            return StationAssociationResult("disconnected",struct.unpack_from("<H",body)[0])
        if subtype==11:
            if self.state!="await_auth" or len(body)<6:
                return None
            algorithm,sequence,status=struct.unpack_from("<HHH",body)
            if algorithm!=0 or sequence!=2:
                return None
            self.state="await_assoc" if status==0 else "failed"
            return StationAssociationResult("authentication",status)
        if self.state!="await_assoc" or len(body)<6:
            return None
        _,status,aid=struct.unpack_from("<HHH",body)
        if status:
            self.state="failed"
            return StationAssociationResult("association",status)
        if aid&0xc000!=0xc000 or not 1<=aid&0x3fff<=2007:
            self.state="failed"
            raise ValueError("Invalid successful association identifier")
        self.association_id=aid&0x3fff
        self.state="associated_unverified"
        return StationAssociationResult("association",0,self.association_id)


class StationJoinPlan:
    """Offline request/response handshake for a selected peer.

    The caller supplies association IEs from a separately validated network
    profile. No LDN-specific IE/key inference, transmission or authorization.
    Each returned MPDU is a test vector, not a live transport operation.
    No automatic retries: a failed or ambiguous exchange ends the plan.
    """
    def __init__(self, station, peer, *, capability, listen_interval, ies):
        self.observer=StationAssociationObserver(station,peer)
        if type(capability) is not int or not 0<=capability<=65535:
            raise ValueError("Invalid station capability")
        if type(listen_interval) is not int or not 1<=listen_interval<=65535:
            raise ValueError("Invalid listen interval")
        if not isinstance(ies,bytes) or len(ies)>1024:
            raise ValueError("Invalid association IE data")
        fields={}
        offset=0
        while offset<len(ies):
            if offset+2>len(ies):
                raise ValueError("Truncated association IE")
            kind,length=ies[offset:offset+2]
            offset+=2
            if offset+length>len(ies):
                raise ValueError("Truncated association IE body")
            if kind in (0,1,48,50):
                if kind in fields:
                    raise ValueError("Duplicate association IE")
                fields[kind]=ies[offset:offset+length]
            offset+=length
        if not 1<=len(fields.get(0,b""))<=32 or not 1<=len(fields.get(1,b""))<=8:
            raise ValueError("Explicit SSID and supported rates required")
        self.assoc_body=struct.pack("<HH",capability,listen_interval)+ies
        self.state="new"
        self.deadline=None
        self.last_time=None

    def _fail(self, reason):
        self.state="failed"
        self.deadline=None
        raise ValueError(reason)

    def _time(self, now):
        import math
        if self.state in ("failed","closed"):
            raise ValueError("Station join plan ended")
        if type(now) not in (int,float) or not math.isfinite(now) or now<0:
            self._fail("Invalid monotonic time")
        if self.last_time is not None and now<self.last_time:
            self._fail("Monotonic time regressed")
        self.last_time=now
        if self.deadline is not None and now>=self.deadline:
            self._fail("Station response deadline expired")

    def _request(self, subtype, sequence, body, now, timeout):
        import math
        if type(sequence) is not int or not 0<=sequence<=4095:
            self._fail("Invalid management sequence")
        if type(timeout) not in (int,float) or not math.isfinite(timeout) or not 0<timeout<=10:
            self._fail("Invalid station timeout")
        self.deadline=now+timeout
        return (struct.pack("<HH",subtype<<4,0)+self.observer.peer+
                self.observer.station+self.observer.peer+
                struct.pack("<H",sequence<<4)+body)

    def authentication_request(self, sequence, now, timeout=3):
        self._time(now)
        if self.state!="new":
            self._fail("Authentication request already issued")
        frame=self._request(11,sequence,struct.pack("<HHH",0,1,0),now,timeout)
        self.state="await_auth"
        return frame

    def association_request(self, sequence, now, timeout=3):
        self._time(now)
        if self.state!="auth_observed":
            self._fail("Authentication must be observed first")
        frame=self._request(0,sequence,self.assoc_body,now,timeout)
        self.state="await_assoc"
        return frame

    def observe(self, frame, now):
        self._time(now)
        if self.state=="new":
            return None
        # Do not consume an association response before its request.
        if self.state=="auth_observed" and isinstance(frame,bytes) and len(frame)>=2 and (frame[0]&0xfc)==0x10:
            return None
        try:
            result=self.observer.observe(frame)
        except ValueError:
            self.state="failed"
            self.deadline=None
            raise
        if result is None:
            return None
        self.deadline=None
        if result.phase=="disconnected":
            self.state="closed"
        elif result.status:
            self.state="failed"
        elif result.phase=="authentication" and self.state=="await_auth":
            self.state="auth_observed"
        elif result.phase=="association" and self.state=="await_assoc":
            self.state="associated_unverified"
        else:
            self._fail("Unexpected station response")
        return result

    def tick(self, now):
        self._time(now)

    def close(self):
        if self.state not in ("failed","closed"):
            self.state="closed"
            self.deadline=None


@dataclass(frozen=True)
class TxResult:
    token:int
    phase:int
    driver_ok:bool
    tries:int


def parse_tx_result(payload):
    """TX-free evidence, not a verified over-air ACK or application delivery."""
    if len(payload)!=6:
        raise ValueError("Invalid TX result length")
    token,phase,status,tries,reserved=struct.unpack("<HBBBB",payload)
    if not 1<=token<=8191 or phase not in (0,1) or status not in (0,1) or reserved:
        raise ValueError("Invalid TX evidence")
    if phase==0 and (status!=1 or tries):
        raise ValueError("Invalid TX submission evidence")
    return TxResult(token,phase,bool(status),tries)


class TxEvidenceTracker:
    """Offline single outstanding request with explicit terminal outcomes.

    The consumer records intent before submission. No transport, resend,
    RF assertion or permission to operate a physical radio.
    """
    def __init__(self):
        self.state="idle"
        self.token=None
        self.deadline=None
        self.last_time=None
        self.seen=set()

    def _fail(self,reason):
        self.state="failed"
        self.deadline=None
        raise ValueError(reason)

    def tick(self,now):
        import math
        if self.state=="failed":
            raise ValueError("TX evidence tracker failed")
        if type(now) not in (int,float) or not math.isfinite(now) or now<0 or (self.last_time is not None and now<self.last_time):
            self._fail("Invalid TX time")
        self.last_time=now
        if self.deadline is not None and now>=self.deadline:
            self._fail("TX outcome unknown after deadline")

    def begin(self,now):
        self.tick(now)
        if self.state!="idle" or len(self.seen)>=256:
            self._fail("TX request not allowed")
        self.state="await_submission"
        self.deadline=now+2

    def observe(self,result,now):
        self.tick(now)
        if not isinstance(result,TxResult):
            self._fail("Expected TX evidence")
        if self.state=="await_submission" and result.phase==0:
            if result.token in self.seen or not result.driver_ok or result.tries:
                self._fail("Invalid or reused submission token")
            self.token=result.token
            self.seen.add(result.token)
            self.state="await_completion"
            self.deadline=now+2
            return None
        if self.state!="await_completion" or result.phase!=1 or result.token!=self.token:
            self._fail("Unexpected TX completion evidence")
        if not result.driver_ok:
            self._fail("Firmware reported TX failure")
        self.state="idle"
        self.deadline=None
        self.token=None
        return result

    def finish(self):
        if self.state!="idle":
            self._fail("Unresolved TX outcome")
