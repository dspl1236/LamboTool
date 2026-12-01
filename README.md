<p align="center">
  <picture>
    <source media="(prefers-color-scheme: light)" srcset="assets/logo-light.svg">
    <img alt="LamboTool" src="assets/logo-dark.svg" width="440">
  </picture>
</p>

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

> **Offline & read-only.** Phase 1 reads + catalogs flashdaten; Phase 2 (in
> progress) adds offline **calibration** analysis — differential map discovery
> and map definitions. No on-car read/flash (Phase 3 is simulated/offline only);
> SecurityAccess key computation, where available, is offline session-unlock auth
> that signs nothing.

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

It has three tabs, all offline:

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
- **Calibration** — open a device image (`.bin` or `.sgo`) and a map-definition
  JSON (produced by `lambotool diff`, `corroborate`, `findmaps` or `a2l`), pick a map to see its
  values as an editable grid with a value heatmap, edit cells in physical units,
  *Apply* the change into a working copy of the image and *Save* the edited
  `.bin`. Edits round-trip through `lambotool.calib.mapdef`; the tab is honest
  that this ECU's checksum is a programming-time CRC, so there is no in-image
  checksum word to correct.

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

## Platform fingerprinting

`lambotool platform <file.sgo> …` names the ECU **platform** (supplier + MCU
family) from the container structure, and — for the plain XOR-FF images it can
decode — from in-image markers. It is the unified toolkit's front door: one
classifier for the whole Lamborghini range, with honest confidence.

```
lambotool platform 470909049AB__1540.sgo                 # one file, full evidence
lambotool platform *.sgo                                 # batch: one line each
```

Grounded platforms:

| Model | Platform | How it's told apart |
| --- | --- | --- |
| **Aventador** V12 | **Magneti Marelli (Campi)** | plain XOR-FF, 2 MiB, `code@0x40000` + `cal@0x1C0000`, reflected zlib CRC, no ERCOSEK, `MPCH7Fx` IDs |
| **Gallardo / R8** V10 | **Bosch MED9.1.x** | keyed container (`fmt 0x11`), code mapped `@0x404000`, ~4.5 MiB, MPC5554 |
| **Huracán / Urus** + MG1 fleet | **Bosch TriCore (MED17 / MG1)** | large device / high map; *flagged, not firmly identified* (TriCore container not modelled yet) |

