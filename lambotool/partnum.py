"""
lambotool/partnum.py
====================
VAG / Lamborghini part-number parsing and ECU classification.

A VAG part number is ``PPP GGG SSS`` + optional revision suffix:

* ``PPP`` — 3-char **type/platform prefix** (``470`` Aventador, ``4ML`` Urus,
  ``8K0`` Audi B8 A4, ...); digits or alphanumerics.
* ``GGG`` — 3-digit **functional group** (the ETKA "Hauptgruppe"): ``909``
  engine, ``927`` transmission, ``920`` cluster, ...
* ``SSS`` — 3-digit **sub-group** (specific unit within the group).
* optional 1–2 letter **revision suffix** (``A``, ``AB``, ``AG`` ...).

Lamborghini is unusual: it files the **engine ECU under group 909**, where the
VAG standard is 906.  This module classifies by Lamborghini's own numbering.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional

# ── type / platform prefix → (description, vendor class) ─────────────────────
# vendor class is the headline split the catalog flags: a Lamborghini-specific
# unit vs a module shared from the wider Audi/VAG parts bin.
LAMBORGHINI = "Lamborghini"
SHARED = "Shared-Audi/VAG"

PLATFORMS = {
    "470": ("Lamborghini Aventador (LB834)", LAMBORGHINI),
    "4ML": ("Lamborghini Urus", LAMBORGHINI),
    # Shared from the Audi/VAG parts bin. Chassis notes are best-effort from the
    # well-known VAG prefix→platform convention; the vendor split is the point.
    "4T0": ("Shared VAG (Audi C7-era A6/A7 class)", SHARED),
    "4S0": ("Shared VAG (Audi R8 Type 4S / Huracán class)", SHARED),
    "4N0": ("Shared VAG (Audi C8 A6/A7 class)", SHARED),
    "4M0": ("Shared VAG (Audi Q7 4M class)", SHARED),
    "4M1": ("Shared VAG (Audi Q7 4M class)", SHARED),
    "4H0": ("Shared VAG (Audi D4 A8 class)", SHARED),
    "8K0": ("Shared VAG (Audi B8 A4 class)", SHARED),
    "8R0": ("Shared VAG (Audi 8R Q5 class)", SHARED),
    "8T0": ("Shared VAG (Audi 8T A5 class)", SHARED),
    "8F0": ("Shared VAG (Audi 8F A5 Cabriolet class)", SHARED),
    "01S": ("Shared VAG (01S transmission assembly)", SHARED),
    "V03": ("Shared / unattributed VAG platform", SHARED),
}

# ── functional group (middle 3 digits) → module class ────────────────────────
# Engine groups: Lamborghini uses 909 where VAG standard is 906.
ENGINE_GROUPS = frozenset({"906", "909", "910"})

GROUPS = {
    "614": "ABS / ESP brake control unit",
    "820": "HVAC / climate control unit",
    "906": "Engine control unit (ECU)",
    "907": "Electronic control unit (generic)",
    "909": "Engine control unit (ECU)",
    "910": "Engine control unit (ECU, ancillary)",
    "919": "Instrument / information display unit",
    "920": "Instrument cluster",
    "927": "Transmission control unit (TCU)",
    "953": "Steering column control module",
    "959": "Comfort control unit (door / seat / airbag)",
}

# A canonical PN: 3-char prefix, 3-digit group, 3-digit subgroup, 0–2 letter rev.
_PN_RE = re.compile(r"^(?P<prefix>[0-9A-Z]{3})(?P<group>[0-9]{3})(?P<sub>[0-9]{3})(?P<suffix>[A-Z]{0,2})$")


@dataclass(frozen=True)
class PartNumber:
    """A parsed VAG/Lamborghini part number."""

    raw: str
    prefix: str
    group: str
    sub: str
    suffix: str

    @property
    def base(self) -> str:
        """The 9-char base part number (prefix+group+sub), without revision suffix."""
        return f"{self.prefix}{self.group}{self.sub}"

    @property
    def full(self) -> str:
        """The part number including its revision suffix."""
        return f"{self.base}{self.suffix}"

    @property
    def is_engine(self) -> bool:
        return self.group in ENGINE_GROUPS

    @property
    def platform(self) -> str:
        return PLATFORMS.get(self.prefix, (f"Unknown platform ({self.prefix})", SHARED))[0]

    @property
    def vendor_class(self) -> str:
        return PLATFORMS.get(self.prefix, (None, SHARED))[1]

    @property
    def module_class(self) -> str:
        return GROUPS.get(self.group, f"Control unit (VAG group {self.group})")


def parse_part_number(text: str) -> Optional[PartNumber]:
    """Parse a VAG/Lamborghini part number from ``text``; ``None`` if non-standard.

    ``text`` may be a file stem like ``470909049AG__1501`` or a bare PN; the
    version tail after ``_`` / whitespace is stripped first.
    """
    if not text:
        return None
    token = re.split(r"[ _.]", text.strip(), maxsplit=1)[0].upper()
    m = _PN_RE.match(token)
    if not m:
        return None
    return PartNumber(
        raw=token, prefix=m.group("prefix"), group=m.group("group"),
        sub=m.group("sub"), suffix=m.group("suffix"),
    )
