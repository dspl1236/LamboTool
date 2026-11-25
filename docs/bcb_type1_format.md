# BCB Type1 payload format (Bosch control units, SGO block format 0x11)

Decoder: [`lambotool/bcb_type1.py`](../lambotool/bcb_type1.py) (the payload codec) +
[`lambotool/bcb.py`](../lambotool/bcb.py) (container + SGO orchestration). MIT, Python
standard library only. CLI: `lambotool med9 <file.sgo> --decode`.

**Status: solved.** All 5 blocks of the reference sample (Audi MED9.1.2 `420910552E`, source
`R49H8H_2Ng.S19`) decode to exactly their declared address span, with the header checksum
reproduced and the SGO descriptor checksum matching as a second, independent check. In a run over
all six 2020 brand trees the decoder decoded **every one of the 9,948 BCB blocks it found** (2,366
files) with the BCB checksum correct, and none with a descriptor checksum that disagrees.

The same container turned out to be used by every Bosch family in the VAG flash data, not only
MED9. It is not compression in the usual sense and not encryption: it is run-length coding under a
short repeating XOR mask. **No signature and no key material is involved.**

## How it was derived (clean room)

Only the flash files themselves were used, by the `bcb-type1-decompression` reverse-engineering
session. No code or documentation from MED9Tool, TriCoreTool, simos-suite or any other tool was read
or copied. The steps:

1. The raw payload of the sample's jump-table block (0x080000) shows the ASCII text `bert`, `Robe`,
   `deRo`, `Code`, `rtCo` at 4-byte spacing. Zero bytes under a repeating XOR mask print the mask
   itself, so the mask is the 10 bytes `CodeRobert`.
2. With the mask removed, the stream is readable: plain PowerPC code and plain calibration text,
   interrupted only by short control words.
3. The control words were read off the calibration block (`40 44 FF` = 0x44 times 0xFF,
   `00 04 AF FE 08 15` = 4 literal bytes, and so on).
4. The last 3 bytes of every stream equal the header's `[CHECKSUM]` value, and that value equals the
   plain byte sum of the decoded output.
5. Running the decoder over the other format 0x11 files showed that other families fail with
   `CodeRobert`. For those, counting how often payload bytes repeat at each distance gives the mask
   length, and the most common byte per position spells the mask. That produced `GEHEIM`,
   `BiWbBuD101`, `MILKYWAY` and the EDC15 binary masks. `DISPOSITION` needed one more step: the last
   5 stream bytes are known (`C0 00` plus the header checksum), which showed the most common bytes
   were the mask XOR 0x01.

## Layers, outermost first

| Layer | What it is |
|---|---|
| SGO block, format byte 0x11 | every byte XOR 0xFF. Format 0x11 by itself means only that: some format 0x11 blocks in non-Bosch files hold plain data with no container |
| ASCII header | space padding + CR LF, then one of the two header styles below |
| Payload prefix | `1A 01`: 0x1A (Ctrl-Z) ends the text header, 0x01 is the type number ("Type1") |
| Mask | from payload byte 2 to the end: XOR with a short repeating mask; index = (payload offset - 2) mod mask length. It covers the control words, the data and the trailer alike |
| Token stream | run-length coding, see below |

### Masks

Counts are from the wider run (blocks / distinct file names).

| Mask | Blocks / files | Seen on (part-number prefixes, most frequent first) |
|---|---|---|
| `BiWbBuD101` (10 bytes) | 5,315 / 1,237 | TriCore units with `80xxxxxx` addresses (MED17 / EDC17 generation) |
| `CodeRobert` (10 bytes) | 2,550 / 510 | MED9 generation, including the sample (`420910552` …) |
| `GEHEIM` (6 bytes) | 1,477 / 407 | ME7 generation (decoded text of `022906032` reads `ME7.1.1`) |
| `MILKYWAY` (8 bytes) | 473 / 121 | gearbox control units (`…910156`, `09L927760` …) |
| `DISPOSITION` (11 bytes) | 65 / 65 | older single-block files with the "'97" header |
| `24 AA ?? ?? ?? ?? 41 E1 55 B2 3F` (11 bytes, binary) | 68 / 17 | EDC15; the four `??` bytes differ per file |

All masks were read out of the payloads; none was looked up. The family names are a reading of the
part numbers and of text inside the decoded blocks, not something the container states. The decoder
knows the five text masks (`KNOWN_MASKS`); an unknown mask is worked out from the payload by
`derive_masks` and proven by the checksum. Inside one SGO file, a mask that decoded one block is
also tried on the others, which rescues blocks too small to analyse.

