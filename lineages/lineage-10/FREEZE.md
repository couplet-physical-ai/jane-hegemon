# Lineage 10's freeze (Era 2 step 2)

Written by era2-freeze-l10 for Hegemon, Nov 24 (P3 at 14:51Z by era2-freeze-l10; rebuilt 16:17Z (D115 rule 1, the eight) and ~17:20Z (D119 switch) by era2-freeze-l10b). The exam: `pack/exams/lineage-10.json`; the rule: `pack/ADOPTION-RULE.lineage-10.md`; the boundary checklist: `BOUNDARY.md`; the working log: `/data/jane-hegemon/era2/freeze-l10.md`.

**FROZEN AND REHEARSED.** Exam digest `(computed at the freeze)`, lab pin `ff45e74`, families [0, 1, 3, 5, 7]. Cut-off: 14:13:52Z Nov 24 (Hegemon, box-share.txt: lineage 9's last generation-1 night ended).

## What is in the exam, per family

Known tasks after the driver's graduation and rotation (modelled offline; the Vault's carry and draw are not), first-time tasks before the Vault's family-stratified split (dev 2, held out 1 per family when it has 3).

| family | known | first-time (new) | sealed carried from lineage 9 | lighting (known + first-time) |
|---|---|---|---|---|
| 0 pick-and-place | P4a + 6: T461, T531, T533, T576 and two held-out tasks | 3: T563, T567 and one held-out task | - | dim 6, normal 2, variable 1 |
| 1 insertion and assembly | 3: T914, T916, T917 | 1: one held-out task | - | dim 1, normal 2, variable 1 |
| 3 articulated objects | 3: T932, T933, T937 | 2: T831 and one held-out task | 1 (dim) | dim 2, normal 2, variable 1 |
| 5 tool use | 2: T953, T956 | 3: T954, T958 and one held-out task | - | normal 1, variable 4 |
| 7 in-hand reorienting | 4: T871, T972, T973, T975 | 3: T978, T979 and one held-out task | 1 (dim) | dim 3, normal 2, variable 2 |

Lineage 9's sealed held-out tasks: 3 carry over (counts only; T001 is withdrawn, D99 note 24). If lineage 9's generation 1 retains, the Vault carries them into lineage 10's first-time draw; if it promotes, lineage 9's final releases them and they graduate to known. Their D111 cuts are applied from `(no file)` (beside the Vault) at that moment.

