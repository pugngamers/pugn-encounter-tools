"""Headless adapter to the user-installed PokeLDN v0.69.24 desktop executable.

Use its own documented --run child entry point. No imported upstream code,
no copied keys, no save writes. Prefer the separately packaged pinned companion.
"""
import json
import os
from pathlib import Path
import re
import subprocess
import time
from trade_session_monitor import SessionMonitor

def locate_backend(root=None, fallback=None):
    """Prefer the self-contained companion over a separately installed engine."""
    root=Path(root) if root is not None else Path(__file__).resolve().parent
    path=root/"wireless_engine"/"pokeldn"/"pokeldn.exe"
    if path.is_file():
        if not (path.parent/"_internal").is_dir():
            raise ValueError("Bundled wireless engine is incomplete; re-extract the preview.")
        return path
    return Path(fallback) if fallback is not None else Path.home()/"PugN-Link"/"Reference"/"pokeldn"/"pokeldn.exe"


def configured_keys():
    """Read only the reference application's saved path, never the key file."""
    settings=Path(os.environ.get("APPDATA",str(Path.home())))/"pokeldn"/"settings.json"
    try:
        value=json.loads(settings.read_text(encoding="utf-8")).get("keys")
        if isinstance(value,str) and Path(value).expanduser().is_file():
            return Path(value).expanduser()
    except (OSError,ValueError,TypeError,AttributeError):
        pass
    path=Path.home()/".switch"/"prod.keys"
    return path if path.is_file() else None

def normalize_ports(ports):
    """Canonical, bounded COM names only; never open a device during discovery."""
    return sorted({p.upper() for p in ports if isinstance(p,str)
                   and re.fullmatch(r"COM[1-9][0-9]{0,3}",p,re.ASCII|re.I)},
                  key=lambda p:int(p[3:]))

def detected_ports(info=None):
    ports=list((info or {}).get("esp32_ports") or [])
    try:
        from local_radio import list_ports
        ports.extend(p.get("port") for p in list_ports() if isinstance(p,dict)
                     and str(p.get("vid","")).lower()=="303a"
                     and str(p.get("pid","")).lower()=="1001")
    except (ImportError,OSError):
        pass
    return normalize_ports(ports)

def refreshed_selection(current, previous_auto, available):
    """Replace stale automatic choices, preserve explicitly entered ports."""
    choices=normalize_ports(available)
    current=current.strip().upper()
    if current and current!=previous_auto:
        return current,""
    if current and current in choices:
        return current,current
    selected=choices[0] if len(choices)==1 else ""
    return selected,selected

def command(exe, folder, keys, port, version):
    exe,folder,keys=map(Path,(exe,folder,keys))
    if exe.name.lower()!="pokeldn.exe" or not exe.is_file():
        raise ValueError("Select your installed PokeLDN executable.")
    if not keys.is_file():
        raise ValueError("Select your own local prod.keys file.")
    if not re.fullmatch(r"COM[1-9][0-9]{0,3}",port.upper()):
        raise ValueError("Select an explicit USB COM port.")
    if version not in ("firered","leafgreen"):
        raise ValueError("Unsupported game.")
    offer=folder/"offer.pk3"
    if not offer.is_file():
        raise ValueError("Prepare a verified offer first.")
    incoming=folder/"backend-received.pk3"
    if incoming.exists():
        raise ValueError("This session already has a received record; review it.")
    args=[str(exe.resolve()),"--run","bin/frlg_trade_join.py","--live",
          "--phy","auto","--slot","0","--trades","1",
          "--version",version,"--language","english","--ot","MewBrew","--keys",str(keys.resolve()),
          "--out",str(incoming.resolve()),"--out-size","100","--out-format","pk3",
          "--hold-after-trade","120",str(offer.resolve())]
    # Inherited PokeLDN options can enable unexpected plugins, logs or offer edits.
    env={k:v for k,v in os.environ.items() if not k.upper().startswith("POKELDN_")}
    env.update(POKELDN_RADIO="esp32:"+port.upper(),POKELDN_MANAGED_RUN="1",
        POKELDN_ALLOW_ILLEGAL="0",POKELDN_DATA=str((folder/"backend-data").resolve()),
        PYTHONUNBUFFERED="1")
    return args,env