The classifier is confident only where there is ground truth (Marelli/Campi
engine and Bosch MED9); large non-engine modules (e.g. instrument clusters) are
reported as such rather than mislabelled, and TriCore units are flagged at low
confidence as a pointer to future work. For the Aventador, `platform` also lists
the in-image ASW module identifiers (`MPCH7FxBC320`, `…FE323`, …) via
`lambotool.calib.marelli`. The confidence is in the **structure**; the **supplier
name** itself is *not* in the image — the Marelli/Campi attribution (the
Murciélago's supplier, Campi Bisenzio plant) comes from tuning-industry ECU
databases, which list `470909049` under manufacturer "Campi". No
"Marelli"/"Campi" string appears in the firmware.

## ODX-F flash containers

`lambotool odx <file.odx>` reads an **ODX-F** flash container — the ASAM / Bosch
`.odx` "FLASH" format Audi-VW / Porsche ship MED17 / MG1 reprogramming data in.
It recovers the full structure: part number, revision, datablocks, segments
(address + compressed/uncompressed size), the compression/encryption method id,
and the SECURITY scheme (per-block CRC plus the `SA2` firmware signature).

```
lambotool odx FL_9Y0907589_Z714__V001.odx [--extract <dir>]
```

**Method 11 = Bosch BCB Type1 (MED17 / EDC17).** Audi-VW's `ODX-Generator` ships
Infineon-TriCore engine data as a *clear* `[SOURCE]/[CHECKSUM]/[FORMAT]/
[START_ADDRESS]/[END_ADDRESS]` BCB container whose body is **compressed, not
encrypted** — the same format LamboTool already decodes for MED9. `--decode`
turns these into a plaintext TriCore device image, verifying each container
`[CHECKSUM]`; no key and no signature are involved:

```
lambotool odx FL_4G0906014___0013.odx --decode                   # verify + list blocks
lambotool odx FL_4G0906014___0013.odx --decode --image out.bin   # assemble a device .bin
lambotool odx FL_4G0906014___0013.odx --decode -d blocks/        # write each block
```

Verified on real Audi C7 3.0T **MED17.1.1** containers (`4G0906014` / `4G0906560`,
TC1797, 4 MiB at `0x80000000`): all six blocks decode and every container
`[CHECKSUM]` reproduces. **`--reencode <edited.bin>`** rebuilds each block from an
edited device image (the `--image` output) with a **corrected** container
`[CHECKSUM]`, self-verifying by re-decoding — clean-room and forge-free, no
signature written or touched:

```
lambotool odx FL_4G0906014___0013.odx --reencode out.edited.bin -d blocks/
```

The **ECU-internal TriCore checksum** is handled too. RE'd on real TC1797: the
bootloader CRC-32s the full block and compares only the low 16 bits — the ODX
per-block `FW-CHECKSUM` = `crc32(block) & 0xFFFF`, the value its UDS CheckMemory
checks. So `--decode` cross-checks it (an independent, byte-perfect-decode
confirmation outside the BCB container) and `--reencode` reports the corrected
`FW-CRC` to send at reflash. The blocks are also **CRC-forced** to a canonical
full-32 target via trailer fixup bytes; **`--reencode --reforce`** restores that
target after an edit by GF(2)-patching 4 trailer bytes (`force_crc32`), so the
block's full CRC-32 — not just the low 16 — is back to stock.

**Full container re-pack.** `odx --repack <edited.bin> -o OUT` rebuilds the whole
container from an edited device image in one step: it re-encodes every block
(corrected `[CHECKSUM]`), rewrites each block's `DATA`, `COMPRESSED-SIZE` and
`FW-CHECKSUM` in the ODX, and **verifies the result re-decodes to exactly what it
stored**. The `FW-CHECKSUM` is updated whatever its method is called (AUDI-VW's
`CRC` or EB tresos's `CRC32`) and at the field's own width (16-bit low word or the
full 32-bit CRC-32 some modules use). Plaintext (method-00) modules — e.g. the
EB-tresos companion `470909554` — are recognised and read with `--extract` (they
carry no BCB to decompress). `--reforce` restores each block's canonical full CRC-32 as above. The
`odx` command reads a `.frf` directly (not just a pre-extracted `.odx`), and if
`-o` ends in `.frf` the output is re-wrapped into a flashable FRF — the wrapper is
a keystream XOR under the public universal `frf.key` and is self-inverse, so the
same transform unwraps and re-wraps (`lambotool/frf.py`).

```
lambotool odx FL_4G0906014___0013.frf --repack edited.bin --reforce -o out.frf
```

Verified on the real `4G0906014`: `.frf` → decode → edit → `--repack` → `.frf`,
with the re-packed container re-decoding to the edited image on every block.

**Re-sign (signed containers only).** Most MED17-petrol containers are
**checksum-only**: the real `4G0906014` carries an SA2 SecurityAccess *unlock*
script and per-block CRC, but **no RSA image signature** — so a re-pack is already
container-complete and `--repack` says so. A *signed* Bosch container (`SIG_S` /
`SIG_SHA*-RSA*`, with a 128/384-byte `FW-SIGNATURE` per block) instead needs its
signatures re-made after an edit; **`odx --repack <edited.bin> --resign --modulus
<hex> --arm`** forges each signed block's e=3 signature (over
`SHA1(block# ‖ len ‖ data)`) into the ODX. It is **gated** like `forge`
(`--arm` + the `LAMBOTOOL_FORGE` env latch) and is a no-op on checksum-only
containers. Same honesty as `forge`: it only satisfies a **non-conformant** e=3
verifier and real-ECU acceptance is **unverified** — nothing here has touched
hardware. The SecurityAccess unlock itself is computed separately with `seedkey`
from the container's embedded SA2 script.

On **other** Bosch containers (e.g. MG1 `9Y0907589`, method **2A**) the FLASHDATA
is genuinely compressed **and** encrypted and the session is signed (`SA2` /
`FW-SIGNATURE`), so the payload is **not** plaintext flash. The reader reports the
method and writes the raw (still-encrypted) blocks with `--extract`, without
pretending to decode it — the Bosch method is out of scope here.

**`--match <dump>`** recovers a block's **plaintext without decrypting**: the
per-block `FW-CHECKSUM` is the CRC-32 of the *uncompressed, unencrypted* block,
so for a flash dump (`.hex` / `.bin`) of the same software version LamboTool
locates each block by that CRC and (with `--recover <dir>`) writes out the
plaintext. No key, no decryption, no signature work. Verified on the real
Porsche `9Y0907589` MG1 container against an AURIX PFLASH dump: 5 of its 6 blocks
located and recovered.

```
lambotool odx FL_9Y0907589_Z714__V001.odx [--extract <dir>] \
              [--match <dump.hex|.bin>] [--base <addr>] [--recover <dir>]
```

An actual **method-2A decrypt** stays key-gated by design: it would be an
ordinary decrypt+decompress step *only if you supply a key legitimately held for
your own ECU* — LamboTool ships no key and no key-recovery.

## TriCore / AURIX images

`lambotool tricore <file.hex|.bin>` loads an Infineon TriCore / AURIX dump
(Intel HEX, or a raw `.bin` placed at a base address), classifies it against the
TriCore memory map and sizes the device from its PFLASH span. These are the Bosch
MED17 / MG1 ECUs behind the Huracán, Urus and the cross-brand MG1 fleet.

```
lambotool tricore EE5E40_C10CI11.hex
lambotool tricore dump.bin --base 0x80000000 --disasm 0x80001000 --isa 162
```

The PFLASH span sizes the part: ~2 MiB = TC179x (MED17.1, Huracán), ~8 MiB =
TC29x/TC3xx (MG1 — Urus + cross-brand). With Capstone (≥ 5.0, the `analyze`
extra) `--disasm <addr>` disassembles TriCore code — `--isa 162` for AURIX/MG1
(the default), `131` for TC1797/MED17.1. Read-only inspection only; it does not
touch the signed / HSM-protected flashing path.

## MED9 BCB blocks

The Gallardo / Audi R8 V10 **MED9.1.x** engine (e.g. `420910552`) stores each SGO
block (`format 0x11`) as an XOR-FF'd **BCB Type1** (Bosch) container — an ASCII
section header plus a compressed binary payload. `lambotool med9 <file.sgo>`
reads the container layer (source `.S19`, stored checksum, Bosch format string,
flash region `START_ADDRESS`..`END_ADDRESS`), and `--decode` decompresses the
payload to plaintext flash:

```
lambotool med9 420910552E__0040.sgo                 # container layer
lambotool med9 420910552E__0040.sgo --decode        # + decompress, verify checksums
lambotool med9 420910552E__0040.sgo --image out.bin # assemble a device image
```

The payload is **compressed, not encrypted** (the region is larger than the
stored bytes) — run-length coding under a short repeating XOR mask, with **no key
and no signature**. The decode is accepted only if the stream's 24-bit checksum,
the container `[CHECKSUM]` and the declared span all agree, and the SGO
descriptor CRC-32 is cross-checked independently. It was verified on every one of
the 9,948 `format 0x11` blocks across the 2020 VAG flash trees (see
[`docs/bcb_type1_format.md`](docs/bcb_type1_format.md)). The assembled image
or a per-block `.bin` opens in `maps` / `diff` / `analyze` or the GUI
Calibration tab for map viewing and editing.

`lambotool med9 <file.sgo> --reencode <edited.bin>` rebuilds each block from an
edited device image with a **corrected** BCB `[CHECKSUM]` — re-compressed
clean-room by `lambotool.bcb_type1.encode_payload` (the inverse of the decoder,
verified round-trip against the real `420910552` blocks) — and reports the SGO
descriptor CRC. Checksum-correct re-encode only: **no signature is written or
touched.** MED9.1 is checksum-only — no stored in-flash program checksum was
found (confirmed by recompute + disassembly), so a bench-flashed plaintext image
needs no correction; the BCB/SGO checksums matter only when re-packing a
container.

## Signature forge (e=3, gated)

Some signed Bosch / VAG flash containers carry an **RSA-1024, e=3** signature
(`SIG_SHA1-RSA1024`, EMSA-PKCS1-v1_5 over `SHA1(BE32(block#) || BE32(len) ||
data)`) that the ECU **bootloader** — not ODIS — verifies. `lambotool forge` is a
clean-room implementation of the **e=3 low-exponent forgery** (Bleichenbacher
2006 / "BERserk"): it fabricates a signature a *non-conformant* verifier accepts,
using **no private key** and recovering none.

```
lambotool forge status
lambotool forge self-test --arm                  # with the env latch set
lambotool forge verify --modulus <hex> --sig <hex> --digest <hex>
lambotool forge sign --modulus <hex> --block 1 --data block.bin --arm -o out.sig
```

It is **gated** three ways (`lambotool/forge/safety.py`): a build switch
(`FORGE_COMPILED`, on in the shipped builds), the `LAMBOTOOL_FORGE` environment
latch that must hold the exact token (`i-own-this-ecu`, an own-ECU affirmation),
and a per-call `--arm`. `verify` is ungated —
checking a signature against a *public* modulus is harmless and is the useful
pre-flight ("would this ECU accept this image+signature?").

**Honest limits.** The forge only beats a verifier that ignores the PKCS#1
padding length and the bytes after the hash. A **conformant** verifier rejects it,
and for RSA-1024 / SHA-1 the construction fits at most ~5 `0xFF` padding bytes —
never the 8 PKCS#1 requires — so there is no e=3 forgery against a strict checker.
Whether a given ECU bootloader is lax enough is **unconfirmed** (the bootloaders
are undumped); confirm against a real signature oracle before relying on it. Use
it to re-sign **your own** ECU's edited calibration (off-road / competition).

**Packaging.** The forge ships in the **public** build too. The e=3 construction
is long public (Bleichenbacher 2006 / BERserk) and the signed-flash class it
addresses is already flashed on the bench by several existing tools, so bundling
it adds no capability the field lacks — it stays gated by the env latch + `--arm`
as an own-ECU interlock, not held back by a neutered build. A redistributor who
wants an inert fork can still set `FORGE_COMPILED = False`.

## Calibration (Phase 2, in progress)

Phase 2 reverse-engineers the engine **calibration** bank, offline. The engine
ECU is a Bosch **MED9.1-family** unit (MPC5554/5567, e200z6 PowerPC, classic
Book E, big-endian — a structural hypothesis, not yet confirmed by strings).
Neither bank is compressed: the calibration bank at `0x1C0000` is sparse, plain
flash (entropy ~2.8, ~60–70 % erased `0xFF`), so maps are read directly.

Maps are found by **differential discovery** across the ~700 calibration
variants of one base part number. Variants are grouped by their ASW build id
(the `L0…` token in the cal header, which fixes the layout); the cal bank is
diffed within each group; and the varying regions are unioned across groups and
clustered into candidate maps — the bytes that change between calibrations *are*
the maps. The per-variant identity header is skipped automatically.

```
# Discover candidate maps across variants of one base PN -> defs JSON
lambotool diff "…/Brand-L/470909049AT__1645.sgo" "…/470909049AT__1615.sgo" \
               --json maps.json
# …or point it at a directory of variants
lambotool diff "…/Flashdaten_Lamborghini_20201020/…/Brand-L" --json maps.json

# Inspect an image's cal header and list/read maps from a defs file
lambotool maps 470909049AT__1645.sgo --defs maps.json

# Export the definitions to a TunerPro XDF
lambotool export-xdf maps.json --out 470909049.xdf --image 470909049AT__1645.sgo
```

### Single-image map finder

`diff` needs several variants; **`lambotool findmaps <image>`** works on **one**
image, like a standalone tuning tool. It detects breakpoint **axes**
(strictly-increasing runs) and the **2D/3D tables** anchored on them — a data
block after one axis is a 2D curve; two adjacent axes followed by a `rows×cols`
block is a 3D map — and emits them as the same map definitions (so they export to
XDF and open in the GUI editor).

```
lambotool findmaps 470909049__V121.sgo --json candidates.json
```

Each axis is also given a heuristic **scaling / unit guess** from its value range
and shape (RPM, °C, %, index …): a confident guess sets the axis `factor` /
`offset` / `unit` and names the table after it (`curve_rpm_…`, `map_rpm_temperature_…`),
while a weak guess is reported with a `?` but not applied. A map's **data** unit
is then inferred from the axis pair plus the data's value range — a 3D map on an
RPM axis whose cells sit in ~600–1500 is likely a lambda target (`λ`, ×0.001),
in ~−20–70 ignition timing (`°`), an RPM×temperature map a warm-up correction
(`%`), and so on. This is much more ambiguous than an axis, so it applies only on
a distinctive range match (others are noted as hints) — on one real dataset it
units ~2 maps and hints a handful more. There is no ground truth without an A2L,
so every unit is inferred, never read; `--no-scale` disables all of it.

Candidates are then **scored and de-duplicated**: each gets a quality score
(0–1) from its data smoothness, whether its axes carry a unit, and classic
engine-map axis pairings (RPM×load/temp); where two candidates' data byte ranges
overlap the weaker one is dropped, and what's left is returned **best-first** (the
`score` rides along in the defs JSON). On one real Aventador dataset this takes
≈ 848 axes / ~686 raw tables down to **~298 kept** tables, with big smooth
RPM-axis maps at the top (score ~0.93).

