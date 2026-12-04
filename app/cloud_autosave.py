"""Save using FireRed/LeafGreen's own Save menu before publishing cloud data.
Runs on the emulator thread only, without changing game save structures directly.
No native operations from the Drive worker thread.
"""
from pathlib import Path
import time, threading
from cloud_save import local_save, validate_save, newer, sha, CloudError, load_settings
from trade_save_guard import ensure_no_trade


def drive_save(emulator, steps, read_save, trainer, before, *, ready, max_frames=2400, timeout=20, guard=lambda: None):
    """Drive a bounded save action and validate that real flash advanced."""
    initial=validate_save(before) if before is not None else None
    if initial is not None and initial[1]!=trainer:
        raise CloudError('The running trainer differs from the saved game. Save manually to confirm any replacement.')
    deadline=time.monotonic()+timeout
    def frame():
        if time.monotonic()>deadline: raise CloudError('Automatic in-game save timed out. Return to the game and check the save menu.')
        guard()
        emulator.advance_autosave_frame()
    try:
        for _ in range(max_frames):
            guard()
            try: next(steps)
            except StopIteration: break
            frame()
        else: raise CloudError('Automatic in-game save did not finish. Return to the game and check the save menu.')
        # Let mGBA finish any pending flash write after the menu routine ends.
        for _ in range(180):
            frame()
            guard()
            try:
                data=read_save()
                idx,identity=validate_save(data)
                if identity==trainer and (initial is None or newer(idx,initial[0])) and ready():
                    return data
            except (ValueError, TypeError, OSError): pass
        raise CloudError('A completed new in-game save could not be verified. Save normally before syncing.')
    finally:
        steps.close()
        emulator.clear_autosave_inputs()


def prepare(profile, emulator, parent):
    """Optional autosave for a live regular cloud profile, never for a worker."""
    if emulator is None: return False
    if threading.current_thread() is not threading.main_thread(): raise CloudError('Automatic saving must run on the main emulator thread.')
    # This guard applies to cloud export even when automatic in-game saving is off.
    ensure_no_trade(allow_title=True)
    if not load_settings(profile.path).get('auto_save', True): return False
    from modules.context import context
    from modules.memory import get_game_state, GameState, get_save_block
    from modules.player import player_avatar_is_standing_still
    from modules.tasks import get_global_script_context, task_is_active
    from modules.modes.util.higher_level_actions import save_the_game
    from responsive_ui import Sheet
    from tkinter import ttk
    state=get_game_state()
    if state in (GameState.TITLE_SCREEN,GameState.MAIN_MENU):
        # No active game to save at title. Existing validated battery data is safe.
        if local_save(profile.path) is None: raise CloudError('No in-game save exists yet. Start the game before exporting.')
        return False
    if context.bot_mode!='Manual' or state!=GameState.OVERWORLD or not player_avatar_is_standing_still() or get_global_script_context().is_active or task_is_active('Task_StartMenuHandleInput'):
        raise CloudError('Automatic in-game saving is not safe right now. Return to Manual mode, finish the battle or dialogue, close menus and stand still in the overworld, then retry.')
    try: before=local_save(profile.path)
    except ValueError:
        raw=(Path(profile.path)/'current_save.sav').read_bytes()
        if raw and not (all(x==0xff for x in raw) or all(x==0 for x in raw)): raise
        before=None
    raw=get_save_block(2,0,14)
    if len(raw)!=14 or not any(raw): raise CloudError('The running trainer is not initialized.')
    trainer=sha(raw[:9]+raw[10:14])
    if before is not None and validate_save(before)[1]!=trainer:
        raise CloudError('The running trainer differs from the saved game. Save manually to confirm any replacement.')
    sheet=Sheet(parent,'Saving your game','Saving in FireRed / LeafGreen…','Automatic in-game save',preferred=(480,270))
    sheet.label('PokéBot is using the game’s normal Save command before uploading your progress. Please do not force-close the application.')
    bar=ttk.Progressbar(sheet.body,mode='indeterminate');bar.pack(fill='x',pady=8)
    sheet.box.protocol('WM_DELETE_WINDOW',lambda:None);sheet.box.bind('<Escape>',lambda _: 'break')
    old_inputs=context.gui.inputs_enabled;context.gui.inputs_enabled=False
    previous_grab=parent.grab_current()
    try:
        sheet.show();sheet.box.update_idletasks();emulator.clear_autosave_inputs()
        def ready(): return get_game_state()==GameState.OVERWORLD and not task_is_active('Task_StartMenuHandleInput')
        data=drive_save(emulator,save_the_game(),lambda:local_save(profile.path),trainer,before,ready=ready,guard=ensure_no_trade)
        emulator.observe_cloud_save()
        # Preserve the post-save snapshot as well, especially if Drive fails later.
        emulator.create_save_state('CloudAutosave')
        context.message=f'Automatically saved in-game (save #{validate_save(data)[0]}).'
        return True
    finally:
        context.gui.inputs_enabled=old_inputs
        sheet.box.destroy()
        if previous_grab is not None and previous_grab.winfo_exists(): previous_grab.grab_set()