MAX_COMPLETION_LOG = 8 * 1024 * 1024
_TIMED_EVENT = re.compile(r"\[\s*(\d+(?:\.\d+)?)s\] (Trade confirmed\.|Link closed\.)",re.ASCII)
_DONE_EVENT = re.compile(r"\[done\] trade (\d+) complete",re.ASCII)

def completion_evidence(raw):
    """Conservative evidence for one clean exchange, not proof of console save.

    Conflicting, duplicated, truncated or out-of-order markers require manual
    reconciliation. Other routine informational lines are ignored.
    """
    if not raw or len(raw)>MAX_COMPLETION_LOG or not raw.endswith(b"\n"):
        return False
    try:
        lines=raw.decode("utf-8",errors="strict").splitlines()
    except UnicodeError:
        return False
    events=[]
    timestamps=[]
    for line in lines:
        line=line.strip()
        lower=line.lower()
        if any(word in lower for word in ("trade cancelled","declining the trade","traceback (most recent call last)")):
            return False
        timed=_TIMED_EVENT.fullmatch(line)
        if timed:
            events.append(timed.group(2))
            timestamps.append(float(timed.group(1)))
            continue
        done=_DONE_EVENT.fullmatch(line)
        if done:
            if done.group(1)!="1":return False
            events.append("done")
    return (events==["Trade confirmed.","done","Link closed."]
            and timestamps[0]<=timestamps[1])

class TradeProcess:
    def __init__(self,exe,folder,keys,port,version):
        self.folder=Path(folder)
        args,env=command(exe,folder,keys,port,version)
        self.log_path=self.folder/"backend.log"
        self.stopping=False
        self.started=time.monotonic()
        self.stop_at=None
        self.monitor=SessionMonitor()
        self._log_offset=0
        self._log_partial=b''
        # A session may only be transmitted once, even if the child fails.
        with (self.folder/"backend-started").open("x",encoding="ascii") as marker:
            marker.write("Single attempt; reconcile console and files before retrying.\n")
        with self.log_path.open("xb") as log:
            self.proc=subprocess.Popen(args,cwd=str(Path(exe).resolve().parent),env=env,
                stdin=subprocess.PIPE,stdout=log,stderr=subprocess.STDOUT,
                creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    def poll(self):
        return self.proc.poll()
    def stop(self):
        if self.poll() is None and not self.stopping:
            self.stopping=True
            self.stop_at=time.monotonic()
            # The upstream managed child treats stdin EOF as Ctrl+C.
            try:self.proc.stdin.close()
            except OSError:pass
    def force_stop(self):
        if self.poll() is None:
            # Latch uncertainty before terminating, even if termination fails.
            self.stopping=True
            if self.stop_at is None:self.stop_at=time.monotonic()
            self.proc.terminate()
    def session_status(self):
        # Read bounded new output only. The UI never parses key or trainer values.
        try:
            with self.log_path.open("rb") as log:
                log.seek(self._log_offset)
                chunk=log.read(65536)
                self._log_offset=log.tell()
            lines=(self._log_partial+chunk).split(b"\n")
            self._log_partial=lines.pop()[-8192:]
            for line in lines:
                self.monitor.observe(line.decode("utf-8",errors="replace"))
        except OSError:
            pass
        return self.monitor.status()
    def tail(self):
        try:
            with self.log_path.open("rb") as log:
                log.seek(0,2)
                log.seek(max(0,log.tell()-8192))
                return "\n".join(log.read().decode("utf-8",errors="replace").splitlines()[-5:])[-1100:]
        except OSError:
            return ""
    def completed_exchange(self):
        # Require successful exit and explicit commit + closure in the pinned
        # backend's log. This is evidence, not a substitute for console save.
        if self.poll()!=0 or self.stopping:return False
        try:
            with self.log_path.open("rb") as log:
                return completion_evidence(log.read(MAX_COMPLETION_LOG+1))
        except OSError:return False
    def finish(self):
        code=self.poll()
        if code is None:raise ValueError("Trade still running.")
        if self.proc.stdin and not self.proc.stdin.closed:
            try:self.proc.stdin.close()
            except (OSError,ValueError):self.stopping=True
        return code
