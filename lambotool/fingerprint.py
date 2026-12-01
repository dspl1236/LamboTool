"""
lambotool.fingerprint
=====================
Platform fingerprinting across the Lamborghini ECU range: name an ECU's
**platform** (supplier + MCU family) from its flashdaten container structure and
— for the plain XOR-FF images LamboTool can decode — from in-image markers. This
is the unified toolkit's front door: one classifier that knows the whole range,
instead of per-model guesses.

Grounded platforms
------------------
* ``marelli_campi`` — **Magneti Marelli (Campi)**, the Lamborghini V12 engine ECU
  (Aventador ``470909049``; Murciélago-lineage supplier, Campi Bisenzio plant).
  MPC5554 e200z6 PowerPC, 2 MiB, plain XOR-FF container (``fmt 0x00``),
  ``code@0x40000`` + ``cal@0x1C0000`` (flash mapped at ``0x0``), reflected
  zlib CRC-32, no Bosch ERCOSEK, ``MPCH7Fx`` module identifiers.
* ``bosch_med9`` — **Bosch MED9.1.x** (Gallardo / Audi R8 Gen1 5.2 V10,
  ``420910552``). MPC5554 PowerPC, ~4.5 MiB, keyed container (``fmt 0x11``), code
  mapped at ``0x404000`` (the real ``0x400000`` virtual base).
* ``bosch_tricore`` / ``large_unmodelled`` — **Bosch TriCore class** (MED17 /
  MG1: Huracán, Urus, and the cross-brand MG1 fleet shared with Audi RS /
  Bentley / Porsche). Large device and/or high address map; LamboTool does not
  yet model the TriCore container, so these are reported at low confidence as a
  flag for future support, not a firm identification.

The classifier is deliberately confident only where there is ground truth
(Marelli/Campi engine and Bosch MED9), and honest everywhere else.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass
from typing import List, Tuple

ERCOSEK_MAGIC = 0xAFFE0815     # classic Bosch ERCOSEK sync word (absent on Campi)
MARELLI_MARKER = b"MPCH7F"     # module-id prefix seen in the Campi V12 ASW
CRC_POLY = 0x04C11DB7
ENGINE_GROUPS = frozenset({"906", "907", "909", "910"})  # VAG powertrain-ECU groups


@dataclass(frozen=True)
class PlatformMatch:
    """The classifier's verdict for one image."""
    platform: str                 # stable key, e.g. "marelli_campi"
    name: str                     # human-readable platform name
    mcu: str                      # MCU family
    confidence: str               # "high" | "medium" | "low"
    evidence: Tuple[str, ...] = ()
    notes: str = ""


@dataclass
class Features:
    """Observable features of a flashdaten image used for classification.

    Container-level fields come from the SGO descriptor table (always available);
    the decoded-marker fields are filled only for plain XOR-FF images LamboTool
    can reconstruct.
    """
    device_size: int
    block_formats: frozenset
    block_addrs: Tuple[int, ...]
    n_blocks: int
    is_engine_pn: bool = False
    pn_group: str = ""            # VAG functional group (e.g. "909" engine, "920" cluster)
    # decoded-only (meaningful when ``decoded`` is True):
    decoded: bool = False
    boot_header: bool = False
    crc_zlib_table: bool = False
    ercosek: bool = False
    marelli_marker: bool = False

    @property
    def plain(self) -> bool:
        """All blocks use the plain XOR-FF coding (fmt 0x00)."""
        return self.block_formats == frozenset({0})

    @property
    def keyed(self) -> bool:
        """At least one block uses a non-plain (keyed) coding."""
        return bool(self.block_formats) and self.block_formats != frozenset({0})

    @property
    def max_addr(self) -> int:
        return max(self.block_addrs) if self.block_addrs else 0

    def has_addr_in(self, lo: int, hi: int) -> bool:
        return any(lo <= a < hi for a in self.block_addrs)


def _mib(n: int) -> str:
    return f"{n / 0x100000:.2f} MiB"


