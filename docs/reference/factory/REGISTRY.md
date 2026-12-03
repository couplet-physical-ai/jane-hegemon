# Skill and Neural Net Registry (Neural Net Factory, deliverable 1)

Built 2026-12-03 for Felipe's order #3464. Machine-readable twin: `REGISTRY.json` (34 entries, schema
`registry.schema.json`). Every cited file, with its full sha256: `SOURCES.md`. Every number below was read from a card,
result or manifest file on disk by `tools/build_registry.py`. The one exception is the "factory bench" latency column,
which that script measured itself on this devbox.

## How to read it

Every entry has one evidence class. The classes never mix:

| class | what it is | may be called "lab arm"? |
|---|---|---|
| **LAB_ARM_PHYSX_960** | the lab's 6-joint arm in the lab server's PhysX world at 960 Hz, lab line `lab-l13` @ `9ddb6bf`, task package T1350 | yes. This is the official judgment |
| **LAB_ARM_MUJOCO** | the lab arm's MJCF in MuJoCo (the second engine) | only as "lab arm in MuJoCo". Never as a PhysX result |
| **STANDIN_3AXIS_STAGE** | a stand-in 3-axis Cartesian stage in MuJoCo | **no**. Stand-in, internal debug only (Felipe, 04:45Z Dec 3) |

Two kinds of implementation:
- **compiled Rust reflex**: a `.so` the lab-server hook calls on every control tick (240 Hz in T1350, 480 Hz in the
  MuJoCo test bed).
- **learned MLP**: a small fully connected policy. It has a tanh after each of its two hidden layers of 256 units and
  linear outputs (`dyn/train/dyntrain/ppo.py` ActorCritic, pi head). It runs one forward pass per 20 ms decision
  (50 Hz). It is trained by DAgger from a scripted expert, plus evolution search (ES) for some skills.

## Picking a net (Jane / downstream tools)

```
python3 factory/tools/select.py --skill r1-arm-stop --engine physx              # eligible only
python3 factory/tools/select.py --skill r6a-standin-wall-rally --all --json      # everything, with labels
```

Each entry carries a flat `select` block: `skill_id, embodiment, evidence_class, target_engine, status, eligible,
in_jane_library, kind, rate_hz, latency_ms {p50, p99, source}, score_0ms, score_20ms`. The `pick_rule` in
`REGISTRY.json` filters on skill, engine and status. It then ranks by score at the cell's latency, with p99 under half
the tick period.

**Eligible is not the same as deployed.** Today only two entries are eligible: `rust:trap@0.4` (r1-arm-stop, PhysX)
and `rust:cupcatch@0.5` (r2-arm-cup-catch, MuJoCo only). `in_jane_library` is false for every entry. Jane's harness
loads reflexes from her own library (`reflex_library(jhlib_<sha>)`, tasks BOARD.md 22:48Z Dec 2). `trap04.json` calls
`rust:trap@0.4` "a candidate STAND-IN for the gates only ... never scored". Wiring registry entries into Jane's
harness is design work, not shipped work.

## A. Lab arm, PhysX 960 Hz (lab-l13 `9ddb6bf`, T1350, R1 rolling-ball stop)

Cell: the lab arm stops a rolling stone ball inside the band. Physics runs at 960 Hz and the reflex at 240 Hz
(2,083 us budget). The tracker runs at 200 Hz with 20 ms of delay. Action latency is 10 ms (nominal), 0 ms
(`v:lat0`) or 20 ms (`v:lat20`). An episode is 5 attempts, and its run score is ½ mean + ½ worst 2. There are 24
episodes (120 attempts) per card, and the full episode reset is the `recreate` tier. Package sha256 `29569164…ba83`.
Every row: 24 / 24 episodes valid.

