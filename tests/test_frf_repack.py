"""FRF wrapper codec + full ODX-F re-pack.

Firmware-free: synthetic BCB blocks (with 0xDEADBEEF trailers and ODX
FW-CHECKSUMs) exercise the whole decode -> edit -> re-pack -> re-decode loop and
the symmetric FRF keystream.
"""

from __future__ import annotations

import zlib

import pytest

from lambotool.bcb_type1 import encode_payload
from lambotool.frf import FrfError, frf_xor, looks_like_frf, unwrap_frf, wrap_frf
from lambotool.odx import (
    DEADBEEF,
    assemble_image,
    block_crc32,
    decode_blocks,
    parse_odx,
    repack_odx,
)

MASK = b"BiWbBuD101"


# ── FRF codec ─────────────────────────────────────────────────────────────────

def test_frf_xor_is_self_inverse():
    for d in (b"", b"abc", bytes(range(256)) * 5):
        assert frf_xor(frf_xor(d)) == d


def test_frf_wrap_unwrap_round_trip():
    odx = b"<ODX><FLASH><SHORT-NAME>X</SHORT-NAME></FLASH></ODX>"
    frf = wrap_frf(odx, arcname="x.odx")
    assert looks_like_frf(frf)
    assert not looks_like_frf(odx)
    assert unwrap_frf(frf) == odx


def test_unwrap_non_frf_raises():
    with pytest.raises(FrfError):
        unwrap_frf(b"plain bytes, definitely not an obfuscated zip" * 4)


# ── re-pack ───────────────────────────────────────────────────────────────────

def _blockdata(n: int, seed: int) -> bytes:
    body = bytes((seed * 7 + i * 3) & 0xFF for i in range(n - 4))
    return body + DEADBEEF            # end marker, as real MED17 blocks do


def _bcb(data: bytes, start: int) -> bytes:
    end = start + len(data) - 1
    header = (
        f"[SOURCE]\nT.S19\n[CHECKSUM]\n{sum(data) & 0xFFFFFF:06X}\n"
        f"[FORMAT]\nBCB Type1 (C) R. Bosch GmbH 2000\n"
        f"[START_ADDRESS]\n{start:X}\n[END_ADDRESS]\n{end:X}\n"
    ).encode("ascii")
    return header + encode_payload(data, MASK)


def _odx(blocks) -> str:
    fds, dbs, secs = [], [], []
    for i, (name, data, start, src) in enumerate(blocks):
        payload = _bcb(data, start)
        fid = f"FD_{i}"
        fds.append(
            f'<FLASHDATA ID="{fid}"><SHORT-NAME>{name}</SHORT-NAME>'
            f"<COMPRESSED-SIZE>{len(payload)}</COMPRESSED-SIZE>"
            f"<UNCOMPRESSED-SIZE>{len(data)}</UNCOMPRESSED-SIZE>"
            f'<ENCRYPT-COMPRESS-METHOD TYPE="A_BYTEFIELD">11</ENCRYPT-COMPRESS-METHOD>'
            f'<DATAFORMAT SELECTION="BINARY"/><DATA>{payload.hex().upper()}</DATA></FLASHDATA>'
        )
        dbs.append(
            f'<DATABLOCK ID="DB_{i}" TYPE="FLASH_DATA"><SHORT-NAME>{name}</SHORT-NAME>'
            f'<FLASHDATA-REF ID-REF="{fid}"/>'
            f"<SEGMENT><SHORT-NAME>SEG</SHORT-NAME>"
            f"<SOURCE-START-ADDRESS>{src:X}</SOURCE-START-ADDRESS>"
            f"<COMPRESSED-SIZE>{len(payload)}</COMPRESSED-SIZE>"
            f"<UNCOMPRESSED-SIZE>{len(data)}</UNCOMPRESSED-SIZE></SEGMENT></DATABLOCK>"
        )
        secs.append(
            f"<SECURITY><SECURITY-METHOD>CRC</SECURITY-METHOD>"
            f"<FW-CHECKSUM>{zlib.crc32(data) & 0xFFFF:04X}</FW-CHECKSUM>"
            f"<VALIDITY-FOR>{name}</VALIDITY-FOR></SECURITY>"
        )
    return ('<?xml version="1.0" encoding="UTF-8"?>\n'
            "<ODX><FLASH><SHORT-NAME>FL_T</SHORT-NAME>"
            + "".join(fds) + "".join(dbs) + "".join(secs) + "</FLASH></ODX>")


def _redecode(text):
    return {o.block.start_address: o.result.data
            for o in decode_blocks(parse_odx(text)) if o.ok and o.block}


def test_repack_recomputes_fw_checksum_and_round_trips():
    a, b = _blockdata(2000, 1), _blockdata(1500, 2)
    text = _odx([("DB_01DATA", a, 0x80004000, 1), ("DB_02DATA", b, 0x80020000, 2)])
    img, base, _ = assemble_image(parse_odx(text))
    assert base == 0x80000000
    edited = bytearray(img)
    edited[0x4000 + 10] ^= 0xFF                       # edit block A
    new_text, rbase, blocks = repack_odx(text, bytes(edited))
    assert rbase == 0x80000000 and all(bl.verified for bl in blocks)
    a_edit = bytes(edited[0x4000:0x4000 + len(a)])
    fw_a = next(bl.fw_checksum for bl in blocks if bl.start_address == 0x80004000)
    assert fw_a == (zlib.crc32(a_edit) & 0xFFFF)      # FW-CHECKSUM reflects the edit
    assert _redecode(new_text)[0x80004000] == a_edit


def test_repack_reforce_restores_canonical_crc():
    a = _blockdata(2000, 3)
    text = _odx([("DB_01DATA", a, 0x80004000, 1)])
    img, _, _ = assemble_image(parse_odx(text))
    orig_crc = block_crc32(a)
    edited = bytearray(img)
    edited[0x4000 + 20] ^= 0xFF
    new_text, _, blocks = repack_odx(text, bytes(edited), reforce=True)
    assert all(bl.verified for bl in blocks)
    stored = _redecode(new_text)[0x80004000]
    assert block_crc32(stored) == orig_crc            # canonical full CRC-32 restored
    assert stored[-4:] == DEADBEEF
    assert stored[20] == edited[0x4000 + 20]          # the edit survived


def test_repack_to_frf_round_trips_through_decode():
    a = _blockdata(1200, 5)
    text = _odx([("DB_01DATA", a, 0x80004000, 1)])
    img, _, _ = assemble_image(parse_odx(text))
    new_text, _, _ = repack_odx(text, img)
    frf = wrap_frf(new_text.encode("utf-8"), arcname="x.odx")
    back = unwrap_frf(frf).decode("utf-8")
    assert _redecode(back)[0x80004000] == a           # .odx->.frf->.odx->decode intact
