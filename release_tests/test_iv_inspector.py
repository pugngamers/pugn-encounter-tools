import importlib.util
from pathlib import Path
from types import SimpleNamespace
import unittest
spec=importlib.util.spec_from_file_location("iv_inspector",Path(__file__).resolve().parents[1]/"app/modules/gui/iv_inspector.py")
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
class InspectorTests(unittest.TestCase):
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
