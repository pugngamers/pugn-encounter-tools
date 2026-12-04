"""Single-console dashboard for multiple PokeBot Gen3 processes.

Usage:
   python shared_dashboard.py                  # monitor already-running bots
   python shared_dashboard.py --launch         # launch all BulbaNN profiles
   python shared_dashboard.py --launch --count 6

Only reads the plugin's JSONL event files. No ROM or save data is touched.
"""
from __future__ import annotations
import argparse
from collections import Counter, defaultdict, deque
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import time

from starter_batch_coordinator import read_winner

ROOT = Path(__file__).resolve().parent
EVENTS = ROOT / "shared_monitor_data" / "events"
LOGS = ROOT / "shared_monitor_data" / "bot_logs"


def ansi_enabled():
    if os.name != "nt":
        return sys.stdout.isatty()
    try:
        import ctypes
        kernel = ctypes.windll.kernel32
        handle = kernel.GetStdHandle(-11)
        mode = ctypes.c_ulong()
        if kernel.GetConsoleMode(handle, ctypes.byref(mode)):
            return bool(kernel.SetConsoleMode(handle, mode.value | 0x0004))
    except Exception:
        pass
    return False


class Report:
    def __init__(self, since_epoch: float = 0, batch_id: str = ""):
        self.since_epoch = since_epoch
        self.batch_id = batch_id
        self.files = {}  # path -> (position, partial line)
        self.sessions = {}
        self.session_counts = Counter()
        self.unique_pids = set()
        self.pid_first = {}
        self.cross_duplicates = 0
        self.same_duplicates = 0
        self.shinies = []
        self.news = deque(maxlen=8)
        self.malformed = 0

    def update(self):
        EVENTS.mkdir(parents=True, exist_ok=True)
        for path in sorted(EVENTS.glob("*.jsonl")):
            position, incomplete = self.files.get(path, (0, ""))
            try:
                if path.stat().st_size < position:
                    position, incomplete = 0, ""
                with path.open("r", encoding="utf-8") as f:
                    f.seek(position)
                    chunk = f.read()
                    position = f.tell()
                raw = incomplete + chunk
                lines = raw.split("\n")
                self.files[path] = (position, lines.pop())
                for line in lines:
                    if not line:
                        continue
                    try:
                        data = json.loads(line)
                        self.consume(data)
                    except (ValueError, KeyError, TypeError):
                        self.malformed += 1
            except (OSError, UnicodeError):
                continue

    def consume(self, msg):
        if self.batch_id and msg.get("batch") != self.batch_id:
            return
        if self.since_epoch:
            try:
                when = datetime.fromisoformat(msg.get("time", "").replace("Z", "+00:00"))
                if when.timestamp() < self.since_epoch:
                    return
            except (ValueError, TypeError, OverflowError):
                return
        session = msg.get("session")
        if not session:
            return
        row = self.sessions.setdefault(session, {
            "profile": msg.get("profile", "?"), "process": msg.get("pid_process", "?"),
            "last_seen": 0.0, "mode": "?", "message": "", "shiny": 0, "last_pid": "-",
        })
        row["last_seen"] = time.time() if msg.get("event") in ("heartbeat", "started", "joined") else row["last_seen"]
        row["last_event"] = msg.get("time", "")
        if "mode" in msg:
            row["mode"] = msg["mode"]
        if "message" in msg:
            row["message"] = msg["message"]
        event = msg.get("event")
        if event in ("started", "joined"):
            self.news.appendleft(f"START {row['profile']} (PID {row['process']})")
        elif event == "closing":
            row["last_seen"] = 0
            row["message"] = "Closed: another bot found a shiny"
            self.news.appendleft(f"CLOSE {row['profile']}: winner {msg.get('winner_profile', '?')}")
        elif event == "batch_winner":
            self.news.appendleft(f"SHINY WINNER: {row['profile']} (PID {msg.get('pokemon_pid', '?')})")
        elif event == "additional_shiny":
            self.news.appendleft(f"EXTRA SHINY: {row['profile']} (preserved)")
        elif event == "encounter":
            row["last_seen"] = time.time()
            self.session_counts[session] += 1
            species = str(msg.get("species", "?"))
            pid = str(msg.get("pid", ""))
            row["last_pid"] = pid
            ivs = tuple(msg.get("ivs", []))
            # Log per PID+species. Preserve IVs so a PID collision does not
            # masquerade as a definitive identical Pokemon.
            key = (species, pid)
            self.unique_pids.add(key)
            if key in self.pid_first:
                prior_session, prior_ivs = self.pid_first[key]
                if session != prior_session:
                    self.cross_duplicates += 1
                    detail = "SAME IVs" if prior_ivs == ivs else "DIFFERENT IVs"
                    self.news.appendleft(f"DUPLICATE PID {pid} {species}: {self.sessions[prior_session]['profile']} <-> {row['profile']} ({detail})")
                else:
                    self.same_duplicates += 1
            else:
                self.pid_first[key] = (session, ivs)
            if msg.get("shiny"):
                row["shiny"] += 1
                alert = f"*** SHINY {species} *** {row['profile']}  PID {pid}  ({msg.get('nature', '?')})"
                self.shinies.append(alert)
                self.news.appendleft(alert)

    def shared_rng_stats(self):
        """Show how many repeat pre-starter RNG states the guard avoided."""
        if not self.batch_id:
            return None
        db_path = ROOT / "shared_monitor_data" / "batches" / self.batch_id / "claimed_rng_states.sqlite3"
        if not db_path.is_file():
            return None
        try:
            with sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True, timeout=0.3) as db:
                claimed = db.execute("SELECT COUNT(*) FROM claims").fetchone()[0]
                skipped = db.execute("SELECT COALESCE(SUM(count), 0) FROM skipped").fetchone()[0]
            return claimed, skipped
        except (sqlite3.Error, OSError, ValueError):
            return None

    def draw(self, count_expected=0):
        width = min(max(shutil.get_terminal_size((110, 30)).columns, 76), 160)
        now = time.time()
        active = {k:v for k,v in self.sessions.items() if now - v["last_seen"] < 20}
        # Avoid showing ancient processes in the live table. Keep total stats over all event files.
        latest_by_profile = {}
        for key, row in self.sessions.items():
            name = row["profile"]
            if name not in latest_by_profile or row["last_seen"] > latest_by_profile[name][1]["last_seen"]:
                latest_by_profile[name] = (key, row)
        displayed = sorted(latest_by_profile.values(), key=lambda kv: kv[1]["profile"])
        lines = []
        lines.append("POKEBOT GEN3 | SHARED ENCOUNTER MONITOR".center(width, "="))
        winner = read_winner(self.batch_id) if self.batch_id else None
        if winner:
            lines.append("*** SHINY FOUND - ALL NON-WINNING BOTS ARE CLOSING ***")
            lines.append(f"KEEP OPEN: {winner.get('profile', '?')}  |  {winner.get('species', '?')}  |  Pokemon PID {winner.get('pokemon_pid', '?')}")
        elif self.batch_id:
            lines.append("Auto-stop on first shiny: ON (only this launch batch)")
        lines.append(f"Active instances: {len(active)} | Profiles seen: {len(latest_by_profile)} | Encounter events: {sum(self.session_counts.values()):,} | Unique species+PIDs: {len(self.unique_pids):,}")
        lines.append(f"Cross-instance repeated PIDs: {self.cross_duplicates:,} | Within-instance repeated PIDs: {self.same_duplicates:,} | SHINIES: {len(self.shinies)}")
        rng_stats = self.shared_rng_stats()
        if rng_stats is not None:
            lines.append(f"Shared RNG guard: {rng_stats[0]:,} pre-starter states reserved | {rng_stats[1]:,} repeated states SKIPPED before encounter")
        if count_expected and len(active) < count_expected:
            lines.append(f"Waiting for {count_expected} bot(s). New windows auto-select the chosen starter.")
        by_profile = defaultdict(set)
        for session, row in active.items():
            by_profile[row["profile"]].add(row["process"])
        conflicts = [p for p, pids in by_profile.items() if len(pids) > 1]
        if conflicts:
            lines.append("WARNING: Multiple live bots share SAME profile: " + ", ".join(conflicts))
        lines.append("-" * min(width, 100))
        lines.append(f"{'PROFILE':<15} {'PID':<9} {'STATE':<9} {'MODE':<13} {'CHECKS':>8} {'SHINY':>5} {'LAST PID':<9} INFO")
        for session, row in displayed[:40]:
            age = now - row["last_seen"]
            state = "ONLINE" if age < 12 else ("DELAYED" if age < 25 else "OFFLINE")
            message = str(row.get("message", "")).replace("\n", " ")
            lines.append(f"{row['profile'][:15]:<15} {str(row['process']):<9} {state:<9} {row['mode'][:13]:<13} {self.session_counts[session]:>8,} {row['shiny']:>5} {row['last_pid']:<9} {message[:39]}")
        if not displayed:
            lines.append("No plugin events yet. Install plugins/shared_console_monitor.py into PokeBot/plugins/ and restart bots.")
        lines.append("-" * min(width, 100))
        lines.append("RECENT EVENTS")
        for news in list(self.news)[:6]:
            lines.append("  " + news[:width-2])
        if self.shinies:
            lines.append("  !!! SHINY DETECTED: Check the corresponding emulator window !!!")
        lines.append("\nRNG guard waits only; never edits game RNG or saves. Shiny auto-stop stays enabled. Ctrl+C closes dashboard only.")
        return "\n".join(line[:width] for line in lines)


