"""Exercise actual worker statistics commit and single-event accounting."""
import ast
import io
import sqlite3
from pathlib import Path
from types import SimpleNamespace
import unittest

APP=Path(__file__).resolve().parents[1]/"app"

def extract(path,name,ns):
    tree=ast.parse(path.read_text(encoding="utf-8"))
    node=next(n for n in ast.walk(tree) if isinstance(n,ast.FunctionDef) and n.name==name)
    exec(compile(ast.fix_missing_locations(ast.Module(body=[node],type_ignores=[])),str(path),"exec"),ns)
    return ns[name]

class WorkerIOTests(unittest.TestCase):
    def test_batch_commits_are_coalesced_but_force_is_immediate(self):
        clock=[0];calls=[]
        ns={"time":SimpleNamespace(monotonic=lambda:clock[0]),"sqlite3":sqlite3}
        commit=extract(APP/"modules"/"stats.py","_commit",ns)
        obj=SimpleNamespace(_batch_stats=True,_last_stats_commit=0,_connection=SimpleNamespace(commit=lambda:calls.append(clock[0])))
        commit(obj)
        clock[0]=.5;commit(obj)
        self.assertEqual(calls,[])
        commit(obj,force=True)
        self.assertEqual(calls,[.5])
        clock[0]=1.6;commit(obj)
        self.assertEqual(calls,[.5,1.6])
        obj._batch_stats=False;commit(obj)
        self.assertEqual(len(calls),3)

    def test_compact_log_counts_event_once_but_repeated_pid_separately(self):
        import sys
        import types
        import struct
        from unittest.mock import patch
        diversity=types.ModuleType("wild_rng_diversity")
        seen=[]
        diversity.observe_pid=lambda pid:seen.append(pid)
        stream=io.BytesIO()
        ns={"ACTIVE":True,"HANDOFF":False,"_stream":stream,"_count":0,"_rare_recorded":False,"_rare":None,
            "TARGETS":None,"EVENT":struct.Struct("<IHB"),"decision":lambda p:(False,False,False)}
        record=extract(APP/"turbo_worker.py","record",ns)
        mon=SimpleNamespace(personality_value=123,species=SimpleNamespace(index=25,name="Pikachu"))
        one=SimpleNamespace(pokemon=mon);two=SimpleNamespace(pokemon=mon)
        with patch.dict(sys.modules,{"wild_rng_diversity":diversity}):
            record(one);record(one);record(two)
        self.assertEqual(ns["_count"],2)
        self.assertEqual(seen,[123,123])
        self.assertEqual(len(stream.getvalue()),14)