They are still **structural heuristics to curate**, not confirmed maps (no
code-pointer analysis), so expect false positives among the real ones — the GUI
editor and `label` are for triaging them.

**`--a2l <file.a2l>`** turns guesses into ground truth where a DAMOS exists:
discovered maps are cross-matched to the A2L's characteristics **by address**, and
a match adopts the real name, scaling and unit (the structural score is kept).
`--addr-base` lines up address spaces (e.g. `0x80000000` for a TriCore A2L against
a dump read at file offsets) and `--addr-tol` allows a near match. The Aventador
`470909049` has no A2L — this is for the Bosch platforms (MED9 / MG1 / MED17);
verified against the real 55,290-def MG1 DAMOS (sample addresses resolve straight
to their `DATA_…` names).

```
lambotool findmaps dump.bin --a2l DMG1008…C10.a2l --addr-base 0x80000000 --json confirmed.json
```

**`--tree`** clusters the candidates into a browsable **function tree**. When the
maps are A2L-confirmed it groups by the DAMOS name namespace (the real function
tree); otherwise it groups structurally — by **address region** (a function's
maps are stored together; `--tree-gap` sets the split) with a **shared-axis**
sub-level (maps referencing the same breakpoint axis). On the real Aventador cal
this turns the flat 298 into ~a dozen regions of related maps.

