"""
Firmware-free tests for the ODX dump-match (:mod:`lambotool.odxmatch`): locate a
container block's plaintext in a flash dump by the plaintext CRC-32, with no key
and no decryption. Synthetic ODX + in-memory dump; nothing real.
"""

from __future__ import annotations

import zlib

from lambotool.odx import parse_odx
from lambotool.odxmatch import (
    block_plaintext_crc,
    block_size,
    load_dump,
    match_blocks,
    match_container,
    recover_block,
)


def _odx(size: int, crc_hex: str, addr: int = 0x80020000) -> str:
    return f"""<?xml version="1.0"?>
<ODX><FLASH ID="FL_X"><SHORT-NAME>FL_9Y0ABC_Z714__V001</SHORT-NAME>
<ECU-MEMS><ECU-MEM><MEM>
<SESSIONS><SESSION><SECURITYS>
  <SECURITY><SECURITY-METHOD>CRC</SECURITY-METHOD>
    <FW-CHECKSUM>{crc_hex}</FW-CHECKSUM><VALIDITY-FOR>DB_ONE</VALIDITY-FOR></SECURITY>
</SECURITYS></SESSION></SESSIONS>
<DATABLOCKS><DATABLOCK ID="DB1" TYPE="FLASH_DATA"><SHORT-NAME>DB_ONE</SHORT-NAME>
  <FLASHDATA-REF ID-REF="FD1"></FLASHDATA-REF>
  <SEGMENTS><SEGMENT ID="S1"><SHORT-NAME>SEG1</SHORT-NAME>
    <SOURCE-START-ADDRESS>{addr:08X}</SOURCE-START-ADDRESS>
    <COMPRESSED-SIZE>8</COMPRESSED-SIZE><UNCOMPRESSED-SIZE>{size}</UNCOMPRESSED-SIZE>
  </SEGMENT></SEGMENTS></DATABLOCK></DATABLOCKS>
<FLASHDATAS><FLASHDATA ID="FD1"><SHORT-NAME>FD1</SHORT-NAME>
  <ENCRYPT-COMPRESS-METHOD>2A</ENCRYPT-COMPRESS-METHOD>
  <COMPRESSED-SIZE>8</COMPRESSED-SIZE><UNCOMPRESSED-SIZE>{size}</UNCOMPRESSED-SIZE>
  <DATA>00</DATA></FLASHDATA></FLASHDATAS>
</MEM></ECU-MEM></ECU-MEMS></FLASH></ODX>"""


def test_crc_and_size_helpers():
    db = parse_odx(_odx(32, "DEADBEEF")).datablocks[0]
    assert block_size(db) == 32
    assert block_plaintext_crc(db) == 0xDEADBEEF


def test_match_and_recover():
    payload = bytes(range(16)) * 4                       # 64 bytes
    crc = zlib.crc32(payload) & 0xFFFFFFFF
    of = parse_odx(_odx(64, f"{crc:08X}"))
    dump = bytearray(b"\xFF" * 0x100)
    dump[0x40:0x40 + 64] = payload
    segments = [(0x80000000, bytes(dump))]
    matches = match_blocks(of, segments, step=0x10)
    assert len(matches) == 1
    m = matches[0]
    assert m.name == "DB_ONE" and m.size == 64 and m.crc == crc
    assert m.found and m.addresses[0] == 0x80000040
    assert recover_block(segments, m.addresses[0], m.size) == payload


def test_not_found_when_absent():
    payload = b"\xAA" * 32
    crc = zlib.crc32(payload) & 0xFFFFFFFF
    m = match_blocks(parse_odx(_odx(32, f"{crc:08X}")), [(0, b"\x00" * 256)], step=1)[0]
    assert m.crc == crc and not m.found and m.status == "not found in dump"


def test_load_dump_bin_and_hex(tmp_path):
    binp = tmp_path / "d.bin"
    binp.write_bytes(b"\x01\x02\x03\x04")
    assert load_dump(binp, base=0x1000) == [(0x1000, b"\x01\x02\x03\x04")]
    hexp = tmp_path / "d.hex"
    hexp.write_text(":0400000001020304F2\n:00000001FF\n")     # one data record + EOF
    segs = load_dump(hexp)
    assert segs and segs[0][1][:4] == b"\x01\x02\x03\x04"


def test_match_container(tmp_path):
    payload = b"\x5A" * 48
    crc = zlib.crc32(payload) & 0xFFFFFFFF
    (tmp_path / "c.odx").write_text(_odx(48, f"{crc:08X}"))
    (tmp_path / "d.bin").write_bytes(b"\x00" * 0x20 + payload + b"\x00" * 0x20)
    _of, _segs, matches = match_container(tmp_path / "c.odx", tmp_path / "d.bin",
                                          base=0, step=0x10)
    assert matches[0].found and matches[0].addresses[0] == 0x20
