# Third-Party Notices

LamboTool is MIT-licensed. It includes code derived from the projects below.

## MESevenTool (MIT) — SGO container parser

The SGML Object File *container* parser in `lambotool/sgo.py` — the `SGO`
class, `parse_sgo`, `be24`, `le24` and `_xorff_str` — is vendored from
`meseventool/sgo.py`:

> MESevenTool, dspl1236 — <https://github.com/dspl1236/MESevenTool>

MESevenTool is MIT-licensed. Only the SGML container layout (header, IDENT
record, block descriptor table) is reused. **None** of MESevenTool's ME7/EDC15
family auto-detection, its keyed-record / LFSR decoders, or its 1 MiB ME7 flash
ceiling are carried over — those mis-model the Lamborghini engine ECU (they
would truncate its 1 MiB code block and drop its calibration bank). LamboTool
supplies its own plain XOR-FF (format 0x00) decode and device-accurate image
assembly in `lambotool/decode.py`.

## lsdlsd88/TCU-FRF-SGO-UNPACKER (MIT) — upstream container lineage

MESevenTool's SGO parser is itself a port of `sgo_unpack.py` from:

> <https://github.com/lsdlsd88/TCU-FRF-SGO-UNPACKER>

which is MIT-licensed and verified against the original `SGO Extract.exe`
(2013). The container format and the XOR-FF obfuscation of the IDENT name are
interoperability material published in that project — SGO container decode
only, not immobiliser, component-protection or signature material.

## MED9Tool — consulted as a reference only (no code copied)

The Phase-2 calibration work (`lambotool/calib/`) consulted MED9Tool
(<https://github.com/dspl1236/MED9Tool>) only as a *reference* for Bosch MED9.1
/ Freescale MPC5554 conventions — the flash block layout, the ERCOSEK header
sentinels, the Bosch CRC32 polynomial, and the general signature-scan
methodology. **No MED9Tool source is copied into LamboTool.** All of
`lambotool/calib/` is original; facts such as polynomials and documented offsets
are re-derived independently, so no provenance from MED9Tool (or the upstreams
it was itself transcribed from) attaches to this repository.

## Capstone (BSD-3-Clause) — optional disassembly backend

`lambotool analyze --disasm` uses **Capstone** (<https://www.capstone-engine.org>)
to disassemble Book-E PowerPC when it is installed (`pip install
lambotool[analyze]`). Capstone is BSD-3-Clause licensed and is an *optional*
runtime dependency only — it is imported lazily and the rest of LamboTool,
including all of `lambotool/calib/analyzer.py`'s table/xref detection, is
pure-standard-library and works without it. Capstone is not vendored; no
Capstone source is included in this repository.

## Funktionsrahmen material — consulted as a reference only (no content copied)

The Funktionsrahmen convention table in `lambotool/calib/fr.py` (common Bosch
Motronic / MED map archetypes and their naming/structure conventions) was
re-derived as *facts and conventions* from public Funktionsrahmen material — the
NefMoto-forum "Translated Funktionsrahmen Modules" (Motronic ME7.1, translated by
forum member *TTQS*) and the MED9.1 TFSI Funktionsrahmen. **No Funktionsrahmen
text or diagrams are copied into LamboTool**; only the identifier conventions
(e.g. `KF` = Kennfeld / map, `KL` = Kennlinie / curve, and the common map names)
are used, applied as interpretive labels. Those documents are third-party
copyright and are not included in this repository.

```
MIT License

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```