**Lighting (D99 notes 9 + 25; Hegemon's dim ruling of Nov 24 11:58Z), per family as it enters, counting its sealed carried tasks:**

- family 1: dim 1 of 4; rule C met by the family (T916)
- family 3: dim 3 of 6 (with its sealed carried task); rule C met by the family (T831)
- family 5: dim 0 of 5; rule C met by the family (T953, T954, T956, T958)
- family 7: dim 4 of 8 (with its sealed carried task) after withdrawing T974 (carried, dim, nominal-only under D111, highest id first); rule C met by the family (T979 and another task)

**A short step (D107 rule 2):** D107 rule 2: one new family qualified at the cut-off; wiping, lab handling and multi-step are each one task short and wait for lineage 11; no lineage is held (D52, D107). Qualifying new families: [5] of [5, 6, 8, 9] (minimum 2); held: family 6: below the minimum 1 + 2 (D99 notes 5, 26); family 8: below the minimum 1 + 2 (D99 notes 5, 26); family 9: below the minimum 1 + 2 (D99 notes 5, 26).

## What was cut, and why

- T911: `nominal` (D111: no recorded win on the lineage's world by the cut-off (not in the records table)); `v:misaligned` (D111: no recorded win on the lineage's world by the cut-off (not in the records table)); `v:tight` (D111: no recorded win on the lineage's world by the cut-off (not in the records table))
- T916: `v:occupied` (D111: no recorded win on the lineage's world (no recorded win on 0c2757a; routine fault: carries on: fits_routine.HangFit reports kit:clear and hangs over the o); `v:tip` (D111: no recorded win on the lineage's world (no recorded win on 0c2757a; routine fault: carries on: fits_routine.HangFit (as v:occupied) (D111)))
- T972: `v:facing` (D111: no recorded win on the lineage's world (no recorded win on 0c2757a; routine fault: latch: inhand.FlipOver sets _flip_done on the first stop; later attempt); `v:blocked` (D111: no recorded win on the lineage's world (no recorded win on 0c2757a; routine fault: latch: inhand.FlipOver sets _flip_done on the first stop (D111)))
- T973: `v:facing` (D111: no recorded win on the lineage's world (no recorded win on 0c2757a; routine fault: latch: inhand.FlipOver (D111))); `v:blocked` (D111: no recorded win on the lineage's world (no recorded win on 0c2757a; routine fault: latch: inhand.FlipOver (D111)))
- T974: `v:facing` (D111: no recorded win on the lineage's world (no recorded win on 0c2757a; routine fault: latch: inhand.FlipOver (D111))); `v:blocked` (D111: no recorded win on the lineage's world (no recorded win on 0c2757a; routine fault: latch: inhand.FlipOver (D111)))
- T001 withdrawn: D99 note 24 (rule 3 applied 08:02Z): no recorded win on the lineage-10 world; withdrawn from the sealed set
- T974 withdrawn: D99 notes 9+25, Hegemon's dim ruling (Nov 24 11:58Z): family 7 over half dim counting its sealed carried tasks; a carried public dim task with no challenge condition left (D111), highest id first
- T911 -> reserve: superseded by T917

## Keys

| key | value |
|---|---|
| `lab_commit` | `"ff45e74"` |
| `world_marker` | `"world-l10"` |
| `champion_repeat` | `{"gate": true, "from_gen": 1, "guard": true, "lanes": "first"}` |
| `library_view` | `"narrow"` |
| `task_packages` | `"per_cell"` |
| `lane_boot` | `"paused"` |
| `night.ship_style` | `"refuse"` |
| `veil.shift_times` | `"staggered"` |
| `era2.short_step` | `true` |
| `era2.conditions_cut` | `5` |
| `first_time.power` | `{"budget_frac": 0.5, "sd": 0.431, "se_k": 0.0151, "se_k_heldout": 0.0178}` |
| `era2.record_pending` | `[]` |

- NOT shipped: `jane_route`: no credential (jh-jane-route; lineage 11)
- NOT shipped: `D114 rule 4 (a conformance row refusing a scored cell on another GPU model)`: needs per-cell validity in stage/lanes.py: lineage 11
- Not in lineage 10 (lineage 11): the look layer (objects level 7, render level 8), the imx678 feed, the camera paragraph, canary v3, `jane_route` (no credential).

## Rehearsal

- dry2 (no boot key, lab 0c2757a, per_cell + narrow + D110 keys, tree = main + every branch + the folded boundary.patch): static stages PASSED; generation-0 day 24/24 shifts valid; the night built the scrubbed runtime copy (rt e71b85d4d994: layout rt-5, URDF comments 0, 'real robot' 0, replay.py line 1 new, KEY.json no /home); its workspace showed staggered shift times (0 starts on :00, 0 same-second starts on a bench) and the narrow labels ('kit' / 'P4a', the station by its label). Stopped at 12:13Z to give its lanes to dry3.
- ship gate with night.ship_style refuse, on the real night's replay logs and runtime: a planted vocabulary word refused before any build with file:line only; removed, the same gate passed (build, clippy, 39 tests, replay 823 questions).
- lineage 9's three morning faults re-injected on the lineage-10 state: conformance without the wrist hook CAUGHT; stored cut-condition rows CAUGHT; the forced start library cannot recur (D104's check declines it on this seed).
- lineages.py refreeze 10 --dry-run: refused correctly before the boundary (lineage 9 not ended); the re-freeze path is covered by scripts.tests.test_d104_boundary.
- reference arm survival: lineage 10's arm runs in its own user unit (cgroup outside the lineage unit), re-adopted by later rounds (unit test + a live systemd-run probe); a real pack restart with the arm running was not rehearsed.
- dry3, the whole generation WITH lane_boot paused (lab ff45e74, per_cell, narrow, D110 keys, champion repeat gate) on a dedicated g7.8xlarge (6 lanes), 12:27-14:31Z: day 24/24 valid; Jane's night ran paused (code gate passed with ship_style refuse, rehearsal 18 + 18 cells, 0 invalid; not shipped: its two discordant reruns ran out of the 45-minute cap on 6 lanes); dev L2 off, dev L2 on and guard 24/24 valid each, paused in every arm, 0 invalid; the core's generation-0 record written (dev objective 0.958, guard 0.875); pack compare, selection gate and pack gate ran; generation 1's drafter drafted 3 (lint clean) and its day started paused. Rows not passed: the per-cell conformance row twice (other workers' old task bundles on the shared box: history, not the key) and the reference-arm stage (a rehearsal harness artefact: it reads the lineage number from the exam file name, so the arm did not run).
- The night's timing: 327 s a shift paused against 233 s standard in the standard-boot rehearsal, explained by box load (6 lanes on one box against 2.2 per box), not the boot (one-box measure: 131 s paused against 139 s standard an episode). A night with a 90-minute cap was started at 14:38Z on the same box (unit jh-rehearse-l10n90); its result is added to the working log (freeze-l10.md) when it ends; it does not reopen the call.
- The reference arm's entry ran under the key with --fake on a stand-in draw (36 cells compiled, lane_boot paused in its job); its cells on real lanes under the paused boot were NOT rehearsed.

