# Model card: `wallta-s1`

wallta-s1 (wall rally, SLOW tier, stage travel respected)

> **STANDIN_3AXIS_STAGE — INTERNAL DEBUG ONLY, RETIRED AS REPORTED/FILMED SURFACE per Dec 3 ruling.** stand-in / internal debug only (the operator ruling 04:45Z Dec 3) Never quote, caption or film this net as the lab arm.

**Evidence class: `STANDIN_3AXIS_STAGE`.** A stand-in 3-axis Cartesian stage in MuJoCo. Not the lab arm; never a lab-arm claim.

Registry id `r6a-standin-wall-rally/learned-wallta-s1` · skill `r6a-standin-wall-rally` · row class `learned_net` · claim status **debug-only** · registry status `carded_standin` · eligible no · debug only yes · in Jane's library no

Skill overview: [cards/r6a-wall-rally-standin.md](../r6a-wall-rally-standin.md) · registry: [REGISTRY.md](../../REGISTRY.md) · pipeline: [PIPELINE.md](../../PIPELINE.md)

## 1. Skill and evidence class
- **Skill:** `r6a-standin-wall-rally`. Return a table-tennis ball against a wall into the legal area again and again, cap 20 returns (credit log(1 + min(L, 20)) / log(21)).
- **Evidence class:** `STANDIN_3AXIS_STAGE`. A stand-in 3-axis Cartesian stage in MuJoCo. Not the lab arm; never a lab-arm claim.
- **Claim status:** debug-only. stand-in 3-axis stage; internal debug only, retired as a reported / filmed surface (the operator ruling 04:45Z Dec 3)
- **Why not eligible:** stand-in embodiment; development benchmark only

## 2. Engine, embodiment and stage
- **Engine:** `mujoco` (mujoco), physics 2,000 Hz; decision rate 50 Hz.
- **Embodiment:** `standin-3axis-paddle`: stand-in 3-axis stage + mounted paddle.
- **Stage / world:** stand-in 3-axis stage + mounted 75 mm paddle, wall 1.5-2.0 m; SLOW tier (serve 3.6-4.5 m/s); MuJoCo CPU 2 kHz; paddle impacts by the event bounce law (G3 open), wall bounce on working coefficients (G-WALL open)

## 3. Architecture and exact parameter count
- **Architecture:** MLP 143 -> 256 -> 256 -> 5, fully connected (dyntrain/ppo.py ActorCritic pi head)
- **Policy parameters (exact):** **103,941** = (143 x 256 + 256) + (256 x 256 + 256) + (256 x 5 + 5) = 36,864 + 65,792 + 1,285
- **File parameters:** 206,859 (includes the value head 102,913, unused at run time, and log_std)
- **Activations:** tanh hidden, linear output; weights float32; observation normalizer: running mean/var (143-dim, float64), std floor 0.01, clip +-10

## 4. Inputs, outputs and action interface
- **Inputs:** 143 = tracker history 24 x (x, y, z rel. paddle rest, 10 x age, delivered) + gravity LS fit 3 + 3 + fit count 1 + paddle centre 3 + velocity 3 + tilt 2 + previous action 5 + wall offset 1 + heading flag 1 + returns / 20
- **Outputs:** 5 = stage x / y / z offset setpoints (x 0.35 m) + pitch / yaw setpoints (x 0.9 rad)
- **Action interface (controls layer):** the controls layer clips the commanded stage offset 2 cm inside the drawn travel box (DYN_WALL_TRAVEL_ACT=0.02); nothing bounded in the model or the simulator (D103)

## 5. Teacher
hand-written wall-rally expert in the same (travel-clipped) interface; DAgger labels at the student's visited states. No reward stage (no ES).

## 6. Recipe and exact train command
- **Algorithm:** DAgger 7 rounds (0-6) of 409,600 states from the hand-written expert, Huber 1.0 fit, no ES; travel clip in the action interface
- **Code commit:** dyn 6ee4709
- **Command provenance:** verbatim from training-loop.md 7.13.2 'Training command' (seed substituted)
- **Doc:** /data/jane-hegemon/research/L13/dynamics/training-loop.md 7.13.2

