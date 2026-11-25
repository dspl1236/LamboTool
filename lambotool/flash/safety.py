"""
lambotool.flash.safety
======================
The write-safety gate for Phase 3 (on-car programming).

Phase 3 is the only part of LamboTool that could ever write to an ECU, and
writing to a live engine controller can brick it. So ECU writes are OFF by
default and walled off three independent ways:

1. **Not compiled in.** :data:`WRITES_COMPILED` is ``False`` in released source.
   Every ECU *write* service checks it. Flipping it is a deliberate, reviewed
   source edit — never a runtime accident.
2. **No hardware transport ships.** LamboTool provides only ``DryRunTransport``
   and ``SimTransport`` (see :mod:`lambotool.flash.transport`); neither reaches a
   real CAN bus. The only ``is_hardware`` transport is an abstract stub with no
   ``send`` implementation, so even "armed" there is nothing to write *to*.
3. **Explicit per-call arming.** A real write also needs ``arm=True`` from the
   caller.

Dry-run / simulated transports can exercise the full request/response logic
(including a simulated download) because they cannot reach hardware — that is
the whole point of "built out but turned off". The hard gate applies only when a
real hardware transport is used, and none is shipped.

This tool has never touched hardware. The ECU-specific parameters a real flash
needs (the SecurityAccess algorithm, exact service support, timing) are unknown
for 470909049 and are marked as such (see ``docs/phase3_flashing.md``). Nothing
here forges or bypasses a firmware signature.
"""

from __future__ import annotations

import os

# Released source ships with ECU writes NOT compiled in. Do NOT flip this to
# enable real flashing on a whim: it is a deliberate, reviewed source change,
# and even then a real hardware transport (which this project does not ship) is
# still required, plus the env latch below, plus arm=True per call.
WRITES_COMPILED = False

# A second latch, checked only when WRITES_COMPILED is already True: the env var
# must equal the exact confirmation token.
ENV_LATCH = "LAMBOTOOL_FLASH_WRITES"
ENV_TOKEN = "i-understand-brick-risk"


class FlashWritesDisabled(RuntimeError):
    """Raised when an ECU-write operation is attempted while writes are off."""


def writes_enabled() -> bool:
    """True only if writes are compiled in AND the env latch holds the exact
    confirmation token. False in every released / default configuration."""
    return WRITES_COMPILED and os.environ.get(ENV_LATCH) == ENV_TOKEN


def require_write_allowed(transport, *, arm: bool) -> None:
    """Gate an ECU-write service call.

    For a non-hardware transport (``DryRunTransport`` / ``SimTransport`` — all
    LamboTool ships) this returns quietly: nothing reaches a bus, so simulated
    and dry-run writes are always allowed. For a real hardware transport it
    enforces the full gate — writes compiled in, env latch set, ``arm=True`` —
    and raises :class:`FlashWritesDisabled` otherwise. No hardware transport is
    shipped, so the hardware branch cannot currently be satisfied at all.
    """
    if not getattr(transport, "is_hardware", False):
        return
    if not writes_enabled():
        raise FlashWritesDisabled(
            "ECU writes are disabled: WRITES_COMPILED is off or the "
            f"{ENV_LATCH} env latch is unset. Phase 3 is built, but flashing is "
            "turned off by design — run a dry-run / plan instead.")
    if not arm:
        raise FlashWritesDisabled("ECU write attempted without arm=True")
    # Reached only with a real hardware transport, which LamboTool does not ship.


def status() -> str:
    """One-line human-readable state of the write gate."""
    latch = "set" if os.environ.get(ENV_LATCH) == ENV_TOKEN else "unset"
    return (f"ECU writes: {'ENABLED' if writes_enabled() else 'DISABLED'} "
            f"(compiled={WRITES_COMPILED}, env_latch={latch}, "
            f"hardware_transport=none shipped)")
