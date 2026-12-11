"""Offline CCMP-128 station reference for the MT7922 experiment.

Uses PyCryptodome AES-CCM (same primitive as pinned PokeLDN). No radio,
network, key derivation, key acquisition, persistence or factory registration.
Keys and packet numbers here must be disposable fixture values. A real key
epoch must guarantee nonce uniqueness across restarts before deployment.
"""
import struct

MAX_PN = (1 << 48) - 1
MAX_PLAINTEXT = 2304


def _mac(value):
    if not isinstance(value, bytes) or len(value) != 6 or value == bytes(6):
        raise ValueError("Invalid MAC address")
    return value


def _aad_nonce(header, pn):
    fc = int.from_bytes(header[:2], "little")
    qos = bool(fc & 0x80)
    # CCMP masks retry, power-management, more-data and subtype bits 4-6.
    aad = bytes((header[0] & 0x8f, header[1] & 0xc7))
    aad += header[4:22] + bytes((header[22] & 0x0f, 0))
    tid = header[24] & 15 if qos else 0
    if qos:
        aad += bytes((tid, 0))
    nonce = bytes((tid,)) + header[10:16] + pn.to_bytes(6, "big")
    return aad, nonce, tid


def _cipher(key, header, pn):
    from Crypto.Cipher import AES
    aad, nonce, tid = _aad_nonce(header, pn)
    cipher = AES.new(key, AES.MODE_CCM, nonce=nonce, mac_len=8)
    cipher.update(aad)
    return cipher, tid


class OfflineStationCCMP:
    """Selected-peer station fixtures, with authenticated RX and replay checks.

    Supports only 3-address nonfragmented data/QoS data, no A-MSDU, no
    hardware-decrypted frames, and a single explicitly supplied pairwise key.
    RX replay window is deliberately strict monotonic per TID; reordering,
    group keys, retransmission scheduling and real key lifecycle are separate.
    """
    def __init__(self, station, peer, *, key, first_tx_pn, key_id=0, group_rx=False):
        self.station, self.peer = _mac(station), _mac(peer)
        if self.station == self.peer or self.station[0]&1 or self.peer[0]&1:
            raise ValueError("Expected distinct unicast station and peer")
        if not isinstance(key, bytes) or len(key) != 16:
            raise ValueError("Expected CCMP-128 fixture key")
        if type(first_tx_pn) is not int or not 1 <= first_tx_pn <= MAX_PN:
            raise ValueError("Invalid initial packet number")
        if type(key_id) is not int or not 0 <= key_id <= 3:
            raise ValueError("Invalid key ID")
        if type(group_rx) is not bool or (group_rx and key_id!=1):
            raise ValueError("Group RX requires explicit key index 1")
        self._group_rx = group_rx
        self._key = key
        self._key_id = key_id
        self._next_pn = first_tx_pn
        self._rx_high = {}
        self.closed = False

    def _check(self):
        if self.closed:
            raise ValueError("Fixture session closed")

    def encode_station_data(self, destination, payload, *, sequence=0, tid=None):
        self._check()
        if self._group_rx:
            raise ValueError("Group fixture context is receive-only")
        destination = _mac(destination)
        if not isinstance(payload, bytes) or not 1 <= len(payload) <= MAX_PLAINTEXT:
            raise ValueError("Invalid plaintext length")
        if type(sequence) is not int or not 0 <= sequence <= 4095:
            raise ValueError("Invalid sequence")
        if tid is not None and (type(tid) is not int or not 0 <= tid <= 15):
            raise ValueError("Invalid QoS TID")
        pn = self._next_pn
        if pn > MAX_PN:
            self.close()
            raise ValueError("Packet number exhausted")
        # Burn the number even if encryption fails.
        self._next_pn += 1
        header = struct.pack("<HH", 0x4108 if tid is None else 0x4188, 0)
        header += self.peer + self.station + destination + struct.pack("<H", sequence << 4)
        if tid is not None:
            header += bytes((tid, 0))
        number = pn.to_bytes(6, "little")
        ccmp = number[:2] + bytes((0, 0x20 | self._key_id << 6)) + number[2:]
        cipher, _ = _cipher(self._key, header, pn)
        encrypted, tag = cipher.encrypt_and_digest(payload)
        return header + ccmp + encrypted + tag

    def decode_peer_data(self, frame):
        self._check()
        if not isinstance(frame, bytes) or not 41 <= len(frame) <= 26+16+MAX_PLAINTEXT:
            raise ValueError("Invalid protected frame length")
        fc = int.from_bytes(frame[:2], "little")
        if (fc & 0x00ff) not in (0x08, 0x88) or (fc & 0x0300) != 0x0200:
            raise ValueError("Expected infrastructure downlink data")
        if not fc & 0x4000 or fc & 0x8400 or frame[22] & 15:
            raise ValueError("Unsupported unprotected, fragmented or HT-control frame")
        destination_ok = frame[4:10] == bytes([255])*6 if self._group_rx else frame[4:10] == self.station
        if not destination_ok or frame[10:16] != self.peer:
            raise ValueError("Frame is not from the selected peer to the station")
        header_len = 26 if fc & 0x80 else 24
        if len(frame) < header_len+17 or len(frame)-header_len-16 > MAX_PLAINTEXT:
            raise ValueError("Invalid CCMP body length")
        if header_len == 26 and frame[24] & 0x80:
            raise ValueError("A-MSDU not supported")
        header = frame[:header_len]
        iv = frame[header_len:header_len+8]
        if iv[2] or iv[3] != (0x20 | self._key_id << 6):
            raise ValueError("Invalid CCMP header or key ID")
        pn = int.from_bytes(iv[:2]+iv[4:], "little")
        if pn == 0:
            raise ValueError("Invalid packet number")
        cipher, tid = _cipher(self._key, header, pn)
        if pn <= self._rx_high.get(tid, 0):
            raise ValueError("Replayed or reordered packet")
        plaintext = cipher.decrypt_and_verify(frame[header_len+8:-8], frame[-8:])
        # Never advance the replay counter before authentication succeeds.
        self._rx_high[tid] = pn
        return plaintext

    def close(self):
        self.closed = True
        self._key = None
        self._rx_high.clear()


