"""
lambotool.calib.mapdef
======================
MIT-original calibration map-definition model, with canonical JSON and TunerPro
XDF export.

A definition is independent of any single image: it names a region of the cal
bank, its element type / geometry and its scaling, so one set of defs applies to
every variant of a layout. ``source`` records provenance — ``differential``
(found by cross-variant diffing), ``fr`` (labelled from a Funktionsrahmen) or
``manual``.
"""

from __future__ import annotations

import json
import struct
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import List, Optional

# dtype -> (big-endian struct fmt, size bytes, signed, float)
DTYPES = {
    "u8": (">B", 1, False, False), "s8": (">b", 1, True, False),
    "u16": (">H", 2, False, False), "s16": (">h", 2, True, False),
    "u32": (">I", 4, False, False), "s32": (">i", 4, True, False),
    "f32": (">f", 4, True, True),
    "u64": (">Q", 8, False, False), "s64": (">q", 8, True, False),
    "f64": (">d", 8, True, True),
}


def dtype_size(dtype: str) -> int:
    return DTYPES[dtype][1]


def dtype_fmt(dtype: str, endian: str = "be") -> str:
    """struct format for ``dtype`` in the given byte order ('be' or 'le')."""
    fmt = DTYPES[dtype][0]
    return ("<" + fmt[1:]) if endian == "le" else fmt


@dataclass
class Axis:
    name: str = ""
    address: Optional[int] = None
    count: int = 0
    dtype: str = "u16"
    factor: float = 1.0
    offset: float = 0.0
    unit: str = ""
    endian: str = "be"             # "be" (PowerPC) | "le" (TriCore)


@dataclass
class MapDef:
    name: str
    address: int
    kind: str = "block"            # scalar | curve | map | block
    dtype: str = "u16"
    rows: int = 1
    cols: int = 1
    x_axis: Optional[Axis] = None
    y_axis: Optional[Axis] = None
    factor: float = 1.0
    offset: float = 0.0
    unit: str = ""
    endian: str = "be"             # "be" (PowerPC) | "le" (TriCore)
    source: str = "manual"         # differential | fr | a2l | manual | structural
    note: str = ""
    score: float = 0.0             # map-finder quality score (0 for non-finder defs)

    @property
    def raw_length(self) -> int:
        return self.rows * self.cols * dtype_size(self.dtype)

    def read(self, data: bytes):
        """Read the physical (scaled) value(s) for this map from ``data``."""
        fmt = dtype_fmt(self.dtype, self.endian)
        size = dtype_size(self.dtype)
        rows = []
        off = self.address
        for _ in range(self.rows):
            row = []
            for _ in range(self.cols):
                (raw,) = struct.unpack_from(fmt, data, off)
                row.append(raw * self.factor + self.offset)
                off += size
            rows.append(row)
        if self.kind == "scalar":
            return rows[0][0]
        if self.rows == 1:
            return rows[0]
        return rows

    def encode_value(self, value: float) -> int | float:
        """Scaled (physical) value -> the raw stored number, the inverse of the
        scaling :meth:`read` applies. Integer dtypes are rounded and clamped to
        the type's range; float dtypes are passed through unrounded."""
        _, size, signed, is_float = DTYPES[self.dtype]
        if is_float:
            return float(value)
        raw = round((value - self.offset) / self.factor) if self.factor else 0
        bits = size * 8
        lo, hi = (-(1 << (bits - 1)), (1 << (bits - 1)) - 1) if signed else (0, (1 << bits) - 1)
        return max(lo, min(hi, int(raw)))

    def as_grid(self, values) -> list:
        """Normalise :meth:`read`-shaped values (a scalar, a single row, or rows
        of cols) into a rows x cols nested list."""
        if self.kind == "scalar" or (self.rows == 1 and self.cols == 1):
            v = values
            while isinstance(v, (list, tuple)):
                v = v[0]
            return [[v]]
        if self.rows == 1:
            return [list(values)]
        return [list(r) for r in values]

    def write(self, buf: bytearray, values) -> None:
        """Encode ``values`` (the same shape :meth:`read` returns) back into
        ``buf`` in place, at this map's address. ``buf`` is a mutable bytearray
        that must already be large enough to hold the map. Round-trips exactly
        with :meth:`read` for identity scaling (factor 1, offset 0)."""
        fmt = dtype_fmt(self.dtype, self.endian)
        size = dtype_size(self.dtype)
        grid = self.as_grid(values)
        off = self.address
        for r in range(self.rows):
            for c in range(self.cols):
                struct.pack_into(fmt, buf, off, self.encode_value(grid[r][c]))
                off += size


