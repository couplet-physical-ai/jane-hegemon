# Model card: `rust-oracle-1`

rust:oracle@1 (privileged-state straight-line intercept / stop oracle, config c1b)

**Evidence class: `LAB_ARM_PHYSX_960HZ`.** The lab's 6-joint arm in the lab server's PhysX world at 960 Hz (lab-l13 9ddb6bf, T1350): the reported / filmed truth.

Registry id `r1-arm-stop/rust-oracle@1` · skill `r1-arm-stop` · row class `compiled_reference` · claim status **reference-only** · registry status `reference_only` · eligible no · debug only no · in Jane's library no

Skill overview: [cards/r1-arm-stop-physx-reflexes.md](../r1-arm-stop-physx-reflexes.md) · registry: [REGISTRY.md](../../REGISTRY.md) · pipeline: [PIPELINE.md](../../PIPELINE.md)

## 1. Skill and evidence class
- **Skill:** `r1-arm-stop`. Bring the tool into a rolling ball's path, give way on contact, hold the ball at rest inside the band for 1 s within the 4 s attempt.
- **Evidence class:** `LAB_ARM_PHYSX_960HZ`. The lab's 6-joint arm in the lab server's PhysX world at 960 Hz (lab-l13 9ddb6bf, T1350): the reported / filmed truth.
- **Claim status:** reference-only. privileged reference; its gate numbers meet the G-D5 bar but no acceptance line was found on disk
- **Why not eligible:** privileged: exact ball state and exact rolling deceleration, which no candidate gets; reference line for gate G-D5, never exposed to Jane (oracle.json 'what')

## 2. Engine, embodiment and stage
- **Engine:** `physx-960` (physx), physics 960 Hz; tick rate 240 Hz.
- **Embodiment:** `lab-arm-6dof-gripper`: lab-arm-6dof (left arm, closed gripper).
- **Stage / world:** lab server PhysX world at 960 Hz, lab line lab-l13 @ 9ddb6bf, task package T1350 (package sha256 29569164...ba83), left arm with the closed gripper, 28 mm 26 g stone ball, reset tier recreate

## 3. Architecture and exact parameter count
- **Architecture:** compiled Rust reflex (crate jl-dyn-reflexes on jl-dyn-core), called through the pyo3 abi3 / C ABI v1 (obs 136 f64 -> cmd 20 f64) on every control tick
- **Parameter count:** not applicable: a compiled planner, no learned weights.
- **object:** `/data/jane-hegemon/scratch/jh-l13-dynexam/src-b2a9e632/tasks/T1350/ref/oracle_rs.abi3.so` sha256 `5870984cbd27cd62c27dd50db1911d1dfa35065472138826d0b816b1bab8ff37`
- **config:** `/data/jane-hegemon/scratch/jh-l13-dynexam/src-b2a9e632/tasks/T1350/ref/oracle.json` sha256 `8f45d07aac0e58ddb0a567c09248689c6eaac8a527ae4a4e9393a2cc9361c6a1`
- **Built from:** dyn-reflex 3231bb0 + oracle patch (scratch/jh-l13-dyn-oracle/oracle.patch); jane-hegemon main b2a9e632 tree (scratch/jh-l13-dynexam/src-b2a9e632)

## 4. Inputs, outputs and action interface
- **Inputs:** ABI v1 obs[136] f64: time, q / dq / tau for 6 joints, gripper, wrist F/T, cue[8], up to 16 tracker samples (capture time, arrival time, xyz, sigma) (research/L13/dynamics/runtime.md, P-3)
- **Outputs:** ABI v1 cmd[20] f64: q, dq, tau_ff for 6 joints plus gripper q / tau, into the unchanged MIT servo law; status 0 = new command, 1 = hold, < 0 = error; a missed tick holds the last command
- **Action interface (controls layer):** planner constraints in the controls layer only (FK, IK, clearance, joint reference ranges, inverse-dynamics torque check); nothing is clamped in the model, the simulator or the lab server (D103)

## 5. Teacher
none: it IS the privileged reference (exact ball state and exact rolling deceleration; an exact 240 Hz tracker). It is the teacher-class line the learned students are measured against.

