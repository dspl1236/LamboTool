"""
Firmware-free tests for the MED9 BCB Type1 container reader.

A synthetic BCB block (ASCII section header + binary payload, then XOR-FF'd the
way MED9 SGO blocks store it) exercises the de-XOR, the section parse, the flash
region derivation and the compressed-vs-raw detection.
"""

from __future__ import annotations

import struct
import zlib

import pytest

from lambotool.bcb import (
    assemble_med9_image,
    decompress,
    decompress_sgo,
    parse_bcb,
    xorff,
)
from lambotool.bcb_type1 import (
    BcbError,
    decode_payload,
    mask_text,
)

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


# ── BCB Type1 decompression ──────────────────────────────────────────────────
# The library only DECODES. The helpers below are a test-only encoder, just
# enough to manufacture valid BCB payloads to decode; nothing in lambotool
# re-encodes a block.

def _encode_payload(data: bytes, mask: bytes) -> bytes:
    """Build a BCB payload (1A 01 + masked token stream): a fill token for a long
    run of one byte, a literal token otherwise."""
    stream = bytearray()
    i, n = 0, len(data)
    while i < n:
        run = 1
        while i + run < n and data[i + run] == data[i] and run < 0x3FFF:
            run += 1
        if run >= 4:
            stream += struct.pack(">H", (1 << 14) | run) + data[i:i + 1]
            i += run
        else:
            j = i
            while j < n and j - i < 0x3FFF:
                r = 1
                while j + r < n and data[j + r] == data[j] and r < 4:
                    r += 1
                if r >= 4:
                    break
                j += 1
            stream += struct.pack(">H", j - i) + data[i:j]
            i = j
    stream += b"\xc0\x00" + (sum(data) & 0xFFFFFF).to_bytes(3, "big")
    return _mask_stream(bytes(stream), mask)


def _encode_literal(data: bytes, mask: bytes) -> bytes:
    """Encode with literal tokens only, so long runs stay visible (for the mask
    derivation test)."""
    stream = bytearray()
    for off in range(0, len(data), 0x3FFF):
        chunk = data[off:off + 0x3FFF]
        stream += struct.pack(">H", len(chunk)) + chunk
    stream += b"\xc0\x00" + (sum(data) & 0xFFFFFF).to_bytes(3, "big")
    return _mask_stream(bytes(stream), mask)


