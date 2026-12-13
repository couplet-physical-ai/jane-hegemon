# Model card: `fr-dyn-r1`

FR-dyn/R1 (frozen classical reference: rust:trap@0.4 object with modest settings, tracker only)

**Evidence class: `LAB_ARM_PHYSX_960HZ`.** The lab's 6-joint arm in the lab server's PhysX world at 960 Hz (lab-l13 9ddb6bf, T1350): the reported / filmed truth.

Registry id `r1-arm-stop/fr-dyn-r1` · skill `r1-arm-stop` · row class `compiled_reference` · claim status **accepted** · registry status `frozen_reference` · eligible no · debug only no · in Jane's library no

Skill overview: [cards/r1-arm-stop-physx-reflexes.md](../r1-arm-stop-physx-reflexes.md) · registry: [REGISTRY.md](../../REGISTRY.md) · pipeline: [PIPELINE.md](../../PIPELINE.md)

## 1. Skill and evidence class
- **Skill:** `r1-arm-stop`. Bring the tool into a rolling ball's path, give way on contact, hold the ball at rest inside the band for 1 s within the 4 s attempt.
- **Evidence class:** `LAB_ARM_PHYSX_960HZ`. The lab's 6-joint arm in the lab server's PhysX world at 960 Hz (lab-l13 9ddb6bf, T1350): the reported / filmed truth.
- **Claim status:** accepted. frozen classical baseline for the dynamics gates (G-D6 PASS); never in Jane's library (P-6)
- **Why not eligible:** frozen K_D,ref baseline for the dynamics gates; 'not Jane's code and never in her library (P-6)'

## 2. Engine, embodiment and stage
- **Engine:** `physx-960` (physx), physics 960 Hz; tick rate 240 Hz.
- **Embodiment:** `lab-arm-6dof-gripper`: lab-arm-6dof (left arm, closed gripper).
- **Stage / world:** lab server PhysX world at 960 Hz, lab line lab-l13 @ 9ddb6bf, task package T1350 (package sha256 29569164...ba83), left arm with the closed gripper, 28 mm 26 g stone ball, reset tier recreate

## 3. Architecture and exact parameter count
- **Architecture:** compiled Rust reflex (crate jl-dyn-reflexes on jl-dyn-core), called through the pyo3 abi3 / C ABI v1 (obs 136 f64 -> cmd 20 f64) on every control tick
- **Parameter count:** not applicable: a compiled planner, no learned weights.
- **object:** `/data/jane-hegemon/scratch/jh-l13-dynexam/src-b2a9e632/tasks/T1350/ref/jldyn_rs.abi3.so` sha256 `852455026ba047526ef533c4830740e43ca00013fc00ff4bbb582b102d54626a`
- **config:** `/data/jane-hegemon/scratch/jh-l13-dynexam/src-b2a9e632/tasks/T1350/ref/frdyn.json` sha256 `10bd11ee30320209ee75875f4123681a01a3ae5f7246e4fa27dcb405f297aed2`
- **Built from:** dyn-reflex 3231bb0 (x86_64 cross build, floor toolchain rust-989d3b5662b6)

## 4. Inputs, outputs and action interface
- **Inputs:** ABI v1 obs[136] f64: time, q / dq / tau for 6 joints, gripper, wrist F/T, cue[8], up to 16 tracker samples (capture time, arrival time, xyz, sigma) (research/L13/dynamics/runtime.md, P-3)
- **Outputs:** ABI v1 cmd[20] f64: q, dq, tau_ff for 6 joints plus gripper q / tau, into the unchanged MIT servo law; status 0 = new command, 1 = hold, < 0 = error; a missed tick holds the last command
- **Action interface (controls layer):** planner constraints in the controls layer only (FK, IK, clearance, joint reference ranges, inverse-dynamics torque check); nothing is clamped in the model, the simulator or the lab server (D103)

## 5. Teacher
none: frozen classical baseline (the rust:trap@0.4 object with modest settings: tracker only, gravity-only fit, 0.1 s window, rigid stop, fixed 10 ms offset).

## 6. Recipe and exact train command
- **Algorithm:** none (hand-written compiled planner: FK, IK, clearance, joint-range and inverse-dynamics checks)
- **Code commit:** dyn-reflex 3231bb0
- **Command provenance:** no training; build line from the card text (bit-identical rebuild of the x86_64 object from a clean worktree)
- **Doc:** /data/jane-hegemon/research/L13/dynamics/reflexes.md 0a

