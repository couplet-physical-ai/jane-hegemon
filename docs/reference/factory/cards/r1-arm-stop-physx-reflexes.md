# Model card: R1 rolling-ball stop, compiled reflexes on the lab arm in PhysX 960 Hz

**Evidence class: LAB_ARM_PHYSX_960HZ** (official judgment: lab line `lab-l13` @ `9ddb6bf`, task package T1350).
Registry ids: `r1-arm-stop/rust-oracle@1`, `r1-arm-stop/fr-dyn-r1`, `r1-arm-stop/rust-trap@0.4`.
<!-- nets:per-net-cards begin (tools/build_nets.py) -->
## Per-net model cards

Each net on this skill has its own card (architecture, exact train command, weights sha256, judge numbers, audit / frames / clean re-run status, handoff metadata):

- [`rust-oracle-1`](nets/rust-oracle-1.md): `LAB_ARM_PHYSX_960HZ`, reference-only
- [`fr-dyn-r1`](nets/fr-dyn-r1.md): `LAB_ARM_PHYSX_960HZ`, accepted
- [`rust-trap-0.4`](nets/rust-trap-0.4.md): `LAB_ARM_PHYSX_960HZ`, accepted

Registry: [REGISTRY.md](../REGISTRY.md) · pipeline: [PIPELINE.md](../PIPELINE.md)
<!-- nets:per-net-cards end -->

## 1. Purpose and skill
A ball rolls across the table toward the arm. The arm brings its closed fingers into the ball's path and gives way on
contact. The ball must come to rest inside the band (x 0.25-0.50 m, |y| ≤ 0.25 m) and stay there for 1.0 s, all
within the 4.0 s attempt. Three compiled implementations are carded:

| implementation | role | eligible for selection |
|---|---|---|
| `rust:oracle@1` (config c1b) | privileged reference ("what is possible"): exact ball state and exact rolling deceleration | no (reference only, never exposed to Jane) |
| FR-dyn/R1 | frozen classical baseline: the `rust:trap@0.4` object with modest settings (tracker only, gravity-only fit, 0.1 s window, rigid stop, fixed 10 ms offset) | no (gate baseline) |
| `rust:trap@0.4` | the carded stop reflex: tracker only, three contact faces, every pose inside the joint reference ranges | yes (meets the evidence bar; not in Jane's library) |

## 2. Embodiment and physics engine
- The lab's 6-joint left arm with the closed gripper, in the lab server's PhysX world at **960 Hz** (`lab-l13`
  `9ddb6bf`).
- The stone ball is 28 mm and 26 g, with the lab's rolling-resistance law (c_rr 0.005).
- Self contact is judged from saved states (rule `self`). The full episode reset is the `recreate` tier. The xeng5
  pair below ran with arm self-collision on (both link6 hulls).
- The reflex is called by the lab-server hook at **240 Hz**. The budget is half a tick, 2,083 us.
- The tracker is 200 Hz with 20 ms of delay; the oracle gets an exact tracker at 240 Hz.
- Action latency: 10 ms (nominal), 0 ms (`v:lat0`) or 20 ms (`v:lat20`).

## 3. Architecture and compute
- **Code.** Rust, crate `runtime/crates/jl-dyn-reflexes` on `jl-dyn-core`, dyn-reflex branch `jh-l13-dyn-reflex` @
  `3231bb0`. It is built with the floor's staged toolchain `rust-989d3b5662b6` (`cargo zigbuild --release --offline`,
  x86_64 glibc 2.28) and called through the pyo3 abi3 / C ABI v1 (obs 136 f64, cmd 20 f64).
- **Planner.** Forward kinematics, IK, a clearance check, a joint-range check and inverse dynamics. These are planner
  constraints only; nothing is clamped in the model or the server.
- **Objects** (sha256):
  - `oracle_rs.abi3.so` `5870984cbd27cd62c27dd50db1911d1dfa35065472138826d0b816b1bab8ff37`, used by `rust:oracle@1`.
  - `jldyn_rs.abi3.so` `852455026ba047526ef533c4830740e43ca00013fc00ff4bbb582b102d54626a`, used by `rust:trap@0.4` and
    FR-dyn. It was rebuilt bit-identical from the clean worktree.
  - Both are in `scratch/jh-l13-dynexam/src-b2a9e632/tasks/T1350/ref/`, the copy of the jane-hegemon main `b2a9e632`
    tree.
