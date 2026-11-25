"""
Firmware-free tests for A2L cross-match (:mod:`lambotool.calib.crossmatch`):
discovered map addresses are matched to A2L characteristics, and a match adopts
the A2L's real name / scaling / unit.
"""

from __future__ import annotations

from lambotool.calib.crossmatch import confirm_maps, cross_match
from lambotool.calib.mapdef import MapDef, MapSet


def _found() -> MapSet:
    return MapSet(maps=[
        MapDef("cand_1000", 0x1000, kind="map", dtype="u16", rows=4, cols=4,
               source="structural", score=0.8),
        MapDef("cand_2000", 0x2000, kind="curve", dtype="u16", rows=1, cols=8,
               source="structural", score=0.6),
        MapDef("cand_3000", 0x3000, kind="map", dtype="u16", rows=2, cols=2,
               source="structural", score=0.5),
    ])


def _a2l() -> MapSet:
    return MapSet(base_pn="REF", maps=[
        MapDef("KFZW_ignition", 0x1000, kind="map", dtype="u16", rows=4, cols=4,
               factor=0.75, unit="°", source="a2l"),
        MapDef("LAMBDA_target", 0x2000, kind="curve", dtype="u16", rows=1, cols=8,
               factor=0.001, unit="λ", source="a2l"),
    ])


def test_cross_match_exact():
    matched, unmatched = cross_match(_found().maps, _a2l().maps)
    assert len(matched) == 2 and len(unmatched) == 1
    assert {m.reference.name for m in matched} == {"KFZW_ignition", "LAMBDA_target"}
    assert all(m.exact for m in matched)
    assert unmatched[0].address == 0x3000


def test_confirm_adopts_a2l_name_and_scaling():
    out, nmatch, ntot = confirm_maps(_found(), _a2l())
    assert (nmatch, ntot) == (2, 3)
    named = {m.name: m for m in out.maps if m.source == "a2l"}
    assert named["KFZW_ignition"].factor == 0.75 and named["KFZW_ignition"].unit == "°"
    assert named["KFZW_ignition"].address == 0x1000     # the finder's address
    assert named["KFZW_ignition"].score == 0.8          # the finder's score is kept
    assert any(m.source == "structural" and m.address == 0x3000 for m in out.maps)


def test_base_offset_and_tolerance():
    found = [MapDef("d", 0x1000, kind="map", dtype="u16", rows=2, cols=2)]
    ref = [MapDef("R", 0x80001004, kind="map", dtype="u16", rows=2, cols=2, unit="Nm")]
    assert cross_match(found, ref, base=0x80000000, tol=0)[0] == []     # 4 B off, exact only
    matched, _ = cross_match(found, ref, base=0x80000000, tol=8)
    assert len(matched) == 1 and not matched[0].exact and abs(matched[0].delta) == 4
