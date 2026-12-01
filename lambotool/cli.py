"""
lambotool command-line interface.

Usage::

    lambotool identify   <file.sgo>
    lambotool extract    <file.sgo> [--out <image.bin>]
    lambotool catalog    <dir> [<dir> ...] [--json <out.json>] [--md <out.md>]
    lambotool classify   <part-number>
    lambotool maps       <image> [--defs <maps.json>]
    lambotool diff       <path> [<path> ...] [--json <maps.json>]
    lambotool findmaps   <image> [--json <maps.json>] [--a2l <file.a2l>] [--data-dtype <t>]
    lambotool export-xdf <maps.json> [--out <out.xdf>] [--image <image>]
    lambotool checksum   <image> [--scan] [--algo <name>]
    lambotool analyze    <image> [--disasm <addr>] [--count <n>]
    lambotool platform   <file.sgo> [<file.sgo> ...]
    lambotool a2l        <file.a2l> [--json <maps.json>] [--xdf <out.xdf>]
    lambotool odx        <file.odx> [--extract <dir>] [--match <dump>] [--recover <dir>]
    lambotool tricore    <file.hex|.bin> [--base <hex>] [--disasm <addr>]
    lambotool med9       <file.sgo> [--decode] [-d <dir>] [--image <out.bin>] [--mask <m>]
    lambotool flash      <status|plan|sim> [<image>] [--address <a>] [--chunk <n>]
    lambotool label      <maps.json> [--suggest] [--apply <labels.json>] [--list]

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


def cmd_maps(args) -> int:
    from .calib.header import find_sentinels, parse_header
    from .calib.image import EngineImage
    from .calib.mapdef import MapSet
    try:
        img = EngineImage.load(args.image)
    except Exception as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1
    h = parse_header(img.data, img.cal_base)
    print(f"Image:        {args.image}")
    print(f"Device size:  {_fmt_size(img.device_size)} (0x{img.device_size:06X})")
    print(f"Code bank:    0x{img.code_base:06X}..0x{img.cal_base:06X}")
    print(f"Cal bank:     0x{img.cal_base:06X}..0x{img.cal_end:06X}")
    print(f"ASW id:       {h.asw_id or '-'}")
    print(f"Label:        {h.label or '-'}")
    print(f"Build date:   {h.build_date or '-'}")
    print(f"Part number:  {h.part_number or '-'}")
    cal = img.cal
    nf = next((i for i, b in enumerate(cal) if b != 0xFF), None)
    if nf is not None:
        nl = next(i for i in range(len(cal) - 1, -1, -1) if cal[i] != 0xFF)
        nonff = 100 * (1 - cal.count(0xFF) / len(cal))
        print(f"Populated:    0x{img.cal_base + nf:06X}..0x{img.cal_base + nl:06X}  "
              f"({nonff:.0f}% non-0xFF)")
    for name, offs in find_sentinels(img.data).items():
        if offs:
            print(f"{name}: " + ", ".join(f"0x{o:06X}" for o in offs[:8]))
    if args.defs:
        ms = MapSet.load_json(args.defs)
        print(f"\nDefs: {len(ms.maps)} maps ({args.defs})")
        for m in ms.maps:
            extra = ""
            if m.kind == "scalar":
                try:
                    extra = f"  = {m.read(img.data)}"
                except Exception:
                    pass
            print(f"  {m.name:16s} @0x{m.address:06X}  {m.kind:7s} {m.dtype} "
                  f"{m.rows}x{m.cols}  src={m.source}{extra}")
    return 0


def cmd_diff(args) -> int:
    from .calib.diffscan import discover
    from .calib.image import EngineImage
    paths = []
    for a in args.paths:
        p = Path(a)
        if p.is_dir():
            for pat in ("*.sgo", "*.sgm", "*.bin"):
                paths.extend(sorted(p.glob(pat)))
        else:
            paths.append(p)
    imgs = []
    for p in paths:
        try:
            imgs.append(EngineImage.load(p))
        except Exception as e:
            print(f"  skip {p.name}: {e}", file=sys.stderr)
    if len(imgs) < 2:
        print("ERROR: diff needs at least 2 images (files or a directory of them)",
              file=sys.stderr)
        return 1
    ms, st = discover(imgs, gap=args.gap, min_len=args.min_len,
                      skip_header=args.skip_header)
    print(f"Images: {len(imgs)}   ASW groups: {len(st.groups)}")
    for asw, n in sorted(st.groups.items(), key=lambda kv: -kv[1]):
        print(f"  {asw}: {n}")
    print(f"Changed cal bytes: {st.changed_bytes}   populated: {st.populated_bytes}")
    print(f"Candidate maps:    {st.candidate_count}")
    if args.json:
        ms.save_json(args.json)
        print(f"wrote {args.json}")
    for m in ms.maps[:20]:
        print(f"  {m.name} @0x{m.address:06X}  {m.kind} {m.rows}x{m.cols} {m.dtype}")
    if len(ms.maps) > 20:
        print(f"  ... (+{len(ms.maps) - 20} more)")
    return 0


def cmd_corroborate(args) -> int:
    from .calib.corroborate import corroborate
    from .calib.image import EngineImage
    paths = []
    for a in args.paths:
        p = Path(a)
        if p.is_dir():
            for pat in ("*.sgo", "*.sgm", "*.bin"):
                paths.extend(sorted(p.glob(pat)))
        else:
            paths.append(p)
    imgs = []
    for p in paths:
        try:
            imgs.append(EngineImage.load(p))
        except Exception as e:
            print(f"  skip {p.name}: {e}", file=sys.stderr)
    if len(imgs) < 2:
        print("ERROR: corroborate needs at least 2 images (files or a directory "
              "of same-build variants)", file=sys.stderr)
        return 1
    try:
        ms, c = corroborate(imgs, data_dtype=args.data_dtype, min_axis=args.min_axis,
                            max_axis=args.max_axis, include_fixed=args.include_fixed)
    except Exception as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1
    print(f"Images:        {len(imgs)}   contributing (multi-variant): {c.variants}")
    print("ASW groups:")
    for asw, n in sorted(c.asw_groups.items(), key=lambda kv: -kv[1]):
        print(f"  {asw}: {n}")
    print(f"Reference:     {Path(c.reference).name}")
    print(f"Varying cal bytes: {c.varying_bytes}")
    print(f"Structural candidates: {c.structural_total}")
    print(f"  CONFIRMED (shape + varies):   {c.confirmed}")
    print(f"  undimensioned varying regions: {c.undimensioned_regions} "
          f"({c.undimensioned_bytes} B of calibration the structural finder missed)")
    print(f"  fixed (shape, constant):       {c.fixed}"
          + ("" if args.include_fixed else "  [hidden; --include-fixed to list]"))
    if args.json:
        ms.save_json(args.json)
        print(f"wrote {args.json}  ({len(ms.maps)} defs)")
    shown = [m for m in ms.maps if m.source == "corroborated"][:args.limit]
    if shown:
        print("\nTop confirmed maps (best-first):")
        for m in shown:
            print(f"  @0x{m.address:06X}  {m.kind:6} {m.rows:2}x{m.cols:<3} "
                  f"s={m.score:.2f}  {m.name}")
    return 0


def cmd_checksum(args) -> int:
    from .calib.bootheader import parse_boot_header
    from .calib.checksum import ALGOS, ChecksumRegion, scan_stored
    from .calib.image import EngineImage
    try:
        img = EngineImage.load(args.image)
    except Exception as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1
    d = img.data
    h = parse_boot_header(d, img.code_base)
    print(f"Image:        {args.image}")
    print(f"Device size:  {_fmt_size(img.device_size)} (0x{img.device_size:06X})")
    print(f"Build label:  {h.build_label or '-'}")
    print(f"Build date:   {h.build_date or '-'}")
    print(f"ASW part no:  {h.asw_pn or '-'}")
    print(f"Cal pointer:  0x{h.cal_pointer:06X}")
    print(f"Content end:  0x{h.content_end:06X}  (code content 0x{img.code_base:06X}..0x{h.content_end:06X})")
    print(f"Overlay base: 0x{h.overlay_base:08X}")
    if h.table_offset is not None:
        print(f"Copy table:   @0x{h.table_offset:06X}  "
              f"{len(h.segments)} segments "
              f"({len(h.resident_segments)} resident, {len(h.ram_init_segments)} RAM-init)")
        for s in h.segments:
            kind = "resident" if s.resident else ("ram-init" if s.is_ram_init else "other")
            print(f"    src=0x{s.src:08X} dst=0x{s.dst:08X} len=0x{s.length:06X}  {kind}")
    else:
        print("Copy table:   (not found)")

    region = h.content_region()
    print(f"\nCode content region: {region.name} "
          f"0x{region.start:06X}..0x{region.end:06X} (0x{region.end - region.start:X} bytes)")
    names = [args.algo] if args.algo else list(ALGOS)
    blob = region.slice(d)
    for a in names:
        if a not in ALGOS:
            print(f"ERROR: unknown algo {a!r}; choose from {', '.join(ALGOS)}",
                  file=sys.stderr)
            return 1
        print(f"  {a:12s} = 0x{ALGOS[a](blob):08X}")

    if args.scan:
        regions = [region,
                   ChecksumRegion("code_full", img.code_base, img.cal_base),
                   ChecksumRegion("cal", img.cal_base, img.cal_end)]
        hits = scan_stored(d, regions, names if args.algo else None)
        print("\nStored-checksum scan:")
        if hits:
            for hit in hits:
                print(f"  {hit.region}/{hit.algo} = 0x{hit.value:08X} "
                      f"stored @0x{hit.stored_at:06X} ({hit.endian})")
        else:
            print("  no common algorithm over these regions is stored as a word "
                  "in the image")
            print("  (the on-ECU checksum algo/slot is not yet confirmed; needs the "
                  "checksum routine disassembled)")
    return 0


def cmd_analyze(args) -> int:
    from .calib.analyzer import analyze_checksum, disassemble, has_capstone
    from .calib.image import EngineImage
    try:
        img = EngineImage.load(args.image)
    except Exception as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1
    d = img.data
    print(f"Image:        {args.image}")
    print(f"Device size:  {_fmt_size(img.device_size)} (0x{img.device_size:06X})")

    if args.disasm is not None:
        try:
            off = int(args.disasm, 16)
        except ValueError:
            print(f"ERROR: --disasm wants a hex offset, got {args.disasm!r}",
                  file=sys.stderr)
            return 1
        if not has_capstone():
            print("Capstone not installed; disassembly unavailable.")
            print("  install with:  pip install lambotool[analyze]")
            return 1
        print(f"\nDisassembly @0x{off:06X} ({args.count} instrs):")
        for line in disassemble(d, off, args.count):
            print("  " + line)
        return 0

    res = analyze_checksum(img)
    print("\nCRC-32 facility:")
    if not res.crc_tables:
        print("  no embedded CRC-32 table found")
        return 0
    for t in res.crc_tables:
        fam = f" [{t.algo_family}]" if t.algo_family else ""
        print(f"  table @0x{t.offset:06X}  {t.label} poly=0x{t.poly:08X} "
              f"{'reflected' if t.reflect else 'msb-first'} {t.endian}{fam}")
    if res.routine_sites:
        print("  referencing code site(s):")
        for c in res.routine_sites[:8]:
            print(f"    @0x{c.offset:06X}  {c.form} r{c.reg} = 0x{c.value:08X}")
    if res.vectored_at:
        print("  routine pointer stored in a table at: "
              + ", ".join(f"0x{s:06X}" for s in res.vectored_at[:8]))
    print(f"\nAlgorithm:    {res.algo_family or 'unknown CRC-32'}")
    print(f"Role:         {'programming-time (flash driver)' if res.programming_time else 'undetermined'}")
    print("\n" + res.note)
    if not has_capstone():
        print("\n(install Capstone for --disasm:  pip install lambotool[analyze])")
    return 0


def cmd_platform(args) -> int:
    from .fingerprint import fingerprint
    rc = 0
    multi = len(args.files) > 1
    for i, fpath in enumerate(args.files):
        if multi and i:
            print()
        try:
            m = fingerprint(fpath)
        except Exception as e:
            print(f"{Path(fpath).name}: ERROR: {e}", file=sys.stderr)
            rc = 1
            continue
        if multi and not args.verbose:
            print(f"{Path(fpath).name:28s} {m.confidence:6s} {m.name}")
            continue
        print(f"File:         {Path(fpath).name}")
        print(f"Platform:     {m.name}")
        print(f"MCU:          {m.mcu}")
        print(f"Confidence:   {m.confidence}")
        if m.evidence:
            print("Evidence:")
            for e in m.evidence:
                print(f"  - {e}")
        if m.notes:
            print(f"Notes:        {m.notes}")
        if m.platform == "marelli_campi":
            try:
                from .calib.image import EngineImage
                from .calib.marelli import characterize
                prof = characterize(EngineImage.load(fpath))
                if prof.module_ids:
                    print(f"ASW modules:  {', '.join(prof.module_ids)}")
                print(f"Supplier:     {prof.supplier_note}")
            except Exception:
                pass
    return rc


def cmd_a2l(args) -> int:
    import collections

    from .calib.a2l import import_a2l
    try:
        ms = import_a2l(args.file, endian=args.endian)
    except Exception as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1
    kinds = collections.Counter(m.kind for m in ms.maps)
    endians = collections.Counter(m.endian for m in ms.maps)
    print(f"File:         {Path(args.file).name}")
    print(f"Project:      {ms.base_pn or '-'}")
    print(f"Maps:         {len(ms.maps)}  "
          f"({', '.join(f'{k}={v}' for k, v in kinds.most_common())})")
    print(f"Byte order:   {', '.join(f'{k}={v}' for k, v in endians.most_common())}")
    print(f"Note:         {ms.note}")
    print(f"\nSample ({min(args.limit, len(ms.maps))} of {len(ms.maps)}):")
    for m in ms.maps[:args.limit]:
        scale = "" if (m.factor == 1.0 and m.offset == 0.0) else \
            f"  *{m.factor:g}{'' if m.offset == 0 else f'{m.offset:+g}'}"
        geom = "" if m.kind == "scalar" else f" {m.rows}x{m.cols}"
        unit = f" [{m.unit}]" if m.unit else ""
        print(f"  @0x{m.address:08X} {m.dtype:3s} {m.endian} {m.kind:6s}{geom}"
              f"{scale}{unit}  {m.name[:46]}")
    if args.json:
        ms.save_json(args.json)
        print(f"\nwrote {args.json}  ({len(ms.maps)} maps)")
    if args.xdf:
        Path(args.xdf).write_text(ms.to_xdf(), encoding="utf-8")
        print(f"wrote {args.xdf}")
    return 0


def cmd_odx(args) -> int:
    from .frf import FrfError, frf_odx_name, looks_like_frf, unwrap_frf
    from .odx import extract_raw, parse_odx
    try:
        raw = Path(args.file).read_bytes()
    except OSError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1
    from_frf = looks_like_frf(raw)
    arcname = Path(args.file).name
    # a .bin positional is an edited device image to re-pack (not a container):
    # resolve its base (--template / sidecar) instead of parsing it as ODX.
    if not from_frf and raw[:64].lstrip()[:1] != b"<":
        return _odx_repack_from_bin(args, raw)
    if from_frf:
        try:
            odx_text = unwrap_frf(raw).decode("utf-8", "replace")
            arcname = frf_odx_name(raw)
        except FrfError as e:
            print(f"ERROR: {e}", file=sys.stderr)
            return 1
    else:
        odx_text = raw.decode("utf-8", "replace")
    try:
        of = parse_odx(odx_text)
    except Exception as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1
    print(f"File:         {Path(args.file).name}" + ("  (FRF)" if from_frf else ""))
    print(f"Container:    {of.short_name or '-'}")
    pn = of.part_number or "-"
    print(f"Part number:  {pn}"
          + (f"   rev {of.revision}   {of.version}" if of.part_number else ""))
    if of.tool:
        print(f"Tool:         {of.tool}")
    if of.company:
        print(f"Company:      {of.company}")
    if of.is_bcb:
        payload = "BCB Type1 (compressed, no key)"
    elif of.encrypted:
        payload = "encrypted/compressed"
    else:
        payload = "plain"
    methods = sorted({db.flashdata.method for db in of.datablocks
                      if db.flashdata and db.flashdata.method})
    if methods:
        payload += f" (method {', '.join(methods)})"
    sec_note = f", signed [{', '.join(of.security_methods)}]" if of.signed else ""
    print(f"Payload:      {payload}{sec_note}")
    print(f"Size:         uncompressed {_fmt_size(of.total_uncompressed)}, "
          f"compressed {_fmt_size(of.total_compressed)}")
    print(f"Datablocks:   {len(of.datablocks)}")
    for db in of.datablocks:
        meth = db.flashdata.method if db.flashdata else "-"
        crc = next((s.get("FW-CHECKSUM") for s in db.security if s.get("FW-CHECKSUM")), "")
        print(f"  {db.short_name:18s} {db.type:11s} method={meth or '-':3s}"
              + (f"  crc={crc}" if crc else ""))
        for s in db.segments:
            print(f"      seg {s.short_name:20s} src=0x{s.source_start_address:X}"
                  f"  comp={s.compressed_size}  uncomp={s.uncompressed_size} "
                  f"({_fmt_size(s.uncompressed_size)})")
    do_repack = bool(getattr(args, "repack", None))
    do_decode = getattr(args, "decode", False) or args.image or args.outdir
    do_reencode = bool(getattr(args, "reencode", None))
    if not (do_decode or do_reencode or do_repack):
        if of.is_bcb:
            print("\nNote: method-11 FLASHDATA is Bosch BCB Type1 (compression, no key, "
                  "no signature) — run `odx --decode` to assemble a plaintext TriCore "
                  "image (add --image OUT.bin / -d DIR).")
        elif of.encrypted:
            print("\nNote: FLASHDATA payload is compressed/encrypted (and signed) — not "
                  "plaintext flash. Decoding needs the Bosch method; out of scope here.")
    if args.extract:
        written = extract_raw(of, args.extract)
        print(f"\nextracted {len(written)} raw block(s) to {args.extract}")
        for w in written:
            print(f"  {w}")

    if args.match:
        from .odxmatch import load_dump, match_blocks, recover_block
        try:
            segments = load_dump(args.match, int(args.base, 0))
        except Exception as e:
            print(f"ERROR: {e}", file=sys.stderr)
            return 1
        matches = match_blocks(of, segments, step=int(args.step, 0))
        print(f"\nDump match ({Path(args.match).name}) — plaintext CRC-32, no "
              "decryption, no key:")
        recdir = Path(args.recover) if args.recover else None
        if recdir:
            recdir.mkdir(parents=True, exist_ok=True)
        hits = 0
        for m in matches:
            crc = f"{m.crc:08X}" if m.crc is not None else "-"
            print(f"  {m.name:18s} {m.size:#9x}  CRC {crc}  -> {m.status}")
            if m.found:
                hits += 1
                if recdir:
                    data = recover_block(segments, m.addresses[0], m.size)
                    if data is not None:
                        tgt = recdir / f"{m.name}_{m.addresses[0]:08X}.bin"
                        tgt.write_bytes(data)
                        print(f"       recovered plaintext -> {tgt}")
        print(f"  {hits}/{len(matches)} block(s) located in the dump.")

    if do_repack:
        try:
            edited = Path(args.repack).read_bytes()
        except OSError as e:
            print(f"ERROR: {e}", file=sys.stderr)
            return 1
        return _odx_repack(args, odx_text, arcname, from_frf, edited)
    if do_reencode:
        return _odx_reencode(args, of)
    if do_decode:
        return _odx_decode(args, of, from_frf, arcname)
    return 0


def _odx_repack(args, odx_text, arcname, from_frf, edited) -> int:
    """Rebuild the whole container from an edited device image — re-encode each
    BCB block (corrected [CHECKSUM]), update the ODX FW-CHECKSUMs / sizes, verify
    the result re-decodes to the edited image, and write the chosen --format."""
    from .bcb import BcbError
    from .forge import ForgeDisabled
    from .frf import wrap_frf
    from .odx import assemble_image, parse_odx, repack_odx, rsa_signatures

    mask = _odx_mask(args.mask)

    sigs = rsa_signatures(parse_odx(odx_text))
    sign_mod = None
    if getattr(args, "resign", False):
        if not sigs:
            print("Note: no RSA image signature in this container (checksum-only / "
                  "SA2-unlock) — nothing to re-sign.")
        elif not args.modulus:
            print("ERROR: --resign needs --modulus <hex>", file=sys.stderr)
            return 1
        else:
            try:
                sign_mod = int(args.modulus.lower().replace("0x", "").replace(" ", ""), 16)
            except ValueError:
                print("ERROR: --modulus must be hex", file=sys.stderr)
                return 1

    try:
        new_text, base, blocks = repack_odx(odx_text, edited, reforce=bool(args.reforce),
                                            mask=mask, sign=sign_mod, ff=args.ff,
                                            arm=bool(args.arm))
    except ForgeDisabled as e:
        print(f"GATED: {e}", file=sys.stderr)
        return 1
    except (BcbError, ValueError) as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1

    print(f"\nRe-pack (base 0x{base:08X}"
          + (", --reforce = canonical full CRC-32 restored" if args.reforce else "")
          + "; each block re-decodes to exactly what was stored):")
    ok_all = True
    for b in blocks:
        ok_all = ok_all and b.verified
        print(f"  {b.short_name:16s} 0x{b.start_address:08X}  FW-CRC {b.fw_checksum:04X}  "
              f"{'OK' if b.verified else 'MISMATCH'}" + ("  re-signed" if b.resigned else ""))
    if sigs:
        n = sum(1 for b in blocks if b.resigned)
        print(f"RSA image signature(s): {len(sigs)} block(s) — "
              + (f"{n} re-forged (lax-valid under the given modulus)" if n else
                 "pass --resign --modulus <hex> --arm to forge them"))
    else:
        print("RSA image signature(s): none — checksum-only container; any "
              "SecurityAccess unlock is computed separately via `seedkey`.")

    # choose the output tap: --format wins, else the --out extension, else mirror
    # the input (frf-in -> frf-out).
    fmt = _repack_format(args, from_frf)
    out = args.out or (Path(args.file).stem + f".repack.{fmt}")

    # the written image + sidecar come from the re-packed ODX, so a .bin output is
    # exactly what this container flashes to, re-assembled flat.
    of_final = parse_odx(new_text)
    try:
        img_final, base_final, outcomes_final = assemble_image(of_final, mask=mask)
    except Exception as e:
        print(f"ERROR: re-pack produced no assemblable image: {e}", file=sys.stderr)
        return 1

    if fmt == "bin":
        data_out = img_final
    elif fmt == "frf":
        data_out = wrap_frf(new_text.encode("utf-8"), arcname=arcname)
    else:  # odx
        data_out = new_text.encode("utf-8")
    try:
        Path(out).write_bytes(data_out)
    except OSError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1

    print(f"\n-> {out}  ({len(data_out):,} bytes)   round-trip "
          f"{'OK' if ok_all else 'FAILED'}")
    print(_repack_note(fmt, bool(args.reforce), bool(getattr(args, "resign", False))))

    if not getattr(args, "no_sidecar", False):
        try:
            from .sidecar import build_sidecar, sidecar_path_for, write_sidecar
            sc = build_sidecar(of_final, outcomes_final, base=base_final, image=img_final,
                               source_path=args.file, from_frf=from_frf, arcname=arcname,
                               output_path=out, fmt=fmt, reforced=bool(args.reforce))
            scp = sidecar_path_for(out)
            write_sidecar(scp, sc)
            print(f"   sidecar -> {scp}")
        except Exception as e:  # noqa: BLE001  (sidecar is best-effort)
            print(f"Note: sidecar not written ({e})", file=sys.stderr)
    return 0 if ok_all else 1


def _odx_mask(arg):
    if not arg:
        return None
    return bytes.fromhex(arg[4:]) if arg.startswith("hex:") else arg.encode("latin-1")


def _repack_format(args, from_frf) -> str:
    """Output tap for --repack: explicit --format, else the --out extension, else
    mirror the input (frf-in -> frf-out, odx-in -> odx-out)."""
    if getattr(args, "format", None):
        return args.format
    if args.out:
        low = args.out.lower()
        for ext in ("bin", "odx", "frf"):
            if low.endswith("." + ext):
                return ext
    return "frf" if from_frf else "odx"


def _repack_note(fmt, reforce, resign) -> str:
    """One-line description of what a given repack output is (and is not)."""
    if fmt == "bin":
        crc = ("internal block CRC-32 re-forced to the canonical target" if reforce
               else "internal block CRC-32 NOT re-forced — pass --reforce for a "
                    "bench-ready image, or flash via UDS (FW-CHECKSUM is tester-supplied)")
        extra = (" (--resign is a no-op for .bin: a raw image has no container "
                 "signature)" if resign else "")
        return (f"bin = corrected device image for bench / boot-mode / BDM; {crc}."
                f"{extra} Real-ECU flash acceptance is unverified.")
    if fmt == "frf":
        return ("frf = OEM-shaped container for the ODIS / OEM flash path; "
                "FW-CHECKSUMs corrected. Real-ECU flash acceptance is unverified.")
    return ("odx = ODX-F container for ODX-aware flashers / inspection; "
            "FW-CHECKSUMs corrected. Real-ECU flash acceptance is unverified.")


def _odx_repack_from_bin(args, edited) -> int:
    """The positional file is an edited device .bin. Resolve its base container
    (--template, then the sidecar), validate the pairing, and repack — or, with a
    sidecar but no container, correct the image's internal CRC-32s in place."""
    from .basefind import resolve_base, validate_pairing
    from .odx import assemble_image, parse_odx

    mask = _odx_mask(args.mask)
    try:
        res = resolve_base(args.file, getattr(args, "template", None))
    except (OSError, ValueError) as e:
        print(f"ERROR: could not load --template: {e}", file=sys.stderr)
        return 1

    if res.how == "arg":
        base_label = f"Base container: {res.source}  (--template)"
    elif res.how in ("sidecar-path", "sidecar-dir"):
        base_label = f"Base container: {res.source}  (sidecar)"
    else:
        base_label = "Base container: none" + (f" — {res.note}" if res.note else "")

    fmt = _repack_format(args, res.from_frf)
    if res.odx_text is None:
        return _odx_correct_bin(args, edited, res, fmt, base_label)

    of = parse_odx(res.odx_text)
    try:
        orig_img, _, _ = assemble_image(of, mask=mask)
    except Exception:  # noqa: BLE001  (best-effort original for the diff warning)
        orig_img = None
    errors, warnings = validate_pairing(edited, original_image=orig_img,
                                        sidecar=res.sidecar)
    print(base_label)
    for w in warnings:
        print(f"  warning: {w}")
    if errors:
        for e in errors:
            print(f"ERROR: {e}", file=sys.stderr)
        return 1
    return _odx_repack(args, res.odx_text, res.arcname, res.from_frf, edited)