```
lambotool findmaps 470909049__V121.sgo --tree --tree-gap 0x100
```

**`--confirm-code`** confirms candidates with the Book-E **code-pointer
analysis** — a table the code actually reaches is real, not a coincidence. It
decodes both absolute (`lis`+`ori`) and base-relative (`offset(rB)`) accesses
into the cal region; a confirmed map is marked `code*` and score-boosted. On a
**full** image (code + cal) this is strong evidence. Honest finding on
`470909049`: it confirms nothing, because the ECU loads the cal base once and
reads every map via a base register plus a **runtime index**, so individual map
addresses are never materialised in code — static per-map confirmation is not
resolvable on this ECU (the tool says so). The capability still applies to ECUs
that use absolute or simple base-relative addressing.

```
lambotool findmaps 470909049AT__1645.sgo --confirm-code
```

Candidate maps are emitted as `block` regions (address + raw length). Definitions
have a canonical JSON form and export to **TunerPro XDF**.

### Corroborated map identification

With no A2L and no usable code-pointer confirmation, the Aventador's two map-ID
signals are **independent**: the *structural* finder knows a candidate's geometry
but not whether it is ever tuned; **differential** discovery knows which bytes
*are* calibration (they change between variants of one build) but not their shape.
**`lambotool corroborate`** cross-checks them — that agreement is the
identification:

