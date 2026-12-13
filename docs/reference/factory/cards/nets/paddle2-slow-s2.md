# Model card: `paddle2-slow-s2`

paddle2-slow-s2 (one bat onto a floor ring, SLOW pace)

> **STANDIN_3AXIS_STAGE — INTERNAL DEBUG ONLY, RETIRED AS REPORTED/FILMED SURFACE per Dec 3 ruling.** stand-in / internal debug only (the operator ruling 04:45Z Dec 3) Never quote, caption or film this net as the lab arm.

**Evidence class: `STANDIN_3AXIS_STAGE`.** A stand-in 3-axis Cartesian stage in MuJoCo. Not the lab arm; never a lab-arm claim.

Registry id `r4-standin-paddle-target/learned-paddle2-slow-s2` · skill `r4-standin-paddle-target` · row class `learned_net` · claim status **debug-only** · registry status `carded_standin` · eligible no · debug only yes · in Jane's library no

Skill overview: [cards/r4-paddle-target-standin.md](../r4-paddle-target-standin.md) · registry: [REGISTRY.md](../../REGISTRY.md) · pipeline: [PIPELINE.md](../../PIPELINE.md)

## 1. Skill and evidence class
- **Skill:** `r4-standin-paddle-target`. One bat of a tossed table-tennis ball onto a goal-conditioned floor target ring (credit 1 inside 0.15 m, 0.5 inside 0.30 m).
- **Evidence class:** `STANDIN_3AXIS_STAGE`. A stand-in 3-axis Cartesian stage in MuJoCo. Not the lab arm; never a lab-arm claim.
- **Claim status:** debug-only. stand-in 3-axis stage; internal debug only, retired as a reported / filmed surface (the operator ruling 04:45Z Dec 3)
- **Why not eligible:** stand-in embodiment; development benchmark only

## 2. Engine, embodiment and stage
- **Engine:** `mujoco` (mujoco), physics 2,000 Hz; decision rate 50 Hz.
- **Embodiment:** `standin-3axis-paddle`: stand-in 3-axis stage + mounted 75 mm paddle.
- **Stage / world:** stand-in 3-axis stage + mounted 75 mm paddle disc, fixed world (paddle-table contact on, a touch fails); MuJoCo CPU 2 kHz, 50 Hz decisions; ball-paddle impacts by the calibrated event bounce law (G3 open); SLOW pace (flight 0.55-0.80 s, spin 0-20 rad/s)

## 3. Architecture and exact parameter count
- **Architecture:** MLP 74 -> 256 -> 256 -> 5, fully connected (dyntrain/ppo.py ActorCritic pi head)
- **Policy parameters (exact):** **86,277** = (74 x 256 + 256) + (256 x 256 + 256) + (256 x 5 + 5) = 19,200 + 65,792 + 1,285
- **File parameters:** 171,531 (includes the value head 85,249, unused at run time, and log_std)
- **Activations:** tanh hidden, linear output; weights float32; observation normalizer: running mean/var (74-dim, float64), std floor 0.01, clip +-10

## 4. Inputs, outputs and action interface
- **Inputs:** 74 = tracker history 10 x 5 + launcher / ball-fit features, paddle state, previous action 5, target ring, flags (dyntrain/paddleenv.py obs_dim)
- **Outputs:** 5 = stage x / y / z offset setpoints + paddle pitch / yaw setpoints
- **Action interface (controls layer):** stage x / y / z offset setpoints and paddle pitch / yaw setpoints to the stage position servos and the attitude servos (first order, 40 ms); any travel clip lives in the controls layer, never in the model or the simulator (D103)

## 5. Teacher
privileged scripted expert (reads the launcher / true ball state that the student never sees); the student observes only the noisy, delayed nominal tracker and its own state (DAgger labels at the student's visited states) Teacher: the scripted paddle-to-target expert. ES reward: ring credit.

## 6. Recipe and exact train command
- **Algorithm:** BC + DAgger 4 rounds from the privileged scripted expert, then 20 min ES
- **Code commit:** dyn 6fbe9bf / 8d3c04a
- **Command provenance:** argv rebuilt exactly from the run's manifest.json `args`; pace via DYN_PADDLE_PACE=slow (the env default)
- **Doc:** /data/jane-hegemon/research/L13/dynamics/training-loop.md 7.10.5 / 7.10.5b

```
cd <git worktree of dyn 8d3c04a>/train && DYN_PADDLE_PACE=slow timeout 7200 python tools/train_paddle.py --seed 2 --n 256 --minutes 20.0 --bc_steps 102400 --rounds 4 --es_P 16 --es_R 8 --attempts 1280 --name paddle2-slow-s2 --act_delay 0,0.02
```

## 7. Data, samples and wall clock
- **Labelled teacher states (DAgger, cumulative):** 512,000. Source: eval.json dagger[-1].samples
- **Recorded training wall clock:** 1200.1 s. Source: ES 1200.1 s (es_curve.csv last row wall_s); DAgger / BC wall time not recorded, so this is a lower bound

## 8. Checkpoint and weights sha256
- **Path:** `/data/jane-hegemon/dyn/ckpt/actuator-1/paddle2-slow-s2/policy.pt`
- **sha256:** `dd2ee894494a5346826d2e49c1f6fada4fa151634dec031699c3031bba0e69ef` (692,457 bytes)

## 9. Judge card numbers
Learned 0 ms / 20 ms: **0.9742 / 0.9809**; teacher (scripted / hand-written expert) on the same streams: 0.9836 / 0.9828.

**eval_1280**: `/data/jane-hegemon/dyn/ckpt/actuator-1/paddle2-slow-s2/eval.json` (sha256 `c1ba985ca2d952ed10cdc3eaa38cc08e5ce2e5d64ab91c2722c5d12903827467`)

| quantity | value |
|---|---|
| 0ms / trained | 0.9742 |
| 0ms / warm_start | 0.9473 |
| 0ms / expert | 0.9836 |
| 0ms / zero | 0 |
| attempts_per_row | 1,280 |
| 20ms / trained | 0.9809 |
| 20ms / warm_start | 0.9215 |
| 20ms / expert | 0.9828 |
| 20ms / zero | 0 |

## 10. Audit, frames and clean re-run
| check | status | detail / source |
|---|---|---|
| contact and force audit | **pass (stand-in)** | eval.json audit block: paddle-table / -floor 0 attempts over 1 mm; table touches counted as fails (s0: 3.1 % / 4.3 %) |
| frames looked at | **pass (stand-in)** | plates rec/paddle2-slow-s2-{trained,expert}/ (training-loop.md 7.10.5b) |
| clean re-run | **partial** | --recard @ dyn 8220270 clean worktree, 256 attempts: 0.969 (card 0.974), 0 table touches |

## 11. Latency
- p50 0.0249 ms, p99 0.0345 ms (factory bench, numpy float64, 1 thread).

## 12. Known limits and failure modes
- Stand-in stage, not the lab arm.
- Easy tier: learned roughly equals the expert (not a learned win).
- Event-law impacts, not a contact simulation.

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
- Built by `docs/reference/factory/tools/build_nets.py` from `/data/jane-hegemon/factory/REGISTRY.json` (entry `r4-standin-paddle-target/learned-paddle2-slow-s2`, written by `tools/build_registry.py`).
- Recipe doc: `/data/jane-hegemon/research/L13/dynamics/training-loop.md 7.10.5 / 7.10.5b`.
- Run manifest: `/data/jane-hegemon/dyn/ckpt/actuator-1/paddle2-slow-s2/manifest.json`.
- Every cited file with its sha256: [SOURCES.md](../../SOURCES.md).