## Purges (D108 rules 11, 12)

- D108 rule 12: the driver (scripts/lineages.py, main 3d86769) runs stage purge-packages --all --sealed-of pack/exams/lineage-10.json then --verify over every running box right after the freeze; rc != 0 blocks the start (retried hourly); the per-box listing is in runs/lineage-10/freeze.log.
- D108 rule 7: with task_packages per_cell the driver runs stage purge-packages --campaign jh-l1 (no --keep-want) once after the freeze, before the start; rc goes to freeze.log, never blocks. By hand if needed: cd ~/src/jane-hegemon && JH_EXAM=$PWD/pack/exams/lineage-10.json timeout 3600 python3 -m stage purge-packages --campaign jh-l1
- Before dry3: f3-known-2 purge-packages --sealed-of lineage-9 --verify exit 0.

## Required sentences (every lineage-10 report; verbatim)

- "the gain comes from removing a simulator artefact (the rigid pads' force chatter), so the new world is more faithful, not easier by design"
- "known defect: the finger pads are over-damped, a held part sits up to 0.8 mm off-centre, and sideways push-in insertions stall more often than they should"
- "Jane's camera feed is noisier and softer than the real camera's"
- "a family score measures Jane's decisions and recoveries on top of a scripted motion, not Jane inventing the motion"
- "until lineage 10, Jane's library could have read other tasks' work orders at run time; a scan of every shipped library found no such read"
- "pick-and-place is not comparable across the world-l10 mark"

## By hand at the boundary (Hegemon)

1. D114 hand-over as soon as lineage 9 has ended: python3 lineages/lineage-10/d114-tools/handover.py --apply (BOUNDARY.md section), then lab trees, purge --verify and the way-back test on the two RTX PRO 6000 boxes.
2. Reference arm (Addendum 2): book lanes on US g7.8xlarge Era-2 boxes with ~/jh/lab/ff45e74 beside READY and write /data/jane-hegemon/driver/refarm-boxes-lineage-10.json before generation 0's round ends.
3. Core update after lineage 9's final: ~/src/hegemon ff-only to 78d374e5 (hegemon PR #18), then the pack suites; lineage 10's start waits for it (a conformance host row with the champion-repeat gate).
4. After lineage 10's first night: read its new runtime dir (BOUNDARY.md D110 checks) and the first libscan events.
5. D112 rule 3(b): tasks not re-run under the key enter on their 0c2757a record; their re-runs finish during generation 0 on boxes outside the lineage (era2-l10-records).
6. l10-tenant-rule (33782ea): from a worktree at the branch, timeout 900 python3 scripts/tenant_dryrun.py --prefix jh-era2- (10:58Z: 8 of 8 DEFER -> busy (ours), none idle), then merge it.

## Decisions applied at the freeze

