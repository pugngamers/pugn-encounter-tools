"""Opt-in isolated Celio sessions and verified raw-save exports.
No remote commands, no automatic import, no shared writable emulator file.
"""
from pathlib import Path
import os, sys, shutil, subprocess, uuid, time, socket
from cloud_save import (SAVE, STATE, RECEIPT, local_save, validate_save, newer, sha,
                        write_bytes, read_obj, rollback, atomic_json)
from turbo_common import collection_ids
ROOT=Path(__file__).resolve().parent
EXE=ROOT/'celio'/'mGBA_celio_edition.exe'
SCRIPT=ROOT/'celio'/'mGBACelioServer.lua'
PENDING='.celio-pending.json'


def snapshot(profile,emulator):
    if not profile.rom.is_frlg or profile.path.name.startswith('_'):
        raise ValueError('This feature currently supports regular FireRed / LeafGreen profiles.')
    saved=local_save(profile.path)
    if saved is None: raise ValueError('Save normally in the game first.')
    live=emulator.read_save_data()
    if saved!=live: raise ValueError('The saved file and emulator flash differ. Save normally in-game, wait for saving to finish, then retry.')
    return saved


def export_save(profile,emulator,destination):
    data=snapshot(profile,emulator); target=Path(destination).resolve()
    if target.suffix.lower()!='.sav': raise ValueError('Choose a .sav filename.')
    if ROOT.resolve() in target.parents or profile.path.resolve() in target.parents:
        raise ValueError('Export to a separate folder, not the active PokéBot installation.')
    write_bytes(target,data)
    if target.read_bytes()!=data: raise IOError('Export verification failed.')
    return validate_save(data)[0]


def create_session(profile,data):
    validate_save(data)
    folder=profile.path/'celio_sessions'/(time.strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex[:10]); folder.mkdir(parents=True)
    shutil.copyfile(profile.rom.file,folder/'Trade.gba')
    write_bytes(folder/'Trade.sav',data)
    write_bytes(folder/'before.sav',data)
    atomic_json(folder/'session.json',{'baseline':sha(data),'rom':sha((folder/'Trade.gba').read_bytes())})
    return folder


def command(folder):
    return [str(EXE),'-C',f'savegamePath={folder}','-C',f'savestatePath={folder}', '--script',str(SCRIPT),str(folder/'Trade.gba')]


def compare(before,after):
    bi,bt=validate_save(before); ai,at=validate_save(after)
    if bt!=at: raise ValueError('Trainer identity changed. Import refused.')
    if before==after: raise ValueError('No new in-game save was found. Save in FireRed / LeafGreen after the trade.')
    if not newer(ai,bi): raise ValueError('Trade save is not newer than the starting save.')
    _,bc=collection_ids(before); _,ac=collection_ids(after)
    return bi,ai,sum(bc.values()),sum(ac.values()),sum((bc-ac).values()),sum((ac-bc).values())


def prepare_import(profile,folder):
    if (profile.path/'.cloud-import-pending.json').exists(): raise ValueError('A cloud JSON restore is queued. Finish or cancel it before trading.')
    path=profile.path; before=(folder/'before.sav').read_bytes(); after=(folder/'Trade.sav').read_bytes()
    info=compare(before,after)
    if local_save(path)!=before: raise ValueError('Main save changed since this trade began. No import performed.')
    write_bytes(folder/'approved.sav',after)
    atomic_json(path/PENDING,{'session':folder.name,'before':sha(before),'after':sha(after),'saved_at_ns':time.time_ns()})
    return info


def apply_pending(path):
    path=Path(path); marker=path/PENDING; item=read_obj(marker)
    if item is None: return ''
    name=item.get('session','')
    if not isinstance(name,str) or Path(name).name!=name or name in ('','.','..') or '/' in name or '\\' in name: raise ValueError('Invalid trade session reference.')
    folder=path/'celio_sessions'/name
    if folder.is_symlink() or (folder/'approved.sav').is_symlink(): raise ValueError('Invalid trade session path.')
    before=(folder/'before.sav').read_bytes(); data=(folder/'approved.sav').read_bytes()
    if sha(before)!=item['before'] or sha(data)!=item['after']: raise ValueError('Trade import checksum mismatch.')
    info=compare(before,data); old=local_save(path)
    if old==data and not (path/STATE).exists():
        _mark_trade_clock(path,data,item)
        marker.unlink(); return f'Celio save #{info[1]} already imported.'
    if old!=before: raise ValueError('Main save changed before import. Both saves retained; no automatic replacement.')
    # Use existing cloud rollback journal format, so startup recovery also covers power loss.
    backup=path/'cloud_backups'/('celio-'+uuid.uuid4().hex); backup.mkdir(parents=True)
    existed=[]
    for n in (SAVE,STATE,RECEIPT):
        p=path/n
        if p.exists(): write_bytes(backup/n,p.read_bytes()); existed.append(n)
    atomic_json(backup/'restore.json',{'state':'prepared','existed':existed})
    try:
        (path/STATE).unlink(missing_ok=True); write_bytes(path/SAVE,data)
        if local_save(path)!=data: raise IOError('Trade import verification failed.')
        atomic_json(backup/'restore.json',{'state':'complete','existed':existed,'celio':name})
    except BaseException:
        rollback(path,backup); raise
    _mark_trade_clock(path,data,item)
    marker.unlink()
    return f'Celio save #{info[1]} imported. Main save backed up. Continue in-game; review cloud sync before switching devices.'


