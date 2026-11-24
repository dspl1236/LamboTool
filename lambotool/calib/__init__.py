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

from .diffscan import DiffStats, discover
from .header import CalHeader, asw_id, find_sentinels, parse_header
from .image import CAL_BASE, CODE_BASE, DEVICE_SIZE, VIRT_BASE, EngineImage
from .mapdef import Axis, MapDef, MapSet, dtype_size

__all__ = [
    "EngineImage", "CODE_BASE", "CAL_BASE", "DEVICE_SIZE", "VIRT_BASE",
    "CalHeader", "parse_header", "asw_id", "find_sentinels",
    "Axis", "MapDef", "MapSet", "dtype_size",
    "discover", "DiffStats",
]
