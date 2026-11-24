"""
lambotool.calib.analyzer
========================
A light Book-E (classic PowerPC, big-endian) static analyzer for the engine
code bank — enough to locate data tables and the routines that reference them,
without a full disassembler. An optional Capstone backend (``pip install
lambotool[analyze]``) adds human-readable disassembly for closer inspection; the
core here is pure-stdlib.

What it does
------------
* :func:`find_crc_tables` — detect an embedded 256-entry CRC-32 lookup table and
  report its polynomial / reflection / endianness. A reflected ``0x04C11DB7``
  table is the zlib/ISO-HDLC convention; the non-reflected form is the
  Bosch/MPEG-2 convention. This pins the *algorithm family* straight from data.
* :func:`const_loads`, :func:`xrefs_to` — decode the PowerPC address-building
  idiom (``lis``/``addis`` + ``ori``/``addi``) so you can find every code site
  that materialises a given address (e.g. a table base), i.e. its routines.
* :func:`stored_pointers`, :func:`call_sites` — find where a routine's address is
  stored as a pointer (vector/jump tables) or reached by ``bl``.
* :func:`analyze_checksum` — ties the above together into an honest summary of
  the ECU's CRC facility.

Findings on ``470909049`` (grounded on real images, build ``L0B71B00``)
----------------------------------------------------------------------
* A reflected CRC-32/``0x04C11DB7`` table sits in the code bank (``0x1135C8`` on
  ``L0B71B00``); the per-byte update loop that reads it is at ``0x1139D4`` and
  the init (``li r0,-1`` -> ``0xFFFFFFFF``) and finish (``not`` -> final-xor
  ``0xFFFFFFFF``) stubs sit just before/after it. Algorithm = **standard zlib
  CRC-32** (:func:`lambotool.calib.checksum.crc32_zlib`).
* That update routine is listed in a **flash-driver routine table** (``(code,
  len, desc)`` triplets, e.g. ``0x12DF70`` on ``L0B71B00``), i.e. the CRC is a
  *programming-time* facility (verify transferred blocks while flashing),
  **not** a boot-time integrity check over a fixed region. This is why no stored
  CRC word matches a fixed code/cal region in the static image
  (:func:`lambotool.calib.checksum.scan_stored` returns nothing) — the CRC is
  computed over the downloaded blocks during programming, not stored in-image.
* Internal code pointers equal **flash file offsets** (flash mapped at ``0x0``):
  the ``addis 0x11``/``addi 0x35C8`` pair builds exactly ``0x1135C8``, and the
  routine pointer stored in the table equals the routine's file offset. So the
  ``VIRT_BASE = 0x400000`` guess in :mod:`lambotool.calib.image` does **not**
  hold for this ECU; the analyzer treats address == offset (verified).
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

from .checksum import BOSCH_POLY, _crc32_table
from .image import CAL_BASE, CODE_BASE, EngineImage

# Common CRC-32 polynomials worth probing (poly, label).
_CRC_POLYS: Tuple[Tuple[int, str], ...] = (
    (0x04C11DB7, "CRC-32"),       # IEEE 802.3 / zlib / MPEG-2 / Bosch family
    (0x1EDC6F41, "CRC-32C"),      # Castagnoli
    (0xA833982B, "CRC-32D"),
    (0x814141AB, "CRC-32Q"),
)


def _s16(imm: int) -> int:
    """Sign-extend a 16-bit immediate."""
    return struct.unpack(">h", struct.pack(">H", imm & 0xFFFF))[0]


# ── CRC-table detection ──────────────────────────────────────────────────────

@dataclass(frozen=True)
class CrcTable:
    """A 256-entry CRC-32 lookup table found embedded in the image."""
    offset: int
    poly: int
    reflect: bool
    endian: str          # "BE" or "LE"
    label: str           # e.g. "CRC-32"

    @property
    def end(self) -> int:
        return self.offset + 256 * 4

    @property
    def algo_family(self) -> str:
        """The :mod:`checksum` ALGOS key implied by (poly, reflect), or ""."""
        if self.poly == BOSCH_POLY:
            return "crc32_zlib" if self.reflect else "crc32_bosch"
        return ""


def _serialise_table(poly: int, reflect: bool, endian: str) -> bytes:
    table = _crc32_table(poly, reflect)
    fmt = ">I" if endian == "BE" else "<I"
    return b"".join(struct.pack(fmt, v) for v in table)


def find_crc_tables(data: bytes,
                    polys: Sequence[Tuple[int, str]] = _CRC_POLYS) -> List[CrcTable]:
    """Find every embedded 256-entry CRC-32 table in ``data``.

    For each candidate polynomial, both the reflected and non-reflected tables
    are generated and searched for, in both byte orders — an exact 1024-byte
    match is definitive.
    """
    found: List[CrcTable] = []
    for poly, label in polys:
        for reflect in (False, True):
            for endian in ("BE", "LE"):
                blob = _serialise_table(poly, reflect, endian)
                start = 0
                while True:
                    i = data.find(blob, start)
                    if i == -1:
                        break
                    found.append(CrcTable(i, poly, reflect, endian, label))
                    start = i + 1
    found.sort(key=lambda t: t.offset)
    return found


# ── PowerPC constant / address materialisation ───────────────────────────────

@dataclass(frozen=True)
class ConstLoad:
    """A site where the code builds a 32-bit constant into a register."""
    offset: int          # offset of the finalising instruction
    reg: int
    value: int
    form: str            # "li", "lis+ori", "lis+addi"


def const_loads(data: bytes, start: int, end: int) -> List[ConstLoad]:
    """Decode the ``lis``/``addis`` + ``ori``/``addi`` (and bare ``li``) idiom in
    ``[start, end)`` and return each fully materialised constant.

    A tiny register tracker follows ``addis`` into a following ``ori``/``addi``
    on the same register; ``addi rD, 0, imm`` (``li``) is emitted directly.
    """
    reg: Dict[int, int] = {}
    out: List[ConstLoad] = []
    end = min(end, len(data) - (len(data) & 3))
    for off in range(start, end - 3, 4):
        w = struct.unpack_from(">I", data, off)[0]
        op = w >> 26
        if op == 15:                                  # addis rD,rA,SIMM
            d, a, imm = (w >> 21) & 0x1F, (w >> 16) & 0x1F, w & 0xFFFF
            reg[d] = ((reg.get(a, 0) if a else 0) + (imm << 16)) & 0xFFFFFFFF
        elif op == 14:                                # addi rD,rA,SIMM (li if rA=0)
            d, a, imm = (w >> 21) & 0x1F, (w >> 16) & 0x1F, w & 0xFFFF
            val = ((reg.get(a, 0) if a else 0) + _s16(imm)) & 0xFFFFFFFF
            reg[d] = val
            if a == 0:
                out.append(ConstLoad(off, d, val, "li"))
            elif a == d:
                out.append(ConstLoad(off, d, val, "lis+addi"))
        elif op == 24:                                # ori rA,rS,UIMM
            s, a, imm = (w >> 21) & 0x1F, (w >> 16) & 0x1F, w & 0xFFFF
            val = (reg.get(s, 0) | imm) & 0xFFFFFFFF
            reg[a] = val
            if a == s:
                out.append(ConstLoad(off, a, val, "lis+ori"))
    return out


def xrefs_to(data: bytes, target: int,
             start: int = CODE_BASE, end: Optional[int] = None) -> List[ConstLoad]:
    """Every code site in ``[start, end)`` that materialises the address
    ``target`` (via the ``lis``+``ori``/``addi`` idiom)."""
    if end is None:
        end = CAL_BASE
    return [c for c in const_loads(data, start, end) if c.value == target]


def stored_pointers(data: bytes, target: int) -> List[int]:
    """Offsets where ``target`` is stored as a big-endian 32-bit pointer
    (vector/jump tables)."""
    needle = struct.pack(">I", target & 0xFFFFFFFF)
    out: List[int] = []
    start = 0
    while True:
        i = data.find(needle, start)
        if i == -1:
            break
        if i % 4 == 0:            # pointer tables are word-aligned
            out.append(i)
        start = i + 1
    return out


def call_sites(data: bytes, target: int,
               start: int = CODE_BASE, end: Optional[int] = None) -> List[int]:
    """Offsets of ``bl`` (branch-and-link) instructions that call ``target``
    (relative form), within ``[start, end)``."""
    if end is None:
        end = CAL_BASE
    end = min(end, len(data) - (len(data) & 3))
    out: List[int] = []
    for off in range(start, end - 3, 4):
        w = struct.unpack_from(">I", data, off)[0]
        if (w >> 26) != 18 or not (w & 1):            # b-form, LK=1
            continue
        li = w & 0x03FFFFFC
        if li & 0x02000000:
            li -= 0x04000000
        tgt = li if (w & 2) else (off + li) & 0xFFFFFFFF   # AA=1 absolute else rel
        if tgt == target:
            out.append(off)
    return out


# ── optional Capstone disassembly ─────────────────────────────────────────────

def has_capstone() -> bool:
    try:
        import capstone  # noqa: F401
        return True
    except Exception:
        return False


def disassemble(data: bytes, offset: int, count: int = 32,
                addr: Optional[int] = None) -> List[str]:
    """Disassemble ``count`` instructions starting at file ``offset`` using
    Capstone (big-endian 32-bit PowerPC). Addresses equal file offsets on this
    ECU, so ``addr`` defaults to ``offset``.

    Raises :class:`RuntimeError` with an install hint if Capstone is absent.
    """
    try:
        import capstone
    except Exception as exc:                          # pragma: no cover
        raise RuntimeError(
            "disassembly needs Capstone: pip install lambotool[analyze]"
        ) from exc
    md = capstone.Cs(capstone.CS_ARCH_PPC,
                     capstone.CS_MODE_32 | capstone.CS_MODE_BIG_ENDIAN)
    base = offset if addr is None else addr
    end = min(offset + count * 4, len(data))
    lines: List[str] = []
    for insn in md.disasm(bytes(data[offset:end]), base):
        lines.append("0x%06X:  %-8s %s" % (insn.address, insn.mnemonic, insn.op_str))
    return lines


# ── high-level checksum analysis ──────────────────────────────────────────────

@dataclass
class ChecksumAnalysis:
    crc_tables: List[CrcTable] = field(default_factory=list)
    algo_family: Optional[str] = None       # checksum.ALGOS key, if a known table
    routine_sites: List[ConstLoad] = field(default_factory=list)
    vectored_at: List[int] = field(default_factory=list)  # ptr-table slots
    programming_time: bool = False
    note: str = ""


def analyze_checksum(image: EngineImage) -> ChecksumAnalysis:
    """Locate the ECU's CRC facility and summarise it honestly.

    Finds the embedded CRC table(s), the routine(s) that reference the table, and
    whether such a routine is listed in a pointer table (a driver vector table).
    It does *not* fabricate a stored-checksum region: on ``470909049`` the CRC is
    a programming-time facility (see the module docstring), so there is no fixed
    in-image checksum word to correct.
    """
    data = image.data
    res = ChecksumAnalysis()
    res.crc_tables = find_crc_tables(data)
    if not res.crc_tables:
        res.note = "no embedded CRC-32 table found"
        return res

    for t in res.crc_tables:
        res.routine_sites.extend(xrefs_to(data, t.offset))
        if t.algo_family and res.algo_family is None:
            res.algo_family = t.algo_family

    # A routine that references the table is the CRC code; see if its enclosing
    # routine is listed in a pointer table. We probe a small span of likely
    # routine entry points at/just before each xref site.
    for site in res.routine_sites:
        for guess in range(site.offset, max(CODE_BASE, site.offset - 0x80), -4):
            slots = stored_pointers(data, guess)
            if slots:
                res.vectored_at.extend(slots)
                res.programming_time = True
                break

    fam = res.algo_family or "unknown CRC-32"
    if res.programming_time:
        res.note = (
            f"{fam}: CRC table + routine found, and the routine is listed in a "
            f"pointer/driver table -> programming-time CRC (verify transferred "
            f"blocks while flashing), not a stored in-image checksum. This is why "
            f"scan_stored finds no matching region word."
        )
    else:
        res.note = (
            f"{fam}: CRC table + {len(res.routine_sites)} referencing site(s) "
            f"found; routine not seen in a pointer table (inspect with --disasm)."
        )
    return res
