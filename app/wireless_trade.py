"""PugN Link preview: explicit file handoff to a separately installed reference app.
No key access or game-memory writes. Explicit staged true/copy exchange.
"""
from pathlib import Path
import hashlib
import json
import os
import subprocess
import tempfile
from dataclasses import dataclass

REFERENCE_DEFAULT = Path.home()/"PugN-Link"/"Reference"/"pokeldn"/"pokeldn.exe"

@dataclass(frozen=True)
class Offer:
    location: str
    data: bytes

def saved_offers(data):
    """Read the same FRLG flash layout as collection_ids; fail on corrupted saves."""
    from turbo_common import flash_sections, collection_ids
    from verified_pk3 import decode_record
    collection_ids(data)
    _, s=flash_sections(data)
    pc=b"".join(s[i] for i in range(5,14))
    records=[(f"Party {i+1}",s[1][0x38+i*100:0x38+i*100+80]) for i in range(s[1][0x34])]
    records += [(f"Box {i//30+1} / {i%30+1}",pc[4+i*80:4+(i+1)*80]) for i in range(420)]
    offers=[]
    for loc, raw in records:
        if not raw[19]&2 or raw[19]&5:
            continue
        decoded=decode_record(raw)
        if int.from_bytes(decoded[72:76],"little") & (1<<30):
            continue
        offers.append(Offer(loc,decoded))
    return offers

