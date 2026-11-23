"""
lambotool/catalog.py
===================
Catalog every Lamborghini ECU across one or more flashdaten directories.

Walks each root for ``*.sgo`` containers, classifies them by part number
(:mod:`lambotool.partnum`), aggregates by base part number, and for engine
images (group 909) pulls the block structure, MCU marker and embedded build
labels.  Emits both JSON and Markdown.

``*.frf`` containers (the newer ODIS format) are *counted* by file name for
completeness but not decoded — that is a later phase.
"""

from __future__ import annotations

import datetime as _dt
import json
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from .decode import find_build_labels, has_mpc_marker
from .identify import EcuInfo, identify_scan
from .knowledge import engine_ecu
from .partnum import PartNumber, parse_part_number
from .sgo import ScanBlock, SgoScan, is_sgo_file, scan_sgo


def _frf_pn(stem: str):
    """Parse the part number from an FRF file stem, e.g. ``FL_470909554A__0130``."""
    pn = parse_part_number(stem)
    if pn is None and stem.upper().startswith("FL_"):
        pn = parse_part_number(stem[3:])
    return pn


def _set_label(path: Path) -> str:
    """A short label for which corpus set a file came from."""
    s = str(path)
    for year in ("2018", "2019", "2020", "2021", "2022", "2023", "2024", "2025"):
        if year in s:
            return year
    return path.name


@dataclass
class Variant:
    """One distinct (part number + version) flashdaten file."""

    full_pn: str
    version: str
    filename: str
    file_size: int
    block_count: int
    device_size: int
    sets: List[str] = field(default_factory=list)
    labels: List[str] = field(default_factory=list)


@dataclass
class PnGroup:
    """All variants sharing a 9-char base part number."""

    base_pn: str
    prefix: str
    platform: str
    vendor_class: str
    group: str
    module_class: str
    is_engine: bool
    variants: Dict[str, Variant] = field(default_factory=dict)  # key: full_pn|version
    frf_count: int = 0
    frf_only: bool = False   # seen only as FRF (no SGO decoded in Phase 1)
    mcu: Optional[str] = None
    structure: Optional[List[dict]] = None  # engine block layout
    device_size: int = 0

    @property
    def variant_count(self) -> int:
        return len(self.variants)

    @property
    def suffixes(self) -> List[str]:
        return sorted({v.full_pn[len(self.base_pn):] for v in self.variants.values()})

    @property
    def versions(self) -> List[str]:
        return sorted({v.version for v in self.variants.values() if v.version})

    @property
    def build_labels(self) -> List[str]:
        out: List[str] = []
        for v in self.variants.values():
            for lab in v.labels:
                if lab not in out:
                    out.append(lab)
        return sorted(out)


@dataclass
class Catalog:
    roots: List[str]
    generated: str
    groups: List[PnGroup] = field(default_factory=list)
    nonstandard: List[dict] = field(default_factory=list)   # valid SGO, unparseable PN
    invalid: List[dict] = field(default_factory=list)        # not an SGO / parse error
    sgo_files_scanned: int = 0        # total *.sgo files encountered (incl. cross-set dups)
    # FRF (newer container; not decoded in Phase 1, catalogued by file name only):
    frf_total: int = 0
    frf_attributed: int = 0           # FRF matched to a Lamborghini base PN
    frf_other: int = 0                # parseable but non-Lamborghini (shared VAG / VW)
    frf_unparsed: int = 0             # file name not a recognisable PN
    frf_other_by_prefix: Dict[str, int] = field(default_factory=dict)

    # ── aggregate stats ──────────────────────────────────────────────────
    @property
    def distinct_variants(self) -> int:
        return sum(g.variant_count for g in self.groups)

    @property
    def sgo_total(self) -> int:
        return self.distinct_variants + len(self.nonstandard)

    @property
    def engine_groups(self) -> List[PnGroup]:
        return [g for g in self.groups if g.is_engine]

    @property
    def lambo_groups(self) -> List[PnGroup]:
        return [g for g in self.groups if g.vendor_class == "Lamborghini"]

    def to_dict(self) -> dict:
        return {
            "generated": self.generated,
            "roots": self.roots,
            "summary": {
                "base_part_numbers": len(self.groups),
                "sgo_files_scanned": self.sgo_files_scanned,
                "distinct_variants": self.distinct_variants,
                "engine_base_pns": len(self.engine_groups),
                "lamborghini_base_pns": len(self.lambo_groups),
                "nonstandard_sgo": len(self.nonstandard),
                "invalid_or_non_sgo": len(self.invalid),
                "frf_total": self.frf_total,
                "frf_attributed_to_lamborghini": self.frf_attributed,
                "frf_other_vag": self.frf_other,
                "frf_unparsed": self.frf_unparsed,
                "frf_other_by_prefix": dict(sorted(self.frf_other_by_prefix.items(),
                                                   key=lambda kv: -kv[1])),
            },
            "groups": [self._group_dict(g) for g in self.groups],
            "nonstandard": self.nonstandard,
            "invalid": self.invalid,
        }

    @staticmethod
    def _group_dict(g: PnGroup) -> dict:
        d = {
            "base_pn": g.base_pn,
            "platform": g.platform,
            "vendor_class": g.vendor_class,
            "group": g.group,
            "module_class": g.module_class,
            "is_engine": g.is_engine,
            "variant_count": g.variant_count,
            "suffixes": g.suffixes,
            "versions": g.versions,
            "frf_count": g.frf_count,
            "frf_only": g.frf_only,
            "variants": [
                {
                    "full_pn": v.full_pn, "version": v.version, "filename": v.filename,
                    "file_size": v.file_size, "block_count": v.block_count,
                    "device_size": v.device_size, "sets": sorted(v.sets),
                    "labels": v.labels,
                }
                for v in sorted(g.variants.values(), key=lambda x: (x.full_pn, x.version))
            ],
        }
        if g.is_engine:
            detail = {
                "mcu": g.mcu,
                "device_size": g.device_size,
                "structure": g.structure,
                "build_labels": g.build_labels,
            }
            known = engine_ecu(g.base_pn)
            if known:
                detail.update({
                    "core": known.get("core"),
                    "mcu_class": known.get("mcu_class"),
                    "flash_geometry": known.get("flash_geometry"),
                    "evidence": known.get("evidence"),
                })
            d["engine_detail"] = detail
        return d


