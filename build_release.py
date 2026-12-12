"""Build the source distribution into a clean x64 Windows network installer."""
from pathlib import Path
import argparse, hashlib, json, os, re, shutil, struct, subprocess, tempfile, zipfile
ROOT=Path(__file__).resolve().parent
MAGIC=b'PBTURBO-SETUP-01'
BAD={'.gba','.gb','.gbc','.sav','.ss1','.ss2','.pk3','.pk4','.pk5','.pk6','.pk7','.pk8','.pk9','.ttf','.otf','.woff','.woff2','.exe','.dll','.pyd','.db','.sqlite','.sqlite3','.log','.bak','.zip','.pem','.key','.pfx','.p12','.ppk','.private'}
PRIVATE={'profiles','roms','shared_monitor_data','cloud_backups','celio_sessions','__pycache__','mgba','celio','release-private','signing-keys'}
def validate_repo(repo):
    if repo and not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9_.-]{1,100}',repo): raise ValueError('Use owner/repository')
    if repo and repo.split('/')[1] in ('.','..'):raise ValueError('Invalid repository')
    return repo

def clean_files():
    for p in sorted((ROOT/'app').rglob('*')):
        if not p.is_file() or '__pycache__' in p.parts: continue
        r=p.relative_to(ROOT/'app')
        if any(part.lower() in PRIVATE or part.startswith('.') for part in r.parts) or r.suffix.lower() in BAD or re.search(r'\.ss\d+$',r.name,re.I):raise ValueError('Unexpected private/binary file: '+str(r))
        if p.suffix.lower() in {'.txt','.json','.py','.md','.hex','.yaml','.yml','.ini','.cfg','.env'} and re.search(rb'-----BEGIN (?:ENCRYPTED |RSA |EC |OPENSSH )?PRIVATE KEY-----',p.read_bytes()):
            raise ValueError('Private key-like material in release tree: '+str(r))
        yield p,r

def metadata_files():
    """Inventory non-code metadata for the experimental data-free payload."""
    manifest=ROOT/'app'/'compatibility_requirements.json'
    if manifest.is_file():
        return json.loads(manifest.read_text(encoding='utf-8'))['files']
    base=ROOT/'app'/'modules'/'data'
    result={}
    for p in sorted(base.rglob('*')):
        if not p.is_file() or '__pycache__' in p.parts: continue
        if p.suffix.lower() in {'.py','.md'}: continue
        if p.suffix.lower() not in {'.json','.sym','.txt','.yml','.yaml'}:raise ValueError('Unreviewed metadata type: '+str(p))
        raw=p.read_bytes()
        result[p.relative_to(base).as_posix()]={'size':len(raw),'sha256':hashlib.sha256(raw).hexdigest()}
    if not result:raise ValueError('No compatible metadata inventory')
    return result