def _mark_trade_clock(path,data,item):
    from cloud_save import mark_saved, valid_clock
    if valid_clock(item.get('saved_at_ns')): mark_saved(path,data,item['saved_at_ns'])


def port_busy():
    # Bind test does not connect to the Lua WebSocket and therefore cannot start a session.
    with socket.socket() as s:
        if os.name=='nt' and hasattr(socket,'SO_EXCLUSIVEADDRUSE'): s.setsockopt(socket.SOL_SOCKET,socket.SO_EXCLUSIVEADDRUSE,1)
        try: s.bind(('127.0.0.1',51784))
        except OSError: return True
    return False


def export_ui(parent):
    from tkinter import filedialog,messagebox
    from modules.context import context
    try:
        if context.bot_mode!='Manual': raise ValueError('Stop hunting before exporting.')
        data=snapshot(context.profile,context.emulator); idx=validate_save(data)[0]
        target=filedialog.asksaveasfilename(parent=parent,title='Export in-game save',defaultextension='.sav',initialfile=f'{context.profile.path.name}_Save{idx}.sav',filetypes=[('GBA save','*.sav')])
        if target:
            export_save(context.profile,context.emulator,target)
            messagebox.showinfo('Save exported',f'Verified save #{idx} exported. Original profile unchanged.',parent=parent)
    except Exception as e: messagebox.showerror('Export save',str(e),parent=parent)


