from datetime import date, datetime
from tkinter import Tk, ttk, StringVar, Menu, messagebox
from typing import Union, Callable

from modules.gui.scaling import scaled
from modules.profiles import Profile, list_available_profiles, PROFILES_DIRECTORY
from modules.profile_archive import archive_profile


class SelectProfileScreen:
    def __init__(
        self, window: Tk, enable_profile_creation_screen: Callable[[], None], return_profile: Callable[[Profile], None]
    ):
        self.window = window
        self.enable_profile_creation_screen = enable_profile_creation_screen
        self.return_profile = return_profile
        self.frame: Union[ttk.Frame, None] = None

        self._filter_term = ""
        self._order_by = "last_played"
        self._order_descending = True

    def enable(self) -> None:
        available_profiles = list_available_profiles()
        if len(available_profiles) == 0:
            self.enable_profile_creation_screen()
            return

        self.window.rowconfigure(0, weight=1)
        self.window.columnconfigure(0, weight=1)

        self.frame = ttk.Frame(self.window, padding=16)
        self._filter_term=""
        self.frame.grid(sticky="NSWE")
        self.frame.rowconfigure(1, weight=1)
        self.frame.columnconfigure(0, weight=1)

        self._add_header_and_controls()
        self._add_profile_list(available_profiles)

    def disable(self) -> None:
        self.window.unbind("<Control-f>")
        if self.frame:
            self.frame.destroy()

    def _add_header_and_controls(self, row: int = 0) -> None:
        header = ttk.Frame(self.frame)
        header.grid(row=row, sticky="NEW")
        header.columnconfigure(0, weight=1)
        ttk.Label(header,text="POKEBOT TURBO  /  HANDHELD" if getattr(self.window,"_pugn_handheld",False) else "POKEBOT TURBO",style="Eyebrow.TLabel").grid(row=0,column=0,sticky="w")
        if not getattr(self.window,"_pugn_no_theme",False):
            from responsive_ui import appearance_menu
            appearance=ttk.Menubutton(header,text="Appearance")
            appearance.configure(menu=appearance_menu(appearance))
            appearance.grid(row=0,column=1,sticky="e")
        ttk.Label(header,text="Your game profiles",style="Title.TLabel").grid(row=1,column=0,sticky="w",pady=(2,3))
        ttk.Label(header,text="Select a game to continue. Tap Profile options to manage it." if getattr(self.window,"_pugn_handheld",False) else "Select a game to continue. Right-click for profile options.",style="Muted.TLabel",wraplength=340).grid(row=2,column=0,columnspan=2,sticky="w")
        ttk.Button(header,text="+ New profile",command=self.enable_profile_creation_screen,
                   style="Primary.TButton",cursor="hand2").grid(row=1,column=1,sticky="e",padx=(8,0))

    def _add_profile_list(self, available_profiles: list[Profile], row: int = 1) -> None:
        container = ttk.Frame(self.frame, padding=(0, 10, 0, 0))
        container.columnconfigure(0, weight=1)
        container.rowconfigure(1, weight=1)
        container.grid(row=row, sticky="NSEW")

        treeview = ttk.Treeview(
            container, columns=("profile_name", "game", "last_played"), show="headings", selectmode="browse"
        )
        treeview.column("profile_name", width=scaled(150), minwidth=60)
        treeview.heading("profile_name", text="Profile Name", command=lambda: sort_by("profile_name"))
        treeview.column("game", width=scaled(120), minwidth=60)
        treeview.heading("game", text="Game", command=lambda: sort_by("game"))
        treeview.column("last_played", width=scaled(150), minwidth=60)
        treeview.heading("last_played", text="Last Played ↑", command=lambda: sort_by("last_played"))

        scrollbar = ttk.Scrollbar(container, orient="vertical", command=treeview.yview)
        scrollbar.grid(row=1, column=1, sticky="NWS")
        treeview.configure(yscrollcommand=scrollbar.set)
        treeview.grid(row=1, column=0, sticky="NSEW")
        style=ttk.Style(self.window)
        style.configure("Profile.Treeview",rowheight=max(scaled(44 if getattr(self.window,"_pugn_handheld",False) else 38), 34))
        treeview.configure(style="Profile.Treeview")
        from touch_ui import attach_list_pan,keyboard_button
        attach_list_pan(treeview)

        entry_map: dict[str, str] = {}
        detached_entries: dict[str, str] = {}

        available_profiles.sort(reverse=True, key=lambda p: p.last_played or datetime(1, 1, 1, 0, 0, 0))
        for profile in available_profiles:
            if profile.last_played:
                if profile.last_played.date() == date.today():
                    last_played = f"Today, {profile.last_played.strftime('%H:%M:%S')}"
                else:
                    last_played = profile.last_played.strftime("%Y-%m-%d, %H:%M:%S")
            else:
                last_played = "never"

            data = (profile.path.name, profile.rom.short_game_name, last_played)
            entry_map[profile.path.name] = treeview.insert("", "end", text=profile.path.name, values=data)

        chosen=StringVar(value='Select a profile, then tap Open.')
        ttk.Label(container,textvariable=chosen,wraplength=350).grid(row=2,column=0,sticky='w',pady=5)
        def open_profile():
            selection=treeview.selection()
            if not selection or selection[0] not in treeview.get_children(): return
            selected_name=treeview.item(selection[0], 'text')
            for profile in available_profiles:
                if profile.path.name==selected_name:
                    self.return_profile(profile); return
        button=ttk.Button(container,text='Open selected profile',style='Primary.TButton',command=open_profile)
        button.grid(row=3,column=0,columnspan=2,sticky='ew',pady=6)
        def selection_changed(*_):
            selected=treeview.selection()
            chosen.set('Ready to open: '+treeview.item(selected[0],'text') if selected else 'Select a profile.')
            button.configure(state='normal' if selected else 'disabled')
        treeview.bind('<<TreeviewSelect>>',selection_changed)
        if entry_map:
            first=next(iter(entry_map.values())); treeview.selection_set(first); treeview.focus(first)
        selection_changed()
        def on_double_click(event):
            item=treeview.identify_row(event.y)
            if item: treeview.selection_set(item); open_profile()
        treeview.bind('<Return>',lambda _:open_profile())

        search=ttk.Frame(container);search.grid(row=0,column=0,columnspan=2,sticky="ew",pady=(0,8))
        search.columnconfigure(1,weight=1)
        ttk.Label(search,text="Find profile",style="Muted.TLabel").grid(row=0,column=0,padx=(0,8))
        search_term=StringVar(value="")
        search_field=ttk.Entry(search,textvariable=search_term)
        search_field.grid(row=0,column=1,sticky="ew")
        ttk.Button(search,text="Clear",command=lambda:search_term.set("")).grid(row=0,column=2,padx=(5,0))
        keyboard=keyboard_button(search,search_field)
        if keyboard is not None:keyboard.grid(row=0,column=3,padx=(5,0))
        def filter_changed(*_):
            new=search_term.get().strip().casefold()
            if new!=self._filter_term:
                self._filter_term=new
                update_list()
        search_term.trace_add("write",filter_changed)
        def focus_search(event=None):
            search_field.focus_set();search_field.selection_range(0,"end");return "break"
        self.window.bind("<Control-f>",focus_search)
        search_field.bind("<Escape>",lambda _:search_term.set(""))

        def sort_by(column_name: str):
            if column_name == self._order_by:
                self._order_descending = not self._order_descending
            else:
                self._order_by = column_name
                self._order_descending = column_name == "last_played"
            update_list()

        def update_list():
            arrow = "↑" if self._order_descending else "↓"
            treeview.heading("profile_name", text="Profile Name")
            treeview.heading("game", text="Game")
            treeview.heading("last_played", text="Last Played")

            if self._order_by == "profile_name":
                available_profiles.sort(reverse=self._order_descending, key=lambda p: p.path.name)
                treeview.heading("profile_name", text=f"Profile Name {arrow}")
            elif self._order_by == "game":
                available_profiles.sort(reverse=self._order_descending, key=lambda p: p.rom.short_game_name)
                treeview.heading("game", text=f"Game {arrow}")
            else:
                available_profiles.sort(
                    reverse=self._order_descending, key=lambda p: p.last_played or datetime(1, 1, 1, 0, 0, 0)
                )
                treeview.heading("last_played", text=f"Last Played {arrow}")

            index = 1
            for profile in available_profiles:
                if self._filter_term in (profile.path.name+" "+profile.rom.short_game_name).casefold():
                    if profile.path.name in detached_entries:
                        treeview.reattach(entry_map[profile.path.name], "", index)
                        del detached_entries[profile.path.name]
                    else:
                        treeview.move(entry_map[profile.path.name], "", index)
                    index += 1
                elif profile.path.name not in detached_entries:
                    detached_entries[profile.path.name] = entry_map[profile.path.name]
                    treeview.detach(entry_map[profile.path.name])
            visible=treeview.get_children()
            if not any(i in visible for i in treeview.selection()):
                treeview.selection_remove(treeview.selection())
                if visible:treeview.selection_set(visible[0]);treeview.focus(visible[0])
            selection_changed()

        def delete_profile(item):
            if not treeview.exists(item):
                return
            name=treeview.item(item,"text")
            profile=next((p for p in available_profiles if p.path.name==name),None)
            if profile is None:
                return
            if not messagebox.askyesno("Delete profile",
                f'Delete "{name}" from the profile list?\n\nIts local saves, settings and statistics will be moved to profiles/_deleted for recovery. ROM files and cloud copies will not be deleted.',
                parent=self.window,icon="warning",default="no"):
                return
            try:
                destination=archive_profile(PROFILES_DIRECTORY,profile.path)
            except (OSError,RuntimeError,ValueError) as exc:
                messagebox.showerror("Profile not deleted",str(exc),parent=self.window)
                return
            available_profiles.remove(profile)
            entry_map.pop(name,None)
            detached_entries.pop(name,None)
            treeview.delete(item)
            messagebox.showinfo("Profile deleted",f'Profile archived at:\n{destination}',parent=self.window)
            if not available_profiles:
                self.enable_profile_creation_screen()
                return
            visible=treeview.get_children()
            if visible:
                treeview.selection_set(visible[0])
                treeview.focus(visible[0])
            selection_changed()

        def show_profile_menu(event):
            if treeview.identify_region(event.x,event.y)!="cell":
                return
            item=treeview.identify_row(event.y)
            if not item:
                return
            treeview.selection_set(item)
            treeview.focus(item)
            menu=Menu(treeview,tearoff=False)
            menu.add_command(label="Open profile",command=open_profile)
            menu.add_separator()
            menu.add_command(label="Delete profile…",command=lambda:delete_profile(item))
            try:
                menu.tk_popup(event.x_root,event.y_root)
            finally:
                menu.grab_release()
            return "break"

        if getattr(self.window,"_pugn_handheld",False):
            def selected_options():
                from types import SimpleNamespace
                selected=treeview.selection()
                if not selected:return
                bounds=treeview.bbox(selected[0])
                if not bounds:
                    treeview.see(selected[0]);bounds=treeview.bbox(selected[0])
                if not bounds:return
                x,y,w,h=bounds
                show_profile_menu(SimpleNamespace(x=x+4,y=y+h//2,x_root=treeview.winfo_rootx()+x+4,y_root=treeview.winfo_rooty()+y+h//2))
            ttk.Button(container,text="Profile options",style="Touch.TButton",command=selected_options).grid(row=4,column=0,columnspan=2,sticky="ew",pady=(0,4))
        treeview.bind("<Button-3>",show_profile_menu)
        treeview.bind("<Double-1>", on_double_click)
