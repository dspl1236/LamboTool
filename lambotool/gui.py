"""
lambotool.gui
=============
A small Tkinter desktop front-end over the :mod:`lambotool` library.

It wraps the Phase-1 read/catalog functions directly (it imports and calls
:func:`lambotool.identify.identify_sgo`, :func:`lambotool.decode.extract` and
:func:`lambotool.catalog.build_catalog` — it does **not** shell out to the CLI):

* **Identify / Extract** tab — open one ``.sgo`` container, read its
  identification (part number, platform, module class, device size, block
  roles/addresses, MCU, decoded build labels) and a device-address map, and
  save a device-accurate ``.bin`` image.
* **Catalog** tab — scan one or more flashdaten directories (or load an existing
  ``docs/catalog.json``) into a searchable / sortable table of ECUs, filter by
  module class and platform, and drill into a part number to see its variants
  and build labels.

Everything is offline and read-only. Firmware paths are chosen by the user at
runtime; nothing is bundled, nothing is written except the image / catalog
files the user names. Launch with ``lambotool-gui`` or ``python -m lambotool.gui``.
"""

from __future__ import annotations

import json
import queue
import threading
from pathlib import Path

import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from . import __version__

# Colours for the device map (role -> fill).
_ROLE_COLORS = {
    "code": "#2b6cb0",
    "calibration": "#2f855a",
    "segment": "#718096",
}
_GAP_COLOR = "#e2e8f0"      # erased 0xFF flash
_GAP_OUTLINE = "#cbd5e0"
_MUTED = "#4a5568"


def _human_size(n: int) -> str:
    if n and n % (1024 * 1024) == 0:
        return f"{n // (1024 * 1024)} MiB"
    if n and n % 1024 == 0:
        return f"{n // 1024} KiB"
    return f"{n:,} B"


# The identification fields shown on the file tab, in display order.
_IDENT_FIELDS = [
    "File", "Size", "IDENT name", "Version", "Part number", "Base PN",
    "Platform", "Vendor class", "Module class", "Engine ECU", "Device size",
    "MCU", "Notes",
]

# Catalog table columns -> heading text.
_CAT_COLUMNS = {
    "base_pn": "Base PN",
    "platform": "Platform",
    "module_class": "Module class",
    "vendor": "Vendor",
    "variants": "Variants",
    "frf": "FRF",
    "versions": "Versions",
}
_CAT_NUMERIC = {"variants", "frf", "versions"}

_CAT_KEYS = {
    "base_pn": lambda g: g.get("base_pn", ""),
    "platform": lambda g: g.get("platform", ""),
    "module_class": lambda g: g.get("module_class", ""),
    "vendor": lambda g: g.get("vendor_class", ""),
    "variants": lambda g: g.get("variant_count", 0),
    "frf": lambda g: g.get("frf_count", 0),
    "versions": lambda g: len(g.get("versions", [])),
}


