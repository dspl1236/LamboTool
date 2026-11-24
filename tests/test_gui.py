"""
Smoke tests for the Tkinter GUI (:mod:`lambotool.gui`).

These are headless-safe: they skip when Tk cannot open a display (e.g. a
headless CI runner), and they never call ``mainloop``. They verify that the
app and its device map construct without error and that the catalog table
populates from an in-memory catalog dict (no firmware / corpus needed).
"""

from __future__ import annotations

import pytest

tk = pytest.importorskip("tkinter")

from lambotool import gui  # noqa: E402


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


def test_app_constructs(root):
    app = gui.LamboToolApp(root)
    root.update()  # run one event loop pass; raises if a callback is broken
    assert app.nb.index("end") == 2  # two tabs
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
