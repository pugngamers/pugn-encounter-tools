"""Opt-in private folder / HTTPS updater. No game imports.
The configured GitHub release must carry a signature from the embedded publisher key.
"""
from __future__ import annotations
import hashlib, json, os, queue, re, struct, sys, threading, time, urllib.error, urllib.request, zipfile
from pathlib import Path
from urllib.parse import urlsplit
from github_update_policy import release_repo, verify_destination
from release_signatures import key_bytes, verify_manifest

ROOT = Path(__file__).resolve().parent
CONFIG = Path(os.getenv('LOCALAPPDATA', str(Path.home()))) / 'PokeBotTurbo' / 'updates.json'
MAX_MANIFEST = 65536
MAX_INSTALLER = 512 * 1024 * 1024
MAGIC = b'PBTURBO-SETUP-01'
EXIT_INSTALL = 42


def version(value):
    if not isinstance(value, str) or not re.fullmatch(r'(0|[1-9]\d{0,5})\.(0|[1-9]\d{0,5})\.(0|[1-9]\d{0,5})', value):
        raise ValueError('Invalid release version.')
    return tuple(map(int, value.split('.')))


def https(value):
    if not isinstance(value, str) or len(value)>2048 or any(ord(c)<33 for c in value):
        raise ValueError('Enter a valid HTTPS URL.')
    p=urlsplit(value)
    if p.scheme!='https' or not p.hostname or p.username is not None or p.password is not None or p.fragment:
        raise ValueError('Use an HTTPS URL without embedded credentials or fragments.')
    _=p.port
    return value


def repo_slug(value):
    value=value.strip()
    if value.startswith('https://github.com/'):
        value=value.removeprefix('https://github.com/').rstrip('/')
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9_.-]{1,100}',value) or value.split('/')[1] in ('.','..'):
        raise ValueError('Enter the public GitHub repository as owner/repository.')
    return value


def pinned_repo():
    r=json.loads((ROOT/'release.json').read_text(encoding='utf-8')).get('github_repository','')
    return repo_slug(r) if r else ''


def trusted_key():
    key=json.loads((ROOT/'release.json').read_text(encoding='utf-8')).get('update_public_key','')
    if key:
        key_bytes(key)
    return key


def feed_source(value):
    value=value.strip()
    suffix='/releases/latest/download/latest.json'
    if value.startswith('https://github.com/') and value.endswith(suffix):
        value=value[:-len(suffix)]
    slug=repo_slug(value)
    if pinned_repo() and slug.lower()!=pinned_repo().lower(): raise ValueError('This installer is tied to its official GitHub repository.')
    return 'https://github.com/'+slug+suffix


def current():
    return json.loads((ROOT/'release.json').read_text(encoding='utf-8'))['version']


def load_config():
    try: c=json.loads(CONFIG.read_text(encoding='utf-8-sig'))
    except (OSError,ValueError,TypeError): c={}
    if not isinstance(c,dict): c={}
    repo=pinned_repo()
    if repo:
        url=feed_source(repo)
        # A legacy Drive URL is deliberately replaced; preserve enabled preference.
        return {'url':url,'enabled':c.get('enabled',True) is True,'automatic':c.get('automatic',False) is True}
    try: url=feed_source(c['url']) if c.get('url') else ''
    except (ValueError,TypeError,AttributeError): url=''
    return {'url':url,'enabled':bool(url) and c.get('enabled',True) is True,'automatic':c.get('automatic',False) is True}


def save_config(url, enabled, automatic=False):
    url=feed_source(url.strip()) if url.strip() else (feed_source(pinned_repo()) if pinned_repo() else '')
    if enabled and not url: raise ValueError('Choose a trusted GitHub repository first.')
    CONFIG.parent.mkdir(parents=True,exist_ok=True)
    tmp=CONFIG.with_suffix('.tmp')
    tmp.write_text(json.dumps({'url':url,'enabled':bool(enabled),'automatic':bool(automatic)},indent=2),encoding='utf-8')
    os.replace(tmp,CONFIG)


