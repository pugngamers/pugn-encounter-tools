import ast
import random
import struct
import sys
from pathlib import Path
from types import SimpleNamespace
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"app"))
from hunt_performance import ExactPIDSet,ThermalGuard,cpu_temperature,decode_record,method_share

class PerformanceTests(unittest.TestCase):
    def test_decode_all_orders_and_both_record_lengths(self):
        tree=ast.parse((Path(__file__).resolve().parents[1]/"app/modules/pokemon.py").read_text(encoding="utf-8"))
        orders=ast.literal_eval(next(n.value for n in tree.body if isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id=="POKEMON_DATA_SUBSTRUCTS_ORDER" for t in n.targets)))
        rng=random.Random(42)
        for n,order in enumerate(orders):
            for length in (80,100):
                for _ in range(10):
                    raw=bytearray(rng.randbytes(length))
                    pid=rng.randrange(0xffffffff//24)*24+n
                    struct.pack_into("<I",raw,0,pid)
                    raw=bytes(raw)
                    key=bytes(x^y for x,y in zip(raw[:4],raw[4:8]))
                    expected=raw[:32]+b"".join(bytes(raw[32+12*i+j]^key[j%4] for j in range(12)) for i in order)+raw[80:100]
                    self.assertEqual(decode_record(raw,orders),expected)
    def test_exact_set_conversion_boundaries_and_duplicates(self):
        rng=random.Random(99); actual=ExactPIDSet(32); expected=set()
        values=[0,0xffffffff,1,1<<20,(1<<20)-1]+[rng.getrandbits(32) for _ in range(2000)]
        for pid in values+values[::-1]:
            self.assertEqual(actual.add(pid),pid not in expected)
            expected.add(pid)
            self.assertEqual(len(actual),len(expected))
            self.assertIn(pid,actual)
        self.assertNotIn(987,actual)
        self.assertIsNone(actual._small)
    def test_invalid_pid(self):
        for pid in (-1,1<<32,True):
            with self.assertRaises(ValueError):ExactPIDSet().add(pid)
    def test_thermal_guard_requires_sustained_temperature(self):
        g=ThermalGuard()
        for t,temp in ((0,96),(10,96),(20,None),(30,96),(40,96)):
            self.assertIsNone(g.observe(temp,16,t))
        self.assertEqual(g.observe(97,16,50),12)
        for t in (60,70,80):self.assertIsNone(g.observe(99,12,t))
        self.assertEqual(g.observe(99,12,110),9)
    def test_missing_or_non_cpu_sensors(self):
        self.assertIsNone(cpu_temperature(SimpleNamespace()))
        self.assertIsNone(cpu_temperature(SimpleNamespace(sensors_temperatures=lambda:{"gpu":[SimpleNamespace(current=99)]})))
        self.assertEqual(cpu_temperature(SimpleNamespace(sensors_temperatures=lambda:{"coretemp":[SimpleNamespace(current=90)],"gpu":[SimpleNamespace(current=99)]})),90)
    def test_method_share_aggregates_duplicate_slots(self):
        def slot(name,rate):return SimpleNamespace(species=SimpleNamespace(name=name),encounter_rate=rate)
        self.assertEqual(method_share([slot("Pikachu",5),slot("Pikachu",5),slot("Caterpie",90)],"pikachu"),.1)
        self.assertEqual(method_share([],"Pikachu"),0)


class RecoveryTests(unittest.TestCase):
    def test_sleep_detected_with_either_clock_and_repeated_wakes(self):
        from hunt_performance import HuntRecovery
        r=HuntRecovery()
        self.assertFalse(r.gap(0,100))
        self.assertFalse(r.gap(1,101))
        self.assertTrue(r.gap(2,200))
        self.assertFalse(r.gap(3,201))
        self.assertTrue(r.gap(30,202))
        self.assertFalse(r.gap(31,203))

    def test_sustained_fps_drop_and_cooldown(self):
        from hunt_performance import HuntRecovery
        r=HuntRecovery()
        def sample(t,fps,settled=True,n='a'):
            return r.fps_drop(t,{n:{'fps':fps}},settled)
        for t in (0,10,20):self.assertFalse(sample(t,1000))
        for t in (30,40):self.assertFalse(sample(t,500))
        self.assertTrue(sample(50,500))
        r.recovered(50)
        for t in (60,70,80):self.assertFalse(sample(t,1000))
        for t in (90,100,110):self.assertFalse(sample(t,500))
        self.assertTrue(sample(230,500))
        self.assertFalse(sample(240,500,n='b'))
        self.assertFalse(sample(250,500,False))

    def test_transient_dip_and_invalid_samples_do_not_recover(self):
        from hunt_performance import HuntRecovery
        r=HuntRecovery()
        for t,fps in enumerate([1000,1000,1000,400,1000,400,0,400,400]):
            self.assertFalse(r.fps_drop(t,{'a':{'fps':fps}},True))
