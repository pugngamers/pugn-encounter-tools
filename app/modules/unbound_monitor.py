"""Read-only, provisional Unbound 2.1.1.1 RAM adapter.

Addresses and structure offsets referenced from the public CFRU BPRE.ld and
include/pokemon.h. Exact-ROM literal presence and the species-name table were
checked locally; live RAM semantics remain experimental. Never writes memory.
"""
from dataclasses import dataclass
import struct
from pathlib import Path
from modules.unbound_identity import verify_unbound

PLAYER_COUNT=0x02024029
PLAYER_PARTY=0x02024284
ENEMY_PARTY=0x0202402C
BATTLE_FLAGS=0x02022B4C
BATTLER_COUNT=0x02023BCC
MON_SIZE=100
NAME_OFFSET=0x166A98C
NAME_STRIDE=11
SPECIES_COUNT=1294

def decode_name(raw):
    chars=[]
    for b in raw:
        if b==255:
            break
        if 0xBB<=b<=0xD4:
            chars.append(chr(65+b-0xBB))
        elif 0xD5<=b<=0xEE:
            chars.append(chr(97+b-0xD5))
        elif 0xA1<=b<=0xAA:
            chars.append(str(b-0xA1))
        else:
            chars.append({0:" ",0xAE:"-",0xAB:"!",0xAC:"?",0xAD:".",0xB5:"♂",0xB6:"♀",0xB8:",",0x1B:"é",0xB4:"’"}.get(b,"?"))
    return "".join(chars).strip()

class SpeciesNames:
    def __init__(self,path):
        verify_unbound(path)
        with Path(path).open("rb") as inp:
            inp.seek(NAME_OFFSET)
            self.table=inp.read(NAME_STRIDE*SPECIES_COUNT)
        if len(self.table)!=NAME_STRIDE*SPECIES_COUNT or self.name(1)!="Bulbasaur" or self.name(25)!="Pikachu":
            raise ValueError("Unbound species table does not match the expected build.")
    def name(self,index):
        if not 0<index<SPECIES_COUNT:
            return None
        offset=index*NAME_STRIDE
        return decode_name(self.table[offset:offset+NAME_STRIDE]) or None

@dataclass(frozen=True)
class Candidate:
    species:int
    name:str
    level:int
    hp:int
    max_hp:int
    ivs:tuple
    evs:tuple
    pid_nature:int
    shiny_xor:int
    @property
    def possible_shiny(self):
        # CFRU/Unbound 1/4096 convention, not an independently verified live result.
        return self.shiny_xor<16

def parse_mon(data,names):
    if len(data)!=MON_SIZE or data[19]&3!=2 or data[19]&4:
        return None
    species=struct.unpack_from("<H",data,32)[0]
    name=names.name(species)
    if not name or name in ("Egg","Bad Egg"):
        return None
    level=data[84]
    hp,maxhp=struct.unpack_from("<HH",data,86)
    if not 1<=level<=100 or not 1<=maxhp<=999 or hp>maxhp:
        return None
    word=struct.unpack_from("<I",data,72)[0]
    if word&(1<<30):
        return None
    pid,ot=struct.unpack_from("<II",data)
    value=(pid^(pid>>16)^ot^(ot>>16))&0xffff
    return Candidate(species,name,level,hp,maxhp,tuple((word>>i)&31 for i in range(0,30,5)),tuple(data[56:62]),pid%25,value)

def snapshot(read,names):
    count=read(PLAYER_COUNT,1)[0]
    players=[]
    if 0<=count<=6:
        block=read(PLAYER_PARTY,count*MON_SIZE) if count else b""
        players=[parse_mon(block[i*MON_SIZE:(i+1)*MON_SIZE],names) for i in range(count)]
    foes=read(ENEMY_PARTY,6*MON_SIZE)
    candidates=[parse_mon(foes[i*MON_SIZE:(i+1)*MON_SIZE],names) for i in range(6)]
    return {"party":players,"enemy_buffer":candidates,
            "battle_flags":int.from_bytes(read(BATTLE_FLAGS,4),"little"),
            "battler_count":read(BATTLER_COUNT,1)[0]}