def launch_profiles(prefix, count, speed):
    names = [f"{prefix}{i:02d}" for i in range(1, count + 1)]
    for name in names:
        if not (ROOT / "profiles" / name / "metadata.yml").is_file():
            raise SystemExit(f"Missing profile {name}. Run create_profiles.py first. No bots started.")
    if not (ROOT / "pokebot.py").is_file():
        raise SystemExit("Place shared_dashboard.py into the PokeBot folder, beside pokebot.py.")
    LOGS.mkdir(parents=True, exist_ok=True)
    children = []
    for name in names:
        log_path = LOGS / f"{name}.log"
        # Hold this file open in the child; closing it in the parent is fine.
        f = log_path.open("a", encoding="utf-8", buffering=1)
        command = [sys.executable, str(ROOT / "pokebot.py"), name, "-m", "Starters", "-s", str(speed)]
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            proc = subprocess.Popen(command, cwd=str(ROOT), stdout=f, stderr=subprocess.STDOUT, creationflags=flags)
            children.append(proc)
        finally:
            f.close()
        # Stagger launches to reduce startup stampede and identical reset timing.
        time.sleep(0.7)
    return children


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--launch", action="store_true", help="Open game windows and monitor them in this single command prompt")
    parser.add_argument("--expected", type=int, default=0, help="Expected number of current bots")
    parser.add_argument("--batch", default="", help="Only display events for this automatic starter-hunt batch")
    parser.add_argument("--since", type=float, default=0, help="Ignore events older than this Unix timestamp")
    parser.add_argument("--prefix", default="Bulba", help="Profile name prefix")
    parser.add_argument("--count", type=int, default=14, help="How many profiles to launch")
    parser.add_argument("--speed", choices=[0,1,2,3,4,8,16,32], type=int, default=0, help="0=unthrottled")
    args = parser.parse_args()
    if not (1 <= args.count <= 40):
        parser.error("Count must be 1-40")
    if args.launch:
        launch_profiles(args.prefix, args.count, args.speed)
    color = ansi_enabled()
    report = Report(since_epoch=args.since, batch_id=args.batch)
    try:
        while True:
            report.update()
            if color:
                sys.stdout.write("\x1b[2J\x1b[H" + report.draw(args.count if args.launch else args.expected) + "\n")
            else:
                os.system("cls" if os.name == "nt" else "clear")
                print(report.draw(args.count if args.launch else args.expected), flush=True)
            sys.stdout.flush()
            time.sleep(1.5)
    except KeyboardInterrupt:
        print("\nDashboard closed. Bot windows were NOT closed; close them normally to preserve their states.")


if __name__ == "__main__":
    main()
