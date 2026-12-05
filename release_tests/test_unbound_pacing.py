import sys
from pathlib import Path
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"app"))
from modules.unbound_pacing import FramePacer

class PacingTests(unittest.TestCase):
    def test_one_second_with_coarse_windows_timer(self):
        p=FramePacer()
        p.reset(0)
        now=0
        frames=0
        while now<10:
            n=p.due(now)
            frames+=n
            p.advance(n,now)
            # Simulate a coarse ~15.625ms timer plus 1ms per frame.
            now+=n*.001
            now+=max(.015625,p.delay_ms(now)/1000)
        self.assertLess(abs(frames-10*59.7275),5)

    def test_stall_drops_backlog(self):
        p=FramePacer()
        p.reset(0)
        self.assertEqual(p.due(100),4)
        p.advance(4,100)
        self.assertEqual(p.due(100),0)
        self.assertGreater(p.delay_ms(100),0)

    def test_pause_reset_and_no_early_frame(self):
        p=FramePacer()
        p.reset(20)
        self.assertEqual(p.due(20),1)
        p.advance(1,20)
        self.assertEqual(p.due(20.001),0)
        p.reset(500)
        self.assertEqual(p.due(500),1)
