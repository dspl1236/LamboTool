"""
Firmware-free tests for the ODX-F flash-container reader.

A small synthetic ODX exercises part-number parsing, the datablock / segment /
flashdata layout, the compression/encryption method, hex payload decoding, the
session-level SECURITY (SA2 signature + per-block CRC via VALIDITY-FOR) and the
raw-block extractor — no firmware involved.
"""

from __future__ import annotations

from lambotool.odx import extract_raw, parse_odx

ODX = """<?xml version="1.0" encoding="UTF-8"?>
<ODX MODEL-VERSION="2.0.1">
  <FLASH ID="FL_X">
    <SHORT-NAME>FL_1A2B3C4D_Z999__V002</SHORT-NAME>
    <LONG-NAME>test flash</LONG-NAME>
    <ADMIN-DATA><DOC-REVISIONS><DOC-REVISION>
      <TOOL>UnitTest ODX-Generator</TOOL>
    </DOC-REVISION></DOC-REVISIONS></ADMIN-DATA>
    <COMPANY-DATAS><COMPANY-DATA ID="C"><SHORT-NAME>C</SHORT-NAME>
      <LONG-NAME>Test GmbH</LONG-NAME></COMPANY-DATA></COMPANY-DATAS>
    <ECU-MEMS><ECU-MEM><MEM>
      <SESSIONS><SESSION><SECURITYS>
        <SECURITY>
          <SECURITY-METHOD TYPE="A_ASCIISTRING">SA2</SECURITY-METHOD>
          <FW-SIGNATURE TYPE="A_BYTEFIELD">AABBCCDDEEFF00112233445566778899</FW-SIGNATURE>
        </SECURITY>
        <SECURITY>
          <SECURITY-METHOD TYPE="A_ASCIISTRING">CRC</SECURITY-METHOD>
          <FW-CHECKSUM TYPE="A_BYTEFIELD">12345678</FW-CHECKSUM>
          <VALIDITY-FOR TYPE="A_ASCIISTRING">DB_ONE</VALIDITY-FOR>
        </SECURITY>
      </SECURITYS></SESSION></SESSIONS>
      <DATABLOCKS>
        <DATABLOCK ID="DB1" TYPE="FLASH_DATA">
          <SHORT-NAME>DB_ONE</SHORT-NAME>
          <LONG-NAME>block one</LONG-NAME>
          <FLASHDATA-REF ID-REF="FD1"></FLASHDATA-REF>
          <SEGMENTS><SEGMENT ID="S1">
            <SHORT-NAME>SEG1</SHORT-NAME>
            <SOURCE-START-ADDRESS>80020000</SOURCE-START-ADDRESS>
            <COMPRESSED-SIZE>8</COMPRESSED-SIZE>
            <UNCOMPRESSED-SIZE>16</UNCOMPRESSED-SIZE>
          </SEGMENT></SEGMENTS>
        </DATABLOCK>
      </DATABLOCKS>
      <FLASHDATAS>
        <FLASHDATA ID="FD1" xsi:type="INTERN-FLASHDATA"
                   xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">
          <SHORT-NAME>FD_ONE</SHORT-NAME>
          <DATAFORMAT SELECTION="BINARY"></DATAFORMAT>
          <ENCRYPT-COMPRESS-METHOD TYPE="A_BYTEFIELD">2A</ENCRYPT-COMPRESS-METHOD>
          <COMPRESSED-SIZE>8</COMPRESSED-SIZE>
          <UNCOMPRESSED-SIZE>16</UNCOMPRESSED-SIZE>
          <DATA>deadbeef01020304</DATA>
        </FLASHDATA>
      </FLASHDATAS>
    </MEM></ECU-MEM></ECU-MEMS>
  </FLASH>
</ODX>
"""


def test_flash_identity():
    of = parse_odx(ODX)
    assert of.short_name == "FL_1A2B3C4D_Z999__V002"
    assert of.part_number == "1A2B3C4D"
    assert of.revision == "Z999"
    assert of.version == "V002"
    assert of.tool == "UnitTest ODX-Generator"
    assert of.company == "Test GmbH"


def test_datablock_segment_and_flashdata():
    of = parse_odx(ODX)
    assert len(of.datablocks) == 1
    db = of.datablocks[0]
    assert db.type == "FLASH_DATA" and db.short_name == "DB_ONE"
    assert len(db.segments) == 1
    seg = db.segments[0]
    assert seg.source_start_address == 0x80020000
    assert seg.compressed_size == 8 and seg.uncompressed_size == 16
    fd = db.flashdata
    assert fd is not None and fd.method == "2A" and fd.encrypted is True
    assert fd.data == bytes.fromhex("deadbeef01020304")
    assert fd.dataformat == "BINARY"


def test_totals():
    of = parse_odx(ODX)
    assert of.total_uncompressed == 16
    assert of.total_compressed == 8
    assert of.encrypted is True


def test_security_signature_and_crc():
    of = parse_odx(ODX)
    assert of.signed is True
    assert of.signature == "AABBCCDDEEFF00112233445566778899"
    assert of.security_methods == ["CRC", "SA2"]
    # the CRC entry is attached to its datablock via VALIDITY-FOR
    crc = next(s["FW-CHECKSUM"] for s in of.datablocks[0].security
               if "FW-CHECKSUM" in s)
    assert crc == "12345678"


def test_extract_raw_marks_encrypted(tmp_path):
    of = parse_odx(ODX)
    written = extract_raw(of, tmp_path)
    assert len(written) == 1
    p = written[0]
    assert p.endswith("DB_ONE.enc.bin")          # encrypted suffix
    from pathlib import Path
    assert Path(p).read_bytes() == bytes.fromhex("deadbeef01020304")


def test_plain_payload_not_marked_encrypted():
    plain = ODX.replace(
        '<ENCRYPT-COMPRESS-METHOD TYPE="A_BYTEFIELD">2A</ENCRYPT-COMPRESS-METHOD>',
        '<ENCRYPT-COMPRESS-METHOD TYPE="A_BYTEFIELD">00</ENCRYPT-COMPRESS-METHOD>')
    of = parse_odx(plain)
    assert of.encrypted is False
    assert of.datablocks[0].flashdata.encrypted is False
