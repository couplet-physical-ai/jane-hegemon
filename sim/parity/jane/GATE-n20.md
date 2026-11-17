# Jane-stack MuJoCo parity gate, n = 20 per profile (L2 off), 2026-11-17

**Question.** Lineage cells don't run the bare scripted routine that `sim/parity/GATE.md` gated. They run the routine
plus Jane's floor hook (`floor.hook:make_hook`), her L1 library and the profile's faults. The probe
(`RESULTS.md`, 6 cells per condition) found no adapter was needed and agreement of 0.955, but every row was pending.
This run applies the GATE.md rule to that stack at n >= 20, so lineage 3 can route conditions to MuJoCo.

**Answer.** **8 of the 9 conditions pass** on every row: the pooled row (n = 40) and both profile rows (n = 20 each).
They are nominal, v1:different_ball, v1:friction_low, v1:distractors_near, v1:nudge_boat, v2:stall_short,
v2:stall_long and v2:missing_object. **v1:pose_far fails** on all three rows. Agreement there is exactly 0.85, but
MuJoCo succeeds 0.15 more often, with 6 MuJoCo-only successes out of 40. It stays on Isaac for lineage cells. Pooled
over all 360 pairs: agreement 0.933, Isaac 0.867, MuJoCo 0.878, all 720 rows valid, no hook errors, no LLM calls.

The rule is unchanged from GATE.md: agreement >= 0.85 and |success diff| <= 0.10 over n >= 20 paired valid seeds. A
condition is routed to MuJoCo for Jane-stack L2-off cells only if its pooled row and **both** profile rows pass.
That combined rule was set before any number was read.

## Verdict

| condition | pooled n=40: Isaac / MuJoCo, agree | reg n=20 | hard n=20 | lineage cells (L2 off) route to |
|---|---|---|---|---|
| nominal | 0.925 / 0.900, 0.975 | PASS | PASS | **mujoco** |
| v1:different_ball | 0.950 / 0.900, 0.950 | PASS | PASS | **mujoco** |
| v1:friction_low | 0.875 / 0.900, 0.975 | PASS | PASS | **mujoco** |
| v1:distractors_near | 0.850 / 0.900, 0.900 | PASS (diff exactly 0.10) | PASS | **mujoco** |
| v1:nudge_boat | 0.825 / 0.850, 0.875 | PASS | PASS (agree exactly 0.85) | **mujoco** |
| v1:pose_far | 0.600 / 0.750, 0.850 | **FAIL** (diff 0.15) | **FAIL** (diff 0.15) | isaac |
| v2:stall_short | 0.925 / 0.900, 0.975 | PASS | PASS | **mujoco** |
| v2:stall_long | 0.925 / 0.900, 0.975 | PASS | PASS | **mujoco** |
| v2:missing_object | 0.925 / 0.900, 0.925 | PASS | PASS | **mujoco** |

`sim/mujoco/routing.py` reads this verdict through `route(..., stack="jane")` (and `l2_on=True` always routes to
Isaac). The default `stack="scripted"` is unchanged, so lineage 2 routes exactly as before.

## Full table (`results-n20.json`)

