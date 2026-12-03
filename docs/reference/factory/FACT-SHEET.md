# Neural Net Factory: release fact sheet (FACTORY v1)

For the Jane release video and the `introducing-jane` paper. Synced 2026-12-03 from the factory fact sheet
(`/data/jane-hegemon/factory/FACT-SHEET.md`) and `SOURCES.md`, against the canonical registry in this directory
(`REGISTRY.json`, schema `factory-registry/2`). Every number carries its exact source file and one status:

| status | meaning |
|---|---|
| **accepted** | carded, audited, and accepted or passed on the surface it names |
| **preliminary** | on disk and audited where stated, but weak, thin or without an acceptance line: do not feature |
| **debug-only** | stand-in 3-axis stage: internal debug only, retired as a reported / filmed surface (Dec 3 ruling) |
| **awaiting PhysX** | carded on the lab arm's model in MuJoCo; the PhysX 960 Hz card is not done yet |

Per-net details: `cards/nets/<net-id>.md` (one card per net). Full hashes: `SOURCES.md`. How a net gets here:
`PIPELINE.md`.

**Three evidence classes. Never mix them in one sentence, one caption or one chart:**

| class | caption label | what it is |
|---|---|---|
| `LAB_ARM_PHYSX_960HZ` | "lab arm, PhysX 960 Hz" | the lab's 6-joint arm in the lab server's PhysX world, lab line `lab-l13` `9ddb6bf`, package T1350. **The reported and filmed truth** |
| `LAB_ARM_MUJOCO` | "lab arm model in MuJoCo (second engine)" | the same arm's model in the other engine. Not a PhysX result |
| `STANDIN_3AXIS_STAGE` | "stand-in 3-axis stage, internal debug only" | **STANDIN_3AXIS_STAGE — INTERNAL DEBUG ONLY, RETIRED AS REPORTED/FILMED SURFACE per Dec 3 ruling.** Never the lab arm |

---

## 0. Final-splice hooks (two streams finishing now)

Hegemon: replace the two `PENDING` lines below with the final numbers and paths, then push `FACTORY READY`. Register
the A5 net first with `python3 -m nets.train_skill --register <spec.json> --result <result.json>` so its card and
registry row exist (REGISTRY.json `pending_hooks` names both streams).

