"""
Firmware-free tests for the MED9 BCB Type1 container reader.

A synthetic BCB block (ASCII section header + binary payload, then XOR-FF'd the
way MED9 SGO blocks store it) exercises the de-XOR, the section parse, the flash
region derivation and the compressed-vs-raw detection.
"""

from __future__ import annotations

from lambotool.bcb import BcbBlock, parse_bcb, xorff

HEADER = (
    "[SOURCE]\nTEST_2Ng.S19 01.01.2020 10:00:00\n"
    "[CHECKSUM]\nABCD12\n"
    "[FORMAT]\nBCB Type1 (C) R. Bosch GmbH 2000 K3/EMW3-Ws\n"
    "[START_ADDRESS]\n404000\n"
    "[END_ADDRESS]\n47FFFF\n"
).encode("latin-1")
PAYLOAD = bytes(range(256)) * 4            # 1024 binary bytes (starts with 0x00)


def test_xorff_roundtrip():
    assert xorff(xorff(b"hello\xff\x00")) == b"hello\xff\x00"
    assert xorff(b"\x20") == b"\xdf"        # space -> the 0xDF padding MED9 uses


def test_parse_bcb_header_and_region():
    blk = parse_bcb(xorff(HEADER + PAYLOAD))
    assert blk.is_bcb
    assert blk.source == "TEST_2Ng.S19 01.01.2020 10:00:00"
    assert blk.checksum == "ABCD12"
    assert blk.format.startswith("BCB Type1 (C) R. Bosch GmbH")
    assert blk.start_address == 0x404000
    assert blk.end_address == 0x47FFFF
    assert blk.region_size == 0x7C000


def test_payload_split_and_compressed_flag():
    blk = parse_bcb(xorff(HEADER + PAYLOAD))
    assert blk.payload == PAYLOAD            # binary begins right after the header
    assert blk.is_compressed                 # 1024 stored << 0x7C000 region


def test_decoded_flag_skips_xorff():
    # when the caller already de-XOR'd, don't XOR again
    blk = parse_bcb(HEADER + PAYLOAD, decoded=True)
    assert blk.start_address == 0x404000 and blk.payload == PAYLOAD


def test_non_bcb_block_is_flagged():
    blk = parse_bcb(xorff(b"not a bcb container at all, just text\x00\x01\x02"))
    assert not blk.is_bcb
    assert blk.start_address == 0 and blk.region_size == 0
