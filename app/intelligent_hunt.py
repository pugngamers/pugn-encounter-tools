"""Local intelligent-hunt bridge. No GUI, network, or emulator dependencies."""
from pathlib import Path
import zlib

STATE_SIZE = 397312
MAX_WILD_ATTEMPTS = 4194304
MAX_WILD_HORIZON = 67108864
FIRERED = 0x84EE4776
FIRERED_V10 = 0xDD88761C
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
    allowed = (FIRERED, FIRERED_V10) if mode == "starter" else (FIRERED,)
    if mode not in ("starter", "wild") or len(rom) != 16*1024*1024 or crc32(rom) not in allowed:
        raise ValueError("This intelligent mode requires a supported clean English FireRed ROM.")
    if len(source) != STATE_SIZE or int.from_bytes(source[8:12], "little") != crc32(rom):
        raise ValueError("The current emulator does not provide a compatible raw state.")
    engine_name(source)
    return crc32(rom)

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
            species="0", axis="0", workers="0", balanced=True, replay="", min_total="0", gender="0", gender_ratio="255", ability_slot="2", shiny_only="1"):
    if mode not in ("wild","starter"):
        raise ValueError("Only validated starter and wild modes are available.")
    lo, hi = ivs(minimum), ivs(maximum)
    if any(a>b for a,b in zip(lo,hi)):
        raise ValueError("An IV minimum exceeds its maximum.")
    n = integer(nature,0,25,"Nature")
    h = integer(horizon,1024 if mode=="wild" else 257,MAX_WILD_HORIZON if mode=="wild" else 262144,"Horizon")
    args = [str(engine),"--rom",str(rom),"--state",str(source),"--target-output-dir",str(output)]
    prefix = "--wild-" if mode=="wild" else "--target-"
    total=integer(min_total,0,186,"Minimum total IVs")
    if total>sum(hi):raise ValueError("Minimum total IVs exceeds maximum spread.")
    g=integer(gender,0,3,"Gender");slot=integer(ability_slot,0,2,"Ability slot")
    sp=integer(species,0,411,"Species")
    if (g or slot!=2) and (mode!="wild" or not sp):raise ValueError("Gender and ability filters require a specific wild species.")
    args += ["--"+mode+"-probe",prefix+"shiny-only",str(integer(shiny_only,0,1,"Shiny requirement")),prefix+"min-total",str(total),prefix+"nature",str(n),prefix+"min-ivs",",".join(map(str,lo)),
             prefix+"max-ivs",",".join(map(str,hi)),prefix+"horizon",str(h)]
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
        if int(opt("--wild-gender")) and int(report["gender"])!=int(opt("--wild-gender")):
            raise ValueError("Target gender does not match.")
        if int(opt("--wild-ability-slot"))!=2 and int(report["ability_slot"])!=int(opt("--wild-ability-slot")):
            raise ValueError("Target ability does not match.")
        if int(opt("--wild-species")) not in (0,species):
            raise ValueError("Target species does not match.")
        values = tuple(integer(report[f"iv{i}"],0,31,"Reported IV") for i in range(6))
        if sum(values)!=total or any(not a<=v<=b for a,v,b in zip(lo,values,hi)):
            raise ValueError("Target individual IVs do not match.")
    elif species not in (1,4,7):
        raise ValueError("Unexpected starter species.")
    if mode=="starter":
        values=tuple(integer(report[f"iv{i}"],0,31,"Reported IV") for i in range(6))
        if sum(values)!=total or any(not a<=v<=b for a,v,b in zip(lo,values,hi)):
            raise ValueError("Starter individual IVs do not match.")
    if report.get("shiny") not in ("0","1"):raise ValueError("Missing or invalid shiny status.")
    report_identity(report,require_shiny=bool(int(opt(prefix+"shiny-only"))))
    return data,report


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
        import uuid
        if preset.get("mode")!="wild" or not preset.get("auto_catch") or str(preset.get("replay","")).strip():
            raise ValueError("Queue requires automatic wild catching and no fixed replay delay.")
        count=integer(preset.get("repeat","1"),1,10,"Captures")
        jobs=self.read()
        if len(jobs)+count>60:raise ValueError("Queue limit: 60 jobs. Remove completed entries first.")
        for _ in range(count):
            jobs.append({"id":uuid.uuid4().hex,"state":"pending","preset":{**preset,"repeat":"1"},"detail":""})
        self.write(jobs)

    def next(self):
        return next((j for j in self.read() if j["state"]!="done"),None)

    def begin(self,job_id,folder):
        jobs=self.read()
        head=next((j for j in jobs if j["state"]!="done"),None)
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
        if state not in ("done","interrupted"):raise ValueError("Invalid queue transition.")
        j.update(state=state,detail=str(detail)[:400])
        self.write(jobs)

    def recover(self):
        """Reconcile exact saved evidence only; never write or restore game data."""
        import json
        from turbo_common import verify_collection
        j=self.next()
        if not j or j["state"]!="running":return j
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
        head=next((j for j in jobs if j["state"]!="done"),None)
        if not head or head["id"]!=job_id or head["state"]!="interrupted":
            raise ValueError("Only the interrupted first job can be retried.")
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
