from modules.gui.ally_xinput import GamepadPoller
from modules.gui.gpu_display import GPUDisplay
from modules.gui.fullscreen_layout import (fit_game, playback_settings, restore_playback_settings,
                                          fullscreen_draw_interval, fullscreen_speed_label, ApplicationFullscreen)
import os
import time
from collections import deque
from tkinter import Button, PhotoImage, Tk

import PIL.Image
import PIL.ImageTk

try:
    from modules.gui.glfw import GlfwGui
    import threading

    can_use_opengl = True
except ImportError:
    can_use_opengl = False

from modules.gui.debug_tabs import *
from modules.gui.emulator_controls import DebugEmulatorControls, EmulatorControls
from modules.gui.scaling import get_integer_ui_scale, scaled
from modules.sprites import generate_placeholder_image
from modules.version import pokebot_name, pokebot_version

# Defines how many frames can be reverted at the most in stepping mode.
stepping_mode_frame_history_size = 128
stepping_mode_forward_key = "<space>"
stepping_mode_reverse_key = "<Control-space>"


class EmulatorScreen:
    def __init__(self, window: Tk, use_opengl: bool = False):
        if use_opengl and not can_use_opengl:
            raise RuntimeError(
                "Cannot use OpenGL because importing the library failed. Did you do `pip install PyOpenGL PyOpenGL_accelerate pyopengltk`?"
            )

        self.window = window
        self.frame: Union[ttk.Frame, None] = None
        self.canvas: Union[Canvas, None] = None
        self.current_canvas_image: Union[PhotoImage, None] = None
        self._current_canvas_image_id: int | None = None
        self._glfw_gui: "GlfwGui | None" = None
        self._placeholder_image: Union[PhotoImage, None] = None
        self.center_of_canvas: tuple[int, int] = (240, 160)
        self._use_opengl: bool = use_opengl

        self.width: int = 240
        self.height: int = 160
        self._scale: int = 2 * get_integer_ui_scale()

        self._stepping_mode: bool = False
        self._stepping_button: Union[Button, None] = None
        self._current_step: int = 0
        self._step_history: deque[bytes] = deque(maxlen=stepping_mode_frame_history_size + 1)
        self._stepping_mode_bound_keys: list[tuple[str, str]] = []

        self._controls: EmulatorControls | None = None
        self._ally_gamepad = GamepadPoller()
        for mode in GamepadPoller.MODES:
            self.window.bind(f"<<Controller-{mode}>>", lambda event, m=mode: self._set_controller_mode(m))
        self._next_grid_winner_check = 0.0
        self._next_input_poll = 0.0
        self._next_gui_pump = 0.0
        self._next_video_draw = 0.0
        self._fullscreen = False
        self._application_fullscreen = ApplicationFullscreen(window)
        self._windowed_layout = None
        self._fullscreen_placeholder_size = None
        self._exit_fullscreen_button = None
        self._next_fullscreen_status = 0.0
        self._fullscreen_pixels = None
        self._gpu_display = None
        self._renderer_mode = 'auto'
        self._iv_inspector=None
        self._iv_supported=False
        self._next_iv_poll=0.0
        self._iv_error_logged=False
        self._iv_rating_cache={}

    def _initialise_controls(self, debug: bool = False) -> None:
        if debug:
            controls = DebugEmulatorControls(self.window)
            controls.add_tab(TasksTab())
            controls.add_tab(BattleTab())
            controls.add_tab(PlayerTab())
            controls.add_tab(MapTab(self.canvas))
            controls.add_tab(MiscTab())
            controls.add_tab(SymbolsTab())
            controls.add_tab(EventFlagsTab())
            controls.add_tab(EventVarsTab())
            controls.add_tab(EmulatorTab())
        else:
            controls = EmulatorControls(self.window)
        self._controls = controls

    def enable(self) -> None:
        app_name = pokebot_name
        try:
            language = ""
            with contextlib.suppress(ImportError):
                import locale
                import platform

                if platform.system() == "Windows":
                    import ctypes

                    language = locale.windows_locale[ctypes.windll.kernel32.GetUserDefaultUILanguage()]
                else:
                    language = locale.getlocale()[0]

            if language.startswith("fr_"):
                app_name = "Un bot qui joue à Pokémon"
        except:
            pass

        self.window.title(f"{context.profile.path.name} | {app_name} {pokebot_version}")
        self.window.resizable(True, True)
        self.window.rowconfigure(0, weight=1)
        self.window.columnconfigure(0, weight=1)

        self.frame = ttk.Frame(self.window)
        self.frame.grid(sticky="NSWE")
        self.frame.rowconfigure(0, weight=1)
        self.frame.columnconfigure(0, weight=1)

        self._add_canvas()
        self._initialise_controls(context.debug)
        self.window._pugn_workspace_enabled=not context.debug and not self._use_opengl
        if not context.debug and not self._use_opengl:
            from modules.gui.iv_inspector import IVInspector,SUPPORTED_CRC
            from intelligent_hunt import crc32
            try:self._iv_supported=crc32(context.profile.rom.file.read_bytes()) in SUPPORTED_CRC
            except (OSError,AttributeError,TypeError):self._iv_supported=False
            if self._iv_supported:self._iv_inspector=IVInspector(self.window,self._controls)
        # Worker processes get a compact video-only 1x window so 20 game
        # windows can fit in a grid. Existing scale=1 already hides controls.
        is_worker = any(os.environ.get(k) == '1' for k in (
            'POKEBOT_STARTER_BATCH_CHILD',
            'POKEBOT_WILD_BATCH_CHILD',
            'POKEBOT_STATIC_BATCH_CHILD',
        ))
        if is_worker:
            os.environ['POKEBOT_GRID_COMPACT'] = '1'
        self.scale = 1 if is_worker else 2 * get_integer_ui_scale()

    def disable(self) -> None:
        self.window._pugn_workspace_enabled=False
        if self.application_fullscreen:
            self._application_fullscreen.leave()
        if self._iv_inspector is not None:
            self._iv_inspector.hide();self._iv_inspector.frame.destroy();self._iv_inspector=None
        if self._gpu_display is not None:
            self._gpu_display.close()
            self._gpu_display=None
        if self._fullscreen:
            self.toggle_fullscreen()
        if self.frame:
            self.frame.destroy()
        self.window.geometry(f"{scaled(540)}x{scaled(400)}")
        self.window.resizable(context.debug, True)

    def set_renderer_mode(self, mode):
        self._renderer_mode=mode
        if self._gpu_display is not None:
            self._gpu_display.set_mode(mode)
        self._next_video_draw=0.0
        self._fullscreen_pixels=None
        context.message='Display renderer: '+mode+' (GPU falls back to CPU if unavailable)'

    def renderer_status(self):
        return self._gpu_display.label if self._gpu_display is not None else 'CPU renderer'

    def _set_controller_mode(self, mode):
        self._ally_gamepad.set_mode(mode, context.emulator)
        context.message = "Controller input: " + mode

    def update(self) -> None:
        now=time.monotonic()
        managed=bool(os.environ.get("PUGN_MANAGED_INSTANCE"))
        # Do not query Tk focus or poll controllers hundreds of times/second.
        if now>=self._next_input_poll:
            self._next_input_poll=now+(1/30 if managed else 1/90)
            focused = self.window.focus_get()
            active = (focused is not None and focused.winfo_toplevel() == self.window
                      and not self.window.tk.call('grab','current',self.window._w))
            self._ally_gamepad.update(
                context.emulator, context.bot_mode == "Manual" and active, self._gamepad_toggle_fullscreen
            )
        # Event pumping is independent of image refresh. Keep input and UI
        # responsive even with video disabled or a minimized emulator.
        if now>=self._next_gui_pump:
            self._next_gui_pump=now+(1/30 if managed else 1/60)
            self._restore_winner_scale_if_needed()
            speed = context.emulation_speed
            skip = context.emulator.get_render_frameskip()
            draw_start = None
            background=managed and self.window.focus_get() is None
            if now>=self._next_video_draw and not self._use_opengl and context.emulator.get_video_enabled() and self.window.state()!="iconic" and self.canvas.winfo_viewable():
                draw_start = time.monotonic()
                interval=1/60 if speed!=0 else (1/12 if skip else 1/30)
                if background:interval=max(interval,1/12)
                self._next_video_draw=now+interval
                self._update_image(context.emulator.get_current_screen_image())
                if self._gpu_display is not None and self._gpu_display.active:
                    self._next_video_draw=now+max(self._gpu_display.interval(speed,skip),1/12 if background else 0)
            if self._gpu_display is not None and (not context.video or self.window.state()=='iconic' or not self.canvas.winfo_viewable()):
                self._gpu_display.hide()
            if self._fullscreen and now>=self._next_fullscreen_status and self._exit_fullscreen_button is not None:
                self._next_fullscreen_status=now+1
                label=fullscreen_speed_label(speed,skip,context.video,context.emulator.get_current_fps())
                self._exit_fullscreen_button.configure(text='Exit fullscreen (F11 / Esc / Y) | '+label+' | '+self.renderer_status())
            self._update_iv_inspector(now)
            self._update_window()
            if draw_start is not None and speed!=1 and not (self._gpu_display is not None and self._gpu_display.active):
                # Measure resize, Tk upload and the synchronous GUI redraw together.
                # A long draw must not make the next draw immediately due.
                finished=time.monotonic()
                elapsed=finished-draw_start
                interval=fullscreen_draw_interval(speed,skip,elapsed)
                self._next_video_draw=max(self._next_video_draw,draw_start+interval,finished+1/60)
            context.emulator._performance_tracker.track_render()

        previous_step = self._current_step
        while self._stepping_mode and previous_step == self._current_step:
            self.window.update_idletasks()
            self.window.update()
            time.sleep(1 / 60)

    def _update_iv_inspector(self,now):
        panel=self._iv_inspector
        if panel is None:return
        toggle=getattr(self.window,"_pugn_iv_enabled",None)
        if (toggle is not None and not toggle.get()) or self._fullscreen or self.scale<=1 or not context.video or self.window.state()=="iconic":
            panel.hide();return
        if now<self._next_iv_poll:return
        self._next_iv_poll=now+0.15
        from modules.gui.iv_inspector import selected_pokemon,describe
        try:
            if context.bot_mode!="Manual" or self.window.tk.call("grab","current",self.window._w):
                panel.hide();return
            try:
                mon=selected_pokemon(context)
                info=describe(mon)
            except (AttributeError,KeyError,IndexError,ValueError,RuntimeError,OSError,TypeError):
                info=None;mon=None
            rating=""
            if info is not None:
                key=(mon.species.index,info[1],info[4])
                if key not in self._iv_rating_cache:
                    try:
                        from intelligent_hunt import competitive_preset,ivs
                        from modules.pokemon import get_species_by_index
                        from modules.gui.intelligent_hunt import nature_effect
                        # Traverse only the relevant evolution path.
                        index={mon.species.index:mon.species};target=mon.species
                        while len(target.evolutions)==1:
                            nxt=target.evolutions[0].target_species_index
                            if nxt in index:break
                            target=get_species_by_index(nxt);index[nxt]=target
                        tier="Custom IVs"
                        for quality in ("Strict","Balanced","Relaxed"):
                            build=competitive_preset(mon.species,index,quality=quality)
                            if all(v>=floor for v,floor in zip(info[4],ivs(build["minimum"]))):
                                tier=quality+" IVs";break
                        build=competitive_preset(mon.species,index)
                        rating=tier+" · "+build["role"]+"\n"+nature_effect(info[1])
                        if info[1]!=build["nature"]:rating+="\nSuggested: "+build["nature"]
                    except (AttributeError,ValueError,KeyError,ImportError,TypeError):rating=""
                    if len(self._iv_rating_cache)>=128:self._iv_rating_cache.clear()
                    self._iv_rating_cache[key]=rating
                rating=self._iv_rating_cache[key]
            panel.update(info,rating)
        except Exception as exc:
            # A convenience display must never terminate emulation.
            panel.hide()
            if not self._iv_error_logged:
                self._iv_error_logged=True
                print("IV inspector suspended after display error:",repr(exc),flush=True)
            self._next_iv_poll=now+2.0

    def _gamepad_toggle_fullscreen(self) -> None:
        """Y toggles only the active, manual-mode emulator (not another window)."""
        if context.bot_mode != "Manual" or self._stepping_mode or self._use_opengl:
            return
        # Do not switch layouts while a dialog or another application has focus.
        focused = self.window.focus_get()
        if focused is not None and focused.winfo_toplevel() == self.window:
            if self.canvas is not None and self.canvas.winfo_exists():
                self.toggle_fullscreen()

    def _restore_winner_scale_if_needed(self) -> None:
        """Restore normal GUI only for the shiny-winning batch member.

        Check at most once every 1.5 s; never touch game RNG or save data.
        """
        if self._scale != 1 or os.environ.get('POKEBOT_GRID_COMPACT') != '1':
            return
        now = time.monotonic()
        if now < self._next_grid_winner_check:
            return
        self._next_grid_winner_check = now + 1.5
        batch = os.environ.get('POKEBOT_STARTER_BATCH_ID')
        if not batch:
            return
        try:
            from starter_batch_coordinator import read_winner
            winner = read_winner(batch)
            if winner and winner.get('profile') == context.profile.path.name:
                self.scale = 2 * get_integer_ui_scale()
                os.environ['POKEBOT_GRID_COMPACT'] = '0'
        except (OSError, ValueError, AttributeError):
            return

    def on_settings_updated(self) -> None:
        self._controls.update()
        if not context.video and self._placeholder_image is None:
            self._generate_placeholder_image()
        elif context.video and self._placeholder_image is not None:
            self._placeholder_image = None

    @property
    def scale(self) -> int:
        return self._scale

    @scale.setter
    def scale(self, scale: int) -> None:
        if self.application_fullscreen:
            self.toggle_application_fullscreen()
        if self._iv_inspector is not None:self._iv_inspector.hide()
        if self._fullscreen:
            self.toggle_fullscreen()
        self._controls.remove_from_window()
        self._scale = scale
        if scale > 1:
            self.window.geometry(
                "%dx%d"
                % (
                    self.width * self._scale + self._controls.get_additional_width(),
                    self.height * self._scale + self._controls.get_additional_height(),
                )
            )
        else:
            self.window.geometry(f"{self.width}x{self.height}")

        self.window.rowconfigure(0, weight=0, minsize=self.height * self._scale)
        self.window.rowconfigure(1, weight=1)
        self.window.columnconfigure(0, weight=0, minsize=self.width * self._scale)
        self.window.columnconfigure(1, weight=1)

        self.canvas.config(width=self.width * self._scale, height=self.height * self._scale)
        self.center_of_canvas = (self._scale * self.width // 2, self._scale * self.height // 2)

        if not context.video:
            self._generate_placeholder_image()

        if scale > 1:
            self._controls.add_to_window()
            if not context.debug and not self._use_opengl:
                from responsive_ui import place_window, work_area
                _,_,aw,ah=work_area(self.window)
                self.window.grid_rowconfigure(0,weight=1,minsize=0)
                self.window.grid_rowconfigure(1,weight=0,minsize=0)
                self.window.grid_columnconfigure(0,weight=1,minsize=0)
                self.window.grid_columnconfigure(1,weight=0,minsize=0)
                self.canvas.configure(width=1,height=1,background='black',highlightthickness=0)
                self.canvas.grid_configure(sticky='NSEW')
                self.window.minsize(min(360,max(1,aw-48)),min(340,max(1,ah-70)))
                from handheld_ui import handheld,main_size
                self.window.grid_columnconfigure(2,weight=0,minsize=0)
                if handheld(self.window):
                    self.window.minsize(min(650,max(1,aw-48)),min(340,max(1,ah-70)))
                    place_window(self.window,main_size(work_area(self.window)))
                else:
                    place_window(self.window,(max(scaled(620),self.width*scale),max(scaled(650),self.height*scale+self._controls.get_additional_height())))
                self.window.update_idletasks()
                self._controls.layout_workspace()
        else:
            self.window.minsize(1,1)

    @property
    def fullscreen(self) -> bool:
        return self._fullscreen

    @property
    def application_fullscreen(self) -> bool:
        return self._application_fullscreen.active

    def _refresh_display_mode(self):
        if self._controls is not None:
            refresh=getattr(self._controls,"refresh_display_mode",None)
            if callable(refresh):refresh()
            resize=getattr(self._controls,"layout_workspace",None)
            if callable(resize):resize()
        self._fullscreen_pixels=None
        self._fullscreen_placeholder_size=None
        self._next_video_draw=0.0

    def toggle_application_fullscreen(self, event=None):
        """Desktop fullscreen retains the menu bar, controls and live game."""
        if self.canvas is None or self._controls is None or context.emulator is None:
            return "break"
        if self._fullscreen:
            return self.toggle_fullscreen()
        if self._use_opengl:
            context.message="App fullscreen is available in the standard display."
            return "break"
        if self.scale<=1 and not self.application_fullscreen:
            return self.toggle_fullscreen()
        if self._stepping_mode and not self.application_fullscreen:
            return "break"
        if getattr(self,"_fullscreen_transition",False):
            return "break"
        self._fullscreen_transition=True
        try:
            self._application_fullscreen.toggle()
            self._refresh_display_mode()
            self.canvas.focus_set()
        finally:
            self._fullscreen_transition=False
        return "break"

    def toggle_fullscreen(self, event=None):
        """Game-only fullscreen; preserve controls, emulator, and current profile."""
        if self.canvas is None or self._controls is None:
            return "break"
        if self._use_opengl:
            context.message = "Fullscreen is available in the standard (non-OpenGL) display."
            return "break"
        if not self._fullscreen and self._stepping_mode:
            return "break"
        if getattr(self, '_fullscreen_transition', False):
            return "break"
        emulator = context.emulator
        if emulator is None:
            return "break"
        settings = playback_settings(emulator)
        bot_mode = context.bot_mode
        self._fullscreen_transition = True
        try:
            # A hidden speed button must not keep keyboard focus during the swap.
            self.canvas.focus_set()
            self._toggle_fullscreen_layout()
            self.canvas.focus_set()
        finally:
            self._fullscreen_transition = False
            # Never undo a real mode switch (e.g. safety/manual handoff).
            if context.emulator is emulator and context.bot_mode == bot_mode:
                restore_playback_settings(emulator, settings)
                self.on_settings_updated()
        return "break"

    def _toggle_fullscreen_layout(self):
        if not self._fullscreen:
            if self.application_fullscreen:
                self._application_fullscreen.leave()
                self._refresh_display_mode()
            if self._iv_inspector is not None:self._iv_inspector.hide()
            self.window.update_idletasks()
            # Keep controls alive (including debug tabs and current menu state).
            hidden = [w for w in (self.frame, getattr(self._controls,"_handheld_shell",None) or self._controls.frame,
                       getattr(self._controls, "debug_frame", None))
                      if w is not None and w.winfo_manager() == "grid"]
            self._windowed_layout = {
                "geometry": self.window.geometry(),
                "wm_state": self.window.state(),
                "resizable": self.window.resizable(),
                "menu": self.window.cget("menu"),
                "rows": [self.window.grid_rowconfigure(i) for i in (0, 1)],
                "columns": [self.window.grid_columnconfigure(i) for i in (0, 1, 2)],
                "canvas_bg": self.canvas.cget("background"),
                "canvas_highlight": self.canvas.cget("highlightthickness"),
                "canvas_sticky":self.canvas.grid_info().get("sticky","nw"),
                "canvas_size":(self.canvas.cget("width"),self.canvas.cget("height")),
                "hidden": hidden,
            }
            for w in hidden:
                w.grid_remove()
            self.window.config(menu="")
            self.window.resizable(True, True)
            self.window.grid_rowconfigure(0, weight=1, minsize=0)
            self.window.grid_rowconfigure(1, weight=0, minsize=0)
            self.window.grid_columnconfigure(0, weight=1, minsize=0)
            self.window.grid_columnconfigure(1, weight=0, minsize=0)
            self.window.grid_columnconfigure(2, weight=0, minsize=0)
            self.canvas.configure(width=1, height=1, background="black", highlightthickness=0)
            self.canvas.grid_configure(sticky="NSEW")
            self._fullscreen = True
            self.window.attributes("-fullscreen", True)
            self._exit_fullscreen_button=ttk.Button(self.window,text='Exit fullscreen (F11 / Esc / Y)',style='Touch.TButton',command=self.toggle_fullscreen)
            self._exit_fullscreen_button.place(relx=1.0,x=-8,y=8,anchor='ne')
        else:
            state = self._windowed_layout
            self._fullscreen = False
            self.window.attributes("-fullscreen", False)
            if getattr(self,'_exit_fullscreen_button',None) is not None:
                self._exit_fullscreen_button.destroy(); self._exit_fullscreen_button=None
            self.window.config(menu=state["menu"])
            for i, config in enumerate(state["rows"]):
                self.window.grid_rowconfigure(i, **config)
            for i, config in enumerate(state["columns"]):
                self.window.grid_columnconfigure(i, **config)
            self.canvas.configure(width=state["canvas_size"][0], height=state["canvas_size"][1],
                                  background=state["canvas_bg"], highlightthickness=state["canvas_highlight"])
            self.canvas.grid_configure(sticky=state["canvas_sticky"])
            for w in state["hidden"]:
                if w.winfo_exists():
                    w.grid()
            self.window.resizable(*state["resizable"])
            self.window.geometry(state["geometry"])
            if state.get("wm_state")=="zoomed":
                self.window.state("zoomed")
            self.center_of_canvas = (self.width*self.scale//2, self.height*self.scale//2)
            self._windowed_layout = None
            self._refresh_display_mode()
        self._fullscreen_placeholder_size = None
        self._fullscreen_pixels = None
        self._next_video_draw = 0.0
        self._next_fullscreen_status = 0.0
        self.window.update_idletasks()
        # The regular render loop redraws video at the new dimensions.
        # Avoid a nested window.update() while handling a Tk input event.
        if not context.video:
            self._generate_placeholder_image()
        return "break"

    def _display_size(self):
        if not self._fullscreen and (context.debug or self._use_opengl or self.scale==1):
            return self.width*self.scale, self.height*self.scale
        w, h = self.canvas.winfo_width(), self.canvas.winfo_height()
        if w <= 1 or h <= 1:
            w, h = self.window.winfo_width(), self.window.winfo_height()
        if w <= 1 or h <= 1:
            w, h = self.window.winfo_screenwidth(), self.window.winfo_screenheight()
        self.center_of_canvas = (w//2, h//2)
        return fit_game(w, h)

    def toggle_stepping_mode(self) -> None:
        if self._fullscreen:
            return

        self._stepping_mode = not self._stepping_mode
        if self._stepping_mode:

            def update_back_button():
                if len(self._step_history) > 1:
                    self._back_button.config(background="orange", state="normal")
                else:
                    self._back_button.config(background="grey", state="disabled")

            def next_step(*args):
                if len(args) > 0 and args[0].state & 4 != 0 and not stepping_mode_forward_key.startswith("<Control-"):
                    return

                self._current_step += 1
                self._step_history.append(context.emulator.get_save_state())
                update_back_button()

            def previous_step(*args):
                if len(args) > 0 and args[0].state & 4 != 0 and not stepping_mode_reverse_key.startswith("<Control-"):
                    return

                if len(self._step_history) > 1:
                    self._current_step -= 1
                    self._step_history.pop()
                    save_state = self._step_history[-1]
                    context.emulator.load_save_state(save_state)
                    update_back_button()

            self._stepping_button = Button(
                self.window, text="⮞", padx=8, background="red", foreground="white", command=next_step, cursor="hand2"
            )
            self._stepping_button.place(x=32, y=0)

            self._back_button = Button(
                self.window, text="⮜", padx=8, foreground="white", command=previous_step, cursor="hand2"
            )
            self._back_button.place(x=0, y=0)
            update_back_button()

            self._current_step = 0
            self._step_history.append(context.emulator.get_save_state())

            bind_reference_forward = self.window.bind(stepping_mode_forward_key, next_step)
            bind_reference_reverse = self.window.bind(stepping_mode_reverse_key, previous_step)

            self._stepping_mode_bound_keys.append((stepping_mode_forward_key, bind_reference_forward))
            self._stepping_mode_bound_keys.append((stepping_mode_reverse_key, bind_reference_reverse))
        else:
            self._back_button.destroy()
            self._stepping_button.destroy()
            self._step_history.clear()
            for sequence, function_reference in self._stepping_mode_bound_keys:
                self.window.unbind(sequence, function_reference)
            self._stepping_mode_bound_keys.clear()

    def _generate_placeholder_image(self):
        if self._gpu_display is not None:
            self._gpu_display.hide()
        size = self._display_size()
        self._fullscreen_placeholder_size = size
        self._fullscreen_pixels = None
        image = generate_placeholder_image(*size)
        if self._current_canvas_image_id:
            self.canvas.delete(self._current_canvas_image_id)
        self._current_canvas_image_id = None
        self._placeholder_image = PIL.ImageTk.PhotoImage(image)
        self.current_canvas_image = self._placeholder_image
        self._current_canvas_image_id = self.canvas.create_image(self.center_of_canvas, image=self.current_canvas_image, state="normal")

    def _update_image(self, image: PIL.Image):
        if not context.debug and not self._use_opengl and self._gpu_display is not None:
            if self._gpu_display.present(image):
                # The native viewport owns scaling. Do not allocate a large Tk image.
                if self._current_canvas_image_id:
                    self.canvas.delete(self._current_canvas_image_id)
                    self._current_canvas_image_id=None
                self.current_canvas_image=None
                self._placeholder_image=None
                self._fullscreen_pixels=None
                return
        size=self._display_size()
        photo=self.current_canvas_image
        # Source pixels are only GBA-sized; compare before expensive upscaling.
        # Include target geometry and centre so resizing never reuses stale output.
        pixels=(size,tuple(self.center_of_canvas),image.mode,image.size,image.tobytes())
        if pixels==self._fullscreen_pixels and self._current_canvas_image_id and photo is not None:
            return
        self._fullscreen_pixels=pixels
        resized=image.resize(size, resample=PIL.Image.Resampling.NEAREST)
        same_size=photo is not None and (photo.width(),photo.height())==size
        if same_size and not self._fullscreen and size[0]*size[1]<=240*160*4:
            photo.paste(resized)
        else:
            # Pillow documents paste into a displayed PhotoImage as potentially
            # very slow. Swap the image for fullscreen instead of mutating it.
            self.current_canvas_image=PIL.ImageTk.PhotoImage(image=resized)
        if self._current_canvas_image_id:
            if self.current_canvas_image is not photo:
                self.canvas.itemconfigure(self._current_canvas_image_id,image=self.current_canvas_image)
            self.canvas.coords(self._current_canvas_image_id,*self.center_of_canvas)
        else:
            self._current_canvas_image_id=self.canvas.create_image(self.center_of_canvas,image=self.current_canvas_image,state='normal')
    def _update_window(self):
        if not context.video and self._display_size() != self._fullscreen_placeholder_size:
            self._generate_placeholder_image()
        if self.scale > 1 and not self._fullscreen:
            self._controls.on_frame_render()

        # update() already drains idle tasks; avoid a second synchronous Tk pass.
        self.window.update()

    def _add_canvas(self) -> None:
        if self._use_opengl:
            self._glfw_gui = GlfwGui(None, None)
            threading.Thread(target=self._glfw_gui.run_opengl_window, daemon=True).start()
        self.canvas = Canvas(self.window, width=self.width * self._scale, height=self.height * self._scale)
        if not self._use_opengl:
            self.canvas.grid(sticky="NW", row=0, column=0)
            if not context.debug:
                self._gpu_display=GPUDisplay(self.canvas,self._renderer_mode)

        if not self._use_opengl and not context.debug:
            self.canvas.bind("<Double-Button-1>", self.toggle_fullscreen)

        if context.debug:

            def handle_click_on_video_output(event):
                if context.video:
                    self._controls.on_video_output_click((event.x // self.scale, event.y // self.scale), self.scale)

            self.canvas.bind("<Button-1>", handle_click_on_video_output)
