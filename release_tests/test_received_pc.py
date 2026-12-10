import sys,struct,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"app"))
from received_pc import stage_pc_record,validate_destination
from turbo_common import _SECTION_SIZES,flash_sections,collection_ids
from verified_pk3 import saved_exports
def fixture(index=7):
    data=bytearray(131072)
    for n,size in enumerate(_SECTION_SIZES):
        struct.pack_into("<HHII",data,n*4096+0xff4,n,0,0x08012025,index)
    return bytes(data)
def mon(pid=19):
    r=bytearray(100)
    struct.pack_into("<II",r,0,pid,1234)
    r[19]=2
    struct.pack_into("<H",r,32,10)
    struct.pack_into("<H",r,28,10)
    return bytes(r)
class ImportTests(unittest.TestCase):
    def test_insert_and_preserve(self):
        before=fixture()
        after,box,slot=stage_pc_record(before,mon())
        self.assertEqual((box,slot),(1,1))
        self.assertEqual(after[:0xe000],before[:0xe000])
        self.assertEqual(flash_sections(after)[0],8)
        self.assertEqual(saved_exports(after,mon()[:8].hex()),[mon()[:80]])
        again,box,slot=stage_pc_record(after,mon(20))
        self.assertEqual((box,slot),(1,2))
        self.assertEqual(sum(collection_ids(again)[1].values()),2)
        self.assertEqual(saved_exports(again,mon()[:8].hex()),[mon()[:80]])
        with self.assertRaises(ValueError):stage_pc_record(again,mon())
    def test_true_box_exchange(self):
        before,_,_=stage_pc_record(fixture(),mon())
        after,box,slot=stage_pc_record(before,mon(20),("Box 1 / 1",mon()[:80]))
        self.assertEqual((box,slot),(1,1))
        self.assertEqual(saved_exports(after,mon()[:8].hex()),[])
        self.assertEqual(saved_exports(after,mon(20)[:8].hex()),[mon(20)[:80]])
        self.assertEqual(sum(collection_ids(after)[1].values()),1)
        with self.assertRaises(ValueError):stage_pc_record(before,mon(21),("Box 1 / 1",mon(20)[:80]))
        with self.assertRaises(ValueError):stage_pc_record(before,mon(),("Box 1 / 1",mon()[:80]))
    def test_wrap(self):
        after,_,_=stage_pc_record(fixture(0xffffffff),mon())
        self.assertEqual(flash_sections(after)[0],0)
    def test_bad_record(self):
        r=bytearray(mon());r[32]=11
        with self.assertRaises(ValueError):stage_pc_record(fixture(),bytes(r))
        with self.assertRaises(ValueError):stage_pc_record(bytes(10),mon())
if __name__=="__main__":unittest.main()