def _mask_stream(body: bytes, mask: bytes) -> bytes:
    key = (mask * (len(body) // len(mask) + 1))[:len(body)]
    return b"\x1a\x01" + bytes(x ^ y for x, y in zip(body, key))


def _container(data, mask, start=0x404000, checksum=None, encoder=None):
    """A full de-XOR'd BCB container (ASCII header + payload). parse_bcb takes it
    XOR-FF'd (as an SGO stores it)."""
    enc = encoder or _encode_payload
    cs = (sum(data) & 0xFFFFFF) if checksum is None else checksum
    end = start + len(data) - 1
    header = ("[SOURCE]\nT_2Ng.S19 01.01.2020 10:00:00\n"
              f"[CHECKSUM]\n{cs:X}\n"
              "[FORMAT]\nBCB Type1 (C) R. Bosch GmbH 2000 K3/EMW3-Ws\n"
              f"[START_ADDRESS]\n{start:X}\n[END_ADDRESS]\n{end:X}\n").encode("latin-1")
    return header + enc(data, mask)


def _sgo_block(flash, mask, start, encoder=None):
    """A dict shaped like lambotool.sgo.SGO's block entries."""
    return {"format": 0x11,
            "data": xorff(_container(flash, mask, start=start, encoder=encoder)),
            "check": (start, start + len(flash) - 1),
            "cksum": f"{zlib.crc32(flash) & 0xFFFF:04X}"}


class _FakeSGO:
    def __init__(self, blocks):
        self.blocks = blocks


FLASH = bytes(range(200)) + b"\x00" * 300 + bytes(range(100))   # literals + a run


def test_decode_payload_roundtrip_known_mask():
    payload = _encode_payload(FLASH, b"CodeRobert")
    r = decode_payload(payload, checksum=sum(FLASH) & 0xFFFFFF, span=len(FLASH))
    assert r.data == FLASH
    assert r.mask == b"CodeRobert"
    assert r.checksum == sum(FLASH) & 0xFFFFFF
    assert r.fill_tokens >= 1 and r.literal_tokens >= 1


def test_decode_payload_auto_mask_picks_the_right_one():
    payload = _encode_payload(FLASH, b"GEHEIM")       # a different known mask
    r = decode_payload(payload, checksum=sum(FLASH) & 0xFFFFFF)
    assert r.data == FLASH and r.mask == b"GEHEIM"


def test_decode_payload_checksum_mismatch():
    payload = _encode_payload(FLASH, b"CodeRobert")
    with pytest.raises(BcbError):
        decode_payload(payload, checksum=0x123456, mask=b"CodeRobert")


def test_decode_payload_span_mismatch():
    payload = _encode_payload(FLASH, b"CodeRobert")
    with pytest.raises(BcbError):
        decode_payload(payload, span=len(FLASH) + 1, mask=b"CodeRobert")


def test_decode_payload_wrong_mask_refused():
    payload = _encode_payload(FLASH, b"CodeRobert")
    with pytest.raises(BcbError):
        decode_payload(payload, checksum=sum(FLASH) & 0xFFFFFF, mask=b"GEHEIM")


def test_decode_payload_bad_magic():
    with pytest.raises(BcbError):
        decode_payload(b"\x00\x01rest", mask=b"GEHEIM")


def test_derive_mask_recovers_unknown():
    flash = b"\x00" * 2000                             # zero runs print the mask
    payload = _encode_literal(flash, b"QZPX")          # not a known mask
    r = decode_payload(payload, checksum=0, span=2000)
    assert r.data == flash and r.mask == b"QZPX"


def test_decompress_bridge_via_parse_bcb():
    blk = parse_bcb(xorff(_container(FLASH, b"CodeRobert", start=0x404000)))
    r = decompress(blk)                                # checksum + span from header
    assert r.data == FLASH


def test_decompress_rejects_non_bcb():
    blk = parse_bcb(xorff(b"[NOPE]\nx\n\x00\x01"))
    assert not blk.is_bcb
    with pytest.raises(BcbError):
        decompress(blk)


def test_mask_text():
    assert mask_text(b"CodeRobert") == "'CodeRobert'"
    assert mask_text(b"\x24\xaa\x41") == "hex 24AA41"


def test_decompress_sgo_and_assemble():
    f0 = bytes(range(256)) * 4
    f1 = b"\xAA" * 0x400
    sgo = _FakeSGO([
        _sgo_block(f0, b"CodeRobert", 0x404000),
        _sgo_block(f1, b"GEHEIM", 0x020000),
        {"format": 0x00, "data": b"\x00", "check": (0, 0), "cksum": "0000"},
    ])
    outcomes = decompress_sgo(sgo)
    assert outcomes[0].ok and outcomes[0].result.data == f0
    assert "SGO CRC" in outcomes[0].descriptor_note
    assert outcomes[1].ok and outcomes[1].result.data == f1
    assert not outcomes[2].ok and outcomes[2].format == 0x00   # non-BCB untouched
    image, size = assemble_med9_image(outcomes)
    assert image[0x404000:0x404000 + len(f0)] == f0
    assert image[0x020000:0x020000 + len(f1)] == f1
    assert size == 0x404000 + len(f0)


def test_decompress_sgo_neighbour_mask_rescue():
    # a tiny block (too small for mask derivation) with an unknown mask is
    # rescued by the mask that decoded a big neighbour using the same mask.
    big = b"\x00" * 3000
    tiny = b"\x11\x22\x33\x44\x55\x66\x77\x88"
    tiny_blk = parse_bcb(_sgo_block(tiny, b"WXYZ", 0x020000)["data"])
    with pytest.raises(BcbError):
        decompress(tiny_blk)                           # fails on its own
    sgo = _FakeSGO([
        _sgo_block(big, b"WXYZ", 0x010000, encoder=_encode_literal),
        _sgo_block(tiny, b"WXYZ", 0x020000),
    ])
    outcomes = decompress_sgo(sgo)                     # neighbour rescue
    assert outcomes[0].ok and outcomes[0].result.data == big
    assert outcomes[1].ok and outcomes[1].result.data == tiny
    assert outcomes[1].result.mask == b"WXYZ"
