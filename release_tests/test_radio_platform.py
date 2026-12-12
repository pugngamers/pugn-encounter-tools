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
        with patch("local_radio.list_ports",return_value=[{"port":"COM7","vid":"303a","pid":"1001"},{"port":"COM8","vid":"0000","pid":"0000"}]):
            self.assertEqual(detected_ports(info),["COM5","COM7"])
    def test_policy_and_false_readiness(self):
        for kind,value,expected in (("Int32",2,"reported_compatible"),
            ("Int32",1,"opted_out"),("Int32",0,"not_declared"),("Empty",None,"unestablished"),
            ("Int32",True,"unestablished"),("Int32","2","unestablished"),("Int32",3,"unestablished")):
            row={"hardware":r"PCI\VEN_14C3&DEV_0616","name":"RZ616","status":"OK",
                 "dma_policy_type":kind,"dma_policy_value":value}
            info=r.summarize("ASUS","RC72LA","",[row])
            self.assertEqual(info["internal_wifi"][0]["oem_dma_policy"],expected)
            self.assertFalse(info["internal_ldn_ready"])
            info["internal_ldn_ready"]=True
            self.assertEqual(r.route(info,[])["kind"],"unavailable")
            self.assertEqual(r.route(info,["com5","COM5","COM0","COM5 --live"])["port"],"COM5")
            self.assertEqual(r.route(info,["COM5","COM6"])["kind"],"select_usb")
    def test_no_false_native(self):
        info=r.summarize("ASUS","RC72LA","",[],error="timeout")
        self.assertFalse(info["internal_ldn_ready"])
        self.assertEqual(r.route(info,[])["kind"],"unavailable")
        self.assertEqual(r.classify_pci(r"USB\VEN_14C3&DEV_0616"),"")
        self.assertEqual(r.classify_pci(r"PCI\VEN_14C3&DEV_7925"),"")

if __name__=="__main__":unittest.main()
