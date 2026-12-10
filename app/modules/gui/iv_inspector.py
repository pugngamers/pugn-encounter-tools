"""Read-only live IV inspector for supported English FR/LG games."""
import tkinter as tk
from tkinter import ttk

STAT_FIELDS=(("HP","hp"),("Attack","attack"),("Defense","defence"),
             ("Sp. Atk","special_attack"),("Sp. Def","special_defence"),("Speed","speed"))
SUPPORTED_CRC={0xdd88761c,0x84ee4776,0xdaffecec}

def valid_ram_span(address,length):
    return (0x02000000<=address and address+length<=0x02040000
            or 0x03000000<=address and address+length<=0x03008000)

def party_slot(raw,count):
    return raw if 0<=raw<min(count,6) else None

def box_slot(position):
    if position is None:return None
    x,y=position
    return y*6+x if 0<=x<6 and 0<=y<5 else None

def iv_color(value,palette):
    return palette["success"] if value==31 else palette["accent"] if value>=25 else palette["warning"] if value>=15 else palette["muted"]

def describe(mon):
    if mon is None or mon.is_empty or not mon.is_valid or mon.is_egg or mon.data[19]&1:
        return None
    values=tuple(getattr(mon.ivs,attr) for _,attr in STAT_FIELDS)
    if any(not 0<=v<=31 for v in values):return None
    return (mon.species.name,mon.nature.name,bool(mon.is_shiny),mon.ability.name,values)

def selected_pokemon(context):
    """Only read when a supported game callback identifies the relevant screen.
    Never call navigation functions that may advance frames or change bot mode.
    """
    from modules.memory import get_game_state_symbol,read_symbol,unpack_uint32
    from modules.pokemon import Pokemon
    callback=get_game_state_symbol()
    if callback in ("CB2_UPDATEPARTYMENU","CB2_PARTYMENUMAIN"):
        count=read_symbol("gPlayerPartyCount",0,1)[0]
        slot=party_slot(int.from_bytes(read_symbol("gPartyMenu",9,1),"little",signed=True),count)
        return None if slot is None else Pokemon(read_symbol("gPlayerParty",slot*100,100))
    if callback=="CB2_POKESTORAGE":
        from modules.pokemon_storage_navigaton import StorageCursor
        # Cursor coordinates are already decoded by the existing FRLG PC navigator.
        slot=box_slot(StorageCursor().box_cur_pos)
        if slot is None:return None
        address=unpack_uint32(read_symbol("gPokemonStoragePtr",0,4))
        if not valid_ram_span(address,4+14*30*80):return None
        box=context.emulator.read_bytes(address,1)[0]
        if not 0<=box<14:return None
        return Pokemon(context.emulator.read_bytes(address+4+(box*30+slot)*80,80))
    if callback=="CB2_RUNPOKEMONSUMMARYSCREEN":
        # FRLG PokemonSummaryScreenData.currentMon is a full party record
        # at offset 0x3290, including when browsing a boxed Pokemon.
        address=unpack_uint32(read_symbol("sMonSummaryScreen",0,4))
        if not valid_ram_span(address,0x3290+100):return None
        return Pokemon(context.emulator.read_bytes(address+0x3290,100))
    return None

class IVInspector:
    """Compact side panel; no video overlays or changes to the GPU renderer."""
    def __init__(self,window,controls):
        self.controls=controls
        self.frame=ttk.Frame(window,padding=(8,4))
        self.last=None;self.shown=False
        self.old_span=1
        self._shown_controls=None
        self.frame.columnconfigure(1,weight=1)
        ttk.Label(self.frame,text="Pokémon IVs",style="Section.TLabel").grid(row=0,column=0,columnspan=2,sticky="w")
        self.name=ttk.Label(self.frame,wraplength=145)
        self.name.grid(row=1,column=0,columnspan=2,sticky="w")
        self.detail=ttk.Label(self.frame,style="Muted.TLabel",wraplength=145)
        self.detail.grid(row=2,column=0,columnspan=2,sticky="w")
        self.stats=[]
        for i,(label,_) in enumerate(STAT_FIELDS,3):
            ttk.Label(self.frame,text=label).grid(row=i,column=0,sticky="w",padx=(0,8))
            value=ttk.Label(self.frame,anchor="e")
            value.grid(row=i,column=1,sticky="e")
            self.stats.append(value)
        self.total=ttk.Label(self.frame)
        self.total.grid(row=9,column=0,columnspan=2,sticky="w")
        self.rating=ttk.Label(self.frame,wraplength=145,style="Muted.TLabel")
        self.rating.grid(row=10,column=0,columnspan=2,sticky="w")
    def _live_controls(self):
        # EmulatorControls creates its frame lazily and recreates it on scale changes.
        widget=getattr(self.controls,"_handheld_shell",None) or self.controls.frame
        if widget is not None and widget.winfo_exists() and widget.winfo_manager()=="grid":
            return widget
        return None
    def hide(self):
        previous=self._shown_controls
        try:
            if self.shown and self.frame.winfo_exists():self.frame.grid_remove()
            if previous is not None and previous.winfo_exists() and previous.winfo_manager()=="grid":
                previous.grid_configure(columnspan=self.old_span)
        except tk.TclError:
            pass
        finally:
            self.shown=False;self.last=None;self._shown_controls=None
    def update(self,info,rating=""):
        controls=self._live_controls()
        if info is None or controls is None:self.hide();return
        if self.shown and controls is not self._shown_controls:self.hide()
        if info!=self.last:
            name,nature,shiny,ability,values=info
            self.name.configure(text=("★ " if shiny else "")+name)
            from responsive_ui import design_palette
            palette=design_palette(self.frame)
            self.detail.configure(text=nature+" · "+ability)
            for label,value in zip(self.stats,values):
                label.configure(text=f"{value:2d}/31",foreground=iv_color(value,palette))
            self.total.configure(text=f"Total: {sum(values)}/186")
            self.last=info
            self.rating.configure(text="")
        if self.rating.cget("text")!=rating:self.rating.configure(text=rating)
        if not self.shown:
            self.old_span=int(controls.grid_info().get("columnspan",1))
            self._shown_controls=controls
            if not getattr(self.controls,"_handheld_shell",None):controls.grid_configure(columnspan=2)
            self.shown=True
            self.frame.grid(row=0,column=1,sticky="ns",padx=(0,3))
