import importlib.util
from pathlib import Path
import unittest
from types import SimpleNamespace

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location("gpu_display",ROOT/"app/modules/gui/gpu_display.py")
gpu=importlib.util.module_from_spec(spec)
spec.loader.exec_module(gpu)

class Fake:
    renderer="Test GPU"
    def __init__(self,widget):
        self.frames=[];self.closed=False;self.hidden=False;self.fail=False
    def present(self,image):
        if self.fail:raise RuntimeError("context lost")
        self.frames.append(image);return True
    def hide(self):self.hidden=True
    def close(self):self.closed=True

class GPUDisplayTests(unittest.TestCase):
    def test_viewport_aspect(self):
        self.assertEqual(gpu.viewport(1920,1080),(150,0,1620,1080))
        self.assertEqual(gpu.viewport(240,320),(0,80,240,160))
        self.assertEqual(gpu.viewport(240,160),(0,0,240,160))
        self.assertEqual(gpu.viewport(0,0),(0,0,1,1))
    def test_hardware_selection(self):
        self.assertTrue(gpu.hardware_renderer("NVIDIA","RTX",0))
        self.assertTrue(gpu.hardware_renderer("AMD","Radeon",0))
        self.assertFalse(gpu.hardware_renderer("Microsoft","GDI Generic",0))
        self.assertFalse(gpu.hardware_renderer("Mesa","llvmpipe",0))
        self.assertFalse(gpu.hardware_renderer("Vendor","Adapter",0x40))
        self.assertTrue(gpu.hardware_renderer("Vendor","Adapter",0x1040))
    def test_lazy_gpu_and_cpu_override(self):
        d=gpu.GPUDisplay(object(),factory=Fake)
        self.assertFalse(d.active)
        self.assertTrue(d.present("native frame"))
        backend=d.backend
        self.assertEqual(backend.frames,["native frame"])
        self.assertIn("Test GPU",d.label)
        d.hide()
        self.assertTrue(backend.hidden)
        self.assertTrue(d.present("next"))
        d.set_mode("cpu")
        self.assertTrue(backend.closed)
        self.assertFalse(d.present("frame"))
        self.assertIsNone(d.backend)
        d.set_mode("auto")
        self.assertTrue(d.present("frame"))
    def test_failed_initialization_is_bounded(self):
        attempts=[];now=[0]
        def fail(widget):attempts.append(1);raise RuntimeError("driver missing")
        d=gpu.GPUDisplay(object(),factory=fail,clock=lambda:now[0])
        for t in range(10):
            now[0]=t;self.assertFalse(d.present("frame"))
        self.assertEqual(len(attempts),1)
        self.assertIn("fallback",d.label)
        now[0]=30
        self.assertFalse(d.present("frame"))
        self.assertEqual(len(attempts),2)
    def test_context_loss_recovers_once(self):
        now=[0]
        d=gpu.GPUDisplay(object(),factory=Fake,clock=lambda:now[0])
        self.assertTrue(d.present("frame"))
        old=d.backend;old.fail=True
        self.assertFalse(d.present("frame"))
        self.assertTrue(old.closed)
        now[0]=9
        self.assertFalse(d.present("frame"))
        now[0]=10
        self.assertTrue(d.present("frame"))
        self.assertIsNot(d.backend,old)
        d.backend.fail=True
        self.assertFalse(d.present("frame"))
        now[0]=20
        self.assertFalse(d.present("frame"))
    def test_software_override_and_budget(self):
        d=gpu.GPUDisplay(object(),factory=lambda _:self.fail("CPU must not initialize GPU"),mode="cpu")
        self.assertFalse(d.present("frame"))
        d.last_draw_seconds=.04
        self.assertAlmostEqual(d.interval(0,0),.16)
        self.assertAlmostEqual(d.interval(1,0),1/60)
