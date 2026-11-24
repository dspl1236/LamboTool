"""
Firmware-free tests for the Phase-2 checksum + boot-header modules.

Known CRC test vectors pin the primitives; a synthetic 2 MiB image with a
crafted boot header + copy table exercises the parser; and a ChecksumSpec
round-trip proves compute/verify/apply and the honest locator.
"""

from __future__ import annotations

import struct

from lambotool.calib import (
    ChecksumRegion,
    ChecksumSpec,
    crc32_bosch,
    crc32_zlib,
    parse_boot_header,
    scan_stored,
    sum8,
    sum16_be,
    sum32_be,
)
from lambotool.calib.checksum import crc32
from lambotool.calib.image import CAL_BASE, CODE_BASE, DEVICE_SIZE

CHECK = b"123456789"


# ── primitives ───────────────────────────────────────────────────────────────

def test_crc32_known_vectors():
    # CRC-32/MPEG-2 (Bosch family) and CRC-32/ISO-HDLC (zlib) check values.
    assert crc32_bosch(CHECK) == 0x0376E6E7
    assert crc32_zlib(CHECK) == 0xCBF43926


def test_crc32_zlib_matches_stdlib():
    import zlib
    for blob in (b"", b"\x00", b"LamboTool", bytes(range(256))):
        assert crc32_zlib(blob) == (zlib.crc32(blob) & 0xFFFFFFFF)


def test_crc32_parameterised_reflect_flag():
    # reflect=True path == zlib convention; reflect=False == MPEG-2 convention
    assert crc32(CHECK, reflect=True, xorout=0xFFFFFFFF) == 0xCBF43926
    assert crc32(CHECK, reflect=False, xorout=0) == 0x0376E6E7


def test_additive_sums():
    data = bytes([1, 2, 3, 4])
    assert sum8(data) == 10
    assert sum16_be(data) == 0x0102 + 0x0304
    assert sum32_be(data) == 0x01020304


# ── boot header ──────────────────────────────────────────────────────────────

def _boot_image(label=b"L0TEST00 01-02-2015", content_end=0x131480,
                overlay=0x00A1A990, pn=b"470907552  \x00", cal_ptr=CAL_BASE):
    buf = bytearray(b"\xff" * DEVICE_SIZE)
    buf[CODE_BASE:CODE_BASE + len(label)] = label
    buf[CODE_BASE + 0x20:CODE_BASE + 0x24] = struct.pack(">I", content_end)
    buf[CODE_BASE + 0x24:CODE_BASE + 0x28] = struct.pack(">I", overlay)
    buf[CODE_BASE + 0x28:CODE_BASE + 0x28 + len(pn)] = pn
    buf[CODE_BASE + 0x3C:CODE_BASE + 0x40] = struct.pack(">I", cal_ptr)
    # copy table @0x409C8: header-onto-self anchor, a resident seg, a RAM-init
    # seg, then the zero terminator.
    tbl = CODE_BASE + 0x9C8
    entries = [
        (CODE_BASE, CODE_BASE, 0x20),            # anchor (header onto itself)
        (CODE_BASE + 0xB48, CODE_BASE + 0xB48, 0xCE790),  # resident
        (0x12FE90, 0x40000000, 0x1440),          # RAM-init (dst in SRAM)
        (0, 0, 0),                               # terminator
    ]
    for i, (s, dd, ln) in enumerate(entries):
        struct.pack_into(">III", buf, tbl + i * 12, s, dd, ln)
    return bytes(buf)


def test_parse_boot_header():
    h = parse_boot_header(_boot_image())
    assert h.build_label.startswith("L0TEST00")
    assert h.build_date == "01-02-2015"
    assert h.asw_pn == "470907552"
    assert h.content_end == 0x131480
    assert h.overlay_base == 0x00A1A990
    assert h.cal_pointer == CAL_BASE
    assert h.table_offset == CODE_BASE + 0x9C8
    # anchor + resident + ram-init == 3 real segments (terminator stops the walk)
    assert len(h.segments) == 3
    assert len(h.resident_segments) == 2       # anchor and the big resident seg
    assert len(h.ram_init_segments) == 1
    assert h.ram_init_segments[0].dst == 0x40000000


def test_content_region():
    h = parse_boot_header(_boot_image(content_end=0x131480))
    r = h.content_region()
    assert (r.start, r.end) == (CODE_BASE, 0x131480)


def test_content_region_falls_back_when_pointer_bogus():
    # a zero/garbage content_end must not produce an inverted region
    h = parse_boot_header(_boot_image(content_end=0))
    r = h.content_region()
    assert r.start == CODE_BASE and r.end == CAL_BASE


# ── spec: compute / verify / apply, and the locator ──────────────────────────

def test_checksum_spec_roundtrip():
    buf = bytearray(b"\xff" * DEVICE_SIZE)
    for i in range(0x1000):
        buf[CODE_BASE + i] = i & 0xFF
    store_at = CODE_BASE + 0x1000
    spec = ChecksumSpec(
        name="code", algo="crc32_bosch",
        regions=[ChecksumRegion("r", CODE_BASE, CODE_BASE + 0x1000)],
        store_at=store_at,
    )
    assert spec.verify(bytes(buf)) is False      # stored word is 0xFFFFFFFF
    fixed = spec.apply(bytes(buf))
    assert spec.verify(fixed) is True
    # apply wrote exactly the computed value, big-endian
    assert struct.unpack_from(">I", fixed, store_at)[0] == spec.compute(fixed)


def test_scan_stored_locates_planted_checksum():
    buf = bytearray(b"\xff" * DEVICE_SIZE)
    for i in range(0x800):
        buf[CODE_BASE + i] = (i * 7) & 0xFF
    region = ChecksumRegion("r", CODE_BASE, CODE_BASE + 0x800)
    val = crc32_bosch(bytes(buf[CODE_BASE:CODE_BASE + 0x800]))
    struct.pack_into(">I", buf, CODE_BASE + 0x900, val)   # plant it BE
    hits = scan_stored(bytes(buf), [region])
    assert any(h.algo == "crc32_bosch" and h.stored_at == CODE_BASE + 0x900
               and h.endian == "BE" for h in hits)


def test_scan_stored_empty_when_nothing_matches():
    buf = bytearray(b"\xff" * DEVICE_SIZE)
    for i in range(0x400):
        buf[CODE_BASE + i] = (i * 3 + 1) & 0xFF
    region = ChecksumRegion("r", CODE_BASE, CODE_BASE + 0x400)
    # no checksum word planted anywhere -> no hits
    assert scan_stored(bytes(buf), [region]) == []


def test_scan_stored_finds_last_word():
    # a checksum stored in the image's final 4 bytes (offset len-4) must be found
    buf = bytearray(64)
    for i in range(60):
        buf[i] = i
    region = ChecksumRegion("r", 0, 60)
    val = crc32_bosch(bytes(buf[0:60]))
    struct.pack_into(">I", buf, 60, val)       # at len-4, the last valid word
    hits = scan_stored(bytes(buf), [region])
    assert any(h.stored_at == 60 and h.algo == "crc32_bosch" for h in hits)
