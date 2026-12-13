# Model card: `keepup-s2`

keepup-s2 (keep-up, SLOW tier, 20-bounce cap)

> **STANDIN_3AXIS_STAGE — INTERNAL DEBUG ONLY, RETIRED AS REPORTED/FILMED SURFACE per Dec 3 ruling.** stand-in / internal debug only (the operator ruling 04:45Z Dec 3) Never quote, caption or film this net as the lab arm.

**Evidence class: `STANDIN_3AXIS_STAGE`.** A stand-in 3-axis Cartesian stage in MuJoCo. Not the lab arm; never a lab-arm claim.

Registry id `r5-standin-keepup/learned-keepup-s2` · skill `r5-standin-keepup` · row class `learned_net` · claim status **debug-only** · registry status `carded_standin_saturated` · eligible no · debug only yes · in Jane's library no

Skill overview: [cards/r5-keepup-standin.md](../r5-keepup-standin.md) · registry: [REGISTRY.md](../../REGISTRY.md) · pipeline: [PIPELINE.md](../../PIPELINE.md)

## 1. Skill and evidence class
- **Skill:** `r5-standin-keepup`. Bounce a table-tennis ball on the paddle again and again, cap 20 legal bounces (credit log(1 + min(L, 20)) / log(21)).
- **Evidence class:** `STANDIN_3AXIS_STAGE`. A stand-in 3-axis Cartesian stage in MuJoCo. Not the lab arm; never a lab-arm claim.
- **Claim status:** debug-only. stand-in 3-axis stage; internal debug only, retired as a reported / filmed surface (the operator ruling 04:45Z Dec 3)
- **Why not eligible:** stand-in embodiment; development benchmark only

## 2. Engine, embodiment and stage
- **Engine:** `mujoco` (mujoco), physics 2,000 Hz; decision rate 50 Hz.
- **Embodiment:** `standin-3axis-paddle`: stand-in 3-axis stage + mounted paddle.
- **Stage / world:** stand-in 3-axis stage + mounted paddle, fixed paddle world (dyntrain/keepupenv.py, dyn e491474); MuJoCo CPU 2 kHz; event bounce law (G3 open); SLOW tier

## 3. Architecture and exact parameter count
- **Architecture:** MLP 102 -> 256 -> 256 -> 5, fully connected (dyntrain/ppo.py ActorCritic pi head)
- **Policy parameters (exact):** **93,445** = (102 x 256 + 256) + (256 x 256 + 256) + (256 x 5 + 5) = 26,368 + 65,792 + 1,285
- **File parameters:** 185,867 (includes the value head 92,417, unused at run time, and log_std)
- **Activations:** tanh hidden, linear output; weights float32; observation normalizer: running mean/var (102-dim, float64), std floor 0.01, clip +-10

## 4. Inputs, outputs and action interface
- **Inputs:** 102 = tracker history 16 x 5 + 22 (ball fit, paddle state, previous action 5, bounce counters; keepupenv.py obs_dim = H*5 + 22)
- **Outputs:** 5 = stage x / y / z + pitch / yaw setpoints
- **Action interface (controls layer):** stage x / y / z offset setpoints and paddle pitch / yaw setpoints to the stage position servos and the attitude servos (first order, 40 ms); any travel clip lives in the controls layer, never in the model or the simulator (D103)

