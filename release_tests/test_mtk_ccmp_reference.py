import importlib.util
import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"app"))
from mtk_ccmp_reference import OfflineStationCCMP, MAX_PN

STA=bytes.fromhex("020000000001")
PEER=bytes.fromhex("020000000002")
OTHER=bytes.fromhex("020000000003")
KEY=bytes(range(16))
PLAIN=bytes.fromhex("aaaa030000000800")+b"test"

# Fixed independent AESCCM vectors (OpenSSL/cryptography), disposable keys.
UPLINK=bytes.fromhex("08410000")+PEER+STA+OTHER+bytes(2)+bytes.fromhex("0100002000000000"+"62bd320f2a2dfaf8ff40a9d77c04be9c107e3fce")
DOWN_HEADER=bytes.fromhex("88420000")+STA+PEER+OTHER+bytes(2)+bytes([5,0])
DOWN9=DOWN_HEADER+bytes.fromhex("0900002000000000"+"461965e27814760ca7ae9c596876b13f9a101546")
DOWN10=DOWN_HEADER+bytes.fromhex("0a00002000000000"+"000f26ff4e0d0d273867b0084430429af15685f7")

@unittest.skipUnless(importlib.util.find_spec("Crypto"),"optional offline crypto fixture dependency")
class CCMPTTests(unittest.TestCase):
    def session(self, pn=1):
        return OfflineStationCCMP(STA,PEER,key=KEY,first_tx_pn=pn)

    def test_uplink_fixed_vector_and_monotonic_pn(self):
        s=self.session()
        self.assertEqual(s.encode_station_data(OTHER,PLAIN),UPLINK)
        second=s.encode_station_data(OTHER,PLAIN,tid=5)
        self.assertEqual(second[26:34],bytes.fromhex("0200002000000000"))
        self.assertEqual(second[24],5)
        self.assertNotEqual(second[34:],UPLINK[32:])

    def test_downlink_authentication_and_replay(self):
        s=self.session()
        self.assertEqual(s.decode_peer_data(DOWN9),PLAIN)
        with self.assertRaises(ValueError):s.decode_peer_data(DOWN9)
        self.assertEqual(s.decode_peer_data(DOWN10),PLAIN)
        with self.assertRaises(ValueError):s.decode_peer_data(DOWN9)

    def test_tampered_mic_does_not_consume_pn(self):
        s=self.session()
        forged=DOWN10[:-1]+bytes([DOWN10[-1]^1])
        with self.assertRaises(ValueError):s.decode_peer_data(forged)
        self.assertEqual(s.decode_peer_data(DOWN9),PLAIN)
        self.assertEqual(s.decode_peer_data(DOWN10),PLAIN)

    def test_reject_unsupported_headers_and_wrong_peer(self):
        for index,mask in ((1,0x40),(1,0x04),(1,0x80),(10,0x10),(24,0x80),(28,1),(29,0x40),(22,1),(16,1)):
            s=self.session()
            changed=bytearray(DOWN9)
            changed[index]^=mask
            with self.assertRaises(ValueError):s.decode_peer_data(bytes(changed))
            self.assertEqual(s.decode_peer_data(DOWN9),PLAIN)
        for frame in (DOWN9[:25],DOWN9[:34],UPLINK):
            with self.assertRaises(ValueError):self.session().decode_peer_data(frame)

    def test_packet_number_exhaustion_and_close(self):
        s=self.session(MAX_PN)
        last=s.encode_station_data(OTHER,PLAIN)
        self.assertEqual(last[24:32],bytes.fromhex("ffff0020ffffffff"))
        with self.assertRaises(ValueError):s.encode_station_data(OTHER,PLAIN)
        self.assertTrue(s.closed)
        with self.assertRaises(ValueError):s.decode_peer_data(DOWN9)

    def test_invalid_configuration(self):
        for pn in (0,MAX_PN+1,True):
            with self.assertRaises(ValueError):self.session(pn)
        with self.assertRaises(ValueError):
            OfflineStationCCMP(STA,PEER,key=b"short",first_tx_pn=1)

if __name__=="__main__":
    unittest.main()
