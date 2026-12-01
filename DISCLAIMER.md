# Disclaimer & responsible use

LamboTool is a research and tuning toolkit for engine-control-unit (ECU)
firmware. It reads, analyses, edits, checksum-corrects and re-packs calibration
images, and includes a gated, clean-room signature-forge for owners re-signing
their own ECUs. Please read this before using it.

## No warranty

LamboTool is provided under the MIT License, **"as is" and without warranty of
any kind** (see [`LICENSE`](LICENSE)). Reading, editing and especially flashing
ECU firmware can permanently damage ("brick") a control unit or vehicle, damage
property, and create unsafe operating conditions. You use it entirely at your own
risk. The authors are not liable for any damage, loss, or legal consequence
arising from its use.

## Off-road / competition / your own vehicle

LamboTool is intended for:

- control units and vehicles **you own**, and
- **off-road, closed-course, competition, bench, research and educational** use.

Modifying an engine calibration changes how an engine runs, including
emissions-related functions. In many jurisdictions it is unlawful to operate a
vehicle on public roads after disabling, defeating or altering its
emissions-control systems — for example, in the United States under the Clean Air
Act, and under equivalent regulations elsewhere. **Complying with the laws and
regulations that apply to you is your responsibility.** Do not use LamboTool to
tamper with the emissions controls of a vehicle driven on public roads.

## The real-hardware path is unverified

LamboTool is offline and ships no hardware flashing transport. Phase 3 (on-car /
bench diagnostics and reflash) is scaffolding only: ECU writes are not compiled
in, no transport is included, and the real-hardware flow has **not been validated
on an Aventador ECU or any live vehicle.** Produced images and containers
round-trip through LamboTool's own decoders; byte-exact OEM-tool acceptance and
real-ECU flash acceptance are **not** guaranteed. A running engine is a brick
risk — any real flashing is bench-only, and only after you have a verified backup
and recovery path.

## The signature forge

`lambotool forge` implements the public e=3 low-exponent RSA forgery
(Bleichenbacher 2006 / "BERserk"). It uses and recovers **no private key**, and
produces a signature that only a **non-conformant** verifier accepts — a
conformant verifier rejects it, and whether any given ECU bootloader is lax
enough is **unconfirmed**. It is gated (a build switch, an environment latch, and
per-call arming) and exists solely so an owner can re-sign **their own** ECU's
edited calibration. Do not use it against systems you do not own.

## Trademarks & affiliation

LamboTool is an independent, clean-room project. It is **not affiliated with,
authorised, sponsored or endorsed by** Automobili Lamborghini S.p.A., Robert
Bosch GmbH, Volkswagen Group, or any vehicle or ECU manufacturer. All product
names, part numbers and trademarks are the property of their respective owners
and are used only for identification and interoperability. **No manufacturer
firmware, calibration data, or datasheets are included in this repository** — see
[`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md) and the firmware / data policy
in the [README](README.md).
