"""
lambotool.odxmatch
=================
Place the datablocks of an ODX-F flash container inside a flash dump — **without
decrypting anything and without any key.**

It uses one fact established on the Porsche 9Y0907589 MG1CS008 container against
an AURIX PFLASH dump (see ``docs/phase3_flashing.md``): the per-block
``FW-CHECKSUM`` (SECURITY method ``CRC``) is the plain CRC-32 (zlib polynomial)
of the block's **uncompressed, unencrypted** content. So a dump region whose
length is the block's uncompressed size and whose CRC-32 equals that
``FW-CHECKSUM`` holds that block's plaintext. For a dump of the same software
version this recovers the container's plaintext blocks with no decryption — the
method-2A cipher is never touched, and no key is used or sought.

Reuses :mod:`lambotool.odx` (container parse) and :mod:`lambotool.ihex` (Intel
HEX dumps). Read-only; nothing is written unless an extract is requested.
"""

from __future__ import annotations

import zlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional, Tuple

from . import ihex
from .odx import OdxDatablock, OdxFlash, parse_odx

DEFAULT_STEP = 0x4000

Segments = List[Tuple[int, bytes]]


def block_plaintext_crc(db: OdxDatablock) -> Optional[int]:
    """The datablock's plaintext CRC-32, from its SECURITY ``CRC`` FW-CHECKSUM,
    or ``None`` if the container carries none for it."""
    crc_entries = [e for e in db.security if e.get("FW-CHECKSUM")]
    for entry in crc_entries:
        if entry.get("method", "").upper().startswith("CRC"):
            try:
                return int(entry["FW-CHECKSUM"], 16)
            except ValueError:
                return None
    for entry in crc_entries:            # fall back to any FW-CHECKSUM
        try:
            return int(entry["FW-CHECKSUM"], 16)
        except ValueError:
            pass
    return None


def block_size(db: OdxDatablock) -> int:
    """The block's uncompressed size (sum over its segments)."""
    return sum(s.uncompressed_size for s in db.segments)


def load_dump(path, base: int = 0) -> Segments:
    """Load a flash dump as addressed segments. A ``.hex`` file is parsed as
    Intel HEX (it carries its own addresses); any other file is read raw at
    ``base``."""
    p = Path(path)
    if p.suffix.lower() == ".hex":
        return [(a, bytes(d)) for a, d in ihex.parse_ihex(p).segments]
    return [(base, p.read_bytes())]


@dataclass
class BlockMatch:
    name: str
    size: int
    compressed: int
    crc: Optional[int]
    addresses: List[int] = field(default_factory=list)

    @property
    def found(self) -> bool:
        return bool(self.addresses)

    @property
    def status(self) -> str:
        if self.crc is None:
            return "no plaintext CRC in container"
        if not self.addresses:
            return "not found in dump"
        return ", ".join(f"0x{a:X}..0x{a + self.size - 1:X}" for a in self.addresses)


def match_blocks(of: OdxFlash, segments: Segments, *,
                 step: int = DEFAULT_STEP) -> List[BlockMatch]:
    """For each datablock that has a plaintext CRC, find the dump offsets (at
    stride ``step``) where a window of the block's size has that CRC-32."""
    out: List[BlockMatch] = []
    for db in of.datablocks:
        size = block_size(db)
        crc = block_plaintext_crc(db)
        m = BlockMatch(name=db.short_name or db.id, size=size,
                       compressed=sum(s.compressed_size for s in db.segments),
                       crc=crc)
        if crc is not None and size > 0 and step > 0:
            for addr, data in segments:
                for off in range(0, len(data) - size + 1, step):
                    if zlib.crc32(data[off:off + size]) & 0xFFFFFFFF == crc:
                        m.addresses.append(addr + off)
        out.append(m)
    return out


def recover_block(segments: Segments, addr: int, size: int) -> Optional[bytes]:
    """Return the ``size`` plaintext bytes at ``addr`` from the dump, if fully
    within one segment."""
    for a, data in segments:
        if a <= addr and addr + size <= a + len(data):
            return bytes(data[addr - a:addr - a + size])
    return None


def match_container(container, dump, *, base: int = 0,
                    step: int = DEFAULT_STEP) -> Tuple[OdxFlash, Segments, List[BlockMatch]]:
    """Parse a container + dump and match. Returns ``(odx, segments, matches)``."""
    of = parse_odx(container)
    segments = load_dump(dump, base)
    return of, segments, match_blocks(of, segments, step=step)