def _odx_correct_bin(args, edited, res, fmt, base_label) -> int:
    """No base container — but with a sidecar we can still restore each block's
    canonical internal CRC-32 in the raw image (bench-ready .bin). Rebuilding an
    .odx/.frf needs --template."""
    from .odx import DEADBEEF, reforce_block

    print(base_label)
    sc = res.sidecar
    if sc is None:
        print("ERROR: no base container and no sidecar beside the .bin — pass "
              "--template <base.frf|.odx>.", file=sys.stderr)
        return 1
    if fmt != "bin":
        print(f"ERROR: without a base container a .{fmt} cannot be rebuilt from a bare "
              ".bin. Pass --template <base.frf|.odx>, or use --format bin to correct the "
              "internal CRC-32 in place.", file=sys.stderr)
        return 1
    exp = (sc.get("image") or {}).get("size")
    if exp and len(edited) != exp:
        print(f"ERROR: image is {len(edited):#x} bytes, sidecar expects {exp:#x}.",
              file=sys.stderr)
        return 1

    img = bytearray(edited)
    corrected = skipped = 0
    print("\nInternal CRC-32 correction from sidecar (no container):")
    for b in sc.get("blocks") or []:
        off, ln = b["offset"], b["length"]
        seg = bytes(img[off:off + ln])
        if not b.get("deadbeef_trailer") or seg[-4:] != DEADBEEF:
            skipped += 1
            print(f"  {b['short_name']:16s} skipped (no 0xDEADBEEF trailer)")
            continue
        try:
            fixed = reforce_block(seg, int(b["crc32"], 16), slot=b.get("fixup_slot", 16))
        except Exception as e:  # noqa: BLE001
            skipped += 1
            print(f"  {b['short_name']:16s} skip: {e}")
            continue
        img[off:off + ln] = fixed
        corrected += 1
        print(f"  {b['short_name']:16s} 0x{int(b['start_address'], 16):08X}  "
              f"crc32 -> {b['crc32']}")

    out = args.out or (Path(args.file).stem + ".corrected.bin")
    try:
        Path(out).write_bytes(bytes(img))
    except OSError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1
    print(f"\n-> {out}  ({len(img):,} bytes)  {corrected} corrected, {skipped} skipped")
    print("bin = corrected device image for bench / boot-mode / BDM; internal block "
          "CRC-32 re-forced to the canonical target. Real-ECU flash acceptance is "
          "unverified.")
    return 0 if corrected else 1


