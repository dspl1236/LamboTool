"""Unit tests that need no firmware corpus."""

from lambotool.decode import (assemble_image, decode_block, find_build_labels,
                              has_mpc_marker, xorff)
from lambotool.knowledge import engine_ecu, known_mcu
from lambotool.partnum import parse_part_number


# ── part-number parsing / classification ─────────────────────────────────────

def test_engine_pn():
    pn = parse_part_number("470909049AG__1501")
    assert pn is not None
    assert pn.base == "470909049"
    assert pn.full == "470909049AG"
    assert pn.prefix == "470" and pn.group == "909" and pn.sub == "049"
    assert pn.suffix == "AG"
    assert pn.is_engine is True
    assert pn.vendor_class == "Lamborghini"
    assert "Aventador" in pn.platform
    assert "Engine control" in pn.module_class


def test_shared_audi_pn():
    pn = parse_part_number("8K0907064___0430")
    assert pn is not None
    assert pn.base == "8K0907064"
    assert pn.is_engine is False
    assert pn.vendor_class == "Shared-Audi/VAG"
    assert pn.group == "907"


def test_transmission_prefix():
    pn = parse_part_number("01S907554___0103")
    assert pn is not None
    assert pn.prefix == "01S" and pn.group == "907"
    assert pn.vendor_class == "Shared-Audi/VAG"


def test_nonstandard_pn_returns_none():
    assert parse_part_number("Dtpm6chLLB83x_0310") is None
    assert parse_part_number("dummy") is None
    assert parse_part_number("") is None


def test_urus_prefix():
    pn = parse_part_number("4ML907551")
    assert pn is not None and pn.vendor_class == "Lamborghini"


# ── XOR-FF decode ─────────────────────────────────────────────────────────────

def test_xorff_roundtrip():
    data = bytes(range(256))
    assert xorff(xorff(data)) == data
    assert xorff(b"\x00\xff") == b"\xff\x00"


def test_decode_block_format0():
    raw = bytes(c ^ 0xFF for c in b"hello")
    assert decode_block(raw, 0x00) == b"hello"


def test_decode_block_rejects_other_formats():
    import pytest
    for fmt in (0x01, 0x03, 0x11):
        with pytest.raises(ValueError):
            decode_block(b"\x00\x00", fmt)


# ── device-accurate assembly (the whole point vs MESevenTool) ────────────────

def test_assemble_places_blocks_and_sizes_to_extent():
    # Mimic the engine layout: code @0x40000, calibration @0x1c0000.
    code = b"\xaa" * 0x1000
    cal = b"\xbb" * 0x1000
    image, size = assemble_image([(0x40000, code), (0x1c0000, cal)])
    assert size == 0x1c0000 + 0x1000           # sized to true extent, not 1 MiB
    assert image[0x40000:0x40000 + 0x1000] == code
    assert image[0x1c0000:0x1c0000 + 0x1000] == cal   # NOT dropped above 1 MiB
    assert image[0] == 0xFF and image[0x1000] == 0xFF  # gaps are erased-flash fill


def test_assemble_rejects_empty():
    import pytest
    with pytest.raises(ValueError):
        assemble_image([])


# ── marker / label extraction on synthetic XOR-FF payloads ───────────────────

def test_find_build_labels():
    plain = b"\x00\x00" + b"L0B71B00_MY15RC_JAP_PC76_293" + b"\x00\x00padding"
    raw = xorff(plain)
    labels = find_build_labels(raw)
    assert "L0B71B00_MY15RC_JAP_PC76_293" in labels


def test_has_mpc_marker():
    assert has_mpc_marker(xorff(b"....MPC5554....")) is True
    assert has_mpc_marker(xorff(b"nothing here")) is False


# ── knowledge base ────────────────────────────────────────────────────────────

def test_known_engine_mcu():
    assert engine_ecu("470909049") is not None
    mcu = known_mcu("470909049")
    assert mcu and "MPC5500" in mcu and "e200z6" in mcu
    assert known_mcu("8K0907064") is None
