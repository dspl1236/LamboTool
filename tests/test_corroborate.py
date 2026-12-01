"""
Firmware-free tests for corroborated map identification
(:mod:`lambotool.calib.corroborate`).

Synthetic images share one ASW build id. The cal bank holds:
  * an axis + a varying data curve  -> must come back CONFIRMED (shape + varies),
  * an axis + a constant data curve -> must come back FIXED (shape, no variation),
  * a varying non-axis blob          -> must come back UNDIMENSIONED (varies, no shape).
No firmware is read.
"""

from __future__ import annotations

import struct

from lambotool.calib.corroborate import corroborate
from lambotool.calib.diffscan import varying_mask
from lambotool.calib.image import EngineImage

CAL = 0x100
END = 0x200


def _u16s(buf, off, values):
    for i, v in enumerate(values):
        struct.pack_into(">H", buf, off + 2 * i, v)


def _base_cal() -> bytearray:
    buf = bytearray(b"\xff" * END)
    # identity label (shared across variants -> groups them; skipped as header)
    label = b"L0TEST01_SYN              "
    buf[CAL:CAL + len(label)] = label
    # axis A @0x140 (8x u16, strictly increasing) + curve data @0x150 (a hump)
    _u16s(buf, 0x140, [100, 200, 300, 400, 500, 600, 700, 800])
    _u16s(buf, 0x150, [10, 50, 120, 200, 180, 90, 40, 20])
    # axis B @0x170 + constant curve data @0x180
    _u16s(buf, 0x170, [10, 20, 30, 40, 50, 60, 70, 80])
    _u16s(buf, 0x180, [5, 9, 14, 20, 17, 11, 7, 4])
    # a non-axis blob @0x1A0 (not strictly increasing -> no axis detected)
    buf[0x1A0:0x1A8] = bytes([0x11, 0x22, 0x10, 0x30, 0x05, 0x40, 0x03, 0x50])
    return buf


def _img(buf: bytearray, name: str) -> EngineImage:
    return EngineImage(data=bytes(buf), source=name, device_size=END,
                       code_base=0, cal_base=CAL, cal_end=END)


def _variants():
    imgs = [_img(_base_cal(), "v0.bin")]
    for k in (1, 2):
        b = _base_cal()
        # retune the A-curve data (varying map) and the blob (undimensioned)
        _u16s(b, 0x150, [10, 55 + k, 130 + k, 205, 175, 85, 38, 18])
        b[0x1A2] = 0x10 + k
        b[0x1A6] = 0x03 + k
        imgs.append(_img(b, f"v{k}.bin"))
    return imgs


def test_varying_mask_marks_only_changed_cal():
    imgs = _variants()
    mask, base, end, groups = varying_mask(imgs, skip_header=0x40)
    assert base == CAL and end == END
    assert groups == {"L0TEST01": 3}
    # A-curve bytes varied; B-curve bytes did not
    assert any(mask[a - base] for a in range(0x150, 0x160))
    assert not any(mask[a - base] for a in range(0x180, 0x190))
    # the blob varied (two bytes)
    assert any(mask[a - base] for a in range(0x1A0, 0x1A8))


def test_corroborate_tiers():
    ms, c = corroborate(_variants(), min_axis=6)
    assert c.variants == 3
    assert c.confirmed >= 1
    assert c.fixed >= 1
    assert c.undimensioned_regions >= 1

    confirmed = [m for m in ms.maps if m.source == "corroborated"]
    undim = [m for m in ms.maps if m.source == "differential"]
    # the varying A-curve (data @0x150) is confirmed; the constant B-curve is not
    assert any(m.address == 0x150 for m in confirmed)
    assert all(m.address != 0x180 for m in confirmed)
    # the blob surfaces as an undimensioned varying region
    assert any(0x1A0 <= m.address < 0x1A8 for m in undim)
    # confirmed maps carry the corroboration evidence and come first, best-first
    assert all("corroborated" in m.note for m in confirmed)
    idx = [i for i, m in enumerate(ms.maps) if m.source == "corroborated"]
    assert idx == list(range(len(idx)))  # confirmed are the leading entries


def test_corroborate_include_fixed_adds_constant_tables():
    base = corroborate(_variants(), min_axis=6)[0]
    withfixed = corroborate(_variants(), min_axis=6, include_fixed=True)[0]
    assert len(withfixed.maps) > len(base.maps)


def test_corroborate_needs_two_images():
    import pytest
    with pytest.raises(ValueError):
        corroborate([_img(_base_cal(), "only.bin")])
