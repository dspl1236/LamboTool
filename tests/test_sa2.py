"""
Firmware-free tests for the clean-room VAG SA2 SecurityAccess VM
(:mod:`lambotool.flash.sa2`). The only real SA2 bytecode used here is the pair of
**public** reference vectors shipped with the module; no target unit's script is
present. Everything else is synthetic, per-opcode programs.
"""

from __future__ import annotations

import pytest

from lambotool.flash import Sa2Error, Sa2Key, run_sa2
from lambotool.flash.sa2 import (
    SELF_TEST_VECTORS,
    disassemble,
    rol32,
    ror32,
    script_from_hex,
    self_test,
)
from lambotool.flash.securityaccess import SeedKeyAlgorithm, algorithm_for
from lambotool.flash.simecu import SimEcu
from lambotool.flash.transport import SimTransport
from lambotool.flash.uds import UdsClient

# -- the published reference vectors ------------------------------------------

def test_public_vectors():
    for name, script, seed, expected in SELF_TEST_VECTORS:
        assert run_sa2(script, seed) == expected, name


def test_self_test_helper():
    assert all(ok for _, _, _, ok in self_test())


# -- per-opcode synthetic programs --------------------------------------------

def test_eor():
    assert run_sa2(bytes.fromhex("87AABBCCDD"), 0x00000000) == 0xAABBCCDD


def test_add_wraps_and_sets_carry():
    # 0xFFFFFFFF + 1 overflows -> result 0 (and carry, exercised via BCC below)
    assert run_sa2(bytes.fromhex("9300000001"), 0xFFFFFFFF) == 0x00000000
    assert run_sa2(bytes.fromhex("9300000005"), 0x00000000) == 0x00000005


def test_sub_borrows():
    assert run_sa2(bytes.fromhex("8400000001"), 0x00000000) == 0xFFFFFFFF


def test_rotates():
    assert run_sa2(bytes.fromhex("81"), 0x80000000) == 0x00000001  # RSL
    assert run_sa2(bytes.fromhex("82"), 0x00000001) == 0x80000000  # RSR
    assert rol32(0x80000000) == 1
    assert ror32(1) == 0x80000000


def test_for_next_loop():
    # FOR 3 { R += 1 } NEXT  -> 3
    assert run_sa2(bytes.fromhex("6803930000000149"), 0) == 3


def test_bcc_taken_and_not_taken():
    # ADD 1 ; BCC +5 (skip the EOR) ; EOR 0x11111111
    prog = bytes.fromhex("93000000014A058711111111")
    assert run_sa2(prog, 0x00000000) == 0x00000001          # no carry -> branch skips EOR
    assert run_sa2(prog, 0xFFFFFFFF) == 0x11111111          # carry -> EOR runs on R=0


def test_bra_skips():
    # BRA +5 over the EOR
    assert run_sa2(bytes.fromhex("6B058722222222"), 0x22222222) == 0x22222222


def test_fin_is_noop():
    assert run_sa2(bytes.fromhex("8700000000" "4C"), 0x12345678) == 0x12345678


# -- error handling -----------------------------------------------------------

def test_unknown_opcode():
    with pytest.raises(Sa2Error):
        run_sa2(bytes.fromhex("00"), 0)


def test_truncated_immediate():
    with pytest.raises(Sa2Error):
        run_sa2(bytes.fromhex("930000"), 0)


def test_runaway_is_bounded():
    # SA2 branches are forward-only, so the max_steps guard mainly bounds large/
    # nested loops: FOR 5 { RSL } NEXT takes 11 steps and trips a cap of 10.
    with pytest.raises(Sa2Error):
        run_sa2(bytes.fromhex("68058149"), 0, max_steps=10)


# -- Sa2Key (the SeedKeyAlgorithm adapter) ------------------------------------

_V1_HEX = "6802814993a55a55aa4a05878105952668058249845aa5aa558703f7806a4c"


def test_sa2key_is_seedkey_algorithm():
    algo = Sa2Key(bytes.fromhex(_V1_HEX))
    assert isinstance(algo, SeedKeyAlgorithm)
    assert algo.name == "sa2"


def test_sa2key_round_trip():
    algo = Sa2Key.from_hex(_V1_HEX)
    key = algo.compute_key(bytes.fromhex("1a1b1c1d"), 0x01)
    assert key == bytes.fromhex("6a37f02e")
    assert algo.key_for(0x1A1B1C1D) == 0x6A37F02E


def test_sa2key_rejects_wrong_seed_width():
    algo = Sa2Key.from_hex(_V1_HEX)
    with pytest.raises(Sa2Error):
        algo.compute_key(b"\x00\x00\x00", 0x01)   # 3 bytes, not 4


def test_sa2key_rejects_undecodable_script():
    with pytest.raises(Sa2Error):
        Sa2Key(b"\x00\x01\x02")
    with pytest.raises(Sa2Error):
        Sa2Key(b"")


def test_script_from_hex_tolerant():
    assert script_from_hex("68 02 81") == bytes([0x68, 0x02, 0x81])
    assert script_from_hex("0x6802") == bytes([0x68, 0x02])
    with pytest.raises(Sa2Error):
        script_from_hex("zz")


def test_disassemble_covers_opcodes():
    ops = disassemble(bytes.fromhex("6803930000000149"))
    mnems = [o.mnemonic for o in ops]
    assert mnems == ["FOR", "ADD", "NEXT"]
    # undecodable bytes are reported, not raised
    assert disassemble(b"\x00")[0].mnemonic == "???"


# -- it drives a real 0x27 unlock on the simulated ECU ------------------------

def test_sa2_unlocks_sim_ecu():
    algo = Sa2Key.from_hex(_V1_HEX)
    seed = bytes.fromhex("1a1b1c1d")
    ecu = SimEcu(seed=seed, algorithm=algo, level=0x01)
    client = UdsClient(SimTransport(ecu))
    used = client.security_access(0x01, algo)
    assert used == seed
    assert ecu.unlocked is True


# -- the real target ECU is still refused, not fabricated ---------------------

def test_470909049_still_unknown():
    algo = algorithm_for("470909049", 0x01)
    assert algo.name == "unknown"
    with pytest.raises(Exception):
        algo.compute_key(b"\x11\x22\x33\x44", 0x01)
