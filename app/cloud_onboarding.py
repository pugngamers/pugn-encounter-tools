"""First-use cloud setup. Only invoked for interactive, unconfigured profiles.
No save publication/restoration is performed here; the single-cloud engine owns it.
"""
from pathlib import Path
import os
import tempfile
from cloud_save import (SETTINGS, STATE, CloudError, enabled_profile, default_folder,
                        key_for, root_folder, local_save, save_settings, load_settings)
from single_cloud import SingleStore

DRIVE_URL='https://www.google.com/drive/download/'
LATER='You can change this any time: open your profile, then Profile → Cloud saves (in Manual mode, outside battles).'


def needs_setup(profile, *, headless=False, internal=False):
    return (not headless and not internal and enabled_profile(profile)
            and not (profile.path/SETTINGS).exists())


def local_choice(profile):
    save_settings(profile.path,dict(folder='',auto_upload=False,auto_download=False,auto_save=load_settings(profile.path)['auto_save'],restore_once=False))


def check_folder(profile,folder):
    """Validate local path and cloud status; never change an existing cloud save."""
    key=key_for(profile); requested=Path(folder.strip()) if folder.strip() else None
    if requested is None: raise CloudError('Choose a folder first.')
    # Explicit Link action may create the suggested child, never arbitrary paths.
    suggested=default_folder()
    if suggested and str(requested)==suggested and requested.is_absolute() and requested.parent.is_dir() and not requested.exists():
        # Validate the parent against the live installation before creating anything.
        root_folder(str(requested.parent),profile.path,key)
        requested.mkdir(exist_ok=True)
    root=root_folder(str(requested),profile.path,key)
    store=SingleStore(profile.path,key,str(root)); state,token,meta,data=store.read()
    old=local_save(profile.path)
    if state=='ready' and old is not None:
        from cloud_save import validate_save
        if validate_save(old)[1]!=meta['trainer']:
            raise CloudError('The cloud save belongs to a different trainer. Choose the correct profile or a separate cloud folder.')
    if old is None and (profile.path/STATE).exists():
        raise CloudError('This profile has an emulator snapshot but no in-game save. Play locally, save normally in the game, then enable cloud saves in Profile → Cloud saves.')
    if state=='missing':
        raise CloudError('A previously linked cloud file is missing. Wait for Drive to sync, or play locally and recover it through Profile → Cloud saves.')
    if state=='migration' and old is None:
        raise CloudError('Older cloud revisions were found. On the device with the correct saved game, migrate them to the single current.json first. Then link this profile.')
    # Verify a small disposable local filesystem write. This is not a test of
    # remote upload. Do not touch current.json or create a profile cloud directory.
    with tempfile.NamedTemporaryFile(prefix='.pokebot-link-',suffix='.tmp',dir=root,delete=True) as f:
        f.write(b'Pokebot folder check'); f.flush(); os.fsync(f.fileno())
    return root,state,meta,old!=data


def link_choice(profile,checked):
    root,state,meta,different=checked
    # Always request a first-open review, including if a cloud file appears
    # between checking and opening. before_open clears the one-time flag.
    save_settings(profile.path,dict(folder=str(root),auto_upload=True,auto_download=True,
                                    auto_save=load_settings(profile.path)['auto_save'],restore_once=True))


def guide(parent):
    from responsive_ui import Sheet
    import webbrowser
    s=Sheet(parent,'PokéBot Turbo • Cloud guide','Play on more than one device',
            'Optional private cloud saves',preferred=(640,575))
    guide_text(s)
    s.button('Open Google Drive download page',lambda:webbrowser.open(DRIVE_URL))
    s.button('Done',s.box.destroy,True)
    previous=parent.grab_current()
    try: s.wait()
    finally:
        if previous is not None and previous.winfo_exists(): previous.grab_set()


def guide_text(s):
    s.label('1. Install Google Drive for desktop',section=True,pady=(4,2))
    s.label('Sign in to your own Google account on each computer. OneDrive or another private synchronized local folder also works.')
    s.label('2. Choose a private folder',section=True,pady=(12,2))
    s.label('In File Explorer, create a private Cloud Saves folder in your synced storage. Software updates use GitHub and do not need this folder. Keep sharing Restricted and make the folder available offline. Do not select the live PokéBot installation.')
    s.label('3. Use the same folder and profile on each device',section=True,pady=(12,2))
    s.label('Use the same profile name and exact ROM revision. PokéBot automatically uses the normal in-game Save command before cloud export when you are safely in the overworld. Close PokéBot, then wait for your cloud provider to finish syncing before opening the other device. Avoid playing the same profile on two devices at once.')
    s.label('PokéBot does not need your Google password. It writes only the in-game save to the selected folder. A local write does not prove the provider has uploaded it.',pady=(12,4))


