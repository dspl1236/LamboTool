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
scheme — and the raw payload bytes.

Two FLASHDATA cases occur:

* **method 11 = Bosch BCB Type1** (MED17/EDC17 TriCore, e.g. Audi ``4G0906014``):
  the payload is a *clear* ``[SOURCE]/[CHECKSUM]/[FORMAT]/[START_ADDRESS]/
  [END_ADDRESS]`` BCB container with a **compressed** (not encrypted) body — the
  very format :mod:`lambotool.bcb` already decodes (and re-encodes) for MED9. So
  :func:`decode_blocks` / :func:`assemble_image` turn these containers into a
  plaintext TriCore device image, no key and no signature involved, and
  :func:`reencode_block` rebuilds a block from an edited image with a corrected
  container ``[CHECKSUM]``.
* **a real encryption method** (e.g. ``2A`` on some MG1/newer containers): the
  payload is genuinely compressed **and** encrypted and the block is signed
  (``FW-SIGNATURE``); that is not plaintext flash and decoding it needs the Bosch
  method, which is out of scope here. The reader stays honest — it reports the
  method and gives access to the raw blocks without pretending to decode them.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
import zlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from .bcb import (
    BcbBlock,
    BcbError,
    BcbResult,
    decompress,
    encode_bcb,
    looks_like_bcb,
    parse_bcb,
)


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
    data: bytes = b""             # raw payload (compressed BCB, or encrypted)

    @property
    def is_bcb(self) -> bool:
        """True when the raw payload is a Bosch BCB Type1 container (clear or
        XOR-FF'd) — compressed, not encrypted, and decodable with no key."""
        return looks_like_bcb(self.data)[0]

    @property
    def encrypted(self) -> bool:
        """True only for a genuine encryption method — a method is set, it is not
        plaintext (``00``), and the payload is not a decodable BCB container."""
        return (bool(self.method) and self.method.upper() not in ("", "00")
                and not self.is_bcb)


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
    def is_bcb(self) -> bool:
        """True when any datablock's FLASHDATA is a Bosch BCB Type1 container
        (MED17/EDC17 TriCore) — decodable to plaintext with no key/signature."""
        return any(db.flashdata is not None and db.flashdata.is_bcb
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


# ── BCB Type1 decode / assemble / re-encode (MED17/EDC17 TriCore) ─────────────

@dataclass
class OdxBcbOutcome:
    """Per-datablock BCB decode result: exactly one of ``result`` / ``error`` is
    set for a BCB block; a non-BCB block is simply not returned."""
    datablock: OdxDatablock
    block: Optional[BcbBlock] = None
    result: Optional[BcbResult] = None
    error: Optional[str] = None

    @property
    def ok(self) -> bool:
        return self.result is not None


def decode_blocks(of: OdxFlash, *, mask: Optional[bytes] = None) -> List[OdxBcbOutcome]:
    """Decode every BCB Type1 FLASHDATA block of a parsed ODX-F to plaintext.

    Each block is parsed with the wrap its bytes indicate (clear for ODX-F,
    XOR-FF'd for a MED9-style payload — :func:`lambotool.bcb.looks_like_bcb`) and
    decompressed; the container ``[CHECKSUM]`` and region span verify the decode.
    A block that fails on its own mask is retried with the masks that decoded the
    others (rescuing blocks too small for mask derivation). Non-BCB blocks (ERASE
    descriptors, encrypted payloads) are skipped. Returns one outcome per BCB
    block, in file order.
    """
    outcomes: List[OdxBcbOutcome] = []
    for db in of.datablocks:
        fd = db.flashdata
        if fd is None or not fd.data:
            continue
        is_bcb, decoded = looks_like_bcb(fd.data)
        if not is_bcb:
            continue
        try:
            blk = parse_bcb(fd.data, decoded=decoded)
        except Exception as exc:                       # pragma: no cover - defensive
            outcomes.append(OdxBcbOutcome(db, error=f"container parse failed: {exc}"))
            continue
        try:
            outcomes.append(OdxBcbOutcome(db, block=blk, result=decompress(blk, mask=mask)))
        except BcbError as exc:
            outcomes.append(OdxBcbOutcome(db, block=blk, error=str(exc)))
    # rescue pass: retry failures with the masks that decoded other blocks
    found = tuple(dict.fromkeys(o.result.mask for o in outcomes if o.ok))
    if mask is None and found:
        for o in outcomes:
            if not o.ok and o.block is not None:
                try:
                    o.result = decompress(o.block, extra_masks=found)
                    o.error = None
                except BcbError as exc:
                    o.error = str(exc)
    return outcomes


def assemble_image(of: OdxFlash, *, mask: Optional[bytes] = None
                   ) -> Tuple[bytes, int, List[OdxBcbOutcome]]:
    """Decode all BCB blocks and place them at their BCB flash addresses.

    Returns ``(image, base, outcomes)`` where ``base`` is the device base address
    (the lowest block START rounded down to a 1 MiB boundary, e.g. ``0x80000000``
    for TC1797 PFLASH) and ``image`` spans ``base`` up to the highest block end,
    0xFF-filled in the gaps. Raises :class:`~lambotool.bcb.BcbError` if nothing
    decodable with an address range is present.
    """
    outcomes = decode_blocks(of, mask=mask)
    placed = [(o.block.start_address, o.result.data) for o in outcomes
              if o.ok and o.block is not None and o.block.region_size > 0]
    if not placed:
        raise BcbError("no decodable BCB block with an address range in this ODX")
    base = min(a for a, _ in placed) & ~0xFFFFF
    size = max(a + len(d) for a, d in placed) - base
    img = bytearray(b"\xFF" * size)
    for a, d in placed:
        img[a - base:a - base + len(d)] = d
    return bytes(img), base, outcomes


def reencode_block(blk: BcbBlock, data: bytes, mask: bytes) -> bytes:
    """Rebuild one ODX-F FLASHDATA block (clear BCB Type1) from edited flash
    ``data`` with a corrected ``[CHECKSUM]``. Thin wrapper over
    :func:`lambotool.bcb.encode_bcb` with ``wrap=False`` (ODX-F stores the BCB
    container un-XOR'd). No signature is written or touched."""
    return encode_bcb(blk, data, mask, wrap=False)


# ── ECU-internal checksum (MED17/EDC17 TriCore) ───────────────────────────────

DEADBEEF = b"\xEF\xBE\xAD\xDE"      # the per-block end marker (0xDEADBEEF, little-endian)


def block_fw_checksum(data: bytes) -> int:
    """The MED17/EDC17 per-block **FW-CHECKSUM** — the low 16 bits of the standard
    CRC-32 of the plaintext block. This is both the ODX ``FW-CHECKSUM`` and the
    16-bit value the ECU's UDS CheckMemory compares (RE'd on real TC1797: the
    bootloader CRCs the full block and checks only ``crc32 & 0xFFFF``). Recompute
    it after a calibration edit for a UDS / OBD reflash."""
    return zlib.crc32(data) & 0xFFFF


def block_crc32(data: bytes) -> int:
    """The full 32-bit CRC-32 of a block — the generator's *canonical* per-block
    target (MED17/EDC17 blocks are CRC-forced to a fixed value via their trailer
    fixup bytes). :func:`reforce_block` restores it after an edit."""
    return zlib.crc32(data) & 0xFFFFFFFF


def reforce_block(data: bytes, target_crc32: int, *, slot: int = 16) -> bytes:
    """Restore a block's full CRC-32 to ``target_crc32`` by patching 4 fixup bytes
    in its trailer — the MED17/EDC17 CRC-forcing slot, just before the ``0xDEADBEEF``
    end marker (``slot`` = bytes from the end; default 16 puts the fixup at the start
    of the 12-byte pre-marker field, leaving ``0xDEADBEEF`` untouched). Returns the
    patched block. Raises :class:`~lambotool.bcb.BcbError` if the block carries no
    ``0xDEADBEEF`` trailer (nothing safe to force)."""
    from .calib.checksum import force_crc32
    if len(data) < slot or data[-4:] != DEADBEEF:
        raise BcbError("block has no 0xDEADBEEF trailer; refusing to re-force")
    return force_crc32(data, len(data) - slot, target_crc32)


# ── full ODX re-pack ──────────────────────────────────────────────────────────

def rsa_signatures(of: OdxFlash) -> List[Dict[str, str]]:
    """The per-block **RSA image signatures** in a container (``SIG_S`` /
    ``SIG_SHA*-RSA*``): a session SECURITY whose method starts ``SIG`` (or carries a
    >= 64-byte ``FW-SIGNATURE``) and names a block via ``VALIDITY-FOR``. Excludes the
    SA2 seed->key *unlock* (short, no VALIDITY-FOR) and the per-block CRC. An empty
    list means the container is checksum-only (no image signature to re-forge)."""
    out: List[Dict[str, str]] = []
    for e in of.securities:
        method = (e.get("method") or "").upper()
        sig = e.get("FW-SIGNATURE") or ""
        vf = e.get("VALIDITY-FOR")
        if vf and (method.startswith("SIG") or len(sig) // 2 >= 64):
            out.append({"block": vf, "method": e.get("method", ""),
                        "bytes": str(len(sig) // 2)})
    return out


@dataclass
class RepackBlock:
    """Per-block result of :func:`repack_odx`."""
    short_name: str
    start_address: int
    fw_checksum: int        # the FW-CHECKSUM written (crc32 & 0xFFFF of the stored block)
    verified: bool          # the re-packed ODX re-decodes to exactly what was encoded
    resigned: bool = False  # an RSA image signature was re-forged for this block


def repack_odx(odx_text: str, edited: bytes, *, reforce: bool = False,
               mask: Optional[bytes] = None, sign: Optional[int] = None,
               ff: int = 1, arm: bool = False
               ) -> Tuple[str, int, List[RepackBlock]]:
    """Re-pack an ODX-F from an edited device image.

    Each BCB block is re-encoded from the matching slice of ``edited`` (clear BCB,
    corrected container ``[CHECKSUM]``), and its ODX ``DATA`` hex, ``COMPRESSED-SIZE``
    (in both the FLASHDATA and the SEGMENT) and per-block ``FW-CHECKSUM``
    (``crc32 & 0xFFFF``) are updated in place; everything else in the XML is left
    untouched. With ``reforce=True`` each block's canonical full CRC-32 is restored
    first (trailer fixup), so the stored block differs from the raw edit in those
    few bytes. With ``sign`` set to an RSA public modulus, each block that carries
    an RSA image signature (:func:`rsa_signatures`) gets a **forged** e=3 signature
    (preimage ``SHA1(BE32(block#) ‖ BE32(len) ‖ data)``) written into its
    ``FW-SIGNATURE`` — gated, so ``arm=True`` and the forge env latch are required
    (checksum-only containers have none, so ``sign`` is a no-op for them).

    ``edited`` is a device image at the base :func:`assemble_image` uses (the lowest
    block START rounded down to 1 MiB). Returns ``(new_odx_text, base, blocks)``;
    each :class:`RepackBlock` carries the FW-CHECKSUM written and whether the result
    re-decodes to exactly the bytes that were encoded. Raises
    :class:`~lambotool.bcb.BcbError` on a wrong-size slice or if nothing decodes.
    """
    of = parse_odx(odx_text)
    outcomes = decode_blocks(of, mask=mask)
    placed = [o for o in outcomes
              if o.ok and o.block is not None and o.block.region_size > 0]
    if not placed:
        raise BcbError("no decodable BCB block with an address range to re-pack")
    base = min(o.block.start_address for o in placed) & ~0xFFFFF
    signed_names = {s["block"] for s in rsa_signatures(of)} if sign is not None else set()

    root = ET.fromstring(odx_text)
    flash = root.find(".//FLASH") if root.tag != "FLASH" else root
    fd_by_id = {fd.get("ID"): fd for fd in flash.iter("FLASHDATA")}
    db_by_name = {_txt(db, "SHORT-NAME"): db for db in flash.iter("DATABLOCK")}
    sec_by_vf: Dict[str, ET.Element] = {}
    for sec in flash.iter("SECURITY"):
        vf = _txt(sec, "VALIDITY-FOR")
        fwc = sec.find("FW-CHECKSUM")
        # the per-block checksum SECURITY, whatever its method is named: AUDI-VW's
        # generator calls it CRC, EB tresos calls it CRC32 — key off the presence
        # of a FW-CHECKSUM, not the method string.
        if vf and fwc is not None and (fwc.text or "").strip():
            sec_by_vf[vf] = sec

    finals: Dict[int, Tuple[str, bytes]] = {}       # start_address -> (name, stored seg)
    sig_updates: Dict[str, str] = {}                # block short-name -> forged FW-SIGNATURE hex
    for o in placed:
        lo, hi = o.block.start_address - base, o.block.end_address - base + 1
        seg = edited[lo:hi]
        if len(seg) != o.block.region_size:
            raise BcbError(f"edited slice for {o.datablock.short_name} is {len(seg):#x}, "
                           f"expected {o.block.region_size:#x}")
        if reforce:
            seg = reforce_block(seg, block_crc32(o.result.data))
        new_bcb = reencode_block(o.block, seg, o.result.mask)
        name = o.datablock.short_name
        finals[o.block.start_address] = (name, seg)
        if sign is not None and name in signed_names:
            from .forge import forge_vag_e3
            seg0 = o.datablock.segments[0] if o.datablock.segments else None
            block_no = seg0.source_start_address if seg0 else 0
            length = (seg0.uncompressed_size if seg0 else 0) or len(seg)
            sig_updates[name] = forge_vag_e3(block_no, length, seg, modulus=sign,
                                             ff=ff, arm=arm).hex().upper()
        fd = fd_by_id.get(o.datablock.flashdata.id) if o.datablock.flashdata else None
        if fd is not None:
            d = fd.find("DATA")
            if d is not None:
                d.text = new_bcb.hex().upper()
            cs = fd.find("COMPRESSED-SIZE")
            if cs is not None:
                cs.text = str(len(new_bcb))
        db = db_by_name.get(name)
        if db is not None:
            seg_el = db.find(".//SEGMENT")
            if seg_el is not None:
                scs = seg_el.find("COMPRESSED-SIZE")
                if scs is not None:
                    scs.text = str(len(new_bcb))
        sec = sec_by_vf.get(name)
        if sec is not None:
            fw = sec.find("FW-CHECKSUM")
            if fw is not None and (fw.text or "").strip():
                width = len((fw.text or "").strip())     # keep the field's own width
                fw_mask = (1 << (width * 4)) - 1          # 16-bit (4 hex) or 32-bit (8 hex)
                fw.text = f"{block_crc32(seg) & fw_mask:0{width}X}"

    if sig_updates:
        for sec in flash.iter("SECURITY"):
            vf = _txt(sec, "VALIDITY-FOR")
            if vf in sig_updates:
                fw = sec.find("FW-SIGNATURE")
                if fw is not None:
                    fw.text = sig_updates[vf]

    decl = ""
    head = odx_text.lstrip()
    if head.startswith("<?xml"):
        decl = head[:head.index("?>") + 2] + "\n"
    new_text = decl + ET.tostring(root, encoding="unicode")

    # verify: the re-packed ODX must re-decode to exactly the bytes we stored.
    redecoded = {o.block.start_address: o.result.data
                 for o in decode_blocks(parse_odx(new_text), mask=mask)
                 if o.ok and o.block is not None}
    blocks = [RepackBlock(name, addr, block_fw_checksum(seg),
                          redecoded.get(addr) == seg, name in sig_updates)
              for addr, (name, seg) in finals.items()]
    return new_text, base, blocks