class HTTPSRedirect(urllib.request.HTTPRedirectHandler):
    def __init__(self, repo):
        self.repo = repo

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        verify_destination(newurl, self.repo)
        return super().redirect_request(req,fp,code,msg,headers,newurl)


def open_url(url, timeout=4):
    repo = release_repo(url)
    if pinned_repo() and repo != pinned_repo().lower():
        raise ValueError("Release download does not match the pinned repository.")
    opener=urllib.request.build_opener(HTTPSRedirect(repo))
    req=urllib.request.Request(https(url),headers={'User-Agent':'PokeBotTurbo-Update/1','Accept-Encoding':'identity'})
    r=opener.open(req,timeout=timeout)
    try: verify_destination(r.geturl(), repo)
    except Exception: r.close(); raise
    return r


def parse_manifest(raw, local_folder=None):
    if len(raw)>MAX_MANIFEST: raise ValueError('Release feed is too large.')
    m=json.loads(raw.decode("utf-8-sig") if isinstance(raw,bytes) else raw)
    if not isinstance(m,dict) or m.get('product') not in ('PokeBot Turbo','PokéBot Turbo') or m.get('schema')!=1:
        raise ValueError('Not a compatible release feed.')
    version(m.get('version'))
    if local_folder is None:
        source={'installer_url':https(m.get('installer_url'))}
    else:
        name=m.get('installer_file')
        if not isinstance(name,str) or not re.fullmatch(r'PokeBot_Turbo_[0-9]+\.[0-9]+\.[0-9]+_Setup\.exe',name):
            raise ValueError('Invalid local installer filename.')
        if name!=f"PokeBot_Turbo_{m['version']}_Setup.exe":
            raise ValueError('Installer filename does not match release version.')
        folder=Path(local_folder).resolve()
        installer=(folder/name).resolve()
        if installer.parent!=folder: raise ValueError('Installer must remain in the selected folder.')
        source={'installer_file':str(installer)}
    sha=m.get('sha256'); size=m.get('size'); notes=m.get('notes','')
    if not isinstance(sha,str) or not re.fullmatch('[0-9a-fA-F]{64}',sha): raise ValueError('Missing installer SHA-256.')
    if type(size) is not int or not 1024<=size<=MAX_INSTALLER: raise ValueError('Invalid installer size.')
    if not isinstance(notes,str) or len(notes)>6000 or '\x00' in notes: raise ValueError('Invalid release notes.')
    return {'version':m['version'],**source,'sha256':sha.lower(),'size':size,'notes':notes}


def read_feed(url):
    source=feed_source(url)
    key=trusted_key()
    key_bytes(key)
    with open_url(source,timeout=15) as r: raw=r.read(MAX_MANIFEST+1)
    if len(raw)>MAX_MANIFEST: raise ValueError('Release feed is too large.')
    signed=verify_manifest(raw, release_repo(source), key)
    m=parse_manifest(json.dumps(signed))
    expected=source.split('/releases/latest/')[0]+'/releases/download/v'+m['version']+'/PokeBot_Turbo_'+m['version']+'_Setup.exe'
    if m['installer_url']!=expected: raise ValueError('Release installer does not belong to this GitHub repository and version.')
    return m


def check(url):
    m=read_feed(url)
    if version(m['version'])<=version(current()): return None
    if 'installer_file' in m:
        path=Path(m['installer_file'])
        if not path.is_file(): raise FileNotFoundError(f'{path.name} is not available. Extract the EXE into the same folder as latest.json and wait for Drive sync.')
        if path.stat().st_size!=m['size']: raise ValueError('The installer is not fully synced, or does not match latest.json.')
    return m


def describe_feed(url):
    m=read_feed(url)
    installed=current(); latest=m['version']; available=version(latest)>version(installed)
    if available: check(url)
    return f'Installed: {installed} · Feed: {latest}\n' + ('Update available. Save settings and reopen the installed shortcut.' if available else 'No newer version in this feed.' if version(latest)==version(installed) else 'The feed is older than this installation. Replace latest.json with the newest release.')

