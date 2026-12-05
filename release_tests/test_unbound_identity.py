import hashlib
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from modules import unbound_identity as u
from modules import roms


class UnboundIdentityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "anything.gba"
        data = bytearray(512)
        data[0xa0:0xac] = b"POKEMON FIRE"
        data[0xac:0xb0] = b"BPRE"
        data[0xb0:0xb2] = b"01"
        data[0xb2] = 0x96
        self.raw = bytes(data)
        self.path.write_bytes(self.raw)
        for name, value in (("UNBOUND_SIZE", len(self.raw)),
                            ("UNBOUND_SHA1", hashlib.sha1(self.raw).hexdigest()),
                            ("UNBOUND_SHA256", hashlib.sha256(self.raw).hexdigest())):
            p = patch.object(u, name, value)
            p.start()
            self.addCleanup(p.stop)
        roms.rom_cache.clear()
        self.addCleanup(roms.rom_cache.clear)

    def test_exact_identity_and_renamed_file(self):
        self.assertTrue(u.match_unbound(self.raw))
        self.assertEqual(u.verify_unbound(self.path)["header_game_code"], "BPRE")
        renamed = self.path.with_name("renamed.gba")
        self.path.rename(renamed)
        self.assertEqual(u.verify_unbound(renamed)["version"], "2.1.1.1")

    def test_modified_rom_rejected(self):
        self.path.write_bytes(self.raw[:-1] + b"x")
        self.assertFalse(u.match_unbound(self.path.read_bytes()))
        with self.assertRaises(ValueError):
            u.verify_unbound(self.path)

    def test_unbound_has_distinct_identity_even_with_custom_allowlist(self):
        with patch.object(roms, "CUSTOM_GBA_ROM_HASHES", {"*"}):
            result=roms.load_rom_data(self.path)
            self.assertTrue(result.is_unbound)
            self.assertTrue(result.is_gen3)
            self.assertFalse(result.is_fr)
            self.assertFalse(result.is_frlg)
            self.assertEqual(result.id,"UBNE0")

    def test_vanilla_classification_unchanged(self):
        with patch.object(u, "UNBOUND_SHA256", "0" * 64), patch.object(roms, "GBA_ROMS", [hashlib.sha1(self.raw).hexdigest()]):
            result = roms.load_rom_data(self.path)
            self.assertTrue(result.is_fr)
            self.assertEqual(result.game_name, "Pokémon FireRed (E)")