def _odx_decode(args, of, from_frf=False, arcname="") -> int:
    """`odx --decode`: decompress every BCB Type1 FLASHDATA block to plaintext
    TriCore flash (MED17/EDC17), verifying the container [CHECKSUM]. Optionally
    writes each block (-d DIR) and an assembled device image (--image)."""
    from .odx import assemble_image, block_fw_checksum, decode_blocks

    mask = _odx_mask(args.mask)
    try:
        outcomes = decode_blocks(of, mask=mask)
    except Exception as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1
    bcb_blocks = [o for o in outcomes]
    if not bcb_blocks:
        plain = [db for db in of.datablocks
                 if db.flashdata and len(db.flashdata.data) > 1
                 and (db.flashdata.method or "").strip() in ("", "00")]
        if plain:
            print(f"\n{len(plain)} plaintext (method-00) block(s) — already uncompressed, "
                  "no BCB to decode. Use `--extract DIR` to write them out (e.g. the "
                  "EB tresos plaintext modules like 470909554).")
        else:
            print("\nNo BCB Type1 FLASHDATA blocks found to decode.")
        return 1

    outdir = Path(args.outdir) if args.outdir else None
    if outdir is not None:
        outdir.mkdir(parents=True, exist_ok=True)

    print("\nDecode (BCB Type1 -> plaintext flash; container [CHECKSUM] verified):")
    failed = 0
    for o in bcb_blocks:
        name = o.datablock.short_name or o.datablock.id
        if not o.ok:
            failed += 1
            print(f"  {name:16s} FAIL: {o.error}")
            continue
        blk, data = o.block, o.result.data
        stored = (blk.checksum or "").upper()
        computed = sum(data) & 0xFFFFFF
        try:
            ok = bool(stored) and int(stored, 16) == computed
        except ValueError:
            ok = False
        failed += 0 if ok else 1
        # independent cross-check: the ODX FW-CHECKSUM (CRC-32 low word) sits
        # outside the BCB container, so matching it confirms a byte-perfect decode.
        fw_stored = next((s.get("FW-CHECKSUM") for s in o.datablock.security
                          if s.get("FW-CHECKSUM")), None)
        fw_comp = block_fw_checksum(data)
        if fw_stored:
            try:
                fw_ok = int(fw_stored, 16) == fw_comp
            except ValueError:
                fw_ok = False
            failed += 0 if fw_ok else 1
            fw_note = f"FW-CRC {fw_stored.upper()} {'OK' if fw_ok else '!= %04X' % fw_comp}"
        else:
            fw_note = f"FW-CRC {fw_comp:04X}"
        print(f"  {name:16s} 0x{blk.start_address:08X}..0x{blk.end_address:08X}  "
              f"{_fmt_size(len(data)):>9s}  mask={_safe_mask(o.result.mask)}  "
              f"[CHECKSUM] {stored or '-'} {'OK' if ok else '!= %06X' % computed}  {fw_note}")
        if outdir is not None:
            tgt = outdir / f"{name}_{blk.start_address:08X}.bin"
            tgt.write_bytes(data)
            print(f"        -> {tgt}")

    if args.image:
        try:
            img, base, img_outcomes = assemble_image(of, mask=mask)
        except Exception as e:
            print(f"ERROR: {e}", file=sys.stderr)
            return 1
        Path(args.image).write_bytes(img)
        print(f"\nAssembled device image @0x{base:08X}: {_fmt_size(len(img))} "
              f"-> {args.image}")
        if not getattr(args, "no_sidecar", False):
            try:
                from .sidecar import build_sidecar, sidecar_path_for, write_sidecar
                sc = build_sidecar(of, img_outcomes, base=base, image=img,
                                   source_path=args.file, from_frf=from_frf,
                                   arcname=arcname, output_path=args.image, fmt="bin",
                                   reforced=False)
                scp = sidecar_path_for(args.image)
                write_sidecar(scp, sc)
                print(f"   sidecar -> {scp}  (lets `--repack` of the edited image "
                      "find + validate this container)")
            except Exception as e:  # noqa: BLE001  (sidecar is best-effort)
                print(f"Note: sidecar not written ({e})", file=sys.stderr)
    print("\nPlaintext TriCore flash (compression only, no key/signature). The ECU's "
          "internal checksum correction is separate; container re-pack to an FRF is "
          "future work.")
    return 1 if failed else 0


