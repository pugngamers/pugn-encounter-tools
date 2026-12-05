"""Interactive preflight; the original GUI is closed before any worker starts."""
import os, shutil, subprocess, sys, time, uuid
from pathlib import Path
from turbo_common import ROOT, ENV, FILES, atomic_json, digest, collection_ids, validate_state
WILD = {'Spin', 'Sweet Scent', 'Fishing'}


def route_species(mode):
    from modules.map import get_wild_encounters_for_map
    from modules.player import get_player_avatar, get_player
    avatar = get_player_avatar()
    table = get_wild_encounters_for_map(*avatar.map_group_and_number)
    if table is None: return [], ''
    if mode == 'Fishing':
        rod = get_player().registered_item
        if rod is None or rod.name not in ('Old Rod','Good Rod','Super Rod'):
            raise ValueError('Register your desired fishing rod in the game first, then start Fishing.')
        slots = getattr(table, rod.name.lower().replace(' ','_') + '_encounters')
        method = rod.name
    else:
        slots = table.surf_encounters if avatar.is_in_water else table.land_encounters
        method = 'Surfing' if avatar.is_in_water else 'Grass / land'
    return sorted({slot.species.name for slot in slots}), method


def choose_options(mode, starter=None):
    import tkinter as tk
    from tkinter import ttk
    from modules.context import context
    from responsive_ui import Sheet
    names, method = route_species(mode) if mode in WILD else ([], '')
    if mode in WILD and not names: raise ValueError('No encounter species found for this map and method.')
    title=mode + (' • ' + method if method else '') + (' • ' + starter if starter else '')
    sheet=Sheet(context.gui.window,'PokéBot • Hunt setup','1 / 2   Choose your hunt',title)
    box=sheet.box; pane=sheet.body
    flags={}
    if names:
        sheet.label('Shiny targets',section=True)
        sheet.label('Only checked species will qualify as shiny targets. Scroll for more options.')
        for name in names:
            flag=tk.BooleanVar(box,value=True); flags[name]=flag
            ttk.Checkbutton(pane,text=name,variable=flag,style='Touch.TCheckbutton').pack(fill='x')
        row=ttk.Frame(pane); row.pack(fill='x',pady=4)
        for label,value in [('Select all',True),('Clear all',False)]:
            ttk.Button(row,text=label,style='Touch.TButton',command=lambda v=value:[f.set(v) for f in flags.values()]).pack(side='left',expand=True,fill='x',padx=2)
    sheet.label('Always keep perfect IVs (6 × 31), even when not shiny.',pady=(8,10))
    sheet.label('Performance',section=True)
    auto=tk.BooleanVar(box,value=True); retune=tk.BooleanVar(box,value=False); count=tk.StringVar(box,value='2')
    ttk.Checkbutton(pane,text='Auto-optimize worker count',variable=auto,style='Touch.TCheckbutton').pack(fill='x')
    sheet.label('Recommended: measure eligible unique encounters and choose a worker count based on real throughput.')
    refresh=ttk.Checkbutton(pane,text='Re-test this computer',variable=retune,style='Touch.TCheckbutton'); refresh.pack(fill='x')
    sheet.label('Manual worker count (1–35)')
    manual=ttk.Spinbox(pane,from_=1,to=35,textvariable=count,width=8,state='disabled',font=('Segoe UI',12)); manual.pack(anchor='w',ipady=6)
    def toggle(*_):
        manual.configure(state='disabled' if auto.get() else 'normal')
        refresh.configure(state='normal' if auto.get() else 'disabled')
    auto.trace_add('write',toggle)
    result={}; summary=tk.StringVar(box); error=tk.StringVar(box)
    def refresh_summary(*_):
        selected=sum(f.get() for f in flags.values())
        summary.set((f'{selected} of {len(flags)} shiny targets' if selected else 'Perfect IVs only') if flags else 'Shiny or perfect IV encounter')
    for f in flags.values(): f.trace_add('write',refresh_summary)
    refresh_summary()
    ttk.Label(sheet.footer,textvariable=summary,style='Section.TLabel').pack(anchor='w')
    ttk.Label(sheet.footer,textvariable=error,wraplength=350).pack(anchor='w')
    def start():
        try:
            n=35 if auto.get() else int(count.get())
            if not 1<=n<=35: raise ValueError('Choose 1–35 instances.')
            result.update(count=n,auto_tune=auto.get(),retune=retune.get(),targets=[name for name,f in flags.items() if f.get()] if flags else None)
            box.destroy()
        except ValueError: error.set('Enter a whole number from 1 to 35.')
    sheet.button('Continue to Poké Balls',start,True)
    sheet.button('Cancel hunt',box.destroy)
    sheet.wait(); return result or None