| implementation | role | nominal (10 ms) | 0 ms | 20 ms | overall | successes / 120 | rule fails (strike / self / range / tipF / ballF / missed / overrun) | missed ticks | overruns / ticks | hook p50 / p99 (median of attempts) |
|---|---|---|---|---|---|---|---|---|---|---|
| `rust:oracle@1` (c1b), gate seeds 980000-087 | privileged reference, not eligible | **0.7812** | 0.6500 | 0.6937 | 0.7083 | 100 | 0 / 0 / 0 / 0 / 0 / 0 / 0 | 0 | 2 / 119,971 | 8.4 / 287.3 us |
| `rust:oracle@1` (c1b), fresh seeds 982000-087 (report only) | generalization check | **0.8688** | 0.4938 | 0.8125 | 0.7250 | 99 | all 0 | 0 | 1 / 119,911 | 8.4 / 301.3 us |
| FR-dyn/R1 (`rust:trap@0.4` object, modest settings) | frozen baseline, not eligible | 0.4062 | 0.3688 | 0.4250 | 0.4000 | 71 | all 0 | 0 | 3 / 119,971 | 12.7 / 377.3 us |
| `rust:trap@0.4` (dyn-reflex `3231bb0`) | carded stop reflex, **eligible** | 0.5625 | 0.3187 | 0.5813 | 0.4875 | 82 | all 0 | 0 | 1 / 119,971 | 12.3 / 356.8 us |

Sources: `scratch/jh-l13-dynexam/box/oracle_c1_24.json` (sha256 `93530b42…6af7`), `oracle_gen_24.json` (`22cc6fbf…a7a4`),
`frdyn_24.postfix.json` (`5b263102…d219`), `trap04_24.postfix.json` (`779be24e…bb4c`). Objects come from the jane-hegemon
main `b2a9e632` tree copy (`scratch/jh-l13-dynexam/src-b2a9e632/tasks/T1350/ref/`): `oracle_rs.abi3.so` `5870984c…ff37`
and `jldyn_rs.abi3.so` `85245502…626a`. Configs: `oracle.json` `8f45d07a…c6a1`, `frdyn.json` `10bd11ee…aed2`,
`trap04.json` `525ae0a6…60e0`.

- **G-D5 (prereg Amendments 22 / 25 / 26):** the bar is nominal ≥ 0.60 and ≥ FR-dyn nominal + 0.15 (0.5562), with 0
  rule violations and ≤ 1 % missed ticks. The oracle's file numbers meet it (0.7812, 0 violations, 0 missed). No
  Hegemon or overseer acceptance line for this run was on disk at build time (prereg.md ends at Amendment 26, 02:56Z).
- **The 0.7812 is the geometric cap.** Amendment 25 records that 5 of 40 nominal straight-line paths never enter the
  band. That caps every straight-line stop policy at 0.7812 nominal on unchanged T1350, and the oracle sits exactly at
  the cap.
- **The oracle is privileged.** It gets the exact ball state and the exact rolling deceleration. It was never
  exposed to Jane.
- **The oracle's c1b tuning** used only non-gate dev seeds (981xxx, overseer 03:02Z). Its frozen twin pre-check on
  the gate seeds scored 0.7375 nominal (`scratch/jh-l13-dyn-oracle/REPORT_c1b.md`).
- **Latency figures.** The "7 us p50 / 261 us p99" figure in the order brief is the **aarch64 MuJoCo twin**
  (`REPORT_c1.md`), not PhysX. The PhysX hook figures are in the table. The worst attempt p99 was 1,424 us and the
  worst single tick 3,033 us, against a 2,083 us budget. The 2 overruns are those ticks.
- **The reported ball impact peak is not a judged rule.** The oracle's maximum was 27.1 N. Its sustained 50 ms
  maximum was 14.5 N, which is judged at 69 N.