| condition | n | success Isaac / MuJoCo | strict Isaac / MuJoCo | agree | abs diff | both ok / both fail / discordant (I-only, M-only) | rule |
|---|---|---|---|---|---|---|---|
| nominal | 40 | 0.925 / 0.9 | 0.85 / 0.9 | 0.975 | 0.025 | 36 / 3 / 1 (1, 0) | PASS |
| v1:different_ball | 40 | 0.95 / 0.9 | 0.875 / 0.9 | 0.95 | 0.05 | 36 / 2 / 2 (2, 0) | PASS |
| v1:friction_low | 40 | 0.875 / 0.9 | 0.825 / 0.9 | 0.975 | 0.025 | 35 / 4 / 1 (0, 1) | PASS |
| v1:distractors_near | 40 | 0.85 / 0.9 | 0.8 / 0.9 | 0.9 | 0.05 | 33 / 3 / 4 (1, 3) | PASS |
| v1:nudge_boat | 40 | 0.825 / 0.85 | 0.0 / 0.0 | 0.875 | 0.025 | 31 / 4 / 5 (2, 3) | PASS |
| v1:pose_far | 40 | 0.6 / 0.75 | 0.55 / 0.75 | 0.85 | 0.15 | 24 / 10 / 6 (0, 6) | FAIL |
| v2:stall_short | 40 | 0.925 / 0.9 | 0.875 / 0.9 | 0.975 | 0.025 | 36 / 3 / 1 (1, 0) | PASS |
| v2:stall_long | 40 | 0.925 / 0.9 | 0.825 / 0.9 | 0.975 | 0.025 | 36 / 3 / 1 (1, 0) | PASS |
| v2:missing_object | 40 | 0.925 / 0.9 | 0.875 / 0.9 | 0.925 | 0.025 | 35 / 2 / 3 (2, 1) | PASS |
| nominal, reg | 20 | 0.9 / 0.9 | 0.85 / 0.9 | 1.0 | 0.0 | 18 / 2 / 0 (0, 0) | PASS |
| nominal, hard | 20 | 0.95 / 0.9 | 0.85 / 0.9 | 0.95 | 0.05 | 18 / 1 / 1 (1, 0) | PASS |
| v1:different_ball, reg | 20 | 0.95 / 0.9 | 0.85 / 0.9 | 0.95 | 0.05 | 18 / 1 / 1 (1, 0) | PASS |
| v1:different_ball, hard | 20 | 0.95 / 0.9 | 0.9 / 0.9 | 0.95 | 0.05 | 18 / 1 / 1 (1, 0) | PASS |
| v1:friction_low, reg | 20 | 0.85 / 0.9 | 0.8 / 0.9 | 0.95 | 0.05 | 17 / 2 / 1 (0, 1) | PASS |
| v1:friction_low, hard | 20 | 0.9 / 0.9 | 0.85 / 0.9 | 1.0 | 0.0 | 18 / 2 / 0 (0, 0) | PASS |
| v1:distractors_near, reg | 20 | 0.8 / 0.9 | 0.75 / 0.9 | 0.9 | 0.1 | 16 / 2 / 2 (0, 2) | PASS |
| v1:distractors_near, hard | 20 | 0.9 / 0.9 | 0.85 / 0.9 | 0.9 | 0.0 | 17 / 1 / 2 (1, 1) | PASS |
| v1:nudge_boat, reg | 20 | 0.85 / 0.85 | 0.0 / 0.0 | 0.9 | 0.0 | 16 / 2 / 2 (1, 1) | PASS |
| v1:nudge_boat, hard | 20 | 0.8 / 0.85 | 0.0 / 0.0 | 0.85 | 0.05 | 15 / 2 / 3 (1, 2) | PASS |
| v1:pose_far, reg | 20 | 0.6 / 0.75 | 0.6 / 0.75 | 0.85 | 0.15 | 12 / 5 / 3 (0, 3) | FAIL |
| v1:pose_far, hard | 20 | 0.6 / 0.75 | 0.5 / 0.75 | 0.85 | 0.15 | 12 / 5 / 3 (0, 3) | FAIL |
| v2:stall_short, reg | 20 | 0.95 / 0.9 | 0.9 / 0.9 | 0.95 | 0.05 | 18 / 1 / 1 (1, 0) | PASS |
| v2:stall_short, hard | 20 | 0.9 / 0.9 | 0.85 / 0.9 | 1.0 | 0.0 | 18 / 2 / 0 (0, 0) | PASS |
| v2:stall_long, reg | 20 | 0.95 / 0.9 | 0.8 / 0.9 | 0.95 | 0.05 | 18 / 1 / 1 (1, 0) | PASS |
| v2:stall_long, hard | 20 | 0.9 / 0.9 | 0.85 / 0.9 | 1.0 | 0.0 | 18 / 2 / 0 (0, 0) | PASS |
| v2:missing_object, reg | 20 | 0.9 / 0.9 | 0.85 / 0.9 | 0.9 | 0.0 | 17 / 1 / 2 (1, 1) | PASS |
| v2:missing_object, hard | 20 | 0.95 / 0.9 | 0.9 / 0.9 | 0.95 | 0.05 | 18 / 1 / 1 (1, 0) | PASS |
| *all, reg* | 180 | 0.861 / 0.878 | 0.711 / 0.783 | 0.928 | 0.017 | 150 / 17 / 13 (5, 8) | aggregate |
| *all, hard* | 180 | 0.872 / 0.878 | 0.728 / 0.783 | 0.939 | 0.006 | 152 / 17 / 11 (5, 6) | aggregate |
| **pooled** | 360 | 0.867 / 0.878 | 0.719 / 0.783 | 0.933 | 0.011 | 302 / 34 / 24 (10, 14) | aggregate |