- **Per-tick cost in PhysX** (lab-server hook, median over 120 attempts, from `rows.jsonl`):

| | p50 | p99 | worst attempt p99 | worst tick | overruns / ticks | missed ticks |
|---|---|---|---|---|---|---|
| `rust:oracle@1` | 8.4 us | 287.3 us | 1,424 us | 3,033 us | 2 / 119,971 | 0 |
| FR-dyn/R1 | 12.7 us | 377.3 us | 455 us | 2,390 us | 3 / 119,971 | 0 |
| `rust:trap@0.4` | 12.3 us | 356.8 us | 436 us | 2,670 us | 1 / 119,971 | 0 |

## 4. Inputs, outputs and action interface
- **Input (obs[136], f64):** time, q / dq / tau for 6 joints, gripper, wrist F/T, cue[8], and up to 16 tracker samples
  (capture time, arrival time, xyz, sigma).
- **Output (cmd[20]):** q, dq and tau_ff for 6 joints, plus gripper q / tau, into the unchanged MIT servo law.
- **Status:** 0 = new command, 1 = hold, < 0 = error. A missed tick holds the last command.
- Spec: `research/L13/dynamics/runtime.md` (P-3).

## 5. Audited performance (24 episodes = 120 attempts per card; run score = ½ mean + ½ worst 2 of 5)

| card | nominal (10 ms) | 0 ms | 20 ms | overall | successes | strike / self / range / tipF / ballF / missed / overrun fails |
|---|---|---|---|---|---|---|
| `rust:oracle@1`, gate seeds 980000-980087 | **0.7812** | 0.6500 | 0.6937 | 0.7083 | 100 / 120 | 0 / 0 / 0 / 0 / 0 / 0 / 0 |
| `rust:oracle@1`, fresh seeds 982000-982087 (report only) | **0.8688** | 0.4938 | 0.8125 | 0.7250 | 99 / 120 | all 0 |
| FR-dyn/R1 | 0.4062 | 0.3688 | 0.4250 | 0.4000 | 71 / 120 | all 0 |
| `rust:trap@0.4` | 0.5625 | 0.3187 | 0.5813 | 0.4875 | 82 / 120 | all 0 |

- **Joint ranges:** 120 / 120 inside on every card, max excess 0.0 deg.
- **Ball forces:** the sustained 50 ms ball force is judged at 69 N; the maxima were 14.5 / 2.2 / 1.1 / 3.1 N. The
  ball impact peak is reported, not judged; the maxima were 27.1 / 6.9 / 12.1 / 8.0 N.
- **G-D5 (prereg Amendments 22 / 25 / 26).** The bar is nominal ≥ 0.60 and ≥ FR-dyn + 0.15 (0.5562), with 0
  violations and ≤ 1 % missed ticks. The oracle's file numbers meet it. No acceptance line from Hegemon or the overseer
  was found on disk. The nominal 0.7812 equals Amendment 25's geometric cap for any straight-line stop on unchanged
  T1350.
- **Second PhysX card for `rust:trap@0.4`** (xeng5, seeds 1100-1199, 10 ms): PhysX **70 / 100** vs MuJoCo twin
  69 / 100. All 100 attempts were in range, with 0 strikes, 0 self, 0 force fails and 0 missed ticks in 99,880. The
  engines agreed on 93 / 100 and McNemar p = 1.0, a PASS (`research/L13/dynamics/xeng.md` 10.1).
- **Contact audit** (35 pairs; `box/audit_{oracle_c1,oracle_gen,frdyn,trap04}.json`):
  - Every arm, hand or finger pair against the table, the floor or the arm itself: 0.0 mm.
  - The script's "0 clean" comes from the gripper's own finger-finger hull pair (excluded by ruling; it overlaps
    6.12 mm by design and is crossed in 120 / 120 attempts) and from the listed zero-pose link5-hand overlap
    (11.9 mm).
  - Ball-floor depths come from balls that rolled off the table (there is no ground under the cell). All of those
    attempts failed.
- **Frame sheets:**
  - `scratch/jh-l13-dynexam/box/frames_trap0.png` (looked at: the fingers meet the ball, the arm stays clear of the
    table, J4 / J6 inside their ranges).
  - `box/frames_frdyn0.png` and `scratch/jh-l13-dyn/xeng5/frames/physx960_trap04.png`.
  - **None for the oracle runs.** Their arm states are saved in `box/x_oracle_c1_*/arm/*.npz`.

