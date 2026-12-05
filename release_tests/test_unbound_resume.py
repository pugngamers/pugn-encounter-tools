import sys
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"app"))
from modules.unbound_resume import battery_fingerprint,write_checkpoint,read_checkpoint

class ResumeTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path=Path(self.temp.name)/"resume.state"
        self.save=Path(self.temp.name)/"current_save.sav"
        self.save.write_bytes(b"A"*131072+b"B"*16)
        self.identity=dict(rom="test-rom",runtime="test-runtime",battery=battery_fingerprint(self.save))
    def write(self,raw=b"state",paused=False):
        write_checkpoint(self.path,raw,paused=paused,**self.identity)
    def test_roundtrip_and_pause_metadata(self):
        self.write(paused=True)
        self.assertEqual(read_checkpoint(self.path,**self.identity),(b"state",True))
        self.assertEqual(self.save.read_bytes(),b"A"*131072+b"B"*16)
    def test_changed_flash_rejects_but_clock_trailer_does_not(self):
        self.write()
        self.save.write_bytes(b"A"*131072+b"C"*16)
        self.assertEqual(battery_fingerprint(self.save),self.identity["battery"])
        self.save.write_bytes(b"X"+b"A"*131071+b"C"*16)
        with self.assertRaises(ValueError):
            read_checkpoint(self.path,**dict(self.identity,battery=battery_fingerprint(self.save)))
    def test_rom_runtime_mismatch(self):
        self.write()
        for key in ("rom","runtime"):
            with self.assertRaises(ValueError):read_checkpoint(self.path,**dict(self.identity,**{key:"other"}))
    def test_corrupt_truncated_and_extra_data_rejected(self):
        self.write()
        content=self.path.read_bytes()
        for data in (content[:-1],content[:-1]+b"X",content+b"X",b"invalid"):
            self.path.write_bytes(data)
            with self.assertRaises(ValueError):read_checkpoint(self.path,**self.identity)
    def test_atomic_failure_preserves_last_checkpoint(self):
        self.write(b"first")
        with patch("modules.unbound_resume.os.replace",side_effect=OSError("disk error")):
            with self.assertRaises(OSError):self.write(b"second")
        self.assertEqual(read_checkpoint(self.path,**self.identity),(b"first",False))
        self.assertEqual(list(self.path.parent.glob(".unbound-resume-*")),[])
