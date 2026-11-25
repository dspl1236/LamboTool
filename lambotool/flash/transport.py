"""
lambotool.flash.transport
=========================
Transport abstraction for the UDS/KWP client. A transport moves one service PDU
(request) to the ECU and returns its response PDU (ISO-TP (de)segmentation,
where a real bus needs it, is done by :mod:`lambotool.flash.isotp`).

LamboTool ships only **non-hardware** transports:

* :class:`DryRunTransport` — records every PDU the client would send and returns
  a scripted response if one was queued, else ``None``. For building and
  inspecting a flash plan with no bus.
* :class:`SimTransport` — drives an in-process simulated ECU
  (:mod:`lambotool.flash.simecu`) for tests and for exercising the full
  request/response logic offline.

The only ``is_hardware`` transport is :class:`AbstractCanTransport`, a stub whose
``send_can`` / ``recv_can`` are not implemented. There is deliberately no
socketcan / VCI / serial transport in the tree: a real flash needs one, and this
project does not provide it (see :mod:`lambotool.flash.safety`).
"""

from __future__ import annotations

from typing import List, Optional

from . import isotp


class Transport:
    """Exchange one request PDU for one response PDU. ``is_hardware`` tells the
    safety gate whether this transport can reach a real bus."""

    is_hardware: bool = False

    def request(self, pdu: bytes, *, timeout: float = 2.0) -> Optional[bytes]:
        raise NotImplementedError

    def close(self) -> None:
        pass


class DryRunTransport(Transport):
    """Records PDUs; returns the next scripted response if queued, else ``None``."""

    is_hardware = False

    def __init__(self, scripted: Optional[List[bytes]] = None) -> None:
        self.sent: List[bytes] = []
        self._scripted: List[bytes] = [bytes(s) for s in (scripted or [])]

    def request(self, pdu: bytes, *, timeout: float = 2.0) -> Optional[bytes]:
        self.sent.append(bytes(pdu))
        return self._scripted.pop(0) if self._scripted else None


class SimTransport(Transport):
    """Drives an in-process simulated ECU (anything with ``handle(pdu)->pdu``)."""

    is_hardware = False

    def __init__(self, ecu) -> None:
        self.ecu = ecu
        self.sent: List[bytes] = []

    def request(self, pdu: bytes, *, timeout: float = 2.0) -> Optional[bytes]:
        self.sent.append(bytes(pdu))
        return self.ecu.handle(bytes(pdu))


class AbstractCanTransport(Transport):
    """Where a real CAN/ISO-TP transport would plug in — and deliberately does
    not. ``is_hardware`` is True, so the safety gate treats it as able to reach a
    bus, but ``send_can`` / ``recv_can`` are unimplemented, so it cannot actually
    transmit. A concrete subclass (socketcan, a VCI, …) is intentionally absent
    from LamboTool.
    """

    is_hardware = True

    def __init__(self, tx_id: int, rx_id: int, *, padding: int = 0x00) -> None:
        self.tx_id = tx_id
        self.rx_id = rx_id
        self.padding = padding

    def send_can(self, frame: bytes) -> None:
        raise NotImplementedError(
            "no hardware CAN layer: LamboTool ships no real transport")

    def recv_can(self, *, timeout: float) -> Optional[bytes]:
        raise NotImplementedError(
            "no hardware CAN layer: LamboTool ships no real transport")

    def request(self, pdu: bytes, *, timeout: float = 2.0) -> Optional[bytes]:
        # The real framing path, shown for completeness; it cannot run because
        # send_can / recv_can are not implemented.
        for frame in isotp.segment(pdu, padding=self.padding):
            self.send_can(frame)
        return isotp.reassemble(lambda: self.recv_can(timeout=timeout))
