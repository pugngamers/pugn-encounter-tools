import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"app"))
import compatibility_metadata as c


class CompatibilityTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.source=self.root/"authorized"
        self.source.mkdir()
        self.raw=b"synthetic fixture only"
        self.name="symbols/example.sym"
        self.data=self.source/self.name
        self.data.parent.mkdir()
        self.data.write_bytes(self.raw)
        self.record={"size":len(self.raw),"sha256":hashlib.sha256(self.raw).hexdigest()}
        self.manifest=self.root/"manifest.json"
        self.write({self.name:self.record})
        env=patch.dict(os.environ,LOCALAPPDATA=str(self.root/"local"))
        env.start()
        self.addCleanup(env.stop)

    def write(self, files):
        self.manifest.write_text(json.dumps({"schema":1,"files":files}))

    def test_verified_import_copies_only_allowed_files(self):
        (self.source/"untrusted.py").write_text("raise Exception('never import')")
        dest=c.install_local(self.source,self.manifest)
        self.assertEqual((dest/self.name).read_bytes(),self.raw)
        self.assertFalse((dest/"untrusted.py").exists())
        self.assertEqual(c.verify(dest,self.manifest),dest)
        self.assertEqual(c.install_local(self.source,self.manifest),dest)

    def test_bad_input_not_committed(self):
        self.data.write_bytes(b"tampered input")
        with self.assertRaises(ValueError):
            c.install_local(self.source,self.manifest)
        self.assertFalse(c.local_root(self.manifest).exists())

    def test_changed_same_length_rejected(self):
        self.data.write_bytes(b"X"*len(self.raw))
        with self.assertRaisesRegex(ValueError,"checksum"):
            c.install_local(self.source,self.manifest)

    def test_modified_cached_data_rejected(self):
        dest=c.install_local(self.source,self.manifest)
        (dest/self.name).write_bytes(b"X"*len(self.raw))
        with self.assertRaises(ValueError):
            c.verify(dest,self.manifest)

    def test_paths_and_executable_extensions_rejected(self):
        for name in ("../bad.sym","/bad.sym","C:/bad.sym","symbols/../bad.sym","symbols/evil.py","symbols/a\\b.sym","symbols//bad.sym"):
            with self.subTest(name=name):
                self.write({name:self.record})
                with self.assertRaises(ValueError):
                    c.required(self.manifest)

    def test_duplicate_case_paths_rejected(self):
        self.write({self.name:self.record,self.name.upper():self.record})
        with self.assertRaises(ValueError):
            c.required(self.manifest)
