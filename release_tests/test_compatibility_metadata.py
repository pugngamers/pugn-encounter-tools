import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
import zipfile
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


    def test_find_previous_data_ignores_newer_wrong_backup(self):
        install=self.root/"PokeBotTurbo"
        install.mkdir()
        for stamp,raw in (("20261204-100000.000",self.raw),("20261204-110000.000",b"wrong")):
            folder=self.root/("PokeBotTurbo.backup-"+stamp)/"modules"/"data"
            file=folder/self.name
            file.parent.mkdir(parents=True)
            file.write_bytes(raw)
        selected=c.find_previous_data(install,self.manifest)
        self.assertEqual(selected,(self.root/"PokeBotTurbo.backup-20261204-100000.000"/"modules"/"data").resolve())
        self.assertEqual((selected/self.name).read_bytes(),self.raw)

    def test_find_previous_data_returns_none_without_matching_files(self):
        install=self.root/"PokeBotTurbo"
        install.mkdir()
        self.assertIsNone(c.find_previous_data(install,self.manifest))

    def test_select_installation_modules_or_data(self):
        install=self.root/"old"
        data=install/"modules"/"data"
        file=data/self.name
        file.parent.mkdir(parents=True)
        file.write_bytes(self.raw)
        for selected in (install,install/"modules",data):
            self.assertEqual(c.selected_data_folder(selected,self.manifest),data.resolve())
        with self.assertRaises(ValueError):
            c.selected_data_folder(self.root/"wrong",self.manifest)


    def test_repair_preserves_invalid_cache_and_requires_valid_source(self):
        dest=c.install_local(self.source,self.manifest)
        (dest/self.name).write_bytes(b"broken")
        self.data.write_bytes(b"wrong")
        with self.assertRaises(ValueError):
            c.install_local(self.source,self.manifest)
        self.assertEqual((dest/self.name).read_bytes(),b"broken")
        self.data.write_bytes(self.raw)
        self.assertEqual(c.install_local(self.source,self.manifest),dest)
        self.assertEqual((dest/self.name).read_bytes(),self.raw)
        backups=list(dest.parent.glob(dest.name+".invalid-*"))
        self.assertEqual(len(backups),1)
        self.assertEqual((backups[0]/self.name).read_bytes(),b"broken")

    def make_zip(self, entries):
        archive=self.root/"support.zip"
        with zipfile.ZipFile(archive,"w") as z:
            for name,data in entries:
                z.writestr(name,data)
        return archive

    def test_archive_import_nested_folder_ignores_unrelated_files(self):
        archive=self.make_zip([("project/modules/data/"+self.name,self.raw),
            ("project/unrelated.py",b"raise Exception()")])
        dest=c.install_archive(archive,self.manifest)
        self.assertEqual((dest/self.name).read_bytes(),self.raw)
        self.assertFalse((dest/"unrelated.py").exists())

    def test_archive_wrong_hash_does_not_replace_existing_cache(self):
        dest=c.install_local(self.source,self.manifest)
        archive=self.make_zip([(self.name,b"X"*len(self.raw))])
        with self.assertRaises(ValueError):
            c.install_archive(archive,self.manifest)
        self.assertEqual((dest/self.name).read_bytes(),self.raw)

    def test_archive_traversal_rejected(self):
        archive=self.make_zip([(self.name,self.raw),("../bad.txt",b"bad")])
        with self.assertRaises(ValueError):
            c.install_archive(archive,self.manifest)
        self.assertFalse(c.local_root(self.manifest).exists())

    def test_archive_ambiguous_roots_rejected(self):
        archive=self.make_zip([("a/"+self.name,self.raw),("b/"+self.name,self.raw)])
        with self.assertRaises(ValueError):
            c.install_archive(archive,self.manifest)

    def test_import_converts_line_endings_only_to_exact_bytes(self):
        expected=b"one\r\ntwo\r\n"
        entry={"size":len(expected),"sha256":hashlib.sha256(expected).hexdigest()}
        self.assertEqual(c.normalize_import("example.sym",b"one\ntwo\n",entry),expected)
        with self.assertRaises(ValueError):
            c.normalize_import("example.sym",b"wrong\ntwo\n",entry)

    def test_original_description_table_normalized_to_exact_bytes(self):
        name="abilities.json"
        rows=[{"name":"Synthetic fixture "+str(i),"localised_descriptions":{k:"test" for k in "DEFIJS"}} for i in range(78)]
        original=(json.dumps(rows,indent=4)+"\n").encode()
        for row in rows:
            row["localised_descriptions"]={k:"" for k in "DEFIJS"}
        expected=(json.dumps(rows,indent=4)+"\n").replace("\n","\r\n").encode()
        entry={"size":len(expected),"sha256":hashlib.sha256(expected).hexdigest()}
        self.write({name:entry})
        source=self.source/name
        source.write_bytes(original)
        self.assertEqual(c.selected_data_folder(self.source,self.manifest),self.source.resolve())
        dest=c.install_local(self.source,self.manifest)
        self.assertEqual((dest/name).read_bytes(),expected)
        self.assertEqual(source.read_bytes(),original)
        archive=self.make_zip([("source/modules/data/"+name,original)])
        self.assertEqual(c.install_archive(archive,self.manifest),dest)
        with self.assertRaises(ValueError):
            c.normalize_import(name,original.replace(b"Synthetic",b"Changed"),entry)

    def test_installed_cache_does_not_accept_normalized_mismatch(self):
        expected=b"one\r\ntwo\r\n"
        self.write({self.name:{"size":len(expected),"sha256":hashlib.sha256(expected).hexdigest()}})
        self.data.write_bytes(b"one\ntwo\n")
        dest=c.install_local(self.source,self.manifest)
        (dest/self.name).write_bytes(b"one\ntwo\n")
        with self.assertRaises(ValueError):
            c.verify(dest,self.manifest)

    def test_original_move_table_accepts_null_description_only(self):
        name="moves.json"
        rows=[{"name":"Synthetic move "+str(i),"localised_descriptions":{k:"test" for k in "DEFIJS"}} for i in range(355)]
        rows[76]["localised_descriptions"]["J"]=None
        original=(json.dumps(rows,indent=4)+"\n").encode()
        for row in rows:
            row["localised_descriptions"]={k:"" for k in "DEFIJS"}
        expected=(json.dumps(rows,indent=4)+"\n").replace("\n","\r\n").encode()
        entry={"size":len(expected),"sha256":hashlib.sha256(expected).hexdigest()}
        self.assertEqual(c.normalize_import(name,original,entry),expected)
        with self.assertRaises(ValueError):
            c.normalize_import(name,original.replace(b"null",b"123"),entry)
        with self.assertRaises(ValueError):
            c.normalize_import(name,original.replace(b"Synthetic",b"Changed"),entry)


    def mock_download(self, archive, *, url=None, declared_size=None):
        import io
        raw=archive.read_bytes()
        response=io.BytesIO(raw)
        response.geturl=lambda: url or c.REFERENCE_ARCHIVE_URL
        response.status=200
        response.headers={"Content-Length":str(len(raw) if declared_size is None else declared_size)}
        opener=unittest.mock.Mock()
        opener.open.return_value=response
        return opener

    def test_download_pinned_archive_and_reuse_verified_cache(self):
        archive=self.make_zip([("source/modules/data/"+self.name,self.raw),
                              ("source/untrusted.py",b"raise Exception()")])
        opener=self.mock_download(archive)
        updates=[]
        with patch("urllib.request.build_opener",return_value=opener) as build:
            dest=c.download_reference_archive(self.manifest,updates.append)
            self.assertEqual(c.verify(dest,self.manifest),dest)
            self.assertFalse((dest/"untrusted.py").exists())
            self.assertEqual(opener.open.call_args.args[0].full_url,c.REFERENCE_ARCHIVE_URL)
            self.assertEqual(opener.open.call_args.kwargs["timeout"],20)
            self.assertEqual(len(updates),2)
            self.assertEqual(c.download_reference_archive(self.manifest),dest)
            self.assertEqual(build.call_count,1)

    def test_download_rejects_unexpected_endpoint(self):
        archive=self.make_zip([(self.name,self.raw)])
        with patch("urllib.request.build_opener",return_value=self.mock_download(archive,url="https://example.com/zip")):
            with self.assertRaises(ValueError):
                c.download_reference_archive(self.manifest)
        self.assertFalse(c.local_root(self.manifest).exists())

    def test_download_rejects_incomplete_or_oversized_archive(self):
        archive=self.make_zip([(self.name,self.raw)])
        for size in (archive.stat().st_size+1,c.MAX_ARCHIVE+1):
            with patch("urllib.request.build_opener",return_value=self.mock_download(archive,declared_size=size)):
                with self.assertRaises(ValueError):
                    c.download_reference_archive(self.manifest)
        self.assertFalse(c.local_root(self.manifest).exists())

    def test_download_rejects_wrong_support_bytes(self):
        archive=self.make_zip([(self.name,b"X"*len(self.raw))])
        with patch("urllib.request.build_opener",return_value=self.mock_download(archive)):
            with self.assertRaises(ValueError):
                c.download_reference_archive(self.manifest)
        self.assertFalse(c.local_root(self.manifest).exists())

    def test_download_network_error_does_not_change_cache(self):
        dest=c.install_local(self.source,self.manifest)
        (dest/self.name).write_bytes(b"broken")
        opener=unittest.mock.Mock()
        opener.open.side_effect=OSError("offline")
        with patch("urllib.request.build_opener",return_value=opener):
            with self.assertRaises(OSError):
                c.download_reference_archive(self.manifest)
        self.assertEqual((dest/self.name).read_bytes(),b"broken")


    def test_launch_with_valid_cache_needs_no_ui_or_network(self):
        dest=c.install_local(self.source,self.manifest)
        with patch.object(c,"MANIFEST",self.manifest), patch.object(c,"local_root",return_value=dest), patch.object(c,"verify",side_effect=lambda path:c.checked_file(path,self.name,self.record)) as verify, patch.object(c,"download_reference_archive") as download:
            self.assertTrue(c.require_for_launch(None))
            verify.assert_called_once_with(dest)
            download.assert_not_called()

    def test_launch_automatically_prepares_and_continues(self):
        import types
        from collections import deque
        from unittest.mock import Mock
        callbacks=deque()
        window=Mock()
        window.winfo_screenwidth.return_value=1920
        window.winfo_screenheight.return_value=1080
        window.winfo_reqheight.return_value=230
        window.after_idle.side_effect=lambda callback:callbacks.append(callback)
        window.after.side_effect=lambda delay,callback:callbacks.append(callback)
        parent=Mock()
        def run_callbacks(_):
            for _ in range(20):
                if not callbacks:
                    break
                callbacks.popleft()()
            self.assertFalse(callbacks)
        parent.wait_window.side_effect=run_callbacks
        ttk=types.SimpleNamespace(Frame=Mock(),Label=Mock(),Progressbar=Mock(),Button=Mock())
        tk=types.ModuleType("tkinter")
        tk.Toplevel=Mock(return_value=window)
        tk.StringVar=Mock()
        tk.ttk=ttk
        class InlineThread:
            def __init__(self,target,daemon):
                self.target=target
            def start(self):
                self.target()
        def prepare(report):
            report("Downloading")
            report("Verifying")
        with patch.dict(sys.modules,{"tkinter":tk,"tkinter.ttk":ttk}), patch("threading.Thread",InlineThread), patch.object(c,"MANIFEST",self.manifest), patch.object(c,"local_root",return_value=c.local_root(self.manifest)), patch.object(c,"required",return_value=("test",{self.name:self.record})), patch.object(c,"download_reference_archive",side_effect=prepare) as download:
            self.assertTrue(c.require_for_launch(parent))
            download.assert_called_once()
            window.destroy.assert_called_once()
            self.assertEqual([call.kwargs["text"] for call in ttk.Button.call_args_list],["Retry","Close"])
            self.assertFalse(ttk.Frame.return_value.pack_forget.call_count==0)
