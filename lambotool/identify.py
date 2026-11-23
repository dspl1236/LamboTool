"""
lambotool/identify.py
====================
Identify and classify a single Lamborghini SGO flashdaten container.

Combines the cheap container :func:`~lambotool.sgo.scan_sgo` with part-number
classification (:mod:`lambotool.partnum`) and, for engine images, the block
roles (code vs calibration), embedded build labels and MCU marker
(:mod:`lambotool.decode`).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional, Tuple

from .decode import find_build_labels, has_mpc_marker
from .knowledge import known_mcu
from .partnum import PartNumber, parse_part_number
from .sgo import ScanBlock, SgoScan, scan_sgo


@dataclass
class BlockInfo:
    """A block's placement and inferred role in the device image."""

    index: int
    address: int
    size: int           # declared decompressed size
    format: int
    role: str           # "code" | "calibration" | "segment"


@dataclass
class EcuInfo:
    """Everything identify could learn about one SGO container."""

    path: Path
    filename: str
    file_size: int
    ident_name: str
    version: str
    block_count: int
    part_number: Optional[PartNumber]
    pn_source: str                 # "filename" | "ident" | "none"
    device_size: int
    blocks: List[BlockInfo] = field(default_factory=list)
    is_engine: bool = False
    mcu: Optional[str] = None
    build_labels: List[str] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)

    # convenience passthroughs ------------------------------------------------
    @property
    def base_pn(self) -> Optional[str]:
        return self.part_number.base if self.part_number else None

    @property
    def full_pn(self) -> Optional[str]:
        return self.part_number.full if self.part_number else None

    @property
    def platform(self) -> Optional[str]:
        return self.part_number.platform if self.part_number else None

    @property
    def vendor_class(self) -> Optional[str]:
        return self.part_number.vendor_class if self.part_number else None

    @property
    def module_class(self) -> Optional[str]:
        return self.part_number.module_class if self.part_number else None


def _resolve_pn(filename: str, ident_name: str) -> Tuple[Optional[PartNumber], str]:
    """Parse the PN from the file name, falling back to the embedded IDENT name."""
    pn = parse_part_number(Path(filename).stem)
    if pn is not None:
        return pn, "filename"
    pn = parse_part_number(Path(ident_name).stem)
    if pn is not None:
        return pn, "ident"
    return None, "none"


def identify_scan(scan: SgoScan, read_payloads: bool = True) -> EcuInfo:
    """Classify an already-scanned SGO. If ``read_payloads``, inspect block
    payloads for roles / build labels / MCU marker (needed for engine detail)."""
    pn, pn_source = _resolve_pn(scan.path.name, scan.name)
    is_engine = bool(pn and pn.is_engine)
    device_size = max((b.address + b.decomp for b in scan.blocks), default=0)

    info = EcuInfo(
        path=scan.path, filename=scan.path.name, file_size=scan.size,
        ident_name=scan.name, version=scan.version, block_count=len(scan.blocks),
        part_number=pn, pn_source=pn_source, device_size=device_size,
        is_engine=is_engine,
    )
    if pn is None:
        info.notes.append(f"non-standard part number (IDENT name {scan.name!r})")

    labels: List[str] = []
    mcu: Optional[str] = None
    # Per-block role inference. For an engine image the code block carries the
    # MPC marker and the calibration block carries the L0 build label.
    block_markers: List[Tuple[ScanBlock, bool, List[str]]] = []
    if read_payloads:
        for b in scan.blocks:
            raw = scan.read_block_payload(b)
            blk_labels = find_build_labels(raw) if is_engine else []
            is_code = has_mpc_marker(raw) if is_engine else False
            if blk_labels:
                labels.extend(x for x in blk_labels if x not in labels)
            if is_code and mcu is None:
                mcu = "Freescale MPC (PowerPC, big-endian)"
            block_markers.append((b, is_code, blk_labels))
    else:
        block_markers = [(b, False, []) for b in scan.blocks]

    largest = max(scan.blocks, key=lambda b: b.decomp, default=None)
    for b, is_code, blk_labels in block_markers:
        # The MPC marker identifies the executable (code) block; the build label
        # alone does not — the code block carries a date stamp too, so marker
        # wins. The calibration block is the one with a label but no MPC marker.
        if is_engine and is_code:
            role = "code"
        elif is_engine and blk_labels:
            role = "calibration"
        elif is_engine and largest is not None and b.index == largest.index:
            role = "code"
        else:
            role = "segment"
        info.blocks.append(BlockInfo(index=b.index, address=b.address,
                                     size=b.decomp, format=b.format, role=role))

    # Prefer the authoritative register-map identification for a known engine
    # ECU over the weak in-image byte marker.
    if pn is not None:
        info.mcu = known_mcu(pn.base) or mcu
    else:
        info.mcu = mcu
    info.build_labels = labels
    return info


def identify_sgo(path, read_payloads: bool = True) -> EcuInfo:
    """Scan and classify an SGO file at ``path``."""
    return identify_scan(scan_sgo(path), read_payloads=read_payloads)
