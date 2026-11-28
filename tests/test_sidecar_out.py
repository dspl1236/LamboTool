"""Repack output taps (bin / odx / frf) + the provenance sidecar.

Firmware-free: synthetic BCB blocks (0xDEADBEEF trailers, real FW-CHECKSUMs)
drive the CLI end to end — decode -> edit -> re-pack to each format, and the
``<output>.lambo.json`` sidecar that records the block map, checksum
method/width and source container for a later ``--repack`` of a ``.bin``.
"""

from __future__ import annotations

import json
import zlib
from types import SimpleNamespace

from lambotool.cli import _repack_format, main
from lambotool.frf import looks_like_frf, unwrap_frf, wrap_frf
from lambotool.odx import DEADBEEF, assemble_image, decode_blocks, parse_odx
from lambotool.sidecar import (
    build_sidecar,
    load_sidecar,
    sidecar_path_for,
    write_sidecar,
)

MASK = b"BiWbBuD101"


def _blockdata(n: int, seed: int) -> bytes:
    return bytes((seed * 7 + i * 3) & 0xFF for i in range(n - 4)) + DEADBEEF


def _bcb(data: bytes, start: int) -> bytes:
    from lambotool.bcb_type1 import encode_payload
    end = start + len(data) - 1
    header = (
        f"[SOURCE]\nT.S19\n[CHECKSUM]\n{sum(data) & 0xFFFFFF:06X}\n"
        f"[FORMAT]\nBCB Type1 (C) R. Bosch GmbH 2000\n"
        f"[START_ADDRESS]\n{start:X}\n[END_ADDRESS]\n{end:X}\n"
    ).encode("ascii")
    return header + encode_payload(data, MASK)


def _odx(blocks, method: str = "CRC", width: int = 4) -> str:
    fds, dbs, secs = [], [], []
    cmask = (1 << (width * 4)) - 1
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
            f"<SECURITY><SECURITY-METHOD>{method}</SECURITY-METHOD>"
            f"<FW-CHECKSUM>{zlib.crc32(data) & cmask:0{width}X}</FW-CHECKSUM>"
            f"<VALIDITY-FOR>{name}</VALIDITY-FOR></SECURITY>"
        )
    return ('<?xml version="1.0" encoding="UTF-8"?>\n'
            "<ODX><FLASH><SHORT-NAME>FL_4G0906014_0013_V1</SHORT-NAME>"
            + "".join(fds) + "".join(dbs) + "".join(secs) + "</FLASH></ODX>")


def _redecode(text):
    return {o.block.start_address: o.result.data
            for o in decode_blocks(parse_odx(text)) if o.ok and o.block}


# ── _repack_format: the resolution rule ───────────────────────────────────────

def test_repack_format_explicit_wins():
    assert _repack_format(SimpleNamespace(format="bin", out="x.frf"), True) == "bin"


def test_repack_format_infers_from_out_extension():
    assert _repack_format(SimpleNamespace(format=None, out="x.ODX"), True) == "odx"
    assert _repack_format(SimpleNamespace(format=None, out="y.frf"), False) == "frf"
    assert _repack_format(SimpleNamespace(format=None, out="z.bin"), True) == "bin"


def test_repack_format_mirrors_input_by_default():
    assert _repack_format(SimpleNamespace(format=None, out=None), True) == "frf"
    assert _repack_format(SimpleNamespace(format=None, out=None), False) == "odx"


# ── sidecar schema (unit) ─────────────────────────────────────────────────────

def test_build_sidecar_captures_block_map_and_round_trips(tmp_path):
    a, b = _blockdata(2000, 1), _blockdata(1500, 2)
    text = _odx([("DB_01", a, 0x80004000, 1), ("DB_02", b, 0x80020000, 2)])
    src = tmp_path / "src.odx"
    src.write_text(text, encoding="utf-8")
    img, base, outcomes = assemble_image(parse_odx(text))

    sc = build_sidecar(parse_odx(text), outcomes, base=base, image=img,
                       source_path=str(src), from_frf=False, arcname="src.odx",
                       output_path=str(tmp_path / "img.bin"), fmt="bin")
    assert sc["lambotool_sidecar"] == 1
    assert sc["identity"]["part_number"] == "4G0906014"
    assert sc["image"]["base"] == "0x80000000" and sc["image"]["size"] == len(img)
    assert len(sc["blocks"]) == 2
    b0 = sc["blocks"][0]
    assert b0["start_address"] == "0x80004000" and b0["offset"] == 0x4000
    assert b0["length"] == len(a) and b0["deadbeef_trailer"] is True
    assert b0["checksum_method"] == "CRC" and b0["fw_width_bits"] == 16
    assert int(b0["crc32"], 16) == (zlib.crc32(a) & 0xFFFFFFFF)
    assert int(b0["fw_checksum"], 16) == (zlib.crc32(a) & 0xFFFF)

    p = tmp_path / "img.bin.lambo.json"
    write_sidecar(p, sc)
    assert load_sidecar(p) == sc


