"""Optional Poké Ball preflight for PokéBot Gen3 20261026.0.

Runs synchronously in the existing Tk GUI callback, before any batch worker
clones the live emulator state. Uses PokéBot's built-in inventory routines.
This is a save editor, not an Action Replay / GameShark cheat engine.
"""
from __future__ import annotations

from tkinter import Toplevel, BooleanVar, StringVar, IntVar, ttk, messagebox

BALL_NAMES = (
    'Poké Ball', 'Great Ball', 'Ultra Ball', 'Master Ball', 'Premier Ball',
    'Luxury Ball', 'Repeat Ball', 'Timer Ball', 'Net Ball', 'Dive Ball',
    'Nest Ball', 'Safari Ball',
)


def ask_before_hunt(options=None,mode=None,starter=None,reset_mode=False, standalone=False) -> bool:
    """Return False on Cancel; True if user opts out or edit succeeds."""
    from modules.context import context
    if context.gui is None or context.gui.is_headless:
        return True
    if not context.emulator or not context.profile:
        return True
    root = context.gui.window
    result = {'proceed': False}
    from responsive_ui import Sheet
    sheet=Sheet(root,'PokéBot • Poké Balls','Edit Poké Balls' if standalone else '2 / 2   Review & start',
                'Check ball types to edit. Save edits are not ordinary gameplay.')
    box=sheet.box; frm=sheet.body
    sheet.label('Before you start',section=True)
    if options is not None:
        targets=options.get('targets')
        selection='All eligible shinies' if targets is None else ', '.join(targets) if targets else 'Perfect IVs only'
        sheet.label((mode or '')+(' • '+starter if starter else '')+'\nTargets: '+selection+'\nWorkers: '+('Auto-optimize (up to 35)' if options.get('auto_tune') else str(options.get('count'))) + '\nAlways keep perfect IVs.')
    if reset_mode:
        sheet.label('Reset hunt: the saved bag is used. To change it, cancel, edit the bag in-game and save before restarting.')
    sheet.label('Save normally in-game after editing. Your changes are otherwise only in the live game.' if standalone else 'The main game closes during background hunting. A verified catch is saved and backed up before your main profile reopens.')
    if not reset_mode: sheet.label('Optional inventory edits',section=True,pady=(10,0))
    selections={}
    from modules.items import get_item_by_name, ItemPocket
    for name in (() if reset_mode else BALL_NAMES):
        try:
            item=get_item_by_name(name)
            if item.pocket != ItemPocket.PokeBalls: continue
        except (KeyError,AttributeError): continue
        row=ttk.Frame(frm); row.pack(fill='x',pady=2); row.columnconfigure(0,weight=1)
        enabled=BooleanVar(box,value=False); quantity=StringVar(box,value='999' if name=='Luxury Ball' else '100')
        ttk.Checkbutton(row,text=name,variable=enabled,style='Touch.TCheckbutton').grid(row=0,column=0,sticky='w')
        entry=ttk.Spinbox(row,from_=1,to=999,width=6,textvariable=quantity,state='disabled',font=('Segoe UI',11)); entry.grid(row=0,column=1,sticky='e',ipady=5)
        enabled.trace_add('write',lambda *_, e=entry,f=enabled:e.configure(state='normal' if f.get() else 'disabled'))
        selections[name]=(enabled,quantity)
    sheet.label('Checked quantities replace existing amounts. Unchecked items stay unchanged. Reset hunts use the last in-game save.',pady=8)
    error=StringVar(box); ttk.Label(sheet.footer,textvariable=error,wraplength=360).pack(anchor='w')
    def finish(mode):
        if mode=='cancel': box.destroy(); return
        try:
            if mode=='apply':
                requested={}
                for name,(flag,entry) in selections.items():
                    if flag.get():
                        try: value=int(entry.get())
                        except ValueError: raise ValueError(f'{name}: enter a whole number from 1 to 999.')
                        if not 1<=value<=999: raise ValueError(f'{name}: enter 1–999.')
                        requested[name]=value
                if requested: update_bag(requested)
            result['proceed']=True; box.destroy()
        except Exception as exc: error.set(str(exc))
    if standalone:
        sheet.button('Apply checked edits',lambda:finish('apply'),True)
    elif reset_mode:
        sheet.button('Start hunt with saved bag',lambda:finish('skip'),True)
    else:
        primary=sheet.button('Start hunt with current bag',lambda:finish('apply'),True)
        def sync_action(*_):
            primary.configure(text='Apply checked edits & start' if any(flag.get() for flag,_ in selections.values()) else 'Start hunt with current bag')
        for flag,_ in selections.values(): flag.trace_add('write',sync_action)
    sheet.button('Cancel' if standalone else 'Cancel hunt',lambda:finish('cancel'))
    sheet.wait(); return result['proceed']


def update_bag(requested: dict[str,int]) -> None:
    """Preserve all non-Poké-Ball pockets and existing ball slots."""
    from modules.items import get_item_by_name, get_item_bag, ItemSlot, ItemPocket
    from modules.debug_utilities import debug_write_item_bag
    bag=get_item_bag()
    pokeballs=list(bag.poke_balls)
    for name, quantity in requested.items():
        item=get_item_by_name(name)
        if item.pocket != ItemPocket.PokeBalls:
            raise ValueError(f'{name} is not a Poké Ball item')
        for i,slot in enumerate(pokeballs):
            if slot.item.index == item.index:
                pokeballs[i]=ItemSlot(item,quantity)
                break
        else:
            if len(pokeballs)>=ItemPocket.PokeBalls.capacity:
                raise ValueError('Poké Ball pocket is full. Make an empty slot first.')
            pokeballs.append(ItemSlot(item,quantity))
    debug_write_item_bag(items=list(bag.items), key_items=list(bag.key_items),
        poke_balls=pokeballs, tms_hms=list(bag.tms_hms), berries=list(bag.berries))
    # Avoid stale bag snapshots if PokéBot's cache was primed before the edit.
    from modules.context import context
    context.state_cache.item_bag._has_value = False
