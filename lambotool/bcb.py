"""
lambotool.bcb
=============
Reader for the **BCB Type1** (Bosch) container used by MED9 engine SGO blocks
(block ``format 0x11``). On the Gallardo / Audi R8 5.2 V10 MED9.1.x (e.g.
``420910552``) each code/cal block is stored XOR-FF'd, and once de-XOR'd it is a
"BCB Type1 (C) R. Bosch GmbH 2000" container: an ASCII section header followed
by a compressed binary payload.

    [SOURCE]
    R49H8H_2Ng.S19 22.01.2010 12:56:18
    [CHECKSUM]
    4177D5
    [FORMAT]
    BCB Type1 (C) R. Bosch GmbH 2000 K3/EMW3-Ws
    [START_ADDRESS]
    404000
    [END_ADDRESS]
    47FFFF
    <compressed binary payload>

This module reads that container structure — the source file, stored checksum,
Bosch format string, and the real flash region (START..END) — and exposes the
compressed payload. :func:`decompress` then turns that payload into plain flash
bytes via :mod:`lambotool.bcb_type1` (run-length coding under a short repeating
XOR mask; checksum-verified — no key material, no signature, the region being
larger than the stored payload proves compression not encryption).
:func:`decompress_sgo` decodes every BCB block of a parsed SGO (rescuing small
blocks with the masks that decoded their neighbours and cross-checking the SGO
descriptor CRC), and :func:`assemble_med9_image` places the decoded blocks at
their flash addresses so the result can be fed to the ``maps`` / ``diff`` /
``analyze`` tooling or the GUI calibration editor.

Decode, analysis, and checksum-correct re-encode: :func:`encode_bcb` rebuilds a
block from edited flash with a corrected ``[CHECKSUM]`` (via
:func:`~lambotool.bcb_type1.encode_payload`), and :func:`sgo_block_cksum` is its
SGO descriptor CRC. Nothing here re-signs or bypasses a signature check.
"""

from __future__ import annotations

import re
import zlib
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from .bcb_type1 import (
    KNOWN_MASKS,
    BcbError,
    BcbResult,
    decode_payload,
    encode_payload,
    mask_text,
)

SGO_BLOCK_FORMAT_BCB = 0x11

__all__ = [
    "BcbBlock", "BcbError", "BcbOutcome", "BcbResult", "KNOWN_MASKS",
    "assemble_med9_image", "decompress", "decompress_sgo", "encode_bcb",
    "encode_payload", "looks_like_bcb", "mask_text", "parse_bcb",
    "sgo_block_cksum", "xorff",
]

_BCB_MAGIC = b"[SOURCE]"

_SECTION_RE = re.compile(r"^\[([A-Z_]+)\]$")
_CTRL_OK = frozenset((0x09, 0x0A, 0x0D))     # tab, LF, CR are allowed in the header


def xorff(b: bytes) -> bytes:
    """The trivial XOR-0xFF obfuscation wrapping each MED9 SGO block."""
    return bytes(c ^ 0xFF for c in b)


def looks_like_bcb(data: bytes) -> Tuple[bool, bool]:
    """Classify a raw block as BCB Type1 and say how it is wrapped.

    Returns ``(is_bcb, decoded)``:

    * ``(True, True)``  — the bytes are a *clear* BCB container (``[SOURCE]`` is
      at the start), the way Bosch/Audi-VW **ODX-F** stores method-11 FLASHDATA
      (MED17/EDC17 TriCore);
    * ``(True, False)`` — the bytes are XOR-FF'd, the way a **MED9 SGO** block
      stores it (de-XOR with :func:`xorff` to reach the header);
    * ``(False, False)`` — not a BCB Type1 container.

    ``decoded`` is exactly the value to pass as :func:`parse_bcb`'s ``decoded=``.
    """
    head = data[:len(_BCB_MAGIC)]
    if head == _BCB_MAGIC:
        return True, True
    if xorff(head) == _BCB_MAGIC:
        return True, False
    return False, False


def _header_end(x: bytes, limit: int = 8192) -> int:
    """Offset of the first byte that is not printable ASCII / allowed whitespace
    — i.e. where the ASCII header ends and the binary payload begins."""
    for i in range(min(len(x), limit)):
        c = x[i]
        if c > 0x7E or (c < 0x20 and c not in _CTRL_OK):
            return i
    return min(len(x), limit)


@dataclass
class BcbBlock:
    source: str = ""
    checksum: str = ""
    format: str = ""
    start_address: int = 0
    end_address: int = 0
    payload: bytes = b""              # compressed binary (XOR-FF already removed)
    sections: Dict[str, str] = field(default_factory=dict)
    header_raw: bytes = b""           # de-XOR'd ASCII header bytes (for re-encode)

    @property
    def region_size(self) -> int:
        return (self.end_address - self.start_address + 1) \
            if self.end_address > self.start_address else 0

    @property
    def is_bcb(self) -> bool:
        return self.format.upper().startswith("BCB")

    @property
    def is_compressed(self) -> bool:
        return 0 < len(self.payload) < self.region_size


