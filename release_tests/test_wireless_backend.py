import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"app"))
import wireless_backend as b

class BackendTests(unittest.TestCase):
    def test_discovery_normalizes_and_filters_both_sources(self):
        rows=[{"port":"com5","vid":"303A","pid":"1001"},
              {"port":"COM10","vid":"303a","pid":"1001"},
              {"port":"COM0","vid":"303a","pid":"1001"},
              {"port":"COM6 --live","vid":"303a","pid":"1001"},
              {"port":"COM8","vid":"0000","pid":"1001"}, {}, None]
        with patch("local_radio.list_ports",return_value=rows):
            self.assertEqual(b.detected_ports({"esp32_ports":["COM5","com2",None,"COM10000"]}),
                             ["COM2","COM5","COM10"])
        with patch("local_radio.list_ports",side_effect=OSError("unavailable")):
            self.assertEqual(b.detected_ports({"esp32_ports":["com5","COM5"]}),["COM5"])
    def test_refresh_replaces_only_stale_automatic_selection(self):
        cases=[("","",["COM5"],("COM5","COM5")),
               ("","",["COM5","COM6"],("","")),
               ("COM5","COM5",["COM6"],("COM6","COM6")),
               ("COM5","COM5",[],("","")),
               ("COM5","COM5",["COM5","COM6"],("COM5","COM5")),
               ("COM9","COM5",["COM6"],("COM9","")),
               (" com9 ","",[],("COM9",""))]
        for current,auto,available,expected in cases:
            with self.subTest(current=current,auto=auto,available=available):
                self.assertEqual(b.refreshed_selection(current,auto,available),expected)
    def test_pinned_headless_single_trade(self):
        with tempfile.TemporaryDirectory() as temp:
            p=Path(temp);exe=p/"pokeldn.exe";keys=p/"prod.keys"
            for f in (exe,keys,p/"offer.pk3"):f.write_bytes(b"fixture")
            with patch.dict(os.environ,{"POKELDN_ALLOW_ILLEGAL":"1","POKELDN_ESP32_TRACE":"bad","POKELDN_DATA":"bad"}):
                args,env=b.command(exe,p,keys,"COM5","firered")
            self.assertEqual(args[1:3],["--run","bin/frlg_trade_join.py"])
            self.assertEqual(args[args.index("--slot")+1],"0")
            self.assertEqual(args[args.index("--ot")+1],"MewBrew")
            self.assertEqual(args[args.index("--trades")+1],"1")
            self.assertEqual(args[-1],str((p/"offer.pk3").resolve()))
            self.assertEqual(env["POKELDN_RADIO"],"esp32:COM5")
            self.assertEqual(env["POKELDN_ALLOW_ILLEGAL"],"0")
            self.assertNotIn("POKELDN_ESP32_TRACE",env)
            self.assertEqual(env["POKELDN_DATA"],str((p/"backend-data").resolve()))
            for port in ("auto","COM0","COM5 --live"):
                with self.assertRaises(ValueError):b.command(exe,p,keys,port,"firered")
            (p/"backend-received.pk3").write_bytes(b"existing")
            with self.assertRaises(ValueError):b.command(exe,p,keys,"COM5","firered")

    def test_completion_evidence(self):
        with tempfile.TemporaryDirectory() as temp:
            p=Path(temp);exe=p/"pokeldn.exe";keys=p/"prod.keys"
            for f in (exe,keys,p/"offer.pk3"):f.write_bytes(b"fixture")
            with patch.object(b.subprocess,"Popen") as spawn:
                spawn.return_value.poll.return_value=0
                proc=b.TradeProcess(exe,p,keys,"COM5","firered")
                proc.log_path.write_text("[  67.1s] Trade confirmed.\n[done] trade 1 complete\n[  93.3s] Link closed.\n")
                self.assertTrue(proc.completed_exchange())
                proc.log_path.write_text("[done] trade 1 complete\n")
                self.assertFalse(proc.completed_exchange())
    def test_completion_evidence_fails_closed(self):
        confirmed=b"[  67.1s] Trade confirmed.\n"
        done=b"[done] trade 1 complete\n"
        closed=b"[  93.3s] Link closed.\n"
        self.assertTrue(b.completion_evidence(confirmed+done+closed))
        self.assertTrue(b.completion_evidence(b"Connecting\r\n"+confirmed+done+closed))
        bad=[b"",confirmed+closed,done+confirmed+closed,confirmed+done,
             confirmed+done+closed[:-1],confirmed+confirmed+done+closed,
             confirmed+done+done+closed,confirmed+done+closed+closed,
             confirmed+done.replace(b"1",b"2")+closed,
             confirmed+done+closed+b"Trade cancelled by one side\n",
             b"Declining the trade\n"+confirmed+done+closed,
             confirmed+done+closed.replace(b"93.3",b"10.0"),
             b"\xff\n"+confirmed+done+closed,
             b"x"*(b.MAX_COMPLETION_LOG+1)+b"\n"]
        for i,raw in enumerate(bad):
            with self.subTest(case=i):self.assertFalse(b.completion_evidence(raw))
    def test_forced_stop_cannot_report_success(self):
        with tempfile.TemporaryDirectory() as temp:
            p=Path(temp);exe=p/"pokeldn.exe";keys=p/"prod.keys"
            for f in (exe,keys,p/"offer.pk3"):f.write_bytes(b"fixture")
            with patch.object(b.subprocess,"Popen") as spawn:
                child=spawn.return_value
                child.poll.return_value=None
                proc=b.TradeProcess(exe,p,keys,"COM5","firered")
                child.terminate.side_effect=OSError("termination failed")
                with self.assertRaises(OSError):proc.force_stop()
                self.assertTrue(proc.stopping)
                self.assertIsNotNone(proc.stop_at)
                child.poll.return_value=0
                proc.log_path.write_bytes(b"[  67.1s] Trade confirmed.\n[done] trade 1 complete\n[  93.3s] Link closed.\n")
                self.assertFalse(proc.completed_exchange())
    def test_process_single_attempt_and_stop(self):
        with tempfile.TemporaryDirectory() as temp:
            p=Path(temp);exe=p/"pokeldn.exe";keys=p/"prod.keys"
            for f in (exe,keys,p/"offer.pk3"):f.write_bytes(b"fixture")
            with patch.object(b.subprocess,"Popen") as spawn:
                spawn.return_value.poll.return_value=None
                proc=b.TradeProcess(exe,p,keys,"COM5","leafgreen")
                self.assertTrue((p/"backend-started").exists())
                proc.stop()
                spawn.return_value.stdin.close.assert_called_once()
                self.assertTrue(proc.stopping)
                self.assertFalse(proc.completed_exchange())
                with self.assertRaises(FileExistsError):b.TradeProcess(exe,p,keys,"COM5","leafgreen")

if __name__=="__main__":unittest.main()
