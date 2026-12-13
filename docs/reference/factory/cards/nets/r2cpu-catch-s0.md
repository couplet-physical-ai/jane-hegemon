# Model card: `r2cpu-catch-s0`

r2cpu-catch-s0 (learned_cup; stage carries a cup)

> **STANDIN_3AXIS_STAGE — INTERNAL DEBUG ONLY, RETIRED AS REPORTED/FILMED SURFACE per Dec 3 ruling.** stand-in / internal debug only (the operator ruling 04:45Z Dec 3) Never quote, caption or film this net as the lab arm.

**Evidence class: `STANDIN_3AXIS_STAGE`.** A stand-in 3-axis Cartesian stage in MuJoCo. Not the lab arm; never a lab-arm claim.

Registry id `r2-standin-cup-catch/learned-r2cpu-catch-s0` · skill `r2-standin-cup-catch` · row class `learned_net` · claim status **debug-only** · registry status `carded_standin` · eligible no · debug only yes · in Jane's library no

Skill overview: [cards/r2-standin-cup-catch.md](../r2-standin-cup-catch.md) · registry: [REGISTRY.md](../../REGISTRY.md) · pipeline: [PIPELINE.md](../../PIPELINE.md)

## 1. Skill and evidence class
- **Skill:** `r2-standin-cup-catch`. Stand-in stage carrying a cup catches a tossed foam ball and keeps it still for 1 s.
- **Evidence class:** `STANDIN_3AXIS_STAGE`. A stand-in 3-axis Cartesian stage in MuJoCo. Not the lab arm; never a lab-arm claim.
- **Claim status:** debug-only. stand-in 3-axis stage; internal debug only, retired as a reported / filmed surface (the operator ruling 04:45Z Dec 3)
- **Why not eligible:** stand-in embodiment; development benchmark only

## 2. Engine, embodiment and stage
- **Engine:** `mujoco` (mujoco), physics 2,000 Hz; decision rate 50 Hz.
- **Embodiment:** `standin-3axis-cup`: stand-in 3-axis Cartesian stage (not the lab arm).
- **Stage / world:** stand-in 3-axis Cartesian stage carrying a cup (three slide joints, 0.25 kg per carriage, kp 400 N/m, kv 40 N s/m), MuJoCo CPU 2 kHz; per-tick runtime 4.8 kHz physics, 480 Hz deadline ticks, 50 Hz decisions

## 3. Architecture and exact parameter count
- **Architecture:** MLP 137 -> 256 -> 256 -> 3, fully connected (dyntrain/ppo.py ActorCritic pi head)
- **Policy parameters (exact):** **101,891** = (137 x 256 + 256) + (256 x 256 + 256) + (256 x 3 + 3) = 35,328 + 65,792 + 771
- **File parameters:** 203,271 (includes the value head 101,377, unused at run time, and log_std)
- **Activations:** tanh hidden, linear output; weights float32; observation normalizer: running mean/var (137-dim, float64), std floor 0.01, clip +-10

## 4. Inputs, outputs and action interface
- **Inputs:** 137 = delivered tracker history 24 x (x, y, z, age, delivered) + LS ball estimate 7 + stage state + previous action 3; never the true ball state
- **Outputs:** 3 = cup target offset from home (low-pass); decides at the first tick at or after each 20 ms mark
- **Action interface (controls layer):** stage position servos; no torque ceiling applies to a stand-in stage (D103: nothing bounded in the model)

## 5. Teacher
privileged scripted expert (reads the launcher / true ball state that the student never sees); the student observes only the noisy, delayed nominal tracker and its own state (DAgger labels at the student's visited states) Teacher: the scripted stage cup-catch expert. ES reward: catch credit.

## 6. Recipe and exact train command
- **Algorithm:** BC + DAgger 3 rounds from the privileged scripted expert, then 6 min ES; action latency U[0, 20] ms
- **Code commit:** not recorded on disk
- **Command provenance:** argv rebuilt exactly from the run's manifest.json `es` block (train_ppo.py's argparse namespace); no env switches (stand-in CPU world)
- **Doc:** /data/jane-hegemon/research/L13/dynamics/training-loop.md 7.9.2

```
cd <dyn worktree at the training commit (not recorded in the run dir)>/train && timeout 7200 python train_ppo.py --family r2-catch --pace slow --minutes 6.0 --n 256 --threads 1 --dr 0.0 --seed 0 --device cpu --T 64 --eval_attempts 1280 --name r2cpu-catch-s0 --eval_n 256 --hidden 256,256 --backend cpu --bc_steps 102400 --bc_epochs 10 --dagger_rounds 3 --log_std0 -1.0 --algo es --es_P 16 --es_R 8 --es_sigma 0.005 --es_lr 0.001 --epochs 5 --lr 0.0003 --critic_warmup 0 --minibatches 4 --history 24 --est_window 0.3 --act_delay 0,0.02 --eval_latencies 0,0.02
```

## 7. Data, samples and wall clock
- **Labelled teacher states (DAgger, cumulative):** 409,600. Source: manifest.json warm_start.rounds[-1].samples
- **Recorded training wall clock:** 379.5 s. Source: ES 379.5 s (manifest.json es_wall_s); DAgger / BC wall time not recorded, so this is a lower bound

