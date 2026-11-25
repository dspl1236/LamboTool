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
from typing import List, Optional, Tuple

from .image import EngineImage
from .mapdef import DTYPES, Axis, MapDef, MapSet, dtype_fmt, dtype_size
from .scaling import (
    DATA_APPLY_THRESHOLD,
    QUANTITIES,
    ScaleGuess,
    guess_axis,
    guess_data,
)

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
    guess: Optional[ScaleGuess] = None      # heuristic quantity / unit / scaling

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
              max_len: int = DEFAULT_MAX_AXIS,
              scale: bool = True) -> List[AxisCand]:
    """Return non-overlapping strictly-increasing runs (breakpoint-axis shaped),
    longest-first-greedy across element types. With ``scale`` each kept run gets
    a heuristic quantity/unit/scaling guess (:func:`lambotool.calib.scaling.guess_axis`)."""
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
            min_step = None
            while j + 1 < n and arr[j + 1] > arr[j]:
                step = arr[j + 1] - arr[j]
                # An anomalous jump ends the run — this is where a mis-read
                # signed axis (e.g. a sub-zero temp read as a huge u16) or a fill
                # boundary would otherwise bridge into an adjacent region.
                if min_step is not None and step > 32 * min_step and step > 2000:
                    break
                min_step = step if min_step is None else min(min_step, step)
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
    kept.sort(key=lambda c: c.address)
    if scale:
        for c in kept:
            c.guess = guess_axis(c.values, c.dtype)
    return kept


def _populated(data: bytes, addr: int, length: int) -> bool:
    """True if the region holds any non-0xFF byte (not fully erased flash)."""
    return any(b != 0xFF for b in data[addr:addr + length])


def _axis(cand: AxisCand, role: str) -> Axis:
    g = cand.guess
    if g is not None and g.applies:
        return Axis(name=g.quantity or role, address=cand.address, count=cand.count,
                    dtype=cand.dtype, factor=g.factor, offset=g.offset, unit=g.unit)
    return Axis(name=role, address=cand.address, count=cand.count, dtype=cand.dtype)


def _table_name(prefix: str, addr: int, *cands: AxisCand) -> str:
    """Name a table after the quantities of its (confidently-guessed) axes."""
    quals = [c.guess.quantity for c in cands
             if c.guess is not None and c.guess.applies and c.guess.quantity]
    tag = "_".join(quals)
    return f"{prefix}_{tag}_{addr:06X}" if tag else f"{prefix}_{addr:06X}"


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
                    name=_table_name("map", zaddr, a, b), address=zaddr, kind="map",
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
                name=_table_name("curve", zaddr, a), address=zaddr, kind="curve",
                dtype=data_dtype, rows=1, cols=a.count, x_axis=_axis(a, "x"),
                source="structural",
                note=f"axis-anchored 2D: x@0x{a.address:06X}[{a.count}] (heuristic)"))
    return maps


def _raw_grid(m: MapDef, data: bytes) -> List[List[int]]:
    """The map's raw (unscaled) cell values as a rows x cols grid, or [] if it
    runs past the image."""
    fmt = dtype_fmt(m.dtype, m.endian)
    sz = dtype_size(m.dtype)
    if m.address + m.rows * m.cols * sz > len(data):
        return []
    off = m.address
    grid: List[List[int]] = []
    for _ in range(m.rows):
        row: List[int] = []
        for _ in range(m.cols):
            row.append(struct.unpack_from(fmt, data, off)[0])
            off += sz
        grid.append(row)
    return grid