def validate_payload(path, expected):
    """Check this is our installer format and its embedded version matches the feed."""
    with path.open('rb') as f:
        if f.read(2)!=b'MZ': raise ValueError('Not a Windows executable.')
        f.seek(-56,2); footer=f.read(56)
        if footer[:16]!=MAGIC: raise ValueError('Unknown installer format.')
        size=struct.unpack('<Q',footer[16:24])[0]
        start=path.stat().st_size-56-size
        if size<1 or start<2: raise ValueError('Invalid installer payload.')
        # Verify the embedded archive as well as the outer package checksum.
        f.seek(start); h=hashlib.sha256(); left=size
        while left:
            b=f.read(min(left,1024*1024))
            if not b: raise ValueError('Installer payload is truncated.')
            h.update(b); left-=len(b)
        if h.digest()!=footer[24:]: raise ValueError('Installer payload checksum failed.')
        # ZIP with an appended footer is readable by Python zipfile; verify embedded metadata.
        with zipfile.ZipFile(path) as z:
            info=z.getinfo('PokeBot/release.json')
            if info.file_size>65536: raise ValueError('Invalid release metadata.')
            rel=json.loads(z.read(info))
        if rel.get('name')!='PokeBot Turbo' or version(rel.get('version'))!=version(expected):
            raise ValueError('Installer version does not match the feed.')
        if pinned_repo() and (not isinstance(rel.get('github_repository'), str) or rel['github_repository'].lower() != pinned_repo().lower()):
            raise ValueError('Installer metadata does not match the pinned GitHub repository.')
        key=trusted_key()
        if key and rel.get('update_public_key')!=key:
            raise ValueError('Installer would replace the trusted publisher key. Manual verified migration required.')


def download(m, directory, cancel, report=lambda n:None):
    target=directory/'update.exe'; part=directory/'update.part'
    count=0; digest=hashlib.sha256(); deadline=time.monotonic()+600
    try:
        with (Path(m['installer_file']).open('rb') if 'installer_file' in m else open_url(m['installer_url'], timeout=10)) as r, part.open('xb') as f:
            while True:
                if cancel.is_set(): raise InterruptedError('Download cancelled.')
                if time.monotonic()>deadline: raise TimeoutError('Download timed out.')
                block=r.read(128*1024)
                if not block: break
                count+=len(block)
                if count>m['size']: raise ValueError('Installer exceeds declared size.')
                f.write(block); digest.update(block); report(count)
            f.flush(); os.fsync(f.fileno())
        if count!=m['size'] or digest.hexdigest()!=m['sha256']: raise ValueError('Installer checksum or size mismatch.')
        validate_payload(part,m['version'])
        if cancel.is_set(): raise InterruptedError('Download cancelled.')
        os.replace(part,target)
        return target
    finally:
        part.unlink(missing_ok=True)


def log_status(message):
    try:
        CONFIG.parent.mkdir(parents=True,exist_ok=True)
        (CONFIG.parent/'update-status.txt').write_text(time.strftime('%Y-%m-%d %H:%M:%S')+' '+str(message)[:2000],encoding='utf-8')
    except OSError: pass


def log_error(exc):
    # Error type and useful details for local folders; no server response / URL.
    local=not load_config()['url'].startswith('https://')
    log_status(type(exc).__name__+': '+(str(exc) if local else 'HTTPS update check/download unsuccessful.'))

def async_job(window, fn, callback, timeout=None):
    q=queue.Queue()
    def run():
        try: q.put((True,fn()))
        except Exception as e: q.put((False,e))
    threading.Thread(target=run,daemon=True).start()
    start=time.monotonic()
    def poll():
        try: result=q.get_nowait()
        except queue.Empty:
            if timeout and time.monotonic()-start>=timeout: callback(False,TimeoutError('Update check timed out.'))
            else: window.after(100,poll)
        else: callback(*result)
    window.after(0,poll)