<!-- HOOK:A5 begin -->
- **A5, learned arm-stop MLP, lab arm PhysX 960 Hz:** LANDED (`net_id=mlp-bc-oracle-s0-a5`, `mlp-bcA@a5`, MLP `30 -> 512 -> 512 -> 18`, 287,762 params, weights sha256 `e1f209e5043bb3fa092257e4ff7eaccc039da36ccf3ef5e1bd79ed9dc2c11809`). **First learned net on the lab arm in PhysX 960 Hz — and it scores below compiled `rust:trap@0.4` overall:** worse-of-two headline **0.3688** (`71/120`: nominal `0.3187`, 0 ms `0.4375`, 20 ms `0.3500`; clean 6-lane run `0.3833`, `72/120`, nominal `0.3625`) vs `rust:trap@0.4` `0.4875` (`0.5625 / 0.3187 / 0.5813`), `FR-dyn/R1` `0.4000`, `rust:oracle@1` `0.7083` on the same 24 T1350 episodes; ahead of `trap@0.4` only at 0 ms (`0.4375` vs `0.3187`). Unseen gen (8 eps): `0.3937` (`24/40`) headline / `0.4375` (`25/40`) clean. Contact audit **pass** (MuJoCo replay, 0 strikes/self/force; 9 gate + 2 gen J4/J6 joint-range excess attempts all already failed with credit 0); frames **pass** (16 HD plates + primary real-activations split-screen in `PLATES-MLP-A5-MANIFEST.md`); clean re-run **pass** (`s980000` 5/5 bit-exact `traj_sha`); PhysX handoff test (`HANDOFF-TEST-A5.md`): `MLP -> trap@0.4` `7/10` (`0.475`), `trap@0.4 -> MLP` `4/10` (`0.200`), 0 safety fails; card `cards/nets/mlp-bc-oracle-s0-a5.md`; status **preliminary** (`carded_physx_below_reference`, not eligible).
<!-- HOOK:A5 end -->
<!-- HOOK:PLATES begin -->
- **HD lab-arm plates (51 plates across 4 manifests, all 1920x1080 60fps H.264, visually QA'd):**
  1. `PLATES-MANIFEST.md` (`/data/jane-film/dynamics/plates/lab_arm_factory/`, **18 plates**, **"lab arm, PhysX 960 Hz"**): compiled `rust:oracle@1`, `FR-dyn/R1`, and `rust:trap@0.4` (including `trap04_s980000_k0_left_stop_{wide_rt,close_slow025}.mp4`, held 1.83 s, `traj_sha` `f0556f155393`).
  2. `PLATES-MLP-A5-MANIFEST.md` (`/data/jane-film/dynamics/plates/lab_arm_factory_mlp/`, **16 plates**, **"lab arm, PhysX 960 Hz"**): learned `mlp-bcA@a5` clean stops + honest miss + paired `s980000 k3` + **primary real-activations split-screen** (`mlp_a5_activations_split_rt.mp4`, `mlp_a5_activations_stop_split_slow025.mp4`, real `30 -> 512 -> 512 -> 18` forward pass on audited `s980000 k0`).
  3. `PLATES-CUP-ACT-MANIFEST.md` (`/data/jane-film/dynamics/plates/factory_cup_act/`, **11 plates**, labeled **"lab arm model in MuJoCo"** — NOT PhysX): learned `r2a17-s0` cup catch (3 audited successes + 1 honest rim bounce-out failure, honest A6 context `0.216` vs `0.168`) + secondary cup-catch real-activations split-screen.
  4. `PLATES-WALL-RALLY-MANIFEST.md` (`/data/jane-film/dynamics/plates/lab_arm_wall_rally/`, **6 plates**, labeled **"lab arm model in MuJoCo"** — NOT PhysX): slow-pace real-arm H1 held-paddle wall rally (`r6a-arm-wall-rally`, `M3 NOT MET` — oracle `s993000` pair, learned `w_s1` `s993003` pair, plus 2 honest failure plates; every rally plate explicitly labeled that H1 grip creeps `~11-13 mm` over 20 returns, failing `<= 2 mm` linear creep check; fix path: H2 flange mount; real table-tennis pace needs hardware changes).
<!-- HOOK:PLATES end -->

## 1. Factory aggregates

| # | claim | number | source | status |
|---|---|---|---|---|
| F1 | Registered implementations, one card each | **36 over 7 skills: 32 learned nets, 4 compiled lab-arm reflexes** (4 `LAB_ARM_PHYSX_960HZ`, 11 `LAB_ARM_MUJOCO`, 21 `STANDIN_3AXIS_STAGE`) | `REGISTRY.json` `aggregate`; 36 files in `cards/nets/` | accepted (inventory) |
| F2 | Debug-only stand-in nets | **21 of 32 learned nets** | `REGISTRY.json` entries with `debug_only: true` | debug-only |
| F3 | Learned nets with a PhysX 960 Hz card | **1** (`mlp-bc-oracle-s0-a5`, A5 — preliminary, below compiled `rust:trap@0.4` overall) | `REGISTRY.json` `aggregate.learned_on_lab_arm_physx` | preliminary (first learned net in PhysX 960 Hz) |
| F4 | Learned policy size: MLPs with two hidden layers of tanh units (256 or 512 wide), linear outputs | **71,176 to 287,762 parameters each; 3,385,749 in all 32** (31 MuJoCo/stand-in MLPs at 71k-107k; A5 PhysX MLP at 287,762) | `REGISTRY.json` `entries[*].arch.params` (layer shapes from each `policy.pt` / `mlp_weights.npz` / `w_s1.npz`, sha256 in each card) | accepted |
| F5 | Recorded training wall clock, all learned runs | **32,002.8 s (8.89 h) recorded on 21 of 32 runs**; 11 runs (midv3, fastv3, wallta-s1/s2, wallbadw) have no wall-clock record on disk, and 16 more record ES or final-fit time only. A lower bound | `REGISTRY.json` `entries[*].data.train_wall_s` (manifest.json `es_wall_s`, `es_curve.csv`, eval.json `dagger[*].wall_s`, A5 `train.py` 67 s, arm-rally final fit 438.6 s) | accepted (as a lower bound) |
| F6 | Learned inference, factory bench (normalization + forward, batch 1, 1 thread, aarch64 devbox) | numpy float64: **p50 27.6 us median (24.8-28.7), p99 39.45 us median, 88.1 us worst**; PyTorch float32: p50 61.95 us, p99 76.75 us median, 165.3 us worst | `REGISTRY.json` `entries[*].net.bench` | accepted (bench, not in-loop) |
| F7 | Learned inference, in loop | wall rally `wallta-s0`: 70.2 us median, 85.9 us p99 (PyTorch, 825 real ticks) | `/data/jane-film/dynamics/plates/MANIFEST.md` `## net` | debug-only (stand-in rally) |
| F8 | Compiled reflexes inside the PhysX lab hook at 240 Hz | p50 8.4-12.7 us, p99 287.3-377.3 us (median over 120 attempts) against a 2,083 us budget | `REGISTRY.json` `entries[*].timing` (from `scratch/jh-l13-dynexam/box/*/**/rows.jsonl`) | accepted |
| F9 | Rates | PhysX steps at 960 Hz, compiled reflexes tick at 240 Hz (T1350) or 480 Hz (MuJoCo test bed), learned policies decide at 50 Hz | card section 2 of every net | accepted |
| F10 | Checkpoints on disk that are NOT carded (smoke tests, VOID / superseded cards, warm starts, byte copies) | 250 `.pt` files in 202 run dirs, each listed with sha256 and a reason; never quotable | `REGISTRY.json` `uncarded_inventory` | not a result |
| F11 | A harness can pick one implementation per skill | `nets/select.py` (refuses debug-only nets without `--allow-debug`); production picks today: `rust:trap@0.4` (r1-arm-stop) and `rust:cupcatch@0.5` (r2-arm-cup-catch) | `REGISTRY.json` `select` blocks | **built, not wired**: `in_jane_library` is false for every entry |

## 2. Lab arm, PhysX 960 Hz (lab-l13 `9ddb6bf`, T1350, rolling-ball stop): compiled reflexes

Physics 960 Hz, reflex 240 Hz, tracker 200 Hz with 20 ms delay, action latency 10 ms nominal or 0 / 20 ms. Each card
is 24 episodes (120 attempts); run score = ½ mean + ½ worst 2 of 5. Package sha256 `29569164…ba83`.

| # | claim | number | source | status |
|---|---|---|---|---|
| L1 | The privileged reference stop `rust:oracle@1` on the 24 gate episodes | nominal **0.7812**, 0 ms 0.6500, 20 ms 0.6937; 100 / 120 | `scratch/jh-l13-dynexam/box/oracle_c1_24.json` (`93530b42`); card `cards/nets/rust-oracle-1.md` | preliminary: meets the G-D5 bar, no acceptance line on disk; reference only, never Jane's result |
| L2 | The same oracle on 24 fresh episodes | nominal **0.8688**, 0 ms 0.4938, 20 ms 0.8125; 99 / 120 | `box/oracle_gen_24.json` (`22cc6fbf`) | preliminary (report-only generalization stream, Amendment 26) |
| L3 | 0.7812 is the cap for any straight-line stop (5 of 40 nominal paths never enter the band) | 0.7812 | `research/L13/prereg.md` Amendment 25 | accepted |
| L4 | `rust:trap@0.4` (tracker only) stops 70 of 100 balls in PhysX; the MuJoCo twin agrees | PhysX **70 / 100**, MuJoCo 69 / 100, agree 93, McNemar p 1.0; 0 missed ticks in 99,880 | `scratch/jh-l13-dyn/xeng5/out/judge_T04.json`, `research/L13/dynamics/xeng.md` 10.1 | accepted (xeng5 PASS) |
| L5 | `rust:trap@0.4` on the T1350 gate episodes vs the frozen baseline FR-dyn/R1 | trap nominal 0.5625, 0 ms 0.3187, 20 ms 0.5813, overall 0.4875; FR-dyn nominal 0.4062, overall 0.4000 | `box/trap04_24.postfix.json` (`779be24e`), `box/frdyn_24.postfix.json` (`5b263102`) | trap: preliminary (report only); FR-dyn: accepted (G-D6 PASS) |
| L6 | Safety rules, all four PhysX cards (480 attempts) | 0 arm strikes, 0 self-contact failures, 0 joint-range failures, 0 fingertip-table and 0 sustained ball-force failures, 0 missed ticks; overruns 7 in 479,824 ticks | the four box JSONs above | accepted |
| L7 | Contact audit: no arm, hand or finger contact with table, floor or the arm itself | 0.0 mm on every such pair, 35 pairs per card | `box/audit_{oracle_c1,oracle_gen,frdyn,trap04}.json` | accepted. Read "0 clean" correctly: it comes from the by-design 6.12 mm finger-finger hull pair and a listed zero-pose overlap |

## 3. Honest comparison lines: learned vs hand-written

Each line compares on one surface only. Learned and compiled rows are kept apart in `REGISTRY.md` sections A-D.

| # | line | learned | hand-written | source | status |
|---|---|---|---|---|---|
| C1 | **Learned beats the scripted expert on the lab arm model (cup catch, MuJoCo)** | `r2arm2-catch-s0` **0.227** | scripted expert 0.175 | `dyn/ckpt/jh-l13-dyn-5/r2arm2-catch-s0/eval.json` (1,280 attempts, latency U[0, 20] ms); Amendment 17 re-card 0.233 / 0.234 vs 0.159 / 0.178 (`actuator-1/a17-r2arm2-catch-s0/eval_a17.json`) | preliminary: the expert is weak on this arm, the catch is not usable |
| C2 | Same, retrained with self-collision on | `r2a17-s0` **0.216** | scripted expert 0.168 | `dyn/ckpt/actuator-1/t5/4e1a457/train/runs/r2a17-s0/eval.json` (768 attempts, U[0, 20] ms); fixed-latency card 0.234 / 0.227 vs 0.202 / 0.163 (`eval_latency.json`) | preliminary |
| C3 | **But the compiled cup catch is far ahead** | every learned arm catch 0.22-0.30 | compiled `rust:cupcatch@0.5` **75 / 100** lob at 10 ms on the demo cup (79 / 71 at 0 / 20 ms) | `scratch/jh-l13-dyn/reflex3/cards/lob_lat10_r3_s0_sc1.json`, `research/L13/dynamics/reflexes.md` 0a | accepted (MuJoCo only; different cup mount, so read it as a level, not a paired test) |
| C4 | **Where learned does not win yet: the lab-arm stop** | `r1l13` s0 / s1 / s2: **0.568 / 0.487 / 0.516** at 0 ms, 0.570 / 0.500 / 0.570 at 20 ms (range 0.487-0.570) | privileged scripted expert 0.586 / 0.573 / 0.555 and 0.583 / 0.570 / 0.596 (range 0.555-0.596) | `dyn/ckpt/actuator-1/t9/ec386e8/train/runs/r1l13-s*/card_exact_384.json` | awaiting PhysX: below the expert on 3 of 3 seeds |
| C5 | Learned arm stop in PhysX 960 Hz | in flight (A5) | `rust:trap@0.4` 0.5625 nominal on the gate episodes | hook line in section 0 | awaiting PhysX |
| C6 | Wall rally | `wallta` **0.917-0.948** at 0 ms | hand-written expert 0.841-0.884 | `wallta-s*/recard_exact_384.json`, `dyn/ckpt/actuator-1/t8/exp/wallta-s*/recard_exact_ex_384.json` | **debug-only: stand-in 3-axis stage, internal debug only, never a lab-arm claim** |

## 4. Lab arm model in MuJoCo, learned nets

| # | claim | number | source | status |
|---|---|---|---|---|
| A1 | A 101,378-parameter learned stop runs on the lab arm's model, 3 seeds | see C4 | `cards/nets/r1l13-s{0,1,2}.md`; weights `ae46f634` / `8693bf17` / `61519ff1` | awaiting PhysX (contact audit, frames and a clean re-run done in MuJoCo) |
| A2 | It presses on the table less than the expert | > 69 N presses 4.2 / 4.2 / 11.4 % of attempts vs 12-14 % | same cards | awaiting PhysX |
| A3 | Next step: export one `r1l13` seed through runtime ABI v1 into the lab-server hook, card it in PhysX 960 Hz with the gripper, then T-H1..T-H4 against `rust:trap@0.4` | in flight (A5) | `PIPELINE.md` stage 4 | awaiting PhysX |
| A4 | Learned cup catch on the lab arm's model is weak | credit 0.22-0.30 against a weak expert at 0.15-0.20 | `cards/nets/r2arm*-catch-s*.md`, `cards/nets/r2a17-s*.md` | preliminary. Do not feature |

## 5. Stand-in stage (debug-only; never a lab-arm claim)

**STANDIN_3AXIS_STAGE — INTERNAL DEBUG ONLY, RETIRED AS REPORTED/FILMED SURFACE per Dec 3 ruling.** Every row below
is a stand-in 3-axis stage in MuJoCo with event-law ball-paddle impacts (G3 open) and an uncalibrated wall bounce.

| skill | learned | privileged / hand-written expert | source | reading | status |
|---|---|---|---|---|---|
| cup catch `r2cpu-catch-s*` | 0.847 / 0.781 / 0.647 at 0 ms; s0 runtime 84 / 81 / 77 of 100 at 0 / 10 / 20 ms | 0.638 / 0.634 / 0.684; runtime 63 / 64 / 64 | `dyn/ckpt/jh-l13-dyn-*/r2cpu-catch-s*/eval_latency.json`, `dyn/train/runs/r2cpu-catch-s0/runtime_*_480hz_deadline_lat*.json` | above on s0, s1; below on s2 | debug-only |
| paddle to target, slow / mid / fast | 0.966-0.977 / 0.851-0.973 / 0.767-0.878 (0 ms) | 0.983-0.986 / 0.974-0.979 / 0.998-1.000 | `paddle2-slow-s*/eval.json`, `{mid,fast}v3-s*/recard_warm_start_off0_1280.json` | at or below the expert | debug-only |
| keep-up, 20-bounce cap | 1.000 / 1.000 / 0.991 | 1.000 | `keepup-s*/eval.json` | saturated | debug-only |
| wall rally, travel respected | 0.948 / 0.917 / 0.929 (0 ms); 0.837 / 0.857 / 0.815 (20 ms) | 0.841 / 0.856 / 0.884; 0.795 / 0.780 / 0.767 | `wallta-s*/recard_exact_384.json`, `t8/exp/wallta-s*/recard_exact_ex_384.json` | learned ahead on 3 of 3 seeds, stand-in only | debug-only |
| wall rally RECOVER | 0.780 / 0.719 / 0.784 | 0.723 / 0.745 / 0.754 | `t9/cards/wallbadw-s*/recard_exact_384.json` | level | debug-only |

## 6. Corrections found while syncing (check before quoting)

- **`PLATES-MANIFEST.md` outcome column is wrong on the oracle stop plates.** It reads "MISS/FAIL (not_held)" on 15 of
  16 rows. The saved results say otherwise: `oracle_c1_0/s980000` attempts 2 and 3, `s980002` attempt 3, `s980086`
  attempt 0 and `oracle_gen_0/s982002` attempt 0 are **successes** (held 1.18-2.48 s, no rule failed). The real
  failures are `s980080` attempt 4 (oracle miss), the FR-dyn pair plate (`frdyn0/s980000` attempt 3) and the
  `rust:trap@0.4` "short hold" pair plate (`trap0/s980000` attempt 3, held 0.68 s of the required 1.0 s). Source:
  `scratch/jh-l13-dynexam/box/<ip>/<run>/T1350/nominal/<reflex>/<seed>/result.json` → `dyn.attempts[k]`. Quote
  outcomes from `result.json`, never from that column.
- The comparison figures 0.227 / 0.175 (`r2arm2-catch-s0`) and 0.216 / 0.168 (`r2a17-s0`) are the training
  `eval.json` cards (latency drawn U[0, 20] ms). The fixed-latency cards for the same weights are in C1 / C2; quote
  one card per sentence.
- The registry's first evidence class is now spelled `LAB_ARM_PHYSX_960HZ` (previously `LAB_ARM_PHYSX_960`;
  `evidence_class_legacy` maps it).

