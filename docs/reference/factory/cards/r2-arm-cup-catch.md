# Model card: R2 cup catch on the lab arm (compiled reflex and learned MLPs, MuJoCo)

**Evidence class: LAB_ARM_MUJOCO.** This is the lab arm in MuJoCo, the second engine. **There is no PhysX card for
any cup-catch implementation.** Ball-in-cup is judged by MuJoCo (decision P-1), and the cup pair was "not possible in
PhysX yet" (BOARD.md 13:46Z Dec 2).
Registry ids: `r2-arm-cup-catch/rust-cupcatch@0.5`, `…/learned-r2arm2-catch-s0`, `…/learned-r2arm-catch-s1`,
`…/learned-r2arm-catch-s2`, `…/learned-r2a17-s{0,1,2}`.
<!-- nets:per-net-cards begin (tools/build_nets.py) -->
## Per-net model cards

Each net on this skill has its own card (architecture, exact train command, weights sha256, judge numbers, audit / frames / clean re-run status, handoff metadata):

- [`rust-cupcatch-0.5`](nets/rust-cupcatch-0.5.md): `LAB_ARM_MUJOCO`, accepted
- [`r2arm2-catch-s0`](nets/r2arm2-catch-s0.md): `LAB_ARM_MUJOCO`, preliminary
- [`r2arm-catch-s1`](nets/r2arm-catch-s1.md): `LAB_ARM_MUJOCO`, preliminary
- [`r2arm-catch-s2`](nets/r2arm-catch-s2.md): `LAB_ARM_MUJOCO`, preliminary
- [`r2a17-s0`](nets/r2a17-s0.md): `LAB_ARM_MUJOCO`, preliminary
- [`r2a17-s1`](nets/r2a17-s1.md): `LAB_ARM_MUJOCO`, preliminary
- [`r2a17-s2`](nets/r2a17-s2.md): `LAB_ARM_MUJOCO`, preliminary

Registry: [REGISTRY.md](../REGISTRY.md) · pipeline: [PIPELINE.md](../PIPELINE.md)
<!-- nets:per-net-cards end -->

## 1. Purpose and skill
A ball is tossed toward the arm, which holds a cup. The arm moves the cup under the ball, gives way on impact, and
keeps the ball in the cup until it is still for 1 s.
- **Compiled `rust:cupcatch@0.5`.** Two toss classes: lob and hard. It searches incrementally for a catch point,
  checks the torque of every plan, commands for time t + L (latency-aware), and keeps every pose inside the joint
  reference ranges (3 deg margin, J4 ≤ 92 deg).
- **Learned MLPs.** They catch the trainer's R2 foam ball with the trainer's R2 cup mounted on a 90 deg hand bracket.

## 2. Embodiment and physics engine
| | compiled `rust:cupcatch@0.5` | learned `r2arm*` / `r2a17*` |
|---|---|---|
| arm | lab 6-joint arm MJCF (demo scene `jldyn/demo_a6c8c0e`), self-collision on | lab 6-joint arm MJCF (`dyntrain/armr2env.py`), Amendment 17 self-collision world |
| tool | the demo cup | the trainer's R2 cup on a 90 deg bracket at the hand |
| engine | MuJoCo CPU, physics 4.8 kHz, ticks 480 Hz (budget 1,042 us), deadline mode | MuJoCo CPU 2 kHz, decisions 50 Hz |
| tracker | nominal 200 Hz / 20 ms / 2 mm | the same |

## 3. Architecture and compute
**Compiled.**
- Rust, dyn-reflex `3231bb0`, crate `jl-dyn-reflexes`, object `scratch/jh-l13-dyn/reflex3/lib/jldyn_rs.abi3.so`
  (sha256 in `factory/SOURCES.md`).
- Tick p50 / p99 at 10 ms latency: lob 6.4 / 127 us, hard 9.6 / 123 us (card `tick_us`).

**Learned.**
| run | net | policy params | weights sha256 | training |
|---|---|---|---|---|
| `r2arm2-catch-s0` | 137 → 256 → 256 → 3, tanh hidden, linear out | 101,891 | `31555c869c2cf9c533afc9ae4db1a25e077a5105b4e38468730672ad28700256` | warm start = runs/r2arm-catch-s0, then 40 min ES |
| `r2arm-catch-s1` | same | 101,891 | `9f9722983b1978806f975ef12099b6bd6226eda5ea29171fafbbe2c8bcc3d82d` | 3 DAgger rounds plus 12 min ES |
| `r2arm-catch-s2` | same | 101,891 | `926b087cfd36aa8c5e1653f1bd04d64ed647b7bfab14802b3ff7bab99617553d` | 3 DAgger rounds plus 12 min ES |
| `r2a17-s0/1/2` | same | 101,891 | `c9f33f50…` / `1c79b0a8…` / `096bd835…` | retrained in the self-collision world (dyn `4e1a457`) |

- Checkpoints are in `dyn/ckpt/jh-l13-dyn-5/r2arm*-catch-s*/policy.pt` and
  `dyn/ckpt/actuator-1/t5/4e1a457/train/runs/r2a17-s*/policy.pt`.
- Factory bench (numpy float64, 1 thread): p50 about 27.6 us, p99 40-88 us.

## 4. Inputs, outputs and action interface
**Compiled.** ABI v1, obs[136] → cmd[20] per tick (see the R1 PhysX card).

