"""PokeLDN client-side native-radio integration boundary.

Pinned to PokeLDN 0.69.24's wlan factory and userspace IP interfaces.
This module does not acquire hardware, install drivers, open a privileged
pipe or register itself. The caller must supply a real managed lease
provider; no default or fixture provider exists in the product. In
particular, OfflineRadioStation is NOT such a provider.

Provider contract (async context managers):
  monitor() -> radio with bytes address, tune(channel), receive()
  station(StationRequest) -> associated radio with bytes address,
      send_control(peer, payload), send_ethernet(frame), authorize(), receive()
Each receive() returns a RadioEvent. Context exit must close the actual
radio and verify restoration; uncertain recovery must raise and latch
the privileged provider. The provider owns authenticated transport,
exclusive driver ownership, firmware status, key epochs and replay policy.
A provider must not translate a failed or ambiguous lease into success.
"""
from __future__ import annotations

from contextlib import asynccontextmanager
from dataclasses import dataclass, field
import secrets

import trio


_CHANNELS = (1, 6, 11)


def _unicast(address):
    return (isinstance(address, bytes) and len(address) == 6
            and address != bytes(6) and not address[0] & 1)


@dataclass(frozen=True)
class StationRequest:
    address: bytes
    peer: bytes
    ssid: str
    channel: int
    key: bytes = field(repr=False)


@dataclass(frozen=True)
class RadioEvent:
    kind: str
    payload: bytes = field(default=b"", repr=False)
    channel: int = 0
    source: bytes = b""


class ManagedMonitor:
    def __init__(self, radio, wlan):
        if not _unicast(radio.address):
            raise ConnectionError("Managed monitor has no valid radio address")
        self._radio, self._wlan = radio, wlan
        self._channel = None
        self._filter = None

    def name(self):
        return "pugn-native-monitor"

    def address(self):
        return self._wlan.MACAddress(self._radio.address)

    def set_filter(self, address):
        self._filter = None if address is None else bytes(self._wlan.MACAddress(address) if isinstance(address, str) else address)

    async def set_channel(self, channel):
        if type(channel) is not int or channel not in _CHANNELS:
            raise ValueError("Native reference supports channels 1, 6 and 11 only")
        self._channel = None
        await self._radio.tune(channel)
        self._channel = channel

    async def recv(self):
        while True:
            event = await self._radio.receive()
            if event.kind == "disconnect":
                raise ConnectionError("Managed radio disconnected during scan")
            if event.kind != "action" or self._channel is None or event.channel != self._channel:
                continue
            frame = event.payload
            if not isinstance(frame, bytes) or not 24 <= len(frame) <= 4096 or frame[0] != 0xd0:
                continue
            if self._filter is not None and frame[4:10] != self._filter:
                continue
            rt = self._wlan.RadiotapFrame(frame)
            rt.frequency = self._wlan.Channels[event.channel]
            rt.channel_flags = 0
            return rt

    async def send_frame(self, *args, **kwargs):
        raise NotImplementedError("Native monitor is discovery-only")

    async def recv_frame(self):
        raise NotImplementedError("Native monitor does not implement host mode")


