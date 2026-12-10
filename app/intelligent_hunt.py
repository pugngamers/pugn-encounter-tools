"""Local intelligent-hunt bridge. No GUI, network, or emulator dependencies."""
from pathlib import Path
import zlib

STATE_SIZE = 397312
MAX_WILD_ATTEMPTS = 4194304
MAX_WILD_HORIZON = 67108864
DEEP_STARTER_HORIZON = 2147483648
MAX_STARTER_HORIZON = 4294000000
FIRERED = 0x84EE4776
FIRERED_V10 = 0xDD88761C
LEAFGREEN = 0xDAFFECEC
STARTER_SPECIES = (1, 4, 7)
ROM_HUNT_MODES = {
    FIRERED: ("wild", "starter"),
    FIRERED_V10: ("starter",),
    LEAFGREEN: ("wild", "starter"),
}

def rom_hunt_modes(rom):
    """Exact English retail revision identities; unknown hacks fail closed."""
    return ROM_HUNT_MODES.get(crc32(rom), ()) if len(rom)==16*1024*1024 else ()
ENGINE_NAMES = {0x59FE2303: 'pugn_frame_bench.exe', 0x5A262303: 'pugn_frame_bench_0102.exe'}

def engine_name(source):
    if len(source)!=STATE_SIZE or int.from_bytes(source[:4], 'little')!=0x01000007:
        raise ValueError('Unsupported raw mGBA state format.')
    bios=int.from_bytes(source[4:8], 'little')
    if bios not in ENGINE_NAMES:
        raise ValueError(f'Unsupported BIOS identity {bios:08X}; no matching native engine bundled.')
    return ENGINE_NAMES[bios]
NATURES = ("Hardy","Lonely","Brave","Adamant","Naughty","Bold","Docile","Relaxed","Impish","Lax","Timid","Hasty","Serious","Jolly","Naive","Modest","Mild","Quiet","Bashful","Rash","Calm","Gentle","Sassy","Careful","Quirky","Any")

def crc32(data):
    return zlib.crc32(data) & 0xffffffff

def check_source(rom, source, mode):
    if mode not in rom_hunt_modes(rom):
        raise ValueError("This intelligent mode requires a supported clean English FireRed or LeafGreen ROM.")
    checksum=crc32(rom)
    if len(source) != STATE_SIZE or int.from_bytes(source[8:12], "little") != checksum:
        raise ValueError("The current emulator does not provide a compatible raw state.")
    engine_name(source)
    return checksum

def integer(value, low, high, name):
    try:
        n = int(value)
    except (TypeError, ValueError):
        raise ValueError(f"{name} must be a whole number.") from None
    if not low <= n <= high:
        raise ValueError(f"{name} must be {low}–{high}.")
    return n

def ivs(value):
    parts = value.split(",")
    if len(parts) != 6:
        raise ValueError("Supply six IVs in HP,Atk,Def,SpA,SpD,Spe order.")
    return tuple(integer(p.strip(), 0, 31, "IV") for p in parts)