def launch(mode, starter=None):
    from modules.context import context
    from tkinter import messagebox
    from poke_ball_manager import ask_before_hunt
    if os.environ.get(ENV): return False
    try:
        from modules.memory import get_game_state, GameState
        if (context.profile.path / ".cloud-import-pending.json").exists():
            raise ValueError("A cloud JSON restore is queued. Reopen the profile or cancel it in Cloud saves before hunting.")
        if get_game_state() != GameState.OVERWORLD:
            raise ValueError('Start from the overworld, outside menus and battles.')
        if not context.rom.is_frlg:
            raise ValueError('Background promotion is currently validated for FireRed/LeafGreen only.')
        reset_mode=mode in ('Starters','Static Soft Resets','Static Gift Resets')
        if reset_mode:
            from modules.save_data import get_save_data
            if get_save_data() is None: raise ValueError('Save in-game at the correct encounter first.')
            if not messagebox.askyesno('Before resetting','Reset hunts use the last in-game save. Have you saved at the correct encounter with the desired balls?',parent=context.gui.window):
                context.set_manual_mode(); return False
        opts = choose_options(mode, starter)
        if opts is None or not ask_before_hunt(options=opts, mode=mode, starter=starter, reset_mode=reset_mode):
            context.set_manual_mode(); return False
        source = context.profile.path
        # Snapshot live game; reset modes use the last in-game flash save.
        batch = uuid.uuid4().hex
        folder = ROOT / 'shared_monitor_data' / 'turbo' / batch
        folder.mkdir(parents=True,exist_ok=False)
        # Snapshot at a safe frame. Do not close the main window until the
        # supervisor was successfully started.
        context.emulator.reset_held_buttons()
        context.emulator.shutdown()
        if any(not (source/n).is_file() for n in FILES): raise RuntimeError('Missing main save or state')
        flash = context.emulator.read_save_data()
        validate_state(source/FILES[1])
        collection_ids(flash)
        collection_ids((source/FILES[0]).read_bytes())
        # Snapshot flash from emulator separately; do not overwrite main flash.
        (folder/'baseline.sav').write_bytes(flash)
        shutil.copy2(source/FILES[1],folder/'baseline.ss1')
        import psutil
        config = dict(opts,mode=mode,starter=starter,source=source.name,batch=batch,
                      rom=f'{context.rom.game_code}-{context.rom.language.value}-{context.rom.revision}',
                      parent=os.getpid(),parent_created=psutil.Process().create_time(),
                      expected={n:digest(source/n) for n in FILES}, started=time.time(), started_monotonic=time.monotonic())
        atomic_json(folder/'config.json',config)
        env=os.environ.copy()
        for key in list(env):
            if key.startswith('POKEBOT_') and ('BATCH' in key or key in ('POKEBOT_GRID_COMPACT','POKEBOT_STARTER_CHOICE')): env.pop(key,None)
        env.update(PYTHONIOENCODING='utf-8:replace', PYTHONUTF8='1', POKEBOT_QUIET_START='1')
        with (folder/'supervisor.log').open('ab') as log:
            subprocess.Popen([sys.executable,str(ROOT/'turbo_supervisor.py'),str(folder)],cwd=ROOT,env=env,
                             stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,
                             creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        # Only this main game instance exits; Windows releases its profile lock.
        context.emulator=None
        os._exit(0)
    except Exception as exc:
        context.set_manual_mode()
        messagebox.showerror('Background hunt',str(exc),parent=context.gui.window)
        return False
