"""Opt-in FireRed intelligent hunt dialog. Runs on the GUI thread between frames."""
from pathlib import Path
import os
import subprocess
import tempfile
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

from intelligent_hunt import NATURES, check_source, command, verify_result, engine_name

def open_dialog(parent):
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
        values = {}
        defaults = [
            ("mode","Encounter mode","wild"),
            ("nature","Nature","Any"),
            ("minimum","Minimum IVs (HP,Atk,Def,SpA,SpD,Spe)","0,0,0,0,0,0"),
            ("maximum","Maximum IVs","31,31,31,31,31,31"),
            ("species","Wild species ID (0 = any)","0"),
            ("axis","Wild direction (0 horizontal, 1 vertical)","0"),
            ("horizon","Maximum idle frames","65536"),
            ("attempts","Maximum wild attempts","8192"),
            ("workers","Worker cap (0 = auto)","0"),
            ("replay","Known wild delay (optional)",""),
        ]
        ttk.Label(win,style="Intelligent.TLabel",text="Game pauses while this dialog is open. Stand in clear grass, or choose starter at its Yes confirmation.\nStatic and fishing intelligence remain disabled.",wraplength=550).grid(row=0,column=0,columnspan=2,padx=12,pady=8,sticky="w")
        for row,(key,label,default) in enumerate(defaults,1):
            ttk.Label(win,style="Intelligent.TLabel",text=label).grid(row=row,column=0,padx=8,pady=3,sticky="w")
            var=tk.StringVar(win,value=default);values[key]=var
            if key in ("mode","nature"):
                choices=("wild","starter") if key=="mode" else NATURES
                ttk.Combobox(win,textvariable=var,values=choices,state="readonly",width=22).grid(row=row,column=1,padx=8,sticky="ew")
            else:
                ttk.Entry(win,textvariable=var,width=24).grid(row=row,column=1,padx=8,sticky="ew")
        balanced=tk.BooleanVar(win,value=True)
        ttk.Checkbutton(win,style="Intelligent.TCheckbutton",text="Balanced CPU usage (wild)",variable=balanced).grid(row=11,column=0,columnspan=2,sticky="w",padx=8)
        status=tk.StringVar(win,value="Choose Start. Original game and battery save are not modified by searching.")
        ttk.Label(win,style="Intelligent.TLabel",textvariable=status,wraplength=550).grid(row=12,column=0,columnspan=2,padx=8,pady=8,sticky="w")
        result={}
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
                except OSError: pass
                win.after(250,poll)
                return
            log.close()
            if process.returncode!=0:
                run.configure(state="normal")
                status.set(f"Hunt stopped (exit {process.returncode}). Original game unchanged. Log: {result['log']}")
                return
            try:
                data,report=verify_result(result["source"],result["rom_crc"],result["out"],result["mode"],result["args"])
            except (OSError,ValueError,KeyError) as e:
                run.configure(state="normal")
                status.set(f"No verified exact target exported. Original game unchanged. {e}. Log: {result['log']}")
                return
            result.update(data=data,report=report)
            status.set(f"Verified shiny! Species {report['species']}, {NATURES[int(report['nature'])]}, IV total {report['iv_total']}. Choose Load to play or Close to keep the exported checkpoint.")
            load.configure(state="normal")
        def start():
            nonlocal process,log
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
                opts={k:v.get() for k,v in values.items() if k not in ("mode","nature")}
                args=command(exe.resolve(),rom,backup.resolve(),out.resolve(),mode,
                             nature=str(NATURES.index(values["nature"].get())),balanced=balanced.get(),**opts)
                result.update(source=source,rom_crc=rom_crc,mode=mode,args=args,out=out,log=folder/"hunt.log",frame=emulator.get_frame_count())
                log=open(result["log"],"wb")
                process=subprocess.Popen(args,stdout=log,stderr=subprocess.STDOUT,cwd=exe.parent,
                                         creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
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
                if not messagebox.askyesno("Load verified target","Replace the current paused emulator state with this verified result? Your original state and battery snapshot are backed up. No in-game save or cloud upload is performed by this operation.",parent=win):
                    return
                if not emulator.load_save_state(result["data"]):
                    if not emulator.load_save_state(result["source"]):
                        raise RuntimeError("Target and rollback failed. Original backup is preserved; restore it before continuing.")
                    raise ValueError("The live emulator rejected the target. Original checkpoint restored.")
                emulator.clear_autosave_inputs()
                context.frame=0
                if context.state_cache is not None:context.state_cache.reset()
                context.controller_stack=[]
                context.bot_listeners=get_bot_listeners(context.rom)
                context.message="Verified shiny loaded — continue manually and save normally when ready."
                win.destroy()
            except Exception as e:
                messagebox.showerror("Intelligent hunt",str(e),parent=win)
        buttons=ttk.Frame(win);buttons.grid(row=13,column=0,columnspan=2,pady=10)
        run=ttk.Button(buttons,text="Start hunt",command=start);run.pack(side="left",padx=5)
        load=ttk.Button(buttons,text="Load verified target",command=apply,state="disabled");load.pack(side="left",padx=5)
        ttk.Button(buttons,text="Cancel / Close",command=close).pack(side="left",padx=5)
        win.protocol("WM_DELETE_WINDOW",close)
        win.grab_set()
        parent.wait_window(win)
    finally:
        if process is not None and process.poll() is None:
            process.terminate()
            try:process.wait(timeout=3)
            except subprocess.TimeoutExpired:process.kill();process.wait()
        if log and not log.closed:log.close()
        gui.inputs_enabled=old_inputs
        gui._intelligent_hunt_active=False
