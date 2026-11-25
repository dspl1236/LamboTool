"""
lambotool.flash.simecu
=====================
An in-process simulated ECU that answers UDS PDUs, for tests and for exercising
the client / flash logic offline. It is **not** a model of any real ECU: it
enforces a configurable seed/key and session rules so the protocol paths
(including a simulated download) can be driven without hardware. No real ECU is
touched, and the seed/key here is an illustrative one, not any vehicle's.
"""

from __future__ import annotations

from typing import Dict, List, Optional

from .securityaccess import SeedKeyAlgorithm, XorMaskKey
from .uds import (
    POS,
    SID_READ_DID,
    SID_READ_MEM,
    SID_REQUEST_DOWNLOAD,
    SID_REQUEST_UPLOAD,
    SID_RESET,
    SID_ROUTINE,
    SID_SECURITY,
    SID_SESSION,
    SID_TESTER_PRESENT,
    SID_TRANSFER_DATA,
    SID_TRANSFER_EXIT,
    SID_WRITE_MEM,
)

ERASE_ROUTINE = 0xFF00


def _parse_alfid(pdu: bytes, off: int):
    alfid = pdu[off]
    aw, sw = alfid & 0x0F, alfid >> 4
    addr = int.from_bytes(pdu[off + 1:off + 1 + aw], "big")
    size = int.from_bytes(pdu[off + 1 + aw:off + 1 + aw + sw], "big")
    return addr, size, off + 1 + aw + sw


class SimEcu:
    """Answers UDS PDUs via :meth:`handle`. ``regions`` maps a start address to
    its bytes; reads/uploads serve from them and a download overwrites one."""

    def __init__(self, regions: Optional[Dict[int, bytes]] = None,
                 seed: bytes = b"\x11\x22\x33\x44",
                 algorithm: Optional[SeedKeyAlgorithm] = None,
                 level: int = 0x01, dids: Optional[Dict[int, bytes]] = None,
                 require_security_for_download: bool = True) -> None:
        self.regions: Dict[int, bytearray] = {k: bytearray(v)
                                              for k, v in (regions or {}).items()}
        self.seed = bytes(seed)
        self.algorithm: SeedKeyAlgorithm = algorithm or XorMaskKey(b"\xA5")
        self.level = level
        self.dids = dict(dids or {})
        self.require_security_for_download = require_security_for_download
        self.session = 0x01
        self.unlocked = False
        self._up: Optional[List[int]] = None   # [addr, size, cursor, bsc]
        self._dl: Optional[List[int]] = None

    def _neg(self, sid: int, nrc: int) -> bytes:
        return bytes([0x7F, sid, nrc])

    def _region_for(self, addr: int, size: int):
        for start, buf in self.regions.items():
            if start <= addr and addr + size <= start + len(buf):
                return start, buf
        return None, None

    def handle(self, pdu: bytes) -> bytes:
        if not pdu:
            return self._neg(0x00, 0x13)
        try:
            return self._dispatch(pdu[0], pdu)
        except (IndexError, ValueError):
            return self._neg(pdu[0], 0x13)

    def _dispatch(self, sid: int, pdu: bytes) -> bytes:
        if sid == SID_SESSION:
            self.session = pdu[1]
            return bytes([sid + POS, pdu[1]])
        if sid == SID_TESTER_PRESENT:
            return bytes([sid + POS, 0x00])
        if sid == SID_RESET:
            self.unlocked = False
            self._up = self._dl = None
            return bytes([sid + POS, pdu[1]])
        if sid == SID_SECURITY:
            return self._security(pdu)
        if sid == SID_READ_DID:
            did = int.from_bytes(pdu[1:3], "big")
            if did in self.dids:
                return bytes([sid + POS]) + pdu[1:3] + self.dids[did]
            return self._neg(sid, 0x31)
        if sid == SID_READ_MEM:
            addr, size, _ = _parse_alfid(pdu, 1)
            start, buf = self._region_for(addr, size)
            if buf is None:
                return self._neg(sid, 0x31)
            return bytes([sid + POS]) + bytes(buf[addr - start:addr - start + size])
        if sid == SID_REQUEST_UPLOAD:
            addr, size, _ = _parse_alfid(pdu, 2)
            start, buf = self._region_for(addr, size)
            if buf is None:
                return self._neg(sid, 0x31)
            self._up = [addr, size, 0, 1]
            return bytes([sid + POS, 0x20, 0x04, 0x02])
        if sid == SID_REQUEST_DOWNLOAD:
            if self.require_security_for_download and not self.unlocked:
                return self._neg(sid, 0x33)
            addr, size, _ = _parse_alfid(pdu, 2)
            self.regions[addr] = bytearray(b"\xFF" * size)
            self._dl = [addr, size, 0, 1]
            return bytes([sid + POS, 0x20, 0x04, 0x02])
        if sid == SID_TRANSFER_DATA:
            return self._transfer(pdu)
        if sid == SID_TRANSFER_EXIT:
            self._up = self._dl = None
            return bytes([sid + POS])
        if sid == SID_ROUTINE:
            return self._routine(pdu)
        if sid == SID_WRITE_MEM:
            if not self.unlocked:
                return self._neg(sid, 0x33)
            addr, size, off = _parse_alfid(pdu, 1)
            start, buf = self._region_for(addr, size)
            if buf is None:
                return self._neg(sid, 0x31)
            buf[addr - start:addr - start + size] = pdu[off:off + size]
            return bytes([sid + POS]) + pdu[1:off]
        return self._neg(sid, 0x11)

    def _security(self, pdu: bytes) -> bytes:
        sub = pdu[1]
        if sub % 2 == 1:                       # request seed (odd sub-function)
            seed = b"\x00" * len(self.seed) if self.unlocked else self.seed
            return bytes([SID_SECURITY + POS, sub]) + seed
        if bytes(pdu[2:]) == self.algorithm.compute_key(self.seed, self.level):
            self.unlocked = True
            return bytes([SID_SECURITY + POS, sub])
        return self._neg(SID_SECURITY, 0x35)   # invalidKey

    def _transfer(self, pdu: bytes) -> bytes:
        bsc = pdu[1]
        if self._up is not None:
            addr, size, cur, exp = self._up
            if bsc != (exp & 0xFF):
                return self._neg(SID_TRANSFER_DATA, 0x73)
            start, buf = self._region_for(addr, size)
            chunk = bytes(buf[addr - start + cur:addr - start + min(cur + 1024, size)])
            self._up = [addr, size, cur + len(chunk), (exp + 1) & 0xFF]
            return bytes([SID_TRANSFER_DATA + POS, bsc]) + chunk
        if self._dl is not None:
            addr, size, cur, exp = self._dl
            if bsc != (exp & 0xFF):
                return self._neg(SID_TRANSFER_DATA, 0x73)
            data = bytes(pdu[2:])
            self.regions[addr][cur:cur + len(data)] = data
            self._dl = [addr, size, cur + len(data), (exp + 1) & 0xFF]
            return bytes([SID_TRANSFER_DATA + POS, bsc])
        return self._neg(SID_TRANSFER_DATA, 0x24)

    def _routine(self, pdu: bytes) -> bytes:
        sub = pdu[1]
        rid = int.from_bytes(pdu[2:4], "big")
        if rid == ERASE_ROUTINE and sub == 0x01:
            if not self.unlocked:
                return self._neg(SID_ROUTINE, 0x33)
            for buf in self.regions.values():
                buf[:] = b"\xFF" * len(buf)
        return bytes([SID_ROUTINE + POS, sub]) + pdu[2:4]
