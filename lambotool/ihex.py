"""
lambotool.ihex
==============
A small, dependency-free **Intel HEX** reader. Intel HEX is how TriCore (AURIX)
ECU dumps and flashes are commonly shipped, with 32-bit addresses expressed via
extended-linear-address (type 04) records. This parser merges the data records
into contiguous segments so callers can treat a dump as addressed bytes.

Record types handled: 00 (data), 01 (EOF), 02 (extended segment address),
04 (extended linear address), 05 (start linear address). Checksums are verified
and bad lines counted (not fatal).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional, Tuple


@dataclass
class IHexImage:
    """Parsed Intel HEX: address-sorted, contiguous byte segments."""
    segments: List[Tuple[int, bytearray]] = field(default_factory=list)
    start_address: Optional[int] = None    # from a type-05 record, if present
    bad_lines: int = 0

    @property
    def min_address(self) -> int:
        return self.segments[0][0] if self.segments else 0

    @property
    def max_address(self) -> int:
        s = self.segments[-1]
        return s[0] + len(s[1]) if self.segments else 0

    @property
    def total_bytes(self) -> int:
        return sum(len(d) for _, d in self.segments)

    def regions(self) -> List[Tuple[int, int]]:
        """(start, end) of each contiguous segment."""
        return [(a, a + len(d)) for a, d in self.segments]

    def read(self, address: int, length: int) -> Optional[bytes]:
        """Read ``length`` bytes at ``address`` if fully within one segment."""
        for a, d in self.segments:
            if a <= address and address + length <= a + len(d):
                off = address - a
                return bytes(d[off:off + length])
        return None


def _merge(records: List[Tuple[int, bytes]]) -> List[Tuple[int, bytearray]]:
    records.sort(key=lambda r: r[0])
    out: List[Tuple[int, bytearray]] = []
    for addr, data in records:
        if out and addr == out[-1][0] + len(out[-1][1]):
            out[-1][1].extend(data)
        else:
            out.append((addr, bytearray(data)))
    return out


def parse_ihex(path_or_text) -> IHexImage:
    """Parse an Intel HEX file (path) or raw text into an :class:`IHexImage`."""
    text = path_or_text
    p = Path(str(path_or_text))
    if len(str(path_or_text)) < 4096 and p.exists():
        text = p.read_text(encoding="latin-1")
    img = IHexImage()
    base = 0
    records: List[Tuple[int, bytes]] = []
    for line in text.splitlines():
        line = line.strip()
        if not line or line[0] != ":":
            continue
        try:
            raw = bytes.fromhex(line[1:])
        except ValueError:
            img.bad_lines += 1
            continue
        if len(raw) < 5 or (sum(raw) & 0xFF) != 0:    # length + checksum check
            img.bad_lines += 1
            continue
        count = raw[0]
        offset = (raw[1] << 8) | raw[2]
        rtype = raw[3]
        data = raw[4:4 + count]
        if rtype == 0x00:
            records.append((base + offset, data))
        elif rtype == 0x04:
            if len(data) < 2:                  # malformed: count too small
                img.bad_lines += 1
                continue
            base = (data[0] << 24) | (data[1] << 16)
        elif rtype == 0x02:
            if len(data) < 2:
                img.bad_lines += 1
                continue
            base = ((data[0] << 8) | data[1]) << 4
        elif rtype == 0x05:
            img.start_address = int.from_bytes(data, "big")
        elif rtype == 0x01:
            break
    img.segments = _merge(records)
    return img
