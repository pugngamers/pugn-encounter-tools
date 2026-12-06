"""Local installed-mGBA core benchmark, no profile/save/state access.
Run with the Python environment that currently launches PokéBot.
The ROM is copied to a disposable directory; no user ROM is distributed.
"""
import argparse
import concurrent.futures
import hashlib
import json
import multiprocessing
from pathlib import Path
import shutil
import sys
import tempfile
import time

def trial(task):
    app,rom,frames,skip=task
    sys.path.insert(0,app)
    import mgba.core
    import mgba.image
    import mgba.log
    from mgba import libmgba_version_string
    mgba.log.silence()
    with tempfile.TemporaryDirectory(prefix="pugn3-baseline-") as tmp:
        copy=Path(tmp)/"test.gba"
        shutil.copyfile(rom,copy)
        core=mgba.core.load_path(str(copy))
        if not core:raise RuntimeError("mGBA could not load the ROM")
        if tuple(core.desired_video_dimensions())!=(240,160):raise RuntimeError("Not a GBA ROM")
        screen=mgba.image.Image(240,160)
        core.set_video_buffer(screen)
        core.reset()
        audio=core.get_audio_channels()
        if skip:
            core._native.video.frameskip=skip
            core._native.video.frameskipCounter=0
            if int(core._native.video.frameskip)!=skip:raise RuntimeError("Native frameskip unavailable")
        for _ in range(120):
            core.run_frame()
            audio.clear()
        first=core.frame_counter
        start=time.perf_counter()
        for _ in range(frames):
            core.run_frame()
            audio.clear()
        elapsed=time.perf_counter()-start
        advanced=core.frame_counter-first
        if advanced!=frames:raise RuntimeError("Unexpected frame advancement")
        result={"frames":advanced,"seconds":elapsed,"fps":advanced/elapsed,"runtime":libmgba_version_string()}
        del audio,screen,core
        return result

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("rom",type=Path)
    p.add_argument("--app-dir",type=Path,required=True,help="Installed PokéBot app directory containing mgba")
    p.add_argument("--frames",type=int,default=1800)
    p.add_argument("--workers",type=int,nargs="+",default=[1,2,4,8])
    p.add_argument("--output",type=Path,default=Path("pugn3-baseline.json"))
    a=p.parse_args()
    rom=a.rom.resolve();app=a.app_dir.resolve()
    if rom.suffix.lower()!=".gba" or not rom.is_file() or not 192<=rom.stat().st_size<=32*1024**2:
        p.error("Select a local GBA ROM")
    if not 120<=a.frames<=12000 or not all(1<=n<=16 for n in a.workers):p.error("Invalid work bounds")
    digest=hashlib.sha256(rom.read_bytes()).hexdigest()
    rows=[]
    for skip in (0,7):
        for n in sorted(set(a.workers)):
            tasks=[(str(app),str(rom),a.frames,skip)]*n
            start=time.perf_counter()
            with concurrent.futures.ProcessPoolExecutor(max_workers=n,mp_context=multiprocessing.get_context("spawn")) as pool:
                results=list(pool.map(trial,tasks))
            elapsed=time.perf_counter()-start
            row={"workers":n,"native_frameskip":skip,"aggregate_frames":n*a.frames,"wall_seconds_including_startup":elapsed,
                 "aggregate_fps_including_startup":n*a.frames/elapsed,"worker_results":results}
            rows.append(row);print(json.dumps(row),flush=True)
    if hashlib.sha256(rom.read_bytes()).hexdigest()!=digest:raise RuntimeError("Source ROM unexpectedly changed")
    with a.output.open("x",encoding="utf-8") as f:
        json.dump({"scope":"boot frames only; no hunt or GPU measurements","rom_sha256":digest,"runs":rows},f,indent=2)

if __name__=="__main__":
    multiprocessing.freeze_support()
    main()