def _hexint(s: str) -> int:
    s = (s or "").strip()
    try:
        return int(s, 16)
    except ValueError:
        return 0


def parse_bcb(block_data: bytes, decoded: bool = False) -> BcbBlock:
    """Parse one MED9 ``format 0x11`` block.

    ``block_data`` is the raw SGO block payload (still XOR-FF'd); pass
    ``decoded=True`` if it has already been de-XOR'd. Returns a :class:`BcbBlock`;
    a block that does not look like BCB still returns (``is_bcb`` False, raw
    payload).
    """
    x = block_data if decoded else xorff(block_data)
    he = _header_end(x)
    text = x[:he].decode("latin-1", "replace")
    sections: Dict[str, str] = {}
    cur: Optional[str] = None
    for line in text.splitlines():
        m = _SECTION_RE.match(line.strip())
        if m:
            cur = m.group(1)
            sections.setdefault(cur, "")
        elif cur is not None and not sections[cur] and line.strip():
            sections[cur] = line.strip()      # first value line of the section
    blk = BcbBlock(
        source=sections.get("SOURCE", ""),
        checksum=sections.get("CHECKSUM", ""),
        format=sections.get("FORMAT", ""),
        start_address=_hexint(sections.get("START_ADDRESS", "")),
        end_address=_hexint(sections.get("END_ADDRESS", "")),
        payload=x[he:],
        sections=sections,
        header_raw=x[:he],
    )
    return blk


def _patch_checksum(header: bytes, cksum: int) -> bytes:
    """Return the BCB ASCII header with its ``[CHECKSUM]`` value set to ``cksum``
    and every other byte unchanged. The field keeps its original width (MED9 writes
    6 hex digits; the MED17/EDC17 ODX-F generator writes minimal width, no leading
    zeros), widening only if the value needs more digits — so an unchanged value
    reproduces the original bytes exactly. A header with no CHECKSUM section is
    returned as is."""
    m = re.search(rb"(\[CHECKSUM\]\r?\n)([0-9A-Fa-f]+)", header)
    if not m:
        return header
    hexval = f"{cksum:X}"
    if len(hexval) < len(m.group(2)):
        hexval = hexval.rjust(len(m.group(2)), "0")
    return header[:m.start(2)] + hexval.encode("ascii") + header[m.end(2):]


def sgo_block_cksum(data: bytes) -> int:
    """The SGO descriptor's 2-byte block check for decoded ``data``: the low 16
    bits of the standard (zlib) CRC-32 — what :func:`_check_descriptor` verifies."""
    return zlib.crc32(data) & 0xFFFF


def encode_bcb(blk: BcbBlock, data: bytes, mask: bytes, *, wrap: bool = True) -> bytes:
    """Rebuild a BCB Type1 block from edited plain flash ``data``.

    The original ASCII header is kept byte-for-byte except the ``[CHECKSUM]``
    value, corrected to ``sum(data) & 0xFFFFFF``; ``data`` is re-compressed with
    :func:`~lambotool.bcb_type1.encode_payload` under ``mask`` (pass the mask that
    decoded the block — ``BcbResult.mask``). With ``wrap=True`` (default) the
    XOR-FF wrapper is re-applied, as stored in a **MED9 SGO** block; pass
    ``wrap=False`` for the *clear* container stored in an **ODX-F** method-11
    FLASHDATA (MED17/EDC17 TriCore). ``parse_bcb(encode_bcb(blk, data, mask),
    decoded=not wrap)`` round-trips and :func:`decompress` of the result returns
    ``data``. Clean-room; no signature is written or touched (the SGO descriptor's
    own 2-byte check for ``data`` is :func:`sgo_block_cksum`).
    """
    if not blk.header_raw:
        raise BcbError("block has no stored header to rebuild from (parse it first)")
    cksum = sum(data) & 0xFFFFFF
    body = _patch_checksum(blk.header_raw, cksum) + encode_payload(data, mask)
    return xorff(body) if wrap else body


def decompress(blk: BcbBlock, *, mask: Optional[bytes] = None,
               extra_masks: Tuple[bytes, ...] = ()) -> BcbResult:
    """Decompress a parsed BCB block (from :func:`parse_bcb`) to plain flash bytes.

    The container's ``[CHECKSUM]`` and region span (``END - START + 1``) are used
    both to pick the right XOR mask and to verify the decode; a result is
    returned only if the token stream parses and every check agrees. Raises
    :class:`BcbError` otherwise (including for a block that is not BCB Type1).
    """
    if not blk.is_bcb:
        raise BcbError(f"not a BCB Type1 block (format {blk.format!r})")
    checksum: Optional[int] = None
    if blk.checksum:
        try:
            checksum = int(blk.checksum, 16)
        except ValueError:
            checksum = None
    span = blk.region_size or None
    return decode_payload(blk.payload, checksum=checksum, span=span,
                          mask=mask, extra_masks=extra_masks)


