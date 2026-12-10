import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"app"))
import receiver_flash as r
import radio_platform

class ReceiverTests(unittest.TestCase):
    def test_identity(self):
        output="Chip type: ESP32-S3\nDetected flash size: 16MB\nMAC: 12:34:56:78:9a:bc\n"
        self.assertEqual(r.flash_identity(output),(16777216,"12:34:56:78:9a:bc"))
        for bad in (output.replace("ESP32-S3","ESP32-C3"),output.replace("16MB","unknown"),output.replace("12:34:56:78:9a:bc","00:00:00:00:00:00")):
            with self.assertRaises(ValueError):r.flash_identity(bad)
    def test_commands(self):
        args=r.command("python","COM5","write-flash","0x0","image.bin")
        self.assertIn("esp32s3",args)
        self.assertNotIn("--force",args)
        self.assertNotIn("erase-flash",args)
        with self.assertRaises(ValueError):r.command("python","COM5 & other","flash-id")
    def test_firmware(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);base=root/"wireless_engine";p=base/"pokeldn"/"_internal"/"pokeldn-radio-s3.bin"
            p.parent.mkdir(parents=True);data=bytearray(24);data[0]=0xe9;data[12]=9;p.write_bytes(data)
            manifest=dict(schema=1,version=r.VERSION,commit=r.COMMIT,upstream_archive_sha256=r.ARCHIVE_SHA,files={p.relative_to(base).as_posix():hashlib.sha256(data).hexdigest()})
            (base/"bundle.json").write_text(json.dumps(manifest))
            self.assertEqual(r.firmware(root),p)
            p.write_bytes(b"wrong")
            with self.assertRaises(ValueError):r.firmware(root)
    def test_native_route_guard(self):
        info=radio_platform.summarize("ASUS","RC72LA","",[])
        self.assertEqual(radio_platform.route(info,["COM5"])["kind"],"esp32")
        self.assertEqual(radio_platform.route(info,[])["kind"],"unavailable")
        info["internal_ldn_ready"]=True
        self.assertEqual(radio_platform.route(info,["COM5"])["kind"],"internal")

if __name__=="__main__":unittest.main()
