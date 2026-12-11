import struct
import sys
from pathlib import Path
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"app"))
import mtk_radio_link as r

def packet(kind,payload,reserved=0):
    return r.HEADER.pack(kind,reserved,len(payload))+payload

HELLO=packet(r.HELLO,struct.pack("<IBBBB",3,6,20,0,0))
TAP=struct.pack("<BBHI",0,0,8,0)
FRAME=b"\xd0\x00"+bytes(24)
RX=packet(r.RX,TAP+FRAME)

class RadioLinkTests(unittest.TestCase):
    def test_split_every_byte(self):
        decoder=r.ReceiveDecoder()
        events=[]
        for b in HELLO+RX+RX:
            events.extend(decoder.feed(bytes([b])))
        self.assertEqual(events,[(r.HELLO,r.RadioHello(3,6,20)),(r.RX,(TAP,FRAME)),(r.RX,(TAP,FRAME))])
        self.assertFalse(decoder.pending)

    def test_combined_read(self):
        decoder=r.ReceiveDecoder()
        self.assertEqual(len(decoder.feed(HELLO+RX*500)),501)
        self.assertEqual(decoder.pending,b"")

    def test_invalid_headers(self):
        for data in (RX,packet(r.HELLO,bytes(8)),r.HEADER.pack(r.HELLO,0,16385),packet(r.HELLO,HELLO[8:],1)):
            decoder=r.ReceiveDecoder()
            with self.assertRaises(ValueError):decoder.feed(data)
            with self.assertRaises(ValueError):decoder.feed(HELLO)

    def test_invalid_radiotap(self):
        for tap in (struct.pack("<BBHI",0,0,500,0),struct.pack("<BBHI",0,0,8,1<<31)):
            decoder=r.ReceiveDecoder()
            decoder.feed(HELLO)
            with self.assertRaises(ValueError):decoder.feed(packet(r.RX,tap+FRAME))

    def test_nekodrop_shared_memory_capabilities(self):
        for cap in (0,r.CAP_SHM_GLOBAL,r.CAP_SHM_LOCAL):
            decoder=r.ReceiveDecoder()
            hello=packet(r.HELLO,struct.pack("<IBBBB",3,6,20,cap,0))
            self.assertEqual(decoder.feed(hello+RX),[(r.HELLO,r.RadioHello(3,6,20,cap)),(r.RX,(TAP,FRAME))])
        for flags in ((4,0),(0,1)):
            with self.assertRaises(ValueError):
                r.ReceiveDecoder().feed(packet(r.HELLO,struct.pack("<IBBBB",3,6,20,*flags)))

    def test_raw_mode_cannot_be_confused_with_stock(self):
        raw=packet(r.HELLO,struct.pack("<IBBBB",3,6,20,0,r.RAW_REFERENCE_MARKER))
        self.assertEqual(r.ReceiveDecoder(require_raw=True).feed(raw+RX),
                         [(r.HELLO,r.RadioHello(3,6,20,0,True)),(r.RX,(TAP,FRAME))])
        with self.assertRaises(ValueError):r.ReceiveDecoder().feed(raw)
        with self.assertRaises(ValueError):r.ReceiveDecoder(require_raw=True).feed(HELLO)
        for channel,width,cap in ((36,20,0),(6,40,0),(6,20,1)):
            with self.assertRaises(ValueError):
                r.ReceiveDecoder(require_raw=True).feed(packet(r.HELLO,struct.pack("<IBBBB",3,channel,width,cap,r.RAW_REFERENCE_MARKER)))
    def test_repeated_hello(self):
        decoder=r.ReceiveDecoder()
        decoder.feed(HELLO)
        with self.assertRaises(ValueError):decoder.feed(HELLO)


    def test_finish_requires_complete_transcript(self):
        for data in (b"", HELLO[:-1], HELLO+RX[:-1], HELLO+RX[:3]):
            decoder=r.ReceiveDecoder()
            decoder.feed(data)
            with self.assertRaises(ValueError):
                decoder.finish()
            with self.assertRaises(ValueError):
                decoder.feed(HELLO)
        decoder=r.ReceiveDecoder()
        decoder.feed(HELLO+RX)
        decoder.finish()

    def test_raw_capture_channel_and_flags(self):
        # Flags and rate precede the aligned channel field.
        tap=struct.pack("<BBHIBBHH",0,0,14,14,0x50,2,2437,0)
        evidence=r.inspect_raw_capture(tap+FRAME,6)
        self.assertEqual(evidence["reported_frequency_mhz"],2437)
        self.assertTrue(evidence["reported_channel_matches"])
        self.assertTrue(evidence["reported_bad_fcs"])
        self.assertTrue(evidence["reported_includes_fcs"])
        self.assertEqual(evidence["mpdu"],FRAME)
        self.assertFalse(r.inspect_raw_capture(tap+FRAME,1)["reported_channel_matches"])

    def test_raw_capture_missing_metadata_stays_unknown(self):
        evidence=r.inspect_raw_capture(TAP+FRAME,6)
        self.assertIsNone(evidence["reported_channel_matches"])
        self.assertIsNone(evidence["reported_bad_fcs"])
        self.assertIsNone(evidence["reported_includes_fcs"])
        self.assertEqual(evidence["mpdu"],FRAME)

    def test_raw_capture_extended_bitmap_alignment(self):
        # Two presence words, pad to 8-byte TSFT alignment, then channel.
        tap=struct.pack("<BBHII",0,0,28,0x80000009,0)+bytes(4)+bytes(8)+struct.pack("<HH",2462,0)
        evidence=r.inspect_raw_capture(tap+FRAME,11)
        self.assertTrue(evidence["reported_channel_matches"])
        self.assertEqual(evidence["mpdu"],FRAME)

    def test_raw_capture_rejects_invalid_evidence(self):
        for payload,channel in ((TAP+FRAME,12),(TAP+FRAME,True),(TAP+b"xx",6),
                                (struct.pack("<BBHI",0,0,8,8)+FRAME,6)):
            with self.assertRaises(ValueError):
                r.inspect_raw_capture(payload,channel)

    def test_raw_decoder_preserves_opaque_mpdu_bytes(self):
        raw=packet(r.HELLO,struct.pack("<IBBBB",3,6,20,0,r.RAW_REFERENCE_MARKER))
        frames=[bytes([0x08,0x40])+bytes(range(24)), bytes([0x88,0])+bytes(range(100)),
                bytes([0xd0,0])+bytes(range(64))]
        transcript=raw+b"".join(packet(r.RX,TAP+frame) for frame in frames)
        decoder=r.ReceiveDecoder(require_raw=True)
        events=[]
        for i in range(0,len(transcript),7):
            events.extend(decoder.feed(transcript[i:i+7]))
        decoder.finish()
        self.assertEqual([payload[1] for kind,payload in events if kind==r.RX],frames)


    def test_raw_channel_result_split_reads(self):
        raw=packet(r.HELLO,struct.pack("<IBBBB",3,6,20,0,r.RAW_REFERENCE_MARKER))
        ack=packet(r.CHANNEL_RESULT,bytes([11,11,20,1]))
        decoder=r.ReceiveDecoder(require_raw=True)
        events=[]
        for i in range(0,len(raw+ack+RX),3):
            events.extend(decoder.feed((raw+ack+RX)[i:i+3]))
        decoder.finish()
        self.assertEqual(events[1],(r.CHANNEL_RESULT,r.ChannelResult(11,11,20,True)))
        self.assertEqual(events[2],(r.RX,(TAP,FRAME)))

    def test_channel_result_failure_not_success(self):
        result=r.parse_channel_result(bytes([11,6,20,0]))
        self.assertFalse(result.driver_ok)
        self.assertEqual(result.reported,6)

    def test_channel_result_fail_closed(self):
        raw=packet(r.HELLO,struct.pack("<IBBBB",3,6,20,0,r.RAW_REFERENCE_MARKER))
        for payload in (bytes([11,6,20,1]),bytes([11,11,40,1]),
                        bytes([12,12,20,1]),bytes([11,11,20,2]),bytes(3),bytes(5)):
            decoder=r.ReceiveDecoder(require_raw=True)
            decoder.feed(raw)
            with self.assertRaises(ValueError):
                decoder.feed(packet(r.CHANNEL_RESULT,payload))
            with self.assertRaises(ValueError):
                decoder.feed(RX)
        for decoder, prefix in ((r.ReceiveDecoder(),HELLO),(r.ReceiveDecoder(require_raw=True),b"")):
            decoder.feed(prefix)
            with self.assertRaises(ValueError):
                decoder.feed(packet(r.CHANNEL_RESULT,bytes([6,6,20,1])))


    def test_tuning_session_discards_unconfirmed_rx(self):
        raw=packet(r.HELLO,struct.pack("<IBBBB",3,6,20,0,r.RAW_REFERENCE_MARKER))
        def rx(ch):
            return packet(r.RX,struct.pack("<BBHIHH",0,0,12,8,2407+5*ch,0)+FRAME)
        session=r.RawTuningSession()
        self.assertEqual(session.feed(raw,0),[])
        self.assertEqual(len(session.feed(rx(6),1)),1)
        session.begin_tune(11,2)
        self.assertEqual(session.feed(rx(6)+rx(11),2.1),[])
        ack=packet(r.CHANNEL_RESULT,bytes([11,11,20,1]))
        self.assertEqual(session.feed(ack[:5],2.2),[])
        events=session.feed(ack[5:]+rx(6)+rx(11),2.3)
        self.assertEqual(len(events),1)
        self.assertEqual(events[0]["mpdu"],FRAME)
        self.assertEqual(session.channel,11)
        self.assertEqual(session.feed(RX,2.4),[])
        session.close()
        with self.assertRaises(ValueError):session.tick(3)

    def test_tuning_session_rejects_unexpected_results(self):
        raw=packet(r.HELLO,struct.pack("<IBBBB",3,6,20,0,r.RAW_REFERENCE_MARKER))
        for pending,result in ((False,[11,11,20,1]),(True,[6,6,20,1]),(True,[11,6,20,0])):
            session=r.RawTuningSession()
            session.feed(raw,0)
            if pending:session.begin_tune(11,1)
            with self.assertRaises(ValueError):
                session.feed(packet(r.CHANNEL_RESULT,bytes(result)),1.5)
            self.assertEqual(session.state,"failed")
            with self.assertRaises(ValueError):session.tick(2)

    def test_tuning_session_timeout_and_close(self):
        raw=packet(r.HELLO,struct.pack("<IBBBB",3,6,20,0,r.RAW_REFERENCE_MARKER))
        for operation in ("timeout","close","second","regression"):
            session=r.RawTuningSession()
            session.feed(raw,0)
            session.begin_tune(11,1,timeout=2)
            with self.assertRaises(ValueError):
                if operation=="timeout":session.tick(3)
                elif operation=="close":session.close()
                elif operation=="second":session.begin_tune(1,2)
                else:session.tick(0.5)
            self.assertEqual(session.state,"failed")

    def test_tuning_session_late_or_duplicate_ack(self):
        raw=packet(r.HELLO,struct.pack("<IBBBB",3,6,20,0,r.RAW_REFERENCE_MARKER))
        ack=packet(r.CHANNEL_RESULT,bytes([11,11,20,1]))
        for late in (True,False):
            session=r.RawTuningSession()
            session.feed(raw,0)
            session.begin_tune(11,1)
            if not late:session.feed(ack,2)
            with self.assertRaises(ValueError):session.feed(ack,3 if late else 2.1)
            self.assertEqual(session.state,"failed")


    def test_station_observer_sequence_and_peer(self):
        sta=bytes.fromhex("020000000001")
        peer=bytes.fromhex("020000000002")
        other=bytes.fromhex("020000000003")
        def frame(subtype,body,source=peer,flags=0,seq=0):
            return struct.pack("<HH",subtype<<4|flags,0)+sta+source+peer+struct.pack("<H",seq)+body
        auth=struct.pack("<HHH",0,2,0)
        assoc=struct.pack("<HHH",1,0,0xc007)
        obs=r.StationAssociationObserver(sta,peer)
        self.assertIsNone(obs.observe(frame(1,assoc)))
        self.assertIsNone(obs.observe(frame(11,auth,source=other)))
        self.assertIsNone(obs.observe(frame(11,auth,flags=0x4000)))
        self.assertIsNone(obs.observe(frame(11,auth,seq=1)))
        self.assertIsNone(obs.observe(frame(11,auth[:-1])))
        self.assertEqual(obs.observe(frame(11,auth)),r.StationAssociationResult("authentication",0))
        self.assertIsNone(obs.observe(frame(11,auth)))
        self.assertEqual(obs.observe(frame(1,assoc)),r.StationAssociationResult("association",0,7))
        self.assertEqual(obs.state,"associated_unverified")
        self.assertEqual(obs.observe(frame(12,struct.pack("<H",3))),r.StationAssociationResult("disconnected",3))
        with self.assertRaises(ValueError):obs.observe(frame(1,assoc))

    def test_station_observer_rejection(self):
        sta=bytes.fromhex("020000000001")
        peer=bytes.fromhex("020000000002")
        def frame(subtype,body):
            return struct.pack("<HH",subtype<<4,0)+sta+peer+peer+bytes(2)+body
        obs=r.StationAssociationObserver(sta,peer)
        self.assertEqual(obs.observe(frame(11,struct.pack("<HHH",0,2,13))).status,13)
        self.assertEqual(obs.state,"failed")
        for status,aid in ((17,0),(0,0),(0,0xc000),(0,0xc7d8)):
            obs=r.StationAssociationObserver(sta,peer)
            obs.observe(frame(11,struct.pack("<HHH",0,2,0)))
            response=frame(1,struct.pack("<HHH",1,status,aid))
            if status:self.assertEqual(obs.observe(response).status,status)
            else:
                with self.assertRaises(ValueError):obs.observe(response)
            self.assertEqual(obs.state,"failed")

    def test_station_observer_invalid_addresses(self):
        sta=bytes.fromhex("020000000001")
        for peer in (sta,bytes(6),b"short",bytes.fromhex("030000000002")):
            with self.assertRaises(ValueError):r.StationAssociationObserver(sta,peer)


    def test_station_join_plan_handshake(self):
        sta=bytes.fromhex("020000000001")
        peer=bytes.fromhex("020000000002")
        ies=bytes.fromhex("000474657374010182")
        plan=r.StationJoinPlan(sta,peer,capability=1,listen_interval=10,ies=ies)
        def response(subtype,body):
            return struct.pack("<HH",subtype<<4,0)+sta+peer+peer+bytes(2)+body
        auth=response(11,struct.pack("<HHH",0,2,0))
        assoc=response(1,struct.pack("<HHH",1,0,0xc007))
        self.assertIsNone(plan.observe(auth,0))
        request=plan.authentication_request(1,1)
        self.assertEqual(request,struct.pack("<HH",0xb0,0)+peer+sta+peer+struct.pack("<H",16)+struct.pack("<HHH",0,1,0))
        self.assertIsNone(plan.observe(assoc,1.1))
        self.assertEqual(plan.observe(auth,1.2).phase,"authentication")
        self.assertIsNone(plan.observe(assoc,1.3))
        request=plan.association_request(2,1.4)
        self.assertEqual(request,struct.pack("<HH",0,0)+peer+sta+peer+struct.pack("<H",32)+struct.pack("<HH",1,10)+ies)
        self.assertEqual(plan.observe(assoc,2).association_id,7)
        self.assertEqual(plan.state,"associated_unverified")
        plan.close()
        self.assertEqual(plan.state,"closed")

    def test_station_join_plan_fail_closed(self):
        sta=bytes.fromhex("020000000001")
        peer=bytes.fromhex("020000000002")
        ies=bytes.fromhex("000474657374010182")
        def plan():
            return r.StationJoinPlan(sta,peer,capability=1,listen_interval=10,ies=ies)
        for action in ("premature","timeout","repeat","sequence","clock"):
            p=plan()
            with self.assertRaises(ValueError):
                if action=="premature":p.association_request(1,0)
                elif action=="sequence":p.authentication_request(4096,0)
                else:
                    p.authentication_request(1,1)
                    if action=="timeout":p.tick(4)
                    elif action=="repeat":p.authentication_request(2,2)
                    else:p.tick(0)
            self.assertEqual(p.state,"failed")
        for invalid in (b"",ies+b"\x00",ies+b"\x00\x01x",ies[:-1]):
            with self.assertRaises(ValueError):
                r.StationJoinPlan(sta,peer,capability=1,listen_interval=10,ies=invalid)


    def test_raw_reference_descriptor_metadata_layout(self):
        # Exact new raw-reference 15-byte layout: flags, aligned channel,
        # antenna signal. A clear FCS flag is the driver contract, not RF proof.
        tap=bytes.fromhex("00000f002a00000000008509a000d8")
        frame=bytes(24)
        evidence=r.inspect_raw_capture(tap+frame,6)
        self.assertEqual(evidence["reported_frequency_mhz"],2437)
        self.assertTrue(evidence["reported_channel_matches"])
        self.assertIs(evidence["reported_includes_fcs"],False)
        self.assertIs(evidence["reported_bad_fcs"],False)
        self.assertEqual(evidence["mpdu"],frame)
        self.assertFalse(r.inspect_raw_capture(tap+frame,1)["reported_channel_matches"])


    def test_raw_tx_evidence_decode_and_track(self):
        raw=packet(r.HELLO,struct.pack("<IBBBB",3,6,20,0,r.RAW_REFERENCE_MARKER))
        submitted=packet(r.TX_RESULT,struct.pack("<HBBBB",5000,0,1,0,0))
        completed=packet(r.TX_RESULT,struct.pack("<HBBBB",5000,1,1,2,0))
        d=r.ReceiveDecoder(require_raw=True)
        d.feed(raw)
        self.assertEqual(d.feed(submitted[:9]),[])
        events=d.feed(submitted[9:]+completed)
        self.assertEqual(len(events),2)
        tracker=r.TxEvidenceTracker()
        tracker.begin(0)
        self.assertIsNone(tracker.observe(events[0][1],0.1))
        self.assertEqual(tracker.observe(events[1][1],0.2).tries,2)
        tracker.finish()
        tracker.begin(1)
        with self.assertRaises(ValueError):tracker.observe(events[0][1],1.1)

    def test_raw_tx_evidence_fail_closed(self):
        for operation in ("early","wrong","failure","timeout","eof","overlap"):
            tracker=r.TxEvidenceTracker()
            tracker.begin(0)
            submit=r.TxResult(5000,0,True,0)
            complete=r.TxResult(5000,1,True,1)
            with self.assertRaises(ValueError):
                if operation=="early":tracker.observe(complete,0.1)
                else:
                    tracker.observe(submit,0.1)
                    if operation=="wrong":tracker.observe(r.TxResult(5001,1,True,1),0.2)
                    elif operation=="failure":tracker.observe(r.TxResult(5000,1,False,15),0.2)
                    elif operation=="timeout":tracker.tick(2.1)
                    elif operation=="eof":tracker.finish()
                    else:tracker.begin(0.2)
            self.assertEqual(tracker.state,"failed")
        for values in ((0,0,1,0,0),(8192,0,1,0,0),(5000,2,1,0,0),(5000,0,0,0,0),(5000,0,1,1,0),(5000,1,1,1,1)):
            with self.assertRaises(ValueError):r.parse_tx_result(struct.pack("<HBBBB",*values))

if __name__=="__main__":unittest.main()