Compared with the scripted teacher on the same seeds (`../RESULTS.md`, Isaac / MuJoCo): the stack lifts
v1:different_ball from 0.00 / 0.00 to 0.95 / 0.90, through Jane's `no_ball:search` reflex, which works the same on
both backends. It leaves the other passing conditions within about 0.05. It moves v1:pose_far from 0.65 / 0.60
(agreement 0.85, pass) to 0.60 / 0.75 (fail). The library's retries rescue more pose_far layouts on MuJoCo than on
Isaac.

## What ran

| | Isaac | MuJoCo |
|---|---|---|
| cells | 9 conditions x {reg, hard} x seeds 962000-962019 = 360 | the same 360 |
| specs | `python -m stage compile --split parity --phase parity-n20 --l2 off --library-pkg <lineage-1 g0 library> --harness-dir /data/jane-hegemon/runs/lineage-1/seed --candidate g0-jane-harness-seed --lab-commit cb81121` gives a lineage cell exactly as a lineage compiles it: routine + `floor.hook:make_hook`, crystal `{library: jhlib_5a49b0d4.library.r2, l2: off}`, `jev: {mode: jev}` (no client with L2 off), floor realtime off, the profile's compiled faults. The layouts are identical to the scripted gate's for the same seeds (params compared byte for byte) | the same specs through `python -m sim.parity.jane plan --specs` (Isaac transport dropped, `expect_scene_sha256` = `4ef1f048297e...`) |
| where | `learning.eval.batch`, video off, one run dir per profile, 3 lanes per run, 2 runs per box. Campaign `jh-parity`: four g7.8xlarge (RTX PRO 4500, driver 580.178.04, same AMI) over the run, each prepared with `python -m stage prepare --lab-commit cb81121 --src-ref f048e5c` + the library + harness `47c94732`. Episode timeout 2400 s | `sim.mujoco.batch`, 2 x 8 lanes on one c7i.8xlarge (campaign `jh-mjprobe`), episode timeout 3600 s, same src `f048e5c` |
| wall per cell | p50 303 s (reg) / 314 s (hard), 36.2 lane-hours in total | p50 117 s, 13.2 lane-hours in total |
| valid | 360 / 360 (one timeout re-run, see below) | 360 / 360 |

Run notes:

- Seed 962000 is render-heavy on Isaac. With six of its cells running on one box, each took 750-1150 s (the
  scripted gate also saw this seed run slow). `v1:distractors_near` reg s962000 hit the 2400 s cap just before
  parking. It was scored invalid by the batch and re-run once with a 3600 s cap (valid, 655 s). Invalid rows are
  never scored (GATE.md); `compare` takes the first valid row.
- Cells were shared across boxes with batch claims (a cell started anywhere was claimed everywhere else). Three
  cells still ran twice in a race, and the two Isaac runs agreed every time (same outcome and mode).
- The first MuJoCo box was a one-time spot that AWS reclaimed mid-run. Nothing from it is used: all MuJoCo rows come
  from the second box. That box (persistent spot) was interrupted once too, kept its disk, and its batch resumed.
  MuJoCo is deterministic here, so re-running a cell gives the same result.
- The first Isaac box (`jh-jh-parity-1`) was stopped after 12 cells because it looked slow. It was only seed
  962000; the box was restarted later and used. Its first 12 rows were discarded unread (not in any comparison).

## The 24 discordant cells

The discordant cells fall into five groups. All five are routine-level differences in reach, grasp or collision; none
comes from the hook.