**Learned.**
- **Inputs (137):**
  - Tracker history: 24 x (x, y, z, age, delivered).
  - Cup position (3) and velocity (3).
  - Previous action (3) and one scalar.
  - A least-squares ball estimate (7).
- **Outputs (3):** the cup target offset from home in x / y / z, low-passed.
- **Action interface:** Levenberg-Marquardt IK (cup axis vertical) to ramped joint targets for the recorded position
  servos.

## 5. Audited performance
**Compiled `rust:cupcatch@0.5`.**
- Seeds 0-99, every attempt counted, deadline mode. Source: `scratch/jh-l13-dyn/reflex3/cards/*_r3_*.json` and
  `research/L13/dynamics/reflexes.md` 0a. Accepted by Hegemon 12:03Z Dec 2.

| toss | 0 ms | 10 ms | 20 ms | held-out 1000-1099 (10 ms) | in range | strikes / self | over a torque ceiling (reported) | missed ticks |
|---|---|---|---|---|---|---|---|---|
| lob | **79 / 100** | **75 / 100** | **71 / 100** | 76 / 100 | 100 % | 0 / 0 | 0 | ≤ 0.09 % |
| hard | 16 / 100 | 15 / 100 | 16 / 100 | 17 / 100 | 100 % | 0 / 0 | 3-6 (all failed attempts) | ≤ 0.09 % |

- **Contact audit** (`dyn/audit/contact_audit.py` @ `33235c0`, 45 body pairs, every physics step):
  - No no-contact arm pair crossed > 1 mm, except the excluded finger-finger hull pair (by ruling).
  - Arm links, hand or cup against the table: 0 attempts within 1 mm.
  - The sustained 50 ms ball force stayed ≤ 26.5 N (judged at 69 N).
- **Frames:** `scratch/jh-l13-dyn/reflex3/frames/lob_lat10_r3.png` and `hard_lat10_r3.png` (looked at by
  jh-l13-dyn-reflex3).

**Learned, on the lab arm.** Every row is MuJoCo; credit = share of attempts caught.

| run | card | learned 0 / 20 ms | scripted expert 0 / 20 ms | do-nothing 0 / 20 ms |
|---|---|---|---|---|
| `r2arm2-catch-s0` | Amendment 17 re-card, 640 attempts (`actuator-1/a17-r2arm2-catch-s0/eval_a17.json`) | 0.233 / 0.234 | 0.159 / 0.178 | 0.008 / 0.005 |
| `r2arm-catch-s1` | same (`a17-r2arm-catch-s1/eval_a17.json`) | 0.298 / 0.256 | 0.175 / 0.177 | 0.000 / 0.003 |
| `r2arm-catch-s2` | same (`a17-r2arm-catch-s2/eval_a17.json`) | 0.302 / 0.267 | 0.189 / 0.152 | 0.006 / 0.005 |
| `r2a17-s0` | retrained, 768 attempts (`eval_latency.json`) | 0.234 / 0.227 | 0.202 / 0.163 | 0.005 / 0.007 |
| `r2a17-s1` | same | 0.289 / 0.259 | 0.191 / 0.188 | 0.005 / 0.003 |
| `r2a17-s2` | same | 0.228 / 0.241 | 0.184 / 0.158 | 0.005 / 0.003 |

- **Contact audit** (BOARD.md 07:19Z and 07:39Z Dec 2; `actuator-1/audit-r2arm2-catch-s0/audit_trained.json`, 128
  attempts): cup-table, cup-floor and arm-table / floor distances were all 0.0 mm. Arm self contact was 0. The verdict
  was "R2 recorded arm STANDS".
- **Joint-range re-judge** (BOARD.md 10:23Z Dec 2): no joint ever reached its range on any R2 arm row.
- **Frames:** `dyn/ckpt/actuator-1/audit-r2arm2-catch-s0/frames_trained.png` (s0 only).

## 6. Known limits and failure modes
- **No PhysX card** for any cup catch.
- **The compiled hard toss is weak** (15-17 / 100). The limit is the torque check from arm-clear poses, not the joint
  range: the ball is never inside the cup in 73-76 of 100 attempts (reflexes.md 0a, reading 3).
- **The learned arm catch is weak (credit 0.23-0.30).** It beats the scripted expert only because that expert is weak
  on this arm (0.15-0.20; the stock servos track the cup target 20-50 mm late). It is not a usable catch.
- **The shipped `r2arm*` weights were trained under the old excludes.** They were re-carded, not retrained, in the
  self-collision world. The `r2a17` retrains score in the same range.
- **Torque at 20 ms.** `r2arm-catch-s1` at 20 ms ran joint 3 at about 28-31 N m on every attempt, over the 28 N m
  reference ceiling. This is reported and not enforced (BOARD.md 07:19Z).

## 7. Reproduction
**Compiled** (reflexes.md 0a), from a clean worktree of dyn `3231bb0`:
```
RECARD_OUT=<dir> JLDYN_SO=<wt-repro>/runtime/lib/jldyn_rs.abi3.so timeout 3600 python tools/recard.py --task lob --ver r3 --lat 0.01 --first 0 --n 100 --procs 3
```
The clean re-run reproduced lob 74 (card 75, one seed differs) and hard 14 (card 15).

**Learned:** `tools/eval_policy.py <run> --backend arm` with the R2 arm switches, as in training-loop.md 7.10.2b /
7.11.3.

## Provenance
- Every card file, its sha256 and md5: `factory/REGISTRY.json` → entries `r2-arm-cup-catch/*` → `cards`.
- Full hash list: `factory/SOURCES.md`.
