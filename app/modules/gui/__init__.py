import contextlib
import os
import platform
import time
from typing import TYPE_CHECKING, Callable, Optional

import PIL.Image

from modules.console import console
from modules.context import context
from modules.libmgba import input_map
from modules.sprites import choose_random_sprite, crop_sprite_square
from modules.version import pokebot_name, pokebot_version

# Only PokebotGui needs these. Importing `modules.gui.headless` runs this package's
# `__init__` first, so importing them unconditionally would make headless mode depend
# on a GUI toolkit it never uses.
try:
    from tkinter import Tk, ttk

    import PIL.ImageTk
    import darkdetect
    from ttkthemes import ThemedTk

    from modules.gui.create_profile_screen import CreateProfileScreen
    from modules.gui.emulator_screen import EmulatorScreen
    from modules.gui.load_state_window import LoadStateWindow
    from modules.gui.scaling import get_integer_ui_scale, initialise_ui_scaling, scaled
    from modules.gui.select_profile_screen import SelectProfileScreen

    GUI_AVAILABLE = True
    GUI_IMPORT_ERROR = None
except ImportError as exc:
    GUI_AVAILABLE = False
    GUI_IMPORT_ERROR = exc

if TYPE_CHECKING:
    from modules.profiles import Profile


class PokebotGui:
    def __init__(
        self, on_exit: Callable[[], None], no_theme: bool = False, always_on_top: bool = False, use_opengl: bool = False
    ):
        if not GUI_AVAILABLE:
            raise RuntimeError(
                "The graphical interface is unavailable because Tk could not be imported "
                f"({GUI_IMPORT_ERROR}). Install tkinter for this Python, or run the bot "
                "with --headless."
            )
        self.window = Tk(className="PokeBot")
        self.window._pugn_no_theme=bool(no_theme)
        from handheld_ui import initialize,main_size
        handheld=initialize(self.window)
        if not no_theme:
            from responsive_ui import apply_design,load_theme,system_dark
            self.window._pugn_theme=load_theme()
            apply_design(self.window,dark=system_dark(),theme=self.window._pugn_theme)
        else:
            ttk.Style(self.window).theme_use("default")
        self._current_screen = None
        self._on_exit = on_exit
        self.inputs_enabled = True
        self.is_headless = False

        initialise_ui_scaling(self.window)
        from responsive_ui import place_window, touch_styles
        touch_styles(self.window)
        from responsive_ui import work_area
        place_window(self.window, main_size(work_area(self.window)) if handheld else (scaled(600),scaled(440)))
        self.window.resizable(True, True)
        self.window.protocol("WM_DELETE_WINDOW", self._close_window)
        self.window.bind("<KeyPress>", self._handle_key_down_event)
        self.window.bind("<KeyRelease>", self._handle_key_up_event)

        self._apply_key_config()

        self._selected_profile: Optional["Profile"] = None
        self._has_selected_profile: bool = False

        def select_profile(profile: Optional["Profile"]) -> None:
            self._selected_profile = profile
            self._has_selected_profile = True

        self._create_profile_screen = CreateProfileScreen(
            self.window, self._enable_select_profile_screen, select_profile
        )
        self._select_profile_screen = SelectProfileScreen(
            self.window, self._enable_create_profile_screen, select_profile
        )
        self._emulator_screen = EmulatorScreen(self.window, use_opengl)
        self.window.bind("<<ToggleFullscreen>>", self._toggle_fullscreen)
        self.window.bind("<<ToggleAppFullscreen>>", self._toggle_app_fullscreen)
        self._set_app_icon()

        if always_on_top:
            self.window.wm_attributes("-topmost", True)

    def _apply_key_config(self) -> None:
        """Applies key settings from the configuration."""
        key_config = context.config.keys
        self._gba_keys: dict[str, int] = {}
        for key, val in dict(key_config.gba).items():
            self._gba_keys[val.lower()] = input_map[key]
        self._emulator_keys: dict = {}
        for action, value in dict(key_config.emulator).items():
            self._emulator_keys[value.lower()] = action

    def run_profile_selection(self) -> Optional["Profile"]:
        self._enable_select_profile_screen()
        self.window.update_idletasks()
        self.window.after_idle(self._notify_update_ready)
        self._has_selected_profile = False
        self._selected_profile = None
        while not self._has_selected_profile:
            self.window.update()
            self.window.update_idletasks()
            time.sleep(1 / 60)

        return self._selected_profile

    def run_profile(self) -> None:
        self._reset_screen()
        self._current_screen = self._emulator_screen
        self._emulator_screen.enable()
        self.window.after_idle(self._notify_update_ready)

    def _notify_update_ready(self):
        if self.window.winfo_viewable():
            from update_ready import signal_ready
            signal_ready()
        elif os.environ.get("PBTURBO_SPLASH_READY"):
            self.window.after(150, self._notify_update_ready)

    def on_frame(self) -> None:
        self._emulator_screen.update()

    def on_settings_updated(self) -> None:
        if self._current_screen == self._emulator_screen:
            self._emulator_screen.on_settings_updated()

    def _close_window(self) -> None:
        """
        This is called when the user tries to close the emulator window using the 'X' button,
        or presses the End key.

        This function might be called from a different thread, in which case calling `sys.exit()`
        would not actually terminate the bot and thus the atexit handlers would not be called.

        As a lazy workaround, this function calls the shutdown callbacks directly and then calls
        `os._exit()` which will definitely terminate the process.
        """
        page=getattr(self.window,"_pugn_inline_page",None)
        if page is not None:
            page.request_close();return
        if getattr(self, '_intelligent_hunt_active', False):
            from tkinter import messagebox
            messagebox.showinfo('Intelligent hunt', 'Close the hunt dialog before closing the emulator.', parent=self.window)
            return
        if getattr(context, '_intelligent_capture', None) is not None:
            from tkinter import messagebox
            messagebox.showinfo('Intelligent hunt', 'Finish the automatic capture and verified save, or switch to Manual mode and let the capture stop, before closing the emulator.', parent=self.window)
            return
        if getattr(self, '_closing', False):
            return
        if getattr(self, '_celio_session_active', False):
            from tkinter import messagebox
            messagebox.showinfo('Celio trading', 'Finish the trade and close the Celio trading window before closing PokéBot. No automatic save or cloud export has been started.', parent=self.window)
            return
        self._closing = True
        old_inputs = self.inputs_enabled
        self.inputs_enabled = False
        try:
            if context.emulator:
                emulator = context.emulator
                emulator.reset_held_buttons()
                emulator.shutdown()  # snapshot/observe only; emulator is still live
                if context.profile is not None:
                    from cloud_save_ui import on_close as cloud_on_close
                    if not (context.profile.path / ".celio-pending.json").exists():
                        if not cloud_on_close(context.profile, self.window, emulator):
                            context.message = "Close cancelled — local game remains open."
                            return
                context.emulator = None
            self._on_exit()
            os._exit(0)
        finally:
            self._closing = False
            self.inputs_enabled = old_inputs

    def _set_app_icon(self):
        # This forces the app icon to be used in the task bar on Windows
        if platform.system() == "Windows":
            with contextlib.suppress(ImportError):
                from win32com.shell import shell

                shell.SetCurrentProcessExplicitAppUserModelID("PokeBot.Turbo")
        from pathlib import Path
        icon_path = Path(__file__).resolve().parents[2] / "turbo_icon.png"
        sprite = PIL.Image.open(icon_path).convert("RGBA").resize((128,128)) if icon_path.is_file() else crop_sprite_square(choose_random_sprite())
        self.icon = PIL.ImageTk.PhotoImage(sprite)
        self.window.iconphoto(True, self.icon)

    def _reset_screen(self) -> None:
        if self._current_screen is not None:
            self._current_screen.disable()
        self.window.title(f"{pokebot_name} {pokebot_version}")

    def _enable_create_profile_screen(self) -> None:
        self._reset_screen()
        self._current_screen = self._create_profile_screen
        self._create_profile_screen.enable()

    def _enable_select_profile_screen(self) -> None:
        self._reset_screen()
        self._current_screen = self._select_profile_screen
        self._select_profile_screen.enable()

    def _toggle_fullscreen(self, event=None):
        if getattr(self.window,"_pugn_inline_page",None) is not None:return "break"
        if self._current_screen is self._emulator_screen and context.emulator:
            return self._emulator_screen.toggle_fullscreen()

    def _toggle_app_fullscreen(self, event=None):
        if self._current_screen is self._emulator_screen and context.emulator:
            if not self.inputs_enabled or self.window.grab_current() is not None:
                return "break"
            return self._emulator_screen.toggle_application_fullscreen()

    def _handle_key_down_event(self, event):
        page=getattr(self.window,"_pugn_inline_page",None)
        if page is not None:
            if event.keysym=="Escape" and str(self.window.tk.call("grab","current",self.window._w))==str(page):
                page.request_close()
                return "break"
            return
        if self._current_screen is self._emulator_screen and context.emulator:
            if event.keysym in ("F11","Escape") and self.inputs_enabled and self.window.grab_current() is None:
                from handheld_ui import handheld
                from modules.gui.fullscreen_layout import display_shortcut
                action=display_shortcut(event.keysym,bool(event.state&1),handheld=handheld(self.window),
                    game_fullscreen=self._emulator_screen.fullscreen,
                    app_fullscreen=self._emulator_screen.application_fullscreen)
                if action=="game":return self._toggle_fullscreen()
                if action=="app":return self._toggle_app_fullscreen()
        keysym_with_modifier = ("ctrl+" if event.state & 4 else "") + event.keysym.lower()

        # This is checked here so that the key binding also works when the emulator is not running,
        # i.e. during the profile selection/creation screens.
        if keysym_with_modifier in self._emulator_keys and self._emulator_keys[keysym_with_modifier] == "exit":
            self._close_window()

        if not self.inputs_enabled:
            return

        # These key bindings will only be applied if the emulation has started.
        if context.emulator:
            if keysym_with_modifier in self._gba_keys and context.bot_mode == "Manual":
                context.emulator.hold_button(inputs=self._gba_keys[keysym_with_modifier])
            elif keysym_with_modifier in self._emulator_keys:
                match self._emulator_keys[keysym_with_modifier]:
                    case "reset":
                        context.emulator.reset()
                    case "save_state":
                        context.emulator.create_save_state("Manual")
                    case "load_state":
                        LoadStateWindow(self.window)
                    case "toggle_stepping_mode":
                        self._emulator_screen.toggle_stepping_mode()
                    case "zoom_in":
                        self._emulator_screen.scale = min(5 * get_integer_ui_scale(), self._emulator_screen.scale + 1)
                    case "zoom_out":
                        self._emulator_screen.scale = max(1, self._emulator_screen.scale - 1)
                    case "toggle_manual":
                        context.toggle_manual_mode()
                        console.print(f"Now in [cyan]{context.bot_mode}[/] mode")
                        context.emulator.set_inputs(0)
                    case "reload_config":
                        context.reload_config()
                        self._apply_key_config()
                    case "toggle_video":
                        context.toggle_video()
                    case "toggle_audio":
                        context.toggle_audio()
                    case "set_speed_1x":
                        context.emulation_speed = 1
                    case "set_speed_2x":
                        context.emulation_speed = 2
                    case "set_speed_3x":
                        context.emulation_speed = 3
                    case "set_speed_4x":
                        context.emulation_speed = 4
                    case "set_speed_8x":
                        context.emulation_speed = 8
                    case "set_speed_16x":
                        context.emulation_speed = 16
                    case "set_speed_32x":
                        context.emulation_speed = 32
                    case "set_speed_unthrottled":
                        context.emulation_speed = 0
                    case "screenshot":
                        context.emulator.take_screenshot("manual")

        # This prevents the default action for that key to be executed, which is important for
        # the Tab key (which normally moves focus to the next GUI element.)
        return "break"

    def _handle_key_up_event(self, event):
        if getattr(self.window,"_pugn_inline_page",None) is not None or not self.inputs_enabled:
            return

        keysym_with_modifier = ("ctrl+" if event.state & 4 else "") + event.keysym.lower()
        if context.emulator and (keysym_with_modifier in self._gba_keys and (context.bot_mode == "Manual")):
            context.emulator.release_button(inputs=self._gba_keys[keysym_with_modifier])