## 6. Recipe and exact train command
- **Algorithm:** none (hand-written privileged planner, tuned on non-gate dev seeds only, Amendment 26)
- **Code commit:** dyn-reflex 3231bb0 + oracle patch
- **Command provenance:** no training; build line not recorded in the factory sources (object built from dyn-reflex 3231bb0 + scratch/jh-l13-dyn-oracle/oracle.patch)
- **Doc:** /data/jane-hegemon/research/L13/dynamics/r1-exam.md section 4

```
# no training run. Build: dyn-reflex 3231bb0 + oracle.patch, crate jl-dyn-reflexes (build line not recorded)
```

## 7. Data, samples and wall clock
- Not applicable: a compiled reflex has no training data and no training run. Its numbers come from the judge cards in section 9.

## 8. Checkpoint and weights sha256
- **Path:** `/data/jane-hegemon/scratch/jh-l13-dynexam/src-b2a9e632/tasks/T1350/ref/oracle_rs.abi3.so`
- **sha256:** `5870984cbd27cd62c27dd50db1911d1dfa35065472138826d0b816b1bab8ff37`

## 9. Judge card numbers
T1350 run score (1/2 mean + 1/2 worst 2 of 5), 24 episodes = 120 attempts: nominal 10 ms 0.7812, 0 ms 0.65, 20 ms 0.6937.

**gate_24**: `/data/jane-hegemon/scratch/jh-l13-dynexam/box/oracle_c1_24.json` (sha256 `93530b42770b63d328968f3aef3c8cb49b6e49444cd91d7ac7a7210f93316af7`)

| quantity | value |
|---|---|
| seeds | [980000, 980087] |
| episodes | 24 |
| valid | 24 |
| attempts | 120 |
| successes | 100 |
| run_score_by_condition / nominal | 0.7812 |
| run_score_by_condition / v:lat0 | 0.65 |
| run_score_by_condition / v:lat20 | 0.6937 |
| run_score_overall | 0.7083 |
| fail_by_rule / task | 20 |
| fail_by_rule / strike | 0 |
| fail_by_rule / self | 0 |
| fail_by_rule / range | 0 |
| fail_by_rule / tipF | 0 |
| fail_by_rule / ballF | 0 |
| fail_by_rule / missed | 0 |
| fail_by_rule / overrun | 0 |
| missed_ticks | 0 |
| overruns | 2 |
| ticks | 119,971 |
| joint_range_max_excess_deg | 0 |
| ball_peak_N_max_reported | 27.143 |
| ball_sustained50ms_N_max | 14.477 |
| engine | ["physx-960"] |
| lab_commit | ["9ddb6bf"] |
| reflex_reports | ["rust:oracle@1"] |
| package_sha256 | ["29569164d3b0cd510120f538de90e58740a6c8fc2bbb77ed019f92717415ba83"] |
| reset_tier | ["recreate"] |
| per_attempt_reflex_p99_us / median | 287.3 |
| per_attempt_reflex_p99_us / max | 1424.1 |

**generalization_24**: `/data/jane-hegemon/scratch/jh-l13-dynexam/box/oracle_gen_24.json` (sha256 `22cc6fbf1547c8f8ea936977469792526a055c5d43c8b964d6ef903d9633a7a4`)

| quantity | value |
|---|---|
| seeds | [982000, 982087] |
| episodes | 24 |
| valid | 24 |
| attempts | 120 |
| successes | 99 |
| run_score_by_condition / nominal | 0.8688 |
| run_score_by_condition / v:lat0 | 0.4938 |
| run_score_by_condition / v:lat20 | 0.8125 |
| run_score_overall | 0.725 |
| fail_by_rule / task | 21 |
| fail_by_rule / strike | 0 |
| fail_by_rule / self | 0 |
| fail_by_rule / range | 0 |
| fail_by_rule / tipF | 0 |
| fail_by_rule / ballF | 0 |
| fail_by_rule / missed | 0 |
| fail_by_rule / overrun | 0 |
| missed_ticks | 0 |
| overruns | 1 |
| ticks | 119,911 |
| joint_range_max_excess_deg | 0 |
| ball_peak_N_max_reported | 6.884 |
| ball_sustained50ms_N_max | 2.242 |
| engine | ["physx-960"] |
| lab_commit | ["9ddb6bf"] |
| reflex_reports | ["rust:oracle@1"] |
| package_sha256 | ["29569164d3b0cd510120f538de90e58740a6c8fc2bbb77ed019f92717415ba83"] |
| reset_tier | ["recreate"] |
| per_attempt_reflex_p99_us / median | 301.3 |
| per_attempt_reflex_p99_us / max | 1264.5 |

