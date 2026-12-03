# Model card: `rust-trap-0.4`

rust:trap@0.4 (compiled rolling-ball stop reflex, re-planned inside the joint reference ranges)

**Evidence class: `LAB_ARM_PHYSX_960HZ`.** The lab's 6-joint arm in the lab server's PhysX world at 960 Hz (lab-l13 9ddb6bf, T1350): the reported / filmed truth.

Registry id `r1-arm-stop/rust-trap@0.4` · skill `r1-arm-stop` · row class `compiled_reference` · claim status **accepted** · registry status `verified_physx` · eligible yes · debug only no · in Jane's library no

Skill overview: [cards/r1-arm-stop-physx-reflexes.md](../r1-arm-stop-physx-reflexes.md) · registry: [REGISTRY.md](../../REGISTRY.md) · pipeline: [PIPELINE.md](../../PIPELINE.md)

## 1. Skill and evidence class
- **Skill:** `r1-arm-stop`. Bring the tool into a rolling ball's path, give way on contact, hold the ball at rest inside the band for 1 s within the 4 s attempt.
- **Evidence class:** `LAB_ARM_PHYSX_960HZ`. The lab's 6-joint arm in the lab server's PhysX world at 960 Hz (lab-l13 9ddb6bf, T1350): the reported / filmed truth.
- **Claim status:** accepted. xeng5 PhysX vs MuJoCo PASS (xeng.md 10.1); T1350 gate card is report only; not in Jane's library

## 2. Engine, embodiment and stage
- **Engine:** `physx-960` (physx), physics 960 Hz; tick rate 240 Hz.
- **Embodiment:** `lab-arm-6dof-gripper`: lab-arm-6dof (left arm, closed gripper).
- **Stage / world:** lab server PhysX world at 960 Hz, lab line lab-l13 @ 9ddb6bf, task package T1350 (package sha256 29569164...ba83), left arm with the closed gripper, 28 mm 26 g stone ball, reset tier recreate

## 3. Architecture and exact parameter count
- **Architecture:** compiled Rust reflex (crate jl-dyn-reflexes on jl-dyn-core), called through the pyo3 abi3 / C ABI v1 (obs 136 f64 -> cmd 20 f64) on every control tick
- **Parameter count:** not applicable: a compiled planner, no learned weights.
- **object:** `/data/jane-hegemon/scratch/jh-l13-dynexam/src-b2a9e632/tasks/T1350/ref/jldyn_rs.abi3.so` sha256 `852455026ba047526ef533c4830740e43ca00013fc00ff4bbb582b102d54626a`
- **config:** `/data/jane-hegemon/scratch/jh-l13-dynexam/src-b2a9e632/tasks/T1350/ref/trap04.json` sha256 `525ae0a6938f51b90d3f005d22079feed17f9107549f796b526a14d99b2f60e0`
- **knobs:** `/data/jane-hegemon/scratch/jh-l13-dynexam/src-b2a9e632/tasks/T1350/ref/trap04_knobs.json` sha256 `1d1cb54170060b3c40c6110260af6dce75817b313e4a3da76b827fc1a01d767d`
- **Built from:** dyn-reflex branch jh-l13-dyn-reflex @ 3231bb0 (worktree /data/jane-hegemon/wt/dyn-reflex), crate runtime/crates/jl-dyn-reflexes; x86_64 object sha256 85245502, bit-identical rebuild from the clean worktree reflex3/wt-repro

## 4. Inputs, outputs and action interface
- **Inputs:** ABI v1 obs[136] f64: time, q / dq / tau for 6 joints, gripper, wrist F/T, cue[8], up to 16 tracker samples (capture time, arrival time, xyz, sigma) (research/L13/dynamics/runtime.md, P-3)
- **Outputs:** ABI v1 cmd[20] f64: q, dq, tau_ff for 6 joints plus gripper q / tau, into the unchanged MIT servo law; status 0 = new command, 1 = hold, < 0 = error; a missed tick holds the last command
- **Action interface (controls layer):** planner constraints in the controls layer only (FK, IK, clearance, joint reference ranges, inverse-dynamics torque check); nothing is clamped in the model, the simulator or the lab server (D103)

