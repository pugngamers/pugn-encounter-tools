import sys
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"app"))
from intelligent_hunt import command, crc32, verify_result, STATE_SIZE, engine_name, report_identity, MAX_WILD_ATTEMPTS, MAX_WILD_HORIZON

class IntelligentHuntTests(unittest.TestCase):
    def test_engine_selection(self):
        for bios,name in ((0x5a262303,"pugn_frame_bench_0102.exe"),(0x59fe2303,"pugn_frame_bench.exe")):
            source=(0x01000007).to_bytes(4,"little")+bios.to_bytes(4,"little")+bytes(STATE_SIZE-8)
            self.assertEqual(engine_name(source),name)
        with self.assertRaises(ValueError):engine_name(bytes(STATE_SIZE))
        with self.assertRaises(ValueError):engine_name((0x01000007).to_bytes(4,"little")+bytes(STATE_SIZE-4))
    def test_identity(self):
        self.assertEqual(report_identity({'pid':'9835f589','ot':'6dbc0000'}),'89f535980000bc6d')
        with self.assertRaises(ValueError):report_identity({'pid':'12345678','ot':'0'})
    def test_command(self):
        args=command("engine","rom","source","out","wild",replay="25045",species="43",workers="24")
        self.assertIn("--wild-balanced",args)
        args2=command("e","r","s","o","wild",species="43",min_total="128",gender="1",gender_ratio="127",ability_slot="0")
        self.assertEqual(args2[args2.index("--wild-min-total")+1],"128")
        with self.assertRaises(ValueError):command("e","r","s","o","wild",gender="1")
        self.assertEqual(args[args.index("--wild-replay-delay")+1],"25045")
        with self.assertRaises(ValueError):command("e","r","s","o","fish")
        with self.assertRaises(ValueError):command("e","r","s","o","wild",minimum="31,0,0,0,0,0",maximum="0,31,31,31,31,31")
    def test_extended_limits(self):
        args=command("e","r","s","o","wild",attempts=str(MAX_WILD_ATTEMPTS),horizon=str(MAX_WILD_HORIZON))
        self.assertEqual(args[args.index("--wild-attempts")+1],"4194304")
        self.assertEqual(args[args.index("--wild-horizon")+1],"67108864")
        defaults=command("e","r","s","o","wild")
        self.assertEqual(defaults[defaults.index("--wild-attempts")+1],"8192")
        self.assertEqual(defaults[defaults.index("--wild-horizon")+1],"65536")
        with self.assertRaises(ValueError):command("e","r","s","o","wild",attempts=str(MAX_WILD_ATTEMPTS+1))
        with self.assertRaises(ValueError):command("e","r","s","o","wild",horizon=str(MAX_WILD_HORIZON+1))
        with self.assertRaises(ValueError):command("e","r","s","o","starter",horizon=str(MAX_WILD_HORIZON))
    def test_competitive_identity(self):
        normal={"pid":"12345678","ot":"0","shiny":"0"}
        self.assertEqual(report_identity(normal,require_shiny=False),"7856341200000000")
        with self.assertRaises(ValueError):report_identity(normal)
        with self.assertRaises(ValueError):report_identity({**normal,"shiny":"1"},require_shiny=False)
        for mode,prefix in (("wild","--wild-"),("starter","--target-")):
            args=command("e","r","s","o",mode,shiny_only="0")
            self.assertEqual(args[args.index(prefix+"shiny-only")+1],"0")
            default=command("e","r","s","o",mode)
            self.assertEqual(default[default.index(prefix+"shiny-only")+1],"1")
            with self.assertRaises(ValueError):command("e","r","s","o",mode,shiny_only="2")
    def test_competitive_export(self):
        source=bytes(STATE_SIZE)
        target=source[:-1]+b"x"
        with tempfile.TemporaryDirectory() as temp:
            p=Path(temp)
            (p/"verified-target.ss0").write_bytes(target)
            report=f"mode=wild\nrom_crc32=84ee4776\nsource_crc32={crc32(source):x}\ntarget_crc32={crc32(target):x}\nspecies=43\nnature=21\niv_total=128\nshiny=0\nexact_profile=1\nverified_reload=1\npid=12345678\not=0\niv0=28\niv1=27\niv2=19\niv3=13\niv4=17\niv5=24\n"
            (p/"verification.txt").write_text(report)
            args=command("e","r","s","o","wild",shiny_only="0")
            self.assertEqual(verify_result(source,0x84ee4776,p,"wild",args)[0],target)
            with self.assertRaises(ValueError):verify_result(source,0x84ee4776,p,"wild",command("e","r","s","o","wild"))
            (p/"verification.txt").write_text(report.replace("shiny=0","shiny=1"))
            with self.assertRaises(ValueError):verify_result(source,0x84ee4776,p,"wild",args)
    def test_export(self):
        source=bytes(STATE_SIZE)
        target=source[:-1]+b"x"
        args=command("e","r","s","o","wild",species="43",nature="22")
        with tempfile.TemporaryDirectory() as temp:
            p=Path(temp)
            (p/"verified-target.ss0").write_bytes(target)
            report=f"mode=wild\nrom_crc32=84ee4776\nsource_crc32={crc32(source):x}\ntarget_crc32={crc32(target):x}\nspecies=43\nnature=22\niv_total=128\nshiny=1\nexact_profile=1\nverified_reload=1\npid=9835f589\not=6dbc0000\niv0=28\niv1=27\niv2=19\niv3=13\niv4=17\niv5=24\n"
            (p/"verification.txt").write_text(report)
            self.assertEqual(verify_result(source,0x84ee4776,p,"wild",args)[0],target)
            (p/"verified-target.ss0").write_bytes(source)
            with self.assertRaises(ValueError):verify_result(source,0x84ee4776,p,"wild",args)


class HuntQueueTests(unittest.TestCase):
    def test_order_and_interruption(self):
        from intelligent_hunt import HuntQueue
        with tempfile.TemporaryDirectory() as temp:
            p=Path(temp);q=HuntQueue(p)
            cfg={"mode":"wild","auto_catch":True,"repeat":"2","species":"Abra"}
            q.add(cfg);q.add({**cfg,"repeat":"1","species":"Caterpie"})
            jobs=q.read();self.assertEqual(len(jobs),3)
            self.assertEqual(jobs[0]["preset"]["repeat"],"1")
            folder=p/"intelligent_hunts"/"hunt-test";folder.mkdir(parents=True)
            with self.assertRaises(ValueError):q.begin(jobs[1]["id"],folder)
            q.begin(jobs[0]["id"],folder)
            self.assertEqual(HuntQueue(p).next()["state"],"running")
            self.assertEqual(q.recover()["state"],"interrupted")
            q.retry(jobs[0]["id"])
            q.begin(jobs[0]["id"],folder)
            q.transition(jobs[0]["id"],"done")
            self.assertEqual(q.next()["id"],jobs[1]["id"])
            q.clear_done()
            self.assertEqual(len(q.read()),2)
            with self.assertRaises(ValueError):q.add({**cfg,"auto_catch":False})
            with self.assertRaises(ValueError):q.add({**cfg,"replay":"42"})
    def test_corrupt_journal_is_not_overwritten(self):
        from intelligent_hunt import HuntQueue
        with tempfile.TemporaryDirectory() as temp:
            q=HuntQueue(temp);q.path.write_text("broken")
            with self.assertRaises(ValueError):q.add({"mode":"wild","auto_catch":True})
            self.assertEqual(q.path.read_text(),"broken")
