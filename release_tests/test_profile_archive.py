import sys
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"app"))
from modules.profile_archive import archive_profile
from turbo_common import ProfileLock

class ProfileArchiveTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)/"profiles"
        self.root.mkdir()
        self.profile=self.root/"Test Unbound"
        self.profile.mkdir()
        (self.profile/"metadata.yml").write_text("game: test",encoding="utf-8")
        (self.profile/"current_save.sav").write_bytes(b"save")
        (self.profile/"unbound_resume.state").write_bytes(b"checkpoint")
        (self.profile/"stats").mkdir()
        (self.profile/"stats"/"counter").write_text("12",encoding="utf-8")
    def test_archives_all_data_and_frees_profile_name(self):
        target=archive_profile(self.root,self.profile)
        self.assertFalse(self.profile.exists())
        # Windows may spell a temp path with an 8.3 alias (RUNNER~1).
        # Compare the actual directory identity rather than its spelling.
        self.assertTrue(target.parent.samefile(self.root/"_deleted"))
        self.assertEqual((target/"current_save.sav").read_bytes(),b"save")
        self.assertEqual((target/"unbound_resume.state").read_bytes(),b"checkpoint")
        self.assertEqual((target/"stats"/"counter").read_text(),"12")
    def test_in_use_profile_is_not_moved(self):
        with ProfileLock(self.profile):
            with self.assertRaises((OSError,RuntimeError)):
                archive_profile(self.root,self.profile)
        self.assertTrue(self.profile.is_dir())
        self.assertEqual((self.profile/"current_save.sav").read_bytes(),b"save")
    def test_failed_rename_preserves_source(self):
        with patch("modules.profile_archive.os.rename",side_effect=PermissionError("busy")):
            with self.assertRaises(PermissionError):
                archive_profile(self.root,self.profile)
        self.assertTrue(self.profile.is_dir())
        self.assertEqual((self.profile/"unbound_resume.state").read_bytes(),b"checkpoint")
    def test_outside_and_reserved_paths_rejected(self):
        other=self.root.parent/"other"
        other.mkdir()
        (other/"metadata.yml").touch()
        reserved=self.root/"_internal"
        reserved.mkdir()
        (reserved/"metadata.yml").touch()
        for candidate in (other,reserved,self.root,self.profile/"stats"):
            with self.assertRaises(ValueError):
                archive_profile(self.root,candidate)
        self.assertTrue(other.exists())
        self.assertTrue(reserved.exists())
    def test_same_name_deleted_twice_never_overwrites(self):
        first=archive_profile(self.root,self.profile)
        self.profile.mkdir()
        (self.profile/"metadata.yml").touch()
        (self.profile/"current_save.sav").write_bytes(b"new")
        second=archive_profile(self.root,self.profile)
        self.assertNotEqual(first,second)
        self.assertEqual((first/"current_save.sav").read_bytes(),b"save")
        self.assertEqual((second/"current_save.sav").read_bytes(),b"new")
