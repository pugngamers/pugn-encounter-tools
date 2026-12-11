"""Small, location-aware natural encounter setup. Existing native hunts stay unchanged."""
from pathlib import Path
import tempfile
import time
import os
import tkinter as tk
from tkinter import ttk,messagebox
from responsive_ui import Sheet
from special_hunt import MODES,GIFT_SPECIES,ROD_TABLES,Target,fish_species
from intelligent_hunt import NATURES,competitive_preset

def available():
    from modules.context import context
    from modules.memory import get_game_state,GameState
    from modules.modes.fishing import FishingMode
    from modules.modes.static_soft_resets import _get_targeted_encounter as static
    from modules.modes.static_gift_resets import _get_targeted_encounter as gift
    from modules.map import get_wild_encounters_for_map
    from modules.player import get_player,get_player_avatar
    from modules.map_data import is_safari_map
    if not context.rom or not context.rom.is_frlg or get_game_state()!=GameState.OVERWORLD:return {}
    if is_safari_map():return {}
    result={}
    if FishingMode.is_selectable():
        rod=get_player().registered_item
        if rod is not None and rod.name in ROD_TABLES:
            names=fish_species(get_wild_encounters_for_map(*get_player_avatar().map_group_and_number),rod.name)
            if names:result["Fishing"]=(names,rod.name)
    fixed=static()
    if fixed is not None:
        result["Static / legendary"]=((fixed.name,),fixed.name)
    item=gift()
    if item is not None and item[2] in GIFT_SPECIES:
        result["Gift Pokémon"]=(GIFT_SPECIES[item[2]],item[2])
    from modules.pokemon_party import get_party
    from modules.daycare import get_daycare_data,DaycareCompatibility
    from modules.map_data import MapFRLG
    from modules.pokemon import get_species_by_national_dex
    party=get_party()
    if item is not None and item[2]=="Togepi" and not party.eggs and len(party)<6:
        result["Togepi egg"]=(("Togepi",),"Water Labyrinth gift egg")
    if get_player_avatar().map_group_and_number==MapFRLG.FOUR_ISLAND:
        eggs=list(party.eggs)
        if len(eggs)==1 and eggs[0].is_valid:
            result["Egg hatching"]=((eggs[0].species.name,),"One existing party egg; manual save")
        elif not eggs and len(party)<6:
            data=get_daycare_data()
            if data is not None and data.compatibility[0]!=DaycareCompatibility.Incompatible:
                result["Egg hatching"]=(tuple(sorted(get_species_by_national_dex(i).name for i in range(1,387))),
                                        "Daycare: select expected offspring; collect and hatch one egg")
    return result

