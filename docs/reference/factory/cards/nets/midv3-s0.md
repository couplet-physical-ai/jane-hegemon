# Model card: `midv3-s0`

midv3-s0 (paddle3, MID pace; carded weights = warm_start.pt)

> **STANDIN_3AXIS_STAGE — INTERNAL DEBUG ONLY, RETIRED AS REPORTED/FILMED SURFACE per Dec 3 ruling.** stand-in / internal debug only (the operator ruling 04:45Z Dec 3) Never quote, caption or film this net as the lab arm.

**Evidence class: `STANDIN_3AXIS_STAGE`.** A stand-in 3-axis Cartesian stage in MuJoCo. Not the lab arm; never a lab-arm claim.

Registry id `r4-standin-paddle-target/learned-midv3-s0` · skill `r4-standin-paddle-target` · row class `learned_net` · claim status **debug-only** · registry status `carded_standin` · eligible no · debug only yes · in Jane's library no

Skill overview: [cards/r4-paddle-target-standin.md](../r4-paddle-target-standin.md) · registry: [REGISTRY.md](../../REGISTRY.md) · pipeline: [PIPELINE.md](../../PIPELINE.md)

## 1. Skill and evidence class
- **Skill:** `r4-standin-paddle-target`. One bat of a tossed table-tennis ball onto a goal-conditioned floor target ring (credit 1 inside 0.15 m, 0.5 inside 0.30 m).
- **Evidence class:** `STANDIN_3AXIS_STAGE`. A stand-in 3-axis Cartesian stage in MuJoCo. Not the lab arm; never a lab-arm claim.
- **Claim status:** debug-only. stand-in 3-axis stage; internal debug only, retired as a reported / filmed surface (the operator ruling 04:45Z Dec 3)
- **Why not eligible:** stand-in embodiment; development benchmark only

## 2. Engine, embodiment and stage
- **Engine:** `mujoco` (mujoco), physics 2,000 Hz; decision rate 50 Hz.
- **Embodiment:** `standin-3axis-paddle`: stand-in 3-axis stage + mounted 75 mm paddle.
- **Stage / world:** stand-in 3-axis stage + mounted paddle, fixed world; MID pace (flight 0.35-0.50 s, spin 0-60 rad/s); event bounce law (G3 open); DYN_PADDLE_HIST=24 DYN_PADDLE_ACCFIT=1

## 3. Architecture and exact parameter count
- **Architecture:** MLP 153 -> 256 -> 256 -> 5, fully connected (dyntrain/ppo.py ActorCritic pi head)
- **Policy parameters (exact):** **106,501** = (153 x 256 + 256) + (256 x 256 + 256) + (256 x 5 + 5) = 39,424 + 65,792 + 1,285
- **File parameters:** 211,979 (includes the value head 105,473, unused at run time, and log_std)
- **Activations:** tanh hidden, linear output; weights float32; observation normalizer: running mean/var (153-dim, float64), std floor 0.01, clip +-10

## 4. Inputs, outputs and action interface
- **Inputs:** 153 = 24-sample tracker history x 5 + a 9-number free-acceleration LS fit + paddle state + previous action 5 + target ring + flags
- **Outputs:** 5 = stage x / y / z + pitch / yaw setpoints
- **Action interface (controls layer):** stage x / y / z offset setpoints and paddle pitch / yaw setpoints to the stage position servos and the attitude servos (first order, 40 ms); any travel clip lives in the controls layer, never in the model or the simulator (D103)

