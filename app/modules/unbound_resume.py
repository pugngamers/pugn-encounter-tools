"""Local, exact-ROM resume checkpoints; never replace the battery save."""
import hashlib
import json
import os
from pathlib import Path
import tempfile

FILE_NAME = "unbound_resume.state"
MAX_STATE = 4 * 1024 * 1024


def battery_fingerprint(path):
    path = Path(path)
    data = path.read_bytes() if path.exists() else b""
    # mGBA may update the 16-byte RTC trailer at shutdown. Preserve the
    # whole battery file, but compare the flash payload, not the clock.
    if len(data) == 131088:
        data = data[:131072]
    return hashlib.sha256(data).hexdigest()


def write_checkpoint(path, state, *, rom, runtime, battery, paused=False):
    path = Path(path)
    if not isinstance(state, bytes) or not 0 < len(state) <= MAX_STATE:
        raise ValueError("Invalid emulator checkpoint size")
    header = {"schema": 1, "rom": rom, "runtime": runtime, "battery": battery,
              "size": len(state), "sha256": hashlib.sha256(state).hexdigest(), "paused": bool(paused)}
    temp = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".unbound-resume-", delete=False) as out:
            temp = Path(out.name)
            out.write(json.dumps(header, separators=(",", ":")).encode("utf-8") + b"\n")
            out.write(state)
            out.flush()
            os.fsync(out.fileno())
        os.replace(temp, path)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)


def read_checkpoint(path, *, rom, runtime, battery):
    with Path(path).open("rb") as inp:
        line = inp.readline(4096)
        if not line.endswith(b"\n"):
            raise ValueError("Invalid checkpoint header")
        header = json.loads(line)
        if not isinstance(header, dict) or header.get("schema") != 1:
            raise ValueError("Unsupported checkpoint format")
        for key, expected in (("rom", rom), ("runtime", runtime), ("battery", battery)):
            if header.get(key) != expected:
                raise ValueError(f"Checkpoint {key} does not match current game/save")
        size = header.get("size")
        if type(size) is not int or not 0 < size <= MAX_STATE or type(header.get("paused")) is not bool:
            raise ValueError("Invalid checkpoint metadata")
        state = inp.read(size+1)
        if len(state) != size or hashlib.sha256(state).hexdigest() != header.get("sha256"):
            raise ValueError("Checkpoint checksum or size mismatch")
        return state, header["paused"]
