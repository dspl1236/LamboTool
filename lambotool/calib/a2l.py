"""
lambotool.calib.a2l
===================
Import ASAP2 (``.a2l``) calibration descriptions — DAMOS / A2L files — into
LamboTool :class:`~lambotool.calib.mapdef.MapDef` definitions. A2L is the
standard ASAM calibration format shipped with Bosch (MED9 / MED17 / MG1) and
most modern ECUs, so one importer gives real **named, scaled, dimensioned** maps
for every Bosch Lamborghini platform at once — a far stronger source than
hand-labelling.

Supported ASAP2 constructs (a pragmatic subset that covers real DAMOS output):

* ``CHARACTERISTIC`` — VALUE (scalar), CURVE (1-D), MAP (2-D), VAL_BLK (array).
  Positional fields: name, description, type, address, record-layout, max-diff,
  conversion, lower-limit, upper-limit, then ``AXIS_DESCR`` sub-blocks and the
  ``BYTE_ORDER`` / ``MATRIX_DIM`` keywords.
* ``RECORD_LAYOUT`` — the element data type from ``FNC_VALUES``.
* ``COMPU_METHOD`` — scaling: ``IDENTICAL``, ``LINEAR`` (``COEFFS_LINEAR a b``)
  and the linear case of ``RAT_FUNC`` (``COEFFS a b c d e f``); the unit string.
* ``AXIS_PTS`` — standalone axis arrays (address + type), resolved for
  ``COM_AXIS`` references so an axis gets its real breakpoint address.

Byte order: A2L addresses are the ECU's own; TriCore (MG1/MED17) is little-endian
and PowerPC (MED9) big-endian. Endianness is taken from a characteristic's
``BYTE_ORDER`` when present, else inferred from the address map (TriCore if the
median address is >= 0x80000000), else the ``endian`` argument.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

from .mapdef import Axis, MapDef, MapSet

# ASAP2 element type -> LamboTool dtype
_A2L_DTYPE = {
    "UBYTE": "u8", "SBYTE": "s8", "UWORD": "u16", "SWORD": "s16",
    "ULONG": "u32", "SLONG": "s32", "A_UINT64": "u64", "A_INT64": "s64",
    "FLOAT32_IEEE": "f32", "FLOAT64_IEEE": "f64",
}
_TOKEN_RE = re.compile(r'"(?:[^"\\]|\\.)*"|\S+')
# Match a quoted string (kept) OR a /* */ or // comment (removed). Matching the
# string first protects comment-like text inside strings (e.g. "http://…").
_COMMENT_RE = re.compile(r'"(?:[^"\\]|\\.)*"|/\*.*?\*/|//[^\n]*', re.DOTALL)


def _strip_comments(text: str) -> str:
    return _COMMENT_RE.sub(
        lambda m: m.group(0) if m.group(0)[:1] == '"' else " ", text)


def _num(tok: str) -> float:
    tok = tok.strip()
    try:
        if tok.lower().startswith("0x"):
            return float(int(tok, 16))
        return float(tok)
    except ValueError:
        return 0.0


def _addr(tok: str) -> int:
    tok = tok.strip()
    try:
        return int(tok, 16) if tok.lower().startswith("0x") else int(tok)
    except ValueError:
        return 0


def _is_num(tok: str) -> bool:
    t = tok.strip()
    if t.lower().startswith("0x"):
        return all(c in "0123456789abcdefABCDEF" for c in t[2:]) and len(t) > 2
    return bool(re.fullmatch(r"[+-]?\d+(\.\d*)?([eE][+-]?\d+)?", t))


def _unquote(tok: str) -> str:
    if len(tok) >= 2 and tok[0] == '"' and tok[-1] == '"':
        return tok[1:-1].replace('\\"', '"')
    return tok


# ── token stream ──────────────────────────────────────────────────────────────

class _Stream:
    def __init__(self, text: str):
        self._it = _TOKEN_RE.finditer(text)
        self._pushed: Optional[str] = None

    def next(self) -> Optional[str]:
        if self._pushed is not None:
            t, self._pushed = self._pushed, None
            return t
        m = next(self._it, None)
        return m.group(0) if m else None

    def push(self, tok: str) -> None:
        self._pushed = tok

    def skip_block(self) -> None:
        """Consume tokens up to and including the matching ``/end`` of a block
        already opened (depth starts at 1)."""
        depth = 1
        while depth:
            t = self.next()
            if t is None:
                return
            if t == "/begin":
                depth += 1
                self.next()            # the block type name
            elif t == "/end":
                depth -= 1
                self.next()            # the block type name


# ── parsed A2L model ──────────────────────────────────────────────────────────

@dataclass
class A2LAxis:
    attribute: str = ""
    conversion: str = ""
    max_points: int = 0
    axis_pts_ref: str = ""


@dataclass
class A2LCharacteristic:
    name: str
    ctype: str
    address: int
    record_layout: str = ""
    conversion: str = ""
    description: str = ""
    byte_order: str = ""           # "MSB_FIRST" | "MSB_LAST" | ""
    matrix_dim: List[int] = field(default_factory=list)
    axes: List[A2LAxis] = field(default_factory=list)


@dataclass
class A2LCompuMethod:
    name: str
    ctype: str = ""
    unit: str = ""
    factor: float = 1.0
    offset: float = 0.0
    linear: bool = True            # False when non-linear (TAB/FORM) -> scaling unknown


@dataclass
class A2LAxisPts:
    name: str
    address: int
    conversion: str = ""
    dtype: str = "u16"
    max_points: int = 0


@dataclass
class A2LFile:
    project: str = ""
    module: str = ""
    characteristics: List[A2LCharacteristic] = field(default_factory=list)
    record_layouts: Dict[str, str] = field(default_factory=dict)   # name -> dtype
    compu_methods: Dict[str, A2LCompuMethod] = field(default_factory=dict)
    axis_pts: Dict[str, A2LAxisPts] = field(default_factory=dict)


# ── block parsers ─────────────────────────────────────────────────────────────

def _parse_axis_descr(s: _Stream) -> A2LAxis:
    ax = A2LAxis()
    ax.attribute = s.next() or ""
    s.next()                                   # input quantity
    ax.conversion = s.next() or ""
    ax.max_points = int(_num(s.next() or "0"))
    s.next()                                   # lower
    s.next()                                   # upper
    while True:
        t = s.next()
        if t is None or (t == "/end"):
            if t == "/end":
                s.next()                       # AXIS_DESCR
            break
        if t == "AXIS_PTS_REF":
            ax.axis_pts_ref = s.next() or ""
        elif t == "/begin":
            s.skip_block()
    return ax


def _parse_characteristic(s: _Stream) -> Optional[A2LCharacteristic]:
    name = s.next()
    desc = s.next()
    ctype = s.next()
    addr = s.next()
    if name is None or ctype is None or addr is None:
        return None
    c = A2LCharacteristic(name=_unquote(name), ctype=ctype or "", address=_addr(addr))
    c.description = _unquote(desc or "")
    c.record_layout = s.next() or ""
    s.next()                                   # max-diff
    c.conversion = s.next() or ""
    s.next()                                   # lower
    s.next()                                   # upper
    while True:
        t = s.next()
        if t is None:
            break
        if t == "/end":
            s.next()                           # CHARACTERISTIC
            break
        if t == "/begin":
            bt = s.next()
            if bt == "AXIS_DESCR":
                c.axes.append(_parse_axis_descr(s))
            else:
                s.skip_block()
        elif t == "BYTE_ORDER":
            c.byte_order = s.next() or ""
        elif t == "MATRIX_DIM":
            while True:
                nxt = s.next()
                if nxt is None:
                    break
                if _is_num(nxt):
                    c.matrix_dim.append(int(_num(nxt)))
                else:
                    s.push(nxt)
                    break
    return c


def _parse_compu_method(s: _Stream) -> A2LCompuMethod:
    name = s.next() or ""
    s.next()                                   # description
    ctype = s.next() or ""
    s.next()                                   # format
    unit = _unquote(s.next() or "")
    cm = A2LCompuMethod(name=name, ctype=ctype, unit=unit)
    if ctype in ("IDENTICAL", "IDENTITY"):
        cm.factor, cm.offset, cm.linear = 1.0, 0.0, True
    while True:
        t = s.next()
        if t is None:
            break
        if t == "/end":
            s.next()                           # COMPU_METHOD
            break
        if t == "/begin":
            s.skip_block()
        elif t == "COEFFS_LINEAR":
            a = _num(s.next() or "1")
            b = _num(s.next() or "0")
            cm.factor, cm.offset, cm.linear = a, b, True
        elif t == "COEFFS":
            a = _num(s.next() or "0")
            b = _num(s.next() or "1")
            c = _num(s.next() or "0")
            d = _num(s.next() or "0")
            e = _num(s.next() or "0")
            f = _num(s.next() or "1")
            # INT = (a*P^2+b*P+c)/(d*P^2+e*P+f); linear iff a=d=e=0, b!=0:
            #   P = (INT*f - c)/b
            if a == 0 and d == 0 and e == 0 and b != 0:
                cm.factor, cm.offset, cm.linear = f / b, -c / b, True
            else:
                cm.factor, cm.offset, cm.linear = 1.0, 0.0, False
    return cm


def _parse_axis_pts(s: _Stream) -> A2LAxisPts:
    name = s.next() or ""
    s.next()                                   # description
    addr = _addr(s.next() or "0")
    s.next()                                   # input quantity
    rl = s.next() or ""                        # record layout (holds dtype)
    ap = A2LAxisPts(name=name, address=addr, conversion="")
    s.next()                                   # max-diff
    conv = s.next() or ""
    ap.conversion = conv
    mp = s.next()                              # max axis points
    ap.max_points = int(_num(mp or "0"))
    ap._record_layout = rl  # type: ignore[attr-defined]
    # consume to /end
    while True:
        t = s.next()
        if t is None:
            break
        if t == "/end":
            s.next()
            break
        if t == "/begin":
            s.skip_block()
    return ap


def _parse_record_layout_block(s: _Stream):
    name = s.next() or ""
    dtype = ""
    while True:
        t = s.next()
        if t is None:
            break
        if t == "/end":
            s.next()                           # RECORD_LAYOUT
            break
        if t == "/begin":
            s.skip_block()
        elif t == "FNC_VALUES":
            s.next()                           # position index
            dtype = s.next() or ""             # the data type
        elif t in ("AXIS_PTS_X", "AXIS_PTS_Y") and not dtype:
            s.next()                           # position
            dtype = s.next() or ""
    return name, dtype


# ── top-level parse ───────────────────────────────────────────────────────────

def parse_a2l(text: str) -> A2LFile:
    """Parse an A2L document (already read as text) into an :class:`A2LFile`."""
    text = _strip_comments(text)
    s = _Stream(text)
    a2l = A2LFile()
    rl_dtype: Dict[str, str] = {}
    while True:
        t = s.next()
        if t is None:
            break
        if t == "/begin":
            bt = s.next()
            if bt == "CHARACTERISTIC":
                c = _parse_characteristic(s)
                if c is not None:
                    a2l.characteristics.append(c)
            elif bt == "COMPU_METHOD":
                cm = _parse_compu_method(s)
                a2l.compu_methods[cm.name] = cm
            elif bt == "RECORD_LAYOUT":
                name, dt = _parse_record_layout_block(s)
                if name:
                    rl_dtype[name] = dt
            elif bt == "AXIS_PTS":
                ap = _parse_axis_pts(s)
                a2l.axis_pts[ap.name] = ap
            elif bt == "PROJECT":
                s.next()                         # short-name (e.g. P1649)
                a2l.project = _unquote(s.next() or "")   # long-name
            elif bt == "MODULE":
                a2l.module = _unquote(s.next() or "")    # module name; then descend
            elif bt in ("HEADER", "MOD_PAR", "MOD_COMMON"):
                pass                             # descend to read nested blocks
            else:
                # A2ML, IF_DATA, MEASUREMENT, COMPU_VTAB/TAB, FUNCTION, GROUP,
                # BLOB, TYPEDEF_*, INSTANCE, UNIT, anything else: skip whole block.
                s.skip_block()
    # resolve record-layout dtypes onto axis_pts
    a2l.record_layouts = rl_dtype
    for ap in a2l.axis_pts.values():
        rl = getattr(ap, "_record_layout", "")
        ap.dtype = _A2L_DTYPE.get(rl_dtype.get(rl, ""), "u16")
    return a2l


# ── A2L -> MapSet ─────────────────────────────────────────────────────────────

def _infer_endian(a2l: A2LFile, endian: Optional[str]) -> str:
    if endian in ("be", "le"):
        return endian
    addrs = [c.address for c in a2l.characteristics if c.address]
    if addrs:
        addrs.sort()
        median = addrs[len(addrs) // 2]
        return "le" if median >= 0x80000000 else "be"
    return "be"


def _axis_from(a2l: A2LFile, a: A2LAxis, endian: str) -> Axis:
    cm = a2l.compu_methods.get(a.conversion)
    ap = a2l.axis_pts.get(a.axis_pts_ref)
    ax = Axis(name=a.axis_pts_ref or a.conversion, count=a.max_points, endian=endian)
    if ap is not None:
        ax.address = ap.address
        ax.dtype = ap.dtype
        if ap.max_points:
            ax.count = ap.max_points
    if cm is not None and cm.linear:
        ax.factor, ax.offset, ax.unit = cm.factor, cm.offset, cm.unit
    elif cm is not None:
        ax.unit = cm.unit
    return ax


def a2l_to_mapset(a2l: A2LFile, endian: Optional[str] = None,
                  source: str = "a2l") -> MapSet:
    """Convert a parsed :class:`A2LFile` into a :class:`MapSet` of MapDefs.

    ``endian`` forces byte order ('be'/'le'); by default it is inferred from each
    characteristic's ``BYTE_ORDER`` or the overall address map.
    """
    default_endian = _infer_endian(a2l, endian)
    ms = MapSet(base_pn=a2l.project, note=f"imported from A2L ({a2l.module or 'module'})")
    skipped = 0
    for c in a2l.characteristics:
        if c.ctype in ("ASCII", "CUBOID", "CUBE_4", "CUBE_5"):
            skipped += 1
            continue
        if c.byte_order == "MSB_FIRST":
            en = "be"
        elif c.byte_order == "MSB_LAST":
            en = "le"
        else:
            en = default_endian
        dtype = _A2L_DTYPE.get(a2l.record_layouts.get(c.record_layout, ""), "u16")
        cm = a2l.compu_methods.get(c.conversion)
        factor, offset, unit, note = 1.0, 0.0, "", ""
        if cm is not None:
            unit = cm.unit
            if cm.linear:
                factor, offset = cm.factor, cm.offset
            else:
                note = f"non-linear conversion {cm.name} ({cm.ctype})"
        m = MapDef(name=c.name, address=c.address, dtype=dtype, factor=factor,
                   offset=offset, unit=unit, endian=en, source=source,
                   note=(c.description or note)[:200])
        if c.ctype == "VALUE":
            m.kind, m.rows, m.cols = "scalar", 1, 1
        elif c.ctype == "CURVE":
            m.kind, m.rows = "curve", 1
            if c.axes:
                m.x_axis = _axis_from(a2l, c.axes[0], en)
                m.cols = m.x_axis.count or 1
        elif c.ctype == "MAP":
            m.kind = "map"
            if len(c.axes) >= 1:
                m.x_axis = _axis_from(a2l, c.axes[0], en)
                m.cols = m.x_axis.count or 1
            if len(c.axes) >= 2:
                m.y_axis = _axis_from(a2l, c.axes[1], en)
                m.rows = m.y_axis.count or 1
        elif c.ctype == "VAL_BLK":
            m.kind = "block"
            if len(c.matrix_dim) >= 2:
                m.cols, m.rows = c.matrix_dim[0], c.matrix_dim[1]
            elif len(c.matrix_dim) == 1:
                m.cols = c.matrix_dim[0]
        else:
            skipped += 1
            continue
        ms.maps.append(m)
    if skipped:
        ms.note += f"; {skipped} non-table characteristic(s) skipped"
    return ms


def import_a2l(path, endian: Optional[str] = None) -> MapSet:
    """Read and import an A2L file into a :class:`MapSet`."""
    text = Path(path).read_text(encoding="utf-8", errors="replace")
    return a2l_to_mapset(parse_a2l(text), endian=endian)
