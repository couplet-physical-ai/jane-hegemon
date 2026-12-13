# Model card: R5 keep-up, learned MLP on the 3-axis stage (stand-in / internal debug only)

> **STANDIN_3AXIS_STAGE — INTERNAL DEBUG ONLY, RETIRED AS REPORTED/FILMED SURFACE per Dec 3 ruling.**

**Evidence class: STANDIN_3AXIS_STAGE: stand-in / internal debug only (the operator, 04:45Z Dec 3).** This is a stand-in
3-axis stage with a mounted paddle in MuJoCo. It is not the lab arm.
Registry ids: `r5-standin-keepup/learned-keepup-s{0,1,2}`.
<!-- nets:per-net-cards begin (tools/build_nets.py) -->
## Per-net model cards

Each net on this skill has its own card (architecture, exact train command, weights sha256, judge numbers, audit / frames / clean re-run status, handoff metadata):

- [`keepup-s0`](nets/keepup-s0.md): `STANDIN_3AXIS_STAGE`, debug-only
- [`keepup-s1`](nets/keepup-s1.md): `STANDIN_3AXIS_STAGE`, debug-only
- [`keepup-s2`](nets/keepup-s2.md): `STANDIN_3AXIS_STAGE`, debug-only

Registry: [REGISTRY.md](../REGISTRY.md) · pipeline: [PIPELINE.md](../PIPELINE.md)
<!-- nets:per-net-cards end -->

## 1. Purpose and skill
Bounce a table-tennis ball on the paddle again and again, up to a cap of 20 bounces.
- **A legal bounce** is a paddle contact followed by an apex 0.30-0.50 m above the face's rest height, within 0.20 m
  of the zone center.
- **Faults:** out of band or zone, double touch, ball on the table or floor, time. A paddle-table touch fails the
  attempt.
- **Credit:** log(1 + min(L, 20)) / log(21).
- **Tier:** SLOW.

## 2. Embodiment and physics engine
- Stand-in 3-axis stage with a mounted paddle, in the fixed paddle world (paddle-table contact on).
- MuJoCo CPU at 2 kHz, decisions at 50 Hz.
- Ball-paddle impacts use the calibrated event bounce law (G3 open for the paddle).
- World: `dyntrain/keepupenv.py`, dyn `e491474` (keepupenv unchanged since `d2cd614`).

## 3. Architecture and compute
| item | value |
|---|---|
| network | MLP **102 → 256 → 256 → 5**, tanh hidden, linear outputs (tracker history 16) |
| policy parameters | **93,445**. The file holds 185,867 parameters, including the unused value head |
| weights sha256 | s0 `740da8f5a7e1b1c461b69bd53a393a525813db5d389e3479e22f9f8bb55107fd` (the plated policy). s1 `a2925d14…` and s2 `e355d4b5…` (full values in SOURCES.md) |
| checkpoints | `dyn/ckpt/jh-l13-dyn-5/t5/e491474/keepup-s0/policy.pt`, `…/t5/e491474/train/runs/keepup-s{1,2}/policy.pt` |
| training | DAgger from the scripted expert, then ES (`eval.json` dagger / es_iters) |
| per-decision cost | factory bench, numpy float64, 1 thread: p50 25.9-26.2 us, p99 36 us |
| outputs (5) | stage x / y / z offset setpoints and paddle pitch / yaw setpoints |

## 4. Inputs, outputs and action interface
- **Inputs (102):**
  - Tracker history: 16 x (x, y, z, age, delivered).
  - Ball fit and paddle state.
  - Previous action (5).
  - Bounce counters.
  - Layout: `keepupenv.py` obs_dim = H·5 + 22.
- **Outputs:** go to the stage position servos and the attitude servos.

## 5. Audited performance (768 attempts per row; `eval.json` in each run dir)
| seed | learned 0 / 20 ms | scripted expert (privileged) 0 / 20 ms | do-nothing 0 / 20 ms |
|---|---|---|---|
| s0 | **1.000 / 1.000** | 1.000 / 1.000 | 0.109 / 0.110 |
| s1 | **1.000 / 1.000** | 1.000 / 1.000 | 0.116 / 0.109 |
| s2 | **0.991 / 0.993** | 1.000 / 1.000 | 0.116 / 0.112 |

- The do-nothing policy scores above zero because the dropped ball bounces once off the still paddle. Its apex falls
  below the band.
- **Contact audit:**
  - Paddle-table and paddle-floor: 0 touches in every row.
  - Ball at the judged landing: ≤ 1.9 mm.
  - Rim crossings: 0 in the learned and expert rows.
  - Second engine (3-D, 15,360 Hz, 64 impacts): learned s0 direction difference mean 0.08 deg, max 0.37 deg, 100 %
    within 1 deg.
- **Frames:** `scratch/jh-l13-dyn/train5/rec/frames_keepup_s2.png`. Plates are `learned_keepup_*` (MANIFEST
  `## learned_keepup`).

## 6. Known limits and failure modes
- **The slow tier is saturated.** Learned and expert both reach the 20-bounce cap in essentially every attempt. This
  shows the skill, not a learned win over the expert.
- **The MID keep-up tier is not carded here.** Its cross-box re-runs are the subject of training-loop.md 7.12.4.
- **Stand-in stage, not the lab arm.**
- **Failure mode (s2):** 14 of 20 lost balls fell to the table.

## 7. Reproduction
From a clean worktree of dyn `e491474` (MANIFEST `## learned_keepup`):
```
cd <worktree>/train && timeout 3600 python tools/train_keepup.py --seed S --recard <copy of the run dir> --attempts 256
```
This gave s0 1.000 / 1.000, s1 1.000 / 1.000 and s2 0.995 / 0.989, with 0 paddle-table touches.

## Provenance
Card file hashes are in `factory/SOURCES.md`.
