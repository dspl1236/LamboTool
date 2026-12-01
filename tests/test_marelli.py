"""
Firmware-free tests for the Marelli/Campi characterization
(:mod:`lambotool.calib.marelli`).

A synthetic image carries a cal identity label and a handful of MPCH7Fx ASW
module identifiers in the "code" region; the characterizer must extract them and
keep the supplier name an explicit external attribution.
"""

from __future__ import annotations

from lambotool.calib.image import EngineImage
from lambotool.calib.marelli import SUPPLIER_NOTE, characterize, module_ids

CAL = 0x200
END = 0x300


def _synthetic() -> EngineImage:
    buf = bytearray(b"\xff" * END)
    # code-region module identifiers (duplicated on purpose -> dedup)
    code = (b"....MPCH7FxBC320...MPCH7FxFE323..MPCH7FxBC320.."
            b"MPCH7FxSL320..notaMPC..")
    buf[0x40:0x40 + len(code)] = code
    # cal identity label at the cal base (L0 + 6 alnum = the ASW build id)
    label = b"L0SYN420_MY20TEST_PC00_000     01-02-2020 12:00"
    buf[CAL:CAL + len(label)] = label
    return EngineImage(data=bytes(buf), source="syn.bin", device_size=END,
                       code_base=0x40, cal_base=CAL, cal_end=END)


def test_module_ids_dedup_and_sorted():
    im = _synthetic()
    ids = module_ids(im.data)
    assert ids == ["MPCH7FxBC320", "MPCH7FxFE323", "MPCH7FxSL320"]
    assert "notaMPC" not in "".join(ids)


def test_characterize_extracts_facts():
    prof = characterize(_synthetic())
    assert prof.asw_id == "L0SYN420"
    assert "MPCH7FxBC320" in prof.module_ids
    assert set(prof.function_codes) == {"BC", "FE", "SL"}
    assert prof.cal_base == CAL
    # no Bosch markers in a synthetic image
    assert prof.ercosek is False


def test_supplier_note_is_honest_about_external_attribution():
    prof = characterize(_synthetic())
    assert prof.supplier_note is SUPPLIER_NOTE
    low = SUPPLIER_NOTE.lower()
    assert "external" in low
    assert "not proven by the image" in low
    # names the real in-image evidence, not a claimed supplier string
    assert "mpch7fx" in low


def test_no_module_ids_when_absent():
    buf = bytearray(b"\x00" * 0x80)
    assert module_ids(bytes(buf)) == []
