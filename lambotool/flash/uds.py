"""
lambotool.flash.uds
==================
A small UDS (ISO 14229) client over a :class:`lambotool.flash.transport.Transport`.
Request/response only, limited to the services needed to identify, back up and
(eventually) program an ECU. Written to the public standard — not copied from any
tool. KWP2000-on-CAN differs mainly in SIDs and session handling; only UDS is
implemented here.

Read services (session control, tester-present, read-by-identifier, read-memory,
request-upload, transfer-data in the read direction) are unrestricted. **Write
services** — request-download, transfer-data in the write direction,
write-memory, and erase/program routine-control — pass through
:func:`lambotool.flash.safety.require_write_allowed`, which refuses on real
hardware unless deliberately enabled; and no hardware transport ships.
"""

from __future__ import annotations

from dataclasses import dataclass

from . import safety

# -- service IDs --------------------------------------------------------------
SID_SESSION = 0x10
SID_RESET = 0x11
SID_SECURITY = 0x27
SID_TESTER_PRESENT = 0x3E
SID_READ_DID = 0x22
SID_READ_MEM = 0x23
SID_ROUTINE = 0x31
SID_REQUEST_DOWNLOAD = 0x34
SID_REQUEST_UPLOAD = 0x35
SID_TRANSFER_DATA = 0x36
SID_TRANSFER_EXIT = 0x37
SID_WRITE_MEM = 0x3D

POS = 0x40          # positive-response offset
NR_SID = 0x7F       # negative-response service id

NRC = {
    0x10: "generalReject", 0x11: "serviceNotSupported",
    0x12: "subFunctionNotSupported", 0x13: "incorrectMessageLengthOrFormat",
    0x22: "conditionsNotCorrect", 0x24: "requestSequenceError",
    0x31: "requestOutOfRange", 0x33: "securityAccessDenied", 0x35: "invalidKey",
    0x36: "exceedNumberOfAttempts", 0x70: "uploadDownloadNotAccepted",
    0x71: "transferDataSuspended", 0x72: "generalProgrammingFailure",
    0x73: "wrongBlockSequenceCounter", 0x7E: "subFunctionNotSupportedInSession",
    0x7F: "serviceNotSupportedInActiveSession",
}


class NoResponse(RuntimeError):
    """No / malformed response from the ECU."""


class NegativeResponse(RuntimeError):
    def __init__(self, sid: int, nrc: int) -> None:
        self.sid = sid
        self.nrc = nrc
        super().__init__(f"negative response to SID {sid:#04x}: "
                         f"{NRC.get(nrc, 'unknown')} ({nrc:#04x})")


def alfid_block(addr: int, size: int) -> bytes:
    """addressAndLengthFormatIdentifier + address + size, each at minimal width."""
    def width(v: int) -> int:
        return max(1, (v.bit_length() + 7) // 8)
    aw, sw = width(addr), width(size)
    return bytes([(sw << 4) | aw]) + addr.to_bytes(aw, "big") + size.to_bytes(sw, "big")


def parse_max_block_len(resp: bytes) -> int:
    """maxNumberOfBlockLength from a RequestDownload/Upload positive response
    body (``[lengthFormatIdentifier, maxBlockLen…]``)."""
    if not resp:
        return 0
    n = resp[0] >> 4
    return int.from_bytes(resp[1:1 + n], "big") if n else 0


@dataclass
class UdsClient:
    """UDS client. ``arm`` must be True — plus a hardware transport and the
    enabled safety gate — for any real write; all shipped transports are
    non-hardware, so writes stay simulated/dry-run."""

    transport: object
    arm: bool = False

    def _raw(self, req: bytes) -> bytes:
        resp = self.transport.request(req)
        if resp is None:
            raise NoResponse(f"no response to SID {req[0]:#04x}")
        if resp[0] == NR_SID:
            raise NegativeResponse(resp[1] if len(resp) > 1 else 0,
                                   resp[2] if len(resp) > 2 else 0)
        if resp[0] != (req[0] + POS):
            raise NoResponse(f"unexpected response {resp.hex()} to SID {req[0]:#04x}")
        return resp[1:]

    def _gate(self) -> None:
        safety.require_write_allowed(self.transport, arm=self.arm)

    # -- session / read (unrestricted) --
    def diagnostic_session(self, session: int) -> bytes:
        return self._raw(bytes([SID_SESSION, session & 0xFF]))

    def ecu_reset(self, kind: int = 0x01) -> bytes:
        return self._raw(bytes([SID_RESET, kind & 0xFF]))

    def tester_present(self) -> bytes:
        return self._raw(bytes([SID_TESTER_PRESENT, 0x00]))

    def read_data_by_id(self, did: int) -> bytes:
        return self._raw(bytes([SID_READ_DID]) + did.to_bytes(2, "big"))

    def read_memory(self, addr: int, size: int) -> bytes:
        return self._raw(bytes([SID_READ_MEM]) + alfid_block(addr, size))

    def request_upload(self, addr: int, size: int, dfi: int = 0x00) -> bytes:
        # reading FROM the ECU (backup) — not a write, so not gated.
        return self._raw(bytes([SID_REQUEST_UPLOAD, dfi]) + alfid_block(addr, size))

    # -- security access --
    def security_request_seed(self, level: int) -> bytes:
        return self._raw(bytes([SID_SECURITY, level & 0xFF]))        # -> [level, seed…]

    def security_send_key(self, level: int, key: bytes) -> bytes:
        return self._raw(bytes([SID_SECURITY, (level + 1) & 0xFF]) + key)

    def security_access(self, level: int, algorithm) -> bytes:
        """Full 0x27 flow: request seed, compute key via ``algorithm``, send it.
        Returns the seed used (empty if already unlocked). Raises
        :class:`NegativeResponse` (invalidKey) on a wrong key, or
        :class:`lambotool.flash.securityaccess.SeedKeyError` if the algorithm is
        unknown."""
        data = self.security_request_seed(level)
        seed = bytes(data[1:])
        if not any(seed):                     # all-zero seed = already unlocked
            return b""
        self.security_send_key(level, algorithm.compute_key(seed, level))
        return seed

    # -- write services (gated) --
    def request_download(self, addr: int, size: int, dfi: int = 0x00) -> bytes:
        self._gate()
        return self._raw(bytes([SID_REQUEST_DOWNLOAD, dfi]) + alfid_block(addr, size))

    def transfer_data(self, bsc: int, data: bytes = b"", *, write: bool = False) -> bytes:
        if write:
            self._gate()
        return self._raw(bytes([SID_TRANSFER_DATA, bsc & 0xFF]) + bytes(data))

    def transfer_exit(self, data: bytes = b"") -> bytes:
        return self._raw(bytes([SID_TRANSFER_EXIT]) + bytes(data))

    def write_memory(self, addr: int, data: bytes) -> bytes:
        self._gate()
        return self._raw(bytes([SID_WRITE_MEM]) + alfid_block(addr, len(data)) + bytes(data))

    def routine_control(self, sub: int, rid: int, data: bytes = b"",
                        *, write: bool = False) -> bytes:
        if write:
            self._gate()
        return self._raw(bytes([SID_ROUTINE, sub & 0xFF])
                         + rid.to_bytes(2, "big") + bytes(data))
