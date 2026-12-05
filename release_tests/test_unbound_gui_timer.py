"""Execute the actual GUI timer closure without a Tk display or a ROM."""
import ast
from pathlib import Path
import textwrap
from types import SimpleNamespace
import unittest

SOURCE=Path(__file__).resolve().parents[1]/"app"/"unbound_session.py"

def make_timer(*, fail_save=False, paused_start=False, speed_value='1x'):
    tree=ast.parse(SOURCE.read_text(encoding="utf-8"))
    node=next(n for n in ast.walk(tree) if isinstance(n,ast.FunctionDef) and n.name=="tick")
    # Preserve the real callback body and its nonlocal declarations.
    setup="""
def harness(clock, root, emulator, pacer, calls, fail_save, paused_start, speed_value):
    paused=paused_start
    fps_started=0
    fps_frames=0
    last_hunt_update=0
    last=None
    last_saved_frame=-1
    closed=False
    closing=False
    frame_number=1
    checkpoint_due=60
    resume_enabled=True
    speed=SimpleNamespace(get=lambda:speed_value)
    auto=SimpleNamespace(active=False)
    fps_text=SimpleNamespace(set=lambda x:None)
    save_status=SimpleNamespace(set=lambda x:calls.append(x))
    time=SimpleNamespace(monotonic=lambda:clock[0])
    messagebox=SimpleNamespace(showerror=lambda *a,**kw:calls.append(("error",a)))
    def clear():pass
    def draw_screen():pass
    def save_resume():
        nonlocal last_saved_frame,checkpoint_due
        calls.append("save")
        checkpoint_due=clock[0]+60
        if fail_save:raise OSError("test disk failure")
        last_saved_frame=frame_number
"""
    code=setup+textwrap.indent(ast.unparse(node),"    ")+"\n    return tick,lambda:last_saved_frame\n"
    ns={"SimpleNamespace":SimpleNamespace}
    exec(compile(code,"actual_tick_harness","exec"),ns)
    clock=[1.0];calls=[]
    root=SimpleNamespace(after=lambda *a:calls.append("scheduled"),after_idle=lambda callback:callback(),destroy=lambda:calls.append("destroyed"))
    def fast_frame():
        calls.append("fast frame")
        clock[0]+=.004
    emulator=SimpleNamespace(run_single_frame=lambda **kw:calls.append("frame"),run_unbound_fast_frame=fast_frame)
    pacer=SimpleNamespace(due=lambda _:1,advance=lambda *a:None,delay_ms=lambda _:1)
    tick,saved=ns["harness"](clock,root,emulator,pacer,calls,fail_save,paused_start,speed_value)
    return tick,saved,clock,calls

class GuiTimerTests(unittest.TestCase):
    def test_first_frame_does_not_crash_or_save_prematurely(self):
        tick,saved,clock,calls=make_timer()
        tick()
        self.assertEqual(calls,["frame","scheduled"])
        self.assertEqual(saved(),-1)
    def test_periodic_checkpoint(self):
        tick,saved,clock,calls=make_timer()
        clock[0]=61
        tick()
        self.assertIn("save",calls)
        self.assertEqual(saved(),1)
        self.assertNotIn("destroyed",calls)
    def test_failed_checkpoint_does_not_crash_timer(self):
        tick,saved,clock,calls=make_timer(fail_save=True)
        clock[0]=61
        tick()
        self.assertEqual(saved(),1)
        self.assertIn("Resume autosave failed: test disk failure",calls)
        self.assertNotIn("destroyed",calls)
        self.assertEqual(calls[-1],"scheduled")
    def test_new_pause_checkpoints_without_running_frame(self):
        tick,saved,clock,calls=make_timer(paused_start=True)
        tick()
        self.assertEqual(calls,["save","scheduled"])
        self.assertEqual(saved(),1)

    def test_fast_batch_is_time_bounded_and_yields(self):
        for speed in ("Fast","Turbo"):
            tick,saved,clock,calls=make_timer(speed_value=speed)
            tick()
            self.assertGreaterEqual(calls.count("fast frame"),4)
            self.assertLessEqual(calls.count("fast frame"),6)
            self.assertEqual(calls[-1],"scheduled")
            self.assertNotIn("destroyed",calls)

    def test_paused_turbo_does_not_advance(self):
        tick,saved,clock,calls=make_timer(speed_value="Turbo",paused_start=True)
        tick()
        self.assertEqual(calls,["save","scheduled"])
