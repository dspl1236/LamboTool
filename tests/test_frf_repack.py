"""FRF wrapper codec + full ODX-F re-pack.

Firmware-free: synthetic BCB blocks (with 0xDEADBEEF trailers and ODX
FW-CHECKSUMs) exercise the whole decode -> edit -> re-pack -> re-decode loop and
the symmetric FRF keystream.
"""

from __future__ import annotations

import zlib

import pytest

from lambotool.bcb_type1 import encode_payload
from lambotool.forge import ForgeDisabled, vag_block_hash, verify_e3
from lambotool.forge.safety import ENV_LATCH, ENV_TOKEN
from lambotool.frf import FrfError, frf_xor, looks_like_frf, unwrap_frf, wrap_frf
from lambotool.odx import (
    DEADBEEF,
    assemble_image,
    block_crc32,
    decode_blocks,
    parse_odx,
    repack_odx,
    rsa_signatures,
)

MASK = b"BiWbBuD101"
# a fixed synthetic 1024-bit modulus (stands in for a recovered RSA-1024 e=3 key)
N = (1 << 1023) | 0x1234_5789_ABCD_EF01 | 1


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


# ── re-sign (forge into a SIG_S container) ────────────────────────────────────

def _odx_signed(data: bytes, start: int = 0x80004000, src: int = 1) -> str:
    payload = _bcb(data, start)
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n<ODX><FLASH><SHORT-NAME>FL_S</SHORT-NAME>'
        f'<FLASHDATA ID="FD_0"><SHORT-NAME>DB_01DATA</SHORT-NAME>'
        f"<COMPRESSED-SIZE>{len(payload)}</COMPRESSED-SIZE>"
        f"<UNCOMPRESSED-SIZE>{len(data)}</UNCOMPRESSED-SIZE>"
        f'<ENCRYPT-COMPRESS-METHOD TYPE="A_BYTEFIELD">11</ENCRYPT-COMPRESS-METHOD>'
        f'<DATAFORMAT SELECTION="BINARY"/><DATA>{payload.hex().upper()}</DATA></FLASHDATA>'
        f'<DATABLOCK ID="DB_0" TYPE="FLASH_DATA"><SHORT-NAME>DB_01DATA</SHORT-NAME>'
        f'<FLASHDATA-REF ID-REF="FD_0"/>'
        f"<SEGMENT><SHORT-NAME>SEG</SHORT-NAME>"
        f"<SOURCE-START-ADDRESS>{src:X}</SOURCE-START-ADDRESS>"
        f"<COMPRESSED-SIZE>{len(payload)}</COMPRESSED-SIZE>"
        f"<UNCOMPRESSED-SIZE>{len(data)}</UNCOMPRESSED-SIZE></SEGMENT></DATABLOCK>"
        f"<SECURITY><SECURITY-METHOD>SIG_SHA1-RSA1024_S</SECURITY-METHOD>"
        f'<FW-SIGNATURE>{"AA" * 128}</FW-SIGNATURE><VALIDITY-FOR>DB_01DATA</VALIDITY-FOR>'
        "</SECURITY></FLASH></ODX>"
    )


def test_rsa_signatures_detects_sig_s_and_skips_checksum_only():
    a = _blockdata(1000, 9)
    assert rsa_signatures(parse_odx(_odx_signed(a))) == [
        {"block": "DB_01DATA", "method": "SIG_SHA1-RSA1024_S", "bytes": "128"}]
    assert rsa_signatures(parse_odx(_odx([("DB_01DATA", a, 0x80004000, 1)]))) == []


def test_resign_forges_lax_valid_signature(monkeypatch):
    monkeypatch.setenv(ENV_LATCH, ENV_TOKEN)
    a = _blockdata(1500, 11)
    text = _odx_signed(a, src=1)
    img, _, _ = assemble_image(parse_odx(text))
    new_text, _, blocks = repack_odx(text, img, sign=N, ff=1, arm=True)
    assert blocks[0].resigned is True and all(b.verified for b in blocks)
    sig_hex = next(e["FW-SIGNATURE"] for e in parse_odx(new_text).securities
                   if (e.get("method") or "").startswith("SIG"))
    sig = bytes.fromhex(sig_hex)
    assert sig != b"\xAA" * 128                        # actually re-forged
    assert verify_e3(sig, N, vag_block_hash(1, len(a), a))     # lax-valid for the block


def test_resign_is_gated_without_arm(monkeypatch):
    monkeypatch.setenv(ENV_LATCH, ENV_TOKEN)
    a = _blockdata(1000, 13)
    img, _, _ = assemble_image(parse_odx(_odx_signed(a)))
    with pytest.raises(ForgeDisabled):
        repack_odx(_odx_signed(a), img, sign=N, arm=False)


def test_repack_handles_crc32_method_and_full_width():
    # EB tresos names the checksum method "CRC32" (not AUDI-VW's "CRC") and some
    # (plaintext) modules use a full 32-bit FW-CHECKSUM field. Re-pack must key off
    # the FW-CHECKSUM presence (not the method string) and keep the field's width.
    a = _blockdata(1500, 21)
    payload = _bcb(a, 0x80004000)
    text = (
        '<?xml version="1.0" encoding="UTF-8"?>\n<ODX><FLASH><SHORT-NAME>FL_W</SHORT-NAME>'
        f'<FLASHDATA ID="FD_0"><SHORT-NAME>DB_01DATA</SHORT-NAME>'
        f"<COMPRESSED-SIZE>{len(payload)}</COMPRESSED-SIZE><UNCOMPRESSED-SIZE>{len(a)}</UNCOMPRESSED-SIZE>"
        f'<ENCRYPT-COMPRESS-METHOD TYPE="A_BYTEFIELD">11</ENCRYPT-COMPRESS-METHOD>'
        f'<DATAFORMAT SELECTION="BINARY"/><DATA>{payload.hex().upper()}</DATA></FLASHDATA>'
        f'<DATABLOCK ID="DB_0" TYPE="FLASH_DATA"><SHORT-NAME>DB_01DATA</SHORT-NAME>'
        f'<FLASHDATA-REF ID-REF="FD_0"/><SEGMENT><SHORT-NAME>SEG</SHORT-NAME>'
        f"<SOURCE-START-ADDRESS>1</SOURCE-START-ADDRESS><COMPRESSED-SIZE>{len(payload)}</COMPRESSED-SIZE>"
        f"<UNCOMPRESSED-SIZE>{len(a)}</UNCOMPRESSED-SIZE></SEGMENT></DATABLOCK>"
        f"<SECURITY><SECURITY-METHOD>CRC32</SECURITY-METHOD>"
        f"<FW-CHECKSUM>{zlib.crc32(a) & 0xFFFFFFFF:08X}</FW-CHECKSUM>"
        f"<VALIDITY-FOR>DB_01DATA</VALIDITY-FOR></SECURITY></FLASH></ODX>"
    )
    img, _, _ = assemble_image(parse_odx(text))
    edited = bytearray(img)
    edited[0x4000 + 50] ^= 0xFF
    new_text, _, blocks = repack_odx(text, bytes(edited))
    assert all(b.verified for b in blocks)
    a_edit = bytes(edited[0x4000:0x4000 + len(a)])
    fw = next(e["FW-CHECKSUM"] for e in parse_odx(new_text).securities if e.get("FW-CHECKSUM"))
    assert len(fw) == 8                                       # 8-hex field width preserved
    assert int(fw, 16) == (zlib.crc32(a_edit) & 0xFFFFFFFF)   # updated full 32-bit, not truncated