def command(engine, rom, source, output, mode, nature="25", minimum="0,0,0,0,0,0",
            maximum="31,31,31,31,31,31", horizon="65536", attempts="8192",
            species="0", axis="0", workers="0", balanced=True, replay="", min_total="0", gender="0", gender_ratio="255", ability_slot="2", shiny_only="1", direct=False, excluded_pids=()):
    if mode not in ("wild","starter"):
        raise ValueError("Only validated starter and wild modes are available.")
    lo, hi = ivs(minimum), ivs(maximum)
    if any(a>b for a,b in zip(lo,hi)):
        raise ValueError("An IV minimum exceeds its maximum.")
    n = integer(nature,0,25,"Nature")
    h = integer(horizon,1024 if mode=="wild" else 257,MAX_WILD_HORIZON if mode=="wild" else MAX_STARTER_HORIZON,"Horizon")
    args = [str(engine),"--rom",str(rom),"--state",str(source),"--target-output-dir",str(output)]
    prefix = "--wild-" if mode=="wild" else "--target-"
    total=integer(min_total,0,186,"Minimum total IVs")
    if total>sum(hi):raise ValueError("Minimum total IVs exceeds maximum spread.")
    g=integer(gender,0,3,"Gender");slot=integer(ability_slot,0,2,"Ability slot")
    sp=integer(species,0,411,"Species")
    if mode=="starter" and sp not in (0,*STARTER_SPECIES):
        raise ValueError("Choose Bulbasaur, Charmander, Squirtle or Any for a starter hunt.")
    if (g or slot!=2) and (mode!="wild" or not sp):raise ValueError("Gender and ability filters require a specific wild species.")
    args += ["--"+mode+"-probe",prefix+"shiny-only",str(integer(shiny_only,0,1,"Shiny requirement")),prefix+"min-total",str(total),prefix+"nature",str(n),prefix+"min-ivs",",".join(map(str,lo)),
             prefix+"max-ivs",",".join(map(str,hi)),prefix+"horizon",str(h)]
    if direct:
        if str(shiny_only)!="1" or (mode=="wild" and replay.strip()):raise ValueError("Direct RNG requires Shiny ON and no fixed wild replay.")
        args.append("--"+mode+"-direct")
    excluded=sorted(set(integer(str(pid),0,0xffffffff,"Excluded PID") for pid in excluded_pids))
    if excluded:
        if not direct or mode!="wild" or len(excluded)>426:raise ValueError("PID exclusions require Direct RNG wild search and at most 426 records.")
        args += ["--wild-exclude-pids",",".join(map(str,excluded))]
    if mode=="starter" and sp:args += ["--target-species",str(sp)]
    if mode=="wild":
        args += ["--wild-attempts",str(integer(attempts,2,MAX_WILD_ATTEMPTS,"Attempts")),
                 "--wild-species",str(integer(species,0,411,"Species")),
                 "--wild-axis",str(integer(axis,0,1,"Movement axis")),
                 "--wild-workers",str(integer(workers,0,24,"Worker cap")),
                 "--wild-gender",str(g),"--wild-gender-ratio",str(integer(gender_ratio,0,255,"Gender ratio")),"--wild-ability-slot",str(slot)]
        if balanced: args += ["--wild-balanced"]
        if replay.strip(): args += ["--wild-replay-delay",str(integer(replay,0,h,"Replay delay"))]
    return args

def verify_result(source, rom_crc, output, mode, args):
    output = Path(output)
    report = {}
    for line in (output/"verification.txt").read_text(encoding="utf-8").splitlines():
        key, sep, value = line.partition("=")
        if not sep or key in report:
            raise ValueError("Invalid verification report.")
        report[key] = value
    data = (output/"verified-target.ss0").read_bytes()
    if (len(data)!=STATE_SIZE or data[:12]!=source[:12] or report.get("mode")!=mode
        or int(report["rom_crc32"],16)!=rom_crc or int(report["source_crc32"],16)!=crc32(source)
        or int(report["target_crc32"],16)!=crc32(data)
        or any(report.get(k)!="1" for k in ("exact_profile","verified_reload"))):
        raise ValueError("Target report or checkpoint integrity check failed.")
    def opt(name):
        return args[args.index(name)+1]
    prefix = "--wild-" if mode=="wild" else "--target-"
    nature = integer(report["nature"],0,24,"Reported nature")
    wanted = int(opt(prefix+"nature"))
    if wanted!=25 and nature!=wanted:
        raise ValueError("Target nature does not match.")
    species = integer(report["species"],1,411,"Reported species")
    total = integer(report["iv_total"],0,186,"Reported IV total")
    lo, hi = ivs(opt(prefix+"min-ivs")), ivs(opt(prefix+"max-ivs"))
    if not max(sum(lo),int(opt(prefix+"min-total")))<=total<=sum(hi):
        raise ValueError("Target IV total is outside profile.")
    if mode=="wild":
        if "--wild-exclude-pids" in args and int(report["pid"],16) in {int(v) for v in opt("--wild-exclude-pids").split(",")}:
            raise ValueError("Target PID is already in the approved collection.")
        if report.get("acquisition","natural") != ("direct_rng" if "--wild-direct" in args else "natural"):
            raise ValueError("Acquisition method does not match the requested mode.")
        if int(opt("--wild-gender")) and int(report["gender"])!=int(opt("--wild-gender")):
            raise ValueError("Target gender does not match.")
        if int(opt("--wild-ability-slot"))!=2 and int(report["ability_slot"])!=int(opt("--wild-ability-slot")):
            raise ValueError("Target ability does not match.")
        if int(opt("--wild-species")) not in (0,species):
            raise ValueError("Target species does not match.")
        values = tuple(integer(report[f"iv{i}"],0,31,"Reported IV") for i in range(6))
        if sum(values)!=total or any(not a<=v<=b for a,v,b in zip(lo,values,hi)):
            raise ValueError("Target individual IVs do not match.")
    elif species not in STARTER_SPECIES:
        raise ValueError("Unexpected starter species.")
    if mode=="starter":
        if report.get("acquisition","natural") != ("direct_rng" if "--starter-direct" in args else "natural"):
            raise ValueError("Acquisition method does not match the requested mode.")
        if "--target-species" in args and int(opt("--target-species")) not in (0,species):
            raise ValueError("Verified starter does not match the chosen species.")
        values=tuple(integer(report[f"iv{i}"],0,31,"Reported IV") for i in range(6))
        if sum(values)!=total or any(not a<=v<=b for a,v,b in zip(lo,values,hi)):
            raise ValueError("Starter individual IVs do not match.")
    if report.get("shiny") not in ("0","1"):raise ValueError("Missing or invalid shiny status.")
    report_identity(report,require_shiny=bool(int(opt(prefix+"shiny-only"))))
    return data,report