def settings(parent):
    import tkinter as tk
    from tkinter import ttk, filedialog, messagebox
    from responsive_ui import Sheet
    c=load_config(); url=tk.StringVar(parent,value=c['url']); enabled=tk.BooleanVar(parent,value=c['enabled']); auto=tk.BooleanVar(parent,value=c['automatic'])
    s=Sheet(parent,'Software updates','Software updates',f'Installed version {current()}',preferred=(650,600))
    s.label('Software updates come from GitHub Releases. Cloud saves stay in your own selected storage folder. No game saves are sent.')
    ttk.Checkbutton(s.body,text='Check for updates on launch',variable=enabled,style='Touch.TCheckbutton').pack(anchor='w',pady=4)
    ttk.Checkbutton(s.body,text='Automatically install and reopen on launch',variable=auto,style='Touch.TCheckbutton').pack(anchor='w',pady=4)
    s.label('Release manifests must be signed by the embedded publisher key. Installer executable is not Authenticode-signed. You can cancel during download.',pady=4)
    if not trusted_key(): s.label('Private test build: no publisher key is enrolled. Automatic downloads are disabled; use a trusted manual installer.',pady=4)
    s.label('GitHub release repository',section=True)
    entry=ttk.Entry(s.body,textvariable=url,font=('Segoe UI',11));entry.pack(fill='x',pady=5,ipady=5)
    if pinned_repo(): entry.state(['readonly'])
    else: s.label('Enter owner/repository after the public repository has been created.')
    try: last=(CONFIG.parent/'update-status.txt').read_text(encoding='utf-8')[:1500]
    except OSError: last='No startup check recorded.'
    s.label('Last startup check: '+last,pady=4)
    status=s.label('Ready to check.' if c['url'] else 'No feed configured.',pady=5)
    def save():
        try: save_config(url.get(),enabled.get(),auto.get())
        except Exception as e: status.config(text=str(e)); return
        s.box.destroy()
    def test():
        try: u=feed_source(url.get().strip())
        except Exception as e: status.config(text=str(e)); return
        check_btn.config(state='disabled'); status.config(text='Checking release feed…')
        def done(ok,result):
            check_btn.config(state='normal')
            status.config(text=result if ok else 'Check failed: '+str(result) if not u.startswith('https://') else 'Check failed: '+type(result).__name__)
        async_job(s.box,lambda:describe_feed(u),done,timeout=30)
    check_btn=s.button('Check now',test)
    if not trusted_key(): check_btn.config(state='disabled')
    s.button('Save settings',save,primary=True); s.button('Cancel',s.box.destroy); s.wait()

