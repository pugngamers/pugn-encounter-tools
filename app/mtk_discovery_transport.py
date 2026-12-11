"""Passive discovery transport for a separately approved managed radio lease.

No device acquisition, pipe opening, station transmit, key handling or
production registration. The lease factory must supply an authenticated
byte stream and verified address, and verify restoration on context exit.
Unlike the offline codec, this layer drives asynchronous stream I/O.
"""
from contextlib import asynccontextmanager

import trio

from mtk_radio_link import HEADER, RawTuningSession, SET_CHANNEL
from mtk_pokeldn_adapter import RadioEvent, _unicast


class DiscoveryRadio:
    def __init__(self, stream, address):
        if not _unicast(address):
            raise ValueError("Verified unicast lease address required")
        self.address = address
        self._stream = stream
        self._session = RawTuningSession()
        self._hello = trio.Event()
        self._tuned = None
        self._lock = trio.Lock()
        self._events_send, self._events = trio.open_memory_channel(64)
        self._generation = 0
        self._failed = False

    async def _pump(self):
        try:
            while True:
                data = await self._stream.receive_some(4096)
                if not data:
                    raise ConnectionError("Managed discovery stream ended")
                if not isinstance(data, bytes) or len(data) > 4096:
                    raise ConnectionError("Invalid managed stream read")
                captures = self._session.feed(data, trio.current_time())
                if self._session.decoder.hello is not None:
                    self._hello.set()
                if self._tuned is not None and self._session.state == "idle":
                    self._tuned.set()
                for capture in captures:
                    frame = capture["mpdu"]
                    if (capture["reported_bad_fcs"] is not False
                        or capture["reported_includes_fcs"] is not False
                        or not 24 <= len(frame) <= 4096 or frame[0] != 0xd0):
                        continue
                    event = RadioEvent("action", frame, self._session.channel, frame[10:16])
                    try:
                        self._events_send.send_nowait((self._generation, event))
                    except trio.WouldBlock:
                        # Scan frames are lossy by design; never let RX flood
                        # block control results or grow memory unboundedly.
                        pass
        except (ValueError, OSError) as e:
            self._failed = True
            raise ConnectionError("Managed discovery protocol failed") from e
        finally:
            self._failed = True
            self._events_send.close()

    def _check(self):
        if self._failed:
            raise ConnectionError("Managed discovery session ended")

    async def tune(self, channel):
        if type(channel) is not int or channel not in (1, 6, 11):
            raise ValueError("Discovery supports channels 1, 6 and 11")
        async with self._lock:
            self._check()
            self._generation += 1
            # The sole receive pump also delivers channel completion; no
            # competing reads. Old buffered events cannot cross generations.
            self._tuned = trio.Event()
            try:
                self._session.begin_tune(channel, trio.current_time(), timeout=3)
                with trio.fail_after(3):
                    await self._stream.send_all(HEADER.pack(SET_CHANNEL, 0, 1)+bytes((channel,)))
                    await self._tuned.wait()
                self._check()
                if self._session.channel != channel:
                    raise ConnectionError("Discovery channel result mismatched")
            except BaseException:
                # Cancellation during a tune leaves the session ambiguous;
                # do not issue another command or silently reuse this lease.
                self._failed = True
                raise
            finally:
                self._tuned = None

    async def receive(self):
        while True:
            self._check()
            generation, event = await self._events.receive()
            self._check()
            if (generation == self._generation and self._session.state == "idle"
                and event.channel == self._session.channel):
                return event

    @asynccontextmanager
    async def run(self):
        async with trio.open_nursery() as nursery:
            nursery.start_soon(self._pump)
            try:
                with trio.fail_after(5):
                    await self._hello.wait()
                self._check()
                yield self
                self._check()
                if self._session.state != "idle":
                    raise ConnectionError("Discovery ended during unresolved channel operation")
            finally:
                nursery.cancel_scope.cancel()
        # Only the authenticated lease owner handles real radio shutdown
        # and exact driver restoration; a clean scan does not imply either.


class ManagedDiscoveryProvider:
    def __init__(self, lease_factory):
        if not callable(lease_factory):
            raise TypeError("Explicit trusted passive lease factory required")
        self._lease_factory = lease_factory

    @asynccontextmanager
    async def monitor(self):
        # Lease must own authentication, duration and restoration, even
        # when the scan is cancelled. No default implementation supplied.
        async with self._lease_factory() as lease:
            radio = DiscoveryRadio(lease.stream, lease.address)
            async with radio.run():
                yield radio

    @asynccontextmanager
    async def station(self, request):
        raise NotImplementedError("Native station transport not implemented or authorized")
        yield
