"""Tests for the clean-room BCB Type1 encoder / block re-encode (lambotool.bcb_type1
encode_payload, lambotool.bcb encode_bcb / sgo_block_cksum).

The encoder is the inverse of the decoder: round-trip must be exact and the
24-bit byte-sum checksum must track the data, so an edited block re-encodes with
a corrected [CHECKSUM] (and no signature touched)."""
import zlib

import pytest

from lambotool.bcb import (
    BcbBlock,
    BcbError,
    decompress,
    encode_bcb,
    parse_bcb,
    sgo_block_cksum,
    xorff,
)
from lambotool.bcb_type1 import decode_payload, encode_payload

MASK = b"CodeRobert"


def _plain(n, seed=1):
    """Deterministic pseudo flash data: literals with occasional fill runs."""
    out = bytearray()
    x = seed
    while len(out) < n:
        x = (x * 1103515245 + 12345) & 0xFFFFFFFF
        if x & 0x30 == 0:                       # occasional fill run (>= min_fill)
            out += bytes([x & 0xFF]) * ((x >> 8) % 20 + 4)
        else:
            out += bytes([x & 0xFF, (x >> 8) & 0xFF, (x >> 16) & 0xFF])
    return bytes(out[:n])


@pytest.mark.parametrize("n", [0, 1, 7, 100, 0x3FFE, 0x3FFF, 0x4001, 50000])
def test_encode_payload_roundtrip(n):
    data = _plain(n)
    enc = encode_payload(data, MASK)
    assert enc[:2] == b"\x1a\x01"
    res = decode_payload(enc, mask=MASK)
    assert res.data == data
    assert res.checksum == (sum(data) & 0xFFFFFF)


def test_encode_payload_fill_heavy_compresses():
    data = b"\xff" * 100000 + b"\x00" * 50000 + bytes(range(256)) * 10
    enc = encode_payload(data, MASK)
    assert len(enc) < len(data)                 # runs collapse to fill tokens
    assert decode_payload(enc, mask=MASK).data == data


def test_encode_payload_empty_mask_rejected():
    with pytest.raises(BcbError):
        encode_payload(b"abc", b"")


def test_encode_payload_other_mask():
    data = _plain(3000)
    for mask in (b"GEHEIM", b"MILKYWAY", b"\x11\x22\x33"):
        assert decode_payload(encode_payload(data, mask), mask=mask).data == data


def _make_block(data, mask=MASK, start=0x40000):
    end = start + len(data) - 1
    cks = sum(data) & 0xFFFFFF
    header = (f"[SOURCE]\r\ntest.S19 01.01.2020 00:00:00\r\n"
              f"[CHECKSUM]\r\n{cks:06X}\r\n"
              f"[FORMAT]\r\nBCB Type1 (C) R. Bosch GmbH 2000 K3/EMW3-Ws\r\n"
              f"[START_ADDRESS]\r\n{start:06X}\r\n"
              f"[END_ADDRESS]\r\n{end:06X}\r\n").encode("ascii")
    return xorff(header + encode_payload(data, mask))


def test_make_block_decodes():
    data = _plain(4096)
    blk = parse_bcb(_make_block(data))
    assert blk.is_bcb
    assert blk.header_raw                        # header captured for re-encode
    assert decompress(blk).data == data


def test_encode_bcb_corrects_checksum_on_edit():
    data = _plain(4096)
    blk = parse_bcb(_make_block(data))
    edited = bytearray(data)
    edited[123] ^= 0xFF
    blk2 = parse_bcb(encode_bcb(blk, bytes(edited), MASK))
    assert decompress(blk2).data == bytes(edited)
    assert blk2.checksum == f"{sum(edited) & 0xFFFFFF:06X}"
    assert blk2.checksum != blk.checksum         # correction actually changed it


def test_encode_bcb_unchanged_reproduces_checksum():
    data = _plain(2048)
    blk = parse_bcb(_make_block(data))
    blk2 = parse_bcb(encode_bcb(blk, data, MASK))
    assert blk2.checksum == blk.checksum == f"{sum(data) & 0xFFFFFF:06X}"


def test_encode_bcb_preserves_header_fields():
    data = _plain(1024)
    blk = parse_bcb(_make_block(data))
    edited = bytes(b ^ 0x01 for b in data)
    blk2 = parse_bcb(encode_bcb(blk, edited, MASK))
    assert blk2.source == blk.source
    assert blk2.format == blk.format
    assert blk2.start_address == blk.start_address
    assert blk2.end_address == blk.end_address


def test_encode_bcb_requires_header():
    with pytest.raises(BcbError):
        encode_bcb(BcbBlock(), b"data", MASK)


def test_sgo_block_cksum_is_crc32_low_word():
    data = _plain(500)
    assert sgo_block_cksum(data) == (zlib.crc32(data) & 0xFFFF)