@dataclass
class BcbOutcome:
    """Per-block result of :func:`decompress_sgo` (exactly one of result/error set
    for a BCB block; a non-BCB block has both None)."""

    index: int
    format: int
    block: Optional[BcbBlock] = None
    result: Optional[BcbResult] = None
    error: Optional[str] = None
    descriptor_note: str = ""

    @property
    def ok(self) -> bool:
        return self.result is not None


def _blk_get(b, key):
    """Field access that works whether an SGO block is a dict or an object."""
    return b[key] if isinstance(b, dict) else getattr(b, key, None)


def _check_descriptor(result: BcbResult, start_address: int,
                      check: Tuple[int, int], cksum_hex: str) -> str:
    """Cross-check a decoded block against its SGO descriptor checksum.

    On most files the descriptor's 2-byte checksum is the low 16 bits of the
    standard CRC-32 (zlib) of the decoded bytes — an independent confirmation,
    since it lives outside the BCB container. Some older files store the low 16
    bits of the BCB byte sum there instead, and some leave it 0000. Returns a
    short note; raises :class:`BcbError` only when the descriptor covers this
    block and matches none of those.
    """
    check_start, check_end = check
    try:
        check_value = int(cksum_hex, 16)
    except (ValueError, TypeError):
        return "SGO check unreadable"
    # 3-byte descriptor addresses drop the top byte of a TriCore 0x80xxxxxx address
    if (start_address & 0xFFFFFF != check_start
            or check_end - check_start + 1 != len(result.data)):
        return "SGO CRC not tested (descriptor range differs from block range)"
    crc = zlib.crc32(result.data) & 0xFFFF
    if crc == check_value:
        return f"SGO CRC {crc:04X} OK"
    if result.checksum & 0xFFFF == check_value:
        return f"SGO check {check_value:04X} OK (byte sum, not a CRC)"
    if check_value == 0:
        return "SGO check not set (0000)"
    raise BcbError(f"SGO descriptor check {check_value:04X} matches neither the "
                   f"CRC-32 low word {crc:04X} nor the byte sum "
                   f"{result.checksum & 0xFFFF:04X} of the decoded bytes")


def decompress_sgo(sgo, *, mask: Optional[bytes] = None) -> List[BcbOutcome]:
    """Decompress every BCB (``format 0x11``) block of a parsed SGO.

    ``sgo`` is a parsed :class:`lambotool.sgo.SGO`; each descriptor exposes
    ``format`` / ``data`` / ``check`` / ``cksum``. A block that fails on its own
    mask is retried with the masks that decoded its neighbours (this rescues
    blocks too small for mask derivation). The SGO descriptor CRC is
    cross-checked where it covers the block. Returns one :class:`BcbOutcome` per
    block, in file order.
    """
    blocks = list(sgo.blocks)
    outcomes: List[BcbOutcome] = []
    for i, b in enumerate(blocks):
        fmt = _blk_get(b, "format")
        if fmt != SGO_BLOCK_FORMAT_BCB:
            outcomes.append(BcbOutcome(index=i, format=fmt))
            continue
        data = _blk_get(b, "data") or b""
        try:
            parsed = parse_bcb(data)
        except Exception as exc:                       # pragma: no cover - defensive
            outcomes.append(BcbOutcome(i, fmt, error=f"container parse failed: {exc}"))
            continue
        try:
            outcomes.append(BcbOutcome(i, fmt, block=parsed,
                                       result=decompress(parsed, mask=mask)))
        except BcbError as exc:
            outcomes.append(BcbOutcome(i, fmt, block=parsed, error=str(exc)))
    # second pass: retry failures with the masks that decoded other blocks
    found = tuple(dict.fromkeys(o.result.mask for o in outcomes if o.ok))
    if mask is None and found:
        for o in outcomes:
            if o.format == SGO_BLOCK_FORMAT_BCB and not o.ok and o.block is not None:
                try:
                    o.result = decompress(o.block, extra_masks=found)
                    o.error = None
                except BcbError as exc:
                    o.error = str(exc)
    # descriptor cross-check on the blocks that decoded
    for i, o in enumerate(outcomes):
        if not o.ok:
            continue
        try:
            o.descriptor_note = _check_descriptor(
                o.result, o.block.start_address,
                _blk_get(blocks[i], "check") or (0, 0),
                _blk_get(blocks[i], "cksum") or "")
        except BcbError as exc:
            o.descriptor_note = f"WARNING: {exc}"
    return outcomes


def assemble_med9_image(outcomes: List[BcbOutcome]) -> Tuple[bytes, int]:
    """Place decoded BCB blocks at their START addresses into a device image.

    Reuses :func:`lambotool.decode.assemble_image` (0xFF fill in the gaps). Only
    blocks that carry a header address range are placed. Returns
    ``(image, size)``; raises :class:`BcbError` if none qualify.
    """
    from .decode import assemble_image
    segments = [(o.block.start_address, o.result.data)
                for o in outcomes
                if o.ok and o.block is not None and o.block.region_size > 0]
    if not segments:
        raise BcbError("no address-bearing BCB block decoded; nothing to assemble")
    return assemble_image(segments)