class OfflineEthernetBridge:
    """Translate fixture Ethernet II frames to/from authenticated station MPDUs.

    No OS interface, sockets, or live I/O. Compatible byte shape for the
    existing PokeLDN userspace port read()/write() boundary. The caller owns
    a single fixture CCMP epoch. IPv4 and ARP only; custom LDN control,
    multicast/group-key downlink and real station authorization are not modeled.
    """
    _SNAP = bytes.fromhex("aaaa03000000")
    _TYPES = (b"\x08\x00", b"\x08\x06")

    def __init__(self, ccmp):
        if not isinstance(ccmp, OfflineStationCCMP) or ccmp.closed:
            raise ValueError("Expected an open fixture CCMP epoch")
        self.ccmp = ccmp
        self._sequence = 0

    def _ethernet_parts(self, frame):
        if not isinstance(frame, bytes) or not 15 <= len(frame) <= 1514:
            raise ValueError("Invalid Ethernet II length")
        destination, source, protocol = frame[:6], frame[6:12], frame[12:14]
        _mac(destination)
        _mac(source)
        if source[0]&1 or protocol not in self._TYPES:
            raise ValueError("Unsupported Ethernet source or protocol")
        return destination, source, protocol, frame[14:]

    def encode_ethernet(self, frame, *, tid=None):
        destination, source, protocol, payload = self._ethernet_parts(frame)
        if source != self.ccmp.station:
            raise ValueError("Ethernet source differs from selected station")
        sequence = self._sequence
        self._sequence = (sequence + 1) & 4095
        return self.ccmp.encode_station_data(
            destination, self._SNAP + protocol + payload,
            sequence=sequence, tid=tid)

    def decode_ethernet(self, mpdu):
        # CCMP authenticates address fields and payload before exposure.
        payload = self.ccmp.decode_peer_data(mpdu)
        if len(payload)<9 or not payload.startswith(self._SNAP):
            raise ValueError("Expected RFC1042 SNAP")
        frame = mpdu[4:10] + mpdu[16:22] + payload[6:]
        self._ethernet_parts(frame)
        return frame

    def close(self):
        self.ccmp.close()


