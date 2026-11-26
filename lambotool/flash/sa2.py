"""
lambotool.flash.sa2
===================
Clean-room interpreter for the VAG **"SA2"** SecurityAccess seed -> key bytecode.

Background
----------
On VAG-platform ECUs (Bosch / Continental, and the VAG-platform modules of
Lamborghini's own cars — Urus/MLB, shared gateways/TCUs) the UDS service-0x27
programming-unlock seed -> key is not inline arithmetic: it is a tiny stack-machine
bytecode carried as *data* in the unit's flash container (the ODX/FRF
``SECURITY-METHOD=SA2`` ``FW-SIGNATURE`` element) and interpreted by the ECU. Given
that script, the key for any seed is a pure, offline computation — no per-ECU
firmware RE and no hardware.

This module re-implements that stack machine from the documented opcode semantics
(a factual algorithm/format), cross-checked against two **public** SA2 reference
vectors (:data:`SELF_TEST_VECTORS`). It is original MIT code; no third-party source
was copied. It is credited as re-derived from the SA2 opcode semantics / TriCore
ISA, cross-checked against the clean-room ``sa2.py`` in the sibling ``mg1_sa_tools``.

Scope / honesty
---------------
This resolves :class:`~lambotool.flash.securityaccess.UnknownSeedKey` **only for a
unit whose container actually carries an SA2 script**. It does **not** apply to the
Aventador engine ECU ``470909049`` — that is a Marelli MPC5554 PowerPC unit whose
flashdaten are SGO (not VAG FRF/ODX-with-SA2); its seed -> key is not SA2 and stays
unknown. And an SA2 key is **session-unlock authentication only**: it unlocks the
programming session, it signs nothing — it is not the RSA image signature
(``SIG_S``) and not HSM key material. Phase 3 flashing stays disabled regardless
(see :mod:`lambotool.flash.safety`).

The VM
------
One 32-bit register ``R`` (loaded with the seed), a carry bit, and a LIFO stack of
loop frames. Opcodes (immediates are 32-bit big-endian):

======  ====  =========================================================
byte    mnem  effect
======  ====  =========================================================
``81``  RSL   ``carry = bit31(R); R = rol32(R, 1)``
``82``  RSR   ``carry = bit0(R);  R = ror32(R, 1)``
``93``  ADD   ``R += imm32`` (carry = 1 on 32-bit overflow)
``84``  SUB   ``R -= imm32`` (carry = 1 on borrow)
``87``  EOR   ``R ^= imm32`` (carry unchanged)
``68``  FOR   push a loop running the body ``n8`` times
``49``  NEXT  loop back to the matching FOR, or fall through
``4A``  BCC   if ``carry == 0`` branch forward ``off8`` (else fall through)
``6B``  BRA   branch forward ``off8`` unconditionally
``4C``  FIN   no-op; the script simply runs off its end
======  ====  =========================================================
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Tuple

MASK = 0xFFFFFFFF

# opcodes
OP_RSL = 0x81
OP_RSR = 0x82
OP_ADD = 0x93
OP_SUB = 0x84
OP_EOR = 0x87
OP_FOR = 0x68
OP_NEXT = 0x49
OP_BCC = 0x4A
OP_BRA = 0x6B
OP_FIN = 0x4C

_IMM_OPS = frozenset({OP_ADD, OP_SUB, OP_EOR})


class Sa2Error(RuntimeError):
    """An SA2 script could not be parsed or run (bad opcode, truncated
    immediate, runaway loop, or a seed of the wrong width)."""


def rol32(v: int, n: int = 1) -> int:
    n &= 31
    v &= MASK
    return ((v << n) | (v >> (32 - n))) & MASK if n else v


def ror32(v: int, n: int = 1) -> int:
    n &= 31
    v &= MASK
    return ((v >> n) | (v << (32 - n))) & MASK if n else v


def _imm(script: bytes, ip: int) -> int:
    if ip + 5 > len(script):
        raise Sa2Error(f"truncated 32-bit immediate at offset {ip}")
    return int.from_bytes(script[ip + 1:ip + 5], "big")


def _byte(script: bytes, ip: int) -> int:
    if ip + 1 >= len(script):
        raise Sa2Error(f"truncated operand at offset {ip}")
    return script[ip + 1]


def run_sa2(script: bytes, seed: int, *, max_steps: int = 100_000) -> int:
    """Execute an SA2 ``script`` on a 32-bit ``seed`` and return the 32-bit key.

    ``seed`` is masked to 32 bits. Raises :class:`Sa2Error` on a malformed script
    or a runaway loop.
    """
    script = bytes(script)
    r = seed & MASK
    carry = 0
    ip = 0
    loops: List[List[int]] = []   # [remaining, body_ip]
    steps = 0
    n = len(script)
    while ip < n:
        steps += 1
        if steps > max_steps:
            raise Sa2Error(f"runaway SA2 script (> {max_steps} steps)")
        op = script[ip]
        if op == OP_RSL:
            carry = (r >> 31) & 1
            r = rol32(r)
            ip += 1
        elif op == OP_RSR:
            carry = r & 1
            r = ror32(r)
            ip += 1
        elif op == OP_ADD:
            s = r + _imm(script, ip)
            carry = 1 if s > MASK else 0
            r = s & MASK
            ip += 5
        elif op == OP_SUB:
            s = r - _imm(script, ip)
            carry = 1 if s < 0 else 0
            r = s & MASK
            ip += 5
        elif op == OP_EOR:
            r = (r ^ _imm(script, ip)) & MASK
            ip += 5
        elif op == OP_FOR:
            loops.append([_byte(script, ip) - 1, ip + 2])
            ip += 2
        elif op == OP_NEXT:
            if loops and loops[-1][0] > 0:
                loops[-1][0] -= 1
                ip = loops[-1][1]
            else:
                if loops:
                    loops.pop()
                ip += 1
        elif op == OP_BCC:
            off = _byte(script, ip)
            ip = ip + off + 2 if carry == 0 else ip + 2
        elif op == OP_BRA:
            ip = ip + _byte(script, ip) + 2
        elif op == OP_FIN:
            ip += 1
        else:
            raise Sa2Error(f"unknown SA2 opcode 0x{op:02X} at offset {ip}")
    return r & MASK


@dataclass(frozen=True)
class Sa2Op:
    """One decoded SA2 instruction."""
    ip: int
    mnemonic: str
    text: str


def disassemble(script: bytes) -> List[Sa2Op]:
    """Decode ``script`` into a human-readable instruction list. Unknown bytes are
    reported as ``???`` rather than raising, so a malformed script can still be
    inspected."""
    script = bytes(script)
    out: List[Sa2Op] = []
    ip = 0
    n = len(script)
    while ip < n:
        op = script[ip]
        if op == OP_RSL:
            out.append(Sa2Op(ip, "RSL", "R = rol(R,1); carry = bit31"))
            ip += 1
        elif op == OP_RSR:
            out.append(Sa2Op(ip, "RSR", "R = ror(R,1); carry = bit0"))
            ip += 1
        elif op in _IMM_OPS and ip + 5 <= n:
            imm = int.from_bytes(script[ip + 1:ip + 5], "big")
            if op == OP_ADD:
                out.append(Sa2Op(ip, "ADD", f"R += 0x{imm:08X} (carry on overflow)"))
            elif op == OP_SUB:
                out.append(Sa2Op(ip, "SUB", f"R -= 0x{imm:08X} (carry on borrow)"))
            else:
                out.append(Sa2Op(ip, "EOR", f"R ^= 0x{imm:08X}"))
            ip += 5
        elif op == OP_FOR and ip + 2 <= n:
            out.append(Sa2Op(ip, "FOR", f"loop {script[ip + 1]} times"))
            ip += 2
        elif op == OP_NEXT:
            out.append(Sa2Op(ip, "NEXT", "end of loop body"))
            ip += 1
        elif op == OP_BCC and ip + 2 <= n:
            off = script[ip + 1]
            out.append(Sa2Op(ip, "BCC", f"if carry == 0: goto {ip + off + 2}"))
            ip += 2
        elif op == OP_BRA and ip + 2 <= n:
            off = script[ip + 1]
            out.append(Sa2Op(ip, "BRA", f"goto {ip + off + 2}"))
            ip += 2
        elif op == OP_FIN:
            out.append(Sa2Op(ip, "FIN", "no-op / end"))
            ip += 1
        else:
            out.append(Sa2Op(ip, "???", f"0x{op:02X}"))
            ip += 1
    return out


def script_from_hex(text: str) -> bytes:
    """Parse an SA2 script from a hex string (spaces / newlines ignored)."""
    cleaned = "".join(text.split())
    if cleaned[:2].lower() == "0x":
        cleaned = cleaned[2:]
    try:
        return bytes.fromhex(cleaned)
    except ValueError as e:
        raise Sa2Error(f"not a valid hex SA2 script: {e}") from None


class Sa2Key:
    """A :class:`~lambotool.flash.securityaccess.SeedKeyAlgorithm` driven by an SA2
    script. Construct one per access level (an SA2 script is specific to one 0x27
    level). ``compute_key`` takes the 4-byte seed from the ECU and returns the
    4-byte key, big-endian on the wire.

    This produces a real unlock key only when ``script`` is that unit+level's own
    SA2 bytecode (read from its container). It is never registered for an ECU by
    default — the caller supplies the script — so it cannot fabricate a key for a
    unit LamboTool does not have one for.
    """

    def __init__(self, script: bytes, *, name: str = "sa2") -> None:
        self.script = bytes(script)
        if not self.script:
            raise Sa2Error("empty SA2 script")
        # validate: every byte must decode (no ??? instructions)
        bad = [op.ip for op in disassemble(self.script) if op.mnemonic == "???"]
        if bad:
            raise Sa2Error(f"SA2 script has undecodable byte(s) at {bad}")
        self.name = name

    @classmethod
    def from_hex(cls, text: str, *, name: str = "sa2") -> "Sa2Key":
        return cls(script_from_hex(text), name=name)

    def compute_key(self, seed: bytes, level: int = 0x01) -> bytes:
        if len(seed) != 4:
            raise Sa2Error(
                f"SA2 is a 32-bit seed->key; got a {len(seed)}-byte seed. "
                "This unit/level is not classic 4-byte SA2.")
        key = run_sa2(self.script, int.from_bytes(seed, "big"))
        return key.to_bytes(4, "big")

    def key_for(self, seed: int) -> int:
        """Convenience: 32-bit seed int -> 32-bit key int."""
        return run_sa2(self.script, seed)


# --- Public SA2 reference vectors -------------------------------------------
# Published SA2 test vectors (NOT any target unit's data); they exercise every
# opcode and prove the VM matches the spec. Used by `seedkey --self-test` and the
# test-suite. Kept verbatim from the public reference so the bytes are exact.
_V1 = bytes.fromhex("6802814993a55a55aa4a0587810595266805824984"
                    "5aa5aa5587 03f7806a4c".replace(" ", ""))
_V2 = bytes.fromhex("680281 4A10 6804 9308082009 4A05 87221219 54 82 49"
                    "930712 2011 82 4A05 870311 2010 82 4A01 81 49 4C"
                    .replace(" ", ""))

SELF_TEST_VECTORS: Tuple[Tuple[str, bytes, int, int], ...] = (
    ("V1", _V1, 0x1A1B1C1D, 0x6A37F02E),
    ("V2", _V2, 0xA04EB1ED, 0x3C7876D8),
)


def self_test() -> List[Tuple[str, int, int, bool]]:
    """Run the public vectors; return ``(name, seed, key, ok)`` per vector."""
    out = []
    for name, scr, seed, exp in SELF_TEST_VECTORS:
        got = run_sa2(scr, seed)
        out.append((name, seed, got, got == exp))
    return out
