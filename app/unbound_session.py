"""Separate local-only manual session for the exact Unbound development ROM."""
import atexit
from dataclasses import asdict
from datetime import datetime
import json
from pathlib import Path
import shutil
import uuid
import time

from modules.unbound_identity import verify_unbound, UNBOUND_SHA256
from modules.unbound_monitor import SpeciesNames,SnapshotReader
from modules.unbound_hunt import EncounterTracker
from modules.unbound_auto import AutoHunt
from modules.unbound_pacing import FramePacer
from modules.unbound_targets import Targets,GiftWatch
from modules.unbound_resume import FILE_NAME,battery_fingerprint,read_checkpoint,write_checkpoint

def run_unbound(gui,profile,*,audio=True):
    import tkinter as tk
    from tkinter import ttk,messagebox
    from PIL import Image,ImageTk
    from modules.libmgba import LibmgbaEmulator,input_map,libmgba_version_string
    from modules.gui.gpu_display import GPUDisplay
    from turbo_common import ProfileLock

    verify_unbound(profile.rom.file)
    names=SpeciesNames(profile.rom.file)
    root=gui.window
    gui._reset_screen()
    gui._current_screen=None
    root.title("PugN Encounter Tools — Unbound 2.1.1.1 preview")
    root.unbind("<Control-f>")
    root.geometry("1150x810")
    root.minsize(820,660)
    root.rowconfigure(0,weight=1)
    root.columnconfigure(0,weight=1)
    frame=ttk.Frame(root,padding=10)
    frame.grid(row=0,column=0,sticky="nsew")
    frame.columnconfigure(0,weight=3)
    frame.columnconfigure(1,weight=2)
    frame.rowconfigure(1,weight=1)
    ttk.Label(frame,text="Unbound 2.1.1.1 • hunting modes",font=("Segoe UI",13,"bold")).grid(row=0,column=0,columnspan=2,sticky="w")
    display=ttk.Label(frame,anchor="center")
    display.grid(row=1,column=0,sticky="nsew",padx=(0,10))
    gpu=GPUDisplay(display)
    renderer_text=tk.StringVar(value='Display: automatic GPU')
    renderer_choice=tk.StringVar(value='auto')
    pane=ttk.Frame(frame)
    pane.grid(row=1,column=1,sticky="nsew")
    ttk.Label(pane,text="Read-only encounter monitor",font=("Segoe UI",11,"bold")).pack(anchor="w")
    telemetry=tk.StringVar(value="Waiting for game data…")
    monitor_frame=ttk.Frame(pane)
    monitor_frame.pack(fill="both",expand=True,pady=5)
    monitor=tk.Text(monitor_frame,height=10,width=35,wrap="word",state="disabled",font=("Segoe UI",10))
    scrollbar=ttk.Scrollbar(monitor_frame,orient="vertical",command=monitor.yview)
    monitor.configure(yscrollcommand=scrollbar.set)
    scrollbar.pack(side="right",fill="y")
    monitor.pack(side="left",fill="both",expand=True)
    shown_text=None
    def refresh_monitor(*_):
        nonlocal shown_text
        value=telemetry.get()
        if value==shown_text:
            return
        shown_text=value
        position=monitor.yview()[0]
        monitor.configure(state="normal")
        monitor.delete("1.0","end")
        monitor.insert("1.0",value)
        monitor.configure(state="disabled")
        monitor.yview_moveto(position)
    telemetry.trace_add("write",refresh_monitor)
    refresh_monitor()
    ttk.Label(pane,text="Ordinary single wild battles. Shiny and six-perfect-IV protection always on in auto hunt.",wraplength=320,justify="left").pack(anchor="w",pady=5)
    tracker=EncounterTracker()
    auto=AutoHunt()
    gift=GiftWatch()
    gift_targets=Targets()
    watch_shiny=tk.BooleanVar(value=True)
    watch_perfect=tk.BooleanVar(value=True)
    manual_shiny=True
    manual_perfect=True
    def refresh_watch(*_):
        nonlocal manual_shiny,manual_perfect
        manual_shiny=watch_shiny.get()
        manual_perfect=watch_perfect.get()
    watch_shiny.trace_add("write",refresh_watch)
    watch_perfect.trace_add("write",refresh_watch)
    shiny_toggle=ttk.Checkbutton(pane,text="Manual play: pause on shiny",variable=watch_shiny)
    perfect_toggle=ttk.Checkbutton(pane,text="Manual play: pause on six perfect IVs",variable=watch_perfect)
    shiny_toggle.pack(anchor="w")
    perfect_toggle.pack(anchor="w")
    hunt_status=tk.StringVar(value="Wild encounters: 0 (experimental)")
    ttk.Label(pane,textvariable=hunt_status,wraplength=320,justify="left").pack(anchor="w",pady=5)
    auto_status=tk.StringVar(value="Auto hunt: stopped")
    options=ttk.LabelFrame(pane,text="Hunting setup",padding=5)
    options.pack(fill="x",pady=4)
    mode=tk.StringVar(value="Smart grass")
    mode_box=ttk.Combobox(options,textvariable=mode,values=("Smart grass","Spin","Manual trigger","Two tiles"),state="readonly")
    mode_box.pack(fill="x")
    help_text=tk.StringVar()
    ttk.Label(options,textvariable=help_text,wraplength=320,justify="left").pack(anchor="w",pady=3)
    direction=tk.StringVar(value="Left")
    direction_box=ttk.Combobox(options,textvariable=direction,values=("Left","Right","Up","Down"),state="readonly",width=12)
    def mode_changed(*_):
        descriptions={"Smart grass":"Stand on encounter grass. Automatically patrols safe nearby tiles.",
                      "Spin":"Stand still on grass. Turns in place without walking.",
                      "Manual trigger":"You initiate ordinary wild battles. Bot checks targets and runs; special encounters stop.",
                      "Two tiles":"Original fallback: stand on grass and choose adjacent grass direction."}
        help_text.set(descriptions[mode.get()])
        if mode.get()=="Two tiles":direction_box.pack(anchor="w")
        else:direction_box.pack_forget()
    mode_box.bind("<<ComboboxSelected>>",mode_changed)
    mode_changed()
    ttk.Label(options,text="Additional stop targets (either matches):").pack(anchor="w")
    target_species=tk.StringVar()
    target_ivs=tk.StringVar(value="0")
    target_row=ttk.Frame(options)
    target_row.pack(fill="x")
    ttk.Label(target_row,text="Species:").pack(side="left")
    species_entry=ttk.Entry(target_row,textvariable=target_species,width=15)
    species_entry.pack(side="left",fill="x",expand=True)
    ttk.Label(target_row,text="31 IVs:").pack(side="left",padx=(4,1))
    iv_box=ttk.Combobox(target_row,textvariable=target_ivs,values=tuple(str(i) for i in range(7)),state="readonly",width=3)
    iv_box.pack(side="left")
    ttk.Label(options,text="Blank species / 0 IVs = no additional filter.",wraplength=320).pack(anchor="w")
    escape_row=ttk.Frame(options)
    escape_row.pack(fill="x",pady=2)
    ttk.Label(escape_row,text="Max Run attempts:").pack(side="left")
    escape_attempts=tk.StringVar(value="3")
    escape_box=ttk.Combobox(escape_row,textvariable=escape_attempts,values=("1","2","3","4","5"),width=3,state="readonly")
    escape_box.pack(side="left",padx=4)
    ttk.Label(options,text="Retries stop at 50% HP or less, or if the menu is unrecognized.",wraplength=320).pack(anchor="w")
    gift_status=tk.StringVar(value="Starter/gift watch: off (manual selection; no resets)")
    ttk.Label(options,textvariable=gift_status,wraplength=320).pack(anchor="w",pady=2)
    ttk.Label(pane,textvariable=auto_status,wraplength=320).pack(anchor="w",pady=4)
    controls=ttk.Frame(frame)
    controls.grid(row=2,column=0,columnspan=2,sticky="ew")
    ttk.Label(controls,text="Arrows • Z=A • X=B • Enter=Start • Backspace=Select • A=L • S=R").pack(anchor="w")
    ttk.Label(controls,text="Resume checkpoint: every 60 seconds and on normal close. In-game Save remains separate.").pack(anchor="w")
    save_status=tk.StringVar(value="Resume: starting…")
    ttk.Label(controls,textvariable=save_status,wraplength=750).pack(anchor="w")
    render_bar=ttk.Frame(controls);render_bar.pack(fill='x')
    ttk.Label(render_bar,textvariable=renderer_text).pack(side='left')
    render_select=ttk.Combobox(render_bar,textvariable=renderer_choice,values=('auto','gpu','cpu'),state='readonly',width=6)
    render_select.pack(side='right')
    def select_renderer(_=None):
        gpu.set_mode(renderer_choice.get())
        root.focus_set()
    render_select.bind('<<ComboboxSelected>>',select_renderer)
    keymap={"up":"Up","down":"Down","left":"Left","right":"Right","z":"A","x":"B","return":"Start","backspace":"Select","a":"L","s":"R"}
    held=set()
    paused=False
    closed=False
    last=None
    frame_number=0
    last_render=0.0
    last_draw_key=None
    last_monitor=0.0
    last_hunt_update=0.0
    pacer=FramePacer()
    fps_started=time.monotonic()
    fps_frames=0
    fps_text=tk.StringVar(value="FPS: —")
    ttk.Label(controls,textvariable=fps_text).pack(side="right",padx=5)
    hunt_started=None
    emulator=None
    lock=ProfileLock(profile.path)
    try:
        save=profile.path/"current_save.sav"
        resume_path=profile.path/FILE_NAME
        runtime=libmgba_version_string()
        resume_enabled=True
        checkpoint_due=time.monotonic()+60
        last_saved_frame=-1
        closing=False
        initial_battery=battery_fingerprint(save)
        if save.is_file():
            backup=profile.path/"unbound_backups"/uuid.uuid4().hex
            backup.mkdir(parents=True)
            shutil.copy2(save,backup/save.name)
        def draw_screen():
            nonlocal last_render,last_draw_key
            if root.state()=="iconic" or not display.winfo_viewable():
                gpu.hide()
                return
            now=time.monotonic()
            mode_value=speed.get()
            interval=gpu.interval(1 if mode_value=='1x' else 0,7 if mode_value=='Turbo' else 0) if gpu.active else (1/12 if mode_value=="Turbo" else 1/30 if mode_value=="Fast" else 1/60)
            if now-last_render<interval and not paused:
                return
            w=max(240,display.winfo_width())
            h=max(160,display.winfo_height())
            scale=max(1,min(4,w//240,h//160))
            size=(240*scale,160*scale)
            draw_key=(frame_number,size,renderer_choice.get(),gpu.active)
            if draw_key==last_draw_key and not gpu.active:
                return
            if paused and now-last_render<interval:
                return
            last_render=now
            last_draw_key=draw_key
            native=emulator.get_current_screen_image()
            if gpu.present(native):
                if getattr(display,'image',None) is not None:
                    display.configure(image='');display.image=None
                if renderer_text.get()!=gpu.label:renderer_text.set(gpu.label)
                return
            if renderer_text.get()!=gpu.label:renderer_text.set(gpu.label)
            image=native.convert("RGB").resize(size,Image.Resampling.NEAREST)
            photo=getattr(display,"image",None)
            if photo is None or (photo.width(),photo.height())!=size:
                display.image=ImageTk.PhotoImage(image)
                display.configure(image=display.image)
            else:
                photo.paste(image)

        def render():
            # Frame-critical observation only: all target checks still run after
            # every emulated frame. Tk image work happens once per GUI batch.
            nonlocal frame_number,last,paused,last_monitor,fps_frames
            frame_number+=1
            fps_frames+=1
            now=time.monotonic()
            try:
                was_in_battle=bool(last and last["in_battle"])
                last=reader.snapshot()
                if auto.active and auto.mode=="Manual trigger" and last["in_battle"] and not was_in_battle:
                    clear()
                gift_match=gift.observe(last,gift_targets)
                if gift_match:
                    paused=True
                    clear()
                    pause_button.configure(text="Resume")
                    gift_button.configure(text="Arm starter/gift watch")
                    gift_status.set("TARGET FOUND — "+gift_match)
                    root.bell()
                event=tracker.observe(last,shiny=auto.active or manual_shiny,perfect=auto.active or manual_perfect)
                if event:
                    hunt_status.set(f"Wild encounters: {event.number} • {', '.join(event.names)}")
                    if event.matches:
                        stop_auto("Target found — battle preserved")
                        paused=True
                        clear()
                        pause_button.configure(text="Resume")
                        hunt_status.set(f"TARGET FOUND — paused: {', '.join(event.matches)}")
                        root.bell()
                if now-last_monitor>=0.25 or event:
                    last_monitor=now
                    lines=["Party:"]
                    for mon in last["party"]:
                        if mon:
                            lines.append(f"{mon.name} Lv{mon.level} HP {mon.hp}/{mon.max_hp} • {mon.nature_name}")
                        else:
                            lines.append("Unrecognized/empty slot")
                    lines.append("\nActive opponents:" if last["active_opponents"] else "\nNo verified active opponents")
                    for mon in last["active_opponents"]:
                        if mon:
                            lines.append(f"{mon.name} Lv{mon.level} • {mon.nature_name}")
                            lines.append(f"IVs {'/'.join(map(str,mon.ivs))} • EVs {'/'.join(map(str,mon.evs))}")
                            lines.append(f"Shiny: {'YES' if mon.possible_shiny else 'no'} • Perfect IVs: {'YES' if mon.perfect_ivs else 'no'}")
                    telemetry.set("\n".join(lines))
            except (ValueError,RuntimeError,IndexError) as exc:
                last=None
                stop_auto("Monitor error")
                paused=True
                clear()
                pause_button.configure(text="Resume")
                telemetry.set("Monitor paused: "+str(exc))
        emulator=LibmgbaEmulator(profile,render,resume_state=False,local_only=True)
        reader=SnapshotReader(emulator.read_bytes,names)
        atexit.unregister(emulator.shutdown)  # never write vanilla or crash snapshots
        emulator.set_audio_enabled(audio)
        if resume_path.is_file():
            try:
                raw,was_paused=read_checkpoint(resume_path,rom=UNBOUND_SHA256,runtime=runtime,battery=initial_battery)
                if not emulator.load_save_state(raw):
                    emulator.reset()
                    raise ValueError("mGBA rejected the checkpoint")
                last=reader.snapshot()
                paused=was_paused or last["in_battle"]
                tracker.reset(in_battle=last["in_battle"])
                last_saved_frame=frame_number
                save_status.set("Resume: restored previous session (automation off)")
            except (OSError,ValueError,RuntimeError,IndexError) as exc:
                # Keep rejected state available for diagnosis. Never copy it
                # into the battery file, and never resume an uncertain core.
                emulator.reset()
                last=None
                paused=False
                try:
                    resume_path.replace(resume_path.with_name("unbound_resume.rejected-"+uuid.uuid4().hex+".state"))
                except OSError:
                    resume_enabled=False
                save_status.set("Resume rejected; loaded game normally")
                messagebox.showwarning("Unbound resume",f"Previous checkpoint could not be restored: {exc}\nStarting from the in-game save. Rejected checkpoint retained.",parent=root)
        else:
            save_status.set("Resume: no previous checkpoint; in-game save loaded")

        def save_resume():
            nonlocal checkpoint_due,last_saved_frame
            checkpoint_due=time.monotonic()+60
            if not resume_enabled:
                raise OSError("Resume disabled to preserve a rejected checkpoint.")
            raw=emulator.get_save_state()
            write_checkpoint(resume_path,raw,rom=UNBOUND_SHA256,runtime=runtime,
                             battery=battery_fingerprint(save),paused=paused or bool(last and last["in_battle"]))
            last_saved_frame=frame_number
            save_status.set("Resume checkpoint saved "+time.strftime("%H:%M:%S"))

        def save_now():
            try:
                save_resume()
            except (OSError,ValueError,RuntimeError) as exc:
                save_status.set("Resume save failed: "+str(exc))
                messagebox.showerror("Resume checkpoint",str(exc),parent=root)
            root.focus_set()

        def press(event):
            key=event.keysym.lower()
            if key=="escape" and auto.active:
                stop_auto("Stopped by user")
                return "break"
            # Typing target names or navigating comboboxes must never send
            # GBA controller keys to the game.
            if event.widget.winfo_class() in ("TEntry","Entry","TCombobox","Text"):
                return
            if key in keymap and auto.active:
                if auto.mode!="Manual trigger" or not last or last["in_battle"]:
                    stop_auto("Manual input — auto hunt stopped")
                    return "break"
            if key in keymap and not paused:
                held.add(key)
                emulator.hold_button(keymap[key])
                return "break"
        def release(event):
            key=event.keysym.lower()
            if key in keymap:
                held.discard(key)
                emulator.release_button(keymap[key])
                if event.widget.winfo_class() not in ("TEntry","Entry","TCombobox","Text"):
                    return "break"
        def clear(*_):
            held.clear()
            emulator.reset_held_buttons()
        root.bind("<KeyPress>",press)
        root.bind("<KeyRelease>",release)
        root.bind("<FocusOut>",clear)
        def stop_auto(reason):
            auto.stop(reason)
            clear()
            auto_status.set(f"{reason} • Escapes: {auto.escapes}")
            auto_button.configure(text="Start auto hunt")
            shiny_toggle.configure(state="normal")
            perfect_toggle.configure(state="normal")
            direction_box.configure(state="readonly")
            mode_box.configure(state="readonly")
            species_entry.configure(state="normal")
            iv_box.configure(state="readonly")
            escape_box.configure(state="readonly")
            gift_button.configure(state="normal")

        def toggle():
            nonlocal paused
            if auto.active:
                stop_auto("Paused by user")
            paused=not paused
            pacer.reset(time.monotonic())
            clear()
            pause_button.configure(text="Resume" if paused else "Pause")
        pause_button=ttk.Button(controls,text="Resume" if paused else "Pause",command=toggle)
        pause_button.pack(side="left",pady=6)
        speed=tk.StringVar(value="1x")
        def change_speed(event=None):
            chosen=speed.get()
            fast=chosen!="1x"
            emulator.set_throttle(not fast)
            emulator.set_audio_enabled(audio and sound_enabled.get() and not fast)
            if not emulator.set_render_frameskip(7 if chosen=="Turbo" else 0):
                if chosen=="Turbo":
                    speed.set("Fast")
                    messagebox.showinfo("Turbo unavailable","This emulator build does not expose native render skipping. Fast mode remains enabled.",parent=root)
            pacer.reset(time.monotonic())
            root.focus_set()
        ttk.Label(controls,text="Speed:").pack(side="left",padx=(8,2))
        speed_box=ttk.Combobox(controls,textvariable=speed,values=("1x","Fast","Turbo"),state="readonly",width=7)
        speed_box.pack(side="left")
        speed_box.bind("<<ComboboxSelected>>",change_speed)
        sound_enabled=tk.BooleanVar(value=audio)
        ttk.Checkbutton(controls,text="Sound",variable=sound_enabled,command=change_speed).pack(side="left",padx=4)
        ttk.Label(pane,text="Turbo skips rendering 7 of every 8 frames, not emulation or target checks. Display may trail the live monitor.",wraplength=320).pack(anchor="w",pady=3)
        def selected_targets():
            value=target_species.get().strip()
            if value and not any(names.name(i) and names.name(i).casefold()==value.casefold() for i in range(1,1294)):
                raise ValueError("Species must match a name in this ROM (e.g. Pikachu).")
            return Targets(value,int(target_ivs.get()))

        def toggle_gift():
            nonlocal gift_targets
            if gift.active:
                gift.active=False
                gift_button.configure(text="Arm starter/gift watch")
                gift_status.set("Starter/gift watch: off")
                return
            try:
                if auto.active:raise ValueError("Stop auto hunt first.")
                current=reader.snapshot()
                if current["in_battle"]:raise ValueError("Arm outside battle, before obtaining a starter or gift.")
                gift_targets=selected_targets()
                gift.arm(current["party"])
                gift_button.configure(text="Disarm starter/gift watch")
                gift_status.set("Armed: new party targets pause the emulator")
                root.focus_set()
            except (ValueError,RuntimeError) as exc:
                messagebox.showinfo("Starter/gift watch",str(exc),parent=root)
        gift_button=ttk.Button(options,text="Arm starter/gift watch",command=toggle_gift)
        gift_button.pack(fill="x",pady=2)
        def toggle_auto():
            nonlocal paused,last,hunt_started
            if auto.active:
                stop_auto("Stopped by user")
                return
            try:
                last=reader.snapshot()
                if not last["party"] or not last["party"][0] or last["party"][0].hp==0:
                    raise ValueError("A healthy lead Pokémon is required.")
                if gift.active:raise ValueError("Disarm starter/gift watch first.")
                auto.start(emulator.read_bytes,direction.get(),mode=mode.get(),targets=selected_targets(),max_attempts=int(escape_attempts.get()))
                clear()
                paused=False
                pacer.reset(time.monotonic())
                pause_button.configure(text="Pause")
                auto_button.configure(text="Stop auto hunt")
                shiny_toggle.configure(state="disabled")
                perfect_toggle.configure(state="disabled")
                direction_box.configure(state="disabled")
                mode_box.configure(state="disabled")
                species_entry.configure(state="disabled")
                iv_box.configure(state="disabled")
                escape_box.configure(state="disabled")
                gift_button.configure(state="disabled")
                hunt_started=time.monotonic()
                auto_status.set(f"{auto.mode} • Esc stops")
                root.focus_set()
            except (ValueError,RuntimeError,KeyError) as exc:
                messagebox.showinfo("Auto hunt",str(exc),parent=root)
        auto_button=ttk.Button(pane,text="Start auto hunt",command=toggle_auto)
        auto_button.pack(anchor="w",fill="x",pady=4)
        def reset_count():
            tracker.reset(in_battle=bool(last and last["in_battle"]))
            hunt_status.set("Wild encounters: 0")
        ttk.Button(controls,text="Reset counter",command=reset_count).pack(side="left",padx=5)
        ttk.Button(controls,text="Save progress",command=save_now).pack(side="left",padx=5)
        def report():
            if last is None:
                messagebox.showinfo("Unbound monitor","Wait until the monitor has a reading.",parent=root)
                return
            doc={"rom_version":"2.1.1.1","status":"experimental read-only",
                 **{k:[asdict(mon) if mon else None for mon in v] if isinstance(v,list) else v for k,v in last.items()}}
            dest=profile.path/"unbound_monitor.json"
            dest.write_text(json.dumps(doc,indent=2),encoding="utf-8")
            messagebox.showinfo("Local diagnostic",f"Report saved to {dest}. No ROM or save bytes are included.",parent=root)
        ttk.Button(controls,text="Save monitor report",command=report).pack(side="left",padx=8)
        def close():
            nonlocal closed,closing
            if closed or closing:
                return
            closing=True
            if auto.active:
                stop_auto("Stopped for close")
            clear()
            try:
                save_resume()
            except (OSError,ValueError,RuntimeError) as exc:
                save_status.set("Resume save failed: "+str(exc))
                if not messagebox.askyesno("Resume save failed",f"{exc}\nClose without a new resume checkpoint? Your in-game save remains separate.",parent=root):
                    closing=False
                    return
            auto.stop("Session closed")
            closed=True
            gpu.close()
            root.destroy()
        root.protocol("WM_DELETE_WINDOW",close)
        def tick():
            nonlocal paused,fps_started,fps_frames,last,last_saved_frame,last_hunt_update
            if closed:
                return
            try:
                now=time.monotonic()
                fast=speed.get()!="1x"
                # Time-bounded batches amortize Tk scheduling overhead without
                # skipping a single bot decision, even when the window is hidden.
                deadline=now+0.020
                count=0 if paused or closing else (64 if fast else pacer.due(now))
                executed=0
                for _ in range(count):
                    if paused or (fast and executed and time.monotonic()>=deadline):
                        break
                    if auto.active:
                        # No emulation occurs between the preceding frame callback
                        # and this decision, so its snapshot is current.
                        current=last if last is not None else reader.snapshot()
                        lead=current["party"][0] if current["party"] else None
                        if not lead or lead.hp==0:
                            auto.stop("Lead unavailable or fainted")
                            action=None
                        else:
                            action=auto.step(emulator.read_bytes,current)
                        if not auto.active:
                            stop_auto(auto.status)
                            if "Target found" in auto.status:
                                hunt_status.set(auto.status)
                            paused=True
                            pause_button.configure(text="Resume")
                            root.bell()
                            break
                        if action:
                            emulator.press_button(action)
                    if fast:
                        emulator.run_fast_frame()
                    else:
                        emulator.run_single_frame(external_pacing=True)
                    executed+=1
                now=time.monotonic()
                if auto.active and now-last_hunt_update>=0.25:
                    last_hunt_update=now
                    elapsed=max(1,now-hunt_started)
                    auto_status.set(f"{auto.mode} • Escapes: {auto.escapes} • Retries: {auto.retries} • {auto.escapes*3600/elapsed:.0f} escapes/hr")
                if not fast:
                    pacer.advance(executed,now)
                if executed or paused:
                    draw_screen()
                # Save after completed frames, not inside the emulation callback.
                # A newly paused battle/target is checkpointed immediately.
                if resume_enabled and not closing and frame_number!=last_saved_frame and (now>=checkpoint_due or paused):
                    try:
                        save_resume()
                    except (OSError,ValueError,RuntimeError) as exc:
                        save_status.set("Resume autosave failed: "+str(exc))
                        last_saved_frame=frame_number
                if now-fps_started>=1:
                    fps_text.set(f"FPS: {fps_frames/(now-fps_started):.1f}" if not paused else "Paused")
                    fps_started=now
                    fps_frames=0
                if paused or closing:
                    root.after(80,tick)
                elif fast:
                    # Yield to pending Tk redraw/input events, then schedule a
                    # zero-delay timer rather than pay a coarse Windows 1ms timer.
                    root.after_idle(lambda:root.after(0,tick))
                else:
                    root.after(pacer.delay_ms(time.monotonic()),tick)
            except Exception as exc:
                clear()
                messagebox.showerror("Unbound preview",str(exc),parent=root)
                # No automatic checkpoint after an unexpected emulation error.
                root.destroy()
        display.bind("<Button-1>",lambda _:root.focus_set())
        root.focus_set()
        pacer.reset(time.monotonic())
        root.after(1,tick)
        root.mainloop()
    finally:
        gpu.close()
        # The core manages battery saves independently. Only the explicit,
        # validated Unbound checkpoint path is used for resume.
        if emulator is not None:
            emulator.reset_held_buttons()
            stream=emulator._audio_stream
            if stream is not None:
                stream.stop(ignore_errors=True)
                stream.close(ignore_errors=True)
        lock.close()
