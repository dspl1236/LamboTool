"""
Firmware-free tests for clustering map-finder candidates into a function tree
(:mod:`lambotool.calib.cluster`).
"""

from __future__ import annotations

from lambotool.calib.cluster import build_tree, cluster_by_name, cluster_by_region
from lambotool.calib.mapdef import Axis, MapDef


def _m(name, addr, *, axis=None, source="structural"):
    return MapDef(name, addr, kind="curve", dtype="u16", rows=1, cols=4,
                  source=source, x_axis=Axis(address=axis) if axis is not None else None)


def test_cluster_by_region_and_shared_axis():
    maps = [
        _m("a", 0x1000, axis=0x0F00),
        _m("b", 0x1020, axis=0x0F00),   # shares an axis with a
        _m("c", 0x1040),                # same region, no shared axis
        _m("d", 0x8000),                # far away -> its own region
    ]
    root = cluster_by_region(maps, gap=0x40)
    assert len(root.children) == 2
    r0 = root.children[0]
    assert r0.total() == 3
    axis_nodes = [c for c in r0.children if c.label.startswith("x-axis")]
    assert len(axis_nodes) == 1 and axis_nodes[0].total() == 2   # a + b
    assert len(r0.maps) == 1 and r0.maps[0].name == "c"


def test_cluster_by_name():
    maps = [
        _m("DATA_ApffCtl_Cord.one", 0x10, source="a2l"),
        _m("DATA_ApffCtl_Cord.two", 0x20, source="a2l"),
        _m("DATA_AsdBklshDet.three", 0x30, source="a2l"),
    ]
    root = cluster_by_name(maps)
    assert {c.label for c in root.children} == {"DATA_ApffCtl_Cord", "DATA_AsdBklshDet"}
    cord = next(c for c in root.children if c.label == "DATA_ApffCtl_Cord")
    assert cord.total() == 2


def test_build_tree_auto_selects():
    mode, _ = build_tree([_m("A.x", 0x10, source="a2l"), _m("B.y", 0x20, source="a2l")])
    assert mode == "by name"
    mode2, root2 = build_tree([_m("map_1000", 0x1000), _m("map_2000", 0x2000)], gap=0x40)
    assert mode2 == "by region" and root2.total() == 2


def test_render_lines():
    root = cluster_by_region([_m("x", 0x10), _m("y", 0x2000)], gap=0x40)
    lines = root.render(0)
    assert root.total() == 2 and any("region" in ln for ln in lines)
