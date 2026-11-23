"""
lambotool/decode.py
===================
Lamborghini SGO payload decode and **device-accurate** image assembly.

Lamborghini engine flashdaten (e.g. ``470909049``) store every block with
descriptor ``format == 0x00``: a plain byte-wise XOR with 0xFF, no key, no
record stream, no LFSR.  Each block is placed at the physical device address in
its descriptor and the image is sized to the real device.

Why this is a separate module from MESevenTool's ``sgo.py``
-----------------------------------------------------------
MESevenTool assembles decoded blocks into a *flat ME7/EDC15 flash of at most
1 MiB* (``_ME_FLASH_CEILING = 0x100000``) and treats anything mapped above that
as a droppable "second logical section".  For the Lamborghini engine ECU that is
wrong twice over:

* the **code** block sits at ``0x40000`` and is a full 1 MiB — MESevenTool would
  truncate it to ``0xC0000`` (768 KiB) at the ceiling;
* the **calibration** block sits at ``0x1c0000`` (above 1 MiB) — MESevenTool
  would drop it entirely as a "second section".

The device is genuinely 2 MiB.  :func:`assemble_image` therefore places each
block at its real address and sizes the image to the true extent, with no
ceiling, no truncation and no dropped blocks.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional, Tuple, Union

from .sgo import ScanBlock, SgoScan, scan_sgo

# Guard against a corrupt descriptor claiming an absurd device size.
MAX_IMAGE = 0x4000000  # 64 MiB

# The only container coding seen in the Lamborghini flashdaten: plain XOR-FF.
SUPPORTED_FORMATS = frozenset({0x00})

_XOR_FF = bytes(i ^ 0xFF for i in range(256))


def xorff(data: bytes) -> bytes:
    """Plain byte-wise XOR with 0xFF (the Lamborghini format-0x00 coding)."""
    return bytes(data).translate(_XOR_FF)


def decode_block(raw: bytes, fmt: int) -> bytes:
    """Decode one block payload for descriptor ``fmt``.

    Only ``fmt == 0x00`` (plain XOR-FF) is supported; the keyed-record and LFSR
    codings handled by the Bosch tools are intentionally absent — no Lamborghini
    flashdaten uses them, and silently guessing a coder is how calibration data
    gets mis-decoded.
    """
    if fmt not in SUPPORTED_FORMATS:
        raise ValueError(
            f"unsupported SGO block format 0x{fmt:02x}; lambotool handles plain "
            f"XOR-FF (format 0x00) only. A keyed/LFSR coder would be needed here "
            f"and must be added deliberately, not guessed."
        )
    return xorff(raw)


@dataclass
class DecodedBlock:
    """One decoded block placed in the device image."""

    index: int
    address: int
    size: int
    format: int
    erase: Tuple[int, int]
    check: Tuple[int, int]


@dataclass
class ExtractResult:
    """Outcome of :func:`extract`: a full device image plus block map."""

    name: str
    version: str
    device_size: int
    image: bytes
    blocks: List[DecodedBlock] = field(default_factory=list)

    def save(self, out_path) -> Path:
        out = Path(out_path)
        out.write_bytes(self.image)
        return out


def assemble_image(segments: List[Tuple[int, bytes]]) -> Tuple[bytes, int]:
    """Place ``(address, data)`` segments into a device image sized to their extent.

    No address ceiling, no truncation, no dropped blocks: every segment lands at
    its physical address and unmapped gaps are 0xFF (erased-flash fill). Returns
    ``(image, device_size)``.
    """
    if not segments:
        raise ValueError("SGO contains no data blocks")
    extent = max(addr + len(data) for addr, data in segments)
    if not 0 < extent <= MAX_IMAGE:
        raise ValueError(f"device extent {extent:#x} is out of range (>64 MiB?)")
    image = bytearray(b"\xff" * extent)
    for addr, data in sorted(segments):
        if addr < 0 or addr + len(data) > extent:
            raise ValueError("decoded segment falls outside the device image")
        image[addr:addr + len(data)] = data
    return bytes(image), extent


def extract(source: Union[str, Path, SgoScan]) -> ExtractResult:
    """Decode every block of an SGO and assemble the device-accurate image."""
    scan = source if isinstance(source, SgoScan) else scan_sgo(source)
    segments: List[Tuple[int, bytes]] = []
    blocks: List[DecodedBlock] = []
    for b in scan.blocks:
        raw = scan.read_block_payload(b)
        data = decode_block(raw, b.format)
        if len(data) != b.decomp:
            raise ValueError(
                f"block {b.index}: decoded size {len(data):#x} differs from "
                f"declared {b.decomp:#x}"
            )
        segments.append((b.address, data))
        blocks.append(DecodedBlock(
            index=b.index, address=b.address, size=len(data),
            format=b.format, erase=b.erase, check=b.check,
        ))
    image, device_size = assemble_image(segments)
    return ExtractResult(
        name=scan.name, version=scan.version, device_size=device_size,
        image=image, blocks=blocks,
    )


# ── marker / label extraction (works directly on raw XOR-FF payloads) ────────
# These search the *still-encoded* payload for the XOR-FF image of an ASCII
# pattern, so they never have to decode a whole multi-MiB block just to read a
# string. ``xorff`` of a short window converts a hit back to text.

def _xorff_pattern(text: bytes) -> bytes:
    return bytes(c ^ 0xFF for c in text)


# Lamborghini engine build labels come in two forms:
#   * the model-year / market build label ``L0B71B00_MY15RC_JAP_PC76_293`` or
#     ``L0DI6U00_JAP_1203`` — ``L0`` + 6-alnum software id + ``_``-joined tokens;
#   * a software-id + build-date stamp ``L0B71B00 18-02-2015``.
# Both are anchored on ``L0`` + 6 alnum; the alternation stops the match before
# the space-padding and clock time that follow in the image.
_LABEL_RE = re.compile(
    rb"L0[0-9A-Z]{6}(?:(?:_[0-9A-Z]+)+|[ ][0-9]{2}-[0-9]{2}-[0-9]{4})")
_L0_ENC = _xorff_pattern(b"L0")
_MPC_ENC = _xorff_pattern(b"MPC")


def find_build_labels(raw_payload: bytes, limit: int = 8) -> List[str]:
    """Return decoded ``L0...`` build labels found in a raw (XOR-FF) payload."""
    labels: List[str] = []
    seen = set()
    start = 0
    while True:
        i = raw_payload.find(_L0_ENC, start)
        if i < 0:
            break
        window = xorff(raw_payload[i:i + 64])
        m = _LABEL_RE.match(window)
        if m:
            label = m.group(0).decode("latin1").strip()
            if label not in seen:
                seen.add(label)
                labels.append(label)
                if len(labels) >= limit:
                    break
        start = i + 2
    return labels


def has_mpc_marker(raw_payload: bytes) -> bool:
    """True if the raw payload contains the XOR-FF image of ``MPC`` (Freescale MPC PowerPC)."""
    return _MPC_ENC in raw_payload
