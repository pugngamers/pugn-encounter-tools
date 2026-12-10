"""Prepare unsigned production assets from the exact accepted staging installer."""
import hashlib, json, os, shutil, subprocess, sys, zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TESTED = subprocess.check_output(["git","-C",str(ROOT),"rev-parse","HEAD"],text=True).strip()
REPO = "pugngamers/pugn-encounter-tools"
VERSION = "3.0.1"
KEY = "e9f1ad0df2417a445882587953e665da799124c7ba12cabbe294603893c7b982"
UPSTREAM = {
    "mgba-modern": "26b7884bc25a5933960f3cdcd98bac1ae14d42e2",
    "mgba-legacy": "2fb55450610a4d10479a1eed1408f905d79318e3",
    "pkhex": "cd20cbed02fb817663cd52ee711418a5d4563a4c",
}
def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()

def main(staging, out, deps):
    staging, out, deps = map(Path, (staging, out, deps))
    if out.exists():
        raise ValueError("Use a new output directory")
    # Validate the staged package before copying; never rebuild or patch the tested EXE.
    setup = staging / "PokeBot_Turbo_3.0.1_Setup.exe"
    expected = digest(setup)
    assert (staging / "SHA256SUMS.txt").read_text().split() == [expected, setup.name]
    subprocess.run([sys.executable, str(ROOT/"release_tests/verify_external_payload.py"), str(setup)], check=True)
    sys.path.insert(0, str(ROOT/"app"))
    import update_client
    update_client.validate_payload(setup, VERSION)
    with zipfile.ZipFile(setup) as z:
        meta = json.loads(z.read("PokeBot/release.json"))
        assert meta["github_repository"] == REPO and meta["update_public_key"] == KEY
        assert z.testzip() is None
        for name in ("PugN.PKHeXCheck.exe","PKHeX-LICENSE.txt","PokeFinder-LICENSE.txt"):
            assert z.getinfo("PokeBot/intelligent_engine/"+name).file_size > 0
    out.mkdir()
    shutil.copy2(setup, out/setup.name)
    assert digest(out/setup.name) == expected
    notes = (ROOT/"RELEASE_NOTES_3.0.1.md").read_text(encoding="utf-8").split("## Release gate")[0].replace("proposed release notes","release notes")
    assert len(notes) < 5900
    manifest = dict(schema=1, product="PokeBot Turbo", version=VERSION,
        installer_url=f"https://github.com/{REPO}/releases/download/v{VERSION}/{setup.name}",
        sha256=expected, size=setup.stat().st_size, notes=notes)
    update_client.parse_manifest(json.dumps(manifest))
    (out/"latest.unsigned.json").write_text(json.dumps(manifest, indent=2)+"\n",encoding="utf-8")
    (out/"RELEASE_NOTES.md").write_text(notes,encoding="utf-8")
    # Full corresponding project and dependency source trees, at the exact build revisions.
    with zipfile.ZipFile(out/"PokeBot_Turbo_3.0.1_Source.zip","w",zipfile.ZIP_DEFLATED) as z:
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            for name, checkout, sha in [("PokeBot-Turbo",ROOT,TESTED)]+[(name,deps/name,sha) for name,sha in UPSTREAM.items()]:
                archive=Path(d)/(name+".zip")
                subprocess.run(["git","-C",str(checkout),"archive","--format=zip","--prefix="+name+"/","-o",str(archive),sha],check=True)
                z.write(archive,archive.name)
        z.write(ROOT/"LICENSE","PokeBot-LICENSE.txt")
        z.write(ROOT/"integrations/README.md","RNG-integration-build-notes.md")
        z.write(ROOT/"engine3/vendor/pokefinder/LICENSE","PokeFinder-LICENSE.txt")
        for name in UPSTREAM:
            z.write(deps/name/"LICENSE",name+"-LICENSE.txt")
        for notice in sorted((deps/"runtime-notices").iterdir()):
            if notice.is_file(): z.write(notice,"dotnet-runtime/"+notice.name)
        for notice in sorted((deps/"go-notices").iterdir()):
            if notice.is_file(): z.write(notice,"go-runtime/"+notice.name)
        z.writestr("SOURCE-REVISIONS.txt", "Installer built and validated in GitHub Actions run "+os.environ.get("GITHUB_RUN_ID","unknown")+".\nProject: "+TESTED+"\n"+"\n".join(k+": "+v for k,v in UPSTREAM.items())+"\nPokéFinder vendored: 98e82116b93ea7be5c77d45fcceef230e4cf8033\n.NET runtime 10.0.16 win-x64; SDK 10.0.405 (recorded build environment).\nOriginal CI/build scripts are included in the project source archive.\n")
    with zipfile.ZipFile(out/"PokeBot_Turbo_3.0.1_Source.zip") as z:
        assert z.testzip() is None
    tools=out/"publisher-tools"
    (tools/"app").mkdir(parents=True)
    shutil.copy2(ROOT/"sign_release.py",tools/"sign_release.py")
    for name in ("update_client.py","release_signatures.py","github_update_policy.py","release.json"):
        shutil.copy2(ROOT/"app"/name,tools/"app"/name)
    sums=[setup.name,"PokeBot_Turbo_3.0.1_Source.zip","RELEASE_NOTES.md"]
    (out/"SHA256SUMS.txt").write_text("".join(digest(out/name)+"  "+name+"\n" for name in sums),encoding="ascii")
    (out/"PUBLISH-INSTRUCTIONS.txt").write_text("Unsigned release bundle. Sign locally with the existing offline publisher key using publisher-tools/sign_release.py sign <bundle> <key>. Publish only the installer, latest.json, SHA256SUMS.txt, corresponding Source.zip and RELEASE_NOTES.md. Use RELEASE_NOTES.md as release description. Do not publish private key, publisher tools, or unsigned manifest. Tag v3.0.1 at "+TESTED+". Experimental direct wild RNG allows one explicitly approved automatic wild capture; verify physical gameplay and saved collection before signing.\n",encoding="utf-8")
    assert not (out/"latest.json").exists()
    print("PRODUCTION_UNSIGNED_READY",expected)
if __name__ == "__main__":
    main(*sys.argv[1:])
