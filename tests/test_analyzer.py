"""
Firmware-free tests for the Phase-2 Book-E analyzer.

A synthetic 2 MiB image gets a crafted CRC-32 table, hand-assembled PowerPC
address-load idioms, a stored routine pointer and a ``bl`` call planted into it;
the analyzer must recover each from data alone. CRC-table detection is pinned
against the real zlib/MPEG-2 conventions.
"""

from __future__ import annotations

import struct

import pytest

from lambotool.calib import (
    analyze_checksum,
    call_sites,
    const_loads,
    find_crc_tables,
    stored_pointers,
    xrefs_to,
)
from lambotool.calib.analyzer import _serialise_table, disassemble, has_capstone
from lambotool.calib.image import CODE_BASE, DEVICE_SIZE, EngineImage

BOSCH_POLY = 0x04C11DB7


# ── PowerPC instruction encoders (big-endian) ────────────────────────────────

def _w(op, d, a, imm):
    return struct.pack(">I", ((op & 0x3F) << 26) | ((d & 0x1F) << 21)
                       | ((a & 0x1F) << 16) | (imm & 0xFFFF))

def _addis(d, a, imm): return _w(15, d, a, imm)
def _addi(d, a, imm):  return _w(14, d, a, imm)
def _ori(a, s, imm):   return _w(24, s, a, imm)   # ori rA,rS,UIMM

def _lis_addi(reg, addr):
    lo = addr & 0xFFFF
    hi = (addr >> 16) & 0xFFFF
    if lo & 0x8000:                       # addi sign-extends the low half
        hi = (hi + 1) & 0xFFFF
    return _addis(reg, 0, hi) + _addi(reg, reg, lo)

def _lis_ori(reg, addr):
    return _addis(reg, 0, (addr >> 16) & 0xFFFF) + _ori(reg, reg, addr & 0xFFFF)

def _bl(frm, target):
    rel = (target - frm) & 0x03FFFFFC
    return struct.pack(">I", (18 << 26) | rel | 1)


def _blank():
    return bytearray(b"\xff" * DEVICE_SIZE)


# ── CRC-table detection ──────────────────────────────────────────────────────

def test_find_crc_tables_zlib_reflected_be():
    buf = _blank()
    at = CODE_BASE + 0x8000
    buf[at:at + 1024] = _serialise_table(BOSCH_POLY, True, "BE")
    tabs = find_crc_tables(bytes(buf))
    assert len(tabs) == 1
    t = tabs[0]
    assert (t.offset, t.poly, t.reflect, t.endian) == (at, BOSCH_POLY, True, "BE")
    assert t.algo_family == "crc32_zlib"
    assert t.end == at + 1024


def test_find_crc_tables_bosch_msb_first():
    buf = _blank()
    at = CODE_BASE + 0x2000
    buf[at:at + 1024] = _serialise_table(BOSCH_POLY, False, "LE")
    tabs = find_crc_tables(bytes(buf))
    assert len(tabs) == 1
    assert tabs[0].algo_family == "crc32_bosch"
    assert tabs[0].endian == "LE" and tabs[0].reflect is False


def test_find_crc_tables_empty_when_absent():
    assert find_crc_tables(bytes(_blank())) == []


# ── constant / address materialisation ───────────────────────────────────────

def test_const_loads_three_forms():
    buf = _blank()
    code = _lis_addi(6, 0x1135C8) + _lis_ori(3, 0x0011A990) + _addi(0, 0, 0xFFFF)
    buf[CODE_BASE:CODE_BASE + len(code)] = code
    loads = const_loads(bytes(buf), CODE_BASE, CODE_BASE + len(code))
    got = {(c.form, c.reg, c.value) for c in loads}
    assert ("lis+addi", 6, 0x1135C8) in got
    assert ("lis+ori", 3, 0x0011A990) in got
    assert ("li", 0, 0xFFFFFFFF) in got     # addi r0,0,-1 sign-extends


def test_xrefs_to_finds_the_site():
    buf = _blank()
    target = CODE_BASE + 0x735C8
    site = CODE_BASE + 0x400
    buf[site:site + 8] = _lis_addi(7, target)
    xr = xrefs_to(bytes(buf), target)
    assert len(xr) == 1 and xr[0].value == target
    # the finalising (addi) instruction is the second word
    assert xr[0].offset == site + 4
    assert xrefs_to(bytes(buf), target + 4) == []


# ── pointer tables and call sites ─────────────────────────────────────────────

def test_stored_pointers_aligned_only():
    buf = _blank()
    routine = CODE_BASE + 0x1139D4 - CODE_BASE  # some code address
    routine = CODE_BASE + 0xF39D4
    struct.pack_into(">I", buf, CODE_BASE + 0x100, routine)   # aligned slot
    # same value at an unaligned spot must be ignored
    buf[CODE_BASE + 0x201:CODE_BASE + 0x205] = struct.pack(">I", routine)
    slots = stored_pointers(bytes(buf), routine)
    assert CODE_BASE + 0x100 in slots
    assert all(s % 4 == 0 for s in slots)


def test_call_sites_forward_and_back():
    buf = _blank()
    target = CODE_BASE + 0x5000
    near = CODE_BASE + 0x4000       # calls forward
    far = CODE_BASE + 0x6000        # calls backward
    buf[near:near + 4] = _bl(near, target)
    buf[far:far + 4] = _bl(far, target)
    sites = call_sites(bytes(buf), target)
    assert set(sites) == {near, far}


# ── high-level analysis ────────────────────────────────────────────────────────

def test_analyze_checksum_programming_time():
    buf = _blank()
    tab = CODE_BASE + 0x735C8
    buf[tab:tab + 1024] = _serialise_table(BOSCH_POLY, True, "BE")
    # a routine that references the table, and a pointer to that routine stored
    # in a (vector) table -> analyzer must call it a programming-time facility
    site = CODE_BASE + 0x400
    buf[site:site + 8] = _lis_addi(6, tab)
    routine_addr = site + 4             # the finalising instruction's offset
    struct.pack_into(">I", buf, CODE_BASE + 0xF0000, routine_addr)

    img = EngineImage(data=bytes(buf), source="synthetic", device_size=DEVICE_SIZE)
    res = analyze_checksum(img)
    assert res.algo_family == "crc32_zlib"
    assert any(c.value == tab for c in res.routine_sites)
    assert res.programming_time is True
    assert res.vectored_at
    assert "programming-time" in res.note


def test_analyze_checksum_no_table():
    img = EngineImage(data=bytes(_blank()), source="synthetic",
                      device_size=DEVICE_SIZE)
    res = analyze_checksum(img)
    assert res.crc_tables == [] and res.algo_family is None


# ── optional Capstone backend ─────────────────────────────────────────────────

def test_disassemble_backend_contract():
    data = _lis_addi(6, 0x1135C8)
    if has_capstone():
        out = disassemble(data, 0, 2)
        assert out and any("addis" in line or "lis" in line for line in out)
    else:
        with pytest.raises(RuntimeError, match="Capstone"):
            disassemble(data, 0, 2)