```
lambotool corroborate "…/Brand-L" --json confirmed.json      # a dir of variants…
lambotool corroborate 470909049AB__1540.sgo 470909049AB__1593.sgo …  # …or files
```

* **confirmed** — a structural map whose data region also varies across variants
  (shape **and** real calibration change): a genuine tunable map, dimensioned,
  named and ranked best-first by a combined confidence;
* **undimensioned** — varying bytes in *no* structural map: real calibration the
  structural finder missed, surfaced as raw regions so nothing is lost;
* **fixed** — a structural map constant across every variant: a shaped table that
  is present but not calibrated in this sample (counted; add `--include-fixed` to
  list).

On the real 25-variant `L0B71B00` family this turns 545 structural candidates into
**26 confirmed maps** (e.g. a 16×24 rpm×rpm map, rpm and temperature breakpoint
curves) plus 54 undimensioned varying regions — a curated, evidence-carrying set
instead of hundreds of unranked guesses. The mechanism is platform-agnostic; it
only needs several same-build variants. The confirmed/undimensioned defs export to
XDF and open in the GUI editor like any other.

### Funktionsrahmen labelling

`lambotool label` helps turn discovered `block` regions into meaningful maps using
Funktionsrahmen (FR) conventions — the Bosch Motronic / MED naming and structure
scheme (`KF` = 2-D map, `KL` = curve; ignition `KFZW`, torque `KFMIOP`/`KFMIRL`,
pedal `KFPED`, fuelling `LAMFA`/`KFLBTS`, boost `KFLDRL`, MAF `MLHFM`).

