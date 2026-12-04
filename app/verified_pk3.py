"""Export a captured Pokémon from the verified FireRed flash save, not an encounter snapshot."""
from __future__ import annotations
import itertools
import json
import re
import struct
from pathlib import Path
from turbo_common import flash_sections


def decode_record(raw: bytes) -> bytes:
    if len(raw) not in (80, 100):
        raise ValueError('Invalid Gen III record size')
    pid, ot = struct.unpack_from('<II', raw)
    key = struct.pack('<I', pid ^ ot) * 12
    shuffled = bytes(a ^ b for a, b in zip(raw[32:80], key))
    order = tuple(itertools.permutations(range(4)))[pid % 24]
    core = b''.join(shuffled[order.index(i)*12:order.index(i)*12+12] for i in range(4))
    if sum(struct.unpack('<24H', core)) & 0xffff != struct.unpack_from('<H', raw, 28)[0]:
        raise ValueError('Pokémon checksum mismatch')
    return raw[:32] + core + raw[80:]


def saved_exports(flash: bytes, identity: str) -> list[bytes]:
    _, s = flash_sections(flash)
    pc = b''.join(s[i] for i in range(5, 14))
    records = [s[1][0x38+i*100:0x38+(i+1)*100] for i in range(s[1][0x34])]
    records += [pc[4+i*80:4+(i+1)*80] for i in range(420)]
    return [decode_record(r) for r in records if r[19] & 2 and r[:8].hex() == identity.lower()]


def export_name(data: bytes, data_dir: Path | None = None) -> str:
    if data_dir is None:
        data_dir = Path(__file__).resolve().parent / 'modules' / 'data'
    pid, ot = struct.unpack_from('<II', data)
    species_id = struct.unpack_from('<H', data, 32)[0]
    species = json.loads((data_dir / 'species.json').read_text(encoding='utf-8'))[species_id]
    nature = json.loads((data_dir / 'natures.json').read_text(encoding='utf-8'))[pid % 25]['name']
    iv_word = struct.unpack_from('<I', data, 72)[0]
    total = sum((iv_word >> (5*i)) & 31 for i in range(6))
    shiny = ((pid >> 16) ^ (pid & 0xffff) ^ (ot >> 16) ^ (ot & 0xffff)) < 8
    name = re.sub(r'[^a-zA-Z0-9 ._\-\']', '_', species['name'])
    return f"{species['national_dex_number']}{' ★' if shiny else ''} - {name} - {nature} [{total}] - {pid:08X}.pk3"


def publish_verified_export(flash: bytes, identity: str, exports: Path, caught: Path | None = None) -> Path:
    """Use exact post-capture record; never overwrite a different existing export."""
    matches = saved_exports(flash, identity)
    if not matches:
        raise ValueError('Captured identity not found in verified save')
    candidate = caught.read_bytes() if caught is not None and caught.is_file() else None
    if candidate in matches:
        data = candidate
    elif len(set(matches)) == 1:
        data = matches[0]
    else:
        raise ValueError('Ambiguous saved Pokémon; use archived profile to export manually')
    exports.mkdir(parents=True, exist_ok=True)
    path = exports / export_name(data)
    if path.exists() and path.read_bytes() != data:
        # Preserve older snapshots even if they use the same descriptive name.
        i = 2
        while True:
            alternate = path.with_name(f'{path.stem} - caught {i}{path.suffix}')
            if not alternate.exists() or alternate.read_bytes() == data:
                path = alternate
                break
            i += 1
    if not path.exists():
        with path.open('xb') as f:
            f.write(data)
    return path
