"""Re-pack from an edited .bin: base-container resolution cascade + validation.

Firmware-free. Exercises `resolve_base` (--template / sidecar / none),
`validate_pairing`, and the CLI when the positional file is an edited device
image — repacked via a resolved template, or internally CRC-corrected from the
sidecar alone when no container is available.
"""

from __future__ import annotations

import hashlib
import json
import zlib

from lambotool.basefind import resolve_base, validate_pairing
from lambotool.cli import main
from lambotool.frf import looks_like_frf, unwrap_frf, wrap_frf
from lambotool.odx import DEADBEEF, decode_blocks, parse_odx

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
            "<ODX><FLASH><SHORT-NAME>FL_4G0906014_0013_V1</SHORT-NAME>"
            + "".join(fds) + "".join(dbs) + "".join(secs) + "</FLASH></ODX>")


def _redecode(text):
    return {o.block.start_address: o.result.data
            for o in decode_blocks(parse_odx(text)) if o.ok and o.block}


def _make_frf(tmp_path):
    a, b = _blockdata(2000, 3), _blockdata(1500, 4)
    text = _odx([("DB_01", a, 0x80004000, 1), ("DB_02", b, 0x80020000, 2)])
    frf = tmp_path / "base.frf"
    frf.write_bytes(wrap_frf(text.encode("utf-8"), arcname="base.odx"))
    return frf, a, b


# ── resolve_base cascade ──────────────────────────────────────────────────────

def test_resolve_base_template_wins(tmp_path):
    seen = {}

    def loader(p):
        seen["p"] = str(p)
        return "<ODX/>", "t.odx", False

    res = resolve_base(str(tmp_path / "any.bin"), str(tmp_path / "t.odx"), loader=loader)
    assert res.how == "arg" and res.odx_text == "<ODX/>" and seen["p"].endswith("t.odx")


def test_resolve_base_from_sidecar_path(tmp_path):
    cont = tmp_path / "c.odx"
    cont.write_text("<ODX/>", encoding="utf-8")
    binp = tmp_path / "d.bin"
    binp.write_bytes(b"\xFF" * 16)
    sc = {"source": {"file": "c.odx", "path": str(cont)}, "image": {"size": 16}, "blocks": []}
    (tmp_path / "d.bin.lambo.json").write_text(json.dumps(sc), encoding="utf-8")
    seen = {}

    def loader(p):
        seen["p"] = str(p)
        return "<ODX/>", "c.odx", False

    res = resolve_base(str(binp), None, loader=loader)
    assert res.how == "sidecar-path" and seen["p"] == str(cont)


def test_resolve_base_sidecar_dir_fallback(tmp_path):
    cont = tmp_path / "c.odx"
    cont.write_text("<ODX/>", encoding="utf-8")
    binp = tmp_path / "d.bin"
    binp.write_bytes(b"\xFF" * 16)
    # recorded path is stale, but the file is in the bin's own directory
    sc = {"source": {"file": "c.odx", "path": "/nope/c.odx"}, "image": {"size": 16},
          "blocks": []}
    (tmp_path / "d.bin.lambo.json").write_text(json.dumps(sc), encoding="utf-8")
    res = resolve_base(str(binp), None, loader=lambda p: ("<ODX/>", "c.odx", False))
    assert res.how == "sidecar-dir"


def test_resolve_base_none(tmp_path):
    res = resolve_base(str(tmp_path / "nope.bin"), None, loader=lambda p: ("", "", False))
    assert res.how == "none" and res.odx_text is None and res.sidecar is None


# ── validate_pairing ──────────────────────────────────────────────────────────

def test_validate_size_mismatch_is_error():
    sc = {"image": {"size": 100}, "blocks": []}
    errs, warns = validate_pairing(b"\x00" * 50, sidecar=sc)
    assert errs and not warns


def test_validate_unchanged_warns():
    img = b"\x11" * 64
    sc = {"image": {"size": 64, "sha256": hashlib.sha256(img).hexdigest()}, "blocks": []}
    errs, warns = validate_pairing(img, sidecar=sc)
    assert not errs and any("no edits" in w for w in warns)