## 5. Teacher
none: hand-written tracker-only compiled stop reflex (three contact faces, every pose inside the joint reference ranges).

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
T1350 run score (1/2 mean + 1/2 worst 2 of 5), 24 episodes = 120 attempts: nominal 10 ms 0.5625, 0 ms 0.3187, 20 ms 0.5813.

**T1350_gate_24 (report only)**: `/data/jane-hegemon/scratch/jh-l13-dynexam/box/trap04_24.postfix.json` (sha256 `779be24e7df926b47666daa761312240cf7bd0c936bfe8465f03167ba6dbfb4c`)

| quantity | value |
|---|---|
| gate | trap04 |
| rule | report only |
| run_score_overall | 0.4875 |
| pass | not recorded on disk |
| run_score_by_condition / nominal | 0.5625 |
| run_score_by_condition / v:lat0 | 0.3187 |
| run_score_by_condition / v:lat20 | 0.5813 |
| attempts | 120 |
| successes | 82 |
| fail_by_rule / task | 38 |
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
| overruns | 1 |
| ticks | 119,971 |
| ball_sustained50ms_N_max | 3.095 |
| ball_peak_N_max_reported | 8.025 |
| episodes | 24 |
| valid | 24 |

**xeng5_physx960_vs_mujoco_seeds1100-1199_10ms**: `/data/jane-hegemon/scratch/jh-l13-dyn/xeng5/out/judge_T04.json` (sha256 `1a02eb57808be8a4e66efb8ea6779b4e79dfaa779ea984ca17dfb0b475dacc59`)

| quantity | value |
|---|---|
| physx_successes | 70 |
| physx_n | 100 |
| physx_in_range | 100 |
| physx_fail_by_rule / task | 30 |
| physx_fail_by_rule / strike | 0 |
| physx_fail_by_rule / self | 0 |
| physx_fail_by_rule / range | 0 |
| physx_fail_by_rule / tipF | 0 |
| physx_fail_by_rule / ballF | 0 |
| mujoco_successes | 69 |
| verdict | PASS (xeng.md 10.1: +0.01, agree 93/100, McNemar p 1.0) |
| missed_ticks_physx | 0 of 99,880 (xeng.md 10.1) |

**mujoco_testbed_reflex3_480Hz**: `/data/jane-hegemon/research/L13/dynamics/reflexes.md` (sha256 `a8a55e792921dd2a3a308d510adefad9b7d7878272a08b272efed70342b7f47b`)

| quantity | value |
|---|---|

**mujoco_testbed_reflex3_480Hz / trap@0ms**: `/data/jane-hegemon/scratch/jh-l13-dyn/reflex3/cards/trap_lat0_r3_s0_sc1.json` (sha256 `4813c5878d7eea5df7f82d43d7a20e7608cc32e85ff0897c78052b32a339835b`)

| quantity | value |
|---|---|
| successes | 71 |
| attempts | 100 |
| missed | 248 |
| joint_range_inside | 100 |
| tick_us / n | 198,511 |
| tick_us / p50 | 8.73 |
| tick_us / p99 | 316.93 |
| tick_us / max | 70008.9 |

**mujoco_testbed_reflex3_480Hz / trap@10ms**: `/data/jane-hegemon/scratch/jh-l13-dyn/reflex3/cards/trap_lat10_r3_s0_sc1.json` (sha256 `0d0691f6b08c46a8186eb2d05f52e2e51b6de10f397ced287e0561f16833555d`)

| quantity | value |
|---|---|
| successes | 70 |
| attempts | 100 |
| missed | 288 |
| joint_range_inside | 100 |
| tick_us / n | 198,511 |
| tick_us / p50 | 9.46 |
| tick_us / p99 | 320.85 |
| tick_us / max | 77355.5 |