def verify_pkhex(helper, output, report):
    """Fail closed when the independent checker disagrees or is unavailable."""
    import json, subprocess
    helper=Path(helper).resolve()
    mode=report.get("mode","starter")
    if mode not in ("starter","wild"):raise ValueError("Unsupported verification mode.")
    record=Path(output).resolve()/f"verified-{mode}.pk3"
    if not helper.is_file() or not record.is_file():raise ValueError("PKHeX verifier or Pokémon record missing.")
    try:
        r=subprocess.run([str(helper),str(record)],capture_output=True,text=True,encoding="utf-8",timeout=25,
                         creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        if r.returncode:raise ValueError("PKHeX legality check did not pass.")
        obj=json.loads(r.stdout)
        ot=int(report["ot"],16)
        if (obj.get("checksumValid") is not True or obj.get("parsed") is not True or obj.get("legal") is not True
            or obj.get("speciesInternal",obj["species"])!=int(report["species"])
            or ("ability_slot" in report and obj.get("abilitySlot")!=int(report["ability_slot"]))
            or ("level" in report and obj.get("level")!=int(report["level"])) or obj["pid"]!=int(report["pid"],16)
            or obj["tid"]!=(ot&65535) or obj["sid"]!=(ot>>16)
            or obj["shiny"] is not (report["shiny"]=="1") or obj["nature"]!=int(report["nature"])
            or obj["ivs"]!=[int(report[f"iv{i}"]) for i in range(6)]):
            raise ValueError("PKHeX and native identity/IV reports disagree.")
        return obj
    except (subprocess.SubprocessError, KeyError, TypeError, UnicodeError, AttributeError) as exc:
        raise ValueError("Independent PKHeX verification failed.") from exc


def report_identity(report,require_shiny=True):
    pid=int(report["pid"],16);ot=int(report["ot"],16)
    if not 0<=pid<=0xffffffff or not 0<=ot<=0xffffffff:
        raise ValueError("Invalid identity in target report.")
    shiny=((pid&65535)^(pid>>16)^(ot&65535)^(ot>>16))<8
    if "shiny" in report and report["shiny"]!=str(int(shiny)):
        raise ValueError("Shiny status does not match PID/OT.")
    if require_shiny and not shiny:raise ValueError("Target is not shiny.")
    return (pid.to_bytes(4,"little")+ot.to_bytes(4,"little")).hex()


class HuntQueue:
    """Per-profile durable ordered jobs. Caller owns the existing profile lock."""
    def __init__(self,profile):
        self.profile=Path(profile)
        self.path=self.profile/"intelligent-queue.json"

    def read(self):
        import json,re
        if not self.path.exists():return []
        data=json.loads(self.path.read_text(encoding="utf-8"))
        if not isinstance(data,dict) or data.get("schema")!=1 or not isinstance(data.get("jobs"),list):
            raise ValueError("Invalid queue journal; preserve it for recovery.")
        jobs=data["jobs"]
        if len(jobs)>60:raise ValueError("Queue exceeds 60 jobs.")
        seen=set()
        for j in jobs:
            if (not isinstance(j,dict) or not isinstance(j.get("id"),str)
                or not re.fullmatch(r"[0-9a-f]{32}",j["id"]) or j["id"] in seen
                or j.get("state") not in ("pending","running","interrupted","done")
                or not isinstance(j.get("preset"),dict)):
                raise ValueError("Invalid queue job; preserve journal.")
            seen.add(j["id"])
        if sum(j["state"]=="running" for j in jobs)>1:raise ValueError("Multiple running queue jobs.")
        return jobs

    def write(self,jobs):
        from turbo_common import atomic_json
        atomic_json(self.path,{"schema":1,"jobs":jobs})

    def add(self,preset):
        self.add_many([preset])

    def add_many(self,presets):
        """Validate every entry before the single atomic queue write."""
        import uuid
        jobs=self.read();new=[]
        for preset in presets:
            if preset.get("mode")!="wild" or not preset.get("auto_catch") or str(preset.get("replay","")).strip():
                raise ValueError("Queue requires automatic wild catching and no fixed replay delay.")
            count=integer(preset.get("repeat","1"),1,10,"Captures")
            for _ in range(count):
                new.append({"id":uuid.uuid4().hex,"state":"pending","preset":{**preset,"repeat":"1"},"detail":""})
        if len(jobs)+len(new)>60:raise ValueError("Queue limit: 60 jobs. Remove completed entries first.")
        self.write(jobs+new)
        return [j["id"] for j in new]

    def next(self):
        return next((j for j in self.read() if j["state"]!="done"),None)

    def begin(self,job_id,folder,route_order=None):
        jobs=self.read()
        if any(j["state"] in ("running","interrupted") for j in jobs):
            raise ValueError("Review interrupted or running jobs before continuing.")
        if route_order is None:
            head=next((j for j in jobs if j["state"]!="done"),None)
        else:
            order=set(route_order)
            head=next((j for j in jobs if j["state"]=="pending" and j["id"] in order),None)
        if not head or head["id"]!=job_id or head["state"]!="pending":
            raise ValueError("Queue changed or is interrupted; review it first.")
        folder=Path(folder).resolve()
        if folder.parent!=(self.profile/"intelligent_hunts").resolve() or not folder.name.startswith("hunt-"):
            raise ValueError("Invalid queue evidence directory.")
        head.update(state="running",folder=folder.name,detail="Search started")
        self.write(jobs)

    def transition(self,job_id,state,detail=""):
        jobs=self.read()
        j=next((j for j in jobs if j["id"]==job_id),None)
        if not j or j["state"]!="running":raise ValueError("No matching running queue job.")
        if state not in ("done","interrupted","pending"):raise ValueError("Invalid queue transition.")
        j.update(state=state,detail=str(detail)[:400])
        self.write(jobs)

    def recover(self):
        """Reconcile exact saved evidence only; never write or restore game data."""
        import json
        from turbo_common import verify_collection
        j=next((j for j in self.read() if j["state"]=="running"),None)
        if j is None:return self.next()
        try:
            name=j.get("folder","")
            if not isinstance(name,str) or Path(name).name!=name or not name.startswith("hunt-"):
                raise ValueError("Invalid evidence folder.")
            folder=self.profile/"intelligent_hunts"/name
            if folder.is_symlink():raise ValueError("Redirected evidence directory.")
            record=json.loads((folder/"capture.json").read_text(encoding="utf-8"))
            if record["status"]!="VERIFIED_CAUGHT_AND_SAVED":raise ValueError("No durable verified capture.")
            latest=(self.profile/"current_save.sav").read_bytes()
            if latest!=(folder/"caught.sav").read_bytes():raise ValueError("Current save differs from recorded capture.")
            verify_collection((folder/"source.sav").read_bytes(),latest,record["identity"])
        except (OSError,ValueError,KeyError,TypeError) as e:
            self.transition(j["id"],"interrupted",f"Review current save before retry: {e}")
        else:
            self.transition(j["id"],"done","Recovered verified save evidence")
        return self.next()

    def retry(self,job_id):
        jobs=self.read()
        head=next((j for j in jobs if j["id"]==job_id),None)
        if any(j["state"]=="running" for j in jobs) or not head or head["state"]!="interrupted":
            raise ValueError("Only an interrupted job can be retried when no job is running.")
        head.update(state="pending",detail="Explicit retry from current game state")
        head.pop("folder",None)
        self.write(jobs)

    def remove(self,job_id):
        jobs=self.read()
        j=next((j for j in jobs if j["id"]==job_id),None)
        if not j or j["state"]=="running":raise ValueError("Cannot remove running job.")
        self.write([x for x in jobs if x["id"]!=job_id])

    def clear_done(self):
        self.write([j for j in self.read() if j["state"]!="done"])


# Gen III search presets, not modern-generation movesets or tier rankings.
# Curated roles are defaults; unlisted species use their local base stats and
# evolution metadata. No new game data or external downloads are required.
_COMPETITIVE_ROLES={
    3:("Special offense","Modest","Chlorophyll"),
    6:("Special speed","Timid","Blaze"),
    9:("Physical bulk","Bold","Torrent"),
    12:("Special speed","Timid","Compound Eyes"),
    15:("Physical speed","Jolly","Swarm"),
    18:("Physical speed","Jolly","Keen Eye"),
    26:("Special speed","Timid","Static"),
    28:("Physical offense","Adamant","Sand Veil"),
    31:("Mixed offense","Naughty","Poison Point"),
    34:("Mixed offense","Naughty","Poison Point"),
    36:("Special bulk","Calm",""),
    38:("Special speed","Timid","Flash Fire"),
    45:("Special offense","Modest","Chlorophyll"),
    51:("Physical speed","Jolly","Arena Trap"),
    53:("Physical speed","Jolly","Limber"),
    59:("Physical offense","Adamant","Intimidate"),
    62:("Physical offense","Adamant","Water Absorb"),
    65:("Special speed","Timid","Synchronize"),
    68:("Physical offense","Adamant","Guts"),
    71:("Mixed offense","Rash","Chlorophyll"),
    73:("Special bulk","Calm","Clear Body"),
    76:("Physical offense","Adamant","Rock Head"),
    78:("Physical speed","Jolly","Flash Fire"),
    80:("Physical bulk","Bold","Own Tempo"),
    82:("Special offense","Modest","Magnet Pull"),
    85:("Physical speed","Jolly","Early Bird"),
    91:("Physical bulk","Relaxed","Shell Armor"),
    94:("Special speed","Timid","Levitate"),
    95:("Physical bulk","Impish","Rock Head"),
    103:("Mixed offense","Quiet","Chlorophyll"),
    105:("Physical offense","Adamant","Rock Head"),
    106:("Physical offense","Adamant","Limber"),
    107:("Physical offense","Adamant","Keen Eye"),
    110:("Physical bulk","Bold","Levitate"),
    112:("Physical offense","Adamant","Rock Head"),
    113:("Special bulk","Bold","Natural Cure"),
    115:("Physical offense","Adamant","Early Bird"),
    121:("Special speed","Timid","Natural Cure"),
    123:("Physical speed","Jolly","Swarm"),
    127:("Physical offense","Adamant","Hyper Cutter"),
    128:("Physical speed","Jolly","Intimidate"),
    130:("Physical offense","Adamant","Intimidate"),
    131:("Special bulk","Calm","Water Absorb"),
    132:("Physical bulk","Bold","Limber"),
    134:("Special bulk","Bold","Water Absorb"),
    135:("Special speed","Timid","Volt Absorb"),
    136:("Mixed offense","Lonely","Flash Fire"),
    142:("Physical speed","Jolly","Rock Head"),
    143:("Physical offense","Careful","Thick Fat"),
    149:("Mixed offense","Rash","Inner Focus"),
    150:("Special speed","Timid","Pressure"),
    151:("Mixed offense","Naive","Synchronize"),
    169:("Physical speed","Jolly","Inner Focus"),
    171:("Special bulk","Calm","Volt Absorb"),
    181:("Special offense","Modest","Static"),
    184:("Physical offense","Adamant","Huge Power"),
    196:("Special speed","Timid","Synchronize"),
    197:("Special bulk","Careful","Synchronize"),
    202:("Physical bulk","Bold","Shadow Tag"),
    205:("Physical bulk","Relaxed","Sturdy"),
    208:("Physical bulk","Impish","Rock Head"),
    212:("Physical offense","Adamant","Swarm"),
    214:("Physical offense","Adamant","Guts"),
    230:("Special offense","Modest","Swift Swim"),
    242:("Special bulk","Bold","Natural Cure"),
    248:("Physical offense","Adamant","Sand Stream"),
    254:("Special speed","Timid","Overgrow"),
    257:("Mixed offense","Rash","Blaze"),
    260:("Mixed offense","Relaxed","Torrent"),
    277:("Physical speed","Jolly","Guts"),
    282:("Special offense","Modest","Trace"),
    286:("Physical offense","Adamant","Effect Spore"),
    289:("Physical offense","Adamant","Truant"),
    292:("Physical offense","Adamant","Wonder Guard"),
    297:("Physical offense","Adamant","Guts"),
    306:("Physical offense","Adamant","Rock Head"),
    308:("Physical speed","Jolly","Pure Power"),
    310:("Special speed","Timid","Static"),
    319:("Mixed offense","Rash","Rough Skin"),
    321:("Special bulk","Calm","Water Veil"),
    324:("Physical bulk","Bold","White Smoke"),
    330:("Physical speed","Jolly","Levitate"),
    334:("Physical bulk","Careful","Natural Cure"),
    344:("Physical bulk","Relaxed","Levitate"),
    350:("Special bulk","Bold","Marvel Scale"),
    354:("Physical offense","Adamant","Insomnia"),
    356:("Physical bulk","Careful","Pressure"),
    359:("Physical offense","Adamant","Pressure"),
    365:("Special bulk","Calm","Thick Fat"),
    373:("Mixed offense","Naive","Intimidate"),
    376:("Physical offense","Adamant","Clear Body"),
    384:("Mixed offense","Naive","Air Lock"),
}
# HP, Attack, Defense, Sp. Attack, Sp. Defense, Speed.
# Floor is deliberately permissive in unused stats; all maxima stay 31.
_ROLE_PRIORITIES={
    "Physical speed":(1,2,1,0,1,2),
    "Physical offense":(1,2,1,0,1,1),
    "Special speed":(1,0,1,2,1,2),
    "Special offense":(1,0,1,2,1,1),
    "Physical bulk":(2,1,2,1,1,0),
    "Special bulk":(2,0,1,1,2,0),
    "Mixed offense":(1,2,1,2,1,1),
}
def competitive_preset(species,by_index=None,role="Recommended",quality="Balanced"):
    """Editable Gen III suggestions using local species metadata."""
    if species is None:raise ValueError("Select a specific Pokémon first.")
    if quality not in ("Relaxed","Balanced","Strict"):raise ValueError("Unknown preset quality.")
    by_index=by_index or {}
    # Most unevolved captures are intended for their final evolved form.
    # Branches stay on the selected form unless explicitly chosen by the user.
    target=species;seen=set()
    while target.index not in seen:
        seen.add(target.index)
        ev=getattr(target,"evolutions",())
        if len(ev)!=1:break
        nxt=by_index.get(ev[0].target_species_index)
        if nxt is None or nxt.index in seen:break
        target=nxt
    curated=_COMPETITIVE_ROLES.get(target.national_dex_number)
    st=target.base_stats
    if curated:
        recommended,nature,preferred=curated
    else:
        attack,spatk,speed=st.attack,st.special_attack,st.speed
        if st.hp+max(st.defence,st.special_defence)>=190 and max(attack,spatk)<100:
            recommended="Physical bulk" if st.defence>=st.special_defence else "Special bulk"
            nature="Bold" if recommended=="Physical bulk" else "Calm"
        elif abs(attack-spatk)<=10 and min(attack,spatk)>=75:
            recommended,nature="Mixed offense","Naive" if speed>=90 else "Rash"
        elif attack>=spatk:
            recommended="Physical speed" if speed>=90 else "Physical offense"
            nature="Jolly" if speed>=90 else "Adamant"
        else:
            recommended="Special speed" if speed>=90 else "Special offense"
            nature="Timid" if speed>=90 else "Modest"
        preferred=""
    if role!="Recommended":
        if role not in _ROLE_PRIORITIES:raise ValueError("Unknown competitive role.")
        recommended=role
        nature={"Physical speed":"Jolly","Physical offense":"Adamant","Special speed":"Timid",
                "Special offense":"Modest","Physical bulk":"Impish","Special bulk":"Calm","Mixed offense":"Naive"}[role]
        preferred=""
    floors={"Relaxed":(0,15,22),"Balanced":(0,20,27),"Strict":(0,25,31)}[quality]
    lo=tuple(floors[p] for p in _ROLE_PRIORITIES[recommended])
    abilities=tuple(a.name for a in species.abilities)
    ability=next((a for a in abilities if a.casefold()==preferred.casefold()),"Any")
    return {"nature":nature,"minimum":",".join(map(str,lo)),"maximum":"31,31,31,31,31,31",
            "min_total":"0","ability":ability,"gender":"Any",
            "role":recommended,"target":target.name,"source":"curated" if curated and role=="Recommended" else "heuristic"}

def save_species_preset(path,species,fields):
    import json
    from turbo_common import atomic_json
    path=Path(path)
    data=json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    if not isinstance(data,dict):raise ValueError("Invalid custom preset file.")
    fields=validate_species_preset(species,fields)
    data[str(species.national_dex_number)]=fields
    atomic_json(path,data)

def load_species_preset(path,species):
    import json
    path=Path(path)
    if not path.exists():return None
    data=json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data,dict):raise ValueError("Invalid custom preset file.")
    fields=data.get(str(species.national_dex_number))
    return validate_species_preset(species,fields) if fields is not None else None

