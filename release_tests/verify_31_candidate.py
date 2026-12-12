"""Validate the actual 3.1 installer; no execution or publication."""
import hashlib,json,sys,zipfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from build_release import EXPERIMENTAL_RADIO_MODULES
from engine3.bundle_pokeldn import VERSION,COMMIT,DIGEST
def check(path,version='3.1.0'):
    assert version in ('3.1.0','3.1.1'), 'Unsupported candidate version'
    assert 1024<=path.stat().st_size<=512*1024*1024, "Updater size limit"
    with zipfile.ZipFile(path) as z:
        names=z.namelist()
        assert len(names)==len({n.casefold() for n in names})
        assert z.testzip() is None
        assert all(n.startswith("PokeBot/") for n in names)
        assert all("PokeBot/"+n not in names for n in EXPERIMENTAL_RADIO_MODULES)
        assert not any(n.lower().endswith(("nekodrop-radio-mtk.exe","pugnbenchhelper.exe","regproxy.dll","regproxy.inf","prod.keys","title.keys")) for n in names)
        assert json.loads(z.read("PokeBot/release.json"))["version"]==version
        if version=="3.1.1":
            root=Path(__file__).resolve().parents[1]/"app"
            for name in ("hunt_workspace.py","trade_workspace.py","modules/gui/intelligent_hunt.py"):
                assert z.read("PokeBot/"+name)==(root/name).read_bytes(), "Maintenance payload mismatch: "+name
        prefix="PokeBot/wireless_engine/"
        manifest=json.loads(z.read(prefix+"bundle.json"))
        assert (manifest["version"],manifest["commit"],manifest["upstream_archive_sha256"])==(VERSION,COMMIT,DIGEST)
        assert prefix+"pokeldn/pokeldn.exe" in names
        assert manifest["files"]
        actual={n[len(prefix):] for n in names if n.startswith(prefix+"pokeldn/")}
        assert actual==set(manifest["files"])
        for n,h in manifest["files"].items():
            assert hashlib.sha256(z.read(prefix+n)).hexdigest()==h
        assert hashlib.sha256(z.read(prefix+"pokeldn-source-"+VERSION+".zip")).hexdigest()==manifest["source_archive_sha256"]
        assert z.read(prefix+"LICENSE-PokeLDN.txt")
        assert z.read("PokeBot/intelligent_engine/PugN.PKHeXCheck.exe")[:2]==b"MZ"
        for n in ("receiver_flash.py","wireless_trade.py","wireless_backend.py","radio_platform.py"):
            assert "PokeBot/"+n in names
    print("PASS: 3.1 installer includes verified USB companion; experimental native hardware modules excluded.")
if __name__=="__main__":
    check(Path(sys.argv[1]),sys.argv[2] if len(sys.argv)>2 else "3.1.0")
