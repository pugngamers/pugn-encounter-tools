import importlib.util
import os
import struct
import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"app"))
from mtk_ccmp_reference import OfflineStationCCMP, OfflineEthernetBridge, OfflineRadioStation, OfflineLDNKeyEpoch, MAX_PN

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



@unittest.skipUnless(importlib.util.find_spec("Crypto"),"optional offline crypto fixture dependency")
class ComposedRadioTests(unittest.TestCase):
    def session(self):
        return OfflineRadioStation(STA,PEER,6,capability=1,listen_interval=10,
                                   ies=bytes.fromhex("000474657374010182"))

    def packet(self,kind,body):
        return struct.pack("<HHI",kind,0,len(body))+body

    def hello(self):
        return self.packet(1,struct.pack("<IBBBB",3,1,20,0,0x4c))

    def tune(self,s):
        self.assertEqual(s.feed(self.hello(),0),[])
        self.assertEqual(s.configure(1),(self.packet(6,STA),self.packet(4,bytes([6]))))
        self.assertEqual(s.feed(self.packet(0x104,bytes([6,6,20,1])),1.1),[])
        self.assertEqual(s.state,"tuned")

    def rx(self,frame,flags=0,channel=6):
        # Radiotap flags + channel, explicitly FCS-free fixture.
        return self.packet(2,struct.pack("<BBHIBBHH",0,0,14,10,flags,0,2407+5*channel,0)+frame)

    def response(self,subtype,body):
        return struct.pack("<HH",subtype<<4,0)+STA+PEER+PEER+bytes(2)+body

    def tx_events(self,token,ok=True):
        return self.packet(0x105,struct.pack('<HBBBB',token,0,1,0,0))+self.packet(0x105,struct.pack('<HBBBB',token,1,int(ok),1,0))

    def join(self,s):
        self.tune(s)
        auth=s.authenticate(2)
        self.assertEqual(auth[:8],struct.pack("<HHI",3,0,38))
        self.assertEqual(auth[16:18],bytes.fromhex("b000"))
        response=self.response(11,struct.pack("<HHH",0,2,0))
        self.assertEqual(s.feed(self.rx(response,channel=1),2.1),[])
        self.assertEqual(s.feed(self.rx(response,flags=0x10),2.2),[])
        self.assertEqual(s.state,"authenticating")
        self.assertEqual(s.feed(self.rx(response),2.3),[])
        self.assertEqual(s.state,"auth_observed")
        s.feed(self.tx_events(5000),2.35)
        assoc=s.associate(2.4)
        self.assertEqual(assoc[16:18],bytes(2))
        s.feed(self.rx(self.response(1,struct.pack("<HHH",1,0,0xc007))),2.5)
        self.assertEqual(s.state,"associated_unverified")
        s.feed(self.tx_events(5001),2.6)

    def authorize(self,s):
        self.assertEqual(s.state,"fixture_control")
        s.send_control(b"request",3.01)
        s.feed(self.tx_events(5002),3.02)
        reply=LDNKeyEpochTests().downlink(STA,PEER,bytes.fromhex("88b7"),b"reply",1,0)
        self.assertEqual(s.feed(self.rx(reply),3.03),[("control",PEER,b"reply")])
        s.authorize_fixture(3.04)
        self.assertEqual(s.state,"fixture_data")

    def test_full_offline_transcript(self):
        s=self.session()
        self.join(s)
        s.install_fixture_key(KEY,1,3)
        self.authorize(s)
        tx=s.send_ethernet(OTHER+STA+bytes.fromhex("0800")+b"test",3.1)
        self.assertEqual(tx[16:38],UPLINK[:22])
        self.assertEqual(tx[40:48],bytes.fromhex("0200002000000000"))
        s.feed(self.tx_events(5003),3.15)
        self.assertEqual(s.feed(self.rx(DOWN9),3.2),[STA+OTHER+bytes.fromhex("0800")+b"test"])
        self.assertEqual(s.feed(self.rx(DOWN9),3.3),[])
        self.assertEqual(s.feed(self.rx(DOWN10[:-1]+bytes([DOWN10[-1]^1])),3.4),[])
        self.assertEqual(s.feed(self.rx(DOWN10),3.5),[STA+OTHER+bytes.fromhex("0800")+b"test"])
        s.feed(self.rx(self.response(12,struct.pack("<H",3))),3.6)
        self.assertEqual(s.state,"closed")
        self.assertTrue(s.bridge.ccmp.closed)
        with self.assertRaises(ValueError):s.send_ethernet(OTHER+STA+bytes.fromhex("0800")+b"test",4)

    def test_no_early_data_or_key_reinstallation(self):
        s=self.session()
        self.join(s)
        with self.assertRaises(ValueError):s.send_ethernet(OTHER+STA+bytes.fromhex("0800")+b"test",3)
        self.assertEqual(s.state,"failed")
        s=self.session()
        self.join(s)
        s.install_fixture_key(KEY,1,3)
        with self.assertRaises(ValueError):s.install_fixture_key(KEY,1,3.1)
        self.assertTrue(s.bridge.ccmp.closed)

    def test_control_and_authorization_gate(self):
        for action in ("authorize_without_control","data_before_authorization","control_tx_unresolved"):
            s=self.session()
            self.join(s)
            s.install_fixture_key(KEY,1,3)
            with self.assertRaises(ValueError):
                if action=="authorize_without_control":s.authorize_fixture(3.1)
                elif action=="data_before_authorization":s.send_ethernet(OTHER+STA+bytes.fromhex("0800")+b"x",3.1)
                else:
                    s.send_control(b"request",3.1)
                    reply=LDNKeyEpochTests().downlink(STA,PEER,bytes.fromhex("88b7"),b"reply",1,0)
                    s.feed(self.rx(reply),3.2)
                    s.authorize_fixture(3.3)
            self.assertEqual(s.state,"failed")
            self.assertTrue(s.epoch.direct.closed and s.epoch.group.closed)

    def test_prior_tx_completion_required(self):
        s=self.session()
        self.tune(s)
        s.authenticate(2)
        s.feed(self.rx(self.response(11,struct.pack("<HHH",0,2,0))),2.1)
        self.assertEqual(s.state,"auth_observed")
        with self.assertRaises(ValueError):s.associate(2.2)
        self.assertEqual(s.state,"failed")

    def test_tx_failure_closes_key_epoch(self):
        for action in ("failure","timeout","disconnect","overlap","eof"):
            s=self.session()
            self.join(s)
            s.install_fixture_key(KEY,1,3)
            self.authorize(s)
            frame=OTHER+STA+bytes.fromhex("0800")+b"test"
            s.send_ethernet(frame,3.1)
            with self.assertRaises(ValueError):
                if action=="failure":s.feed(self.tx_events(5003,False),3.2)
                elif action=="timeout":s.feed(b"",5.1)
                elif action=="disconnect":s.feed(self.rx(self.response(12,struct.pack("<H",3))),3.2)
                elif action=="overlap":s.send_ethernet(frame,3.2)
                else:s.close()
            self.assertEqual(s.state,"failed")
            self.assertTrue(s.bridge.ccmp.closed)

    def test_tune_and_auth_timeout_and_eof(self):
        for phase in ("tune","auth","eof"):
            s=self.session()
            if phase=="tune":
                s.feed(self.hello(),0)
                s.configure(1)
                with self.assertRaises(ValueError):s.feed(b"",3)
            else:
                self.tune(s)
                s.authenticate(2)
                with self.assertRaises(ValueError):
                    if phase=="eof":s.close()
                    else:s.feed(b"",5)
            self.assertEqual(s.state,"failed")