def choose_folder(parent,profile):
    import tkinter as tk
    from tkinter import ttk, filedialog, messagebox
    from responsive_ui import Sheet
    from update_client import async_job
    import webbrowser
    s=Sheet(parent,'PokéBot Turbo • Cloud setup','Connect your cloud folder',
            f'Profile: {profile.path.name} · Step 2 of 2',preferred=(660,660))
    s.label('Choose a private synchronized folder on this computer. Use the same storage folder on each device; software updates come from GitHub independently.')
    s.label('Your cloud folder',section=True,pady=(10,2))
    folder=tk.StringVar(s.box,value=default_folder())
    entry=ttk.Entry(s.body,textvariable=folder,font=('Segoe UI',11));entry.pack(fill='x',ipady=6,pady=4)
    def browse():
        p=filedialog.askdirectory(parent=s.box,title='Choose your private Cloud Saves folder')
        if p: folder.set(p)
    browse_btn=ttk.Button(s.body,text='Browse for folder…',command=browse,style='Touch.TButton');browse_btn.pack(fill='x',pady=4)
    ttk.Button(s.body,text='Get Google Drive for desktop',command=lambda:webbrowser.open(DRIVE_URL),style='Touch.TButton').pack(fill='x',pady=5)
    guide_text(s)
    status=ttk.Label(s.footer,text='Choose your synced folder, then link it.',wraplength=400,justify='left');status.pack(fill='x',pady=3)
    result=[False]; busy=[False]
    def back():
        if not busy[0]: s.box.destroy()
    def done(ok,value):
        busy[0]=False; link.state(['!disabled']); browse_btn.state(['!disabled']); back_btn.state(['!disabled']); entry.state(['!disabled'])
        if not ok:
            status.configure(text='Could not link: '+str(value)+'. You can retry or go back to play locally.');return
        root,state,meta,different=value
        if state=='ready' and different:
            if not messagebox.askyesno('Existing cloud save found',f'Found saved game #{meta["index"]} from {meta["device"]}. Link this profile? You will be asked whether to restore it before gameplay. No save has been replaced.',parent=s.box):
                status.configure(text='No changes made. Choose another folder or go back.');return
        if state=='migration':
            if not messagebox.askyesno('Older cloud saves found','Link this profile? You must export once from the computer containing the correct progress to migrate the older cloud files. No cloud file will be changed now.',parent=s.box):return
        try: link_choice(profile,value)
        except Exception as e: status.configure(text='Settings were not saved: '+str(e));return
        result[0]=True;s.box.destroy()
    def start():
        if busy[0]:return
        value=folder.get();busy[0]=True
        link.state(['disabled']);browse_btn.state(['disabled']);back_btn.state(['disabled']);entry.state(['disabled'])
        status.configure(text='Checking folder access and existing cloud save…')
        async_job(s.box,lambda:check_folder(profile,value),done,timeout=30)
    link=s.button('Check folder & enable cloud saves',start,True);back_btn=s.button('Back',back)
    s.box.protocol('WM_DELETE_WINDOW',back);s.box.bind('<Escape>',lambda _:(back(),'break')[1]);s.wait()
    return result[0]


def welcome(parent,profile):
    from responsive_ui import Sheet
    from tkinter import messagebox
    while True:
        s=Sheet(parent,'Welcome to PokéBot Turbo','Where would you like to play?',
                f'Profile: {profile.path.name} · Step 1 of 2',preferred=(650,490))
        s.label('Cloud saves — play across devices',section=True,pady=(8,2))
        s.label('Keep one current saved game in a private Google Drive or other synced folder. PokéBot loads it when you open this profile and replaces it when you close or catch a verified target. Local backups are kept.')
        s.label('Local play — one device',section=True,pady=(16,2))
        s.label('No cloud account or folder required. Your saved game stays on this computer.')
        s.label(LATER,pady=(14,4))
        choice=['dismiss']
        def select(value): choice[0]=value;s.box.destroy()
        s.button('Set up cloud saves',lambda:select('cloud'),True)
        s.button('Skip setup — play locally',lambda:select('local'))
        s.wait()
        if choice[0]=='cloud':
            if choose_folder(parent,profile):return 'cloud'
            continue
        if choice[0]=='local':
            try: local_choice(profile)
            except Exception as e:
                messagebox.showwarning('Local play',f'Could not remember your choice: {e}. You can still play locally.',parent=parent)
            return 'local'
        # Closing the welcome is a temporary skip, not a permanent preference.
        return 'dismissed'
