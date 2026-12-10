"""Stage one independently verified received PK3 into an empty FRLG PC slot.

Never write live emulator memory. The existing Celio restart transaction backs up
the profile and rejects any changed baseline. True exchanges replace an exact verified offer; copy imports preserve it.
"""
import itertools
import struct
import re
from turbo_common import flash_sections, collection_ids, _SECTION_SIZES
from verified_pk3 import decode_record

def _plan(before, offer=None):
    """Locate exact offer and destination before transmission; no writes."""
    _,sections=flash_sections(before)
    collection_ids(before)
    party=bytearray(sections[1])
    pc=bytearray(b"".join(sections[i] for i in range(5,14)))
    slot=next((i for i in range(420) if pc[4+i*80:4+(i+1)*80]==bytes(80)),None)
    if offer is not None:
        location,expected=offer
        if len(expected)!=80 or not expected[19]&2 or expected[19]&5:
            raise ValueError("Invalid offered record")
        if 121<=struct.unpack_from("<H",expected,34)[0]<=132:
            raise ValueError("Remove held mail before a True Trade")
        match=re.fullmatch(r"Box (\\d+) / (\\d+)",location)
        if match:
            box,pos=map(int,match.groups())
            if not 1<=box<=14 or not 1<=pos<=30:
                raise ValueError("Invalid box location")
            slot=(box-1)*30+pos-1
            start=4+slot*80
            actual=bytes(pc[start:start+80])
            if decode_record(actual)!=expected:
                raise ValueError("Offered PC slot changed")
        else:
            match=re.fullmatch(r"Party (\\d+)",location)
            count=party[0x34]
            if not match or not 1<=int(match.group(1))<=count<=6:
                raise ValueError("Invalid party offer")
            pos=int(match.group(1))-1
            start=0x38+pos*100
            if decode_record(bytes(party[start:start+80]))!=expected:
                raise ValueError("Offered party slot changed")
            # Avoid leaving no usable Pokemon; the incoming record goes to PC.
            usable=False
            for i in range(count):
                if i==pos:continue
                other=bytes(party[0x38+i*100:0x38+(i+1)*100])
                if other[19]&2 and not other[19]&5:
                    dec=decode_record(other)
                    if not (struct.unpack_from("<I",dec,72)[0]&(1<<30)) and struct.unpack_from("<H",other,86)[0]>0:
                        usable=True
            if not usable:
                raise ValueError("Keep another healthy party Pokemon before True Trade")
            party[start:0x38+(count-1)*100]=party[start+100:0x38+count*100]
            party[0x38+(count-1)*100:0x38+count*100]=bytes(100)
            struct.pack_into("<I",party,0x34,count-1)
    if slot is None:raise ValueError("No completely empty PC slot available")
    return party,pc,slot

def validate_destination(before,offer=None):
    _plan(before,offer)

def stage_pc_record(before, raw, offer=None):
    index, sections = flash_sections(before)
    _, old = collection_ids(before)
    if len(raw) not in (80,100) or raw[19]&5 or not raw[19]&2:
        raise ValueError("Expected a valid non-egg received Pokemon")
    core = raw[32:80]
    if not struct.unpack_from("<H",core)[0] or struct.unpack_from("<I",raw,72)[0] & (1<<30):
        raise ValueError("Invalid species or egg")
    if sum(struct.unpack("<24H",core))&0xffff != struct.unpack_from("<H",raw,28)[0]:
        raise ValueError("Received PK3 checksum mismatch")
    identity = raw[:8].hex()
    if old[identity]:
        raise ValueError("Received identity already exists in profile")
    pid,ot=struct.unpack_from("<II",raw)
    order=tuple(itertools.permutations(range(4)))[pid%24]
    shuffled=b"".join(core[i*12:i*12+12] for i in order)
    key=struct.pack("<I",pid^ot)*12
    encrypted=raw[:32]+bytes(a^b for a,b in zip(shuffled,key))
    if decode_record(encrypted)!=raw[:80]:
        raise ValueError("Record round trip failed")
    party,pc,slot=_plan(before,offer)
    pc[4+slot*80:4+(slot+1)*80]=encrypted
    changed=dict(sections)
    changed[1]=bytes(party)
    cursor=0
    for sid in range(5,14):
        size=_SECTION_SIZES[sid]
        changed[sid]=bytes(pc[cursor:cursor+size])
        cursor+=size
    # Find the exact active bank using the same validation rules as flash_sections.
    active=[]
    for base in (0,0xe000):
        matches=True
        seen=set()
        for n in range(14):
            sector=before[base+n*4096:base+(n+1)*4096]
            sid,checksum,sig,idx=struct.unpack_from("<HHII",sector,0xff4)
            if sid not in sections or sid in seen or idx!=index or sig!=0x08012025:
                matches=False;break
            payload=sector[:_SECTION_SIZES[sid]]
            total=sum(x[0] for x in struct.iter_unpack("<I",payload))&0xffffffff
            if payload!=sections[sid] or ((total>>16)+total)&0xffff!=checksum:
                matches=False;break
            seen.add(sid)
        if matches:active.append(base)
    if not active:raise ValueError("Cannot locate active flash bank")
    base=active[-1]
    other=0xe000 if base==0 else 0
    out=bytearray(before)
    new_index=(index+1)&0xffffffff
    for n in range(14):
        sector=bytearray(before[base+n*4096:base+(n+1)*4096])
        sid=struct.unpack_from("<H",sector,0xff4)[0]
        payload=changed[sid]
        sector[:len(payload)]=payload
        total=sum(x[0] for x in struct.iter_unpack("<I",payload))&0xffffffff
        struct.pack_into("<HHII",sector,0xff4,sid,((total>>16)+total)&0xffff,0x08012025,new_index)
        out[other+n*4096:other+(n+1)*4096]=sector
    after=bytes(out)
    actual_index,actual=flash_sections(after)
    _,new=collection_ids(after)
    expected=old.copy();expected[identity]+=1
    if offer is not None:
        sent=offer[1][:8].hex()
        if expected[sent]<1:raise ValueError("Offered identity missing")
        expected[sent]-=1
        if not expected[sent]:del expected[sent]
    if actual_index!=new_index or actual!=changed or new!=expected:
        raise ValueError("Staged save failed independent collection/section checks")
    return after,slot//30+1,slot%30+1
