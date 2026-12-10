import sys
import unittest
from pathlib import Path
from dataclasses import replace
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"app"))
from ally_radio_manager import *
from mtk_radio_link import RadioHello

class Fake:
    def __init__(self):
        self.info=Inventory(True,1,True,True,True,True,True)
        self.recovery=Recovery(True,True,True)
        self.calls=[]
        self.fail=None
        self.result=RadioHello(3,6,20)
    def inventory(self):
        self.calls.append("inventory");return self.info
    def acquire(self,deadline):
        self.calls.append("acquire")
        if self.fail=="acquire":raise OSError("partial acquisition")
        return Lease("fixture",123,deadline)
    def hello(self,lease,deadline):
        self.calls.append("hello")
        if self.fail=="hello":raise TimeoutError("no hello")
        return self.result
    def release(self,lease,deadline):
        self.calls.append(("release",lease is not None))
        if self.fail=="release":raise OSError("release failed")
        return self.recovery

class ManagerTests(unittest.TestCase):
    def test_no_live_backend(self):
        m=RadioManager()
        with self.assertRaises(RadioManagerError):m.run_handshake()
        self.assertIs(m.state,State.IDLE)
    def test_happy_path(self):
        h=Fake();m=RadioManager(h)
        self.assertEqual(m.run_handshake(),h.result)
        self.assertEqual(h.calls,["inventory","acquire","hello",("release",True)])
        self.assertIs(m.state,State.IDLE)
    def test_preflight_every_gate(self):
        for field in Inventory.__dataclass_fields__:
            h=Fake();h.info=replace(h.info,**{field:2 if field=="matching_devices" else False})
            m=RadioManager(h)
            with self.assertRaises(RadioManagerError):m.run_handshake()
            self.assertEqual(h.calls,["inventory"])
            self.assertIs(m.state,State.IDLE)
    def test_partial_acquire(self):
        h=Fake();h.fail="acquire";m=RadioManager(h)
        with self.assertRaises(OSError):m.run_handshake()
        self.assertEqual(h.calls[-1],("release",False))
        self.assertIs(m.state,State.IDLE)
    def test_timeout_releases(self):
        h=Fake();h.fail="hello";m=RadioManager(h)
        with self.assertRaises(TimeoutError):m.run_handshake()
        self.assertEqual(h.calls[-1],("release",True))
    def test_bad_hello_releases(self):
        h=Fake();h.result=RadioHello(3,44,80);m=RadioManager(h)
        with self.assertRaises(RadioManagerError):m.run_handshake()
        self.assertEqual(h.calls[-1],("release",True))
    def test_recovery_latches_each_gate(self):
        for field in Recovery.__dataclass_fields__:
            h=Fake();h.recovery=replace(h.recovery,**{field:False});m=RadioManager(h)
            with self.assertRaises(RadioManagerError):m.run_handshake()
            self.assertIs(m.state,State.RECOVERY_REQUIRED)
            calls=h.calls[:]
            with self.assertRaises(RadioManagerError):m.run_handshake()
            self.assertEqual(h.calls,calls)
    def test_release_exception_latches(self):
        h=Fake();h.fail="release";m=RadioManager(h)
        with self.assertRaises(OSError):m.run_handshake()
        self.assertIs(m.state,State.RECOVERY_REQUIRED)
    def test_parallel_session_rejected(self):
        h=Fake();m=RadioManager(h)
        m._lock.acquire()
        try:
            with self.assertRaises(RadioManagerError):m.run_handshake()
            self.assertFalse(h.calls)
        finally:m._lock.release()

if __name__=="__main__":unittest.main()
