"""
Firmware-free tests for the single-image structural map finder
(:mod:`lambotool.calib.mapfinder`): a synthetic cal bank holding a known 3D map
(x-axis | y-axis | z-grid) and a 2D curve (x-axis | data) is recovered with the
right geometry and axes, and the non-monotonic data is not mistaken for axes.
"""

from __future__ import annotations

import struct

import pytest

from lambotool.calib.image import CAL_BASE, DEVICE_SIZE, EngineImage
from lambotool.calib.mapdef import Axis, MapDef
from lambotool.calib.mapfinder import (
    _apply_data_unit,
    find_axes,
    find_maps,
    rank_and_dedupe,
    score_map,
)


def _u16(buf: bytearray, off: int, values) -> None:
    for i, v in enumerate(values):
        struct.pack_into(">H", buf, off + i * 2, v & 0xFFFF)


def _image() -> EngineImage:
    buf = bytearray(b"\xff" * DEVICE_SIZE)
    # 3D map: x-axis(8) | y-axis(6) | z-grid(6x8=48). z is non-monotonic and its
    # first value drops below the y-axis so the increasing run breaks cleanly.
    _u16(buf, CAL_BASE + 0x1000, [100, 200, 300, 400, 500, 600, 700, 800])
    _u16(buf, CAL_BASE + 0x1010, [10, 20, 30, 40, 50, 60])
    _u16(buf, CAL_BASE + 0x101C, [5, 8] * 24)
    # 2D curve: x-axis(7) | data(7). data[0] < x-axis[-1] so the run breaks.
    _u16(buf, CAL_BASE + 0x2000, [1, 2, 3, 4, 5, 6, 7])
    _u16(buf, CAL_BASE + 0x200E, [6, 2, 6, 2, 6, 2, 6])
    return EngineImage(data=bytes(buf), source="mem", device_size=len(buf))


def test_find_axes():
    img = _image()
    by = {a.address: a for a in find_axes(img.data, img.cal_base, img.cal_end)}
    assert by[CAL_BASE + 0x1000].count == 8
    assert by[CAL_BASE + 0x1010].count == 6
    assert by[CAL_BASE + 0x2000].count == 7
    assert CAL_BASE + 0x101C not in by        # non-monotonic z is not an axis
    assert CAL_BASE + 0x200E not in by        # non-monotonic curve data is not an axis


def test_find_3d_map_and_2d_curve():
    ms, _axes = find_maps(_image())
    maps = {m.address: m for m in ms.maps}
    z = maps[CAL_BASE + 0x101C]
    assert z.kind == "map" and z.rows == 6 and z.cols == 8
    assert z.x_axis.address == CAL_BASE + 0x1000 and z.x_axis.count == 8
    assert z.y_axis.address == CAL_BASE + 0x1010 and z.y_axis.count == 6
    c = maps[CAL_BASE + 0x200E]
    assert c.kind == "curve" and c.rows == 1 and c.cols == 7
    assert c.x_axis.address == CAL_BASE + 0x2000 and c.y_axis is None
    # no double-count: the consumed y-axis did not also spawn a curve over z
    assert sum(1 for m in ms.maps if m.kind == "map") == 1
    assert sum(1 for m in ms.maps if m.kind == "curve") == 1


def test_recovered_map_reads_back():
    img = _image()
    ms, _ = find_maps(img)
    z = next(m for m in ms.maps if m.kind == "map")
    grid = z.read(img.data)
    assert len(grid) == 6 and len(grid[0]) == 8
    assert grid[0][0] == 5 and grid[0][1] == 8        # z pattern [5,8,5,8,...]


def test_rejects_bad_dtype():
    with pytest.raises(ValueError):
        find_maps(_image(), data_dtype="nope")