def test_validate_out_of_block_warns():
    orig = b"\x00" * 64
    sc = {"image": {"size": 64}, "blocks": [{"offset": 0, "length": 16}]}
    edited = bytearray(orig)
    edited[32] ^= 0xFF                       # change outside block [0,16)
    errs, warns = validate_pairing(bytes(edited), original_image=orig, sidecar=sc)
    assert not errs and any("outside" in w for w in warns)


# ── CLI: positional .bin ──────────────────────────────────────────────────────

def test_repack_from_bin_uses_sidecar_source(tmp_path):
    frf, a, _b = _make_frf(tmp_path)
    dev = tmp_path / "dev.bin"
    assert main(["odx", str(frf), "--decode", "--image", str(dev)]) == 0
    edited = bytearray(dev.read_bytes())
    edited[0x4000 + 11] ^= 0xFF
    dev.write_bytes(bytes(edited))           # edit in place -> sidecar name still matches
    out = tmp_path / "out.frf"
    assert main(["odx", str(dev), "-o", str(out)]) == 0   # base auto-resolved from sidecar
    assert looks_like_frf(out.read_bytes())
    a_edit = bytes(edited[0x4000:0x4000 + len(a)])
    assert _redecode(unwrap_frf(out.read_bytes()).decode("utf-8"))[0x80004000] == a_edit


def test_repack_from_bin_with_explicit_template(tmp_path):
    frf, a, _b = _make_frf(tmp_path)
    dev = tmp_path / "dev.bin"
    assert main(["odx", str(frf), "--decode", "--image", str(dev), "--no-sidecar"]) == 0
    edited = bytearray(dev.read_bytes())
    edited[0x4000 + 12] ^= 0xFF
    elsewhere = tmp_path / "edited_elsewhere.bin"
    elsewhere.write_bytes(bytes(edited))     # no sidecar beside it
    out = tmp_path / "out.odx"
    assert main(["odx", str(elsewhere), "--template", str(frf),
                 "--format", "odx", "-o", str(out)]) == 0
    a_edit = bytes(edited[0x4000:0x4000 + len(a)])
    assert _redecode(out.read_text(encoding="utf-8"))[0x80004000] == a_edit


def test_repack_from_bin_corrects_in_place_without_container(tmp_path):
    frf, a, _b = _make_frf(tmp_path)
    dev = tmp_path / "dev.bin"
    assert main(["odx", str(frf), "--decode", "--image", str(dev)]) == 0
    frf.unlink()                             # container gone; only dev.bin + sidecar remain
    edited = bytearray(dev.read_bytes())
    edited[0x4000 + 20] ^= 0xFF
    dev.write_bytes(bytes(edited))
    out = tmp_path / "fixed.bin"
    assert main(["odx", str(dev), "--format", "bin", "-o", str(out)]) == 0
    fixed = out.read_bytes()
    db01 = fixed[0x4000:0x4000 + len(a)]
    assert (zlib.crc32(db01) & 0xFFFFFFFF) == (zlib.crc32(a) & 0xFFFFFFFF)   # canonical restored
    assert fixed[0x4000 + 20] == edited[0x4000 + 20]                         # edit preserved


def test_repack_from_bin_without_container_refuses_frf(tmp_path):
    frf, _a, _b = _make_frf(tmp_path)
    dev = tmp_path / "dev.bin"
    assert main(["odx", str(frf), "--decode", "--image", str(dev)]) == 0
    frf.unlink()
    # a container is required to rebuild an .frf from a bare bin
    assert main(["odx", str(dev), "--format", "frf", "-o", str(tmp_path / "x.frf")]) == 1


def test_repack_from_bin_no_base_errors(tmp_path):
    lonely = tmp_path / "lonely.bin"
    lonely.write_bytes(b"\x00" * 1024)
    assert main(["odx", str(lonely), "--format", "bin"]) == 1
