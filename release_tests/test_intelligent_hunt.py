import sys
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"app"))
from intelligent_hunt import command, crc32, verify_result, STATE_SIZE, engine_name, report_identity, MAX_WILD_ATTEMPTS, MAX_WILD_HORIZON

class IntelligentHuntTests(unittest.TestCase):
    def test_direct_mode_and_pkhex_gate(self):
        from unittest.mock import patch
        from types import SimpleNamespace
        import json
        from intelligent_hunt import verify_pkhex
        self.assertIn("--starter-direct",command("e","r","s","o","starter",direct=True))
        self.assertIn("--wild-direct",command("e","r","s","o","wild",direct=True))
        with self.assertRaises(ValueError):command("e","r","s","o","wild",direct=True,replay="25")
        for mode,shiny in (("wild","0"),("starter","0")):
            with self.assertRaises(ValueError):command("e","r","s","o",mode,direct=True,shiny_only=shiny)
        with tempfile.TemporaryDirectory() as temp:
            p=Path(temp)
            helper=p/"checker.exe";helper.touch()
            (p/"verified-starter.pk3").touch()
            report={"species":"4","pid":"12341234","ot":"0","nature":str(0x12341234%25),"shiny":"1",
                    **{f"iv{i}":"31" for i in range(6)}}
            response={"species":4,"pid":0x12341234,"tid":0,"sid":0,"nature":0x12341234%25,"shiny":True,
                      "ivs":[31]*6,"checksumValid":True,"parsed":True,"legal":True}
            with patch("subprocess.run",return_value=SimpleNamespace(returncode=0,stdout=json.dumps(response))):
                self.assertTrue(verify_pkhex(helper,p,report)["legal"])
            (p/"verified-wild.pk3").touch()
            with patch("subprocess.run",return_value=SimpleNamespace(returncode=0,stdout=json.dumps(response))) as call:
                self.assertTrue(verify_pkhex(helper,p,{**report,"mode":"wild"})["legal"])
                self.assertTrue(call.call_args.args[0][1].endswith("verified-wild.pk3"))
            response["ivs"][0]=30
            with patch("subprocess.run",return_value=SimpleNamespace(returncode=0,stdout=json.dumps(response))):
                with self.assertRaises(ValueError):verify_pkhex(helper,p,report)
            with patch("subprocess.run",return_value=SimpleNamespace(returncode=2,stdout="")):
                with self.assertRaises(ValueError):verify_pkhex(helper,p,report)
    def test_frlg_rom_state_routing(self):
        from unittest.mock import patch
        from intelligent_hunt import check_source,rom_hunt_modes,FIRERED,FIRERED_V10,LEAFGREEN
        rom=bytes(16*1024*1024)
        for checksum,modes in ((FIRERED,("wild","starter")),(FIRERED_V10,("starter",)),(LEAFGREEN,("wild","starter")),(0x12345678,())):
            with patch("intelligent_hunt.crc32",return_value=checksum):
                self.assertEqual(rom_hunt_modes(rom),modes)
                for bios in (0x59fe2303,0x5a262303):
                    source=(0x01000007).to_bytes(4,"little")+bios.to_bytes(4,"little")+checksum.to_bytes(4,"little")+bytes(STATE_SIZE-12)
                    for mode in ("wild","starter","fish"):
                        if mode in modes:self.assertEqual(check_source(rom,source,mode),checksum)
                        else:
                            with self.assertRaises(ValueError):check_source(rom,source,mode)
                    with self.assertRaises(ValueError):check_source(rom,source[:8]+(checksum^1).to_bytes(4,"little")+source[12:],"starter")
        self.assertEqual(rom_hunt_modes(b"short"),())
    def test_starter_species_target(self):
        for species in (1,4,7):
            args=command("e","r","s","o","starter",species=str(species))
            self.assertEqual(args[args.index("--target-species")+1],str(species))
        self.assertNotIn("--target-species",command("e","r","s","o","starter"))
        with self.assertRaises(ValueError):command("e","r","s","o","starter",species="25")
        source=bytes(STATE_SIZE);target=source[:-1]+b"x"
        with tempfile.TemporaryDirectory() as temp:
            p=Path(temp)
            (p/"verified-target.ss0").write_bytes(target)
            report=f"mode=starter\nrom_crc32=daffecec\nsource_crc32={crc32(source):x}\ntarget_crc32={crc32(target):x}\nspecies=4\nnature=21\niv_total=128\nshiny=0\nexact_profile=1\nverified_reload=1\npid=12345678\not=0\niv0=28\niv1=27\niv2=19\niv3=13\niv4=17\niv5=24\n"
            (p/"verification.txt").write_text(report)
            self.assertEqual(verify_result(source,0xdaffecec,p,"starter",command("e","r","s","o","starter",species="4",shiny_only="0"))[0],target)
            with self.assertRaisesRegex(ValueError,"chosen species"):
                verify_result(source,0xdaffecec,p,"starter",command("e","r","s","o","starter",species="7",shiny_only="0"))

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
        with self.assertRaises(ValueError):command("e","r","s","o","starter",horizon="4294000001")
        from intelligent_hunt import MAX_STARTER_HORIZON, DEEP_STARTER_HORIZON
        self.assertEqual(DEEP_STARTER_HORIZON,2147483648)
        self.assertEqual(MAX_STARTER_HORIZON,4294000000)
        for limit in (257,262144,262145,524288,DEEP_STARTER_HORIZON,MAX_STARTER_HORIZON):
            args=command("e","r","s","o","starter",horizon=str(limit))
            self.assertEqual(args[args.index("--target-horizon")+1],str(limit))
        for limit in (256,MAX_STARTER_HORIZON+1):
            with self.assertRaises(ValueError):command("e","r","s","o","starter",horizon=str(limit))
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


