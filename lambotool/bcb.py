"""
lambotool.bcb
=============
Reader for the **BCB Type1** (Bosch) container used by MED9 engine SGO blocks
(block ``format 0x11``). On the Gallardo / Audi R8 5.2 V10 MED9.1.x (e.g.
``420910552``) each code/cal block is stored XOR-FF'd, and once de-XOR'd it is a
"BCB Type1 (C) R. Bosch GmbH 2000" container: an ASCII section header followed
by a compressed binary payload.

    [SOURCE]
    R49H8H_2Ng.S19 22.01.2010 12:56:18
    [CHECKSUM]
    4177D5
    [FORMAT]
    BCB Type1 (C) R. Bosch GmbH 2000 K3/EMW3-Ws
    [START_ADDRESS]
    404000
    [END_ADDRESS]
    47FFFF
    <compressed binary payload>

This module recovers that structure — the source file, stored checksum, Bosch
format string, and the real flash region (START..END) — and exposes the
compressed payload. The payload is **compressed** (the region is larger than the
stored payload; the size change proves compression, not encryption), so the
bytes here are not yet plaintext flash: **BCB Type1 decompression is a separate,
unimplemented step** (a proprietary Bosch scheme). This reader is honest about
that — it gives the verifiable container layer, not a fabricated image.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Dict, Optional

_SECTION_RE = re.compile(r"^\[([A-Z_]+)\]$")
_CTRL_OK = frozenset((0x09, 0x0A, 0x0D))     # tab, LF, CR are allowed in the header


def xorff(b: bytes) -> bytes:
    """The trivial XOR-0xFF obfuscation wrapping each MED9 SGO block."""
    return bytes(c ^ 0xFF for c in b)


def _header_end(x: bytes, limit: int = 8192) -> int:
    """Offset of the first byte that is not printable ASCII / allowed whitespace
    — i.e. where the ASCII header ends and the binary payload begins."""
    for i in range(min(len(x), limit)):
        c = x[i]
        if c > 0x7E or (c < 0x20 and c not in _CTRL_OK):
            return i
    return min(len(x), limit)


@dataclass
class BcbBlock:
    source: str = ""
    checksum: str = ""
    format: str = ""
    start_address: int = 0
    end_address: int = 0
    payload: bytes = b""              # compressed binary (XOR-FF already removed)
    sections: Dict[str, str] = field(default_factory=dict)

    @property
    def region_size(self) -> int:
        return (self.end_address - self.start_address + 1) \
            if self.end_address > self.start_address else 0

    @property
    def is_bcb(self) -> bool:
        return self.format.upper().startswith("BCB")

    @property
    def is_compressed(self) -> bool:
        return 0 < len(self.payload) < self.region_size


def _hexint(s: str) -> int:
    s = (s or "").strip()
    try:
        return int(s, 16)
    except ValueError:
        return 0


def parse_bcb(block_data: bytes, decoded: bool = False) -> BcbBlock:
    """Parse one MED9 ``format 0x11`` block.

    ``block_data`` is the raw SGO block payload (still XOR-FF'd); pass
    ``decoded=True`` if it has already been de-XOR'd. Returns a :class:`BcbBlock`;
    a block that does not look like BCB still returns (``is_bcb`` False, raw
    payload).
    """
    x = block_data if decoded else xorff(block_data)
    he = _header_end(x)
    text = x[:he].decode("latin-1", "replace")
    sections: Dict[str, str] = {}
    cur: Optional[str] = None
    for line in text.splitlines():
        m = _SECTION_RE.match(line.strip())
        if m:
            cur = m.group(1)
            sections.setdefault(cur, "")
        elif cur is not None and not sections[cur] and line.strip():
            sections[cur] = line.strip()      # first value line of the section
    blk = BcbBlock(
        source=sections.get("SOURCE", ""),
        checksum=sections.get("CHECKSUM", ""),
        format=sections.get("FORMAT", ""),
        start_address=_hexint(sections.get("START_ADDRESS", "")),
        end_address=_hexint(sections.get("END_ADDRESS", "")),
        payload=x[he:],
        sections=sections,
    )
    return blk
