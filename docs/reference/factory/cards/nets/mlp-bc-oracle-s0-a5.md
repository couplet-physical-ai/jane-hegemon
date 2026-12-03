# Model card: `mlp-bc-oracle-s0-a5`

mlp-bcA@a5: learned rolling-ball stop MLP (30 -> 512 -> 512 -> 18, tanh), a behavioural clone of `rust:oracle@1`
that sees only the public nominal tracker. Action A5.

**Evidence class: `LAB_ARM_PHYSX_960HZ`.** The lab's 6-joint arm in the lab server's PhysX world at 960 Hz
(lab line `lab-l13` @ `9ddb6bf`, task package T1350, package sha256
`29569164d3b0cd510120f538de90e58740a6c8fc2bbb77ed019f92717415ba83`), engine `physx-960`.

Registry id `r1-arm-stop/mlp-bc-oracle-s0@a5` · net id `mlp-bc-oracle-s0-a5` · skill `r1-arm-stop` · row class
`learned_net` · claim status **preliminary** · eligible no · debug only no · in Jane's library no. Reflex name reported
by the hook: `mlp-bcA@a5`.

**Milestone and its plain limit.** This is the first learned net carded on the lab arm in PhysX 960 Hz. It scores
**below the compiled `rust:trap@0.4` overall**: 0.3688 headline (0.3833 on the clean run alone) against trap@0.4's
0.4875 on the same 24 gate episodes. It is also below `rust:oracle@1` (0.7083) and below FR-dyn/R1 (0.4000). It is
ahead of trap@0.4 only at 0 ms latency (0.4375 vs 0.3187).

## 1. Skill and evidence class
- **Skill:** `r1-arm-stop`. A ball rolls across the table toward the arm. The arm brings its closed fingers into the
  ball's path. The ball must come to rest inside the band (x 0.25-0.50 m, |y| <= 0.25 m) and stay there for 1.0 s,
  all within the 4.0 s attempt.
- **Evidence class:** `LAB_ARM_PHYSX_960HZ`, judged by the unchanged T1350 judge (`tasks/kit/dyn/judge.py`) and
  re-judged with `tasks.kit.dyn.gates judge` (0 mismatches on every run).
- **Claim status:** preliminary. It is carded, contact-audited, re-run bit-exactly and filmed, but it scores below
  the compiled reference it would replace.

## 2. Engine, embodiment and stage
- **Engine:** `physx-960` (physx), physics 960 Hz; reflex hook 240 Hz, tick budget 2,083 us (`budget_frac` 0.5 sets
  the overrun line); an attempt fails the `overrun` or `missed` rule above a 1 % share of its ticks.
- **Embodiment:** `lab-arm-6dof-gripper`: the lab's 6-joint left arm with the closed gripper (H1: the finger faces
  stop the ball).
- **Stage:** lab server PhysX world, 28 mm 26 g stone ball with the lab's rolling-resistance law, reset tier
  `recreate`, arm self-collision on.
- **Tracker:** the public nominal one in every episode spec (`DS.tracker_for(task, "candidate")`: 200 Hz, 20 ms delay,
  2 mm noise, 1 % dropout, 0.2 % outliers). Never the exact oracle tracker.
- **Action latency per condition:** 10 ms (nominal), 0 ms (`v:lat0`), 20 ms (`v:lat20`).
- **Runner:** the unchanged `python -m tasks.kit.dynbatch` / `tasks.kit.dyn.runner` from
  `~/jh-l13-dynexam/src-b2a9e632` on `~/jh-l13-dynexam/lab` (`lab-l13` `9ddb6bf`), Tokyo box set-1
  (`i-0171733ec2ca481ed`, L40S).

## 3. Architecture and exact parameter count
- **Network:** MLP 30 -> 512 tanh -> 512 tanh -> 18 linear, **287,762** parameters
  ((30 x 512 + 512) + (512 x 512 + 512) + (512 x 18 + 18) = 15,872 + 262,656 + 9,234). float32, forward pass in
  single-threaded numpy.