| group | cells | direction | what happens |
|---|---|---|---|
| layout s962003 | 8: nominal hard, different_ball reg + hard, distractors_near hard, stall_short reg, stall_long reg, missing_object reg + hard | Isaac-only successes | On both backends, attempt 1 is "pre-grasp unreachable" and the library answers `r2:approach:precheck`. On Isaac, attempt 2 reaches the ball, transport IK fails, and `r1:place:search` places it. On MuJoCo it stays "pre-grasp unreachable" 3 times (no_contact). This layout is on the reach edge: **Isaac disagrees with itself** between reg and hard here in 4 of 9 conditions |
| Isaac grasp lost at lift | 7: friction_low reg s962010, distractors_near reg s962010, distractors_near reg + hard s962011, nudge_boat reg + hard s962013, missing_object reg s962013 | MuJoCo-only successes | Isaac: "nothing between the fingers after the lift" (pushed_not_lifted), then `r2:slip:slow_search` / walls relooks fail. MuJoCo succeeds on attempt 1 |
| v1:pose_far walls | 6: s962007, s962009, s962015, reg + hard | MuJoCo-only successes | Isaac: "no collision-free grasp with both fingers clear of the fixture walls" 3 times (`r1:walls:relook` x2) -> no_contact. MuJoCo: grasps on attempt 1-3 (after `no_ball:search` / `approach:precheck`). The same layout gives the same pair on both profiles: a systematic difference in where the ball rests against the dish wall, as in the probe's v2:pose_far |
| nudge_boat s962005 | 2: reg + hard | Isaac-only successes | MuJoCo: placement not verified (missed_boat_rim) after the boat nudge, then `no_ball:search` x3. Isaac: placed first try |
| nudge_boat hard s962012 | 1 | MuJoCo-only success | Isaac: pre-grasp collision twice -> no_contact. Isaac's own reg cell for this layout succeeded |

Run-to-run yardstick, the same (condition, seed) under reg vs hard on one backend: Isaac agrees with itself in
**172/180 (0.956)**; 4 of the 8 disagreements are at s962003. MuJoCo agrees in **180/180**. Cross-backend agreement
is 0.928 (reg) and 0.939 (hard), so most of the cross-backend gap is about the size of Isaac's own noise. The
exception is v1:pose_far, where the gap is systematic (same seeds, same direction, both profiles).

## The hand checker and faults on MuJoCo (no RGB)

| per 180 cells | Isaac reg | Isaac hard | MuJoCo reg | MuJoCo hard |
|---|---|---|---|---|
| L1 hand checker, monitor questions (`monitor:l1`) | 6953 | 6750 | **0** | **0** |
| judged look-again holds (`hold:l1`) | 360 | 323 | **0** | **0** |
| PAUSE (all false: no hand in any of these conditions) | 16 in 13 cells | 4 in 4 cells | 0 | 0 |
| reflex decisions (`decide:l1`) / accept checks (`accept:l1`) | 112 / 84 | 104 / 89 | 93 / 69 | 93 / 69 |
| faults applied: jpeg / blur / freeze | 0 | 21588 / 21588 / 398 | 0 | **0 / 0 / 0** |
| faults applied: grip / effort noise | 0 | 14532 / 14532 | 0 | 13662 / 13662 |
| LLM calls (Jev, Jane realtime) | 0 | 0 | 0 | 0 |
| withheld-branch firings (cells): recentre_iterate / retry_after_pick_fail | 83 / 31 | 86 / 29 | 68 / 23 | 68 / 23 |

- **The hand checker abstains on MuJoCo.** With L2 off, its only input is the top RGB frame, and MuJoCo serves none
  (`JevSupervisor._frames()` returns `{}`), so it never asks, never holds on a judgement and never pauses. On Isaac
  it ran 13.7k monitor checks and raised 20 false PAUSE votes in 17 cells. 4 of those cells are discordant (3 at
  s962003, where Isaac is self-inconsistent anyway). MuJoCo can't measure a frame-reading judge or its false alarms.