def check_record(checker,path):
    """Use the independently bundled checker; require legal parsed PK3 and identity."""
    path=Path(path)
    data=path.read_bytes()
    if len(data) not in (80,100):
        raise ValueError("Expected a Gen III 80/100-byte record.")
    checker=Path(checker)
    if not checker.is_file():
        raise ValueError("Bundled PKHeX checker is missing.")
    result=subprocess.run([str(checker.resolve()),str(path.resolve())],capture_output=True,
        text=True,encoding="utf-8",timeout=25,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    if result.returncode:
        raise ValueError("Independent PKHeX legality check did not pass.")
    obj=json.loads(result.stdout)
    if not all(obj.get(k) is True for k in ("parsed","legal","checksumValid")):
        raise ValueError("PKHeX verification incomplete.")
    if (obj["pid"]!=int.from_bytes(data[:4],"little") or
        obj["tid"]!=int.from_bytes(data[4:6],"little") or
        obj["sid"]!=int.from_bytes(data[6:8],"little")):
        raise ValueError("PKHeX identity differs from file.")
    return obj

def digest(data):
    return hashlib.sha256(data).hexdigest()

def prepare_export(profile_path, before, offer, checker, mode="true"):
    """Archive saved record and backup in a unique private session; never change source."""
    if offer not in saved_offers(before):
        raise ValueError("Selected record is not in the saved collection.")
    if mode not in ("true","copy"):raise ValueError("Invalid trade mode")
    from received_pc import validate_destination
    validate_destination(before,(offer.location,offer.data) if mode=="true" else None)
    root=Path(profile_path)/"wireless_trade_sessions"
    root.mkdir(exist_ok=True)
    folder=Path(tempfile.mkdtemp(prefix="trade-",dir=root))
    (folder/"before.sav").write_bytes(before)
    path=folder/"offer.pk3"
    path.write_bytes(offer.data)
    obj=check_record(checker,path)
    (folder/"session.json").write_text(json.dumps({
        "schema":2,"status":"export_copy_verified","location":offer.location,"mode":mode,
        "offer_sha256":digest(offer.data),"baseline_sha256":digest(before),
        "identity":offer.data[:8].hex(),"species":obj["species"],
        "note":"Offer prepared only; no profile change until verified exchange is approved."
    },indent=2),encoding="utf-8")
    return folder

def archive_received(folder,source,checker,*,clean_completion=False):
    """Validate and retain a separate received record; no automatic save promotion."""
    folder=Path(folder)
    manifest=json.loads((folder/"session.json").read_text(encoding="utf-8"))
    if manifest["status"]!="export_copy_verified":
        raise ValueError("Session already reviewed; create a new session.")
    baseline=(folder/"before.sav").read_bytes()
    offer=(folder/"offer.pk3").read_bytes()
    if digest(baseline)!=manifest["baseline_sha256"] or digest(offer)!=manifest["offer_sha256"]:
        raise ValueError("Session integrity failed.")
    raw=Path(source).read_bytes()
    if len(raw) not in (80,100) or raw[:8]==offer[:8]:
        raise ValueError("Invalid or same-identity received record.")
    from turbo_common import collection_ids, atomic_json
    _, ids=collection_ids(baseline)
    if ids.get(raw[:8].hex(),0):
        raise ValueError("Received identity already exists in baseline; review manually.")
    target=folder/"received.pk3"
    if target.exists():
        raise ValueError("A received record already exists; preserve it for review.")
    with target.open("xb") as f:
        f.write(raw)
    try:
        obj=check_record(checker,target)
    except Exception:
        target.rename(folder/"received-unverified.pk3")
        raise
    manifest.update(status="received_file_verified",received_sha256=digest(raw),
                    clean_completion=clean_completion is True,
                    received_identity=raw[:8].hex(),received_species=obj["species"],
                    note="Files verified; console trade completion and save import not certified.")
    atomic_json(folder/"session.json",manifest)
    return obj

def verified_exchange(folder,before):
    """Only a clean backend result can authorize removal of an exact offer."""
    folder=Path(folder)
    m=json.loads((folder/"session.json").read_text(encoding="utf-8"))
    if m.get("status")!="received_file_verified" or m.get("clean_completion") is not True:
        raise ValueError("No verified completed session; manual file import is copy-only.")
    if m.get("mode") not in ("true","copy"):
        raise ValueError("Session mode not verified")
    sent=(folder/"offer.pk3").read_bytes()
    received=(folder/"received.pk3").read_bytes()
    if (folder/"before.sav").read_bytes()!=before or digest(before)!=m["baseline_sha256"] or digest(sent)!=m["offer_sha256"] or digest(received)!=m["received_sha256"]:
        raise ValueError("Session or active save changed; no exchange applied.")
    return received,(m["location"],sent) if m["mode"]=="true" else None

def open_dialog(parent):
    import tkinter as tk
    from tkinter import ttk,messagebox,filedialog
    from modules.context import context
    from modules.memory import GameState,get_game_state
    from modules.runtime import get_base_path
    from celio_trade import snapshot
    from trade_save_guard import ensure_no_trade
    from responsive_ui import Sheet
    from turbo_worker import ACTIVE
    from intelligent_hunt import rom_hunt_modes,crc32,LEAFGREEN
    try:
        if ACTIVE or context.bot_mode!="Manual" or get_game_state()!=GameState.OVERWORLD:
            raise ValueError("Use one local profile in Manual mode in the overworld.")
        if not rom_hunt_modes(Path(context.profile.rom.file).read_bytes()):
            raise ValueError("Unsupported ROM revision.")
        ensure_no_trade()
        profile, emulator=context.profile,context.emulator
        before=snapshot(profile,emulator)
        entries=saved_offers(before)
        if not entries:
            raise ValueError("No valid saved Pokémon available.")
    except Exception as exc:
        messagebox.showerror("PugN Link",str(exc),parent=parent)
        return
    checker=Path(get_base_path())/"intelligent_engine"/"PugN.PKHeXCheck.exe"
    gui=context.gui
    old=gui.inputs_enabled
    sheet=Sheet(parent,"PugN Link preview","Wireless trading",
        "Choose a Pokémon. Trade with your Switch. Get your new Pokémon.",preferred=(680,670),inline=True)
    gui.inputs_enabled=False
    gui._celio_session_active=True
    from wireless_backend import TradeProcess,configured_keys,detected_ports,locate_backend
    state={"folder":None,"proc":None,"keys":configured_keys(),"flashing":False,"scanning":True,"review_required":False}
    from radio_platform import inspect,route
    # Query only when trading opens, never on the emulator frame loop.
    # Start with a responsive window and fill hardware details via a worker.
    ports=detected_ports()
    port=tk.StringVar(sheet.box,value=ports[0] if len(ports)==1 else "")
    mode=tk.StringVar(sheet.box,value="True Trade")
    game=tk.StringVar(sheet.box,value="leafgreen" if crc32(Path(profile.rom.file).read_bytes())==LEAFGREEN else "firered")
    try:
        emulator.set_inputs(0)
        sheet.label("1. Connect your Switch",section=True)
        setup_status=sheet.label("Checking for your USB adapter…")
        setup_toggle=ttk.Button(sheet.body,text="Adapter setup",style="Touch.TButton")
        setup_toggle.pack(anchor="w",pady=(2,4))
        setup=ttk.Frame(sheet.body,padding=(8,4))
        advanced=ttk.Frame(sheet.body,padding=(8,4))
        def setup_label(text):
            w=ttk.Label(setup,text=text,justify="left",wraplength=400)
            w.pack(fill="x",anchor="w")
            sheet.wraps.append(w)
            return w
        def toggle_setup():
            if setup.winfo_manager():
                setup.pack_forget();setup_toggle.configure(text="Adapter setup")
            else:
                setup.pack(fill="x",before=collection_heading)
                setup_toggle.configure(text="Hide adapter setup")
        setup_toggle.configure(command=toggle_setup)
        def update_setup(*_):
            if state["scanning"]:
                text="Checking for your USB adapter…"
            elif not port.get().strip():
                text="Plug in your ESP32 adapter, then open Adapter setup."
            elif not state["keys"]:
                text="Adapter selected. Open Adapter setup to choose your local keys."
            else:
                text="Adapter selected · keys configured. On Switch: Direct Corner → Become Leader."
            setup_status.configure(text=text)
        adapter=ttk.Frame(setup);adapter.pack(fill="x",pady=2)
        ttk.Label(adapter,text="USB port").pack(side="left")
        port_box=ttk.Combobox(adapter,textvariable=port,values=ports,width=10)
        port_box.pack(side="left",padx=6)
        ttk.Label(adapter,text="Game").pack(side="left")
        ttk.Combobox(adapter,textvariable=game,values=("firered","leafgreen"),state="readonly",width=12).pack(side="left",padx=6)
        hardware_label=setup_label("Checking computer model and available radios…")
        import threading,queue
        results=queue.Queue()
        def hardware_worker():
            try:results.put((inspect(),None))
            except Exception as exc:results.put((None,str(exc)))
        def finish_hardware():
            try:info,error=results.get_nowait()
            except queue.Empty:
                sheet.box.after(150,finish_hardware);return
            state["scanning"]=False
            if error is not None:
                hardware_label.configure(text="Adapter detection failed: "+error)
                update_setup();return
            state["hardware"]=info
            available=detected_ports(info)
            choice=route(info,available)
            port_box.configure(values=available)
            if not port.get() and choice["port"]:port.set(choice["port"])
            if choice["kind"]=="internal":port.set("")
            if info["ally_x"]:
                chip=", ".join(c["chipset"] for c in info["internal_wifi"]) or "chipset not verified"
                detail="ROG Ally X detected · "+chip+". "+info["internal_status"]+". "
                detail+=("Using ESP32 fallback." if available else "Connect an ESP32 to trade in this build.")
                from ally_ldn_preflight import evaluate
                state["internal_preflight"]=evaluate(info)
            else:
                detail="USB radio: "+(", ".join(available) if available else "No compatible port automatically detected; choose the actual COM port.")
            if info["device_query_error"]:detail+=" "+info["device_query_error"]
            hardware_label.configure(text=detail)
            update_setup()
        def refresh_hardware():
            if state["scanning"] or state["flashing"] or running():return
            state["scanning"]=True
            update_setup()
            hardware_label.configure(text="Checking computer model and available radios…")
            threading.Thread(target=hardware_worker,daemon=True).start()
            sheet.box.after(150,finish_hardware)
        ttk.Button(setup,text="Refresh adapters",command=refresh_hardware).pack(anchor="w",pady=2)
        def internal_report():
            report=state.get("internal_preflight")
            if report is None:
                messagebox.showinfo("Internal radio","Refresh adapters first on the Ally X.",parent=sheet.box);return
            text=json.dumps(report,indent=2)
            sheet.box.clipboard_clear();sheet.box.clipboard_append(text)
            messagebox.showinfo("Ally X radio diagnostics","Read-only compatibility report copied to clipboard. Internal trading is not yet enabled. Paste the report for development diagnostics.",parent=sheet.box)
        ttk.Button(advanced,text="Copy Ally X radio diagnostics",command=internal_report).pack(anchor="w",pady=2)
        threading.Thread(target=hardware_worker,daemon=True).start()
        sheet.box.after(150,finish_hardware)
        key_label=setup_label("Local keys configured" if state["keys"] else "Choose your local Switch keys file.")
        def choose_keys():
            chosen=filedialog.askopenfilename(parent=sheet.box,title="Select your own local prod.keys",filetypes=[("Switch keys","*.keys"),("All files","*.*")])
            if chosen:
                state["keys"]=Path(chosen)
                key_label.configure(text="Local keys configured")
                update_setup()
        ttk.Button(setup,text="Choose local keys",command=choose_keys).pack(anchor="w")
        collection_heading=sheet.label("2. Pick a Pokémon",section=True)
        sheet.label("True Trade swaps your Pokémon. Copy Trade lets you keep it.")
        mode_row=ttk.Frame(sheet.body);mode_row.pack(fill="x",pady=2)
        ttk.Label(mode_row,text="Trade mode").pack(side="left")
        ttk.Combobox(mode_row,textvariable=mode,values=("True Trade","Copy Trade"),state="readonly",width=16).pack(side="left",padx=6)
        query=tk.StringVar(sheet.box)
        search_row=ttk.Frame(sheet.body);search_row.pack(fill="x",pady=3)
        ttk.Label(search_row,text="Find").pack(side="left",padx=(0,6))
        ttk.Entry(search_row,textvariable=query).pack(side="left",fill="x",expand=True)
        collection_list=ttk.Frame(sheet.body);collection_list.pack(fill="x",pady=4)
        tree=ttk.Treeview(collection_list,columns=("place","species","nature","ivs","shiny"),displaycolumns=("species","place","shiny"),show="headings",height=6,selectmode="browse")
        for name,w in (("place",115),("species",110),("nature",85),("ivs",95),("shiny",55)):
            tree.heading(name,text=name.title());tree.column(name,width=w,stretch=True)
        tree.pack(side="left",fill="both",expand=True)
        list_scroll=ttk.Scrollbar(collection_list,orient="vertical",command=tree.yview,style="Touch.Vertical.TScrollbar")
        list_scroll.pack(side="right",fill="y")
        tree.configure(yscrollcommand=list_scroll.set)
        rows=[]
        # Pokemon expects encrypted storage bytes; use the decoded record's fields
        # directly for display rather than passing a decrypted PK3 to it.
        from modules.pokemon import get_species_by_index
        from intelligent_hunt import NATURES
        for i,e in enumerate(entries):
            species_id=int.from_bytes(e.data[32:34],"little")
            try:name=get_species_by_index(species_id).name
            except Exception:name=f"Species {species_id}"
            pid=int.from_bytes(e.data[:4],"little"); ot=int.from_bytes(e.data[4:8],"little")
            shiny=((pid>>16)^(pid&65535)^(ot>>16)^(ot&65535))<8
            word=int.from_bytes(e.data[72:76],"little")
            ivs=[(word>>(5*j))&31 for j in range(6)]
            rows.append((i,e.location,name,NATURES[pid%25],sum(ivs),"Yes" if shiny else "No"))
        def refresh(*_):
            for item in tree.get_children():tree.delete(item)
            q=query.get().strip().casefold()
            for i,*row in rows:
                if not q or q in " ".join(map(str,row)).casefold():
                    tree.insert("", "end",iid=str(i),values=row)
        query.trace_add("write",refresh);refresh()
        selected_label=sheet.label("Tap a Pokémon above to select it.")
        def show_selection(*_):
            selected=tree.selection()
            selected_label.configure(text=("Selected: "+rows[int(selected[0])][2]+" · "+rows[int(selected[0])][1]) if selected else "Tap a Pokémon above to select it.")
        tree.bind("<<TreeviewSelect>>",show_selection)
        status=ttk.Label(sheet.footer,text="3. Select a Pokémon, then press Trade Pokémon.",wraplength=620,justify="left")
        status.pack(fill="x",pady=3)
        def running():
            return state["proc"] is not None and state["proc"].poll() is None
        def flash_receiver():
            if running() or state["flashing"]:return
            selected=port.get().strip().upper()
            if not selected:
                messagebox.showerror("Flash receiver","Connect one ESP32-S3 using its native USB port, refresh adapters, and select the COM port.",parent=sheet.box);return
            if not messagebox.askyesno("Flash ESP32-S3 receiver","This replaces the board firmware after a full verified backup. Close other radio apps, connect only the intended ESP32-S3, keep it powered and do not unplug until complete. Internet may be needed for the private flash tools. Continue?",parent=sheet.box):return
            state["flashing"]=True
            events=queue.Queue()
            flash_button.configure(state="disabled")
            def worker():
                try:
                    from receiver_flash import flash
                    events.put(("done",flash(get_base_path(),selected,lambda s:events.put(("progress",s)))))
                except Exception as exc:events.put(("error",str(exc)))
            def poll_flash():
                try:
                    while True:
                        kind,value=events.get_nowait()
                        if kind=="progress":status.configure(text=value);continue
                        state["flashing"]=False;flash_button.configure(state="normal")
                        if kind=="done":
                            port.set(value["port"])
                            status.configure(text="Receiver ready · firmware "+value["firmware"]+" · backup: "+value["backup"])
                            refresh_hardware()
                        else:
                            status.configure(text="Receiver setup stopped: "+value)
                            messagebox.showerror("Receiver setup stopped",value,parent=sheet.box)
                        return
                except queue.Empty:sheet.box.after(200,poll_flash)
            threading.Thread(target=worker,daemon=False).start()
            sheet.box.after(200,poll_flash)
        flash_button=ttk.Button(setup,text="Set up new ESP32 adapter",command=flash_receiver,style="Touch.TButton")
        flash_button.pack(fill="x",pady=5)
        port.trace_add("write",update_setup)
        update_setup()
        def queue_pc_import(source,session=None):
            from received_pc import stage_pc_record
            from celio_trade import prepare_import,PENDING
            from cloud_save import write_bytes
            if running() or state["flashing"]:raise ValueError("Finish the wireless session first.")
            ensure_no_trade()
            if context.profile is not profile or context.emulator is not emulator or snapshot(profile,emulator)!=before:
                raise ValueError("Profile changed; reopen the trading dialog after saving normally.")
            if (profile.path/PENDING).exists() or (profile.path/".cloud-import-pending.json").exists():
                raise ValueError("A save import is already queued; reopen profile first.")
            offer=None
            if session is not None:
                session=Path(session).resolve()
                if session.parent!=(profile.path/"wireless_trade_sessions").resolve():
                    raise ValueError("Choose a session from this profile.")
                raw,offer=verified_exchange(session,before)
            else:
                raw=Path(source).read_bytes()
            root=profile.path/"celio_sessions"
            root.mkdir(exist_ok=True)
            folder=Path(tempfile.mkdtemp(prefix="received-",dir=root))
            record=folder/"received.pk3"
            record.write_bytes(raw)
            obj=check_record(checker,record)
            after,box,slot=stage_pc_record(before,raw,offer)
            effect=("True Trade: remove the exact offered Pokémon at "+offer[0]+". " if offer else "Copy Trade: retain the original offer. ")
            if not messagebox.askyesno("Apply verified exchange",effect+f"Add species #{obj['species']} to PC Box {box}, Slot {slot} on next profile open. All other Pokémon remain. Confirm Switch has saved the completed trade. Pokedex flags and evolution are not changed. Continue?",parent=sheet.box):
                return
            write_bytes(folder/"before.sav",before)
            write_bytes(folder/"Trade.sav",after)
            prepare_import(profile,folder)
            status.configure(text=f"Trade ready to finish! Close and reopen this profile without saving again. Check Box {box}, Slot {slot}.")
            trade_button.configure(state="disabled")
        def import_received():
            try:
                if running():raise ValueError("Finish the wireless session first.")
                chosen=filedialog.askopenfilename(parent=sheet.box,title="Choose a received Pokemon PK3",filetypes=[("Gen III Pokemon","*.pk3")])
                if chosen:queue_pc_import(chosen)
            except Exception as exc:messagebox.showerror("PC import not queued",str(exc),parent=sheet.box)
        def finalize_exchange():
            try:
                if running():raise ValueError("Finish the wireless session first.")
                folder=state["folder"]
                if folder is None or not (folder/"received.pk3").is_file():
                    chosen=filedialog.askopenfilename(parent=sheet.box,title="Choose completed session.json",initialdir=profile.path/"wireless_trade_sessions",filetypes=[("Trade session","session.json")])
                    if not chosen:return
                    folder=Path(chosen).parent
                queue_pc_import(folder/"received.pk3",session=folder)
            except Exception as exc:messagebox.showerror("Exchange not queued",str(exc),parent=sheet.box)
        def poll_trade():
            proc=state["proc"]
            if proc is None:return
            if proc.poll() is None:
                status.configure(text="Stopping; wait for console to exit." if proc.stopping else proc.session_status())
                if proc.stopping and proc.stop_at is not None and __import__("time").monotonic()-proc.stop_at>=15:
                    status.configure(text="Stop requested; radio still busy. Exit the trading room on Switch. Stop again to request a forced exit.")
                sheet.box.after(400,poll_trade)
                return
            code=proc.finish()
            state["proc"]=None
            state["review_required"]=True
            trade_button.configure(state="disabled")
            cancel_button.configure(state="disabled")
            incoming=proc.folder/"backend-received.pk3"
            if code==0 and incoming.is_file() and not proc.stopping:
                try:
                    clean=proc.completed_exchange()
                    obj=archive_received(proc.folder,incoming,checker,clean_completion=clean)
                    if not clean:
                        status.configure(text="Received record archived; clean completion not established. No removal. Review both sides.")
                    else:
                        status.configure(text="Verified exchange archived. Save on Switch and approve the profile update.")
                        queue_pc_import(proc.folder/"received.pk3",session=proc.folder)
                except Exception as exc:
                    status.configure(text="Received file needs review: "+str(exc))
            else:
                status.configure(text=f"Wireless session ended (exit {code}). Check console and session folder before retrying. Received data, if any, is retained for manual review.")
        def launch():
            try:
                if running():return
                if (profile.path/".celio-pending.json").exists():raise ValueError("Reopen profile to finish queued PC import.")
                if state["flashing"]:raise ValueError("Wait for receiver setup to finish.")
                if state["review_required"]:raise ValueError("Check the previous trade on both devices and reopen this window before trading again.")
                if state["scanning"]:raise ValueError("Still looking for your adapter. Try again after the adapter check finishes.")
                if context.profile is not profile or context.emulator is not emulator or snapshot(profile,emulator)!=before:raise ValueError("Save changed; reopen the trading dialog.")
                ensure_no_trade()
                selected=tree.selection()
                if len(selected)!=1:raise ValueError("Tap one Pokémon in the list first.")
                offer=entries[int(selected[0])]
                name=rows[int(selected[0])][2]
                exe=locate_backend(get_base_path(),REFERENCE_DEFAULT)
                if not exe.is_file():
                    chosen=filedialog.askopenfilename(parent=sheet.box,title="Select your trusted PokeLDN executable",filetypes=[("PokeLDN executable","pokeldn.exe")])
                    if not chosen:return
                    exe=Path(chosen)
                if not port.get().strip() or state["keys"] is None:
                    if not setup.winfo_manager():toggle_setup()
                    raise ValueError("Complete Adapter setup first: choose your USB adapter and local keys.")
                selected_mode="true" if mode.get()=="True Trade" else "copy"
                effect="Your "+name+" will leave this profile after a verified exchange." if selected_mode=="true" else "You will keep your "+name+"."
                if not messagebox.askyesno("Trade "+name+"?",effect+" On your own Switch, choose Direct Corner → Become Leader. Check the offered Pokémon on Switch before confirming. Ready to trade?",parent=sheet.box):return
                folder=prepare_export(profile.path,before,offer,checker,selected_mode)
                state["folder"]=folder
                state["proc"]=TradeProcess(exe,folder,state["keys"],port.get().strip(),game.get())
                trade_button.configure(state="disabled")
                cancel_button.configure(state="normal")
                status.configure(text="Connecting to your Switch. Accept MewBrew, sit, select and confirm on the console.")
                sheet.box.after(400,poll_trade)
            except Exception as exc:
                if state["folder"] is not None and (state["folder"]/"backend-started").exists():
                    state["review_required"]=True;trade_button.configure(state="disabled")
                messagebox.showerror("Trade stopped",str(exc),parent=sheet.box)
        def stop_trade():
            proc=state["proc"]
            if proc is None or proc.poll() is not None:return
            if proc.stopping:
                if __import__("time").monotonic()-proc.stop_at>=15 and messagebox.askyesno("Force exit","Only force exit after the console is out of the trade or the link is stuck. A completed trade may still have occurred; check both sides before retrying. Force exit?",parent=sheet.box):
                    proc.force_stop()
            elif messagebox.askyesno("Stop wireless session","If a trade is completing, let the console finish and save first. Stop the wireless session?",parent=sheet.box):
                proc.stop()
                status.configure(text="Graceful stop requested.")
        def show_folder():
            if state["folder"] is not None:
                os.startfile(str(state["folder"]))
        def receive():
            try:
                if running():raise ValueError("Finish the wireless session and normal console save first.")
                if state["folder"] is None:raise ValueError("Prepare a session first.")
                chosen=filedialog.askopenfilename(parent=sheet.box,title="Choose the received Pokémon file",filetypes=[("Gen III Pokémon","*.pk3")])
                if not chosen:return
                obj=archive_received(state["folder"],chosen,checker)
                status.configure(text=f"Received species #{obj['species']} verified and archived. No save import or deletion was performed.")
            except Exception as exc:messagebox.showerror("Review stopped",str(exc),parent=sheet.box)
        def close():
            if state["flashing"]:
                messagebox.showinfo("Receiver setup active","Keep the board connected until flashing and verification finish.",parent=sheet.box);return
            if running():
                messagebox.showinfo("Wireless trade active","Finish the trade or use Stop wireless session first.",parent=sheet.box);return
            sheet.box.destroy()
        def toggle_advanced():
            if advanced.winfo_manager():
                advanced.pack_forget();more.configure(text="More options")
            else:
                advanced.pack(fill="x",after=more);more.configure(text="Hide options")
        more=ttk.Button(sheet.body,text="More options",command=toggle_advanced)
        more.pack(anchor="w",pady=3)
        for label,callback in (("Open session folder",show_folder),("Review received file manually",receive),
                               ("Apply completed exchange",finalize_exchange),("Import PK3 (copy only)",import_received)):
            ttk.Button(advanced,text=label,command=callback).pack(fill="x",pady=2)
        details=tk.BooleanVar(sheet.box,value=False)
        ttk.Checkbutton(advanced,text="Show nature and IVs",variable=details,
            command=lambda:tree.configure(displaycolumns=("species","place","nature","ivs","shiny") if details.get() else ("species","place","shiny"))).pack(anchor="w")
        trade_button=sheet.button("Trade Pokémon",launch,True)
        cancel_button=sheet.button("Cancel Trade",stop_trade)
        cancel_button.configure(state="disabled")
        sheet.button("Close",close)
        # Auto-show setup only if required; never assume a detected adapter is flashed.
        if not port.get() or not state["keys"]:toggle_setup()
        sheet.box.protocol("WM_DELETE_WINDOW",close)
        sheet.box.bind("<Escape>",lambda _: (close(),"break")[1])
        sheet.wait()
    finally:
        gui._celio_session_active=False
        gui.inputs_enabled=old
        emulator.set_inputs(0)
