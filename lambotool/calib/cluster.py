"""
lambotool.calib.cluster
======================
Cluster map-finder candidates into a browsable **function tree**.

Two ways, picked automatically:

* **by name** — when the maps carry hierarchical names (A2L-confirmed, e.g.
  ``DATA_ApffCtl_Cord.ApffCtl_noModAdvPreDrv_T_VW``), the dotted namespace *is*
  the function tree, so group on it;
* **by region** — otherwise, group structurally: maps stored close together in
  the cal bank (a function's data is kept together) form a region, and within a
  region maps that share a breakpoint axis are grouped (they belong to the same
  function). This is heuristic — a browsing aid, not a verified call graph.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Tuple

from .mapdef import MapDef

DEFAULT_GAP = 0x40


@dataclass
class TreeNode:
    label: str
    maps: List[MapDef] = field(default_factory=list)
    children: List["TreeNode"] = field(default_factory=list)

    def total(self) -> int:
        """Number of maps in this subtree."""
        return len(self.maps) + sum(c.total() for c in self.children)

    def render(self, indent: int = 0, limit_maps: int = 0) -> List[str]:
        pad = "  " * indent
        lines: List[str] = []
        for c in self.children:
            n = c.total()
            lines.append(f"{pad}  {c.label}  ({n} map{'s' if n != 1 else ''})")
            lines += c.render(indent + 1, limit_maps)
        shown = self.maps[:limit_maps] if limit_maps else self.maps
        for m in shown:
            geom = "scalar" if m.kind == "scalar" else f"{m.rows}x{m.cols}"
            unit = f" [{m.unit}]" if m.unit else ""
            lines.append(f"{pad}  - @0x{m.address:06X} {geom}{unit}  {m.name}")
        if limit_maps and len(self.maps) > limit_maps:
            lines.append(f"{pad}  - … (+{len(self.maps) - limit_maps} more)")
        return lines


def _sort_tree(node: TreeNode) -> None:
    node.children.sort(key=lambda c: c.label)
    node.maps.sort(key=lambda m: m.address)
    for c in node.children:
        _sort_tree(c)


def _name_path(name: str) -> List[str]:
    """Grouping path for a (possibly dotted) name: the namespace components, then
    the full name as the leaf."""
    if "." in name:
        head, _, tail = name.rpartition(".")
        return [p for p in head.split(".") if p] + [tail]
    return [name]


def cluster_by_name(maps: List[MapDef]) -> TreeNode:
    root = TreeNode("root")
    for m in maps:
        node = root
        for part in _name_path(m.name)[:-1]:
            child = next((c for c in node.children if c.label == part), None)
            if child is None:
                child = TreeNode(part)
                node.children.append(child)
            node = child
        node.maps.append(m)
    _sort_tree(root)
    return root


def cluster_by_region(maps: List[MapDef], *, gap: int = DEFAULT_GAP,
                      subgroup_axis: bool = True) -> TreeNode:
    root = TreeNode("root")
    region: List[MapDef] = []
    region_end = 0

    def flush() -> None:
        if not region:
            return
        start = region[0].address
        end = max(m.address + m.raw_length for m in region)
        node = TreeNode(f"region 0x{start:06X}..0x{end:06X}")
        if subgroup_axis:
            by_axis: dict = {}
            for m in region:
                key = m.x_axis.address if m.x_axis is not None else None
                by_axis.setdefault(key, []).append(m)
            for key in sorted(by_axis, key=lambda k: (k is None, k or 0)):
                grp = by_axis[key]
                if key is not None and len(grp) > 1:
                    node.children.append(TreeNode(f"x-axis @0x{key:06X}", maps=list(grp)))
                else:
                    node.maps.extend(grp)
        else:
            node.maps = list(region)
        _sort_tree(node)
        root.children.append(node)

    for m in sorted(maps, key=lambda m: m.address):
        if region and m.address - region_end > gap:
            flush()
            region, region_end = [], 0
        region.append(m)
        region_end = max(region_end, m.address + m.raw_length)
    flush()
    return root


def build_tree(maps: List[MapDef], *, gap: int = DEFAULT_GAP) -> Tuple[str, TreeNode]:
    """Cluster ``maps`` into a function tree, choosing name vs region clustering.
    Returns ``(mode, root)``."""
    named = sum(1 for m in maps if m.source == "a2l" or "." in m.name)
    if maps and named >= len(maps) / 2:
        return "by name", cluster_by_name(maps)
    return "by region", cluster_by_region(maps, gap=gap)
