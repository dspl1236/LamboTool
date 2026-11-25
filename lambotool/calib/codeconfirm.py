"""
lambotool.calib.codeconfirm
==========================
Confirm map-finder candidates with the Book-E **code-pointer analysis**: a table
the code actually reaches is a real table, not a coincidence of the structural
heuristics. Two access patterns are decoded from the code bank:

* **absolute** — the ``lis``/``addis`` + ``ori``/``addi`` idiom that materialises
  a full 32-bit address (:func:`lambotool.calib.analyzer.const_loads`);
* **base-relative** — a base is loaded into a register and a map is read as
  ``lhz/lwz/lbz rD, offset(rB)``; a tiny linear register tracker recovers the
  effective address ``reg[rB] + offset``.

Every effective address that lands in the calibration region is collected; a
discovered map whose data or an axis address is reached gets a ``code-ref`` note
and a score boost. Flash maps at file offsets on this ECU (``addr == offset``,
verified by the analyzer), so these are directly comparable.

Finding on ``470909049``
------------------------
It does **not** confirm individual maps here, and that is itself a result: the
code loads the cal base once (``0x1C0000``) and reads maps via a base register
plus a **runtime index** (indexed loads), so individual map addresses are never
materialised in code. Static per-map confirmation therefore cannot resolve them
on this ECU — :func:`confirm_by_code` reports that honestly. The capability still
works for ECUs/images that use absolute or simple base-relative addressing.
"""

from __future__ import annotations

import bisect
import struct
from dataclasses import dataclass
from typing import List, Optional, Set, Tuple

from .analyzer import const_loads
from .image import EngineImage
from .mapdef import MapSet

# D-form loads: lwz/lwzu, lbz/lbzu, lhz/lhzu, lha/lhau.
_LOAD_OPS = frozenset({32, 33, 34, 35, 40, 41, 42, 43})


def _s16(imm: int) -> int:
    return imm - 0x10000 if imm & 0x8000 else imm


def _base_relative_refs(data: bytes, start: int, end: int, lo: int, hi: int) -> Set[int]:
    """Effective addresses of ``offset(rBase)`` loads whose base register holds a
    tracked value and whose result lands in ``[lo, hi)``. A linear tracker follows
    the ``addis``/``addi``/``ori`` idiom; a load clobbers its target register."""
    reg: dict = {}
    refs: Set[int] = set()
    end = min(end, len(data) - (len(data) & 3))
    for off in range(start, end - 3, 4):
        w = struct.unpack_from(">I", data, off)[0]
        op = w >> 26
        d, a, imm = (w >> 21) & 0x1F, (w >> 16) & 0x1F, w & 0xFFFF
        if op == 15:                                  # addis
            reg[d] = ((reg.get(a, 0) if a else 0) + (imm << 16)) & 0xFFFFFFFF
        elif op == 14:                                # addi
            reg[d] = ((reg.get(a, 0) if a else 0) + _s16(imm)) & 0xFFFFFFFF
        elif op == 24:                                # ori rA,rS,UIMM
            reg[a] = (reg.get(d, 0) | imm) & 0xFFFFFFFF
        elif op in _LOAD_OPS:
            if a != 0 and a in reg:
                ea = (reg[a] + _s16(imm)) & 0xFFFFFFFF
                if lo <= ea < hi:
                    refs.add(ea)
            reg.pop(d, None)                          # loaded value is data, not an address
    return refs


def analyze_code_access(image: EngineImage, *, lo: Optional[int] = None,
                        hi: Optional[int] = None) -> Tuple[Set[int], Set[int]]:
    """Return ``(absolute, base_relative)`` sets of calibration-region addresses
    the code reaches over ``[lo, hi)`` (default: cal bank)."""
    lo = image.cal_base if lo is None else lo
    hi = image.cal_end if hi is None else hi
    absolute = {c.value for c in const_loads(image.data, image.code_base, image.cal_base)
                if lo <= c.value < hi}
    based = _base_relative_refs(image.data, image.code_base, image.cal_base, lo, hi)
    return absolute, based


def code_referenced_addresses(image: EngineImage, *, lo: Optional[int] = None,
                              hi: Optional[int] = None) -> Set[int]:
    """All calibration-region addresses the code reaches (absolute | base-relative)."""
    absolute, based = analyze_code_access(image, lo=lo, hi=hi)
    return absolute | based


def _near(sorted_refs: List[int], addr: int, tol: int) -> bool:
    if not sorted_refs:
        return False
    i = bisect.bisect_left(sorted_refs, addr)
    return any(0 <= j < len(sorted_refs) and abs(sorted_refs[j] - addr) <= tol
               for j in (i - 1, i))


@dataclass
class CodeConfirm:
    confirmed: int
    total: int
    absolute: int          # absolute cal pointers the code builds
    based: int             # base-relative cal accesses resolved

    @property
    def resolvable(self) -> bool:
        """Whether code addressing even exposes per-map addresses here."""
        return (self.absolute + self.based) > 2    # > just the cal-base/end


def confirm_by_code(mapset: MapSet, image: EngineImage, *, tol: int = 0,
                    boost: float = 0.1) -> CodeConfirm:
    """Mark each map whose data or axis address the code reaches (``code-ref``
    note + score boost). Returns a :class:`CodeConfirm` with the counts and the
    absolute / base-relative access breakdown."""
    absolute, based = analyze_code_access(image)
    refs = sorted(absolute | based)
    confirmed = 0
    for m in mapset.maps:
        addrs = [m.address]
        for ax in (m.x_axis, m.y_axis):
            if ax is not None and ax.address is not None:
                addrs.append(ax.address)
        if any(_near(refs, a, tol) for a in addrs):
            confirmed += 1
            m.note = f"{m.note} | code-ref".lstrip(" |")
            m.score = min(1.0, round(m.score + boost, 3))
    return CodeConfirm(confirmed, len(mapset.maps), len(absolute), len(based))
