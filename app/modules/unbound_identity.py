"""Exact ROM identity for the Unbound development target, not an automation allowlist.

Only fingerprints and header metadata are retained. No ROM bytes are shipped.
"""
import hashlib
from pathlib import Path

UNBOUND_VERSION = "2.1.1.1"
UNBOUND_SIZE = 32 * 1024 * 1024
UNBOUND_SHA1 = "b4776b82a4c7915d0fadeaa27e013523f99dfd94"
UNBOUND_SHA256 = "7aa25bbf568f7cfcf6ee1cf2e9e6ff637350b3d0705c2375cabb6baa7d9739f7"


def match_unbound(data: bytes) -> bool:
    return (len(data) == UNBOUND_SIZE
            and hashlib.sha1(data).hexdigest() == UNBOUND_SHA1
            and hashlib.sha256(data).hexdigest() == UNBOUND_SHA256)


def verify_unbound(path: Path) -> dict:
    path = Path(path)
    if path.stat().st_size != UNBOUND_SIZE:
        raise ValueError("Expected the exact 32 MiB Unbound 2.1.1.1 development ROM.")
    raw = path.read_bytes()
    if not match_unbound(raw):
        raise ValueError("Unrecognized Unbound ROM fingerprint; not a supported development target.")
    return {"game": "Pokémon Unbound", "version": UNBOUND_VERSION,
            "size": len(raw), "sha1": UNBOUND_SHA1, "sha256": UNBOUND_SHA256,
            "header_title": raw[0xA0:0xAC].decode("ascii"),
            "header_game_code": raw[0xAC:0xB0].decode("ascii"),
            "header_revision": raw[0xBC]}
