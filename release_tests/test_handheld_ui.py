import sys
from pathlib import Path
import tempfile
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"app"))
from handheld_ui import use_handheld,main_size,panel_width,dialog_size,load_layout,save_layout

class HandheldTests(unittest.TestCase):
    def test_model_and_override(self):
        ally=("ASUSTeK COMPUTER INC.","ROG Ally X RC72LA","RC72LA")
        original=("ASUSTeK COMPUTER INC.","ROG Ally RC71L","RC71L")
        xbox=("ASUSTeK COMPUTER INC.","ROG Xbox Ally X RC73XA","RC73XA")
        self.assertTrue(use_handheld("Auto",ally))
        self.assertFalse(use_handheld("Auto",original))
        self.assertFalse(use_handheld("Auto",xbox))
        self.assertFalse(use_handheld("Auto",("","","")))
        self.assertFalse(use_handheld("Desktop",ally))
        self.assertTrue(use_handheld("Handheld",original))
        self.assertFalse(use_handheld("Handheld",ally,compact=True))
    def test_geometry(self):
        for w,h in [(1920,1080),(1280,720),(960,540),(800,480),(3840,2160)]:
            size=main_size((0,0,w,h))
            self.assertLess(size[0],w);self.assertLess(size[1],h)
            self.assertLessEqual(panel_width(w),w*.49)
            self.assertGreaterEqual(panel_width(w),min(320,round(w*.48)))
            self.assertGreaterEqual(dialog_size((0,0,w,h),(620,740))[0],620)
    def test_preference(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"layout.json"
            self.assertEqual(load_layout(p),"Auto")
            save_layout("Desktop",p);self.assertEqual(load_layout(p),"Desktop")
            p.write_text("{bad",encoding="utf8");self.assertEqual(load_layout(p),"Auto")
            with self.assertRaises(ValueError):save_layout("unknown",p)

if __name__=="__main__":unittest.main()