def validate_species_preset(species,fields):
    keys=("nature","minimum","maximum","min_total","ability","gender")
    result={k:str(fields[k]) for k in keys}
    lo,hi=ivs(result["minimum"]),ivs(result["maximum"])
    if any(a>b for a,b in zip(lo,hi)) or integer(result["min_total"],0,186,"Minimum total")>sum(hi):
        raise ValueError("Invalid IV profile.")
    if result["nature"] not in NATURES or result["gender"] not in ("Any","Male","Female","Genderless"):
        raise ValueError("Invalid nature or gender.")
    if result["ability"] not in ("Any",*(a.name for a in species.abilities)):
        raise ValueError("Saved ability is unavailable on this species.")
    return result


class CompetitiveTeam:
    """Six independently editable acquisition slots, saved in the active profile."""
    def __init__(self,profile):
        self.path=Path(profile)/"competitive-team.json"

    def read(self):
        import json
        if not self.path.exists():return [None]*6
        data=json.loads(self.path.read_text(encoding="utf-8"))
        if not isinstance(data,dict) or data.get("schema")!=1 or not isinstance(data.get("slots"),list) or len(data["slots"])!=6:
            raise ValueError("Invalid team file; preserve it for recovery.")
        slots=data["slots"]
        for p in slots:
            if p is not None and (not isinstance(p,dict) or not p.get("species") or p.get("species")=="Any"):
                raise ValueError("Invalid team slot.")
        return slots

    def set(self,index,preset):
        from turbo_common import atomic_json
        index=integer(index,0,5,"Team slot")
        slots=self.read()
        if preset is not None:
            if not preset.get("species") or preset["species"]=="Any":raise ValueError("Choose a specific Pokémon.")
            if preset.get("mode")!="wild" or str(preset.get("replay","")).strip():raise ValueError("Team acquisition requires wild mode without fixed replay delay.")
            preset={**preset,"auto_catch":True,"repeat":"1"}
        slots[index]=preset
        atomic_json(self.path,{"schema":1,"slots":slots})

    def enqueue(self,queue,validate):
        slots=self.read()
        if any(p is None for p in slots):raise ValueError("Fill all six team slots before queuing the team.")
        presets=[validate(p.copy()) for p in slots]
        queue.add_many(presets)