# ── engine helpers ───────────────────────────────────────────────────────────

def _engine_labels(scan: SgoScan) -> List[str]:
    """Read build labels from an engine SGO, cheapest block first (the cal block)."""
    for b in sorted(scan.blocks, key=lambda x: x.decomp):
        raw = scan.read_block_payload(b)
        labels = find_build_labels(raw)
        if labels:
            return labels
    return []


def _engine_structure(scan: SgoScan) -> Tuple[List[dict], Optional[str], int]:
    """Full block layout + MCU for a representative engine image."""
    info = identify_scan(scan, read_payloads=True)
    structure = [
        {"index": b.index, "address": b.address, "size": b.size, "role": b.role}
        for b in info.blocks
    ]
    return structure, info.mcu, info.device_size


# ── build ─────────────────────────────────────────────────────────────────────

def build_catalog(roots: List[Path], progress=None) -> Catalog:
    """Scan every ``*.sgo`` under each root and build an aggregated catalog.

    ``progress`` is an optional callable ``(done, total, path)`` for reporting.
    """
    roots = [Path(r) for r in roots]
    cat = Catalog(roots=[str(r) for r in roots],
                  generated=_dt.date.today().isoformat())
    groups: Dict[str, PnGroup] = {}

    # Gather files first so progress has a total.
    sgo_files: List[Path] = []
    frf_files: List[Path] = []
    for root in roots:
        sgo_files.extend(sorted(root.rglob("*.sgo")))
        frf_files.extend(sorted(root.rglob("*.frf")))

    cat.sgo_files_scanned = len(sgo_files)
    total = len(sgo_files)
    for i, path in enumerate(sgo_files):
        if progress:
            progress(i + 1, total, path)
        try:
            scan = scan_sgo(path)
        except Exception as e:  # not an SGO / truncated / unsupported
            reason = str(e) if is_sgo_file(path) else "not an SGML Object File"
            cat.invalid.append({"filename": path.name, "set": _set_label(path),
                                "reason": reason})
            continue

        pn = parse_part_number(path.stem) or parse_part_number(Path(scan.name).stem)
        device_size = max((b.address + b.decomp for b in scan.blocks), default=0)

        if pn is None:
            cat.nonstandard.append({
                "filename": path.name, "set": _set_label(path),
                "ident_name": scan.name, "version": scan.version,
                "block_count": len(scan.blocks), "device_size": device_size,
            })
            continue

        g = groups.get(pn.base)
        if g is None:
            g = PnGroup(
                base_pn=pn.base, prefix=pn.prefix, platform=pn.platform,
                vendor_class=pn.vendor_class, group=pn.group,
                module_class=pn.module_class, is_engine=pn.is_engine,
            )
            groups[pn.base] = g

        vkey = f"{pn.full}|{scan.version}"
        v = g.variants.get(vkey)
        if v is None:
            labels: List[str] = []
            if pn.is_engine:
                try:
                    labels = _engine_labels(scan)
                except Exception:
                    labels = []
            v = Variant(
                full_pn=pn.full, version=scan.version, filename=path.name,
                file_size=scan.size, block_count=len(scan.blocks),
                device_size=device_size, labels=labels,
            )
            g.variants[vkey] = v
        label = _set_label(path)
        if label not in v.sets:
            v.sets.append(label)

        # Engine group: capture structure + MCU once from a representative file.
        if pn.is_engine and g.structure is None:
            try:
                g.structure, g.mcu, g.device_size = _engine_structure(scan)
            except Exception:
                pass

    # Catalog FRF containers by file name only (the newer container is not
    # decoded in Phase 1). Attribute each to a Lamborghini base PN where it maps
    # to one; the Brand-L FRF pool also carries many non-Lamborghini VAG/VW
    # modules, which are aggregated rather than listed as Lamborghini ECUs.
    other_by_prefix: Counter = Counter()
    for path in frf_files:
        cat.frf_total += 1
        pn = _frf_pn(path.stem)
        if pn is None:
            cat.frf_unparsed += 1
            continue
        existing = groups.get(pn.base)
        if existing is not None:
            existing.frf_count += 1
            cat.frf_attributed += 1
        elif pn.vendor_class == "Lamborghini":
            # A Lamborghini module shipped only as FRF (not in the SGO set).
            g = PnGroup(
                base_pn=pn.base, prefix=pn.prefix, platform=pn.platform,
                vendor_class=pn.vendor_class, group=pn.group,
                module_class=pn.module_class, is_engine=pn.is_engine,
                frf_count=1, frf_only=True,
            )
            groups[pn.base] = g
            cat.frf_attributed += 1
        else:
            cat.frf_other += 1
            other_by_prefix[pn.prefix] += 1
    cat.frf_other_by_prefix = dict(other_by_prefix)

    cat.groups = sorted(
        groups.values(),
        key=lambda g: (not g.is_engine, g.vendor_class != "Lamborghini",
                       g.group, g.base_pn),
    )
    return cat
