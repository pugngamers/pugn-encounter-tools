"""Touch-friendly single-file cloud synchronization. No writes during game loop."""
from pathlib import Path
from cloud_save import (load_settings, save_settings, default_folder, root_folder,
    local_save, enabled_profile, recover, log, CloudError, validate_save,
    key_for, inspect_import, queue_import, IMPORT_PENDING, sha)
from single_cloud import (SingleStore, ApprovalRequired, store_for, auto_export,
    should_export, pending, mark_unsynced, clear_unsynced)


def _wait_read(parent,profile,fn):
    from responsive_ui import Sheet
    from tkinter import ttk
    from update_client import async_job
    s=Sheet(parent,'Cloud saves','Checking cloud save…',profile.path.name,preferred=(480,310))
    s.label('Reading the one current saved game from your private Drive folder.')
    bar=ttk.Progressbar(s.body,mode='indeterminate'); bar.pack(fill='x',pady=8); bar.start(15)
    answer=[]
    def done(ok,value):
        answer.append((ok,value)); s.box.destroy()
    s.button('Continue locally',s.box.destroy)
    async_job(s.box,fn,done,timeout=30); s.wait()
    if not answer: raise CloudError('Cloud check cancelled.')
    if not answer[0][0]: raise answer[0][1]
    return answer[0][1]


def _wait_write(parent,profile,fn):
    """Do not allow dismissal while a writer may still replace a file."""
    from responsive_ui import Sheet
    from tkinter import ttk
    from update_client import async_job
    s=Sheet(parent,'Cloud saves','Saving to Google Drive…',profile.path.name,preferred=(500,300))
    s.label('Verifying the saved game, preserving the previous copy, and replacing the cloud file. Do not force-close PokéBot during this operation.')
    bar=ttk.Progressbar(s.body,mode='indeterminate'); bar.pack(fill='x',pady=8); bar.start(15)
    s.box.protocol('WM_DELETE_WINDOW',lambda:None); s.box.bind('<Escape>',lambda _: 'break')
    result=[]
    def done(ok,value): result.append((ok,value)); s.box.destroy()
    async_job(s.box,fn,done); s.wait()
    if not result: raise CloudError('Cloud write did not report completion.')
    if not result[0][0]: raise result[0][1]
    return result[0][1]


def before_open(profile,parent):
    if not enabled_profile(profile): return ''
    from tkinter import messagebox
    try:
        c=load_settings(profile.path); manual=c['restore_once']
        if not (c['auto_download'] or manual): return ''
        def read():
            store=store_for(profile,c); return store,store.read(),local_save(profile.path)
        store,(state,token,meta,data),old=_wait_read(parent,profile,read)
        if state=='ready':
            # A deliberately unsynced exit or interrupted session deserves one
            # explicit decision. Ordinary device switching never compares counters.
            changed_local=bool(old is not None and store.session.get('sha256') and sha(old)!=store.session['sha256'])
            if old!=data and (manual or pending(profile.path) or changed_local):
                if not messagebox.askyesno('Restore cloud save?',f'The cloud contains save #{meta["index"]} from {meta["device"]}. This computer may have unsynced progress. Restore the cloud copy? A local backup will be kept. Choose No to keep playing locally.',parent=parent):
                    mark_unsynced(profile.path,'Local copy retained instead of cloud restore')
                    result='Local save kept. Confirm before replacing cloud on close.'
                else: result=store.restore(token)
            else: result=store.restore(token)
        elif state=='empty':
            store.remember(None,old); result='No cloud save yet. Closing will create the first cloud save.'
        elif state=='migration':
            result='Legacy cloud saves found. On the computer with the correct progress, export once to create the single cloud save.'
            messagebox.showinfo('One-time cloud migration',result+'\n\nOld revisions will be backed up locally and removed only after the replacement is verified.',parent=parent)
        else:
            raise CloudError('The current cloud file is missing. Wait for Drive or publish explicitly from the computer with the correct save.')
        if manual: c['restore_once']=False; save_settings(profile.path,c)
        log(profile.path,result); return result
    except Exception as e:
        recover(profile.path)
        mark_unsynced(profile.path,e)
        result='Cloud check skipped; local save kept: '+str(e); log(profile.path,result)
        messagebox.showwarning('Cloud saves',result+'\n\nConfirm Drive has finished syncing before exporting.',parent=parent)
        return result


def _publish(parent,profile,fn):
    try: return _wait_write(parent,profile,lambda:fn(None))
    except ApprovalRequired as e:
        from tkinter import messagebox
        if not messagebox.askyesno('Confirm cloud replacement',str(e)+'\n\nOld cloud files will be backed up locally. Only continue if this computer has the intended save and all other devices are closed.',parent=parent):
            raise CloudError('Cloud replacement not approved.') from e
        return _wait_write(parent,profile,lambda:fn(e.signature))


