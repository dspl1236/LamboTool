"""
lambotool/sgo.py
================
SGO (SGML Object File) flash-container parser for Lamborghini ODIS flashdaten.

This is the low-level container reader: it parses the SGO header, the IDENT
record (XOR-FF obfuscated file name + version), and the block descriptor table.
Payload *decoding* (the Lamborghini plain XOR-FF scheme) and device-accurate
image assembly live in :mod:`lambotool.decode`.

Provenance
----------
The container parser — :class:`SGO`, :func:`parse_sgo`, :func:`be24`,
:func:`le24` and :func:`_xorff_str` — is vendored from
``meseventool/sgo.py`` (MIT), which is in turn a faithful port of
``lsdlsd88/TCU-FRF-SGO-UNPACKER`` (MIT), itself verified against the original
``SGO Extract.exe`` (2013).  See ``THIRD_PARTY_NOTICES.md``.  Only the SGML
*container* layout is reused; none of MESevenTool's ME7/EDC15 family detection,
record/LFSR coders, or the 1 MiB ME7 flash ceiling are carried over — those
mis-model the Lamborghini engine ECU (see :mod:`lambotool.decode`).

Container layout (all u32 little-endian unless noted)::

    0x00  "SGML Object File\\0"       (17 bytes)
    0x11  u32 compat (= 2)
    0x15  u32 checksum
    0x19  u32 indexIDENT
    0x1d  u32 indexBaudrate2000
    0x21  u32 indexKwp2000Rei
    0x25  u32 indexKwp2000Acp
    0x29  u32 indexKwp2000Sa2
    0x2d  u32 indexDataBlocks     -> [u32 count][u32 descriptor offsets...]
    IDENT: 260-byte XOR-FF file name; 5-byte XOR-FF version; u32
    Descriptor (0x19 bytes) at each offset:
      +0x00 3B id/start, +0x03 1B format, +0x04 3B size_after_decomp,
      +0x07 3B erase_start, +0x0a 3B erase_end, +0x0d 3B check_start,
      +0x10 3B check_end,   +0x13 2B checksum,  +0x15 u32 data_size
      then data_size bytes of payload.
    Three-byte addresses/sizes are big-endian (as in the original PHP reader).
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field
from pathlib import Path
from typing import BinaryIO, List, Optional, Tuple

HEADER_MAGIC = b"SGML Object File\x00"
HEADER_LEN = 0x31
IDENT_NAME_LEN = 260
IDENT_VERSION_LEN = 5
DESCRIPTOR_LEN = 0x19


# ── primitive helpers (vendored from MESevenTool, MIT) ──────────────────────

def be24(b: bytes) -> int:
    """Decode a 3-byte big-endian integer."""
    return (b[0] << 16) | (b[1] << 8) | b[2]


def le24(b: bytes) -> int:
    """Decode a 3-byte little-endian integer."""
    return b[0] | (b[1] << 8) | (b[2] << 16)


def _xorff_str(b: bytes) -> str:
    """Decode a NUL-terminated XOR-0xFF obfuscated latin-1 string."""
    out = []
    for c in b:
        if c == 0:
            break
        out.append(c ^ 0xFF)
    return bytes(out).decode("latin1")


def _descriptor(raw: bytes) -> dict:
    """Decode one 0x19-byte block descriptor (without its payload)."""
    if len(raw) < DESCRIPTOR_LEN:
        raise ValueError("truncated block descriptor")
    return {
        "id_le": le24(raw[0:3]),
        "id_be": be24(raw[0:3]),
        "format": raw[3],
        "decomp_be": be24(raw[4:7]),
        "erase": (be24(raw[7:10]), be24(raw[10:13])),
        "check": (be24(raw[13:16]), be24(raw[16:19])),
        "cksum": raw[19:21].hex(),
        "dsize": struct.unpack_from("<I", raw, 0x15)[0],
    }


class SGO:
    """A parsed SGML Object File. Pass a ``path``, or raw ``data`` to parse in memory.

    Vendored from ``meseventool/sgo.py`` (MIT). Reads the whole file into memory
    and exposes every block's payload in ``blocks[i]["data"]``.
    """

    def __init__(self, path=None, data=None):
        self.path = Path(path) if path is not None else None
        self.data = self.path.read_bytes() if data is None else bytes(data)
        d = self.data
        if not d.startswith(HEADER_MAGIC):
            raise ValueError("not an SGML Object File")
        self.require(0, HEADER_LEN, "header")
        (
            self.compat,
            self.checksum,
            self.i_ident,
            self.i_baud,
            self.i_rei,
            self.i_acp,
            self.i_sa2,
            self.i_blocks,
        ) = struct.unpack_from("<8I", d, 0x11)
        if self.compat != 2:
            raise ValueError(f"unsupported SGO compatibility {self.compat}")
        self.name = ""
        self.version = ""
        self.blocks: List[dict] = []
        self.block_offsets: Tuple[int, ...] = ()

    def require(self, offset: int, size: int, label: str) -> None:
        if offset < 0 or size < 0 or offset + size > len(self.data):
            raise ValueError(
                f"truncated {label}: need {size:#x} bytes at {offset:#x}, "
                f"file size is {len(self.data):#x}"
            )

    def parse(self) -> "SGO":
        d = self.data
        self.require(self.i_ident, IDENT_NAME_LEN + IDENT_VERSION_LEN + 4, "IDENT")
        self.name = _xorff_str(d[self.i_ident:self.i_ident + IDENT_NAME_LEN])
        vpos = self.i_ident + IDENT_NAME_LEN
        self.version = _xorff_str(d[vpos:vpos + IDENT_VERSION_LEN])

        self.blocks = []
        self.require(self.i_blocks, 4, "block index count")
        nb = struct.unpack_from("<I", d, self.i_blocks)[0]
        self.require(self.i_blocks + 4, nb * 4, "block index")
        self.block_offsets = struct.unpack_from(f"<{nb}I", d, self.i_blocks + 4)
        for bo in self.block_offsets:
            self.require(bo, DESCRIPTOR_LEN, "block descriptor")
            blk = _descriptor(d[bo:bo + DESCRIPTOR_LEN])
            blk["raw"] = d[bo:bo + DESCRIPTOR_LEN]
            self.require(bo + DESCRIPTOR_LEN, blk["dsize"], "block payload")
            blk["data"] = d[bo + DESCRIPTOR_LEN:bo + DESCRIPTOR_LEN + blk["dsize"]]
            self.blocks.append(blk)
        return self

    def summary(self) -> str:
        lines = [
            f"file: {self.path.name if self.path else '<memory>'} ({len(self.data)} bytes)",
            f"name={self.name!r} version={self.version!r} blocks={len(self.blocks)}",
        ]
        for i, b in enumerate(self.blocks):
            lines.append(
                f"  [{i}] id(be)={b['id_be']:#x} fmt=0x{b['format']:02x} "
                f"decomp={b['decomp_be']:#x} dsize={b['dsize']:#x}"
            )
        return "\n".join(lines)


def parse_sgo(path=None, data=None) -> SGO:
    """Parse an SGO from a path or from raw bytes (whole file into memory)."""
    return SGO(path, data=data).parse()


# ── fast descriptor-only scanner (lambotool) ────────────────────────────────
# Cataloging a few thousand flashdaten should not read every multi-MiB payload.
# ``scan_sgo`` seeks to just the header, IDENT, and descriptor table, leaving
# payloads on disk; ``read_block_payload`` fetches a single block on demand.


@dataclass
class ScanBlock:
    """One block descriptor, without its payload (payload read lazily)."""

    index: int
    offset: int          # file offset of the descriptor
    payload_offset: int  # file offset of the payload bytes
    id_be: int
    id_le: int
    format: int
    decomp: int          # declared decompressed size (big-endian)
    dsize: int           # stored payload size
    erase: Tuple[int, int]
    check: Tuple[int, int]
    cksum: str

    @property
    def address(self) -> int:
        """Device placement address for this block (id == erase_start == check_start)."""
        return self.id_be


@dataclass
class SgoScan:
    """Lightweight scan of an SGO: identity + block table, no payloads loaded."""

    path: Path
    size: int
    compat: int
    checksum: int
    name: str
    version: str
    blocks: List[ScanBlock] = field(default_factory=list)

    @property
    def formats(self) -> set:
        return {b.format for b in self.blocks}

    def read_block_payload(self, block: ScanBlock) -> bytes:
        """Read one block's raw (still-encoded) payload bytes from disk."""
        with open(self.path, "rb") as fh:
            fh.seek(block.payload_offset)
            data = fh.read(block.dsize)
        if len(data) != block.dsize:
            raise ValueError(
                f"short payload read for block {block.index}: "
                f"got {len(data):#x}, expected {block.dsize:#x}"
            )
        return data


