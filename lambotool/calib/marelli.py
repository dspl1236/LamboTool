"""
lambotool.calib.marelli
=======================
Characterise the Lamborghini V12 engine ECU (``470909049``) from a real image —
the "Marelli / Campi" platform — and extract what the image *actually* proves.

Honest supplier grounding
--------------------------
The supplier attribution — **Magneti Marelli**, Campi Bisenzio plant — comes
from external ECU databases, which list ``470909049`` under manufacturer
"Campi". **It is not written in the firmware:** no "Marelli", "Campi" or
"Magneti" string appears anywhere in the image. What the image *does* carry, and
what distinguishes this ECU family, is:

* a consistent **ASW software-module scheme** — identifiers of the form
  ``MPCH7Fx<fn><ver>`` (e.g. ``MPCH7FxBC320``, ``MPCH7FxFE323``), a fixed
  ``MPCH7Fx`` prefix, a two-character function code, and a three-digit version;
* an e200z6 **boot header + copy table** and a reflected **zlib CRC-32** table
  in the code bank;
* the **absence** of any Bosch ERCOSEK marker (which a Bosch MED9/MED17 would
  carry).

So this module reports the module scheme and structure as *in-image facts* and
the supplier name as an *external attribution* — it never claims the bytes prove
the supplier. The calibration bank itself is dense structured data (inline
breakpoint axes and maps straight after the ASCII identity label); there is **no
map directory** to walk — map identification is structural + differential
(:mod:`lambotool.calib.corroborate`).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import List

from .header import asw_id, parse_header
from .image import EngineImage

# MPCH7Fx<2-char function><3-digit version>, e.g. MPCH7FxBC320. The 'x' is literal
# (part of the fixed prefix); the function code is uppercase-alnum.
MODULE_ID_RE = re.compile(rb"MPCH7Fx[A-Z0-9]{2}[0-9]{3}")

CRC_POLY = 0x04C11DB7          # reflected CRC-32 (zlib convention) in the code bank
ERCOSEK_MAGIC = 0xAFFE0815     # Bosch ERCOSEK sync word — absent on Campi

SUPPLIER_NOTE = (
    "Supplier (Magneti Marelli, Campi Bisenzio) is an EXTERNAL attribution from "
    "ECU databases, not proven by the image: no 'Marelli'/'Campi' string is "
    "present. In-image evidence is the MPCH7Fx ASW module scheme, an e200z6 boot "
    "header + zlib CRC-32 table, and no Bosch ERCOSEK marker."
)


def module_ids(data: bytes) -> List[str]:
    """The ASW software-module identifiers (``MPCH7Fx<fn><ver>``) present in the
    image, de-duplicated and sorted. These name the function modules a build
    contains and are the strongest *in-image* fingerprint of the Campi software
    (the supplier name itself is not written in the image)."""
    return sorted({m.group().decode("latin1") for m in MODULE_ID_RE.finditer(data)})


@dataclass
class CampiProfile:
    """What a ``470909049`` image actually tells us about itself."""
    asw_id: str
    build_label: str
    module_ids: List[str] = field(default_factory=list)
    boot_header: bool = False
    crc_zlib_table: bool = False
    ercosek: bool = False
    cal_base: int = 0
    supplier_note: str = SUPPLIER_NOTE

    @property
    def function_codes(self) -> List[str]:
        """The two-character function codes of the module ids (e.g. BC, FE)."""
        return sorted({mid[7:9] for mid in self.module_ids if len(mid) >= 9})


def characterize(image: EngineImage) -> CampiProfile:
    """Build a :class:`CampiProfile` from a loaded engine image. In-image facts
    only; the supplier name stays an explicit external attribution."""
    data = image.data
    header = parse_header(data, image.cal_base)
    prof = CampiProfile(
        asw_id=asw_id(data, image.cal_base) or header.asw_id,
        build_label=header.label,
        module_ids=module_ids(data),
        cal_base=image.cal_base,
    )
    try:
        import struct

        from .analyzer import find_crc_tables
        from .bootheader import parse_boot_header
        h = parse_boot_header(data)
        prof.boot_header = bool(h and h.cal_pointer == image.cal_base)
        prof.crc_zlib_table = any(t.poly == CRC_POLY and t.reflect
                                  for t in find_crc_tables(data))
        prof.ercosek = (struct.pack(">I", ERCOSEK_MAGIC) in data
                        or struct.pack("<I", ERCOSEK_MAGIC) in data)
    except Exception:
        pass
    return prof
