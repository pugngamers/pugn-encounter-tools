import sys
from pathlib import Path
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"app"))
from ally_ldn_preflight import evaluate,GATES
class PreflightTests(unittest.TestCase):
    def test_candidate_is_not_ready(self):
        info={"system":"Windows","ally_x":True,"internal_wifi":[{"chipset":"MT7922 / RZ616","status":"OK"}]}
        result=evaluate(info)
        self.assertTrue(result["candidate_hardware"])
        self.assertFalse(result["internal_ldn_ready"])
        self.assertEqual(set(result["gates"]),set(GATES))
        for changed in ({**info,"ally_x":False},{**info,"internal_wifi":[]},{**info,"system":"Linux"}):
            self.assertFalse(evaluate(changed)["candidate_hardware"])
if __name__=="__main__":unittest.main()