```
lambotool label --list                       # the FR archetype convention table
lambotool label maps.json --suggest          # geometry-based class per map
lambotool label maps.json --apply labels.json --out labelled.json
```

`--suggest` gives a geometry/axis *hint* per discovered map (scalar / 1-D curve /
2-D rpm×load family) with candidate FR archetypes — a suggestion, not a definitive
identification. `--apply` takes an `{address: FR-key}` map and sets each map's
name, kind, unit and axis roles from the archetype. **Honest note:** the Aventador
ECU is **Magneti Marelli**, not Bosch, so FR names are applied as interpretive
*labels* and conventions — they are not the Marelli ECU's own internal identifiers.

### A2L / DAMOS import

`lambotool a2l <file.a2l>` imports an ASAP2 (A2L / DAMOS) calibration
description into LamboTool map definitions — names, addresses, data types,
scaling and axis geometry. A2L is the standard calibration format shipped with
Bosch (MED9 / MED17 / MG1) and most modern ECUs, so one importer yields real,
labelled maps for every Bosch Lamborghini platform at once — far stronger than
hand-labelling.

```
lambotool a2l DMG1008PH2C1649_MY19C10.a2l --json mg1_maps.json --xdf mg1.xdf
```

It handles VALUE (scalar), CURVE (1-D), MAP (2-D) and VAL_BLK (array)
characteristics; takes the element type from `RECORD_LAYOUT` and the scaling
from `COMPU_METHOD` (IDENTICAL / LINEAR / the linear case of RAT_FUNC); resolves
`COM_AXIS` references to their `AXIS_PTS` breakpoint addresses; and sets byte
order per characteristic (`BYTE_ORDER`) or from the address map (TriCore is
little-endian, PowerPC big-endian — the `MapDef.endian` field carries this
through to `read()` and the XDF export). On a real 53 MiB MG1 DAMOS it imports
~55,000 maps in a few seconds. The Aventador's Marelli/Campi ECU ships no A2L,
so its maps come from differential discovery instead.

