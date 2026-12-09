"""Main program entrypoint."""

import argparse
import atexit
import os
import pathlib
import platform
import signal
import sys
from dataclasses import dataclass

from modules.runtime import get_base_path
from modules.version import pokebot_name, pokebot_version

OS_NAME = platform.system()
gui = None


# On Windows, the bot can be started by clicking this Python file. In that case, the terminal
# window is only open for as long as the bot runs, which would make it impossible to see error
# messages during a crash.
# For those cases, we register an `atexit` handler that will wait for user input before closing
# the terminal window.
def on_exit() -> None:
    if OS_NAME == "Windows" and not os.environ.get("POKEBOT_QUIET_START") and not os.environ.get("POKEBOT_TURBO_BATCH"):
        import psutil

        try:
            parent_process_name = psutil.Process(os.getppid()).name()
        except psutil.Error:
            return
        if parent_process_name == "py.exe" and sys.stdin is not None and sys.stdin.isatty():
            if gui is not None and gui.window is not None:
                gui.window.withdraw()

            input("\nPress Enter to close...")


atexit.register(on_exit)


@dataclass
class StartupSettings:
    profile: "Profile | None"
    debug: bool
    bot_mode: str
    headless: bool
    no_video: bool
    no_audio: bool
    no_theme: bool
    use_opengl: bool
    emulation_speed: int
    always_on_top: bool
    config_path: str


def directory_arg(value: str) -> pathlib.Path:
    """Determine if the value is a valid readable directory.

    :param value: Directory to verify.
    """
    path_obj = pathlib.Path(value)
    if not path_obj.is_dir() or not path_obj.exists():
        from modules import exceptions

        raise exceptions.CriticalDirectoryMissing(value)
    return path_obj


def parse_arguments(bot_mode_names: list[str]) -> StartupSettings:
    """Parses command-line arguments."""
    parser = argparse.ArgumentParser(description=f"{pokebot_name} {pokebot_version}")
    parser.add_argument(
        "profile",
        nargs="?",
        help="Profile to initialize. Otherwise, the profile selection menu will appear.",
    )
    parser.add_argument("-m", "--bot-mode", choices=bot_mode_names, help="Initial bot mode (default: Manual).")
    parser.add_argument(
        "-s",
        "--emulation-speed",
        choices=["0", "1", "2", "3", "4", "8", "16", "32"],
        help="Initial emulation speed (0 for unthrottled; default: 1)",
    )
    parser.add_argument("-hl", "--headless", action="store_true", help="Run without a GUI, only using the console.")
    parser.add_argument("-nv", "--no-video", action="store_true", help="Turn off video output by default.")
    parser.add_argument("-na", "--no-audio", action="store_true", help="Turn off audio output by default.")
    parser.add_argument("-nt", "--no-theme", action="store_true", help="Turn off the fancy GUI theme.")
    parser.add_argument(
        "-gl", "--use-opengl", action="store_true", help="Use OpenGL to render the video output (potentially faster)"
    )
    parser.add_argument(
        "-t", "--always-on-top", action="store_true", help="Keep the bot window always on top of other windows."
    )
    parser.add_argument("-d", "--debug", action="store_true", help="Enable extra debug options and a debug menu.")
    parser.add_argument("-c", "--config", type=directory_arg, dest="config_path", help=argparse.SUPPRESS)
    args = parser.parse_args()

    preselected_profile: Profile | None = None
    if args.profile and profile_directory_exists(args.profile):
        preselected_profile = load_profile_by_name(args.profile)
    if os.environ.get("PUGN_MANAGED_INSTANCE") and preselected_profile is None:
        raise RuntimeError("Managed instance requires the exact existing profile.")

    return StartupSettings(
        profile=preselected_profile,
        debug=bool(args.debug),
        bot_mode=args.bot_mode or "Manual",
        headless=bool(args.headless),
        no_video=bool(args.no_video),
        no_audio=bool(args.no_audio),
        no_theme=bool(args.no_theme),
        use_opengl=bool(args.use_opengl),
        emulation_speed=int(args.emulation_speed or "1"),
        always_on_top=bool(args.always_on_top),
        config_path=args.config_path,
    )


