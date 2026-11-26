"""
lambotool.flash — Phase 3 (on-car programming) scaffolding.

**Flashing is turned off by design.** This subpackage builds out the UDS/KWP
diagnostic + flash machinery from public standards (ISO 14229, ISO 15765-2) and
what LamboTool has inferred about the ECU, but it cannot write to real hardware:
ECU writes are not compiled in, no hardware transport ships, and a real write
also needs explicit arming (see :mod:`lambotool.flash.safety`). It has never
touched a vehicle. ECU-specific parameters a real flash would need
(SecurityAccess algorithm, service support, timing) are unknown for 470909049
and are marked so. Nothing here forges or bypasses a firmware signature.

Everything runs as a dry-run / inspectable plan, or against an in-process
simulated ECU (:mod:`lambotool.flash.simecu`). See ``docs/phase3_flashing.md``.
"""

from __future__ import annotations

from . import isotp, safety
from .sa2 import Sa2Error, Sa2Key, run_sa2
from .securityaccess import (
    SeedKeyError,
    UnknownSeedKey,
    algorithm_for,
)
from .sequence import FlashPlan, FlashStep, build_flash_plan, execute_plan
from .transport import (
    AbstractCanTransport,
    DryRunTransport,
    SimTransport,
    Transport,
)
from .uds import NegativeResponse, NoResponse, UdsClient

__all__ = [
    "AbstractCanTransport",
    "DryRunTransport",
    "FlashPlan",
    "FlashStep",
    "NegativeResponse",
    "NoResponse",
    "Sa2Error",
    "Sa2Key",
    "SeedKeyError",
    "SimTransport",
    "Transport",
    "UdsClient",
    "UnknownSeedKey",
    "algorithm_for",
    "run_sa2",
    "build_flash_plan",
    "execute_plan",
    "isotp",
    "safety",
]