- **Front end (fixed, not learned):** a constant-velocity line fit to the last 0.25 s of tracker samples (two
  residual-rejection passes at 12 mm). It gives position and velocity relative to the band centre, heading, closest
  approach with its path length and time, the crossings of x = 0.5 m and y = 0, the time since motion onset, and a
  copy of the path features frozen 0.1 s after onset. Unbounded values are squashed with x / (1 + |x|). That is
  feature scaling inside the controller, not a limit on the plant.
- **Object:** `mlp_reflex.py` (ABI v1), sha256 `b3098fde3d5fcd22d97d2f0d6a2cc7d03feab6487be6c7f541f07e020270ccf2`,
  module `jl_dyn_mlp`, kind `roll_stop`, loaded by the unchanged runner as `{"source": "object", ...}`.

## 4. Inputs, outputs and action interface
- **Inputs:** only the public nominal tracker samples in the ABI v1 obs and the public config's q_park. No arm state
  (q, dq), no exact tracker, no launcher ground truth, no rolling-resistance coefficient.
- **Outputs:** 18 values: joint target q minus q_park (6), dq (6) and tau_ff (6), de-normalized; gripper command a
  constant 0. They go into the unchanged MIT servo law.
- **Action interface:** direct joint targets. No IK, no FK, no clearance check at run time. Nothing is clamped,
  limited or bounded in the model, the simulator or the lab server (D103). Joint ranges and forces are judged, never
  enforced.

## 5. Teacher
`rust:oracle@1` (`tasks/T1350/ref/oracle_rs.abi3.so` `5870984c...`, `ref_config(oracle, nominal)`, exact tracker) on
the MuJoCo H1 twin (xeng2 `mj_twin_x` physics with the rolling-resistance law, the cell latency, the same `_Tracker`
class). The student's features come from a second, nominal tracker on the same rollout. The teacher is privileged and
is never eligible.

## 6. Recipe and exact train command
- **Algorithm:** behavioural cloning only, rows kept from attempts the teacher stopped in the twin. AdamW + OneCycle
  (max lr 2e-3), batch 4096, 60 epochs, train seed 0. DAgger rounds were tried and dropped (they scored lower on the
  dev episodes; section 12).
- **Command provenance:** verbatim from `SUMMARY.md` (set-1, after `source ~/jh-l13-a5/src/env.sh`).

```bash
bash src/run_collect.sh r0 981000 981600 31 0
bash src/run_collect.sh bc2 983000 983600 18 0
A5_EPOCHS=60 python src/train.py ckpt/bcA_s0.npz 0 mlp-bcA@a5 data/r0 data/bc2
bash src/twin_dev.sh bcA ckpt/bcA_s0.npz 981900 981916 16
python src/mkplans.py $WT plans $PWD/pkg_bcA_s0/mlp_reflex.py px/plan_gate 12 mlp jl_dyn_mlp oracle_c1
NW=6 bash src/pool.sh
```

## 7. Data, samples and wall clock
- 6,000 teacher attempts on non-gate dev episodes 981000-981599 and 983000-983599. Rows from the 4,778 attempts the
  teacher stopped (79.4 % and 79.8 %): about 4.7 M tick rows (the exact row count was printed by `train.py` and not
  kept on disk).
- Train wall clock 67 s on the L40S (the training call only; collection not timed).
- **Seed guard (Amendment 26):** `collect.py` refuses seeds 980000-980999 (gate) and 982000-982999 (gen). Gate and gen
  episodes were never used for training, tuning or model selection.
- **Selection:** twin dev episodes 981900-981915 only (80 attempts, nominal tracker, audited twin): 60 / 80 stops for
  the frozen model.

## 8. Checkpoint and weights sha256
| file | sha256 |
|---|---|
| `box/pkg_bcA_s0/mlp_weights.npz` (= `ckpt/bcA_s0.npz`, the carded weights) | `e1f209e5043bb3fa092257e4ff7eaccc039da36ccf3ef5e1bd79ed9dc2c11809` |
| `box/pkg_bcA_s0/mlp_reflex.py` (ABI v1 object) | `b3098fde3d5fcd22d97d2f0d6a2cc7d03feab6487be6c7f541f07e020270ccf2` |
| `box/pkg_bcA_s0/policy.pt` (PyTorch twin of the same weights) | `6309334ef8b042ab54b13e594daffce4b64f60dab799293dbf7466d812ee0107` |

