"""MED17/EDC17 ODX-F BCB Type1 decode / assemble / re-encode.

Synthetic ODX-F containers only — no firmware. A method-11 FLASHDATA payload is a
*clear* BCB Type1 container (``[SOURCE]`` at offset 0), the format
:mod:`lambotool.bcb` already codes for MED9; these tests cover the ODX wiring that
turns such containers into a plaintext TriCore image and back, with a corrected
container ``[CHECKSUM]`` and no signature touched.
"""

from __future__ import annotations

from lambotool.bcb import looks_like_bcb, parse_bcb, xorff
from lambotool.bcb_type1 import encode_payload
from lambotool.odx import (
    assemble_image,
    decode_blocks,
    parse_odx,
    reencode_block,
)

MASK = b"BiWbBuD101"


def _bcb(data: bytes, start: int, *, cks_width: int = 6, source: str = "T.S19") -> bytes:
    """Build a clear BCB Type1 container for ``data`` at flash ``start`` (LF
    newlines, as the real MED17 ODX-F generator writes them)."""
    end = start + len(data) - 1
    cks = sum(data) & 0xFFFFFF
    header = (
        f"[SOURCE]\n{source}\n"
        f"[CHECKSUM]\n{cks:0{cks_width}X}\n"
        f"[FORMAT]\nBCB Type1 (C) R. Bosch GmbH 2000\n"
        f"[START_ADDRESS]\n{start:X}\n[END_ADDRESS]\n{end:X}\n"
    ).encode("ascii")
    return header + encode_payload(data, MASK)


def _odx(blocks) -> str:
    """blocks: list of (short_name, payload_bytes, src_block_no, method)."""
    fds, dbs = [], []
    for i, (name, payload, src, method) in enumerate(blocks):
        fid = f"FD_{i}"
        fds.append(
            f'<FLASHDATA ID="{fid}"><SHORT-NAME>{name}</SHORT-NAME>'
            f"<COMPRESSED-SIZE>{len(payload)}</COMPRESSED-SIZE>"
            f"<UNCOMPRESSED-SIZE>0</UNCOMPRESSED-SIZE>"
            f'<ENCRYPT-COMPRESS-METHOD TYPE="A_BYTEFIELD">{method}</ENCRYPT-COMPRESS-METHOD>'
            f'<DATAFORMAT SELECTION="BINARY"/><DATA>{payload.hex().upper()}</DATA></FLASHDATA>'
        )
        dbs.append(
            f'<DATABLOCK ID="DB_{i}" TYPE="FLASH_DATA"><SHORT-NAME>{name}</SHORT-NAME>'
            f'<FLASHDATA-REF ID-REF="{fid}"/>'
            f"<SEGMENT><SHORT-NAME>SEG</SHORT-NAME>"
            f"<SOURCE-START-ADDRESS>{src:X}</SOURCE-START-ADDRESS>"
            f"<COMPRESSED-SIZE>{len(payload)}</COMPRESSED-SIZE>"
            f"<UNCOMPRESSED-SIZE>0</UNCOMPRESSED-SIZE></SEGMENT></DATABLOCK>"
        )
    return ("<ODX><FLASH><SHORT-NAME>FL_TEST</SHORT-NAME>"
            + "".join(fds) + "".join(dbs) + "</FLASH></ODX>")


def _sample(n: int, seed: int = 1) -> bytes:
    """Deterministic, mildly compressible bytes (runs + varied literals)."""
    out = bytearray()
    x = seed & 0xFFFF
    while len(out) < n:
        x = (x * 1103515245 + 12345) & 0xFFFF
        if x & 1:
            out += bytes([x & 0xFF]) * (4 + (x >> 8) % 12)   # a run
        else:
            out += bytes((x >> i) & 0xFF for i in range(0, 16, 2))  # literals
    return bytes(out[:n])


# ── classification ───────────────────────────────────────────────────────────

def test_looks_like_bcb_clear_wrapped_and_not():
    data = _sample(300)
    clear = _bcb(data, 0x80004000)
    assert looks_like_bcb(clear) == (True, True)
    assert looks_like_bcb(xorff(clear)) == (True, False)
    assert looks_like_bcb(b"\x00\x11not a container") == (False, False)


