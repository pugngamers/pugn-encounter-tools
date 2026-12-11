import sys
import struct
import unittest
from pathlib import Path
from contextlib import asynccontextmanager
from types import SimpleNamespace

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"app"))
import trio
from mtk_discovery_transport import ManagedDiscoveryProvider
from mtk_radio_link import HEADER, HELLO, RX, SET_CHANNEL, CHANNEL_RESULT

def packet(kind,data):
    return HEADER.pack(kind,0,len(data))+data

ADDRESS=bytes.fromhex("021122334455")
PEER=bytes.fromhex("0266778899aa")
def capture(ch):
    tap=struct.pack("<BBHIBBHH",0,0,14,14,0,12,2407+5*ch,0)
    frame=bytes.fromhex("d0000000")+ADDRESS+PEER+PEER+bytes(2)+b"fixture"
    return packet(RX,tap+frame)

class FixtureStream:
    def __init__(self):
        self.outgoing,self.incoming=trio.open_memory_channel(16)
        self.commands=[]
        self.refuse=False

    async def receive_some(self,max_bytes):
        return await self.incoming.receive()

    async def send_all(self,data):
        self.commands.append(data)
        assert len(data)==9 and HEADER.unpack(data[:8])==(SET_CHANNEL,0,1)
        ch=data[-1]
        # Old capture before channel confirmation; must be discarded.
        await self.outgoing.send(capture(6))
        await self.outgoing.send(packet(CHANNEL_RESULT,bytes((ch,ch,20,0 if self.refuse else 1))))
        if not self.refuse:
            await self.outgoing.send(capture(ch))

class DiscoveryTests(unittest.TestCase):
    def test_concurrent_scan_and_lease_exit(self):
        async def main():
            stream=FixtureStream()
            exits=[]
            @asynccontextmanager
            async def lease():
                try:
                    hello=packet(HELLO,struct.pack("<IBBBB",3,6,20,0,0x4c))
                    await stream.outgoing.send(hello[:3])
                    await stream.outgoing.send(hello[3:])
                    yield SimpleNamespace(stream=stream,address=ADDRESS)
                finally:
                    exits.append(True)
            provider=ManagedDiscoveryProvider(lease)
            async with provider.monitor() as radio:
                for channel in (1,11,6):
                    got=[]
                    async def consume():
                        got.append(await radio.receive())
                    with trio.fail_after(5):
                        async with trio.open_nursery() as n:
                            n.start_soon(consume)
                            await radio.tune(channel)
                    self.assertEqual(got[0].channel,channel)
                    self.assertEqual(got[0].source,PEER)
                self.assertEqual(len(stream.commands),3)
            self.assertEqual(exits,[True])
        async def bounded():
            with trio.fail_after(15):
                await main()
        trio.run(bounded)

    def test_station_refuses_without_acquisition(self):
        async def main():
            def forbidden():
                self.fail("Station attempted lease acquisition")
            provider=ManagedDiscoveryProvider(forbidden)
            with self.assertRaises(NotImplementedError):
                async with provider.station(None):
                    self.fail("Station was enabled")
        trio.run(main)

if __name__=="__main__":
    unittest.main()
