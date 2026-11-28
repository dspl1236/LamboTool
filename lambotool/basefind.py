"""
lambotool.basefind
==================
Resolve the **base container** for an edited ``.bin`` handed to ``odx --repack``,
and validate that the image actually pairs with it.

A raw ``.bin`` carries no container metadata, so to rebuild an ``.odx``/``.frf``
we need the original container. The cascade (first hit wins):

1. ``--template <file.frf|.odx>`` — explicit, always wins.
2. the provenance sidecar beside the bin (``<bin>.lambo.json``): its
   ``source.path`` (where it was decoded from), then ``source.file`` in the
   bin's own directory.
3. none — a bin with a sidecar can still be *internally CRC-corrected* with no
   container (``--format bin``); rebuilding an ``.odx``/``.frf`` then needs
   ``--template``.

The loader is injected so this module stays easy to test.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, List, Optional, Tuple

from .frf import frf_odx_name, looks_like_frf, unwrap_frf
from .sidecar import find_sidecar, load_sidecar

Loader = Callable[[object], Tuple[str, str, bool]]


def default_loader(path) -> Tuple[str, str, bool]:
    """Load a container file -> ``(odx_text, arcname, from_frf)`` (unwraps an FRF,
    else reads the ODX XML)."""
    raw = Path(path).read_bytes()
    if looks_like_frf(raw):
        return unwrap_frf(raw).decode("utf-8", "replace"), frf_odx_name(raw), True
    return raw.decode("utf-8", "replace"), Path(path).name, False


@dataclass
class BaseResolution:
    """Where the base container came from (or that there is none)."""
    odx_text: Optional[str] = None
    arcname: str = ""
    from_frf: bool = False
    source: str = ""          # path / description of the base, "" if none
    how: str = "none"         # "arg" | "sidecar-path" | "sidecar-dir" | "none"
    sidecar: Optional[dict] = None
    note: str = ""


def _load_sidecar_for(bin_path) -> Optional[dict]:
    scp = find_sidecar(bin_path)
    if scp is None:
        return None
    try:
        return load_sidecar(scp)
    except (OSError, ValueError):
        return None


def resolve_base(bin_path, template_arg=None, *, loader: Loader = default_loader
                 ) -> BaseResolution:
    """Resolve the base container for an edited ``.bin`` (see the cascade above)."""
    binp = Path(bin_path)
    sc = _load_sidecar_for(binp)

    # 1. explicit --template
    if template_arg:
        text, arc, frf = loader(template_arg)
        return BaseResolution(text, arc, frf, str(template_arg), "arg", sc)

    # 2. the sidecar's source container (recorded path, then same dir as the bin)
    if sc:
        src = sc.get("source", {}) or {}
        recorded = src.get("path")
        same_dir = str(binp.parent / src["file"]) if src.get("file") else None
        for cand, how in ((recorded, "sidecar-path"), (same_dir, "sidecar-dir")):
            if cand and Path(cand).exists():
                text, arc, frf = loader(cand)
                return BaseResolution(text, arc, frf, str(cand), how, sc)
        return BaseResolution(
            None, src.get("arcname", ""), bool(src.get("from_frf")), "", "none", sc,
            note="sidecar found but its source container is not on disk; pass --template")

    # 3. nothing
    return BaseResolution(None, "", False, "", "none", None,
                          note="no sidecar beside the .bin; pass --template")


def validate_pairing(edited: bytes, *, original_image: Optional[bytes] = None,
                     sidecar: Optional[dict] = None
                     ) -> Tuple[List[str], List[str]]:
    """Sanity-check an edited image against its base before re-packing.

    Returns ``(errors, warnings)``. A size mismatch is a hard error (wrong base,
    or not a device image). An unchanged image, or edits that fall outside the
    known blocks, are warnings.
    """
    errors: List[str] = []
    warnings: List[str] = []

    exp_size = None
    if sidecar and (sidecar.get("image") or {}).get("size"):
        exp_size = sidecar["image"]["size"]
    elif original_image is not None:
        exp_size = len(original_image)
    if exp_size is not None and len(edited) != exp_size:
        errors.append(f"edited image is {len(edited):#x} bytes but the base expects "
                      f"{exp_size:#x} — wrong base container, or not a device image")
        return errors, warnings

    if sidecar and (sidecar.get("image") or {}).get("sha256"):
        if hashlib.sha256(edited).hexdigest() == sidecar["image"]["sha256"]:
            warnings.append("image is byte-identical to the source — no edits to re-pack")

    blocks = (sidecar or {}).get("blocks")
    if original_image is not None and blocks and len(original_image) == len(edited):
        merged = bytearray(original_image)
        for b in blocks:
            lo = b["offset"]
            hi = lo + b["length"]
            merged[lo:hi] = edited[lo:hi]
        if bytes(merged) != edited:
            warnings.append("some edited bytes fall outside the known blocks "
                            "(code / axes / gap) — those are not checksum-corrected")

    return errors, warnings