def scan_sgo(path) -> SgoScan:
    """Scan an SGO's header/IDENT/descriptors via seeks, without loading payloads.

    Raises :class:`ValueError` if the file is not a valid SGML Object File.
    """
    path = Path(path)
    size = path.stat().st_size
    with open(path, "rb") as fh:
        head = fh.read(HEADER_LEN)
        if not head.startswith(HEADER_MAGIC):
            raise ValueError("not an SGML Object File")
        if len(head) < HEADER_LEN:
            raise ValueError("truncated header")
        (compat, checksum, i_ident, i_baud, i_rei, i_acp, i_sa2,
         i_blocks) = struct.unpack_from("<8I", head, 0x11)
        if compat != 2:
            raise ValueError(f"unsupported SGO compatibility {compat}")

        fh.seek(i_ident)
        ident = fh.read(IDENT_NAME_LEN + IDENT_VERSION_LEN)
        if len(ident) < IDENT_NAME_LEN + IDENT_VERSION_LEN:
            raise ValueError("truncated IDENT")
        name = _xorff_str(ident[:IDENT_NAME_LEN])
        version = _xorff_str(ident[IDENT_NAME_LEN:IDENT_NAME_LEN + IDENT_VERSION_LEN])

        fh.seek(i_blocks)
        count_raw = fh.read(4)
        if len(count_raw) < 4:
            raise ValueError("truncated block index count")
        nb = struct.unpack_from("<I", count_raw, 0)[0]
        idx_raw = fh.read(nb * 4)
        if len(idx_raw) < nb * 4:
            raise ValueError("truncated block index")
        offsets = struct.unpack_from(f"<{nb}I", idx_raw, 0)

        blocks: List[ScanBlock] = []
        for i, bo in enumerate(offsets):
            fh.seek(bo)
            raw = fh.read(DESCRIPTOR_LEN)
            dd = _descriptor(raw)
            blocks.append(ScanBlock(
                index=i, offset=bo, payload_offset=bo + DESCRIPTOR_LEN,
                id_be=dd["id_be"], id_le=dd["id_le"], format=dd["format"],
                decomp=dd["decomp_be"], dsize=dd["dsize"],
                erase=dd["erase"], check=dd["check"], cksum=dd["cksum"],
            ))

    return SgoScan(path=path, size=size, compat=compat, checksum=checksum,
                   name=name, version=version, blocks=blocks)


def is_sgo_file(path) -> bool:
    """True if ``path`` begins with the SGML Object File magic."""
    try:
        with open(path, "rb") as fh:
            return fh.read(len(HEADER_MAGIC)) == HEADER_MAGIC
    except OSError:
        return False
