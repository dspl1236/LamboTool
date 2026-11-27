"""
lambotool.bcb_type1
===================
Decoder for the Bosch **BCB Type1** flash-block payload — the compressed binary
inside SGO ``format 0x11`` blocks (MED9, ME7, MED17/EDC17, EDC15 and gearbox
control units). It turns a BCB payload back into the plain flash bytes of its
address range.

This is run-length coding under a short repeating XOR text mask, checksum-
verified. There is **no key material and no signature** — the region is larger
than the stored payload, so the size change is compression, not encryption.
:func:`decode_payload` reads it; :func:`encode_payload` is the clean-room inverse
— re-compress edited flash to a valid payload whose 24-bit byte-sum checksum is
corrected to match. Nothing here re-signs or bypasses any signature check.

Provenance
----------
Worked out clean-room from the flash data alone by the ``bcb-type1-decompression``
reverse-engineering session (2026-11-25); no code or documentation from
MED9Tool, TriCoreTool, simos-suite or any other tool was read or copied. MIT,
Python standard library only. The format is written up in
``docs/bcb_type1_format.md``.

Payload structure
-----------------
The container's ASCII header (``[SOURCE]``/``[CHECKSUM]``/``[FORMAT]``/
``[START_ADDRESS]``/``[END_ADDRESS]``, or the older "'97" one-line style) is
handled by :mod:`lambotool.bcb`; this module takes the bare payload that begins
right after it::

    byte 0      0x1A   (Ctrl-Z: ends the text header)
    byte 1      0x01   (the "Type1" number)
    byte 2..    token stream, XOR-ed with a short repeating mask; the mask index
                is ``(payload offset - 2) mod len(mask)`` and runs through the
                trailer too. The mask depends on the ECU family (KNOWN_MASKS);
                an unknown one is worked out from the payload (:func:`derive_masks`)
                and proven by the checksum.

Token stream (after the mask is removed) — each token opens with a 16-bit
big-endian word: top 2 bits = kind, low 14 bits = count ``N``::

    kind 0  literal   N raw bytes follow
    kind 1  fill      1 byte follows, repeated N times
    kind 2  (never observed in any file checked; the decoder stops with an error)
    kind 3  end       N = 0, then a 3-byte big-endian checksum

The checksum is the sum of all decoded bytes modulo ``2**24``; it also appears
as the container header's ``[CHECKSUM]``. A decode is accepted only if the
trailer checksum matches the byte sum, the header checksum (when given) matches,
and (when the header gives addresses) the output length equals ``END - START + 1``.
"""

from __future__ import annotations

from typing import List, NamedTuple, Optional, Tuple

# The text masks seen so far, one per ECU family (see docs/bcb_type1_format.md).
# An unknown mask (e.g. the EDC15 binary one) is derived from the payload.
KNOWN_MASKS: Tuple[bytes, ...] = (b"CodeRobert", b"GEHEIM", b"BiWbBuD101",
                                  b"MILKYWAY", b"DISPOSITION")
MAX_MASK_LEN = 64
PAYLOAD_MAGIC = b"\x1a\x01"

KIND_LITERAL = 0
KIND_FILL = 1
KIND_UNKNOWN = 2          # bits "10": never observed; a clean error if met
KIND_END = 3

_XOR_FF_TABLE = bytes(b ^ 0xFF for b in range(256))


class BcbError(ValueError):
    """The data is not a valid BCB Type1 payload, or it failed a check."""


class BcbResult(NamedTuple):
    data: bytes                 # decoded plain flash bytes
    checksum: int               # 24-bit checksum from the stream trailer
    mask: bytes                 # the XOR mask that decoded this block
    literal_tokens: int
    fill_tokens: int


def _xor_ff(data: bytes) -> bytes:
    return bytes(data).translate(_XOR_FF_TABLE)