def _odx_reencode(args, of) -> int:
    """`odx --reencode EDITED_BIN`: rebuild each BCB block from an edited device
    image with a corrected container [CHECKSUM]. Writes corrected clear BCB blocks
    (as ODX-F stores them) to -d DIR. Clean-room, forge-free."""
    from .bcb import BcbError
    from .odx import (
        assemble_image,
        block_crc32,
        block_fw_checksum,
        reencode_block,
        reforce_block,
    )

    try:
        edited = Path(args.reencode).read_bytes()
    except OSError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1
    mask = _odx_mask(args.mask)
    try:
        _, base, outcomes = assemble_image(of, mask=mask)
    except Exception as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1

    outdir = Path(args.outdir) if args.outdir else None
    if outdir is not None:
        outdir.mkdir(parents=True, exist_ok=True)
    stem = Path(args.file).stem

    print(f"\nEdited image: {Path(args.reencode).name}  ({len(edited):,} bytes, "
          f"base 0x{base:08X})")
    print("Re-encode (corrected container [CHECKSUM]):")
    failed = 0
    for o in outcomes:
        if not o.ok or o.block is None:
            continue
        blk, m = o.block, o.result.mask
        lo, hi = blk.start_address - base, blk.end_address - base + 1
        seg = edited[lo:hi]
        if len(seg) != blk.region_size:
            failed += 1
            print(f"  0x{blk.start_address:08X}..0x{blk.end_address:08X}  SKIP: edited "
                  f"image has {len(seg):#x} bytes here, block needs {blk.region_size:#x}")
            continue
        reforced = ""
        if getattr(args, "reforce", False):
            target = block_crc32(o.result.data)          # original canonical CRC-32
            try:
                seg = reforce_block(seg, target)
                reforced = f"  re-forced CRC32->{target:08X}"
            except BcbError as e:
                reforced = f"  re-force SKIP ({e})"
        new_block = reencode_block(blk, seg, m)
        try:
            from .bcb import decompress, parse_bcb
            ok = decompress(parse_bcb(new_block, decoded=True)).data == seg
        except Exception:
            ok = False
        failed += 0 if ok else 1
        new_cks = sum(seg) & 0xFFFFFF
        fw = block_fw_checksum(seg)
        try:
            orig_cks = int(blk.checksum, 16) if blk.checksum else None
        except ValueError:
            orig_cks = None
        changed = "" if orig_cks == new_cks else "  (changed)"
        print(f"  0x{blk.start_address:08X}..0x{blk.end_address:08X}  [CHECKSUM] "
              f"{blk.checksum or '-'} -> {new_cks:06X}{changed}  FW-CRC {fw:04X}  "
              f"verify {'OK' if ok else 'FAIL'}{reforced}")
        if outdir is not None:
            tgt = outdir / f"{stem}_{blk.start_address:08X}.bcb"
            tgt.write_bytes(new_block)
            print(f"        -> {tgt}")
    print("\nCorrected, re-compressed BCB blocks (clear, as ODX-F stores them). FW-CRC = the "
          "CRC-32 low word the ECU's CheckMemory compares — recompute it for a UDS / OBD "
          "reflash; --reforce instead restores each block's canonical full CRC-32 via its "
          "trailer fixup bytes. No signature is written or touched; full FRF container "
          "re-pack is future work.")
    return 1 if failed else 0


def _safe_mask(mask: bytes) -> str:
    try:
        t = mask.decode("ascii")
        return t if t.isprintable() else "hex:" + mask.hex()
    except (UnicodeDecodeError, AttributeError):
        return "hex:" + (mask.hex() if mask else "")


def cmd_tricore(args) -> int:
    from .tricore import (
        TriCoreImage,
        classify_address,
        device_hint,
        disassemble,
        has_capstone_tricore,
    )
    try:
        img = TriCoreImage.load(args.file, base=int(args.base, 16))
    except Exception as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1
    hx = img.ihex
    print(f"File:         {Path(args.file).name}")
    print(f"Content:      {_fmt_size(hx.total_bytes)} in {len(hx.segments)} "
          f"segment(s)" + (f", {hx.bad_lines} bad line(s)" if hx.bad_lines else ""))
    if hx.segments:
        print(f"Address span: 0x{hx.min_address:08X}..0x{hx.max_address:08X}")
    print("Regions:")
    for name, start, end, nbytes in img.region_summary():
        print(f"  0x{start:08X}..0x{end:08X}  {_fmt_size(nbytes):>9s}  {name}")
    print(f"PFLASH:       {_fmt_size(img.pflash_bytes)}  -> {device_hint(img.pflash_bytes)}")

    if args.disasm is not None:
        try:
            at = int(args.disasm, 16)
        except ValueError:
            print(f"ERROR: --disasm wants a hex address, got {args.disasm!r}",
                  file=sys.stderr)
            return 1
        if not has_capstone_tricore():
            print("\nTriCore disassembly unavailable (needs capstone >= 5.0 with "
                  "TriCore):  pip install lambotool[analyze]")
            return 1
        data = img.read(at, args.count * 4)
        if data is None:
            print(f"\n0x{at:08X} is not within a loaded segment "
                  f"({classify_address(at)}).", file=sys.stderr)
            return 1
        print(f"\nDisassembly @0x{at:08X} ({classify_address(at)}, TriCore {args.isa}):")
        lines = disassemble(data, 0, args.count, addr=at, isa=args.isa)
        for line in lines:
            print("  " + line)
        if not lines:
            print("  (no instructions decoded here — likely a header/data region, "
                  "or wrong --isa)")
    elif not has_capstone_tricore():
        print("\n(install Capstone >= 5.0 for --disasm:  pip install lambotool[analyze])")
    return 0