## 5. Teacher
privileged scripted expert (reads the launcher / true ball state that the student never sees); the student observes only the noisy, delayed nominal tracker and its own state (DAgger labels at the student's visited states) Teacher: the scripted paddle-to-target expert (0.974-0.979 at mid).

## 6. Recipe and exact train command
- **Algorithm:** BC + DAgger 8 rounds from the privileged scripted expert; 20 min ES was run and LOWERED every seed, so the shipped weights are the DAgger warm start (warm_start.pt)
- **Code commit:** dyn d238564
- **Command provenance:** RECONSTRUCTED: no manifest.json in the run dir; env switches and round count from training-loop.md 7.11.2, other flags at train_paddle.py defaults (not verified against the run)
- **Doc:** /data/jane-hegemon/research/L13/dynamics/training-loop.md 7.11.2

```
cd <git worktree of dyn d238564>/train && DYN_PADDLE_PACE=mid DYN_PADDLE_HIST=24 DYN_PADDLE_ACCFIT=1 timeout 7200 python tools/train_paddle.py --seed 0 --rounds 8 --name midv3-s0
```

## 7. Data, samples and wall clock
- **Labelled teacher states (DAgger, cumulative):** not recorded on disk. Source: not recorded in the run dir; by recipe 8 rounds x 102,400 = 819,200 (not counted from the run)
- **Recorded training wall clock:** not recorded on disk. Source: not recorded in the run dir

## 8. Checkpoint and weights sha256
- **Path:** `/data/jane-hegemon/dyn/ckpt/actuator-1/t5/d238564/train/runs/midv3-s0/warm_start.pt`
- **sha256:** `274566d0b130608b541446333f111e78fca1969e0a366645fffe2b3043da63f1` (856,629 bytes)

## 9. Judge card numbers
Learned 0 ms / 20 ms: **0.8512 / 0.8004**; teacher: privileged scripted expert 0.974-0.979 (MANIFEST.md ## learned_paddle3, training-loop.md 7.11.2).

**recard_1280**: `/data/jane-hegemon/dyn/ckpt/actuator-1/t5/d238564/train/runs/midv3-s0/recard_warm_start_off0_1280.json` (sha256 `8d724e9bf7a372062ef3af008958af0d1169888981795c49eebcad9a5a6c012f`)

| quantity | value |
|---|---|
| 0ms / trained | 0.8512 |
| attempts_per_row | 1,280 |
| 20ms / trained | 0.8004 |

## 10. Audit, frames and clean re-run
| check | status | detail / source |
|---|---|---|
| contact and force audit | **pass (stand-in)** | paddle-table / -floor 0 attempts over 1 mm in all rows; rim crossings 0 of 1,280; second engine 78-94 % of impacts within 1 deg |
| frames looked at | **pass (stand-in)** | scratch/jh-l13-dyn/train5/rec/frames_midv3_s1.png (s1 recorded) |
| clean re-run | **pass** | clean worktree of dyn 5ae909b: --recard --weights warm_start.pt reproduces the cards exactly |

## 11. Latency
- p50 0.0277 ms, p99 0.0397 ms (factory bench, numpy float64, 1 thread).

## 12. Known limits and failure modes
- Stand-in stage, not the lab arm.
- Below the privileged expert (0.851-0.973 vs 0.974-0.979).
- Shipped weights are the DAgger warm start; ES lowered every seed.

## 13. Handoff and selection metadata
- **Library skill slot:** `r4-hit (stand-in stage)` (arm-paddle-and-library-plan.md 2.1)
- **Preconditions:** airborne ball approaching the strike plane, target ring cue set
- **Exit conditions:** post-impact ball moving away from the paddle
- **warm_start supported:** no; blend default 40 ms; verified handoff pairs: none
- **Handoff tests T-H1..T-H4 (240 Hz SkillMux, PhysX 960 Hz):** not run (T-H1 bumpless continuity, T-H2 tracker continuity <= 2 ticks, T-H3 functional chain, T-H4 anti-chatter): SkillMux is designed, not built
- **ABI v1 export:** no
- **Jane selector compatible:** no. debug-only stand-in: nets.select refuses it unless --allow-debug
- **Production selectable** (`nets.select` default): no

## 14. Provenance
- Built by `docs/reference/factory/tools/build_nets.py` from `/data/jane-hegemon/factory/REGISTRY.json` (entry `r4-standin-paddle-target/learned-midv3-s0`, written by `tools/build_registry.py`).
- Recipe doc: `/data/jane-hegemon/research/L13/dynamics/training-loop.md 7.11.2`.
- Every cited file with its sha256: [SOURCES.md](../../SOURCES.md).
