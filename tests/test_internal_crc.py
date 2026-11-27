"""MED17/EDC17 ECU-internal checksum: CRC-32 low word + canonical CRC re-forcing.

RE'd on real TC1797: the bootloader CRC-32s the full block and compares only the
low 16 bits (the ODX FW-CHECKSUM); the generator CRC-forces each block to a
canonical full-32 target via trailer fixup bytes. These tests cover the recompute
and the GF(2) re-force, firmware-free.
"""

from __future__ import annotations

import zlib

import pytest

from lambotool.bcb import BcbError
from lambotool.calib.checksum import _gf2_solve, crc32_zlib, force_crc32
from lambotool.odx import DEADBEEF, block_crc32, block_fw_checksum, reforce_block


def test_crc32_zlib_equals_stdlib():
    # the ECU uses the standard reflected CRC-32; LamboTool's parameterised
    # crc32_zlib must equal stdlib zlib.crc32 (the reference used by the forcer).
    for d in (b"", b"abc", bytes(range(256)) * 7):
        assert crc32_zlib(d) == zlib.crc32(d) & 0xFFFFFFFF


def test_force_crc32_hits_target_and_preserves_rest():
    data = bytes(range(256)) * 40 + b"\x00" * 16
    off = len(data) - 16
    out = force_crc32(data, off, 0xDEADBEEF)
    assert zlib.crc32(out) & 0xFFFFFFFF == 0xDEADBEEF
    assert len(out) == len(data)
    assert out[:off] == data[:off]                 # only the fixup window changed
    assert out[off + 4:] == data[off + 4:]


def test_force_crc32_round_trips_many_targets():
    data = bytes(range(251)) * 30
    for t in (0, 0xFFFFFFFF, 0x12345678, zlib.crc32(b"x") & 0xFFFFFFFF):
        assert zlib.crc32(force_crc32(data, 100, t)) & 0xFFFFFFFF == t


def test_force_crc32_rejects_bad_window():
    with pytest.raises(ValueError):
        force_crc32(b"\x00" * 10, 8, 0)            # 4 bytes don't fit at off 8 of 10
    with pytest.raises(ValueError):
        force_crc32(b"\x00" * 10, 0, 0, nbytes=3)  # need >= 4 unknowns for a 32-bit CRC


def test_gf2_solve_detects_unsolvable():
    with pytest.raises(ValueError):
        _gf2_solve([2, 4, 8], 1)                   # even-only span can't reach bit 0


def test_block_checksums():
    d = bytes(range(256)) * 100
    assert block_fw_checksum(d) == zlib.crc32(d) & 0xFFFF
    assert block_crc32(d) == zlib.crc32(d) & 0xFFFFFFFF


def test_reforce_restores_canonical_crc_and_keeps_marker():
    block = bytearray(bytes(range(256)) * 20)
    block[-4:] = DEADBEEF
    orig = block_crc32(block)
    edited = bytearray(block)
    edited[0x100] ^= 0xFF                           # a calibration edit
    assert block_crc32(edited) != orig
    fixed = reforce_block(bytes(edited), orig)
    assert block_crc32(fixed) == orig              # canonical full CRC-32 restored
    assert block_fw_checksum(fixed) == (orig & 0xFFFF)
    assert fixed[-4:] == DEADBEEF                   # end marker untouched
    assert fixed[0x100] == edited[0x100]           # the edit survived


def test_reforce_requires_deadbeef_trailer():
    with pytest.raises(BcbError):
        reforce_block(b"\x00" * 100, 0x1234)
