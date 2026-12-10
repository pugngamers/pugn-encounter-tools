import unittest
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"app"))
import local_radio as r

class RadioTests(unittest.TestCase):
    def test_cobs(self):
        self.assertEqual(r.cobs_encode(b'\x11\0\x22'),b'\x02\x11\x02\x22')
        for data in (b'', b'\0', bytes(range(256)), b'x'*254, b'x'*255, b'x'*508):
            self.assertEqual(r.cobs_decode(r.cobs_encode(data)),data)

    def test_crc_and_split(self):
        payload=b'\1'+b'\0'*12+b'\3esp32s3 test'
        wire=r.frame(r.INFO,payload)
        d=r.Decoder()
        self.assertEqual(list(d.feed(b'boot noise\0'+wire[:4])),[])
        self.assertEqual(list(d.feed(wire[4:])),[(r.INFO,payload)])
        self.assertEqual(r.parse_info(payload).firmware,'esp32s3 test')
        corrupt=bytearray(wire)
        corrupt[2]^=1
        self.assertEqual(list(d.feed(corrupt)),[])
        self.assertEqual(list(d.feed(b'x'*(r.MAX_FRAME+1)+b'\0'+wire)),[(r.INFO,payload)])

    def test_unsupported(self):
        for data in (b'',b'\2'+b'x'*20,b'\1'+b'\0'*13+b'\xff'):
            with self.assertRaises(ValueError):r.parse_info(data)

    def test_handshake(self):
        payload=b'\1'+b'\0'*12+b'\2test board'
        class Port:
            def write(self,data):
                self.data=data
                return len(data)
            def read(self,n):
                return r.frame(0x8b,b'\0'*4)+r.frame(r.INFO,payload)
        p=Port()
        self.assertEqual(r.handshake(p).revision,2)
        self.assertEqual(p.data,b'\0'+r.frame(r.HELLO))

    def test_health(self):
        class Port:
            def __init__(self): self.n=0
            def write(self,data):
                self.n+=1
                return len(data)
            def read(self,n):
                return r.frame(r.STATUS_REPLY,b"wire_dropped=0 wire_rx_bad=0 uart_overflow=0")
        result=r.health_check(Port(),2,pause=lambda _:None)
        self.assertEqual(result["status"],"health_pass")
        self.assertEqual(result["samples"],2)
        class Noisy(Port):
            def read(self,n):
                return r.frame(r.STATUS_REPLY,f"wire_dropped={self.n} wire_rx_bad=0".encode())
        self.assertEqual(r.health_check(Noisy(),2,pause=lambda _:None)["status"],"health_warning")
        class Reset(Port):
            def read(self,n):
                return r.frame(r.STATUS_REPLY,f"wire_dropped={2-self.n} wire_rx_bad=0".encode())
        with self.assertRaises(ValueError):r.health_check(Reset(),2,pause=lambda _:None)
        with self.assertRaises(ValueError):r.health_check(Port(),1,pause=lambda _:None)

    def test_timeout_and_short_write(self):
        class Port:
            def write(self,data):return len(data)
            def read(self,n):return b''
        ticks=iter([0,0.1,2.1])
        with self.assertRaises(TimeoutError):r.handshake(Port(),clock=lambda:next(ticks))
        p=Port()
        p.write=lambda data:0
        with self.assertRaises(IOError):r.handshake(p)

if __name__=="__main__":unittest.main()
