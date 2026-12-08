"""Opt-in FireRed intelligent hunt dialog. Runs on the GUI thread between frames."""
from pathlib import Path
import os
import json
import time
import subprocess
import tempfile
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

from intelligent_hunt import NATURES, check_source, command, verify_result, engine_name, report_identity

def open_dialog(parent, preset=None, automatic=False):
    from modules.context import context
    from modules.memory import GameState, get_game_state
    from modules.modes import get_bot_listeners
    from modules.runtime import get_base_path
    from turbo_worker import ACTIVE
    if ACTIVE or context.bot_mode != "Manual" or not context.profile or not context.emulator:
        messagebox.showinfo("Intelligent hunt","Use a single local profile in Manual mode.",parent=parent)
        return
    from cloud_save import load_settings
    settings=load_settings(context.profile.path)
    if any(settings.get(k) for k in ("auto_upload","auto_download","restore_once")):
        messagebox.showinfo("Intelligent hunt","Use a separate local test profile with cloud synchronization disabled.",parent=parent)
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
    try:
        win = tk.Toplevel(parent)
        win.title("Intelligent hunt — FireRed development preview")
        win.transient(parent)
        style=ttk.Style(win)
        bg=style.lookup("TFrame","background") or "#f0f0f0"
        fg=style.lookup("TLabel","foreground") or "#202020"
        win.configure(background=bg)
        style.configure("Intelligent.TLabel",background=bg,foreground=fg)
        style.configure("Intelligent.TCheckbutton",background=bg,foreground=fg)
        win.columnconfigure(1,weight=1)
        from modules.pokemon import get_species_by_index, get_species_by_name
        from turbo_common import atomic_json, collection_ids
        values = {}
        preset_path=profile.path/'intelligent-preset.json'
        if preset is None:
            try:preset=json.loads(preset_path.read_text(encoding='utf-8'))
            except (OSError,ValueError):preset={}
        if not isinstance(preset,dict):preset={}
        species_names=['Any']
        for i in range(1,412):
            try:
                s=get_species_by_index(i)
                if 1<=s.national_dex_number<=386:species_names.append(s.name)
            except (IndexError,KeyError):pass
        defaults = [
            ("mode","Encounter mode","wild"),
            ("nature","Nature","Any"),
            ("minimum","Minimum IVs (HP,Atk,Def,SpA,SpD,Spe)","0,0,0,0,0,0"),
            ("maximum","Maximum IVs","31,31,31,31,31,31"),
            ("species","Wild species name (or internal ID)","Any"),
            ("min_total","Minimum total IVs","0"),
            ("gender","Wild gender","Any"),
            ("ability","Wild ability name (Any or name)","Any"),
            ("axis","Wild direction (0 horizontal, 1 vertical)","0"),
            ("horizon","Maximum idle frames","65536"),
            ("attempts","Maximum wild attempts","8192"),
            ("workers","Worker cap (0 = auto)","0"),
            ("replay","Known wild delay (optional)",""),
        ]
        ttk.Label(win,style="Intelligent.TLabel",text="Game pauses while this dialog is open. Stand in clear grass, or choose starter at its Yes confirmation.\nStatic and fishing intelligence remain disabled.",wraplength=550).grid(row=0,column=0,columnspan=2,padx=12,pady=8,sticky="w")
        for row,(key,label,default) in enumerate(defaults,1):
            ttk.Label(win,style="Intelligent.TLabel",text=label).grid(row=row,column=0,padx=8,pady=3,sticky="w")
            var=tk.StringVar(win,value=str(preset.get(key,default)));values[key]=var
            if key in ("mode","nature","gender","species"):
                choices={"mode":("wild","starter"),"nature":NATURES,"gender":("Any","Male","Female","Genderless"),"species":tuple(species_names)}[key]
                ttk.Combobox(win,textvariable=var,values=choices,state="normal" if key=="species" else "readonly",width=22).grid(row=row,column=1,padx=8,sticky="ew")
            else:
                ttk.Entry(win,textvariable=var,width=24).grid(row=row,column=1,padx=8,sticky="ew")
        balanced=tk.BooleanVar(win,value=bool(preset.get("balanced",True)))
        auto_catch=tk.BooleanVar(win,value=bool(preset.get("auto_catch",False)))
        repeat=tk.StringVar(win,value=str(preset.get("repeat","1")))
        ttk.Checkbutton(win,style="Intelligent.TCheckbutton",text="Balanced CPU usage (wild)",variable=balanced).grid(row=14,column=0,columnspan=2,sticky="w",padx=8)
        ttk.Checkbutton(win,style="Intelligent.TCheckbutton",text="Auto load, catch and save (wild; balls only)",variable=auto_catch).grid(row=15,column=0,columnspan=2,sticky="w",padx=8)
        ttk.Label(win,style="Intelligent.TLabel",text="Maximum captures this session (1-10)").grid(row=16,column=0,sticky="w",padx=8)
        ttk.Entry(win,textvariable=repeat,width=8).grid(row=16,column=1,sticky="w",padx=8)
        status=tk.StringVar(win,value="Choose Start. Original game and battery save are not modified by searching.")
        ttk.Label(win,style="Intelligent.TLabel",textvariable=status,wraplength=550).grid(row=18,column=0,columnspan=2,padx=8,pady=8,sticky="w")
        dashboard=tk.StringVar(win,value="Ready")
        ttk.Label(win,style="Intelligent.TLabel",textvariable=dashboard,wraplength=550).grid(row=17,column=0,columnspan=2,sticky="w",padx=8)
        result={}
        def settings_snapshot():
            return {**{k:v.get() for k,v in values.items()},"balanced":balanced.get(),"auto_catch":auto_catch.get(),"repeat":repeat.get()}
        def save_preset():
            atomic_json(preset_path,settings_snapshot())
            status.set("Local hunt preset saved.")
        def close():
            if process is not None and process.poll() is None:
                process.terminate()
            win.destroy()
        def poll():
            if process is None or not win.winfo_exists():return
            if process.poll() is None:
                try:
                    with open(result["log"],"rb") as f:
                        f.seek(max(0,os.fstat(f.fileno()).st_size-4096))
                        lines=f.read().decode("utf-8",errors="replace").splitlines()
                    if lines: status.set(lines[-1][:350])
                    for line in lines:
                        if line.startswith("WILD_POOL_SELECTED") or line.startswith("WILD_SEARCH_PROGRESS"):
                            result["progress"]=line
                    usage=""
                    try:
                        meter=result.get("meter")
                        if meter is not None:
                            cpu=meter.cpu_percent(None)/max(1,os.cpu_count() or 1)
                            usage=f" | CPU {cpu:.0f}% of host | {meter.memory_info().rss/1048576:.0f} MiB"
                    except Exception:pass
                    dashboard.set(f"Elapsed {time.monotonic()-result['started']:.1f}s"+usage+" | "+result.get("progress","Calibrating / indexing")[:220])
                except OSError: pass
                win.after(250,poll)
                return
            log.close()
            dashboard.set(f"Finished in {time.monotonic()-result['started']:.1f}s")
            tail=result["log"].read_text(encoding="utf-8",errors="replace").splitlines()
            summary=next((line for line in reversed(tail) if line.startswith(("WILD_TARGET_SUMMARY","TARGET_SUMMARY","FAILED:"))),"No native summary.")
            if "reason=calibration_gate" in summary:
                run.configure(state="normal")
                status.set("Calibration could not be verified. No game changes or capture attempted. See hunt.log for failed schedule: "+str(result["log"]))
                return
            if process.returncode!=0:
                run.configure(state="normal")
                status.set(f"Hunt stopped (exit {process.returncode}). {summary}. Original game unchanged. Log: {result['log']}")
                return
            if not (result["out"]/"verification.txt").is_file():
                run.configure(state="normal")
                status.set(f"No verified target in this search. {summary}. Original game unchanged.")
                return
            try:
                data,report=verify_result(result["source"],result["rom_crc"],result["out"],result["mode"],result["args"])
            except (OSError,ValueError,KeyError) as e:
                run.configure(state="normal")
                status.set(f"No verified exact target exported. Original game unchanged. {e}. Log: {result['log']}")
                return
            result.update(data=data,report=report)
            status.set(f"Verified shiny! Species {report['species']}, {NATURES[int(report['nature'])]}, IV total {report['iv_total']}. "+("Automatically loading approved target." if result["auto_apply"] else "Choose Load to play or Close to keep the exported checkpoint."))
            load.configure(state="normal")
            dashboard.set(f"Finished in {time.monotonic()-result['started']:.1f}s")
            if result["auto_apply"]:apply()
        def start():
            nonlocal process,log,repeat_authorized
            try:
                mode=values["mode"].get()
                if mode=="wild" and get_game_state()!=GameState.OVERWORLD:
                    raise ValueError("Wild hunting requires normal overworld grass.")
                emulator.clear_autosave_inputs()
                source=bytes(emulator.get_save_state())
                rom=Path(profile.rom.file).resolve()
                rom_crc=check_source(rom.read_bytes(),source,mode)
                name=engine_name(source)
                exe=Path(get_base_path())/"intelligent_engine"/name
                if not exe.is_file():
                    chosen=filedialog.askopenfilename(parent=win,title=f"Choose trusted B62 {name}",filetypes=[("Matching PugN engine",name)])
                    if not chosen:return
                    exe=Path(chosen)
                if exe.name.lower()!=name.lower() or not exe.is_file():
                    raise ValueError(f"Select the matching native engine: {name}")
                result.clear()
                load.configure(state="disabled")
                root=profile.path/"intelligent_hunts"
                root.mkdir(exist_ok=True)
                folder=Path(tempfile.mkdtemp(prefix="hunt-",dir=root))
                backup=folder/"source.ss0";backup.write_bytes(source)
                # Preserve a separate battery snapshot, without changing the live save.
                (folder/"source.sav").write_bytes(emulator.read_save_data())
                out=folder/"target"
                opts={k:v.get() for k,v in values.items() if k not in ("mode","nature","ability","gender","species")}
                wanted=values["species"].get().strip()
                sp=None
                if wanted.lower() not in ("any","0",""):
                    sp=get_species_by_index(int(wanted)) if wanted.isdecimal() else get_species_by_name(wanted)
                    if mode=="starter":raise ValueError("For starters, choose Any species; the in-game confirmation determines species.")
                opts["species"]=str(sp.index if sp else 0)
                opts["gender"]=str(("Any","Male","Female","Genderless").index(values["gender"].get()))
                opts["gender_ratio"]=str(sp.gender_ratio if sp else 255)
                ability=values["ability"].get().strip()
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
                    from modules.items import get_item_bag
                    if not any(b.item.index!=1 for b in get_item_bag().poke_balls):raise ValueError("No usable balls; save and restock normally before automatic capture.")
                args=command(exe.resolve(),rom,backup.resolve(),out.resolve(),mode,
                             nature=str(NATURES.index(values["nature"].get())),balanced=balanced.get(),**opts)
                cfg=settings_snapshot()
                # Only the first scheduled retry of an already approved session
                # inherits authorization; a changed configuration or a manual
                # retry must obtain fresh consent before any automatic load.
                inherited=repeat_authorized and cfg==preset and cfg["auto_catch"]
                repeat_authorized=False
                approved=False
                if cfg["auto_catch"]:
                    approved=inherited or messagebox.askyesno(
                        "Start automatic hunting",
                        f"Automatically load verified shiny encounters, catch using Poké Balls, and save normally in-game?\n\n"
                        f"Maximum captures this session: {count}. Each capture must pass save verification before another hunt starts. "
                        "Original checkpoints are backed up. Cancel / Close stops the search.",
                        parent=win)
                    if not approved:
                        status.set("Automatic hunt cancelled. Original game unchanged.")
                        return
                result.update(source=source,rom_crc=rom_crc,mode=mode,args=args,out=out,log=folder/"hunt.log",frame=emulator.get_frame_count(),started=time.monotonic(),settings=cfg,count=count,auto_apply=approved)
                log=open(result["log"],"wb")
                process=subprocess.Popen(args,stdout=log,stderr=subprocess.STDOUT,cwd=exe.parent,
                                         creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
                try:
                    import psutil
                    result["meter"]=psutil.Process(process.pid)
                    result["meter"].cpu_percent(None)
                except Exception:pass
                run.configure(state="disabled")
                status.set(f"Searching using {name}. Cancel stops the search.")
                win.after(250,poll)
            except Exception as e:
                if log and not log.closed:log.close()
                messagebox.showerror("Intelligent hunt",str(e),parent=win)
        def apply():
            if "data" not in result:return
            try:
                if context.emulator is not emulator or context.profile is not profile or context.bot_mode!="Manual" or emulator.get_frame_count()!=result["frame"] or bytes(emulator.get_save_state())!=result["source"]:
                    raise ValueError("The active checkpoint changed. Load the exported result manually instead.")
                cfg=result["settings"]
                capture=cfg["auto_catch"]
                if not result.get("auto_apply",False) and not messagebox.askyesno("Load verified target","Load the verified target? "+("Auto capture will throw balls, save in-game, and repeat up to the selected count only after save verification." if capture else "Manual play only; original checkpoint backed up."),parent=win):
                    return
                session=None
                if capture:
                    report=result["report"]
                    identity=report_identity(report)
                    before=(result["out"].parent/"source.sav").read_bytes()
                    collection_ids(before)
                    if before!=emulator.read_save_data():raise ValueError("Battery save changed during search.")
                    session={"identity":identity,"species":int(report["species"]),"before":before,"folder":result["out"].parent,"deadline_wall":time.monotonic()+600,"remaining":result["count"]}
                    if result["count"]>1:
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
                    context.message="Verified target loaded — automatic ball-only capture active."
                else:context.message="Verified shiny loaded — continue manually and save normally when ready."
                win.destroy()
            except Exception as e:
                result["auto_apply"]=False
                try:
                    with (result["out"].parent/"apply.log").open("a",encoding="utf-8") as f:
                        f.write(f"LOAD_TARGET_FAILED {type(e).__name__}: {e}\n")
                except OSError:pass
                status.set("Automatic/manual load stopped: "+str(e))
                messagebox.showerror("Intelligent hunt",str(e),parent=win)
        buttons=ttk.Frame(win);buttons.grid(row=19,column=0,columnspan=2,pady=10)
        run=ttk.Button(buttons,text="Start hunt",command=start);run.pack(side="left",padx=5)
        load=ttk.Button(buttons,text="Load verified target",command=apply,state="disabled");load.pack(side="left",padx=5)
        ttk.Button(buttons,text="Save preset",command=save_preset).pack(side="left",padx=5)
        ttk.Button(buttons,text="Cancel / Close",command=close).pack(side="left",padx=5)
        win.protocol("WM_DELETE_WINDOW",close)
        win.grab_set()
        if automatic:win.after(100,start)
        parent.wait_window(win)
    finally:
        if process is not None and process.poll() is None:
            process.terminate()
            try:process.wait(timeout=3)
            except subprocess.TimeoutExpired:process.kill();process.wait()
        if log and not log.closed:log.close()
        gui.inputs_enabled=old_inputs
        gui._intelligent_hunt_active=False