def test_method11_bcb_is_not_flagged_encrypted():
    data = _sample(400)
    of = parse_odx(_odx([("DB_01DATA", _bcb(data, 0x80004000), 1, "11")]))
    assert of.is_bcb is True
    assert of.encrypted is False
    assert of.datablocks[0].flashdata.is_bcb is True


def test_real_encryption_method_stays_encrypted():
    # a genuinely encrypted payload (not a BCB container) with a method set
    of = parse_odx(_odx([("DB_01DATA", b"\xDE\xAD\xBE\xEF" * 64, 1, "2A")]))
    assert of.is_bcb is False
    assert of.encrypted is True


# ── decode ───────────────────────────────────────────────────────────────────

def test_decode_roundtrip_and_checksum():
    data = _sample(5000, seed=7)
    of = parse_odx(_odx([("DB_01DATA", _bcb(data, 0x80004000), 1, "11")]))
    outs = decode_blocks(of)
    assert len(outs) == 1 and outs[0].ok
    assert outs[0].result.data == data
    assert int(outs[0].block.checksum, 16) == (sum(data) & 0xFFFFFF)


def test_erase_and_encrypted_blocks_are_skipped():
    data = _sample(600)
    of = parse_odx(_odx([
        ("DB_01ERASEDATA", b"\x00", 1, "00"),         # ERASE: 1-byte, not BCB
        ("DB_01DATA", _bcb(data, 0x80004000), 1, "11"),
        ("DB_02DATA", b"\x99" * 128, 2, "2A"),         # encrypted: not BCB
    ]))
    outs = decode_blocks(of)
    assert len(outs) == 1
    assert outs[0].result.data == data


# ── assemble ─────────────────────────────────────────────────────────────────

def test_assemble_places_blocks_and_rounds_base():
    a = _sample(4000, seed=1)
    b = _sample(3000, seed=2)
    of = parse_odx(_odx([
        ("DB_01DATA", _bcb(a, 0x80004000), 1, "11"),
        ("DB_02DATA", _bcb(b, 0x80020000), 2, "11"),
    ]))
    img, base, outs = assemble_image(of)
    assert base == 0x80000000                       # min start rounded to 1 MiB
    assert all(o.ok for o in outs)
    assert img[0x4000:0x4000 + len(a)] == a
    assert img[0x20000:0x20000 + len(b)] == b
    assert img[0x0000:0x4000] == b"\xFF" * 0x4000   # gap before first block filled


# ── re-encode ────────────────────────────────────────────────────────────────

def test_reencode_unchanged_is_byte_exact():
    data = _sample(5000, seed=3)
    container = _bcb(data, 0x80004000)
    blk = parse_bcb(container, decoded=True)
    assert reencode_block(blk, data, MASK) == container


def test_reencode_corrects_checksum_on_edit():
    data = _sample(5000, seed=4)
    of = parse_odx(_odx([("DB_01DATA", _bcb(data, 0x80004000), 1, "11")]))
    out = decode_blocks(of)[0]
    edited = bytearray(data)
    edited[100] ^= 0xFF
    edited = bytes(edited)
    new_block = reencode_block(out.block, edited, out.result.mask)
    blk2 = parse_bcb(new_block, decoded=True)
    from lambotool.bcb import decompress
    assert decompress(blk2).data == edited
    assert int(blk2.checksum, 16) == (sum(edited) & 0xFFFFFF)
    assert int(blk2.checksum, 16) != (sum(data) & 0xFFFFFF)


def test_reencode_preserves_minimal_checksum_width():
    # a block whose byte sum has a zero top nibble -> the generator stores it in
    # minimal hex width (no leading zero); re-encode must keep that width.
    data = b"\x01" * 100                     # sum 100 = 0x000064 -> minimal "64"
    container = _bcb(data, 0x80004000, cks_width=0)   # header stores "64"
    blk = parse_bcb(container, decoded=True)
    assert blk.checksum == "64"
    out = reencode_block(blk, data, MASK)
    assert b"[CHECKSUM]\n64\n" in out
    assert out == container                  # byte-exact, no 0-padding added
