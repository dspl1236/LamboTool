"""
lambotool.calib.bootheader
===========================
Parse the engine code-bank boot header at 0x40000 and its copy/segment table.

Reverse-engineered from the ``470909049`` flashdaten and verified across ASW
builds (``L0B71B00`` 2015, ``L0C80X00`` 2016; 2018 and 2020 sets). The header is
**not** a Bosch ERCOSEK header — the classic ``AFFE0815`` / ``5A5A5A5A`` markers
are absent. Its observed layout, big-endian, at ``code_base`` (0x40000):

======  ====  ====================================================
offset  size  field
======  ====  ====================================================
0x00    0x20  ASCII build label + date (e.g. ``L0B71B00 18-02-2015``)
0x20    4     content-end pointer (end of all programmed code-bank bytes)
0x24    4     overlay base address (RAM/overlay window, ~0x00A1xxxx)
0x28    0xC   ASCII ASW/HW part number (``470907552``), space padded
0x3C    4     calibration-bank pointer (0x001C0000)
...           flash-driver routine (PowerPC, references C90FL @0xC3F8xxxx)
0x9C8   ...   copy/segment table: (src, dst, length) u32 triplets,
              zero-triplet terminated
======  ====  ====================================================

The copy table drives flash→RAM startup copies. Each entry is
``(src, dst, length)``: *resident* entries (``src == dst`` within flash) stay in
flash; others copy flash data to RAM (``dst`` at 0x40000000 / 0x20000000) or into
an overlay window. The **programmed content extent** of the code bank is
``[code_base, content_end)`` from the 0x20 pointer — the exact bytes a code-bank
checksum must cover.
"""

from __future__ import annotations

import re
import struct
from dataclasses import dataclass, field
from typing import List, Optional

from .image import CAL_BASE, CODE_BASE, DEVICE_SIZE

_LABEL_RE = re.compile(rb"[\x20-\x7e]{4,}")
_PN_RE = re.compile(rb"[0-9A-Z]{3}[0-9]{6}[A-Z]{0,2}")
_DATE_RE = re.compile(rb"[0-3][0-9]-[01][0-9]-[0-9]{4}")


@dataclass(frozen=True)
class CopySegment:
    src: int
    dst: int
    length: int

    @property
    def resident(self) -> bool:
        """Flash-resident: source inside flash and copied onto itself."""
        return self.src == self.dst and 0 <= self.src < DEVICE_SIZE and self.length > 0

    @property
    def is_ram_init(self) -> bool:
        """Copies flash data into RAM/overlay (dst outside flash)."""
        return self.length > 0 and self.src < DEVICE_SIZE and self.dst >= DEVICE_SIZE

    @property
    def end(self) -> int:
        return self.src + self.length


@dataclass
class BootHeader:
    code_base: int
    build_label: str
    build_date: Optional[str]
    asw_pn: Optional[str]
    content_end: int          # 0x20 pointer: end of programmed code-bank bytes
    overlay_base: int         # 0x24 pointer
    cal_pointer: int          # 0x3C pointer
    table_offset: Optional[int]
    segments: List[CopySegment] = field(default_factory=list)

    @property
    def resident_segments(self) -> List[CopySegment]:
        return [s for s in self.segments if s.resident]

    @property
    def ram_init_segments(self) -> List[CopySegment]:
        return [s for s in self.segments if s.is_ram_init]

    def content_region(self):
        """The programmed code-bank byte range ``[code_base, content_end)`` as a
        :class:`lambotool.calib.checksum.ChecksumRegion`."""
        from .checksum import ChecksumRegion
        end = self.content_end if self.content_end > self.code_base else CAL_BASE
        return ChecksumRegion("code_content", self.code_base, end)


def _find_table(data: bytes, code_base: int) -> Optional[int]:
    """Locate the copy table by its anchor: the first entry copies the header
    region onto itself — ``(code_base, code_base, small_len)``."""
    for off in range(code_base, min(code_base + 0x2000, len(data) - 12), 4):
        a, b, ln = struct.unpack_from(">III", data, off)
        if a == code_base and b == code_base and 0 < ln <= 0x200:
            return off
    return None


def _parse_table(data: bytes, start: int, code_base: int) -> List[CopySegment]:
    segs: List[CopySegment] = []
    off = start
    limit = min(code_base + 0x2000, len(data) - 12)
    while off <= limit:
        src, dst, ln = struct.unpack_from(">III", data, off)
        if src == 0 and dst == 0 and ln == 0:
            break  # zero-triplet terminator
        segs.append(CopySegment(src, dst, ln))
        off += 12
    return segs


def _ascii(window: bytes) -> str:
    m = _LABEL_RE.match(window)
    return m.group().decode("latin1").strip() if m else ""


def parse_boot_header(data: bytes, code_base: int = CODE_BASE) -> BootHeader:
    """Parse the code-bank boot header. Pointers are read big-endian."""
    def u32(off: int) -> int:
        if off + 4 > len(data):
            return 0
        return struct.unpack_from(">I", data, off)[0]

    label = _ascii(data[code_base:code_base + 0x20])
    dm = _DATE_RE.search(label.encode("latin1"))
    date = dm.group().decode("latin1") if dm else None

    content_end = u32(code_base + 0x20)
    overlay_base = u32(code_base + 0x24)
    pn_field = data[code_base + 0x28:code_base + 0x34]
    pm = _PN_RE.search(pn_field)
    asw_pn = pm.group().decode("latin1") if pm else None
    cal_ptr = u32(code_base + 0x3C)

    tbl = _find_table(data, code_base)
    segs = _parse_table(data, tbl, code_base) if tbl is not None else []
    return BootHeader(
        code_base=code_base, build_label=label, build_date=date, asw_pn=asw_pn,
        content_end=content_end, overlay_base=overlay_base, cal_pointer=cal_ptr,
        table_offset=tbl, segments=segs,
    )
