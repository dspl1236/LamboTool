"""
lambotool.calib
===============
Phase-2 calibration reverse-engineering for the Lamborghini engine ECU
(``470909049``, MED9.1-family, MPC5554/5567, e200z6 PowerPC, Book E).

Offline and read-only: load a device image, parse its cal-bank header, discover
candidate maps by cross-variant differencing, and model / export map
definitions (canonical JSON + TunerPro XDF).
"""

from __future__ import annotations

from .a2l import A2LFile, a2l_to_mapset, import_a2l, parse_a2l
from .analyzer import (
                       ChecksumAnalysis,
                       ConstLoad,
                       CrcTable,
                       analyze_checksum,
                       call_sites,
                       const_loads,
                       disassemble,
                       find_crc_tables,
                       has_capstone,
                       stored_pointers,
                       xrefs_to,
)
from .bootheader import BootHeader, CopySegment, parse_boot_header
from .checksum import (
                       ALGOS,
                       ChecksumRegion,
                       ChecksumSpec,
                       ScanHit,
                       crc32,
                       crc32_bosch,
                       crc32_zlib,
                       scan_stored,
                       sum8,
                       sum16_be,
                       sum32_be,
                       xor32_be,
)
from .diffscan import DiffStats, discover
from .fr import FR_ARCHETYPES, FrArchetype, apply_labels, classify_map, lookup
from .header import CalHeader, asw_id, find_sentinels, parse_header
from .image import CAL_BASE, CODE_BASE, DEVICE_SIZE, VIRT_BASE, EngineImage
from .mapdef import Axis, MapDef, MapSet, dtype_size

__all__ = [
    "EngineImage", "CODE_BASE", "CAL_BASE", "DEVICE_SIZE", "VIRT_BASE",
    "CalHeader", "parse_header", "asw_id", "find_sentinels",
    "Axis", "MapDef", "MapSet", "dtype_size",
    "discover", "DiffStats",
    "BootHeader", "CopySegment", "parse_boot_header",
    "crc32", "crc32_bosch", "crc32_zlib",
    "sum8", "sum16_be", "sum32_be", "xor32_be", "ALGOS",
    "ChecksumRegion", "ChecksumSpec", "ScanHit", "scan_stored",
    "CrcTable", "ConstLoad", "ChecksumAnalysis", "find_crc_tables",
    "const_loads", "xrefs_to", "stored_pointers", "call_sites",
    "disassemble", "has_capstone", "analyze_checksum",
    "A2LFile", "parse_a2l", "a2l_to_mapset", "import_a2l",
    "FrArchetype", "FR_ARCHETYPES", "classify_map", "apply_labels", "lookup",
]
