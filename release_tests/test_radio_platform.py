import sys
from pathlib import Path
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"app"))
import radio_platform as r
from wireless_backend import detected_ports
from unittest.mock import patch

class PlatformTests(unittest.TestCase):
    def test_model(self):
        self.assertTrue(r.identify("ASUSTeK COMPUTER INC.","ROG Ally X RC72LA","RC72LA"))
        self.assertTrue(r.identify("ASUSTeK COMPUTER INC.","RC72LA",""))
        self.assertFalse(r.identify("ASUSTeK COMPUTER INC.","ROG Ally RC71L",""))
        self.assertFalse(r.identify("Other","RC72LA",""))
        self.assertFalse(r.identify("ASUS","ROG Xbox Ally X RC73XA",""))
    def test_hardware_routing(self):
        rows=[{"hardware":r"PCI\VEN_14C3&DEV_0616","name":"AMD RZ616","status":"OK"},
              {"hardware":r"USB\VID_303A&PID_1001","name":"USB Serial Device (COM5)","status":"OK"}]
        info=r.summarize("ASUS","RC72LA","",rows)
        self.assertTrue(info["ally_x"])
        self.assertFalse(info["internal_ldn_ready"])
        self.assertEqual(info["internal_wifi"][0]["chipset"],"MT7922 / RZ616")
        self.assertEqual(r.route(info,info["esp32_ports"])["port"],"COM5")
        self.assertEqual(r.route(info,[])["kind"],"unavailable")
        self.assertEqual(r.route(info,["COM5","COM6"])["kind"],"select_usb")
        self.assertEqual(detected_ports(info),["COM5"] if not detected_ports() else sorted(set(detected_ports()+["COM5"])))
    def test_no_false_native(self):
        info=r.summarize("ASUS","RC72LA","",[],error="timeout")
        self.assertFalse(info["internal_ldn_ready"])
        self.assertEqual(r.route(info,[])["kind"],"unavailable")
        self.assertEqual(r.classify_pci(r"USB\VEN_14C3&DEV_0616"),"")
        self.assertEqual(r.classify_pci(r"PCI\VEN_14C3&DEV_7925"),"")

if __name__=="__main__":unittest.main()