@dataclass
class MapSet:
    base_pn: str = ""
    asw_id: str = ""
    image_size: int = 0
    note: str = ""
    maps: List[MapDef] = field(default_factory=list)

    # ── JSON ──────────────────────────────────────────────────────────────
    def to_dict(self) -> dict:
        return {
            "base_pn": self.base_pn, "asw_id": self.asw_id,
            "image_size": self.image_size, "note": self.note,
            "maps": [asdict(m) for m in self.maps],
        }

    @classmethod
    def from_dict(cls, d: dict) -> "MapSet":
        maps = []
        for md in d.get("maps", []):
            md = dict(md)
            xa = md.pop("x_axis", None)
            ya = md.pop("y_axis", None)
            m = MapDef(**md)
            m.x_axis = Axis(**xa) if xa else None
            m.y_axis = Axis(**ya) if ya else None
            maps.append(m)
        return cls(base_pn=d.get("base_pn", ""), asw_id=d.get("asw_id", ""),
                   image_size=d.get("image_size", 0), note=d.get("note", ""),
                   maps=maps)

    def save_json(self, path) -> None:
        Path(path).write_text(json.dumps(self.to_dict(), indent=2), encoding="utf-8")

    @classmethod
    def load_json(cls, path) -> "MapSet":
        return cls.from_dict(json.loads(Path(path).read_text(encoding="utf-8")))

    # ── TunerPro XDF export ───────────────────────────────────────────────
    def to_xdf(self) -> str:
        sz = self.image_size or 0x200000
        lsb = 1 if self.maps and all(m.endian == "le" for m in self.maps) else 0
        out = [
            "<!-- Generated by LamboTool (lambotool.calib) -->",
            '<XDFFORMAT version="1.60">',
            "  <XDFHEADER>",
            "    <flags>0x1</flags>",
            f"    <deftitle>{_x(self.base_pn or 'LamboTool')} {_x(self.asw_id)}</deftitle>",
            f"    <description>LamboTool calibration defs ({len(self.maps)} items)</description>",
            '    <BASEOFFSET offset="0" subtract="0" />',
            '    <DEFAULTS datasizeinbits="16" sigdigits="2" outputtype="1" '
            f'signed="0" lsbfirst="{lsb}" float="0" />',
            f'    <REGION type="0xFFFFFFFF" startaddress="0x0" size="0x{sz:X}" '
            'regioncolor="0x0" regionflags="0x0" name="Binary File" desc="" />',
            "  </XDFHEADER>",
        ]
        for uid, m in enumerate(self.maps, start=1):
            out.extend(_map_xdf(m, uid))
        out.append("</XDFFORMAT>")
        return "\n".join(out) + "\n"


def _x(s) -> str:
    return (str(s).replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;"))


def _math(factor: float, offset: float) -> str:
    if factor == 1.0 and offset == 0.0:
        return "X"
    if offset == 0.0:
        return f"X*{factor}"
    return f"X*{factor}+{offset}"


def _map_xdf(m: MapDef, uid: int) -> List[str]:
    bits = dtype_size(m.dtype) * 8
    eq = _math(m.factor, m.offset)
    if m.kind == "scalar":
        lines = [f'  <XDFCONSTANT uniqueid="0x{uid:X}">',
                 f"    <title>{_x(m.name)}</title>",
                 f'    <EMBEDDEDDATA mmedaddress="0x{m.address:X}" '
                 f'mmedelementsizebits="{bits}" mmedrowcount="1" '
                 'mmedmajorstridebits="0" mmedminorstridebits="0" />']
        if m.unit:
            lines.append(f"    <units>{_x(m.unit)}</units>")
        lines.append(f'    <MATH equation="{_x(eq)}"><VAR id="X" /></MATH>')
        lines.append("  </XDFCONSTANT>")
        return lines
    lines = [f'  <XDFTABLE uniqueid="0x{uid:X}">', f"    <title>{_x(m.name)}</title>",
             '    <XDFAXIS id="x">']
    lines += _axis_xdf(m.x_axis, m.cols)
    lines += ['    </XDFAXIS>', '    <XDFAXIS id="y">']
    lines += _axis_xdf(m.y_axis, m.rows)
    lines += ['    </XDFAXIS>', '    <XDFAXIS id="z">',
              f'      <EMBEDDEDDATA mmedaddress="0x{m.address:X}" '
              f'mmedelementsizebits="{bits}" mmedrowcount="{m.rows}" '
              f'mmedcolcount="{m.cols}" mmedmajorstridebits="0" '
              'mmedminorstridebits="0" />']
    if m.unit:
        lines.append(f"      <units>{_x(m.unit)}</units>")
    lines += [f'      <MATH equation="{_x(eq)}"><VAR id="X" /></MATH>',
              '    </XDFAXIS>', '  </XDFTABLE>']
    return lines


def _axis_xdf(axis: Optional[Axis], count: int) -> List[str]:
    if axis is not None and axis.address is not None:
        n = axis.count or count
        bits = dtype_size(axis.dtype) * 8
        eq = _math(axis.factor, axis.offset)
        lines = [f"      <indexcount>{n}</indexcount>",
                 f'      <EMBEDDEDDATA mmedaddress="0x{axis.address:X}" '
                 f'mmedelementsizebits="{bits}" mmedcolcount="{n}" '
                 'mmedmajorstridebits="0" mmedminorstridebits="0" />']
        if axis.unit:
            lines.append(f"      <units>{_x(axis.unit)}</units>")
        lines.append(f'      <MATH equation="{_x(eq)}"><VAR id="X" /></MATH>')
        return lines
    # No axis data: a simple 0..n-1 index label axis.
    lines = [f"      <indexcount>{count}</indexcount>", '      <embedinfo type="1" />']
    lines += [f'      <LABEL index="{i}" value="{i}" />' for i in range(count)]
    return lines
