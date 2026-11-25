"""
lambotool.flash.isotp
=====================
ISO 15765-2 (ISO-TP) segmentation for UDS-on-CAN: turn one service PDU into
8-byte CAN frames and reassemble them back. Classic 12-bit length; the transport
owns the CAN IDs (11- or 29-bit) and flow control. Pure byte logic — no bus,
standard library only.

A real transport (not shipped) is what would actually send these frames; the
helpers here are what it would call, and they round-trip on their own for tests.
"""

from __future__ import annotations

from typing import Callable, List, Optional

SF = 0x0  # single frame
FF = 0x1  # first frame
CF = 0x2  # consecutive frame
FC = 0x3  # flow control

CAN_LEN = 8
MAX_PDU = 0xFFF  # classic 12-bit length field


def segment(pdu: bytes, *, padding: int = 0x00) -> List[bytes]:
    """Segment a PDU into 8-byte CAN frames: a SingleFrame, or a FirstFrame plus
    ConsecutiveFrames. Frames are padded to 8 bytes with ``padding``."""
    n = len(pdu)
    if n > MAX_PDU:
        raise ValueError(f"PDU too long for classic ISO-TP: {n} > {MAX_PDU}")
    pad = bytes([padding & 0xFF])
    if n <= CAN_LEN - 1:
        return [(bytes([(SF << 4) | n]) + pdu).ljust(CAN_LEN, pad)]
    frames = [(bytes([(FF << 4) | ((n >> 8) & 0x0F), n & 0xFF]) + pdu[:6]).ljust(CAN_LEN, pad)]
    rest, seq = pdu[6:], 1
    while rest:
        frames.append((bytes([(CF << 4) | (seq & 0x0F)]) + rest[:7]).ljust(CAN_LEN, pad))
        rest, seq = rest[7:], seq + 1
    return frames


def reassemble(recv: Callable[[], Optional[bytes]]) -> Optional[bytes]:
    """Reassemble a PDU from frames pulled off ``recv`` (each call returns the
    next frame, or ``None`` when there is nothing). Flow-control frames are
    skipped. Returns the PDU, or ``None`` if nothing arrives."""
    frame = recv()
    while frame and (frame[0] >> 4) == FC:   # skip flow-control frames
        frame = recv()
    if not frame:
        return None
    kind = frame[0] >> 4
    if kind == SF:
        length = frame[0] & 0x0F
        return bytes(frame[1:1 + length])
    if kind == FF:
        length = ((frame[0] & 0x0F) << 8) | frame[1]
        data = bytearray(frame[2:8])
        while len(data) < length:
            nxt = recv()
            if not nxt:
                break
            if (nxt[0] >> 4) == CF:
                data += nxt[1:8]
        return bytes(data[:length])
    raise ValueError(f"unexpected ISO-TP frame type {kind:#x} as first frame")
