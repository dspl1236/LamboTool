"""
Firmware-free, hardware-free tests for the Phase 3 scaffolding
(:mod:`lambotool.flash`). Everything runs against an in-process simulated ECU or
pure byte logic; nothing touches a bus, and the write-safety gate is asserted to
stay closed on (simulated) hardware.
"""

from __future__ import annotations

import zlib

import pytest

from lambotool.flash import isotp, safety
from lambotool.flash.securityaccess import (
    AddConstantKey,
    SeedKeyError,
    UnknownSeedKey,
    XorMaskKey,
    algorithm_for,
)
from lambotool.flash.sequence import build_flash_plan, execute_plan
from lambotool.flash.simecu import SimEcu
from lambotool.flash.transport import (
    AbstractCanTransport,
    DryRunTransport,
    SimTransport,
)
from lambotool.flash.uds import (
    NegativeResponse,
    UdsClient,
    alfid_block,
    parse_max_block_len,
)

ALGO = XorMaskKey(b"\xA5")


# ── safety gate ──────────────────────────────────────────────────────────────

def test_writes_disabled_by_default():
    assert safety.writes_enabled() is False
    assert "DISABLED" in safety.status()


def test_gate_allows_non_hardware_refuses_hardware():
    # dry-run / sim transports can't reach a bus -> allowed (returns None)
    assert safety.require_write_allowed(DryRunTransport(), arm=False) is None
    # the only is_hardware transport is refused regardless of arm
    with pytest.raises(safety.FlashWritesDisabled):
        safety.require_write_allowed(AbstractCanTransport(0x7E0, 0x7E8), arm=True)


def test_write_service_refused_on_hardware():
    client = UdsClient(AbstractCanTransport(0x7E0, 0x7E8))
    with pytest.raises(safety.FlashWritesDisabled):
        client.request_download(0x1000, 0x10)       # gated before any bus I/O


# ── ISO-TP framing ───────────────────────────────────────────────────────────

def _roundtrip(pdu: bytes) -> bytes:
    frames = isotp.segment(pdu)
    assert all(len(f) == 8 for f in frames)
    it = iter(frames)
    return isotp.reassemble(lambda: next(it, None))


def test_isotp_single_and_multi_frame():
    assert _roundtrip(b"\x22\xF1\x90") == b"\x22\xF1\x90"       # single frame
    long = bytes(range(50))
    assert _roundtrip(long) == long                             # FF + CFs
    assert isotp.reassemble(lambda: None) is None               # nothing to read


# ── UDS encode / decode ──────────────────────────────────────────────────────

def test_alfid_and_max_block_len():
    assert alfid_block(0x404000, 0x7C000) == bytes(
        [0x33, 0x40, 0x40, 0x00, 0x07, 0xC0, 0x00])
    assert parse_max_block_len(bytes([0x20, 0x04, 0x02])) == 0x0402


def test_uds_positive_and_negative():
    t = DryRunTransport(scripted=[bytes([0x50, 0x02])])
    assert UdsClient(t).diagnostic_session(0x02) == bytes([0x02])
    assert t.sent[0] == bytes([0x10, 0x02])
    neg = DryRunTransport(scripted=[bytes([0x7F, 0x10, 0x22])])
    with pytest.raises(NegativeResponse):
        UdsClient(neg).diagnostic_session(0x02)


# ── SecurityAccess ───────────────────────────────────────────────────────────

def test_security_algorithms():
    assert isinstance(algorithm_for("470909049", 1), UnknownSeedKey)
    with pytest.raises(SeedKeyError):
        algorithm_for("470909049", 1).compute_key(b"\x01\x02\x03\x04", 1)
    assert XorMaskKey(b"\xA5").compute_key(b"\x00\xFF", 1) == bytes([0xA5, 0x5A])
    assert AddConstantKey(1).compute_key(b"\x00\x00\x00\x01", 1) == b"\x00\x00\x00\x02"


# ── UDS against the simulated ECU ────────────────────────────────────────────

def test_sim_session_read_and_security():
    ecu = SimEcu(regions={0x2000: bytes(range(256))}, algorithm=ALGO,
                 dids={0xF190: b"VIN123"})
    c = UdsClient(SimTransport(ecu))
    assert c.diagnostic_session(0x02) == bytes([0x02])
    assert c.read_data_by_id(0xF190) == b"\xF1\x90VIN123"
    assert c.read_memory(0x2000, 16) == bytes(range(16))
    seed = c.security_access(0x01, ALGO)
    assert ecu.unlocked and seed == b"\x11\x22\x33\x44"


def test_sim_wrong_key_refused():
    c = UdsClient(SimTransport(SimEcu(algorithm=ALGO)))
    with pytest.raises(NegativeResponse):
        c.security_access(0x01, XorMaskKey(b"\x00"))     # wrong key -> invalidKey


def test_sim_upload_backup():
    ecu = SimEcu(regions={0x2000: bytes(range(64))}, algorithm=ALGO)
    c = UdsClient(SimTransport(ecu))
    assert parse_max_block_len(c.request_upload(0x2000, 64)) == 0x0402
    got, bsc = bytearray(), 1
    while len(got) < 64:
        chunk = c.transfer_data(bsc)[1:]                 # resp = [bsc] + data
        if not chunk:
            break
        got += chunk
        bsc = (bsc + 1) & 0xFF
    assert bytes(got) == bytes(range(64))


# ── flash plan + simulated execution ─────────────────────────────────────────

def test_build_flash_plan_pure():
    data = bytes(range(256)) * 4
    plan = build_flash_plan("470909049", 0x40000, data, chunk=0x100)
    assert plan.transfer_blocks == len(data) // 0x100
    assert plan.checksum_crc32 == zlib.crc32(data) & 0xFFFFFFFF
    names = [s.name for s in plan.steps]
    assert names[0] == "enter programming session"
    assert names[-1] == "ecu reset"
    assert any(s.writes and s.name == "request download" for s in plan.steps)
    assert "DISABLED" in plan.summary()                  # nothing sent


def test_execute_plan_against_sim():
    data = bytes(range(256)) * 4
    ecu = SimEcu(algorithm=ALGO)
    c = UdsClient(SimTransport(ecu))
    plan = build_flash_plan("470909049", 0x8000, data, chunk=0x100)
    log = execute_plan(c, plan, data, algorithm=ALGO)
    assert all(r.ok for r in log)
    assert ecu.regions[0x8000] == bytearray(data)        # downloaded in simulation
    assert any(r.name == "verify crc" and r.ok for r in log)


def test_execute_plan_unknown_key_refuses():
    data = b"\x00" * 64
    c = UdsClient(SimTransport(SimEcu(algorithm=ALGO)))
    plan = build_flash_plan("470909049", 0x8000, data, chunk=0x100)
    with pytest.raises(SeedKeyError):
        execute_plan(c, plan, data, algorithm=UnknownSeedKey("470909049"))