NATIVE_ENGINES={
    'pugn_frame_bench.exe':'59fe2303',
    'pugn_frame_bench_0102.exe':'5a262303',
}
NATIVE_LICENSES=('mGBA-0.10.5-LICENSE.txt','mGBA-0.10.2-LICENSE.txt')
def checked_native(folder):
    """Allowlist the two exact native executables and their notices; never scan arbitrary binaries."""
    folder=Path(folder).resolve()
    result={}
    for name,bios in NATIVE_ENGINES.items():
        p=folder/name
        if not p.is_file() or p.is_symlink() or p.read_bytes()[:2]!=b'MZ':
            raise ValueError('Missing or invalid Windows native engine: '+name)
        for args,expected in (
            (['--bios-identity'],'version=01000007 bios='+bios),
            (['--wild-limits-check','--wild-attempts','4194304','--wild-horizon','67108864','--wild-shiny-only','0'],'WILD_LIMITS_CHECK attempts=4194304 horizon=67108864 shiny_required=0 status=PASS'),
            (['--starter-limits-check','--target-horizon','4294000000'],'STARTER_LIMITS_CHECK horizon=4294000000 status=PASS'),
            (['--wild-self-test'],'status=PASS')):
            r=subprocess.run([str(p),*args],capture_output=True,timeout=90)
            if r.returncode or expected.encode() not in r.stdout:
                raise ValueError('Native engine validation failed: '+name+' '+args[0])
        result[name]=p
    for name in NATIVE_LICENSES:
        p=folder/name
        if not p.is_file() or p.is_symlink() or not p.read_text(encoding='utf-8').strip():
            raise ValueError('Missing native notice: '+name)
        result[name]=p
    companion=("PugN.PKHeXCheck.exe","PKHeX-LICENSE.txt","PokeFinder-LICENSE.txt")
    if any((folder/name).exists() for name in companion):
        for name in companion:
            p=folder/name
            if not p.is_file() or p.is_symlink():raise ValueError("Incomplete integration payload: "+name)
            if name.endswith(".exe"):
                if p.read_bytes()[:2]!=b"MZ":raise ValueError("Invalid PKHeX companion")
                r=subprocess.run([str(p),"--self-test"],capture_output=True,timeout=90)
                if r.returncode or b"PKHEX_CHECK status=PASS" not in r.stdout:raise ValueError("PKHeX companion self-test failed")
            elif not p.read_text(encoding="utf-8").strip():raise ValueError("Missing integration license: "+name)
            result[name]=p
    return result

