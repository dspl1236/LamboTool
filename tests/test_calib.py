"""
Firmware-free tests for the Phase-2 calibration subpackage (:mod:`lambotool.calib`).

All tests build synthetic in-memory images (no corpus needed): a 2 MiB device with
a crafted cal header, a constant structural table, a constant axis, and a scalar +
a small map that vary between "variants". This exercises header parsing, the
differential map-discovery engine, the map model (read/JSON), and XDF export.
"""

from __future__ import annotations

import struct

from lambotool.calib import (
    Axis,
    EngineImage,
    MapDef,
    MapSet,
    asw_id,
    discover,
    find_sentinels,
    parse_header,
)
from lambotool.calib.image import CAL_BASE, DEVICE_SIZE

SCALAR_OFF = CAL_BASE + 0x1000
MAP_OFF = CAL_BASE + 0x2000
AXIS_OFF = CAL_BASE + 0x3000
AFFE_OFF = CAL_BASE + 0x2080


def make_image(asw: str = "L0TEST01", suffix: str = "MY15_EU_A", seed: int = 0) -> bytes:
    buf = bytearray(b"\xff" * DEVICE_SIZE)
    buf[0x40000:0x40008] = b"L0CODE00"                       # code-bank marker (constant)
    hdr = f"{asw}_{suffix}  01-02-2015 10:00 1234 470909049AG !".encode("latin1")
    buf[CAL_BASE:CAL_BASE + len(hdr)] = hdr
    buf[CAL_BASE + 0x60:CAL_BASE + 0x70] = bytes(range(16))  # constant structural table
    buf[AFFE_OFF:AFFE_OFF + 4] = bytes.fromhex("AFFE0815")   # dev checksum placeholder
    struct.pack_into(">H", buf, SCALAR_OFF, (1000 + seed * 777) & 0xFFFF)   # both bytes vary
    for i in range(16):                                      # 16x u16 map, both bytes vary
        struct.pack_into(">H", buf, MAP_OFF + i * 2, (i * 500 + seed * 300) & 0xFFFF)
    for i in range(8):                                       # constant axis
        struct.pack_into(">H", buf, AXIS_OFF + i * 2, i * 100)
    return bytes(buf)


def eimg(b: bytes) -> EngineImage:
    return EngineImage(data=b, source="mem", device_size=len(b))


def test_header_parse():
    b = make_image()
    h = parse_header(b)
    assert h.asw_id == "L0TEST01"
    assert asw_id(b) == "L0TEST01"
    assert h.part_number == "470909049AG"
    assert h.build_date == "01-02-2015"
    assert "MY15" in h.label


def test_find_sentinels():
    s = find_sentinels(make_image())
    assert s["affe_placeholder"] == [AFFE_OFF]
    assert s["ercosek_magic"] == []


def test_discover_finds_only_varying_maps():
    imgs = [eimg(make_image(seed=s)) for s in range(3)]   # same label, differing cal
    ms, st = discover(imgs)
    assert st.groups == {"L0TEST01": 3}
    by = {m.address: m for m in ms.maps}
    # exactly the two varying regions; the constant axis/table/AFFE are excluded
    assert set(by) == {SCALAR_OFF, MAP_OFF}
    assert by[SCALAR_OFF].kind == "scalar"
    assert by[MAP_OFF].kind == "block"
    assert by[MAP_OFF].cols == 16            # 32 bytes / 2 (u16)
    assert all(m.source == "differential" for m in ms.maps)
    assert st.changed_bytes == 2 + 32


def test_discover_groups_by_asw():
    # Different ASW ids must be diffed separately, not against each other.
    imgs = ([eimg(make_image(asw="L0AAAA00", seed=s)) for s in range(2)]
            + [eimg(make_image(asw="L0BBBB00", seed=s)) for s in range(2)])
    ms, st = discover(imgs)
    assert st.groups == {"L0AAAA00": 2, "L0BBBB00": 2}
    assert ms.asw_id == "(multiple)"


def test_mapdef_read():
    b = make_image(seed=5)
    assert MapDef("s", SCALAR_OFF, kind="scalar", dtype="u16").read(b) == 1000 + 5 * 777
    curve = MapDef("c", MAP_OFF, kind="curve", dtype="u16", rows=1, cols=16)
    assert curve.read(b) == [i * 500 + 5 * 300 for i in range(16)]
    # scaling is applied
    scaled = MapDef("s", SCALAR_OFF, kind="scalar", dtype="u16", factor=0.5, offset=10)
    assert scaled.read(b) == (1000 + 5 * 777) * 0.5 + 10


