import sys
from pathlib import Path
from types import SimpleNamespace
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"app"))
from hunt_efficiency import Diversity,eligible_metric,method1_forecast,stable_non_target

class EfficiencyTests(unittest.TestCase):
    def test_diverse_stream_removes_unnecessary_wait(self):
        d=Diversity()
        for n in range(100):d.record(n)
        self.assertEqual(d.delay_ceiling(),4)
        self.assertEqual(len(d.recent),64)
        self.assertEqual(len(d.counts),64)
    def test_duplicate_feedback_adapts_and_recovers(self):
        d=Diversity()
        for n in range(64):d.record(1)
        self.assertEqual(d.delay_ceiling(),160)
        for n in range(100,164):d.record(n)
        self.assertEqual(d.delay_ceiling(),4)
        d.external=.25
        self.assertEqual(d.delay_ceiling(),80)
    def test_eligible_metric(self):
        self.assertEqual(eligible_metric(100,10,["Pikachu"]),10)
        self.assertEqual(eligible_metric(100,10,None),100)
        self.assertEqual(eligible_metric(100,0,[]),100)
    def test_method1_reference_vector(self):
        # Starting seed 0 produces consecutive upper words 0, E97E, 5271, 31B0.
        pid=0xe97e0000
        result=method1_forecast(0,0,0xe97e,calls=1)
        self.assertEqual(result,[(0,pid,(17,19,20,16,13,12))])
        self.assertEqual(method1_forecast(0,0,0,calls=1),[])
    def test_forecast_bounds(self):
        with self.assertRaises(ValueError):method1_forecast(0,0,0,calls=100001)
    def test_non_target_rejection_requires_stability(self):
        def mon(**kw):
            d=dict(data=b"valid",is_empty=False,is_valid=True,is_egg=False,is_shiny=False,
                   species=SimpleNamespace(name="Bulbasaur"),ivs=SimpleNamespace(sum=lambda:90))
            d.update(kw)
            return SimpleNamespace(**d)
        self.assertIsNotNone(stable_non_target([mon(),mon(),mon()],"Bulbasaur"))
        for changed in (mon(is_shiny=True),mon(is_valid=False),mon(is_egg=True),mon(data=b"changed"),mon(ivs=SimpleNamespace(sum=lambda:186))):
            self.assertIsNone(stable_non_target([mon(),mon(),changed],"Bulbasaur"))
        self.assertIsNone(stable_non_target([mon(),mon(),mon()],"Squirtle"))