def score_map(m: MapDef, data: bytes) -> float:
    """Heuristic quality score in [0, 1]: how map-like a candidate is. Rewards a
    smooth data surface (adjacent cells change little relative to the range),
    axes carrying a unit guess, and classic engine-map axis pairings; penalises
    constant or oddly-sized blocks."""
    grid = _raw_grid(m, data)
    flat = [v for row in grid for v in row]
    if not flat:
        return 0.0
    rng = max(flat) - min(flat)
    adj: List[int] = []
    for row in grid:
        adj += [abs(b - a) for a, b in zip(row, row[1:])]
    for r in range(len(grid) - 1):
        adj += [abs(grid[r + 1][c] - grid[r][c]) for c in range(len(grid[0]))]
    if rng == 0 or not adj:
        smooth = 0.0                       # constant block: not an interesting map
    else:
        thr = rng / 4
        smooth = sum(1 for d in adj if d <= thr) / len(adj)
    xu = 1 if (m.x_axis is not None and m.x_axis.unit) else 0
    yu = 1 if (m.y_axis is not None and m.y_axis.unit) else 0
    axis_ev = (xu + yu) / 2 if m.kind == "map" else float(xu)
    names = {m.x_axis.name if m.x_axis else "", m.y_axis.name if m.y_axis else ""}
    if "rpm" in names and names & {"percent", "temperature", "pressure", "load"}:
        pair = 1.0
    elif "rpm" in names:
        pair = 0.5
    else:
        pair = 0.0
    cells = m.rows * m.cols
    geom = 1.0 if 4 <= cells <= 1024 else (0.5 if cells <= 4096 else 0.2)
    return round(0.45 * smooth + 0.25 * axis_ev + 0.15 * pair + 0.15 * geom, 3)


def rank_and_dedupe(maps: List[MapDef], data: bytes) -> List[MapDef]:
    """Score every candidate, then keep the highest-scoring set whose data byte
    ranges do not overlap, returned best-first. Each kept map's ``score`` is set
    and appended to its note."""
    scored = sorted(((score_map(m, data), m) for m in maps), key=lambda t: -t[0])
    kept: List[MapDef] = []
    occupied: List[Tuple[int, int]] = []
    for s, m in scored:
        lo, hi = m.address, m.address + m.raw_length
        if any(not (hi <= a or b <= lo) for a, b in occupied):
            continue                       # data overlaps a better-scored map
        m.score = s
        m.note = f"{m.note} | score {s:.2f}".lstrip(" |")
        kept.append(m)
        occupied.append((lo, hi))
    return kept


def _apply_data_unit(m: MapDef, data: bytes) -> None:
    """Guess and (above the data threshold) apply a unit/scaling to a table's
    DATA, from its confidently-identified axes plus the data's value range."""
    axis_q = {ax.name for ax in (m.x_axis, m.y_axis)
              if ax is not None and ax.name in QUANTITIES}
    if not axis_q:
        return
    flat = [v for row in _raw_grid(m, data) for v in row]
    if not flat:
        return
    dg = guess_data(axis_q, min(flat), max(flat), m.kind == "map")
    if dg is None:
        return
    applied = dg.confidence >= DATA_APPLY_THRESHOLD
    tag = "" if applied else " (hint)"
    m.note = (f"{m.note} | data~{dg.quantity} [{dg.unit}] "
              f"c={dg.confidence:.2f}{tag}").lstrip(" |")
    if applied:
        m.unit, m.factor, m.offset = dg.unit, dg.factor, dg.offset


def find_maps(image: EngineImage, *, data_dtype: str = "u16",
              min_axis: int = DEFAULT_MIN_AXIS,
              max_axis: int = DEFAULT_MAX_AXIS,
              scale: bool = True) -> Tuple[MapSet, List[AxisCand]]:
    """Find candidate 2D/3D maps in one image's calibration bank. With ``scale``,
    each axis gets a heuristic quantity/unit/scaling guess and tables are named
    after their axes. Candidates are scored, de-duplicated by data byte-range and
    returned best-first. Returns the :class:`MapSet` and the axis candidates."""
    if data_dtype not in DTYPES:
        raise ValueError(f"unknown data dtype {data_dtype!r}")
    start, end = image.cal_base, image.cal_end
    axes = find_axes(image.data, start, end, min_len=min_axis, max_len=max_axis,
                     scale=scale)
    found = find_tables(image.data, axes, end, data_dtype=data_dtype)
    if scale:
        for m in found:
            _apply_data_unit(m, image.data)
    maps = rank_and_dedupe(found, image.data)
    n2d = sum(1 for m in maps if m.kind == "curve")
    n3d = sum(1 for m in maps if m.kind == "map")
    scaled = sum(1 for a in axes if a.guess is not None and a.guess.applies)
    ms = MapSet(image_size=image.device_size,
                note=f"structural map finder: {len(axes)} axis candidate(s) "
                     f"({scaled} scaled), {len(maps)} table(s) kept of {len(found)} "
                     f"({n2d} 2D + {n3d} 3D), ranked by quality")
    ms.maps = maps
    return ms, axes
