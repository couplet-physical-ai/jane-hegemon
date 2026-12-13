# Model card: R2 cup catch, learned MLP on the 3-axis stage (stand-in / internal debug only)

> **STANDIN_3AXIS_STAGE — INTERNAL DEBUG ONLY, RETIRED AS REPORTED/FILMED SURFACE per Dec 3 ruling.**

**Evidence class: STANDIN_3AXIS_STAGE: stand-in / internal debug only (the operator, 04:45Z Dec 3).** This is the
trainer's stand-in 3-axis stage carrying a cup, in MuJoCo. It is **not the lab's 6-joint arm** (for that, see
`r2-arm-cup-catch.md`).
Registry ids: `r2-standin-cup-catch/learned-r2cpu-catch-s{0,1,2}`. The plates are `learned_cup_*` (`py:learned-r2cup@1`
= `r2cpu-catch-s0`).
<!-- nets:per-net-cards begin (tools/build_nets.py) -->
## Per-net model cards

Each net on this skill has its own card (architecture, exact train command, weights sha256, judge numbers, audit / frames / clean re-run status, handoff metadata):

- [`r2cpu-catch-s0`](nets/r2cpu-catch-s0.md): `STANDIN_3AXIS_STAGE`, debug-only
- [`r2cpu-catch-s1`](nets/r2cpu-catch-s1.md): `STANDIN_3AXIS_STAGE`, debug-only
- [`r2cpu-catch-s2`](nets/r2cpu-catch-s2.md): `STANDIN_3AXIS_STAGE`, debug-only

Registry: [REGISTRY.md](../REGISTRY.md) · pipeline: [PIPELINE.md](../PIPELINE.md)
<!-- nets:per-net-cards end -->

## 1. Purpose and skill
A foam ball is tossed from about 2 m. The stage moves the cup under it, and the ball must stay in the cup until it is
still for 1 s.

## 2. Embodiment and physics engine
- Three slide joints (0.25 kg per carriage, gravity-compensated), position servos kp 400 N/m, kv 40 N s/m.
- MuJoCo CPU at 2 kHz in training and on the CPU cards.
- On the per-tick runtime: 4.8 kHz physics, 480 Hz ticks in deadline mode, 50 Hz decisions.
- Contact values are unverified working values.
- No recorded motor torque ceiling applies to a stand-in stage. Peak stage forces are reported for scale only.

## 3. Architecture and compute
| item | value |
|---|---|
| network | MLP **137 → 256 → 256 → 3**, tanh hidden, linear outputs |
| policy parameters | **101,891** |
| weights sha256 | s0 `7f22ccf643768a7a040ffbe7d9acb49082d0b9f28dce1f3e5338b14d1cb5f5f9`. s1 `2324ed2f…` and s2 `7334c486…` (full values in SOURCES.md) |
| checkpoints | `dyn/ckpt/jh-l13-dyn-1/r2cpu-catch-s0/policy.pt` (also `dyn/train/runs/r2cpu-catch-s0/`), `dyn/ckpt/jh-l13-dyn-5/r2cpu-catch-s1/`, `dyn/ckpt/jh-l13-dyn-1/r2cpu-catch-s2/` |
| training | DAgger from the scripted expert (4 rounds of about 102k states), then ES (6 min, 256 envs), with action latency drawn U[0, 20] ms (training-loop.md 7.9.2) |
| in-loop cost | runtime, 480 Hz deadline mode, 141,770 ticks per batch: whole tick p50 2.9-3.1 us, p99 159.6-166.7 us (decision ticks: MLP plus observation), budget 1,041.7 us. In the policy the MLP runs as NumPy |
| factory bench | numpy float64, 1 thread: p50 27.6 us, p99 39-43 us |

## 4. Inputs, outputs and action interface
- **Inputs (137):**
  - Delivered tracker samples only: a history of 24 x (x, y, z, age, delivered) and a least-squares ball estimate (7).
  - Stage state.
  - Previous action (3).
  - The policy never sees the world's true ball state.
- **Outputs (3):** the cup target offset from home, low-passed.
- **Timing:** it decides at the first tick at or after each 20 ms mark and re-sends the command every tick.

## 5. Audited performance
**Per-tick runtime, seeds 0-99, deadline mode 480 Hz, nominal tracker**
(`dyn/train/runs/r2cpu-catch-s0/runtime_{trained,expert}_480hz_deadline_lat{0,10,20}.json`):

| action latency | learned (s0) | scripted expert (privileged), same path | missed ticks (learned) |
|---|---|---|---|
| 0 ms | **84 / 100** | 63 / 100 | 32 / 141,770 |
| 10 ms | **81 / 100** | 64 / 100 | 43 / 141,770 |
| 20 ms | **77 / 100** | 64 / 100 | 32 / 141,770 |

**CPU cards, 1,280 attempts** (`eval_latency.json`):

| seed | learned 0 / 20 ms | expert 0 / 20 ms | do-nothing |
|---|---|---|---|
| s0 | 0.847 / 0.825 | 0.638 / 0.652 | ≤ 0.006 |
| s1 | 0.781 / 0.756 | 0.634 / 0.655 | ≤ 0.008 |
| s2 | 0.647 / 0.645 | 0.684 / 0.652 | ≤ 0.007 |

- **s2 is below the expert.** Only s0 and s1 beat it.
- **Seed-for-seed batch** (MANIFEST `## learned_cup`): both catch 54, learned only 27, expert only 10, neither 9
  (sign test p = 0.008).
- **Contact audit:** "stand-in R2 cup 84 / 81 / 77 STANDS" (BOARD.md 07:39Z Dec 2, contact-audit.md). The cup never
  came within 191 mm of the table.
- **Frames:** the plated successes and failures were checked by eye (MANIFEST `## learned_cup`, v2 update 06:59Z).

## 6. Known limits and failure modes
- **Stand-in stage, not the lab arm.** The second engine (MuJoCo), not PhysX.
- **Slow foam ball:** release 3-4.8 m/s, flight 0.6-0.9 s.
- **Contact values are uncalibrated.**
- **One plated seed** (s0, the best of 3). s2 trails the expert.
- **Failures in the 10 ms batch** (19): 10 rim (the ball meets the rim or outer wall), 8 bounce-out, and 1 not yet
  still at the end.
- **Missed ticks** (≤ 0.037 %) are host stalls on the loaded workstation (longest tick 46-55 ms), not the MLP.

## 7. Reproduction
```
cd dyn/train && timeout 3600 python export/r2_runtime.py runs/r2cpu-catch-s0 --n 100 --tick_hz 480 --mode deadline --latency 0.01
```
This is from training-loop.md 7.9.x and gives 81 / 100 (card 81).

## Provenance
Card file hashes are in `factory/SOURCES.md`.
