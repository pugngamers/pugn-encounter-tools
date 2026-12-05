import sys
from pathlib import Path
from dataclasses import replace
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"app"))
from modules.unbound_hunt import EncounterTracker
from modules.unbound_monitor import Candidate

def mon(pid=1,shiny=False,perfect=False):
    return Candidate(1000,"Fixture",10,20,20,(31,)*6 if perfect else (1,)*6,(0,)*6,0,0 if shiny else 16,pid,123)

def state(mons=(),*,wild=True,in_battle=True,battlers=2):
    return {"in_battle":in_battle,"ordinary_wild":wild,"active_opponents":list(mons),"battler_count":battlers}

class HuntTests(unittest.TestCase):
    def test_stable_once_per_battle_then_same_pid_new_battle(self):
        h=EncounterTracker()
        s=state([mon(shiny=True)])
        self.assertIsNone(h.observe(s))
        self.assertIsNone(h.observe(s))
        self.assertEqual(h.observe(s).matches,("Fixture (shiny)",))
        self.assertIsNone(h.observe(s))
        h.observe(state(in_battle=False))
        for _ in range(2):self.assertIsNone(h.observe(s))
        self.assertEqual(h.observe(s).number,2)
    def test_no_trainers_or_incomplete_doubles(self):
        h=EncounterTracker()
        for _ in range(5):
            self.assertIsNone(h.observe(state([mon(shiny=True)],wild=False)))
            self.assertIsNone(h.observe(state([mon(shiny=True)],battlers=4)))
        self.assertEqual(h.count,0)
    def test_double_counts_both_and_either_target(self):
        h=EncounterTracker()
        s=state([mon(),mon(2,perfect=True)],battlers=4)
        for _ in range(2):h.observe(s)
        event=h.observe(s)
        self.assertEqual(event.number,2)
        self.assertEqual(event.matches,("Fixture (perfect IVs)",))
    def test_disable_matches_and_reset_midbattle(self):
        h=EncounterTracker()
        s=state([mon(shiny=True,perfect=True)])
        h.reset(in_battle=True)
        for _ in range(5):self.assertIsNone(h.observe(s))
        h.observe(state(in_battle=False))
        for _ in range(2):h.observe(s)
        self.assertEqual(h.observe(s,shiny=False,perfect=False).matches,())