- **Contact audit** (`audit_oracle_c1.json`, `audit_frdyn.json`, `audit_trap04.json`; 35 pairs checked): every arm /
  hand / finger pair against the table, the floor or the arm itself measured 0.0 mm. The script still prints
  "successes N -> 0 clean", for two reasons. First, the gripper's own finger-finger hull pair (excluded by ruling, 6.12
  mm, closed hulls overlap at rest by design) is crossed in 120 / 120 attempts. Second, the zero-pose link5-hand hull
  overlap (11.9 mm) is listed as a start-pose class. The "ball - floor 9,588 mm" figure comes from balls that rolled
  off the table and fell (there is no ground under the cell). All of those attempts failed. Read it as: 0 strikes, 0
  self-contact fails, 0 range fails, 0 force fails.
- **Second PhysX card for `rust:trap@0.4`:** xeng5 (`research/L13/dynamics/xeng.md` 10.1,
  `scratch/jh-l13-dyn/xeng5/out/judge_T04.json`) ran seeds 1100-1199 at 10 ms. PhysX scored **70 / 100**, all 100 in
  range, with 0 strikes, 0 self, 0 force fails and 0 missed ticks in 99,880. The MuJoCo twin scored 69 / 100. The
  engines agreed on 93 seeds and McNemar p = 1.0, a PASS.
- **Frames.** `box/frames_trap0.png` (looked at for this registry: the fingers meet the ball and the arm stays clear
  of the table), `box/frames_frdyn0.png` and `xeng5/frames/physx960_trap04.png`. **No frame sheet exists for the
  oracle_c1 / oracle_gen runs.** Arm states are saved in `box/x_oracle_c1_*/arm/`.

## B. Lab arm, MuJoCo (stand-in engine for the lab arm; no PhysX card)

### Compiled
| implementation | cell | 0 ms | 10 ms | 20 ms | held-out 1000-1099 (10 ms) | in range | strikes / self | tick p50 / p99 | source |
|---|---|---|---|---|---|---|---|---|---|
| `rust:cupcatch@0.5` (`3231bb0`) | lob toss, 480 Hz, 4.8 kHz physics | 79 / 100 | 75 / 100 | 71 / 100 | 76 / 100 | 100 % | 0 / 0 | 6.4 / 127 us | `scratch/jh-l13-dyn/reflex3/cards/lob_lat*_r3_s0_sc1.json` |
| `rust:cupcatch@0.5` | hard toss | 16 / 100 | 15 / 100 | 16 / 100 | 17 / 100 | 100 % | 0 / 0 | 9.6 / 123 us | `…/hard_lat*_r3_s0_sc1.json` |
| `rust:trap@0.4` (`3231bb0`) | stop, MuJoCo test bed | 71 / 100 | 70 / 100 | 68 / 100 | 74 / 100 | 100 % | 0 / 0 | 9.5 / 321 us | `…/trap_lat*_r3_s0_sc1.json` |

These were accepted by Hegemon at 12:03Z Dec 2 (`research/L13/dynamics/reflexes.md` 0a). Missed ticks were at most
0.15 % (the devbox is a loaded, niced host). `rust:cupcatch@0.5` has **no PhysX card**: ball-in-cup is judged by
MuJoCo (P-1).

