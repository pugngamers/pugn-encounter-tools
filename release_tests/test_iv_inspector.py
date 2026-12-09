import importlib.util
from pathlib import Path
from types import SimpleNamespace
import unittest
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"app"))
spec=importlib.util.spec_from_file_location("iv_inspector",Path(__file__).resolve().parents[1]/"app/modules/gui/iv_inspector.py")
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
class InspectorTests(unittest.TestCase):
    def test_color_thresholds(self):
        p={"success":"green","accent":"blue","warning":"yellow","muted":"gray"}
        self.assertEqual([m.iv_color(v,p) for v in (31,30,25,24,15,14,0)],["green","blue","blue","yellow","yellow","gray","gray"])
    def test_slots(self):
        self.assertEqual(m.party_slot(0,1),0)
        self.assertIsNone(m.party_slot(-1,6))
        self.assertIsNone(m.party_slot(6,6))
        self.assertIsNone(m.party_slot(1,1))
        self.assertEqual(m.box_slot((5,4)),29)
        self.assertEqual(m.box_slot((0,0)),0)
        for pos in (None,(6,0),(0,5),(1,-1)):self.assertIsNone(m.box_slot(pos))
    def test_ram(self):
        self.assertTrue(m.valid_ram_span(0x02000000,100))
        self.assertFalse(m.valid_ram_span(0x0203ffff,100))
        self.assertFalse(m.valid_ram_span(0x08000000,100))
    def test_summary(self):
        mon=SimpleNamespace(is_empty=False,is_valid=True,is_egg=False,data=bytes(100),
          species=SimpleNamespace(name="Charmander"),nature=SimpleNamespace(name="Timid"),
          is_shiny=True,ability=SimpleNamespace(name="Blaze"),
          ivs=SimpleNamespace(hp=23,attack=7,defence=25,special_attack=31,special_defence=21,speed=31))
        self.assertEqual(m.describe(mon),("Charmander","Timid",True,"Blaze",(23,7,25,31,21,31)))
        mon.is_valid=False
        self.assertIsNone(m.describe(mon))
        mon.is_valid=True;mon.is_egg=True
        self.assertIsNone(m.describe(mon))
        self.assertIsNone(m.describe(None))

    def test_display_lifecycle(self):
        import tkinter as tk
        from tkinter import ttk
        root=tk.Tk()
        try:
            controls=SimpleNamespace(frame=None)
            panel=m.IVInspector(root,controls)
            info=("Charmander","Timid",True,"Blaze",(27,3,20,30,31,27))
            panel.update(info)
            self.assertFalse(panel.shown)
            controls.frame=ttk.Frame(root);controls.frame.grid(row=1,column=0)
            panel.update(info);root.update_idletasks()
            self.assertTrue(panel.shown)
            self.assertEqual(panel.total.cget("text"),"Total: 138/186")
            self.assertEqual(controls.frame.grid_info()["columnspan"],2)
            controls.frame.destroy();controls.frame=None
            panel.update(info)
            self.assertFalse(panel.shown)
            controls.frame=ttk.Frame(root);controls.frame.grid(row=1,column=0)
            panel.update(info)
            self.assertTrue(panel.shown)
            panel.update(None)
            self.assertFalse(panel.shown)
            self.assertEqual(controls.frame.grid_info()["columnspan"],1)
        finally:root.destroy()
