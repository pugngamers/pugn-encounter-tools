import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"app"))
import wireless_backend as b

class BackendTests(unittest.TestCase):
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
