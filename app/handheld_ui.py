"""Pure layout policy and one-time read-only Ally X detection."""
from pathlib import Path
import json
import os
import tempfile

LAYOUTS=("Auto","Desktop","Handheld")

def preference_path():
    return Path(os.environ.get("LOCALAPPDATA") or os.environ.get("XDG_CONFIG_HOME") or Path.home()/".config")/"PokeBot Turbo"/"ui-layout.json"

def load_layout(path=None):
    try:
        value=json.loads(Path(path or preference_path()).read_text(encoding="utf-8")).get("layout")
        return value if value in LAYOUTS else "Auto"
    except (OSError,ValueError,AttributeError,TypeError):return "Auto"

def save_layout(value,path=None):
    if value not in LAYOUTS:raise ValueError("Unknown layout")
    p=Path(path or preference_path());p.parent.mkdir(parents=True,exist_ok=True)
    fd,name=tempfile.mkstemp(prefix=".layout-",suffix=".tmp",dir=p.parent)
    try:
        with os.fdopen(fd,"w",encoding="utf-8") as f:json.dump({"layout":value},f)
        os.replace(name,p)
    finally:
        try:os.unlink(name)
        except FileNotFoundError:pass

def use_handheld(preference,identity,compact=False):
    if compact:return False
    if preference=="Handheld":return True
    if preference=="Desktop":return False
    from radio_platform import identify
    return identify(*identity)

def initialize(window):
    from radio_platform import model_identity
    preference=load_layout()
    compact=any(os.environ.get(k)=="1" for k in ("POKEBOT_STARTER_BATCH_CHILD","POKEBOT_WILD_BATCH_CHILD","POKEBOT_STATIC_BATCH_CHILD","POKEBOT_GRID_COMPACT"))
    window._pugn_layout_preference=preference
    window._pugn_handheld=use_handheld(preference,model_identity(),compact)
    return window._pugn_handheld

def handheld(window):
    return bool(getattr(window._root(),"_pugn_handheld",False))

def main_size(area):
    _,_,w,h=area
    return max(1,w-24),max(1,h-24)

def panel_width(width):
    # Preserve at least half the horizontal space for the game/IV inspector.
    return max(1,min(max(320,round(width*.40)),round(width*.48),680))

def dialog_size(area,preferred):
    _,_,w,h=area
    # Wider, shorter landscape forms; keep all existing scroll/fixed actions.
    return max(preferred[0],min(920,round(w*.82))),max(preferred[1],round(h*.86))


def workspace_layout(width,height,handheld_mode=False):
    """One control pane, sized in Tk pixels, independent of monitor DPI."""
    w,h=max(1,int(width)),max(1,int(height))
    side=w>= (760 if handheld_mode else 1050) and w>=h*1.15
    if side:
        pane=min(500,max(300,round(w*.36)),round(w*.46))
        return "side",pane,1
    return "stack",min(880,max(1,w-24)),min(310,max(105,round(h*.36)))