def startup(directory):
    c=load_config()
    if not c['enabled'] or not c['url']: log_status('Startup checks disabled or no feed configured.'); return 0
    if not trusted_key(): log_status('Publisher key not enrolled; automatic updates disabled.'); return 0
    import tkinter as tk
    from tkinter import ttk
    from responsive_ui import Sheet
    root=tk.Tk(); root.withdraw(); result={'code':0}
    logo=None
    try:
        image=tk.PhotoImage(master=root,file=str(ROOT/'turbo_icon.png'))
        ratio=max(1,(max(image.width(),image.height())+63)//64)
        logo=image.subsample(ratio); root.iconphoto(True,logo)
    except (tk.TclError,OSError): pass
    def brand(sheet):
        if logo is not None:
            ttk.Label(sheet.body,image=logo).pack(anchor='center',pady=(0,5))

    checking=Sheet(root,'PugN Encounter Tools','Checking for updates…',f'Installed version {current()}',preferred=(510,385))
    brand(checking)
    checking.label('Checking GitHub Releases before opening your game.')
    spin=ttk.Progressbar(checking.body,mode='indeterminate'); spin.pack(fill='x',pady=10); spin.start(15)
    def dismiss_check():
        log_status('Startup update check skipped by user.'); checking.box.destroy(); root.quit()
    checking.button('Continue without updating',dismiss_check)
    checking.box.transient(''); checking.box.protocol('WM_DELETE_WINDOW',dismiss_check); checking.box.bind('<Escape>',lambda _:dismiss_check()); checking.show()
    def checked(ok,m):
        if not ok:
            log_error(m); spin.stop()
            checking.heading.config(text='Could not check for updates')
            checking.label(str(m) if not c['url'].startswith('https://') else ('Update rejected: '+str(m) if isinstance(m,ValueError) else 'HTTPS feed unavailable: '+type(m).__name__),pady=6)
            if isinstance(m, urllib.error.HTTPError) and m.code == 404:
                checking.label('The GitHub release feed is private, missing, or not yet published. Continue without updating; your saved game is unchanged.',pady=4)
            else:
                checking.label('Your saved game is unchanged. Check GitHub connectivity or use Help → Software updates.',pady=4)
            return
        checking.box.destroy()
        if m is None: log_status(f'No newer release available (installed {current()}).'); root.quit(); return
        log_status(f'Update {current()} → {m["version"]} available.')
        s=Sheet(root,'PugN Encounter Tools update','Installing update' if c['automatic'] else 'A new version is available',f'{current()} → {m["version"]}',preferred=(610,550))
        brand(s)
        s.label(f'Download size: {m["size"]/1048576:.1f} MiB. Existing profiles and saves will be preserved; setup retains a complete backup.')
        s.label('What’s new',section=True,pady=8); s.label(m['notes'] or 'No release notes provided.')
        s.label('Automatic mode: verified newer packages install and reopen automatically.' if c['automatic'] else 'Click Install once. The verified installer will preserve your data and reopen PokeBot automatically.',pady=8)
        status=s.label('Ready to download.',pady=5); bar=ttk.Progressbar(s.body,maximum=m['size']); bar.pack(fill='x',pady=8)
        cancel=threading.Event(); progress=[0]; busy=[False]
        def later():
            if busy[0]: cancel.set(); status.config(text='Cancelling download…'); return
            log_status('Update postponed; local files unchanged.'); s.box.destroy(); root.quit()
        def tick():
            if busy[0]:
                bar['value']=progress[0]; status.config(text=f'Preparing update… {progress[0]/1048576:.1f} / {m["size"]/1048576:.1f} MiB' if not cancel.is_set() else 'Cancelling…'); s.box.after(200,tick)
        def start():
            if busy[0]: return
            busy[0]=True; go.config(state='disabled'); skip.config(text='Cancel download'); tick()
            def done(ok,value):
                busy[0]=False
                if ok and not cancel.is_set():
                    
                    # The user has already clicked Install (or opted in to automatic updates).
                    # Preserve this one-time approval for the launcher, not the settings.
                    (directory/'automatic').touch()
                    log_status(f'Verified version {m["version"]}; handing off to Setup.'); status.config(text='Verified — starting installation…'); bar['value']=m['size']; s.box.update_idletasks(); result['code']=EXIT_INSTALL; s.box.destroy(); root.quit()
                else:
                    if ok: value.unlink(missing_ok=True)
                    if not ok and not isinstance(value,InterruptedError): log_error(value)
                    status.config(text='Download cancelled.' if cancel.is_set() else 'Update failed verification. '+(str(value) if isinstance(value,ValueError) or not c['url'].startswith('https://') else type(value).__name__))
                    go.config(state='normal'); skip.config(text='Continue without updating'); cancel.clear(); progress[0]=0; bar['value']=0
            async_job(s.box,lambda:download(m,directory,cancel,lambda n:progress.__setitem__(0,n)),done)
        go=s.button('Install',start,primary=True); skip=s.button('Continue without updating',later)
        s.box.transient(''); s.box.protocol('WM_DELETE_WINDOW',later); s.box.bind('<Escape>',lambda _:later()); s.show()
        if c['automatic']: s.box.after(100,start)
    async_job(checking.box,lambda:check(c['url']),checked,timeout=30)
    root.mainloop(); root.destroy(); return result['code']


if __name__=='__main__':
    if len(sys.argv)!=2: raise SystemExit(2)
    try: raise SystemExit(startup(Path(sys.argv[1])))
    except Exception as e: log_error(e); raise SystemExit(0)