**twin_precheck_c1b**: `/data/jane-hegemon/scratch/jh-l13-dyn-oracle/REPORT_c1b.md` (sha256 `82def55d08a0dbbc05790c38902d026eb549d876e221bc64123d90b84c94bf80`)

| quantity | value |
|---|---|
| values | nominal 34/40 attempts 0.7375, v:lat0 0.5938, v:lat20 0.5938 (MuJoCo twin, aarch64 workstation) |

## 10. Audit, frames and clean re-run
| check | status | detail / source |
|---|---|---|
| contact and force audit | **pass** | 35 body pairs, /data/jane-hegemon/scratch/jh-l13-dynexam/box/audit_oracle_c1.json and audit_oracle_gen.json: every arm / hand / finger pair vs table, floor, arm 0.0 mm; the script's '0 clean' comes from the by-design 6.12 mm finger-finger hull pair and the listed zero-pose link5-hand overlap |
| frames looked at | **not on disk** | no frame sheet for the oracle runs; per-tick arm states in box/x_oracle_c1_*/arm/*.npz; 16 HD PhysX 960 Hz plates replayed from its audited trajectories (PLATES-MANIFEST.md) |
| clean re-run | **not on disk** | no clean re-run record found in the factory sources |

## 11. Latency
- p50 0.0084 ms, p99 0.2873 ms (PhysX lab-server hook, per-attempt median).
- PhysX hook per attempt: p50 median 8.4 us, p99 median 287.3 us, worst attempt p99 1424.1 us, worst tick 3033.0 us; budget 2083.3 us

## 12. Known limits and failure modes
- Privileged: never a deployable skill, never shown to Jane.
- Sits at the task's geometric cap: no straight-line stop can score above 0.7812 nominal (5 of 40 nominal paths never enter the band; prereg Amendment 25).
- Weak at 0 ms on fresh seeds (0.4938 vs 0.8688 nominal).
- Worst tick 3.0 ms exceeds the 2.08 ms budget; 2 overruns in 119,971 ticks.

## 13. Handoff and selection metadata
- **Library skill slot:** `r1-stop` (arm-paddle-and-library-plan.md 2.1)
- **Preconditions:** ball on the table (z about r_ball), horizontal motion toward the band
- **Exit conditions:** ball stopped (|v| < 0.02 m/s for 1 s) or exited the workspace
- **warm_start supported:** no; blend default 40 ms; verified handoff pairs: none
- **Handoff tests T-H1..T-H4 (240 Hz SkillMux, PhysX 960 Hz):** not run (T-H1 bumpless continuity, T-H2 tracker continuity <= 2 ticks, T-H3 functional chain, T-H4 anti-chatter): SkillMux is designed, not built
- **ABI v1 export:** yes
- **Jane selector compatible:** yes. selectable by metadata; not eligible: privileged: exact ball state and exact rolling deceleration, which no candidate gets; reference line for gate G-D5, never exposed to Jane (oracle.json 'what')
- **Production selectable** (`nets.select` default): no

## 14. Provenance
- Built by `docs/reference/factory/tools/build_nets.py` from `/data/jane-hegemon/factory/REGISTRY.json` (entry `r1-arm-stop/rust-oracle@1`, written by `tools/build_registry.py`).
- Recipe doc: `/data/jane-hegemon/research/L13/dynamics/r1-exam.md section 4`.
- Every cited file with its sha256: [SOURCES.md](../../SOURCES.md).