Paths are under `/data/jane-hegemon/scratch/jh-l13-a5/`. Train seeds 1 and 2 (`ckpt/bcA_s1.npz`, `ckpt/bcA_s2.npz`)
exist and are not carded in PhysX.

## 9. Judge card numbers
Gate: the 24 episodes of `oracle_c1.{0,1}.json` (980000-980007 nominal, 980040-980047 `v:lat0`, 980080-980087
`v:lat20`), 5 attempts each, 120 attempts, the same launcher draws as the reference cards. Run score per episode =
½ mean credit + ½ mean of the worst 2 of 5, averaged per condition. An attempt's credit is 1 only if the ball stopped
AND no rule fired (strike, self, range, tipF, ballF, missed, overrun).

**Joint range is a strict fail rule.** Any attempt with a joint past the T1350 reference range by more than 0.5 deg
is a failed attempt (credit 0), whatever the ball did. All 11 range-excess attempts (9 gate, 2 gen, table below) were
also ball misses, so the strict post-range-fail score equals the raw ball-stop score on the clean run. Both columns are
shown.

### 9.1 Headline (worse of two runs, attempt by attempt) and the clean run

| card | nominal (10 ms) | 0 ms | 20 ms | overall | credited attempts |
|---|---|---|---|---|---|
| **`mlp-bcA@a5` gate, HEADLINE (worse of two)** | **0.3187** | **0.4375** | **0.3500** | **0.3688** | **71 / 120** (23 / 25 / 23) |
| `mlp-bcA@a5` gate, clean 6-lane run, strict (range = fail) | 0.3625 | 0.4375 | 0.3500 | 0.3833 | 72 / 120 (24 / 25 / 23) |
| `mlp-bcA@a5` gate, clean run, raw ball stops (no rule filter) | 0.3625 | 0.4375 | 0.3500 | 0.3833 | 72 / 120 |
| `rust:oracle@1` (privileged reference) | 0.7812 | 0.6500 | 0.6937 | 0.7083 | 100 / 120 |
| `rust:trap@0.4` (compiled, production pick) | 0.5625 | 0.3187 | 0.5813 | 0.4875 | 82 / 120 |
| FR-dyn/R1 | 0.4062 | 0.3688 | 0.4250 | 0.4000 | 71 / 120 |

Condition by condition against the references (headline): nominal 0.3187 is below trap@0.4 (0.5625), FR-dyn/R1
(0.4062) and the oracle (0.7812); at 0 ms 0.4375 is above trap@0.4 (0.3187) and FR-dyn/R1 (0.3688) and below the
oracle (0.6500); at 20 ms 0.3500 is below all three (0.5813, 0.4250, 0.6937). The nominal 0.3187 is exactly 0.31875.

| fresh gen episodes (report only) | nominal | 0 ms | 20 ms | overall | credited |
|---|---|---|---|---|---|
| **`mlp-bcA@a5`, 8 episodes 982000-003 / 982040-041 / 982080-081, HEADLINE (worse of two)** | **0.4250** | **0.3000** | **0.4250** | **0.3937** | **24 / 40** |
| same, clean run, strict = raw | 0.5125 | 0.3000 | 0.4250 | 0.4375 | 25 / 40 (13 / 6 / 6) |

- Worse of two: where the void16 record of an attempt (9.2) is worse than the clean run's, the void16 outcome is
  used. That changes two attempts: gate 980000 k1 (attempt seed 7840001: 15 / 989 overrun ticks = 1.5 % in void16, an
  overrun fail; in the clean run 0 overruns and a stop) and gen 982003 k0 (a miss in void16, a stop in the clean run,
  different trajectory). Gate episode 980000 drops from 0.65 to 0.30; gen 982003 from 0.65 to 0.30. The gen
  episode list is `oracle_gen.{0,1}.json`'s first 8.
- **Rule fails, clean run** (`px/gate_judge.json`, `px/gen_judge.json`): gate task 48, range 9, strike 0, self 0,
  tipF 0, ballF 0, missed 0, overrun 0; gen task 15, range 2, all else 0. 0 invalid episodes. 119,971 gate ticks and
  40,003 gen ticks with 0 missed and 0 overruns.
