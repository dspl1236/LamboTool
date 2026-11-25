"""
Firmware-free tests for code-pointer confirmation
(:mod:`lambotool.calib.codeconfirm`): a map at an address the code materialises
(via ``lis`` + ``ori``) is confirmed; one the code never points at is not.
"""

from __future__ import annotations

import struct

from lambotool.calib.codeconfirm import code_referenced_addresses, confirm_by_code
from lambotool.calib.image import CODE_BASE, DEVICE_SIZE, EngineImage
from lambotool.calib.mapdef import Axis, MapDef, MapSet

_LIS_R3_1C = 0x3C60001C                 # lis r3,0x001C  -> r3 = 0x1C0000


def _img_building(low: int) -> EngineImage:
    """Image whose code bank builds the address 0x1C0000 | low (lis + ori r3)."""
    buf = bytearray(b"\x00" * DEVICE_SIZE)
    struct.pack_into(">I", buf, CODE_BASE, _LIS_R3_1C)
    ori = (24 << 26) | (3 << 21) | (3 << 16) | (low & 0xFFFF)   # ori r3,r3,low
    struct.pack_into(">I", buf, CODE_BASE + 4, ori)
    return EngineImage(data=bytes(buf), source="mem", device_size=len(buf))


def test_referenced_addresses():
    assert 0x1C2000 in code_referenced_addresses(_img_building(0x2000))


def test_confirm_marks_referenced_not_orphan():
    img = _img_building(0x2000)                       # code builds 0x1C2000
    ms = MapSet(maps=[
        MapDef("referenced", 0x1C2000, kind="map", dtype="u16", rows=4, cols=4, score=0.5),
        MapDef("orphan", 0x1C8000, kind="map", dtype="u16", rows=4, cols=4, score=0.5),
    ])
    cc = confirm_by_code(ms, img)
    assert (cc.confirmed, cc.total) == (1, 2)
    ref = next(m for m in ms.maps if m.name == "referenced")
    orph = next(m for m in ms.maps if m.name == "orphan")
    assert "code-ref" in ref.note and ref.score > 0.5
    assert "code-ref" not in orph.note and orph.score == 0.5


def test_confirm_via_axis_address():
    img = _img_building(0x1000)                       # code builds 0x1C1000
    ms = MapSet(maps=[MapDef("m", 0x1C5000, kind="map", dtype="u16", rows=2, cols=2,
                             x_axis=Axis(address=0x1C1000), score=0.4)])
    assert confirm_by_code(ms, img).confirmed == 1
    assert "code-ref" in ms.maps[0].note


def test_confirm_base_relative_load():
    # addis r5,r0,0x1C (r5 = cal base 0x1C0000, NOT a full const-load) then
    # lhz r4, 0x2000(r5) -> reads 0x1C2000 base-relative.
    buf = bytearray(b"\x00" * DEVICE_SIZE)
    struct.pack_into(">I", buf, CODE_BASE, 0x3CA0001C)            # addis r5,r0,0x1C
    lhz = (40 << 26) | (4 << 21) | (5 << 16) | 0x2000            # lhz r4,0x2000(r5)
    struct.pack_into(">I", buf, CODE_BASE + 4, lhz)
    img = EngineImage(data=bytes(buf), source="mem", device_size=len(buf))
    assert 0x1C2000 in code_referenced_addresses(img)
    ms = MapSet(maps=[MapDef("m", 0x1C2000, kind="map", dtype="u16", rows=4, cols=4,
                             score=0.5)])
    cc = confirm_by_code(ms, img)
    assert cc.confirmed == 1 and cc.based >= 1