def close_choice(parent,profile,error):
    from responsive_ui import Sheet
    s=Sheet(parent,'Cloud saves','Cloud save not synchronized',profile.path.name,preferred=(550,430))
    s.label('Your local save and shutdown snapshot are on this computer. The latest in-game save or cloud export could not be confirmed.')
    s.label(str(error),pady=8)
    s.label('Retry after checking Google Drive, close without syncing, or stay in the game. Do not open the other computer until the correct save is exported.')
    result=['cancel']
    def choose(value): result[0]=value; s.box.destroy()
    s.button('Retry cloud save',lambda:choose('retry'),True)
    s.button('Close without syncing',lambda:choose('close'))
    s.button('Cancel — return to game',lambda:choose('cancel'))
    s.wait(); return result[0]


def on_close(profile,parent,emulator=None):
    """True authorizes exit. False leaves emulator and profile lock live."""
    if not enabled_profile(profile): return True
    saved_for_close=False
    while True:
        try:
            if not should_export(profile): return True
            if saved_for_close and emulator is not None:
                from trade_save_guard import ensure_no_trade
                ensure_no_trade(allow_title=True)
            if not saved_for_close and emulator is not None:
                from cloud_autosave import prepare
                prepare(profile,emulator,parent)
                saved_for_close=True
            msg=_publish(parent,profile,lambda approved:auto_export(profile,approved=approved))
            if msg: log(profile.path,msg)
            return True
        except Exception as e:
            log(profile.path,'Cloud export did not finish: '+str(e))
            choice=close_choice(parent,profile,e)
            if choice=='retry': continue
            if choice=='close':
                try: mark_unsynced(profile.path,e)
                except Exception as mark_error:
                    from tkinter import messagebox
                    messagebox.showwarning('Cloud saves',f'Could not record unsynced progress: {mark_error}. Back up your save before closing.',parent=parent)
                    return False
                return True
            return False