- **Forces:** gate fingertip-table peak max 38.8 N (8 attempts touching, median 16.9 N), ball sustained 50 ms max
  14.0 N, ball peak 57.2 N; gen tip 0.0 N, ball sustained 3.1 N, peak 9.8 N. All below the 69 N line.

**The 11 joint-range-excess attempts** (tolerance 0.5 deg; T1350 reference ranges J4 -95..95 deg, J6 -135..105 deg):

| run | episode (condition) | k | attempt seed | side | joint, excess | ball | credit |
|---|---|---|---|---|---|---|---|
| gate | 980005 (nominal) | 1 | 7840041 | front | J6 23.134 deg | miss | 0 |
| gate | 980040 (`v:lat0`) | 1 | 7840321 | right | J6 5.024 deg | miss | 0 |
| gate | 980042 (`v:lat0`) | 2 | 7840338 | right | J6 2.222 deg | miss | 0 |
| gate | 980043 (`v:lat0`) | 2 | 7840346 | right | J4 0.509 deg | miss | 0 |
| gate | 980045 (`v:lat0`) | 0 | 7840360 | front | J6 25.643 deg | miss | 0 |
| gate | 980047 (`v:lat0`) | 1 | 7840377 | front | J6 19.093 deg | miss | 0 |
| gate | 980047 (`v:lat0`) | 2 | 7840378 | right | J6 22.261 deg | miss | 0 |
| gate | 980082 (`v:lat20`) | 1 | 7840657 | right | J4 1.591 deg | miss | 0 |
| gate | 980087 (`v:lat20`) | 4 | 7840700 | front | J6 16.373 deg | miss | 0 |
| gen | 982002 (nominal) | 4 | 7856020 | right | J6 0.719 deg | miss | 0 |
| gen | 982081 (`v:lat20`) | 1 | 7856649 | right | J6 64.001 deg | miss | 0 |

Gate: 7 on J6 and 2 on J4; by condition 1 nominal, 6 `v:lat0`, 2 `v:lat20`. Gen: 2 on J6. J1-J3 and J5 never left
their ranges. The `v:lat0` cluster (6 of 40 attempts) is a learned-policy failure at a latency it was not trained on.

### 9.2 The two PhysX runs, side by side

| | void16 (first launch, `px/void16/`) | clean run (`px/gate`, `px/gen`, ...) |
|---|---|---|
| launch | 12:01:34Z gate (12 lanes x 2 episodes) + 12:02:00Z gen (4 x 2), 16 lanes | 12:54:11Z pool, 6 workers, one episode per runner call |
| box state | GPU at about 97 %; an unpinned render probe ran beside it 12:12-12:20Z | nothing else on the GPU; renders only after `POOLDONE` |
| outcome | **0 valid episodes.** All 20 episodes started were invalidated by the runner: 16 by `apparatus: episode timed out after 1800 s` (12:31Z), 4 by `runner exited rc -11` (12:23Z, 12:31Z, 12:51Z). Stopped at 12:53Z, before any second-round episode finished; moved to `px/void16/` at 12:53:55Z | 37 / 37 valid episodes (24 gate, 8 gen, 2 + 2 handoff, 1 repro), done 14:47:59Z (`POOLDONE`) |
| attempt records | 70 partial attempt files (`att*.json.gz`) | 120 gate + 40 gen + 20 handoff + 5 repro attempts |
| same trajectory? | 69 / 70 `traj_sha` bit-identical to the clean run with the same ball outcome; 1 differs (gen 982003 k0: void16 miss, clean stop) | |
| overruns | 7 attempts with overruns; only gate 980000 k1 (seed 7840001) crossed the 1 % share: 15 / 989 ticks, p99 3,223 us, max 11,259 us, during the render probe. The draft handoff misnamed it "s980001 k1" | 0 in 119,971 gate ticks and 40,003 gen ticks |
| judged score | none (no valid episode) | 9.1 |

