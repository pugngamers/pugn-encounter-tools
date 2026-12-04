"""Atomic batch-level shiny coordination for PokéBot Gen3 (no emulator writes).

A batch is a 32-character hex UUID; each run gets its own control folder.
Only the first successful exclusive creator of winner.json claims the batch.
Other members read and voluntarily close after finishing emulator shutdown.
"""
from __future__ import annotations
import json
import os
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BATCH_ENV = "POKEBOT_STARTER_BATCH_ID"
_PATTERN = re.compile(r"^[a-f0-9]{32}$")


def batch_folder(batch_id: str) -> Path:
    if not _PATTERN.fullmatch(batch_id or ""):
        raise ValueError("Invalid starter batch identifier")
    return ROOT / "shared_monitor_data" / "batches" / batch_id


def winner_path(batch_id: str) -> Path:
    return batch_folder(batch_id) / "winner.json"


def claim_winner(batch_id: str, winner: dict) -> bool:
    """Atomically claim first shiny; cannot overwrite an existing winner.

    JSON writing happens *after* file creation. Readers ignore incomplete JSON
    and try again on subsequent frame checks. A crash during creation would
    require user intervention; automatic shutdown is fail-safe in that case.
    """
    directory = batch_folder(batch_id)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "winner.json"
    payload = dict(winner)
    payload["batch"] = batch_id
    try:
        descriptor = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        return False
    with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
        json.dump(payload, stream, separators=(",", ":"), ensure_ascii=True)
        stream.write("\n")
        stream.flush()
        os.fsync(stream.fileno())
    return True


def read_winner(batch_id: str) -> dict | None:
    path = winner_path(batch_id)
    try:
        with path.open("r", encoding="utf-8") as stream:
            result = json.load(stream)
    except (FileNotFoundError, OSError, ValueError, UnicodeError):
        return None
    if not isinstance(result, dict) or result.get("batch") != batch_id:
        return None
    if not isinstance(result.get("session"), str) or not isinstance(result.get("profile"), str):
        return None
    return result


def should_close(batch_id: str, session_id: str) -> bool:
    """Only close peers of this exact batch, never the winning session."""
    winner = read_winner(batch_id)
    return winner is not None and winner["session"] != session_id
