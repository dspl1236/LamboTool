"""
lambotool.flash.securityaccess
==============================
SecurityAccess (UDS service 0x27) seed -> key.

The function that turns an ECU's seed into the unlock key is ECU- and
level-specific and is **not known for 470909049**: we have no diagnostic spec
for it and nothing was recovered from hardware. :func:`algorithm_for` therefore
returns :class:`UnknownSeedKey` for it, which refuses rather than inventing a
key. The small, clearly-illustrative example algorithms here (not any real
ECU's) exist only so the simulated ECU and the tests have a seed/key pair to
exercise the protocol flow.
"""

from __future__ import annotations

from typing import Dict, Protocol, runtime_checkable


class SeedKeyError(RuntimeError):
    """SecurityAccess could not produce a key (unknown algorithm, bad seed …)."""


@runtime_checkable
class SeedKeyAlgorithm(Protocol):
    name: str

    def compute_key(self, seed: bytes, level: int) -> bytes:
        ...


class UnknownSeedKey:
    """Stand-in for an ECU whose SecurityAccess algorithm LamboTool does not
    have. It refuses — it never fabricates a key."""

    name = "unknown"

    def __init__(self, ecu: str = "?") -> None:
        self.ecu = ecu

    def compute_key(self, seed: bytes, level: int) -> bytes:
        raise SeedKeyError(
            f"SecurityAccess algorithm for {self.ecu} (level {level:#04x}) is "
            "unknown; LamboTool does not have it and will not fabricate a key. "
            "Pass an explicit SeedKeyAlgorithm to proceed.")


class XorMaskKey:
    """Illustrative only: key = seed XOR a repeating mask. Not a real ECU's."""

    def __init__(self, mask: bytes, name: str = "xor-mask") -> None:
        if not mask:
            raise ValueError("mask must be non-empty")
        self.mask = bytes(mask)
        self.name = name

    def compute_key(self, seed: bytes, level: int) -> bytes:
        m = (self.mask * (len(seed) // len(self.mask) + 1))[:len(seed)]
        return bytes(a ^ b for a, b in zip(seed, m))


class AddConstantKey:
    """Illustrative only: key = (seed + k) per 32-bit big-endian word."""

    def __init__(self, k: int, name: str = "add-const") -> None:
        self.k = k & 0xFFFFFFFF
        self.name = name

    def compute_key(self, seed: bytes, level: int) -> bytes:
        if len(seed) % 4:
            raise SeedKeyError("AddConstantKey expects a seed length multiple of 4")
        out = bytearray()
        for i in range(0, len(seed), 4):
            w = int.from_bytes(seed[i:i + 4], "big")
            out += ((w + self.k) & 0xFFFFFFFF).to_bytes(4, "big")
        return bytes(out)


# ECU part number -> {access level: algorithm}. 470909049 is deliberately NOT
# here, so algorithm_for() returns UnknownSeedKey for every real ECU today.
REGISTRY: Dict[str, Dict[int, SeedKeyAlgorithm]] = {}


def algorithm_for(ecu: str, level: int) -> SeedKeyAlgorithm:
    """The seed/key algorithm for an ECU + access level, or
    :class:`UnknownSeedKey` when we do not have one."""
    return REGISTRY.get(ecu, {}).get(level, UnknownSeedKey(ecu))
