"""
lambotool.calib.diffscan
=========================
Differential calibration-map discovery.

Calibration maps are the bytes that *change* between calibration variants that
share a software build (= share a cal layout). This module:

1. groups images by ASW build id (:func:`lambotool.calib.header.asw_id`),
2. diffs the calibration bank within each group (a byte is "varying" if any
   member of the group differs there),
3. unions the varying masks across groups, and
4. clusters varying bytes (merging small gaps) into candidate map regions.

The code bank and never-written (all-0xFF) cal bytes are excluded automatically.
No disassembly needed. Candidates are emitted as ``block`` regions (or
``scalar`` for 1-2 bytes); dimensioning them into real curves/maps is a later
phase (Funktionsrahmen labelling + code-bank pointer analysis).
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Sequence, Tuple

from lambotool.partnum import parse_part_number

from .header import asw_id, parse_header
from .image import EngineImage
from .mapdef import MapDef, MapSet, dtype_size


@dataclass
class DiffStats:
    groups: Dict[str, int]
    cal_base: int
    cal_end: int
    changed_bytes: int
    populated_bytes: int
    candidate_count: int


def _group(images: Sequence[EngineImage]) -> Dict[str, List[EngineImage]]:
    groups: Dict[str, List[EngineImage]] = defaultdict(list)
    for im in images:
        groups[asw_id(im.data, im.cal_base) or "?"].append(im)
    return dict(groups)


def _changed_into(mask: bytearray, members: List[EngineImage], base: int, end: int) -> None:
    """OR each group member's per-byte difference-from-member0 into ``mask``."""
    if len(members) < 2:
        return
    m0 = members[0].data
    rest = [m.data for m in members[1:]]
    for off in range(end - base):
        a = base + off
        if mask[off]:
            continue
        v = m0[a]
        for d in rest:
            if d[a] != v:
                mask[off] = 1
                break


def _cluster(mask: bytearray, base: int, gap: int, min_len: int) -> List[Tuple[int, int]]:
    out: List[Tuple[int, int]] = []
    length = len(mask)
    i = 0
    while i < length:
        if mask[i]:
            last = i
            run_gap = 0
            k = i
            while k < length:
                if mask[k]:
                    last = k
                    run_gap = 0
                else:
                    run_gap += 1
                    if run_gap > gap:
                        break
                k += 1
            if (last - i + 1) >= min_len:
                out.append((base + i, last - i + 1))
            i = k
        else:
            i += 1
    return out


def discover(images: Sequence[EngineImage], gap: int = 8, min_len: int = 2,
             dtype: str = "u16", skip_header: int = 0x200) -> Tuple[MapSet, DiffStats]:
    """Discover candidate calibration maps by cross-variant differencing.

    ``skip_header`` cal bytes at the start of the bank are ignored: they hold the
    per-variant identity label and the structural table, which vary as *text*,
    not as calibration.
    """
    # Only images that actually carry a cal bank, diffed over the range they all
    # share (variants are not all the same size).
    usable = [im for im in images if im.device_size > im.cal_base]
    if len(usable) < 2:
        raise ValueError("differential discovery needs at least 2 images with a cal bank")
    base = min(im.cal_base for im in usable)
    end = min(im.cal_end for im in usable)
    if end <= base:
        raise ValueError("images do not share a calibration range")
    groups = _group(usable)

    union = bytearray(end - base)
    for members in groups.values():
        _changed_into(union, members, base, end)
    for off in range(min(skip_header, len(union))):   # ignore the identity header
        union[off] = 0
    clusters = _cluster(union, base, gap, min_len)

    datas = [im.data for im in usable]
    populated = sum(1 for off in range(end - base)
                    if any(d[base + off] != 0xFF for d in datas))

    # Authoritative base PN comes from the filename (as in Phase 1); the glued
    # cal-header text is an unreliable fallback.
    pnf = parse_part_number(Path(usable[0].source).stem)
    if pnf is None:
        h0 = parse_header(usable[0].data, base)
        pnf = parse_part_number(h0.part_number) if h0.part_number else None
    ms = MapSet(
        base_pn=pnf.base if pnf else "",
        asw_id="(multiple)" if len(groups) > 1 else next(iter(groups), ""),
        image_size=min(im.device_size for im in usable),
        note=f"differential discovery over {len(usable)} images, "
             f"{len(groups)} ASW group(s)",
    )
    esz = dtype_size(dtype)
    for addr, ln in sorted(clusters):
        if ln <= 2:
            ms.maps.append(MapDef(
                name=f"cal_{addr:06X}", address=addr, kind="scalar",
                dtype=("u16" if ln >= 2 else "u8"), rows=1, cols=1,
                source="differential", note=f"varies across variants; {ln} B"))
        else:
            ms.maps.append(MapDef(
                name=f"cal_{addr:06X}", address=addr, kind="block",
                dtype=dtype, rows=1, cols=max(1, ln // esz),
                source="differential",
                note=f"varies across variants; raw {ln} B (dimensioning TBD)"))

    stats = DiffStats(groups={k: len(v) for k, v in groups.items()},
                      cal_base=base, cal_end=end, changed_bytes=sum(union),
                      populated_bytes=populated, candidate_count=len(ms.maps))
    return ms, stats