class LamboToolApp:
    """The whole application, built onto a caller-supplied Tk root.

    The constructor only builds widgets (it never calls ``mainloop``), so it is
    safe to instantiate in a test, pump one update and destroy.
    """

    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        root.title(f"LamboTool {__version__} - Lamborghini ECU flashdaten")
        root.geometry("1000x680")
        root.minsize(820, 560)

        # File-tab state.
        self._current_path: str | None = None
        self._info = None  # last EcuInfo, for the device map redraw

        # Catalog-tab state.
        self._roots: list[str] = []
        self._catalog: dict | None = None
        self._iid_to_group: dict[str, dict] = {}
        self._sort_col: str | None = None
        self._sort_desc = False
        self._build_queue: "queue.Queue" = queue.Queue()
        self._building = False

        self._status = tk.StringVar(value="Ready.")

        self._build_menu()

        self.nb = ttk.Notebook(root)
        self.nb.pack(fill="both", expand=True, padx=6, pady=(6, 0))
        self._build_file_tab()
        self._build_catalog_tab()

        status = ttk.Label(root, textvariable=self._status, anchor="w",
                           relief="sunken", padding=(6, 2))
        status.pack(fill="x", side="bottom")

    # ── menu ─────────────────────────────────────────────────────────────────
    def _build_menu(self) -> None:
        menubar = tk.Menu(self.root)
        filem = tk.Menu(menubar, tearoff=0)
        filem.add_command(label="Open SGO…", accelerator="Ctrl+O",
                          command=self._open_sgo)
        filem.add_command(label="Extract .bin…", command=self._extract_bin)
        filem.add_separator()
        filem.add_command(label="Load catalog JSON…", command=self._load_json)
        filem.add_command(label="Build catalog…", command=self._start_build)
        filem.add_command(label="Save catalog JSON…", command=self._save_json)
        filem.add_separator()
        filem.add_command(label="Exit", command=self.root.destroy)
        menubar.add_cascade(label="File", menu=filem)

        helpm = tk.Menu(menubar, tearoff=0)
        helpm.add_command(label="About", command=self._about)
        menubar.add_cascade(label="Help", menu=helpm)

        self.root.config(menu=menubar)
        self.root.bind("<Control-o>", lambda e: self._open_sgo())

    def _about(self) -> None:
        messagebox.showinfo(
            "About LamboTool",
            f"LamboTool {__version__}\n\n"
            "Read + catalog toolkit for Lamborghini ECU flashdaten (SGO).\n"
            "Offline, read-only. MIT-licensed.\n\n"
            "SGO container parser vendored from MESevenTool (MIT); the plain "
            "XOR-FF decode and device-accurate assembly are LamboTool's own.",
        )

    def _set_status(self, text: str) -> None:
        self._status.set(text)

    # ── file / identify-extract tab ────────────────────────────────────────────
    def _build_file_tab(self) -> None:
        tab = ttk.Frame(self.nb, padding=6)
        self.nb.add(tab, text="Identify / Extract")

        bar = ttk.Frame(tab)
        bar.pack(fill="x", pady=(0, 6))
        ttk.Button(bar, text="Open SGO…", command=self._open_sgo).pack(side="left")
        self.path_var = tk.StringVar()
        ttk.Entry(bar, textvariable=self.path_var, state="readonly").pack(
            side="left", fill="x", expand=True, padx=6)
        self.extract_btn = ttk.Button(bar, text="Extract .bin…",
                                       command=self._extract_bin, state="disabled")
        self.extract_btn.pack(side="left")

        body = ttk.Frame(tab)
        body.pack(fill="both", expand=True)
        body.columnconfigure(0, weight=1)
        body.columnconfigure(1, weight=1)
        body.rowconfigure(0, weight=1)
        body.rowconfigure(1, weight=1)

        # Identification (left, tall).
        idf = ttk.LabelFrame(body, text="Identification", padding=8)
        idf.grid(row=0, column=0, rowspan=2, sticky="nsew", padx=(0, 4), pady=(0, 4))
        idf.columnconfigure(1, weight=1)
        self.ident_vars: dict[str, tk.StringVar] = {}
        for r, name in enumerate(_IDENT_FIELDS):
            ttk.Label(idf, text=f"{name}:", anchor="e").grid(
                row=r, column=0, sticky="ne", padx=(0, 6), pady=1)
            var = tk.StringVar()
            self.ident_vars[name] = var
            ttk.Label(idf, textvariable=var, anchor="w", wraplength=300,
                      justify="left").grid(row=r, column=1, sticky="nw", pady=1)

        # Blocks (top-right).
        blf = ttk.LabelFrame(body, text="Blocks", padding=4)
        blf.grid(row=0, column=1, sticky="nsew", padx=(4, 0), pady=(0, 4))
        cols = ("idx", "addr", "size", "fmt", "role")
        self.block_tree = ttk.Treeview(blf, columns=cols, show="headings", height=4)
        for c, (txt, w, anc) in {
            "idx": ("#", 36, "center"), "addr": ("Address", 90, "center"),
            "size": ("Size", 80, "e"), "fmt": ("Fmt", 48, "center"),
            "role": ("Role", 100, "w"),
        }.items():
            self.block_tree.heading(c, text=txt)
            self.block_tree.column(c, width=w, anchor=anc, stretch=(c == "role"))
        bsb = ttk.Scrollbar(blf, orient="vertical", command=self.block_tree.yview)
        self.block_tree.configure(yscrollcommand=bsb.set)
        self.block_tree.pack(side="left", fill="both", expand=True)
        bsb.pack(side="right", fill="y")

        # Build labels (bottom-right).
        lbf = ttk.LabelFrame(body, text="Build labels", padding=4)
        lbf.grid(row=1, column=1, sticky="nsew", padx=(4, 0), pady=(4, 0))
        self.label_list = tk.Listbox(lbf, activestyle="none")
        lsb = ttk.Scrollbar(lbf, orient="vertical", command=self.label_list.yview)
        self.label_list.configure(yscrollcommand=lsb.set)
        self.label_list.pack(side="left", fill="both", expand=True)
        lsb.pack(side="right", fill="y")

        # Device map (full width, fixed height).
        mapf = ttk.LabelFrame(tab, text="Device map", padding=4)
        mapf.pack(fill="x", pady=(6, 0))
        self.map_canvas = tk.Canvas(mapf, height=78, highlightthickness=0,
                                    background="white")
        self.map_canvas.pack(fill="x", expand=True)
        self.map_canvas.bind("<Configure>", self._draw_device_map)

    def _clear_file_view(self) -> None:
        for v in self.ident_vars.values():
            v.set("")
        self.block_tree.delete(*self.block_tree.get_children())
        self.label_list.delete(0, "end")
        self._info = None
        self._draw_device_map()

    def _open_sgo(self) -> None:
        path = filedialog.askopenfilename(
            title="Open SGO container",
            filetypes=[("SGO containers", "*.sgo *.sgm"), ("All files", "*.*")])
        if not path:
            return
        from .identify import identify_sgo
        try:
            info = identify_sgo(path)
        except Exception as e:  # noqa: BLE001 - surface any read/parse failure
            messagebox.showerror("Could not read SGO", f"{path}\n\n{e}")
            self._set_status("Open failed.")
            return
        self._current_path = path
        self.path_var.set(path)
        self._show_info(info)
        self.extract_btn.config(state="normal")
        self._set_status(f"Loaded {Path(path).name}  ({info.block_count} blocks, "
                         f"{_human_size(info.device_size)} device)")

    def _show_info(self, info) -> None:
        v = self.ident_vars
        v["File"].set(info.filename)
        v["Size"].set(f"{info.file_size:,} bytes")
        v["IDENT name"].set(info.ident_name)
        v["Version"].set(info.version)
        v["Part number"].set(f"{info.full_pn or '(non-standard)'}  [{info.pn_source}]")
        v["Base PN"].set(info.base_pn or "-")
        v["Platform"].set(info.platform or "-")
        v["Vendor class"].set(info.vendor_class or "-")
        v["Module class"].set(info.module_class or "-")
        v["Engine ECU"].set("yes" if info.is_engine else "no")
        v["Device size"].set(f"{_human_size(info.device_size)} "
                             f"(0x{info.device_size:06X})")
        v["MCU"].set(info.mcu or "-")
        v["Notes"].set("; ".join(info.notes) if info.notes else "-")

        self.block_tree.delete(*self.block_tree.get_children())
        for b in info.blocks:
            self.block_tree.insert("", "end", values=(
                b.index, f"0x{b.address:06X}", _human_size(b.size),
                f"0x{b.format:02X}", b.role))

        self.label_list.delete(0, "end")
        if info.build_labels:
            for lab in info.build_labels:
                self.label_list.insert("end", lab)
        else:
            self.label_list.insert("end", "(none)")

        self._info = info
        self._draw_device_map()

    def _draw_device_map(self, event=None) -> None:
        c = self.map_canvas
        c.delete("all")
        info = self._info
        if info is None or info.device_size <= 0:
            c.create_text(8, 8, anchor="nw", fill=_MUTED,
                          text="(open an SGO to see the device address map)")
            return
        w = c.winfo_width() or 600
        m = 10
        x0, x1 = m, max(m + 1, w - m)
        bw = x1 - x0
        y0, y1 = 8, 36
        dev = info.device_size

        # Erased-flash background, then each block at its real address.
        c.create_rectangle(x0, y0, x1, y1, fill=_GAP_COLOR, outline=_GAP_OUTLINE)
        for b in info.blocks:
            bx0 = x0 + bw * b.address / dev
            bx1 = x0 + bw * (b.address + b.size) / dev
            if bx1 - bx0 < 1:
                bx1 = bx0 + 1
            c.create_rectangle(bx0, y0, bx1, y1,
                               fill=_ROLE_COLORS.get(b.role, _ROLE_COLORS["segment"]),
                               outline="")
            if bx1 - bx0 > 46:
                c.create_text((bx0 + bx1) / 2, (y0 + y1) / 2, text=b.role,
                              fill="white", font=("TkDefaultFont", 8))

        c.create_text(x0, y1 + 3, anchor="nw", text="0x000000", fill=_MUTED,
                      font=("TkDefaultFont", 8))
        c.create_text(x1, y1 + 3, anchor="ne", text=f"0x{dev:06X}", fill=_MUTED,
                      font=("TkDefaultFont", 8))

        # Legend.
        lx, ly = x0, y1 + 20
        for role, col in (("code", _ROLE_COLORS["code"]),
                          ("calibration", _ROLE_COLORS["calibration"]),
                          ("segment", _ROLE_COLORS["segment"]),
                          ("erased 0xFF", _GAP_COLOR)):
            c.create_rectangle(lx, ly, lx + 12, ly + 12, fill=col,
                               outline=_GAP_OUTLINE)
            c.create_text(lx + 16, ly + 6, anchor="w", text=role, fill=_MUTED,
                          font=("TkDefaultFont", 8))
            lx += 16 + 7 * len(role) + 22

    def _extract_bin(self) -> None:
        if not self._current_path:
            messagebox.showinfo("No file", "Open an SGO container first.")
            return
        default = Path(self._current_path).with_suffix(".bin").name
        out = filedialog.asksaveasfilename(
            title="Save device image", defaultextension=".bin",
            initialfile=default,
            filetypes=[("Binary image", "*.bin"), ("All files", "*.*")])
        if not out:
            return
        from .decode import extract
        try:
            res = extract(self._current_path)
            res.save(out)
        except Exception as e:  # noqa: BLE001
            messagebox.showerror("Extract failed", str(e))
            self._set_status("Extract failed.")
            return
        messagebox.showinfo(
            "Extract complete",
            f"{res.name}  v{res.version}\n"
            f"Device: {_human_size(res.device_size)} (0x{res.device_size:06X})\n"
            f"Blocks: {len(res.blocks)}\n"
            f"Saved:  {out}\n({len(res.image):,} bytes)")
        self._set_status(f"Extracted -> {out}  ({_human_size(res.device_size)})")

    # ── catalog tab ─────────────────────────────────────────────────────────────
    def _build_catalog_tab(self) -> None:
        tab = ttk.Frame(self.nb, padding=6)
        self.nb.add(tab, text="Catalog")

        # Row 1: source directories + actions.
        src = ttk.LabelFrame(tab, text="Sources", padding=6)
        src.pack(fill="x")
        src.columnconfigure(0, weight=1)
        self.roots_list = tk.Listbox(src, height=3)
        self.roots_list.grid(row=0, column=0, rowspan=4, sticky="nsew", padx=(0, 6))
        ttk.Button(src, text="Add directory…", command=self._add_dir).grid(
            row=0, column=1, sticky="ew", pady=1)
        ttk.Button(src, text="Remove", command=self._remove_dir).grid(
            row=1, column=1, sticky="ew", pady=1)
        self.build_btn = ttk.Button(src, text="Build catalog",
                                     command=self._start_build)
        self.build_btn.grid(row=2, column=1, sticky="ew", pady=1)
        acts = ttk.Frame(src)
        acts.grid(row=3, column=1, sticky="ew", pady=1)
        self.loadjson_btn = ttk.Button(acts, text="Load JSON…",
                                       command=self._load_json)
        self.loadjson_btn.pack(side="left", expand=True, fill="x")
        ttk.Button(acts, text="Save JSON…", command=self._save_json).pack(
            side="left", expand=True, fill="x")

        self.progress = ttk.Progressbar(src, mode="determinate")
        self.progress.grid(row=4, column=0, columnspan=2, sticky="ew", pady=(6, 0))
        self.build_status = ttk.Label(src, text="", anchor="w", foreground=_MUTED)
        self.build_status.grid(row=5, column=0, columnspan=2, sticky="ew")

        # Row 2: search + filters.
        flt = ttk.Frame(tab)
        flt.pack(fill="x", pady=(6, 4))
        ttk.Label(flt, text="Search:").pack(side="left")
        self.search_var = tk.StringVar()
        self.search_var.trace_add("write", lambda *a: self._refresh_table())
        ttk.Entry(flt, textvariable=self.search_var, width=24).pack(
            side="left", padx=(4, 12))
        ttk.Label(flt, text="Class:").pack(side="left")
        self.class_var = tk.StringVar(value="All")
        self.class_combo = ttk.Combobox(flt, textvariable=self.class_var,
                                        state="readonly", width=28, values=["All"])
        self.class_combo.pack(side="left", padx=(4, 12))
        self.class_combo.bind("<<ComboboxSelected>>", lambda e: self._refresh_table())
        ttk.Label(flt, text="Platform:").pack(side="left")
        self.platform_var = tk.StringVar(value="All")
        self.platform_combo = ttk.Combobox(flt, textvariable=self.platform_var,
                                           state="readonly", width=30, values=["All"])
        self.platform_combo.pack(side="left", padx=(4, 0))
        self.platform_combo.bind("<<ComboboxSelected>>",
                                 lambda e: self._refresh_table())

        # Row 3: table | detail.
        pane = ttk.Panedwindow(tab, orient="horizontal")
        pane.pack(fill="both", expand=True)

        left = ttk.Frame(pane)
        pane.add(left, weight=3)
        cols = tuple(_CAT_COLUMNS)
        self.cat_tree = ttk.Treeview(left, columns=cols, show="headings")
        for c, txt in _CAT_COLUMNS.items():
            self.cat_tree.heading(c, text=txt,
                                  command=lambda cc=c: self._sort(cc))
            anchor = "e" if c in _CAT_NUMERIC else "w"
            width = {"base_pn": 96, "platform": 220, "module_class": 190,
                     "vendor": 120, "variants": 64, "frf": 48,
                     "versions": 110}.get(c, 100)
            self.cat_tree.column(c, width=width, anchor=anchor,
                                 stretch=(c in ("platform", "module_class")))
        csb = ttk.Scrollbar(left, orient="vertical", command=self.cat_tree.yview)
        self.cat_tree.configure(yscrollcommand=csb.set)
        self.cat_tree.pack(side="left", fill="both", expand=True)
        csb.pack(side="right", fill="y")
        self.cat_tree.bind("<<TreeviewSelect>>", self._on_group_select)

        right = ttk.LabelFrame(pane, text="Details", padding=4)
        pane.add(right, weight=2)
        self.detail_text = tk.Text(right, wrap="word", width=40, height=10,
                                   state="disabled", background="#f7fafc",
                                   relief="flat")
        dsb = ttk.Scrollbar(right, orient="vertical", command=self.detail_text.yview)
        self.detail_text.configure(yscrollcommand=dsb.set)
        self.detail_text.pack(side="left", fill="both", expand=True)
        dsb.pack(side="right", fill="y")

        self.catalog_summary = tk.StringVar(
            value="No catalog loaded. Add a directory and Build, or Load JSON.")
        ttk.Label(tab, textvariable=self.catalog_summary, anchor="w",
                  foreground=_MUTED).pack(fill="x", pady=(4, 0))

    def _add_dir(self) -> None:
        d = filedialog.askdirectory(title="Add flashdaten directory")
        if d and d not in self._roots:
            self._roots.append(d)
            self.roots_list.insert("end", d)

    def _remove_dir(self) -> None:
        sel = list(self.roots_list.curselection())
        for i in reversed(sel):
            del self._roots[i]
            self.roots_list.delete(i)

    def _set_build_running(self, running: bool) -> None:
        self._building = running
        state = "disabled" if running else "normal"
        self.build_btn.config(state=state)
        self.loadjson_btn.config(state=state)

    def _start_build(self) -> None:
        if self._building:
            return
        roots = [Path(r) for r in self._roots]
        if not roots:
            messagebox.showinfo("No sources",
                                "Add at least one flashdaten directory first.")
            return
        self._set_build_running(True)
        self.progress.config(value=0, maximum=100)
        self.build_status.config(text="scanning…")
        self._build_queue = queue.Queue()
        t = threading.Thread(target=self._build_worker,
                             args=(roots, self._build_queue), daemon=True)
        t.start()
        self.root.after(100, self._poll_build)

    def _build_worker(self, roots, q: "queue.Queue") -> None:
        # Runs off the UI thread. The progress callback only enqueues; it never
        # touches a widget (Tkinter is single-threaded).
        from .catalog import build_catalog
        try:
            cat = build_catalog(
                roots, progress=lambda done, total, path: q.put(
                    ("progress", done, total, path.name)))
            q.put(("done", cat))
        except Exception as e:  # noqa: BLE001
            q.put(("error", e))

    def _poll_build(self) -> None:
        try:
            while True:
                msg = self._build_queue.get_nowait()
                kind = msg[0]
                if kind == "progress":
                    _, done, total, name = msg
                    self.progress.config(maximum=max(total, 1), value=done)
                    self.build_status.config(text=f"scanning {done}/{total}  {name}")
                elif kind == "done":
                    cat = msg[1]
                    self.progress.config(value=self.progress["maximum"])
                    self.build_status.config(text="done")
                    self._set_build_running(False)
                    self._load_catalog_dict(cat.to_dict())
                    return
                elif kind == "error":
                    self.build_status.config(text="failed")
                    self._set_build_running(False)
                    messagebox.showerror("Build failed", str(msg[1]))
                    return
        except queue.Empty:
            pass
        self.root.after(100, self._poll_build)

    def _load_json(self) -> None:
        path = filedialog.askopenfilename(
            title="Load catalog JSON",
            filetypes=[("Catalog JSON", "*.json"), ("All files", "*.*")])
        if not path:
            return
        try:
            d = json.loads(Path(path).read_text(encoding="utf-8"))
        except Exception as e:  # noqa: BLE001
            messagebox.showerror("Could not load JSON", f"{path}\n\n{e}")
            return
        self._load_catalog_dict(d, source=path)

    def _save_json(self) -> None:
        if not self._catalog:
            messagebox.showinfo("Nothing to save", "Build or load a catalog first.")
            return
        out = filedialog.asksaveasfilename(
            title="Save catalog JSON", defaultextension=".json",
            initialfile="catalog.json",
            filetypes=[("Catalog JSON", "*.json"), ("All files", "*.*")])
        if not out:
            return
        try:
            Path(out).write_text(json.dumps(self._catalog, indent=2),
                                 encoding="utf-8")
        except Exception as e:  # noqa: BLE001
            messagebox.showerror("Could not save JSON", str(e))
            return
        self._set_status(f"Saved catalog -> {out}")

    def _load_catalog_dict(self, d: dict, source: str | None = None) -> None:
        if not isinstance(d, dict) or "groups" not in d:
            messagebox.showerror("Invalid catalog",
                                 "This file is not a lambotool catalog "
                                 "(no 'groups' array).")
            return
        self._catalog = d
        groups = d["groups"]
        classes = sorted({g.get("module_class", "") for g in groups})
        plats = sorted({g.get("platform", "") for g in groups})
        self.class_combo.config(values=["All"] + classes)
        self.platform_combo.config(values=["All"] + plats)
        self.class_var.set("All")
        self.platform_var.set("All")
        self.search_var.set("")
        self._sort_col = None
        self._sort_desc = False
        self._refresh_table()
        self._clear_detail()

        s = d.get("summary", {})
        parts = [f"{s.get('base_part_numbers', len(groups))} base PNs",
                 f"{s.get('distinct_variants', '?')} variants",
                 f"{s.get('engine_base_pns', '?')} engine",
                 f"{s.get('lamborghini_base_pns', '?')} Lamborghini",
                 f"scanned {s.get('sgo_files_scanned', '?')} SGO",
                 f"{s.get('frf_total', '?')} FRF"]
        self.catalog_summary.set("   |   ".join(parts))
        self._set_status(f"Catalog loaded: {len(groups)} base part numbers"
                         + (f"  (from {Path(source).name})" if source else ""))

    def _sort(self, col: str) -> None:
        if self._sort_col == col:
            self._sort_desc = not self._sort_desc
        else:
            self._sort_col = col
            self._sort_desc = False
        self._refresh_table()

    def _visible_groups(self) -> list[dict]:
        if not self._catalog:
            return []
        q = self.search_var.get().strip().lower()
        mc = self.class_var.get()
        pf = self.platform_var.get()
        out = []
        for g in self._catalog["groups"]:
            if mc != "All" and g.get("module_class") != mc:
                continue
            if pf != "All" and g.get("platform") != pf:
                continue
            if q:
                hay = " ".join([
                    g.get("base_pn", ""), g.get("platform", ""),
                    g.get("module_class", ""), g.get("vendor_class", ""),
                    " ".join(g.get("versions", [])),
                    " ".join(g.get("suffixes", [])),
                ]).lower()
                if q not in hay and not any(
                        q in v.get("full_pn", "").lower()
                        for v in g.get("variants", [])):
                    continue
            out.append(g)
        if self._sort_col:
            out.sort(key=_CAT_KEYS[self._sort_col], reverse=self._sort_desc)
        return out

    def _refresh_table(self) -> None:
        self.cat_tree.delete(*self.cat_tree.get_children())
        self._iid_to_group = {}
        for g in self._visible_groups():
            vers = g.get("versions", [])
            vstr = ", ".join(vers) if len(vers) <= 3 else f"{len(vers)} versions"
            frf = g.get("frf_count", 0)
            iid = self.cat_tree.insert("", "end", values=(
                g.get("base_pn", ""), g.get("platform", ""),
                g.get("module_class", ""), g.get("vendor_class", ""),
                g.get("variant_count", 0), (frf or ""), vstr))
            self._iid_to_group[iid] = g

    def _clear_detail(self) -> None:
        self.detail_text.config(state="normal")
        self.detail_text.delete("1.0", "end")
        self.detail_text.config(state="disabled")

    def _on_group_select(self, event=None) -> None:
        sel = self.cat_tree.selection()
        if not sel:
            return
        g = self._iid_to_group.get(sel[0])
        if not g:
            return
        lines = [
            f"{g.get('base_pn', '')}  -  {g.get('platform', '')}",
            "",
            f"Module class : {g.get('module_class', '')}",
            f"Vendor       : {g.get('vendor_class', '')}",
            f"Group        : {g.get('group', '')}",
            f"Variants     : {g.get('variant_count', 0)}",
        ]
        suf = g.get("suffixes", [])
        if suf:
            lines.append(f"Rev suffixes : {', '.join(suf)}")
        vers = g.get("versions", [])
        if vers:
            lines.append(f"Versions     : {', '.join(vers)}")
        if g.get("frf_count"):
            lines.append(f"FRF files    : {g['frf_count']}"
                         + ("  (shipped only as FRF)" if g.get("frf_only") else ""))

        ed = g.get("engine_detail")
        if ed:
            lines += ["", "-- Engine ECU --"]
            if ed.get("mcu"):
                lines.append(f"MCU          : {ed['mcu']}")
            if ed.get("core"):
                lines.append(f"Core         : {ed['core']}")
            if ed.get("mcu_class"):
                lines.append(f"MCU class    : {ed['mcu_class']}")
            if ed.get("device_size"):
                lines.append(f"Device size  : {_human_size(ed['device_size'])} "
                             f"(0x{ed['device_size']:06X})")
            if ed.get("flash_geometry"):
                lines += ["", f"Flash geometry: {ed['flash_geometry']}"]
            if ed.get("evidence"):
                lines += ["", f"CPU evidence  : {ed['evidence']}"]
            if ed.get("structure"):
                lines += ["", "Block layout:"]
                for b in ed["structure"]:
                    lines.append(f"  [{b['index']}] @0x{b['address']:06X}  "
                                 f"{_human_size(b['size'])}  {b['role']}")
            labels = ed.get("build_labels", [])
            if labels:
                lines += ["", f"Build labels ({len(labels)}):"]
                lines += [f"  {lab}" for lab in labels]

        variants = g.get("variants", [])
        if variants:
            lines += ["", f"Variants ({len(variants)}):"]
            for v in variants:
                sets = ",".join(v.get("sets", []))
                lines.append(f"  {v.get('full_pn', '')}  v{v.get('version', '')}"
                             + (f"  [{sets}]" if sets else ""))

        self.detail_text.config(state="normal")
        self.detail_text.delete("1.0", "end")
        self.detail_text.insert("1.0", "\n".join(lines))
        self.detail_text.config(state="disabled")


def main() -> int:
    root = tk.Tk()
    try:
        # A slightly nicer default theme where available.
        style = ttk.Style(root)
        if "vista" in style.theme_names():
            style.theme_use("vista")
        elif "clam" in style.theme_names():
            style.theme_use("clam")
    except tk.TclError:
        pass
    LamboToolApp(root)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
