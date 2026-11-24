"""
Firmware-free tests for the Intel-HEX parser and the TriCore image / AURIX map.

A tiny hand-built Intel HEX (with an extended-linear-address record) exercises
the parser; a synthetic TriCoreImage exercises the address-map classification,
the PFLASH device hint, and the raw-.bin loader.
"""

from __future__ import annotations

import struct

import pytest

from lambotool.ihex import IHexImage, parse_ihex
from lambotool.tricore import (TriCoreImage, classify_address, device_hint,
                               has_capstone_tricore, disassemble)


def _ihex_line(count, addr, rtype, data: bytes) -> str:
    body = bytes([count, (addr >> 8) & 0xFF, addr & 0xFF, rtype]) + data
    chk = (-sum(body)) & 0xFF
    return ":" + (body + bytes([chk])).hex().upper()


# ── Intel HEX ─────────────────────────────────────────────────────────────────

def test_parse_ihex_with_linear_base():
    lines = [
        _ihex_line(2, 0, 0x04, b"\x80\x00"),             # base 0x80000000
        _ihex_line(4, 0x1000, 0x00, b"\xde\xad\xbe\xef"),  # @0x80001000
        _ihex_line(4, 0x1004, 0x00, b"\x01\x02\x03\x04"),  # @0x80001004 (contiguous)
        _ihex_line(0, 0, 0x01, b""),                      # EOF
    ]
    img = parse_ihex("\n".join(lines))
    assert img.bad_lines == 0
    assert len(img.segments) == 1                        # merged contiguous
    assert img.min_address == 0x80001000
    assert img.total_bytes == 8
    assert img.read(0x80001000, 4) == b"\xde\xad\xbe\xef"
    assert img.read(0x80001004, 4) == b"\x01\x02\x03\x04"
    assert img.read(0x90000000, 4) is None               # outside


def test_parse_ihex_detects_bad_checksum():
    good = _ihex_line(1, 0, 0x00, b"\xAA")
    bad = good[:-1] + ("0" if good[-1] != "0" else "1")  # corrupt the checksum
    img = parse_ihex(good + "\n" + bad)
    assert img.bad_lines == 1
    assert img.total_bytes == 1


def test_ihex_short_extended_address_record_is_not_fatal():
    # a checksum-valid type-04 record with too few data bytes must be counted
    # as bad, not crash the whole parse
    img = parse_ihex(":0000000400FC\n" + _ihex_line(1, 0, 0x00, b"\x7A"))
    assert img.bad_lines == 1
    assert img.total_bytes == 1              # the following good record still parsed


# ── TriCore address map ───────────────────────────────────────────────────────

def test_classify_address():
    assert "PFLASH" in classify_address(0x80000000)
    assert "PFLASH" in classify_address(0xA0001000)
    assert "DFLASH" in classify_address(0xAF000010)
    assert "DSPR" in classify_address(0xD0000000)
    assert "unmapped" in classify_address(0x10000000)


def test_device_hint_by_pflash_size():
    assert "MED17.1" in device_hint(2 * 1024 * 1024)
    assert "MG1" in device_hint(8 * 1024 * 1024)
    assert "unknown" in device_hint(0)


def test_region_summary_and_pflash_bytes():
    seg = bytearray(0x2000)
    img = IHexImage(segments=[(0x80000000, seg)])
    tc = TriCoreImage(ihex=img)
    rs = tc.region_summary()
    assert rs[0][0].startswith("PFLASH") and rs[0][3] == 0x2000
    assert tc.pflash_bytes == 0x2000


def test_load_raw_bin_at_base(tmp_path):
    p = tmp_path / "dump.bin"
    p.write_bytes(b"\x11\x22\x33\x44" * 4)
    tc = TriCoreImage.load(p, base=0x80000000)
    assert tc.ihex.min_address == 0x80000000
    assert tc.ihex.total_bytes == 16
    assert "PFLASH" in tc.region_summary()[0][0]


# ── optional Capstone TriCore backend ─────────────────────────────────────────

def test_disassemble_backend_contract():
    # real AURIX code bytes (TriCore 1.6.2): mov d15,#2 ; ...
    code = bytes.fromhex("3f02")   # a short TriCore insn
    if has_capstone_tricore():
        out = disassemble(code, 0, 1, addr=0x80001010, isa="162")
        assert isinstance(out, list)   # decodes (or empty) without raising
    else:
        with pytest.raises(RuntimeError):
            disassemble(code, 0, 1)
