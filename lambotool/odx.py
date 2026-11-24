"""
lambotool.odx
=============
Reader for **ODX-F** flash containers (ASAM MCD-2 D / ``.odx`` "FLASH"), the
format Bosch/Audi-VW ships Porsche / MED17 / MG1 reprogramming data in.

An ODX-F file describes an ECU's reprogramming memory as a set of DATABLOCKs,
each with one or more SEGMENTs (source address + compressed/uncompressed size)
and a referenced FLASHDATA payload, plus the SECURITY material (firmware
checksum, firmware signature, security method) used to validate a download.

This reader recovers the full **structure** — part number, revision, the block /
segment layout, sizes, the compression/encryption method id and the security
scheme — and the raw payload bytes. On real Bosch containers the FLASHDATA is
compressed **and** encrypted (``ENCRYPT-COMPRESS-METHOD`` is set) and the block
is signed (``FW-SIGNATURE``), so the payload is **not** plaintext flash: decoding
it needs the Bosch method, which is out of scope here (and overlaps signed-flash
work). The reader is honest about that — it reports the method and gives access
to the raw (still-encrypted) blocks, without pretending to produce a clean image.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

_XSI_TYPE = "{http://www.w3.org/2001/XMLSchema-instance}type"


def _txt(el: Optional[ET.Element], tag: str, default: str = "") -> str:
    if el is None:
        return default
    c = el.find(tag)
    return c.text.strip() if c is not None and c.text else default


def _int(s: str, default: int = 0) -> int:
    s = (s or "").strip()
    try:
        return int(s)
    except ValueError:
        return default


def _hex(s: str, default: int = 0) -> int:
    s = (s or "").strip()
    if not s:
        return default
    try:
        return int(s, 16)
    except ValueError:
        return _int(s, default)


@dataclass
class OdxSegment:
    short_name: str = ""
    source_start_address: int = 0
    compressed_size: int = 0
    uncompressed_size: int = 0


@dataclass
class OdxFlashData:
    id: str = ""
    short_name: str = ""
    dataformat: str = ""          # DATAFORMAT SELECTION, e.g. "BINARY"
    method: str = ""              # ENCRYPT-COMPRESS-METHOD value (hex id, e.g. "2A")
    method_type: str = ""         # its TYPE attribute (e.g. A_BYTEFIELD)
    compressed_size: int = 0
    uncompressed_size: int = 0
    data: bytes = b""             # raw payload (still compressed/encrypted)

    @property
    def encrypted(self) -> bool:
        return bool(self.method) and self.method.upper() not in ("", "00")


@dataclass
class OdxDatablock:
    id: str = ""
    short_name: str = ""
    long_name: str = ""
    type: str = ""                # DATABLOCK TYPE, e.g. FLASH_DATA
    flashdata_ref: str = ""
    segments: List[OdxSegment] = field(default_factory=list)
    flashdata: Optional[OdxFlashData] = None
    security: List[Dict[str, str]] = field(default_factory=list)


@dataclass
class OdxFlash:
    short_name: str = ""
    long_name: str = ""
    part_number: str = ""
    revision: str = ""
    version: str = ""
    tool: str = ""
    company: str = ""
    datablocks: List[OdxDatablock] = field(default_factory=list)
    securities: List[Dict[str, str]] = field(default_factory=list)  # session-level

    @property
    def total_uncompressed(self) -> int:
        return sum(s.uncompressed_size for db in self.datablocks for s in db.segments)

    @property
    def total_compressed(self) -> int:
        return sum(s.compressed_size for db in self.datablocks for s in db.segments)

    @property
    def encrypted(self) -> bool:
        return any(db.flashdata is not None and db.flashdata.encrypted
                   for db in self.datablocks)

    @property
    def signed(self) -> bool:
        return any(e.get("method") == "SA2" or len(e.get("FW-SIGNATURE", "")) > 16
                   for e in self.securities)

    @property
    def signature(self) -> str:
        for e in self.securities:
            if e.get("method") == "SA2" and e.get("FW-SIGNATURE"):
                return e["FW-SIGNATURE"]
        return ""

    @property
    def security_methods(self) -> List[str]:
        return sorted({e["method"] for e in self.securities if e.get("method")})


def parse_odx(path_or_text) -> OdxFlash:
    """Parse an ODX-F flash container from a path or an XML string."""
    text = path_or_text
    p = Path(str(path_or_text))
    if len(str(path_or_text)) < 4096 and p.exists():
        text = p.read_text(encoding="utf-8", errors="replace")
    root = ET.fromstring(text)
    flash = root.find(".//FLASH") if root.tag != "FLASH" else root
    of = OdxFlash()
    if flash is None:
        return of
    of.short_name = _txt(flash, "SHORT-NAME")
    of.long_name = _txt(flash, "LONG-NAME")
    m = re.match(r"FL_([0-9A-Za-z]+)_([^_]+)_+(V\d+)", of.short_name)
    if m:
        of.part_number, of.revision, of.version = m.group(1), m.group(2), m.group(3)
    rev = flash.find(".//DOC-REVISION")
    of.tool = _txt(rev, "TOOL")
    cd = flash.find(".//COMPANY-DATA")
    of.company = _txt(cd, "LONG-NAME")

    # FLASHDATA pool, keyed by ID
    fds: Dict[str, OdxFlashData] = {}
    for fd in flash.iter("FLASHDATA"):
        o = OdxFlashData(id=fd.get("ID", ""), short_name=_txt(fd, "SHORT-NAME"))
        o.compressed_size = _int(_txt(fd, "COMPRESSED-SIZE"))
        o.uncompressed_size = _int(_txt(fd, "UNCOMPRESSED-SIZE"))
        df = fd.find("DATAFORMAT")
        if df is not None:
            o.dataformat = df.get("SELECTION", "")
        ecm = fd.find("ENCRYPT-COMPRESS-METHOD")
        if ecm is not None:
            o.method = (ecm.text or "").strip()
            o.method_type = ecm.get("TYPE", "")
        d = fd.find("DATA")
        if d is not None and d.text:
            try:
                o.data = bytes.fromhex(d.text.strip())
            except ValueError:
                o.data = b""
        fds[o.id] = o

    for db in flash.iter("DATABLOCK"):
        o = OdxDatablock(id=db.get("ID", ""), type=db.get("TYPE", ""),
                         short_name=_txt(db, "SHORT-NAME"),
                         long_name=_txt(db, "LONG-NAME"))
        fref = db.find("FLASHDATA-REF")
        if fref is not None:
            o.flashdata_ref = fref.get("ID-REF", "")
        o.flashdata = fds.get(o.flashdata_ref)
        for seg in db.iter("SEGMENT"):
            o.segments.append(OdxSegment(
                short_name=_txt(seg, "SHORT-NAME"),
                source_start_address=_hex(_txt(seg, "SOURCE-START-ADDRESS")),
                compressed_size=_int(_txt(seg, "COMPRESSED-SIZE")),
                uncompressed_size=_int(_txt(seg, "UNCOMPRESSED-SIZE"))))
        of.datablocks.append(o)

    # SECURITY sits at the session level; VALIDITY-FOR names the datablock a
    # per-block CRC applies to, while the SA2 entry carries the RSA signature.
    dbs_by_name = {db.short_name: db for db in of.datablocks}
    for sec in flash.iter("SECURITY"):
        entry: Dict[str, str] = {}
        method_el = sec.find("SECURITY-METHOD")
        if method_el is not None and method_el.text:
            entry["method"] = method_el.text.strip()
        for tag in ("FW-CHECKSUM", "FW-SIGNATURE", "VALIDITY-FOR"):
            v = _txt(sec, tag)
            if v:
                entry[tag] = v
        if not entry:
            continue
        of.securities.append(entry)
        vf = entry.get("VALIDITY-FOR")
        if vf and vf in dbs_by_name:
            dbs_by_name[vf].security.append(entry)
    return of


def extract_raw(of: OdxFlash, out_dir) -> List[str]:
    """Write each datablock's raw FLASHDATA payload to ``out_dir`` as ``.bin``.

    The payload is the container's stored bytes — still compressed/encrypted when
    the method says so; this is for inspection / other tools, not a clean image.
    Returns the list of written file paths.
    """
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    written: List[str] = []
    for db in of.datablocks:
        if db.flashdata is None or not db.flashdata.data:
            continue
        suffix = ".enc.bin" if db.flashdata.encrypted else ".bin"
        path = out / f"{db.short_name or db.id}{suffix}"
        path.write_bytes(db.flashdata.data)
        written.append(str(path))
    return written