### Boot header & checksums

The code bank opens with a boot header at `0x40000` — build label, ASW/HW part
number (`470907552`), a calibration pointer (`0x1C0000`), a flash-driver routine,
and a **copy/segment table** of `(source, dest, length)` triplets (flash→RAM
startup copies), zero-terminated. A header word at `0x40020` points to the end of
the programmed code-bank content. This layout is verified across ASW builds; it
is **not** a Bosch ERCOSEK header (the `AFFE0815` / `5A5A5A5A` markers are absent
on this ECU).

```
# Show the boot header + copy table, compute checksums over the code content,
# and (with --scan) search the image for a stored matching word
lambotool checksum 470909049AG__1501.sgo --scan
```

`lambotool/calib/checksum.py` provides LamboTool-original CRC-32 primitives
(a general table-driven CRC parameterised by polynomial / init / reflection /
final-xor, with `crc32_bosch` = the MPEG-2 convention on poly `0x04C11DB7` and
`crc32_zlib` = the reflected convention), additive/xor sums, and a
`ChecksumSpec` compute/verify/apply framework. `checksum --scan` is an honest
locator — it searches the image for a stored word matching each algorithm and
does not fabricate a "verified" result.

### Code-bank analyzer

`lambotool/calib/analyzer.py` is a light Book-E (classic PowerPC, big-endian)
static analyzer. It detects embedded CRC-32 lookup tables (reporting polynomial,
reflection and byte order straight from data), decodes the PowerPC
address-building idiom (`lis`/`addis` + `ori`/`addi`) to find the code sites that
reference an address, and locates pointer/`bl` references to a routine. An
optional Capstone backend (`pip install lambotool[analyze]`, BSD) adds
human-readable disassembly; the core is pure-stdlib.

```
# Locate the CRC facility; optionally disassemble a routine (needs Capstone)
lambotool analyze 470909049AG__1501.sgo
lambotool analyze 470909049AG__1501.sgo --disasm 0x1139C8 --count 24
```

Run across builds, the analyzer pins the engine ECU's checksum down to data: a
**reflected CRC-32 table (poly `0x04C11DB7`)** sits in the code bank, and the
init (`li -1`) and finish (`not`) stubs around its update loop make the primitive
**standard zlib CRC-32** (`crc32_zlib`). That routine is an entry in a
**flash-driver routine table**, i.e. the CRC is a *programming-time* facility —
used to verify the blocks being written during flashing, **not** a boot-time
checksum stored over a fixed region. This is exactly why `checksum --scan` finds
no stored CRC word over any fixed code/cal region: there isn't one to find. (It
also shows the ECU maps flash at `0x0` — internal code pointers equal file
offsets — so `image.py` sets `VIRT_BASE = 0` and `to_phys` / `to_virt` are the
identity here; the VAG MED9.1 `0x400000` does not apply.)

## Firmware / data policy

Everything under a flashdaten corpus is **untrusted extracted data and is never
committed.** `*.sgo` / `*.frf` / `*.bin` / `*.zip` (plus datasheets `*.pdf` and
generated map exports `*.xdf` / `*.a2l`) are gitignored; corpus paths are passed
as arguments; readers run with `python -I`. Only the derived catalog (metadata:
part numbers, sizes, build labels) under `docs/` is tracked — no firmware bytes,
no datasheet content.

## Licensing / provenance

