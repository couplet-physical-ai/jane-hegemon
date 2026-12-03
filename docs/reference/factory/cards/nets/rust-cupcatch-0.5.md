# Model card: `rust-cupcatch-0.5`

rust:cupcatch@0.5 (compiled cup catch of tossed balls, lob and hard tosses)

**Evidence class: `LAB_ARM_MUJOCO`.** The lab arm's model in MuJoCo (the second engine). Not a PhysX result; never caption it as PhysX 960 Hz.

Registry id `r2-arm-cup-catch/rust-cupcatch@0.5` · skill `r2-arm-cup-catch` · row class `compiled_reference` · claim status **accepted** · registry status `verified_mujoco_only` · eligible yes · debug only no · in Jane's library no

Skill overview: [cards/r2-arm-cup-catch.md](../r2-arm-cup-catch.md) · registry: [REGISTRY.md](../../REGISTRY.md) · pipeline: [PIPELINE.md](../../PIPELINE.md)

## 1. Skill and evidence class
- **Skill:** `r2-arm-cup-catch`. Move a cup under a tossed ball, give way on impact, keep the ball in the cup until it is still for 1 s.
- **Evidence class:** `LAB_ARM_MUJOCO`. The lab arm's model in MuJoCo (the second engine). Not a PhysX result; never caption it as PhysX 960 Hz.
- **Claim status:** accepted. accepted by Hegemon 12:03Z Dec 2 (reflexes.md 0a), MuJoCo only: the cup pair is not possible in PhysX yet (BOARD.md 13:46Z Dec 2)

## 2. Engine, embodiment and stage
- **Engine:** `mujoco` (mujoco), physics 4,800 Hz; tick rate 480 Hz.
- **Embodiment:** `lab-arm-6dof-democup`: lab-arm-6dof with cup tool.
- **Stage / world:** dyn MuJoCo test bed, lab arm MJCF (demo scene jldyn/demo_a6c8c0e), self-collision on, physics 4.8 kHz, 480 Hz ticks in deadline mode, nominal tracker 200 Hz / 20 ms / 2 mm

## 3. Architecture and exact parameter count
- **Architecture:** compiled Rust reflex (crate jl-dyn-reflexes on jl-dyn-core), called through the pyo3 abi3 / C ABI v1 (obs 136 f64 -> cmd 20 f64) on every control tick
- **Parameter count:** not applicable: a compiled planner, no learned weights.
- **object:** `/data/jane-hegemon/scratch/jh-l13-dyn/reflex3/lib/jldyn_rs.abi3.so` sha256 `d9661bba643c7d5b10eae8562e3c054b30a1400871e2853596a8c870416d3fc4`
- **Built from:** dyn-reflex branch jh-l13-dyn-reflex @ 3231bb0, lib jldyn_rs.abi3.so (reflex3 build)

## 4. Inputs, outputs and action interface
- **Inputs:** ABI v1 obs[136] f64: time, q / dq / tau for 6 joints, gripper, wrist F/T, cue[8], up to 16 tracker samples (capture time, arrival time, xyz, sigma) (research/L13/dynamics/runtime.md, P-3)
- **Outputs:** ABI v1 cmd[20] f64: q, dq, tau_ff for 6 joints plus gripper q / tau, into the unchanged MIT servo law; status 0 = new command, 1 = hold, < 0 = error; a missed tick holds the last command
- **Action interface (controls layer):** planner constraints in the controls layer only (FK, IK, clearance, joint reference ranges, inverse-dynamics torque check); nothing is clamped in the model, the simulator or the lab server (D103)

## 5. Teacher
none: hand-written compiled cup catch (incremental catch-point search, per-plan torque check, latency-aware command for t + L, poses inside the joint reference ranges).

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
- **Path:** `/data/jane-hegemon/scratch/jh-l13-dyn/reflex3/lib/jldyn_rs.abi3.so`
- **sha256:** `d9661bba643c7d5b10eae8562e3c054b30a1400871e2853596a8c870416d3fc4`

## 9. Judge card numbers
Lob toss success, MuJoCo test bed, seeds 0-99, every attempt counted: 0 ms 79 / 100, 10 ms 75 / 100, 20 ms 71 / 100; held-out 1000-1099 at 10 ms 76 / 100. Hard toss 15-17 / 100.

**mujoco_testbed_reflex3_480Hz**: `/data/jane-hegemon/research/L13/dynamics/reflexes.md` (sha256 `a8a55e792921dd2a3a308d510adefad9b7d7878272a08b272efed70342b7f47b`)

| quantity | value |
|---|---|

**mujoco_testbed_reflex3_480Hz / lob@0ms**: `/data/jane-hegemon/scratch/jh-l13-dyn/reflex3/cards/lob_lat0_r3_s0_sc1.json` (sha256 `44800c04306b21e2e8617dd14c16c9714deda10ca3f8b66db8387b56706f6ea4`)

| quantity | value |
|---|---|
| successes | 79 |
| attempts | 100 |
| missed | 140 |
| joint_range_inside | 100 |
| tick_us / n | 199,755 |
| tick_us / p50 | 6.76 |
| tick_us / p99 | 127.75 |
| tick_us / max | 82615.8 |

**mujoco_testbed_reflex3_480Hz / lob@10ms**: `/data/jane-hegemon/scratch/jh-l13-dyn/reflex3/cards/lob_lat10_r3_s0_sc1.json` (sha256 `5f1869857beb391d0c575203d3ffa448c74ba5509d9e5a037eb06bcc603dd95e`)

| quantity | value |
|---|---|
| successes | 75 |
| attempts | 100 |
| missed | 176 |
| joint_range_inside | 100 |
| tick_us / n | 199,755 |
| tick_us / p50 | 6.42 |
| tick_us / p99 | 127.04 |
| tick_us / max | 74098 |

