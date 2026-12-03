# Neural Net Factory: release fact sheet

For the Jane release video (pitch v6, OCL `877c926f`) and the `introducing-jane` paper (PR #84). Built 2026-12-03
from files on disk. Every claim below carries its source file and an audit status. Full hashes are in `SOURCES.md`;
the per-skill details are in `REGISTRY.md`, `REGISTRY.json` and `cards/`.

**Three evidence classes. Never mix them in one sentence, one caption or one chart:**

| class | caption label to use | what it is |
|---|---|---|
| Lab arm, PhysX 960 Hz | "lab arm, PhysX 960 Hz" | the lab's 6-joint arm in the lab server's PhysX world, lab line `lab-l13` `9ddb6bf`, package T1350. **The official judgment** |
| Lab arm, MuJoCo | "lab arm model in MuJoCo (second engine)" | the same arm's model in the other engine. Not a PhysX result |
| Stand-in stage | "stand-in 3-axis stage, internal development benchmark" | a 3-axis Cartesian stage in MuJoCo. **Stand-in, internal debug only** (Felipe, 04:45Z Dec 3). Never the lab arm |

---

## 1. What the factory is

| # | claim (ready to use) | number | source | status |
|---|---|---|---|---|
| F1 | Each dynamic skill has its own small controller. Some are compiled Rust reflexes called on every control tick; the others are compact learned neural policies. | 34 registered implementations over 6 skills: 4 compiled, 30 learned | `factory/REGISTRY.json` (built by `factory/tools/build_registry.py`) | factory inventory, every entry traced to a card file |
| F2 | The learned policies are small MLPs: two hidden layers of 256 tanh units and linear outputs, with about 86,000-107,000 parameters each. | 86,277 (R4 slow) to 106,501 (R4 mid / fast); wall rally 103,941 | weights read from each `policy.pt` / `warm_start.pt` (sha256 in `REGISTRY.json`); layout from `dyn/train/dyntrain/ppo.py` | measured from the checkpoints |
| F3 | One forward pass takes tens of microseconds on one CPU core. | wall rally, in loop: 70.2 us median, 85.9 us p99 (PyTorch, 825 real ticks). Factory bench, numpy: 25-29 us p50, ≤ 43 us p99 for the stand-in nets; one R2-arm net reached 88 us p99 | MANIFEST `/data/jane-film/dynamics/plates/MANIFEST.md` `## net`; `REGISTRY.json` `net.bench` | in-loop figure audited by jh-l13-film-net; bench measured by the factory on the shared devbox |
| F4 | Compiled reflexes run inside the lab server's control tick, well under budget. | PhysX hook at 240 Hz: p50 8.4-12.7 us; p99 287-377 us (median over attempts) against a 2,083 us budget | `scratch/jh-l13-dynexam/box/*/{oracle_c1,frdyn,trap}*/**/rows.jsonl` (`hook.p50_us`, `hook.p99_us`) | read from the PhysX runs |
| F5 | Learned policies decide at 50 Hz, compiled reflexes tick at 240-480 Hz, and physics runs at 960 Hz (PhysX) or 2-4.8 kHz (MuJoCo). Typical per-tick cost is well under 1 ms. | the median attempt's p99 is ≤ 0.38 ms in PhysX. The worst attempt's p99 was 1.42 ms (oracle) and the worst single tick 3.0 ms; there were 1-3 overruns per 120k ticks, all under the 1 % rule | `REGISTRY.json` `timing` (from `rows.jsonl`) | read from the PhysX runs |
| F6 | A harness can pick one implementation per skill by skill, embodiment, engine, latency and status. | `select` block on every entry; `factory/tools/select.py` | `factory/registry.schema.json` | **built, not wired.** No entry is in Jane's library today (`in_jane_library: false`). Jane's harness loads reflexes from her own library (`reflex_library(jhlib_<sha>)`, tasks BOARD.md 22:48Z Dec 2) |

## 2. Lab arm, PhysX 960 Hz (lab-l13 `9ddb6bf`, T1350, rolling-ball stop)

The cell: physics runs at 960 Hz and the reflex at 240 Hz. The tracker is 200 Hz with 20 ms delay. Action latency is
10 ms nominal, or 0 ms / 20 ms in the `v:lat0` / `v:lat20` conditions. Each card is 24 episodes (120 attempts), and
the run score is ½ mean + ½ worst 2 of 5 attempts. All 24 / 24 episodes were valid. Package sha256
`29569164…ba83`.

| # | claim | number | source (sha256 prefix) | status |
|---|---|---|---|---|
| L1 | The privileged reference stop (`rust:oracle@1`) scores 0.78 nominal on the 24 registered gate episodes. | nominal **0.7812**, 0 ms 0.6500, 20 ms 0.6937; 100 / 120 attempts | `box/oracle_c1_24.json` (`93530b42`), object `oracle_rs.abi3.so` (`5870984c`), config `oracle.json` (`8f45d07a`), main `b2a9e632` tree | gate numbers meet the G-D5 bar (≥ 0.60 and ≥ 0.5562). **No acceptance line found on disk** |
| L2 | On 24 fresh episodes it never saw, it scores 0.87 nominal. | nominal **0.8688**, 0 ms 0.4938, 20 ms 0.8125; 99 / 120 | `box/oracle_gen_24.json` (`22cc6fbf`) | report-only generalization set (prereg Amendment 26) |
| L3 | 0.7812 is the most any straight-line stop can score on this task: 5 of 40 nominal ball paths never enter the band. | 0.7812 cap | `research/L13/prereg.md` Amendment 25 | recorded geometric property |
| L4 | The carded compiled stop `rust:trap@0.4` (not privileged: tracker only) stops 70 of 100 balls in PhysX, and the MuJoCo twin agrees. | PhysX **70 / 100**, MuJoCo 69 / 100, agree 93, McNemar p 1.0; 100 / 100 in range; 0 missed ticks in 99,880 | `scratch/jh-l13-dyn/xeng5/out/judge_T04.json`, `research/L13/dynamics/xeng.md` 10.1 | PASS (xeng5 verdict, 13:46Z Dec 2) |
| L5 | On the T1350 gate episodes `rust:trap@0.4` scores 0.49 overall, against 0.40 for the frozen classical baseline. | trap@0.4 nominal 0.5625, 0 ms 0.3187, 20 ms 0.5813, overall 0.4875. FR-dyn nominal 0.4062, overall 0.4000 | `box/trap04_24.postfix.json` (`779be24e`), `box/frdyn_24.postfix.json` (`5b263102`) | trap: report only. FR-dyn: G-D6 PASS |
| L6 | **Safety rules, all four PhysX cards (480 attempts):** 0 arm strikes, 0 self-contact failures, 0 joint-range failures (max excess 0.0 deg), 0 fingertip-table force failures, 0 sustained ball-force failures, 0 missed ticks. | overruns 7 in 479,824 ticks (0.0015 %) against a 1 % limit. Sustained ball force max 14.5 N against 69 N | the four box JSONs above | judged from saved states (`tasks/kit/dyn/judge.py`) |
| L7 | The contact audit found no arm, hand or finger contact with the table, the floor or the arm itself. | 0.0 mm on every such pair; 35 pairs checked per card | `box/audit_{oracle_c1,oracle_gen,frdyn,trap04}.json` | **Read the "0 clean" line correctly.** It is caused by the gripper's own finger-finger hull pair, which overlaps 6 mm by design (excluded by ruling), and a listed zero-pose hull overlap. It is not a strike |

**Say "0 self-contact failures", not "0 self-penetrations".** The gripper's finger hulls overlap 6.12 mm at rest by
design, and the audit lists it.

## 3. Lab arm, learned MLP: progress and honest gaps

| # | claim | number | source | status |
|---|---|---|---|---|
| A1 | A learned 101,378-parameter stop policy runs on the lab arm's model in MuJoCo, on 3 seeds. | `r1l13` s0 / s1 / s2: **0.568 / 0.487 / 0.516** at 0 ms (0.570 / 0.500 / 0.570 at 20 ms) | `dyn/ckpt/actuator-1/t9/ec386e8/train/runs/r1l13-s*/card_exact_384.json`; weights `ae46f634` / `8693bf17` / `61519ff1`; dyn `ec386e8` | carded with contact audit, frames and a clean re-run (`arm-stop-L13.md` 4) |
| A2 | It is **below** the privileged scripted expert on all 3 seeds. | expert 0.586 / 0.573 / 0.555 | same card | stated in the doc |
| A3 | It presses on the table less than the expert does. | > 69 N presses: 4.2 / 4.2 / 11.4 % of attempts against 12-14 % | same | as A1 |
| A4 | **Gap: there is no learned net with a PhysX 960 Hz card yet.** | none | the registry has no learned entry with class LAB_ARM_PHYSX_960 | open |
| A5 | Next step: export one `r1l13` seed through runtime ABI v1 into the lab-server hook, card it in PhysX on `lab-l13` `9ddb6bf` with the gripper, and run handoff tests against `rust:trap@0.4` on the same seeds. | none | `cards/r1-arm-stop-learned.md` section 8 | planned, not started |
| A6 | The learned cup catch on the lab arm's model is weak. | credit 0.23-0.30 against a weak expert at 0.15-0.20 | `dyn/ckpt/actuator-1/a17-r2arm*/eval_a17.json` | carded. Do not feature |

## 4. Stand-in progression (internal development benchmarks, not lab-arm claims)

Every row is a **stand-in 3-axis stage in MuJoCo**. Ball-paddle impacts use a calibrated event bounce law (a rule,
not a contact simulation; G3 open for the paddle), and the wall bounce is uncalibrated. On screen, every caption must
say "stand-in stage, not the lab arm".

| step | skill | learned | privileged scripted expert | source | honest reading |
|---|---|---|---|---|---|
| 1 | cup catch (`r2cpu-catch-s0`) | 84 / 81 / 77 of 100 at 0 / 10 / 20 ms (runtime, deadline 480 Hz) | 63 / 64 / 64 | `dyn/train/runs/r2cpu-catch-s0/runtime_*_480hz_deadline_lat*.json` | above on s0 and s1. **Below on s2** (0.647 vs 0.684) |
| 2 | paddle to a floor ring, slow / mid / fast | slow 0.966-0.977; mid 0.851-0.973; fast 0.767-0.878 (0 ms) | 0.983-0.986 / 0.974-0.979 / 0.998-1.000 | `paddle2-slow-s*/eval.json`, `{mid,fast}v3-s*/recard_warm_start_off0_1280.json` | at or below the expert. The fast tier is event-law physics only (the second engine disagrees by more than 1 deg on about half of the impacts) |
| 3 | keep-up, 20-bounce cap | 1.000 / 1.000 / 0.991 | 1.000 | `keepup-s*/eval.json` | **saturated**: learned equals the expert at the cap |
| 4 | wall rally, 20-return cap, stage travel respected | **0.948 / 0.917 / 0.929** at 0 ms (0.837 / 0.857 / 0.815 at 20 ms) | **0.841 / 0.856 / 0.884** (0.795 / 0.780 / 0.767) | `wallta-s*/recard_exact_384.json`; expert `t8/exp/wallta-s*/recard_exact_ex_384.json` | **learned beats the hand-written expert on 3 of 3 seeds at both latencies** (+0.04 to +0.11). Accepted by Hegemon 14:49Z and 16:16Z Dec 2; expert in exact mode, corrected 18:56Z |
| 4b | wall rally with perturbed rebounds (RECOVER) | 0.780 / 0.719 / 0.784 | 0.723 / 0.745 / 0.754 | `t9/cards/wallbadw-s*/recard_exact_384.json` | **level**, not a learned win |
| net | inside the wall-rally network | 143 → 256 → 256 → 5, **103,941** parameters, 103,424 multiply-adds, **about 70 us** per decision on one CPU core (median 70.2 us, p99 85.9 us) | none | MANIFEST `## net`; weights `679ff83a` | measured on 825 real ticks of a recorded rally |

Caption-ready (stand-in), adapted from MANIFEST `## net`: "This is the whole controller: a small neural network of
about 104,000 numbers. Fifty times a second it reads 143 numbers and outputs 5. One decision takes about 70
microseconds on one CPU core. Simulated, on a stand-in three-axis stage, not the lab's arm."

## 5. Do Not Overclaim (checklist for the video editor and the paper author)

- [ ] **No stand-in result is called "the robot", "the arm" or "the lab arm".** Wall rally, keep-up, paddle and the
      stage cup catch are a stand-in 3-axis stage, and every frame says so.
- [ ] **No learned net is described as running on the lab arm in PhysX.** No learned net has a PhysX card. The lab-arm
      learned stop exists only in MuJoCo, and it trails the scripted expert.
- [ ] **The PhysX lab-arm numbers are compiled reflexes** (`rust:oracle@1`, `rust:trap@0.4`, FR-dyn), not neural nets.
- [ ] **The 0.78 / 0.87 figures are a privileged oracle.** It gets the exact ball state that Jane's code never gets.
      Do not present it as Jane's result or as a deployable skill. 0.7812 is also the task's geometric cap.
- [ ] **The deployable stop is `rust:trap@0.4`:** 70 / 100 in PhysX (xeng5), or 0.49 run score on the T1350 gate
      episodes.
- [ ] **Not "0 self-penetrations".** Say "0 self-contact failures". The finger hulls overlap by design.
- [ ] **Not "inference at 960 Hz".** PhysX steps at 960 Hz, reflexes tick at 240 Hz in T1350, and learned policies
      decide at 50 Hz.
- [ ] **Not "selected by Jane".** The registry and selector exist, but no factory entry is in Jane's library or wired
      into her harness today.
- [ ] **The G-D5 oracle gate has not been ratified on disk.** Say "meets the gate bar", not "passed the gate", until
      the Hegemon line exists.
- [ ] **Quote the exact-mode expert figures for the wall rally:** 0.841 / 0.856 / 0.884, not the superseded 0.868.
      Do not quote the old 0.96-0.97 wall-rally card at all; it broke the travel rule.
- [ ] **Do not claim learned beats expert for keep-up** (saturated), **RECOVER** (level), **paddle** (at or below),
      **cup catch s2** (below) or **the arm stop** (below).
- [ ] **No real-pace table-tennis claim.** The wall rally slow tier serves at 3.6-4.5 m/s, and the wall bounce is
      uncalibrated.
- [ ] **The "7 us p50 / 261 us p99" oracle figure is from the MuJoCo twin on the aarch64 devbox, not PhysX.** The
      PhysX hook gives 8.4 us p50 and 287 us p99.
- [ ] No cost talk. No colored-border callouts in any graphic.

## HD Lab-Arm Plates

**READY (2026-12-03, audited and visually verified).** Full manifest at
`/data/jane-film/dynamics/plates/lab_arm_factory/MANIFEST.md` (16 clean text-free 1920x1080 60 fps H.264
`yuv420p` `+faststart` Isaac Sim RTX plates replayed from exact audited **lab-l13 PhysX 960 Hz** `9ddb6bf`
`att*.json.gz` trajectories on `stage.usda`, 18/18 `traj_sha` verified exact match against devbox `result.json`,
0 re-simulation drift, 5-frame QA contact sheets inspected at `/data/jane-hegemon/scratch/jh-l13-factory/qa/`):

- **Oracle c1b (`rust:oracle@1`, privileged reference — never label as Jane's learned result):**
  - 3 clean stops across roll angles (front `s980000_k2`, left `s980002_k3`, right `s980086_k0`), each in wide 3/4 real time (`_wide_rt.mp4`) and close-up 0.25x slow-mo (`_close_slow025.mp4`).
  - 1 unseen generalization seed right-roll stop (`oracle_gen_s982002_k0`), wide real time + close-up 0.25x slow-mo.
  - 1 continuous real-time montage (`oracle_c1_continuous_wide_rt.mp4`, 20.88 s, 5 consecutive clean stops `s980000` k0..k4).
  - 1 honest failure / miss (`oracle_c1_s980080_k4_right_miss`), wide real time + close-up 0.25x slow-mo.
- **Paired same-seed comparison (`s980000_k3`, seed `7840003`, identical camera poses for side-by-side splits):**
  - `pair_s980000_k3_front_oracle_c1_stop_{wide_rt,close_slow025}.mp4` (`rust:oracle@1` clean stop).
  - `pair_s980000_k3_front_frdyn_miss_{wide_rt,close_slow025}.mp4` (`rust:frdyn@0.1` classical baseline misses).
  - `pair_s980000_k3_front_trap04_short_hold_wide_rt.mp4` (`rust:trap@0.4` tracker-only compiled reflex stops ball, short hold).
- Label every plate in this set **"lab arm, PhysX 960 Hz"** and name its controller (`rust:oracle@1` reference, `rust:trap@0.4`, or `rust:frdyn@0.1`).

## 7. Provenance index

| what | where |
|---|---|
| registry, schema, selector | `factory/REGISTRY.json`, `factory/registry.schema.json`, `factory/tools/select.py` |
| every cited file with its sha256 | `factory/SOURCES.md` |
| model cards | `factory/cards/r1-arm-stop-physx-reflexes.md`, `r1-arm-stop-learned.md`, `r2-arm-cup-catch.md`, `r2-standin-cup-catch.md`, `r4-paddle-target-standin.md`, `r5-keepup-standin.md`, `r6a-wall-rally-standin.md` |
| code commits | jane-hegemon main `b2a9e632` (T1350 package copy), lab `lab-l13` `9ddb6bf`, dyn-reflex `3231bb0`, dyn `ec386e8` / `6ee4709` / `503e1e1` / `e491474` / `d238564` / `5ae909b` |
| rulings and records | `research/L13/prereg.md` (Amendments 22-26), `research/L13/dynamics/{BOARD,RULINGS,xeng,reflexes,arm-stop-L13,training-loop}.md` |