**mujoco_testbed_reflex3_480Hz / trap@20ms**: `/data/jane-hegemon/scratch/jh-l13-dyn/reflex3/cards/trap_lat20_r3_s0_sc1.json` (sha256 `b26e57c08b0e8278d6587cc8013a377c3ac5a70e9c04a56418bf5d762fb4a736`)

| quantity | value |
|---|---|
| successes | 68 |
| attempts | 100 |
| missed | 280 |
| joint_range_inside | 100 |
| tick_us / n | 198,511 |
| tick_us / p50 | 9.52 |
| tick_us / p99 | 323 |
| tick_us / max | 110820 |

**mujoco_testbed_reflex3_480Hz / trap@10ms_heldout1000**: `/data/jane-hegemon/scratch/jh-l13-dyn/reflex3/cards/trap_lat10_r3_s1000_sc1.json` (sha256 `b79ebec2fed45feec7b7d1c8b1a2aa5386f7ee5023265792a453394c8776a0c6`)

| quantity | value |
|---|---|
| successes | 74 |
| attempts | 100 |

## 10. Audit, frames and clean re-run
| check | status | detail / source |
|---|---|---|
| contact and force audit | **pass** | /data/jane-hegemon/scratch/jh-l13-dynexam/box/audit_trap04.json: 35 pairs, arm / hand / finger vs table, floor, arm 0.0 mm; xeng5 0 strikes, 0 self, 0 force fails |
| frames looked at | **pass** | /data/jane-hegemon/scratch/jh-l13-dynexam/box/frames_trap0.png, scratch/jh-l13-dyn/xeng5/frames/physx960_trap04.png, scratch/jh-l13-dyn/reflex3/frames/trap_lat10_r3.png |
| clean re-run | **pass** | object rebuilt bit-identical from the clean worktree (reflex3/wt-repro); PhysX re-run per xeng.md 10.3 |

## 11. Latency
- p50 0.0123 ms, p99 0.3568 ms (PhysX lab-server hook, per-attempt median).
- PhysX hook per attempt: p50 median 12.3 us, p99 median 356.8 us, worst attempt p99 436.1 us, worst tick 2669.5 us; budget 2083.3 us

## 12. Known limits and failure modes
- 0 ms scores 0.3187, below 10 ms and 20 ms; cause not diagnosed on disk.
- PhysX ball impact peaks are about 10x lower than MuJoCo's stiff contact (xeng.md 10.1).
- Its own config calls it 'a candidate STAND-IN for the gates only ... never scored' (trap04.json).

## 13. Handoff and selection metadata
- **Library skill slot:** `r1-stop` (arm-paddle-and-library-plan.md 2.1)
- **Preconditions:** ball on the table (z about r_ball), horizontal motion toward the band
- **Exit conditions:** ball stopped (|v| < 0.02 m/s for 1 s) or exited the workspace
- **warm_start supported:** no; blend default 40 ms; verified handoff pairs: none
- **Handoff tests T-H1..T-H4 (240 Hz SkillMux, PhysX 960 Hz):** not run (T-H1 bumpless continuity, T-H2 tracker continuity <= 2 ticks, T-H3 functional chain, T-H4 anti-chatter): SkillMux is designed, not built
- **ABI v1 export:** yes
- **Jane selector compatible:** yes. selectable by metadata; eligible
- **Production selectable** (`nets.select` default): yes

## 14. Provenance
- Built by `docs/reference/factory/tools/build_nets.py` from `/data/jane-hegemon/factory/REGISTRY.json` (entry `r1-arm-stop/rust-trap@0.4`, written by `tools/build_registry.py`).
- Recipe doc: `/data/jane-hegemon/research/L13/dynamics/reflexes.md 0a`.
- Every cited file with its sha256: [SOURCES.md](../../SOURCES.md).
