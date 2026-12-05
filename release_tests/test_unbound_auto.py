import struct
import sys
from pathlib import Path
from types import SimpleNamespace
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"app"))
from modules import unbound_auto as a

class Fake:
    def __init__(self):
        self.mem={}
        self.put(a.SAVE_PTR,0x02001000)
        self.mem[0x02001000]=struct.pack("<hhBB",14,10,3,67)
        self.put(a.MAIN+4,a.FIELD_CALLBACK)
        self.put(a.SCRIPT_LOCK,0,1)
        self.put(a.IN_BATTLE,0,1)
        self.put(a.FLAGS,4)
        self.put(a.OUTCOME,0,1)
        self.put(a.BATTLE_MAIN,a.ACTION_MAIN)
        self.put(a.CONTROLLER,a.ACTION_CONTROLLER)
        self.put(a.BUFFER,0x12,1)
        self.put(a.CURSOR,0,1)
    def put(self,addr,value,n=4):self.mem[addr]=value.to_bytes(n,"little")
    def read(self,addr,n):return self.mem.get(addr,bytes(n))[:n]
    def state(self,*,battle=True,verified=True,shiny=False,perfect=False):
        self.put(a.IN_BATTLE,2 if battle else 0,1)
        return {"in_battle":battle,"ordinary_wild":verified,
                "party":[SimpleNamespace(hp=33,max_hp=33)],
                "active_opponents":[SimpleNamespace(possible_shiny=shiny,perfect_ivs=perfect,species=1,personality=100,trainer_id=200,ivs=(31,)*6 if perfect else (1,)*6)] if verified else []}

