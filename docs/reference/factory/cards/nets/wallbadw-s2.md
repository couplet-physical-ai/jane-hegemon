# Model card: `wallbadw-s2`

wallbadw-s2 (wall rally RECOVER tier: every 3rd wall rebound perturbed)

> **STANDIN_3AXIS_STAGE — INTERNAL DEBUG ONLY, RETIRED AS REPORTED/FILMED SURFACE per Dec 3 ruling.** stand-in / internal debug only (the operator ruling 04:45Z Dec 3) Never quote, caption or film this net as the lab arm.

**Evidence class: `STANDIN_3AXIS_STAGE`.** A stand-in 3-axis Cartesian stage in MuJoCo. Not the lab arm; never a lab-arm claim.

Registry id `r6a-standin-wall-rally/learned-wallbadw-s2` · skill `r6a-standin-wall-rally` · row class `learned_net` · claim status **debug-only** · registry status `carded_standin_level` · eligible no · debug only yes · in Jane's library no

Skill overview: [cards/r6a-wall-rally-standin.md](../r6a-wall-rally-standin.md) · registry: [REGISTRY.md](../../REGISTRY.md) · pipeline: [PIPELINE.md](../../PIPELINE.md)

## 1. Skill and evidence class
- **Skill:** `r6a-standin-wall-rally`. Return a table-tennis ball against a wall into the legal area again and again, cap 20 returns (credit log(1 + min(L, 20)) / log(21)).
- **Evidence class:** `STANDIN_3AXIS_STAGE`. A stand-in 3-axis Cartesian stage in MuJoCo. Not the lab arm; never a lab-arm claim.
- **Claim status:** debug-only. stand-in 3-axis stage; internal debug only, retired as a reported / filmed surface (the operator ruling 04:45Z Dec 3)
- **Why not eligible:** stand-in embodiment; development benchmark only

## 2. Engine, embodiment and stage
- **Engine:** `mujoco` (mujoco), physics 2,000 Hz; decision rate 50 Hz.
- **Embodiment:** `standin-3axis-paddle`: stand-in 3-axis stage + mounted paddle.
- **Stage / world:** as wallta, RECOVER tier (DYN_WALL_PACE=slowbad): every 3rd wall rebound perturbed (speed x0.75-1.25, +-12 deg, +0-60 rad/s spin)

## 3. Architecture and exact parameter count
- **Architecture:** MLP 148 -> 256 -> 256 -> 5, fully connected (dyntrain/ppo.py ActorCritic pi head)
- **Policy parameters (exact):** **105,221** = (148 x 256 + 256) + (256 x 256 + 256) + (256 x 5 + 5) = 38,144 + 65,792 + 1,285
- **File parameters:** 209,419 (includes the value head 104,193, unused at run time, and log_std)
- **Activations:** tanh hidden, linear output; weights float32; observation normalizer: running mean/var (148-dim, float64), std floor 0.01, clip +-10

## 4. Inputs, outputs and action interface
- **Inputs:** 148 = the wallta 143 + 5 variation inputs
- **Outputs:** 5 = stage x / y / z + pitch / yaw setpoints
- **Action interface (controls layer):** travel clip DYN_WALL_TRAVEL_ACT=0.02 in the controls layer (D103)

## 5. Teacher
hand-written wall-rally expert in the same interface; DAgger fit weights perturbed-rebound states 4x. No reward stage.

## 6. Recipe and exact train command
- **Algorithm:** DAgger 8 rounds from the hand-written expert, Huber 1.0, perturbed-rebound states weighted 4x (--bad_w 4), no ES
- **Code commit:** dyn 503e1e1
- **Command provenance:** verbatim from training-loop.md 7.15.2 (seed substituted)
- **Doc:** /data/jane-hegemon/research/L13/dynamics/training-loop.md 7.15.2

```
cd <git worktree of dyn 503e1e1>/train && DYN_WALL_PACE=slowbad DYN_WALL_TRAVEL_ACT=0.02 timeout 7200 python tools/train_wall.py --seed 2 --huber 1.0 --rounds 8 --bad_w 4 --name wallbadw-s2 --labels trained,expert,zero
```

## 7. Data, samples and wall clock
- **Labelled teacher states (DAgger, cumulative):** not recorded on disk. Source: not recorded in the run dir; by recipe 8 rounds x 409,600 = 3,276,800 (not counted from the run)
- **Recorded training wall clock:** not recorded on disk. Source: not recorded in the run dir

## 8. Checkpoint and weights sha256
- **Path:** `/data/jane-hegemon/dyn/ckpt/actuator-1/t9/cards/wallbadw-s2/policy.pt`
- **sha256:** `1eb9dd94d663faa025e5dce380321a13fe8cfb1e9be12ccb0c2dd2b7185b9afb` (845,865 bytes)

## 9. Judge card numbers
Learned 0 ms / 20 ms: **0.7838 / 0.7379**; teacher (scripted / hand-written expert) on the same streams: 0.7535 / 0.6753.

**exact_384**: `/data/jane-hegemon/dyn/ckpt/actuator-1/t9/cards/wallbadw-s2/recard_exact_384.json` (sha256 `7b331a647d68af422e396cffc1f68da216151568da92054ecae0259dcddd7163`)

| quantity | value |
|---|---|
| 0ms / trained | 0.7838 |
| 0ms / expert | 0.7535 |
| 0ms / zero | 0 |
| attempts_per_row | 384 |
| 20ms / trained | 0.7379 |
| 20ms / expert | 0.6753 |
| 20ms / zero | 0 |

## 10. Audit, frames and clean re-run
| check | status | detail / source |
|---|---|---|
| contact and force audit | **pass (stand-in)** | paddle-table / -floor / -wall 0 every row; carriage inside the box 384 / 384 |
| frames looked at | **pass (stand-in)** | /data/jane-hegemon/scratch/jh-l13-dyn/train9/rec/frames_wallbadw_s2.png |
| clean re-run | **pass** | full card byte-identical on jh-l13-dyn-5 and actuator-1; workstation clean-worktree learned rows equal |

## 11. Latency
- p50 0.0277 ms, p99 0.0395 ms (factory bench, numpy float64, 1 thread).

## 12. Known limits and failure modes
- Stand-in stage, not the lab arm.
- Level with the expert on the mean, seed-dependent (not a learned win).
- Perturbed rebounds carry about half of the failed returns.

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
- Built by `docs/reference/factory/tools/build_nets.py` from `/data/jane-hegemon/factory/REGISTRY.json` (entry `r6a-standin-wall-rally/learned-wallbadw-s2`, written by `tools/build_registry.py`).
- Recipe doc: `/data/jane-hegemon/research/L13/dynamics/training-loop.md 7.15.2`.
- Every cited file with its sha256: [SOURCES.md](../../SOURCES.md).
