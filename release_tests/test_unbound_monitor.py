import struct
import sys
from pathlib import Path
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"app"))
from modules import unbound_monitor as u

class Names:
    def name(self,index):
        return "Fixture" if index==1000 else None

def fixture():
    data=bytearray(100)
    data[19]=2
    data[84]=15
    struct.pack_into("<H",data,32,1000)
    struct.pack_into("<HH",data,86,25,30)
    struct.pack_into("<I",data,72,sum(i<<(5*n) for n,i in enumerate((31,0,1,2,3,4))))
    struct.pack_into("<II",data,0,0x12340009,0x12340000)
    return data

class MonitorTests(unittest.TestCase):
    def test_expanded_species_plaintext_ivs_and_shiny_candidate(self):
        mon=u.parse_mon(fixture(),Names())
        self.assertEqual(mon.species,1000)
        self.assertEqual(mon.ivs,(31,0,1,2,3,4))
        self.assertEqual(mon.shiny_xor,9)
        self.assertTrue(mon.possible_shiny)
    def test_reject_invalid_and_egg(self):
        data=fixture()
        for raw in (bytes(100),bytes(99)):
            self.assertIsNone(u.parse_mon(raw,Names()))
        data[19]=6
        self.assertIsNone(u.parse_mon(data,Names()))
        data[19]=2
        struct.pack_into("<H",data,86,100)
        self.assertIsNone(u.parse_mon(data,Names()))
    def test_reads_only_known_ranges(self):
        calls=[]
        def read(addr,size):
            calls.append((addr,size))
            if addr==u.PLAYER_COUNT:return b"\x01"
            if addr==u.PLAYER_PARTY:return fixture()
            return bytes(size)
        result=u.snapshot(read,Names())
        self.assertEqual(result["party"][0].species,1000)
        self.assertEqual(calls,[(u.PLAYER_COUNT,1),(u.PLAYER_PARTY,100),(u.ENEMY_PARTY,600),(u.BATTLE_FLAGS,4),(u.BATTLER_COUNT,1)])