def unmask(payload: bytes, mask: bytes) -> bytes:
    """Remove the repeating mask from a payload (the first 2 bytes are left as is)."""
    body = payload[2:]
    if not body:
        return payload[:2]
    key = (mask * (len(body) // len(mask) + 1))[:len(body)]
    plain = int.from_bytes(body, "big") ^ int.from_bytes(key, "big")
    return payload[:2] + plain.to_bytes(len(body), "big")


def _shortest_period(key: bytes) -> bytes:
    for n in range(1, len(key)):
        if len(key) % n == 0 and key[:n] * (len(key) // n) == key:
            return key[:n]
    return key


def mask_text(mask: bytes) -> str:
    """Printable form of a mask: quoted text, or hex for a binary one."""
    if mask and all(0x20 <= c < 0x7F for c in mask):
        return repr(mask.decode("ascii"))
    return "hex " + mask.hex().upper()


def derive_masks(payload: bytes, checksum: Optional[int] = None,
                 limit: int = 6) -> List[bytes]:
    """Guess the XOR mask of a payload whose mask is not in KNOWN_MASKS.

    Literal runs of 0x00 (or 0xFF) in the flash data print the mask itself, so
    the mask length shows up as the distance at which payload bytes most often
    repeat, and the most common byte in each position of that cycle is the mask
    byte (or its complement). Machine code can make some other byte the most
    common one in a position, so a second guess per length takes the most
    common *printable ASCII* byte instead (most masks are plain text).

    If the header checksum is known, the last 5 stream bytes are known too
    (``C0 00`` + checksum), which gives 5 mask bytes for certain. Where the most
    common bytes differ from those 5 by one constant, that constant is the most
    common flash byte, and removing it from every position gives the mask.

    The result is a list of candidates only: the caller must prove one with the
    checksum.
    """
    body = payload[2:2 + 400000]
    if len(body) < 4 * MAX_MASK_LEN:
        return []
    scored = []
    for period in range(1, MAX_MASK_LEN + 1):
        same = sum(a == b for a, b in zip(body, body[period:]))
        scored.append((same / (len(body) - period), period))
    scored.sort(reverse=True)
    candidates: List[bytes] = []
    for _, period in scored[:limit]:
        modal = bytearray()
        text = bytearray()
        for i in range(period):
            column = body[i::period]
            modal.append(max(range(256), key=column.count))
            text.append(max(range(0x20, 0x7F), key=column.count))
        guesses = [bytes(text), bytes(modal), _xor_ff(bytes(modal))]
        if checksum is not None and len(payload) >= 7:
            tail_plain = b"\xc0\x00" + checksum.to_bytes(3, "big")
            first = len(payload) - 2 - 5        # body index of the end token
            diffs = {modal[(first + i) % period] ^ payload[-5 + i] ^ tail_plain[i]
                     for i in range(5)}
            if len(diffs) == 1:
                d = diffs.pop()
                guesses.insert(0, bytes(m ^ d for m in modal))
        for key in guesses:
            key = _shortest_period(key)
            if key not in candidates and key not in KNOWN_MASKS:
                candidates.append(key)
    return candidates


def _decode_with_mask(payload: bytes, checksum: Optional[int],
                      span: Optional[int], mask: bytes) -> BcbResult:
    stream = unmask(payload, mask)
    out = bytearray()
    pos = 2
    size = len(stream)
    literals = fills = 0
    trailer: Optional[int] = None
    while True:
        if pos + 2 > size:
            raise BcbError(f"stream ends at offset {pos:#x} without an end token")
        word = (stream[pos] << 8) | stream[pos + 1]
        kind, count = word >> 14, word & 0x3FFF
        token_at = pos
        pos += 2
        if kind == KIND_LITERAL:
            if pos + count > size:
                raise BcbError(f"literal run at {token_at:#x} runs past the end")
            out += stream[pos:pos + count]
            pos += count
            literals += 1
        elif kind == KIND_FILL:
            if pos + 1 > size:
                raise BcbError(f"fill token at {token_at:#x} has no value byte")
            out += stream[pos:pos + 1] * count
            pos += 1
            fills += 1
        elif kind == KIND_END:
            if count != 0:
                raise BcbError(f"end token at {token_at:#x} has count {count:#x}, "
                               "expected 0")
            if pos + 3 != size:
                raise BcbError(f"end token at {token_at:#x} is followed by "
                               f"{size - pos} bytes, expected 3")
            trailer = int.from_bytes(stream[pos:pos + 3], "big")
            break
        else:
            raise BcbError(f"token kind 2 (word {word:#06x}) at payload offset "
                           f"{token_at:#x}: meaning unknown, cannot continue")
    total = sum(out) & 0xFFFFFF
    if total != trailer:
        raise BcbError(f"checksum mismatch: bytes sum to {total:06X}, "
                       f"stream trailer says {trailer:06X}")
    if checksum is not None and checksum != trailer:
        raise BcbError(f"header [CHECKSUM] {checksum:06X} differs from "
                       f"stream trailer {trailer:06X}")
    if span is not None and span != len(out):
        raise BcbError(f"decoded {len(out):#x} bytes, header declares {span:#x}")
    return BcbResult(bytes(out), trailer, mask, literals, fills)


def decode_payload(payload: bytes, *, checksum: Optional[int] = None,
                   span: Optional[int] = None, mask: Optional[bytes] = None,
                   extra_masks: Tuple[bytes, ...] = ()) -> BcbResult:
    """Decode a bare BCB payload (starting ``1A 01``) to plain flash bytes.

    ``checksum`` (the container's 24-bit ``[CHECKSUM]``) and ``span``
    (``END - START + 1``) are optional extra checks. With ``mask`` given, only
    that mask is tried; otherwise the known masks come first, then
    ``extra_masks`` (masks that decoded other blocks of the same file), then
    masks derived from the payload — and a mask counts only if the whole stream
    parses and every checksum/length check agrees.
    """
    if payload[:2] != PAYLOAD_MAGIC:
        raise BcbError(f"payload starts {payload[:2].hex()}, expected 1a01")
    if mask is not None:
        return _decode_with_mask(payload, checksum, span, mask)
    errors: List[str] = []
    for candidate in KNOWN_MASKS:
        try:
            return _decode_with_mask(payload, checksum, span, candidate)
        except BcbError as exc:
            errors.append(f"{mask_text(candidate)}: {exc}")
    for candidate in tuple(extra_masks) + tuple(derive_masks(payload, checksum)):
        if candidate in KNOWN_MASKS:
            continue
        try:
            return _decode_with_mask(payload, checksum, span, candidate)
        except BcbError:
            pass
    raise BcbError("no mask fits (masks derived from the data failed too). "
                   + "; ".join(errors))


def encode_payload(data: bytes, mask: bytes, *, min_fill: int = 4) -> bytes:
    """Encode plain flash bytes into a BCB Type1 payload — the clean-room inverse
    of :func:`decode_payload`.

    Produces a payload that begins ``1A 01`` and is masked with ``mask`` (the
    same repeating-XOR scheme ``decode`` removes), so that
    ``decode_payload(encode_payload(data, m), mask=m).data == data`` for any
    ``data``/``mask``. The 24-bit checksum written into the stream trailer — the
    value a caller also writes into the container ``[CHECKSUM]`` — is
    ``sum(data) & 0xFFFFFF`` (confirmed against real MED9.1 blocks).

    The tokeniser is greedy: a run of ``min_fill`` or more equal bytes becomes a
    fill token, everything else accumulates into literal tokens (both split at
    the 14-bit count limit ``0x3FFF``). It need not reproduce Bosch's exact
    compression — any valid tokenisation decodes to the same bytes — only a valid,
    correctly-checksummed container. No signature is written or touched.
    """
    if not mask:
        raise BcbError("encode_payload needs a non-empty mask")
    tokens = bytearray()
    lit = bytearray()

    def flush_lit() -> None:
        j = 0
        while j < len(lit):
            c = min(len(lit) - j, 0x3FFF)
            tokens.extend(c.to_bytes(2, "big"))        # kind 0 (literal), count c
            tokens.extend(lit[j:j + c])
            j += c
        lit.clear()

    n = len(data)
    i = 0
    while i < n:
        b = data[i]
        j = i + 1
        while j < n and data[j] == b:
            j += 1
        run = j - i
        if run >= min_fill:
            flush_lit()
            while run > 0:
                c = min(run, 0x3FFF)
                tokens.extend((0x4000 | c).to_bytes(2, "big"))   # kind 1 (fill)
                tokens.append(b)
                run -= c
            i = j
        else:
            lit.extend(data[i:j])
            i = j
    flush_lit()
    tokens.extend((0xC000).to_bytes(2, "big"))         # kind 3 (end), count 0
    tokens.extend((sum(data) & 0xFFFFFF).to_bytes(3, "big"))
    plain = PAYLOAD_MAGIC + bytes(tokens)
    return unmask(plain, mask)                          # XOR is symmetric → masks