class CompetitivePresetTests(unittest.TestCase):
    def species(self,dex,name,attack=50,spatk=100,speed=100,evolutions=(),abilities=("Synchronize","Inner Focus")):
        from types import SimpleNamespace as NS
        return NS(index=dex,national_dex_number=dex,name=name,abilities=[NS(name=a) for a in abilities],
                  evolutions=[NS(target_species_index=i) for i in evolutions],
                  base_stats=NS(hp=50,attack=attack,defence=45,special_attack=spatk,special_defence=60,speed=speed))
    def test_species_and_evolution(self):
        from intelligent_hunt import competitive_preset,ivs
        abra=self.species(63,"Abra",evolutions=(64,))
        kadabra=self.species(64,"Kadabra",evolutions=(65,))
        alakazam=self.species(65,"Alakazam")
        p=competitive_preset(abra,{64:kadabra,65:alakazam})
        self.assertEqual(p["target"],"Alakazam")
        self.assertEqual(p["nature"],"Timid")
        self.assertEqual(p["ability"],"Synchronize")
        self.assertEqual(ivs(p["minimum"]),(20,0,20,27,20,27))
        self.assertNotIn("shiny_only",p)
        self.assertNotIn("horizon",p)
        strict=competitive_preset(abra,{64:kadabra,65:alakazam},quality="Strict")
        self.assertEqual(ivs(strict["minimum"]),(25,0,25,31,25,31))
        physical=competitive_preset(abra,role="Physical speed")
        self.assertEqual(physical["nature"],"Jolly")
    def test_branch_and_ability(self):
        from intelligent_hunt import competitive_preset
        eevee=self.species(133,"Eevee",attack=55,spatk=45,speed=55,evolutions=(134,135))
        self.assertEqual(competitive_preset(eevee)["target"],"Eevee")
        abra=self.species(63,"Abra",evolutions=(65,),abilities=("Inner Focus",))
        self.assertEqual(competitive_preset(abra,{65:self.species(65,"Alakazam")})["ability"],"Any")
    def test_custom_save(self):
        from intelligent_hunt import competitive_preset,save_species_preset,load_species_preset
        sp=self.species(63,"Abra")
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"presets.json"
            self.assertIsNone(load_species_preset(p,sp))
            fields=competitive_preset(sp)
            save_species_preset(p,sp,{**fields,"nature":"Modest","shiny_only":"1"})
            saved=load_species_preset(p,sp)
            self.assertEqual(saved["nature"],"Modest")
            self.assertNotIn("shiny_only",saved)
            with self.assertRaises(ValueError):save_species_preset(p,sp,{**fields,"ability":"Invalid"})


