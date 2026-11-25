# Phase 3 — on-car programming (scaffolding; flashing disabled)

> **Flashing is turned off by design.** This subpackage (`lambotool/flash/`) builds
> out the UDS/KWP diagnostic and reflash machinery from public standards and what
> LamboTool has inferred, but it **cannot write to real hardware**. It has never
> touched a vehicle. Nothing here forges or bypasses a firmware signature.

Phase 1 (read/catalog) and Phase 2 (calibration RE) are strictly non-destructive —
they read and decode files. Phase 3 is the only part that could ever write to an
ECU, and writing to a live engine controller can brick it. So the safety model is
built first and by construction, not added later.

## The three walls

A real ECU write is impossible in released source because **all three** must hold,
and none does:

1. **Not compiled in.** `safety.WRITES_COMPILED` is `False`. Every write service
   checks it. Flipping it is a deliberate, reviewed source edit.
2. **No hardware transport ships.** Only `DryRunTransport` and `SimTransport`
   exist (neither reaches a bus). The sole `is_hardware` transport,
   `AbstractCanTransport`, has no `send_can`/`recv_can` implementation — there is
   intentionally no socketcan/VCI/serial transport in the tree.
3. **Explicit arming.** A real write also needs `arm=True` per call and the env
   latch `LAMBOTOOL_FLASH_WRITES=i-understand-brick-risk`.

`safety.require_write_allowed()` returns quietly for non-hardware transports
(dry-run and the simulator cannot brick anything, so they run the full flow) and
enforces all three walls for a hardware transport — of which none is shipped.

Check the gate any time:

```
lambotool flash status
# ECU writes: DISABLED (compiled=False, env_latch=unset, hardware_transport=none shipped)
```

## What it is built from

- **ISO 15765-2 (ISO-TP)** segmentation — `isotp.py` (pure; round-trips on its own).
- **ISO 14229 (UDS)** client — `uds.py`: session control, tester-present,
  read-by-identifier, read-memory, SecurityAccess (0x27), request-upload +
  transfer-data (backup, read direction), and the **write** services
  (request-download, transfer-data write, write-memory, erase/program
  routine-control) behind the safety gate.
- **SecurityAccess** — `securityaccess.py`: a pluggable seed→key interface.
- **Reflash sequence** — `sequence.py`: `build_flash_plan` (pure; the ordered UDS
  steps + encoded PDUs, inspectable at zero risk) and `execute_plan` (live, for
  the simulator / dry-run).
- **Simulated ECU** — `simecu.py`: answers UDS so the whole flow (including a
  simulated download) is testable offline.

```
lambotool flash plan  image.bin --address 0x40000      # print the reflash sequence
lambotool flash sim   image.bin --address 0x40000      # run it against the in-process ECU
```

## Known vs inferred vs unknown (for 470909049)

| | Status |
|---|---|
| Image layout (block addresses, boot header, copy table) | **known** (Phase 1/2) |
| Programming-time checksum = zlib CRC-32 over the block | **known** (Phase 2 analyzer); the plan computes and would verify it |
| Flash maps at file offset (addr == offset) | **known** (Phase 2 analyzer) |
| Diagnostic protocol (UDS vs KWP2000 TP2.0), CAN IDs, service support | **inferred / generic** — built to the standard, parameterised; the ECU's actual support is unconfirmed |
| SecurityAccess seed→key algorithm and level(s) | **UNKNOWN** — `algorithm_for("470909049", …)` returns `UnknownSeedKey`, which refuses; no key is fabricated |
| Whether the ECU enforces a signed flash | **open** — tracked by the rsa-enforcement work; if it does, OBD reflashing of modified data may be rejected outright |
| Erase/program routine IDs, timing, block sizing | **unknown** — placeholders |

## Boundary

Decode / analysis / simulation only. No encoder for signed containers, no key
fabrication, no signature bypass, and no hardware write path. Before any of this
could responsibly run on a real ECU it would need: a **bench unit (never the
running engine)**, a **verified full backup with a proven recovery route** (e.g.
MPC5554 BAM/JTAG) established *before* the first write, and the unknowns above
filled in from that hardware — none of which exists today.
