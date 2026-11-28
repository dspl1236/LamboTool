"""
lambotool.frf
=============
Reader/writer for the **FRF** wrapper VAG ships ODX-F flash containers in.

An ``.frf`` is a ZIP of one ``.odx`` under a keystream-XOR obfuscation keyed by
the public universal ``frf.key`` (the same format our MIT ``vag-tcu-tools``
reads). The keystream evolves only from the key and the byte position — never
from the data — so the transform is **its own inverse**: the same XOR both
unwraps and re-wraps. :func:`unwrap_frf` turns a ``.frf`` into the inner ODX
text; :func:`wrap_frf` ZIPs an ODX back into a ``.frf``.

Re-derived from the format; ``frf.key`` is the public universal key, bundled as
``data/frf.key`` (no firmware, no per-vehicle secret — a container de-obfuscation
key, as in vag-tcu-tools).
"""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

ZIP_MAGIC = b"PK\x03\x04"
_KEY_PATH = Path(__file__).resolve().parent / "data" / "frf.key"
_KEY_CACHE: bytes | None = None


class FrfError(RuntimeError):
    """Raised when an FRF cannot be unwrapped / re-wrapped."""


def _key() -> bytes:
    global _KEY_CACHE
    if _KEY_CACHE is None:
        try:
            _KEY_CACHE = _KEY_PATH.read_bytes()
        except OSError as e:
            raise FrfError(f"frf.key not found at {_KEY_PATH}: {e}") from e
        if not _KEY_CACHE:
            raise FrfError("frf.key is empty")
    return _KEY_CACHE


def frf_xor(data: bytes) -> bytes:
    """Apply the FRF keystream XOR. The keystream depends only on the key and the
    byte position, so this is self-inverse: ``frf_xor(frf_xor(x)) == x`` — it both
    de-obfuscates an ``.frf`` and re-obfuscates a ZIP into one."""
    key = _key()
    klen = len(key)
    out = bytearray(len(data))
    ki = 0
    fs = 0
    ss = 1
    for i, b in enumerate(data):
        kb = key[ki]
        fs = ((fs + kb) * 3) & 0xFF
        out[i] = b ^ (fs ^ 0xFF ^ ss ^ kb)
        ss = ((ss + 1) * fs) & 0xFF
        ki += 1
        if ki == klen:
            ki = 0
    return bytes(out)


def looks_like_frf(data: bytes) -> bool:
    """True if ``data`` is an FRF — its keystream XOR decodes to a ZIP header."""
    if len(data) < 4:
        return False
    try:
        return frf_xor(data[:4]) == ZIP_MAGIC
    except FrfError:
        return False


def _odx_name(names: list) -> str:
    for n in names:
        if n.lower().endswith(".odx"):
            return n
    if names:
        return names[0]
    raise FrfError("no entry inside the FRF ZIP")


def unwrap_frf(frf_bytes: bytes) -> bytes:
    """``.frf`` bytes -> the inner ODX XML bytes (de-obfuscate, then unzip)."""
    dec = frf_xor(frf_bytes)
    if dec[:4] != ZIP_MAGIC:
        raise FrfError("decoded FRF is not a ZIP (not an FRF, or wrong key)")
    with zipfile.ZipFile(io.BytesIO(dec)) as z:
        return z.read(_odx_name(z.namelist()))


def frf_odx_name(frf_bytes: bytes) -> str:
    """The entry name of the ODX inside an ``.frf`` (for re-wrapping under the same
    name). Raises :class:`FrfError` if it is not a valid FRF."""
    dec = frf_xor(frf_bytes)
    if dec[:4] != ZIP_MAGIC:
        raise FrfError("not an FRF")
    with zipfile.ZipFile(io.BytesIO(dec)) as z:
        return _odx_name(z.namelist())


def wrap_frf(odx_bytes: bytes, *, arcname: str = "flash.odx") -> bytes:
    """ODX XML bytes -> ``.frf`` bytes (ZIP the ODX as ``arcname``, then keystream
    XOR). Round-trips: ``unwrap_frf(wrap_frf(x)) == x``."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(arcname, odx_bytes)
    return frf_xor(buf.getvalue())
