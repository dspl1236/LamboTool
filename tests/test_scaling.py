"""
Firmware-free tests for the heuristic axis scaling / unit guesser
(:mod:`lambotool.calib.scaling`). Guesses are inferred from raw value ranges;
these check the common cases and the confidence/apply behaviour.
"""

from __future__ import annotations

from lambotool.calib.scaling import APPLY_THRESHOLD, guess_axis, guess_data


def test_rpm():
    g = guess_axis([0, 1000, 2000, 3000, 4000, 5000, 6000, 7000], "u16")
    assert g is not None and g.quantity == "rpm" and g.unit == "rpm"
    assert g.factor == 1.0 and g.applies


def test_signed_temperature():
    g = guess_axis([-40, -20, 0, 20, 40, 60, 90, 120], "s16")
    assert g.quantity == "temperature" and g.unit == "°C" and g.applies


def test_index():
    g = guess_axis([0, 1, 2, 3, 4, 5], "u8")
    assert g.quantity == "index" and g.factor == 1.0 and g.applies


def test_percent_0_100():
    g = guess_axis([0, 25, 50, 75, 100], "u16")
    assert g.quantity == "percent" and g.unit == "%" and g.factor == 1.0 and g.applies


def test_percent_x10_is_hint_only():
    g = guess_axis([0, 250, 500, 750, 1000], "u16")
    assert g is not None and g.quantity == "percent" and g.factor == 0.1
    assert not g.applies            # below APPLY_THRESHOLD -> reported, not applied


def test_no_guess():
    assert guess_axis([3, 9, 17, 4001, 50000], "u16") is None
    assert guess_axis([7], "u16") is None


def test_threshold_sane():
    assert 0.0 < APPLY_THRESHOLD <= 1.0


def test_guess_data_from_axis_pair_and_range():
    assert guess_data({"rpm", "percent"}, 850, 1050, True).quantity == "lambda"
    assert guess_data({"rpm", "percent"}, 10, 45, True).quantity == "ignition"
    assert guess_data({"rpm", "temperature"}, 80, 180, True).quantity == "correction"


def test_guess_data_none():
    assert guess_data(set(), 10, 45, True) is None                    # no context
    assert guess_data({"rpm", "percent"}, 5000, 6000, True) is None   # no range fits