class AutoTests(unittest.TestCase):
    def setUp(self):
        self.f=Fake()
        self.h=a.AutoHunt()
        self.h.start(self.f.read,"Left")
    def test_bounded_movement_and_wrong_map(self):
        self.assertEqual(self.h.step(self.f.read,self.f.state(battle=False)),"Left")
        self.f.mem[0x02001000]=struct.pack("<hhBB",13,10,3,68)
        self.assertIsNone(self.h.step(self.f.read,self.f.state(battle=False)))
        self.assertFalse(self.h.active)
    def test_transition_stale_flags_wait(self):
        self.f.put(a.FLAGS,0)
        self.f.put(a.OUTCOME,4,1)
        self.assertIsNone(self.h.step(self.f.read,self.f.state(verified=False)))
        self.assertTrue(self.h.active)
    def test_confirmed_cursor_only_and_escape(self):
        s=self.f.state()
        for _ in range(2):
            self.assertIsNone(self.h.step(self.f.read,s))
        self.assertEqual(self.h.step(self.f.read,s),"Right")
        self.h.wait=0
        self.f.put(a.CURSOR,1,1)
        self.assertEqual(self.h.step(self.f.read,s),"Down")
        self.h.wait=0
        self.f.put(a.CURSOR,3,1)
        self.assertEqual(self.h.step(self.f.read,s),"A")
        self.h.wait=0
        self.f.put(a.OUTCOME,4,1)
        self.f.put(a.BATTLE_MAIN,a.ESCAPE_MAIN)
        self.f.put(a.CONTROLLER,a.TEXT_CONTROLLER)
        self.f.put(a.BUFFER,0x10,1)
        self.assertEqual(self.h.step(self.f.read,s),"A")
        self.assertIsNone(self.h.step(self.f.read,self.f.state(battle=False)))
        self.assertEqual(self.h.escapes,1)
        self.assertTrue(self.h.active)
    def test_never_flee_target(self):
        for shiny,perfect in ((True,False),(False,True)):
            self.h.stop("reset")
            self.f.put(a.IN_BATTLE,0,1)
            self.h.start(self.f.read,"Left")
            self.f.put(a.CURSOR,3,1)
            self.assertIsNone(self.h.step(self.f.read,self.f.state(shiny=shiny,perfect=perfect)))
            self.assertFalse(self.h.active)
            self.assertIn("Target found",self.h.status)
    def test_wrong_menu_no_a(self):
        self.f.put(a.CURSOR,3,1)
        self.f.put(a.CONTROLLER,0x08032B95)
        self.assertIsNone(self.h.step(self.f.read,self.f.state()))
        self.assertTrue(self.h.active)
    def test_failed_escape_stops(self):
        self.f.put(a.CURSOR,3,1)
        for _ in range(2):
            self.assertIsNone(self.h.step(self.f.read,self.f.state()))
        self.assertEqual(self.h.step(self.f.read,self.f.state()),"A")
        self.h.wait=0
        self.f.put(a.BATTLE_MAIN,a.FAILED_RUN_MAIN)
        self.f.put(a.CONTROLLER,a.TEXT_CONTROLLER)
        self.f.put(a.BUFFER,0x10,1)
        self.assertIsNone(self.h.step(self.f.read,self.f.state()))
        self.assertFalse(self.h.active)
        self.assertIn("Could not escape",self.h.status)
    def test_trainer_not_automated(self):
        self.f.put(a.FLAGS,12)
        s=self.f.state()
        s["ordinary_wild"]=False
        self.assertIsNone(self.h.step(self.f.read,s))
        self.assertFalse(self.h.active)
    def test_script_lock_blocks_start(self):
        self.f.put(a.SCRIPT_LOCK,1,1)
        with self.assertRaises(ValueError):self.h.start(self.f.read,"Left")

    def test_changed_identity_resets_stability(self):
        s=self.f.state()
        self.f.put(a.CURSOR,3,1)
        for _ in range(2):
            self.assertIsNone(self.h.step(self.f.read,s))
        s["active_opponents"][0].personality=101
        self.assertIsNone(self.h.step(self.f.read,s))
        self.assertIsNone(self.h.step(self.f.read,s))
        self.assertEqual(self.h.step(self.f.read,s),"A")

    def test_protect_target_during_intro_even_with_wait(self):
        self.f.put(a.BATTLE_MAIN,a.INTRO_MAIN)
        self.f.put(a.CONTROLLER,a.TEXT_CONTROLLER)
        self.f.put(a.BUFFER,0x10,1)
        self.assertEqual(self.h.step(self.f.read,self.f.state()),"A")
        self.assertIsNone(self.h.step(self.f.read,self.f.state(shiny=True)))
        self.assertFalse(self.h.active)
        self.assertIn("Target found",self.h.status)

    def test_manual_trigger_waits_and_preserves_target(self):
        self.h.stop("reset")
        self.f.put(a.IN_BATTLE,0,1)
        self.h.start(self.f.read,mode="Manual trigger")
        for _ in range(300):
            self.assertIsNone(self.h.step(self.f.read,self.f.state(battle=False)))
        self.assertTrue(self.h.active)
        self.assertIsNone(self.h.step(self.f.read,self.f.state(shiny=True)))
        self.assertFalse(self.h.active)
        self.assertIn("Target found",self.h.status)

    def test_manual_trigger_stops_on_map_change(self):
        self.h.stop("reset")
        self.f.put(a.IN_BATTLE,0,1)
        self.h.start(self.f.read,mode="Manual trigger")
        self.f.mem[0x02001000]=struct.pack("<hhBB",14,10,3,68)
        self.assertIsNone(self.h.step(self.f.read,self.f.state(battle=False)))
        self.assertFalse(self.h.active)

    def begin_retry(self,attempts=3):
        self.h.stop("reset")
        self.f.put(a.IN_BATTLE,0,1)
        self.h.start(self.f.read,"Left",max_attempts=attempts)
        self.f.put(a.CURSOR,3,1)
        s=self.f.state()
        for _ in range(2):
            self.assertIsNone(self.h.step(self.f.read,s))
        self.assertEqual(self.h.step(self.f.read,s),"A")
        self.h.wait=0
        return s

    def failed_message(self):
        self.f.put(a.BATTLE_MAIN,a.FAILED_RUN_MAIN)
        self.f.put(a.CONTROLLER,a.TEXT_CONTROLLER)
        self.f.put(a.BUFFER,0x10,1)

    def action_menu(self):
        self.f.put(a.BATTLE_MAIN,a.ACTION_MAIN)
        self.f.put(a.CONTROLLER,a.ACTION_CONTROLLER)
        self.f.put(a.BUFFER,0x12,1)

    def test_retry_confirmed_menu_and_attempt_limit(self):
        s=self.begin_retry(2)
        self.failed_message()
        self.assertEqual(self.h.step(self.f.read,s),"A")
        self.h.wait=0
        self.assertIsNone(self.h.step(self.f.read,s))
        self.action_menu()
        self.assertEqual(self.h.step(self.f.read,s),"A")
        self.assertEqual(self.h.retries,1)
        self.h.wait=0
        self.failed_message()
        self.assertIsNone(self.h.step(self.f.read,s))
        self.assertFalse(self.h.active)

    def test_retry_stops_at_half_hp(self):
        s=self.begin_retry()
        self.failed_message()
        s["party"][0].hp=16
        self.assertIsNone(self.h.step(self.f.read,s))
        self.assertFalse(self.h.active)

    def test_retry_does_not_acknowledge_unrecognized_text(self):
        s=self.begin_retry()
        self.failed_message()
        self.assertEqual(self.h.step(self.f.read,s),"A")
        self.h.wait=0
        self.f.put(a.BATTLE_MAIN,0x08000001)
        for _ in range(30):
            self.assertIsNone(self.h.step(self.f.read,s))
        self.assertTrue(self.h.active)

    def test_retry_checks_target_before_wait(self):
        s=self.begin_retry()
        self.failed_message()
        self.assertEqual(self.h.step(self.f.read,s),"A")
        self.assertIsNone(self.h.step(self.f.read,self.f.state(shiny=True)))
        self.assertFalse(self.h.active)

    def test_retry_when_action_menu_returns_directly(self):
        s=self.begin_retry()
        self.assertEqual(self.h.step(self.f.read,s),"A")
        self.assertEqual(self.h.run_attempts,2)

    def test_retry_changed_opponent_stops(self):
        s=self.begin_retry()
        s["active_opponents"][0].personality=123
        self.assertIsNone(self.h.step(self.f.read,s))
        self.assertFalse(self.h.active)
