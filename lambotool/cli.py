"""
lambotool command-line interface.

Usage::

    lambotool identify <file.sgo>
    lambotool extract  <file.sgo> [--out <image.bin>]
    lambotool catalog  <dir> [<dir> ...] [--json <out.json>] [--md <out.md>]
    lambotool classify <part-number>

All commands are offline and read-only. Firmware paths are passed as arguments;
nothing is written except the image / catalog files you name.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__


def _fmt_size(n: int) -> str:
    if n and n % (1024 * 1024) == 0:
        return f"{n // (1024 * 1024)} MiB"
    if n and n % 1024 == 0:
        return f"{n // 1024} KiB"
    return f"{n} B"


# ── commands ────────────────────────────────────────────────────────────────

def cmd_identify(args) -> int:
    from .identify import identify_sgo
    try:
        info = identify_sgo(args.file, read_payloads=not args.fast)
    except Exception as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1
    pn = info.part_number
    print(f"File:         {info.filename}")
    print(f"Size:         {info.file_size:,} bytes")
    print(f"IDENT name:   {info.ident_name!r}")
    print(f"Version:      {info.version!r}")
    print(f"Part number:  {info.full_pn or '(non-standard)'}  [{info.pn_source}]")
    if pn is not None:
        print(f"Base PN:      {pn.base}")
        print(f"Platform:     {pn.platform}")
        print(f"Vendor class: {pn.vendor_class}")
        print(f"Module class: {pn.module_class}")
    print(f"Engine ECU:   {'yes' if info.is_engine else 'no'}")
    print(f"Device size:  {_fmt_size(info.device_size)} (0x{info.device_size:06X})")
    if info.mcu:
        print(f"MCU:          {info.mcu}")
    print(f"Blocks:       {info.block_count}")
    for b in info.blocks:
        print(f"  [{b.index}] @0x{b.address:06X}  {_fmt_size(b.size):>8s}  "
              f"fmt=0x{b.format:02X}  {b.role}")
    if info.build_labels:
        print(f"Build labels: {len(info.build_labels)}")
        for lab in info.build_labels:
            print(f"  {lab}")
    for note in info.notes:
        print(f"Note:         {note}")
    return 0


def cmd_extract(args) -> int:
    from .decode import extract
    try:
        result = extract(args.file)
    except Exception as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1
    out = Path(args.out) if args.out else Path(args.file).with_suffix(".bin")
    result.save(out)
    print(f"  {result.name!r} v{result.version!r}")
    print(f"  device: {_fmt_size(result.device_size)} (0x{result.device_size:06X})")
    print(f"  blocks: {len(result.blocks)}")
    for b in result.blocks:
        print(f"    [{b.index}] @0x{b.address:06X}  {_fmt_size(b.size):>8s}  fmt=0x{b.format:02X}")
    print(f"  saved:  {out}  ({len(result.image):,} bytes)")
    return 0


def cmd_catalog(args) -> int:
    from .catalog import build_catalog
    from .report import render_markdown

    roots = [Path(r) for r in args.dirs]
    missing = [r for r in roots if not r.is_dir()]
    if missing:
        for r in missing:
            print(f"ERROR: not a directory: {r}", file=sys.stderr)
        return 1

    def progress(done, total, path):
        if not args.quiet:
            print(f"\r  scanning {done}/{total} … {path.name[:40]:<40s}",
                  end="", file=sys.stderr, flush=True)

    cat = build_catalog(roots, progress=progress)
    if not args.quiet:
        print("", file=sys.stderr)

    if args.json:
        Path(args.json).write_text(json.dumps(cat.to_dict(), indent=2), encoding="utf-8")
        print(f"  wrote JSON:     {args.json}")
    if args.md:
        Path(args.md).write_text(render_markdown(cat), encoding="utf-8")
        print(f"  wrote Markdown: {args.md}")

    # Always print a summary to stdout.
    s = cat.to_dict()["summary"]
    print(f"\nScanned {s['sgo_files_scanned']} SGO files -> "
          f"{s['distinct_variants']} distinct variants across "
          f"{s['base_part_numbers']} base part numbers:")
    print(f"  engine (909):         {s['engine_base_pns']} base PN(s)")
    print(f"  Lamborghini-specific: {s['lamborghini_base_pns']} base PN(s)")
    print(f"  non-standard SGO:     {s['nonstandard_sgo']}")
    print(f"  invalid / non-SGO:    {s['invalid_or_non_sgo']}")
    print(f"  FRF (not decoded):    {s['frf_total']} "
          f"({s['frf_attributed_to_lamborghini']} Lamborghini, "
          f"{s['frf_other_vag']} other VAG/VW, {s['frf_unparsed']} unparsed)")
    for g in cat.engine_groups:
        print(f"\nEngine {g.base_pn} ({g.platform}): {g.variant_count} variants, "
              f"MCU {g.mcu or '?'}, device {_fmt_size(g.device_size)}, "
              f"{len(g.build_labels)} build labels")
    return 0


def cmd_classify(args) -> int:
    from .partnum import parse_part_number
    pn = parse_part_number(args.pn)
    if pn is None:
        print(f"'{args.pn}' is not a standard VAG/Lamborghini part number")
        return 1
    print(f"Part number:  {pn.full}")
    print(f"Base PN:      {pn.base}")
    print(f"Prefix:       {pn.prefix}  -> {pn.platform}")
    print(f"Group:        {pn.group}  -> {pn.module_class}")
    print(f"Sub-group:    {pn.sub}")
    print(f"Revision:     {pn.suffix or '(none)'}")
    print(f"Vendor class: {pn.vendor_class}")
    print(f"Engine ECU:   {'yes' if pn.is_engine else 'no'}")
    return 0


# ── entry point ───────────────────────────────────────────────────────────────

def main() -> int:
    # Windows consoles default to cp1252 and would crash on any non-latin-1
    # output; be defensive so the CLI never dies on an encoding error.
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass

    p = argparse.ArgumentParser(
        prog="lambotool",
        description=f"lambotool v{__version__} - Lamborghini ECU flashdaten reader + catalog",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = p.add_subparsers(dest="command", metavar="command")

    s = sub.add_parser("identify", help="Identify and classify one SGO container")
    s.add_argument("file")
    s.add_argument("--fast", action="store_true",
                   help="structure only; skip payload scan for labels/MCU")

    s = sub.add_parser("extract", help="Decode an SGO to a device-accurate .bin image")
    s.add_argument("file")
    s.add_argument("--out", "-o", help="output image path (default: <file>.bin)")

    s = sub.add_parser("catalog", help="Catalog every Lamborghini ECU across directories")
    s.add_argument("dirs", nargs="+", metavar="dir")
    s.add_argument("--json", help="write catalog JSON to this path")
    s.add_argument("--md", help="write catalog Markdown to this path")
    s.add_argument("--quiet", action="store_true", help="no scan progress on stderr")

    s = sub.add_parser("classify", help="Classify a bare part number (no file needed)")
    s.add_argument("pn")

    args = p.parse_args()
    if not args.command:
        p.print_help()
        return 0

    return {
        "identify": cmd_identify,
        "extract": cmd_extract,
        "catalog": cmd_catalog,
        "classify": cmd_classify,
    }[args.command](args)


if __name__ == "__main__":
    sys.exit(main())
