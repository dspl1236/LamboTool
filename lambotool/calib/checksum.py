"""
lambotool.calib.checksum
========================
Checksum primitives and a region/spec model for the engine flash image.

All code here is LamboTool-original. The CRC-32 is a plain, general
implementation parameterised by (polynomial, init, input/output reflection,
final xor); the Bosch-family CRC uses the well-known polynomial ``0x04C11DB7``
(a published constant, re-derived here — no third-party code). Nothing about a
*specific* OEM checksum layout is assumed: the image's real content extent comes
from the boot header (:mod:`lambotool.calib.bootheader`), and
:func:`scan_stored` is an honest locator that computes a battery of algorithms
over candidate regions and reports where — if anywhere — a matching value is
actually stored in the image.

Status note: the Lamborghini engine ECU (``470909049``) does **not** carry the
classic Bosch ERCOSEK ``AFFE0815`` / ``5A5A5A5A CCCCCCCC`` markers (verified
across variants), and no stored checksum matches a common algorithm over the
obvious code/cal regions. Confirming the exact on-ECU checksum algorithm and
storage slot needs the checksum routine disassembled (a later analyzer slice);
until then this module provides correct primitives, a generic compute/apply
framework, and the locator — not a false "verified" result.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional, Sequence, Tuple

# ── CRC-32 (general, table-driven, LamboTool-original) ───────────────────────

BOSCH_POLY = 0x04C11DB7   # published CRC-32 polynomial (MPEG-2 / Bosch family)


def _crc32_table(poly: int, reflect: bool) -> Tuple[int, ...]:
    """Build a 256-entry CRC-32 table for ``poly`` (reflected or not)."""
    table = []
    if reflect:
        rpoly = _reflect(poly, 32)
        for n in range(256):
            c = n
            for _ in range(8):
                c = (c >> 1) ^ rpoly if c & 1 else c >> 1
            table.append(c & 0xFFFFFFFF)
    else:
        for n in range(256):
            c = n << 24
            for _ in range(8):
                c = ((c << 1) ^ poly) & 0xFFFFFFFF if c & 0x80000000 else (c << 1) & 0xFFFFFFFF
            table.append(c & 0xFFFFFFFF)
    return tuple(table)


def _reflect(value: int, width: int) -> int:
    out = 0
    for i in range(width):
        if value & (1 << i):
            out |= 1 << (width - 1 - i)
    return out


_TABLE_CACHE: Dict[Tuple[int, bool], Tuple[int, ...]] = {}


def crc32(data: bytes, poly: int = BOSCH_POLY, init: int = 0xFFFFFFFF,
          reflect: bool = False, xorout: int = 0x00000000) -> int:
    """General CRC-32.

    ``reflect`` reflects both the input bytes and the output (the common
    "reflected" convention, e.g. zlib/PKZIP). With ``reflect=False`` this is the
    big-endian MSB-first convention used by the Bosch/MPEG-2 family.
    """
    key = (poly, reflect)
    table = _TABLE_CACHE.get(key)
    if table is None:
        table = _TABLE_CACHE[key] = _crc32_table(poly, reflect)
    crc = init & 0xFFFFFFFF
    if reflect:
        for b in data:
            crc = table[(crc ^ b) & 0xFF] ^ (crc >> 8)
    else:
        for b in data:
            crc = table[((crc >> 24) ^ b) & 0xFF] ^ ((crc << 8) & 0xFFFFFFFF)
    return (crc ^ xorout) & 0xFFFFFFFF


def crc32_bosch(data: bytes) -> int:
    """CRC-32/MPEG-2 convention (poly 0x04C11DB7, init 0xFFFFFFFF, no reflect,
    no final xor) — the Bosch-family CRC."""
    return crc32(data, BOSCH_POLY, 0xFFFFFFFF, reflect=False, xorout=0)


def crc32_zlib(data: bytes) -> int:
    """CRC-32/ISO-HDLC (reflected, init 0xFFFFFFFF, final xor 0xFFFFFFFF) — the
    zlib/PKZIP convention."""
    return crc32(data, BOSCH_POLY, 0xFFFFFFFF, reflect=True, xorout=0xFFFFFFFF)


# ── additive / xor checksums ─────────────────────────────────────────────────

def sum8(data: bytes) -> int:
    return sum(data) & 0xFFFFFFFF


def sum16_be(data: bytes) -> int:
    s = 0
    for i in range(0, len(data) & ~1, 2):
        s += (data[i] << 8) | data[i + 1]
    return s & 0xFFFFFFFF


def sum32_be(data: bytes) -> int:
    s = 0
    for i in range(0, len(data) & ~3, 4):
        s += struct.unpack_from(">I", data, i)[0]
    return s & 0xFFFFFFFF


def xor32_be(data: bytes) -> int:
    x = 0
    for i in range(0, len(data) & ~3, 4):
        x ^= struct.unpack_from(">I", data, i)[0]
    return x & 0xFFFFFFFF


# name -> callable, for scan / CLI. All take bytes, return a 32-bit int.
ALGOS: Dict[str, Callable[[bytes], int]] = {
    "crc32_bosch": crc32_bosch,
    "crc32_zlib": crc32_zlib,
    "sum8": sum8,
    "sum16_be": sum16_be,
    "sum32_be": sum32_be,
    "xor32_be": xor32_be,
}


# ── region / spec model ──────────────────────────────────────────────────────

@dataclass(frozen=True)
class ChecksumRegion:
    """A half-open ``[start, end)`` byte range of the image to checksum."""
    name: str
    start: int
    end: int

    def slice(self, data: bytes) -> bytes:
        return data[self.start:self.end]

    def __post_init__(self):
        if self.end < self.start:
            raise ValueError(f"region {self.name}: end < start")


@dataclass
class ChecksumSpec:
    """A complete, verifiable checksum definition: which algorithm over which
    region(s), and where the result word is stored.

    This is the generic compute/verify/apply framework. No *confirmed* OEM spec
    for this ECU is shipped yet (see the module docstring); a spec is still
    useful for round-tripping your own patches and, once the on-ECU algorithm is
    recovered, for real correction.
    """
    name: str
    algo: str                       # key into ALGOS
    regions: List[ChecksumRegion]
    store_at: Optional[int] = None  # image offset of the stored u32
    store_be: bool = True           # stored big-endian (PowerPC default)
    note: str = ""

    def compute(self, data: bytes) -> int:
        fn = ALGOS[self.algo]
        blob = b"".join(r.slice(data) for r in self.regions)
        return fn(blob)

    def stored(self, data: bytes) -> Optional[int]:
        if self.store_at is None:
            return None
        fmt = ">I" if self.store_be else "<I"
        return struct.unpack_from(fmt, data, self.store_at)[0]

    def verify(self, data: bytes) -> bool:
        s = self.stored(data)
        return s is not None and s == self.compute(data)

    def apply(self, data: bytes) -> bytes:
        """Return a copy of ``data`` with the stored word set to the computed
        value. Requires ``store_at``."""
        if self.store_at is None:
            raise ValueError(f"spec {self.name}: no store_at to write")
        out = bytearray(data)
        fmt = ">I" if self.store_be else "<I"
        struct.pack_into(fmt, out, self.store_at, self.compute(data))
        return bytes(out)


# ── honest locator ───────────────────────────────────────────────────────────

@dataclass
class ScanHit:
    region: str
    algo: str
    value: int
    stored_at: int
    endian: str


def scan_stored(data: bytes, regions: Sequence[ChecksumRegion],
                algos: Optional[Sequence[str]] = None) -> List[ScanHit]:
    """Compute each ``algo`` over each ``region`` and report every offset in the
    image where that 32-bit value is actually stored (big- or little-endian).

    This does not assume any layout; it is a search instrument for pinning down
    the real checksum. An empty result means no common algorithm over those
    regions is stored as a plain word anywhere in the image.
    """
    names = list(algos) if algos else list(ALGOS)
    # index every 32-bit word in the image (2-byte stride catches odd alignment)
    be: Dict[int, int] = {}
    le: Dict[int, int] = {}
    for off in range(0, max(0, len(data) - 3), 2):   # -3 so the last 4-byte word (at len-4) is indexed
        be.setdefault(struct.unpack_from(">I", data, off)[0], off)
        le.setdefault(struct.unpack_from("<I", data, off)[0], off)
    hits: List[ScanHit] = []
    for r in regions:
        blob = r.slice(data)
        for a in names:
            v = ALGOS[a](blob)
            if v in (0, 0xFFFFFFFF):
                continue  # too common to be meaningful
            if v in be:
                hits.append(ScanHit(r.name, a, v, be[v], "BE"))
            if v in le:
                hits.append(ScanHit(r.name, a, v, le[v], "LE"))
    return hits


# ── CRC-32 forcing (restore a block's CRC-32 to a target by patching bytes) ───

def _gf2_solve(cols: Sequence[int], rhs: int) -> int:
    """Solve, over GF(2), for the subset of ``cols`` (32-bit vectors) whose XOR is
    ``rhs``. Returns a bitmask over ``cols`` (bit ``i`` set => include ``cols[i]``);
    raises :class:`ValueError` if ``rhs`` is not in their span."""
    piv: Dict[int, Tuple[int, int]] = {}
    for i, vec in enumerate(cols):
        v, m = vec, 1 << i
        while v:
            hb = v.bit_length() - 1
            if hb in piv:
                pv, pm = piv[hb]
                v ^= pv
                m ^= pm
            else:
                piv[hb] = (v, m)
                break
    r, x = rhs, 0
    while r:
        hb = r.bit_length() - 1
        if hb not in piv:
            raise ValueError("CRC target not reachable from these fixup bytes")
        pv, pm = piv[hb]
        r ^= pv
        x ^= pm
    return x


def force_crc32(data: bytes, offset: int, target: int, *, nbytes: int = 4) -> bytes:
    """Return a copy of ``data`` with the ``nbytes`` bytes at ``offset`` patched so
    that ``zlib.crc32`` of the whole buffer equals ``target`` (a 32-bit value).

    CRC-32 is affine over GF(2): changing a fixed set of message bits moves the
    output by an invertible linear map. This builds that 32-bit map for the chosen
    fixup window and solves it, so four bytes (32 unknowns) are enough for a 32-bit
    CRC. Used to restore a MED17/EDC17 block's **canonical** CRC-32 after a
    calibration edit — the generator reserves fixup bytes in each block's trailer
    for exactly this. The solver and the affine model are standard, re-derived
    here (no OEM / third-party code)."""
    import zlib
    if nbytes < 4 or not 0 <= offset <= len(data) - nbytes:
        raise ValueError("fixup window out of range (need >= 4 bytes in-bounds)")
    buf = bytearray(data)
    buf[offset:offset + nbytes] = b"\x00" * nbytes
    base = zlib.crc32(buf) & 0xFFFFFFFF
    f0 = zlib.crc32(bytes(len(buf))) & 0xFFFFFFFF
    z = bytearray(len(buf))
    cols = []
    for bit in range(nbytes * 8):
        bi, bj = divmod(bit, 8)
        z[offset + bi] = 1 << bj
        cols.append((zlib.crc32(z) & 0xFFFFFFFF) ^ f0)
        z[offset + bi] = 0
    x = _gf2_solve(cols, (target ^ base) & 0xFFFFFFFF)
    for bit in range(nbytes * 8):
        if x & (1 << bit):
            bi, bj = divmod(bit, 8)
            buf[offset + bi] |= (1 << bj)
    return bytes(buf)
