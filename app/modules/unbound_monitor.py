"""Read-only, provisional Unbound 2.1.1.1 RAM adapter.

Addresses and structure offsets referenced from the public CFRU BPRE.ld and
include/pokemon.h. Exact-ROM literal presence and the species-name table were
checked locally. Party and opponent buffer identity, level, HP and in-battle
bit were checked against a real starter and tutorial double battle. IV/EV and
shiny semantics remain provisional. Never writes memory.
"""
from dataclasses import dataclass
from functools import lru_cache
import struct
from pathlib import Path
from modules.unbound_identity import verify_unbound

PLAYER_COUNT=0x02024029
PLAYER_PARTY=0x02024284
ENEMY_PARTY=0x0202402C
BATTLE_FLAGS=0x02022B4C
BATTLER_COUNT=0x02023BCC
MAIN_BATTLE_BYTE=0x03003529
BATTLE_OUTCOME=0x02023E8A
BATTLER_INDEXES=0x02023BCE
BATTLER_POSITIONS=0x02023BD6
BATTLE_MONS=0x02023BE4
ABSENT_BATTLERS=0x02023D70
BATTLE_MON_SIZE=88
SHINY_THRESHOLD=16
# Ordinary non-scripted single/double wild battle flag combinations.
# Unrecognized special battle types are excluded rather than assumed wild.
ORDINARY_WILD_FLAGS=frozenset((0,1,4,5))
NATURES=('Hardy','Lonely','Brave','Adamant','Naughty','Bold','Docile','Relaxed','Impish','Lax','Timid','Hasty','Serious','Jolly','Naive','Modest','Mild','Quiet','Bashful','Rash','Calm','Gentle','Sassy','Careful','Quirky')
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
    personality:int
    trainer_id:int
    @property
    def nature_name(self):
        return NATURES[self.pid_nature]

    @property
    def possible_shiny(self):
        # Exact ROM routine at 0x0804449C compares the XOR with 15,
        # returning true on <=15. A natural shiny is still to be observed.
        return self.shiny_xor<SHINY_THRESHOLD

    @property
    def perfect_ivs(self):
        return self.ivs==(31,)*6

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
    return Candidate(species,name,level,hp,maxhp,tuple((word>>i)&31 for i in range(0,30,5)),tuple(data[56:62]),pid%25,value,pid,ot)

def active_opponents(read, candidates, battlers):
    """Cross-check party records against the actual active battle structures.

    Return no verified list during initialization, absent slots or a mismatch.
    The opponent party buffer alone is insufficient, even inside a battle.
    """
    indexes=struct.unpack("<4H",read(BATTLER_INDEXES,8))
    positions=read(BATTLER_POSITIONS,4)
    absent=read(ABSENT_BATTLERS,1)[0]
    active=[]
    seen=set()
    for battler in range(battlers):
        pos=positions[battler]
        if pos not in range(4):
            return []
        if not pos&1 or absent&(1<<battler):
            continue
        slot=indexes[battler]
        if slot>=len(candidates) or slot in seen:
            return []
        mon=candidates[slot]
        if mon is None:
            return []
        raw=read(BATTLE_MONS+battler*BATTLE_MON_SIZE,BATTLE_MON_SIZE)
        species=struct.unpack_from("<H",raw,0)[0]
        iv_word=struct.unpack_from("<I",raw,20)[0]
        pid=struct.unpack_from("<I",raw,72)[0]
        ot=struct.unpack_from("<I",raw,84)[0]
        ivs=tuple((iv_word>>i)&31 for i in range(0,30,5))
        if (species,pid,ot,raw[42],ivs)!=(mon.species,mon.personality,mon.trainer_id,mon.level,mon.ivs):
            return []
        seen.add(slot)
        active.append(mon)
    return active

class SnapshotReader:
    """Per-session immutable record cache. All RAM reads and active battle
    cross-checks still occur on every call; only decoding identical bytes is
    skipped. A changed HP, PID, IV, or other byte is a new cache key."""
    def __init__(self,read,names):
        self.read=read
        self.names=names
        self._parse=lru_cache(maxsize=64)(lambda raw:parse_mon(raw,names))
    def snapshot(self):
        return snapshot(self.read,self.names,parse=self._parse)

def snapshot(read,names,*,parse=None):
    if parse is None:
        parse=lambda raw:parse_mon(raw,names)
    count=read(PLAYER_COUNT,1)[0]
    players=[]
    if 0<=count<=6:
        block=read(PLAYER_PARTY,count*MON_SIZE) if count else b""
        players=[parse(bytes(block[i*MON_SIZE:(i+1)*MON_SIZE])) for i in range(count)]
    # Flags, count and enemy RAM persist after the end of a real battle.
    # gMain.inBattle was observed set (0x02) in the tutorial double battle
    # and clear (0x00) once the game returned to the overworld.
    in_battle=bool(read(MAIN_BATTLE_BYTE,1)[0]&2)
    flags=int.from_bytes(read(BATTLE_FLAGS,4),"little") if in_battle else 0
    battlers=read(BATTLER_COUNT,1)[0] if in_battle else 0
    outcome=read(BATTLE_OUTCOME,1)[0] if in_battle else 0
    ready=in_battle and battlers in (2,4) and outcome==0
    candidates=[]
    if ready:
        foes=read(ENEMY_PARTY,6*MON_SIZE)
        candidates=[parse(bytes(foes[i*MON_SIZE:(i+1)*MON_SIZE])) for i in range(6)]
    active=active_opponents(read,candidates,battlers) if ready else []
    return {"party":players,"enemy_buffer":candidates,"active_opponents":active,"in_battle":in_battle,
            "battle_ready":ready,"battle_flags":flags,"battler_count":battlers,"battle_outcome":outcome,
            "ordinary_wild":bool(ready and flags in ORDINARY_WILD_FLAGS)}
