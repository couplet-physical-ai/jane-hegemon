# Model card: R4 paddle to a floor target, learned MLP on the 3-axis stage (stand-in / internal debug only)

> **STANDIN_3AXIS_STAGE — INTERNAL DEBUG ONLY, RETIRED AS REPORTED/FILMED SURFACE per Dec 3 ruling.**

**Evidence class: STANDIN_3AXIS_STAGE: stand-in / internal debug only (the operator, 04:45Z Dec 3).** This is a stand-in
3-axis stage with a mounted paddle in MuJoCo. It is not the lab arm.
Registry ids: `r4-standin-paddle-target/learned-paddle2-slow-s{0,1,2}`, `…/learned-midv3-s{0,1,2}`,
`…/learned-fastv3-s{0,1,2}`.
<!-- nets:per-net-cards begin (tools/build_nets.py) -->
## Per-net model cards

Each net on this skill has its own card (architecture, exact train command, weights sha256, judge numbers, audit / frames / clean re-run status, handoff metadata):

- [`paddle2-slow-s0`](nets/paddle2-slow-s0.md): `STANDIN_3AXIS_STAGE`, debug-only
- [`paddle2-slow-s1`](nets/paddle2-slow-s1.md): `STANDIN_3AXIS_STAGE`, debug-only
- [`paddle2-slow-s2`](nets/paddle2-slow-s2.md): `STANDIN_3AXIS_STAGE`, debug-only
- [`midv3-s0`](nets/midv3-s0.md): `STANDIN_3AXIS_STAGE`, debug-only
- [`midv3-s1`](nets/midv3-s1.md): `STANDIN_3AXIS_STAGE`, debug-only
- [`midv3-s2`](nets/midv3-s2.md): `STANDIN_3AXIS_STAGE`, debug-only
- [`fastv3-s0`](nets/fastv3-s0.md): `STANDIN_3AXIS_STAGE`, debug-only
- [`fastv3-s1`](nets/fastv3-s1.md): `STANDIN_3AXIS_STAGE`, debug-only
- [`fastv3-s2`](nets/fastv3-s2.md): `STANDIN_3AXIS_STAGE`, debug-only

Registry: [REGISTRY.md](../REGISTRY.md) · pipeline: [PIPELINE.md](../PIPELINE.md)
<!-- nets:per-net-cards end -->

## 1. Purpose and skill
One bat of a tossed table-tennis ball onto a goal-conditioned floor target ring. Credit is 1 inside 0.15 m of the
target center, 0.5 inside 0.30 m, and 0 otherwise. A paddle-table touch or a rim crossing scores 0.

| pace | flight to the hit zone | spin |
|---|---|---|
| SLOW (paddle2) | 0.55-0.80 s | 0-20 rad/s |
| MID (paddle3, `midv3`) | 0.35-0.50 s | 0-60 rad/s |
| FAST (paddle3, `fastv3`) | 0.16-0.24 s | 0-150 rad/s |

## 2. Embodiment and physics engine
- Stand-in 3-axis stage with a mounted 75 mm paddle disc. Pitch and yaw are attitude servos (40 ms). The world is
  fixed: paddle-table contact is on, and a touch counts as a failure.
- MuJoCo CPU at 2 kHz, decisions at 50 Hz.
- Ball-paddle impacts use the calibrated **event bounce law** (G3 open for the paddle).

## 3. Architecture and compute
| | paddle2 slow | paddle3 mid / fast |
|---|---|---|
| network | MLP **74 → 256 → 256 → 5**, tanh hidden, linear out (tracker history 10) | MLP **153 → 256 → 256 → 5** (`DYN_PADDLE_HIST=24`, `DYN_PADDLE_ACCFIT=1`: 24-sample history plus a 9-number acceleration fit) |
| policy parameters | 86,277 | 106,501 |
| carded weights (sha256 prefix; full values in SOURCES.md) | `actuator-1/paddle2-slow-s{0,1,2}/policy.pt`: `b653b9ed…` / `0e6985b2…` / `dd2ee894…` | `actuator-1/t5/d238564/train/runs/{mid,fast}v3-s*/warm_start.pt`. Mid: `274566d0…` / `46411731…` / `71a6db30…`. Fast: `d9a3dbad…` / `1d889fc7…` / `3c4ab742…` |
| training | DAgger warm start plus ES (dyn `6fbe9bf` / `8d3c04a`) | DAgger warm starts: 8 rounds for mid, 12 rounds for fast (dyn `d238564`). **The shipped weights are the warm starts.** 20 min of ES lowered every mid seed |
| per-decision cost (factory bench, numpy float64, 1 thread) | p50 24.8-24.9 us, p99 34-35 us | p50 27.7-28.7 us, p99 39-41 us |

