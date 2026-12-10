import unittest
import sys
from pathlib import Path
from unittest.mock import patch
import tempfile,json
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"app"))
import wireless_trade as w

class TradeTests(unittest.TestCase):
    def test_verified_copy_and_received_archive(self):
        data=bytes([1,2,3,4,5,6,7,8])+bytes(72)
        received=bytes([9,2,3,4,5,6,7,8])+bytes(72)
        offer=w.Offer("Party 1",data)
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); before=b"original"; original=root/"current_save.sav"
            original.write_bytes(before)
            with patch.object(w,"saved_offers",return_value=[offer]),patch.object(w,"check_record",return_value={"species":25}),patch("received_pc.validate_destination"):
                folder=w.prepare_export(root,before,offer,root/"checker.exe",mode="copy")
                self.assertEqual((folder/"offer.pk3").read_bytes(),data)
                self.assertEqual(original.read_bytes(),before)
                incoming=root/"incoming.pk3";incoming.write_bytes(received)
                with patch("turbo_common.collection_ids",return_value=(1,{} | {received[:8].hex():0})):
                    w.archive_received(folder,incoming,root/"checker.exe")
                self.assertEqual((folder/"received.pk3").read_bytes(),received)
                self.assertEqual(json.loads((folder/"session.json").read_text())["status"],"received_file_verified")
                self.assertEqual(original.read_bytes(),before)
                with self.assertRaises(ValueError):w.verified_exchange(folder,before)
                with self.assertRaises(ValueError):w.archive_received(folder,incoming,root/"checker.exe")
    def test_reject_unknown_offer(self):
        with tempfile.TemporaryDirectory() as temp,patch.object(w,"saved_offers",return_value=[]):
            with self.assertRaises(ValueError):w.prepare_export(Path(temp),b"before",w.Offer("Party 1",bytes(80)),Path(temp)/"checker")
    def test_missing_checker(self):
        with tempfile.TemporaryDirectory() as temp:
            p=Path(temp)/"offer.pk3";p.write_bytes(bytes(80))
            with self.assertRaises(ValueError):w.check_record(Path(temp)/"missing.exe",p)

if __name__=="__main__":unittest.main()