# Native Wi-Fi development modules are not part of the released USB backend.
EXPERIMENTAL_RADIO_MODULES=frozenset({
    "mtk_radio_link.py","mtk_ccmp_reference.py","mtk_discovery_transport.py",
    "mtk_pokeldn_adapter.py","mtk_pipe_probe.py","ally_radio_manager.py",
})
def build(repo,version,out,external_metadata=False,native_folder=None,*,pokeldn_archive=None,pokeldn_source=None):
    if (pokeldn_archive is None)!=(pokeldn_source is None):
        raise ValueError("Both pinned PokeLDN archives required")
    if version.startswith("3.1.") and pokeldn_archive is None:
        raise ValueError("3.1 installer requires verified PokeLDN bundle")
    if not external_metadata or repo!='pugngamers/pugn-encounter-tools':
        raise ValueError('Private staging: use --external-metadata and the new repository identity.')
    validate_repo(repo)
    if version.startswith('3.') and native_folder is None:
        raise ValueError('3.x staging requires both validated native engines.')
    native=checked_native(native_folder) if native_folder is not None else {}
    if not re.fullmatch(r'(0|[1-9]\d{0,5})\.(0|[1-9]\d{0,5})\.(0|[1-9]\d{0,5})',version):raise ValueError('Invalid version')
    key=(ROOT/'app'/'update_public_key.hex').read_text(encoding='ascii').strip()
    if key.startswith('#'): key=''
    if key and not re.fullmatch(r'[0-9a-f]{64}',key): raise ValueError('Invalid publisher public key')
    if key and not repo: raise ValueError('Keyed builds require a repository')
    out.mkdir(parents=True,exist_ok=True)
    if (out/'latest.json').exists(): raise ValueError('Use a new output folder; signed release already exists')
    env=dict(os.environ,GOOS='windows',GOARCH='amd64',CGO_ENABLED='0'); env['GOPROXY']='off'
    excluded=metadata_files() if external_metadata else {}
    if external_metadata and any(out.iterdir()):raise ValueError('Use an empty separate output folder for experimental metadata-free build')
    with tempfile.TemporaryDirectory() as t:
        w=Path(t);shutil.copytree(ROOT/'build',w/'build');b=w/'build';brand=w/'brand';subprocess.check_call([os.sys.executable,str(b/'generate_brand_assets.py'),'--build',str(b),'--app',str(brand)]);launcher=w/'launcher.exe';engine=b/'splash'/'engine.exe';wrapper=w/'wrapper.exe'
        def go(path,cwd,pkg):subprocess.check_call(['go','build','-trimpath','-ldflags=-s -w -H=windowsgui','-o',str(path),pkg],cwd=cwd,env=env)
        go(launcher,b,'./launcher');go(engine,b,'./installer');go(wrapper,b/'splash','.')
        archive=w/'payload.zip'
        with zipfile.ZipFile(archive,'w',zipfile.ZIP_DEFLATED,compresslevel=6) as z:
            for p,r in clean_files():
                if r.as_posix() in {'release.json','turbo_icon.png','turbo_icon.ico','compatibility_requirements.json'}:continue
                if r.as_posix() in EXPERIMENTAL_RADIO_MODULES:continue
                if r.as_posix().startswith('modules/data/') and r.as_posix()[len('modules/data/'):] in excluded:continue
                z.write(p,'PokeBot/'+r.as_posix())
            if external_metadata:
                z.writestr('PokeBot/compatibility_requirements.json',json.dumps({'schema':1,'files':excluded},sort_keys=True,indent=2)+'\n')
            for p in sorted(brand.iterdir()):z.write(p,'PokeBot/'+p.name)
            if native:
                for name,p in native.items():z.write(p,'PokeBot/intelligent_engine/'+name)
                if "PugN.PKHeXCheck.exe" in native:
                    z.writestr("PokeBot/intelligent_engine/pkhex-manifest.json",json.dumps({"sha256":hashlib.sha256(native["PugN.PKHeXCheck.exe"].read_bytes()).hexdigest()},indent=2)+"\n")
                z.writestr('PokeBot/intelligent_engine/engine-manifest.json',json.dumps(
                    {name:hashlib.sha256(native[name].read_bytes()).hexdigest() for name in NATIVE_ENGINES},sort_keys=True,indent=2)+'\n')
            if pokeldn_archive is not None:
                from engine3.bundle_pokeldn import add_bundle
                add_bundle(z,"PokeBot/",pokeldn_archive,pokeldn_source)
            z.writestr('PokeBot/release.json',json.dumps({'name':'PokeBot Turbo','version':version,'github_repository':repo,'update_public_key':key},indent=2));z.write(launcher,'PokeBot/PokeBot Turbo.exe');z.write(engine,'PokeBot/Uninstall.exe')
        setup=out/f'PokeBot_Turbo_{version}_Setup.exe';payload=archive.read_bytes();setup.write_bytes(wrapper.read_bytes()+payload+MAGIC+struct.pack('<Q',len(payload))+hashlib.sha256(payload).digest())
    digest=hashlib.sha256(setup.read_bytes()).hexdigest()
    (out/'SHA256SUMS.txt').write_text(f'{digest}  {setup.name}\n')
    if external_metadata:
        (out/'EXPERIMENTAL-NOT-FOR-DISTRIBUTION.txt').write_text('Requires separately authorized compatible metadata. No signed update feed is emitted. Map constants and remaining source/brand rights still require review.\n')
    elif repo:
        notes=(ROOT/'RELEASE_NOTES.md').read_text(encoding='utf-8')[:5900]
        m=dict(schema=1,product='PokeBot Turbo',version=version,installer_url=f'https://github.com/{repo}/releases/download/v{version}/{setup.name}',sha256=digest,size=setup.stat().st_size,notes=notes)
        (out/'latest.unsigned.json').write_text(json.dumps(m,indent=2)+'\n',encoding='utf-8')
    else: print('Repository not assigned; no update manifest emitted. Rebuild with --repo owner/repository.')
    if not key: print('No publisher key enrolled: manual-install test candidate only.')
    else: print('Unsigned staging manifest only. Use the offline signing tool before publishing.')
    print(setup,setup.stat().st_size)
    return setup
if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--repo',default='');p.add_argument('--version',default='2.5.8');p.add_argument('--out',type=Path,default=ROOT/'dist');p.add_argument('--external-metadata',action='store_true');p.add_argument('--native-folder',type=Path);p.add_argument('--pokeldn-archive',type=Path);p.add_argument('--pokeldn-source',type=Path);a=p.parse_args();build(a.repo,a.version,a.out.resolve(),a.external_metadata,a.native_folder,pokeldn_archive=a.pokeldn_archive,pokeldn_source=a.pokeldn_source)
