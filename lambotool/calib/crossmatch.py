"""
lambotool.calib.crossmatch
=========================
Cross-match map-finder candidates (or any discovered map defs) against an
authoritative **A2L/DAMOS** by ADDRESS — the one hard fact both share. A
discovered map whose data address matches an A2L characteristic is *confirmed*:
it adopts the A2L's real name, scaling and unit, turning a structural heuristic
into a named map. Addresses that match nothing stay heuristic.

LamboTool's primary target (the Aventador / Marelli ``470909049``) has no A2L, so
this is for the Bosch platforms (MED9 / MG1 / MED17) where a DAMOS exists. Use
``base`` to line up address spaces — e.g. an A2L's ``0x80000000`` TriCore
addresses against a dump read at file offsets.
"""

from __future__ import annotations

import bisect
from dataclasses import dataclass
from typing import List, Tuple

from .mapdef import MapDef, MapSet


@dataclass
class Match:
    discovered: MapDef
    reference: MapDef
    delta: int                 # discovered.address - (reference.address - base)

    @property
    def exact(self) -> bool:
        return self.delta == 0


def cross_match(discovered: List[MapDef], reference: List[MapDef], *,
                base: int = 0, tol: int = 0) -> Tuple[List[Match], List[MapDef]]:
    """Match each discovered map to a reference (A2L) map by address. ``base`` is
    subtracted from reference addresses first (to line up address spaces); ``tol``
    allows a nearest match within that many bytes. Returns ``(matches, unmatched)``.
    """
    ref_by_addr = sorted((r.address - base, r) for r in reference)
    addrs = [a for a, _ in ref_by_addr]
    exact = {}
    for a, r in ref_by_addr:
        exact.setdefault(a, r)              # first def wins on a duplicate address
    matched: List[Match] = []
    unmatched: List[MapDef] = []
    for d in discovered:
        r = exact.get(d.address)
        delta = 0
        if r is None and tol > 0 and addrs:
            i = bisect.bisect_left(addrs, d.address)
            best = None
            for j in (i - 1, i):
                if 0 <= j < len(addrs):
                    off = addrs[j] - d.address
                    if abs(off) <= tol and (best is None or abs(off) < abs(best[0])):
                        best = (off, ref_by_addr[j][1])
            if best is not None:
                r, delta = best[1], -best[0]
        if r is not None:
            matched.append(Match(d, r, delta))
        else:
            unmatched.append(d)
    return matched, unmatched


def confirm_maps(found: MapSet, reference: MapSet, *, base: int = 0, tol: int = 0,
                 keep_unmatched: bool = True) -> Tuple[MapSet, int, int]:
    """Replace each matched finder candidate with the A2L def it confirms (real
    name / scaling / unit / axes, at the finder's address, keeping the finder's
    score). Unmatched structural candidates are kept when ``keep_unmatched``.
    Returns ``(mapset, matched_count, total)``."""
    matched, unmatched = cross_match(found.maps, reference.maps, base=base, tol=tol)
    out = MapSet(base_pn=found.base_pn, asw_id=found.asw_id,
                 image_size=found.image_size,
                 note=f"{len(matched)} of {len(found.maps)} finder candidate(s) "
                      f"confirmed against A2L ({reference.base_pn or 'ref'})")
    for mt in matched:
        a = mt.reference
        note = "A2L-confirmed" if mt.exact else f"A2L-confirmed (±{abs(mt.delta)} B)"
        out.maps.append(MapDef(
            name=a.name, address=mt.discovered.address, kind=a.kind, dtype=a.dtype,
            rows=a.rows, cols=a.cols, x_axis=a.x_axis, y_axis=a.y_axis,
            factor=a.factor, offset=a.offset, unit=a.unit, endian=a.endian,
            source="a2l", score=mt.discovered.score, note=note))
    if keep_unmatched:
        out.maps.extend(unmatched)
    return out, len(matched), len(found.maps)