### Header, "2000" style

Format text `BCB Type1 (C) R. Bosch GmbH 2000 K3/EMW3-Ws`. One section name per line, the value on
the next line, LF line ends.

| Field | Example | Meaning |
|---|---|---|
| `[SOURCE]` | `R49H8H_2Ng.S19 22.01.2010 12:56:18` | name and date of the S-record / HEX file the block was built from |
| `[CHECKSUM]` | `4177D5` | 24-bit byte sum of the decoded data, hex. Not zero-padded |
| `[FORMAT]` | `BCB Type1 (C) R. Bosch GmbH 2000 …` | format name |
| `[START_ADDRESS]` | `404000` | first flash address, hex without prefix (8 digits on TriCore: `80004000`) |
| `[END_ADDRESS]` | `47FFFF` | last flash address (inclusive) |

Decoded length = END - START + 1. The space padding in front of the header varies in length and has
no known meaning.

### Header, "'97" style (older files)

Format text `BCB Type1 (C) R.Bosch GmbH'97 K3/EAW2-Wr`. Two lines: a `source  date  time  checksum`
line and the format line. There are no addresses here; the address range comes from the SGO block
descriptor. The payload after it has the same structure.

### Token grammar (after the mask is removed)

```
stream   := token* end
token    := literal | fill
literal  := word(kind=0, N)  byte{N}        ; N raw bytes
fill     := word(kind=1, N)  byte           ; the byte repeated N times
end      := word(kind=3, 0)  checksum24     ; the word is C0 00
word     := 16 bits big-endian: kind in bits 15..14, N in bits 13..0
checksum24 := 3 bytes big-endian
```

- N is at most 0x3FFF, so longer runs are split.
- There are no back-references — run-length coding only. Code blocks shrink by only 12–19 % (the
  saving is erased 0xFF areas); the sample's calibration block by 48 %.
- **Kind 2 (bits `10`) never occurs.** The wider run read 14.5 million tokens without meeting one;
  its meaning is unknown and the decoder stops with a clear error if it ever meets one.

### Checksums

1. **BCB checksum** (header checksum and the 3-byte stream trailer, which are equal): sum of all
   decoded bytes modulo 2^24.
2. **SGO descriptor checksum** (2 bytes at descriptor offset +0x13, big-endian): on 9,815 of the
   9,948 blocks it is the low 16 bits of the standard CRC-32 (zlib) of the decoded bytes. This sits
   outside the BCB container, so it confirms the decode independently; unlike a byte sum it also
   detects bytes in the wrong order. On 82 older blocks it is the low 16 bits of the BCB byte sum;
   on 51 it is 0000 (not set). `lambotool` tests it only when the descriptor's check range is
   exactly the range the block decodes to, and says which of the two it matched.

The descriptor's 3-byte addresses drop the top byte of a TriCore address (`80004000` → `004000`).

## Not covered

- Token kind 2 (never observed).
- Flash data other than the 2020 trees (2018 / 2024 / 2025 not run).
- Format texts that do not start with `BCB Type1` (the decoder refuses them; none was met).
- How the four file-specific bytes of the EDC15 mask are chosen.
- **Writing (re-encoding) a BCB block.** The grammar above is enough to, but nothing here does, and
  nothing re-signs or bypasses a signature check — decode/analysis only.
- Whether the decoded image is what the ECU finally stores. The checksums prove the decode matches
  what the file's producer packed; nothing was compared against a read-out from a control unit, and
  nothing was run on hardware.

## Where it lives in LamboTool

- `lambotool/bcb_type1.py` — the payload codec: masks, `unmask`, `derive_masks`, the token grammar,
  `decode_payload`. No SGO or CLI code; standard library only.
- `lambotool/bcb.py` — the container layer (`parse_bcb`) plus `decompress` (one block),
  `decompress_sgo` (every BCB block of a parsed SGO, with the neighbour-mask rescue and the SGO-CRC
  cross-check) and `assemble_med9_image` (place decoded blocks at their flash addresses).
- `lambotool med9 <file.sgo> --decode [-d DIR] [--image OUT.bin] [--mask M]` drives it. The
  assembled device image, or a single block's `.bin`, opens in `lambotool maps` / `diff` / `analyze`
  or the GUI Calibration tab for viewing and map editing.

The codec handles every Bosch family in the flash data, not only the Lamborghini / Audi MED9 files,
so although it lives in LamboTool it is deliberately not Lamborghini-specific.