**Outputs (5):** stage x / y / z offset setpoints and paddle pitch / yaw setpoints (`dyntrain/paddleenv.py`).

## 4. Inputs, outputs and action interface
- **Inputs:** tracker history (hist x 5), launcher and ball-fit features, paddle state, previous action (5), the target
  ring, and flags. The layout is in `dyntrain/paddleenv.py` obs_dim.
- **Outputs:** go to the stage position servos and the attitude servos.

## 5. Audited performance (1,280 attempts per cell, every attempt counted)
| tier, seed | learned 0 / 20 ms | privileged scripted expert | do-nothing | source |
|---|---|---|---|---|
| slow s0 | 0.966 / 0.956 | 0.983 / 0.983 | 0.000 | `paddle2-slow-s0/eval.json` |
| slow s1 | 0.977 / 0.974 | 0.986 / 0.982 | 0.000 | `paddle2-slow-s1/eval.json` |
| slow s2 | 0.974 / 0.981 | 0.984 / 0.983 | 0.000 | `paddle2-slow-s2/eval.json` |
| mid s0 / s1 / s2 | 0.851 / 0.800, 0.911 / 0.887, **0.973 / 0.954** | 0.974-0.979 | 0.000-0.0004 (paddle2 mid world) | `midv3-s*/recard_warm_start_off0_1280.json` |
| fast s0 / s1 / s2 | 0.767 / 0.774, 0.831 / 0.791, **0.878 / 0.820** | 0.998-1.000 | 0.000 (fast world audit, BOARD.md 08:32Z) | `fastv3-s*/recard_warm_start_off0_1280.json` |

The mid and fast expert figures are from MANIFEST `## learned_paddle3` and training-loop.md 7.11.2. Those cards were
ruled reportable by Hegemon at 10:52Z Dec 2.
- **Contact audit:** paddle-table and paddle-floor 0 attempts over 1 mm on every mid and fast row. The ball at the
  judged landing is ≤ 2.3 mm (one judge step). Rim crossings were 0 of 1,280. On slow s0, the table was touched in
  3.1 % / 4.3 % of attempts, all counted as failures.
- **Second engine (3-D native MuJoCo contact at 15,360 Hz):**
  - Mid: 78-94 % of impacts within 1 deg.
  - **Fast: only 44-50 % within 1 deg (max 3.2 deg).** The fast card is the event law's physics.
- **Frames:**
  - `scratch/jh-l13-dyn/train4/rec/frames_slow_success.png` and `frames_mid_failures.png`.
  - `scratch/jh-l13-dyn/train5/rec/frames_midv3_s1.png` and `frames_fastv3_s2.png`.
  - Plated sets were checked frame by frame (MANIFEST `## learned_paddle2`, `## learned_paddle3`).

## 6. Known limits and failure modes
- **Stand-in stage, not the lab arm.**
- **The slow tier is easy:** the learned policy roughly equals the expert. It is a skill demonstration, not a learned
  win.
- **Mid and fast are below the privileged expert.** Fast is well below it (0.77-0.88 against 0.998-1.000). The learner
  beats the spin-blind expert at fast pace (0.711), so it reads some spin from the trajectory.
- **The superseded `learned_paddle` set is void.** Its world had no paddle-table contact, so the paddle passed through
  the table. The old weights score 0.000-0.021 in the fixed world.
- **Failure modes:** landing in the outer ring, misses, and (slow s0) table touches.

## 7. Reproduction
From a clean worktree of dyn `5ae909b` (MANIFEST `## learned_paddle3`):
```
cd <worktree>/train && DYN_PADDLE_PACE=mid DYN_PADDLE_HIST=24 DYN_PADDLE_ACCFIT=1 timeout 3600 python tools/train_paddle.py \
  --seed S --attempts 1280 --recard <copy of runs/midv3-sS> --weights warm_start.pt
```
For the fast tier, use `DYN_PADDLE_PACE=fast` on `runs/fastv3-sS`. Both reproduce the cards exactly. For the slow
tier, see training-loop.md 7.10.5b.

## Provenance
Card file hashes are in `factory/SOURCES.md`.
