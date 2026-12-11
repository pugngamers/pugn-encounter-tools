import sys
from pathlib import Path
import tempfile
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"app"))
from handheld_ui import use_handheld,main_size,panel_width,dialog_size,load_layout,save_layout,workspace_layout,dashboard_columns,queue_button_columns,compact_activity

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
    def test_responsive_workspace(self):
        for w,h in [(1920,1080),(2560,1440),(3440,1440),(1280,720),(3840,2160)]:
            mode,pane,high=workspace_layout(w,h)
            self.assertEqual(mode,"side")
            self.assertLessEqual(pane,620)
            self.assertLessEqual(pane,w*.46+1)
        for w,h in [(620,700),(800,600),(1024,768),(900,1200)]:
            mode,pane,high=workspace_layout(w,h)
            self.assertEqual(mode,"stack")
            self.assertLessEqual(pane,1000)
            self.assertLessEqual(high,260)
        self.assertEqual(workspace_layout(800,480,True)[0],"side")
        self.assertEqual(workspace_layout(640,480,True)[0],"stack")
    def test_dashboard_density_and_status(self):
        self.assertEqual(dashboard_columns(320,560),2)
        self.assertEqual(dashboard_columns(620,560),4)
        self.assertEqual(queue_button_columns(440,470),2)
        self.assertEqual(queue_button_columns(500,470),4)
        self.assertEqual(compact_activity("Ready  \n to play"),"Ready to play")
        self.assertEqual(len(compact_activity("x"*200)),105)
        self.assertTrue(compact_activity("x"*200).endswith("…"))
        for w,h in [(760,480),(800,480),(1280,720),(1920,1080),(3440,1440)]:
            mode,pane,high=workspace_layout(w,h,True)
            self.assertLessEqual(pane,w*.46+1)
            self.assertEqual(mode,"side")
    def test_preference(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"layout.json"
            self.assertEqual(load_layout(p),"Auto")
            save_layout("Desktop",p);self.assertEqual(load_layout(p),"Desktop")
            p.write_text("{bad",encoding="utf8");self.assertEqual(load_layout(p),"Auto")
            with self.assertRaises(ValueError):save_layout("unknown",p)

if __name__=="__main__":unittest.main()