def classify(f: Features) -> PlatformMatch:
    """Classify an image from its :class:`Features` (pure; no I/O)."""
    # 1) Magneti Marelli (Campi) — the Lamborghini V12 engine: plain XOR-FF,
    #    ~2 MiB, code bank at 0x40000 (flash mapped at 0x0).
    if f.plain and 0x180000 <= f.device_size <= 0x280000 and 0x40000 in f.block_addrs:
        ev: List[str] = ["plain XOR-FF container (fmt 0x00)",
                         f"device {_mib(f.device_size)}",
                         "code bank @0x40000 (flash mapped at 0x0)"]
        if 0x1C0000 in f.block_addrs:
            ev.append("calibration bank @0x1C0000")
        strong = (f.decoded and f.boot_header and f.crc_zlib_table
                  and f.marelli_marker and not f.ercosek)
        if f.decoded:
            if f.boot_header:
                ev.append("boot header + copy table present")
            if f.crc_zlib_table:
                ev.append("reflected CRC-32/0x04C11DB7 table (zlib convention)")
            if f.marelli_marker:
                ev.append("'MPCH7Fx' module identifiers")
            if not f.ercosek:
                ev.append("no Bosch ERCOSEK marker")
        return PlatformMatch(
            "marelli_campi", "Magneti Marelli (Campi) — Lamborghini V12 engine",
            "Freescale MPC5554 (e200z6 PowerPC, Book E)",
            "high" if strong else "medium", tuple(ev),
            "Aventador V12. The confidence is in the STRUCTURE (code@0x40000, "
            "MPCH7Fx module scheme, zlib CRC-32, no ERCOSEK); the SUPPLIER name "
            "(Magneti Marelli, Campi Bisenzio) is an external ECU-database "
            "attribution, not written in the image. See calib.marelli.")

    # 2) Bosch MED9.1.x — keyed container with the code bank mapped at 0x40xxxx
    #    (the real 0x400000 virtual base), PowerPC-sized device.
    if f.keyed and f.has_addr_in(0x400000, 0x500000):
        conf = "high" if 0x300000 <= f.device_size <= 0x500000 else "medium"
        return PlatformMatch(
            "bosch_med9", "Bosch MED9.1.x",
            "Freescale MPC5554 (e200z6 PowerPC, Book E)", conf,
            (f"keyed container (fmt {sorted(f.block_formats)})",
             "code block mapped at 0x40xxxx (0x400000 virtual base)",
             f"device {_mib(f.device_size)}"),
            "Gallardo / Audi R8 Gen1 5.2 V10 class.")

    # 3) Large / high-mapped image. If it is a powertrain-group part it is likely
    #    a Bosch TriCore engine (MED17 / MG1) — but the TriCore container is not
    #    modelled yet, so flag it rather than firmly identify. A large non-engine
    #    part (e.g. instrument cluster) is reported as such, not as TriCore.
    if f.device_size >= 0x600000 or f.max_addr >= 0x80000000:
        engine_like = f.is_engine_pn or f.pn_group in ENGINE_GROUPS
        if engine_like:
            return PlatformMatch(
                "bosch_tricore", "Bosch TriCore class (MED17 / MG1) — unconfirmed",
                "Infineon TriCore (AURIX) — inferred", "low",
                (f"device {_mib(f.device_size)} (large)",
                 f"powertrain group {f.pn_group or '?'}",
                 f"max block addr 0x{f.max_addr:X}"),
                "Huracán / Urus + cross-brand MG1. LamboTool does not model the "
                "TriCore container yet; MED17 vs MG1 needs a deeper parse.")
        return PlatformMatch(
            "large_module", f"Large non-engine module (group {f.pn_group or '?'})",
            "unknown", "low",
            (f"device {_mib(f.device_size)} (large)",
             f"functional group {f.pn_group or '?'} (not a powertrain group)"),
            "Large module (instrument cluster / display / nav class); platform "
            "not modelled here. Use `identify` for its module class.")

    # 4) Plain XOR-FF but not the V12 engine profile — Lamborghini-packaged, but
    #    not classified to a platform here.
    if f.plain:
        return PlatformMatch(
            "lambo_other", "Lamborghini-packaged ECU (not the V12 engine profile)",
            "unknown", "low",
            ("plain XOR-FF container (fmt 0x00)", f"device {_mib(f.device_size)}"),
            "Lamborghini's own flashdaten packaging (shared across its modules); "
            "structure does not match the Campi V12 engine.")

    # 5) Nothing matched.
    return PlatformMatch(
        "unknown", "Unknown platform", "unknown", "low",
        (f"block formats {sorted(f.block_formats)}", f"device 0x{f.device_size:X}"),
        "No classifier rule matched.")


def features_from_sgo(path) -> Features:
    """Extract :class:`Features` from an SGO flashdaten container, decoding the
    plain XOR-FF image (if it is one) to fill the marker fields."""
    from .identify import identify_sgo
    info = identify_sgo(path, read_payloads=False)
    fmts = frozenset(b.format for b in info.blocks)
    addrs = tuple(b.address for b in info.blocks)
    pn = getattr(info, "part_number", None)
    group = getattr(pn, "group", "") or ""
    if not group:
        base = (getattr(pn, "base", "") or getattr(info, "full_pn", "") or "")
        group = base[3:6] if len(base) >= 6 else ""
    feat = Features(device_size=info.device_size, block_formats=fmts,
                    block_addrs=addrs, n_blocks=len(info.blocks),
                    is_engine_pn=bool(getattr(info, "is_engine", False)),
                    pn_group=group)
    if feat.plain:
        try:
            from .calib.analyzer import find_crc_tables
            from .calib.bootheader import parse_boot_header
            from .calib.image import EngineImage
            data = EngineImage.load(path).data
            feat.decoded = True
            try:
                h = parse_boot_header(data)
                feat.boot_header = bool(h and h.cal_pointer == 0x1C0000)
            except Exception:
                feat.boot_header = False
            feat.crc_zlib_table = any(t.poly == CRC_POLY and t.reflect
                                      for t in find_crc_tables(data))
            feat.ercosek = (struct.pack(">I", ERCOSEK_MAGIC) in data
                            or struct.pack("<I", ERCOSEK_MAGIC) in data)
            feat.marelli_marker = MARELLI_MARKER in data
        except Exception:
            pass
    return feat


def fingerprint(path) -> PlatformMatch:
    """Classify the platform of one SGO flashdaten file."""
    return classify(features_from_sgo(path))