def trading_ui(parent):
    from tkinter import ttk,messagebox
    from modules.context import context
    from modules.memory import get_game_state,GameState
    from responsive_ui import Sheet
    import webbrowser
    if os.name!='nt': messagebox.showinfo('Celio trading','The supplied Celio executable requires Windows.',parent=parent); return
    try:
        if context.bot_mode!='Manual' or get_game_state()!=GameState.OVERWORLD: raise ValueError('Use Manual mode in the overworld. Save normally before trading.')
        if (context.profile.path/PENDING).exists(): raise ValueError('An approved trade is pending. Close and reopen your profile first.')
        data=snapshot(context.profile,context.emulator)
        if port_busy(): raise ValueError('Port 51784 is already in use. Close other Celio sessions first.')
        if not EXE.is_file() or not SCRIPT.is_file():
            from tkinter import filedialog
            if not messagebox.askyesno('Optional Celio components','Celio is not distributed in this release. Select your own compatible Celio mGBA executable and Lua script? Only use trusted files.',parent=parent): return
            binary=filedialog.askopenfilename(parent=parent,title='Choose Celio mGBA',filetypes=[('Windows executable','*.exe')])
            if not binary: return
            lua=filedialog.askopenfilename(parent=parent,title='Choose Celio Lua script',filetypes=[('Lua script','*.lua')])
            if not lua: return
            b=Path(binary).read_bytes(); raw=Path(lua).read_bytes(); commit=b'3da13060a586f2da8eb4ecbb167f642e2e4889c2'
            if not b.startswith(b'MZ') or commit not in b or commit not in raw or raw.count(b'socket.bind(nil , opts.port)')!=1: raise ValueError('Unsupported Celio build or script. Use the matching trusted edition.')
            EXE.parent.mkdir(exist_ok=True); write_bytes(EXE,b); write_bytes(SCRIPT,raw.replace(b'socket.bind(nil , opts.port)',b'socket.bind("127.0.0.1", opts.port)'))
    except Exception as e: messagebox.showerror('Celio trading',str(e),parent=parent); return
    profile=context.profile; sheet=Sheet(parent,'Celio trading','Celio trading','Your main game is paused during this session.',preferred=(650,680))
    sheet.label('1. Start trading',section=True); sheet.label('Creates a private local copy of your ROM and saved game. The supplied third-party emulator and Lua script start together. Scan the executable with Windows Security before first use.')
    sheet.label('2. Connect and trade',section=True); sheet.label('Open the Celio website, connect to the local mGBA client, then follow its session instructions. Verify your trainer and party before trading. Try ordinary Pokémon first.')
    sheet.label('3. Save and return',section=True); sheet.label('After trading, save normally in-game and close the Celio emulator. Review the resulting save before applying it. A trade may intentionally remove Pokémon from your collection.')
    status=sheet.label('Ready — no trading process started.',section=True,pady=8)
    state={'folder':None,'proc':None,'approved':False,'job':None}
    def running(): return state['proc'] is not None and state['proc'].poll() is None
    def poll():
        if not sheet.box.winfo_exists(): return
        if running():
            try:
                import psutil
                listening=any(c.status==psutil.CONN_LISTEN and c.laddr.port==51784 and c.laddr.ip=='127.0.0.1' for c in psutil.Process(state['proc'].pid).net_connections(kind='tcp'))
            except Exception: listening=False
            status.configure(text=('Local Celio server listening on 127.0.0.1:51784 — connect through the Celio website.' if listening else 'Celio emulator running — waiting for local server. Check the script console if this persists.'))
            state['job']=sheet.box.after(750,poll)
        else:
            status.configure(text='Celio closed — review and import the saved result, or keep the original.')
            import_btn.state(['!disabled']); close_btn.state(['!disabled'])
    def launch():
        if state['folder'] is not None:return
        if not messagebox.askyesno('Start Celio','Run the supplied third-party Celio emulator and local WebSocket script? Your main save stays isolated.',parent=sheet.box):return
        try:
            if port_busy(): raise ValueError('Port 51784 is already in use.')
            folder=create_session(profile,data); state['folder']=folder
            state['proc']=subprocess.Popen(command(folder),cwd=folder)
            start_btn.state(['disabled']); browser_btn.state(['!disabled']); close_btn.state(['disabled']); poll()
        except Exception as e: status.configure(text=f'Launch failed: {e}. Any created files were retained.'); start_btn.state(['disabled'])
    def close():
        if running(): messagebox.showinfo('Celio still running','Save in-game and close the Celio window first.',parent=sheet.box); return
        if state['job'] is not None:
            try: sheet.box.after_cancel(state['job'])
            except Exception: pass
        sheet.box.destroy()
    def review():
        if running() or not state['folder']:return
        try:
            folder=state['folder']; info=compare(data,(folder/'Trade.sav').read_bytes())
            bi,ai,bc,ac,lost,added=info
            if not messagebox.askyesno('Review trade save',f'Save #{bi} → #{ai}\nPokémon: {bc} → {ac}\nRemoved identities: {lost}\nAdded identities: {added}\n\nConfirm these are your intended trades. The old save will be backed up. PokéBot will close; reopen this profile to apply the result.',parent=sheet.box):return
            prepare_import(profile,folder); state['approved']=True; close()
        except Exception as e: messagebox.showerror('Trade import not applied',str(e),parent=sheet.box)
    start_btn=ttk.Button(sheet.body,text='Start Celio trading',command=launch,style='Primary.TButton'); start_btn.pack(fill='x',pady=4)
    browser_btn=ttk.Button(sheet.body,text='Open Celio website',command=lambda:webbrowser.open('https://celio.gblink.io/'),style='Touch.TButton'); browser_btn.pack(fill='x',pady=4); browser_btn.state(['disabled'])
    ttk.Button(sheet.body,text='Open trade session files',command=lambda: os.startfile(str(state['folder'])) if state['folder'] else messagebox.showinfo('Trade session','Start a session first.',parent=sheet.box),style='Touch.TButton').pack(fill='x',pady=4)
    import_btn=sheet.button('Review and apply trade save',review,True); import_btn.state(['disabled'])
    close_btn=sheet.button('Keep original / close',close)
    sheet.box.protocol('WM_DELETE_WINDOW',close); sheet.box.bind('<Escape>',lambda _: (close(),'break')[1])
    gui=context.gui; old=gui.inputs_enabled; gui.inputs_enabled=False; gui._celio_session_active=True
    try:
        context.emulator.set_inputs(0)
        sheet.wait()
    finally:
        gui._celio_session_active=False
        gui.inputs_enabled=old
        context.emulator.set_inputs(0)
    if state['approved']:
        context.message='Trade approved. Reopen this profile to apply it.'
        gui._close_window()