def _med9_reencode(args, sgo) -> int:
    """`med9 --reencode EDITED_BIN`: rebuild each BCB block from an edited device
    image with a corrected [CHECKSUM]. Writes corrected blocks (XOR-FF'd, as stored
    in the SGO) to -d DIR and reports the SGO descriptor CRC. Clean-room, forge-free."""
    from .bcb import (
        decompress,
        decompress_sgo,
        encode_bcb,
        parse_bcb,
        sgo_block_cksum,
    )

    try:
        edited = Path(args.reencode).read_bytes()
    except OSError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1

    forced_mask = None
    if args.mask:
        forced_mask = (bytes.fromhex(args.mask[4:]) if args.mask.startswith("hex:")
                       else args.mask.encode("latin-1"))
    outcomes = decompress_sgo(sgo, mask=forced_mask)

    outdir = Path(args.outdir) if args.outdir else None
    if outdir is not None:
        outdir.mkdir(parents=True, exist_ok=True)
    stem = Path(args.file).stem

    print(f"File:         {Path(args.file).name}")
    print(f"Edited image: {Path(args.reencode).name}  ({len(edited):,} bytes)")
    print("Re-encode (corrected BCB [CHECKSUM]; SGO descriptor CRC reported):")
    failed = 0
    for o in outcomes:
        if not o.ok or o.block is None:
            continue
        blk, mask = o.block, o.result.mask
        a, b = blk.start_address, blk.end_address
        seg = edited[a:b + 1]
        if len(seg) != blk.region_size:
            failed += 1
            print(f"  [{o.index}] 0x{a:06X}..0x{b:06X}  SKIP: edited image has "
                  f"{len(seg):#x} bytes here, block needs {blk.region_size:#x}")
            continue
        new_block = encode_bcb(blk, seg, mask)
        try:
            ok = decompress(parse_bcb(new_block)).data == seg
        except Exception:
            ok = False
        failed += 0 if ok else 1
        new_cks = sum(seg) & 0xFFFFFF
        try:
            orig_cks = int(blk.checksum, 16) if blk.checksum else None
        except ValueError:
            orig_cks = None
        changed = "" if orig_cks == new_cks else "  (changed)"
        print(f"  [{o.index}] 0x{a:06X}..0x{b:06X}  [CHECKSUM] {blk.checksum or '-'} "
              f"-> {new_cks:06X}{changed}  SGO-CRC {sgo_block_cksum(seg):04X}  "
              f"verify {'OK' if ok else 'FAIL'}")
        if outdir is not None:
            tgt = outdir / f"{stem}_b{o.index}_{a:06X}.blk"
            tgt.write_bytes(new_block)
            print(f"        -> {tgt}")
    print("\nCorrected, re-compressed BCB blocks (XOR-FF'd, as stored in an SGO). Full "
          "SGO container re-pack (top-level checksum) is future work; for bench flashing "
          "the edited plaintext image needs no correction (no in-flash checksum found).")
    return 1 if failed else 0


def cmd_med9(args) -> int:
    from .bcb import (
        SGO_BLOCK_FORMAT_BCB,
        assemble_med9_image,
        decompress_sgo,
        mask_text,
        parse_bcb,
    )
    from .sgo import SGO

    def _g(b, k):
        return b[k] if isinstance(b, dict) else getattr(b, k, None)

    try:
        s = SGO(args.file)
        s.parse()
    except Exception as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1

    if getattr(args, "reencode", None):
        return _med9_reencode(args, s)

    forced_mask = None
    if args.mask:
        forced_mask = (bytes.fromhex(args.mask[4:]) if args.mask.startswith("hex:")
                       else args.mask.encode("latin-1"))
    do_decode = args.decode or bool(args.outdir) or bool(args.image) or bool(args.mask)

    print(f"File:         {Path(args.file).name}")
    print(f"IDENT:        {getattr(s, 'name', '-')}  v{getattr(s, 'version', '-')}")
    print(f"Blocks:       {len(s.blocks)}")

    if not do_decode:
        any_bcb = False
        for i, b in enumerate(s.blocks):
            fmt = _g(b, "format")
            if fmt != 0x11:
                print(f"  [{i}] fmt=0x{fmt:02X}  (not a BCB/MED9 block)")
                continue
            data = _g(b, "data") or b""
            decomp = _g(b, "decomp_be") or 0
            blk = parse_bcb(data)
            any_bcb = True
            print(f"  [{i}] BCB  src={blk.source or '-'}")
            print(f"       format:   {blk.format or '-'}")
            print(f"       region:   0x{blk.start_address:06X}..0x{blk.end_address:06X} "
                  f"({_fmt_size(blk.region_size)})")
            print(f"       checksum: {blk.checksum or '-'}")
            print(f"       payload:  {_fmt_size(len(blk.payload))} stored"
                  f"{' (compressed)' if blk.is_compressed else ''}"
                  f"  -> {_fmt_size(decomp or blk.region_size)} flash")
        if any_bcb:
            print("\nNote: run `med9 --decode` to decompress the BCB Type1 payload to "
                  "plaintext flash (add -d DIR to write each block, --image OUT.bin "
                  "for a device image).")
        return 0

    outcomes = decompress_sgo(s, mask=forced_mask)
    outdir = Path(args.outdir) if args.outdir else None
    if outdir is not None:
        outdir.mkdir(parents=True, exist_ok=True)
    stem = Path(args.file).stem
    failed = 0
    for o in outcomes:
        if o.format != SGO_BLOCK_FORMAT_BCB:
            print(f"  [{o.index}] fmt=0x{o.format:02X}  (not a BCB/MED9 block)")
            continue
        if not o.ok:
            failed += 1
            print(f"  [{o.index}] FAILED: {o.error}")
            continue
        blk, r = o.block, o.result
        line = (f"  [{o.index}] 0x{blk.start_address:06X}..0x{blk.end_address:06X}  "
                f"{_fmt_size(len(r.data))}  checksum {r.checksum:06X} OK  "
                f"mask {mask_text(r.mask)}")
        if o.descriptor_note:
            line += f"  [{o.descriptor_note}]"
        if outdir is not None:
            tag = f"{blk.start_address:06X}" if blk.region_size else f"b{o.index}"
            target = outdir / f"{stem}_b{o.index}_{tag}.bin"
            target.write_bytes(r.data)
            line += f"\n       -> {target}"
        print(line)

    if args.image:
        try:
            image, size = assemble_med9_image(outcomes)
        except Exception as e:
            print(f"ERROR assembling image: {e}", file=sys.stderr)
            return 1
        Path(args.image).write_bytes(image)
        print(f"\nAssembled device image: {args.image}  "
              f"({_fmt_size(size)}, 0x{size:06X})")
        print("  open with:  lambotool maps|diff|analyze <image>, or the GUI "
              "Calibration tab (with a map-def JSON).")
    return 1 if failed else 0


