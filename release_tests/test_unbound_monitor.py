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
            if addr==u.MAIN_BATTLE_BYTE:return b"\x02"
            if addr==u.BATTLER_COUNT:return b"\x04"
            if addr==u.ENEMY_PARTY:return bytes(fixture())+bytes(fixture())+bytes(400)
            if addr==u.BATTLER_INDEXES:return struct.pack("<4H",0,0,1,1)
            if addr==u.BATTLER_POSITIONS:return bytes([0,1,2,3])
            if addr in (u.BATTLE_MONS+u.BATTLE_MON_SIZE,u.BATTLE_MONS+3*u.BATTLE_MON_SIZE):
                return battle_fixture()
            return bytes(size)
        result=u.snapshot(read,Names())
        self.assertEqual(result["party"][0].species,1000)
        self.assertTrue(result["battle_ready"])
        self.assertEqual(len([m for m in result["enemy_buffer"] if m]),2)
        self.assertEqual(len(result["active_opponents"]),2)
        self.assertEqual(calls,[(u.PLAYER_COUNT,1),(u.PLAYER_PARTY,100),(u.MAIN_BATTLE_BYTE,1),(u.BATTLE_FLAGS,4),(u.BATTLER_COUNT,1),(u.BATTLE_OUTCOME,1),(u.ENEMY_PARTY,600),(u.BATTLER_INDEXES,8),(u.BATTLER_POSITIONS,4),(u.ABSENT_BATTLERS,1),(u.BATTLE_MONS+88,88),(u.BATTLE_MONS+264,88)])

    def test_stale_battle_buffer_ignored(self):
        def read(addr,size):
            if addr==u.PLAYER_COUNT:return b"\x00"
            if addr==u.MAIN_BATTLE_BYTE:return b"\x00"
            self.fail("Outside battle, must not read stale battle flags or opponent records")
        result=u.snapshot(read,Names())
        self.assertFalse(result["in_battle"])
        self.assertEqual(result["enemy_buffer"],[])
        self.assertFalse(result["battle_ready"])

    def test_battle_transition_not_ready(self):
        for count,outcome in [(0,0),(4,1)]:
            def read(addr,size):
                if addr==u.PLAYER_COUNT:return b"\x00"
                if addr==u.MAIN_BATTLE_BYTE:return b"\x02"
                if addr==u.BATTLER_COUNT:return bytes([count])
                if addr==u.BATTLE_OUTCOME:return bytes([outcome])
                if addr==u.BATTLE_FLAGS:return bytes(4)
                self.fail("Do not read opponent records during transition/outcome")
            self.assertFalse(u.snapshot(read,Names())["battle_ready"])

    def test_nature_label(self):
        self.assertEqual(u.NATURES[21],"Gentle")

def battle_fixture():
    raw=fixture()
    result=bytearray(88)
    result[:2]=raw[32:34]
    result[20:24]=raw[72:76]
    result[42]=raw[84]
    result[72:76]=raw[:4]
    result[84:88]=raw[4:8]
    return result

class ActiveTests(unittest.TestCase):
    def test_crosscheck_rejects_stale_pid(self):
        raw=battle_fixture()
        raw[72]^=1
        def read(addr,size):
            if addr==u.BATTLER_INDEXES:return bytes(8)
            if addr==u.BATTLER_POSITIONS:return bytes([0,1,255,255])
            if addr==u.ABSENT_BATTLERS:return bytes(1)
            if addr==u.BATTLE_MONS+88:return raw
            self.fail("unexpected read")
        self.assertEqual(u.active_opponents(read,[u.parse_mon(fixture(),Names())],2),[])
    def test_shiny_boundaries(self):
        for value,expected in ((0,True),(7,True),(8,True),(15,True),(16,False),(65535,False)):
            raw=fixture()
            struct.pack_into("<II",raw,0,value,0)
            self.assertEqual(u.parse_mon(raw,Names()).possible_shiny,expected)

class SnapshotCacheTests(unittest.TestCase):
    def test_cache_reads_fresh_party_and_detects_hp_change(self):
        raw=fixture()
        calls=[]
        def read(addr,size):
            calls.append((addr,size))
            if addr==u.PLAYER_COUNT:return b"\x01"
            if addr==u.PLAYER_PARTY:return raw
            if addr==u.MAIN_BATTLE_BYTE:return b"\x00"
            raise AssertionError(addr)
        reader=u.SnapshotReader(read,Names())
        first=reader.snapshot()["party"][0]
        self.assertIs(first,reader.snapshot()["party"][0])
        struct.pack_into("<H",raw,86,7)
        self.assertEqual(reader.snapshot()["party"][0].hp,7)
        self.assertEqual(calls.count((u.PLAYER_PARTY,100)),3)
        self.assertEqual(reader._parse.cache_info().hits,1)

    def test_cache_does_not_reuse_stale_battle_verification(self):
        raw=fixture()
        battle=battle_fixture()
        def read(addr,size):
            if addr==u.PLAYER_COUNT:return b"\x01"
            if addr==u.PLAYER_PARTY:return raw
            if addr==u.MAIN_BATTLE_BYTE:return b"\x02"
            if addr==u.BATTLER_COUNT:return b"\x02"
            if addr==u.BATTLE_FLAGS:return (4).to_bytes(4,"little")
            if addr==u.ENEMY_PARTY:return bytes(raw)+bytes(500)
            if addr==u.BATTLER_INDEXES:return bytes(8)
            if addr==u.BATTLER_POSITIONS:return bytes([0,1,255,255])
            if addr==u.BATTLE_MONS+88:return battle
            return bytes(size)
        reader=u.SnapshotReader(read,Names())
        self.assertEqual(len(reader.snapshot()["active_opponents"]),1)
        battle[72]^=1
        self.assertEqual(reader.snapshot()["active_opponents"],[])
        raw[0]^=1
        self.assertEqual(len(reader.snapshot()["active_opponents"]),1)