## 8. Checkpoint and weights sha256
- **Path:** `/data/jane-hegemon/dyn/ckpt/jh-l13-dyn-1/r2cpu-catch-s0/policy.pt`
- **sha256:** `7f22ccf643768a7a040ffbe7d9acb49082d0b9f28dce1f3e5338b14d1cb5f5f9` (820,969 bytes)

## 9. Judge card numbers
Learned 0 ms / 20 ms: **0.8469 / 0.825**; teacher (scripted / hand-written expert) on the same streams: 0.6375 / 0.6516.

**cpu_1280**: `/data/jane-hegemon/dyn/ckpt/jh-l13-dyn-1/r2cpu-catch-s0/eval_latency.json` (sha256 `612e6caed2a44d790602cdf23e368eb87e8941b5ef3c94d1c4911f858a8a7b4f`)

| quantity | value |
|---|---|
| 0ms / trained | 0.8469 |
| 0ms / expert | 0.6375 |
| 0ms / zero | 0.0039 |
| 20ms / trained | 0.825 |
| 20ms / expert | 0.6516 |
| 20ms / zero | 0.0055 |
| attempts_per_row | 1,280 |

**runtime_480Hz_deadline_seeds0-99 / 0ms**: `/data/jane-hegemon/dyn/train/runs/r2cpu-catch-s0/runtime_trained_480hz_deadline_lat0.json` (sha256 `f45c6d07fdaad423977ae92aa072452ef9612c1d0d8348a9dce0b976456c6529`)

| quantity | value |
|---|---|
| successes | 84 |
| episodes | 100 |
| tick_p50_us | 3 |
| tick_p99_us | 159.6 |
| missed | 32 |
| ticks | 141,770 |
| expert_successes | 63 |

**runtime_480Hz_deadline_seeds0-99 / 10ms**: `/data/jane-hegemon/dyn/train/runs/r2cpu-catch-s0/runtime_trained_480hz_deadline_lat10.json` (sha256 `ea7ea8a1a9f4d4f3b2ed659b7a31ca95fa53af5ad49d922d2725bd62a65998d8`)

| quantity | value |
|---|---|
| successes | 81 |
| episodes | 100 |
| tick_p50_us | 2.9 |
| tick_p99_us | 165.1 |
| missed | 43 |
| ticks | 141,770 |
| expert_successes | 64 |

**runtime_480Hz_deadline_seeds0-99 / 20ms**: `/data/jane-hegemon/dyn/train/runs/r2cpu-catch-s0/runtime_trained_480hz_deadline_lat20.json` (sha256 `3bfa25748a3ee9d3301c89b1c47371ba43e15590b3023b82c8ddddc9bf711f29`)

| quantity | value |
|---|---|
| successes | 77 |
| episodes | 100 |
| tick_p50_us | 3.1 |
| tick_p99_us | 166.7 |
| missed | 32 |
| ticks | 141,770 |
| expert_successes | 64 |

## 10. Audit, frames and clean re-run
| check | status | detail / source |
|---|---|---|
| contact and force audit | **pass (stand-in)** | 'stand-in R2 cup 84 / 81 / 77 STANDS' (BOARD.md 07:39Z Dec 2, contact-audit.md); cup never within 191 mm of the table |
| frames looked at | **pass (stand-in)** | plated successes and failures checked by eye (MANIFEST ## learned_cup) |
| clean re-run | **pass** | export/r2_runtime.py --n 100 --tick_hz 480 --mode deadline --latency 0.01 @ 8220270: 81 / 100 (card 81) |

## 11. Latency
- p50 0.0276 ms, p99 0.043 ms (factory bench, numpy float64, 1 thread).

## 12. Known limits and failure modes
- Stand-in stage, not the lab arm.
- Slow foam ball (release 3-4.8 m/s, flight 0.6-0.9 s).
- Uncalibrated contact values.
- Failure modes: rim hits, bounce-outs, not yet still at the end.

## 13. Handoff and selection metadata
- **Library skill slot:** `r2-catch (stand-in stage)` (arm-paddle-and-library-plan.md 2.1)
- **Preconditions:** airborne ball on an incoming arc over the stage's travel box
- **Exit conditions:** ball still in the cup for 1 s, or missed
- **warm_start supported:** no; blend default 40 ms; verified handoff pairs: none
- **Handoff tests T-H1..T-H4 (240 Hz SkillMux, PhysX 960 Hz):** not run (T-H1 bumpless continuity, T-H2 tracker continuity <= 2 ticks, T-H3 functional chain, T-H4 anti-chatter): SkillMux is designed, not built
- **ABI v1 export:** no
- **Jane selector compatible:** no. debug-only stand-in: nets.select refuses it unless --allow-debug
- **Production selectable** (`nets.select` default): no

## 14. Provenance
- Built by `docs/reference/factory/tools/build_nets.py` from `/data/jane-hegemon/factory/REGISTRY.json` (entry `r2-standin-cup-catch/learned-r2cpu-catch-s0`, written by `tools/build_registry.py`).
- Recipe doc: `/data/jane-hegemon/research/L13/dynamics/training-loop.md 7.9.2`.
- Run manifest: `/data/jane-hegemon/dyn/ckpt/jh-l13-dyn-1/r2cpu-catch-s0/manifest.json`.
- Every cited file with its sha256: [SOURCES.md](../../SOURCES.md).
