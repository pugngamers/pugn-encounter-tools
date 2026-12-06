import ast
import importlib.util
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("fullscreen_layout", ROOT / "app/modules/gui/fullscreen_layout.py")
layout = importlib.util.module_from_spec(spec)
spec.loader.exec_module(layout)

class Emulator:
    def __init__(self, settings):
        self.throttle, self.factor, self.video, self.audio, self.skip = settings
        self.calls = []
    def get_throttle(self): return self.throttle
    def get_speed_factor(self): return self.factor
    def get_video_enabled(self): return self.video
    def get_audio_enabled(self): return self.audio
    def get_render_frameskip(self): return self.skip
    def set_throttle(self, x):
        self.calls.append("throttle")
        self.throttle = x
        self.skip = 0 if x or self.video else 7
    def set_speed_factor(self, x):
        self.calls.append("factor")
        self.factor = x
    def set_video_enabled(self, x):
        self.calls.append("video")
        self.video = x
        self.skip = 0 if x or self.throttle else 7
    def set_audio_enabled(self, x):
        self.calls.append("audio")
        self.audio = x
    def set_render_frameskip(self, x):
        self.calls.append("skip")
        self.skip = x
        return True

class FullscreenSpeedTests(unittest.TestCase):
    def screen(self, settings):
        emulator = Emulator(settings)
        context = SimpleNamespace(emulator=emulator, bot_mode="Manual")
        tree = ast.parse((ROOT / "app/modules/gui/emulator_screen.py").read_text(encoding="utf-8"))
        cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "EmulatorScreen")
        method = next(n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == "toggle_fullscreen")
        namespace = {"context": context, "playback_settings": layout.playback_settings,
                     "restore_playback_settings": layout.restore_playback_settings}
        exec(compile(ast.Module(body=[method], type_ignores=[]), "<toggle>", "exec"), namespace)
        screen = SimpleNamespace(canvas=Mock(), _controls=Mock(), _use_opengl=False,
                                 _fullscreen=False, _stepping_mode=False, on_settings_updated=Mock())
        def change_layout():
            screen._fullscreen = not screen._fullscreen
            emulator.throttle, emulator.factor, emulator.video, emulator.audio, emulator.skip = True, 1, True, True, 0
        screen._toggle_fullscreen_layout = change_layout
        toggle = lambda: namespace["toggle_fullscreen"](screen)
        return screen, context, emulator, toggle

    def test_all_speed_modes_in_both_directions(self):
        for settings in [(True, n, True, True, 0) for n in (1, 2, 3, 4, 8, 16, 32)] + [
                (False, 1, True, False, 0), (False, 8, True, True, 7), (False, 1, False, False, 7)]:
            with self.subTest(settings=settings):
                screen, context, emu, toggle = self.screen(settings)
                for expected in (True, False):
                    self.assertEqual(toggle(), "break")
                    self.assertEqual(screen._fullscreen, expected)
                    self.assertEqual(layout.playback_settings(emu), settings)
                self.assertEqual(screen.canvas.focus_set.call_count, 4)
                self.assertEqual(screen.on_settings_updated.call_count, 2)

    def test_latest_fullscreen_speed_wins_on_exit(self):
        screen, context, emu, toggle = self.screen((True, 4, True, True, 0))
        toggle()
        emu.set_throttle(False)
        emu.set_render_frameskip(7)
        expected = layout.playback_settings(emu)
        toggle()
        self.assertEqual(layout.playback_settings(emu), expected)

    def test_no_reconfiguration_when_settings_unchanged(self):
        settings = (False, 4, True, True, 7)
        screen, context, emu, toggle = self.screen(settings)
        screen._toggle_fullscreen_layout = Mock()
        toggle()
        self.assertEqual(emu.calls, [])

    def test_mode_switch_does_not_restore_stale_speed(self):
        screen, context, emu, toggle = self.screen((False, 1, True, False, 7))
        original = screen._toggle_fullscreen_layout
        def switch():
            original()
            context.bot_mode = "Spin"
        screen._toggle_fullscreen_layout = switch
        toggle()
        self.assertEqual(layout.playback_settings(emu), (True, 1, True, True, 0))

    def test_nested_and_debug_transition_rejected(self):
        screen, context, emu, toggle = self.screen((True, 8, True, True, 0))
        screen._fullscreen_transition = True
        self.assertEqual(toggle(), "break")
        self.assertFalse(screen._fullscreen)
        screen._fullscreen_transition = False
        screen._stepping_mode = True
        self.assertEqual(toggle(), "break")
        self.assertFalse(screen._fullscreen)


class FullscreenPerformanceTests(unittest.TestCase):
    def test_accelerated_render_budget(self):
        self.assertAlmostEqual(layout.fullscreen_draw_interval(1,0,.05),1/60)
        self.assertAlmostEqual(layout.fullscreen_draw_interval(8,0,.001),1/15)
        self.assertAlmostEqual(layout.fullscreen_draw_interval(0,7,.001),1/12)
        self.assertAlmostEqual(layout.fullscreen_draw_interval(8,0,.04),.2)
        self.assertEqual(layout.fullscreen_draw_interval(8,0,2),.5)

    def test_indicator_distinguishes_requested_and_measured_speed(self):
        self.assertIn("8x selected | 60 FPS (1.0x actual)",layout.fullscreen_speed_label(8,0,True,60))
        self.assertIn("Turbo selected",layout.fullscreen_speed_label(0,7,True,500))
        self.assertIn("Max selected",layout.fullscreen_speed_label(0,7,False,500))

    def test_fixed_speed_clock_does_not_accumulate_sleep_debt(self):
        clock_spec=importlib.util.spec_from_file_location("unbound_pacing",ROOT/"app/modules/unbound_pacing.py")
        pacing=importlib.util.module_from_spec(clock_spec)
        clock_spec.loader.exec_module(pacing)
        clock=pacing.AcceleratedFrameClock()
        clock.begin(8,0)
        period=1/(59.727500569606*8)
        self.assertAlmostEqual(clock.delay(.001),period-.001)
        clock.begin(8,period)
        self.assertAlmostEqual(clock.delay(period+.001),period-.001)
        self.assertEqual(clock.delay(100),0)
        clock.begin(8,100)
        self.assertAlmostEqual(clock.delay(100),period)
        clock.begin(4,200)
        self.assertAlmostEqual(clock.delay(200),period*2)
        clock.reset()
        self.assertIsNone(clock.deadline)
