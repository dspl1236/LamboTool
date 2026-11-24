"""
lambotool.calib.fr
==================
Funktionsrahmen (FR) convention labelling for discovered calibration maps.

Differential discovery (:mod:`lambotool.calib.diffscan`) finds *where* the maps
are; this module helps say *what* they are. It carries a curated table of the
common Bosch Motronic / MED-family map archetypes — the Funktionsrahmen naming
and structure conventions (``KF`` = Kennfeld / 2-D map, ``KL`` = Kennlinie /
curve; ignition ``KFZW``, torque ``KFMIOP``/``KFMIRL``, pedal ``KFPED``, fuelling
``LAMFA``/``KFLBTS``, boost ``KFLDRL``, MAF ``MLHFM``) — and:

* :func:`classify_map` — a geometry/axis heuristic that *suggests* a function
  class for a discovered map (it does not claim a definitive identification).
* :func:`apply_labels` — annotate a :class:`~lambotool.calib.mapdef.MapSet` with
  FR names / units / kinds from an address→archetype mapping.

The table is LamboTool-original, re-derived from public Funktionsrahmen material
(the NefMoto/TTQS ME7.1 translation and the MED9.1 TFSI FR) as *convention*
facts, not copied. Important honesty note: the Aventador engine ECU is **Magneti
Marelli**, not Bosch, so these FR names are applied as interpretive *labels* and
conventions — they are not the Marelli ECU's own internal identifiers.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

from .mapdef import MapDef, MapSet


@dataclass(frozen=True)
class FrArchetype:
    key: str                 # FR identifier, e.g. "KFZW"
    name: str                # human description
    kind: str                # scalar | curve | map
    x_axis: str = ""         # axis role: rpm/load/pedal/temp/lambda/maf/throttle
    y_axis: str = ""
    unit: str = ""
    klass: str = ""          # function class (ignition/fuelling/torque/boost/...)
    note: str = ""


# Curated common archetypes (rpm×load unless noted). Facts/conventions only.
FR_ARCHETYPES: Tuple[FrArchetype, ...] = (
    FrArchetype("KFZW", "Ignition timing map", "map", "rpm", "load", "°CA",
                "ignition", "fundamental spark advance vs speed/load"),
    FrArchetype("KFZWOP", "Optimal ignition map", "map", "rpm", "load", "°CA",
                "ignition", "knock-free optimum advance"),
    FrArchetype("KFZW2", "Ignition timing map (second)", "map", "rpm", "load",
                "°CA", "ignition"),
    FrArchetype("ZWGRU", "Fundamental ignition", "map", "rpm", "load", "°CA",
                "ignition"),
    FrArchetype("KFMIOP", "Optimal torque map", "map", "rpm", "load", "Nm",
                "torque", "optimum (indicated) engine torque"),
    FrArchetype("KFMIRL", "Load from torque", "map", "rpm", "torque", "%",
                "torque", "converts torque demand to relative charge rl"),
    FrArchetype("KFPED", "Accelerator pedal map", "map", "rpm", "pedal", "%",
                "torque", "driver torque request"),
    FrArchetype("LAMFA", "Basic fuelling (lambda) map", "map", "rpm", "load",
                "λ", "fuelling", "lambda setpoint / enrichment"),
    FrArchetype("LAMFAW", "Fuelling map (warm)", "map", "rpm", "load", "λ",
                "fuelling"),
    FrArchetype("KFLBTS", "Lambda component protection", "map", "rpm", "load",
                "λ", "fuelling", "LAMBTS high-load enrichment"),
    FrArchetype("KFLAMKR", "Knock lambda map", "map", "rpm", "load", "λ",
                "fuelling", "enrichment under knock"),
    FrArchetype("KFLDRL", "Charge-pressure / boost target", "map", "rpm", "load",
                "mbar", "boost", "LDR — not applicable on NA engines"),
    FrArchetype("KFLDHBN", "Boost limit map", "map", "rpm", "load", "mbar",
                "boost"),
    FrArchetype("KFKHFM", "MAF sensor correction", "map", "maf", "", "%",
                "air", "hot-film air-mass correction"),
    FrArchetype("MLHFM", "MAF linearization curve", "curve", "maf", "", "kg/h",
                "air", "HFM sensor voltage→air-mass transfer"),
    FrArchetype("KFURL", "Load correction map", "map", "rpm", "load", "%",
                "air"),
    FrArchetype("KFTATM", "Exhaust-gas temperature model", "map", "rpm", "load",
                "°C", "thermal"),
    FrArchetype("KFWDKMSN", "Throttle plate limit (min)", "map", "rpm", "load",
                "%", "air"),
    FrArchetype("KFWDKSMX", "Throttle plate limit (max)", "map", "rpm", "load",
                "%", "air"),
    FrArchetype("KRKTE", "Injector constant", "scalar", "", "", "ms/(kg/h)",
                "fuelling", "injector flow / battery-voltage correction"),
    FrArchetype("NMAX", "Rev limiter", "scalar", "", "", "rpm", "limiter"),
    FrArchetype("VMAX", "Speed limiter", "scalar", "", "", "km/h", "limiter"),
)

_BY_KEY: Dict[str, FrArchetype] = {a.key: a for a in FR_ARCHETYPES}
PREFIX_KIND = {"KF": "map", "KL": "curve"}


def lookup(key: str) -> Optional[FrArchetype]:
    return _BY_KEY.get(key.upper())


def classify_map(m: MapDef) -> Tuple[str, List[str]]:
    """Suggest a function class for a discovered map from its geometry.

    Returns ``(klass, candidate_keys)`` — a coarse class ("scalar", "curve-1d",
    "map-2d …") and FR archetype keys whose shape matches. This is a *hint* from
    shape alone, not an identification.
    """
    rows, cols = max(1, m.rows), max(1, m.cols)
    if m.kind == "scalar" or (rows == 1 and cols == 1):
        keys = [a.key for a in FR_ARCHETYPES if a.kind == "scalar"]
        return "scalar (constant / threshold / limiter)", keys
    if m.kind == "curve" or rows == 1 or cols == 1:
        keys = [a.key for a in FR_ARCHETYPES if a.kind == "curve"]
        return "curve-1d (linearization / correction / vs-rpm limit)", keys
    # 2-D map: the rpm×load archetype family
    keys = [a.key for a in FR_ARCHETYPES if a.kind == "map"]
    return "map-2d (rpm×load family: ignition / fuelling / torque)", keys


def apply_labels(ms: MapSet, labels: Dict[int, str],
                 source: str = "fr") -> int:
    """Annotate maps in ``ms`` from ``{address: FR-key}``.

    For each map whose ``address`` is in ``labels``, set its name to the FR key
    and copy the archetype's kind / unit / axis roles (as a note) and ``source``.
    Returns the number of maps labelled.
    """
    n = 0
    for m in ms.maps:
        key = labels.get(m.address)
        if not key:
            continue
        arche = lookup(key)
        m.name = key
        m.source = source
        if arche is not None:
            m.unit = arche.unit or m.unit
            if arche.kind in ("scalar", "curve", "map"):
                m.kind = arche.kind
            axes = " × ".join(a for a in (arche.x_axis, arche.y_axis) if a)
            m.note = f"{arche.name} [{arche.klass}]" + (f"; axes {axes}" if axes else "")
        else:
            m.note = "FR label (unknown archetype)"
        n += 1
    return n
