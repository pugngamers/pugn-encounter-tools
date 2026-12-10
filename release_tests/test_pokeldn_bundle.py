import sys
from pathlib import Path
import tempfile
import unittest
import zipfile
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"engine3"))
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"app"))
import bundle_pokeldn as b
from wireless_backend import locate_backend

class BundleTests(unittest.TestCase):
    def test_prefer_bundled(self):
        with tempfile.TemporaryDirectory() as t:
            root=Path(t);fallback=root/"old.exe"
            self.assertEqual(locate_backend(root,fallback),fallback)
            exe=root/"wireless_engine"/"pokeldn"/"pokeldn.exe"
            exe.parent.mkdir(parents=True);exe.touch()
            with self.assertRaises(ValueError):locate_backend(root,fallback)
            (exe.parent/"_internal").mkdir()
            self.assertEqual(locate_backend(root,fallback),exe)

    def test_unsafe_paths(self):
        with tempfile.TemporaryDirectory() as t:
            path=Path(t)/"x.zip"
            for name in ("pokeldn/../bad.exe","pokeldn/a\\b","other/a","pokeldn/prod.keys","pokeldn/a.gba","pokeldn/a:stream","pokeldn/a\x00b"):
                with self.subTest(name=name):
                    # Preserve the raw central-directory filename on Windows;
                    # writestr(str) silently changes backslashes to slashes.
                    info=zipfile.ZipInfo("pokeldn/placeholder")
                    info.filename=name
                    with zipfile.ZipFile(path,"w") as z:z.writestr(info,b"x")
                    with zipfile.ZipFile(path) as z,self.assertRaises(ValueError):
                        list(b.checked_entries(z))
            with zipfile.ZipFile(path,"w") as z:
                z.writestr("pokeldn/a",b"x");z.writestr("pokeldn/A",b"x")
            with zipfile.ZipFile(path) as z,self.assertRaises(ValueError):
                list(b.checked_entries(z))

    def test_valid_entries(self):
        with tempfile.TemporaryDirectory() as t:
            path=Path(t)/"x.zip"
            with zipfile.ZipFile(path,"w") as z:
                z.writestr("pokeldn/",b"")
                z.writestr("pokeldn/pokeldn.exe",b"MZ")
                z.writestr("pokeldn/_internal/a.dll",b"test")
            with zipfile.ZipFile(path) as z:
                self.assertEqual(len(list(b.checked_entries(z))),2)

if __name__=="__main__":unittest.main()