**mujoco_testbed_reflex3_480Hz / lob@20ms**: `/data/jane-hegemon/scratch/jh-l13-dyn/reflex3/cards/lob_lat20_r3_s0_sc1.json` (sha256 `3bac0879cb76361bd8d813b1af7e3f936789c1b6cd08fc9db36f0e8fd8f617c3`)

| quantity | value |
|---|---|
| successes | 71 |
| attempts | 100 |
| missed | 137 |
| joint_range_inside | 100 |
| tick_us / n | 199,755 |
| tick_us / p50 | 6.2 |
| tick_us / p99 | 125.27 |
| tick_us / max | 61277.2 |

**mujoco_testbed_reflex3_480Hz / lob@10ms_heldout1000**: `/data/jane-hegemon/scratch/jh-l13-dyn/reflex3/cards/lob_lat10_r3_s1000_sc1.json` (sha256 `1266e51b7b47259aede03c4398302725aad92b5085be0ab65e2e9e7345a4ce02`)

| quantity | value |
|---|---|
| successes | 76 |
| attempts | 100 |

**mujoco_testbed_reflex3_480Hz / hard@0ms**: `/data/jane-hegemon/scratch/jh-l13-dyn/reflex3/cards/hard_lat0_r3_s0_sc1.json` (sha256 `5fee61c213d3e121c1fb5572dacb8dfe3b40464a1aeb5d7b9e5f4546825cf6bc`)

| quantity | value |
|---|---|
| successes | 16 |
| attempts | 100 |
| missed | 117 |
| joint_range_inside | 100 |
| tick_us / n | 136,776 |
| tick_us / p50 | 9.94 |
| tick_us / p99 | 124.19 |
| tick_us / max | 75031.5 |

**mujoco_testbed_reflex3_480Hz / hard@10ms**: `/data/jane-hegemon/scratch/jh-l13-dyn/reflex3/cards/hard_lat10_r3_s0_sc1.json` (sha256 `8fee4d6e3176c8f20c8ff0f88e267f0e721cf21dc5554675a916a25e7173d015`)

| quantity | value |
|---|---|
| successes | 15 |
| attempts | 100 |
| missed | 99 |
| joint_range_inside | 100 |
| tick_us / n | 136,776 |
| tick_us / p50 | 9.55 |
| tick_us / p99 | 123.05 |
| tick_us / max | 95046.5 |

**mujoco_testbed_reflex3_480Hz / hard@20ms**: `/data/jane-hegemon/scratch/jh-l13-dyn/reflex3/cards/hard_lat20_r3_s0_sc1.json` (sha256 `9e8924e0022acf43e505263442714c92abf5d0d11d596347548f66dc79afb259`)

| quantity | value |
|---|---|
| successes | 16 |
| attempts | 100 |
| missed | 88 |
| joint_range_inside | 100 |
| tick_us / n | 136,776 |
| tick_us / p50 | 8.9 |
| tick_us / p99 | 120.64 |
| tick_us / max | 60475.6 |

**mujoco_testbed_reflex3_480Hz / hard@10ms_heldout1000**: `/data/jane-hegemon/scratch/jh-l13-dyn/reflex3/cards/hard_lat10_r3_s1000_sc1.json` (sha256 `bf0f3da3f67fdfb00bf2189d3f8d047e58794e52a64f2e75cdcb270b985a4380`)

| quantity | value |
|---|---|
| successes | 17 |
| attempts | 100 |

## 10. Audit, frames and clean re-run
| check | status | detail / source |
|---|---|---|
| contact and force audit | **pass** | dyn/audit/contact_audit.py @ 33235c0, 45 body pairs, every physics step: no no-contact arm pair > 1 mm except the excluded finger-finger pair; arm / hand / cup vs table 0 attempts within 1 mm; sustained ball force <= 26.5 N (judged at 69 N) (reflexes.md 0a) |
| frames looked at | **pass** | scratch/jh-l13-dyn/reflex3/frames/lob_lat10_r3.png, hard_lat10_r3.png |
| clean re-run | **pass** | clean worktree of 3231bb0: lob 74 (card 75, one seed differs), hard 14 (card 15) |

## 11. Latency
- p50 0.0064 ms, p99 0.127 ms (MuJoCo test bed tick, lob 10 ms).

## 12. Known limits and failure modes
- No PhysX card.
- Hard toss is weak (15-17 / 100): the torque check from arm-clear poses, not the joint range.
- 75 / 100 on the lob toss with the demo cup at 10 ms.

## 13. Handoff and selection metadata
- **Library skill slot:** `r2-catch` (arm-paddle-and-library-plan.md 2.1)
- **Preconditions:** airborne ball (z > 0.06 m) on a downward / incoming arc into reach
- **Exit conditions:** ball captured and settled in the cup, or missed
- **warm_start supported:** no; blend default 40 ms; verified handoff pairs: none
- **Handoff tests T-H1..T-H4 (240 Hz SkillMux, PhysX 960 Hz):** not run (T-H1 bumpless continuity, T-H2 tracker continuity <= 2 ticks, T-H3 functional chain, T-H4 anti-chatter): SkillMux is designed, not built
- **ABI v1 export:** yes
- **Jane selector compatible:** yes. selectable by metadata; eligible
- **Production selectable** (`nets.select` default): yes

## 14. Provenance
- Built by `docs/reference/factory/tools/build_nets.py` from `/data/jane-hegemon/factory/REGISTRY.json` (entry `r2-arm-cup-catch/rust-cupcatch@0.5`, written by `tools/build_registry.py`).
- Recipe doc: `/data/jane-hegemon/research/L13/dynamics/reflexes.md 0a`.
- Every cited file with its sha256: [SOURCES.md](../../SOURCES.md).