- D113: l10-gate-closed (15fbabfd, jh-gate-review SHIP) is merged (main 9bd09885); the rule's Selection paragraph states D113 rules 2-4 and 8-11 as the gate enforces them (variant ship); exam champion_repeat.lanes "first". The hegemon core must be 78d374e5+ (void-generation hook): lineage 10's start waits for it.
- D114: every scored cell on RTX PRO 4500 g7.8xlarge: lineages/lineage-10/capacity-plan.json = 72 lanes (the 10 h rule: 1.42 h a library pair, no reps cut); the two RTX PRO 6000 boxes go to the Era-2 pool at the boundary.
- D112 rule 1: the paused boot is IN for lineage 10 (Hegemon 14:42Z, main f256bf38, from dry3's whole generation): exam lane_boot "paused", lab ff45e74. Fallback if the key fails on real lanes at the start: jh-noise-gate's "paused boot out" variant (not the plain gate on the standard boot).
- D115 rule 1 (Hegemon, Nov 24 15:18Z): first-time scenarios run four times (D115): with two, a candidate truly equal to the champion would be promoted about 15 % of the time instead of 10 %. Exam key `first_time.power.budget_frac` 0.5 only (no `sd`, `se_k`, regression-gate change: those are the standard-boot fallback, D115 rule 2); the power plan gives R 4 on every possible family-stratified draw (k_F 54, tol_F 0.0374 instead of 0.053 at R 2; first-time dev cells per library 324 of the 330.5 the budget allows).
- Lineage 9's eight unseen pick-and-place carry tasks (first_time_carry): 8 re-entered the first-time pool with a recorded win on the new world (all 17 conditions won, paused key, era2-l10-records-b by 16:00Z) (all eight are held-out tasks); 0 were cut on no win; 0 are record-pending. The pool tasks wait unseen in lineage 10's first_time_carry (family 0's first-time set is its own T563, T567 and one held-out task): no cell of them runs in lineage 10, and the 10 -> 11 boundary merges them back.
- D119 (Hegemon, Nov 24 17:12Z; D117's trigger met: an identical candidate fails the first-time check 1.55 % of the time in the deciding high-contact scenario, limit 1 %): switched before the freeze, so lineage 10 freezes once with D115 rule 2's tolerances: `first_time.power.sd` 0.431, `se_k` 0.0151, `se_k_heldout` 0.0178 (tol_K 0.0387, tol_F 0.0751 at k_F 54, R 4) and `regression_gate.max_lost_per_28` 3; the boot stays paused, R stays 4, no task, seed or cell changes.
- D119 addendum (overseer, 17:13Z): a lineage-10 promotion is provisional until the sealed final; the step ends at generation 1's verdict (era2_step.end_after_gen 1), so the final follows it at once.

## Open risks

- Family 3 has no new direct-known task: it enters on its carried known tasks (T932 T933 T937) with T831 and one held-out task first-time (D107 rule 3 reading); dim 3 of 6 counting its sealed carried task (exactly half).
- T871 passed its canary by one probe (7/12 against the dressed control's 6/12); the canary is not re-asked under the key (D112 rule 5).
- Camera renderer remainder: each paused cell takes one of two nearly identical trajectories; no outcome flip in 98 paused runs (D112).
- The 3 sealed carried tasks enter with their full condition lists (B3: fresh-seed re-check 24/24 each, D111 inside the Vault: no cut).
- D114: scored cells on RTX PRO 4500 only, held by the capacity plan (72 lanes), the campaign move of the two RTX PRO 6000 boxes and launch-types.json; the conformance gate has no refusing GPU row (lineage 11).

## D124: after the Vault's draw (Hegemon, Nov 24 20:11Z; jh-refreeze-10; before any lineage-10 cell)

- Lineage 9's final (17:28Z) scored its held-out tasks, so at the 9 -> 10 boundary they graduated instead of being
  carried sealed as this file's tables (built 17:19Z) assume: T003 and T025 joined the known set (745 known dev cells per
  library, not 661), T004 rotated out to the reserve (family cap 7), T001 (withdrawn) went to the reserve. The
  "sealed carried from lineage 9" column above is therefore empty in the frozen exam.
- The D52 ready-pool join (scripts/lineages.py ready_pool) did not read era2.withdrawn / era2.reserve and re-admitted
  T001 (86f837c9); the Vault drew it into first-time dev. A lineage is drawn once (vault/firsttime.py), so the draw is
  kept: T001 left first_time.tasks and first_time.dev after the draw; the sealed set, its seeds and R are unchanged.
- Plan (plan_power on the drawn split, D115 rule 1 + D119 power keys, first_time.power.max_reps 6 because the sealed
  cells carry 6 seeds each; the rule alone would give R 7): 12 first-time tasks = 7 dev + 5 sealed; R 6, k_F 38,
  tol_K 0.0387, tol_F 0.0731, held-out tol_K 0.0456, tol_F 0.0851; first-time dev cells per library 304 = 0.408 of 745.
- Family 1 has no first-time dev task, as in the designed exam: its F and O read "-" (no first-time dev cases)
  until the final, never 0.
- Lineage 11's boundary: drop first_time.power.max_reps with sd / budget_frac (ft_settings carries power forward).
