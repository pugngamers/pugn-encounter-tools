"""Opt-in FRLG intelligent hunt dialog. Runs on the GUI thread between frames."""
from pathlib import Path
import os
import json
import time
import subprocess
import tempfile
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from responsive_ui import attach_hunt_wheel, touch_styles, place_window, design_palette, listbox_design, UIModeControl, ui_mode_variable

from intelligent_hunt import NATURES, FIRERED, FIRERED_V10, LEAFGREEN, STARTER_SPECIES, rom_hunt_modes, MAX_WILD_ATTEMPTS, MAX_WILD_HORIZON, DEEP_STARTER_HORIZON, MAX_STARTER_HORIZON, crc32, check_source, command, verify_result, engine_name, report_identity, ivs

def direct_preference(profile_path,kind):
    """Default on for a new profile; an explicit off survives reopening."""
    if kind not in ("manual","route"):raise ValueError("Unknown Direct RNG preference.")
    try:
        data=json.loads((Path(profile_path)/"direct-rng-preferences.json").read_text(encoding="utf-8"))
    except FileNotFoundError:return True
    except (OSError,ValueError):return False
    return isinstance(data,dict) and data.get(kind,True) is True

def save_direct_preference(profile_path,kind,enabled):
    from turbo_common import atomic_json
    if kind not in ("manual","route"):raise ValueError("Unknown Direct RNG preference.")
    path=Path(profile_path)/"direct-rng-preferences.json"
    data={k:direct_preference(profile_path,k) for k in ("manual","route")}
    data[kind]=bool(enabled)
    atomic_json(path,data)

def manual_direct_active(enabled,settings,*,checker_available,automatic=False,queued=False):
    """A preference is not authorization; keep every incompatible filter intact."""
    if not enabled or automatic or queued:return False
    try:
        validate_direct_request(settings["mode"],shiny_only=settings["shiny_only"],
            auto_catch=settings["auto_catch"],automatic=False,queued=False,
            replay=settings["replay"],checker_available=checker_available,count=int(settings["repeat"]))
    except (ValueError,TypeError,KeyError):return False
    return True

def validate_direct_request(mode, *, shiny_only, auto_catch, automatic, queued, replay, checker_available, count=1, route_authorized=False):
    """Explicit Direct RNG; automatic capture is limited to one wild target."""
    if mode not in ("starter","wild"):
        raise ValueError("Direct RNG is supported only for starters and wild encounters.")
    if automatic or queued:
        if not (automatic and queued and route_authorized is True and mode=="wild" and auto_catch is True):
            raise ValueError("Direct RNG requires explicit route-run approval for queued hunts; repeats are not supported.")
    if auto_catch and mode!="wild":
        raise ValueError("Automatic capture is wild only.")
    if count!=1:
        raise ValueError("Direct RNG currently supports one target per hunt. Set Maximum captures to 1.")
    if mode=="wild" and replay.strip():
        raise ValueError("Direct wild requires no fixed replay delay.")
    if shiny_only!="1":
        raise ValueError("Direct RNG requires Shiny ON.")
    if not checker_available:
        raise ValueError("Independent PKHeX companion is missing.")


def verified_action_copy(report,mode,capture,species_name):
    """Describe the next actual action, never claim an encounter is caught."""
    shiny=report["shiny"]=="1"
    title=f"Verified {'shiny ' if shiny else ''}{species_name} found!"
    if capture:
        action="Load & start auto-catch"
        instruction="Tap below to load the encounter, then catch and save automatically."
    elif mode=="starter":
        action="Load shiny starter" if shiny else "Load verified starter"
        instruction="Tap below to return to the game, then choose your starter and save."
    else:
        action="Load shiny encounter" if shiny else "Load verified encounter"
        instruction="Tap below to return to the game, then catch the Pokémon and save."
    return title,action,instruction


class VerifiedResultAction(ttk.Frame):
    """One explicit action for a verified result; no emulator or save access."""
    def __init__(self,parent,command):
        super().__init__(parent,padding=(4,3))
        style=ttk.Style(self)
        style.configure("HuntResult.TLabel",foreground=design_palette(self)["success"],
                        font=("Segoe UI",13,"bold"))
        self.columnconfigure(0,weight=1)
        self.title=ttk.Label(self,style="HuntResult.TLabel",wraplength=320,justify="left")
        self.title.grid(row=0,column=0,sticky="w")
        self.instruction=ttk.Label(self,style="Intelligent.TLabel",wraplength=320,justify="left")
        self.instruction.grid(row=1,column=0,sticky="w",pady=(2,4))
        self.button=ttk.Button(self,style="Hunt.Primary.TButton",command=command,state="disabled")
        self.button.grid(row=2,column=0,sticky="ew",pady=(0,2))
    def present(self,title,action,instruction):
        self.title.configure(text=title)
        self.instruction.configure(text=instruction)
        self.button.configure(text=action,state="normal")
        self.grid()
        self.button.focus_set()
    def hide(self):
        self.button.configure(state="disabled")
        self.grid_remove()
    def busy(self):
        self.button.configure(state="disabled")


def search_metrics(line,horizon,attempt_limit):
    """Parse actual native counters; ETA is for the frame ceiling, not a catch."""
    fields=dict(part.split("=",1) for part in line.split()[1:] if "=" in part)
    try:
        delay=max(0,int(fields["idle_delay"]))
        elapsed=max(0.0,float(fields["seconds"]))
        attempts=max(0,int(fields["native_attempts"]))
        eligible=max(0,int(fields["eligible_delays"]))
        filtered=max(0,int(fields["filtered_delays"]))
        queued=max(0,int(fields.get("queued",0)))
        rate=delay/elapsed if elapsed>0 else 0.0
        return {"delay":delay,"attempts":attempts,"eligible":eligible,"filtered":filtered,
                "queued":queued,"rate":rate,"percent":min(100,100*delay/max(1,horizon)),
                "attempt_percent":min(100,100*attempts/max(1,attempt_limit)),
                "eta":max(0,horizon-delay)/rate if rate>0 else None,
                "mode":fields.get("idle_mode","unknown"),
                "next_gap":int(fields["next_window_rng_gap"]) if fields.get("next_window_rng_gap","").isdigit() else None}
    except (KeyError,ValueError,OverflowError):return None

def set_if_changed(var,value):
    if var.get()!=value:var.set(value)

class HuntLogCursor:
    """Bounded incremental reads, preserving partial lines between polls."""
    def __init__(self):
        self.offset=0;self.partial=b""
    def read(self,path,limit=65536):
        with open(path,"rb") as f:
            size=os.fstat(f.fileno()).st_size
            if size<self.offset:self.offset=0;self.partial=b""
            if size==self.offset:return []
            # A very noisy producer must not monopolize the Tk event loop.
            if size-self.offset>limit:
                self.offset=size-limit;self.partial=b""
                f.seek(self.offset)
                f.readline(limit)
                self.offset=f.tell()
            f.seek(self.offset)
            data=f.read(limit)
            self.offset=f.tell()
        parts=(self.partial+data).split(b"\n")
        self.partial=parts.pop()[-limit:]
        return [p.decode("utf-8",errors="replace").rstrip("\r") for p in parts]

def duration_text(seconds):
    if seconds is None:return "—"
    seconds=max(0,int(seconds))
    hours,remaining=divmod(seconds,3600);minutes,secs=divmod(remaining,60)
    return f"{hours}h {minutes:02d}m" if hours else f"{minutes}m {secs:02d}s"

# Display order deliberately matches the command and existing preset format.
IV_LABELS=("HP","Attack","Defense","Sp. Attack","Sp. Defense","Speed")
NATURE_CHOICES=("Any",)+NATURES[:-1]
NATURE_EFFECTS=(
    None, (0,1), (0,2), (0,3), (0,4),
    (1,0), None, (1,2), (1,3), (1,4),
    (2,0), (2,1), None, (2,3), (2,4),
    (3,0), (3,1), (3,2), None, (3,4),
    (4,0), (4,1), (4,2), (4,3), None,
)
_EFFECT_STATS=("Attack","Defense","Speed","Sp. Attack","Sp. Defense")

def cycle_nature(name,step):
    return NATURE_CHOICES[(NATURE_CHOICES.index(name)+step)%len(NATURE_CHOICES)]

def nature_effect(name):
    if name=="Any":return "No nature restriction"
    effect=NATURE_EFFECTS[NATURES.index(name)]
    if effect is None:return "Neutral nature"
    return f"+{_EFFECT_STATS[effect[0]]} / -{_EFFECT_STATS[effect[1]]}"

def set_bound(lo,hi,handle,value):
    value=max(0,min(31,int(value)))
    return (min(value,hi),hi) if handle==0 else (lo,max(lo,value))

def choose_handle(lo,hi,value,selected):
    if lo==hi:
        return 0 if value<lo else 1 if value>hi else selected
    left,right=abs(value-lo),abs(value-hi)
    return 0 if left<right else 1 if right<left else selected

class IVRange(ttk.Frame):
    """Integer range with two independent handles. Tab selects a stat; Space swaps handle."""
    def __init__(self,parent,minimum,maximum,changed,bg,fg):
        super().__init__(parent)
        self.lo,self.hi=minimum,maximum
        self.handle=0
        self.dragging=False
        self.changed=changed
        self.bg,self.fg=bg,fg
        self.palette=design_palette(self)
        self.columnconfigure(1,weight=1)
        self.low_text=tk.StringVar(self)
        self.high_text=tk.StringVar(self)
        ttk.Label(self,textvariable=self.low_text,width=2,anchor="e",style="Intelligent.TLabel").grid(row=0,column=0,padx=(0,5))
        from handheld_ui import handheld
        self.touch=handheld(self)
        self.track_y=22 if self.touch else 14
        self.radius=12 if self.touch else 7
        self.inset=self.radius+5
        self.canvas=tk.Canvas(self,height=44 if self.touch else 28,width=230,bg=bg,highlightthickness=1,highlightbackground=bg,highlightcolor="#65a8fa",takefocus=1,cursor="hand2")
        self.canvas.grid(row=0,column=1,sticky="ew")
        self._track=self.canvas.create_line(0,14,1,14,fill=self.palette["track"],width=4,capstyle="round")
        self._range=self.canvas.create_line(0,14,1,14,fill=self.palette["accent"],width=5,capstyle="round")
        self._handles=tuple(self.canvas.create_oval(0,0,1,1,fill=self.palette["surface"],outline=self.palette["accent"],width=1) for _ in range(2))
        self._draw_key=None
        ttk.Label(self,textvariable=self.high_text,width=2,anchor="w",style="Intelligent.TLabel").grid(row=0,column=2,padx=(5,0))
        self.canvas.bind("<Configure>",lambda e:self.redraw())
        self.canvas.bind("<FocusIn>",lambda e:self.redraw())
        self.canvas.bind("<FocusOut>",lambda e:self.redraw())
        self.canvas.bind("<Button-1>",self.press)
        self.canvas.bind("<B1-Motion>",self.move)
        self.canvas.bind("<ButtonRelease-1>",self.release)
        self.canvas.bind("<space>",self.swap)
        for key,step in (("Left",-1),("Down",-1),("Right",1),("Up",1),("Prior",5),("Next",-5)):
            self.canvas.bind("<"+key+">",lambda e,d=step:self.adjust(d))
        self.canvas.bind("<Home>",lambda e:self.set_active(0))
        self.canvas.bind("<End>",lambda e:self.set_active(31))
        self.redraw()
    def x(self,value):
        return self.inset+max(1,self.canvas.winfo_width()-2*self.inset)*value/31
    def value(self,x):
        return max(0,min(31,round((x-self.inset)*31/max(1,self.canvas.winfo_width()-2*self.inset))))
    def redraw(self):
        c=self.canvas
        width=c.winfo_width()
        active=self.dragging or c.focus_get()==c
        key=(width,self.lo,self.hi,self.handle,active)
        if key==self._draw_key:return
        self._draw_key=key
        set_if_changed(self.low_text,str(self.lo))
        set_if_changed(self.high_text,str(self.hi))
        def pos(value):return self.x(value)
        x0,x1=pos(self.lo),pos(self.hi)
        mid=self.track_y
        c.coords(self._track,pos(0),mid,pos(31),mid)
        c.coords(self._range,x0,mid,x1,mid)
        for i,item in enumerate(self._handles):
            x=(x0,x1)[i]
            y=mid+(-5,5)[i] if self.lo==self.hi else mid
            selected=i==self.handle and active
            r=self.radius
            c.coords(item,x-r,y-r,x+r,y+r)
            c.itemconfigure(item,fill=self.palette["accent"] if selected else self.palette["surface"],width=2 if selected else 1)
        c.tag_raise(self._handles[self.handle])
    def set_range(self,lo,hi,notify=True):
        if not 0<=lo<=hi<=31:raise ValueError("Invalid IV range")
        changed=(self.lo,self.hi)!=(lo,hi)
        self.lo,self.hi=lo,hi
        self.redraw()
        if changed and notify:self.changed()
    def set_active(self,value):
        lo,hi=set_bound(self.lo,self.hi,self.handle,value)
        self.set_range(lo,hi)
        return "break"
    def adjust(self,delta):
        return self.set_active((self.lo,self.hi)[self.handle]+delta)
    def swap(self,event=None):
        self.handle=1-self.handle
        self.redraw()
        return "break"
    def press(self,event):
        self.canvas.focus_set()
        value=self.value(event.x)
        if self.lo==self.hi and abs(event.x-self.x(self.lo))<=self.radius+1:
            self.handle=0 if event.y<self.track_y else 1
        else:
            self.handle=choose_handle(self.lo,self.hi,value,self.handle)
        self.dragging=True
        return self.set_active(value)
    def move(self,event):
        if self.dragging:return self.set_active(self.value(event.x))
    def release(self,event):
        self.dragging=False
        self.redraw()

def species_suggestions(names,query):
    q=query.strip().casefold()
    if not q:return tuple(names)
    prefix=[];contains=[]
    for name in names:
        folded=name.casefold()
        if folded.startswith(q):prefix.append(name)
        elif q in folded:contains.append(name)
    return tuple(prefix+contains)

