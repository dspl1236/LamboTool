# VAG SA2 SecurityAccess seed → key

`lambotool/flash/sa2.py` is a clean-room interpreter for the VAG **"SA2"**
SecurityAccess seed → key bytecode — the script carried in a flash container's
`SECURITY-METHOD=SA2` / `FW-SIGNATURE` element. Given that script, the UDS
service-0x27 programming-unlock key for any seed is a pure offline computation:
no per-ECU firmware RE, no hardware.

## Why this exists

On VAG-platform ECUs the 0x27 key is **not** inline arithmetic — it is a tiny
stack-machine bytecode stored as *data* and interpreted by the ECU. So the key
algorithm travels with the unit's own flash container. LamboTool's SecurityAccess
layer already had a pluggable `SeedKeyAlgorithm` hook that returned
`UnknownSeedKey` (it refuses rather than inventing a key); `Sa2Key` fills that hook
for any unit whose container carries an SA2 script.

## The VM

One 32-bit register `R` (loaded with the seed), a carry bit, and a LIFO stack of
loop frames. Immediates are 32-bit big-endian.

| byte | mnem | effect |
|------|------|--------|
| `81` | RSL  | `carry = bit31(R); R = rol32(R,1)` |
| `82` | RSR  | `carry = bit0(R);  R = ror32(R,1)` |
| `93` | ADD  | `R += imm32` (carry = 1 on overflow) |
| `84` | SUB  | `R -= imm32` (carry = 1 on borrow) |
| `87` | EOR  | `R ^= imm32` (carry unchanged) |
| `68` | FOR  | push a loop running the body `n8` times |
| `49` | NEXT | loop back to the matching FOR, or fall through |
| `4A` | BCC  | if `carry == 0` branch forward `off8` (else fall through) |
| `6B` | BRA  | branch forward `off8` unconditionally |
| `4C` | FIN  | no-op; the script runs off its end |

Branches are forward-only, so a script always terminates; `run_sa2` additionally
caps total steps.

## Using it

```bash
# verify the VM against the public reference vectors
lambotool seedkey --self-test

# disassemble a script (this is the public V1 reference script)
lambotool seedkey --sa2 6802814993a55a55aa4a05878105952668058249845aa5aa558703f7806a4c

# compute the key for a seed (script as hex, or @file) -> 0x6A37F02E
lambotool seedkey --sa2 6802814993a55a55aa4a05878105952668058249845aa5aa558703f7806a4c --seed 0x1A1B1C1D

# drive a simulated 0x27 unlock with a real SA2 script (writes stay DISABLED)
lambotool flash sim image.bin --sa2 @unit_sa2.hex
```

Recipe for any VAG-platform unit: unwrap its FRF → read the ODX
`SECURITY-METHOD=SA2` `FW-SIGNATURE` element → feed that hex to `seedkey`.
`Sa2Key` is never registered for an ECU automatically — you supply the script — so
the tool can't fabricate a key for a unit no script was given for.

## Scope and boundary (honest limits)

- **Not the Aventador.** `470909049` is a Marelli MPC5554 PowerPC unit; its
  flashdaten are SGO, not VAG FRF/ODX-with-SA2. There is no SA2 script to feed it,
  and its seed → key is not SA2. It stays `UnknownSeedKey`. Where SA2 *does* apply
  is Lamborghini's VAG-platform modules (Urus/MLB, shared gateways/TCUs) and other
  Bosch/Continental units whose container carries the script.
- **Session auth only.** An SA2 key unlocks the programming session — it **signs
  nothing**. It is not the RSA image signature (`SIG_S`, e=3) and not HSM key
  material. Computing a valid key does not make a modified image loadable.
- **Flashing stays disabled.** This changes nothing about Phase 3: ECU writes are
  not compiled in, no hardware transport ships, and a real write needs explicit
  arming. See [`phase3_flashing.md`](phase3_flashing.md).

## Provenance

Original MIT code, re-derived from the documented SA2 opcode semantics (a factual
algorithm/format) and cross-checked against two **public** SA2 reference vectors
and the clean-room `sa2.py` in the sibling `mg1_sa_tools`. No third-party source
was copied. No target unit's script is committed to this repo.