## 7. HD lab-arm plates (lab arm, PhysX 960 Hz)

**READY (2026-12-03).** `PLATES-MANIFEST.md` (copy of `/data/jane-film/dynamics/plates/lab_arm_factory/MANIFEST.md`):
16 text-free 1920x1080 60 fps H.264 Isaac Sim RTX plates replayed from audited **lab-l13 PhysX 960 Hz** `9ddb6bf`
`att*.json.gz` trajectories, `traj_sha` verified against `result.json`, no re-simulation drift.

- `rust:oracle@1` (privileged reference, never Jane's learned result): stops at three roll angles, one fresh-seed stop,
  one 5-stop real-time montage, one honest miss (`s980080_k4`).
- Paired same-seed comparison `s980000_k3` (identical camera poses): `rust:oracle@1` stop, FR-dyn/R1 miss,
  `rust:trap@0.4` short hold (a failed attempt: 0.68 s of 1.0 s).
- Label every plate "lab arm, PhysX 960 Hz" and name its controller. **These plates show compiled reflexes, not
  learned nets.** The cup-catch and arm-activation plates are the PLATES hook in section 0.

## 8. Do not overclaim

- [ ] No stand-in result is called "the robot", "the arm" or "the lab arm". Every stand-in frame says stand-in.
- [ ] No learned net is described as running on the lab arm in PhysX until the A5 hook line is filled with an
      accepted card.
- [ ] The PhysX lab-arm numbers today are compiled reflexes (`rust:oracle@1`, `rust:trap@0.4`, FR-dyn).
- [ ] 0.78 / 0.87 are a privileged oracle, not Jane's result. 0.7812 is also the task's geometric cap.
- [ ] Say "0 self-contact failures", not "0 self-penetrations" (finger hulls overlap by design).
- [ ] Not "inference at 960 Hz": PhysX steps at 960 Hz, reflexes tick at 240 Hz, learned nets decide at 50 Hz.
- [ ] Not "selected by Jane": the selector exists, no entry is in her library.
- [ ] "Meets the gate bar", not "passed the gate", for G-D5 until a Hegemon line exists.
- [ ] Wall rally expert figures are exact mode: 0.841 / 0.856 / 0.884 (not 0.868; not the old 0.96-0.97 card).
- [ ] No learned-beats-expert claim for keep-up, RECOVER, paddle, stand-in cup catch s2 or the arm stop.
- [ ] Learned-beats-expert on the arm cup catch (C1, C2) always comes with C3: the compiled reflex is far ahead.
- [ ] The "7 us p50 / 261 us p99" oracle figure is the MuJoCo twin; the PhysX hook gives 8.4 us p50, 287 us p99.
- [ ] No colored-border callouts in any graphic.

## 9. Provenance

| what | where |
|---|---|
| registry, schema, per-net cards | `REGISTRY.json`, `registry.schema.json`, `cards/nets/*.md` (built by `tools/build_nets.py` from `/data/jane-hegemon/factory/REGISTRY.json`, itself built by `tools/build_registry.py`) |
| skill overviews | `cards/r1-arm-stop-physx-reflexes.md`, `r1-arm-stop-learned.md`, `r2-arm-cup-catch.md`, `r2-standin-cup-catch.md`, `r4-paddle-target-standin.md`, `r5-keepup-standin.md`, `r6a-wall-rally-standin.md` |
| every cited file with its sha256 | `SOURCES.md` |
| selector, train entry point, tests | `nets/select.py`, `nets/train_skill.py`, `nets/tests/test_factory.py` |
| code commits | jane-hegemon main `b2a9e632` (T1350 package copy), lab `lab-l13` `9ddb6bf`, dyn-reflex `3231bb0`, dyn `ec386e8` / `4e1a457` / `d238564` / `e491474` / `6ee4709` / `503e1e1` |
| rulings and records | `research/L13/prereg.md` (Amendments 22-26), `research/L13/dynamics/{BOARD,RULINGS,xeng,reflexes,arm-stop-L13,training-loop,arm-paddle-and-library-plan}.md` |