def cmd_findmaps(args) -> int:
    from .calib.image import EngineImage
    from .calib.mapfinder import find_maps
    try:
        img = EngineImage.load(args.image)
        ms, axes = find_maps(img, data_dtype=args.data_dtype, min_axis=args.min_axis,
                             max_axis=args.max_axis, scale=not args.no_scale)
    except Exception as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1
    code_confirmed = None
    if args.confirm_code:
        from .calib.codeconfirm import confirm_by_code
        code_confirmed = confirm_by_code(ms, img, tol=int(args.code_tol, 0))
        ms.maps.sort(key=lambda m: -m.score)
    n2d = sum(1 for m in ms.maps if m.kind == "curve")
    n3d = sum(1 for m in ms.maps if m.kind == "map")
    scaled = sum(1 for a in axes if a.guess is not None and a.guess.applies)
    print(f"Image:        {args.image}")
    print(f"Cal bank:     0x{img.cal_base:06X}..0x{img.cal_end:06X}")
    print(f"Axes found:   {len(axes)}  ({scaled} with a unit/scale guess applied)")
    print(f"Tables found: {len(ms.maps)} kept  ({n2d} 2D curve, {n3d} 3D map) "
          "— deduped, ranked best-first")
    if code_confirmed is not None:
        cc = code_confirmed
        print(f"Code-confirmed: {cc.confirmed} of {cc.total} map(s) referenced by "
              f"code (absolute {cc.absolute}, base-relative {cc.based})")
        if not cc.resolvable:
            print("  note: the code loads the cal base once and indexes maps at "
                  "runtime (base + index), so individual map addresses are not "
                  "materialised in code — static per-map confirmation is not "
                  "resolvable on this ECU.")
    if axes and not args.tree:
        print(f"\nAxis candidates ({min(args.limit, len(axes))} of {len(axes)}):")
        for a in axes[:args.limit]:
            rng = f"{a.values[0]}..{a.values[-1]}" if a.values else "-"
            hint, g = "", a.guess
            if g is not None:
                sc = "" if (g.factor == 1 and g.offset == 0) else (
                    f" x{g.factor:g}" + (f"{g.offset:+g}" if g.offset else ""))
                mark = "" if g.applies else " ?"
                hint = f"  -> {g.quantity}{mark} [{g.unit or '-'}{sc}] c={g.confidence:.2f}"
            print(f"  @0x{a.address:06X}  {a.dtype}[{a.count}]  {rng}{hint}")
    if ms.maps and not args.tree:
        print(f"\nTop candidate maps ({min(args.limit, len(ms.maps))} of {len(ms.maps)}):")
        for m in ms.maps[:args.limit]:
            if m.kind == "map":
                ax = f"  x@0x{m.x_axis.address:06X}[{m.cols}] y@0x{m.y_axis.address:06X}[{m.rows}]"
            elif m.x_axis is not None:
                ax = f"  x@0x{m.x_axis.address:06X}[{m.cols}]"
            else:
                ax = ""
            du = f" [{m.unit}]" if m.unit else ""
            cr = " code*" if "code-ref" in m.note else ""
            print(f"  s={m.score:.2f}  @0x{m.address:06X} {m.kind:5s} {m.dtype} "
                  f"{m.rows}x{m.cols}{du}{ax}  {m.name}{cr}")
    if args.a2l:
        from .calib.a2l import import_a2l
        from .calib.crossmatch import confirm_maps
        try:
            ref = import_a2l(args.a2l)
        except Exception as e:
            print(f"ERROR reading A2L: {e}", file=sys.stderr)
            return 1
        ms, nmatch, ntot = confirm_maps(ms, ref, base=int(args.addr_base, 0),
                                        tol=int(args.addr_tol, 0))
        print(f"\nA2L cross-match ({Path(args.a2l).name}, {len(ref.maps)} defs): "
              f"{nmatch} of {ntot} finder candidate(s) confirmed")
        named = [m for m in ms.maps if m.source == "a2l"]
        for m in named[:args.limit]:
            geom = "scalar" if m.kind == "scalar" else f"{m.rows}x{m.cols}"
            unit = f" [{m.unit}]" if m.unit else ""
            print(f"  @0x{m.address:06X} {m.kind:6s} {geom}{unit}  {m.name}")
        if len(named) > args.limit:
            print(f"  ... (+{len(named) - args.limit} more confirmed)")

    if args.tree:
        from .calib.cluster import build_tree
        mode, root = build_tree(ms.maps, gap=int(args.tree_gap, 0))
        print(f"\nFunction tree ({mode}, {root.total()} maps):")
        for line in root.render(0, limit_maps=args.limit):
            print(line)

    if args.json:
        ms.save_json(args.json)
        print(f"\nwrote {args.json}  ({len(ms.maps)} maps)")
    print("\nNote: structural heuristic — candidates to curate. Axis units/scaling "
          "are GUESSED from value ranges ('?' = low-confidence); map DATA units are "
          "guessed from the axis pair + data range (low confidence — see each map's "
          "note in the JSON). All are suggestions, not confirmed.")
    return 0


def cmd_flash(args) -> int:
    from .flash import safety
    from .flash.sequence import build_flash_plan

    if args.action == "status":
        print(safety.status())
        print("No hardware transport ships; `plan` and `sim` run entirely offline.")
        return 0

    if not args.image:
        print("ERROR: `flash plan` / `flash sim` need an image file", file=sys.stderr)
        return 1
    try:
        data = Path(args.image).read_bytes()
    except OSError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1

    addr = int(args.address, 0)
    size = int(args.size, 0) if args.size else len(data) - addr
    block = data[addr:addr + size]
    if not block:
        print(f"ERROR: slice @0x{addr:X} size {size} is empty for this image",
              file=sys.stderr)
        return 1
    plan = build_flash_plan(Path(args.image).stem, addr, block,
                            chunk=int(args.chunk, 0), level=args.level)
    print(plan.summary())
    if args.action == "plan":
        return 0

    # sim: run the sequence against an in-process simulated ECU (no hardware)
    from .flash import UdsClient
    from .flash.securityaccess import XorMaskKey
    from .flash.sequence import execute_plan
    from .flash.simecu import SimEcu
    from .flash.transport import SimTransport
    algo = XorMaskKey(b"\xA5")                       # illustrative sim key only
    if getattr(args, "sa2", None):
        from .flash.sa2 import Sa2Error, Sa2Key, script_from_hex
        spec = args.sa2
        try:
            if spec.startswith("@"):
                spec = Path(spec[1:]).read_text(encoding="utf-8")
            algo = Sa2Key(script_from_hex(spec))
            print(f"(using a real SA2 script, {len(algo.script)} bytes, for the "
                  "simulated unlock)")
        except (Sa2Error, OSError) as e:
            print(f"ERROR: {e}", file=sys.stderr)
            return 1
    client = UdsClient(SimTransport(SimEcu(algorithm=algo, level=args.level)))
    print("\nSimulated run (in-process ECU, nothing leaves the process):")
    try:
        log = execute_plan(client, plan, block, algorithm=algo)
    except Exception as e:
        print(f"  simulation error: {e}", file=sys.stderr)
        return 1
    for r in log:
        print(f"  [{'ok' if r.ok else 'FAIL'}] {r.name}"
              + (f"  ({r.detail})" if r.detail else ""))
    print(f"\n{safety.status()}")
    return 0


def cmd_forge(args) -> int:
    import hashlib

    from .forge import (
        ForgeDisabled,
        ForgeError,
        extract_sha1_lax,
        extract_sha1_strict,
        forge_e3,
        forge_status,
        max_ff,
        os2ip,
        rsa_pub,
        vag_block_hash,
        verify_e3,
    )

    def _hx(s):
        s = s.strip()
        if s.startswith("@"):
            return Path(s[1:]).read_bytes()
        return bytes.fromhex(s.lower().replace("0x", "").replace(" ", ""))

    def _mod(s):
        s = s.strip()
        if s.startswith("@"):
            s = Path(s[1:]).read_text(encoding="utf-8")
        return int(s.lower().replace("0x", "").replace(" ", "").replace("\n", ""), 16)

    def _digest(require=True):
        if args.digest:
            d = _hx(args.digest)
            if len(d) != 20:
                raise ValueError(f"--digest must be a 20-byte SHA-1 (got {len(d)})")
            return d
        if args.block is not None and args.data:
            data = Path(args.data).read_bytes()
            return vag_block_hash(args.block, args.length or len(data), data)
        if require:
            raise ValueError("need --digest HEX, or --block N [--length L] --data FILE")
        return None

    if args.action == "status":
        print(forge_status())
        print(f"Max 0xFF padding bytes (RSA-1024 / SHA-1): {max_ff(128)}  — a "
              "conformant verifier requires >= 8, so is NOT forgeable with e=3.")
        print("The forge targets a NON-CONFORMANT e=3 verifier; whether a given ECU "
              "bootloader is lax enough is unconfirmed — test a real signature oracle.")
        return 0

    if args.action == "verify":
        if not args.modulus or not args.sig:
            print("ERROR: `forge verify` needs --modulus and --sig", file=sys.stderr)
            return 1
        try:
            n, sig, digest = _mod(args.modulus), _hx(args.sig), _digest(require=False)
        except (ValueError, OSError) as e:
            print(f"ERROR: {e}", file=sys.stderr)
            return 1
        em = rsa_pub(sig, n, 3)
        lax, strict = extract_sha1_lax(em), extract_sha1_strict(em)
        print(f"modulus:     {n.bit_length()}-bit, e=3")
        print(f"sig^3 head:  {em[:16].hex()}")
        print(f"embedded hash (lax parse):  {lax.hex() if lax else '-'}")
        print(f"conformant parse:           {strict.hex() if strict else '- (non-conformant)'}")
        if digest is not None:
            print(f"lax verifier accepts:       {lax == digest}")
            print(f"strict verifier accepts:    {strict == digest}")
            return 0 if lax == digest else 1
        return 0 if lax is not None else 1

    if args.action == "self-test":
        import secrets
        n = (1 << 1023) | secrets.randbits(1022) | 1
        digest = hashlib.sha1(b"lambotool forge self-test").digest()
        try:
            sig = forge_e3(digest, modulus=n, ff=args.ff, arm=args.arm)
        except ForgeDisabled as e:
            print(f"GATED: {e}\n{forge_status()}", file=sys.stderr)
            return 1
        cube = os2ip(sig) ** 3
        print("Forged an e=3 signature against a random 1024-bit modulus:")
        print(f"  lax verifier accepts:     {verify_e3(sig, n, digest)}")
        print(f"  strict verifier rejects:  {not verify_e3(sig, n, digest, strict=True)}")
        print(f"  s^3 < n (no wrap):        {cube < n}")
        print(f"  block head:               {rsa_pub(sig, n)[:12].hex()}")
        return 0

    # sign
    try:
        n = _mod(args.modulus) if args.modulus else None
        digest = _digest()
    except (ValueError, OSError) as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1
    n_bytes = (n.bit_length() + 7) // 8 if n else 128
    try:
        sig = forge_e3(digest, modulus=n, n_bytes=n_bytes, ff=args.ff, arm=args.arm)
    except ForgeDisabled as e:
        print(f"GATED: {e}\n{forge_status()}", file=sys.stderr)
        return 1
    except ForgeError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1
    print(f"hash:     {digest.hex()}")
    print(f"forged signature ({len(sig)} bytes, e=3):\n  {sig.hex()}")
    if n is not None:
        print(f"  lax verifier accepts: {verify_e3(sig, n, digest)}   "
              f"strict: {verify_e3(sig, n, digest, strict=True)}")
    if args.out:
        Path(args.out).write_bytes(sig)
        print(f"  -> {args.out}")
    print("\nForged for a NON-CONFORMANT e=3 verifier, no private key used. A "
          "conformant verifier rejects it; confirm on a real signature oracle "
          "before relying on it. Re-sign only your own ECU (off-road / competition).")
    return 0