## 5. Teacher
privileged scripted expert (reads the launcher / true ball state that the student never sees); the student observes only the noisy, delayed nominal tracker and its own state (DAgger labels at the student's visited states) Teacher: the scripted keep-up expert (1.000 at the cap).

## 6. Recipe and exact train command
- **Algorithm:** BC + DAgger 4 rounds of 409,600 states from the privileged scripted expert, then 20 min ES
- **Code commit:** dyn e491474
- **Command provenance:** argv rebuilt exactly from the run's manifest.json `args` (env_switches {})
- **Doc:** /data/jane-hegemon/research/L13/dynamics/training-loop.md 7.11.1

```
cd <git worktree of dyn e491474>/train && timeout 7200 python tools/train_keepup.py --seed 2 --n 256 --minutes 20.0 --bc_steps 409600 --rounds 4 --es_P 16 --es_R 8 --attempts 768 --eval_n 256 --name keepup-s2 --act_delay 0,0.02
```

## 7. Data, samples and wall clock
- **Labelled teacher states (DAgger, cumulative):** 2,048,000. Source: eval.json dagger[-1].samples
- **Recorded training wall clock:** 2808.9 s. Source: DAgger 1596 s (eval.json dagger[*].wall_s) + ES 1212.9 s (es_curve.csv last row wall_s)

## 8. Checkpoint and weights sha256
- **Path:** `/data/jane-hegemon/dyn/ckpt/jh-l13-dyn-5/t5/e491474/train/runs/keepup-s2/policy.pt`
- **sha256:** `e355d4b5650d183dd8762711ae398d6c30bb44f6dee2ac801931b975e0397dc4` (750,441 bytes)

## 9. Judge card numbers
Learned 0 ms / 20 ms: **0.9912 / 0.9929**; teacher (scripted / hand-written expert) on the same streams: 1.0 / 1.0.

**eval_768**: `/data/jane-hegemon/dyn/ckpt/jh-l13-dyn-5/t5/e491474/train/runs/keepup-s2/eval.json` (sha256 `d377ad3de7580542ad96ef50c87ecee6704cb373f5efb9597a5a4cb6209ac7b0`)

| quantity | value |
|---|---|
| 0ms / trained | 0.9912 |
| 0ms / warm_start | 1 |
| 0ms / expert | 1 |
| 0ms / zero | 0.1162 |
| attempts_per_row | 768 |
| 20ms / trained | 0.9929 |
| 20ms / warm_start | 1 |
| 20ms / expert | 1 |
| 20ms / zero | 0.1118 |

## 10. Audit, frames and clean re-run
| check | status | detail / source |
|---|---|---|
| contact and force audit | **pass (stand-in)** | paddle-table / -floor 0 touches in every row; ball at the judged landing <= 1.9 mm; rim crossings 0; second engine s0 100 % within 1 deg |
| frames looked at | **pass (stand-in)** | scratch/jh-l13-dyn/train5/rec/frames_keepup_s2.png |
| clean re-run | **pass** | clean worktree of dyn e491474, 256 attempts: s0 1.000 / 1.000, s1 1.000 / 1.000, s2 0.995 / 0.989 |

## 11. Latency
- p50 0.0259 ms, p99 0.0363 ms (factory bench, numpy float64, 1 thread).

## 12. Known limits and failure modes
- Stand-in stage, not the lab arm.
- Saturated: learned = expert at the 20-bounce cap (no learned win).
- s2 loses 14 of 20 lost balls to the table.

## 13. Handoff and selection metadata
- **Library skill slot:** `r5-keepup (stand-in stage)` (arm-paddle-and-library-plan.md 2.1)
- **Preconditions:** ball cycling vertically above the paddle
- **Exit conditions:** apex lost or lateral excursion out of the keep-up zone -> recover
- **warm_start supported:** no; blend default 40 ms; verified handoff pairs: none
- **Handoff tests T-H1..T-H4 (240 Hz SkillMux, PhysX 960 Hz):** not run (T-H1 bumpless continuity, T-H2 tracker continuity <= 2 ticks, T-H3 functional chain, T-H4 anti-chatter): SkillMux is designed, not built
- **ABI v1 export:** no
- **Jane selector compatible:** no. debug-only stand-in: nets.select refuses it unless --allow-debug
- **Production selectable** (`nets.select` default): no

## 14. Provenance
- Built by `docs/reference/factory/tools/build_nets.py` from `/data/jane-hegemon/factory/REGISTRY.json` (entry `r5-standin-keepup/learned-keepup-s2`, written by `tools/build_registry.py`).
- Recipe doc: `/data/jane-hegemon/research/L13/dynamics/training-loop.md 7.11.1`.
- Run manifest: `/data/jane-hegemon/dyn/ckpt/jh-l13-dyn-5/t5/e491474/train/runs/keepup-s2/manifest.json`.
- Every cited file with its sha256: [SOURCES.md](../../SOURCES.md).
