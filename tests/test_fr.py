"""
Firmware-free tests for Funktionsrahmen convention labelling.

Exercises the archetype table / lookup, the geometry-based classifier, and
applying FR labels onto a MapSet — all without firmware.
"""

from __future__ import annotations

from lambotool.calib.fr import (FR_ARCHETYPES, apply_labels, classify_map,
                                lookup)
from lambotool.calib.mapdef import MapDef, MapSet


def test_archetype_table_and_lookup():
    keys = {a.key for a in FR_ARCHETYPES}
    for k in ("KFZW", "KFMIOP", "KFMIRL", "KFPED", "LAMFA", "KFLDRL", "MLHFM",
              "NMAX"):
        assert k in keys
    a = lookup("kfzw")                       # case-insensitive
    assert a is not None and a.kind == "map" and a.klass == "ignition"
    assert lookup("NOPE") is None


def test_classify_map_by_geometry():
    scalar = MapDef(name="s", address=0x10, kind="scalar", rows=1, cols=1)
    curve = MapDef(name="c", address=0x20, kind="curve", rows=1, cols=16)
    mp = MapDef(name="m", address=0x30, kind="map", rows=16, cols=16)
    assert classify_map(scalar)[0].startswith("scalar")
    assert classify_map(curve)[0].startswith("curve-1d")
    kl, keys = classify_map(mp)
    assert kl.startswith("map-2d")
    assert "KFZW" in keys and "KFMIOP" in keys     # map-kind candidates


def test_apply_labels_sets_name_unit_kind_source():
    ms = MapSet(base_pn="470909049", maps=[
        MapDef(name="blk_1000", address=0x1000, kind="block", rows=16, cols=16),
        MapDef(name="blk_2000", address=0x2000, kind="block", rows=1, cols=1),
    ])
    n = apply_labels(ms, {0x1000: "KFZW", 0x2000: "NMAX"})
    assert n == 2
    m0 = next(m for m in ms.maps if m.address == 0x1000)
    assert m0.name == "KFZW" and m0.kind == "map" and m0.unit == "°CA"
    assert m0.source == "fr" and "ignition" in m0.note
    m1 = next(m for m in ms.maps if m.address == 0x2000)
    assert m1.name == "NMAX" and m1.kind == "scalar" and m1.unit == "rpm"


def test_apply_labels_unknown_key_still_names():
    ms = MapSet(maps=[MapDef(name="x", address=0x40, rows=1, cols=8)])
    n = apply_labels(ms, {0x40: "KFXYZ_CUSTOM"})
    assert n == 1
    assert ms.maps[0].name == "KFXYZ_CUSTOM"
    assert "unknown archetype" in ms.maps[0].note


def test_apply_labels_skips_unlisted_addresses():
    ms = MapSet(maps=[MapDef(name="keep", address=0x99, rows=4, cols=4)])
    assert apply_labels(ms, {0x1234: "KFZW"}) == 0
    assert ms.maps[0].name == "keep"            # untouched
