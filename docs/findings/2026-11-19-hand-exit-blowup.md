# hand_block_path NaN: the chaos hand's exit teleport (Nov 19)

**Answer.** The "planner NaN" of the [lanes-per-box](2026-11-19-lanes-per-box.md) apparatus finding is not a planner bug.
The PhysX robot state goes non-finite when the chaos hand, after an **abort** (the robot came within 5 cm / 2 cm of it),
is teleported to its park pose while it still touches an arm that kept moving toward it. The planner's
`int(np.ceil(NaN))` is only the first code that reads the NaN joints. Fixed in the lab, world side only, at the source:
the hand's exit teleport waits until the hand is clear of the arms
([physical-ai-lab `cce64b7`](https://github.com/Exowatt-ExoDyne/physical-ai-lab/commit/cce64b761a9ef26230c145ecd84fe0896e60360d),
on `cb81121`; on main as `e0a4633`). It enters lineage 4 as `lab_commit: "cce64b7"`; lineages 2 and 3 keep `cb81121`.

**Question** (overseer, worker nan-planner, Feads robot-qor under robot-cdc). `P4a-v2_hand_block_path-hard` at train
seed 940680 runs about 11 times slower than real time after `planner.cartesian: cannot convert float NaN to integer`.
How wide is it, why does it happen, and what is the minimal correct fix for lineage 4?

## Scope: lineages 1 to 3 (read only)

13,161 lab result files (every `result.json` and `result_infra_*.json` under `runs/lineage-{1,2,3}`). Every NaN error is
on a physics blow-up row (`sim_blowup`, kind "non-finite state"); every blow-up but one cell is `v2:hand_block_path`,
on Isaac. MuJoCo never runs it (isaac-only, `sim/mujoco/routing.py`).

| split | cells | lineages (cells) | how they ended |
|---|---|---|---|
| train | 6 | L1 4, L2 1, L3 1 | 26 final rows: 24 failures `sim_blowup (second time)`, 2 invalid; 31 extra infra attempts |
| dev | 10 | L1 2, L2 6, L3 2 | L1/L2: blown records scored as failures (no exam `blowup` key); L3: invalid (D30) |
| guard | 4 | L2 2, L3 2 | L2: scored failures; L3: invalid |
| held-out, first-time | 0 | | no lineage ran `final`; first-time tasks have no hand condition |

The single other blown cell, `v1:cart_offset` reg dev seed 960401 in lineage 2 (15 of 15 records), has no hand. It is a
different cause and stays out of this fix.

**Fairness.**

- **Lineage 3 is fair.** The same 2 dev cells (reg seeds 960565 and 960569) and the same 2 guard cells are invalid for
  every arm. Each layout blows up deterministically (D30), and invalid cells drop from every arm alike.
- **Lineages 1 and 2 are not exactly fair.** Blown records counted as failures and fell unevenly across arms: 3 to 7 of
  336 dev-off records per arm in lineage 2, for example seed 960562 reg 12 of 14 records and seed 960582 hard 6 of 14.
  The difference between two arms of a generation is at most 4 records of 336, about 1.2 % of the objective, below the
  MDE (0.032). No lineage promoted a candidate.
- **The train seed.** 940680 hard blew up in 13 of 44 lineage-2 records and 8 of 15 lineage-3 records. Its pair-mate
  940681 never did (0 of 49); it was slow in speed-l4b only because it shared the lane.

## Root cause

- **Where it starts.** 165 blown episodes. Every one had a hand **abort**. 163 of 165 diverge in the very frame
  where `learning/chaos/v2/ops_hand.py` `_op_abort` ends: a 0.15 m retreat in 0.45 s, then a **teleport to PARK** with
  no clearance check. No episode without an abort ever blew up.
- **Why the abort is different.** The planned teleports (park to the entry pose, the exit pose to park) are held
  `hand.ARM_CLEAR` (6 cm) from the arms when they are planned, and never blew up. An abort happens because the arm is
  moving into the hand, and the arm keeps coming during the retreat. Reconstructed from the traces (lab FK at the
  logged joints), all 70 blown aborts with a trace had the hand within 2.3 mm of an arm's collision spheres at the
  teleport (median −11 mm, overlapping). The non-blown aborts had a median of +4 mm.
- **Why it is slow, not a clean failure.**
  - The scripted executor has no non-finite check; only `vla_client` has `SimBlowup`.
  - The routine and Jev retry on NaN joints (`planner.cartesian` / `_n_steps` / `smooth_path_time` all raise
    `int(NaN)`) until the policy horizon: about 136 s of simulated time against about 14 s, or about 1,400 s of wall
    time against about 300 s.
  - The lab's `episode.py` then re-runs a first blow-up as infra (BAKEOFF A3), so the cell holds its lane for about
    2 × 1,400 s, up to the lane timeout.

## Fix (lab `cce64b7`, two files)

- **`ops_hand.HandOps.on_tick`.** Before an exit teleport (any waypoint to PARK after the first), the server measures the
  live clearance: hand sample points against the arms' link-origin segments plus the TCP, the measure `hand.ARM_CLEAR`
  uses. If it is under `EXIT_CLEAR` (0.10 m), the hand keeps withdrawing away from the arms and upward (0.15 m in
  0.45 s, the abort's own retreat) and re-checks, up to 6 times, before it parks. A clear exit is byte-for-byte the old
  plan.
- **What it does not touch.** It changes only the world's hand. Nothing touches the robot, its model or its controller:
  no limit, clamp or bound. No NaN is caught downstream; the teleport that produces it no longer happens.
- **`test_hand.py` `test_exit_teleport_waits_until_clear`.** A far arm teleports on time with the same poses; a near arm
  is withdrawn until clear first. All 14 hand tests and the compound, scene, sensing and temporal chaos tests pass.

## Verification on Isaac (train seeds only)

**Setup.** Campaign `jh-nan`, two g7.8xlarge spot boxes, Nov 19 04:38–06:49Z. Each arm ran 26 train cells, compiled
as a night's rehearsal arm (the lineage-4 exam hooks, L2 off, library `base-r1`, the lineage-3 seed harness):

- `v2:hand_block_path` reg and hard at reps 0 to 9 (train blocks 940660–669 and 940680–689);
- `v2:hand_steal_relocate` reg and hard at reps 0 and 1;
- `nominal` reg and hard at rep 0.

**Arms.** Old `cb81121` twice (A1 on box A, B2 on box B); fixed `cce64b7` once (B1). Data:
`/data/jane-hegemon/nanfix/` (`run.py`, `score.py`, `results.json`, `run/events.jsonl`, `box-logs/`).

| | old (cb81121) | fixed (cce64b7) |
|---|---|---|
| **940680 hard, the NaN seed** | both arms blew up at the same frame as in lineage 3 (t 8.72 s / 8.68 s), then NaN errors in the planner; attempt 1 ran to the horizon (136 s simulated, 1,636 s / 1,495 s wall), then the lab re-ran it; both still running after 64 min / 6 min when stopped | abort, then 2 exit withdrawals (clearance 3.3 and 2.8 cm, the arm followed), then the teleport; no blow-up and no NaN; a valid ordinary failure (`ball_on_floor` after `pick_failed`), 17.5 s simulated, **545 s wall** |
| hand_block_path success, the 19 other cells | 29 / 38 = 0.763 (95 % CI 0.608–0.870) | 15 / 19 = 0.789 (0.567–0.915) |
| outcome agreement on the 25 other cells | old vs old 22 / 25 = 0.88 | fixed vs old 47 / 50 = 0.94 |
| median wall per cell, other cells | 349 s | 318 s |

**Reading.**

- **The NaN seed** ends at normal speed in the fixed arm, as a failure the routine reports in the normal way.
- **The other 25 cells** are unchanged within Isaac's own noise. The 3 fixed-vs-old discordances (reg 940661 and
  940663, hard 940686) are the 3 cells where the two old runs also disagree; the speed-l4b noise floor is 0.89.
- **Where the hand path changed.** The extra withdrawal fired in 5 of the 25 other cells: after an abort in 4 of them,
  and at a planned exit the arm had moved toward in 940661. In the 4 abort cells the outcome was the same in all three
  runs. 940661 is one of the noisy cells.
- **What was not run.** A second fixed run (A2) was skipped to stay inside the $10 cap. Two terminated boxes cost
  about $6.2 (fleet estimate, compute and root EBS).

## What lineage 4 changes

- **The exam.** `pack/exams/lineage-4.json` gets `"lab_commit": "cce64b7"`; Hegemon edits it. On this tree
  (origin/main `c618c46`) the lineage-4 exam digest moves from `7f6cce6d59233df8` to `211ec6b7987ed1fd`. That is the
  only change: `lab_commit` hashes the lab tree, and the tree differs from `cb81121` only in `ops_hand.py` and
  `test_hand.py`.
- **Lineages 2 and 3.** Their exam files and `lab_commit` are untouched, so their digests are unchanged.
- **Boxes.** No AMI change. `stage.box.build_lab` makes `/data/jane-hegemon/lab/cce64b7` with `git archive` from
  `~/src/physical-ai-lab`; the commit is on its main. `ensure_ready` re-prepares each box for the new commit
  automatically, about 30 s per box. MuJoCo lanes prepare the same tree; their scene is unchanged and they never run
  the hand.
- **Tests that name `cb81121`.** They are lineage-3 fixtures or literals (`scripts/tests/test_ft_e2e.py` reads EXAM3,
  plus the stage tests' literal job dicts). They need no change.