def resolve_species(query,by_name,by_index):
    q=query.strip()
    if q.casefold() in ("any","0",""):return None
    species=by_index.get(int(q)) if q.isdecimal() else by_name.get(q.casefold())
    if species is None:raise ValueError("Choose a valid Pokémon name from the suggestions.")
    return species

def species_abilities(species):
    return ("Any",)+tuple(dict.fromkeys(a.name for a in species.abilities)) if species is not None else ("Any",)

def land_species_ids(table):
    """Known map with no land encounters -> empty set, not unknown metadata."""
    if table is None or not table.land_encounter_rate:return frozenset()
    return frozenset(e.species.index for e in table.land_encounters if e.encounter_rate>0)

def current_land_route():
    """Read actual map and version-specific encounter slots from the loaded ROM."""
    from modules.memory import GameState,get_game_state
    if get_game_state()!=GameState.OVERWORLD:
        return "Not in overworld",None
    try:
        from modules.map import get_map_data_for_current_position,get_wild_encounters_for_map
        from modules.player import get_player_avatar
        avatar=get_player_avatar()
        group,number=avatar.map_group_and_number
        label=f"Map {group}:{number}"
        # Name lookup is cosmetic; it must not prevent reading encounter slots.
        try:
            location=get_map_data_for_current_position()
            if location is not None and location.map_name not in ("","???"):
                label=location.map_name
        except Exception:pass
        table=get_wild_encounters_for_map(group,number)
        return label,land_species_ids(table)
    except Exception as e:
        print("Current route encounter lookup unavailable:",type(e).__name__,str(e),flush=True)
        return "Current route unavailable",None

def route_species_names(by_index,available,mode="wild",local_only=True):
    if mode=="starter":return ("Any",)+tuple(by_index[i].name for i in STARTER_SPECIES if i in by_index)
    if mode!="wild":return ("Any",)
    names=(s.name for i,s in by_index.items() if available is None or not local_only or i in available)
    return ("Any",)+tuple(sorted(set(names),key=str.casefold))

def validate_route_target(species,label,available):
    """All species is a planning filter, not permission to search an impossible target."""
    if available is None:return # preserve existing verified native gate if metadata unavailable
    if not available:
        raise ValueError(f"{label} has no ordinary land encounters. Move to grass or a cave with wild encounters.")
    if species is not None and species.index not in available:
        raise ValueError(f"{species.name} is not in the land encounter table for {label}. Move to a suitable location and reopen the hunt. Queue entry is retained.")

class SpeciesAutocomplete(ttk.Frame):
    """Searchable entry with a bounded suggestion list and explicit selection."""
    def __init__(self,parent,var,names,bg,fg):
        super().__init__(parent)
        self.var,self.names=var,tuple(names)
        self.matches=()
        self._items=tk.Variable(self,value=())
        self.columnconfigure(0,weight=1)
        self.entry=ttk.Entry(self,textvariable=var,width=22)
        self.entry.grid(row=0,column=0,sticky="ew")
        self.arrow=ttk.Button(self,text="▾",width=3,command=self.toggle)
        self.arrow.grid(row=0,column=1,sticky="ns")
        self.list=tk.Listbox(self,height=6,bg=bg,fg=fg,selectbackground="#328be2",selectforeground="white",exportselection=False,activestyle="none",takefocus=True,listvariable=self._items)
        listbox_design(self.list)
        self.list.grid(row=1,column=0,sticky="ew")
        self.list_bar=ttk.Scrollbar(self,orient="vertical",command=self.list.yview,style="Touch.Vertical.TScrollbar")
        self.list_bar.grid(row=1,column=1,sticky="ns")
        self.list.configure(yscrollcommand=self.list_bar.set)
        self.list.grid_remove()
        self.list_bar.grid_remove()
        self.entry.bind("<KeyRelease>",self.typed)
        self.entry.bind("<Down>",self.down)
        self.entry.bind("<Up>",self.up)
        self.entry.bind("<Return>",self.accept)
        self.entry.bind("<Tab>",self.tab)
        self.entry.bind("<Escape>",self.hide)
        self.entry.bind("<FocusOut>",self.defer_hide)
        self.list.bind("<FocusOut>",self.defer_hide)
        self.list.bind("<ButtonRelease-1>",self.clicked)
        self.list.bind("<Return>",self.accept)
        self.list.bind("<Escape>",self.hide)
        self.list.bind("<Tab>",self.tab)
        from touch_ui import attach_list_pan
        attach_list_pan(self.list)
    def set_names(self,names):
        self.names=tuple(names)
        # An open list must never accept a stale selection after changing scope.
        self.matches=()
        self.hide()

    def show(self,all_names=False):
        matches=self.names if all_names else species_suggestions(self.names,self.var.get())
        if matches==self.matches and self.visible():return
        self.matches=matches
        self._items.set(matches)
        if not matches:
            self.hide()
            return
        if int(self.list.cget("height"))!=min(6,len(matches)):
            self.list.configure(height=min(6,len(matches)))
        if not self.visible():
            self.list.grid()
            self.list_bar.grid()
        self.list.selection_clear(0,"end")
        self.list.selection_set(0)
        self.list.activate(0)
        self.list.see(0)
    def hide(self,event=None):
        self.list.grid_remove()
        self.list_bar.grid_remove()
        return "break" if event is not None else None
    def visible(self):return bool(self.list.winfo_manager())
    def toggle(self):
        if self.visible():self.hide()
        else:
            self.entry.focus_set()
            self.show(True)
    def typed(self,event):
        if event.keysym not in ("Up","Down","Left","Right","Return","Tab","Escape","Shift_L","Shift_R","Control_L","Control_R","Alt_L","Alt_R","Home","End"):
            self.show()
    def defer_hide(self,event=None):
        self.after_idle(self.check_focus)
    def check_focus(self):
        if self.focus_get() not in (self.entry,self.list,self.arrow,self.list_bar):self.hide()
    def move_selection(self,step):
        if not self.visible():
            self.show()
            return "break"
        if self.matches:
            active=self.list.curselection()
            i=max(0,min(len(self.matches)-1,(active[0] if active else 0)+step))
            self.list.selection_clear(0,"end")
            self.list.selection_set(i)
            self.list.activate(i)
            self.list.see(i)
        return "break"
    def down(self,event=None):return self.move_selection(1)
    def up(self,event=None):return self.move_selection(-1)
    def choose(self,name):
        self.var.set(name)
        self.hide()
        self.entry.focus_set()
        self.entry.icursor("end")
    def accept(self,event=None):
        if self.visible() and self.matches:
            active=self.list.curselection()
            self.choose(self.matches[active[0] if active else 0])
            return "break"
    def tab(self,event=None):
        if self.visible() and len(self.matches)==1:self.choose(self.matches[0])
        else:self.hide()
        return None
    def clicked(self,event):
        if self.matches:
            i=self.list.nearest(event.y)
            if 0<=i<len(self.matches):self.choose(self.matches[i])

def shiny_requirement_text(value):
    return "SHINY ON" if value=="1" else "SHINY OFF"

class ShinyRequirement(ttk.Frame):
    """Explicit mutually exclusive choices plus a text status (not color alone)."""
    def __init__(self,parent,variable):
        super().__init__(parent)
        self.variable=variable
        self.columnconfigure(0,weight=1);self.columnconfigure(1,weight=1)
        self.on=ttk.Radiobutton(self,text="Shiny ON",value="1",variable=variable,style="Toolbutton")
        self.off=ttk.Radiobutton(self,text="Shiny OFF",value="0",variable=variable,style="Toolbutton")
        self.on.grid(row=0,column=0,sticky="ew",padx=(0,2))
        self.off.grid(row=0,column=1,sticky="ew",padx=(2,0))
        self.state_text=tk.StringVar(self)
        self.state_label=ttk.Label(self,textvariable=self.state_text,wraplength=360,justify="left")
        self.state_label.grid(row=1,column=0,columnspan=2,sticky="w",pady=(4,0))
        style=ttk.Style(self);p=design_palette(self)
        style.configure("ShinyOn.TLabel",foreground=p["success"],font=("Segoe UI",10,"bold"))
        style.configure("ShinyOff.TLabel",foreground=p["muted"],font=("Segoe UI",10,"bold"))
        self._trace=variable.trace_add("write",self.refresh)
        self.bind("<Destroy>",self.cleanup,add="+")
        self.refresh()
    def refresh(self,*_):
        enabled=self.variable.get()=="1"
        self.state_text.set(shiny_requirement_text(self.variable.get()))
        self.state_label.configure(style="ShinyOn.TLabel" if enabled else "ShinyOff.TLabel")
    def cleanup(self,event):
        if event.widget is self:
            self.variable.trace_remove("write",self._trace)

# Presets change search depth only; competitive targets remain untouched.
SEARCH_LIMIT_PRESETS={
    "Quick": (65536,8192,65536),
    "Extended": (1048576,65536,131072),
    "Deep": (8388608,524288,DEEP_STARTER_HORIZON),
    "Maximum": (MAX_WILD_HORIZON,MAX_WILD_ATTEMPTS,MAX_STARTER_HORIZON),
}

def search_limit_preset(name,mode):
    horizon,attempts,starter_horizon=SEARCH_LIMIT_PRESETS[name]
    return {"horizon":str(horizon if mode=="wild" else starter_horizon),"attempts":str(attempts),"replay":""}

def migrate_search_limits(settings,previous_mode=None):
    """Translate recognizable named presets across encounter modes and old builds.
    Preserve manually entered valid limits; never migrate an authorized queue job.
    """
    mode=settings["mode"]
    other=previous_mode or ("wild" if mode=="starter" else "starter")
    if other==mode:return {}
    # Match both fields, so arbitrary manual frame limits are not mistaken for presets.
    pair=(str(settings.get("horizon","")),str(settings.get("attempts","")))
    if not str(settings.get("replay","")).strip():
        for name in SEARCH_LIMIT_PRESETS:
            source=search_limit_preset(name,other)
            if pair==(source["horizon"],source["attempts"]):
                return search_limit_preset(name,mode)
        if mode=="starter" and previous_mode is None:
            for name,old_horizon in (("Deep","262144"),("Deep","536870912"),("Maximum","524288")):
                target=search_limit_preset(name,mode)
                if pair==(old_horizon,target["attempts"]):return target
        if mode=="wild" and other=="starter" and pair==("536870912","524288"):
            return search_limit_preset("Deep",mode)
    if previous_mode is not None:
        try:
            if int(pair[0])>(MAX_STARTER_HORIZON if mode=="starter" else MAX_WILD_HORIZON):
                return search_limit_preset("Maximum",mode)
        except ValueError:pass
    return {}

def recommended_starter_limits(settings,quality):
    """Applying a shiny starter recommendation raises depth, never lowers it."""
    if settings["mode"]!="starter" or settings["shiny_only"]!="1" or quality=="Relaxed":return {}
    recommended=search_limit_preset("Deep" if quality=="Balanced" else "Maximum","starter")
    try:
        if int(settings["horizon"])>=int(recommended["horizon"]):return {}
    except ValueError:pass
    return recommended

def effective_hunt_settings(settings,ui_mode,automatic=False):
    """Easy manual hunts use clean defaults, but never rewrite advanced or queued settings."""
    if ui_mode!="Easy" or automatic:return settings.copy()
    return {**settings,**search_limit_preset("Quick",settings["mode"]),
            "nature":"Any","minimum":"0,0,0,0,0,0","maximum":"31,31,31,31,31,31",
            "min_total":"0","gender":"Any","ability":"Any","axis":"0","workers":"0","balanced":True}

class HuntSections:
    """One shared set of settings; only active section widgets are mapped."""
    ROWS={"Hunt":frozenset((*range(1,12),20)),
          "Advanced":frozenset(range(12,19)),
          "Team":frozenset((19,))}
    EASY_ROWS=frozenset((1,2,3,10,11,20))
    def __init__(self,form,scroll,selected,ui_mode=None):
        self.form=form;self.scroll=scroll;self.selected=selected;self.ui_mode=ui_mode
        self.widgets=tuple((w,int(w.grid_info()["row"])) for w in form.grid_slaves())
        self.current=None
    def show(self,*_):
        mode=self.ui_mode.get() if self.ui_mode is not None else "Advanced"
        page=self.selected.get()
        key=(mode,page)
        if key==self.current:return
        allowed=self.EASY_ROWS if mode=="Easy" else self.ROWS[page]
        for widget,row in self.widgets:
            if row==0 or row in allowed:
                if not widget.winfo_manager():widget.grid()
            elif widget.winfo_manager():widget.grid_remove()
        self.current=key
        self.scroll.yview_moveto(0)

def supported_hunt_modes(rom_path):
    """Exact ROM bytes, not filename or game title, decide routing."""
    try:
        return rom_hunt_modes(Path(rom_path).read_bytes())
    except (OSError,TypeError,ValueError):pass
    return ()

def cloud_hunt_block_reason(profile_path):
    """Normal cloud sync runs at open/close, never during a local hunt.
    A pending restore/import/trade is different: resolve it before hunting.
    """
    from cloud_save import load_settings, IMPORT_PENDING
    path=Path(profile_path)
    settings=load_settings(path)
    if settings["restore_once"] or (path/IMPORT_PENDING).exists():
        return "A cloud restore is pending. Resolve or cancel it in Profile > Cloud saves before hunting."
    if (path/".celio-pending.json").exists():
        return "A Celio trade is pending. Finish or resolve it before hunting."
    if os.environ.get("PUGN_ISOLATED_PREVIEW") and (settings["auto_upload"] or settings["auto_download"]):
        return "Isolated previews require local test profiles with cloud synchronization disabled."
    return None

def calibration_retry_args(args,summary,returncode,retried,output):
    """One alternative movement axis on the same isolated checkpoint, never bypass calibration."""
    if (retried or returncode!=2 or summary.strip()!="WILD_TARGET_SUMMARY status=SKIPPED reason=calibration_gate"
        or "--wild-direct" not in args or "--wild-axis" not in args or "--target-output-dir" not in args):
        return None
    retry=list(args)
    i=retry.index("--wild-axis")+1
    if retry[i] not in ("0","1"):return None
    retry[i]="1" if retry[i]=="0" else "0"
    retry[retry.index("--target-output-dir")+1]=str(output)
    return retry

