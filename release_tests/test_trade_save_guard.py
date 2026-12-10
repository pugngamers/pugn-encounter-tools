import sys
import unittest
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"app"))
from trade_save_guard import read_link_status, check_location, ensure_no_trade
from cloud_save import CloudError

class GuardTests(unittest.TestCase):
    def test_exact_widths_ignore_neighbor_bytes(self):
        mem={"gReceivedRemoteLinkPlayers":b'\0\x01\x02\x03',
             "gLinkCallback":b'\0'*4,"sLinkOpen":b'\0\xff',
             "gLinkTransferringData":b'\0\xff\xff\xff'}
        requests=[]
        def read(name,size=0):
            requests.append((name,size))
            return mem[name][:size]
        active=read_link_status(read)
        self.assertFalse(any(active.values()))
        self.assertEqual(dict(requests),{"gReceivedRemoteLinkPlayers":1,
            "gLinkCallback":4,"sLinkOpen":1,"gLinkTransferringData":1})
        for name in mem:
            original=mem[name];mem[name]=b'\x01'+original[1:]
            self.assertTrue(read_link_status(read)[name])
            mem[name]=original
        with self.assertRaises(ValueError):
            read_link_status(lambda name,size:b'')

    def test_map_and_link_guard(self):
        first=(5,4);second=(5,5);room=(0,1)
        known={first,second,room};floors={second}
        check_location(first,known,floors,False,False)
        for loc,remote,callback in [(second,False,False),(room,False,False),
                (first,True,False),(first,False,True),((255,255),False,False)]:
            with self.subTest(loc=loc,remote=remote,callback=callback),self.assertRaises(CloudError):
                check_location(loc,known,floors,remote,callback)

    def test_live_first_floor_and_active_link(self):
        class State:
            OVERWORLD=1;TITLE_SCREEN=2;MAIN_MENU=3
        def read(name,size=0):
            return (b'\x01' if name=='sLinkOpen' and linked else b'\0')*size
        linked=False
        maps=[SimpleNamespace(value=(5,4),name="VIRIDIAN_CITY_POKEMON_CENTER_1F"),
              SimpleNamespace(value=(5,5),name="VIRIDIAN_CITY_POKEMON_CENTER_2F")]
        fake={"modules.context":SimpleNamespace(context=SimpleNamespace(gui=SimpleNamespace())),
              "modules.memory":SimpleNamespace(get_game_state=lambda:1,GameState=State,
                   get_save_block=lambda *a:b'\x05\x04',read_symbol=read),
              "modules.map_data":SimpleNamespace(MapFRLG=maps)}
        with patch.dict(sys.modules,fake):
            ensure_no_trade()
            linked=True
            with self.assertRaisesRegex(CloudError,"sLinkOpen"):
                ensure_no_trade()

if __name__=="__main__":unittest.main()
