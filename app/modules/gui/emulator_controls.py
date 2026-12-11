import os
import tkinter.font
import webbrowser
from textwrap import dedent
from tkinter import Menu, Tk, ttk, BooleanVar
from typing import Union

from showinfm import show_in_file_manager

from modules.console import console
from modules.context import context
from modules.gui.debug_menu import DebugMenu
from modules.gui.multi_select_window import ask_for_confirmation
from modules.gui.scaling import scaled
from modules.libmgba import LibmgbaEmulator
from modules.memory import GameState, get_game_state
from modules.modes import get_bot_modes
from modules.version import pokebot_name, pokebot_version


class EmulatorControls:
    def __init__(self, window: Tk):
        self.window = window
        self.last_known_bot_mode = context.bot_mode
        self._next_status_refresh=0.0
        self._next_queue_refresh=0.0
        self._intelligent_available=False

        self.frame: Union[ttk.Frame, None] = None
        self._handheld_shell=None
        self._handheld_resize=None
        self._workspace_side=False
        self._workspace_size=None
        self._queue_theme_binding=None
        self._display_button=None
        self._dashboard_status=None
        self._dashboard_mode=None
        self.menu_bar: Union[Menu, None] = None
        self.bot_mode_button: ttk.Button
        self.bot_mode_menu: tkinter.Menu | None
        self.speed_1x_button: ttk.Button
        self.speed_menu_button: ttk.Button | None
        self.unthrottled_button: ttk.Button
        self.toggle_video_button: ttk.Button
        self.toggle_audio_button: ttk.Button
        self.bot_message: ttk.Label
        self.stats_label: ttk.Label

        self.emulator_menu: Menu | None = None
        self.profile_menu: Menu | None = None
        self.help_menu: Menu | None = None
        self.debug_menu: Menu | None = None

    def get_additional_width(self) -> int:
        return 0

    def get_additional_height(self) -> int:
        return scaled(415)

    def add_to_window(self) -> None:
        from modules.gui import LoadStateWindow

        from modules.gui.intelligent_hunt import supported_hunt_modes
        modes=supported_hunt_modes(context.profile.rom.file)
        self._intelligent_available=bool(modes)
        self._competitive_panel=None
        self.menu_bar = Menu(self.window)

        self.emulator_menu = Menu(self.window, tearoff=0)
        self.emulator_menu.add_command(label="Load Save State", command=lambda: LoadStateWindow(self.window))
        self.emulator_menu.add_command(
            label="New Save State", command=lambda: context.emulator.create_save_state("Manual")
        )
        self.emulator_menu.add_command(
            label="Take Screenshot", command=lambda: context.emulator.take_screenshot("manual")
        )
        self.emulator_menu.add_separator()
        self.emulator_menu.add_command(label="Game-only fullscreen", accelerator="Shift+F11",
                                       command=lambda: self.window.event_generate("<<ToggleFullscreen>>"))
        renderer_menu=Menu(self.emulator_menu,tearoff=0)
        for label,mode in (("Automatic (recommended)","auto"),("GPU preferred (OpenGL)","gpu"),("CPU only","cpu")):
            renderer_menu.add_command(label=label,command=lambda m=mode:context.gui._emulator_screen.set_renderer_mode(m))
        renderer_menu.add_separator()
        def renderer_details():
            from tkinter import messagebox
            screen=context.gui._emulator_screen
            gpu=screen._gpu_display
            detail=screen.renderer_status()
            if gpu is not None and gpu.error:detail+='\nFallback reason: '+gpu.error
            messagebox.showinfo('Display renderer',detail,parent=self.window)
        renderer_menu.add_command(label="Current renderer…",command=renderer_details)
        screen=getattr(context.gui,"_emulator_screen",None)
        renderer_supported=callable(getattr(screen,"renderer_status",None)) and callable(getattr(screen,"set_renderer_mode",None))
        self.emulator_menu.add_cascade(label="Display renderer",menu=renderer_menu,state="normal" if renderer_supported else "disabled")
        self.emulator_menu.add_command(label="Edit Poké Balls…",command=self._edit_balls)
        self.emulator_menu.add_command(label="Intelligent Hunt…",command=self._open_intelligent_hunt,state="normal" if self._intelligent_available else "disabled")
        self.emulator_menu.add_command(label="Method 1 RNG forecast (experimental)…",command=self._rng_forecast)
        self.emulator_menu.add_command(label="Hunting efficiency advice…",command=self._hunt_advice)
        self.emulator_menu.add_separator()
        controller_menu = Menu(self.emulator_menu, tearoff=0)
        for label, mode in (("Auto (XInput first)", "auto"), ("Xbox / XInput", "xinput"),
                            ("Bluetooth generic HID", "generic"), ("Keyboard receiver only", "keyboard")):
            controller_menu.add_command(label=label, command=lambda m=mode: self.window.event_generate(f"<<Controller-{m}>>"))
        self.emulator_menu.add_cascade(label="Controller input", menu=controller_menu)
        self.emulator_menu.add_separator()
        self.emulator_menu.add_command(label="Reset", command=context.emulator.reset)

        self.profile_menu = Menu(self.window, tearoff=0)
        self.profile_menu.add_command(
            label="Open Profile Folder", command=lambda: show_in_file_manager(str(context.profile.path))
        )
        self.profile_menu.add_command(label="Reset Shiny Phase Stats", command=self._reset_shiny_phase_stats)
        self.profile_menu.add_command(label="Export in-game save (.sav)…", command=lambda: __import__("celio_trade").export_ui(self.window))
        # Independent quick toggle works even if the synced folder is offline.
        from cloud_save import load_settings, set_auto_save, enabled_profile
        auto_save_var=BooleanVar(self.window,value=True)
        def refresh_autosave_menu():
            try:
                auto_save_var.set(load_settings(context.profile.path)['auto_save'])
                self.profile_menu.entryconfigure('Automatic in-game saving',state='normal' if enabled_profile(context.profile) else 'disabled')
            except Exception:
                self.profile_menu.entryconfigure('Automatic in-game saving',state='disabled')
        def toggle_autosave():
            from tkinter import messagebox
            try:
                set_auto_save(context.profile.path,auto_save_var.get())
                context.message=('Automatic in-game saving enabled before cloud export.' if auto_save_var.get() else 'Automatic in-game saving disabled. Save manually before syncing.')
            except Exception as e:
                refresh_autosave_menu(); messagebox.showerror('Automatic saving',str(e),parent=self.window)
        self.profile_menu.add_checkbutton(label="Automatic in-game saving",variable=auto_save_var,command=toggle_autosave)
        self.profile_menu.configure(postcommand=refresh_autosave_menu)
        self.profile_menu.add_command(label="Cloud saves…", command=lambda: __import__("cloud_save_ui").settings(self.window))

        self.help_menu = Menu(self.window, tearoff=0)
        self.help_menu.add_command(label="Software updates…", command=lambda: __import__("update_client").settings(self.window),state="disabled" if os.environ.get("PUGN_ISOLATED_PREVIEW") or os.environ.get("PUGN_MANAGED_INSTANCE") else "normal")
        self.help_menu.add_separator()
        self.help_menu.add_command(
            label=f"{pokebot_name} Wiki",
            command=lambda: webbrowser.open_new_tab("https://github.com/40Cakes/pokebot-gen3/tree/main/wiki"),
        )
        self.help_menu.add_command(
            label="Discord #pokebot-gen3-support",
            command=lambda: webbrowser.open_new_tab(
                "https://discord.com/channels/1057088810950860850/1139190426834833528"
            ),
        )

        self.menu_bar.add_cascade(label="Emulator", menu=self.emulator_menu)
        from handheld_ui import handheld
        view_menu=Menu(self.window,tearoff=0)
        if not handheld(self.window):
            view_menu.add_command(label="Full screen / Windowed",accelerator="F11",
                command=lambda:self.window.event_generate("<<ToggleAppFullscreen>>"))
        view_menu.add_command(label="Game-only fullscreen",accelerator="F11 / Y" if handheld(self.window) else "Shift+F11",
            command=lambda:self.window.event_generate("<<ToggleFullscreen>>"))
        self.menu_bar.add_cascade(label="View",menu=view_menu)
        hunt_menu=Menu(self.window,tearoff=0)
        hunt_menu.add_command(label="Intelligent Hunt (recommended)…",command=self._open_intelligent_hunt,state="normal" if self._intelligent_available else "disabled")
        hunt_menu.add_command(label="Intelligent fishing / static / gifts / eggs…",command=lambda:__import__("modules.gui.special_hunt",fromlist=["open_dialog"]).open_dialog(self.window),state="normal" if self._intelligent_available else "disabled")
        hunt_menu.add_command(label="Legacy hunting and tools…",command=lambda:self._open_legacy_modes())
        hunt_menu.add_separator()
        hunt_menu.add_command(label="Manual play / Stop automation",command=lambda:context.set_manual_mode())
        self.menu_bar.add_cascade(label="Hunting",menu=hunt_menu)
        self.menu_bar.add_cascade(label="Profile", menu=self.profile_menu)
        instance_menu=Menu(self.window,tearoff=0)
        instance_menu.add_command(label="Manage emulator instances…",command=self._instance_manager,
            state="disabled" if os.environ.get("PUGN_MANAGED_INSTANCE") else "normal")
        self.menu_bar.add_cascade(label="Instances",menu=instance_menu)
        trade_menu = Menu(self.window, tearoff=0)
        trade_menu.add_command(label="PugN Link — Wireless trading preview…", command=lambda: __import__("wireless_trade").open_dialog(self.window))
        trade_menu.add_command(label="Celio trading…", command=lambda: __import__("celio_trade").trading_ui(self.window))
        self.menu_bar.add_cascade(label="Trading", menu=trade_menu)
        if not getattr(self.window,"_pugn_no_theme",False):
            from responsive_ui import appearance_menu
            self.menu_bar.add_cascade(label="Appearance",menu=appearance_menu(self.menu_bar))
        self.menu_bar.add_cascade(label="Help", menu=self.help_menu)

        if context.debug:
            self.debug_menu = DebugMenu(self.window)
            self.menu_bar.add_cascade(label="Debug", menu=self.debug_menu)

        self.window.config(menu=self.menu_bar)

        from handheld_ui import handheld
        if not context.debug and not getattr(context.gui._emulator_screen,"_use_opengl",False):
            self._make_handheld_panel()
        else:
            self.frame = ttk.Frame(self.window, padding=(12,8))
            self.frame.grid(row=1, sticky="NSWE")
        self.frame.columnconfigure(1, weight=1)
        self.frame.rowconfigure(1, weight=1)

        self._add_bot_mode_controls(row=0, column=0)
        self._add_speed_controls(row=0, column=1, sticky="N")
        self._add_settings_controls(row=0, column=2)

        show_queue=not context.debug and "wild" in modes
        offset=int(show_queue)
        self.frame.rowconfigure(1,weight=0 if show_queue else 1)
        self.frame.rowconfigure(1+offset,weight=1)
        self._add_message_area(row=1+offset, column=0, columnspan=3)
        self._add_stats_and_version_notice(row=2+offset, column=0, columnspan=3)
        if not context.debug:
            bar=ttk.Frame(self.frame); bar.grid(row=3+offset,column=0,columnspan=3,sticky='ew',pady=(4,0))
            bar.columnconfigure(0,weight=1); bar.columnconfigure(1,weight=1)
            display_parent=self._dashboard_heading if self._handheld_shell is not None else bar
            self._display_button=ttk.Button(display_parent,style='Touch.TButton',
                command=lambda:self.window.event_generate('<<ToggleFullscreen>>' if handheld(self.window) else '<<ToggleAppFullscreen>>'))
            if self._handheld_shell is not None:
                self._display_button.grid(row=0,column=1,rowspan=2,sticky='e',padx=(4,0))
            else:
                self._display_button.grid(row=0,column=0,sticky='ew',padx=2)
            self.refresh_display_mode()
            ttk.Button(bar,text='Controller input',style='Touch.TButton',command=self._controller_sheet).grid(row=0,column=0 if self._handheld_shell is not None else 1,columnspan=2 if self._handheld_shell is not None else 1,sticky='ew',padx=2)
            from responsive_ui import UIModeControl
            UIModeControl(bar).grid(row=1,column=0,columnspan=2,sticky="w",pady=(4,0))
            if not hasattr(self.window,"_pugn_iv_enabled"):
                import tkinter as tk
                self.window._pugn_iv_enabled=tk.BooleanVar(self.window,value=True)
            ttk.Checkbutton(bar,text="Show Pokémon IVs",variable=self.window._pugn_iv_enabled).grid(row=2,column=0,columnspan=2,sticky="w")
            if show_queue:
                from modules.gui.intelligent_hunt import CompetitiveQueuePanel
                self._competitive_panel=CompetitiveQueuePanel(self.frame,self.window)
                self._competitive_panel.grid(row=1,column=0,columnspan=3,sticky="ew",pady=(4,0))
                self.window.bind("<<CompetitiveQueueChanged>>",lambda e:self._competitive_panel.refresh(force=True) if self._competitive_panel is not None and self._competitive_panel.winfo_exists() else None)
                def recolor_queue(_=None):
                    panel=self._competitive_panel
                    if panel is not None and panel.winfo_exists():
                        from responsive_ui import design_palette
                        panel.palette=design_palette(panel)
                        panel.last_render=None
                        panel.refresh()
                self._queue_theme_binding=self.window.bind("<<PugNThemeChanged>>",recolor_queue,add="+" if self._handheld_shell is not None else None)
            self._control_groups=[self.bot_mode_button.master,self.speed_menu_button.master,self.toggle_video_button.master]
            self._other_groups=sorted([w for w in self.frame.grid_slaves() if w not in self._control_groups],key=lambda w:int(w.grid_info()["row"]))
            self._responsive_rows=None
            if self._handheld_shell is not None:
                from responsive_ui import attach_scroll
                attach_scroll(self._handheld_canvas,self.frame)
            self.frame.bind('<Configure>',self._reflow)
            def mode_changed(_=None):
                from types import SimpleNamespace
                if self.frame.winfo_exists():self._reflow(SimpleNamespace(width=self.frame.winfo_width()))
            self.window.bind("<<PugNUIModeChanged>>",mode_changed)


        self.update()

    def refresh_display_mode(self):
        button=self._display_button
        if button is None or not button.winfo_exists():return
        from handheld_ui import handheld
        screen=getattr(context.gui,"_emulator_screen",None)
        compact=self._handheld_shell is not None
        if handheld(self.window):
            label="Game view (Y)" if compact else "Game fullscreen (Y)"
        else:
            full=getattr(screen,"application_fullscreen",False)
            label=("Windowed" if full else "Fullscreen") if compact else ("Windowed (F11)" if full else "Full screen (F11)")
        button.configure(text=label)

    def _reflow(self,event):
        width=event.width
        from responsive_ui import get_ui_mode
        easy=get_ui_mode(self.window)=="Easy"
        groups=self._control_groups[:2] if easy else self._control_groups
        if easy and self._handheld_shell is not None:
            # The fixed Hunt button is already the primary entry point.
            groups=[self._control_groups[1]]
        narrow=self._workspace_side or width < sum(g.winfo_reqwidth() for g in groups)+30
        layout=(narrow,easy)
        if layout!=self._responsive_rows:
            self._responsive_rows=layout
            for g in self._control_groups:
                if g not in groups:g.grid_remove()
            for i,g in enumerate(groups):
                g.grid(row=i if narrow else 0,column=0 if narrow else i,columnspan=3 if narrow else 1,sticky='w')
            start=len(groups) if narrow else 1
            for i,w in enumerate(self._other_groups):w.grid_configure(row=i+start)
            for i in range(8):self.frame.rowconfigure(i,weight=0)
            if self._handheld_shell is None:self.frame.rowconfigure(start+int(self._competitive_panel is not None),weight=1)
        self.bot_message.configure(wraplength=max(80,width-36))

    def _make_handheld_panel(self):
        import tkinter as tk
        from handheld_ui import handheld,workspace_layout
        from responsive_ui import work_area
        shell=ttk.Frame(self.window,padding=(6,6))
        self._handheld_shell=shell
        shell.grid(row=0,column=2,sticky="nsew")
        shell.columnconfigure(0,weight=1)
        shell.rowconfigure(2,weight=1)
        heading=ttk.Frame(shell);heading.grid(row=0,column=0,sticky="ew",pady=(0,4))
        self._dashboard_heading=heading
        heading.columnconfigure(0,weight=1)
        ttk.Label(heading,text="Game controls",style="Section.TLabel").grid(row=0,column=0,sticky="w")
        self._dashboard_mode=ttk.Label(heading,text="Manual play",style="Muted.TLabel")
        self._dashboard_mode.grid(row=1,column=0,sticky="w")
        quick=ttk.Frame(shell);quick.grid(row=1,column=0,sticky="ew")
        quick_buttons=[]
        for i,(label,command,style) in enumerate((
            ("Hunt" if self._intelligent_available else "Hunting tools",lambda:self._open_intelligent_hunt() if self._intelligent_available else self._open_legacy_modes(),"Primary.TButton"),
            ("Stop",lambda:context.set_manual_mode(),"Danger.TButton"),
            ("Other hunts",lambda:__import__("modules.gui.special_hunt",fromlist=["open_dialog"]).open_dialog(self.window),"Touch.TButton"),
            ("Trading",lambda:__import__("wireless_trade").open_dialog(self.window),"Touch.TButton"),
        )):
            b=ttk.Button(quick,text=label,command=command,style=style)
            if i==2 and not self._intelligent_available:b.configure(state="disabled")
            quick_buttons.append(b)
        from handheld_ui import dashboard_columns
        quick_layout=[None]
        def fit_quick(event=None):
            required=4*max(b.winfo_reqwidth()+6 for b in quick_buttons)
            cols=dashboard_columns(quick.winfo_width(),required)
            if cols==quick_layout[0]:return
            quick_layout[0]=cols
            for i in range(4):quick.columnconfigure(i,weight=0,uniform="")
            for i in range(cols):quick.columnconfigure(i,weight=1,uniform="quick")
            for i,b in enumerate(quick_buttons):b.grid(row=i//cols,column=i%cols,sticky="ew",padx=2,pady=2)
        quick.bind("<Configure>",fit_quick)
        fit_quick()
        region=ttk.Frame(shell);region.grid(row=2,column=0,sticky="nsew",pady=(4,0))
        region.rowconfigure(0,weight=1);region.columnconfigure(0,weight=1)
        bg=ttk.Style(self.window).lookup("TFrame","background")
        canvas=tk.Canvas(region,background=bg,highlightthickness=0,height=1,width=360)
        self._handheld_canvas=canvas
        canvas.grid(row=0,column=0,sticky="nsew")
        bar=ttk.Scrollbar(region,orient="vertical",command=canvas.yview,style="Touch.Vertical.TScrollbar")
        bar.grid(row=0,column=1,sticky="ns");canvas.configure(yscrollcommand=bar.set)
        self.frame=ttk.Frame(canvas,padding=(6,4))
        item=canvas.create_window((0,0),window=self.frame,anchor="nw")
        canvas.bind("<Configure>",lambda e:canvas.itemconfigure(item,width=max(1,e.width)))
        footer=ttk.Frame(shell,padding=(4,4));footer.grid(row=3,column=0,sticky="ew")
        footer.columnconfigure(0,weight=1)
        ttk.Separator(footer).grid(row=0,column=0,sticky="ew",pady=(0,4))
        self._dashboard_status=ttk.Label(footer,text="Ready to play",style="Muted.TLabel",justify="left",wraplength=260)
        self._dashboard_status.grid(row=1,column=0,sticky="ew")
        def fit_footer(event):
            width=max(80,event.width-8)
            if int(self._dashboard_status.cget("wraplength"))!=width:self._dashboard_status.configure(wraplength=width)
        footer.bind("<Configure>",fit_footer)
        self._workspace_size=None
        self._workspace_bar=bar
        def resized(event):
            if event.widget is self.window:self.layout_workspace(event.width,event.height)
        self._handheld_resize=self.window.bind("<Configure>",resized,add="+")
        def recolor(_=None):
            if canvas.winfo_exists():canvas.configure(background=ttk.Style(self.window).lookup("TFrame","background"))
        self._handheld_theme=self.window.bind("<<PugNThemeChanged>>",recolor,add="+")

    def layout_workspace(self,width=None,height=None):
        shell=self._handheld_shell
        screen=getattr(context.gui,"_emulator_screen",None)
        if shell is None or not shell.winfo_exists() or getattr(screen,"fullscreen",False):return
        from handheld_ui import handheld,workspace_layout
        w=width if width is not None else self.window.winfo_width()
        h=height if height is not None else self.window.winfo_height()
        if w<=1 or h<=1:return
        layout,pane,high=workspace_layout(w,h,handheld(self.window))
        if self._workspace_size==(layout,pane,high):return
        self._workspace_size=(layout,pane,high)
        side_changed=self._workspace_side!=(layout=="side")
        self._workspace_side=layout=="side"
        if self._workspace_side:
            shell.grid(row=0,column=2,columnspan=1,sticky="nsew",padx=(4,8),pady=6)
        else:
            shell.grid(row=1,column=0,columnspan=3,sticky="ns",padx=4,pady=(2,6))
        self._handheld_canvas.configure(width=max(1,pane-self._workspace_bar.winfo_reqwidth()-24),height=high)
        if side_changed:
            self._responsive_rows=None
            if hasattr(self,"_control_groups"):
                from types import SimpleNamespace
                self._reflow(SimpleNamespace(width=self.frame.winfo_width()))

    def _instance_manager(self):
        import tkinter as tk
        from tkinter import messagebox
        from modules.profiles import list_available_profiles
        from turbo_common import instance_budget,active_instance_slots,launch_instance,validate_instance_profile
        from responsive_ui import place_window
        if context.bot_mode!="Manual" or getattr(context.gui,"_intelligent_hunt_active",False):
            messagebox.showinfo("Instances","Stop automation before opening the instance manager.",parent=self.window);return
        existing=getattr(self,"_instance_dialog",None)
        if existing is not None and existing.winfo_exists():existing.lift();return
        os.environ["PUGN_INSTANCE_MANAGER"]="1"
        if not hasattr(self,"_instance_children"):self._instance_children=[]
        win=tk.Toplevel(self.window);self._instance_dialog=win
        win.title("PugN — Instance manager")
        win.columnconfigure(0,weight=1);win.rowconfigure(3,weight=1)
        slots,cap=instance_budget()
        ttk.Label(win,text=f"Up to {slots} total managed windows including this one. New native hunts: at most {cap} screening workers per window.",wraplength=530).grid(row=0,column=0,sticky="ew",padx=12,pady=8)
        ttk.Label(win,text="Separate local profiles only. Open each window's hunt or queue independently. Close emulator windows normally to preserve their saves.",wraplength=530).grid(row=1,column=0,sticky="ew",padx=12)
        profiles={}
        for p in list_available_profiles():
            if p.path.resolve()==context.profile.path.resolve():continue
            try:validate_instance_profile(p)
            except (OSError,ValueError,RuntimeError):continue
            profiles[p.path.name]=p
        row=ttk.Frame(win);row.grid(row=2,column=0,sticky="ew",padx=12,pady=8);row.columnconfigure(0,weight=1)
        selected=tk.StringVar(win,value=next(iter(profiles),""))
        ttk.Combobox(row,textvariable=selected,values=tuple(sorted(profiles)),state="readonly").grid(row=0,column=0,sticky="ew")
        listing=ttk.Treeview(win,columns=("profile","pid","state","ram"),show="headings",height=6)
        for key,label,width in (("profile","Profile",150),("pid","PID",65),("state","State",145),("ram","RAM (MiB)",90)):
            listing.heading(key,text=label);listing.column(key,width=width,stretch=True)
        listing.grid(row=3,column=0,sticky="nsew",padx=12)
        info=tk.StringVar(win,value="")
        ttk.Label(win,textvariable=info,wraplength=530).grid(row=4,column=0,sticky="ew",padx=12,pady=8)
        def start_child():
            try:
                if context.bot_mode!="Manual" or getattr(context.gui,"_intelligent_hunt_active",False):raise ValueError("Stop the primary hunt before opening a new instance.")
                p=profiles.get(selected.get())
                if p is None:raise ValueError("Select an existing local profile.")
                if any(n==p.path.name and child.poll() is None for n,child,log in self._instance_children):raise ValueError("That profile is already launching or running.")
                child,log=launch_instance(p)
                self._instance_children.append((p.path.name,child,log))
                info.set("Started "+p.path.name+". Startup log: "+str(log))
            except (OSError,ValueError,RuntimeError) as e:messagebox.showerror("Instance manager",str(e),parent=win)
        ttk.Button(row,text="Launch instance",style="Primary.TButton",command=start_child).grid(row=0,column=1,padx=(6,0))
        def refresh():
            if not win.winfo_exists():return
            listing.delete(*listing.get_children())
            for name,child,log in self._instance_children:
                code=child.poll();state="Running / starting" if code is None else f"Exited ({code})"
                mem="—"
                if code is None:
                    try:
                        import psutil
                        proc=psutil.Process(child.pid)
                        mem=f"{(proc.memory_info().rss+sum(p.memory_info().rss for p in proc.children(recursive=True)))/1048576:.0f}"
                    except Exception:pass
                listing.insert("","end",iid=str(child.pid),values=(name,child.pid,state,mem))
            win.after(1500,refresh)
        def open_log():
            sel=listing.selection()
            if not sel:return
            item=next((log for n,p,log in self._instance_children if str(p.pid)==sel[0]),None)
            if item is not None:
                try:show_in_file_manager(str(item))
                except Exception as e:messagebox.showerror("Instance log",str(e),parent=win)
        ttk.Button(win,text="Show selected startup log",command=open_log).grid(row=5,column=0,pady=(0,8))
        place_window(win,(600,440),self.window)
        refresh()

    def _open_intelligent_hunt(self):
        from tkinter import messagebox
        from modules.gui.intelligent_hunt import open_dialog
        if not self._intelligent_available:
            messagebox.showinfo("Intelligent Hunt","This game uses Legacy hunting and tools until its intelligent engine is verified.",parent=self.window)
            return
        if os.environ.get("POKEBOT_TURBO_HANDOFF")=="1":
            messagebox.showinfo("Intelligent Hunt","Finish the winning encounter and save before starting another hunt.",parent=self.window)
            return
        open_dialog(self.window)

    def _edit_balls(self):
        from tkinter import messagebox
        if context.bot_mode!='Manual' or get_game_state()!=GameState.OVERWORLD:
            messagebox.showinfo('Poké Balls','Use Manual mode in the overworld, outside battles and menus.',parent=self.window); return
        from poke_ball_manager import ask_before_hunt
        if ask_before_hunt(standalone=True):
            context.message='Bag updated. Save normally in-game before starting a reset hunt.'

    def _rng_forecast(self):
        from tkinter import messagebox
        from modules.memory import read_symbol,unpack_uint32
        from modules.player import get_player
        from hunt_efficiency import method1_forecast
        if context.bot_mode!="Manual" or get_game_state()!=GameState.OVERWORLD:
            messagebox.showinfo("RNG forecast","Use Manual mode in the overworld.",parent=self.window)
            return
        try:
            player=get_player()
            seed=unpack_uint32(read_symbol("gRngValue"))
            rows=method1_forecast(seed,player.trainer_id,player.secret_id)
            lines=["Method 1 candidates from the current RNG state.",
                   "Offsets are RNG calls, NOT emulator frames. Actual encounters may use another method or extra calls.",
                   "Read-only forecast; no automatic timing or memory edits.",""]
            lines.extend(f"Call +{offset}: PID {pid:08X}, IVs {'/'.join(map(str,ivs))}" for offset,pid,ivs in rows)
            if not rows:lines.append("No candidate in the next 100,000 calls.")
            messagebox.showinfo("Experimental RNG forecast","\n".join(lines),parent=self.window)
        except (ValueError,RuntimeError,KeyError,IndexError) as exc:
            messagebox.showerror("RNG forecast",str(exc),parent=self.window)

    def _hunt_advice(self):
        from tkinter import messagebox
        from modules.pokemon_party import get_party
        if context.bot_mode!="Manual" or get_game_state()!=GameState.OVERWORLD:
            messagebox.showinfo("Hunting efficiency","Use Manual mode in the overworld.",parent=self.window)
            return
        lead=get_party().first_non_fainted
        lines=["Compare unique eligible encounters per minute, not FPS alone.",
               "Use the fastest suitable lead, Run Away or a Smoke Ball to reduce failed escapes.",
               "Try Sweet Scent or Spin on a safe encounter tile; compare actual eligible encounter rates.",
               "Use the in-game Repel trick where the desired species' level distribution permits it."]
        if lead:
            lines.insert(0,f"Current lead: {lead.species.name} — {lead.ability.name}, held item: {lead.held_item.name if lead.held_item else 'none'}")
        from tkinter import simpledialog
        species=simpledialog.askstring("Target species","Optional: enter a target species to compare base encounter-table shares on this map.",parent=self.window)
        if species and species.strip():
            from modules.map import get_wild_encounters_for_map
            from modules.player import get_player_avatar
            from hunt_performance import method_share
            table=get_wild_encounters_for_map(*get_player_avatar().map_group_and_number)
            if table:
                methods=[("Land / Spin / Sweet Scent",table.land_encounters),("Surf",table.surf_encounters),
                         ("Old Rod",table.old_rod_encounters),("Good Rod",table.good_rod_encounters),
                         ("Super Rod",table.super_rod_encounters),("Rock Smash",table.rock_smash_encounters)]
                shares=sorted(((method_share(slots,species.strip()),name) for name,slots in methods if slots),reverse=True)
                lines.append("Base table shares (not measured speed; ignores Repel/ability modifiers and access):\n"+"\n".join(f"{name}: {share:.1%}" for share,name in shares))
        messagebox.showinfo("Hunting efficiency","\n\n".join(lines),parent=self.window)

    def _controller_sheet(self):
        from responsive_ui import Sheet
        sheet=Sheet(self.window,'Controller input','Choose your controller',
                    'Manual mode only. Choose the connection you are using.',preferred=(520,460),inline=True)
        from modules.gui.ally_xinput import GamepadPoller
        poller=context.gui._emulator_screen._ally_gamepad
        sheet.label('Current setting: '+poller.mode,section=True)
        if context.emulator is not None:context.emulator.set_inputs(0)
        source=getattr(poller,'_source',None)
        sheet.label('Last active input: '+(source[0] if source else 'No controller detected in focused Manual play')+'. Return to the game and press a direction to test.')
        for label,mode,detail in [('Auto','auto','Try Xbox input first, then generic gamepad.'),('Xbox / local Ally X','xinput','Built-in Gamepad mode or virtual Xbox controller.'),('Bluetooth generic gamepad','generic','Remote controller must appear in Windows game controllers.'),('Keyboard receiver','keyboard','Use the separate Bluetooth receiver keyboard mapping.')]:
            def choose(m=mode):
                self.window.event_generate(f'<<Controller-{m}>>'); sheet.box.destroy()
            ttk.Button(sheet.body,text=label,style='Touch.TButton',command=choose).pack(fill='x',pady=3)
            sheet.label(detail,pady=(0,6))
        sheet.button('Close',sheet.box.destroy); sheet.wait()

    def remove_from_window(self) -> None:
        if self._handheld_shell is not None:
            if self._handheld_resize:self.window.unbind("<Configure>",self._handheld_resize)
            if getattr(self,"_handheld_theme",None):self.window.unbind("<<PugNThemeChanged>>",self._handheld_theme)
            if getattr(self,"_queue_theme_binding",None):self.window.unbind("<<PugNThemeChanged>>",self._queue_theme_binding)
            self._queue_theme_binding=None
            self._handheld_shell.destroy();self._handheld_shell=None;self._handheld_resize=None
            self._workspace_size=None;self._workspace_side=False
        elif self.frame:
            self.frame.destroy()
        self.frame = None
        self._display_button=None
        self._dashboard_status=None
        self._dashboard_mode=None

    def update(self) -> None:
        if self.frame is None:
            return

        self.bot_mode_button.config(text=("Intelligent Hunt…" if self._intelligent_available else "Legacy hunting / tools ▾") if context.bot_mode=="Manual" else f"{context.bot_mode} ▾")
        self._set_button_colour(self.bot_mode_button, active_condition=context.bot_mode == "Manual")

        if context.emulation_speed == 0 and not context.video:
            speed_text = "Max ▾"
        elif context.emulation_speed == 0 and context.emulator.get_render_frameskip():
            speed_text = "Turbo ▾"
        elif context.emulation_speed == 0:
            speed_text = "Fast ▾"
        elif context.emulation_speed > 1:
            speed_text = f"{context.emulation_speed}× ▾"
        else:
            speed_text = "… ▾"
        self.speed_menu_button.config(text=speed_text)

        self._set_button_colour(self.speed_1x_button, active_condition=context.emulation_speed == 1)
        self._set_button_colour(self.speed_menu_button, active_condition=context.emulation_speed > 1 or context.emulation_speed == 0)
        self._set_button_colour(self.unthrottled_button, active_condition=context.emulation_speed == 0)

        self._set_button_colour(self.toggle_video_button, active_condition=context.video)
        self._set_button_colour(
            self.toggle_audio_button, active_condition=context.audio, disabled_condition=context.emulation_speed == 0
        )

        message=context.message or ("Ready — play manually or choose a hunt." if context.bot_mode=="Manual" else "Automation active.")
        self.bot_message.config(text=message)
        self._refresh_dashboard_status(message)

    def _refresh_dashboard_status(self,message):
        if self._dashboard_status is None:return
        from handheld_ui import compact_activity
        mode="Manual play" if context.bot_mode=="Manual" else context.bot_mode
        text=compact_activity(message)
        if self._dashboard_status.cget("text")!=text:self._dashboard_status.configure(text=text)
        if self._dashboard_mode.cget("text")!=mode:self._dashboard_mode.configure(text=mode)

    def on_frame_render(self):
        import time
        now=time.monotonic()
        if now>=self._next_status_refresh:
            self._next_status_refresh=now+1.0
            self._update_stats()
            msg=context.message or ('Ready — play manually or choose a hunt.' if context.bot_mode=='Manual' else 'Automation active.')
            if self.bot_message.cget('text')!=msg: self.bot_message.configure(text=msg)
            self._refresh_dashboard_status(msg)
        if now>=self._next_queue_refresh:
            self._next_queue_refresh=now+1.0
            panel=getattr(self,"_competitive_panel",None)
            if panel is not None and panel.winfo_exists() and panel.winfo_viewable():panel.refresh()
        if context.bot_mode != self.last_known_bot_mode:
            self.last_known_bot_mode = context.bot_mode
            self.update()

    def on_video_output_click(self, click_location: tuple[int, int], scale: int):
        pass

    def _add_bot_mode_controls(self, row: int, column: int):
        group = ttk.Frame(self.frame)
        group.grid(row=row, column=column, sticky="W")

        def select_bot_mode(mode: str):
            import os
            if os.environ.get("POKEBOT_TURBO_HANDOFF") == "1" and mode != "Manual":
                context.message = "Finish the winning encounter and save in-game before starting another hunt."
                return
            if mode != "Manual" and (context.bot_mode=="Verified intelligent capture" or context.bot_mode.startswith("Competitive ")):
                context.message="Stop intelligent capture using Manual play before choosing a legacy mode."
                return
            if mode == "Manual":
                context.set_manual_mode(enable_video_and_slow_down=False)
            else:
                context.bot_mode = mode
                if mode in ("Spin", "Sweet Scent", "Fishing", "Static Soft Resets", "Static Run Away", "Static Gift Resets"):
                    # One entrypoint for every non-starter multi-instance hunt.
                    # Existing mode-specific launch routines are retained.
                    from universal_batch_launcher import launch_for_mode
                    launch_for_mode(mode)
            if self.bot_mode_menu:
                self.bot_mode_menu.destroy()
                self.bot_mode_menu = None

        def open_legacy_modes():
            if not context.debug:
                from responsive_ui import Sheet
                sheet=Sheet(self.window,'Legacy hunting and tools','Original hunting methods','All original modes are retained. Availability depends on the game and your position.',preferred=(560,640))
                picked=[]
                def choose(name): picked.append(name); sheet.box.destroy()
                ttk.Button(sheet.body,text='Manual play',style='Touch.TButton',command=lambda:choose('Manual')).pack(fill='x',pady=3)
                descriptions={'Spin':'Wild encounters in grass or water.','Sweet Scent':'Wild encounters using the move Sweet Scent.','Fishing':'Use your registered fishing rod.','Starters':'Reset for a starter Pokémon.','Static Soft Resets':'Save before interacting with a fixed Pokémon.','Static Run Away':'Use supported repeatable fixed encounters.','Static Gift Resets':'Reset for a gift Pokémon.'}
                sheet.label('Legacy hunts and utilities',section=True,pady=(10,2))
                modes=get_bot_modes()
                for mode in sorted(modes,key=lambda m:(m.name() not in descriptions,m.name())):
                    name=mode.name()
                    if name in ('Manual','Verified intelligent capture') or name.startswith('Competitive '): continue
                    try: enabled=get_game_state() not in (GameState.TITLE_SCREEN,GameState.MAIN_MENU) and mode.is_selectable()
                    except Exception: enabled=False
                    ttk.Button(sheet.body,text=name,style='Touch.TButton',state='normal' if enabled else 'disabled',command=lambda n=name:choose(n)).pack(fill='x',pady=3)
                    if name in descriptions: sheet.label(descriptions[name] if enabled else descriptions[name]+' Not available here.',pady=(0,4))
                sheet.button('Cancel',sheet.box.destroy); sheet.wait()
                if picked: select_bot_mode(picked[0])
                return
            bold_font = tkinter.font.Font(self.window, weight="bold", size=10)

            self.bot_mode_menu = tkinter.Menu(self.window, tearoff=0)
            if context.bot_mode == "Manual":
                self.bot_mode_menu.add_command(label="Manual", font=bold_font)
            else:
                self.bot_mode_menu.add_command(label="Manual", command=lambda: select_bot_mode("Manual"))
            self.bot_mode_menu.add_separator()
            disabled_modes = []
            for mode in get_bot_modes():
                if mode.name()=="Verified intelligent capture" or mode.name().startswith("Competitive "):continue
                if mode.name() == context.bot_mode:
                    self.bot_mode_menu.add_command(label=mode.name(), font=bold_font)
                    continue

                if get_game_state() not in (GameState.TITLE_SCREEN, GameState.MAIN_MENU):
                    try:
                        is_selectable = mode.is_selectable()
                    except Exception:
                        if context.debug:
                            console.print_exception()
                        is_selectable = False
                else:
                    is_selectable = False

                if is_selectable:
                    self.bot_mode_menu.add_command(label=mode.name(), command=lambda m=mode: select_bot_mode(m.name()))
                else:
                    disabled_modes.append(mode.name())
            if disabled_modes:
                if len(disabled_modes) < len(get_bot_modes()):
                    self.bot_mode_menu.add_separator()
                for mode_name in disabled_modes:
                    self.bot_mode_menu.add_command(label=mode_name, state="disabled")
            self.bot_mode_menu.tk_popup(
                self.bot_mode_button.winfo_rootx(),
                self.bot_mode_button.winfo_rooty() + self.bot_mode_button.winfo_height(),
            )

        self._open_legacy_modes=open_legacy_modes
        def open_primary():
            if self._intelligent_available and context.bot_mode=="Manual":
                self._open_intelligent_hunt()
            else:
                open_legacy_modes()

        ttk.Label(group, text="HUNTING", style="Eyebrow.TLabel", justify="left").grid(row=0, sticky="W")
        self.bot_mode_button = ttk.Button(
            group, text=f"{context.bot_mode} ▾", width=0 if self._handheld_shell is not None else 22, padding=(12, 9) if self._handheld_shell is not None else (0, 6), cursor="hand2", command=open_primary
        )
        self.bot_mode_button.grid(row=1, sticky="W", padx=0)

    def _add_speed_controls(self, row: int, column: int, sticky: str = "W"):
        def set_emulation_speed(speed: int) -> None:
            context.emulation_speed = speed
            self.update()

        def select_performance(mode):
            # Explicitly chosen by the player; the old unthrottled shortcut
            # still works independently of the video toggle.
            context.emulation_speed=0
            context.video=(mode!="maximum")
            if mode=="turbo" and not context.emulator.set_render_frameskip(7):
                context.message="Native Turbo unavailable; using full-render Fast mode."
            self.update()

        def open_speed_menu():
            bold_font = tkinter.font.Font(self.window, weight="bold", size=10)
            self.speed_menu = tkinter.Menu(self.window, tearoff=0)

            speeds = [
                (f"1× (key: {context.config.keys.emulator.set_speed_1x})", 1),
                (f"2× (key: {context.config.keys.emulator.set_speed_2x})", 2),
                (f"3× (key: {context.config.keys.emulator.set_speed_3x})", 3),
                (f"4× (key: {context.config.keys.emulator.set_speed_4x})", 4),
                (f"8× (key: {context.config.keys.emulator.set_speed_8x})", 8),
                (f"16× (key: {context.config.keys.emulator.set_speed_16x})", 16),
                (f"32× (key: {context.config.keys.emulator.set_speed_32x})", 32),
                (f"Unthrottled (key: {context.config.keys.emulator.set_speed_unthrottled})", 0),
            ]
            for label, speed in speeds:
                if context.emulation_speed == speed:
                    self.speed_menu.add_command(
                        label=label, font=bold_font, command=lambda s=speed: set_emulation_speed(s)
                    )
                else:
                    self.speed_menu.add_command(label=label, command=lambda s=speed: set_emulation_speed(s))

            self.speed_menu.add_separator()
            self.speed_menu.add_command(label="Fast — full rendering",command=lambda:select_performance("fast"))
            self.speed_menu.add_command(label="Turbo — render 1 in 8 frames",command=lambda:select_performance("turbo"))
            self.speed_menu.add_command(label="Maximum performance — video off",command=lambda:select_performance("maximum"))

            self.speed_menu.tk_popup(
                self.speed_menu_button.winfo_rootx(),
                self.speed_menu_button.winfo_rooty() + self.speed_menu_button.winfo_height(),
            )

        group = ttk.Frame(self.frame)
        group.grid(row=row, column=column, sticky=sticky)
        group.columnconfigure(3, weight=1)

        ttk.Label(group, text="GAME SPEED", style="Eyebrow.TLabel", justify="left").grid(row=0, column=0, columnspan=4, sticky="W")

        button_settings = {"width": 4, "padding": (5,9) if self._handheld_shell is not None else (0,3), "cursor": "hand2"}
        menu_button_settings = {**button_settings, "width": 6}
        self.speed_1x_button = ttk.Button(group, text="1×", **button_settings, command=lambda: set_emulation_speed(1))
        self.speed_menu_button = ttk.Button(group, text="…", **menu_button_settings, command=open_speed_menu)
        self.unthrottled_button = ttk.Button(group, text="∞", **button_settings, command=lambda: set_emulation_speed(0))

        self.speed_1x_button.grid(row=1, column=0)
        self.speed_menu_button.grid(row=1, column=1)
        self.unthrottled_button.grid(row=1, column=2)

    def _add_settings_controls(self, row: int, column: int):
        group = ttk.Frame(self.frame)
        style = ttk.Style()
        group.grid(row=row, column=column, sticky="W")

        ttk.Label(group, text="PLAYBACK",style="Eyebrow.TLabel").grid(row=0, columnspan=2, sticky="W")

        button_settings = {"width": 6, "padding": (5,9) if self._handheld_shell is not None else (0,3), "cursor": "hand2"}
        self.toggle_video_button = ttk.Button(group, text="Video", **button_settings, command=context.toggle_video)
        self.toggle_audio_button = ttk.Button(group, text="Audio", **button_settings, command=context.toggle_audio)

        self.toggle_video_button.grid(row=1, column=0, padx=2)
        self.toggle_audio_button.grid(row=1, column=1, padx=2)

    def _add_message_area(self, row: int, column: int, columnspan: int = 1):
        group = ttk.LabelFrame(self.frame, text="Activity details", padding=(8, 4))
        group.columnconfigure(0,weight=1)
        group.grid(row=row, column=column, columnspan=columnspan, sticky="NSWE", pady=(5,3))

        self.bot_message = ttk.Label(group, wraplength=440, justify="left")
        self.bot_message.grid(row=0, sticky="NEW")

    def _add_stats_and_version_notice(self, row: int, column: int, columnspan: int = 1):
        group = ttk.Frame(self.frame)
        group.columnconfigure(0, weight=1)
        group.grid(row=row, column=column, columnspan=columnspan, sticky="SWE")

        self.stats_label = ttk.Label(group, text="", style="Muted.TLabel")
        self.stats_label.grid(row=0, column=0, sticky="W")

        version_label = ttk.Label(
            group,
            text=f"{context.rom.short_game_name} - {pokebot_name} {pokebot_version}",
            style="Muted.TLabel",
        )

        # In debug mode, we are displaying more performance stats in the footer (left side.)
        # So for game with particularly long names (e.g. 'LeafGreen (E) (Rev 1)', the stats
        # and the game/version info on the right combined become wider than the emulator screen,
        # leading to the window growing and shrinking.
        #
        # This puts the game/version info in a separate line in debug mode.
        if context.debug:
            version_label.grid(row=1, column=0, sticky="W")
        else:
            version_label.grid(row=1, column=0, sticky="W")

    def _set_button_colour(self, button: ttk.Button, active_condition: bool, disabled_condition: bool = False) -> None:
        style="Primary.TButton" if button is self.bot_mode_button and active_condition else "Accent.TButton" if active_condition else "TButton"
        state="disabled" if disabled_condition else "normal"
        if str(button.cget("style"))!=style or str(button.cget("state"))!=state:
            button.configure(style=style,state=state)

    def _update_stats(self):
        stats = []
        screen=getattr(context.gui,'_emulator_screen',None)
        renderer_status=getattr(screen,'renderer_status',None)
        from responsive_ui import get_ui_mode
        if callable(renderer_status) and get_ui_mode(self.window)=="Advanced":stats.append(renderer_status())
        current_fps = context.emulator.get_current_fps()
        if current_fps:
            stats.append(f"{current_fps:,}fps ({current_fps / 59.727500569606:0.2f}x)")
        if context.profile:
            stats.append(f"{context.stats.encounter_rate:,}/h")
        if context.debug:
            stats.append(f"{round(context.emulator.get_current_time_spent_in_bot_fraction() * 100, 1)}%")
        text=" | ".join(stats)
        if self.stats_label.cget("text")!=text:self.stats_label.config(text=text)

    def _reset_shiny_phase_stats(self):
        is_the_user_sure = ask_for_confirmation(dedent("""
                This will reset all stats from your current shiny phase -- such
                as encounters, IV/SV records, fishing attempts etc. -- to zero.
                
                That can be useful if for example you have changed location and
                would like to start hunting on this route with a clean slate
                instead of having some random encounters from the way to get
                here show up.
                
                Total encounter numbers will not be affected.
                
                This cannot be undone! Are you sure you want to proceed?
                """))

        if is_the_user_sure:
            context.stats.clear_current_shiny_phase()
            context.message = "Shiny phase stats have been reset to zero."


class DebugTab:
    def draw(self, root: ttk.Notebook):
        pass

    def update(self, emulator: "LibmgbaEmulator"):
        pass

    def on_video_output_click(self, click_location: tuple[int, int], scale: int):
        pass


class DebugEmulatorControls(EmulatorControls):
    def __init__(self, window: Tk):
        super().__init__(window)
        self.debug_notebook = None
        self.debug_frame: Union[ttk.Frame, None] = None
        self.debug_notebook: ttk.Notebook
        self.debug_tabs: list[DebugTab] = []

    def get_additional_width(self) -> int:
        return scaled(550)

    def add_to_window(self):
        self.debug_frame = ttk.Frame(self.window, padding=(10, 5))
        self.debug_frame.rowconfigure(0, weight=1)
        self.debug_frame.columnconfigure(0, weight=1)
        self.debug_frame.grid(row=0, column=1, rowspan=2, sticky="NWES")

        self.debug_notebook = ttk.Notebook(self.debug_frame)
        for tab in self.debug_tabs:
            tab.draw(self.debug_notebook)
        self.debug_notebook.grid(sticky="NWES")
        self.debug_notebook.bind("<<NotebookTabChanged>>", self.on_tab_change)

        super().add_to_window()

    def add_tab(self, tab: DebugTab):
        self.debug_tabs.append(tab)
        if self.debug_frame is not None:
            tab.draw(self.debug_notebook)

    def on_frame_render(self):
        super().on_frame_render()
        index = self.debug_notebook.index("current")
        self.debug_tabs[index].update(context.emulator)

    def on_video_output_click(self, click_location: tuple[int, int], scale: int):
        super().on_video_output_click(click_location, scale)
        index = self.debug_notebook.index("current")
        self.debug_tabs[index].on_video_output_click(click_location, scale)

    def on_tab_change(self, event):
        index = self.debug_notebook.index("current")
        self.debug_tabs[index].update(context.emulator)

    def remove_from_window(self):
        super().remove_from_window()

        if self.debug_frame:
            self.debug_frame.destroy()
        self.debug_frame = None