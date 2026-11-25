"""
Smoke tests for the Tkinter GUI (:mod:`lambotool.gui`).

These are headless-safe: they skip when Tk cannot open a display (e.g. a
headless CI runner), and they never call ``mainloop``. They verify that the
app and its device map construct without error and that the catalog table
populates from an in-memory catalog dict (no firmware / corpus needed).
"""

from __future__ import annotations

import re
import struct

import pytest

tk = pytest.importorskip("tkinter")

from lambotool import gui  # noqa: E402
from lambotool.calib import EngineImage, MapDef, MapSet  # noqa: E402


@pytest.fixture()
def root():
    try:
        r = tk.Tk()
    except tk.TclError:
        pytest.skip("no display / Tk unavailable")
    r.withdraw()
    yield r
    r.destroy()


def test_human_size():
    assert gui._human_size(2 * 1024 * 1024) == "2 MiB"
    assert gui._human_size(256 * 1024) == "256 KiB"
    assert gui._human_size(0) == "0 B"


def test_heat_color():
    assert gui._heat_color(0.0) == "#2b6cb0"   # low -> blue
    assert gui._heat_color(0.5) == "#edf2f7"   # mid -> light
    assert gui._heat_color(1.0) == "#c53030"   # high -> red
    assert gui._heat_color(-1) == gui._heat_color(0.0)   # clamps
    assert gui._heat_color(2) == gui._heat_color(1.0)
    assert re.fullmatch(r"#[0-9a-f]{6}", gui._heat_color(0.3))


def test_fmt_cell():
    assert gui._fmt_cell(1000) == "1000"
    assert gui._fmt_cell(1000.0) == "1000"     # integral float -> no decimal
    assert gui._fmt_cell(12.5) == "12.5"


def test_app_constructs(root):
    app = gui.LamboToolApp(root)
    root.update()  # run one event loop pass; raises if a callback is broken
    assert app.nb.index("end") == 3  # three tabs: Identify/Extract, Catalog, Calibration
    # Device map draws its empty-state hint without a loaded file.
    app._draw_device_map()
    root.update()


def test_catalog_table_from_dict(root):
    app = gui.LamboToolApp(root)
    cat = {
        "summary": {
            "base_part_numbers": 2, "distinct_variants": 3, "engine_base_pns": 1,
            "lamborghini_base_pns": 1, "sgo_files_scanned": 3, "frf_total": 0,
        },
        "groups": [
            {
                "base_pn": "470909049", "platform": "Lamborghini Aventador (LB834)",
                "module_class": "Engine control unit (ECU)",
                "vendor_class": "Lamborghini", "group": "909", "is_engine": True,
                "variant_count": 2, "suffixes": ["AG"], "versions": ["1501"],
                "frf_count": 0, "frf_only": False,
                "variants": [{"full_pn": "470909049AG", "version": "1501",
                              "sets": ["2020"]}],
                "engine_detail": {
                    "mcu": "Freescale/NXP MPC5500-family PowerPC",
                    "device_size": 0x200000,
                    "structure": [{"index": 0, "address": 0x40000,
                                   "size": 0x100000, "role": "code"}],
                    "build_labels": ["L0B71B00_MY15RC_JAP_PC76_293"],
                },
            },
            {
                "base_pn": "4H0907551", "platform": "Shared VAG (Audi D4 A8 class)",
                "module_class": "Control unit (VAG group 907)",
                "vendor_class": "Shared-Audi/VAG", "group": "907",
                "is_engine": False, "variant_count": 1, "suffixes": ["A"],
                "versions": ["0003"], "frf_count": 0, "frf_only": False,
                "variants": [{"full_pn": "4H0907551A", "version": "0003",
                              "sets": ["2018"]}],
            },
        ],
    }
    app._load_catalog_dict(cat)
    root.update()
    assert len(app.cat_tree.get_children()) == 2

    # Filter to the engine's platform.
    app.platform_var.set("Lamborghini Aventador (LB834)")
    app._refresh_table()
    root.update()
    rows = app.cat_tree.get_children()
    assert len(rows) == 1

    # Selecting the engine populates the detail panel with its MCU + label.
    app.cat_tree.selection_set(rows[0])
    app._on_group_select()
    root.update()
    detail = app.detail_text.get("1.0", "end")
    assert "MPC5500" in detail
    assert "L0B71B00_MY15RC_JAP_PC76_293" in detail


def test_search_filter(root):
    app = gui.LamboToolApp(root)
    cat = {
        "summary": {},
        "groups": [
            {"base_pn": "470909049", "platform": "Lamborghini Aventador (LB834)",
             "module_class": "Engine control unit (ECU)",
             "vendor_class": "Lamborghini", "group": "909", "is_engine": True,
             "variant_count": 1, "suffixes": [], "versions": ["1501"],
             "frf_count": 0, "variants": []},
            {"base_pn": "4ML907389", "platform": "Lamborghini Urus",
             "module_class": "Control unit (VAG group 907)",
             "vendor_class": "Lamborghini", "group": "907", "is_engine": False,
             "variant_count": 1, "suffixes": [], "versions": ["0010"],
             "frf_count": 0, "variants": []},
        ],
    }
    app._load_catalog_dict(cat)
    app.search_var.set("urus")
    root.update()
    assert len(app.cat_tree.get_children()) == 1


def test_calib_editor_roundtrip(root):
    """Load a synthetic image + maps, edit a scalar, apply, and confirm the
    working image bytes changed and the re-read cell reflects it."""
    app = gui.LamboToolApp(root)

    buf = bytearray(b"\x00" * 64)
    struct.pack_into(">H", buf, 0x10, 1000)
    app._cal_img = EngineImage(data=bytes(buf), source="mem", device_size=len(buf))
    app._cal_buf = bytearray(buf)

    ms = MapSet()
    ms.maps.append(MapDef("rpm_limit", 0x10, kind="scalar", dtype="u16"))
    ms.maps.append(MapDef("curve", 0x20, kind="curve", dtype="u16", rows=1, cols=4))
    app._mapset = ms
    app._cal_fill_map_tree()
    root.update()
    assert len(app.map_tree.get_children()) == 2

    # Select the scalar; its cell shows the stored value.
    app.map_tree.selection_set("0")
    app._cal_on_select()
    root.update()
    assert app._cur_map.name == "rpm_limit"
    assert len(app._cell_vars) == 1 and len(app._cell_vars[0]) == 1
    assert app._cell_vars[0][0].get() == "1000"

    # Edit and apply -> the working image is patched and marked dirty.
    app._cell_vars[0][0].set("2500")
    app._cal_apply()
    root.update()
    assert struct.unpack_from(">H", bytes(app._cal_buf), 0x10)[0] == 2500
    assert app._cal_dirty is True
    assert app._cell_vars[0][0].get() == "2500"   # re-read reflects the stored value
    assert str(app.cal_save_btn["state"]) == "normal"
