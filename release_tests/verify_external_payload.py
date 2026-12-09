"""Verify real experimental payload excludes inventoried metadata and update feed."""
import json
from pathlib import Path
import sys
import zipfile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
sys.path.insert(0,str(ROOT/"app"))
import build_release
import compatibility_metadata

def check(setup):
    with zipfile.ZipFile(setup) as z:
        names=set(z.namelist())
        metadata=json.loads(z.read("PokeBot/compatibility_requirements.json"))
        expected=build_release.metadata_files()
        assert metadata=={"schema":1,"files":expected}
        assert len(expected)>0
        for name in expected:
            assert "PokeBot/modules/data/"+name not in names
        assert "PokeBot/compatibility_metadata.py" in names
        assert "PokeBot/turbo_icon.png" in names
        assert "PokeBot/modules/map_data.py" in names  # Remaining review gate, not cleared.
        release=json.loads(z.read("PokeBot/release.json"))
        if release["version"].startswith("3."):
            import hashlib
            prefix="PokeBot/intelligent_engine/"
            manifest=json.loads(z.read(prefix+"engine-manifest.json"))
            assert set(manifest)==set(build_release.NATIVE_ENGINES)
            for name,sha in manifest.items():
                raw=z.read(prefix+name)
                assert raw[:2]==b"MZ" and hashlib.sha256(raw).hexdigest()==sha
            if prefix+"PugN.PKHeXCheck.exe" in names:
                raw=z.read(prefix+"PugN.PKHeXCheck.exe")
                assert raw[:2]==b"MZ" and hashlib.sha256(raw).hexdigest()==json.loads(z.read(prefix+"pkhex-manifest.json"))["sha256"]
                for name in ("PKHeX-LICENSE.txt","PokeFinder-LICENSE.txt"):assert z.read(prefix+name).strip()
            for name in build_release.NATIVE_LICENSES:
                assert z.read(prefix+name).strip()
            assert "PokeBot/modules/modes/intelligent_capture.py" in names
            assert "PokeBot/modules/gui/intelligent_hunt.py" in names
    assert not (setup.parent/"latest.unsigned.json").exists()
    assert not (setup.parent/"latest.json").exists()
    assert (setup.parent/"EXPERIMENTAL-NOT-FOR-DISTRIBUTION.txt").is_file()
    print(f"PASS: excluded {len(expected)} inventoried data files from actual package; no update feed emitted. Remaining game-derived source constants not cleared.")

if __name__=="__main__":
    check(Path(sys.argv[1]))
