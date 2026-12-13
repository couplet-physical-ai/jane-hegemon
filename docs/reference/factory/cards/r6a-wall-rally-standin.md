# Model card: R6a wall rally, learned MLP on the 3-axis stage (stand-in / internal debug only)

> **STANDIN_3AXIS_STAGE — INTERNAL DEBUG ONLY, RETIRED AS REPORTED/FILMED SURFACE per Dec 3 ruling.**

**Evidence class: STANDIN_3AXIS_STAGE: stand-in / internal debug only (the operator, 04:45Z Dec 3).** This is a stand-in
3-axis Cartesian stage with a mounted paddle in MuJoCo. It is **not the lab arm**, and nothing on this card is a
lab-arm claim.
Registry ids: `r6a-standin-wall-rally/learned-wallta-s{0,1,2}` (slow tier, stage travel respected) and
`…/learned-wallbadw-s{0,1,2}` (RECOVER tier).
<!-- nets:per-net-cards begin (tools/build_nets.py) -->
## Per-net model cards

Each net on this skill has its own card (architecture, exact train command, weights sha256, judge numbers, audit / frames / clean re-run status, handoff metadata):

- [`wallta-s0`](nets/wallta-s0.md): `STANDIN_3AXIS_STAGE`, debug-only
- [`wallta-s1`](nets/wallta-s1.md): `STANDIN_3AXIS_STAGE`, debug-only
- [`wallta-s2`](nets/wallta-s2.md): `STANDIN_3AXIS_STAGE`, debug-only
- [`wallbadw-s0`](nets/wallbadw-s0.md): `STANDIN_3AXIS_STAGE`, debug-only
- [`wallbadw-s1`](nets/wallbadw-s1.md): `STANDIN_3AXIS_STAGE`, debug-only
- [`wallbadw-s2`](nets/wallbadw-s2.md): `STANDIN_3AXIS_STAGE`, debug-only

Registry: [REGISTRY.md](../REGISTRY.md) · pipeline: [PIPELINE.md](../PIPELINE.md)
<!-- nets:per-net-cards end -->

## 1. Purpose and skill
The paddle returns a table-tennis ball against a wall, again and again, up to a cap of N = 20 legal returns. A
return is legal if the ball meets the wall inside the painted area.
- Credit is c = log(1 + min(L, 20)) / log(21), where L is the number of legal returns.
- **wallta:** slow tier. The stage carriage must stay inside its drawn travel box, and the controls layer keeps every
  commanded offset 2 cm inside it (`DYN_WALL_TRAVEL_ACT=0.02`).
- **wallbadw (RECOVER):** every third wall rebound is perturbed at the bounce (speed x0.75-1.25, ±12 deg, plus 0-60
  rad/s of spin). Its DAgger fit weights the states after a perturbed rebound 4x (`--bad_w 4`).

## 2. Embodiment and physics engine
- A stand-in 3-axis stage (x / y / z carriages) with a mounted 75 mm paddle disc. Pitch and yaw are attitude servos
  (first order, 40 ms).
- MuJoCo CPU at 2 kHz, decisions at 50 Hz.
- Ball-paddle impacts use the calibrated **event bounce law**, a rule rather than a contact simulation (G3 open for
  the paddle).
- The ball-wall bounce uses **working coefficients** with no wall calibration (G-WALL open).
- The tracker is a noise model: 24 samples of delayed, noisy positions. No cameras.

## 3. Architecture and compute
| item | wallta-s0 / s1 / s2 | wallbadw-s0 / s1 / s2 |
|---|---|---|
| network | MLP **143 → 256 → 256 → 5**, tanh hidden, linear outputs | MLP 148 → 256 → 256 → 5 (5 extra variation inputs) |
| policy parameters | **103,941** (36,864 + 65,792 + 1,285); 103,424 multiply-adds per tick | 105,221 |
| file parameters | 206,859 (plus the value head 102,913, unused, and log_std 5) | 209,419 |
| weights sha256 | `679ff83a9b7a54ffd42ebae3f338f236cc0871d5016ead465c17c5c3eac7311b`<br>`435b3e7465811e4ef31a578e996c65895a668ad1d87e40dc547f855126112bd1`<br>`dafffc83b641acf7f218af3a72ae476d94c858d9a4feec7c37cec6a72e5003f3` | `be5467146e1fd6ebaad68782880c2aa923f16897214b4deb36b3137295cdf141`<br>`4cef1f200274dacd227b14250fdba4ce3cae85242a08f0f1e186a1f0075a4689`<br>`1eb9dd94d663faa025e5dce380321a13fe8cfb1e9be12ccb0c2dd2b7185b9afb` |
| checkpoints | `dyn/ckpt/jh-l13-dyn-5/t7/6ee4709/train/runs/wallta-s0/policy.pt`, `dyn/ckpt/actuator-1/t7/6ee4709/train/runs/wallta-s{1,2}/policy.pt` | `dyn/ckpt/actuator-1/t9/cards/wallbadw-s{0,1,2}/policy.pt` |
| training | dyn `6ee4709`: DAgger 7 rounds (0-6) from the hand-written expert, 409,600 samples per round (2,867,200 in all), Huber 1.0, Adam 1e-3, about 30 min on one box. ES was off | dyn `503e1e1`: DAgger 8 rounds with `--bad_w 4` |
| per-decision cost | **in-loop (wallta-s0, 825 real ticks, PyTorch CPU, aarch64 workstation, 1 thread): normalization plus forward pass median 70.2 us, p99 85.9 us** (MANIFEST `## net`). Factory bench, numpy float64: p50 27.6 us, p99 38-40 us | factory bench, numpy float64: p50 27.6-27.7 us, p99 37-40 us |

