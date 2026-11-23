# LamboTool

A read + catalog toolkit for **Lamborghini ECU flashdaten**.

Lamborghini ships its ODIS flashdaten as `SGO` (SGML Object File) containers,
the same container the Bosch 16-bit tools use — but the Lamborghini **engine
ECU** does not fit the Bosch mould, and the existing tools mis-read it:

- The engine ECU is filed under part group **`909`** (`470909049`), where the
  VAG standard is `906`. Family detectors that key on `906` miss it.
- Its blocks are stored with the trivial **plain XOR-FF** coding
  (descriptor `format == 0x00`) — no key, no record stream, no LFSR.
- It is a genuine **2 MiB** device: a 1 MiB code block at `0x40000` plus a
  256 KiB calibration block at `0x1c0000`. Tools built around the ME7/EDC15
  **1 MiB flash ceiling** truncate the code block to 768 KiB *and drop the
  calibration bank entirely.*

LamboTool reads these containers correctly: it places each block at its real
device address and sizes the image to the true 2 MiB extent, with no ceiling,
no truncation and no dropped blocks.

> **Phase 1 (this release): read + catalog only.** Offline, read-only. No map
> editing, no on-car read/flash, no SecurityAccess. See *Roadmap* below.

## Install

```
pip install -e .
```

Pure standard library, Python ≥ 3.10. No third-party dependencies.

## Usage

All commands are offline and read-only. Firmware paths are passed as arguments;
nothing is written except the image / catalog files you name.

```
# Classify a bare part number (no file needed)
lambotool classify 470909049AG

# Identify and classify one SGO container
lambotool identify 470909049AG__1501.sgo

# Decode an SGO to a device-accurate .bin image
lambotool extract 470909049AG__1501.sgo --out engine.bin

# Catalog every Lamborghini ECU across one or more flashdaten directories
lambotool catalog "…/Flashdaten_Lamborghini_2018-05-03" \
                  "…/Flashdaten_Lamborghini_20201020" \
                  --json docs/catalog.json --md docs/catalog.md
```

`lambotool identify` on the engine ECU reports the device-accurate layout:

```
Part number:  470909049AG  [filename]
Platform:     Lamborghini Aventador (LB834)
Module class: Engine control unit (ECU)
Engine ECU:   yes
Device size:  2 MiB (0x200000)
MCU:          Freescale/NXP MPC5500-family PowerPC (e200z6 core; MPC5554 / MPC5567 class (2 MiB flash))
Blocks:       2
  [0] @0x040000     1 MiB  fmt=0x00  code
  [1] @0x1C0000   256 KiB  fmt=0x00  calibration
Build labels: 2
  L0B71B00 18-02-2015
  L0B71B00_MY15RC_JAP_PC76_293
```

## GUI

A small Tkinter desktop front-end wraps the same library (it imports and calls
`lambotool` directly — it does not shell out to the CLI). Launch it with:

```
lambotool-gui
# or, without installing:
python -m lambotool.gui
```

It has two tabs, both offline and read-only:

- **Identify / Extract** — open one `.sgo`, read its identification (part
  number, platform, module class, device size, block roles/addresses, MCU and
  decoded build labels) and a device-address map, then save a device-accurate
  `.bin`.
- **Catalog** — scan one or more flashdaten directories (or *Load JSON* an
  existing `docs/catalog.json`) into a searchable, sortable table of ECUs;
  filter by module class and platform; select a part number to see its
  variants, versions and (for the engine) MCU, flash geometry and build labels.
  Scanning runs on a worker thread with a progress bar, so the window stays
  responsive over a full corpus.

Firmware paths are chosen at runtime; the GUI bundles no corpus and writes
nothing except the `.bin` / `.json` files you name. Tkinter ships with Python,
so there are still no third-party dependencies; it is PyInstaller-packageable
later, matching the house style.

## What it finds

A catalog of both known Lamborghini flashdaten sets (2018 + 2020) is checked in
at [`docs/catalog.md`](docs/catalog.md) (and `docs/catalog.json`). Highlights:

- **Engine ECU `470909049`** — Aventador, ~400 SW variants, decoded to a
  device-accurate 2 MiB image. Build labels decode to a full model-year /
  variant / market / package matrix (`MY14`…`MY21`, `RC`/`SV`/`SV2`/`SVJ`/`S`,
  `EU`/`EU5`/`USA`/`JAP`/`TAIW`/`KOR`, `SOUND`, `PC32`/`PC76`/`PC18`/`PC19`).
- **MCU:** Freescale/NXP MPC5500-family PowerPC (e200z6 core, MPC5554/MPC5567
  class), identified by its peripheral-register footprint (FlexCAN, INTC, SIU,
  eMIOS, DSPI, eSCI, XBAR/ECSM) — no supplier/toolchain ASCII in the image.
- The shared VAG modules that round out the car (ABS `614`, HVAC `820`,
  cluster `920`, TCU `927`, comfort `959`, …), each classified by platform
  prefix (`470` Aventador, `4ML` Urus, `4T0`/`8K0`/`4H0`/… shared Audi) and
  functional group.
- A second engine-group part number (`470909554`) that ships only as FRF.

### Part-number classification

A VAG/Lamborghini part number is `PPP GGG SSS` + revision suffix: a 3-char
**type/platform prefix**, a 3-digit **functional group**, a 3-digit sub-group.
LamboTool classifies by Lamborghini's own numbering (engine = `909`).

## Firmware / data policy

Everything under a flashdaten corpus is **untrusted extracted data and is never
committed.** `*.sgo` / `*.frf` / `*.bin` / `*.zip` (and more) are gitignored;
corpus paths are passed as arguments; readers run with `python -I`. Only the
derived catalog (metadata: part numbers, sizes, build labels) under `docs/` is
tracked — no firmware bytes.

## Licensing / provenance

LamboTool is MIT-licensed. The SGO **container** parser in `lambotool/sgo.py` is
vendored from MESevenTool (MIT), itself a port of
`lsdlsd88/TCU-FRF-SGO-UNPACKER` (MIT). None of those projects' Bosch family
detection, keyed/LFSR coders, or the 1 MiB flash ceiling is used — LamboTool's
plain XOR-FF decode and device-accurate assembly are its own. See
[`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md).

## Roadmap (not in Phase 1)

- **Phase 2** — calibration RE / map editing.
- **Phase 3** — on-car read/flash + SecurityAccess key recovery (bench only;
  this is a running engine — brick risk).
