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
    from trade_save_guard import ensure_no_trade,ensure_owned_wireless_trade
    from responsive_ui import Sheet,InlinePage,design_palette
    from trade_workspace import TradeWorkspace,trade_page_width,matching_rows,trade_readiness,trade_effect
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
        "Choose a Pokémon. Trade with your Switch. Get your new Pokémon.",preferred=(1200,800),inline=True)
    if isinstance(sheet.box,InlinePage):sheet.box.page_width_policy=trade_page_width
    style=ttk.Style(sheet.box)
    style.configure("TradeTarget.TLabel",font=("Segoe UI",19,"bold"))
    style.configure("Trade.Primary.TButton",font=("Segoe UI",12,"bold"),padding=(14,11))
    style.configure("TradeWarning.TLabel",foreground=design_palette(sheet.box)["warning"],font=("Segoe UI",11,"bold"))
    gui.inputs_enabled=False
    owner=object()
    gui._wireless_trade_owner=owner
    gui._celio_session_active=True
    from wireless_backend import TradeProcess,configured_keys,detected_ports,locate_backend,refreshed_selection
    state={"folder":None,"proc":None,"keys":configured_keys(),"flashing":False,"scanning":True,"review_required":False,"pending":False,"received":None}
    from radio_platform import inspect
    # Query only when trading opens, never on the emulator frame loop.
    # Start with a responsive window and fill hardware details via a worker.
    ports=[]
    state["auto_port"]=""
    port=tk.StringVar(sheet.box,value="")
    mode=tk.StringVar(sheet.box,value="True Trade")
    game=tk.StringVar(sheet.box,value="leafgreen" if crc32(Path(profile.rom.file).read_bytes())==LEAFGREEN else "firered")
    try:
        emulator.set_inputs(0)
        connection=ttk.Labelframe(sheet.body,text="1. Connect your Switch",padding=(12,8))
        connection.pack(fill="x",pady=(0,10))
        connect_header=ttk.Frame(connection);connect_header.pack(fill="x")
        connect_header.columnconfigure(0,weight=1)
        setup_status=ttk.Label(connect_header,text="Checking for your USB adapter…",justify="left",wraplength=400)
        setup_status.grid(row=0,column=0,sticky="ew",padx=(0,8))
        setup_toggle=ttk.Button(connect_header,text="Adapter setup",style="Touch.TButton")
        setup_toggle.grid(row=0,column=1,sticky="e")
        connect_header.bind("<Configure>",lambda e:setup_status.configure(wraplength=max(120,e.width-setup_toggle.winfo_reqwidth()-20)))
        setup=ttk.Frame(connection,padding=(0,6))
        setup_fields=[]
        def sync_if_ready(*_):
            callback=state.get("sync")
            if callback:callback()
        def setup_label(text):
            w=ttk.Label(setup,text=text,justify="left",wraplength=400)
            w.pack(fill="x",anchor="w")
            sheet.wraps.append(w)
            return w
        def toggle_setup():
            if setup.winfo_manager():
                setup.pack_forget();setup_toggle.configure(text="Adapter setup")
            else:
                setup.pack(fill="x",pady=(6,0))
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
                text=f"{port.get().strip().upper()} selected · local keys configured. On Switch: Direct Corner → Become Leader."
            setup_status.configure(text=text)
            sync_if_ready()
        adapter=ttk.Frame(setup);adapter.pack(fill="x",pady=2)
        ttk.Label(adapter,text="USB port").pack(side="left")
        port_box=ttk.Combobox(adapter,textvariable=port,values=ports,width=10)
        port_box.pack(side="left",padx=6)
        setup_fields.append((port_box,"normal"))
        ttk.Label(adapter,text="Game").pack(side="left")
        game_box=ttk.Combobox(adapter,textvariable=game,values=("firered","leafgreen"),state="readonly",width=12)
        game_box.pack(side="left",padx=6)
        setup_fields.append((game_box,"readonly"))
        hardware_label=setup_label("Checking computer model and available radios…")
        import threading,queue
        results=queue.Queue()
        def hardware_worker():
            try:
                info=inspect()
                results.put((info,detected_ports(info),None))
            except Exception as exc:results.put((None,[],type(exc).__name__))
        def finish_hardware():
            try:info,available,error=results.get_nowait()
            except queue.Empty:
                sheet.box.after(150,finish_hardware);return
            state["scanning"]=False
            if error is not None:
                state.pop("hardware",None)
                state.pop("internal_preflight",None)
                port_box.configure(values=[])
                selected,state["auto_port"]=refreshed_selection(port.get(),state["auto_port"],[])
                port.set(selected)
                hardware_label.configure(text="Adapter detection failed: "+error+". Refresh or enter the actual COM port.")
                update_setup();return
            state["hardware"]=info
            port_box.configure(values=available)
            selected,state["auto_port"]=refreshed_selection(port.get(),state["auto_port"],available)
            if selected!=port.get():port.set(selected)
            if info["ally_x"]:
                chip=", ".join(c["chipset"] for c in info["internal_wifi"]) or "chipset not verified"
                detail="ROG Ally X detected · "+chip+". "+info["internal_status"]+". "
                detail+=("Using ESP32 fallback." if available else "Connect an ESP32 to trade in this build.")
                from ally_ldn_preflight import evaluate
                state["internal_preflight"]=evaluate(info)
                policy=state["internal_preflight"]["oem_dma_policy"].replace("_"," ")
                detail+=" OEM DMA policy: "+policy+" (not native readiness)."
            else:
                detail="USB radio: "+(", ".join(available) if available else "No compatible port automatically detected; choose the actual COM port.")
            if selected and selected not in available:
                detail+=" Selected COM port was not automatically detected; verify it before trading."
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
        refresh_button=ttk.Button(setup,text="Refresh adapters",command=refresh_hardware)
        refresh_button.pack(anchor="w",pady=2)
        setup_fields.append((refresh_button,"normal"))
        def internal_report():
            report=state.get("internal_preflight")
            if report is None:
                messagebox.showinfo("Internal radio","Refresh adapters first on the Ally X.",parent=sheet.box);return
            text=json.dumps(report,indent=2)
            sheet.box.clipboard_clear();sheet.box.clipboard_append(text)
            messagebox.showinfo("Ally X radio diagnostics","Read-only compatibility report copied to clipboard. Internal trading is not yet enabled. Paste the report for development diagnostics.",parent=sheet.box)
        threading.Thread(target=hardware_worker,daemon=True).start()
        sheet.box.after(150,finish_hardware)
        key_label=setup_label("Local keys configured" if state["keys"] else "Choose your local Switch keys file.")
        def choose_keys():
            chosen=filedialog.askopenfilename(parent=sheet.box,title="Select your own local prod.keys",filetypes=[("Switch keys","*.keys"),("All files","*.*")])
            if chosen:
                state["keys"]=Path(chosen)
                key_label.configure(text="Local keys configured")
                update_setup()
        keys_button=ttk.Button(setup,text="Choose local keys",command=choose_keys)
        keys_button.pack(anchor="w")
        setup_fields.append((keys_button,"normal"))
        workspace=TradeWorkspace(sheet.body)
        workspace.pack(fill="x")
        collection=workspace.collection
        ttk.Label(collection,text="2. Pick a Pokémon",style="Section.TLabel").pack(anchor="w",pady=(0,6))
        query=tk.StringVar(sheet.box)
        scope=tk.StringVar(sheet.box,value="All")
        search_row=ttk.Frame(collection);search_row.pack(fill="x",pady=3)
        ttk.Label(search_row,text="Find").pack(side="left",padx=(0,6))
        search_entry=ttk.Entry(search_row,textvariable=query)
        search_entry.pack(side="left",fill="x",expand=True)
        from touch_ui import attach_list_pan
        filter_row=ttk.Frame(collection);filter_row.pack(fill="x",pady=(3,6))
        filters=[]
        for i,label in enumerate(("All","Party","PC","Shiny")):
            filter_row.columnconfigure(i,weight=1)
            b=ttk.Radiobutton(filter_row,text=label,value=label,variable=scope,style="Toolbutton")
            b.grid(row=0,column=i,sticky="ew",padx=2)
            filters.append(b)
        collection_count=ttk.Label(collection,text="",style="Muted.TLabel")
        collection_count.pack(anchor="w")
        collection_list=ttk.Frame(collection);collection_list.pack(fill="x",pady=4)
        tree=ttk.Treeview(collection_list,columns=("place","species","nature","ivs","shiny"),displaycolumns=("species","place","shiny"),show="headings",height=6,selectmode="browse")
        for name,w in (("place",105),("species",135),("nature",85),("ivs",65),("shiny",60)):
            tree.heading(name,text=name.title());tree.column(name,width=w,stretch=True)
        tree.pack(side="left",fill="both",expand=True)
        list_scroll=ttk.Scrollbar(collection_list,orient="vertical",command=tree.yview,style="Touch.Vertical.TScrollbar")
        list_scroll.pack(side="right",fill="y")
        tree.configure(yscrollcommand=list_scroll.set)
        attach_list_pan(tree)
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
        selected_name=tk.StringVar(sheet.box,value="Choose a Pokémon")
        selected_details=tk.StringVar(sheet.box,value="Select a saved Pokémon from your party or PC.")
        effect_text=tk.StringVar(sheet.box)
        next_step=tk.StringVar(sheet.box)
        received_text=tk.StringVar(sheet.box,value="Received Pokémon: waiting for a completed trade.")
        workspace.label(variable=selected_name,style="TradeTarget.TLabel")
        workspace.label(variable=selected_details)
        ttk.Separator(workspace.summary).pack(fill="x",pady=(0,8))
        ttk.Label(workspace.summary,text="Trade mode",style="Section.TLabel").pack(anchor="w")
        mode_controls=[]
        for label in ("True Trade","Copy Trade"):
            b=ttk.Radiobutton(workspace.summary,text=label,variable=mode,value=label,style="Toolbutton")
            b.pack(fill="x",pady=2)
            mode_controls.append(b)
        workspace.label(variable=effect_text)
        ttk.Separator(workspace.summary).pack(fill="x",pady=(0,8))
        workspace.label(variable=received_text)
        workspace.label("Next step",style="Section.TLabel")
        workspace.label(variable=next_step,style="TradeWarning.TLabel")
        def refresh(*_):
            if state["proc"] is not None or state["review_required"] or state["pending"]:return
            selected=tree.selection()
            visible=matching_rows(rows,query.get(),scope.get())
            for item in tree.get_children():tree.delete(item)
            for i,*row in visible:tree.insert("", "end",iid=str(i),values=row)
            if selected and tree.exists(selected[0]):
                tree.selection_set(selected[0]);tree.see(selected[0])
            collection_count.configure(text=f"{len(visible)} of {len(rows)} Pokémon" if visible else "No matching Pokémon. Change the filter or search.")
            sync_if_ready()
        query.trace_add("write",refresh)
        scope.trace_add("write",refresh)
        refresh()
        tree.bind("<<TreeviewSelect>>",sync_if_ready)
        mode.trace_add("write",sync_if_ready)
        def fit_collection(e):
            workspace.resize(max(1,e.width-32))
            # Use the visible area for the list, while keeping the footer fixed.
            row_height=max(18,int(style.lookup("Treeview","rowheight") or 22))
            wide=workspace._columns==2
            available=e.height-(135 if wide else 245)-(setup.winfo_height() if setup.winfo_manager() else 0)
            count=max(5,min(18 if wide else 10,available//row_height))
            if int(tree.cget("height"))!=count:tree.configure(height=count)
        sheet.canvas.bind("<Configure>",fit_collection,add="+")
        footer_selection=tk.StringVar(sheet.box)
        footer_note=ttk.Label(sheet.footer,textvariable=footer_selection,style="Section.TLabel",justify="left",wraplength=620)
        footer_note.pack(fill="x",pady=(0,2))
        status=ttk.Label(sheet.footer,text="",wraplength=620,justify="left")
        status.pack(fill="x",pady=(0,3))
        def running():
            return state["proc"] is not None and state["proc"].poll() is None
        def flash_receiver():
            if running() or state["flashing"]:return
            selected=port.get().strip().upper()
            if not selected:
                messagebox.showerror("Flash receiver","Connect one ESP32-S3 using its native USB port, refresh adapters, and select the COM port.",parent=sheet.box);return
            if not messagebox.askyesno("Flash ESP32-S3 receiver","This replaces the board firmware after a full verified backup. Close other radio apps, connect only the intended ESP32-S3, keep it powered and do not unplug until complete. Internet may be needed for the private flash tools. Continue?",parent=sheet.box):return
            state["flashing"]=True
            sync_if_ready()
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
                        sync_if_ready()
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
        setup_fields.append((flash_button,"normal"))
        port.trace_add("write",update_setup)
        update_setup()
        def queue_pc_import(source,session=None):
            from received_pc import stage_pc_record
            from celio_trade import prepare_import,PENDING
            from cloud_save import write_bytes
            if running() or state["flashing"]:raise ValueError("Finish the wireless session first.")
            ensure_owned_wireless_trade(owner)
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
            ensure_owned_wireless_trade(owner)
            if context.profile is not profile or context.emulator is not emulator or snapshot(profile,emulator)!=before:
                raise ValueError("Profile changed during confirmation; no exchange queued.")
            write_bytes(folder/"before.sav",before)
            write_bytes(folder/"Trade.sav",after)
            prepare_import(profile,folder)
            status.configure(text=f"Trade ready to finish! Close and reopen this profile without saving again. Check Box {box}, Slot {slot}.")
            state["pending"]=True
            sync_if_ready()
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
            sync_if_ready()
            incoming=proc.folder/"backend-received.pk3"
            if code==0 and incoming.is_file() and not proc.stopping:
                try:
                    clean=proc.completed_exchange()
                    obj=archive_received(proc.folder,incoming,checker,clean_completion=clean)
                    try:received_name=get_species_by_index(obj["species"]).name
                    except Exception:received_name=f"Species {obj['species']}"
                    state["received"]=received_name
                    received_text.set("Received: "+received_name+(" · verified exchange" if clean else " · needs review"))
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
                ensure_owned_wireless_trade(owner)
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
                ensure_owned_wireless_trade(owner)
                if context.profile is not profile or context.emulator is not emulator or snapshot(profile,emulator)!=before:
                    raise ValueError("Save changed during confirmation; reopen the trading dialog.")
                folder=prepare_export(profile.path,before,offer,checker,selected_mode)
                state["folder"]=folder
                state["locked_selection"]=int(selected[0])
                state["locked_mode"]=mode.get()
                state["proc"]=TradeProcess(exe,folder,state["keys"],port.get().strip(),game.get())
                sync_if_ready()
                status.configure(text="Connecting to your Switch. Accept MewBrew, sit, select and confirm on the console.")
                sheet.box.after(400,poll_trade)
            except Exception as exc:
                if state["folder"] is not None and (state["folder"]/"backend-started").exists():
                    state["review_required"]=True;sync_if_ready()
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
            if state["proc"] is not None:
                messagebox.showinfo("Wireless trade active","Finish the trade or use Stop wireless session first.",parent=sheet.box);return
            sheet.box.destroy()
        advanced=ttk.Frame(sheet.body,padding=(8,4))
        def toggle_advanced():
            if advanced.winfo_manager():
                advanced.pack_forget();more.configure(text="More options")
            else:
                advanced.pack(fill="x",after=more);more.configure(text="Hide options")
        more=ttk.Button(sheet.body,text="More options",command=toggle_advanced)
        more.pack(anchor="w",pady=3)
        recovery_buttons=[]
        for label,callback in (("Copy Ally X radio diagnostics",internal_report),("Open session folder",show_folder),("Review received file manually",receive),
                               ("Apply completed exchange",finalize_exchange),("Import PK3 (copy only)",import_received)):
            b=ttk.Button(advanced,text=label,command=callback)
            b.pack(fill="x",pady=2);recovery_buttons.append(b)
        details=tk.BooleanVar(sheet.box,value=False)
        detail_button=ttk.Checkbutton(advanced,text="Show nature and IVs",variable=details,
            command=lambda:tree.configure(displaycolumns=("species","place","nature","ivs","shiny") if details.get() else ("species","place","shiny")))
        detail_button.pack(anchor="w")
        trade_button=ttk.Button(sheet.actions,text="Trade Pokémon",command=launch,style="Trade.Primary.TButton")
        cancel_button=ttk.Button(sheet.actions,text="Cancel trade",command=stop_trade,style="Touch.TButton")
        close_button=ttk.Button(sheet.actions,text="Back to game",command=close,style="Touch.TButton")
        action_layout=[None]
        def fit_actions(event=None):
            width=sheet.actions.winfo_width()
            buttons=(trade_button,cancel_button,close_button)
            wide=width>=sum(b.winfo_reqwidth()+10 for b in buttons)
            if wide==action_layout[0]:return
            action_layout[0]=wide
            for i in range(3):sheet.actions.columnconfigure(i,weight=0)
            for i,b in enumerate(buttons):
                b.grid(row=0 if wide else (0 if i==0 else 1),column=i if wide else max(0,i-1),
                       columnspan=2 if not wide and i==0 else 1,sticky="ew",padx=3,pady=2)
            for i in range(3 if wide else 2):sheet.actions.columnconfigure(i,weight=2 if wide and i==0 else 1)
        sheet.actions.bind("<Configure>",fit_actions)
        fit_actions()
        def sync_controls(*_):
            active=state["proc"] is not None
            busy=active or state["flashing"]
            frozen=busy or state["review_required"] or state["pending"]
            selected=tree.selection()
            locked=state.get("locked_selection") if frozen else None
            row=rows[locked] if locked is not None else (rows[int(selected[0])] if len(selected)==1 else None)
            shown_mode=state.get("locked_mode",mode.get()) if frozen else mode.get()
            name=row[2] if row else None
            selected_name.set(name or "Choose a Pokémon")
            selected_details.set((row[1]+" · "+row[3]+f" · IV total {row[4]}/186"+(" · Shiny — use care" if row[5]=="Yes" else "")) if row else "Select a saved Pokémon from your party or PC.")
            effect_text.set(trade_effect(shown_mode,name))
            enabled,step=trade_readiness(scanning=state["scanning"],flashing=state["flashing"],active=active,
                review=state["review_required"],pending=state["pending"],port=port.get(),keys=state["keys"] is not None,selection=row is not None)
            next_step.set(step)
            footer_selection.set((name or "No Pokémon selected")+" · "+shown_mode)
            if not frozen and not busy:status.configure(text=step)
            trade_button.configure(text="Trade "+name if name else "Trade Pokémon",state="normal" if enabled else "disabled")
            fit_actions()
            cancel_button.configure(state="normal" if active else "disabled")
            close_button.configure(state="disabled" if busy else "normal")
            for widget,normal in setup_fields:
                widget.configure(state="disabled" if frozen or state["scanning"] else normal)
            # Keep recovery accessible after a session, but never during one.
            for b in recovery_buttons:b.configure(state="disabled" if busy or state["pending"] else "normal")
            for b in (*mode_controls,*filters,search_entry,detail_button):
                b.configure(state="disabled" if frozen else "normal")
            tree.configure(selectmode="none" if frozen else "browse")
        state["sync"]=sync_controls
        sync_controls()
        # Auto-show setup only if required; never assume a detected adapter is flashed.
        if not port.get() or not state["keys"]:toggle_setup()
        sheet.box.protocol("WM_DELETE_WINDOW",close)
        sheet.box.bind("<Escape>",lambda _: (close(),"break")[1])
        sheet.wait()
    finally:
        gui._wireless_trade_owner=None
        gui._celio_session_active=False
        gui.inputs_enabled=old
        emulator.set_inputs(0)