**When the relaunch was decided.** The first worker read partial runner outcomes from void16 at 12:46Z (its interim
tally: 49 gate attempts, 15 / 24 nominal stops). The relaunch started at 12:54:11Z, after that read. Because the
decision was not strictly made before any void16 result was seen, the headline is the worse of the two runs, attempt by
attempt (9.1). The run-level cause is on disk: every void16 episode had already been invalidated by the runner's
1800 s timeout or a crash between 12:23Z and 12:51Z, so void16 could never yield a card.

## 10. Audit, frames and clean re-run
- **Contact audit: **pass**.** MuJoCo-replay audit (`twin/arm_audit.py`, the xeng4 audit that produced
  `audit_oracle_c1.json`), 34 body pairs, every attempt of gate, gen, handoff and repro (`box/px/audit_*.json`):
  - arm, hand or finger against the table, floor or the arm itself: 0.0 mm everywhere except one gate
    fingers-tabletop depth of 0.38 mm (under 1 mm); gen, handoff and repro 0.0 mm;
  - ball-fingers up to 3.25 mm (gate), 2.98 mm (gen), 1.76 mm (handoff), 0.5 mm (repro): the intended contact;
  - ball-floor 9,588 mm and ball-tabletop 33.5 mm come from 3 and 5 gate attempts where the ball rolled off the table
    (no ground under the cell); all of them failed;
  - the script's "0 clean" comes from the gripper's own finger-finger hull pair, excluded by ruling (it overlaps
    6.12 mm by design, crossed in every attempt of every card, the oracle's included), and the listed zero-pose
    link5-hand overlap (11.9 mm).
- **Frames: **pass**.** HD Isaac Sim RTX plates of audited PhysX states and two split-screen plates with the real
  recorded activations, every contact sheet looked at (`/data/jane-film/dynamics/plates/lab_arm_factory_mlp/MANIFEST.md`).
  No range-excess attempt is on a plate. Gate 980000 k1 is not used as a "stop" plate (worse-of-two fail); the front
  stop plate is 980000 k2.
- **Clean re-run: **pass**.** Gate episode 980000 re-run in a fresh server, alone, with per-tick activation capture:
  `gates same px/gate/e980000 px/repro/e980000` -> 1 episode, 0 trajectory or credit differences, `pass_: true`
  (`box/px/repro_same.json`). All 5 `traj_sha` equal: `e9c289319b65f00acdab`, `4fa1adf8174b734d3ebd`,
  `c59da507eff30f986791`, `33b09edcc0593f9a86a9`, `5ee4fdc184b4ae197009`; credits 1, 1, 1, 1, 0 (0.65). The
  activation capture's file flushes cost 4 overrun ticks per attempt (0.4 %, under the 1 % rule, max 0.33 s) and 0
  missed ticks. The automatic chain first called `gates same` on leaf directories and failed; the parent-directory
  call above is the record.

## 11. Latency
- Hook (front end + MLP + command), in the clean gate run: p50 334.1 us (median over attempts), p99 454.4 us (median),
  worst attempt p99 520.9 us, max 1,366.9 us; 0 overruns against the 2,083 us budget. Gen: p50 331.6, p99 448.8,
  worst p99 521.9, max 878.5 us.
- The compiled reflexes run at 8-13 us p50. The difference is numpy call overhead, not the matrix products.

## 12. Known limits and failure modes
- **Below the compiled reference.** 0.3688 headline vs `rust:trap@0.4` 0.4875 overall; below it at nominal and at
  20 ms. Not eligible for selection.
- **Joint-range excursions at untrained latencies.** 9 of 120 gate attempts (6 of them at 0 ms) and 2 of 40 gen left
  the J6 / J4 reference range by up to 25.6 deg (gate) and 64.0 deg (gen). Every one was also a miss. No run-time
  planner checks ranges; the policy learned them from the teacher only at 10 ms.
- **The task sets a ceiling.** 5 of 40 nominal paths never enter the band; 0.7812 is the cap for any straight-line
  stop.
- **The student imitates a privileged teacher through a noisy tracker.** In the twin it stopped 75 % of dev attempts;
  in PhysX it stops 60 % of gate attempts.
- **Arm state as input breaks closed-loop imitation** (0 / 80 twin stops with q, dq as inputs; causal confusion).
  **DAgger rounds hurt** on the dev episodes (38 / 80 and 55 / 80 vs 60 / 80) and are excluded.
- **Tick cost** is 25-40 x the compiled reflexes', and contention on the box can push it over budget (gate 980000 k1
  in void16).