class OfflineRadioStation:
    """Single disposable fixture session composing wire, join and CCMP layers.

    Returns command bytes to a test harness only. No pipe, driver, network,
    real key provisioning or PokeLDN registration. A successful association
    does not authorize real traffic. A fixture-only explicit key transition
    is required. Failure/EOF closes the epoch without reconnecting.
    """
    def __init__(self, station, peer, channel, *, capability, listen_interval, ies):
        from mtk_radio_link import RawTuningSession, StationJoinPlan
        if type(channel) is not int or not 1<=channel<=11:
            raise ValueError("Invalid target channel")
        if not isinstance(station,bytes) or len(station)!=6 or station[0]&3!=2:
            raise ValueError("Expected locally administered unicast fixture station")
        self.radio=RawTuningSession(track_tx=True)
        self.join=StationJoinPlan(station,peer,capability=capability,
                                  listen_interval=listen_interval,ies=ies)
        self.channel=channel
        self.state="await_hello"
        self.bridge=None
        self.epoch=None
        self._control_observed=False
        self._sequence=0
        self._last_time=None

    @staticmethod
    def _packet(kind,payload):
        from mtk_radio_link import HEADER, MAX_PAYLOAD
        if len(payload)>MAX_PAYLOAD:
            raise ValueError("Oversize fixture command")
        return HEADER.pack(kind,0,len(payload))+payload

    def _tx(self,frame,now):
        from mtk_radio_link import TX
        self.radio.begin_tx(now)
        # Minimal eight-byte radiotap, no FCS, rate or hardware crypto flags.
        return self._packet(TX,bytes.fromhex("0000080000000000")+frame)

    def _end(self,state):
        if self.epoch is not None:
            self.epoch.close()
        self.join.close()
        self.state=state

    def _fail(self,reason):
        self._end("failed")
        raise ValueError(reason)

    def _time(self,now):
        if self.state in ("failed","closed"):
            raise ValueError("Fixture radio session ended")
        try:
            self.radio.tick(now)
            self.join.tick(now)
        except ValueError:
            self._end("failed")
            raise
        self._last_time=now

    def configure(self,now):
        from mtk_radio_link import SET_CHANNEL, SET_ADDRESS
        self._time(now)
        if self.state!="configure":
            self._fail("Radio HELLO required before configuration")
        self.radio.begin_tune(self.channel,now)
        self.state="tuning"
        return (self._packet(SET_ADDRESS,self.join.observer.station),
                self._packet(SET_CHANNEL,bytes((self.channel,))))

    def authenticate(self,now):
        self._time(now)
        if self.state!="tuned" or self.radio.tx.state!="idle":
            self._fail("Confirmed channel result required before authentication")
        frame=self.join.authentication_request(self._sequence,now)
        self._sequence+=1
        self.state="authenticating"
        return self._tx(frame,now)

    def associate(self,now):
        self._time(now)
        if self.state!="auth_observed" or self.radio.tx.state!="idle":
            self._fail("Authentication response required before association")
        frame=self.join.association_request(self._sequence,now)
        self._sequence+=1
        self.state="associating"
        return self._tx(frame,now)

    def install_fixture_key(self,key,first_tx_pn,now):
        self._time(now)
        if self.state!="associated_unverified" or self.radio.tx.state!="idle":
            self._fail("Association observation required; no fixture rekey")
        try:
            self.epoch=OfflineLDNKeyEpoch(
                self.join.observer.station,self.join.observer.peer,
                fixture_key=key,first_tx_pn=first_tx_pn)
            self.bridge=self.epoch.bridge
        except ValueError:
            self._end("failed")
            raise
        self.bridge._sequence=self._sequence
        self.state="fixture_control"

    def send_control(self,payload,now):
        self._time(now)
        if self.state not in ("fixture_control","fixture_data") or self.radio.tx.state!="idle":
            self._fail("Fixture control requires a key and completed prior TX")
        try:
            return self._tx(self.epoch.encode_control(self.join.observer.peer,payload),now)
        except ValueError:
            self._end("failed")
            raise

    def authorize_fixture(self,now):
        """Simulates upstream authorization; not real LDN authentication."""
        self._time(now)
        if self.state!="fixture_control" or self.radio.tx.state!="idle" or not self._control_observed:
            self._fail("Fixture control response and completed prior TX required")
        self.epoch.set_authorized_fixture()
        self.state="fixture_data"

    def send_ethernet(self,frame,now):
        self._time(now)
        if self.state!="fixture_data" or self.radio.tx.state!="idle":
            self._fail("Fixture key transition and completed prior TX required")
        try:
            return self._tx(self.epoch.encode_ethernet(frame),now)
        except ValueError:
            self._end("failed")
            raise

    def feed(self,chunk,now):
        self._time(now)
        before=self.state
        try:
            captures=self.radio.feed(chunk,now)
            if before=="await_hello" and self.radio.decoder.hello is not None:
                self.state="configure"
            elif before=="tuning" and self.radio.state=="idle":
                self.state="tuned"
            result=[]
            for evidence in captures:
                # Unknown FCS presence is not proof it was stripped. The
                # synthetic harness explicitly marks its frames FCS-free.
                if evidence["reported_includes_fcs"] is not False or evidence["reported_bad_fcs"] is not False:
                    continue
                frame=evidence["mpdu"]
                if self.state not in ("authenticating","auth_observed","associating","associated_unverified","fixture_control","fixture_data"):
                    continue
                if frame[0]&0x0c==0:
                    event=self.join.observe(frame,now)
                    if event is None:
                        continue
                    if event.phase=="disconnected":
                        if self.radio.tx.state!="idle":
                            self._fail("Disconnect with unresolved TX outcome")
                        self._end("closed")
                        return []
                    if event.status:
                        self._fail("Fixture peer rejected station join")
                    self.state=self.join.state
                elif self.state in ("fixture_control","fixture_data") and frame[0]&0x0c==8:
                    try:
                        event=self.epoch.decode(frame)
                        if event[0]=="control":
                            self._control_observed=True
                            result.append(event)
                        else:
                            result.append(event[1])
                    except ValueError:
                        # Unauthenticated/malformed/replayed frames are dropped.
                        continue
            return result
        except ValueError:
            self._end("failed")
            raise

    def close(self):
        if self.state in ("closed","failed"):
            return
        try:
            self.radio.close()
        except ValueError:
            self._end("failed")
            raise
        unresolved=self.state in ("authenticating","associating","tuning")
        self._end("failed" if unresolved else "closed")
        if unresolved:
            raise ValueError("Fixture ended during unresolved handshake")


