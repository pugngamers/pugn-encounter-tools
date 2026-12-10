"""Stage one independently verified received PK3 into an empty FRLG PC slot.

Never write live emulator memory. The existing Celio restart transaction backs up
the profile and rejects any changed baseline. Source Pokemon are not removed.
"""
import itertools
import struct
from turbo_common import flash_sections, collection_ids, _SECTION_SIZES
from verified_pk3 import decode_record

def stage_pc_record(before, raw):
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
    pc=bytearray(b"".join(sections[i] for i in range(5,14)))
    # Require an entirely blank slot: do not overwrite even unusual old records.
    slot=next((i for i in range(420) if pc[4+i*80:4+(i+1)*80]==bytes(80)),None)
    if slot is None: raise ValueError("No completely empty PC slot available")
    pc[4+slot*80:4+(slot+1)*80]=encrypted
    changed=dict(sections)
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
    if actual_index!=new_index or actual!=changed or new!=expected:
        raise ValueError("Staged save failed independent collection/section checks")
    return after,slot//30+1,slot%30+1