def settings(parent):
    import tkinter as tk
    from tkinter import ttk,filedialog,messagebox
    from responsive_ui import Sheet
    from modules.context import context
    from modules.memory import get_game_state,GameState
    profile=context.profile
    if getattr(context.gui,'_intelligent_hunt_active',False) or getattr(context,'_intelligent_capture',None) is not None:
        messagebox.showinfo('Cloud saves','Finish or close the intelligent hunt before changing cloud settings.',parent=parent); return
    if not enabled_profile(profile):
        messagebox.showinfo('Cloud saves','Available for regular FireRed / LeafGreen profiles only.',parent=parent); return
    if context.bot_mode!='Manual' or get_game_state() not in (GameState.OVERWORLD,GameState.TITLE_SCREEN,GameState.MAIN_MENU):
        messagebox.showinfo('Cloud saves','Use Manual mode outside battles and menus.',parent=parent); return
    try: c=load_settings(profile.path)
    except Exception as e: messagebox.showerror('Cloud settings',str(e),parent=parent); return
    s=Sheet(parent,'Cloud saves','Cloud saves',f'Profile: {profile.path.name} · One current cloud file',preferred=(660,620))
    folder=tk.StringVar(s.box,value=c['folder'] or default_folder()); upload=tk.BooleanVar(s.box,value=c['auto_upload']); download=tk.BooleanVar(s.box,value=c['auto_download']); autosave=tk.BooleanVar(s.box,value=c.get('auto_save',True))
    s.label('Private synced cloud folder',section=True)
    from cloud_onboarding import guide
    ttk.Button(s.body,text='Cloud setup guide…',command=lambda:guide(s.box),style='Touch.TButton').pack(fill='x',pady=4)
    ttk.Entry(s.body,textvariable=folder,font=('Segoe UI',11)).pack(fill='x',ipady=6,pady=4)
    def browse():
        p=filedialog.askdirectory(parent=s.box,title='Choose Cloud Saves folder')
        if p: folder.set(p)
    ttk.Button(s.body,text='Choose folder…',command=browse,style='Touch.TButton').pack(fill='x',pady=4)
    s.label('Each profile has one current.json. Opening loads that saved game; closing replaces it. No timestamps or Pokémon counts decide which save to use. Automatic in-game saving uses the normal game Save command before cloud export when safe. Emulator snapshots remain local.')
    ttk.Checkbutton(s.body,text='Replace cloud save on close and verified catch',variable=upload,style='Touch.TCheckbutton').pack(fill='x')
    ttk.Checkbutton(s.body,text='Load current cloud save on open',variable=download,style='Touch.TCheckbutton').pack(fill='x')
    ttk.Checkbutton(s.body,text='Automatically save in-game before cloud export',variable=autosave,style='Touch.TCheckbutton').pack(fill='x')
    s.label('Turn automatic in-game saving off to save manually. It is always paused in the Trade Center, Union Room, Pokémon Center link floors and during an active link or Celio session. Finish trading and leave the link area before syncing.')
    s.label('First upgrade: export from the device with the correct progress. Legacy cloud revisions are backed up locally before removal. Wait for Drive sync before switching devices.',pady=6)
    try: last=(profile.path/'cloud-save-status.txt').read_text(encoding='utf-8')[:1200]
    except OSError: last='No cloud operation recorded.'
    status=s.label(last,pady=6)
    def persist():
        p=Path(folder.get().strip())
        if str(p)==default_folder() and p.is_absolute() and p.parent.is_dir(): p.mkdir(exist_ok=True)
        p=root_folder(str(p),profile.path,key_for(profile)); folder.set(str(p))
        new=dict(folder=str(p),auto_upload=upload.get(),auto_download=download.get(),auto_save=autosave.get(),restore_once=c['restore_once'])
        save_settings(profile.path,new); c.update(new); return new
    def save():
        try:
            if not upload.get() and not download.get() and not folder.get().strip():
                save_settings(profile.path,dict(folder='',auto_upload=False,auto_download=False,auto_save=autosave.get(),restore_once=False))
            else: persist()
            s.box.destroy()
        except Exception as e: status.config(text=str(e))
    def export():
        try:
            cfg=persist(); context.emulator.observe_cloud_save()
            if any((profile.path/n).exists() for n in (IMPORT_PENDING,'.celio-pending.json')) or cfg['restore_once']:
                raise CloudError('Finish or cancel the queued restore before exporting.')
            from cloud_autosave import prepare
            prepare(profile,context.emulator,s.box)
            data=local_save(profile.path)
            msg=_publish(s.box,profile,lambda approved:store_for(profile,cfg).publish(data,approved=approved))
            log(profile.path,msg); status.config(text=msg)
        except Exception as e: status.config(text='Export not completed: '+str(e))
    def check():
        try:
            cfg=persist()
            store,(state,token,meta,data)=_wait_read(s.box,profile,lambda:(store_for(profile,cfg),store_for(profile,cfg).read()))
            text=str(store.file)+'\n'
            if state=='ready':
                from turbo_common import collection_ids
                text+=f'Current cloud: {meta["device"]} · Save #{meta["index"]} · {sum(collection_ids(data)[1].values())} Pokémon · {sha(data)[:12]}'
            else: text+=f'Status: {state}. Export once from the correct computer if migration is needed.'
            status.config(text=text)
        except Exception as e: status.config(text='Check failed: '+str(e))
    def request():
        try:
            if (profile.path/IMPORT_PENDING).exists(): raise CloudError('A JSON import is already queued.')
            cfg=persist(); cfg['restore_once']=True; save_settings(profile.path,cfg); c.update(cfg)
            status.config(text='Restore queued. Close and reopen. This close will not overwrite the cloud.')
        except Exception as e: status.config(text=str(e))
    def cancel_restore():
        try:
            cfg=persist(); cfg['restore_once']=False; save_settings(profile.path,cfg); c.update(cfg)
            (profile.path/IMPORT_PENDING).unlink(missing_ok=True); status.config(text='Queued restore cancelled.')
        except Exception as e: status.config(text=str(e))
    def direct_import():
        try:
            filename=filedialog.askopenfilename(parent=s.box,title='Choose a saved cloud JSON',filetypes=[('Cloud save JSON','*.json')])
            if not filename: return
            key=key_for(profile); rid,meta,data,_=inspect_import(Path(filename),key); old=local_save(profile.path)
            if old is not None and validate_save(old)[1]!=meta['trainer']: raise CloudError('Different trainer; import blocked.')
            if not messagebox.askyesno('Import cloud save?',f'Restore save #{meta["index"]} from {meta["device"]} on next open? Local save will be backed up.',parent=s.box): return
            msg=queue_import(profile.path,key,Path(filename),expected_local=sha(old) if old is not None else None,expected_revision=rid)
            status.config(text=msg)
        except Exception as e: status.config(text=str(e))
    for label,fn in [('Check cloud folder now',check),('Export saved game now',export),('Restore cloud save on next open',request),('Import cloud JSON…',direct_import),('Cancel queued restore',cancel_restore)]:
        ttk.Button(s.body,text=label,command=fn,style='Touch.TButton').pack(fill='x',pady=4)
    if pending(profile.path): s.label('Unsynced local progress recorded. Export from this device before switching.',pady=5)
    s.button('Save settings',save,True); s.button('Close',s.box.destroy); s.wait()
