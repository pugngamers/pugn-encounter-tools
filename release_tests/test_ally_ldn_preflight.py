import sys
from pathlib import Path
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"app"))
from ally_ldn_preflight import evaluate,GATES
class PreflightTests(unittest.TestCase):
    def test_candidate_is_not_ready(self):
        info={"system":"Windows","ally_x":True,"internal_wifi":[{"chipset":"MT7922 / RZ616","status":"OK","hardware":r"PCI\VEN_14C3&DEV_0616","oem_dma_policy":"reported_compatible"}]}
        result=evaluate(info)
        self.assertTrue(result["candidate_hardware"])
        self.assertFalse(result["internal_ldn_ready"])
        self.assertEqual(set(result["gates"]),set(GATES))
        self.assertEqual(result["oem_dma_policy"],"reported_compatible")
        self.assertFalse(result["physical_activation_authorized"])
        self.assertTrue(all(x=="not_verified" for x in result["gates"].values()))
        for changed in ({**info,"ally_x":False},{**info,"internal_wifi":[]},{**info,"system":"Linux"},
                        {**info,"internal_wifi":info["internal_wifi"]*2},
                        {**info,"device_query_error":"timeout"},
                        {**info,"internal_wifi":[{**info["internal_wifi"][0],"hardware":r"PCI\VEN_14C3&DEV_7922"}]}):
            self.assertFalse(evaluate(changed)["candidate_hardware"])
if __name__=="__main__":unittest.main()
