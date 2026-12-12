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

    def test_end_to_end_verified_exchange_stages_only_expected_records(self):
        # Synthetic checksummed flash, no personal save or physical radio.
        # Mock only independent PKHeX (fixture records are not real legal Pokemon).
        from test_received_pc import fixture,mon
        from received_pc import stage_pc_record
        from verified_pk3 import saved_exports
        from turbo_common import collection_ids
        sent,keep,incoming=mon(19),mon(20),mon(21)
        before,_,_=stage_pc_record(fixture(),sent)
        before,_,_=stage_pc_record(before,keep)
        offer=next(o for o in w.saved_offers(before) if o.data[:8]==sent[:8])
        for mode in ("true","copy"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as temp:
                root=Path(temp)
                original=root/"current_save.sav"
                original.write_bytes(before)
                rx=root/"incoming.pk3"
                rx.write_bytes(incoming)
                with patch.object(w,"check_record",return_value={"species":10}):
                    folder=w.prepare_export(root,before,offer,root/"checker.exe",mode)
                    w.archive_received(folder,rx,root/"checker.exe",clean_completion=True)
                received,removal=w.verified_exchange(folder,before)
                self.assertEqual(removal,(offer.location,offer.data) if mode=="true" else None)
                after,_,_=stage_pc_record(before,received,removal)
                self.assertEqual(original.read_bytes(),before)
                self.assertEqual(saved_exports(after,keep[:8].hex()),[keep[:80]])
                self.assertEqual(saved_exports(after,incoming[:8].hex()),[incoming[:80]])
                self.assertEqual(saved_exports(after,sent[:8].hex()),[] if mode=="true" else [sent[:80]])
                self.assertEqual(sum(collection_ids(after)[1].values()),2 if mode=="true" else 3)
                # An altered baseline, offer or received record must never
                # authorize a staged true/copy exchange.
                altered=bytes([before[0]^1])+before[1:]
                with self.assertRaises(ValueError):w.verified_exchange(folder,altered)
                for name in ("before.sav","offer.pk3","received.pk3"):
                    target=folder/name
                    raw=target.read_bytes()
                    target.write_bytes(bytes([raw[0]^1])+raw[1:])
                    with self.assertRaises(ValueError):w.verified_exchange(folder,before)
                    target.write_bytes(raw)
                manifest=folder/"session.json"
                obj=json.loads(manifest.read_text())
                obj["clean_completion"]=False
                manifest.write_text(json.dumps(obj))
                with self.assertRaises(ValueError):w.verified_exchange(folder,before)
                self.assertEqual(original.read_bytes(),before)

if __name__=="__main__":unittest.main()