def route_queue_rows(jobs,available_names):
    """Classify without mutating saved queue; None means encounter data unavailable."""
    available=None if available_names is None else {n.casefold() for n in available_names}
    rows=[]
    for job in jobs:
        state=job["state"]
        name=str(job["preset"].get("species","Any"))
        if state=="pending":
            if available is None:label="Route unknown"
            elif not available or (name.casefold()!="any" and name.casefold() not in available):label="Skip — other route"
            elif job.get("detail","").startswith("Search limit:"):label="Ready — prior limit"
            else:label="Ready"
        else:label={"running":"Hunting / saving","interrupted":"Needs review","done":"Caught & saved"}[state]
        rows.append((job,label))
    return rows

def direct_route_eligible(preset):
    """No filter conversion: only existing single shiny wild capture jobs."""
    return (preset.get("mode")=="wild" and preset.get("shiny_only")=="1"
            and preset.get("auto_catch") is True and preset.get("repeat")=="1"
            and not str(preset.get("replay","")).strip()
            and str(preset.get("species","")).strip().casefold() not in ("","any","0"))

def route_run_order(jobs,available_names,direct=False):
    if available_names is None:raise ValueError("Current route data unavailable; cannot start a route queue.")
    if any(j["state"] in ("running","interrupted") for j in jobs):
        raise ValueError("Review interrupted or running entries before starting a new queue.")
    return [j["id"] for j,label in route_queue_rows(jobs,available_names) if label.startswith("Ready") and (not direct or direct_route_eligible(j["preset"]))]

