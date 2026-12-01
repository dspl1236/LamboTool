"""
lambotool.forge.safety
=======================
The gate on signature **forging**.

Forging a flash signature is a signature-*defeat* capability: it exists so an
owner can re-sign their **own** ECU's edited calibration for off-road /
competition use, where the alternative is simply using one of the other tools
that already do it. It is still the most sensitive thing in LamboTool, so it is
walled off and never runs by accident:

1. **A build switch.** :data:`FORGE_COMPILED` is ``True`` in the shipped builds,
   public and private alike: the e=3 construction is long public and the
   signed-flash class it addresses is already handled on the bench by other
   tools, so holding it back buys nothing. A redistributor who wants an inert
   fork can still flip it to ``False`` — it is not a release neuter.
2. **An environment latch.** :data:`ENV_LATCH` must hold the exact token — a
   deliberate, per-environment opt-in, not something a stray import trips.
3. **Explicit per-call arming.** Every forge also needs ``arm=True`` from the
   caller (the CLI's ``--arm``).

Nothing here recovers or uses a private key. The forge exploits a
*non-conformant* e=3 verifier (see :mod:`lambotool.forge.e3`); a conformant one
rejects its output, and whether a given ECU bootloader is non-conformant is
**unconfirmed**.
"""

from __future__ import annotations

import os

# Shipped builds — public and private alike — ship the forge available-when-armed;
# the everyday gate is the env latch + per-call arm below, not this switch. A
# redistributor who wants an inert fork can flip this to False (see the README
# packaging note).
FORGE_COMPILED = True

# The per-environment opt-in: the env var must equal this exact token.
ENV_LATCH = "LAMBOTOOL_FORGE"
ENV_TOKEN = "i-own-this-ecu"


class ForgeDisabled(RuntimeError):
    """Raised when a forge is attempted while the gate is not fully open."""


def forge_enabled() -> bool:
    """True only if the forge is compiled in AND the env latch holds the exact
    token. False in a neutered public build or any un-opted-in environment."""
    return FORGE_COMPILED and os.environ.get(ENV_LATCH) == ENV_TOKEN


def require_forge_allowed(*, arm: bool) -> None:
    """Gate a forge call: raise :class:`ForgeDisabled` unless the forge is
    enabled (compiled + env latch) and ``arm=True`` was passed."""
    if not forge_enabled():
        raise ForgeDisabled(
            f"signature forging is gated off: set {ENV_LATCH}={ENV_TOKEN} in the "
            "environment (and, in a public build, FORGE_COMPILED must be True). "
            "The forge is for re-signing your own ECU — off-road / competition use.")
    if not arm:
        raise ForgeDisabled("forge attempted without arm=True")


def status() -> str:
    """One-line human-readable state of the forge gate."""
    latch = "set" if os.environ.get(ENV_LATCH) == ENV_TOKEN else "unset"
    return (f"Signature forge: {'ENABLED' if forge_enabled() else 'DISABLED'} "
            f"(compiled={FORGE_COMPILED}, env_latch={latch})")
