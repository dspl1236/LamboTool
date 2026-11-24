"""
lambotool.tricore
=================
Infineon **TriCore / AURIX** image support — for the Bosch MED17 / MG1 ECUs that
power the Huracán, Urus and the wider cross-brand MG1 fleet. Loads a dump (Intel
HEX or raw ``.bin``), classifies the content against the TriCore address map, and
offers optional Capstone (BSD) TriCore disassembly.

The TriCore address space is split into sixteen 256 MiB segments; the regions
that matter for a flash dump:

* ``0x80000000`` / ``0xA0000000`` — **PFLASH** (program flash), cached and
  non-cached views. Its span sizes the device: ~2 MiB = TC179x (MED17.1), ~4 MiB
  = TC27x, ~8 MiB = TC29x/TC3xx (MG1-class).
* ``0xAF000000`` — **DFLASH** (data flash / EEPROM); ``0xAFC00000`` /
  ``0xAFE00000`` — UCB / boot configuration.
* ``0x8FE00000`` — DFLASH on older TC1x parts.

This is a read-only structural/inspection tool; it does not touch the signed /
HSM-protected flashing path (out of scope — see the ODX reader's note).
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional, Tuple

from .ihex import IHexImage, parse_ihex

# (start, end, name) — checked in order; falls back to the 256 MiB segment.
_REGIONS: Tuple[Tuple[int, int, str], ...] = (
    (0x80000000, 0x81000000, "PFLASH (program flash, cached)"),
    (0xA0000000, 0xA1000000, "PFLASH (program flash, non-cached)"),
    (0x8FE00000, 0x90000000, "DFLASH/UCB (TC1x)"),
    (0xAF000000, 0xAF400000, "DFLASH (data flash)"),
    (0xAFC00000, 0xAFC10000, "UCB (user config blocks)"),
    (0xAFE00000, 0xAFE10000, "boot / CFG"),
    (0xC0000000, 0xC0200000, "PSPR (CPU scratch code RAM)"),
    (0xD0000000, 0xD0200000, "DSPR (CPU scratch data RAM)"),
    (0xF0000000, 0xFFFFFFFF, "peripherals (SFR)"),
)


def classify_address(addr: int) -> str:
    for start, end, name in _REGIONS:
        if start <= addr < end:
            return name
    return f"segment {addr >> 28:X} (unmapped)"


def device_hint(pflash_bytes: int) -> str:
    mb = pflash_bytes / (1024 * 1024)
    if pflash_bytes == 0:
        return "unknown (no PFLASH content)"
    if mb <= 2.1:
        return "TC179x class (~2 MiB PFLASH) — MED17.1 (e.g. Huracán)"
    if mb <= 4.1:
        return "TC27x class (~4 MiB PFLASH)"
    if mb <= 8.1:
        return "TC29x / TC3xx class (~8 MiB PFLASH) — MG1 (e.g. Urus / cross-brand)"
    return f"large TriCore (~{mb:.0f} MiB PFLASH)"


@dataclass
class TriCoreImage:
    ihex: IHexImage
    source: str = ""

    @classmethod
    def load(cls, path, base: int = 0x80000000) -> "TriCoreImage":
        """Load a ``.hex`` (addresses embedded) or raw ``.bin`` (placed at
        ``base``, default the PFLASH start)."""
        p = Path(path)
        if p.suffix.lower() in (".hex", ".ihex", ".h86"):
            return cls(ihex=parse_ihex(p), source=str(p))
        data = p.read_bytes()
        img = IHexImage(segments=[(base, bytearray(data))])
        return cls(ihex=img, source=str(p))

    @property
    def pflash_bytes(self) -> int:
        return sum(len(d) for a, d in self.ihex.segments
                   if "PFLASH" in classify_address(a))

    def region_summary(self) -> List[Tuple[str, int, int, int]]:
        """(region name, start, end, byte count) per contiguous segment."""
        out = []
        for a, d in self.ihex.segments:
            out.append((classify_address(a), a, a + len(d), len(d)))
        return out

    def read(self, address: int, length: int) -> Optional[bytes]:
        return self.ihex.read(address, length)


# ── optional Capstone TriCore disassembly ─────────────────────────────────────

def has_capstone_tricore() -> bool:
    try:
        import capstone
        return hasattr(capstone, "CS_ARCH_TRICORE")
    except Exception:
        return False


# TriCore ISA versions: MED17.1 (TC1797) is 1.3.1; MG1 (TC29x/TC3xx) is 1.6.x.
ISA_CHOICES = ("110", "120", "130", "131", "160", "161", "162")


def _mode(capstone, isa: str = "162"):
    m = getattr(capstone, "CS_MODE_TRICORE_" + isa, None)
    if m is not None:
        return m
    for name in ("CS_MODE_TRICORE_162", "CS_MODE_TRICORE_131",
                 "CS_MODE_TRICORE_110"):           # fall back to any available
        m = getattr(capstone, name, None)
        if m is not None:
            return m
    return 0


def disassemble(data: bytes, offset: int = 0, count: int = 32,
                addr: Optional[int] = None, isa: str = "162") -> List[str]:
    """Disassemble ``count`` TriCore instructions from ``data`` at ``offset``
    using Capstone. ``addr`` is the display address (default ``offset``); ``isa``
    is the TriCore version ("162" for AURIX/MG1, "131" for TC1797/MED17.1).

    Raises :class:`RuntimeError` with a hint if Capstone lacks TriCore support.
    """
    try:
        import capstone
    except Exception as exc:                           # pragma: no cover
        raise RuntimeError("disassembly needs Capstone: "
                           "pip install lambotool[analyze]") from exc
    if not hasattr(capstone, "CS_ARCH_TRICORE"):
        raise RuntimeError("this Capstone build has no TriCore support "
                           "(needs capstone >= 5.0)")
    md = capstone.Cs(capstone.CS_ARCH_TRICORE, _mode(capstone, isa))
    base = offset if addr is None else addr
    end = offset + count * 4                            # TriCore is 2/4-byte; cap window
    lines: List[str] = []
    n = 0
    for insn in md.disasm(bytes(data[offset:end]), base):
        lines.append("0x%08X:  %-8s %s" % (insn.address, insn.mnemonic, insn.op_str))
        n += 1
        if n >= count:
            break
    return lines
