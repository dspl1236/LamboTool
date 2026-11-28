"""
lambotool.sidecar
=================
A small **provenance sidecar** written beside a decoded device image or a
re-packed container: ``<output>.lambo.json``.

A raw ``.bin`` carries none of the container metadata (block map, addresses,
the per-block checksum method name — ``CRC`` vs ``CRC32`` — and field width,
the canonical CRC-32 targets, the source container and its FRF inner name). The
sidecar records exactly that, so a later ``--repack`` of an edited ``.bin`` can:

* re-force a block's internal CRC-32 (bin -> corrected bin) with no original
  container at all (block map + ``crc32`` target + ``fixup_slot``), and
* locate and *validate* the base ``.frf``/``.odx`` needed to rebuild a full
  container (``source`` + per-block ``offset``/``length``/``checksum_method``/
  ``fw_width_bits``).

It is our own JSON format (stdlib only, no firmware, no secret) — the bin
"remembers where it came from".
"""

from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path
from typing import Any, Dict, Iterable, Optional

from .odx import DEADBEEF, OdxFlash, block_crc32

SIDECAR_VERSION = 1
SIDECAR_SUFFIX = ".lambo.json"


def sidecar_path_for(output_path) -> Path:
    """The sidecar path beside an output file: ``<output>.lambo.json`` (the full
    output name is kept so a ``.bin`` and a ``.frf`` from the same stem don't
    clobber each other's sidecars)."""
    p = Path(output_path)
    return p.with_name(p.name + SIDECAR_SUFFIX)


def find_sidecar(input_path) -> Optional[Path]:
    """The sidecar for an input image, if one sits beside it (``<input>.lambo.json``)."""
    p = sidecar_path_for(input_path)
    return p if p.exists() else None


def build_sidecar(of: OdxFlash, outcomes: Iterable[Any], *, base: int, image: bytes,
                  source_path, from_frf: bool, arcname: str, output_path,
                  fmt: str, reforced: bool = False) -> Dict[str, Any]:
    """Assemble the provenance sidecar for a written image/container.

    ``outcomes`` is the list of decoded BCB blocks (as :func:`lambotool.odx.
    decode_blocks` returns) that make up ``image`` at device ``base``.
    """
    src = Path(source_path)
    try:
        src_sha = hashlib.sha256(src.read_bytes()).hexdigest()
    except OSError:
        src_sha = ""

    blocks = []
    for o in outcomes:
        blk = getattr(o, "block", None)
        if not (getattr(o, "ok", False) and blk is not None
                and getattr(blk, "region_size", 0) > 0):
            continue
        data = o.result.data
        db = o.datablock
        sec = next((s for s in db.security if (s.get("FW-CHECKSUM") or "").strip()), None)
        stored = ((sec or {}).get("FW-CHECKSUM") or "").strip()
        width_bits = (len(stored) * 4) if stored else 16
        nib = max(1, width_bits // 4)
        # full CRC-32 masked to the field's own width (16- or 32-bit) — never
        # truncate a 32-bit FW-CHECKSUM to the low 16 (the width gotcha).
        fw = block_crc32(data) & ((1 << width_bits) - 1)
        blocks.append({
            "short_name": db.short_name or db.id,
            "start_address": f"0x{blk.start_address:08X}",
            "end_address": f"0x{blk.end_address:08X}",
            "offset": blk.start_address - base,
            "length": len(data),
            "flashdata_method": (db.flashdata.method if db.flashdata else "") or "",
            "checksum_method": ((sec or {}).get("method") or "").strip(),
            "fw_checksum": f"{fw:0{nib}X}",
            "fw_width_bits": width_bits,
            "crc32": f"{block_crc32(data):08X}",
            "deadbeef_trailer": len(data) >= 4 and data[-4:] == DEADBEEF,
            "fixup_slot": 16,
        })

    return {
        "lambotool_sidecar": SIDECAR_VERSION,
        "kind": "provenance",
        "created": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "tool": "lambotool",
        "output": {"file": Path(output_path).name, "format": fmt, "reforced": bool(reforced)},
        "source": {
            "file": src.name,
            "path": str(src.resolve()),
            "sha256": src_sha,
            "from_frf": bool(from_frf),
            "arcname": arcname or "",
            "container_format": "frf" if from_frf else "odx",
        },
        "identity": {
            "part_number": of.part_number,
            "revision": of.revision,
            "version": of.version,
            "short_name": of.short_name,
            "tool": of.tool,
            "company": of.company,
        },
        "image": {
            "base": f"0x{base:08X}",
            "size": len(image),
            "sha256": hashlib.sha256(bytes(image)).hexdigest(),
        },
        "blocks": blocks,
    }


def write_sidecar(path, sidecar: Dict[str, Any]) -> None:
    """Write ``sidecar`` as pretty JSON to ``path``."""
    Path(path).write_text(json.dumps(sidecar, indent=2) + "\n", encoding="utf-8")


def load_sidecar(path) -> Dict[str, Any]:
    """Read a sidecar JSON back. Raises the usual :mod:`json` / OS errors."""
    return json.loads(Path(path).read_text(encoding="utf-8"))