def test_mapset_json_roundtrip(tmp_path):
    ms = MapSet(base_pn="470909049", asw_id="L0TEST01", image_size=DEVICE_SIZE)
    ms.maps.append(MapDef("rpm_limit", SCALAR_OFF, kind="scalar", dtype="u16",
                          factor=0.25, unit="rpm", source="manual"))
    ms.maps.append(MapDef("torque", MAP_OFF, kind="map", dtype="u16", rows=2, cols=8,
                          x_axis=Axis(name="rpm", address=AXIS_OFF, count=8, dtype="u16"),
                          unit="Nm"))
    p = tmp_path / "defs.json"
    ms.save_json(p)
    ms2 = MapSet.load_json(p)
    assert ms2.base_pn == "470909049"
    assert len(ms2.maps) == 2
    assert ms2.maps[0].factor == 0.25
    assert ms2.maps[1].x_axis is not None
    assert ms2.maps[1].x_axis.address == AXIS_OFF


def test_xdf_export():
    ms = MapSet(base_pn="470909049", asw_id="L0TEST01", image_size=DEVICE_SIZE)
    ms.maps.append(MapDef("rpm_limit", SCALAR_OFF, kind="scalar", dtype="u16"))
    ms.maps.append(MapDef("torque", MAP_OFF, kind="map", dtype="u16", rows=2, cols=8))
    xdf = ms.to_xdf()
    assert "<XDFFORMAT" in xdf and "</XDFFORMAT>" in xdf
    assert "XDFCONSTANT" in xdf        # the scalar
    assert "XDFTABLE" in xdf           # the map
    assert "rpm_limit" in xdf and "torque" in xdf
    assert f"0x{SCALAR_OFF:X}" in xdf  # mmedaddress of the scalar


def test_mapdef_write_roundtrip():
    b = make_image(seed=5)
    buf = bytearray(b)
    s = MapDef("s", SCALAR_OFF, kind="scalar", dtype="u16")
    assert s.read(buf) == 1000 + 5 * 777
    s.write(buf, 4242)
    assert s.read(bytes(buf)) == 4242
    curve = MapDef("c", MAP_OFF, kind="curve", dtype="u16", rows=1, cols=16)
    newvals = [100 + i for i in range(16)]
    curve.write(buf, newvals)
    assert curve.read(bytes(buf)) == newvals


def test_mapdef_write_is_read_inverse():
    # write(read(x)) must leave the bytes untouched for identity scaling.
    b = make_image(seed=3)
    for m in (MapDef("s", SCALAR_OFF, kind="scalar", dtype="u16"),
              MapDef("c", MAP_OFF, kind="curve", dtype="u16", rows=1, cols=16)):
        buf = bytearray(b)
        m.write(buf, m.read(b))
        assert bytes(buf) == b


def test_mapdef_encode_clamps_and_scales():
    # unsigned 8-bit clamps to [0, 255]; signed 8-bit to [-128, 127]
    assert MapDef("x", 0, dtype="u8").encode_value(300) == 255
    assert MapDef("x", 0, dtype="u8").encode_value(-5) == 0
    assert MapDef("x", 0, dtype="s8").encode_value(-200) == -128
    assert MapDef("x", 0, dtype="s8").encode_value(200) == 127
    # scaling inverse: raw = (value - offset) / factor
    assert MapDef("x", 0, dtype="u16", factor=0.25, offset=10).encode_value(20) == 40
    # a scaled 2D write/read round-trips exactly
    buf = bytearray(b"\x00" * 16)
    mp = MapDef("m", 0, kind="map", dtype="u16", rows=2, cols=2, factor=0.5)
    mp.write(buf, [[2.0, 4.0], [6.0, 8.0]])
    assert mp.read(bytes(buf)) == [[2.0, 4.0], [6.0, 8.0]]


def test_mapdef_write_float():
    buf = bytearray(b"\x00" * 4)
    m = MapDef("f", 0, kind="scalar", dtype="f32")
    m.write(buf, 1.5)
    assert struct.unpack(">f", bytes(buf))[0] == 1.5
    assert m.read(bytes(buf)) == 1.5