def test_axis_scaling_applied_and_table_named():
    # rpm x-axis + a signed temperature y-axis (whose sub-zero values, read as
    # huge u16, would bridge the rpm run without the outlier cutoff) + an 8x8 grid
    buf = bytearray(b"\xff" * DEVICE_SIZE)
    _u16(buf, CAL_BASE + 0x3000, [0, 1000, 2000, 3000, 4000, 5000, 6000, 7000])
    for i, v in enumerate([-40, -20, 0, 20, 40, 60, 90, 120]):
        struct.pack_into(">h", buf, CAL_BASE + 0x3010 + i * 2, v)
    _u16(buf, CAL_BASE + 0x3020, [5, 8] * 32)
    img = EngineImage(data=bytes(buf), source="mem", device_size=len(buf))
    ms, _ = find_maps(img)
    m = next(mp for mp in ms.maps
             if mp.kind == "map" and mp.address == CAL_BASE + 0x3020)
    assert m.rows == 8 and m.cols == 8
    assert m.x_axis.unit == "rpm" and m.x_axis.factor == 1.0
    assert m.y_axis.unit == "°C"
    assert "rpm" in m.name and "temperature" in m.name


def test_no_scale_leaves_axes_unguessed():
    _ms, axes = find_maps(_image(), scale=False)
    assert axes and all(a.guess is None for a in axes)


def test_score_prefers_smooth_data():
    buf = bytearray(0x80)
    for i in range(32):
        struct.pack_into(">H", buf, i * 2, i * 3)                       # smooth ramp
        struct.pack_into(">H", buf, 0x40 + i * 2, 0 if i % 2 else 60000)  # high-contrast
    smooth = MapDef("s", 0x00, kind="map", dtype="u16", rows=4, cols=8)
    noisy = MapDef("n", 0x40, kind="map", dtype="u16", rows=4, cols=8)
    assert score_map(smooth, bytes(buf)) > score_map(noisy, bytes(buf))


def test_rank_and_dedupe_drops_overlap_keeps_best():
    buf = bytearray(0x40)
    for i in range(16):
        struct.pack_into(">H", buf, i * 2, i)              # smooth 0..15 at 0x00
    good = MapDef("good", 0x00, kind="map", dtype="u16", rows=4, cols=4)
    overlap = MapDef("ov", 0x04, kind="curve", dtype="u16", rows=1, cols=4)   # inside good
    sep = MapDef("sep", 0x20, kind="curve", dtype="u16", rows=1, cols=4)      # separate
    kept = rank_and_dedupe([good, overlap, sep], bytes(buf))
    names = [m.name for m in kept]
    assert "good" in names and "sep" in names and "ov" not in names
    assert kept == sorted(kept, key=lambda m: -m.score)   # best-first
    assert all(m.score > 0 or m.kind == "curve" for m in kept)


def test_find_maps_scored_and_sorted():
    ms, _ = find_maps(_image())
    assert ms.maps and all(isinstance(m.score, float) for m in ms.maps)
    scores = [m.score for m in ms.maps]
    assert scores == sorted(scores, reverse=True)


def test_apply_data_unit_from_axis_pair():
    buf = bytearray(0x20)
    for i in range(16):
        struct.pack_into(">H", buf, i * 2, 900 + (i % 8) * 10)   # lambda-range data
    m = MapDef("m", 0x00, kind="map", dtype="u16", rows=4, cols=4,
               x_axis=Axis(name="rpm", address=0x200, count=4),
               y_axis=Axis(name="percent", address=0x210, count=4))
    _apply_data_unit(m, bytes(buf))
    assert m.unit == "λ" and m.factor == 0.001 and "data~lambda" in m.note


def test_apply_data_unit_needs_known_axis():
    m = MapDef("m", 0x00, kind="map", dtype="u16", rows=4, cols=4,
               x_axis=Axis(name="x", address=0x200, count=4),
               y_axis=Axis(name="y", address=0x210, count=4))
    _apply_data_unit(m, bytes(0x20))
    assert m.unit == "" and m.factor == 1.0        # no known axis quantity -> untouched