```
# no training run. Build:
cd <git worktree of dyn-reflex jh-l13-dyn-reflex @ 3231bb0>/runtime && timeout 3600 cargo zigbuild --release --offline   # crate crates/jl-dyn-reflexes, floor toolchain rust-989d3b5662b6, x86_64 glibc 2.28
```

## 7. Data, samples and wall clock
- Not applicable: a compiled reflex has no training data and no training run. Its numbers come from the judge cards in section 9.

## 8. Checkpoint and weights sha256
- **Path:** `/data/jane-hegemon/scratch/jh-l13-dynexam/src-b2a9e632/tasks/T1350/ref/jldyn_rs.abi3.so`
- **sha256:** `852455026ba047526ef533c4830740e43ca00013fc00ff4bbb582b102d54626a`

## 9. Judge card numbers
T1350 run score (1/2 mean + 1/2 worst 2 of 5), 24 episodes = 120 attempts: nominal 10 ms 0.4062, 0 ms 0.3688, 20 ms 0.425.

**gate_24**: `/data/jane-hegemon/scratch/jh-l13-dynexam/box/frdyn_24.postfix.json` (sha256 `5b2631021c7db4d2a5db01e4fed32734cf0a5e45fe51f0863fd11275760fd219`)

| quantity | value |
|---|---|
| gate | frdyn |
| rule | FR-dyn mean run score over every dynamics cell <= 0.6 (K_D,ref) |
| run_score_overall | 0.4 |
| pass | yes |
| run_score_by_condition / nominal | 0.4062 |
| run_score_by_condition / v:lat0 | 0.3688 |
| run_score_by_condition / v:lat20 | 0.425 |
| attempts | 120 |
| successes | 71 |
| fail_by_rule / task | 49 |
| fail_by_rule / strike | 0 |
| fail_by_rule / self | 0 |
| fail_by_rule / range | 0 |
| fail_by_rule / tipF | 0 |
| fail_by_rule / ballF | 0 |
| fail_by_rule / missed | 0 |
| fail_by_rule / overrun | 0 |
| joint_range_inside | 120/120 |
| strikes | 0 |
| self | 0 |
| missed_ticks | 0 |
| overruns | 3 |
| ticks | 119,971 |
| ball_sustained50ms_N_max | 1.092 |
| ball_peak_N_max_reported | 12.144 |
| episodes | 24 |
| valid | 24 |

## 10. Audit, frames and clean re-run
| check | status | detail / source |
|---|---|---|
| contact and force audit | **pass** | /data/jane-hegemon/scratch/jh-l13-dynexam/box/audit_frdyn.json: 35 pairs, arm / hand / finger vs table, floor, arm 0.0 mm |
| frames looked at | **pass** | /data/jane-hegemon/scratch/jh-l13-dynexam/box/frames_frdyn0.png |
| clean re-run | **not on disk** | no clean re-run record found in the factory sources |

## 11. Latency
- p50 0.0127 ms, p99 0.3773 ms (PhysX lab-server hook, per-attempt median).
- PhysX hook per attempt: p50 median 12.7 us, p99 median 377.3 us, worst attempt p99 454.8 us, worst tick 2389.6 us; budget 2083.3 us

## 12. Known limits and failure modes
- Baseline only: 0.4062 nominal; exists to set the G-D5 bar (FR-dyn + 0.15).
- Every failed attempt fails the task rule only, never a safety rule.

## 13. Handoff and selection metadata
- **Library skill slot:** `r1-stop` (arm-paddle-and-library-plan.md 2.1)
- **Preconditions:** ball on the table (z about r_ball), horizontal motion toward the band
- **Exit conditions:** ball stopped (|v| < 0.02 m/s for 1 s) or exited the workspace
- **warm_start supported:** no; blend default 40 ms; verified handoff pairs: none
- **Handoff tests T-H1..T-H4 (240 Hz SkillMux, PhysX 960 Hz):** not run (T-H1 bumpless continuity, T-H2 tracker continuity <= 2 ticks, T-H3 functional chain, T-H4 anti-chatter): SkillMux is designed, not built
- **ABI v1 export:** yes
- **Jane selector compatible:** yes. selectable by metadata; not eligible: frozen K_D,ref baseline for the dynamics gates; 'not Jane's code and never in her library (P-6)'
- **Production selectable** (`nets.select` default): no

## 14. Provenance
- Built by `docs/reference/factory/tools/build_nets.py` from `/data/jane-hegemon/factory/REGISTRY.json` (entry `r1-arm-stop/fr-dyn-r1`, written by `tools/build_registry.py`).
- Recipe doc: `/data/jane-hegemon/research/L13/dynamics/reflexes.md 0a`.
- Every cited file with its sha256: [SOURCES.md](../../SOURCES.md).