class ManagedStation:
    def __init__(self, radio, request, port, wlan):
        if radio.address != request.address:
            raise ConnectionError("Managed station address does not match the lease")
        self._radio, self._request, self._port, self._wlan = radio, request, port, wlan
        self._events_send, self._events = trio.open_memory_channel(64)
        self._send_lock = trio.Lock()
        self._authorized = False

    def name(self):
        return self._port.name()

    def index(self):
        return self._port.index()

    def address(self):
        return self._wlan.MACAddress(self._request.address)

    async def next_event(self):
        return await self._events.receive()

    async def send_custom_frame(self, address, frame):
        peer = bytes(address)
        if peer != self._request.peer or not isinstance(frame, bytes) or not 1 <= len(frame) <= 1500:
            raise ValueError("Invalid selected-peer control frame")
        async with self._send_lock:
            await self._radio.send_control(peer, frame)

    async def set_authorized(self):
        # Called by upstream STANetwork only after its real authentication
        # response checks. The provider must also enforce its control gate.
        async with self._send_lock:
            if self._authorized:
                raise ConnectionError("Station was already authorized")
            await self._radio.authorize()
            self._authorized = True

    def _check_data(self):
        if not self._authorized:
            raise ConnectionError("Ordinary network data before authorization")

    async def add_address(self, local, broadcast, prefix=24):
        self._check_data()
        await self._port.add_address(local, broadcast, prefix)

    async def add_neighbor(self, ipaddr, macaddr):
        self._check_data()
        await self._port.add_neighbor(ipaddr, macaddr)

    async def remove_neighbor(self, ipaddr, macaddr):
        self._check_data()
        await self._port.remove_neighbor(ipaddr, macaddr)

    async def _event(self, event):
        # Never block the sole receive pump behind an unbounded event backlog.
        try:
            self._events_send.send_nowait(event)
        except trio.WouldBlock:
            raise ConnectionError("Managed radio event backlog exceeded") from None

    async def _receive(self):
        while True:
            event = await self._radio.receive()
            if event.kind == "disconnect":
                raise ConnectionError("Managed station disconnected")
            if event.kind == "control":
                if event.source == self._request.peer and isinstance(event.payload, bytes) and 1 <= len(event.payload) <= 1500:
                    await self._event(self._wlan.CustomFrameEvent(
                        self._wlan.MACAddress(event.source), event.payload))
            elif event.kind == "action":
                if event.channel != self._request.channel or not isinstance(event.payload, bytes) or not 24 <= len(event.payload) <= 4096:
                    continue
                action = self._wlan.ActionFrame()
                try:
                    action.decode(event.payload)
                except Exception:
                    continue
                if bytes(action.source) == self._request.peer:
                    await self._event(self._wlan.ActionFrameEvent(
                        action, self._wlan.Channels[event.channel]))
            elif event.kind == "ethernet":
                frame = event.payload
                if not self._authorized or not isinstance(frame, bytes) or not 15 <= len(frame) <= 1514:
                    continue
                if frame[:6] not in (self._request.address, b"\xff"*6) or not _unicast(frame[6:12]) or frame[12:14] not in (b"\x08\x00", b"\x08\x06"):
                    continue
                await self._port.write(frame)
            else:
                raise ConnectionError("Unknown managed radio event")

    async def _transmit(self):
        while True:
            frame = await self._port.read()
            self._check_data()
            if not isinstance(frame, bytes) or not 15 <= len(frame) <= 1514 or frame[6:12] != self._request.address or frame[12:14] not in (b"\x08\x00", b"\x08\x06"):
                raise ConnectionError("Invalid userspace Ethernet frame")
            async with self._send_lock:
                await self._radio.send_ethernet(frame)

    @asynccontextmanager
    async def run(self):
        async with trio.open_nursery() as nursery:
            nursery.start_soon(self._receive)
            nursery.start_soon(self._transmit)
            try:
                yield self
            finally:
                nursery.cancel_scope.cancel()


class ManagedFactory:
    def __init__(self, provider, wlan, port_factory):
        if not callable(getattr(provider, "monitor", None)) or not callable(getattr(provider, "station", None)):
            raise TypeError("A real managed radio lease provider is required")
        self._provider = provider
        self._wlan = wlan
        self._port_factory = port_factory

    @asynccontextmanager
    async def create_monitor(self, phyname, ifname, channel=None):
        async with self._provider.monitor() as radio:
            monitor = ManagedMonitor(radio, self._wlan)
            if channel is not None:
                await monitor.set_channel(channel)
            yield monitor

    @asynccontextmanager
    async def connect_network(self, phyname, ifname, ssid, channel, key, bssid=None):
        if bssid is None or not isinstance(key, bytes) or len(key) != 16:
            raise NotImplementedError("Native station requires a protected selected BSSID")
        peer = bytes(bssid)
        if not _unicast(peer) or type(channel) is not int or channel not in _CHANNELS:
            raise ValueError("Unsupported native station channel or peer")
        if not isinstance(ssid, str) or len(ssid) != 32 or any(c not in "0123456789abcdefABCDEF" for c in ssid):
            raise ValueError("Expected PokeLDN's 16-byte SSID hex encoding")
        address = bytearray(secrets.token_bytes(6))
        address[0] = (address[0] & 0xfc) | 2
        request = StationRequest(bytes(address), peer, ssid, channel, key)
        # Random locally administered MAC is not by itself a durable nonce
        # guarantee. Provider must implement and enforce the real key epoch.
        async with self._provider.station(request) as radio:
            async with self._port_factory(ifname, self._wlan.MACAddress(request.address)) as port:
                station = ManagedStation(radio, request, port, self._wlan)
                async with station.run():
                    yield station

    @asynccontextmanager
    async def create_ap(self, *args, **kwargs):
        raise NotImplementedError("Native access-point/host mode is not implemented")
        yield  # async context-manager protocol

    @asynccontextmanager
    async def create_tap(self, *args, **kwargs):
        raise NotImplementedError("Native host-mode TAP is not implemented")
        yield


def install_managed_factory(provider):
    """Explicit installation by a future trusted live provider, never auto-run.

    Upstream retains Nintendo advertisement/authentication and IP handling.
    No production call site or plugin manifest is supplied until the
    independently supervised hardware lease is implemented and validated.
    """
    from ldn import wlan
    from pokeldn.ldn import userspace_ip

    factory = ManagedFactory(provider, wlan, userspace_ip.userspace_port)

    @asynccontextmanager
    async def create():
        yield factory

    wlan.set_factory(create)
