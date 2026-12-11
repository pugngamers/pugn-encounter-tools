import re
from tkinter import StringVar, Tk, ttk
from typing import Union, Callable

import plyer
from PIL import Image, ImageOps, ImageTk

from modules.gui.scaling import get_integer_ui_scale, scaled
from modules.profiles import Profile, create_profile, list_available_profiles, profile_directory_exists
from modules.roms import ROM, list_available_roms
from modules.runtime import get_sprites_path
from modules.save_import import MigrationError, migrate_save_state
from modules.version import pokebot_name


class CreateProfileScreen:
    def __init__(
        self, window: Tk, enable_profile_selection_screen: Callable[[], None], return_profile: Callable[[Profile], None]
    ):
        self.window = window
        self.enable_profile_selection_screen = enable_profile_selection_screen
        self.return_profile = return_profile
        self.frame: ttk.Frame | None = None

    def enable(self) -> None:
        self.window.rowconfigure(0, weight=1)
        self.window.columnconfigure(0, weight=1)

        self.frame = ttk.Frame(self.window, padding=16)
        self.frame.grid(sticky="NSWE")
        self.frame.rowconfigure(0, weight=1)
        self.frame.rowconfigure(1, weight=1)
        self.frame.columnconfigure(0, weight=1)

        if len(list_available_roms()) == 0:
            self._show_missing_roms_screen()
            return

        if len(list_available_profiles()) == 0:
            if not getattr(self.window,"_pugn_handheld",False):self.window.geometry(f"{scaled(540)}x{scaled(480)}")
            self._show_welcome_message()
        else:
            self._show_return_button()

        self._add_form()

    def disable(self) -> None:
        if self.frame:
            self.frame.destroy()

    def _show_return_button(self, row: int = 0) -> None:
        header=ttk.Frame(self.frame);header.grid(row=row,sticky="new")
        header.columnconfigure(0,weight=1)
        ttk.Label(header,text="Create a profile",style="Title.TLabel").grid(row=0,column=0,sticky="w")
        ttk.Label(header,text="Start a new game or import a local save.",style="Muted.TLabel").grid(row=1,column=0,sticky="w")
        ttk.Button(header,text="Back",command=self.enable_profile_selection_screen).grid(row=0,column=1,sticky="e")

    def _show_welcome_message(self, row: int = 0) -> None:
        welcome_text = (
            f"Hey! This seems to be your first launch of {pokebot_name}.\n\n"
            "To get started you first need to create a profile.\n\n"
            "A profile stores your save game, save states, bot config, "
            'bot statistics, screenshots etc. Profiles are stored in the "profiles/" folder.\n'
        )

        container = ttk.Frame(self.frame, padding=(0, 8 if getattr(self.window,"_pugn_handheld",False) else 40, 0, 0))
        container.grid(sticky="N", row=row)

        birch_sprite = Image.open(get_sprites_path() / "other" / "Birch.png")
        birch_sprite = ImageOps.scale(birch_sprite, 2 * get_integer_ui_scale(), resample=False)
        flipped_birch_sprite = ImageOps.mirror(birch_sprite)
        birch_image = ImageTk.PhotoImage(birch_sprite)
        flipped_birch_image = ImageTk.PhotoImage(flipped_birch_sprite)

        icon = ttk.Label(container, image=flipped_birch_image, padding=(0, 0, 15, 0))
        icon.grid(sticky="N", row=0, column=0)
        icon.img1 = birch_image
        icon.img2 = flipped_birch_image
        # Very important.
        icon.bind(
            "<Button-1>",
            lambda *_: icon.config(
                image=(flipped_birch_image if icon.cget("image")[0] == str(birch_image) else birch_image)
            ),
        )

        text = ttk.Label(container, text=welcome_text, wraplength=360)
        text.grid(sticky="N", row=0, column=1)

    def _add_form(self, row: int = 1) -> None:
        container = ttk.LabelFrame(self.frame, text="Game setup", padding=(20, 14))
        container.grid(row=row, sticky="N")

        label_padding = (0, 6, 10, 6)

        ttk.Label(container, text="Name:", padding=label_padding).grid(row=0, column=0, sticky="W")

        sv_name = StringVar()
        name_pattern = re.compile("^[-_a-zA-Z0-9 ]+$")

        def select_all(widget: ttk.Entry):
            widget.select_range(0, "end")
            widget.icursor("end")

        def handle_name_input_change(name, index, mode, sv=sv_name):
            value = sv.get()
            message_label.grid(row=3, column=0, columnspan=2)
            if value == "":
                new_game_button.config(state="disabled")
                load_save_button.config(state="disabled")
                entry.state(["invalid"])
                message_label.config(text="Please enter a profile name.")
            elif not name_pattern.match(value):
                new_game_button.config(state="disabled")
                load_save_button.config(state="disabled")
                entry.state(["invalid"])
                message_label.config(
                    text=(
                        "The profile name can only contain alphanumerical characters (Aa-Zz, 0-9), "
                        "underscores and hyphens."
                    ),
                    foreground=__import__("responsive_ui").design_palette(self.window)["danger"],
                )
            elif profile_directory_exists(value):
                new_game_button.config(state="disabled")
                load_save_button.config(state="disabled")
                entry.state(["invalid"])
                message_label.config(text=f'A profile named "{value}" already exists.', foreground=__import__("responsive_ui").design_palette(self.window)["danger"])
            else:
                new_game_button.config(state="normal")
                load_save_button.config(state="normal")
                entry.state(["!invalid"])
                message_label.config(text="")
                message_label.grid_remove()

        sv_name.trace_add("write", handle_name_input_change)

        entry = ttk.Entry(container, textvariable=sv_name)
        entry.grid(column=1, row=0, sticky="EW")
        from touch_ui import keyboard_button
        keyboard=keyboard_button(container,entry)
        if keyboard is not None:keyboard.grid(row=0,column=2,padx=4)
        entry.bind("<Control-a>", lambda e: self.window.after(50, select_all, e.widget))

        available_roms = list_available_roms()
        rom_names = []
        for rom in available_roms:
            rom_names.append(rom.short_game_name)

        ttk.Label(container, text="Game:", padding=label_padding).grid(row=1, column=0, sticky="W")
        rom_input = ttk.Combobox(container, values=sorted(rom_names), width=28, state="readonly")
        rom_input.current(0)
        rom_input.grid(column=1, row=1)

        def get_selected_rom() -> Union[ROM, None]:
            selected_rom_name = rom_input.get()
            for available_rom in available_roms:
                if available_rom.short_game_name == selected_rom_name:
                    return available_rom
            return None

        def handle_create_new_game_press():
            name = sv_name.get()
            selected_rom = get_selected_rom()
            if selected_rom is None:
                return

            profile = create_profile(name, selected_rom)
            self.return_profile(profile)

        def handle_load_save_press():
            selected = get_selected_rom()
            if selected is not None and selected.is_unbound:
                from tkinter import messagebox
                messagebox.showinfo("Unbound preview", "Create a fresh test profile. Existing save import is not enabled for Unbound yet.", parent=self.window)
                return
            def handle_selected_file(selection: list[str]) -> None:
                if selection is None or not selection:
                    return
                selected_rom = get_selected_rom()
                if selected_rom is None:
                    return
                if selected_rom.is_unbound:
                    from tkinter import messagebox
                    messagebox.showinfo("Unbound preview", "Create a fresh test profile. Existing save import is not enabled for Unbound yet.", parent=self.window)
                    return
                try:
                    with open(selection[0], "rb") as file:
                        profile = migrate_save_state(file, sv_name.get(), selected_rom)
                    self.return_profile(profile)
                except MigrationError as error:
                    message_label.config(text=str(error), foreground=__import__("responsive_ui").design_palette(self.window)["danger"])
                    message_label.grid(row=3, column=0, columnspan=2)

            plyer.filechooser.open_file(
                filters=[
                    [
                        "Save Games",
                        "*.ss0",
                        "*.ss1",
                        "*.ss2",
                        "*.ss3",
                        "*.ss4",
                        "*.ss5",
                        "*.ss6",
                        "*.ss7",
                        "*.ss8",
                        "*.ss9",
                        "*.sav",
                    ]
                ],
                on_selection=handle_selected_file,
            )

        button_container = ttk.Frame(container, padding=(0, 15, 0, 5))
        button_container.grid(row=2, column=0, columnspan=2)
        button_container.columnconfigure(0, weight=1)
        button_container.columnconfigure(1, minsize=10)
        button_container.columnconfigure(2, weight=1)

        new_game_button = ttk.Button(
            button_container,
            text="Start New Game",
            cursor="hand2",
            state="disabled",
            command=handle_create_new_game_press,
            style="Accent.TButton",
        )
        new_game_button.grid(column=0, row=0)

        load_save_button = ttk.Button(
            button_container,
            text="Load Existing Save",
            cursor="hand2",
            state="disabled",
            command=handle_load_save_press,
        )
        load_save_button.grid(column=2, row=0)

        message_label = ttk.Label(container, text="", wraplength=340, padding=(0, 15, 0, 0))
        ttk.Button(container,text="Add GBA ROM…",command=self._import_rom,style="Touch.TButton").grid(row=4,column=0,columnspan=2,sticky="ew",pady=6)

    def _show_missing_roms_screen(self) -> None:
        group = ttk.Frame(self.frame)
        group.grid()

        error_message = (
            "There don't seem to be any Pokémon ROMs in the 'roms/' folder. "
            "Choose your own legally obtained GBA ROM below. No games are included.\n\n"
            "Original Ruby, Sapphire, Emerald, FireRed and LeafGreen are supported. The exact Unbound 2.1.1.1 "
            "development target is also available for experimental manual play and read-only monitoring."
        )
        message = ttk.Label(group, text=error_message, wraplength=300, foreground=__import__("responsive_ui").design_palette(self.window)["danger"], padding=(0, 0, 0, 25))
        message.grid(row=0, column=0, sticky="S")

        def handle_button_click() -> None:
            if len(list_available_roms(force_recheck=True)) > 0:
                self.disable()
                self.enable()

        button = ttk.Button(group, text="Try again", command=handle_button_click, cursor="hand2")
        button.grid(row=1, column=0, sticky="N")
        ttk.Button(group,text="Choose GBA ROM…",command=self._import_rom,style="Touch.TButton").grid(row=2,column=0,sticky="EW",pady=6)


    def _import_rom(self):
        from tkinter import filedialog, messagebox
        from pathlib import Path
        import hashlib
        import shutil
        from modules.roms import load_rom_data, ROMS_DIRECTORY
        selected=filedialog.askopenfilename(parent=self.window,title="Select your GBA game",filetypes=[("Game Boy Advance ROM","*.gba")])
        if not selected:
            return
        try:
            source=Path(selected)
            load_rom_data(source)
            target=ROMS_DIRECTORY/source.name
            if target.exists() and source.resolve()!=target.resolve():
                if hashlib.sha256(source.read_bytes()).digest()!=hashlib.sha256(target.read_bytes()).digest():
                    raise ValueError("A different ROM with this filename already exists. Rename your source ROM before importing; nothing was overwritten.")
            if not target.exists():
                with source.open("rb") as inp,target.open("xb") as out:
                    shutil.copyfileobj(inp,out)
            list_available_roms(force_recheck=True)
            self.disable()
            self.enable()
        except Exception as exc:
            messagebox.showerror("ROM import",str(exc),parent=self.window)
