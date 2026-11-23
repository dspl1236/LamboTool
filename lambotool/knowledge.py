"""
lambotool/knowledge.py
=====================
Established facts about specific Lamborghini ECUs, proven by reverse
engineering rather than inferred from a file. Keyed by 9-char base part number.

These are authoritative where present and override the cheap in-image byte
heuristics used by :mod:`lambotool.identify`.
"""

from __future__ import annotations

from typing import Optional, TypedDict


class EngineEcu(TypedDict, total=False):
    model: str
    mcu: str
    core: str
    mcu_class: str
    flash_geometry: str
    evidence: str


# ── engine ECUs ──────────────────────────────────────────────────────────────
ENGINE_ECUS: dict[str, EngineEcu] = {
    "470909049": {
        "model": "Lamborghini Aventador engine ECU",
        "mcu": "Freescale/NXP MPC5500-family PowerPC",
        "core": "e200z6",
        "mcu_class": "MPC5554 / MPC5567 class (2 MiB flash)",
        "flash_geometry": (
            "2 MiB device: code @0x40000 (~896 KB) + calibration @0x1c0000 "
            "(256 KB); boot/shadow below 0x40000 is the bootloader and is not "
            "present in the flashdaten (not reflashed)."
        ),
        "evidence": (
            "MPC5500 peripheral register footprint across the image — FlexCAN "
            "(0xFFFC), INTC (0xFFF4), SIU (0xC3F9), eMIOS (0xC3FA), DSPI "
            "(0xFFF9), eSCI (0xFFFB), XBAR/ECSM (0xFFF0) — far above the random "
            "baseline. No supplier/toolchain ASCII in the image: identified by "
            "register map, not strings. MPC5554-vs-5567 needs the PCB marking."
        ),
    },
}


def engine_ecu(base_pn: str) -> Optional[EngineEcu]:
    """Return the known engine-ECU facts for a base part number, if any."""
    return ENGINE_ECUS.get(base_pn)


def known_mcu(base_pn: str) -> Optional[str]:
    """A one-line MCU description for a known engine ECU, else ``None``."""
    e = ENGINE_ECUS.get(base_pn)
    if not e:
        return None
    extra = []
    if e.get("core"):
        extra.append(f"{e['core']} core")
    if e.get("mcu_class"):
        extra.append(e["mcu_class"])
    base = e.get("mcu", "")
    return f"{base} ({'; '.join(extra)})" if extra else base
