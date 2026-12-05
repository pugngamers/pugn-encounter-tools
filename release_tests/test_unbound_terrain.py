import sys
from pathlib import Path
import struct
import unittest
from types import SimpleNamespace
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"app"))
from modules.unbound_terrain import Terrain,TerrainPatrol,MAP_HEADER,GRID,AVATAR,OBJECTS
from modules.unbound_targets import Targets,GiftWatch

class FakeMap:
    def __init__(self):
        self.ram=bytearray(0x40000)
        self.iwram=bytearray(0x8000)
        self.rom=bytearray(0x4000)
        self.put(MAP_HEADER,struct.pack("<II",0x08000000,0x08000100))
        self.put(0x08000000,struct.pack("<6I",5,5,0,0,0x08000200,0x08000300))
        self.put(0x08000214,struct.pack("<I",0x08000400))
        self.put(0x08000314,struct.pack("<I",0x08001000))
        self.put(GRID,struct.pack("<III",20,19,0x02001000))
        self.put(0x08000404,struct.pack("<I",0x01000202))
        self.put(0x08000408,struct.pack("<I",0))
        self.put(0x08000100,struct.pack("<BBBB4I",0,1,1,0,0,0x08000140,0x08000150,0))
        self.put(0x08000140,struct.pack("<HH",4,4)+bytes(4))
        self.put(0x08000150,struct.pack("<HH",3,3)+bytes(12))
        for x in range(5):
            for y in range(5):self.tile(x,y,0x3001)
        self.player(2,2)
    def bank(self,addr):
        if addr>>24==2:return self.ram,addr-0x02000000
        if addr>>24==3:return self.iwram,addr-0x03000000
        if addr>>24==8:return self.rom,addr-0x08000000
        raise ValueError("bad bank")
    def put(self,addr,data):
        b,o=self.bank(addr);b[o:o+len(data)]=data
    def read(self,addr,size):
        b,o=self.bank(addr);return bytes(b[o:o+size])
    def tile(self,x,y,word):
        self.put(0x02001000+2*((y+7)*20+x+7),struct.pack("<H",word))
    def player(self,x,y,face=4):
        self.put(AVATAR,bytes([0x21,0,0,0,0,0,0,0]))
        self.object(0,x,y,player=True,face=face)
    def object(self,i,x,y,player=False,face=4):
        obj=bytearray(36);obj[0]=1;obj[2]=int(player);obj[24]=face
        struct.pack_into("<hh",obj,16,x+7,y+7)
        struct.pack_into("<hh",obj,20,x+7,y+7)
        self.put(OBJECTS+36*i,obj)

class TerrainTests(unittest.TestCase):
    def test_live_grid_collision_events_and_non_encounter(self):
        f=FakeMap()
        f.tile(0,0,0x3401);f.tile(1,0,0x3002)
        t=Terrain(f.read)
        self.assertEqual(t.tile(f.read,(2,2)),3)
        for p in ((0,0),(1,0),(4,4),(3,3),(-1,0)):
            self.assertIsNone(t.tile(f.read,p))
        f.tile(2,2,0x3401)
        self.assertIsNone(t.tile(f.read,(2,2)))
    def test_patrol_avoids_npc_and_chooses_unvisited(self):
        f=FakeMap();f.object(1,2,3)
        p=TerrainPatrol(f.read,(2,2),"Smart grass")
        self.assertEqual(p.step(f.read,(2,2)),"Left")
        f.player(1,2,face=3)
        for _ in range(13):action=p.step(f.read,(1,2))
        self.assertNotEqual(action,"Right")
        self.assertGreaterEqual(len(p.visits),2)
    def test_spin_turns_without_same_direction(self):
        f=FakeMap();p=TerrainPatrol(f.read,(2,2),"Spin")
        self.assertEqual(p.step(f.read,(2,2)),"Down")
        with self.assertRaises(ValueError):p.step(f.read,(2,3))
    def test_bad_grid_pointer_rejected(self):
        f=FakeMap();f.put(GRID,struct.pack("<III",20,19,0x03007fff))
        with self.assertRaises(ValueError):Terrain(f.read)
    def test_invalid_layout_pointer_rejected(self):
        f=FakeMap();f.put(MAP_HEADER,struct.pack("<II",0x09000000,0))
        with self.assertRaises(ValueError):Terrain(f.read)

def mon(name="Pikachu",pid=1,shiny=False,ivs=(31,1,1,1,1,1)):
    return SimpleNamespace(name=name,species=25,personality=pid,trainer_id=3,possible_shiny=shiny,ivs=ivs,perfect_ivs=ivs==(31,)*6)
class TargetTests(unittest.TestCase):
    def test_optional_filters_or_and_mandatory_protection(self):
        self.assertEqual(Targets("pikachu").matches(mon()),("selected species",))
        self.assertTrue(Targets(min_perfect=1).matches(mon()))
        self.assertFalse(Targets(min_perfect=2).matches(mon()))
        self.assertTrue(Targets().matches(mon(shiny=True)))
        self.assertTrue(Targets().matches(mon(ivs=(31,)*6)))
    def test_gift_only_new_and_stable(self):
        g=GiftWatch();g.arm([mon(shiny=True)])
        state={"in_battle":False,"party":[mon(shiny=True)]}
        for _ in range(5):self.assertIsNone(g.observe(state,Targets()))
        state["party"].append(mon(pid=2,shiny=True))
        for _ in range(2):self.assertIsNone(g.observe(state,Targets()))
        self.assertIn("shiny",g.observe(state,Targets()))
        self.assertFalse(g.active)
    def test_gift_ignores_battle(self):
        g=GiftWatch();g.arm([])
        for _ in range(5):self.assertIsNone(g.observe({"in_battle":True,"party":[mon(shiny=True)]},Targets()))
