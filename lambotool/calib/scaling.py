"""
lambotool.calib.scaling
=======================
Heuristic scaling / unit guessing for discovered calibration axes.

Without the ECU's A2L/DAMOS there is no ground truth for what a raw number
means, so this **infers** a likely quantity, unit and linear scaling from an
axis's raw value range and shape, using common automotive conventions. Every
guess carries a confidence and is a suggestion to curate — never a confirmed
unit. It is applied to **breakpoint axes** (where range -> quantity is most
reliable); map / curve **data** is deliberately left unscaled, because its unit
(ignition angle? lambda? ms? torque?) cannot be told apart structurally and a
wrong unit is worse than none.

Only guesses at or above :data:`APPLY_THRESHOLD` are written onto an axis
(factor / offset / unit); weaker ones are surfaced as hints only.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional

APPLY_THRESHOLD = 0.5


@dataclass
class ScaleGuess:
    quantity: str              # "rpm", "temperature", "percent", "index", ...
    unit: str                  # "rpm", "°C", "%", ...
    factor: float = 1.0
    offset: float = 0.0
    confidence: float = 0.0
    note: str = ""

    @property
    def applies(self) -> bool:
        return self.confidence >= APPLY_THRESHOLD


def guess_axis(values: List[int], dtype: str) -> Optional[ScaleGuess]:
    """Guess the quantity / unit / linear scaling of a (strictly increasing)
    breakpoint axis from its raw values. Returns the highest-confidence match, or
    ``None`` if nothing fits."""
    if len(values) < 2:
        return None
    vmin, vmax, n = values[0], values[-1], len(values)
    signed = dtype.startswith("s")
    g: List[ScaleGuess] = []

    # consecutive integers -> an index / gear / cylinder axis
    if vmin >= 0 and vmax <= 16 and (vmax - vmin) == (n - 1):
        g.append(ScaleGuess("index", "", 1.0, 0.0, 0.5, "0..n consecutive index"))
    # engine speed: unsigned, several thousand full-scale, >= 6 points
    if not signed and n >= 6 and 2500 <= vmax <= 9000 and vmin <= 1500:
        g.append(ScaleGuess("rpm", "rpm", 1.0, 0.0, 0.6, "engine-speed range"))
    # temperature: signed, crossing zero up into ~ -40..160
    if signed and vmin <= -10 and 60 <= vmax <= 200:
        g.append(ScaleGuess("temperature", "°C", 1.0, 0.0, 0.55,
                            "signed, sub-zero to ~150"))
    # relative load / throttle as a 0..100 percentage
    if 0 <= vmin <= 5 and 90 <= vmax <= 110:
        g.append(ScaleGuess("percent", "%", 1.0, 0.0, 0.5, "0..100 range"))
    # percentage stored x10 (0..1000)
    if 0 <= vmin <= 50 and 900 <= vmax <= 1100:
        g.append(ScaleGuess("percent", "%", 0.1, 0.0, 0.4, "0..1000 (x10) range"))
    # temperature stored as (raw - 40) in a byte (classic KWP convention)
    if not signed and dtype == "u8" and vmax >= 120 and vmin <= 60:
        g.append(ScaleGuess("temperature", "°C", 1.0, -40.0, 0.35,
                            "u8 raw-40 convention (ambiguous)"))
    # lambda target stored x1000 (~0.7..1.4)
    if not signed and 600 <= vmin <= 1000 and 1000 <= vmax <= 1500 and n <= 24:
        g.append(ScaleGuess("lambda", "λ", 0.001, 0.0, 0.35, "~0.7..1.4 (x1000)"))
    # manifold pressure in mbar/hPa
    if not signed and 1000 <= vmax <= 3000 and vmin <= 400 and n >= 6:
        g.append(ScaleGuess("pressure", "mbar", 1.0, 0.0, 0.3, "manifold-pressure range"))

    return max(g, key=lambda x: x.confidence) if g else None


# Confidently-identified axis quantities that give a map's data some context.
QUANTITIES = frozenset({"rpm", "temperature", "percent", "pressure", "lambda", "index"})
DATA_APPLY_THRESHOLD = 0.3


def guess_data(axis_quantities, vmin: int, vmax: int,
               is_map: bool) -> Optional[ScaleGuess]:
    """Guess a map's **data** quantity / unit from the quantities of its axes plus
    the data's raw value range. This is far more ambiguous than an axis (many
    quantities share a range), so confidences are low and a guess is made only
    when the data range plausibly fits a candidate. Pass only the axes that were
    confidently identified. Returns the best match, or ``None``."""
    q = set(axis_quantities)
    cands: List[ScaleGuess] = []

    def add(quantity, unit, factor, offset, lo, hi, conf):
        if lo <= vmin and vmax <= hi:          # data range fits this quantity
            cands.append(ScaleGuess(quantity, unit, factor, offset, conf,
                                    "from axis pair + data range"))

    if is_map and "rpm" in q:                  # a 3D map with an rpm axis = engine map
        add("lambda", "λ", 0.001, 0.0, 600, 1500, 0.40)
        add("ignition", "°", 1.0, 0.0, -20, 70, 0.35)
        add("boost", "mbar", 1.0, 0.0, 800, 2600, 0.30)
        add("torque", "Nm", 1.0, 0.0, 0, 700, 0.25)
        add("fuel", "%", 1.0, 0.0, 0, 200, 0.22)
    if "rpm" in q and "temperature" in q:      # warm-up / temp correction
        add("correction", "%", 1.0, 0.0, 0, 250, 0.30)
    if "temperature" in q and "rpm" not in q:
        add("correction", "%", 1.0, 0.0, 0, 250, 0.25)
    if not is_map and "rpm" in q:              # a 2D function of rpm
        add("torque", "Nm", 1.0, 0.0, 0, 700, 0.25)
        add("ignition", "°", 1.0, 0.0, -20, 70, 0.20)

    return max(cands, key=lambda x: x.confidence) if cands else None