## 4. Inputs, outputs and action interface
- **Inputs (143)** (MANIFEST `## net` STATS):
  - Tracker history: 24 x (x, y, z relative to the paddle's rest center, 10 x age, delivered flag).
  - A gravity least-squares fit of the ball's position (3) and velocity (3), and the fit's sample count (1).
  - Paddle center (3), paddle velocity (3) and tilt (2).
  - Previous action (5).
  - Wall distance offset (1), heading-to-wall flag (1), and legal returns so far / 20 (1).
- **Outputs (5):**
  - Stage x / y / z offset setpoints (x 0.35 m).
  - Pitch and yaw setpoints (x 0.9 rad).
- **Controls layer:** clips the stage setpoint 2 cm inside the travel box. Nothing is bounded in the model or the
  simulator.

## 5. Audited performance
**wallta, exact mode, 384 attempts per row:**

| seed | learned 0 / 20 ms | hand-written expert, same interface, exact mode, 0 / 20 ms | margin 0 / 20 ms | carriage inside the travel box | rally median / p10 (0 ms) |
|---|---|---|---|---|---|
| s0 | **0.948 / 0.837** | 0.841 / 0.795 | +0.11 / +0.04 | 384 / 384 | 20 / 17 |
| s1 | **0.917 / 0.857** | 0.856 / 0.780 | +0.06 / +0.08 | 384 / 384 | 20 / 8 |
| s2 | **0.929 / 0.815** | 0.884 / 0.767 | +0.04 / +0.05 | 384 / 384 | 20 / 20 |

- **Sources.**
  - Learned: `wallta-s*/recard_exact_384.json` (md5 `9a86a877` / `9a826a77` / `e0f25042`).
  - Expert: `dyn/ckpt/actuator-1/t8/exp/wallta-s*/recard_exact_ex_384.json` (md5 `d387b35c` / `b3d740a6` /
    `3f94adf9`).
  - Do-nothing: 0.000.
  - Accepted by Hegemon at 14:49Z and 16:16Z Dec 2. The expert figures are exact mode (`DYN_EXPERT_EXACT=1`),
    corrected 18:56Z. The older box-dependent expert figure of 0.868 is superseded.
- **Contact audit** (every attempt to its end): paddle-table, paddle-floor and paddle-wall touches 0 on every row.
  Paddle hits outside the travel box: 0 of about 8,400-8,500 per row. Rim crossings: 2-3 at 0 ms, all counted as
  faults.
- **Second engine** (3-D, s0): paddle 0.19 deg mean, 100 % within 1 deg; wall 98 % within 1 deg.
- **Frames:**
  - `scratch/jh-l13-dyn/train7/rec/frames_wallta_s0.png`.
  - Plates: `/data/jane-film/dynamics/plates/learned_wallta_*`, seed s0 only. Every 500 Hz frame was checked, and the
    carriage never leaves the box.
  - Network plates: `net_*` (MANIFEST `## net`).

**wallbadw (RECOVER), exact mode, 384 attempts:**

| seed | learned 0 / 20 ms | exact expert 0 / 20 ms | margin |
|---|---|---|---|
| s0 | 0.780 / 0.659 | 0.723 / 0.642 | +0.057 / +0.018 |
| s1 | 0.719 / 0.607 | 0.745 / 0.683 | −0.026 / −0.076 |
| s2 | 0.784 / 0.738 | 0.754 / 0.675 | +0.030 / +0.063 |

- **Level on the mean and seed-dependent. This is not a learned win** (training-loop.md 7.15.2).
- Carriage inside the box: 384 / 384. Paddle-table, paddle-floor and paddle-wall touches: 0.
- Frames: `scratch/jh-l13-dyn/train9/rec/frames_wallbadw_s{0,1,2}.png`.

## 6. Known limits and failure modes
- **It is a stand-in stage, not the lab arm.** The slow tier is far below real table-tennis pace: serve 3.6-4.5 m/s,
  4.5-4.9 m/s into the paddle.
- **The wall bounce is uncalibrated.** A wall 0.05 bouncier moves two of the earlier seeds by more than 0.05.
- **Latency.** At 20 ms the rally p10 drops to 2 returns on every seed.
- **Failure modes:**
  - Short returns: the ball lands on the table or floor, including balls through the table's end face, which has no
    side geometry.
  - Returns above the legal area.
  - Rim crossings.
- **Gaps under about 0.03 are not to be read.** The expert's own numerics move it by up to 0.023.
- **The MID tier is saturated** (learned is about equal to the expert at about 1.0). The REAL-pace row is
  preliminary.

## 7. Reproduction
**wallta**, from a clean worktree of dyn `6ee4709` (MANIFEST `## learned_wallta`):
```
cd <worktree>/train && DYN_POLICY_EXACT=1 DYN_WALL_TRAVEL_ACT=0.02 timeout 3600 python tools/train_wall.py --seed 0 \
  --recard <copy of runs/wallta-s0> --attempts 384 --eval_n 128 --labels trained
```
The result was byte-identical to the card (md5 `9a86a877`).

**wallbadw** (dyn `503e1e1`):
```
env DYN_EXPERT_EXACT=1 DYN_POLICY_EXACT=1 DYN_WALL_PACE=slowbad DYN_WALL_TRAVEL_ACT=0.02 timeout 3600 python tools/train_wall.py --seed S --recard <copy of the card dir> --all_lat --attempts 384 --eval_n 128 --labels trained
```

## Provenance
- Card file hashes: `factory/SOURCES.md`.
- Plates and network stats: `/data/jane-film/dynamics/plates/MANIFEST.md`, sections `learned_wallta` and `net`.
