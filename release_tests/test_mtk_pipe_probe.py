import io
import os
import struct
import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"app"))
import mtk_pipe_probe as p
import mtk_radio_link as r

class PipeProbeTests(unittest.TestCase):
    def test_hello(self):
        stream=io.BytesIO(r.HEADER.pack(r.HELLO,0,8)+struct.pack("<IBBBB",3,6,20,1,0))
        self.assertEqual(p.read_hello(stream.read),r.RadioHello(3,6,20,1))
    def test_unexpected_header(self):
        stream=io.BytesIO(r.HEADER.pack(r.RX,0,8)+bytes(8))
        with self.assertRaises(ValueError):p.read_hello(stream.read)
    @unittest.skipUnless(os.name=="nt","Windows pipe fixture")
    def test_windows_loopback(self):
        self.assertEqual(p.loopback(),r.RadioHello(3,6,20,1))

if __name__=="__main__":unittest.main()
