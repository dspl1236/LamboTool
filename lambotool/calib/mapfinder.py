"""
lambotool.calib.mapfinder
=========================
Structural, **single-image** calibration map finder — the standalone-tuning-tool
counterpart to :mod:`lambotool.calib.diffscan` (which needs several variants).

It works bottom-up from the bytes of one cal bank:

1. find **axis candidates** — strictly-increasing runs of a numeric type (the
   breakpoint axes of RPM / load / temperature etc.);
2. find **tables anchored on them** — a data block right after an axis is a
   **2D** curve; two adjacent axes followed by a ``rows x cols`` block is a
   **3D** map (the classic ``[x-axis][y-axis][z-grid]`` Bosch/Marelli layout).

Everything is emitted as :class:`lambotool.calib.mapdef.MapDef` (``source =
"structural"``), so the candidates flow straight into the JSON/XDF export, the
Funktionsrahmen labeller and the GUI editor. These are **heuristic candidates**
to curate, not confirmed maps — no disassembly or code-pointer analysis is done.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field
from typing import List, Tuple

from .image import EngineImage
from .mapdef import DTYPES, Axis, MapDef, MapSet, dtype_fmt, dtype_size

AXIS_DTYPES = ("u16", "s16", "u8")
DEFAULT_MIN_AXIS = 6
DEFAULT_MAX_AXIS = 40
MAX_CELLS = 4096          # skip absurd z-grids (not a real map)


@dataclass
class AxisCand:
    address: int
    dtype: str
    count: int
    values: List[int] = field(default_factory=list)

    @property
    def byte_len(self) -> int:
        return self.count * dtype_size(self.dtype)


def _is_fill(values: List[int], dtype: str) -> bool:
    """True if the run looks like erased flash (contains the all-ones sentinel)."""
    size = dtype_size(dtype)
    sentinel_u = (1 << (size * 8)) - 1
    return sentinel_u in values or -1 in values


def find_axes(data: bytes, start: int, end: int, *,
              dtypes: Tuple[str, ...] = AXIS_DTYPES,
              min_len: int = DEFAULT_MIN_AXIS,
              max_len: int = DEFAULT_MAX_AXIS) -> List[AxisCand]:
    """Return non-overlapping strictly-increasing runs (breakpoint-axis shaped),
    longest-first-greedy across all element types and alignments."""
    cands: List[AxisCand] = []
    for dtype in dtypes:
        size = dtype_size(dtype)
        code = dtype_fmt(dtype, "be")[1:]
        # Natural (word) alignment only: ECU calibration tables are aligned, and
        # mis-aligned reads bridge the 0xFF-fill boundary into bogus runs (e.g.
        # 0xFF00 -> -256). ``start`` (the cal base) is word-aligned. u8 covers
        # every byte regardless.
        base = start
        n = (end - base) // size
        if n < min_len:
            continue
        arr = struct.unpack_from(f">{n}{code}", data, base)
        i = 0
        while i < n - 1:
            j = i
            while j + 1 < n and arr[j + 1] > arr[j]:
                j += 1
            run = j - i + 1
            if min_len <= run <= max_len:
                vals = list(arr[i:j + 1])
                if not _is_fill(vals, dtype):
                    cands.append(AxisCand(base + i * size, dtype, run, vals))
            i = j + 1 if j > i else i + 1
    # greedy: keep the longest runs, drop anything overlapping an accepted one
    kept: List[AxisCand] = []
    for c in sorted(cands, key=lambda c: (-c.byte_len, c.address)):
        a0, a1 = c.address, c.address + c.byte_len
        if any(not (a1 <= k.address or k.address + k.byte_len <= a0) for k in kept):
            continue
        kept.append(c)
    return sorted(kept, key=lambda c: c.address)


def _populated(data: bytes, addr: int, length: int) -> bool:
    """True if the region holds any non-0xFF byte (not fully erased flash)."""
    return any(b != 0xFF for b in data[addr:addr + length])


def _axis(cand: AxisCand, name: str) -> Axis:
    return Axis(name=name, address=cand.address, count=cand.count, dtype=cand.dtype)


def find_tables(data: bytes, axes: List[AxisCand], end: int, *,
                data_dtype: str = "u16") -> List[MapDef]:
    """Find 2D curves and 3D maps anchored on the axis candidates."""
    by_addr = {a.address: a for a in axes}
    ds = dtype_size(data_dtype)
    maps: List[MapDef] = []
    consumed: set = set()        # axis addresses already used as a map's y-axis
    for a in sorted(axes, key=lambda x: x.address):
        if a.address in consumed:
            continue
        after = a.address + a.byte_len
        b = by_addr.get(after)
        if b is not None and b.address not in consumed:     # two adjacent axes -> 3D
            zaddr = b.address + b.byte_len
            cells = a.count * b.count
            zlen = cells * ds
            if cells <= MAX_CELLS and zaddr + zlen <= end and _populated(data, zaddr, zlen):
                maps.append(MapDef(
                    name=f"map_{zaddr:06X}", address=zaddr, kind="map",
                    dtype=data_dtype, rows=b.count, cols=a.count,
                    x_axis=_axis(a, "x"), y_axis=_axis(b, "y"), source="structural",
                    note=f"axis-anchored 3D: x@0x{a.address:06X}[{a.count}] "
                         f"y@0x{b.address:06X}[{b.count}] (heuristic)"))
                consumed.add(b.address)
                continue
        zaddr = after                                       # data after one axis -> 2D
        zlen = a.count * ds
        if zaddr + zlen <= end and _populated(data, zaddr, zlen) and zaddr not in by_addr:
            maps.append(MapDef(
                name=f"curve_{zaddr:06X}", address=zaddr, kind="curve",
                dtype=data_dtype, rows=1, cols=a.count, x_axis=_axis(a, "x"),
                source="structural",
                note=f"axis-anchored 2D: x@0x{a.address:06X}[{a.count}] (heuristic)"))
    return maps


def find_maps(image: EngineImage, *, data_dtype: str = "u16",
              min_axis: int = DEFAULT_MIN_AXIS,
              max_axis: int = DEFAULT_MAX_AXIS) -> Tuple[MapSet, List[AxisCand]]:
    """Find candidate 2D/3D maps in one image's calibration bank. Returns the
    :class:`MapSet` of candidates and the axis candidates behind them."""
    if data_dtype not in DTYPES:
        raise ValueError(f"unknown data dtype {data_dtype!r}")
    start, end = image.cal_base, image.cal_end
    axes = find_axes(image.data, start, end, min_len=min_axis, max_len=max_axis)
    maps = find_tables(image.data, axes, end, data_dtype=data_dtype)
    n2d = sum(1 for m in maps if m.kind == "curve")
    n3d = sum(1 for m in maps if m.kind == "map")
    ms = MapSet(image_size=image.device_size,
                note=f"structural map finder: {len(axes)} axis candidate(s), "
                     f"{n2d} 2D + {n3d} 3D table(s)")
    ms.maps = maps
    return ms, axes