```
cd <git worktree of dyn 6ee4709>/train && DYN_WALL_TRAVEL_ACT=0.02 timeout 7200 python tools/train_wall.py --seed 1 --huber 1.0 --name wallta-s1 --labels trained,expert,zero
```

## 7. Data, samples and wall clock
- **Labelled teacher states (DAgger, cumulative):** not recorded on disk. Source: not recorded in the run dir; by recipe 7 rounds x 409,600 = 2,867,200 (not counted from the run)
- **Recorded training wall clock:** not recorded on disk. Source: not recorded in the run dir

## 8. Checkpoint and weights sha256
- **Path:** `/data/jane-hegemon/dyn/ckpt/actuator-1/t7/6ee4709/train/runs/wallta-s1/policy.pt`
- **sha256:** `435b3e7465811e4ef31a578e996c65895a668ad1d87e40dc547f855126112bd1` (835,497 bytes)

## 9. Judge card numbers
Learned 0 ms / 20 ms: **0.9166 / 0.8573**; teacher (scripted / hand-written expert) on the same streams: 0.8558 / 0.7798.

**learned_exact_384**: `/data/jane-hegemon/dyn/ckpt/actuator-1/t7/6ee4709/train/runs/wallta-s1/recard_exact_384.json` (sha256 `95a30830d7dac53c10a2deea326565e67a90453fc9969d9cd323dd8c3f33b5e4`)

| quantity | value |
|---|---|
| 0ms / trained | 0.9166 |
| attempts_per_row | 384 |
| 20ms / trained | 0.8573 |

**expert_exact_384**: `/data/jane-hegemon/dyn/ckpt/actuator-1/t8/exp/wallta-s1/recard_exact_ex_384.json` (sha256 `a791d30dfe688575b7b1bf91829ea603b768aa5eb5cd1349e5eb923646164374`)

| quantity | value |
|---|---|
| 0ms / expert | 0.8558 |
| attempts_per_row | 384 |
| 20ms / expert | 0.7798 |

## 10. Audit, frames and clean re-run
| check | status | detail / source |
|---|---|---|
| contact and force audit | **pass (stand-in)** | every attempt to its end: paddle-table / -floor / -wall 0 every row; hits outside the travel box 0 of about 8,400-8,500; rim crossings counted as faults |
| frames looked at | **not on disk** | no record found in the factory sources for this checkpoint |
| clean re-run | **pass** | DYN_POLICY_EXACT=1 --recard @ 6ee4709 on the workstation: recard JSON byte-identical to the card |

## 11. Latency
- p50 0.0276 ms, p99 0.0401 ms (factory bench, numpy float64, 1 thread).

## 12. Known limits and failure modes
- Stand-in stage, not the lab arm; far below real table-tennis pace.
- Wall bounce uncalibrated (G-WALL open).
- At 20 ms the rally p10 drops to 2 returns.
- Failure modes: short returns, returns above the legal area, rim crossings.
- Gaps under about 0.03 are not to be read (expert numerics move up to 0.023).

## 13. Handoff and selection metadata
- **Library skill slot:** `r6a-rally (stand-in stage)` (arm-paddle-and-library-plan.md 2.1)
- **Preconditions:** ball rebounding from the wall into the strike zone
- **Exit conditions:** perturbed bad rebound or edge reach -> recover; cap of 20 returns
- **warm_start supported:** no; blend default 40 ms; verified handoff pairs: none
- **Handoff tests T-H1..T-H4 (240 Hz SkillMux, PhysX 960 Hz):** not run (T-H1 bumpless continuity, T-H2 tracker continuity <= 2 ticks, T-H3 functional chain, T-H4 anti-chatter): SkillMux is designed, not built
- **ABI v1 export:** no
- **Jane selector compatible:** no. debug-only stand-in: nets.select refuses it unless --allow-debug
- **Production selectable** (`nets.select` default): no

## 14. Provenance
- Built by `docs/reference/factory/tools/build_nets.py` from `/data/jane-hegemon/factory/REGISTRY.json` (entry `r6a-standin-wall-rally/learned-wallta-s1`, written by `tools/build_registry.py`).
- Recipe doc: `/data/jane-hegemon/research/L13/dynamics/training-loop.md 7.13.2`.
- Every cited file with its sha256: [SOURCES.md](../../SOURCES.md).
