"""Batch-wide FireRed starter RNG-state reservation for PokeBot Gen3 20261026.0.

The original wait_for_unique_rng_value() protects only each profile. This
helper atomically reserves pre-starter RNG states in a single SQLite database
shared by the members of one auto-launched starter batch.

No manipulation of ROM/RAM, PID, save, or actual game RNG is performed.
The bot simply waits for a different naturally occurring RNG state whenever
another instance has already reserved that state.
"""
from __future__ import annotations

import os
import sqlite3
from pathlib import Path

from starter_batch_coordinator import BATCH_ENV, batch_folder

_conn: sqlite3.Connection | None = None
_connection_batch: str | None = None
_warned = False


def _db(batch_id: str) -> sqlite3.Connection:
    """One SQLite connection per bot process; its UNIQUE key is the global lock."""
    global _conn, _connection_batch
    if _conn is not None and _connection_batch == batch_id:
        return _conn
    if _conn is not None:
        _conn.close()
        _conn = None
    root = batch_folder(batch_id)  # also validates batch ID
    root.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(root / "claimed_rng_states.sqlite3", timeout=5.0, isolation_level=None)
    try:
        conn.execute("PRAGMA busy_timeout=5000")
        conn.execute("PRAGMA journal_mode=WAL")
        if os.environ.get("POKEBOT_TURBO_BATCH"):
            conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("CREATE TABLE IF NOT EXISTS claims (state INTEGER PRIMARY KEY, profile TEXT NOT NULL)")
        conn.execute("CREATE TABLE IF NOT EXISTS skipped (profile TEXT PRIMARY KEY, count INTEGER NOT NULL DEFAULT 0)")
    except Exception:
        conn.close()
        raise
    _conn = conn
    _connection_batch = batch_id
    return conn


def claim_rng_state(batch_id: str, state: int, profile: str) -> bool:
    """Return True only to the FIRST bot reserving this 32-bit RNG state."""
    if not isinstance(state, int) or not 0 <= state <= 0xFFFFFFFF:
        raise ValueError("RNG state must be a 32-bit unsigned integer")
    con = _db(batch_id)
    cursor = con.execute(
        "INSERT OR IGNORE INTO claims(state, profile) VALUES (?, ?)",
        (state, profile),
    )
    if cursor.rowcount == 1:
        return True
    con.execute(
        "INSERT INTO skipped(profile, count) VALUES (?, 1) "
        "ON CONFLICT(profile) DO UPDATE SET count = count + 1",
        (profile,),
    )
    return False


def wait_for_batch_unique_rng_value():
    """Generator drop-in for wait_for_unique_rng_value in Starter mode only.

    Fail open if batch database is unavailable (with a visible warning). Shiny
    hunting continues rather than freezing; normal per-profile uniqueness
    remains active. No writes to game memory are made by this guard.
    """
    from modules.context import context
    from modules.memory import read_symbol, unpack_uint32
    from modules.modes.util import wait_for_unique_rng_value

    global _warned
    batch_id = os.environ.get(BATCH_ENV)
    if not batch_id:
        yield from wait_for_unique_rng_value()
        return

    profile = context.profile.path.name
    while context.bot_mode != "Manual":
        # The stock check preserves each instance's own saved RNG history.
        yield from wait_for_unique_rng_value()
        value = unpack_uint32(read_symbol("gRngValue"))
        try:
            accepted = claim_rng_state(batch_id, value, profile)
        except (sqlite3.Error, OSError, ValueError) as exc:
            if not _warned:
                print(f"[Batch RNG guard] Shared claim unavailable ({exc}); "
                      "using normal per-profile uniqueness.", flush=True)
                _warned = True
            return
        if accepted:
            return
        # Another bot has *already reserved this exact pre-starter RNG state*.
        # Advance by emulation naturally; never inject/overwrite an RNG value.
        context.message = "Avoiding repeated RNG state across bot instances..."
        yield
    return
