"""
lambotool.forge.rsa
===================
Clean-room RSA / PKCS#1 v1.5 primitives for inspecting and forging the VAG flash
signature: **RSA-1024, public exponent e=3, EMSA-PKCS1-v1_5, SHA-1** over
``BE32(block#) || BE32(len) || data`` (block# = ODX SOURCE-START-ADDRESS,
len = UNCOMPRESSED-SIZE). Pure standard library, re-derived from the public
definitions in RFC 8017 and Bleichenbacher's 2006 low-exponent forgery — no
third-party code.

Nothing here holds or recovers a private key. :func:`verify_e3` checks a
signature against a *public* modulus; the forge that produces such a signature
lives in :mod:`lambotool.forge.e3` and is gated.
"""

from __future__ import annotations

import hashlib
import struct
from typing import Optional

# SHA-1 DigestInfo prefix (RFC 8017 EMSA-PKCS1-v1_5): the DER AlgorithmIdentifier
# for id-sha1 and the OCTET STRING header, immediately preceding the 20-byte hash.
SHA1_DIGESTINFO = bytes.fromhex("3021300906052b0e03021a05000414")  # 15 bytes
SHA1_LEN = 20


def i2osp(x: int, length: int) -> bytes:
    """Integer -> big-endian octet string of exactly ``length`` bytes."""
    if x < 0 or x.bit_length() > 8 * length:
        raise ValueError("integer does not fit the requested length")
    return x.to_bytes(length, "big")


def os2ip(b: bytes) -> int:
    """Big-endian octet string -> integer."""
    return int.from_bytes(b, "big")


def icbrt(n: int) -> int:
    """Floor integer cube root of ``n >= 0`` (exact, no floating point)."""
    if n < 0:
        raise ValueError("icbrt of a negative number")
    if n == 0:
        return 0
    x = 1 << ((n.bit_length() + 2) // 3)        # an over-estimate of cbrt(n)
    while True:
        y = (2 * x + n // (x * x)) // 3          # Newton iteration
        if y >= x:
            return x
        x = y


def vag_block_hash(block_no: int, length: int, data: bytes) -> bytes:
    """``SHA-1( BE32(block_no) || BE32(length) || data )`` — the VAG flash
    signature preimage. ``block_no`` is the ODX SOURCE-START-ADDRESS, ``length``
    the UNCOMPRESSED-SIZE of the (plaintext) block."""
    h = hashlib.sha1()
    h.update(struct.pack(">II", block_no & 0xFFFFFFFF, length & 0xFFFFFFFF))
    h.update(data)
    return h.digest()


def emsa_pkcs1v15_sha1(digest: bytes, em_len: int) -> bytes:
    """The strict EMSA-PKCS1-v1_5 block a *conformant* verifier reconstructs:
    ``00 01 [FF * ps] 00 || DigestInfo || digest`` filling ``em_len`` bytes
    (ps >= 8). This is what the forge deliberately cannot reproduce for e=3."""
    if len(digest) != SHA1_LEN:
        raise ValueError("SHA-1 digest must be 20 bytes")
    t = SHA1_DIGESTINFO + digest
    ps = em_len - len(t) - 3
    if ps < 8:
        raise ValueError("em_len too small for a conformant encoding")
    return b"\x00\x01" + b"\xFF" * ps + b"\x00" + t


def rsa_pub(sig: bytes, modulus: int, e: int = 3) -> bytes:
    """The verifier's view of a signature: ``sig^e mod modulus`` as a big-endian
    block the byte-width of the modulus."""
    em_int = pow(os2ip(sig), e, modulus)
    return i2osp(em_int, (modulus.bit_length() + 7) // 8)


def extract_sha1_lax(em: bytes) -> Optional[bytes]:
    """Parse a decoded block the **lax** (Bleichenbacher'06 / "BERserk") way: find
    ``00 01``, skip the 0xFF run of *any* length (>= 1), a ``00``, then the SHA-1
    DigestInfo, and return the 20 bytes after it — **ignoring anything that
    trails**. Returns ``None`` if that structure is absent. This models the
    non-conformant verifier the forge targets."""
    if len(em) < 2 or em[0] != 0x00 or em[1] != 0x01:
        return None
    i, run = 2, 0
    while i < len(em) and em[i] == 0xFF:
        i += 1
        run += 1
    if run == 0 or i >= len(em) or em[i] != 0x00:
        return None
    i += 1
    if em[i:i + len(SHA1_DIGESTINFO)] != SHA1_DIGESTINFO:
        return None
    h = em[i + len(SHA1_DIGESTINFO):i + len(SHA1_DIGESTINFO) + SHA1_LEN]
    return h if len(h) == SHA1_LEN else None


def extract_sha1_strict(em: bytes) -> Optional[bytes]:
    """Parse the **conformant** EMSA-PKCS1-v1_5 way: ``>= 8`` bytes of 0xFF padding
    and the hash flush to the very end, nothing trailing. Returns the hash or
    ``None`` — a forged e=3 block fails this."""
    if len(em) < 2 or em[0] != 0x00 or em[1] != 0x01:
        return None
    i, run = 2, 0
    while i < len(em) and em[i] == 0xFF:
        i += 1
        run += 1
    if run < 8 or i >= len(em) or em[i] != 0x00:
        return None
    rest = em[i + 1:]
    if len(rest) != len(SHA1_DIGESTINFO) + SHA1_LEN:
        return None
    if rest[:len(SHA1_DIGESTINFO)] != SHA1_DIGESTINFO:
        return None
    return rest[len(SHA1_DIGESTINFO):]


def verify_e3(sig: bytes, modulus: int, expected: bytes, *, strict: bool = False) -> bool:
    """True if ``sig`` is accepted for SHA-1 hash ``expected`` under public
    ``modulus`` (e=3). ``strict`` uses the conformant parser; the default lax
    parser models the non-conformant verifier the forge targets."""
    em = rsa_pub(sig, modulus, 3)
    got = extract_sha1_strict(em) if strict else extract_sha1_lax(em)
    return got is not None and got == expected
