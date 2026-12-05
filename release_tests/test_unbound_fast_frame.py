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
        ns={}
        exec(compile(ast.fix_missing_locations(ast.Module(body=[method],type_ignores=[])),"actual_fast_method","exec"),ns)
        return ns[name]
    def test_each_frame_runs_input_audio_and_callback(self):
        calls=[]
        core=SimpleNamespace(run_frame=lambda:calls.append("frame"))
        emu=SimpleNamespace(_core=core,_pressed_inputs=1,_held_inputs=16,_prev_pressed_inputs=0,
            set_inputs=lambda n:calls.append(("input",n)),
            _gba_audio=SimpleNamespace(clear=lambda:calls.append("audio")))
        emu._on_frame_callback=lambda:calls.append(("observe",emu._pressed_inputs))
        step=self.method("run_unbound_fast_frame")
        step(emu)
        step(emu)
        self.assertEqual(calls,[("input",17),"frame","audio",("observe",0),("input",16),"frame","audio",("observe",0)])
        self.assertEqual(emu._prev_pressed_inputs,0)
    def test_native_frameskip_changes_only_renderer_counter(self):
        video=SimpleNamespace(frameskip=0,frameskipCounter=3)
        emu=SimpleNamespace(_core=SimpleNamespace(_native=SimpleNamespace(video=video)))
        set_skip=self.method("set_unbound_frameskip")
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
        self.assertFalse(self.method("set_unbound_frameskip")(emu,7))