@unittest.skipUnless(importlib.util.find_spec("Crypto"),"optional offline crypto fixture dependency")
class LDNKeyEpochTests(unittest.TestCase):
    def epoch(self):
        return OfflineLDNKeyEpoch(STA,PEER,fixture_key=KEY)

    def downlink(self,destination,source,protocol,payload,pn,keyid):
        from Crypto.Cipher import AES
        hdr=bytes.fromhex("08420000")+destination+PEER+source+bytes(2)
        aes=AES.new(KEY,AES.MODE_CCM,nonce=bytes(1)+PEER+pn.to_bytes(6,"big"),mac_len=8)
        aes.update(hdr[:2]+hdr[4:22]+bytes(2))
        ct,tag=aes.encrypt_and_digest(bytes.fromhex("aaaa03000000")+protocol+payload)
        n=pn.to_bytes(6,"little")
        return hdr+n[:2]+bytes((0,0x20|keyid<<6))+n[2:]+ct+tag

    def test_control_before_authorization_and_data_after(self):
        e=self.epoch()
        ip=bytes.fromhex("0800")
        eth=OTHER+STA+ip+b"fixture"
        with self.assertRaises(ValueError):e.encode_ethernet(eth)
        with self.assertRaises(ValueError):e.decode(self.downlink(STA,OTHER,ip,b"x",1,0))
        tx=e.encode_control(PEER,b"request")
        self.assertEqual(tx[24:32],bytes.fromhex("0100002000000000"))
        reply=self.downlink(STA,PEER,e.CONTROL,b"reply",2,0)
        self.assertEqual(e.decode(reply),("control",PEER,b"reply"))
        with self.assertRaises(ValueError):e.decode(reply)
        e.set_authorized_fixture()
        self.assertEqual(e.encode_ethernet(eth)[24:32],bytes.fromhex("0200002000000000"))
        self.assertEqual(e.decode(self.downlink(STA,OTHER,ip,b"fixture",3,0)),("ethernet",STA+OTHER+ip+b"fixture"))
        with self.assertRaises(ValueError):e.set_authorized_fixture()

    def test_broadcast_slot_and_replay(self):
        e=self.epoch()
        e.set_authorized_fixture()
        broadcast=bytes([255])*6
        arp=bytes.fromhex("0806")
        wrong=self.downlink(broadcast,OTHER,arp,b"arp",7,0)
        with self.assertRaises(ValueError):e.decode(wrong)
        frame=self.downlink(broadcast,OTHER,arp,b"arp",7,1)
        self.assertEqual(e.decode(frame),("ethernet",broadcast+OTHER+arp+b"arp"))
        # Same key/transmitter/TID means the key slot alone cannot separate replay domains.
        with self.assertRaises(ValueError):e.decode(self.downlink(STA,OTHER,arp,b"x",7,0))
        self.assertEqual(e.decode(self.downlink(STA,OTHER,arp,b"x",8,0)),("ethernet",STA+OTHER+arp+b"x"))
        with self.assertRaises(ValueError):e.decode(frame)
        with self.assertRaises(ValueError):e.decode(self.downlink(STA,OTHER,arp,b"x",8,1))
        with self.assertRaises(ValueError):e.group.encode_station_data(OTHER,b"x")
        e.close()
        self.assertTrue(e.direct.closed and e.group.closed)
        with self.assertRaises(ValueError):e.decode(frame)

    def test_control_peer_and_group_restrictions(self):
        e=self.epoch()
        with self.assertRaises(ValueError):e.encode_control(OTHER,b"x")
        with self.assertRaises(ValueError):e.decode(self.downlink(STA,OTHER,e.CONTROL,b"x",1,0))
        with self.assertRaises(ValueError):e.decode(self.downlink(bytes([255])*6,PEER,e.CONTROL,b"x",2,1))
        with self.assertRaises(ValueError):e.decode(self.downlink(bytes.fromhex("010000000001"),PEER,e.CONTROL,b"x",3,1))

if __name__=="__main__":
    unittest.main()
