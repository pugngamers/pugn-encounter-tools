import importlib.util
import os
import struct
import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"app"))
from mtk_ccmp_reference import OfflineStationCCMP, OfflineEthernetBridge, MAX_PN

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



@unittest.skipUnless(importlib.util.find_spec("Crypto"),"optional offline crypto fixture dependency")
class EthernetBridgeTests(unittest.TestCase):
    def bridge(self):
        return OfflineEthernetBridge(OfflineStationCCMP(STA,PEER,key=KEY,first_tx_pn=1))

    def peer_frame(self, source, protocol, payload, pn=9):
        # Independent peer fixture; no hardware or network traffic.
        from Crypto.Cipher import AES
        header=bytes.fromhex("08420000")+STA+PEER+source+bytes(2)
        aad=header[:2]+header[4:22]+bytes(2)
        nonce=bytes(1)+PEER+pn.to_bytes(6,"big")
        aes=AES.new(KEY,AES.MODE_CCM,nonce=nonce,mac_len=8)
        aes.update(aad)
        ciphertext,tag=aes.encrypt_and_digest(bytes.fromhex("aaaa03000000")+protocol+payload)
        number=pn.to_bytes(6,"little")
        return header+number[:2]+bytes.fromhex("0020")+number[2:]+ciphertext+tag

    def test_ethernet_mapping(self):
        b=self.bridge()
        self.assertEqual(b.encode_ethernet(OTHER+STA+bytes.fromhex("0800")+b"test"),UPLINK)
        self.assertEqual(b.decode_ethernet(DOWN9),STA+OTHER+bytes.fromhex("0800")+b"test")
        with self.assertRaises(ValueError):b.decode_ethernet(DOWN9)
        b.close()
        with self.assertRaises(ValueError):b.encode_ethernet(OTHER+STA+bytes.fromhex("0800")+b"test")

    def test_bridge_rejects_wrong_source_and_unsupported_protocol(self):
        b=self.bridge()
        for frame in (OTHER+PEER+bytes.fromhex("0800")+b"x",OTHER+STA+bytes.fromhex("86dd")+b"x",
                      OTHER+STA+bytes.fromhex("0800"),OTHER+STA+bytes.fromhex("0800")+bytes(1501)):
            with self.assertRaises(ValueError):b.encode_ethernet(frame)
        with self.assertRaises(ValueError):b.decode_ethernet(self.peer_frame(OTHER,bytes.fromhex("86dd"),b"x"))
        self.assertEqual(b.decode_ethernet(self.peer_frame(OTHER,bytes.fromhex("0806"),b"arp",10)),
                         STA+OTHER+bytes.fromhex("0806")+b"arp")

    @unittest.skipUnless(os.environ.get("PUGN_PINNED_IP_MODULE"),"pinned upstream fixture not checked out")
    def test_pinned_userspace_stack_arp_and_ip(self):
        spec=importlib.util.spec_from_file_location("pugn_fixture_ip",os.environ["PUGN_PINNED_IP_MODULE"])
        ip=importlib.util.module_from_spec(spec)
        spec.loader.exec_module(ip)
        b=self.bridge()
        emitted=[]
        stack=ip.Stack("fixture-station",STA,lambda frame:emitted.append(b.encode_ethernet(frame)))
        stack.set_address("192.0.2.2","192.0.2.255")
        arp=struct.pack("!HHBBH6s4s6s4s",1,0x0800,6,4,1,OTHER,bytes([192,0,2,1]),bytes(6),bytes([192,0,2,2]))
        stack.deliver(b.decode_ethernet(self.peer_frame(OTHER,bytes.fromhex("0806"),arp)))
        self.assertEqual(stack.counters["arp_replies"],1)
        self.assertEqual(len(emitted),1)
        self.assertEqual(emitted[0][4:22],PEER+STA+OTHER)
        received=[]
        stack.add_protocol(99,lambda src,dst,payload:received.append((src,dst,payload)))
        packet=ip.build_ipv4("192.0.2.1","192.0.2.2",99,b"offline")[0]
        stack.deliver(b.decode_ethernet(self.peer_frame(OTHER,bytes.fromhex("0800"),packet,10)))
        self.assertEqual(received,[("192.0.2.1","192.0.2.2",b"offline")])
        self.assertTrue(stack.send_ip(99,"192.0.2.1",b"response"))
        self.assertEqual(len(emitted),2)
        self.assertEqual(emitted[1][24:32],bytes.fromhex("0200002000000000"))

if __name__=="__main__":
    unittest.main()
