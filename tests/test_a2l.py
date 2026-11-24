"""
Firmware-free tests for the A2L / DAMOS importer.

A small synthetic A2L exercises each CHARACTERISTIC kind (VALUE/CURVE/MAP/
VAL_BLK), RECORD_LAYOUT dtype resolution, COMPU_METHOD scaling (IDENTICAL /
LINEAR / RAT_FUNC), AXIS_PTS reference resolution, BYTE_ORDER override and the
address-based endianness inference — no firmware involved.
"""

from __future__ import annotations

from lambotool.calib.a2l import a2l_to_mapset, parse_a2l

A2L = """
ASAP2_VERSION 1 60
/begin PROJECT P1 "TESTPRJ"
/begin MODULE M ""
/begin RECORD_LAYOUT RL_U16
  FNC_VALUES 1 UWORD COLUMN_DIR DIRECT
/end RECORD_LAYOUT
/begin RECORD_LAYOUT RL_U8
  FNC_VALUES 1 UBYTE COLUMN_DIR DIRECT
/end RECORD_LAYOUT
/begin RECORD_LAYOUT RL_AXIS
  AXIS_PTS_X 1 UWORD INDEX_INCR DIRECT
/end RECORD_LAYOUT
/begin COMPU_METHOD CM_ID "" IDENTICAL "%.0" ""
/end COMPU_METHOD
/begin COMPU_METHOD CM_RAT "" RAT_FUNC "%.2" "degC"
  COEFFS 0 1 0 0 0 0.1
/end COMPU_METHOD
/begin COMPU_METHOD CM_LIN "" LINEAR "%.2" "kPa"
  COEFFS_LINEAR 2 5
/end COMPU_METHOD
/begin AXIS_PTS AP_X "" 0x80001000 NO_INPUT RL_AXIS 0 CM_ID 8 0 255
/end AXIS_PTS
/begin CHARACTERISTIC CH_VAL "a scalar" VALUE 0x80002000 RL_U16 0 CM_RAT 0 6553.5
/end CHARACTERISTIC
/begin CHARACTERISTIC CH_VAL_BE "be scalar" VALUE 0x00040000 RL_U16 0 CM_LIN 0 100
  BYTE_ORDER MSB_FIRST
/end CHARACTERISTIC
/begin CHARACTERISTIC CH_CURVE "a curve" CURVE 0x80003000 RL_U8 0 CM_ID 0 255
  /begin AXIS_DESCR COM_AXIS NO_INPUT CM_ID 8 0 255
    AXIS_PTS_REF AP_X
  /end AXIS_DESCR
/end CHARACTERISTIC
/begin CHARACTERISTIC CH_MAP "a map" MAP 0x80004000 RL_U16 0 CM_LIN 0 100
  /begin AXIS_DESCR COM_AXIS NO_INPUT CM_ID 16 0 255
  /end AXIS_DESCR
  /begin AXIS_DESCR COM_AXIS NO_INPUT CM_ID 12 0 255
  /end AXIS_DESCR
/end CHARACTERISTIC
/begin CHARACTERISTIC CH_BLK "a block" VAL_BLK 0x80005000 RL_U8 0 CM_ID 0 255
  MATRIX_DIM 4 3
/end CHARACTERISTIC
/begin MEASUREMENT MEAS_SKIP "skip me" UWORD CM_ID 0 0 0 65535
/end MEASUREMENT
/end MODULE
/end PROJECT
"""


def _mapset():
    return a2l_to_mapset(parse_a2l(A2L))


def _by_name(ms, name):
    return next(m for m in ms.maps if m.name == name)


def test_parse_project_and_counts():
    a2l = parse_a2l(A2L)
    assert a2l.project == "TESTPRJ"
    assert a2l.module == "M"
    assert len(a2l.characteristics) == 5          # VAL, VAL_BE, CURVE, MAP, BLK
    assert "AP_X" in a2l.axis_pts
    assert a2l.record_layouts["RL_U16"] == "UWORD"


def test_scalar_ratfunc_scaling_and_endian():
    m = _by_name(_mapset(), "CH_VAL")
    assert m.kind == "scalar" and m.dtype == "u16"
    assert m.endian == "le"                        # inferred from 0x80.. address
    assert abs(m.factor - 0.1) < 1e-9 and m.offset == 0.0    # RAT_FUNC linear case
    assert m.unit == "degC"


def test_byte_order_override_and_linear():
    m = _by_name(_mapset(), "CH_VAL_BE")
    assert m.endian == "be"                        # BYTE_ORDER MSB_FIRST
    assert m.factor == 2.0 and m.offset == 5.0      # COEFFS_LINEAR a b
    assert m.unit == "kPa"


def test_curve_axis_resolved_from_axis_pts():
    m = _by_name(_mapset(), "CH_CURVE")
    assert m.kind == "curve" and m.dtype == "u8" and m.cols == 8
    assert m.x_axis is not None
    assert m.x_axis.address == 0x80001000          # resolved via AXIS_PTS_REF AP_X
    assert m.x_axis.count == 8 and m.x_axis.dtype == "u16"


def test_map_geometry_from_axes():
    m = _by_name(_mapset(), "CH_MAP")
    assert m.kind == "map"
    assert m.cols == 16 and m.rows == 12           # axis1 x, axis2 y


def test_valblk_matrix_dim():
    m = _by_name(_mapset(), "CH_BLK")
    assert m.kind == "block"
    assert m.cols == 4 and m.rows == 3             # MATRIX_DIM 4 3 -> cols,rows


def test_measurement_is_skipped():
    ms = _mapset()
    assert all(m.name != "MEAS_SKIP" for m in ms.maps)
    assert len(ms.maps) == 5
    assert ms.base_pn == "TESTPRJ"


def test_source_tagged_a2l():
    assert all(m.source == "a2l" for m in _mapset().maps)


def test_line_comments_do_not_corrupt_parse():
    # a // comment containing /begin must not be parsed as structure
    a = parse_a2l(
        "// commented /begin CHARACTERISTIC fake\n"
        '/begin CHARACTERISTIC Real "d" VALUE 0x1000 RL 0 CM 0 255\n'
        "/end CHARACTERISTIC\n")
    assert [c.name for c in a.characteristics] == ["Real"]


def test_comment_markers_inside_strings_are_kept():
    a = parse_a2l(
        '/begin CHARACTERISTIC C "see http://x // y /* z */ end" '
        "VALUE 0x20 RL 0 CM 0 255\n/end CHARACTERISTIC\n")
    assert a.characteristics[0].description == "see http://x // y /* z */ end"


def test_64bit_dtype_is_8_bytes_not_misread():
    from lambotool.calib.mapdef import dtype_size
    a2l = (
        '/begin PROJECT P "" /begin MODULE M ""\n'
        "/begin RECORD_LAYOUT RL64\n"
        "  FNC_VALUES 1 A_UINT64 COLUMN_DIR DIRECT\n"
        "/end RECORD_LAYOUT\n"
        '/begin COMPU_METHOD CM "" IDENTICAL "%.0" "" /end COMPU_METHOD\n'
        '/begin CHARACTERISTIC V "" VALUE 0x100 RL64 0 CM 0 65535\n'
        "/end CHARACTERISTIC\n/end MODULE /end PROJECT\n")
    ms = a2l_to_mapset(parse_a2l(a2l))
    m = next(m for m in ms.maps if m.name == "V")
    assert m.dtype == "u64" and dtype_size("u64") == 8
