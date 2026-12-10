import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"app"))
from trade_session_monitor import SessionMonitor

class MonitorTests(unittest.TestCase):
    def setUp(self):
        self.t=0
        self.m=SessionMonitor(lambda:self.t)
    def line(self,t,line):
        self.t=t
        self.m.observe(line)
    def test_offer_stall_with_healthy_rx(self):
        self.line(26,"Trade menu open; received the host's party.")
        for t in range(28,76,2):self.line(t,f"entry state: rx_ok={t*50} host_t=60/s")
        self.assertIn("offer still waiting",self.m.status())
    def test_link_loss(self):
        self.line(35,"Trade menu open")
        self.line(93,"entry state: rx_ok=6025 host_t=45/s")
        self.line(104,"entry state: rx_ok=6025 host_t=0/s")
        self.assertIn("No receive progress",self.m.status())
    def test_commit_never_advises_abort(self):
        self.line(67,"Confirming trade...")
        self.line(68,"entry state: rx_ok=3000")
        self.t=200
        self.assertIn("Do not retry",self.m.status())
        self.line(201,"Trade confirmed.")
        self.line(202,"[done] trade 1 complete")
        self.t=400
        self.assertIn("finish saving",self.m.status())
        self.line(401,"Link closed.")
        self.assertIn("Review",self.m.status())
    def test_cancellation(self):
        self.line(35,"Trade menu open")
        self.line(37,"Trade cancelled by one side; back at the menu.")
        self.assertIn("Cancellation",self.m.status())
        self.line(38,"Trade menu open")
        self.assertIn("Cancellation",self.m.status())
    def test_start_timeout(self):
        self.t=31
        self.assertIn("not progressing",self.m.status())
    def test_offer_status_before_timeout(self):
        self.line(35,"Offered our Pokémon; waiting on the host.")
        self.line(36,"Trade menu open")
        self.t=45
        self.assertIn("Select the intended",self.m.status())

if __name__=="__main__":unittest.main()