class OfflineLDNKeyEpoch:
    """Fixture-only boundary matching PokeLDN's supplied WLAN key contract.

    Key index 0 for direct data; index 1 for broadcast receive. Upstream
    supplies the same derived key for both. This does not derive real keys,
    authenticate Nintendo messages or guarantee replay safety across sessions.
    A caller simulates the separate upstream set_authorized transition.
    """
    CONTROL = bytes.fromhex("88b7")
    SNAP = bytes.fromhex("aaaa03000000")
    def __init__(self,station,peer,*,fixture_key,first_tx_pn=1):
        self.direct=OfflineStationCCMP(station,peer,key=fixture_key,first_tx_pn=first_tx_pn)
        self.group=OfflineStationCCMP(station,peer,key=fixture_key,first_tx_pn=1,key_id=1,group_rx=True)
        self.bridge=OfflineEthernetBridge(self.direct)
        # Same key and transmitter across slots: share a conservative replay
        # high-water mark, since CCMP nonce does not contain the key index.
        self.group._rx_high=self.direct._rx_high
        self.authorized=False
        self.closed=False

    def _check(self):
        if self.closed:
            raise ValueError("Fixture key epoch closed")

    def set_authorized_fixture(self):
        self._check()
        if self.authorized:
            raise ValueError("Duplicate fixture authorization")
        self.authorized=True

    def encode_control(self,destination,payload):
        self._check()
        if destination!=self.direct.peer or not isinstance(payload,bytes) or not 1<=len(payload)<=1500:
            raise ValueError("Expected selected-peer control payload")
        seq=self.bridge._sequence
        self.bridge._sequence=(seq+1)&4095
        return self.direct.encode_station_data(destination,self.SNAP+self.CONTROL+payload,sequence=seq)

    def encode_ethernet(self,frame):
        self._check()
        if not self.authorized:
            raise ValueError("Ordinary data requires fixture authorization")
        return self.bridge.encode_ethernet(frame)

    def decode(self,mpdu):
        self._check()
        if not isinstance(mpdu,bytes) or len(mpdu)<24:
            raise ValueError("Invalid fixture MPDU")
        group=bool(mpdu[4]&1)
        payload=(self.group if group else self.direct).decode_peer_data(mpdu)
        if not payload.startswith(self.SNAP) or len(payload)<9:
            raise ValueError("Expected SNAP payload")
        source=mpdu[16:22]
        if payload[6:8]==self.CONTROL:
            if group or source!=self.direct.peer:
                raise ValueError("Expected direct selected-peer control")
            if len(payload)>1508:
                raise ValueError("Control too long")
            return ("control",source,payload[8:])
        if not self.authorized:
            raise ValueError("Ordinary data before fixture authorization")
        ethernet=mpdu[4:10]+source+payload[6:]
        self.bridge._ethernet_parts(ethernet)
        return ("ethernet",ethernet)

    def close(self):
        self.direct.close()
        self.group.close()
        self.authorized=False
        self.closed=True
