"""
lambotool.forge
===============
Clean-room RSA-e3 flash-signature **forge** for the VAG / Bosch signed-flash
scheme (RSA-1024, e=3, EMSA-PKCS1-v1_5, SHA-1 over ``BE32(block#) ||
BE32(len) || data``).

- :mod:`lambotool.forge.rsa` — RSA / PKCS#1 v1.5 primitives and ``verify_e3``
  (checks a signature against a *public* modulus; no private key).
- :mod:`lambotool.forge.e3` — the e=3 low-exponent forgery (Bleichenbacher 2006 /
  "BERserk"): fabricates a signature a *non-conformant* verifier accepts.
- :mod:`lambotool.forge.safety` — the arm gate; forging is off unless compiled
  in, the env latch is set, and the caller passes ``arm=True``.

The forge exists so an owner can re-sign their **own** ECU's edited calibration
for off-road / competition use. It uses no private key, recovers no key, and
produces a signature a **conformant** verifier rejects — whether a given ECU
bootloader is lax enough to accept it is unconfirmed.
"""

from __future__ import annotations

from .e3 import ForgeError, forge_e3, forge_vag_e3, max_ff
from .rsa import (
    SHA1_DIGESTINFO,
    SHA1_LEN,
    emsa_pkcs1v15_sha1,
    extract_sha1_lax,
    extract_sha1_strict,
    i2osp,
    icbrt,
    os2ip,
    rsa_pub,
    vag_block_hash,
    verify_e3,
)
from .safety import ForgeDisabled, forge_enabled, require_forge_allowed
from .safety import status as forge_status

__all__ = [
    "ForgeDisabled", "ForgeError", "SHA1_DIGESTINFO", "SHA1_LEN",
    "emsa_pkcs1v15_sha1", "extract_sha1_lax", "extract_sha1_strict",
    "forge_e3", "forge_enabled", "forge_status", "forge_vag_e3", "i2osp",
    "icbrt", "max_ff", "os2ip", "require_forge_allowed", "rsa_pub",
    "vag_block_hash", "verify_e3",
]
