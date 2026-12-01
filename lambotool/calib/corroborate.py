"""
lambotool.calib.corroborate
============================
Corroborated calibration-map identification — fuse the two **independent**
map-ID signals that an engine ECU without an A2L still gives you:

* **structural** (:mod:`lambotool.calib.mapfinder`) — axis-anchored shape found
  in one image: strictly-increasing breakpoint axes with a data grid after them;
* **differential** (:mod:`lambotool.calib.diffscan`) — the bytes that *change*
  between calibration variants of one software build, which are, by
  construction, calibration.

Neither alone is enough on the Lamborghini V12 (Marelli/Campi ``470909049``):
the structural finder reports hundreds of axis-shaped candidates, most of them
constant tables that are never tuned, and it misses calibration that is not laid
out as a classic axis+grid; the differential signal knows *where* calibration
lives but not its geometry. Cross-checking them is the identification:

* **confirmed** — a structural map whose data region also *varies* across
  variants (shape **and** real calibration change) → a genuine tunable map,
  dimensioned and named;
* **fixed** — a structural map that is constant across every variant → a shaped
  table that is present but not calibrated in this sample (reported, not tuned);
* **undimensioned** — varying bytes that fall in **no** structural map → real
  calibration the structural finder missed, surfaced as raw regions so nothing
  is lost.

This needs neither disassembly nor an A2L (both unavailable on this ECU — the
code reads every map through a base register plus a runtime index, so no map
address is ever materialised for a static code-pointer confirmation). It is the
grounded answer to "which of these candidates are real maps?" on the Aventador.

The mechanism is platform-agnostic; it simply requires several same-build
variants plus structural candidates, so it applies to any LamboTool platform.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional, Sequence, Tuple

from lambotool.partnum import parse_part_number

from .diffscan import cluster_runs, varying_mask
from .header import asw_id
from .image import EngineImage
from .mapdef import MapDef, MapSet, dtype_size
from .mapfinder import DEFAULT_MAX_AXIS, DEFAULT_MIN_AXIS, find_maps


@dataclass
class Corroboration:
    """Summary of a corroboration pass (all counts over the shared cal range)."""
    reference: str                      # image the structural pass ran on
    asw_groups: dict                    # ASW id -> variant count
    variants: int                       # images that contributed to the diff
    cal_base: int
    cal_end: int
    varying_bytes: int                  # cal bytes that change across variants
    structural_total: int               # structural candidates examined
    confirmed: int                      # structural + varies
    fixed: int                          # structural, constant across variants
    undimensioned_regions: int          # varying regions in no structural map
    undimensioned_bytes: int


def _label_skip(ref: EngineImage) -> int:
    """Header bytes to skip for the differential pass: just past the ASCII
    identity label (which varies as text), word-aligned. Falls back to a small
    fixed skip if no label run is found. Recovers early calibration that a fixed
    0x200 skip would drop."""
    import re
    window = ref.data[ref.cal_base:ref.cal_base + 0x200]
    m = re.match(rb"[\x20-\x7e]{8,}", window)
    return (((m.end() if m else 0) + 3) & ~3) or 0x10


def _pick_reference(images: Sequence[EngineImage]) -> EngineImage:
    """Pick a representative reference: a member of the most common ASW build, so
    the structural pass and the differential signal describe the same layout."""
    ids = [asw_id(im.data, im.cal_base) or "?" for im in images]
    modal, _ = Counter(ids).most_common(1)[0]
    for im, a in zip(images, ids):
        if a == modal:
            return im
    return images[0]


def _confidence(score: float, frac: float) -> float:
    """Combine structural quality (``score``) and differential strength
    (``frac`` = fraction of the map's bytes that vary) into one [0,1] number."""
    return round(min(1.0, 0.5 * score + 0.5 * frac), 3)


def corroborate(
    images: Sequence[EngineImage],
    *,
    data_dtype: str = "u16",
    min_axis: int = DEFAULT_MIN_AXIS,
    max_axis: int = DEFAULT_MAX_AXIS,
    reference: Optional[EngineImage] = None,
    gap: int = 8,
    min_len: int = 2,
    include_fixed: bool = False,
) -> Tuple[MapSet, Corroboration]:
    """Identify calibration maps by corroborating structural shape against
    cross-variant variation.

    Needs at least two images that share a calibration layout (same ASW build).
    Returns a :class:`MapSet` ordered best-first — confirmed maps (highest
    combined confidence first), then undimensioned varying regions, then (only
    with ``include_fixed``) the constant structural tables — plus a
    :class:`Corroboration` summary.
    """
    usable = [im for im in images if im.device_size > im.cal_base]
    if len(usable) < 2:
        raise ValueError("corroboration needs at least 2 images with a cal bank")
    ref = reference or _pick_reference(usable)

    mask, base, end, groups = varying_mask(usable, skip_header=_label_skip(ref))
    nvar = sum(mask)
    variants = sum(n for n in groups.values() if n >= 2)

    ms_struct, _axes = find_maps(ref, data_dtype=data_dtype, min_axis=min_axis,
                                 max_axis=max_axis)

    covered = bytearray(end - base)
    confirmed: List[Tuple[float, MapDef]] = []
    fixed: List[MapDef] = []
    for m in ms_struct.maps:
        lo, hi = m.address, m.address + m.raw_length
        idx = [a - base for a in range(lo, hi) if base <= a < end]
        for i in idx:
            covered[i] = 1
        hit = sum(mask[i] for i in idx)
        if idx and hit:
            frac = hit / len(idx)
            conf = _confidence(m.score, frac)
            m.source = "corroborated"
            m.note = (f"{m.note} | corroborated: varies {frac * 100:.0f}% across "
                      f"{variants} variants (confidence {conf:.2f})").lstrip(" |")
            confirmed.append((conf, m))
        else:
            m.note = (f"{m.note} | constant across {variants} variants "
                      "(fixed table)").lstrip(" |")
            fixed.append(m)

    # Varying bytes covered by no structural map -> calibration the finder missed.
    uncovered = bytearray(end - base)
    for i in range(len(mask)):
        if mask[i] and not covered[i]:
            uncovered[i] = 1
    undim_runs = cluster_runs(uncovered, base, gap, min_len)
    undim: List[MapDef] = []
    esz = dtype_size(data_dtype)
    for addr, ln in undim_runs:
        if ln <= 2:
            undim.append(MapDef(
                name=f"cal_{addr:06X}", address=addr, kind="scalar",
                dtype=("u16" if ln >= 2 else "u8"), rows=1, cols=1,
                source="differential",
                note=f"varies across {variants} variants; undimensioned {ln} B"))
        else:
            undim.append(MapDef(
                name=f"cal_{addr:06X}", address=addr, kind="block",
                dtype=data_dtype, rows=1, cols=max(1, ln // esz),
                source="differential",
                note=f"varies across {variants} variants; undimensioned {ln} B "
                     "(structural finder found no axis here)"))

    confirmed.sort(key=lambda t: (-t[0], -t[1].score, t[1].address))
    maps = [m for _conf, m in confirmed] + undim
    if include_fixed:
        maps += fixed

    summary = Corroboration(
        reference=ref.source, asw_groups=groups, variants=variants,
        cal_base=base, cal_end=end, varying_bytes=nvar,
        structural_total=len(ms_struct.maps), confirmed=len(confirmed),
        fixed=len(fixed), undimensioned_regions=len(undim),
        undimensioned_bytes=sum(uncovered))
    pnf = parse_part_number(Path(ref.source).stem)
    ms = MapSet(
        base_pn=pnf.base if pnf else ms_struct.base_pn,
        asw_id=asw_id(ref.data, ref.cal_base), image_size=ref.device_size,
        note=(f"corroborated map-ID over {len(usable)} images "
              f"({variants} in multi-variant groups): {len(confirmed)} confirmed, "
              f"{len(undim)} undimensioned, {len(fixed)} fixed of "
              f"{len(ms_struct.maps)} structural candidates"))
    ms.maps = maps
    return ms, summary