## 6. Known limits and failure modes
- **The task sets a ceiling.** 5 of 40 nominal ball paths never enter the band. No straight-line stop can score
  above 0.7812 nominal, and the oracle sits at that cap.
- **The oracle is privileged.** It is not a deployable skill and was never shown to Jane.
- **The oracle is weak at 0 ms on fresh seeds** (0.4938, against 0.8688 nominal). Its tuning used non-gate dev seeds
  only.
- **`rust:trap@0.4` at 0 ms scores 0.3187**, below its 10 ms and 20 ms scores. The cause is not diagnosed on disk.
- **Failures are task failures.** Every failed attempt on these cards fails the `task` rule only, never a safety
  rule. In xeng5 the discordant seeds were band-edge, hold-time and fall-off edges (xeng.md 10.1).
- **PhysX and MuJoCo impacts differ.** The PhysX contact report gives ball impact peaks about 10 times lower than
  MuJoCo's stiff contact (xeng.md 10.1).
- **Overruns are rare.** There were 1 to 3 per 119,971 ticks. The worst tick (3.0 ms) exceeds the 2.08 ms budget.

## 7. Reproduction
Plans are in `scratch/jh-l13-dynexam/plans/` (`oracle_c1.{0,1}.json`, `oracle_gen.{0,1}.json`, `frdyn.{0,1}.json`,
`trap04.{0,1}.json`). The run and judge commands are in `research/L13/dynamics/r1-exam.md` section 4:
```
R=scripts/dyn-boxgate.sh; $R ship <box> <sha>; $R run <box> <sha> <tag> <plan.json>; $R pull <box> <tag>
timeout 600 python3 -m tasks.kit.dyn.gates verdict --gate oracle <box dir>/<tag>0 <box dir>/<tag>1 --json <out>
```
For the xeng5 pair, see `research/L13/dynamics/xeng.md` 10.3.

## 8. Provenance
| file | sha256 |
|---|---|
| `scratch/jh-l13-dynexam/box/oracle_c1_24.json` | `93530b42770b63d328968f3aef3c8cb49b6e49444cd91d7ac7a7210f93316af7` |
| `scratch/jh-l13-dynexam/box/oracle_gen_24.json` | `22cc6fbf1547c8f8ea936977469792526a055c5d43c8b964d6ef903d9633a7a4` |
| `scratch/jh-l13-dynexam/box/frdyn_24.postfix.json` | `5b2631021c7db4d2a5db01e4fed32734cf0a5e45fe51f0863fd11275760fd219` |
| `scratch/jh-l13-dynexam/box/trap04_24.postfix.json` | `779be24e7df926b47666daa761312240cf7bd0c936bfe8465f03167ba6dbfb4c` |
| `scratch/jh-l13-dynexam/box/audit_oracle_c1.json` | `60fcbdfdcd2750c646f42c2ff9acdca118ade8eda9d5bf05ffab53578256a188` |
| `scratch/jh-l13-dynexam/box/audit_oracle_gen.json` | `67bdac5b8daed7378f3f8b704c0ed27de9ef411fd6420de3fe7a0a2349240639` |
| `scratch/jh-l13-dynexam/box/audit_frdyn.json` | `38623ddb945324a7bb01e2e3edc1e171aa3c073b655624a136bafb3109ce733f` |
| `scratch/jh-l13-dynexam/box/audit_trap04.json` | `0ac684e4bb0a36a3eda29fdb9f2404781b675261143382daba83e7957056d316` |
| `…/src-b2a9e632/tasks/T1350/ref/oracle.json` | `8f45d07aac0e58ddb0a567c09248689c6eaac8a527ae4a4e9393a2cc9361c6a1` |
| `…/src-b2a9e632/tasks/T1350/ref/frdyn.json` | `10bd11ee30320209ee75875f4123681a01a3ae5f7246e4fa27dcb405f297aed2` |
| `…/src-b2a9e632/tasks/T1350/ref/trap04.json` | `525ae0a6938f51b90d3f005d22079feed17f9107549f796b526a14d99b2f60e0` |

Package sha256 (in every result row): `29569164d3b0cd510120f538de90e58740a6c8fc2bbb77ed019f92717415ba83`. All other
hashes are in `factory/SOURCES.md`.
