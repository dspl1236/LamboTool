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
* **Calibration** tab — open a device image (``.bin`` or ``.sgo``) and a
  map-definition JSON (from ``lambotool diff`` / ``a2l``), then view each map's
  values as an editable grid with a value heatmap, edit cells in physical units,
  apply the change back into a working copy of the image and save the edited
  ``.bin``. Reads/writes via :mod:`lambotool.calib.mapdef`; honest about the
  ECU's programming-time checksum (nothing to correct in-image).

Everything is offline. Firmware paths are chosen by the user at runtime; nothing
is bundled, nothing is written except the image / catalog files the user names.
Launch with ``lambotool-gui`` or ``python -m lambotool.gui``.
"""

from __future__ import annotations

import json
import queue
import threading
import tkinter as tk
from pathlib import Path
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


# ── calibration-editor helpers (pure; unit-tested without a display) ──────────
_CAL_MAX_CELLS = 1024               # above this a map is shown read-only
_HEAT_STOPS = ((0.0, (43, 108, 176)), (0.5, (237, 242, 247)), (1.0, (197, 48, 48)))


def _fmt_cell(value) -> str:
    """Format a scaled map value for an editor cell: integral values show with
    no decimal point, fractional values compactly."""
    f = float(value)
    return str(int(f)) if f.is_integer() else f"{f:g}"


def _heat_color(frac: float) -> str:
    """Map a 0..1 fraction to a blue -> light -> red hex colour (value heatmap)."""
    frac = 0.0 if frac < 0 else 1.0 if frac > 1 else frac
    for (f0, c0), (f1, c1) in zip(_HEAT_STOPS, _HEAT_STOPS[1:]):
        if frac <= f1:
            t = 0.0 if f1 == f0 else (frac - f0) / (f1 - f0)
            r, g, b = (int(round(c0[i] + (c1[i] - c0[i]) * t)) for i in range(3))
            return f"#{r:02x}{g:02x}{b:02x}"
    return "#c53030"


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

        # Calibration-editor state.
        self._cal_img = None                        # EngineImage
        self._cal_buf: bytearray | None = None      # mutable working copy of the image
        self._mapset = None                         # MapSet
        self._cur_map = None                        # MapDef being edited
        self._cur_grid: list | None = None          # last values grid (for heat redraw)
        self._cell_vars: list[list[tk.StringVar]] = []
        self._cal_dirty = False

        # ODX / re-pack tab state.
        self._odx_text: str | None = None          # base container ODX XML (template)
        self._odx_arcname = ""
        self._odx_from_frf = False
        self._odx_edited_path: str | None = None   # edited device .bin to re-pack
        self._odx_sidecar: dict | None = None      # sidecar used when no container

        self._status = tk.StringVar(value="Ready.")

        self._build_menu()

        self.nb = ttk.Notebook(root)
        self.nb.pack(fill="both", expand=True, padx=6, pady=(6, 0))
        self._build_file_tab()
        self._build_catalog_tab()
        self._build_calib_tab()
        self._build_odx_tab()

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

    # ── calibration / map-editor tab ──────────────────────────────────────────
    def _build_calib_tab(self) -> None:
        tab = ttk.Frame(self.nb, padding=6)
        self.nb.add(tab, text="Calibration")

        bar = ttk.Frame(tab)
        bar.pack(fill="x", pady=(0, 6))
        ttk.Button(bar, text="Open image…", command=self._cal_open_image).pack(side="left")
        self.cal_img_var = tk.StringVar()
        ttk.Entry(bar, textvariable=self.cal_img_var, state="readonly").pack(
            side="left", fill="x", expand=True, padx=6)
        ttk.Button(bar, text="Load maps…", command=self._cal_load_maps).pack(side="left")
        self.cal_save_btn = ttk.Button(bar, text="Save image as…",
                                       command=self._cal_save_image, state="disabled")
        self.cal_save_btn.pack(side="left", padx=(6, 0))

        pane = ttk.Panedwindow(tab, orient="horizontal")
        pane.pack(fill="both", expand=True)

        # Left: the map list.
        left = ttk.Frame(pane)
        pane.add(left, weight=1)
        self.cal_maps_var = tk.StringVar(value="No maps loaded.")
        ttk.Label(left, textvariable=self.cal_maps_var, anchor="w",
                  foreground=_MUTED).pack(fill="x")
        mcols = ("name", "addr", "kind", "geom")
        self.map_tree = ttk.Treeview(left, columns=mcols, show="headings")
        for c, (txt, w, anc) in {
            "name": ("Map", 150, "w"), "addr": ("Address", 80, "center"),
            "kind": ("Kind", 60, "w"), "geom": ("R×C", 60, "center"),
        }.items():
            self.map_tree.heading(c, text=txt)
            self.map_tree.column(c, width=w, anchor=anc, stretch=(c == "name"))
        msb = ttk.Scrollbar(left, orient="vertical", command=self.map_tree.yview)
        self.map_tree.configure(yscrollcommand=msb.set)
        self.map_tree.pack(side="left", fill="both", expand=True)
        msb.pack(side="right", fill="y")
        self.map_tree.bind("<<TreeviewSelect>>", self._cal_on_select)

        # Right: the editor.
        right = ttk.Frame(pane)
        pane.add(right, weight=3)
        self.cal_info = tk.StringVar(value="Open an image and load a map-definition JSON.")
        ttk.Label(right, textvariable=self.cal_info, anchor="w", justify="left",
                  wraplength=560).pack(fill="x")

        body = ttk.Frame(right)
        body.pack(fill="both", expand=True, pady=(4, 0))

        gw = ttk.LabelFrame(body, text="Values (physical units)", padding=2)
        gw.pack(side="left", fill="both", expand=True)
        gw.rowconfigure(0, weight=1)
        gw.columnconfigure(0, weight=1)
        self.cell_canvas = tk.Canvas(gw, highlightthickness=0, background="white")
        self.cell_frame = ttk.Frame(self.cell_canvas)
        cvsb = ttk.Scrollbar(gw, orient="vertical", command=self.cell_canvas.yview)
        chsb = ttk.Scrollbar(gw, orient="horizontal", command=self.cell_canvas.xview)
        self.cell_canvas.configure(yscrollcommand=cvsb.set, xscrollcommand=chsb.set)
        self.cell_canvas.create_window((0, 0), window=self.cell_frame, anchor="nw")
        self.cell_frame.bind("<Configure>", lambda e: self.cell_canvas.configure(
            scrollregion=self.cell_canvas.bbox("all")))
        self.cell_canvas.grid(row=0, column=0, sticky="nsew")
        cvsb.grid(row=0, column=1, sticky="ns")
        chsb.grid(row=1, column=0, sticky="ew")

        hmf = ttk.LabelFrame(body, text="Heatmap", padding=2)
        hmf.pack(side="left", fill="both", expand=True, padx=(4, 0))
        self.heat_canvas = tk.Canvas(hmf, background="white", highlightthickness=0,
                                     width=220)
        self.heat_canvas.pack(fill="both", expand=True)
        self.heat_canvas.bind("<Configure>", lambda e: self._cal_draw_heat())

        act = ttk.Frame(right)
        act.pack(fill="x", pady=(4, 0))
        self.cal_apply_btn = ttk.Button(act, text="Apply to image",
                                        command=self._cal_apply, state="disabled")
        self.cal_apply_btn.pack(side="left")
        ttk.Button(act, text="Revert cells", command=self._cal_revert_cells).pack(
            side="left", padx=(6, 0))
        self.cal_dirty_var = tk.StringVar(value="")
        ttk.Label(act, textvariable=self.cal_dirty_var,
                  foreground="#b7791f").pack(side="left", padx=(10, 0))

        self.cal_ck_var = tk.StringVar(value="")
        ttk.Label(right, textvariable=self.cal_ck_var, anchor="w", foreground=_MUTED,
                  wraplength=760, justify="left").pack(fill="x", pady=(4, 0))

    def _cal_open_image(self) -> None:
        path = filedialog.askopenfilename(
            title="Open engine image",
            filetypes=[("Engine image", "*.bin *.sgo *.sgm"), ("All files", "*.*")])
        if not path:
            return
        from .calib.image import EngineImage
        try:
            img = EngineImage.load(path)
        except Exception as e:  # noqa: BLE001
            messagebox.showerror("Could not open image", f"{path}\n\n{e}")
            return
        self._cal_img = img
        self._cal_buf = bytearray(img.data)
        self._cal_dirty = False
        self._update_cal_dirty()
        self.cal_img_var.set(path)
        self._cal_set_checksum_note()
        self._set_status(f"Loaded image {Path(path).name} "
                         f"({_human_size(img.device_size)})")
        if self._cur_map is not None:
            self._cal_show_map(self._cur_map)

    def _cal_load_maps(self) -> None:
        path = filedialog.askopenfilename(
            title="Load map definitions",
            filetypes=[("Map-definition JSON", "*.json"), ("All files", "*.*")])
        if not path:
            return
        from .calib.mapdef import MapSet
        try:
            ms = MapSet.load_json(path)
        except Exception as e:  # noqa: BLE001
            messagebox.showerror("Could not load maps", f"{path}\n\n{e}")
            return
        self._mapset = ms
        self._cal_fill_map_tree()
        self.cal_maps_var.set(f"{Path(path).name}  —  {len(ms.maps)} maps")
        self._set_status(f"Loaded {len(ms.maps)} map defs from {Path(path).name}")

    def _cal_fill_map_tree(self) -> None:
        self.map_tree.delete(*self.map_tree.get_children())
        self._cur_map = None
        if not self._mapset:
            return
        for i, m in enumerate(self._mapset.maps):
            geom = "scalar" if m.kind == "scalar" else f"{m.rows}×{m.cols}"
            self.map_tree.insert("", "end", iid=str(i), values=(
                m.name, f"0x{m.address:06X}", m.kind, geom))

    def _cal_on_select(self, event=None) -> None:
        sel = self.map_tree.selection()
        if not sel or not self._mapset:
            return
        try:
            m = self._mapset.maps[int(sel[0])]
        except (ValueError, IndexError):
            return
        self._cal_show_map(m)

    def _cal_show_map(self, m) -> None:
        self._cur_map = m
        for w in self.cell_frame.winfo_children():
            w.destroy()
        self._cell_vars = []
        self._cur_grid = None

        info = [m.name, f"@0x{m.address:06X}", f"{m.dtype}/{m.endian}",
                f"{m.rows}×{m.cols} ({m.kind})"]
        if not (m.factor == 1.0 and m.offset == 0.0):
            info.append(f"×{m.factor:g}" + ("" if m.offset == 0 else f"{m.offset:+g}"))
        if m.unit:
            info.append(f"[{m.unit}]")
        info.append(f"src={m.source}")

        if self._cal_buf is None:
            self.cal_info.set("   ".join(info) + "   — open an image to view/edit values")
            self.cal_apply_btn.config(state="disabled")
            self.heat_canvas.delete("all")
            return
        if m.address + m.raw_length > len(self._cal_buf):
            self.cal_info.set("   ".join(info) + "   — out of range for this image")
            self.cal_apply_btn.config(state="disabled")
            self.heat_canvas.delete("all")
            return
        try:
            grid = m.as_grid(m.read(bytes(self._cal_buf)))
        except Exception as e:  # noqa: BLE001
            messagebox.showerror("Could not read map", str(e))
            return

        ncells = m.rows * m.cols
        editable = ncells <= _CAL_MAX_CELLS
        ttk.Label(self.cell_frame, text=m.dtype, foreground=_MUTED,
                  font=("TkDefaultFont", 8)).grid(row=0, column=0, padx=1, pady=1)
        for c in range(m.cols):
            ttk.Label(self.cell_frame, text=str(c), foreground=_MUTED,
                      font=("TkDefaultFont", 8)).grid(row=0, column=c + 1)
        for r in range(m.rows):
            ttk.Label(self.cell_frame, text=str(r), foreground=_MUTED,
                      font=("TkDefaultFont", 8)).grid(row=r + 1, column=0, padx=(0, 3))
            rowvars = []
            for c in range(m.cols):
                var = tk.StringVar(value=_fmt_cell(grid[r][c]))
                e = ttk.Entry(self.cell_frame, textvariable=var, width=8,
                              justify="right")
                if not editable:
                    e.config(state="readonly")
                e.grid(row=r + 1, column=c + 1, padx=1, pady=1)
                rowvars.append(var)
            self._cell_vars.append(rowvars)

        suffix = "" if editable else f"   — {ncells} cells, read-only (edit maps ≤ {_CAL_MAX_CELLS})"
        self.cal_info.set("   ".join(info) + suffix)
        self.cal_apply_btn.config(state=("normal" if editable else "disabled"))
        self._cur_grid = grid
        self._cal_draw_heat()

    def _cal_draw_heat(self) -> None:
        c = self.heat_canvas
        c.delete("all")
        grid = self._cur_grid
        if not grid or not grid[0]:
            return
        rows, cols = len(grid), len(grid[0])
        flat = [float(v) for row in grid for v in row]
        lo, hi = min(flat), max(flat)
        w = c.winfo_width() or 220
        h = c.winfo_height() or 160
        cw, ch = max(1.0, w / cols), max(1.0, h / rows)
        for r in range(rows):
            for col in range(cols):
                frac = 0.5 if hi == lo else (float(grid[r][col]) - lo) / (hi - lo)
                c.create_rectangle(col * cw, r * ch, (col + 1) * cw, (r + 1) * ch,
                                   fill=_heat_color(frac), outline="")

    def _cal_apply(self) -> None:
        m = self._cur_map
        if m is None or self._cal_buf is None or not self._cell_vars:
            return
        try:
            grid = [[float(var.get()) for var in row] for row in self._cell_vars]
        except ValueError:
            messagebox.showerror("Invalid value",
                                 "Every cell must be a number.")
            return
        values = (grid[0][0] if m.kind == "scalar"
                  else grid[0] if m.rows == 1 else grid)
        m.write(self._cal_buf, values)
        self._cal_dirty = True
        self._update_cal_dirty()
        self._cal_show_map(m)   # re-read so clamped/rounded stored values show
        self._set_status(f"Applied {m.name} to the working image")

    def _cal_revert_cells(self) -> None:
        if self._cur_map is not None:
            self._cal_show_map(self._cur_map)

    def _cal_save_image(self) -> None:
        if self._cal_buf is None:
            messagebox.showinfo("No image", "Open an image first.")
            return
        stem = Path(self.cal_img_var.get()).stem if self.cal_img_var.get() else "edited"
        out = filedialog.asksaveasfilename(
            title="Save edited image", defaultextension=".bin",
            initialfile=f"{stem}_edit.bin",
            filetypes=[("Binary image", "*.bin"), ("All files", "*.*")])
        if not out:
            return
        try:
            Path(out).write_bytes(bytes(self._cal_buf))
        except Exception as e:  # noqa: BLE001
            messagebox.showerror("Save failed", str(e))
            return
        self._cal_dirty = False
        self._update_cal_dirty()
        self._set_status(f"Saved edited image -> {out}  ({len(self._cal_buf):,} bytes)")

    def _update_cal_dirty(self) -> None:
        self.cal_save_btn.config(state=("normal" if self._cal_dirty else "disabled"))
        self.cal_dirty_var.set("● unsaved edits" if self._cal_dirty else "")

    def _cal_set_checksum_note(self) -> None:
        self.cal_ck_var.set(
            "Checksum: this ECU uses a programming-time CRC-32 (computed over the "
            "transferred blocks during flashing), not a stored in-image checksum — "
            "there is no checksum word to correct after an edit. Flash the saved "
            "image with a tool that recomputes the transfer CRC.")

    # ── ODX / re-pack tab (MED17/EDC17 TriCore: decode + re-pack) ──────────────
    def _build_odx_tab(self) -> None:
        tab = ttk.Frame(self.nb, padding=6)
        self.nb.add(tab, text="ODX / Re-pack")

        bar = ttk.Frame(tab)
        bar.pack(fill="x", pady=(0, 6))
        ttk.Button(bar, text="Open .frf / .odx / .bin…",
                   command=self._odx_open).pack(side="left")
        self.odx_path_var = tk.StringVar()
        ttk.Entry(bar, textvariable=self.odx_path_var, state="readonly").pack(
            side="left", fill="x", expand=True, padx=6)
        self.odx_decode_btn = ttk.Button(bar, text="Decode → image…",
                                         command=self._odx_decode_image, state="disabled")
        self.odx_decode_btn.pack(side="left")

        self.odx_ident_var = tk.StringVar(
            value="Open a flash container (.frf/.odx) or an edited device .bin.")
        ttk.Label(tab, textvariable=self.odx_ident_var, anchor="w", justify="left",
                  wraplength=900, foreground=_MUTED).pack(fill="x")

        blf = ttk.LabelFrame(tab, text="Blocks", padding=4)
        blf.pack(fill="both", expand=True, pady=(4, 0))
        cols = ("block", "addr", "size", "method", "checksum", "fw")
        self.odx_tree = ttk.Treeview(blf, columns=cols, show="headings", height=6)
        for c, (txt, w, anc) in {
            "block": ("Block", 150, "w"), "addr": ("Address", 180, "w"),
            "size": ("Size", 80, "e"), "method": ("Method", 60, "center"),
            "checksum": ("[CHECKSUM]", 100, "center"), "fw": ("FW-CRC", 80, "center"),
        }.items():
            self.odx_tree.heading(c, text=txt)
            self.odx_tree.column(c, width=w, anchor=anc, stretch=(c == "block"))
        osb = ttk.Scrollbar(blf, orient="vertical", command=self.odx_tree.yview)
        self.odx_tree.configure(yscrollcommand=osb.set)
        self.odx_tree.pack(side="left", fill="both", expand=True)
        osb.pack(side="right", fill="y")

        rp = ttk.LabelFrame(tab, text="Re-pack", padding=6)
        rp.pack(fill="x", pady=(6, 0))

        r1 = ttk.Frame(rp)
        r1.pack(fill="x")
        ttk.Button(r1, text="Choose edited .bin…",
                   command=self._odx_choose_edited).pack(side="left")
        self.odx_edited_var = tk.StringVar()
        ttk.Entry(r1, textvariable=self.odx_edited_var, state="readonly").pack(
            side="left", fill="x", expand=True, padx=6)

        r2 = ttk.Frame(rp)
        r2.pack(fill="x", pady=(4, 0))
        ttk.Label(r2, text="Base:").pack(side="left")
        ttk.Button(r2, text="Set base…", command=self._odx_set_base).pack(side="right")
        self.odx_base_var = tk.StringVar(value="none")
        ttk.Label(r2, textvariable=self.odx_base_var, foreground=_MUTED,
                  wraplength=560, anchor="w").pack(side="left", fill="x", padx=(4, 0))

        r3 = ttk.Frame(rp)
        r3.pack(fill="x", pady=(4, 0))
        ttk.Label(r3, text="Output:").pack(side="left")
        self.odx_fmt_var = tk.StringVar(value="frf")
        for val, txt in (("bin", "bin (bench)"), ("odx", "odx"), ("frf", "frf (ODIS)")):
            ttk.Radiobutton(r3, text=txt, value=val,
                            variable=self.odx_fmt_var).pack(side="left", padx=(6, 0))
        self.odx_reforce_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(r3, text="re-force internal CRC-32",
                        variable=self.odx_reforce_var).pack(side="left", padx=(12, 0))
        self.odx_repack_btn = ttk.Button(r3, text="Re-pack…",
                                         command=self._odx_repack, state="disabled")
        self.odx_repack_btn.pack(side="right")

        self.odx_result = tk.Text(rp, height=6, wrap="none", state="disabled")
        self.odx_result.pack(fill="x", pady=(6, 0))

    # ── ODX handlers (logic split from dialogs so tests drive them headless) ────
    def _odx_reset(self) -> None:
        self._odx_text = None
        self._odx_arcname = ""
        self._odx_from_frf = False
        self._odx_edited_path = None
        self._odx_sidecar = None
        self.odx_edited_var.set("")
        self.odx_base_var.set("none")
        self.odx_tree.delete(*self.odx_tree.get_children())
        self.odx_decode_btn.config(state="disabled")
        self.odx_repack_btn.config(state="disabled")

    def _odx_set_result(self, text: str) -> None:
        self.odx_result.config(state="normal")
        self.odx_result.delete("1.0", "end")
        self.odx_result.insert("1.0", text)
        self.odx_result.config(state="disabled")

    def _odx_open(self) -> None:
        path = filedialog.askopenfilename(
            title="Open flash container or edited image",
            filetypes=[("Flash / image", "*.frf *.odx *.bin"), ("All files", "*.*")])
        if path:
            self._odx_load(path)

    def _odx_load(self, path: str) -> None:
        from .frf import FrfError, frf_odx_name, looks_like_frf, unwrap_frf
        try:
            raw = Path(path).read_bytes()
        except OSError as e:
            messagebox.showerror("Could not open", f"{path}\n\n{e}")
            return
        self._odx_reset()
        self.odx_path_var.set(path)
        from_frf = looks_like_frf(raw)
        if not from_frf and raw[:64].lstrip()[:1] != b"<":
            self._odx_load_bin(path)
            return
        try:
            text = (unwrap_frf(raw).decode("utf-8", "replace") if from_frf
                    else raw.decode("utf-8", "replace"))
            arcname = frf_odx_name(raw) if from_frf else Path(path).name
        except FrfError as e:
            messagebox.showerror("Could not open", f"{path}\n\n{e}")
            return
        self._odx_load_container(text, arcname, from_frf, path)

    def _odx_load_container(self, text, arcname, from_frf, path) -> None:
        from .odx import parse_odx
        try:
            of = parse_odx(text)
        except Exception as e:  # noqa: BLE001
            messagebox.showerror("Could not parse ODX", str(e))
            return
        self._odx_text = text
        self._odx_arcname = arcname
        self._odx_from_frf = from_frf
        self.odx_fmt_var.set("frf" if from_frf else "odx")
        self._odx_fill(of)
        self.odx_decode_btn.config(state="normal")
        self._odx_update_repack_state()
        self._set_status(f"Loaded container {Path(path).name}"
                         + ("  (FRF)" if from_frf else ""))

    def _odx_fill(self, of) -> None:
        from .odx import block_fw_checksum, decode_blocks
        pn = of.part_number or of.short_name or "-"
        methods = sorted({db.flashdata.method for db in of.datablocks
                          if db.flashdata and db.flashdata.method})
        self.odx_ident_var.set(
            f"{pn}   tool={of.tool or '-'}   "
            f"payload={'BCB Type1' if of.is_bcb else 'plain/other'} "
            f"(method {', '.join(methods) or '-'})"
            + (f"   signed [{', '.join(of.security_methods)}]" if of.signed else ""))
        self.odx_tree.delete(*self.odx_tree.get_children())
        try:
            by_db = {o.datablock.short_name: o for o in decode_blocks(of)
                     if o.ok and o.block is not None}
        except Exception:  # noqa: BLE001
            by_db = {}
        for db in of.datablocks:
            meth = db.flashdata.method if db.flashdata else "-"
            fw = next((s.get("FW-CHECKSUM") for s in db.security
                       if s.get("FW-CHECKSUM")), "")
            addr = size = cks = "-"
            o = by_db.get(db.short_name)
            if o is not None:
                blk, data = o.block, o.result.data
                addr = f"0x{blk.start_address:08X}..0x{blk.end_address:08X}"
                size = _human_size(len(data))
                stored = (blk.checksum or "").upper()
                try:
                    ok = bool(stored) and int(stored, 16) == (sum(data) & 0xFFFFFF)
                except ValueError:
                    ok = False
                cks = "OK" if ok else (stored or "-")
                fw = fw or f"{block_fw_checksum(data):04X}"
            self.odx_tree.insert("", "end", values=(
                db.short_name or db.id, addr, size, meth or "-", cks, fw or "-"))

    def _odx_load_bin(self, path) -> None:
        from .basefind import resolve_base, validate_pairing
        from .odx import assemble_image, parse_odx
        self._odx_edited_path = path
        self.odx_edited_var.set(path)
        self.odx_fmt_var.set("bin")
        res = resolve_base(path)
        self._odx_sidecar = res.sidecar
        if res.odx_text is not None:
            self._odx_load_container(res.odx_text, res.arcname, res.from_frf, path)
            self.odx_path_var.set(path)
            where = "--template" if res.how == "arg" else "sidecar"
            self.odx_base_var.set(f"{res.source}  ({where})")
            try:
                orig, _, _ = assemble_image(parse_odx(res.odx_text))
            except Exception:  # noqa: BLE001
                orig = None
            errs, warns = validate_pairing(Path(path).read_bytes(),
                                           original_image=orig, sidecar=res.sidecar)
            notes = ["ERROR: " + e for e in errs] + ["warning: " + w for w in warns]
            if notes:
                self._odx_set_result("\n".join(notes))
        else:
            self.odx_base_var.set(
                "none — Set base… to rebuild .odx/.frf"
                + ("  (sidecar present: --format bin CRC-correct available)"
                   if res.sidecar is not None else ""))
        self._odx_update_repack_state()
        self._set_status(f"Loaded edited image {Path(path).name}")

    def _odx_choose_edited(self) -> None:
        path = filedialog.askopenfilename(
            title="Choose edited device image",
            filetypes=[("Binary image", "*.bin"), ("All files", "*.*")])
        if path:
            self._odx_edited_path = path
            self.odx_edited_var.set(path)
            self._odx_update_repack_state()

    def _odx_set_base(self) -> None:
        path = filedialog.askopenfilename(
            title="Set base container (.frf/.odx)",
            filetypes=[("Flash container", "*.frf *.odx"), ("All files", "*.*")])
        if not path:
            return
        from .frf import frf_odx_name, looks_like_frf, unwrap_frf
        try:
            raw = Path(path).read_bytes()
            frf = looks_like_frf(raw)
            text = (unwrap_frf(raw).decode("utf-8", "replace") if frf
                    else raw.decode("utf-8", "replace"))
            arc = frf_odx_name(raw) if frf else Path(path).name
        except Exception as e:  # noqa: BLE001
            messagebox.showerror("Could not open base", str(e))
            return
        self._odx_load_container(text, arc, frf, self.odx_path_var.get() or path)
        self.odx_base_var.set(f"{path}  (set manually)")

    def _odx_update_repack_state(self) -> None:
        can = self._odx_edited_path is not None and (
            self._odx_text is not None or self._odx_sidecar is not None)
        self.odx_repack_btn.config(state=("normal" if can else "disabled"))

    def _odx_decode_image(self) -> None:
        if self._odx_text is None:
            messagebox.showinfo("No container", "Open a .frf/.odx container first.")
            return
        stem = Path(self.odx_path_var.get()).stem or "image"
        out = filedialog.asksaveasfilename(
            title="Save decoded device image", defaultextension=".bin",
            initialfile=f"{stem}.bin", filetypes=[("Binary image", "*.bin")])
        if out:
            self._odx_decode_to(out)

    def _odx_decode_to(self, out_path) -> None:
        from .odx import assemble_image, parse_odx
        from .sidecar import build_sidecar, sidecar_path_for, write_sidecar
        try:
            img, base, outcomes = assemble_image(parse_odx(self._odx_text))
        except Exception as e:  # noqa: BLE001
            messagebox.showerror("Decode failed", str(e))
            return
        Path(out_path).write_bytes(img)
        try:
            sc = build_sidecar(parse_odx(self._odx_text), outcomes, base=base, image=img,
                               source_path=self.odx_path_var.get() or out_path,
                               from_frf=self._odx_from_frf, arcname=self._odx_arcname,
                               output_path=out_path, fmt="bin", reforced=False)
            write_sidecar(sidecar_path_for(out_path), sc)
        except Exception:  # noqa: BLE001
            pass
        self._odx_edited_path = out_path
        self.odx_edited_var.set(out_path)
        self._odx_update_repack_state()
        self._odx_set_result(
            f"Decoded device image @0x{base:08X}: {_human_size(len(img))}\n"
            f"-> {out_path}\n   sidecar -> {sidecar_path_for(out_path)}\n"
            "Edit it (Calibration tab or externally), then Re-pack.")
        self._set_status(f"Decoded -> {out_path}")

    def _odx_repack(self) -> None:
        if self._odx_edited_path is None:
            messagebox.showinfo("No image", "Choose an edited .bin to re-pack.")
            return
        fmt = self.odx_fmt_var.get()
        stem = Path(self.odx_path_var.get()).stem or "repack"
        out = filedialog.asksaveasfilename(
            title=f"Save re-packed .{fmt}", defaultextension=f".{fmt}",
            initialfile=f"{stem}.repack.{fmt}",
            filetypes=[(f"{fmt} output", f"*.{fmt}"), ("All files", "*.*")])
        if out:
            self._odx_write_output(fmt, bool(self.odx_reforce_var.get()), out)

    def _odx_write_output(self, fmt, reforce, out_path) -> None:
        try:
            edited = Path(self._odx_edited_path).read_bytes()
        except OSError as e:
            messagebox.showerror("Could not read image", str(e))
            return
        try:
            if self._odx_text is None:
                summary = self._odx_correct_bin(edited, out_path)
            else:
                summary = self._odx_repack_container(edited, fmt, reforce, out_path)
        except Exception as e:  # noqa: BLE001
            messagebox.showerror("Re-pack failed", str(e))
            return
        self._odx_set_result(summary)
        self._set_status(f"Re-packed -> {out_path}")

    def _odx_repack_container(self, edited, fmt, reforce, out_path) -> str:
        from .frf import wrap_frf
        from .odx import assemble_image, parse_odx, repack_odx
        from .sidecar import build_sidecar, sidecar_path_for, write_sidecar
        new_text, base, blocks = repack_odx(self._odx_text, edited, reforce=reforce)
        of_final = parse_odx(new_text)
        img, base2, outcomes = assemble_image(of_final)
        if fmt == "bin":
            data = img
        elif fmt == "frf":
            data = wrap_frf(new_text.encode("utf-8"), arcname=self._odx_arcname)
        else:
            data = new_text.encode("utf-8")
        Path(out_path).write_bytes(data)
        try:
            sc = build_sidecar(of_final, outcomes, base=base2, image=img,
                               source_path=self.odx_path_var.get() or out_path,
                               from_frf=self._odx_from_frf, arcname=self._odx_arcname,
                               output_path=out_path, fmt=fmt, reforced=reforce)
            write_sidecar(sidecar_path_for(out_path), sc)
        except Exception:  # noqa: BLE001
            pass
        ok_all = all(b.verified for b in blocks)
        lines = [f"Re-pack ({fmt}, base 0x{base:08X}, "
                 f"round-trip {'OK' if ok_all else 'FAILED'}):"]
        for b in blocks:
            lines.append(f"  {b.short_name:16s} 0x{b.start_address:08X}  "
                         f"FW-CRC {b.fw_checksum:04X}  "
                         f"{'OK' if b.verified else 'MISMATCH'}")
        lines.append(f"-> {out_path}  ({len(data):,} bytes)")
        lines.append("FW-CHECKSUMs corrected. Real-ECU flash acceptance is unverified.")
        return "\n".join(lines)

    def _odx_correct_bin(self, edited, out_path) -> str:
        from .odx import DEADBEEF, reforce_block
        sc = self._odx_sidecar
        if sc is None:
            raise RuntimeError("no base container and no sidecar — Set base… first")
        img = bytearray(edited)
        done = skipped = 0
        lines = ["Internal CRC-32 correction (from sidecar, no container):"]
        for b in sc.get("blocks") or []:
            off, ln = b["offset"], b["length"]
            seg = bytes(img[off:off + ln])
            if not b.get("deadbeef_trailer") or seg[-4:] != DEADBEEF:
                skipped += 1
                continue
            img[off:off + ln] = reforce_block(seg, int(b["crc32"], 16),
                                              slot=b.get("fixup_slot", 16))
            done += 1
            lines.append(f"  {b['short_name']:16s} crc32 -> {b['crc32']}")
        Path(out_path).write_bytes(bytes(img))
        lines.append(f"-> {out_path}  ({len(img):,} bytes)  "
                     f"{done} corrected, {skipped} skipped")
        return "\n".join(lines)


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