def route_direct_authorized(session,job_id,preset,profile,emulator,map_key):
    from intelligent_hunt import direct_route_eligible
    return bool(session is not None and session.get("direct") is True
                and job_id is not None and session.get("order",[None])[:1]==[job_id]
                and session.get("profile") is profile and session.get("emulator") is emulator
                and session.get("map")==map_key and session.get("presets",{}).get(job_id)==preset
                and direct_route_eligible(preset))

def open_dialog(parent, preset=None, automatic=False, queue_job=None, queue_run=None):
    from modules.context import context
    from modules.memory import GameState, get_game_state
    from modules.modes import get_bot_listeners
    from modules.runtime import get_base_path
    from turbo_worker import ACTIVE
    if ACTIVE or context.bot_mode != "Manual" or not context.profile or not context.emulator:
        messagebox.showinfo("Intelligent hunt","Use a single local profile in Manual mode.",parent=parent)
        return
    supported=supported_hunt_modes(context.profile.rom.file)
    if not supported:
        messagebox.showinfo("Intelligent hunt","This ROM is not supported by the intelligent engine yet. Use Hunting > Legacy hunting and tools.",parent=parent)
        return
    try:
        block=cloud_hunt_block_reason(context.profile.path)
    except (OSError,ValueError,RuntimeError) as e:
        block="Cloud settings could not be checked: "+str(e)
    if block:
        messagebox.showinfo("Intelligent hunt",block,parent=parent)
        return
    gui = context.gui
    if getattr(gui,"_intelligent_hunt_active",False):
        return
    emulator, profile = context.emulator, context.profile
    old_inputs = gui.inputs_enabled
    gui._intelligent_hunt_active = True
    gui.inputs_enabled = False
    process = None
    log = None
    win = None
    repeat_authorized = bool(automatic)
    from intelligent_hunt import HuntQueue
    queue=HuntQueue(profile.path)
    queue_started=False
    queue_handed_off=False
    queue_deferred=False
    special_requested=False
    route_direct=bool(queue_run is not None and queue_run.get("direct") is True)
    try:
        from responsive_ui import workspace_page,show_workspace_page,InlinePage,attach_scroll
        rom_checksum=crc32(Path(profile.rom.file).read_bytes())
        game_name="LeafGreen" if rom_checksum==LEAFGREEN else "FireRed"
        win=workspace_page(parent,f"Intelligent Hunt — {game_name}")
        from hunt_workspace import HuntWorkspace,hunt_page_width,describe_hunt
        if isinstance(win,InlinePage):win.page_width_policy=hunt_page_width
        touch_styles(win)
        style=ttk.Style(win)
        bg=style.lookup("TFrame","background") or "#f0f0f0"
        fg=style.lookup("TLabel","foreground") or "#202020"
        win.configure(background=bg)
        style.configure("Intelligent.TLabel",background=bg,foreground=fg,font=("Segoe UI",11))
        style.configure("Intelligent.TCheckbutton",background=bg,foreground=fg,font=("Segoe UI",11),padding=(3,5))
        style.configure("HuntField.TLabel",background=bg,foreground=fg,font=("Segoe UI",11,"bold"))
        style.configure("HuntTarget.TLabel",background=bg,foreground=fg,font=("Segoe UI",19,"bold"))
        style.configure("HuntWarning.TLabel",background=bg,foreground=design_palette(win)["warning"],font=("Segoe UI",11,"bold"))
        style.configure("Hunt.Primary.TButton",padding=(14,12),font=("Segoe UI",12,"bold"))
        win.columnconfigure(0,weight=1)
        win.rowconfigure(1,weight=1)
        header=ttk.Frame(win,padding=(12,8,12,3));header.grid(row=0,column=0,sticky="ew")
        ttk.Label(header,text="Intelligent Hunt",style="Title.TLabel").pack(anchor="w")
        if rom_checksum==LEAFGREEN:
            ttk.Label(header,text="LeafGreen v1.1 · Development compatibility preview",style="Muted.TLabel",wraplength=480).pack(anchor="w")
        mode_hint=tk.StringVar(win)
        ttk.Label(header,textvariable=mode_hint,style="Muted.TLabel",wraplength=480).pack(anchor="w",pady=(2,6))
        ui_mode=ui_mode_variable(win)
        header_actions=ttk.Frame(header);header_actions.pack(fill="x",pady=(2,6))
        mode_control=UIModeControl(header_actions)
        mode_control.grid(row=0,column=0,sticky="w",padx=(0,10))
        from touch_ui import keyboard_button
        keyboard=keyboard_button(header_actions)
        if keyboard is not None:keyboard.grid(row=1,column=0,sticky="w",pady=3)
        if route_direct:
            ttk.Label(header,text="Route Direct RNG · shiny target · independently verified",style="Section.TLabel",wraplength=480).pack(anchor="w")
        if not automatic and queue_job is None:
            def open_special():
                nonlocal special_requested
                if process is not None and process.poll() is None:return
                special_requested=True;win.destroy()
            special_button=ttk.Button(header_actions,text="Fishing / static / gifts / eggs…",command=open_special,style="Touch.TButton")
            special_button.grid(row=0,column=1,sticky="w",padx=2)
            def fit_header(event):
                narrow=event.width<mode_control.winfo_reqwidth()+special_button.winfo_reqwidth()+22
                special_button.grid_configure(row=(2 if keyboard is not None else 1) if narrow else 0,column=0 if narrow else 1,pady=(3,0) if narrow else 0)
            header_actions.bind("<Configure>",fit_header)
        navigation=ttk.Frame(header);navigation.pack(fill="x")
        section=tk.StringVar(win,value="Hunt")
        for i,(key,label) in enumerate((("Hunt","Hunt settings"),("Advanced","Advanced limits"),("Team","Competitive team"))):
            navigation.columnconfigure(i,weight=1)
            ttk.Radiobutton(navigation,text=label,value=key,variable=section,style="Toolbutton").grid(row=0,column=i,sticky="ew",padx=2)
        viewport=ttk.Frame(win)
        viewport.grid(row=1,column=0,sticky="nsew")
        viewport.columnconfigure(0,weight=1)
        viewport.rowconfigure(0,weight=1)
        scroll=tk.Canvas(viewport,bg=bg,highlightthickness=0,width=600,height=530)
        scroll.grid(row=0,column=0,sticky="nsew")
        scrollbar=ttk.Scrollbar(viewport,orient="vertical",command=scroll.yview,style="Touch.Vertical.TScrollbar")
        scrollbar.grid(row=0,column=1,sticky="ns")
        scroll.configure(yscrollcommand=scrollbar.set)
        workspace=HuntWorkspace(scroll)
        form=workspace.form
        form.columnconfigure(1,weight=1)
        embedded=scroll.create_window(0,0,window=workspace,anchor="nw")
        last_width=[None]
        def fit_form(e):
            if last_width[0]!=e.width:
                last_width[0]=e.width
                scroll.itemconfigure(embedded,width=e.width)
                workspace.resize(e.width)
        scroll.bind("<Configure>",fit_form)
 
        from modules.pokemon import get_species_by_national_dex
        from turbo_common import atomic_json, collection_ids
        values = {}
        preset_path=profile.path/'intelligent-preset.json'
        if preset is None:
            try:preset=json.loads(preset_path.read_text(encoding='utf-8'))
            except (OSError,ValueError):preset={}
        if not isinstance(preset,dict):preset={}
        if preset.get("mode","wild") not in supported:
            if automatic:raise ValueError("Repeat encounter mode is not supported by this ROM.")
            preset={**preset,"mode":supported[0],"auto_catch":False,"repeat":"1"}
        by_name={}
        by_index={}
        for dex in range(1,387):
            try:
                s=get_species_by_national_dex(dex)
                if 1<=s.index<=411 and s.national_dex_number==dex:
                    by_name[s.name.casefold()]=s
                    by_index[s.index]=s
            except (IndexError,KeyError):pass
        route_label,route_ids=current_land_route() if "wild" in supported else ("Starter mode",None)
        route_only=tk.BooleanVar(win,value=True)
        route_info=tk.StringVar(win,value="")
        species_names=route_species_names(by_index,route_ids,preset.get("mode",supported[0]))
        species_widget=None
        ability_widget=None
        defaults = [
            ("mode","Encounter mode",supported[0]),
            ("shiny_only","Shiny requirement","1"),
            ("nature","Nature","Any"),
            ("iv_panel","IV ranges (0–31)",""),
            ("species","Target Pokémon","Any"),
            ("min_total","Minimum total IVs","0"),
            ("gender","Wild gender","Any"),
            ("ability","Wild ability","Any"),
            ("axis","Direction (0 horizontal / 1 vertical)","0"),
            ("horizon","Maximum idle frames (wild: 67,108,864; starter: 4,294,000,000)","65536"),
            ("attempts","Maximum wild attempts (4,194,304)","8192"),
            ("workers","Worker cap (0 = auto)","0"),
            ("replay","Known wild delay (optional)",""),
        ]
        ttk.Label(form,style="Section.TLabel",text="Hunt setup · Game paused",wraplength=480).grid(row=0,column=0,columnspan=2,padx=8,pady=(6,14),sticky="w")
        row_by_key={"mode":1,"species":2,"shiny_only":3,"nature":5,"iv_panel":6,
                    "min_total":7,"gender":8,"ability":9,"axis":12,"horizon":13,
                    "attempts":14,"workers":15,"replay":16}
        for key,label,default in defaults:
            row=row_by_key[key]
            ttk.Label(form,style="HuntField.TLabel",text=label,wraplength=190,justify="left").grid(row=row,column=0,padx=8,pady=8,sticky="nw" if key=="iv_panel" else "w")
            if key=="iv_panel":
                lo=ivs(str(preset.get("minimum","0,0,0,0,0,0")))
                hi=ivs(str(preset.get("maximum","31,31,31,31,31,31")))
                if any(a>b for a,b in zip(lo,hi)):raise ValueError("Saved IV range is invalid.")
                values["minimum"]=tk.StringVar(win,value=",".join(map(str,lo)))
                values["maximum"]=tk.StringVar(win,value=",".join(map(str,hi)))
                panel=ttk.Frame(form)
                panel.grid(row=row,column=1,padx=8,pady=3,sticky="ew")
                panel.columnconfigure(1,weight=1)
                ranges=[]
                def sync_ivs():
                    set_if_changed(values["minimum"],",".join(str(r.lo) for r in ranges))
                    set_if_changed(values["maximum"],",".join(str(r.hi) for r in ranges))
                for i,stat in enumerate(IV_LABELS):
                    ttk.Label(panel,text=stat,style="Intelligent.TLabel").grid(row=i,column=0,sticky="w",padx=(0,6))
                    r=IVRange(panel,lo[i],hi[i],sync_ivs,bg,fg)
                    ranges.append(r)
                    r.grid(row=i,column=1,sticky="ew")
                def reset_ivs():
                    for r in ranges:r.set_range(0,31,notify=False)
                    sync_ivs()
                ttk.Button(panel,text="Reset IVs",command=reset_ivs).grid(row=6,column=1,sticky="e",pady=2)
                continue
            var=tk.StringVar(win,value=str(preset.get(key,default)));values[key]=var
            if key=="shiny_only":
                ShinyRequirement(form,var).grid(row=row,column=1,padx=8,pady=8,sticky="ew")
                continue
            if key=="nature":
                if var.get() not in NATURE_CHOICES:raise ValueError("Saved nature is invalid.")
                nature_box=ttk.Frame(form)
                nature_box.grid(row=row,column=1,padx=8,sticky="ew")
                nature_box.columnconfigure(1,weight=1)
                effect=tk.StringVar(win,value=nature_effect(var.get()))
                def change_nature(step):
                    nv=values["nature"]
                    nv.set(cycle_nature(nv.get(),step))
                    effect.set(nature_effect(nv.get()))
                ttk.Button(nature_box,text="‹",width=3,command=lambda:change_nature(-1)).grid(row=0,column=0,sticky="ns")
                name_label=ttk.Label(nature_box,textvariable=var,anchor="center",style="Intelligent.TLabel",takefocus=True)
                name_label.grid(row=0,column=1,sticky="ew",padx=6)
                name_label.bind("<Left>",lambda e:change_nature(-1))
                name_label.bind("<Right>",lambda e:change_nature(1))
                ttk.Button(nature_box,text="›",width=3,command=lambda:change_nature(1)).grid(row=0,column=2,sticky="ns")
                ttk.Label(nature_box,textvariable=effect,anchor="center",style="Intelligent.TLabel").grid(row=1,column=0,columnspan=3,sticky="ew")
                continue
            if key=="species":
                species_box=ttk.Frame(form)
                species_box.grid(row=row,column=1,padx=8,sticky="ew")
                species_box.columnconfigure(0,weight=1)
                route_checkbox=ttk.Checkbutton(species_box,text="Current route only",variable=route_only,
                                style="Intelligent.TCheckbutton")
                route_checkbox.grid(row=0,column=0,sticky="w")
                species_widget=SpeciesAutocomplete(species_box,var,species_names,bg,fg)
                species_widget.grid(row=1,column=0,sticky="ew")
                ttk.Label(species_box,textvariable=route_info,wraplength=350,justify="left",
                          style="Intelligent.TLabel").grid(row=2,column=0,sticky="w",pady=(2,0))
            elif key=="ability":
                ability_widget=ttk.Combobox(form,textvariable=var,values=("Any",),state="readonly",width=22)
                ability_widget.grid(row=row,column=1,padx=8,sticky="ew")
            elif key=="attempts":
                limit_box=ttk.Frame(form)
                limit_box.grid(row=row,column=1,padx=8,sticky="ew")
                limit_box.columnconfigure(0,weight=1)
                ttk.Entry(limit_box,textvariable=var,width=14).grid(row=0,column=0,sticky="ew")
                def max_search():
                    if values["mode"].get()!="wild":
                        messagebox.showinfo("Maximum search","This extended limit is for wild hunts.",parent=win)
                        return
                    values["attempts"].set(str(MAX_WILD_ATTEMPTS))
                    values["horizon"].set(str(MAX_WILD_HORIZON))
                ttk.Button(limit_box,text="Max search",command=max_search).grid(row=0,column=1,padx=(6,0))
            elif key in ("mode","gender"):
                choices={"mode":supported,"gender":("Any","Male","Female","Genderless")}[key]
                ttk.Combobox(form,textvariable=var,values=choices,state="readonly",width=22).grid(row=row,column=1,padx=8,sticky="ew")
            else:
                ttk.Entry(form,textvariable=var,width=24).grid(row=row,column=1,padx=8,sticky="ew")
        def refresh_abilities(*_):
            try:sp=resolve_species(values["species"].get(),by_name,by_index)
            except ValueError:sp=None
            choices=species_abilities(sp) if values["mode"].get()=="wild" else ("Any",)
            state="readonly" if len(choices)>1 else "disabled"
            if tuple(ability_widget.cget("values"))!=choices or str(ability_widget.cget("state"))!=state:
                ability_widget.configure(values=choices,state=state)
            current=values["ability"].get()
            canonical=next((name for name in choices if name.casefold()==current.strip().casefold()),"Any")
            if current!=canonical:values["ability"].set(canonical)
        values["species"].trace_add("write",refresh_abilities)
        values["mode"].trace_add("write",refresh_abilities)
        refresh_abilities()
        def update_route_note(*_):
            if values["mode"].get()=="starter":
                route_info.set("Choose the starter matching the in-game Yes confirmation, or Any. The engine checks the chosen species before searching.");return
            if route_ids is None:
                route_info.set(f"{route_label}: encounter data could not be read. Showing all species; verify availability manually.");return
            count=sum(i in by_index for i in route_ids)
            scope="Local species" if route_only.get() else "All species (planning)"
            note=f"{route_label} | {count} land species | {scope}"
            try:chosen=resolve_species(values["species"].get(),by_name,by_index)
            except ValueError:chosen=None
            if not route_ids:note+=". No land encounters here."
            elif chosen is not None and chosen.index not in route_ids:
                note+=f". {chosen.name} unavailable here; move before hunting."
            set_if_changed(route_info,note)
        def refresh_route_choices(*_):
            mode=values["mode"].get()
            if mode=="starter":route_checkbox.grid_remove()
            else:route_checkbox.grid()
            species_widget.set_names(route_species_names(by_index,route_ids,mode,route_only.get()))
            update_route_note()
        values["mode"].trace_add("write",refresh_route_choices)
        route_only.trace_add("write",refresh_route_choices)
        values["species"].trace_add("write",update_route_note)
        refresh_route_choices()
        from intelligent_hunt import competitive_preset,save_species_preset,load_species_preset,_ROLE_PRIORITIES
        custom_path=profile.path/"competitive-species-presets.json"
        competitive_panel=ttk.Labelframe(form,text="Competitive species presets (Gen III)")
        competitive_panel.grid(row=4,column=0,columnspan=2,sticky="ew",padx=8,pady=6)
        competitive_panel.columnconfigure(1,weight=1)
        role_var=tk.StringVar(win,value="Recommended")
        quality_var=tk.StringVar(win,value="Balanced")
        preset_info=tk.StringVar(win,value="Choose a species and apply a build. Shiny starter recommendations also raise the search depth; you can edit limits afterward.")
        ttk.Label(competitive_panel,text="Role").grid(row=0,column=0,sticky="w",padx=4)
        ttk.Combobox(competitive_panel,textvariable=role_var,values=("Recommended",*tuple(_ROLE_PRIORITIES)),state="readonly").grid(row=0,column=1,sticky="ew",padx=4)
        ttk.Label(competitive_panel,text="IV strictness").grid(row=1,column=0,sticky="w",padx=4)
        ttk.Combobox(competitive_panel,textvariable=quality_var,values=("Relaxed","Balanced","Strict"),state="readonly").grid(row=1,column=1,sticky="ew",padx=4)
        def preset_species():
            if process is not None and process.poll() is None or queue_job is not None:raise ValueError("Close the active hunt before editing presets.")
            sp=resolve_species(values["species"].get(),by_name,by_index)
            if sp is None:raise ValueError("Choose a specific Pokémon first.")
            if values["mode"].get()=="starter" and sp.index not in STARTER_SPECIES:
                raise ValueError("Choose Bulbasaur, Charmander or Squirtle.")
            return sp
        def fill_preset(p):
            lo,hi=ivs(p["minimum"]),ivs(p["maximum"])
            values["nature"].set(p["nature"]);effect.set(nature_effect(p["nature"]))
            for r,a,b in zip(ranges,lo,hi):r.set_range(a,b,notify=False)
            sync_ivs()
            values["min_total"].set(p["min_total"])
            for k in ("ability","gender"):values[k].set("Any" if values["mode"].get()=="starter" else p[k])
        def apply_competitive():
            sp=preset_species()
            p=competitive_preset(sp,by_index,role_var.get(),quality_var.get())
            fill_preset(p)
            limits=recommended_starter_limits({k:v.get() for k,v in values.items()},quality_var.get())
            for key,val in limits.items():values[key].set(val)
            if limits:preset_label.set(f"Starter recommendation: {int(limits['horizon']):,} frames")
            preset_info.set(f"{sp.name}: {p['role']} — {p['nature']}. Based on {p['target']} ({p['source']} suggestion). Edit any slider or field."+(
                f" Starter search: {int(values['horizon'].get()):,} frames." if limits else ""))
        def save_custom():
            sp=preset_species()
            save_species_preset(custom_path,sp,{k:v.get() for k,v in values.items()})
            preset_info.set(f"Saved your competitive settings for {sp.name}.")
        def apply_custom():
            sp=preset_species();p=load_species_preset(custom_path,sp)
            if p is None:raise ValueError("No custom preset saved for this Pokémon yet.")
            fill_preset(p);preset_info.set(f"Loaded your saved settings for {sp.name}.")
        def preset_action(fn):
            try:fn()
            except (OSError,ValueError,KeyError,TypeError) as e:messagebox.showerror("Competitive preset",str(e),parent=win)
        preset_buttons=ttk.Frame(competitive_panel);preset_buttons.grid(row=2,column=0,columnspan=2,sticky="w",padx=4)
        for label,fn in (("Apply recommended",apply_competitive),("Save my build",save_custom),("Load my build",apply_custom)):
            ttk.Button(preset_buttons,text=label,style="Primary.TButton" if label=="Apply recommended" else "TButton",command=lambda f=fn:preset_action(f)).pack(side="left",padx=2,pady=4)
        ttk.Label(competitive_panel,textvariable=preset_info,style="Muted.TLabel",wraplength=460,justify="left").grid(row=3,column=0,columnspan=2,sticky="w",padx=4,pady=3)
        balanced=tk.BooleanVar(win,value=bool(preset.get("balanced",True)))
        auto_catch=tk.BooleanVar(win,value=bool(preset.get("auto_catch",False)))
        repeat=tk.StringVar(win,value=str(preset.get("repeat","1")))
        limit_presets=ttk.Labelframe(form,text="Search presets")
        limit_presets.grid(row=18,column=0,columnspan=2,sticky="ew",padx=8,pady=6)
        preset_label=tk.StringVar(win,value="Starter shiny hunts: Deep for Balanced IVs; Maximum for Strict IVs. Longer native replays may take substantial time.")
        def apply_limits(name):
            for key,val in search_limit_preset(name,values["mode"].get()).items():values[key].set(val)
            preset_label.set(f"{name}: {int(values['horizon'].get()):,} frames"+(
                f" · {int(values['attempts'].get()):,} attempts" if values["mode"].get()=="wild" else " · starter search"+({"Deep":" · Balanced IVs recommended","Maximum":" · Strict IVs recommended"}.get(name,""))))
        for i,name in enumerate(SEARCH_LIMIT_PRESETS):
            limit_presets.columnconfigure(i%2,weight=1)
            ttk.Button(limit_presets,text=name,command=lambda n=name:apply_limits(n)).grid(row=i//2,column=i%2,sticky="ew",padx=3,pady=3)
        ttk.Label(limit_presets,textvariable=preset_label,wraplength=460,justify="left",style="Muted.TLabel").grid(row=2,column=0,columnspan=2,sticky="w",padx=4,pady=3)
        last_encounter_mode=values["mode"].get()
        def refresh_limit_mode(*_):
            nonlocal last_encounter_mode
            current=values["mode"].get()
            if current==last_encounter_mode:return
            previous=last_encounter_mode;last_encounter_mode=current
            if automatic:return
            migrated=migrate_search_limits({k:v.get() for k,v in values.items()},previous)
            for key,val in migrated.items():values[key].set(val)
            if current=="starter":values["replay"].set("")
            preset_label.set(f"{current.title()} search: {values['horizon'].get()} frames. Choose a preset to adjust.")
        if not automatic:
            migrated=migrate_search_limits({k:v.get() for k,v in values.items()})
            for key,val in migrated.items():values[key].set(val)
            if migrated:preset_label.set(f"Restored {values['mode'].get()} search: {int(values['horizon'].get()):,} frames.")
        values["mode"].trace_add("write",refresh_limit_mode)
        performance=ttk.Frame(form)
        performance.grid(row=17,column=0,columnspan=2,sticky="ew",padx=8)
        bundled_checker=(Path(get_base_path())/"intelligent_engine"/"PugN.PKHeXCheck.exe").is_file()
        direct_rng=tk.BooleanVar(win,value=bundled_checker and not automatic and queue_job is None and direct_preference(profile.path,"manual"))
        if not automatic and queue_job is None:
            direct_panel=ttk.Frame(form)
            direct_panel.grid(row=20,column=0,columnspan=2,sticky="ew",padx=8,pady=(4,8))
            def remember_direct():
                try:save_direct_preference(profile.path,"manual",direct_rng.get())
                except OSError as e:messagebox.showwarning("Direct RNG preference","Preference applies to this hunt only; could not save: "+str(e),parent=win)
            ttk.Checkbutton(direct_panel,text="Direct RNG (shiny — experimental)",style="Intelligent.TCheckbutton",
                            variable=direct_rng,command=remember_direct,state="normal" if bundled_checker else "disabled").pack(anchor="w")
            ttk.Label(direct_panel,text="Single shiny target only. Other searches use natural hunting. PKHeX verification and approval required." if bundled_checker else "Direct RNG unavailable: independent checker missing.",
                      style="Muted.TLabel",wraplength=300,justify="left").pack(anchor="w")
        ttk.Checkbutton(performance,style="Intelligent.TCheckbutton",text="Balanced CPU usage (wild)",variable=balanced).pack(anchor="w")
        presets=ttk.Frame(performance);presets.pack(anchor="w",pady=2)
        def performance_preset(cap,is_balanced):
            values["workers"].set(str(cap));balanced.set(is_balanced)
        for label,cap,is_balanced in (("Maximum",0,False),("Balanced",0,True),("Low power",2,True)):
            ttk.Button(presets,text=label,command=lambda c=cap,b=is_balanced:performance_preset(c,b)).pack(side="left",padx=(0,5))
        catch_control=ttk.Checkbutton(form,style="Intelligent.TCheckbutton",text="Auto load, catch and save (wild; balls only)",variable=auto_catch)
        catch_control.grid(row=10,column=0,columnspan=2,sticky="w",padx=8,pady=(12,4))
        ttk.Label(form,style="HuntField.TLabel",text="Maximum captures (1–10)",wraplength=190).grid(row=11,column=0,sticky="w",padx=8,pady=8)
        repeat_control=ttk.Entry(form,textvariable=repeat,width=8)
        repeat_control.grid(row=11,column=1,sticky="w",padx=8)
        def sync_starter_controls(*_):
            starter=values["mode"].get()=="starter"
            catch_control.configure(state="disabled" if starter else "normal")
            repeat_control.configure(state="disabled" if starter else "normal")
            if starter:
                auto_catch.set(False);repeat.set("1")
                values["gender"].set("Any");values["ability"].set("Any")
                try:sp=resolve_species(values["species"].get(),by_name,by_index)
                except ValueError:sp=None;values["species"].set("Any")
                if sp is not None and sp.index not in STARTER_SPECIES:values["species"].set("Any")
                try:
                    if int(values["horizon"].get())>MAX_STARTER_HORIZON:values["horizon"].set(str(MAX_STARTER_HORIZON))
                except ValueError:pass
        values["mode"].trace_add("write",sync_starter_controls)
        sync_starter_controls()
        def direct_for(settings):
            return route_direct or manual_direct_active(direct_rng.get(),settings,
                checker_available=bundled_checker,automatic=automatic,queued=queue_job is not None)
        def queue_idle():
            if queue_job is not None or (process is not None and process.poll() is None):
                raise ValueError("Finish or close this hunt before editing the queue.")
        def validated_queue_preset(p):
            p=p.copy()
            if p["mode"]!="wild":raise ValueError("Starter hunts are one-time selections and cannot be added to the wild competitive queue.")
            if "wild" not in supported:raise ValueError("Wild intelligent hunting is not supported for this ROM.")
            sp=resolve_species(p["species"],by_name,by_index)
            p["species"]=sp.name if sp is not None else "Any"
            # Reuse normal command validation before storing the profile.
            choices=species_abilities(sp)
            if p["ability"] not in choices:raise ValueError("Invalid ability.")
            slots=[i for i,a in enumerate(sp.abilities) if a.name==p["ability"]] if sp and p["ability"]!="Any" else []
            slot=str(slots[0]) if len(slots)==1 and len(sp.abilities)>1 else "2"
            command("engine","rom","source","out",p["mode"],nature=str(NATURES.index(p["nature"])),
                minimum=p["minimum"],maximum=p["maximum"],horizon=p["horizon"],attempts=p["attempts"],
                species=str(sp.index if sp else 0),axis=p["axis"],workers=p["workers"],balanced=p["balanced"],
                replay=p["replay"],min_total=p["min_total"],gender=str(("Any","Male","Female","Genderless").index(p["gender"])),
                gender_ratio=str(sp.gender_ratio if sp else 255),ability_slot=slot,shiny_only=p["shiny_only"])
            return p
        def add_queue():
            try:
                queue_idle()
                p=validated_queue_preset(settings_snapshot())
                if p["species"]=="Any":raise ValueError("Select a specific competitive Pokémon.")
                p["auto_catch"]=True
                queue.add(p)
                status.set(f"Added {p['species']} to Competitive queue. Run it below the main game screen.")
                parent.event_generate("<<CompetitiveQueueChanged>>")
            except (OSError,ValueError,KeyError,TypeError) as e:
                messagebox.showerror("Competitive queue",str(e),parent=win)
        from intelligent_hunt import CompetitiveTeam
        team=CompetitiveTeam(profile.path)
        team_panel=ttk.Labelframe(form,text="Competitive team — six acquisition slots")
        team_panel.grid(row=19,column=0,columnspan=2,sticky="ew",padx=8,pady=6)
        team_panel.columnconfigure(0,weight=1)
        team_list=tk.Listbox(team_panel,height=6,exportselection=False)
        listbox_design(team_list)
        team_list.grid(row=0,column=0,sticky="ew",padx=4,pady=4)
        team_status=tk.StringVar(win,value="Select a species, apply a competitive preset, edit it, then save to a team slot.")
        def team_refresh():
            selected=team_list.curselection()
            team_list.delete(0,"end")
            for i,p in enumerate(team.read(),1):
                label=f"{p['species']} | {p['nature']} | {p['minimum']} | "+("Shiny ON" if p["shiny_only"]=="1" else "Shiny OFF") if p else "Empty"
                team_list.insert("end",f"{i}. {label}")
            team_list.selection_set(selected[0] if selected else 0)
        def team_index():
            selected=team_list.curselection()
            if not selected:raise ValueError("Select a team slot.")
            return selected[0]
        def team_save():
            i=team_index();p=validated_queue_preset(settings_snapshot())
            team.set(i,p);team_status.set(f"Saved {p['species']} in slot {i+1}.")
        def team_load():
            p=team.read()[team_index()]
            if p is None:raise ValueError("That slot is empty.")
            p=validated_queue_preset(p)
            values["mode"].set(p["mode"]);values["species"].set(p["species"])
            fill_preset(p)
            for k in ("shiny_only","axis","horizon","attempts","workers","replay"):values[k].set(p[k])
            balanced.set(p["balanced"]);auto_catch.set(True);repeat.set("1")
            team_status.set("Loaded slot into hunt filters; edit and save it again if desired.")
            section.set("Hunt")
        def team_enqueue():
            if not messagebox.askyesno("Queue six team members","Append all six saved builds to the hunt queue? This captures the specified wild forms, not evolutions, EV training or moves. Move to the correct habitat manually when a target is unavailable.",parent=win):return
            team.enqueue(queue,validated_queue_preset)
            parent.event_generate("<<CompetitiveQueueChanged>>")
            team_status.set("Six team jobs added atomically. Use Run queue below the main game screen.")
        def team_action(fn):
            try:queue_idle();fn();team_refresh()
            except (OSError,ValueError,KeyError,TypeError) as e:messagebox.showerror("Competitive team",str(e),parent=win)
        team_buttons=ttk.Frame(team_panel);team_buttons.grid(row=1,column=0,sticky="w",padx=4)
        for label,fn in (("Save to slot",team_save),("Load / edit",team_load),("Clear slot",lambda:team.set(team_index(),None)),("Queue all six",team_enqueue)):
            ttk.Button(team_buttons,text=label,command=lambda f=fn:team_action(f)).pack(side="left",padx=2,pady=3)
        ttk.Label(team_panel,textvariable=team_status,wraplength=500).grid(row=2,column=0,sticky="w",padx=4,pady=4)
        try:team_refresh()
        except (OSError,ValueError,KeyError,TypeError) as e:team_status.set("Team unavailable: "+str(e))
        sections=HuntSections(form,scroll,section,ui_mode)
        overview={k:tk.StringVar(win) for k in ("target","settings","location","species","warning","plan")}
        workspace.label(overview["target"],"HuntTarget.TLabel",pady=(0,12))
        workspace.label(overview["settings"],"Intelligent.TLabel",pady=(0,14))
        ttk.Separator(workspace.summary).grid(column=0,sticky="ew",pady=(0,12))
        workspace.label(overview["location"],"Section.TLabel")
        workspace.label(overview["species"],"Intelligent.TLabel",pady=(0,14))
        workspace.label(overview["warning"],"HuntWarning.TLabel",pady=(0,14))
        ttk.Separator(workspace.summary).grid(column=0,sticky="ew",pady=(0,12))
        ttk.Label(workspace.summary,text="What happens next?",style="Section.TLabel").grid(column=0,sticky="w",pady=(0,6))
        workspace.label(overview["plan"],"Intelligent.TLabel")
        local_names=route_species_names(by_index,route_ids,"wild",True)[1:] if route_ids is not None else ()
        starter_names=route_species_names(by_index,None,"starter")[1:]
        def update_overview(*_):
            mode=values["mode"].get()
            target=values["species"].get()
            try:
                chosen=resolve_species(target,by_name,by_index);valid=True
            except ValueError:
                chosen=None;valid=False
            effective_mode="Advanced" if automatic else ui_mode.get()
            effective=effective_hunt_settings({**{k:v.get() for k,v in values.items()},"auto_catch":auto_catch.get(),"repeat":repeat.get()},effective_mode,automatic)
            active_direct=direct_for(effective)
            info=describe_hunt(mode,target,route_label,route_ids,chosen.index if chosen else None,valid,
                values["shiny_only"].get()=="1",auto_catch.get(),repeat.get(),route_only.get(),effective_mode,
                direct=active_direct)
            set_if_changed(overview["target"],info["target"])
            set_if_changed(overview["settings"],"\n".join((info["encounter"]+" · "+info["shiny"],info["capture"],"Captures: "+info["count"],"Search: "+info["search"])))
            set_if_changed(overview["location"],info["location"]+" · "+info["scope"])
            if mode=="starter":species_text=", ".join(starter_names)
            elif route_ids is None:species_text="Land encounter list unavailable."
            else:
                names=local_names
                species_text=(f"{len(names)} land species: "+", ".join(names[:10])+ (f" + {len(names)-10} more" if len(names)>10 else "")) if names else "No land Pokémon available."
            set_if_changed(overview["species"],species_text)
            set_if_changed(overview["warning"],info["warning"])
            set_if_changed(overview["plan"],("Direct RNG active. " if active_direct else "Natural search. ")+info["plan"]+"\nSettings shown here are for your next search.")
        for var in (values["mode"],values["species"],values["shiny_only"],auto_catch,repeat,route_only,direct_rng,values["replay"]):
            var.trace_add("write",update_overview)
        update_overview()
        def switch_section(*_):
            species_widget.hide()
            sections.show()
        def switch_mode(*_):
            if ui_mode.get()=="Easy":
                mode_hint.set("Choose a Pokémon and start hunting." if not automatic else "Running a saved hunt.")
                navigation.pack_forget()
                section.set("Hunt")
            else:
                mode_hint.set("Customize your target, search limits, and competitive team.")
                if not navigation.winfo_manager():navigation.pack(fill="x")
            switch_section()
            update_overview()
        section.trace_add("write",switch_section)
        mode_trace=ui_mode.trace_add("write",switch_mode)
        def remove_mode_trace(event):
            if event.widget is win:ui_mode.trace_remove("write",mode_trace)
        win.bind("<Destroy>",remove_mode_trace,add="+")
        switch_mode()
        footer=ttk.Frame(win,padding=(8,3))
        footer.grid(row=2,column=0,sticky="ew")
        ttk.Separator(footer).grid(row=0,column=0,sticky="ew")
        footer.columnconfigure(0,weight=1)
        status=tk.StringVar(win,value="Choose Start. Original game and battery save are not modified by searching.")
        status_label=ttk.Label(footer,style="Intelligent.TLabel",textvariable=status,wraplength=550)
        status_label.grid(row=2,column=0,padx=4,pady=4,sticky="ew")
        def fit_status(event):
            width=max(100,event.width-24)
            if int(status_label.cget("wraplength"))!=width:status_label.configure(wraplength=width)
        footer.bind("<Configure>",fit_status)
        dashboard=tk.StringVar(win,value="Ready")
        metrics_panel=ttk.Frame(footer);metrics_panel.grid(row=1,column=0,sticky="ew",padx=4)
        metrics_panel.grid_remove()
        metrics_panel.columnconfigure(0,weight=1)
        active_requirement=tk.StringVar(win,value="")
        ttk.Label(metrics_panel,style="Section.TLabel",textvariable=active_requirement,wraplength=600).grid(row=0,column=0,sticky="w")
        ttk.Label(metrics_panel,style="Intelligent.TLabel",textvariable=dashboard,wraplength=600).grid(row=1,column=0,sticky="w")
        progress_value=tk.DoubleVar(win,value=0)
        ttk.Progressbar(metrics_panel,maximum=100,variable=progress_value).grid(row=2,column=0,sticky="ew",pady=(4,2))
        metrics_text=tk.StringVar(win,value="Idle frames: — | Native attempts: —")
        ttk.Label(metrics_panel,style="Intelligent.TLabel",textvariable=metrics_text,wraplength=600).grid(row=3,column=0,sticky="w")
        detail_text=tk.StringVar(win,value="")
        detail_visible=tk.BooleanVar(win,value=False)
        detail=ttk.Label(metrics_panel,style="Intelligent.TLabel",textvariable=detail_text,wraplength=600)
        def toggle_details():
            if detail_visible.get() and ui_mode.get()=="Advanced":detail.grid(row=5,column=0,sticky="w")
            else:detail.grid_remove()
        diagnostics=ttk.Checkbutton(metrics_panel,text="Advanced diagnostics",variable=detail_visible,command=toggle_details)
        def refresh_diagnostics(*_):
            if ui_mode.get()=="Advanced":diagnostics.grid(row=4,column=0,sticky="w")
            else:diagnostics.grid_remove()
            toggle_details()
        diagnostics_trace=ui_mode.trace_add("write",refresh_diagnostics)
        def remove_diagnostics_trace(event):
            if event.widget is win:ui_mode.trace_remove("write",diagnostics_trace)
        win.bind("<Destroy>",remove_diagnostics_trace,add="+")
        refresh_diagnostics()
        result={}
        def raw_settings_snapshot():
            return {**{k:v.get() for k,v in values.items()},"balanced":balanced.get(),"auto_catch":auto_catch.get(),"repeat":repeat.get()}
        def settings_snapshot():
            return effective_hunt_settings(raw_settings_snapshot(),ui_mode.get(),automatic)
        def save_preset():
            atomic_json(preset_path,raw_settings_snapshot())
            status.set("Local hunt preset saved.")
        def close():
            if process is not None and process.poll() is None:
                process.terminate()
            win.destroy()
        def poll():
            nonlocal queue_deferred,process,log
            if process is None or not win.winfo_exists():return
            if process.poll() is None:
                try:
                    lines=result["log_cursor"].read(result["log"])
                    if lines:
                        result["last_line"]=lines[-1]
                        set_if_changed(detail_text,lines[-1][:350])
                    for line in lines:
                        if line.startswith("WILD_POOL_SELECTED"):result["pool_line"]=line
                        if line.startswith("WILD_SEARCH_PROGRESS"):
                            result["progress"]=line
                            m=search_metrics(line,int(result["settings"]["horizon"]),int(result["settings"]["attempts"]))
                            if m is not None:result["metrics"]=m
                        if line.startswith("WILD_LONG_REPLAY_PROGRESS"):result["replay_line"]=line
                    last_line=result.get("last_line","")
                    if last_line.startswith("TARGET_PROGRESS"):
                        fields=dict(part.split("=",1) for part in last_line.split() if "=" in part)
                        done=int(fields["idle_frames"]);total=int(fields["requested"]);seconds=float(fields.get("seconds","0"))
                        phase=fields.get("phase","execute")
                        rate=done/seconds if seconds>0 else 0
                        set_if_changed(status,"Verifying exact starter — "+("second replay" if phase=="replay" else "first execution")+".")
                        set_if_changed(progress_value,(50 if phase=="replay" else 0)+50*done/max(1,total))
                        set_if_changed(metrics_text,f"{done:,} / {total:,} frames | {rate:,.0f} FPS | Current pass ETA: {duration_text((total-done)/rate if rate else None)}")
                    elif last_line.startswith(("TARGET_PLAN","EXACT_COST_ESTIMATE","EXECUTION_MODE_TRIAL")):
                        set_if_changed(status,"Exact starter prediction and native verification preparation.")
                    elif last_line.startswith(("WILD_TARGET_CANDIDATE","WILD_TARGET_TRACE","WILD_LONG_REPLAY_PROGRESS","WILD_VERIFY_TIMING","TARGET_RELOAD")):
                        set_if_changed(status,"Verifying candidate with native replay; no capture until verification succeeds.")
                    elif "metrics" in result:set_if_changed(status,"Searching for a qualifying encounter. Stops at first verified match.")
                    else:set_if_changed(status,"Preparing search: calibration, indexing and worker selection.")
                    now=time.monotonic()
                    if now>=result.get("next_meter",0):
                        result["next_meter"]=now+1.0
                        try:
                            meter=result.get("meter")
                            if meter is not None:
                                cpu=meter.cpu_percent(None)/max(1,os.cpu_count() or 1)
                                result["usage"]=f" | CPU {cpu:.0f}% of host | {meter.memory_info().rss/1048576:.0f} MiB"
                        except Exception:pass
                    set_if_changed(dashboard,f"Elapsed {duration_text(now-result['started'])}"+result.get("usage",""))
                    m=result.get("metrics")
                    if m:
                        set_if_changed(progress_value,m["percent"])
                        set_if_changed(metrics_text,f"{m['rate']:,.0f} idle FPS | {m['delay']:,} frames ({m['percent']:.2f}%) | {m['attempts']:,} attempts ({m['attempt_percent']:.2f}%)\n"
                            f"Eligible {m['eligible']:,} | Rejected {m['filtered']:,} | Queued {m['queued']:,} | {m['mode']}\n"
                            f"Frame ceiling ETA: {duration_text(m['eta'])} (not catch ETA)"+
                            (f" | Next indexed window: {m['next_gap']:,} RNG draws away" if m["next_gap"] is not None else ""))
                except OSError: pass
                win.after(250,poll)
                return
            log.close()
            dashboard.set(f"Finished in {time.monotonic()-result['started']:.1f}s")
            tail=result["log"].read_text(encoding="utf-8",errors="replace").splitlines()
            summary=next((line for line in reversed(tail) if line.startswith(("WILD_TARGET_SUMMARY","TARGET_SUMMARY","FAILED:"))),"No native summary.")
            if "reason=starter_species_mismatch" in summary:
                run.configure(state="normal")
                status.set("The chosen starter does not match the in-game confirmation. Select the matching starter and try again. Original game unchanged.")
                return
            if "reason=no_exact_starter_in_window" in summary:
                fields=dict(part.split("=",1) for part in summary.split() if "=" in part)
                horizon=int(fields.get("horizon",result["settings"]["horizon"]))
                next_delay=fields.get("next_modeled_delay","none")
                if next_delay.isdigit():
                    delay=int(next_delay)
                    hint=(f"Next modeled exact match at {delay:,} frames (unverified). "+
                          ("Choose a larger limit in Advanced limits and retry." if delay<=MAX_STARTER_HORIZON else "Beyond the supported maximum; try Relaxed IVs or a later in-game checkpoint."))
                else:
                    cycle=next((line for line in reversed(tail) if line.startswith("CYCLE_SUMMARY ")), "")
                    cycle_fields=dict(part.split("=",1) for part in cycle.split() if "=" in part)
                    if cycle_fields.get("exact_profile_matches")=="0":
                        hint="No exact shiny with these IVs and nature exists in the full Method 1 RNG cycle for this trainer ID. A larger limit cannot fix this."
                    else:
                        hint="No later exact match in the RNG model; inspect diagnostics or try a different checkpoint."
                run.configure(state="normal")
                status.set(f"No exact shiny starter within {horizon:,} frames. {hint} Original game unchanged.")
                return
            if "reason=direct_control_failed" in summary:
                run.configure(state="normal")
                status.set("Experimental Direct RNG control failed. Original game unchanged. Disable Direct RNG to use natural hunting.")
                return
            if "reason=calibration_gate" in summary:
                # A previous capture may leave the player near a grass edge or
                # facing an unsuitable movement path. Retry only the other axis,
                # using the identical backed-up source and exact target filters.
                out=result["out"].parent/"target-alternate-axis"
                retry=calibration_retry_args(result["args"],summary,process.returncode,result.get("calibration_retried",False),out) if route_direct else None
                if retry is not None and not (result["out"]/"verification.txt").exists():
                    try:
                        cfg=result["settings"]
                        if (context.profile is not profile or context.emulator is not emulator
                            or context.bot_mode!="Manual" or emulator.get_frame_count()!=result["frame"]
                            or bytes(emulator.get_save_state())!=result["source"]
                            or not route_direct_authorized(queue_run,queue_job,cfg,profile,emulator,route_context()[2])):
                            raise ValueError("Checkpoint or route authorization changed.")
                        from trade_save_guard import ensure_no_trade
                        ensure_no_trade()
                        if cloud_hunt_block_reason(profile.path):raise ValueError("Cloud save guard blocked retry.")
                        original_log=result["log"]
                        retry_log=original_log.parent/"hunt-alternate-axis.log"
                        if out.exists() or retry_log.exists():raise ValueError("Retry evidence already exists.")
                        log=open(retry_log,"xb")
                        try:
                            process=subprocess.Popen(retry,stdout=log,stderr=subprocess.STDOUT,cwd=Path(retry[0]).parent,
                                                     creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
                        except Exception:
                            log.close()
                            raise
                        for key in ("last_line","pool_line","progress","metrics","replay_line","meter","usage","next_meter"):
                            result.pop(key,None)
                        result.update(args=retry,out=out,log=retry_log,log_cursor=HuntLogCursor(),calibration_retried=True)
                        progress_value.set(0)
                        metrics_text.set("Retrying native calibration on alternate movement axis.")
                        status.set("First calibration failed. Retrying safely from the same checkpoint; original game unchanged.")
                        win.after(250,poll)
                        return
                    except Exception as exc:
                        status.set("Calibration retry stopped: "+str(exc)+". Original game unchanged.")
                        return
                status.set(("Both movement axes failed calibration. " if result.get("calibration_retried") else "Calibration could not be verified. ")+"No game changes or capture attempted. Close, move to open grass, save, and retry after reviewing the queue. Logs: "+str(result["log"].parent))
                return
            if process.returncode!=0:
                run.configure(state="normal")
                status.set(f"Hunt stopped (exit {process.returncode}). {summary}. Original game unchanged. Log: {result['log']}")
                return
            if not (result["out"]/"verification.txt").is_file():
                from intelligent_hunt import search_exhausted
                if queue_run is not None and search_exhausted(summary,process.returncode,direct=route_direct):
                    try:
                        queue.transition(queue_job,"pending","Search limit: "+summary[:300])
                        queue_deferred=True
                        queue_run["deferred"].append(result["settings"]["species"])
                        win.destroy()
                    except (OSError,ValueError) as e:
                        status.set("Queue stopped: "+str(e))
                    return
                run.configure(state="normal")
                status.set(f"No verified target in this search. {summary}. Original game unchanged.")
                return
            try:
                data,report=verify_result(result["source"],result["rom_crc"],result["out"],result["mode"],result["args"])
                checked=False
                if result["pkhex"].is_file() or "--starter-direct" in result["args"] or "--wild-direct" in result["args"]:
                    from intelligent_hunt import verify_pkhex
                    verify_pkhex(result["pkhex"],result["out"],report)
                    checked=True
                if ("--starter-direct" in result["args"] or "--wild-direct" in result["args"]) and (not checked or report.get("acquisition")!="direct_rng"):
                    raise ValueError("Direct RNG target lacks independent verification.")
            except (OSError,ValueError,KeyError) as e:
                run.configure(state="normal")
                status.set(f"No verified exact target exported. Original game unchanged. {e}. Log: {result['log']}")
                return
            result.update(data=data,report=report,pkhex_verified=checked)
            status.set(("PKHeX verified · " if checked else "")+("Direct RNG (manipulated). " if report.get("acquisition")=="direct_rng" else "")+
                       f"{NATURES[int(report['nature'])]} nature · IV total {report['iv_total']}. "+
                       ("Automatically loading approved target." if result["auto_apply"] else "Not caught yet. Close keeps the exported checkpoint."))
            dashboard.set(f"Finished in {time.monotonic()-result['started']:.1f}s")
            if result["auto_apply"]:apply()
            else:show_verified_action()
        def show_verified_action():
            report=result["report"]
            species=by_index.get(int(report["species"]))
            name=species.name if species is not None else "Pokémon"
            metrics_panel.grid_remove()
            buttons.grid_remove()
            save_button.pack_forget()
            verified_action.present(*verified_action_copy(report,result["mode"],result["settings"]["auto_catch"],name))
        def start():
            nonlocal process,log,repeat_authorized,queue_started
            try:
                if queue_job is not None and queue_started:raise ValueError("Close this queue job and review its journal before retrying.")
                block=cloud_hunt_block_reason(profile.path)
                if block:raise ValueError(block)
                mode=values["mode"].get()
                if mode not in supported:raise ValueError("Encounter mode is not supported by this ROM.")
                if mode=="wild":
                    if get_game_state()!=GameState.OVERWORLD:
                        raise ValueError("Wild hunting requires normal overworld grass or a cave with land encounters.")
                    # Re-read at the point of launch. Never silently change a
                    # saved, team or queued species to Any when changing maps.
                    wanted=resolve_species(values["species"].get(),by_name,by_index)
                    location,available=current_land_route()
                    validate_route_target(wanted,location,available)
                emulator.clear_autosave_inputs()
                source=bytes(emulator.get_save_state())
                rom=Path(profile.rom.file).resolve()
                rom_crc=check_source(rom.read_bytes(),source,mode)
                name=engine_name(source)
                exe=Path(get_base_path())/"intelligent_engine"/name
                if not exe.is_file():
                    if queue_job is not None:raise ValueError("Matching native engine is missing; queue stopped.")
                    chosen=filedialog.askopenfilename(parent=win,title=f"Choose trusted B62 {name}",filetypes=[("Matching PugN engine",name)])
                    if not chosen:return
                    exe=Path(chosen)
                if exe.name.lower()!=name.lower() or not exe.is_file():
                    raise ValueError(f"Select the matching native engine: {name}")
                metrics_panel.grid()
                result.clear()
                active_requirement.set("Requested: "+shiny_requirement_text(values["shiny_only"].get()))
                progress_value.set(0)
                metrics_text.set("Idle frames: — | Native attempts: —")
                detail_text.set("")
                dashboard.set("Preparing search")
                verified_action.hide()
                root=profile.path/"intelligent_hunts"
                root.mkdir(exist_ok=True)
                folder=Path(tempfile.mkdtemp(prefix="hunt-",dir=root))
                backup=folder/"source.ss0";backup.write_bytes(source)
                # Preserve a separate battery snapshot, without changing the live save.
                (folder/"source.sav").write_bytes(emulator.read_save_data())
                out=folder/"target"
                opts={k:v for k,v in settings_snapshot().items() if k not in ("mode","nature","ability","gender","species","balanced","auto_catch","repeat")}
                wanted=values["species"].get().strip()
                sp=resolve_species(wanted,by_name,by_index)
                if sp is not None and mode=="starter" and sp.index not in STARTER_SPECIES:raise ValueError("Choose Bulbasaur, Charmander, Squirtle or Any.")
                canonical=sp.name if sp is not None else "Any"
                if values["species"].get()!=canonical:values["species"].set(canonical)
                species_widget.hide()
                opts["species"]=str(sp.index if sp else 0)
                cfg=settings_snapshot()
                direct=direct_for(cfg)
                authorized=route_direct and route_direct_authorized(queue_run,queue_job,cfg,profile,emulator,route_context()[2])
                if route_direct and (not authorized or cfg!=preset):raise ValueError("Route Direct RNG authorization or approved settings changed.")
                pkhex=exe.parent/"PugN.PKHeXCheck.exe"
                if os.environ.get("PUGN_ISOLATED_PREVIEW")=="1" and not pkhex.is_file():raise ValueError("Independent PKHeX companion missing from preview.")
                if direct:
                    validate_direct_request(mode,shiny_only=cfg["shiny_only"],auto_catch=cfg["auto_catch"],
                                            automatic=automatic,queued=queue_job is not None,replay=opts["replay"],
                                            checker_available=pkhex.is_file(),count=int(repeat.get()),route_authorized=authorized)
                    if not authorized and not messagebox.askyesno("Experimental Direct RNG",
                        "This changes RNG in an isolated emulator copy; it is not natural acquisition. The result will be checked by PKHeX before loading. "+
                        ("If you approve automatic capture next, the bot will load, catch and save one verified wild target." if cfg["auto_catch"] else "The result requires manual loading.")+
                        " Continue?",parent=win):return
                opts["gender"]="0" if mode=="starter" else str(("Any","Male","Female","Genderless").index(cfg["gender"]))
                opts["gender_ratio"]=str(sp.gender_ratio if sp else 255)
                ability="Any" if mode=="starter" else cfg["ability"].strip()
                opts["ability_slot"]="2"
                if ability.lower() not in ("any",""):
                    if sp is None or mode!="wild":raise ValueError("Choose a wild species before filtering ability.")
                    slots=[i for i,a in enumerate(sp.abilities) if a.name.casefold()==ability.casefold()]
                    if not slots:raise ValueError("Ability does not belong to selected species.")
                    if len(sp.abilities)>1 and len(slots)==1:opts["ability_slot"]=str(slots[0])
                count=int(repeat.get())
                if not 1<=count<=10:raise ValueError("Maximum captures must be 1-10.")
                if repeat_authorized and not auto_catch.get():raise ValueError("Repeat session requires automatic capture.")
                if count>1 and (not auto_catch.get() or mode!="wild" or opts["replay"].strip()):raise ValueError("Repeat requires automatic wild capture and no fixed replay delay.")
                if auto_catch.get():
                    if mode!="wild":raise ValueError("Automatic catching is wild only.")
                    try:collection_ids((folder/"source.sav").read_bytes())
                    except ValueError as e:raise ValueError("Save normally in-game before automatic capture: "+str(e)) from e
                    if direct:
                        saved=(folder/"source.sav").read_bytes()
                        if saved!=(profile.path/"current_save.sav").read_bytes():
                            raise ValueError("Save normally in-game and wait for flash and disk to match before automatic Direct RNG capture.")
                        if route_direct:
                            from trade_save_guard import ensure_no_trade
                            from modules.modes.competitive_encounters import live_ids
                            ensure_no_trade()
                            saved_ids=collection_ids(saved)[1]
                            if live_ids()!=saved_ids:raise ValueError("Save normally first: live collection differs from battery save.")
                            # Avoid reusing the same personality ID in later route jobs.
                            opts["excluded_pids"]=tuple(int.from_bytes(bytes.fromhex(identity)[:4],"little") for identity in saved_ids)
                    from modules.items import get_item_bag
                    if not any(b.item.index!=1 for b in get_item_bag().poke_balls):raise ValueError("No usable balls; save and restock normally before automatic capture.")
                if mode=="wild" and (int(opts["attempts"])>8192 or int(opts["horizon"])>131072):
                    # Do not launch an extended hunt with an older native executable.
                    check=subprocess.run([str(exe.resolve()),"--wild-limits-check","--wild-attempts",opts["attempts"],"--wild-horizon",opts["horizon"]],
                                         stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=15,
                                         creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
                    if check.returncode!=0 or b"status=PASS" not in check.stdout:
                        raise ValueError("Extended hunt requires the updated B68 native engine.")
                    if not direct and not automatic and not messagebox.askyesno("Extended wild search",
                        "These limits can allow a hunt to run for hours or longer. It still stops when a verified match is found. Cancel / Close stops the search. Continue?",parent=win):
                        return
                if mode=="starter" and int(opts["horizon"])>262144:
                    check=subprocess.run([str(exe.resolve()),"--starter-limits-check","--target-horizon",opts["horizon"]],
                                         stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=15,
                                         creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
                    expected=f"STARTER_LIMITS_CHECK horizon={int(opts['horizon'])} status=PASS".encode()
                    if check.returncode!=0 or expected not in check.stdout:
                        raise ValueError("Extended starter search requires the updated B80 RC5 or newer native engine.")
                    if int(opts["horizon"])>524288 and not direct and not automatic and not messagebox.askyesno("Extended starter search",
                        "The engine predicts the earliest exact shiny match without replaying every candidate. Native verification still has to execute and repeat the actual delay, which can take hours or days. Exact shiny IVs and nature may not exist for this trainer ID. No filters will be relaxed. Cancel / Close stops the search. Continue?",parent=win):
                        return
                from turbo_common import managed_worker_cap
                requested=int(opts["workers"])
                effective=managed_worker_cap(requested)
                opts["workers"]=str(effective)
                args=command(exe.resolve(),rom,backup.resolve(),out.resolve(),mode,
                             nature=str(NATURES.index(cfg["nature"])),balanced=cfg["balanced"],direct=direct,**opts)
                # Only the first scheduled retry of an already approved session
                # inherits authorization; a changed configuration or a manual
                # retry must obtain fresh consent before any automatic load.
                inherited=(not direct or authorized) and repeat_authorized and cfg==preset and cfg["auto_catch"]
                repeat_authorized=False
                approved=False
                if cfg["auto_catch"]:
                    approved=inherited or messagebox.askyesno(
                        "Start automatic Direct RNG capture" if direct else "Start automatic hunting",
                        ("RNG manipulation, not natural acquisition. " if direct else "")+
                        f"Automatically load verified matching encounters, catch using Poké Balls, and save normally in-game?\n\n"
                        f"Maximum captures this session: {count}. Each capture must pass save verification before another hunt starts. "
                        "Original checkpoints are backed up. Cancel / Close stops the search.",
                        parent=win)
                    if not approved:
                        status.set("Automatic hunt cancelled. Original game unchanged.")
                        return
                if queue_job is not None:
                    if cfg!=preset or not approved or count!=1:raise ValueError("Queued settings changed; close and edit the queue.")
                    queue.begin(queue_job,folder,route_order=queue_run["order"] if queue_run is not None else None)
                    queue_started=True
                result.update(source=source,rom_crc=rom_crc,mode=mode,args=args,out=out,pkhex=pkhex,log=folder/"hunt.log",log_cursor=HuntLogCursor(),frame=emulator.get_frame_count(),started=time.monotonic(),settings=cfg,count=count,auto_apply=approved)
                log=open(result["log"],"wb")
                process=subprocess.Popen(args,stdout=log,stderr=subprocess.STDOUT,cwd=exe.parent,
                                         creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
                try:
                    import psutil
                    result["meter"]=psutil.Process(process.pid)
                    result["meter"].cpu_percent(None)
                except Exception:pass
                active_requirement.set("Started hunt: "+shiny_requirement_text(cfg["shiny_only"])+(f" | Starter limit: {int(opts['horizon']):,} frames" if mode=="starter" and ui_mode.get()=="Advanced" else ""))
                run.configure(state="disabled")
                status.set(f"Searching using {name}. Worker cap: {effective or 'automatic'}. Cancel stops the search." + (" Direct RNG (manipulated)." if direct else ""))
                win.after(250,poll)
            except Exception as e:
                if log and not log.closed:log.close()
                messagebox.showerror("Intelligent hunt",str(e),parent=win)
        def apply():
            nonlocal queue_handed_off
            if "data" not in result or result.get("applying"):return
            result["applying"]=True
            verified_action.busy()
            try:
                if context.emulator is not emulator or context.profile is not profile or context.bot_mode!="Manual" or emulator.get_frame_count()!=result["frame"] or bytes(emulator.get_save_state())!=result["source"]:
                    raise ValueError("The active checkpoint changed. Load the exported result manually instead.")
                block=cloud_hunt_block_reason(profile.path)
                if block:raise ValueError(block)
                cfg=result["settings"]
                capture=cfg["auto_catch"]
                direct_target="--wild-direct" in result["args"] or "--starter-direct" in result["args"]
                if direct_target and (not result.get("pkhex_verified") or result["report"].get("acquisition")!="direct_rng"):
                    raise ValueError("Direct RNG target lacks independent verification.")
                if direct_target and capture:
                    validate_direct_request(result["mode"],shiny_only=cfg["shiny_only"],auto_catch=True,
                                            automatic=automatic,queued=queue_job is not None,replay=cfg["replay"],
                                            checker_available=result.get("pkhex_verified",False),count=result["count"],
                                            route_authorized=route_direct and route_direct_authorized(queue_run,queue_job,cfg,profile,emulator,route_context()[2]))
                if not result.get("auto_apply",False) and not messagebox.askyesno("Load verified target","Load the verified target? "+("Auto capture will throw balls, save in-game, and repeat up to the selected count only after save verification." if capture else "Manual play only; original checkpoint backed up."),parent=win):
                    return
                session=None
                if capture:
                    report=result["report"]
                    identity=report_identity(report,require_shiny=cfg["shiny_only"]=="1")
                    before=(result["out"].parent/"source.sav").read_bytes()
                    collection_ids(before)
                    if before!=emulator.read_save_data():raise ValueError("Battery save changed during search.")
                    if direct_target and before!=(profile.path/"current_save.sav").read_bytes():
                        raise ValueError("On-disk battery save changed during Direct RNG search.")
                    session={"acquisition":report.get("acquisition","natural"),"identity":identity,"shiny":report["shiny"]=="1","species":int(report["species"]),"before":before,"folder":result["out"].parent,"deadline_wall":time.monotonic()+600,"remaining":result["count"]}
                    if route_direct:
                        from trade_save_guard import ensure_no_trade
                        from modules.modes.competitive_encounters import live_ids
                        ensure_no_trade()
                        saved_ids=collection_ids(before)[1]
                        if live_ids()!=saved_ids:
                            raise ValueError("Route Direct RNG live collection differs from the saved baseline; save normally and retry.")
                        if saved_ids[identity]:
                            raise ValueError("Route Direct RNG target identity already exists in the collection; retry with PID exclusions.")
                        session["verify_saved_pkhex"]=True
                    if queue_job is not None:
                        session["queue_finish"]=lambda:queue.transition(queue_job,"done","Verified caught and saved"+(" · Direct RNG" if route_direct else ""))
                        session["queue_interrupt"]=lambda reason:queue.transition(queue_job,"interrupted",reason)
                        def next_queued():
                            if queue_run is not None:
                                queue_run["caught"].append(cfg["species"])
                                continue_route_run(parent,queue,queue_run)
                            else:
                                j=queue.next()
                                if j and j["state"]=="pending":
                                    open_dialog(parent,j["preset"],automatic=True,queue_job=j["id"])
                        session["again"]=next_queued
                    elif result["count"]>1:
                        next_cfg={**cfg,"repeat":str(result["count"]-1)}
                        session["again"]=lambda:open_dialog(parent,next_cfg,automatic=True)
                if not emulator.load_save_state(result["data"]):
                    if not emulator.load_save_state(result["source"]):
                        raise RuntimeError("Target and rollback failed. Original backup is preserved; restore it before continuing.")
                    raise ValueError("The live emulator rejected the target. Original checkpoint restored.")
                emulator.clear_autosave_inputs()
                context.frame=0
                if context.state_cache is not None:context.state_cache.reset()
                context.controller_stack=[]
                context.bot_listeners=get_bot_listeners(context.rom)
                if session is not None:
                    from modules.modes.intelligent_capture import MODE, record
                    context._intelligent_capture=session
                    record(session,'TARGET_LOADED')
                    context.bot_mode=MODE
                    queue_handed_off=queue_job is not None
                    context.message="Verified target loaded — automatic ball-only capture active."
                else:context.message="Verified target loaded — continue manually and save normally when ready."
                win.destroy()
            except Exception as e:
                result["auto_apply"]=False
                try:
                    with (result["out"].parent/"apply.log").open("a",encoding="utf-8") as f:
                        f.write(f"LOAD_TARGET_FAILED {type(e).__name__}: {e}\n")
                except OSError:pass
                status.set("Automatic/manual load stopped: "+str(e))
                messagebox.showerror("Intelligent hunt",str(e),parent=win)
            finally:
                result["applying"]=False
                if win.winfo_exists() and not result.get("auto_apply",False):
                    show_verified_action()
        buttons=ttk.Frame(footer);buttons.grid(row=3,column=0,pady=(4,2),sticky="ew")
        run=ttk.Button(buttons,text="Start hunt",style="Hunt.Primary.TButton",command=start);run.pack(side="left",padx=3,fill="x",expand=True)
        queue_button=ttk.Button(buttons,text="Add to competitive queue",style="Touch.TButton",command=add_queue)
        queue_button.pack(side="left",padx=3,fill="x",expand=True)
        def sync_queue_button(*_):
            queue_button.configure(state="disabled" if values["mode"].get()=="starter" else "normal")
        values["mode"].trace_add("write",sync_queue_button)
        sync_queue_button()
        secondary=ttk.Frame(footer);secondary.grid(row=4,column=0,pady=(0,3))
        verified_action=VerifiedResultAction(footer,apply)
        verified_action.grid(row=3,column=0,sticky="ew",pady=(2,3))
        verified_action.hide()
        save_button=ttk.Button(secondary,text="Save preset",command=save_preset)
        save_button.pack(side="left",padx=3)
        ttk.Button(secondary,text="Cancel / Close",command=close).pack(side="left",padx=3)
        win.protocol("WM_DELETE_WINDOW",close)
        win.update_idletasks()
        show_workspace_page(win,parent,(1200,800),minimum=(520,340))
        win.update_idletasks()
        if isinstance(win,InlinePage):
            attach_scroll(scroll,workspace)
        else:
            attach_hunt_wheel(scroll,workspace)
        if automatic:win.after(100,start)
        parent.wait_window(win)
    finally:
        if process is not None and process.poll() is None:
            process.terminate()
            try:process.wait(timeout=3)
            except subprocess.TimeoutExpired:process.kill();process.wait()
        if log and not log.closed:log.close()
        if queue_started and not queue_handed_off and not queue_deferred:
            try:queue.transition(queue_job,"interrupted","Search ended without a verified saved capture")
            except (OSError,ValueError) as e:context.message="Queue journal needs review: "+str(e)
        gui.inputs_enabled=old_inputs
        gui._intelligent_hunt_active=False
        if queue_deferred and queue_run is not None:
            from modules.main import work_queue
            work_queue.put_nowait(lambda:continue_route_run(parent,queue,queue_run))
        try:parent.event_generate("<<CompetitiveQueueChanged>>")
        except tk.TclError:pass
    if special_requested:
        from modules.gui.special_hunt import open_dialog as other_encounters
        other_encounters(parent)


def route_display_key():
    """Cheap display-only identity. Launch still uses an uncached route snapshot."""
    from modules.context import context
    from modules.memory import GameState,get_game_state
    from modules.player import get_player_avatar
    state=get_game_state()
    if state!=GameState.OVERWORLD:return (id(context.emulator),state,None)
    return (id(context.emulator),state,tuple(get_player_avatar().map_group_and_number))

class QueueDisplayCache:
    def __init__(self):
        self.file_key=None;self.jobs=None;self.route_key=None;self.route=None
    def read(self,queue,force=False):
        try:
            st=queue.path.stat()
            key=(st.st_mtime_ns,st.st_size,st.st_ino)
        except FileNotFoundError:key=("missing",)
        if force or self.jobs is None or key!=self.file_key:
            self.jobs=queue.read();self.file_key=key
        return self.jobs
    def location(self,force=False):
        key=route_display_key()
        if force or self.route is None or key!=self.route_key or self.route[1] is None:
            self.route=route_context();self.route_key=key
        return self.route

def route_context():
    """Snapshot names and map identity for the queue manager."""
    from modules.memory import GameState,get_game_state
    from modules.pokemon import get_species_by_national_dex
    from modules.player import get_player_avatar
    label,ids=current_land_route()
    if ids is None or get_game_state()!=GameState.OVERWORLD:return label,None,None,{}
    by_index={}
    for dex in range(1,387):
        try:
            sp=get_species_by_national_dex(dex)
            if sp.national_dex_number==dex and 1<=sp.index<=411:by_index[sp.index]=sp
        except (IndexError,KeyError):pass
    key=tuple(get_player_avatar().map_group_and_number)
    # Missing species metadata must not silently classify a target as absent.
    if not ids.issubset(by_index):return label,None,key,by_index
    return label,{by_index[i].name for i in ids},key,by_index

def continue_route_run(parent,queue,session):
    from modules.context import context
    from intelligent_hunt import route_queue_rows,direct_route_eligible
    if context.profile is not session["profile"] or context.emulator is not session["emulator"] or context.bot_mode!="Manual":
        context.message="Competitive queue stopped: profile or mode changed.";return
    try:
        label,names,key,_=route_context()
        if names is None or key!=session["map"]:
            context.message="Competitive queue stopped: location changed or unavailable.";return
        jobs=queue.read()
        if any(j["state"] in ("running","interrupted") for j in jobs):
            context.message="Competitive queue stopped: review interrupted job.";return
        ready={j["id"] for j,status in route_queue_rows(jobs,names) if status.startswith("Ready")}
        while session["remaining"]:
            job_id=session["remaining"].pop(0)
            if job_id not in ready:continue
            j=next(j for j in jobs if j["id"]==job_id)
            # Only still-approved, unmodified presets may start automatically.
            if j["preset"]!=session["presets"][job_id] or (session.get("direct") and not direct_route_eligible(j["preset"])):
                context.message="Competitive queue stopped: queued settings changed.";return
            session["order"]=[job_id]+[i for i in session["remaining"] if i in ready]
            open_dialog(parent,j["preset"],automatic=True,queue_job=job_id,queue_run=session)
            return
        context.message=f"Route queue finished: {len(session['caught'])} caught and saved, {len(session['deferred'])} search limits reached, {session['skipped']} other-route entries retained."+ (f" {session.get('ineligible',0)} non-eligible jobs retained (Direct RNG)." if session.get("direct") else "")
        parent.event_generate("<<CompetitiveQueueChanged>>")
    except (OSError,ValueError,KeyError,RuntimeError) as e:
        context.message="Competitive queue stopped: "+str(e)

class CompetitiveQueuePanel(ttk.Labelframe):
    """Persistent inline queue under the emulator controls; no extra modal to manage it."""
    def __init__(self,parent,window):
        super().__init__(parent,text="Competitive queue")
        from modules.context import context
        from intelligent_hunt import HuntQueue
        self.window=window;self.queue=HuntQueue(context.profile.path)
        self.rows=[];self.last_render=None
        self.cache=QueueDisplayCache()
        from modules.runtime import get_base_path
        self._direct_profile=context.profile.path
        self._direct_checker=(Path(get_base_path())/"intelligent_engine"/"PugN.PKHeXCheck.exe").is_file()
        self.direct_route=tk.BooleanVar(self,value=self._direct_checker and direct_preference(self._direct_profile,"route"))
        self.columnconfigure(0,weight=1)
        self.info=tk.StringVar(self,value="Reading current route…")
        title_label=ttk.Label(self,textvariable=self.info,style="Section.TLabel",wraplength=530)
        title_label.grid(row=0,column=0,columnspan=2,sticky="w",padx=4)
        self.list=tk.Listbox(self,height=5,exportselection=False)
        self.palette=listbox_design(self.list)
        self.list.grid(row=1,column=0,sticky="ew",padx=(4,0),pady=2)
        bar=ttk.Scrollbar(self,orient="vertical",command=self.list.yview);bar.grid(row=1,column=1,sticky="ns",padx=(0,4))
        self.list.configure(yscrollcommand=bar.set)
        self.detail=tk.StringVar(self,value="Select an entry to see its settings.")
        detail_label=ttk.Label(self,textvariable=self.detail,style="Muted.TLabel",wraplength=480)
        detail_label.grid(row=2,column=0,columnspan=2,sticky="w",padx=4)
        self.list.bind("<<ListboxSelect>>",lambda e:self.show_detail())
        from touch_ui import attach_list_pan
        attach_list_pan(self.list)
        buttons=ttk.Frame(self);buttons.grid(row=3,column=0,columnspan=2,sticky="ew",padx=4)
        queue_buttons=[]
        for i,(text,fn) in enumerate((("Run queue",self.run),("Remove",self.remove),("Retry",self.retry),("Clear caught",self.clear),("Search this route",self.sweep))):
            style="Primary.TButton" if i==0 else "Danger.TButton" if i==1 else "Touch.TButton"
            button=ttk.Button(buttons,text=text,style=style,command=lambda f=fn:self.action(f))
            queue_buttons.append(button)
        from handheld_ui import queue_button_columns
        current_columns=[None]
        def fit_buttons(event=None):
            required=4*max(b.winfo_reqwidth()+4 for b in queue_buttons[:4])
            cols=queue_button_columns(buttons.winfo_width(),required)
            if current_columns[0]==cols:return
            current_columns[0]=cols
            for i in range(4):buttons.columnconfigure(i,weight=0,uniform="")
            for i in range(cols):buttons.columnconfigure(i,weight=1,uniform="queue")
            for i,b in enumerate(queue_buttons):
                b.grid(row=i//cols,column=i%cols,columnspan=cols if i==4 else 1,sticky="ew",padx=2,pady=2)
        buttons.bind("<Configure>",fit_buttons)
        fit_buttons()
        def fit_labels(e):
            width=max(80,e.width-24)
            for label in (title_label,detail_label):
                if int(label.cget("wraplength"))!=width:label.configure(wraplength=width)
        self.bind("<Configure>",fit_labels)
        self._selection_buttons=(queue_buttons[1],queue_buttons[2])
        self._selection_buttons[0].configure(state="disabled")
        self._selection_buttons[1].configure(state="disabled")
        ttk.Checkbutton(self,text="Direct RNG for route (shiny only)",variable=self.direct_route,command=self.remember_direct_route,
                        state="normal" if self._direct_checker else "disabled").grid(row=4,column=0,columnspan=2,sticky="w",padx=4,pady=3)
        self.refresh()
    def remember_direct_route(self):
        try:save_direct_preference(self._direct_profile,"route",self.direct_route.get())
        except OSError as e:messagebox.showwarning("Direct RNG preference","Preference applies to this session only; could not save: "+str(e),parent=self.window)
    def idle(self):
        from modules.context import context
        if context.bot_mode!="Manual" or getattr(context.gui,"_intelligent_hunt_active",False):
            raise ValueError("Stop automation before editing or starting the queue.")
    def action(self,fn):
        try:
            self.idle();fn();self.refresh(force=True)
        except (OSError,ValueError,KeyError,TypeError,RuntimeError) as e:
            messagebox.showerror("Competitive queue",str(e),parent=self.window)
    def selected(self):
        sel=self.list.curselection()
        if not sel:raise ValueError("Select a queue entry first.")
        return self.rows[sel[0]][0]
    def show_detail(self):
        sel=self.list.curselection()
        valid=bool(sel and sel[0]<len(self.rows))
        for button in self._selection_buttons:button.configure(state="normal" if valid else "disabled")
        if not valid:
            self.detail.set("No Pokémon queued. Add a target in Intelligent Hunt, or search this route." if not self.rows else "Select a queued Pokémon to see its settings.");return
        j,status=self.rows[sel[0]];p=j["preset"]
        text=f"{p.get('species','Any')} | {p.get('nature','Any')} | Ability: {p.get('ability','Any')} | IV min: {p.get('minimum','Any')}"
        if status.startswith("Skip"):text+=" — retained for another route."
        elif j.get("detail") and (status.startswith("Needs") or status.startswith("Ready — prior")):text+=" — "+j["detail"][:130]
        self.detail.set(text)
    def refresh(self,force=False):
        from intelligent_hunt import route_queue_rows
        try:
            jobs=self.cache.read(self.queue,force)
            label,names,_,_=self.cache.location(force)
            rows=route_queue_rows(jobs,names)
            ready=sum(status.startswith("Ready") for _,status in rows)
            skipped=sum(status.startswith("Skip") for _,status in rows)
            title=f"{label} | {ready} ready | {skipped} skipped here | {sum(j['state']=='done' for j,_ in rows)} saved"
            render=(title,[(j["id"],status,j["preset"].get("species"),j["preset"].get("nature"),j["preset"].get("shiny_only"),j["preset"].get("ability"),j["preset"].get("minimum"),j.get("detail","")) for j,status in rows])
            if render==self.last_render:return
            selected=self.list.curselection()
            old_id=self.rows[selected[0]][0]["id"] if selected and selected[0]<len(self.rows) else None
            self.rows=rows;self.last_render=render;set_if_changed(self.info,title)
            scroll_fraction=self.list.yview()[0]
            self.list.delete(0,"end")
            for i,(j,status) in enumerate(rows):
                p=j["preset"]
                self.list.insert("end",f"{status} | {p.get('species','Any')} | {p.get('nature','Any')}"+(" | Shiny ON" if p.get("shiny_only")=="1" else " | Shiny OFF"))
                color="success" if status=="Caught & saved" else "warning" if status.startswith("Needs") or "prior limit" in status else "muted" if status.startswith("Skip") else "text"
                self.list.itemconfigure(i,foreground=self.palette[color])
                if j["id"]==old_id:self.list.selection_set(i)
            self.list.yview_moveto(scroll_fraction)
            self.show_detail()
        except Exception as e:
            self.last_render=None
            set_if_changed(self.info,"Queue unavailable: "+str(e)[:160])
    def remove(self):
        j=self.selected()
        if j["state"]=="interrupted":
            if not messagebox.askyesno("Remove interrupted job","Review your collection first; this may already have been saved. Remove the queue entry only (not the Pokémon)?",parent=self.window):return
        self.queue.remove(j["id"])
    def retry(self):
        self.queue.recover()
        j=self.selected()
        if not messagebox.askyesno("Retry queue entry","Check the current save first. Retry from the current game state? No older save is restored.",parent=self.window):return
        self.queue.retry(j["id"])
    def clear(self):
        self.queue.clear_done()
    def run(self):
        from modules.context import context
        from modules.main import work_queue
        from intelligent_hunt import route_run_order
        from modules.runtime import get_base_path
        direct=bool(self.direct_route.get())
        if direct and not (Path(get_base_path())/"intelligent_engine"/"PugN.PKHeXCheck.exe").is_file():
            raise ValueError("Independent PKHeX companion missing; Direct RNG unavailable.")
        block=cloud_hunt_block_reason(context.profile.path)
        if block:raise ValueError(block)
        self.queue.recover()
        label,names,key,_=route_context()
        jobs=self.queue.read();local=route_run_order(jobs,names);order=route_run_order(jobs,names,direct=direct)
        if not order:raise ValueError("No eligible shiny competitive jobs in this route. Disable Direct RNG or add shiny jobs." if direct else "No queued Pokémon available in this route.")
        skipped=sum(j["state"]=="pending" and j["id"] not in local for j in jobs)
        ineligible=len(local)-len(order)
        detail=(f"Direct RNG (manipulated, not natural): {ineligible} incompatible local jobs will be retained unchanged. One alternate movement-axis calibration retry is allowed from the same checkpoint. Every target is independently checked before loading, caught with balls and saved/checked before the next job. " if direct else "")
        if not messagebox.askyesno("Run competitive queue",f"{label}: run {len(order)} local jobs, skip {skipped} unavailable entries (retained). "+detail+"Each hunt uses its own saved limits. No-match limits are deferred; capture or save failures stop the run. Keep this PC awake and plugged in.",parent=self.window):return
        session={"profile":context.profile,"emulator":context.emulator,"map":key,"remaining":list(order),"presets":{j["id"]:j["preset"] for j in jobs if j["id"] in order},"caught":[],"deferred":[],"skipped":skipped,"direct":direct,"ineligible":ineligible}
        work_queue.put_nowait(lambda:continue_route_run(self.window,self.queue,session))
    def sweep(self):
        from modules.context import context
        from intelligent_hunt import route_sweep_presets,load_species_preset
        label,names,key,by_index=route_context()
        if not names:raise ValueError("Stand in a route with ordinary land encounters.")
        self.queue.recover()
        if any(j["state"] in ("running","interrupted") for j in self.queue.read()):
            raise ValueError("Review interrupted jobs before starting a route sweep.")
        win=tk.Toplevel(self.window);win.title("Competitive route sweep");win.transient(self.window)
        win.columnconfigure(1,weight=1)
        ttk.Label(win,text=f"{label}: "+", ".join(sorted(names)),wraplength=460).grid(row=0,column=0,columnspan=2,padx=10,pady=8,sticky="w")
        quality=tk.StringVar(win,value="Balanced");shiny=tk.BooleanVar(win,value=False)
        horizon=tk.StringVar(win,value="1048576");attempts=tk.StringVar(win,value="8192")
        direct=tk.BooleanVar(win,value=self.direct_route.get())
        ttk.Label(win,text="IV strictness").grid(row=1,column=0,padx=10,sticky="w")
        ttk.Combobox(win,textvariable=quality,values=("Relaxed","Balanced","Strict"),state="readonly").grid(row=1,column=1,sticky="ew",padx=10)
        shiny_box=ttk.Checkbutton(win,text="Require shiny",variable=shiny)
        shiny_box.grid(row=2,column=0,columnspan=2,padx=10,sticky="w")
        def direct_changed():
            if direct.get():shiny.set(True)
            shiny_box.configure(state="disabled" if direct.get() else "normal")
        ttk.Checkbutton(win,text="Enable Direct RNG (shiny only, manipulated)",variable=direct,command=direct_changed,state="normal" if self._direct_checker else "disabled").grid(row=3,column=0,columnspan=2,padx=10,sticky="w")
        direct_changed()
        for i,(text,var) in enumerate((("Idle-frame limit per species",horizon),("Attempt limit per species",attempts)),4):
            ttk.Label(win,text=text).grid(row=i,column=0,padx=10,sticky="w")
            ttk.Entry(win,textvariable=var).grid(row=i,column=1,padx=10,sticky="ew")
        ttk.Label(win,text="One recommended competitive build per local species. Existing pending species keep their exact settings. Direct RNG runs only shiny jobs, and never changes saved filters. No automatic travel or EV training.",wraplength=460).grid(row=6,column=0,columnspan=2,padx=10,pady=8)
        def add(start):
            try:
                self.idle()
                label2,names2,key2,_=route_context()
                if key2!=key or names2!=names:raise ValueError("Location changed; reopen route sweep.")
                jobs=self.queue.read()
                rows=route_sweep_presets([sp for sp in by_index.values() if sp.name in names],by_index,jobs,quality.get(),shiny.get(),horizon.get(),attempts.get())
                if rows:self.queue.add_many(rows)
                self.direct_route.set(direct.get())
                self.remember_direct_route()
                win.destroy();self.refresh()
                if start:self.run()
            except (OSError,ValueError,KeyError,RuntimeError) as e:messagebox.showerror("Route sweep",str(e),parent=win if win.winfo_exists() else self.window)
        buttons=ttk.Frame(win);buttons.grid(row=7,column=0,columnspan=2,pady=8)
        ttk.Button(buttons,text="Add route to queue",command=lambda:add(False)).pack(side="left",padx=4)
        ttk.Button(buttons,text="Add and run",style="Primary.TButton",command=lambda:add(True)).pack(side="left",padx=4)
        ttk.Button(buttons,text="Cancel",command=win.destroy).pack(side="left",padx=4)
        place_window(win,(570,410),self.window)
        win.grab_set();win.focus_set()
        self.window.wait_window(win)