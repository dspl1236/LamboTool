"""
lambotool.calib.image
======================
Load a device-accurate engine image and expose its code / calibration banks.

Accepts either a raw device ``.bin`` or an SGO container (decoded via the
Phase-1 :func:`lambotool.decode.extract`). Target device — the ``470909049``
Aventador engine ECU (MED9.1-family, MPC5554/5567, e200z6 PowerPC, Book E,
big-endian): 2 MiB flash = code bank @0x40000 (~1 MiB) + calibration bank
@0x1C0000 (256 KiB); the bootloader below 0x40000 is not in the flashdaten.

The flash is mapped into the core's address space at a virtual base. The VAG
MED9.1 value is 0x400000, but the Book-E analyzer
(:mod:`lambotool.calib.analyzer`) proved that on *this* ECU internal code
pointers equal flash file offsets — the ``addis 0x11``/``addi 0x35C8`` idiom
builds exactly ``0x1135C8`` and the routine pointers stored in the driver table
equal their file offsets — so the flash is mapped at 0x0 here (address ==
offset). ``VIRT_BASE`` is therefore 0 and :meth:`EngineImage.to_phys` /
:meth:`EngineImage.to_virt` are the identity.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Union

CODE_BASE = 0x40000
CAL_BASE = 0x1C0000
DEVICE_SIZE = 0x200000
VIRT_BASE = 0x0  # VERIFIED: flash maps at 0x0 on this ECU (analyzer); addr == offset.
                 # (VAG MED9.1 uses 0x400000; it does not apply here.)

SGO_SUFFIXES = {".sgo", ".sgm"}


@dataclass
class EngineImage:
    """A loaded engine flash image with known bank boundaries."""

    data: bytes
    source: str
    device_size: int
    code_base: int = CODE_BASE
    cal_base: int = CAL_BASE
    cal_end: int = DEVICE_SIZE

    @classmethod
    def load(cls, path: Union[str, Path]) -> "EngineImage":
        p = Path(path)
        if p.suffix.lower() in SGO_SUFFIXES:
            from lambotool.decode import extract  # lazy: reuse the Phase-1 decoder
            data = extract(p).image
        else:
            data = p.read_bytes()
        n = len(data)
        return cls(data=data, source=str(p), device_size=n,
                   code_base=min(CODE_BASE, n),
                   cal_base=min(CAL_BASE, n), cal_end=min(DEVICE_SIZE, n))

    @property
    def cal(self) -> bytes:
        """The calibration bank bytes."""
        return self.data[self.cal_base:self.cal_end]

    @property
    def code(self) -> bytes:
        """The code bank bytes."""
        return self.data[self.code_base:self.cal_base]

    def to_phys(self, virt: int) -> int:
        """Core virtual address -> file/physical offset. Identity on this ECU
        (``VIRT_BASE == 0``; flash maps at 0x0, verified by the analyzer)."""
        return virt - VIRT_BASE

    def to_virt(self, phys: int) -> int:
        """File/physical offset -> core virtual address. Identity on this ECU
        (``VIRT_BASE == 0``; flash maps at 0x0, verified by the analyzer)."""
        return phys + VIRT_BASE