def test_build_sidecar_records_crc32_full_width():
    a = _blockdata(1500, 7)
    text = _odx([("DB_01", a, 0x80004000, 1)], method="CRC32", width=8)
    img, base, outcomes = assemble_image(parse_odx(text))
    sc = build_sidecar(parse_odx(text), outcomes, base=base, image=img,
                       source_path="nope.odx", from_frf=False, arcname="",
                       output_path="o.bin", fmt="bin")
    blk = sc["blocks"][0]
    assert blk["checksum_method"] == "CRC32" and blk["fw_width_bits"] == 32
    assert len(blk["fw_checksum"]) == 8
    assert int(blk["fw_checksum"], 16) == (zlib.crc32(a) & 0xFFFFFFFF)


# ── CLI end to end: decode --image writes a sidecar; repack to each tap ────────

def _write_inputs(tmp_path):
    a, b = _blockdata(2000, 3), _blockdata(1500, 4)
    text = _odx([("DB_01", a, 0x80004000, 1), ("DB_02", b, 0x80020000, 2)])
    odx = tmp_path / "flash.odx"
    odx.write_text(text, encoding="utf-8")
    frf = tmp_path / "flash.frf"
    frf.write_bytes(wrap_frf(text.encode("utf-8"), arcname="flash.odx"))
    return text, odx, frf, a


def test_decode_image_emits_sidecar(tmp_path):
    _text, odx, _frf, a = _write_inputs(tmp_path)
    img = tmp_path / "dev.bin"
    assert main(["odx", str(odx), "--decode", "--image", str(img)]) == 0
    sc_path = tmp_path / "dev.bin.lambo.json"
    assert sc_path.exists()
    sc = json.loads(sc_path.read_text(encoding="utf-8"))
    assert sc["output"]["format"] == "bin" and sc["source"]["from_frf"] is False
    assert {blk["short_name"] for blk in sc["blocks"]} == {"DB_01", "DB_02"}


def test_decode_image_no_sidecar_flag(tmp_path):
    _text, odx, _frf, _a = _write_inputs(tmp_path)
    img = tmp_path / "dev.bin"
    assert main(["odx", str(odx), "--decode", "--image", str(img), "--no-sidecar"]) == 0
    assert not (tmp_path / "dev.bin.lambo.json").exists()


def test_repack_bin_output_is_the_edited_image(tmp_path):
    text, odx, _frf, a = _write_inputs(tmp_path)
    img, _, _ = assemble_image(parse_odx(text))
    edited = bytearray(img)
    edited[0x4000 + 11] ^= 0xFF
    ebin = tmp_path / "edited.bin"
    ebin.write_bytes(bytes(edited))

    out = tmp_path / "out.bin"
    assert main(["odx", str(odx), "--repack", str(ebin), "--format", "bin",
                 "-o", str(out)]) == 0
    assert out.read_bytes() == bytes(edited)        # bin tap = reassembled edit
    assert (tmp_path / "out.bin.lambo.json").exists()


def test_repack_frf_and_odx_outputs_round_trip(tmp_path):
    text, _odx, frf, a = _write_inputs(tmp_path)
    img, _, _ = assemble_image(parse_odx(text))
    edited = bytearray(img)
    edited[0x4000 + 12] ^= 0xFF
    a_edit = bytes(edited[0x4000:0x4000 + len(a)])
    ebin = tmp_path / "edited.bin"
    ebin.write_bytes(bytes(edited))

    # .frf in, default output tap mirrors the input -> .frf
    out_frf = tmp_path / "out.frf"
    assert main(["odx", str(frf), "--repack", str(ebin), "-o", str(out_frf)]) == 0
    assert looks_like_frf(out_frf.read_bytes())
    back = unwrap_frf(out_frf.read_bytes()).decode("utf-8")
    assert _redecode(back)[0x80004000] == a_edit

    # explicit --format odx from the same .frf input
    out_odx = tmp_path / "out.odx"
    assert main(["odx", str(frf), "--repack", str(ebin), "--format", "odx",
                 "-o", str(out_odx)]) == 0
    assert _redecode(out_odx.read_text(encoding="utf-8"))[0x80004000] == a_edit
    sc = load_sidecar(sidecar_path_for(out_odx))
    assert sc["source"]["from_frf"] is True and sc["output"]["format"] == "odx"