if __name__ == "__main__":
    can_update_and_install_dependencies = not (get_base_path() / ".is_frozen").exists()

    if can_update_and_install_dependencies and not os.environ.get("POKEBOT_TURBO_BATCH"):
        from requirements import check_requirements

        check_requirements()
    from modules.debug import debug
    from modules.context import context
    from modules.console import console
    from modules.exceptions_hook import register_exception_hook
    from modules.game import set_rom
    from modules.libmgba import LibmgbaEmulator
    from modules.main import main_loop
    from modules.modes import get_bot_mode_names
    from modules.plugins import load_plugins
    from modules.profiles import Profile, profile_directory_exists, load_profile_by_name

    register_exception_hook()
    load_plugins()

    # This catches the signal Windows emits when the underlying console window is closed
    # by the user. We still want to save the emulator state in that case, which would not
    # happen by default!
    if OS_NAME == "Windows":
        import win32api

        def win32_signal_handler(signal_type):
            if signal_type == 2 and context.emulator is not None:
                context.emulator.shutdown()

        try:
            win32api.SetConsoleCtrlHandler(win32_signal_handler, True)
        except Exception:
            if not os.environ.get("POKEBOT_QUIET_START"):
                raise
            # Hidden GUI/worker processes have no attached console.
            # Their existing GUI close and cooperative stop paths still save safely.

    # SIGTERM is what service managers (systemd, Docker, ...) send to stop the bot. By default,
    # Python would just die without saving the emulator state, so we shut down the same way as
    # when the window is closed. Python runs signal handlers in the main thread in between two
    # bytecode instructions, so this never happens in the middle of emulating a frame.
    # `sys.exit()` is not an option here because it would wait for the (non-daemon) HTTP server
    # thread to end before running the atexit handlers, i.e. forever.
    def sigterm_handler(signal_number, stack_frame):
        # Ignore repeated SIGTERMs so they can't interrupt writing the save state.
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        if context.emulator is not None:
            context.emulator.shutdown()
            context.emulator = None
        sys.stdout.flush()
        sys.stderr.flush()
        os._exit(0)

    signal.signal(signal.SIGTERM, sigterm_handler)

    startup_settings = parse_arguments(get_bot_mode_names())
    console.print(f"Starting [bold cyan]{pokebot_name} {pokebot_version}![/]")

    # Turbo uses only the private versioned installer/update feed.

    if startup_settings.headless:
        from modules.gui.headless import PokebotHeadless

        gui = PokebotHeadless(on_exit)
    else:
        from modules.gui import PokebotGui

        # Previously, theming could _only_ be disabled through an environment flag. Now, it can
        # be disabled using a command-line argument but for backward-compatibility reasons we
        # accept either.
        no_theme = os.getenv("POKEBOT_UNTHEMED") == "1" or startup_settings.no_theme
        gui = PokebotGui(
            on_exit,
            no_theme=no_theme,
            always_on_top=startup_settings.always_on_top,
            use_opengl=startup_settings.use_opengl,
        )

    profile = startup_settings.profile if startup_settings.profile is not None else gui.run_profile_selection()
    if profile is None:
        raise RuntimeError("No profile was selected.")

    managed_slot_lock=None
    if os.environ.get("PUGN_MANAGED_INSTANCE"):
        from turbo_common import validate_instance_profile,acquire_instance_slot
        validate_instance_profile(profile)
        _,managed_slot_lock=acquire_instance_slot()
    if profile.rom.is_unbound:
        if startup_settings.headless or startup_settings.bot_mode != "Manual":
            raise RuntimeError("Unbound preview supports only graphical manual play.")
        from unbound_session import run_unbound
        run_unbound(gui, profile, audio=not startup_settings.no_audio)
        sys.exit(0)

    from turbo_common import ProfileLock, read_json
    profile_lock = ProfileLock(profile.path)
    if managed_slot_lock is not None:
        validate_instance_profile(profile) # recheck under save-writer lock
    for journal in (profile.path / "hunt_backups").glob("*/promotion.json"):
        if (read_json(journal) or {}).get("state") == "prepared":
            raise RuntimeError(f"Unfinished save promotion. Run RECOVER_HUNT_BACKUP.bat before opening {profile.path.name}: {journal.parent}")
    from cloud_save import recover as recover_cloud_save, apply_queued_import, IMPORT_PENDING, local_save, log as cloud_log
    recover_cloud_save(profile.path)
    from celio_trade import apply_pending, PENDING
    if startup_settings.headless and (profile.path / PENDING).exists():
        raise RuntimeError("Open this profile normally to apply the pending Celio trade.")
    cloud_message = apply_pending(profile.path)
    if not cloud_message and not (profile.path / IMPORT_PENDING).exists():
        from cloud_onboarding import needs_setup, welcome
        if needs_setup(profile, headless=startup_settings.headless, internal=bool(os.environ.get("POKEBOT_TURBO_RESULT"))):
            gui.window.update_idletasks()
            gui.window.after_idle(gui._notify_update_ready)
            welcome(gui.window, profile)
    if not startup_settings.headless and not cloud_message and (profile.path / IMPORT_PENDING).exists():
        try:
            cloud_message = apply_queued_import(profile)
        except Exception as e:
            # A rollback error must abort; ordinary queue errors can be cancelled in settings.
            recover_cloud_save(profile.path)
            cloud_message = "Cloud JSON import not applied: " + str(e)
            cloud_log(profile.path, cloud_message)
            from tkinter import messagebox
            messagebox.showwarning("Cloud saves — local save kept", cloud_message + "\nCancel or reselect the queued import in Profile → Cloud saves.", parent=gui.window)
    if not startup_settings.headless and not cloud_message and not os.environ.get("POKEBOT_TURBO_RESULT"):
        from cloud_save_ui import before_open as check_cloud_save
        cloud_message = check_cloud_save(profile, gui.window)
    context.profile = profile
    context.config.load(profile.path, strict=False)
    if managed_slot_lock is not None:
        cfg=context.config
        cfg.http=cfg.http.model_copy(update={"http_server":cfg.http.http_server.model_copy(update={"enable":False})})
        cfg.logging=cfg.logging.model_copy(update={"desktop_notifications":False,"shiny_gifs":False,"tcg_cards":False})
    from turbo_worker import configure
    configure()
    set_rom(profile.rom)
    # Do not call GBASavedataClone before the game has run. A native access
    # violation cannot be caught by Python's ordinary exception handler.
    from cloud_boot import boot_plan, verify_disk
    restored = bool(cloud_message and (cloud_message.startswith("Cloud save #") and "restored" in cloud_message or cloud_message.startswith("Celio save #")))
    resume_state, expected_flash, boot_message = boot_plan(profile, headless=startup_settings.headless, restored=restored)
    if cloud_message: print("Cloud check:", cloud_message, flush=True)
    if boot_message: print("Save startup:", boot_message, flush=True)
    print("Initializing mGBA; resume emulator state:", resume_state, flush=True)
    context.emulator = LibmgbaEmulator(profile, gui.on_frame, resume_state=resume_state)
    try:
        verify_disk(profile, expected_flash)
    except Exception:
        atexit.unregister(context.emulator.shutdown)
        context.emulator = None
        raise
    if boot_message:
        cloud_message = (cloud_message + " | " if cloud_message else "") + boot_message
        cloud_log(profile.path, cloud_message)
    context.audio = not startup_settings.no_audio
    context.video = not startup_settings.no_video
    context.emulation_speed = startup_settings.emulation_speed
    context.debug = startup_settings.debug and not startup_settings.headless
    context.bot_mode = startup_settings.bot_mode
    context.gui = gui

    if context.debug:
        debug.enabled = True

    gui.run_profile()
    if os.environ.get("POKEBOT_TURBO_RESULT"):
        context.message = os.environ["POKEBOT_TURBO_RESULT"]
    if cloud_message:
        context.message = (context.message + " | " + cloud_message) if os.environ.get("POKEBOT_TURBO_RESULT") else cloud_message
    main_loop()