- **The hard profile is reg plus inert sensor noise on MuJoCo.** Its camera half (jpeg, blur, freeze) has nothing to
  act on, and its grip/effort noise is applied but changed nothing with L2 off. MuJoCo hard has the **same outcome
  as reg in 180/180 pairs**, with the same decision and withheld counts. On Isaac, hard differs from reg in 8/180
  cells, and the false-PAUSE rate drops from 16 to 4, presumably because jpeg/blur lowers the checker's
  confidence. So a passing *hard* row on MuJoCo means the outcomes match Isaac's hard cells. It does **not** mean
  MuJoCo exercises the hard profile's camera faults. A lineage that wants hard to stress perception must keep those
  cells on Isaac.
- Decision sequences (the L1 reflex ids per attempt) are identical across backends in 303/360 cells.
- Strict success is lower on Isaac (0.719 vs 0.783): 52 vs 34 `station_disturbed` (not gated; nudge_boat is strict
  0 on both, as in the scripted gate).

## Fit for lineage use

- **Route to MuJoCo** (Jane-stack lineage cells, L2 off, reg or hard): nominal, v1:different_ball,
  v1:friction_low, v1:distractors_near, v1:nudge_boat, v2:stall_short, v2:stall_long, v2:missing_object.
  v1:distractors_near reg (diff exactly 0.10) and v1:nudge_boat hard (agreement exactly 0.85) pass on the line.
- **Keep on Isaac**: v1:pose_far (fails), v2:pose_far and v2:cart_parked_badly (not in this gate; the probe saw
  MuJoCo-only successes there), every RGB condition, and **every L2-on cell** (Jev and Jane realtime read frames).
- Scores still compare only within one backend and one exam digest (`docs/concepts/backends.md`). A lineage that
  moves conditions to MuJoCo needs a new exam digest; this gate doesn't make Isaac and MuJoCo scores interchangeable.

## Reproduce

```bash
L=/data/jane-hegemon/libs/rounds/lineage-1/g0-jane-harness-seed
C="nominal v1:different_ball v1:friction_low v1:distractors_near v1:nudge_boat v1:pose_far v2:stall_short v2:stall_long v2:missing_object"
for p in reg hard; do
  python -m stage compile --scenarios $(for c in $C; do echo P4a/$c/$p; done) --seeds $(seq 962000 962019) \
      --split parity --phase parity-n20 --l2 off --library-pkg $L --harness-dir /data/jane-hegemon/runs/lineage-1/seed \
      --candidate g0-jane-harness-seed --lab-commit cb81121 -o specs-$p.json
  python -m sim.parity.jane plan --specs specs-$p.json --scene-sha256 4ef1f048297e1a88fb822ae4eee624bf374ff874404518f6aa472d80989596dc --out-dir mj
done
# Isaac (a prepared jh-parity box, PYTHONPATH = lab + ~/jh/src + ~/jh/libs): one run dir per profile
python -m learning.eval.batch --plan specs-reg.json --out runs/isaac-reg --lanes 3 --episode-timeout 2400   # + hard
# MuJoCo (CPU box, sim/README.md env + CPU torch for the r2 hand checker)
python -m sim.mujoco.batch --plan mj/plan-reg.json --out runs/jg-reg --lanes 8 --episode-timeout 3600       # + hard
python -m sim.parity.jane compare --isaac-runs reg=runs/isaac-reg hard=runs/isaac-hard \
    --mujoco reg=runs/jg-reg hard=runs/jg-hard --conditions $C --seeds 962000:962020 --json results-n20.json
```

The run dirs are on the devbox at `/data/jane-hegemon/janegate/runs/` (crystal frames not copied) and the specs at
`/data/jane-hegemon/janegate/plans/`. `results-n20.json` keeps every cell's Isaac and MuJoCo summary (`cells[]`),
the per-condition, per-condition x profile and per-profile tables, `profile_consistency`, `diagnostics`,
`discordant` and `gate.verdict`.

Cost: four Isaac boxes (about 9 box-hours of g7.8xlarge spot in total, $0.64-0.71/h, ~$7.5) and three CPU boxes
(about 2 box-hours of c7i.8xlarge spot, ~$0.7), roughly **$8 compute** plus about $1.6 of root EBS. Every box was brought down: the new ones terminated, and the existing
parity box `jh-jh-parity-1` stopped as it was before.
