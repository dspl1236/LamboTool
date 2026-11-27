"""Clean-room e=3 RSA flash-signature forge.

No firmware, no real keys: a fixed synthetic 1024-bit modulus proves the math
(the forged signature's cube is accepted by a non-conformant verifier, rejected
by a conformant one, and never wraps the modulus). The forge is gated — these
tests arm it via the env latch through monkeypatch.
"""

from __future__ import annotations

import hashlib
import struct

import pytest

from lambotool.forge import (
    SHA1_DIGESTINFO,
    ForgeDisabled,
    ForgeError,
    emsa_pkcs1v15_sha1,
    extract_sha1_lax,
    extract_sha1_strict,
    forge_e3,
    forge_vag_e3,
    icbrt,
    max_ff,
    os2ip,
    rsa_pub,
    vag_block_hash,
    verify_e3,
)
from lambotool.forge.safety import ENV_LATCH, ENV_TOKEN

# A fixed 1024-bit odd modulus (top bit set). s^3 of a forgery is ~2^1008, well
# under any 1024-bit modulus, so this stands in for a real e=3 public key.
N = (1 << 1023) | 0x9E3779B97F4A7C15D1B54A32E6F0ABCD | 1


@pytest.fixture
def armed(monkeypatch):
    monkeypatch.setenv(ENV_LATCH, ENV_TOKEN)


# ── primitives ───────────────────────────────────────────────────────────────

def test_icbrt_is_exact():
    assert icbrt(0) == 0
    assert icbrt(27) == 3
    assert icbrt(26) == 2
    for x in (1, 2, 7, 1000, 10 ** 30, (1 << 341) + 5):
        r = icbrt(x)
        assert r ** 3 <= x < (r + 1) ** 3


def test_vag_preimage_matches_hashlib():
    data = b"abc" * 100
    want = hashlib.sha1(struct.pack(">II", 1, len(data)) + data).digest()
    assert vag_block_hash(1, len(data), data) == want


def test_conformant_encoding_round_trips():
    d = hashlib.sha1(b"x").digest()
    em = emsa_pkcs1v15_sha1(d, 128)
    assert len(em) == 128 and em[:2] == b"\x00\x01"
    assert em.endswith(SHA1_DIGESTINFO + d)
    assert extract_sha1_strict(em) == d
    assert extract_sha1_lax(em) == d


# ── the gate ─────────────────────────────────────────────────────────────────

def test_gate_refuses_without_env(monkeypatch):
    monkeypatch.delenv(ENV_LATCH, raising=False)
    with pytest.raises(ForgeDisabled):
        forge_e3(hashlib.sha1(b"y").digest(), arm=True)


def test_gate_refuses_without_arm(armed):
    with pytest.raises(ForgeDisabled):
        forge_e3(hashlib.sha1(b"y").digest(), arm=False)


# ── the forge ────────────────────────────────────────────────────────────────

def test_forge_accepts_lax_rejects_strict(armed):
    d = hashlib.sha1(b"med17 calibration").digest()
    for ff in range(1, 5):                         # 1..4 are guaranteed to fit
        sig = forge_e3(d, modulus=N, ff=ff, arm=True)
        assert len(sig) == 128
        assert verify_e3(sig, N, d) is True                 # non-conformant accepts
        assert verify_e3(sig, N, d, strict=True) is False   # conformant rejects
        assert os2ip(sig) ** 3 < N                          # never wraps the modulus


def test_forged_block_has_pkcs1_prefix(armed):
    d = hashlib.sha1(b"head").digest()
    em = rsa_pub(forge_e3(d, modulus=N, ff=1, arm=True), N, 3)
    assert em[:3] == b"\x00\x01\xFF"
    assert em[3] == 0x00
    assert em[4:4 + len(SHA1_DIGESTINFO)] == SHA1_DIGESTINFO


def test_wrong_hash_is_not_accepted(armed):
    d = hashlib.sha1(b"a").digest()
    sig = forge_e3(d, modulus=N, arm=True)
    assert verify_e3(sig, N, d)
    assert not verify_e3(sig, N, hashlib.sha1(b"b").digest())


def test_vag_block_forge_end_to_end(armed):
    data = bytes(range(256)) * 10
    sig = forge_vag_e3(1, len(data), data, modulus=N, arm=True)
    assert verify_e3(sig, N, vag_block_hash(1, len(data), data))


def test_too_much_padding_is_rejected(armed):
    with pytest.raises(ForgeError):
        forge_e3(hashlib.sha1(b"z").digest(), modulus=N, ff=8, arm=True)


def test_max_ff_is_below_conformant_minimum():
    # e=3 / 1024-bit / SHA-1 fits only a few 0xFF bytes — never the 8 a
    # conformant PKCS#1 verifier requires. This is why strict verifiers are safe.
    assert 4 <= max_ff(128) < 8
