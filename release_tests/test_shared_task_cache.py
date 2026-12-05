"""Verify actual task getter reuses only byte-identical live task records."""
import ast
from pathlib import Path
from types import SimpleNamespace
import unittest

class TaskCacheTests(unittest.TestCase):
    def test_unchanged_and_changed_live_bytes(self):
        tree=ast.parse((Path(__file__).resolve().parents[1]/"app"/"modules"/"tasks.py").read_text(encoding="utf-8"))
        node=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=="get_tasks")
        calls=[]
        raw=[b"first"]
        class TaskList:
            def __init__(self,data):
                self._data=data
                calls.append("decode")
        class Cache:
            def __init__(self):
                self.tasks=SimpleNamespace(value=None,age_in_frames=1,checked=lambda:calls.append("checked"))
            def __setattr__(self,name,value):
                if name=="tasks" and isinstance(value,TaskList):
                    self.tasks.value=value
                else:
                    object.__setattr__(self,name,value)
        def read_symbol(name):
            calls.append(name)
            return raw[0]
        ns={"TaskList":TaskList,"context":SimpleNamespace(state_cache=Cache()),"read_symbol":read_symbol}
        exec(compile(ast.fix_missing_locations(ast.Module(body=[node],type_ignores=[])),"task_getter","exec"),ns)
        get=ns["get_tasks"]
        first=get()
        self.assertIs(first,get())
        raw[0]=b"second"
        self.assertIsNot(first,get())
        self.assertEqual(calls,["gTasks","decode","gTasks","checked","gTasks","decode"])
