"""
lambotool.calib.header
======================
Parse the calibration-bank identity header at 0x1C0000.

Observed layout in the ``470909049`` flashdaten: an ASCII build label
(``L0<asw6>_<tokens>... DD-MM-YYYY HH:MM <seq><partnumber>``) followed by a
fixed binary structural table (constant across variants of one software build),
then the calibration maps.

``asw_id`` — the ``L0...`` token — identifies the software build and therefore
the calibration *layout*; it is the grouping key for differential map discovery
(variants of one ASW id share a layout, so only their cal *values* differ).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from lambotool.partnum import parse_part_number

_ASW_RE = re.compile(rb"L0[0-9A-Z]{6}")
_DATE_RE = re.compile(rb"[0-3][0-9]-[01][0-9]-[0-9]{4}")
_PN_RE = re.compile(rb"[0-9A-Z]{3}[0-9]{6}[A-Z]{0,2}")
_PRINTABLE = re.compile(rb"[\x20-\x7e]{4,}")

# Bosch/ERCOSEK structural sentinels (facts; used later for checksum location).
ERCOSEK_MAGIC = bytes.fromhex("5A5A5A5ACCCCCCCC")
AFFE_PLACEHOLDER = bytes.fromhex("AFFE0815")


@dataclass
class CalHeader:
    asw_id: str
    label: str
    tokens: List[str] = field(default_factory=list)
    build_date: Optional[str] = None
    part_number: Optional[str] = None


def asw_id(data: bytes, cal_base: int = 0x1C0000) -> str:
    """The ``L0...`` software-build id at the cal header (grouping key)."""
    m = _ASW_RE.search(data, cal_base, cal_base + 0x80)
    return m.group(0).decode("latin1") if m else ""


def parse_header(data: bytes, cal_base: int = 0x1C0000) -> CalHeader:
    """Parse the ASCII identity header at ``cal_base``.

    The ASW id, build date and part number are taken only from printable runs,
    never from the raw binary table that follows the label — so binary bytes
    cannot masquerade as a part number. The part number is often absent from the
    header text of a variant, in which case it is left ``None``.
    """
    window = data[cal_base:cal_base + 0x200]
    runs = [m.group() for m in _PRINTABLE.finditer(window)]
    label = runs[0].decode("latin1").strip() if runs else ""

    def _first(rx):
        for r in runs:
            m = rx.search(r)
            if m:
                return m.group(0).decode("latin1")
        return None

    asw = _first(_ASW_RE) or ""
    date = _first(_DATE_RE)
    # Take the part number only from a clean whitespace/':'-delimited token of the
    # label line. In many variants the time, sequence and PN are glued together
    # (e.g. "15:113905470909049CT"), so a substring scan would pick a spurious
    # 9-char PN; requiring a standalone token yields the real PN, or None.
    pn = None
    if runs:
        for tok in re.split(r"[\s:]+", runs[0].decode("latin1")):
            parsed = parse_part_number(tok)
            if parsed is not None:
                pn = parsed.full
                break
    tokens = [t for t in label.split("  ")[0].split("_") if t]
    return CalHeader(asw_id=asw, label=label, tokens=tokens,
                     build_date=date, part_number=pn)


def find_sentinels(data: bytes) -> Dict[str, List[int]]:
    """Locate ERCOSEK / AFFE structural markers anywhere in the image."""
    def offs(needle: bytes) -> List[int]:
        out: List[int] = []
        i = data.find(needle)
        while i >= 0:
            out.append(i)
            i = data.find(needle, i + 1)
        return out
    return {
        "ercosek_magic": offs(ERCOSEK_MAGIC),
        "affe_placeholder": offs(AFFE_PLACEHOLDER),
    }
