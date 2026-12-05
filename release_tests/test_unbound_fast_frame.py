"""Exercise actual fast-frame implementation with a fake core."""
import ast
from pathlib import Path
from types import SimpleNamespace
import unittest

class FastFrameTests(unittest.TestCase):
    def method(self,name):
        source=Path(__file__).resolve().parents[1]/"app"/"modules"/"libmgba.py"
        tree=ast.parse(source.read_text(encoding="utf-8"))
        method=next(n for n in ast.walk(tree) if isinstance(n,ast.FunctionDef) and n.name==name)
        import time
        ns={"time":time,"PIL":SimpleNamespace(Image=SimpleNamespace(Image=object))}
        exec(compile(ast.fix_missing_locations(ast.Module(body=[method],type_ignores=[])),"actual_fast_method","exec"),ns)
        return ns[name]
    def test_each_frame_runs_input_audio_and_callback(self):
        calls=[]
        core=SimpleNamespace(run_frame=lambda:calls.append("frame"))
        emu=SimpleNamespace(_core=core,_pressed_inputs=1,_held_inputs=16,_prev_pressed_inputs=0,
            set_inputs=lambda n:calls.append(("input",n)),
            _gba_audio=SimpleNamespace(clear=lambda:calls.append("audio")))
        emu._on_frame_callback=lambda:calls.append(("observe",emu._pressed_inputs))
        step=self.method("run_fast_frame")
        step(emu)
        step(emu)
        self.assertEqual(calls,[("input",17),"frame","audio",("observe",0),("input",16),"frame","audio",("observe",0)])
        self.assertEqual(emu._prev_pressed_inputs,0)
    def test_native_frameskip_changes_only_renderer_counter(self):
        video=SimpleNamespace(frameskip=0,frameskipCounter=3)
        emu=SimpleNamespace(_core=SimpleNamespace(_native=SimpleNamespace(video=video)))
        set_skip=self.method("set_render_frameskip")
        self.assertTrue(set_skip(emu,7))
        self.assertEqual((video.frameskip,video.frameskipCounter),(7,0))
        video.frameskipCounter=4
        self.assertTrue(set_skip(emu,7))
        self.assertEqual(video.frameskipCounter,4)
        self.assertTrue(set_skip(emu,0))
        self.assertEqual((video.frameskip,video.frameskipCounter),(0,0))
        with self.assertRaises(ValueError):set_skip(emu,99)
    def test_missing_native_skip_falls_back(self):
        emu=SimpleNamespace(_core=SimpleNamespace(_native=SimpleNamespace(video=object())))
        self.assertFalse(self.method("set_render_frameskip")(emu,7))

    def test_original_unthrottled_path_dispatches_once(self):
        calls=[]
        emu=SimpleNamespace(_throttled=False,run_fast_frame=lambda **kw:calls.append(kw))
        self.method("run_single_frame")(emu)
        self.assertEqual(calls,[{"track_performance":True}])

    def test_screenshot_rolls_back_and_restores_native_skip(self):
        calls=[]
        emu=SimpleNamespace(_video_enabled=False,
            get_render_frameskip=lambda:7,
            get_save_state=lambda:b"original",
            set_video_enabled=lambda value:calls.append(("video",value)),
            set_render_frameskip=lambda value:calls.append(("skip",value)),
            _core=SimpleNamespace(run_frame=lambda:calls.append("peek")),
            get_current_screen_image=lambda:SimpleNamespace(convert=lambda mode:SimpleNamespace(copy=lambda:"image")),
            load_save_state=lambda state:calls.append(("restore",state)) or True)
        self.assertEqual(self.method("get_screenshot")(emu),"image")
        self.assertEqual(calls,[("video",True),("skip",0),"peek",("restore",b"original"),("video",False),("skip",7)])

    def test_tracked_fast_path_preserves_callbacks_and_frame_statistics(self):
        calls=[]
        emu=SimpleNamespace(_pressed_inputs=1,_held_inputs=0,_prev_pressed_inputs=0,
            set_inputs=lambda n:calls.append(("input",n)),
            _core=SimpleNamespace(run_frame=lambda:calls.append("frame")),
            _gba_audio=SimpleNamespace(clear=lambda:calls.append("audio")),
            _on_frame_callback=lambda:calls.append("observe"),
            _performance_tracker=SimpleNamespace(time_spent_emulating=0,time_spent_total=0,track_frame=lambda:calls.append("stats")))
        step=self.method("run_fast_frame")
        step(emu,track_performance=True)
        self.assertEqual(calls,[("input",1),"frame","audio","observe","stats"])
        self.assertEqual(emu._pressed_inputs,0)