### Learned
| entry | net | params (policy) | weights sha256 | card | learned 0 / 20 ms | scripted expert 0 / 20 ms | do-nothing |
|---|---|---|---|---|---|---|---|
| `r1l13-s0` (R1 stop, L13 band) | 136-256-256-2 | 101,378 | `ae46f634…` | exact, 384 attempts | 0.568 / 0.570 | 0.586 / 0.583 | 0.000 / 0.003 |
| `r1l13-s1` | 136-256-256-2 | 101,378 | `8693bf17…` | exact, 384 | 0.487 / 0.500 | 0.573 / 0.570 | 0.000 / 0.003 |
| `r1l13-s2` | 136-256-256-2 | 101,378 | `61519ff1…` | exact, 384 | 0.516 / 0.570 | 0.555 / 0.596 | 0.000 / 0.000 |
| `r2arm2-catch-s0` (R2 cup on the arm) | 137-256-256-3 | 101,891 | `31555c86…` | Amendment 17 self-collision world, 640 | 0.233 / 0.234 | 0.159 / 0.178 | 0.008 / 0.005 |
| `r2arm-catch-s1` | 137-256-256-3 | 101,891 | `9f972298…` | same, 640 | 0.298 / 0.256 | 0.175 / 0.177 | 0.000 / 0.003 |
| `r2arm-catch-s2` | 137-256-256-3 | 101,891 | `926b087c…` | same, 640 | 0.302 / 0.267 | 0.189 / 0.152 | 0.006 / 0.005 |
| `r2a17-s0/s1/s2` (R2 retrained with self-collision on) | 137-256-256-3 | 101,891 | `c9f33f50…` / `1c79b0a8…` / `096bd835…` | 768 | 0.234 / 0.227, 0.289 / 0.259, 0.228 / 0.241 | 0.202 / 0.163, 0.191 / 0.188, 0.184 / 0.158 | ≤ 0.007 |

- **r1l13** (dyn `ec386e8`, `dyn/ckpt/actuator-1/t9/ec386e8/train/runs/r1l13-s{0,1,2}/`): the lab arm MJCF in MuJoCo at
  2 kHz, with the stand-in foam blocker mounted on the hand (H2). The learned stop is **below the scripted expert on
  3 of 3 seeds**. Contact audit: no no-contact pair crossed, deepest 0.3 mm. There was 1 self-contact on s1, which
  failed that attempt. Frames are in `aud_trained/frames_trained.png`, and the clean re-run was equal
  (`research/L13/dynamics/arm-stop-L13.md` 4). Status: **awaiting PhysX 960 Hz transfer and evaluation**. There is
  no PhysX card for any learned net.
