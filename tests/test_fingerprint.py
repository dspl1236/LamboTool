"""
Firmware-free tests for the platform-fingerprint classifier.

``classify`` is a pure function over a :class:`Features` object, so these build
feature sets by hand (no firmware) and assert the platform verdict for each of
the grounded families and the honest fallbacks.
"""

from __future__ import annotations

from lambotool.fingerprint import Features, classify


def _marelli(decoded=True, **kw):
    f = Features(device_size=0x200000, block_formats=frozenset({0}),
                 block_addrs=(0x40000, 0x1C0000), n_blocks=2, is_engine_pn=True)
    if decoded:
        f.decoded = True
        f.boot_header = True
        f.crc_zlib_table = True
        f.marelli_marker = True
        f.ercosek = False
    for k, v in kw.items():
        setattr(f, k, v)
    return f


def test_marelli_campi_high_confidence():
    m = classify(_marelli())
    assert m.platform == "marelli_campi"
    assert m.confidence == "high"
    assert "MPC5554" in m.mcu
    assert any("MPCH7Fx" in e for e in m.evidence)


def test_marelli_campi_container_only_is_medium():
    # container structure matches but we couldn't decode markers
    m = classify(_marelli(decoded=False))
    assert m.platform == "marelli_campi"
    assert m.confidence == "medium"


def test_marelli_downgraded_if_ercosek_present():
    # an ERCOSEK marker would contradict Campi -> not high confidence
    m = classify(_marelli(ercosek=True))
    assert m.platform == "marelli_campi"
    assert m.confidence == "medium"


def test_bosch_med9_keyed_0x400000():
    f = Features(device_size=0x480000, block_formats=frozenset({0x11}),
                 block_addrs=(0x404000, 0x020000, 0x0A0000, 0x080000, 0x1C0000),
                 n_blocks=5)
    m = classify(f)
    assert m.platform == "bosch_med9"
    assert m.confidence == "high"
    assert "MPC5554" in m.mcu


def test_bosch_tricore_large_engine_group_low_confidence():
    # large + a powertrain group -> flagged as TriCore (unconfirmed)
    f = Features(device_size=0x800000, block_formats=frozenset({0}),
                 block_addrs=(0xFFE000, 0x9800), n_blocks=3, pn_group="907")
    m = classify(f)
    assert m.platform == "bosch_tricore"
    assert m.confidence == "low"
    assert "TriCore" in m.mcu


def test_large_non_engine_module_not_called_tricore():
    # a big plain-XOR instrument cluster (group 920): must NOT be labelled TriCore
    f = Features(device_size=0x1700000, block_formats=frozenset({0}),
                 block_addrs=(0xC0, 0xFE0000), n_blocks=2, pn_group="920")
    m = classify(f)
    assert m.platform == "large_module"
    assert m.platform != "bosch_tricore"


def test_small_plain_non_engine_is_lambo_other():
    f = Features(device_size=0xC0000, block_formats=frozenset({0}),
                 block_addrs=(0x20000,), n_blocks=1)
    m = classify(f)
    assert m.platform == "lambo_other"


def test_unknown_when_keyed_and_unmapped():
    f = Features(device_size=0x80000, block_formats=frozenset({0x01}),
                 block_addrs=(0x8010,), n_blocks=1)
    m = classify(f)
    assert m.platform == "unknown"


def test_marelli_requires_engine_address_map():
    # plain + 2 MiB but code not at 0x40000 -> not the engine profile
    f = Features(device_size=0x200000, block_formats=frozenset({0}),
                 block_addrs=(0x8000, 0x30000), n_blocks=2)
    m = classify(f)
    assert m.platform != "marelli_campi"