def cmd_seedkey(args) -> int:
    from .flash.sa2 import (
        SELF_TEST_VECTORS,
        Sa2Error,
        Sa2Key,
        disassemble,
        run_sa2,
        script_from_hex,
    )

    if args.self_test:
        ok = True
        for name, scr, seed, exp in SELF_TEST_VECTORS:
            got = run_sa2(scr, seed)
            ok = ok and got == exp
            print(f"  {name}: seed=0x{seed:08X} -> 0x{got:08X} "
                  f"expect 0x{exp:08X}  {'OK' if got == exp else 'FAIL'}")
        print("SA2 VM self-test:", "OK" if ok else "FAILED")
        return 0 if ok else 1

    if not args.sa2:
        print("ERROR: give an SA2 script with --sa2 <hex|@file> "
              "(or use --self-test)", file=sys.stderr)
        return 1

    spec = args.sa2
    try:
        if spec.startswith("@"):
            spec = Path(spec[1:]).read_text(encoding="utf-8")
        script = script_from_hex(spec)
        algo = Sa2Key(script)
    except (Sa2Error, OSError) as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1

    if args.seed is None or args.disasm:
        print(f"SA2 script ({len(script)} bytes): {script.hex()}")
        for op in disassemble(script):
            print(f"  {op.ip:3d}: {op.mnemonic:4s} {op.text}")

    if args.seed is not None:
        seed = args.seed & 0xFFFFFFFF
        try:
            key = algo.compute_key(seed.to_bytes(4, "big"), args.level)
        except Sa2Error as e:
            print(f"ERROR: {e}", file=sys.stderr)
            return 1
        print(f"seed 0x{seed:08X} -> key 0x{int.from_bytes(key, 'big'):08X}")

    print("\nSA2 is VAG session-unlock auth only (it signs nothing); it applies "
          "to a unit whose container carries an SA2 script. 470909049 is not SA2.")
    return 0


def cmd_label(args) -> int:
    import json

    from .calib.fr import FR_ARCHETYPES, apply_labels, classify_map
    from .calib.mapdef import MapSet

    if args.list:
        print("Funktionsrahmen archetype conventions "
              "(KF=map, KL=curve; rpm×load unless noted):")
        for a in FR_ARCHETYPES:
            axes = "×".join(x for x in (a.x_axis, a.y_axis) if x)
            print(f"  {a.key:10s} {a.kind:6s} {a.klass:9s} {a.unit:10s} "
                  f"{axes:14s} {a.name}")
        if not args.file:
            return 0

    if not args.file:
        print("ERROR: a maps.json is required (or use --list alone)",
              file=sys.stderr)
        return 1
    try:
        ms = MapSet.load_json(args.file)
    except Exception as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1

    if args.apply:
        raw = json.loads(Path(args.apply).read_text(encoding="utf-8"))
        labels = {int(k, 16) if isinstance(k, str) else int(k): v
                  for k, v in raw.items()}
        n = apply_labels(ms, labels)
        out = args.out or args.file
        ms.save_json(out)
        print(f"labelled {n} map(s) from {args.apply}; wrote {out}")
        return 0

    # default / --suggest: print geometry-based suggestions
    print(f"{len(ms.maps)} map(s) in {args.file}:")
    for m in ms.maps[:args.limit]:
        klass, keys = classify_map(m)
        geom = "scalar" if m.kind == "scalar" else f"{m.rows}x{m.cols}"
        shortlist = ", ".join(keys[:5]) + ("…" if len(keys) > 5 else "")
        print(f"  @0x{m.address:06X} {m.dtype:3s} {geom:7s} -> {klass}")
        if args.suggest:
            print(f"        candidates: {shortlist}")
    return 0


def cmd_exportxdf(args) -> int:
    from .calib.mapdef import MapSet
    ms = MapSet.load_json(args.defs)
    if args.image:
        from .calib.image import EngineImage
        ms.image_size = EngineImage.load(args.image).device_size
    out = args.out or str(Path(args.defs).with_suffix(".xdf"))
    Path(out).write_text(ms.to_xdf(), encoding="utf-8")
    print(f"wrote {out}  ({len(ms.maps)} items)")
    return 0


# ── entry point ───────────────────────────────────────────────────────────────

