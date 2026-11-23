"""
lambotool/report.py
===================
Render a :class:`~lambotool.catalog.Catalog` as Markdown.
"""

from __future__ import annotations

from typing import List

from . import __version__
from .catalog import Catalog, PnGroup
from .knowledge import engine_ecu


def human_size(n: int) -> str:
    if n <= 0:
        return "0"
    if n % (1024 * 1024) == 0:
        return f"{n // (1024 * 1024)} MiB"
    if n % 1024 == 0:
        return f"{n // 1024} KiB"
    return f"{n} B"


def _engine_section(g: PnGroup) -> List[str]:
    out = [f"### {g.base_pn} — {g.platform}", ""]
    out.append(f"- **Module class:** {g.module_class}")
    out.append(f"- **Vendor class:** {g.vendor_class}")
    out.append(f"- **Functional group:** {g.group} "
               f"(Lamborghini files the engine ECU under 909; VAG standard is 906)")
    if g.frf_only:
        out.append("- **Status:** shipped only as FRF (newer container); "
                   "catalogued by part number, not decoded in Phase 1")
    if g.mcu:
        out.append(f"- **MCU:** {g.mcu}")
    known = engine_ecu(g.base_pn)
    if known and known.get("flash_geometry"):
        out.append(f"- **Flash geometry:** {known['flash_geometry']}")
    if g.device_size:
        out.append(f"- **Device size:** {human_size(g.device_size)} "
                   f"(0x{g.device_size:06X})")
    out.append(f"- **Variants:** {g.variant_count}")
    suf, vers = g.suffixes, g.versions
    if suf:
        suf_disp = (", ".join(repr(s) for s in suf) if len(suf) <= 24
                    else f"{len(suf)} distinct ({suf[0]!r} … {suf[-1]!r})")
        out.append(f"- **Revision suffixes:** {suf_disp}")
    if vers:
        vers_disp = (", ".join(vers) if len(vers) <= 24
                     else f"{len(vers)} distinct ({vers[0]} … {vers[-1]})")
        out.append(f"- **Versions:** {vers_disp}")
    if g.frf_count:
        out.append(f"- **FRF containers (newer format, not decoded):** {g.frf_count}")
    if g.structure:
        out.append("")
        out.append("| block | address | size | role |")
        out.append("|------:|:--------|:-----|:-----|")
        for b in g.structure:
            out.append(f"| {b['index']} | 0x{b['address']:06X} | "
                       f"{human_size(b['size'])} | {b['role']} |")
    if known and known.get("evidence"):
        out.append("")
        out.append(f"- **CPU evidence:** {known['evidence']}")
    labels = g.build_labels
    if labels:
        out.append("")
        out.append(f"**Build labels ({len(labels)}):**")
        out.append("")
        for lab in labels:
            out.append(f"- `{lab}`")
    out.append("")
    return out


def render_markdown(cat: Catalog) -> str:
    out: List[str] = []
    out.append("# Lamborghini ECU Flashdaten Catalog")
    out.append("")
    out.append(f"_Generated {cat.generated} by lambotool v{__version__}._")
    out.append("")
    out.append("**Sources:**")
    out.append("")
    for r in cat.roots:
        out.append(f"- `{r}`")
    out.append("")

    out.append("## Summary")
    out.append("")
    out.append(f"- **Base part numbers:** {len(cat.groups)}")
    out.append(f"- **SGO files scanned:** {cat.sgo_files_scanned} "
               f"(both sets; cross-set duplicates collapsed)")
    out.append(f"- **Distinct SGO variants:** {cat.distinct_variants}")
    out.append(f"- **Engine base PNs (group 909):** {len(cat.engine_groups)}")
    out.append(f"- **Lamborghini-specific base PNs (470/4ML):** {len(cat.lambo_groups)}")
    out.append(f"- **Non-standard SGO containers:** {len(cat.nonstandard)}")
    out.append(f"- **Invalid / non-SGO files:** {len(cat.invalid)}")
    if cat.frf_total:
        out.append(f"- **FRF containers (newer format, not decoded in Phase 1):** "
                   f"{cat.frf_total} — {cat.frf_attributed} Lamborghini, "
                   f"{cat.frf_other} other VAG/VW, {cat.frf_unparsed} unparsed")
    out.append("")

    # Engine section (rich detail).
    engines = cat.engine_groups
    if engines:
        out.append("## Engine ECUs (group 909)")
        out.append("")
        for g in engines:
            out.extend(_engine_section(g))

    # Everything else, as a table grouped by vendor class.
    others = [g for g in cat.groups if not g.is_engine]
    if others:
        out.append("## Other control units")
        out.append("")
        out.append("| Base PN | Platform | Module class | Vendor | Variants | FRF | Versions |")
        out.append("|:--------|:---------|:-------------|:-------|---------:|----:|:---------|")
        for g in others:
            vers = g.versions
            vstr = f"{len(vers)}" if len(vers) > 4 else ", ".join(vers)
            out.append(
                f"| `{g.base_pn}` | {g.platform} | {g.module_class} | "
                f"{g.vendor_class} | {g.variant_count} | {g.frf_count or ''} | {vstr} |"
            )
        out.append("")

    if cat.nonstandard:
        out.append("## Non-standard containers")
        out.append("")
        out.append("Valid SGO files whose name/IDENT is not a standard VAG part number:")
        out.append("")
        out.append("| File | Set | IDENT name | Version | Blocks | Device |")
        out.append("|:-----|:----|:-----------|:--------|-------:|:-------|")
        for n in cat.nonstandard:
            out.append(
                f"| `{n['filename']}` | {n['set']} | `{n['ident_name']}` | "
                f"{n['version']} | {n['block_count']} | {human_size(n['device_size'])} |"
            )
        out.append("")

    if cat.invalid:
        out.append("## Invalid / non-SGO files")
        out.append("")
        for n in cat.invalid:
            out.append(f"- `{n['filename']}` ({n['set']}): {n['reason']}")
        out.append("")

    if cat.frf_total:
        out.append("## FRF containers (newer format — not decoded in Phase 1)")
        out.append("")
        out.append(f"The 2020 set bundles {cat.frf_total} `*.frf` containers. These use the "
                   "newer ODIS FRF format (a different container than SGO) and are "
                   "catalogued by file name only; decoding them is a later phase.")
        out.append("")
        out.append(f"- **Attributed to Lamborghini base PNs (470/4ML):** {cat.frf_attributed} "
                   "(folded into the groups above)")
        out.append(f"- **Other VAG/VW modules (not Lamborghini):** {cat.frf_other}")
        out.append(f"- **Unparsed file names:** {cat.frf_unparsed}")
        if cat.frf_other_by_prefix:
            out.append("")
            out.append("Non-Lamborghini FRF by platform prefix:")
            out.append("")
            tops = sorted(cat.frf_other_by_prefix.items(), key=lambda kv: -kv[1])
            out.append("| Prefix | Count |")
            out.append("|:-------|------:|")
            for pfx, n in tops:
                out.append(f"| `{pfx}` | {n} |")
        out.append("")

    return "\n".join(out)