LamboTool is MIT-licensed. The SGO **container** parser in `lambotool/sgo.py` is
vendored from MESevenTool (MIT), itself a port of
`lsdlsd88/TCU-FRF-SGO-UNPACKER` (MIT). None of those projects' Bosch family
detection, keyed/LFSR coders, or the 1 MiB flash ceiling is used — LamboTool's
plain XOR-FF decode and device-accurate assembly are its own. See
[`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md).

The Phase-2 calibration code (`lambotool/calib/`) is LamboTool's own. MED9Tool
was consulted only as a *reference* for MED9.1 / MPC5554 conventions (flash
layout, ERCOSEK markers, the Bosch CRC32 polynomial, the signature-scan
methodology); **no MED9Tool source is copied.** The Book-E analyzer uses
Capstone (BSD) as an optional `[analyze]` extra — the core stays pure-stdlib.

## Legal & responsible use

LamboTool edits, checksum-corrects and re-packs ECU firmware and includes a
gated signature-forge. It is for control units **you own** and for **off-road,
competition, bench and research** use. Altering an engine calibration changes
emissions-related behaviour; operating a vehicle on public roads with defeated or
altered emissions controls is unlawful in many jurisdictions (for example the
U.S. Clean Air Act), and complying with the law where you are is **your
responsibility**. The software is MIT-licensed and provided **as is, without
warranty** — flashing an ECU can brick it, and LamboTool's real-hardware path is
unverified (Phase 3 writes are disabled and no flashing transport ships).
LamboTool is an independent clean-room project, **not affiliated with or endorsed
by** Automobili Lamborghini, Robert Bosch, or Volkswagen Group; all trademarks
belong to their owners, and no OEM firmware or datasheets are included.

See [`DISCLAIMER.md`](DISCLAIMER.md) for the full statement.

## Roadmap

- **Phase 2 (in progress)** — calibration RE. Done: differential map discovery,
  a single-image structural map finder, **corroborated map identification**
  (structural shape ∩ cross-variant variation → confirmed maps on an ECU with no
  A2L and no resolvable code-pointer confirmation),
  map-definition model + TunerPro XDF export, boot-header / copy-table reader,
  CRC-32 + sum primitives and a checksum compute/verify/apply framework with a
  stored-checksum locator, and a Book-E code-bank analyzer (CRC-table / xref /
  pointer-table detection, optional Capstone disassembly) — which pins the ECU's
  CRC as a programming-time zlib CRC-32 (not a stored in-image checksum). Also
  done: A2L/DAMOS import, ODX-F flash reader, TriCore/AURIX image support, MED9
  BCB container reader **and BCB Type1 decompression** (fmt 0x11 → plaintext
  flash, checksum-verified), platform fingerprinting, Funktionsrahmen map
  labelling, and a **GUI map editor** (open image + defs, edit values on a
  heatmap grid, write back a `.bin`). Remaining deep-decode follow-ups are
  proprietary-crypto (ODX payload decrypt, TriCore signed/HSM flash).
- **Phase 3 (scaffolding; flashing disabled)** — the UDS/KWP diagnostic + reflash
  machinery (`lambotool/flash/`), built from public standards (ISO 14229 /
  15765-2) and the known image layout, but **unable to touch real hardware**: ECU
  writes aren't compiled in, no hardware transport ships, and a real write also
  needs explicit arming. It runs as an inspectable dry-run plan or against an
  in-process simulated ECU (`lambotool flash status|plan|sim`). SecurityAccess for
  `470909049` is marked unknown (no fabricated keys). For VAG-platform units whose
  container carries an **SA2** script, `lambotool seedkey` computes the real 0x27
  session-unlock key from that script (`lambotool/flash/sa2.py`) — session
  authentication only, it signs nothing and `470909049` is not SA2. Nothing forges
  or bypasses a signature. On-car read/flash and real key recovery stay future work
  and bench-only — a running engine is a brick risk. See
  [`docs/phase3_flashing.md`](docs/phase3_flashing.md) and
  [`docs/sa2_seedkey.md`](docs/sa2_seedkey.md).
