"""Run the real Tuner class with deterministic clock and fake hardware."""
import ast
import hashlib
import json
import math
from pathlib import Path
import tempfile
import time
import unittest

def load_tuner():
    src=Path(__file__).resolve().parents[1]/"app"/"turbo_autotune.py"
    tree=ast.parse(src.read_text(encoding="utf-8"))
    tree.body=[node for node in tree.body if not (isinstance(node,ast.Import) and any(a.name=="psutil" for a in node.names)) and not (isinstance(node,ast.ImportFrom) and node.module=="turbo_common")]
    def read(path):
        try:return json.loads(path.read_text())
        except (OSError,ValueError):return None
    ns={"ROOT":Path("."),"atomic_json":lambda path,obj:path.write_text(json.dumps(obj)),"read_json":read}
    exec(compile(tree,str(src),"exec"),ns)
    return ns["Tuner"],ns["candidates"]

class TunerTests(unittest.TestCase):
    def test_select_measured_near_peak_and_one_bounded_retune(self):
        Tuner,_=load_tuner()
        with tempfile.TemporaryDirectory() as tmp:
            clock=[0]
            hw=dict(logical=4,physical=2,ram=8*1024**3,available=7*1024**3,machine="test",cpu="test")
            t=Tuner(dict(mode="Spin",targets=["Pikachu"],rom="BPR-E-0"),hw,tmp,lambda:clock[0])
            t.trials=[2,4,6];t.target=2
            unique=0
            for n,delta in [(2,40),(4,50),(6,49)]:
                self.assertEqual(t.target,n)
                t.observe(n,n,unique)
                clock[0]+=t.warmup;t.observe(n,n,unique)
                clock[0]+=t.duration;unique+=delta;t.observe(n,n,unique)
            self.assertTrue(t.done)
            self.assertEqual(t.target,4)
            t.observe(4,4,unique)
            for _ in range(2):
                clock[0]+=60;t.observe(4,4,unique)
            self.assertTrue(t.recalibrated)
            self.assertFalse(t.done)
            self.assertEqual(t.trials,[2,4,6])
    def test_candidate_counts_bounded(self):
        _,candidates=load_tuner()
        self.assertEqual(candidates({"logical":4,"physical":2},35),[2,4,6,8])
