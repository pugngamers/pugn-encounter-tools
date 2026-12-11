import struct
import sys
from pathlib import Path
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"app"))
import mtk_radio_link as r

def packet(kind,payload,reserved=0):
    return r.HEADER.pack(kind,reserved,len(payload))+payload

HELLO=packet(r.HELLO,struct.pack("<IBBBB",3,6,20,0,0))
TAP=struct.pack("<BBHI",0,0,8,0)
FRAME=b"\xd0\x00"+bytes(24)
RX=packet(r.RX,TAP+FRAME)

class RadioLinkTests(unittest.TestCase):
    def test_split_every_byte(self):
        decoder=r.ReceiveDecoder()
        events=[]
        for b in HELLO+RX+RX:
            events.extend(decoder.feed(bytes([b])))
        self.assertEqual(events,[(r.HELLO,r.RadioHello(3,6,20)),(r.RX,(TAP,FRAME)),(r.RX,(TAP,FRAME))])
        self.assertFalse(decoder.pending)

    def test_combined_read(self):
        decoder=r.ReceiveDecoder()
        self.assertEqual(len(decoder.feed(HELLO+RX*500)),501)
        self.assertEqual(decoder.pending,b"")

    def test_invalid_headers(self):
        for data in (RX,packet(r.HELLO,bytes(8)),r.HEADER.pack(r.HELLO,0,16385),packet(r.HELLO,HELLO[8:],1)):
            decoder=r.ReceiveDecoder()
            with self.assertRaises(ValueError):decoder.feed(data)
            with self.assertRaises(ValueError):decoder.feed(HELLO)

    def test_invalid_radiotap(self):
        for tap in (struct.pack("<BBHI",0,0,500,0),struct.pack("<BBHI",0,0,8,1<<31)):
            decoder=r.ReceiveDecoder()
            decoder.feed(HELLO)
            with self.assertRaises(ValueError):decoder.feed(packet(r.RX,tap+FRAME))

    def test_nekodrop_shared_memory_capabilities(self):
        for cap in (0,r.CAP_SHM_GLOBAL,r.CAP_SHM_LOCAL):
            decoder=r.ReceiveDecoder()
            hello=packet(r.HELLO,struct.pack("<IBBBB",3,6,20,cap,0))
            self.assertEqual(decoder.feed(hello+RX),[(r.HELLO,r.RadioHello(3,6,20,cap)),(r.RX,(TAP,FRAME))])
        for flags in ((4,0),(0,1)):
            with self.assertRaises(ValueError):
                r.ReceiveDecoder().feed(packet(r.HELLO,struct.pack("<IBBBB",3,6,20,*flags)))

    def test_raw_mode_cannot_be_confused_with_stock(self):
        raw=packet(r.HELLO,struct.pack("<IBBBB",3,6,20,0,r.RAW_REFERENCE_MARKER))
        self.assertEqual(r.ReceiveDecoder(require_raw=True).feed(raw+RX),
                         [(r.HELLO,r.RadioHello(3,6,20,0,True)),(r.RX,(TAP,FRAME))])
        with self.assertRaises(ValueError):r.ReceiveDecoder().feed(raw)
        with self.assertRaises(ValueError):r.ReceiveDecoder(require_raw=True).feed(HELLO)
        for channel,width,cap in ((36,20,0),(6,40,0),(6,20,1)):
            with self.assertRaises(ValueError):
                r.ReceiveDecoder(require_raw=True).feed(packet(r.HELLO,struct.pack("<IBBBB",3,channel,width,cap,r.RAW_REFERENCE_MARKER)))
    def test_repeated_hello(self):
        decoder=r.ReceiveDecoder()
        decoder.feed(HELLO)
        with self.assertRaises(ValueError):decoder.feed(HELLO)

if __name__=="__main__":unittest.main()