def main(argv=None) -> int:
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

    s = sub.add_parser("maps", help="Show a cal image header; list maps from a defs file")
    s.add_argument("image")
    s.add_argument("--defs", help="map-definition JSON to list/read against the image")

    s = sub.add_parser("diff", help="Differential map discovery across cal variants")
    s.add_argument("paths", nargs="+", metavar="path",
                   help="SGO/.bin files or a directory of them (same base PN)")
    s.add_argument("--json", help="write candidate map defs to this JSON")
    s.add_argument("--gap", type=int, default=8,
                   help="merge varying bytes separated by <= this many bytes (default 8)")
    s.add_argument("--min-len", type=int, default=2, dest="min_len",
                   help="ignore varying runs shorter than this (default 2)")
    s.add_argument("--skip-header", type=int, default=0x200, dest="skip_header",
                   help="ignore the first N cal bytes (identity/structural header; default 512)")

    s = sub.add_parser("corroborate", help="Corroborate structural map shape "
                                           "against cross-variant variation (confirmed maps)")
    s.add_argument("paths", nargs="+", metavar="path",
                   help="SGO/.bin files or a directory of same-build variants")
    s.add_argument("--json", help="write the corroborated map defs to this JSON")
    s.add_argument("--data-dtype", default="u16", dest="data_dtype",
                   help="element type for table data (default u16)")
    s.add_argument("--min-axis", type=int, default=6, dest="min_axis",
                   help="minimum axis length (default 6)")
    s.add_argument("--max-axis", type=int, default=40, dest="max_axis",
                   help="maximum axis length (default 40)")
    s.add_argument("--include-fixed", action="store_true", dest="include_fixed",
                   help="also include the constant (never-tuned) structural tables")
    s.add_argument("--limit", type=int, default=25, help="confirmed rows to print")

    s = sub.add_parser("findmaps", help="Find candidate 2D/3D maps in ONE image "
                                        "(structural axis/table detection, no variants)")
    s.add_argument("image")
    s.add_argument("--json", help="write candidate map defs to this JSON")
    s.add_argument("--data-dtype", default="u16", dest="data_dtype",
                   help="element type for table data (default u16)")
    s.add_argument("--min-axis", type=int, default=6, dest="min_axis",
                   help="minimum axis length (default 6)")
    s.add_argument("--max-axis", type=int, default=40, dest="max_axis",
                   help="maximum axis length (default 40)")
    s.add_argument("--no-scale", action="store_true", dest="no_scale",
                   help="do not guess axis units / scaling")
    s.add_argument("--a2l", metavar="FILE",
                   help="confirm discovered maps against an A2L/DAMOS by address "
                        "(adopts the real names / scaling / units)")
    s.add_argument("--addr-base", default="0x0", dest="addr_base",
                   help="subtract this from A2L addresses when matching (e.g. 0x80000000)")
    s.add_argument("--addr-tol", default="0", dest="addr_tol",
                   help="match within this many bytes (default: exact)")
    s.add_argument("--tree", action="store_true",
                   help="cluster the candidates into a browsable function tree")
    s.add_argument("--tree-gap", default="0x40", dest="tree_gap",
                   help="region split gap for --tree (default 0x40)")
    s.add_argument("--confirm-code", action="store_true", dest="confirm_code",
                   help="confirm maps with the Book-E code-pointer analysis "
                        "(boost/mark maps the code references)")
    s.add_argument("--code-tol", default="0", dest="code_tol",
                   help="code-pointer match tolerance in bytes (default: exact)")
    s.add_argument("--limit", type=int, default=30, help="rows to print")

    s = sub.add_parser("export-xdf", help="Export a map-definition JSON to TunerPro XDF")
    s.add_argument("defs")
    s.add_argument("--out", "-o", help="output .xdf path (default: <defs>.xdf)")
    s.add_argument("--image", help="image to size the XDF region to (optional)")

    s = sub.add_parser("checksum", help="Show the boot header / copy table and "
                                        "compute (and optionally locate) checksums")
    s.add_argument("image")
    s.add_argument("--scan", action="store_true",
                   help="search the image for a stored word matching each checksum")
    s.add_argument("--algo", help="restrict to one algorithm (default: all)")

    s = sub.add_parser("analyze", help="Locate the CRC facility in the code bank "
                                       "(optional Capstone disassembly)")
    s.add_argument("image")
    s.add_argument("--disasm", metavar="HEXADDR",
                   help="disassemble at this hex file offset (needs Capstone)")
    s.add_argument("--count", type=int, default=32,
                   help="instructions to disassemble (default 32)")

    s = sub.add_parser("platform", help="Fingerprint the ECU platform "
                                        "(Marelli/Campi, Bosch MED9, TriCore)")
    s.add_argument("files", nargs="+", metavar="file.sgo")
    s.add_argument("--verbose", "-v", action="store_true",
                   help="full evidence per file even when classifying several")

    s = sub.add_parser("a2l", help="Import an A2L/DAMOS description into map defs")
    s.add_argument("file")
    s.add_argument("--json", help="write imported map defs to this JSON")
    s.add_argument("--xdf", help="write a TunerPro XDF of the imported maps")
    s.add_argument("--endian", choices=["be", "le"],
                   help="force byte order (default: infer from addresses)")
    s.add_argument("--limit", type=int, default=15, help="sample maps to print")

    s = sub.add_parser("odx", help="Read an ODX-F flash container (structure + "
                                   "security; decode BCB; raw extract; dump match)")
    s.add_argument("file")
    s.add_argument("--decode", action="store_true",
                   help="decompress BCB Type1 (method-11) FLASHDATA to plaintext "
                        "TriCore flash (MED17/EDC17); verifies each container [CHECKSUM]")
    s.add_argument("--image", metavar="OUT.bin",
                   help="with --decode: assemble the decoded blocks into a device "
                        ".bin at their flash addresses (implies --decode)")
    s.add_argument("-d", "--outdir", metavar="DIR",
                   help="with --decode/--reencode: write each (re)decoded block here")
    s.add_argument("--reencode", metavar="EDITED_BIN",
                   help="re-encode BCB blocks from an edited device image (the --image "
                        "output, edited): corrects each container [CHECKSUM], self-verifies")
    s.add_argument("--reforce", action="store_true",
                   help="with --reencode/--repack: restore each block's canonical full "
                        "CRC-32 by patching its trailer fixup bytes (MED17/EDC17 internal)")
    s.add_argument("--repack", metavar="EDITED_BIN",
                   help="rebuild from an edited device image: re-encode every block, fix "
                        "FW-CHECKSUMs/sizes, verify, and write the chosen --format to "
                        "--out. This ODX input may be .odx or .frf")
    s.add_argument("--out", "-o", metavar="OUT",
                   help="output path for --repack (format inferred from its extension "
                        "unless --format is set; default: <file>.repack.<fmt>)")
    s.add_argument("--format", choices=["bin", "odx", "frf"],
                   help="repack output tap: bin = corrected device image (bench / "
                        "boot-mode / BDM); odx = ODX-F container (ODX-aware flashers / "
                        "inspection); frf = OEM-shaped (ODIS). Default: match the input")
    s.add_argument("--no-sidecar", action="store_true",
                   help="with --repack / --decode --image: don't write the "
                        "<output>.lambo.json provenance sidecar (block map + checksum "
                        "method/width + source container, for a later --repack of a .bin)")
    s.add_argument("--template", metavar="FRF_OR_ODX",
                   help="base .frf/.odx container when the positional FILE is an edited "
                        ".bin; if omitted it is taken from the bin's .lambo.json sidecar")
    s.add_argument("--resign", action="store_true",
                   help="with --repack: forge each RSA-signed block's signature (e=3) "
                        "into the ODX (needs --modulus + --arm; no-op on checksum-only "
                        "containers like most MED17 petrol)")
    s.add_argument("--modulus", metavar="HEX", help="RSA public modulus for --resign")
    s.add_argument("--ff", type=int, default=1,
                   help="0xFF padding bytes for the forged signature (default 1)")
    s.add_argument("--arm", action="store_true",
                   help="required with --resign (plus the LAMBOTOOL_FORGE env latch)")
    s.add_argument("--mask",
                   help="force the BCB XOR mask: ASCII text or hex:AABB.. "
                        "(default: auto — known masks, then derive)")
    s.add_argument("--extract", metavar="DIR",
                   help="write each datablock's raw payload to DIR (may be encrypted)")
    s.add_argument("--match", metavar="DUMP",
                   help="locate each block's plaintext in a flash DUMP (.hex/.bin) "
                        "via the plaintext CRC — no key, no decryption")
    s.add_argument("--base", default="0x0",
                   help="base address for a raw .bin dump (default 0x0)")
    s.add_argument("--step", default="0x4000",
                   help="dump scan stride for --match (default 0x4000)")
    s.add_argument("--recover", metavar="DIR",
                   help="with --match: write the recovered plaintext of matched blocks to DIR")

    s = sub.add_parser("tricore", help="Load a TriCore/AURIX dump (.hex/.bin); "
                                       "map it; optional disassembly")
    s.add_argument("file")
    s.add_argument("--base", default="0x80000000",
                   help="base address for a raw .bin (default 0x80000000 PFLASH)")
    s.add_argument("--disasm", metavar="HEXADDR",
                   help="disassemble at this address (needs Capstone TriCore)")
    s.add_argument("--isa", default="162",
                   choices=["110", "120", "130", "131", "160", "161", "162"],
                   help="TriCore ISA: 162=AURIX/MG1 (default), 131=TC1797/MED17.1")
    s.add_argument("--count", type=int, default=32,
                   help="instructions to disassemble (default 32)")

    s = sub.add_parser("med9", help="Read/decode MED9 BCB Type1 blocks from an SGO "
                                    "(fmt 0x11); --decode decompresses to flash")
    s.add_argument("file")
    s.add_argument("--decode", action="store_true",
                   help="decompress the BCB Type1 payload to plaintext flash "
                        "(verifies the BCB + SGO checksums)")
    s.add_argument("-d", "--outdir",
                   help="write each decoded block as a .bin here (implies --decode)")
    s.add_argument("--image",
                   help="assemble decoded blocks into a device .bin at their flash "
                        "addresses (implies --decode)")
    s.add_argument("--mask",
                   help="force the XOR mask: ASCII text or hex:AABB.. "
                        "(default: auto — known masks, then derive)")
    s.add_argument("--reencode", metavar="EDITED_BIN",
                   help="re-encode blocks from an edited device image (the --image "
                        "output, edited): corrects each BCB [CHECKSUM], self-verifies, "
                        "writes corrected blocks to -d DIR, reports the SGO CRC")

    s = sub.add_parser("flash", help="Phase 3 scaffolding: UDS reflash plan / "
                                     "simulated run (flashing is DISABLED)")
    s.add_argument("action", choices=["status", "plan", "sim"],
                   help="status: show the write-safety gate; plan: print the UDS "
                        "reflash sequence for an image slice; sim: run it against "
                        "an in-process simulated ECU (offline)")
    s.add_argument("image", nargs="?", help="device .bin (for plan / sim)")
    s.add_argument("--address", default="0x0",
                   help="flash/file address of the block (default 0x0)")
    s.add_argument("--size", help="block size in bytes (default: to end of file)")
    s.add_argument("--chunk", default="0x400",
                   help="TransferData block size (default 0x400)")
    s.add_argument("--level", type=lambda x: int(x, 0), default=1,
                   help="SecurityAccess level (default 1)")
    s.add_argument("--sa2", metavar="HEX|@FILE",
                   help="use a real VAG SA2 seed->key script for the simulated "
                        "unlock (default: illustrative XOR key)")

    s = sub.add_parser("forge", help="Forge a VAG e=3 flash signature (GATED; only "
                                     "a non-conformant verifier accepts it)")
    s.add_argument("action", choices=["status", "verify", "sign", "self-test"],
                   help="status: gate state + limits; verify: check a signature "
                        "against a public modulus; sign: forge one (needs --arm); "
                        "self-test: forge+verify against a random modulus")
    s.add_argument("--modulus", metavar="HEX|@FILE",
                   help="RSA public modulus in hex (e=3 assumed)")
    s.add_argument("--sig", metavar="HEX|@FILE", help="signature to --verify")
    s.add_argument("--digest", metavar="HEX", help="20-byte SHA-1 hash to sign/verify")
    s.add_argument("--block", type=lambda x: int(x, 0), metavar="N",
                   help="VAG block number (ODX SOURCE-START-ADDRESS) for the preimage")
    s.add_argument("--length", type=lambda x: int(x, 0), default=0,
                   help="UNCOMPRESSED-SIZE for the preimage (default: len of --data)")
    s.add_argument("--data", metavar="FILE",
                   help="plaintext block file for the preimage SHA1(block||len||data)")
    s.add_argument("--ff", type=int, default=1,
                   help="0xFF padding bytes in the forged block (default 1; max ~5)")
    s.add_argument("--arm", action="store_true",
                   help="required to actually forge, with the LAMBOTOOL_FORGE env latch")
    s.add_argument("--out", "-o", help="write the forged signature (raw bytes) here")

    s = sub.add_parser("seedkey", help="Compute a VAG SA2 SecurityAccess key from "
                                       "a 0x27 seed (session-unlock auth only)")
    s.add_argument("--sa2", metavar="HEX|@FILE",
                   help="SA2 script as hex, or @path to a file of hex (from a "
                        "unit's ODX/FRF SECURITY-METHOD=SA2 element)")
    s.add_argument("--seed", type=lambda x: int(x, 0), metavar="0xSEED",
                   help="4-byte seed (hex) to turn into the unlock key")
    s.add_argument("--level", type=lambda x: int(x, 0), default=1,
                   help="SecurityAccess level (for display; default 1)")
    s.add_argument("--disasm", action="store_true",
                   help="print the SA2 disassembly even when --seed is given")
    s.add_argument("--self-test", dest="self_test", action="store_true",
                   help="run the public SA2 reference vectors and exit")

    s = sub.add_parser("label", help="Suggest / apply Funktionsrahmen labels on "
                                     "discovered maps")
    s.add_argument("file", nargs="?", help="map-definition JSON (from `diff`)")
    s.add_argument("--list", action="store_true",
                   help="print the FR archetype convention table")
    s.add_argument("--suggest", action="store_true",
                   help="print archetype candidates per map")
    s.add_argument("--apply", metavar="LABELS.JSON",
                   help="apply an {address: FR-key} label map and save")
    s.add_argument("--out", help="output JSON for --apply (default: in place)")
    s.add_argument("--limit", type=int, default=30, help="maps to print")

    args = p.parse_args(argv)
    if not args.command:
        p.print_help()
        return 0

    return {
        "identify": cmd_identify,
        "extract": cmd_extract,
        "catalog": cmd_catalog,
        "classify": cmd_classify,
        "maps": cmd_maps,
        "diff": cmd_diff,
        "corroborate": cmd_corroborate,
        "findmaps": cmd_findmaps,
        "export-xdf": cmd_exportxdf,
        "checksum": cmd_checksum,
        "analyze": cmd_analyze,
        "platform": cmd_platform,
        "a2l": cmd_a2l,
        "odx": cmd_odx,
        "tricore": cmd_tricore,
        "med9": cmd_med9,
        "flash": cmd_flash,
        "forge": cmd_forge,
        "seedkey": cmd_seedkey,
        "label": cmd_label,
    }[args.command](args)


if __name__ == "__main__":
    sys.exit(main())