def route_sweep_presets(species,by_index,existing,quality="Balanced",shiny=False,horizon="1048576",attempts="8192",custom=None):
    """One new job per land species not already pending; preserve user builds."""
    integer(horizon,1024,MAX_WILD_HORIZON,"Horizon")
    integer(attempts,2,MAX_WILD_ATTEMPTS,"Attempts")
    already={str(j["preset"].get("species","")).casefold() for j in existing if j["state"]!="done"}
    rows=[]
    for sp in sorted(species,key=lambda s:s.name.casefold()):
        if sp.name.casefold() in already:continue
        p=competitive_preset(sp,by_index,quality=quality)
        if custom:
            saved=custom(sp)
            if saved is not None:p.update(validate_species_preset(sp,saved))
        fields=validate_species_preset(sp,p)
        rows.append({**fields,"mode":"wild","species":sp.name,"shiny_only":"1" if shiny else "0",
                     "axis":"0","horizon":str(horizon),"attempts":str(attempts),"workers":"0",
                     "replay":"","balanced":True,"auto_catch":True,"repeat":"1"})
        already.add(sp.name.casefold())
    return rows

def search_exhausted(summary,returncode,direct=False):
    """Only explicit successful no-match summaries can be deferred."""
    if direct:
        return returncode==0 and summary.split()[:2] in (["WILD_TARGET_SUMMARY","status=NO_DIRECT_MATCH"],["WILD_TARGET_SUMMARY","status=NO_MATHEMATICAL_PROFILE_MATCH"])
    return returncode==0 and summary.split()[:2] in [
        ["WILD_TARGET_SUMMARY","status=NO_TARGET_IN_SEARCH"],
        ["WILD_TARGET_SUMMARY","status=ATTEMPT_LIMIT"],
        ["WILD_TARGET_SUMMARY","status=NO_MATHEMATICAL_PROFILE_MATCH"]]
