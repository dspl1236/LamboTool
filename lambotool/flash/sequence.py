"""
lambotool.flash.sequence
========================
The reflash sequence for one block, built from public UDS plus what LamboTool
knows about the image (block addresses; the programming-time zlib CRC-32 the ECU
computes while flashing — see :mod:`lambotool.calib.analyzer`).

:func:`build_flash_plan` is PURE — it returns the ordered steps and their encoded
request PDUs with no transport and no I/O, so the whole sequence can be printed
and inspected at zero risk. :func:`execute_plan` runs a plan live through a
:class:`lambotool.flash.uds.UdsClient`; every write step passes through the
safety gate, so against real hardware it refuses (and no hardware transport
ships). It is meant for the simulated ECU / dry-run transport.
"""

from __future__ import annotations

import zlib
from dataclasses import dataclass, field
from typing import List

from . import uds
from .uds import UdsClient, alfid_block

PROGRAMMING_SESSION = 0x02
ERASE_ROUTINE = 0xFF00
VERIFY_ROUTINE = 0xFF01
DEFAULT_CHUNK = 0x400


@dataclass
class FlashStep:
    name: str
    service: int
    request: bytes
    writes: bool = False
    note: str = ""

    def describe(self) -> str:
        tag = " [WRITE]" if self.writes else ""
        req = self.request.hex().upper() if self.request else "(payload at runtime)"
        extra = f"  — {self.note}" if self.note else ""
        return f"{self.name}{tag}: SID {self.service:#04x}  {req}{extra}"


@dataclass
class FlashPlan:
    ecu: str
    address: int
    size: int
    chunk: int
    checksum_crc32: int
    level: int = 0x01
    steps: List[FlashStep] = field(default_factory=list)

    @property
    def transfer_blocks(self) -> int:
        return (self.size + self.chunk - 1) // self.chunk if self.chunk else 0

    def summary(self) -> str:
        gate = "ENABLED" if uds.safety.writes_enabled() else "DISABLED"
        lines = [
            f"Flash plan — {self.ecu} @0x{self.address:06X}  "
            f"{self.size} bytes, {self.transfer_blocks} transfer block(s) "
            f"of <= {self.chunk}",
            f"programming CRC-32: 0x{self.checksum_crc32:08X}   "
            f"ECU writes: {gate} (this is a dry-run plan — nothing is sent)",
        ]
        for i, s in enumerate(self.steps, 1):
            lines.append(f"  {i:2d}. {s.describe()}")
        return "\n".join(lines)


def build_flash_plan(ecu: str, address: int, data: bytes, *,
                     chunk: int = DEFAULT_CHUNK, level: int = 0x01,
                     erase: bool = True) -> FlashPlan:
    """Build — but never send — the ordered reflash sequence for one block."""
    size = len(data)
    crc = zlib.crc32(data) & 0xFFFFFFFF
    steps: List[FlashStep] = [
        FlashStep("enter programming session", uds.SID_SESSION,
                  bytes([uds.SID_SESSION, PROGRAMMING_SESSION])),
        FlashStep("security access (request seed)", uds.SID_SECURITY,
                  bytes([uds.SID_SECURITY, level]),
                  note=f"level {level:#04x}; seed->key algorithm is UNKNOWN for "
                       "this ECU and must be supplied (no key is fabricated)"),
    ]
    if erase:
        steps.append(FlashStep(
            "erase routine", uds.SID_ROUTINE,
            bytes([uds.SID_ROUTINE, 0x01]) + ERASE_ROUTINE.to_bytes(2, "big"),
            writes=True, note="RoutineControl start, eraseMemory"))
    steps.append(FlashStep(
        "request download", uds.SID_REQUEST_DOWNLOAD,
        bytes([uds.SID_REQUEST_DOWNLOAD, 0x00]) + alfid_block(address, size),
        writes=True, note="dataFormatIdentifier 0x00 (no compression/encryption)"))
    nblocks = (size + chunk - 1) // chunk if chunk else 0
    steps.append(FlashStep(
        "transfer data", uds.SID_TRANSFER_DATA, b"", writes=True,
        note=f"{nblocks} block(s) of <= {chunk} bytes, bsc 1.."))
    steps.append(FlashStep("request transfer exit", uds.SID_TRANSFER_EXIT,
                           bytes([uds.SID_TRANSFER_EXIT])))
    steps.append(FlashStep(
        "verify (check memory)", uds.SID_ROUTINE,
        bytes([uds.SID_ROUTINE, 0x01]) + VERIFY_ROUTINE.to_bytes(2, "big")
        + crc.to_bytes(4, "big"),
        note=f"read-back vs programming CRC-32 0x{crc:08X}"))
    steps.append(FlashStep("ecu reset", uds.SID_RESET,
                           bytes([uds.SID_RESET, 0x01])))
    return FlashPlan(ecu=ecu, address=address, size=size, chunk=chunk,
                     checksum_crc32=crc, level=level, steps=steps)


@dataclass
class StepResult:
    name: str
    ok: bool
    detail: str = ""


def execute_plan(client: UdsClient, plan: FlashPlan, data: bytes, algorithm, *,
                 erase: bool = True, verify: bool = True,
                 arm: bool = False) -> List[StepResult]:
    """Run a plan LIVE through ``client`` (meant for the simulator / dry-run).

    Write steps pass through the safety gate, so this raises
    :class:`lambotool.flash.safety.FlashWritesDisabled` at the first write on
    real hardware, or
    :class:`lambotool.flash.securityaccess.SeedKeyError` if ``algorithm`` cannot
    produce a key. Returns a per-step log.
    """
    client.arm = arm
    log: List[StepResult] = []
    client.diagnostic_session(PROGRAMMING_SESSION)
    log.append(StepResult("programming session", True))
    client.security_access(plan.level, algorithm)
    log.append(StepResult("security access", True))
    if erase:
        client.routine_control(0x01, ERASE_ROUTINE, write=True)
        log.append(StepResult("erase", True))
    client.request_download(plan.address, len(data))
    log.append(StepResult("request download", True))
    bsc, sent = 1, 0
    for off in range(0, len(data), plan.chunk):
        client.transfer_data(bsc, data[off:off + plan.chunk], write=True)
        bsc = (bsc + 1) & 0xFF
        sent += 1
    log.append(StepResult("transfer data", True, f"{sent} block(s)"))
    client.transfer_exit()
    log.append(StepResult("transfer exit", True))
    if verify:
        readback = client.read_memory(plan.address, len(data))
        actual = zlib.crc32(readback) & 0xFFFFFFFF
        log.append(StepResult("verify crc", actual == plan.checksum_crc32,
                              f"0x{actual:08X} vs 0x{plan.checksum_crc32:08X}"))
    client.ecu_reset()
    log.append(StepResult("ecu reset", True))
    return log