- **R2 on the arm.** These are the shipped weights, trained under the old excludes and re-carded with self-collision
  on (BOARD.md 07:19Z Dec 2). They score above a weak scripted expert (0.16-0.19), but they are far from a usable
  catch. Contact audit: cup-table, cup-floor and arm-table distances 0.0 mm, and arm self contact 0 ("R2 recorded arm
  STANDS", 07:39Z).

## C. Stand-in 3-axis stage: **stand-in / internal debug only** (never a lab-arm claim)

All of these are MuJoCo at 2 kHz with 50 Hz decisions. Ball-paddle impacts use the calibrated event bounce law (G3
open for the paddle). The wall bounce uses working coefficients (G-WALL open). Every row is labelled
`stand-in / internal debug only` in `REGISTRY.json`.

| skill | entry (weights sha256) | net / params | card | learned 0 / 20 ms | scripted expert (privileged) 0 / 20 ms | reading |
|---|---|---|---|---|---|---|
| R2 cup catch | `r2cpu-catch-s0` (`7f22ccf6…`) | 137-256-256-3 / 101,891 | 1,280 attempts | 0.847 / 0.825 | 0.638 / 0.652 | above the expert |
| | runtime (480 Hz deadline, 4.8 kHz, seeds 0-99) | | 100 / latency | **84 / 81 / 77** at 0 / 10 / 20 ms | 63 / 64 / 64 | tick p50 3.0 us, p99 160-167 us, missed ≤ 43 / 141,770 |
| | `r2cpu-catch-s1` (`2324ed2f…`) | same | 1,280 | 0.781 / 0.756 | 0.634 / 0.655 | above |
| | `r2cpu-catch-s2` (`7334c486…`) | same | 1,280 | 0.647 / 0.645 | 0.684 / 0.652 | **below** |
| R4 paddle to a floor ring, slow | `paddle2-slow-s0/1/2` (`b653b9ed…` / `0e6985b2…` / `dd2ee894…`) | 74-256-256-5 / 86,277 | 1,280 | 0.966 / 0.956, 0.977 / 0.974, 0.974 / 0.981 | 0.982-0.986 | just under the expert |
| R4 mid pace (paddle3) | `midv3-s0/1/2` warm starts (`274566d0…` / `46411731…` / `71a6db30…`) | 153-256-256-5 / 106,501 | 1,280 | 0.851 / 0.800, 0.911 / 0.887, 0.973 / 0.954 | 0.974-0.979 | below the expert |
| R4 fast pace (paddle3) | `fastv3-s0/1/2` warm starts (`d9a3dbad…` / `1d889fc7…` / `3c4ab742…`) | 153-256-256-5 / 106,501 | 1,280 | 0.767 / 0.774, 0.831 / 0.791, 0.878 / 0.820 | 0.998-1.000 | well below. The second engine disagrees by more than 1 deg on about half of the fast impacts |
| R5 keep-up, slow, 20-bounce cap | `keepup-s0/1/2` (`740da8f5…` / `a2925d14…` / `e355d4b5…`) | 102-256-256-5 / 93,445 | 768 | 1.000 / 1.000, 1.000 / 1.000, 0.991 / 0.993 | 1.000 | **saturated** (learned = expert at the cap) |
| R6a wall rally, slow, travel respected | `wallta-s0` (`679ff83a…`) | 143-256-256-5 / **103,941** | exact, 384 | **0.948 / 0.837** | 0.841 / 0.795 (exact expert) | above |
| | `wallta-s1` (`435b3e74…`) | same | exact, 384 | 0.917 / 0.857 | 0.856 / 0.780 | above |
| | `wallta-s2` (`dafffc83…`) | same | exact, 384 | 0.929 / 0.815 | 0.884 / 0.767 | above |
| R6a wall rally RECOVER (every 3rd rebound perturbed) | `wallbadw-s0/1/2` (`be546714…` / `4cef1f20…` / `1eb9dd94…`) | 148-256-256-5 / 105,221 | exact, 384 | 0.780 / 0.659, 0.719 / 0.607, 0.784 / 0.738 | 0.723 / 0.642, 0.745 / 0.683, 0.754 / 0.675 | **level** on the mean, seed-dependent |

Card files: `REGISTRY.json` → `entries[].cards[].file` (path + sha256 + md5). Key ones:
- wallta exact learned: `dyn/ckpt/jh-l13-dyn-5/t7/6ee4709/train/runs/wallta-s0/recard_exact_384.json` (md5 `9a86a877`).
- wallta exact expert: `dyn/ckpt/actuator-1/t8/exp/wallta-s{0,1,2}/recard_exact_ex_384.json` (md5 `d387b35c` /
  `b3d740a6` / `3f94adf9`).
- wallbadw: `dyn/ckpt/actuator-1/t9/cards/wallbadw-s*/recard_exact_384.json`.

Audit status:
- wallta: accepted by Hegemon at 14:49Z and 16:16Z Dec 2, with the expert column corrected to exact mode at 18:56Z.
- wallbadw: training-loop.md 7.15.2.
- keepup: MANIFEST `## learned_keepup`.
- paddle3: ruled reportable 10:52Z Dec 2.
- stand-in cup: "STANDS", 07:39Z Dec 2.

For the older wall-rally cards: `learned_wall` (0.96-0.97) broke the stage-travel rule and is superseded. The earlier
expert figure of 0.868 depended on the CPU and is superseded by the exact 0.841.

## D. The learned nets, inside

<!-- NETS:BEGIN -->
| family | inputs → outputs | hidden | policy params | file params (incl. unused value head + log_std) | entries | factory bench numpy float64 p50 / p99 (us) | factory bench torch float32 p50 / p99 (us) |
|---|---|---|---|---|---|---|---|
| R1 arm stop (lab arm, MuJoCo) | 136 → 2 | 2 x 256 tanh | 101,378 | 202,501 | 3 | 27.5-27.6 / 38.4-40.1 | 61-61.5 / 74.9-83.7 |
| R2 cup on the arm (lab arm, MuJoCo) | 137 → 3 | 2 x 256 tanh | 101,891 | 203,271 | 6 | 27.5-27.7 / 40.3-88.1 | 61.6-63.1 / 76.9-165.3 |
| R2 cup catch (stand-in) | 137 → 3 | 2 x 256 tanh | 101,891 | 203,271 | 3 | 27.6 / 39.4-43 | 61.7-61.9 / 78.8-89.1 |
| R4 paddle (stand-in) slow | 74 → 5 | 2 x 256 tanh | 86,277 | 171,531 | 3 | 24.8-24.9 / 34.5-35.4 | 59.4-59.6 / 72.7-79.6 |
| R4 paddle (stand-in) mid / fast | 153 → 5 | 2 x 256 tanh | 106,501 | 211,979 | 6 | 27.7-28.7 / 38.7-41 | 62.7-63.2 / 75.9-78.9 |
| R5 keep-up (stand-in) | 102 → 5 | 2 x 256 tanh | 93,445 | 185,867 | 3 | 25.9-26.2 / 35.8-36.4 | 59.9-60.1 / 72.1-74.4 |
| R6a wall rally (stand-in) (wallta) | 143 → 5 | 2 x 256 tanh | 103,941 | 206,859 | 3 | 27.6 / 37.9-40.1 | 62.1-62.6 / 75.3-76.6 |
| R6a wall rally (stand-in) RECOVER (wallbadw) | 148 → 5 | 2 x 256 tanh | 105,221 | 209,419 | 3 | 27.6-27.7 / 37.3-39.5 | 61.5-62 / 74.7-75.5 |
<!-- NETS:END -->

- The factory bench runs normalization plus the policy forward pass, at batch 1, on one thread. Inputs are synthetic,
  drawn from each checkpoint's own normalizer statistics. It ran on the shared aarch64 devbox under load, with BLAS on one thread (bench host in `entries[].net.bench`). It is not
  an in-loop figure.
- In-loop figures on disk:
  - wallta-s0, 825 real ticks, PyTorch: median **70.2 us**, p99 85.9 us (MANIFEST `## net`).
  - r2cpu-catch-s0 whole runtime tick, 480 Hz deadline mode: p50 3.0 us, p99 160-167 us.
- Every checkpoint stores float32 weights and a float64 observation normalizer (std floor 0.01, clip ±10).
- The value head is untrained under DAgger and unused at run time.

## Corrections to the order brief (found while building)
1. "7 us p50 / 261 us p99" for `rust:oracle@1` is the aarch64 MuJoCo twin figure. PhysX hook: 8.4 us p50 / 287 us p99
   (median over attempts).
2. "rust:frdyn@0.1" does not exist on disk. The baseline is named `FR-dyn/R1`, and its object reports `rust:trap@0.4`
   with modest overrides (`frdyn.json`).
3. The contact-audit scripts print "0 clean" for every T1350 row. That comes from the by-design finger-finger hull
   overlap, not from a strike or a self-penetration (see A).
4. The wall-rally expert figures to quote are the exact-mode figures 0.841 / 0.856 / 0.884 (0 ms) and 0.795 / 0.780 /
   0.767 (20 ms).
5. Learned nets decide at 50 Hz. Compiled reflexes tick at 240 Hz (T1350) or 480 Hz (test bed). PhysX steps at 960 Hz.
   Nothing runs inference at 960 Hz.

## Rebuild
```
cd /data/jane-hegemon && OPENBLAS_NUM_THREADS=1 timeout 900 scratch/jh-l13-dyn/train/venv/bin/python factory/tools/build_registry.py \
  && timeout 30 python3 factory/tools/sources_md.py && timeout 30 python3 factory/tools/render_nets_md.py
```
The bench columns change slightly with devbox load on every rebuild.
Every source is opened read-only. Nothing in `dyn/`, `scratch/`, the lab tree or the jane-hegemon repo was changed.