## 13. Handoff and selection metadata
- **Library skill:** `r1-stop`.
- **Preconditions:** ball on the table (z about r_ball), horizontal motion toward the band.
- **Exit:** ball stopped (|v| < 0.02 m/s for 1 s) or exited the workspace. Warm start: no. Blend 40 ms.
- **Handoff test in PhysX** (`HANDOFF-TEST.md`): `rust:trap@0.4` <-> `mlp-bcA@a5` mid-attempt on gate episodes
  980000-980001 (10 attempts per direction): MLP -> trap@0.4 7 / 10 (0.475), trap@0.4 -> MLP 4 / 10 (0.200); 0 rule
  fails other than task, 0 missed, 0 overruns.
- **Jane selector compatible:** yes (ABI v1 object, metadata in the registry entry). Eligible: no. In Jane's library:
  no.

## 14. Provenance
| file (under `/data/jane-hegemon/scratch/jh-l13-a5/`) | sha256 |
|---|---|
| `box/px/gate_card.txt` | `107d59f64f0f5e22f111434cef5adfb423f49c89bd0f02d409f895f8c55df418` |
| `box/px/gen_card.txt` | `37ff254a515701f4b26095c684ccb92f9786b803e249202cca3d0d8884735c3e` |
| `box/px/gate_judge.json` | `0f6d65ca9aac38d77b6d748da262b911a6f6169b0094dc63621b37638f7d0491` |
| `box/px/gen_judge.json` | `94742a59327787f34a68a2a7c9bd8ff88df7f8d451f8266f0fbb00c941ab025e` |
| `box/px/hand_judge.json` | `9e95f6f7aaa3715f67b6941ce03186ebf6684e8446a9329fec496fd8867144e5` |
| `box/px/repro_judge.json` | `625f60f19439436286f2525ba4f0e51742800d216b3d3b7f77062fd202c4617f` |
| `box/px/audit_gate.json` | `a8c0e38423103ea83ca3bc921a49750343ce2fb82fc72bc53ad86741a5e6460b` |
| `box/px/audit_gen.json` | `5df371b38d979a434e92eb7e327a8f6103c62eb7714d077177d8fb39f976426d` |
| `box/px/audit_hand.json` | `aaa4187b7a1b47bd93b626c6096b4b0cdeb8e2082b599b01a60d90c2befd0a6f` |
| `box/px/audit_repro.json` | `fac73eab92315da5314023c1701bfca8e6e4ecdcdab3705251c19cbe3da81840` |
| `box/px/repro_same.json` | `32a262ce6a7634d3c7f89adc9e95f9949023cb8aabc74fcef476f0a224ea9fb5` |
| `box/px/acts/act_7840000.npz` | `f6606a4f1710e67c8bba6c0999aa6992ebc507979af8706699652525b29392c1` |
| `src/card.py` | `e3a9d86c82a612e537ef47e81e73b9a9abfc098e60af9e242436a15ef84b5092` |
| `src/relay/pool.sh` | `1b090f7bfccb49aca8050a5ce4902b409afdfe455df2a7f02db9f7ebc4140450` |
| `src/hand_reflex.py` (= `hand_t2m.py` = `hand_m2t.py`) | `ae8ed6a27039a27054f3bece4dde706da27a463289840617d5e210527ca03ce3` |
| `src/train.py` | `5c5b6c128973d84020912c0e1f3a2cf40a87252ecaade94086ffeeba1395c3ce` |
| `src/collect.py` | `c6e7d4ca4bcf0a97d3bb37a274e3e0603026b5d1e200ea43d9f491035dfeafee` |
| `src/mkplans.py` | `388b871f5229b7a6e00b8584a9252aaa86ad5e27aeb40a1717aabf7f49d3fc7a` |

Reference cards: `factory/cards/r1-arm-stop-physx-reflexes.md` (oracle, trap@0.4, FR-dyn/R1 on the same 24 gate
episodes). Worse-of-two arithmetic: `src/a5score.py` and `src/v16cmp.py` on set-1 (`~/jh-l13-a5/src/`).