class MultiInstanceTeamTests(unittest.TestCase):
    def test_worker_budget_and_slot_lock(self):
        from turbo_common import instance_budget,acquire_instance_slot,active_instance_slots,managed_worker_cap
        self.assertEqual(instance_budget(24),(4,5))
        self.assertEqual(instance_budget(2),(1,1))
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(managed_worker_cap(0,tmp,24,{}),0)
            n,lock=acquire_instance_slot(tmp,4)
            try:
                self.assertEqual(n,1)
                self.assertEqual(active_instance_slots(tmp),1)
                with self.assertRaises(RuntimeError):acquire_instance_slot(tmp,4)
                self.assertEqual(managed_worker_cap(0,tmp,24,{}),5)
                self.assertEqual(managed_worker_cap(2,tmp,24,{}),2)
                self.assertEqual(managed_worker_cap(24,tmp,24,{}),5)
            finally:lock.close()
            self.assertEqual(active_instance_slots(tmp),0)
            self.assertEqual(managed_worker_cap(0,tmp,24,{"PUGN_INSTANCE_MANAGER":"1"}),5)
    def test_team_queue_atomic(self):
        from intelligent_hunt import CompetitiveTeam,HuntQueue
        with tempfile.TemporaryDirectory() as tmp:
            team=CompetitiveTeam(tmp);queue=HuntQueue(tmp)
            cfg={"mode":"wild","species":"Abra","repeat":"1","auto_catch":True,"replay":""}
            with self.assertRaises(ValueError):team.enqueue(queue,lambda p:p)
            for i,name in enumerate(("Abra","Pidgey","Caterpie","Machop","Gastly","Rattata")):
                team.set(i,{**cfg,"species":name})
            self.assertEqual(len(team.read()),6)
            def reject(p):
                if p["species"]=="Gastly":raise ValueError("Invalid test preset")
                return p
            with self.assertRaises(ValueError):team.enqueue(queue,reject)
            self.assertEqual(queue.read(),[])
            team.enqueue(queue,lambda p:p)
            self.assertEqual(len(queue.read()),6)
            self.assertEqual(queue.read()[4]["preset"]["species"],"Gastly")
            team.set(0,None)
            self.assertIsNone(team.read()[0])


class RouteQueueTests(unittest.TestCase):
    def test_route_plan_deferral_and_recovery(self):
        from intelligent_hunt import HuntQueue,route_queue_rows,route_run_order,search_exhausted
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp);q=HuntQueue(p)
            cfg={"mode":"wild","auto_catch":True,"repeat":"1","replay":""}
            q.add_many([{**cfg,"species":n} for n in ("Abra","Pidgey","Rattata")])
            jobs=q.read()
            order=route_run_order(jobs,{"Pidgey","Rattata"})
            self.assertEqual(order,[jobs[1]["id"],jobs[2]["id"]])
            self.assertEqual(route_queue_rows(jobs,{"Pidgey"})[0][1],"Skip — other route")
            folder=p/"intelligent_hunts"/"hunt-test";folder.mkdir(parents=True)
            q.begin(order[0],folder,route_order=order)
            self.assertEqual(q.recover()["id"],jobs[0]["id"])
            self.assertEqual(q.read()[1]["state"],"interrupted")
            with self.assertRaises(ValueError):route_run_order(q.read(),{"Rattata"})
            q.retry(order[0]);q.begin(order[0],folder,route_order=order)
            q.transition(order[0],"pending","Search limit: no match")
            q.begin(order[1],folder,route_order=[order[1]])
            q.transition(order[1],"done")
            self.assertEqual(q.read()[0]["state"],"pending")
            self.assertEqual(q.read()[1]["state"],"pending")
            self.assertEqual(q.read()[2]["state"],"done")
            self.assertTrue(search_exhausted("WILD_TARGET_SUMMARY status=ATTEMPT_LIMIT x=1",0))
            self.assertFalse(search_exhausted("WILD_TARGET_SUMMARY status=VALIDATION_FAILED",2))
            self.assertFalse(search_exhausted("WILD_TARGET_SUMMARY status=NO_TARGET_IN_SEARCH",2))
    def test_route_sweep_preserves_existing(self):
        from intelligent_hunt import route_sweep_presets
        from types import SimpleNamespace as NS
        def species(i,n):
            return NS(index=i,national_dex_number=i,name=n,abilities=[NS(name="Keen Eye")],evolutions=[],
                      base_stats=NS(hp=40,attack=45,defence=40,special_attack=35,special_defence=35,speed=56))
        a,b=species(16,"Pidgey"),species(19,"Rattata")
        rows=route_sweep_presets([a,b,a],{16:a,19:b},[{"state":"pending","preset":{"species":"Pidgey"}}])
        self.assertEqual([r["species"] for r in rows],["Rattata"])
        self.assertEqual(rows[0]["shiny_only"],"0")
        self.assertTrue(rows[0]["auto_catch"])
        self.assertEqual(rows[0]["repeat"],"1")
        with self.assertRaises(ValueError):route_sweep_presets([a],{},[],horizon="0")