def open_dialog(parent):
    from modules.context import context
    from modules.memory import get_game_state,GameState
    from modules.runtime import get_base_path
    from modules.pokemon import get_species_by_national_dex
    from modules.modes._asserts import assert_saved_on_map,SavedMapLocation
    from modules.modes.static_soft_resets import _get_targeted_encounter as static
    from modules.modes.static_gift_resets import _get_targeted_encounter as gift
    from modules.modes.competitive_encounters import verify_baseline
    from modules.gui.intelligent_hunt import cloud_hunt_block_reason,supported_hunt_modes
    from celio_trade import snapshot
    from trade_save_guard import ensure_no_trade
    from turbo_worker import ACTIVE
    from turbo_common import atomic_json
    if (ACTIVE or context.bot_mode!="Manual" or getattr(context.gui,"_intelligent_hunt_active",False)
        or getattr(context,"_intelligent_capture",None) is not None
        or os.environ.get("POKEBOT_TURBO_HANDOFF")=="1"):
        messagebox.showinfo("Competitive encounters","Stop other hunts first and use one local Manual profile.",parent=parent);return
    try:
        if not supported_hunt_modes(context.profile.rom.file):raise ValueError("Use a supported English FireRed or LeafGreen ROM.")
        block=cloud_hunt_block_reason(context.profile.path)
        if block:raise ValueError(block)
        ensure_no_trade()
        choices=available()
        if not choices:
            raise ValueError("Face fishable water with your desired rod registered to Select, a supported static Pokémon or gift NPC, or visit Four Island with one egg or compatible daycare parents and an empty party slot. Save normally first.")
        profile,emulator=context.profile,context.emulator
        before=snapshot(profile,emulator)
        species=[get_species_by_national_dex(i) for i in range(1,387)]
        by_name={sp.name:sp for sp in species};by_index={sp.index:sp for sp in species}
    except Exception as exc:
        messagebox.showinfo("Competitive encounters",str(exc),parent=parent);return
    sheet=Sheet(parent,"Intelligent Hunt — other encounters","Fishing, static, gifts and eggs",
        "Natural encounter filtering · no Direct RNG · one target per session",preferred=(620,740),inline=True)
    gui=context.gui;old=gui.inputs_enabled
    gui.inputs_enabled=False;gui._intelligent_hunt_active=True
    pending=None
    try:
        emulator.set_inputs(0)
        kind=tk.StringVar(sheet.box,value=next(iter(choices)))
        selected=tk.StringVar(sheet.box)
        shiny=tk.BooleanVar(sheet.box,value=True)
        auto=tk.BooleanVar(sheet.box,value=False)
        quality=tk.StringVar(sheet.box,value="Any stats")
        sheet.label("Encounter type",section=True)
        ttk.Combobox(sheet.body,textvariable=kind,values=tuple(choices),state="readonly").pack(fill="x",pady=3)
        info=sheet.label("")
        sheet.label("Target Pokémon",section=True)
        species_box=ttk.Combobox(sheet.body,textvariable=selected,state="readonly")
        species_box.pack(fill="x",pady=3)
        ttk.Checkbutton(sheet.body,text="Shiny required",variable=shiny).pack(anchor="w",pady=3)
        sheet.label("Competitive preset")
        ttk.Combobox(sheet.body,textvariable=quality,values=("Any stats","Relaxed","Balanced","Strict"),state="readonly").pack(fill="x")
        auto_box=ttk.Checkbutton(sheet.body,text="Automatically catch / collect and save a match (experimental)",variable=auto)
        auto_box.pack(anchor="w",pady=4)
        fields={k:tk.StringVar(sheet.box,value=v) for k,v in
            {"nature":"Any","ability":"Any","gender":"Any","minimum":"0,0,0,0,0,0","maximum":"31,31,31,31,31,31","min_total":"0"}.items()}
        advanced=tk.BooleanVar(sheet.box,value=False)
        panel=ttk.Frame(sheet.body)
        panel.columnconfigure(1,weight=1)
        ability_box=None
        for i,(k,label,opts) in enumerate((
            ("nature","Nature",NATURES),("ability","Ability",("Any",)),
            ("gender","Gender",("Any","Male","Female","Genderless")),
            ("minimum","Minimum IVs",None),("maximum","Maximum IVs",None),("min_total","Minimum IV total",None))):
            ttk.Label(panel,text=label).grid(row=i,column=0,sticky="w",pady=3)
            widget=ttk.Entry(panel,textvariable=fields[k]) if opts is None else ttk.Combobox(panel,textvariable=fields[k],values=opts,state="readonly")
            widget.grid(row=i,column=1,sticky="ew",padx=4)
            if k=="ability":ability_box=widget
        ttk.Label(panel,text="IV order: HP, Attack, Defense, Sp. Attack, Sp. Defense, Speed",wraplength=460).grid(row=6,columnspan=2,sticky="w")
        def show_advanced():
            if advanced.get():panel.pack(fill="x",pady=4)
            else:panel.pack_forget()
        ttk.Checkbutton(sheet.body,text="Advanced filters",variable=advanced,command=show_advanced).pack(anchor="w",pady=3)
        def apply(*_):
            sp=by_name.get(selected.get())
            if sp is None:return
            ability_box.configure(values=("Any",*(a.name for a in sp.abilities)))
            p={"nature":"Any","ability":"Any","gender":"Any","minimum":"0,0,0,0,0,0","maximum":"31,31,31,31,31,31","min_total":"0"}
            if quality.get()!="Any stats":p.update(competitive_preset(sp,by_index,quality=quality.get()))
            for k,v in fields.items():v.set(p[k])
        def change(*_):
            names,detail=choices[kind.get()]
            species_box.configure(values=names)
            selected.set("" if kind.get()=="Egg hatching" and len(names)>1 else names[0]);info.configure(text="Detected: "+detail)
            if kind.get()=="Egg hatching" and len(names)==1:
                auto.set(False);auto_box.configure(state="disabled")
            else:auto_box.configure(state="normal")
            apply()
        kind.trace_add("write",change);selected.trace_add("write",apply);quality.trace_add("write",apply);change()
        sheet.label("Save normally before starting. Reset modes reload your saved game. Unmatched shinies and unexpected encounters are preserved for manual review. Egg hatching retains every hatch; only the Togepi gift retries nonmatches. Existing eggs require manual saving. Direct RNG is not used.")
        def start():
            nonlocal pending
            try:
                if context.profile is not profile or context.emulator is not emulator or context.bot_mode!="Manual":
                    raise ValueError("Profile changed; reopen the hunt.")
                if snapshot(profile,emulator)!=before or available()!=choices:
                    raise ValueError("Location, rod or save changed; reopen the hunt.")
                if kind.get() not in ("Fishing","Egg hatching"):
                    if context.config.cheats.random_soft_reset_rng:raise ValueError("Disable random soft-reset RNG memory edits in settings before this natural hunt.")
                    fixed=static() if kind.get()=="Static / legendary" else gift()
                    location,coords=(fixed.map,fixed.coordinates) if kind.get()=="Static / legendary" else fixed[:2]
                    assert_saved_on_map(SavedMapLocation(location,coords,facing=True),"Save while facing the target before starting.")
                if selected.get() not in by_name:raise ValueError("Select the expected offspring species.")
                sp=by_name[selected.get()]
                target=Target.make(sp,{k:v.get() for k,v in fields.items()},shiny.get())
                if auto.get() and not (Path(get_base_path())/"intelligent_engine"/"PugN.PKHeXCheck.exe").is_file():
                    raise ValueError("PKHeX checker missing; automatic collection disabled.")
                session={"kind":kind.get(),"mode":MODES[kind.get()],"target":target,"profile":profile,
                         "emulator":emulator,"before":before,"auto":auto.get(),"limit":100000,
                         "deadline":time.monotonic()+24*60*60}
                if kind.get()=="Egg hatching":
                    from modules.pokemon_party import get_party
                    eggs=list(get_party().eggs)
                    session["existing_egg"]=eggs[0].data[:8].hex() if eggs else None
                    if eggs:session["auto"]=False
                verify_baseline(session)
                if not messagebox.askyesno("Start competitive hunt","Start one natural hunt? "+("Matched Pokémon will be caught using balls only, or collected from the gift NPC, then saved and independently checked. " if auto.get() else "A match pauses for manual play. ")+"Reset modes reload your last in-game save. Daycare hatches one egg and never releases Pokémon; nonmatches are retained. A baseline backup will be retained.",parent=sheet.box):return
                root=profile.path/"competitive_encounters";root.mkdir(exist_ok=True)
                folder=Path(tempfile.mkdtemp(prefix="hunt-",dir=root))
                (folder/"before.sav").write_bytes(before)
                (folder/"source.state").write_bytes(bytes(emulator.get_save_state()))
                atomic_json(folder/"hunt.json",{"mode":kind.get(),"species":sp.name,"shiny":shiny.get(),"filters":{k:v.get() for k,v in fields.items()},"auto":auto.get(),"acquisition":"natural"})
                session["folder"]=folder;pending=session;sheet.box.destroy()
            except Exception as exc:messagebox.showerror("Hunt stopped",str(exc),parent=sheet.box)
        sheet.button("Start hunt",start,True)
        sheet.button("Cancel",sheet.box.destroy)
        sheet.wait()
    finally:
        gui.inputs_enabled=old;gui._intelligent_hunt_active=False
    if pending is not None:
        context._special_hunt_pending=pending
        context.controller_stack=[]
        context.bot_mode=pending["mode"]
        context.message="Competitive encounter hunt started — natural acquisition."
