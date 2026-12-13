# Lineage 6's nights ship nothing: the train pool has no twin-winnable headroom left (night-diag, Nov 21)

**Question** (Hegemon, Nov 21 09:10Z). Lineage 6 has shipped 0 of 8 nightly libraries. Lineages 4 and 5 shipped
nights with rehearsal margins of +9 to +11. Why?

**Answer.** The ship floor is not what stops lineage 6. The rehearsal apparatus is not either: it ran better in lineage
6 than in lineages 4 and 5. The cause is headroom. A night ships only when its library_in fails, on the twin, a whole
family of train cells that one recovery fixes. Every lineage-4 and lineage-5 ship came from such a pocket. In lineage
6 the pocket is gone:

- **Ship tally.**
  - Libraries that still had a pocket shipped **10 of 12** nights: the r1-rs seed in lineage 4 (4 of 4) and hybrid-rs
    in lineage 5 (6 of 8).
  - Libraries without one shipped **0 of 24**: hybrid-rs in lineage 4 (0 of 10), hybrid-rs-2 in lineages 5 and 6 (0 of
    12), and lineage 6's seed 2a51ad46 (0 of 2).
- **Where the wins came from.** **74 of the 86** wins in shipped nights fell on one newly graduated family:
  - lineage 4: T302 v:full/v:offset/nominal-reg and T306 v:taken. The baseline completed 0-3 of 22-36 runs per
    scenario; Jane's libraries completed 12/24 to 36/36.
  - lineage 5: T419/T430 v:tipped. The baseline went 0/36 to 0/65; Jane's libraries went 22/34 to 62/64.
  - No night in any lineage won more than 2 P4a cells.
- **Lineage 6 has no such family.** Lineage 6's library_in (hybrid-rs-2, which carries D82's look-again fix, or
  2a51ad46, which carries lineage 5's own tipped fix) already completes **90 %** of the newly graduated tasks on the
  twin. Lineage 4's seed completed 50 % and lineage 5's hybrid-rs 62.5 %.
  - **What is left** is 20-25 failing cells per 84. **16-17** of them are dead ends: no library in any lineage has done
    them, or no lineage-6 library has done them in ≥ 3 runs.
  - The rest are flaky cells whose wins wash out under the repeats. Only **5 of 24** first-pass wins survived (21 %),
    against 85-95 % in shipped nights.
- **What Jane worked on.** Every lineage-6 night aimed at the pose failures the floor logs show (turned off the slide
  line, lying on its side, not seated). On the twin these orders come out **done on both libraries**, or **not done on
  both**.
  - The fixes save an attempt and a call, which the done-sense W−L cannot credit.
  - The other target, gloved hands over the P4a dish, is a floor-only situation: the twin never shows it.

Read-only diagnosis. Scripts and outputs are in `/data/jane-hegemon/diag/night_stall_*.py` / `.json` / `.md`. No
boxes, lanes or canary calls were used.

## How the numbers are made

- **done** is the ship rule's sense (`night/spool.py _done`): success, and not a disturbed station. Invalid or cutoff
  rows do not count.
- **The baseline's first pass is a lineage-wide cache.** `stage/round.py` names it `rehearse-base-<sha>`, so it is one
  draw per (cell, library_in), reused by every rehearsal of the lineage. Repeats run fresh shifts on both arms (the
  same seeds).
  - Across rehearsals, the old first pass therefore shows 0 disagreement. The flip rates below come from the fresh
    repeats.
  - The lineage-2 finding (`docs/findings/2026-11-17-rehearsal-noise-floor.md`) first noted this cache.
- **A cell** is (scenario, seed). The day pool is the same set of cells every night of a lineage. L6 has 172 cells:
  84 P4a and 88 T-task cells.

## Q1. What each lineage-6 night rehearsed

**Day pool** (identical every night, 172 orders; room and verb per task):

| task | orders | room | verb / condition | known or first-time-like |
|---|---|---|---|---|
| P4a | 84 | lab bench, P4a station | transfer the ball, 21 conditions × reg/hard | known |
| T302 | 12 | parcel hub | transfer (offset, full) | known (from L3) |
| T306 | 12 | loading dock | stack (glare, taken) | known (from L3) |
| T419 | 8 | fabrication shop | stand (tipped) | first-time-like (from L4) |
| T430 | 8 | garden-centre yard | stand (tipped) | first-time-like (from L4) |
| T444 | 8 | winery terrace | slide (snag) | first-time-like (from L4) |
| T458 | 8 | materials cold room | seat (jam) | first-time-like (new in L6 train) |
| T459 | 8 | materials cold room | slide (snag) | first-time-like (new in L6 train) |
| T017 | 8 | (held-out task: withheld) | (withheld) | known (from L4) |
| T026 | 8 | (held-out task: withheld) | (withheld) | known (new in L6 train) |
| T006 | 8 | (held-out task: withheld) | (withheld) | first-time-like (new in L6 train) |

Floor (day, Jev on): 147 of 172 done, 15 not done, 10 disturbed station. The g0 day had 144, 20 and 8.

**Every rehearsal.** "known / first-time-like" counts known cells (P4a and the known tasks) against first-time-like cells. "disc" is the number of first-pass discordant
cells, each repeated twice on both libraries. Defer is would-defer per order, new/old, with the D43 bound.

| night | reh | status | orders | known / first-time-like | P4a | first-pass W/L (disc) | repeats | final W/L (W−L) | paired | not run | old done | defer new/old (bound) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| g0 seed n0 | 1 | ok | 20 | 10 / 10 | 9 | 0/3 (3) | 2 × 3 | 0/2 (−2) | 20 | 0 | 13 | 1.77/1.15 (1.94) |
| g0 seed n0 | 2 | ok | 84 | 54 / 30 | 31 | 2/5 (7) | 2 × 7 | 1/2 (−1) | 84 | 0 | 64 | 1.53/1.79 (2.73) |
| g0 seed n0 | 3 | ok, deciding | 84 | 54 / 30 | 31 | 2/3 (5) | 2 × 5 | 1/0 (+1) | 84 | 0 | 64 | 2.53/1.52 (2.40) **over** |
| g0 seed n1 | - | agent killed (rc −9, OOM) at 8.8 min | | | | | | | | | | |
| g1 1d19 n0 | 1 | cutoff: rig refused every lane (005969b) | 84 | 36 / 48 | 28 | - | 0 | - | 0 | 84 | 61 | - |
| g1 1d19 n1 | 1 | ok | 84 | 56 / 28 | 37 | 4/2 (6) | 2 × 6 | 1/0 (+1) | 84 | 0 | 59 | 2.31/1.86 (2.83) |
| g1 1d19 n1 | 2 | ok, deciding | 84 | 56 / 28 | 37 | 4/2 (6) | 2 × 6 | 0/2 (−2) | 79 | 5 | 59 | 16.19/2.22 (3.28) **over** |
| g1 c454 n0 | 1 | ok | 84 | 36 / 48 | 24 | 2/3 (5) | 2 × 5 | 0/2 (−2) | 84 | 0 | 61 | 1.64/2.37 (3.46) |
| g1 c454 n0 | 2 | ok, deciding | 59 | 20 / 39 | 17 | 1/1 (2) | 2 × 2 | 1/0 (+1) | 59 | 0 | 38 | 2.44/1.89 (2.86) |
| g1 c454 n1 | 1 | ok | 65 | 17 / 48 | 11 | 2/2 (4) | 2 × 4 | 0/3 (−3) | 65 | 0 | 51 | 1.89/2.48 (3.60) |
| g1 c454 n1 | 2 | ok, deciding | 60 | 12 / 48 | 0 | 1/1 (2) | 2 × 2 | 0/0 (0) | 59 | 1 | 51 | 2.94/2.16 (3.20) |
| g1 e178 n0 | 1 | ok | 10 | 1 / 9 | 0 | 0/0 (0) | 0 | 0/0 (0) | 10 | 0 | 5 | 5.00/1.30 (2.12) **over** |
| g1 e178 n0 | 2 | ok, deciding | 84 | 54 / 30 | 31 | 2/7 (9) | 2 × 9 | 0/1 (−1) | 84 | 0 | 60 | 1.75/1.26 (2.08) |
| g1 e178 n1 | 1 | ok | 12 | 3 / 9 | 1 | 0/0 (0) | 0 | 0/0 (0) | 12 | 0 | 5 | 5.00/5.17 (6.96) |
| g1 e178 n1 | 2 | ok | 84 | 53 / 31 | 29 | 2/1 (3) | 2 × 3 | 0/1 (−1) | 84 | 0 | 61 | 1.77/1.28 (2.10) |
| g1 e178 n1 | 3 | ok, deciding | 84 | 53 / 31 | 29 | 2/2 (4) | 2 × 4 | 1/1 (0) | 84 | 0 | 61 | 1.39/1.23 (2.04) |

- **Refusals, which do not count:** 4 rehearsals were asked at 172 orders against the 84 cap, and 2 were outside
  /work.
- **Code gate:** passed 15 of 15. No rehearsal was refused by the gate.
- **Selection:** Jane chose the orders the same way every night: the not-done and disturbed orders first, then the
  orders of the groups she changed, then a fill. So 20-25 of each full set are cells the baseline did not complete.

## Q2. Is the floor of 2 reachable at lineage 6's sizes?

**Flip rates.**
- **First pass.** In lineage 6, a first pass disagrees on **5.2 cells per 84** on average (range 0-9). The model's
  null flip mass on the same cells, Σ2p(1−p), is 4.2-8.0. The rehearsals are therefore near-null.
- **Phantom first-pass wins.** Because the cache is one draw per cell, an unlucky cached cell turns up as a first-pass
  "win" in every lineage-6 rehearsal that includes it.
  - WO-4128 (P4a v2:hand_steal_relocate/hard): the cached baseline is not done, its fresh repeats are done 2/2, and
    the new arm is done 3/3. It is 1d19 n1's only win.
  - WO-7112 (a held-out task's cell) behaves the same way.
- **Repeats against the cached baseline.** On repeated cells, the baseline's fresh repeats agree with its own cached
  first pass only **39 of 82** times for hybrid-rs-2 in lineage 6 (20 of 30 for 2a51ad46), and 9 of 42 for
  hybrid-rs-2 in lineage 5. The rate is 120 of 142 for
  the lineage-4 seed and 166 of 194 for lineage-5 hybrid-rs. In lineage 6 the discordant cells are the baseline's luck,
  not library differences.
- **Survival.** First-pass wins that survive the majority of 3:

| group | full rehearsals | first-pass wins → final | first-pass losses → final | first-pass discordant / 84 |
|---|---|---|---|---|
| L4 shipped nights | 4 | 38 → 36 (95 %) | 15 → 6 | 13.2 |
| L5 shipped nights | 5 | 48 → 41 (85 %) | 9 → 5 | 15.8 |
| L4 not shipped | 9 | 22 → 8 (36 %) | 19 → 7 | 6.3 |
| L5 not shipped | 2 | 6 → 2 (33 %) | 8 → 3 | 7.0 |
| **L6 (all)** | 11 | **24 → 5 (21 %)** | 29 → 12 | **5.2** |

**P(W − L ≥ 2) for a library truly better by Δ cells per 84.** The distribution is exact over the actual lineage-6 full
rehearsal sets (`night_stall_floor.py`).
- **Per-cell model.** Each cell's p comes from every run of that cell in the lineage, shrunk toward its scenario mean.
- **The rule.** One cached old draw and one new draw; discordant cells get 2 more runs on each library; the majority of
  3 counts.
- **block:** the gain sits on the lowest-p cells, a one-family fix as in lineages 4 and 5. **diffuse:** q = p + c(1−p)
  on every cell.

| lineage 6 (9 full sets, f881c6c4 and 2a51ad46) | Δ = 0 | Δ = +2 | Δ = +5 |
|---|---|---|---|
| block | 0.08-0.16 | **0.61-0.67** | **0.98-1.00** |
| diffuse | 0.08-0.16 | 0.21-0.33 | 0.65-0.73 |
| one pass, no repeats (block) | 0.23-0.30 | 0.57-0.60 | 0.89-0.95 |
| floor 1 instead of 2 (false ship at Δ = 0) | 0.31-0.37 | | |

- **What the floor does.** It is reachable for any real one-family fix of 3 or more cells, and its power at lineage 6's
  sizes equals lineage 4's and 5's (0.92-0.99 at Δ = +5 block on their sets). It bites only diffuse gains of 2-5 cells.
  Lowering it to 1 would double or triple the false-ship rate.
  - These numbers match the lineage-2 calibration behind D34: e = +2 → 0.60, e = +4 → 0.90.
- **Measured Δ.** First-pass new − old done per 84, averaged over the completed rehearsals with ≥ 40 cells:

  | library_in | measured Δ |
  |---|---|
  | lineage 6, f881c6c4 | −0.5 (9 rehearsals, −5 to +2) |
  | lineage 6, 2a51ad46 | −2.0 |
  | lineage 4 shipped (r1-rs) | +5.2 (+2 to +9) |
  | lineage 5 shipped (hybrid-rs) | +11.8 (+7 to +16) |

  Lineage 6's libraries are Δ ≈ 0: the floor is not the binding constraint.

**Saturation, or did the pairs shrink?** Neither in the simple sense.
- **Pairs.** Pairs did not shrink: 84 of 84 were paired in every full lineage-6 rehearsal, except 79 in 1d19 n1's
  second.
- **Baseline done.** The baseline done count on the full sets is 59-64 of 84 (70-76 %) in lineage 6. It was 57-66 in
  lineage 4 and 54-71 in lineage 5.
- **What changed** is what the failing cells are:

| library_in (lineage, nights) | ships | twin done, newly graduated tasks | floor done / twin not (G) | dead cells / 84 | reachable mass Δmax / 84 |
|---|---|---|---|---|---|
| r1-rs seed 2c7c6cb5 (L4 g0 + g2-eb3c, 4) | **4/4** | 12/24 = 50 % (T302, T306) | 12 | 12 | +9.6 to +9.9 |
| hybrid-rs c501d0ad (L5 g0 + g2, 8) | **6/8** | 20/32 = 62.5 % (T419, T430, T444 and one held-out task) | 8 | 8 | +13.6 to +14.9 |
| hybrid-rs c501d0ad (L4 g1-g2, 10) | 0/10 | 20/24 = 83 % | 4 | 12 | +5.8 to +6.2 |
| hybrid-rs-2 f881c6c4 (L5 g1, 6) | 0/6 | 30/32 = 94 % | 5 | 4-8 | +6.9 to +7.7 |
| 2a51ad46, lineage 5's g0 night-0 output (L6 g0, 2) | 0/2 | 18/20 = 90 % (T458, T459 and two held-out tasks) | 2 | 16 | +4.5 |
| hybrid-rs-2 f881c6c4 (L6 g1, 6) | 0/6 | 26/29 = 90 % | 6 | 16-17 | +4.3 to +5.0 |

- **Dead cells** are of two kinds:
  - A: the scenario was never done by any arm in lineages 4-6. These are P4a v1:nudge_boat reg/hard, 0 done in ≥ 169
    runs.
  - B: the exact cell was never done in ≥ 3 runs by any arm of the lineage.
  - In lineage 6, B is 13 cells:
    - T419 v:tipped ×3 (hard: 0/24 baseline, 0/22 new);
    - T458 v:jam ×2;
    - T302 reg ×3 (nominal, offset, full);
    - one held-out task's challenge cell ×1;
    - P4a ×4: cart_parked_badly/reg, hand_steal_relocate/reg, stall_long/reg and light_flicker/hard.
- **Δmax** puts every cell that any arm of the lineage ever completed at q = 0.97. Even this oracle reaches only
  +4.3 to +5.0 in lineage 6. Δmax is partly circular for the shipped libraries, because their reachable cells include
  the ones Jane won; G and the graduated-task rate are not circular.

## Q3. Do Jane's fixes target what rehearsals sample?

Each lineage-6 night's main change, its target, and whether that target can move W−L on the twin. Sources: report.md,
phi sessions, rehearsal tables.

| night | main change (crate) | target (task, room, verb) | in its rehearsals? | twin outcome on the target |
|---|---|---|---|---|
| g0 n0 | `CannotStandUp` → other arm, `NotSeated` ladder, size-match sliver floor (jl-skills). P4a second no-ball → WAIT_CLEAR for a gloved hand (jl-r1). Carry split tried, then deleted. | T419 stand/tipped (fab shop); T458 seat/jam (cold room); P4a glove over the dish | T419 5 and T458 5 of 84; glove: **never** ("the twin has no hand over the dish") | T419: 3 not done on both; T458: 2 not done on both, yaw 146° unreleasable. The only win was T302 on untouched code. |
| g0 n1 | none: agent OOM at 8.8 min | | | |
| g1 1d19 n0 | `ItemPose` cause, look → regrasp ladders; hand-first hold; P4a station hand checker | pose families T419/T430/T444/T459/T458 and a held-out task's; glove | 48 first-time-like cells; glove never | never ran (rig bug 005969b, 0 cells paired) |
| g1 1d19 n1 | same pose ladders; reh. 2 adds the P4a hand head | as above | 28 first-time-like of 84 | "every pose-failure order came out the same on both libraries". Reh. 1's only win, WO-4128, is the cached-baseline phantom. In reh. 2 the head's twin unsure rate went to 16.19 against 2.22 (defer fail), with 2 losses (a held-out task's hard cell, P4a pose_far/hard). |
| g1 c454 n0 | `Toppled`, `NotSeated`, `Misaligned` causes + ladders (Misaligned removed after a loss) | T419/T430 tipped, T458 jam, T444/T459 snag, a held-out task | 48 of 84 | toppled and not-seated orders the same on both; the single win (a held-out task's cell) was on a group both libraries answer the same way: noise |
| g1 c454 n1 | `TurnedOffLine`, `OnItsSide`, `NotSeated`; `NotVerified` + regrasp | as above + verify | 48 of 65 / 60 | 0 wins; 3 losses, then 0 |
| g1 e178 n0 | `Posed(Pose)` + ladders, other arm allowed | as above | 30 of 84 | 0 wins, 1 loss |
| g1 e178 n1 | `Misaligned`/`Toppled`/`NotSeated`; Unknown → [LookAgain, Regrasp] | as above | 31 of 84 | 1 win, 1 loss |

- **The target is sampled, but it cannot move done.** On the twin, library_in already completes the pose families:
  a held-out task 7/8, T430 8/8, T444 8/8, T459 8/8 cells. The rest are dead ends: T419 "cannot be stood up" (`reorient_plan`
  returns no plan) and T458 "release_unreachable".
  - The floor evidence behind the fixes is next-attempt, not order outcome. Settle went 0/24 and look-again 17/24, and
    the orders "all [ended] done, each one attempt later than needed".
  - The fixes save an attempt and a call to Jev or Jane. Neither W−L nor the round score (L2-off success) counts that.
- **One target is never sampled.** The gloved hand over the P4a dish appears in 3 floor orders a day (WO-1353, 1787,
  4128). The twin never shows it. The checker built for it was unsure on twin frames, so it failed the D43 gate.
- **First-time-style situations.** The pose fixes are generic and map to dev conditions jam (T490, T461, T474 and a held-out
  task), snag (T482, T483 and a held-out task) and tipped (T464). All of these have train analogues (T458, T444/T459 and a
  held-out task, T419/T430), and
  those analogues are in every rehearsal and already ≥ 90 % done.
  - The dev situations with **no** train analogue: v:stacked (T461, T469, T474, T478, T491: 5 of 11 dev tasks), the
    push verb (T482, T483), and the electrical stores cage at night (7 of 11 dev tasks).
  - No night targeted these, because no shift log contains them.
- **Classification.** In 7 of 7 nights with an agent, the main change was a decision-ladder fix for train-pool
  situations the twin already completes (or cannot complete). In 2 of 7 there was a secondary checker change for a
  floor-only situation. None targeted a situation absent from the train pool.

## Q4. What changed from lineages 4 and 5

| | lineage 4 | lineage 5 | lineage 6 |
|---|---|---|---|
| day pool / night | 108 (P4a 84, T302 12, T306 12) | 140 (+ T419, T430, T444 and one held-out task, ×8) | 172 (+ T458, T459 and two held-out tasks, ×8) |
| P4a share; rehearsal coverage (84 cap) | 78 %; 78 % | 60 %; 60 % | 49 %; 49 % |
| night rule (exam `night`) | rerun 2, floor 2, hard cap, defer 1.25/0.5 | identical | identical |
| library_in by gen | g0 r1-rs seed; g1-g2 hybrid-rs (g2-eb3c chose the seed) | g0 hybrid-rs; g1 hybrid-rs-2 (required, D82); g2 hybrid-rs (chosen) | g0 2a51ad46 (L5 champion's night-0 library, D84); g1 hybrid-rs-2 (required) |
| nights shipped | 4 / 14 | 6 / 14 | 0 / 8 |
| Rust code gate passed | 24 / 26 | 22 / 23 | **15 / 15** |
| first rehearsal start, median | 14.5 min | 19.6 min | **10.2 min** |
| completed rehearsals per night; full-84 completed | 1.6; 6 | 1.1; 4 | **1.75; 8** |
| cutoffs | 1 | 7 | 1 (rig bug) |
| baseline would-defer per cell | 0.42 | 0.24-0.36 | **1.99** (a held-out task 9.0, T444 9.8 monitor-unsure) |

- **Train pool and day mix.**
  - Lineage 6's pool has twice lineage 4's T-task share. But all four tasks it graduated (T458, T459 and two held-out tasks) are
    ≥ 90 % twin-done under library_in.
  - Lineage 4's T302/T306 and lineage 5's T419/T430 were 33-50 % twin-done under their library_in. Those families
    produced the ships.
- **Library maturity.**
  - Every lineage-6 library_in already contains the last shipped fix family: D82's look-again stand-in fix
    (hybrid-rs-2), or lineage 5's g0 night r2 (2a51ad46).
  - 6 of lineage 4 and 5's 10 ships came from candidates that **chose an older start library** and re-earned a fix the
    newer one already had: L4 g2-eb3c ×2 from the r1-rs seed (T302/T306), and L5 g2 ×4 from hybrid-rs (T419/T430).
  - Only the 4 gen-0 ships won on a genuinely new pocket.
- **Night rule and sizes.** Unchanged. Lineage 6 ran more full 84-order rehearsals than either earlier lineage.
- **Apparatus.** Better in lineage 6 on every measure above. The rig bug cost one night (1d19 n0) and the OOM cost one
  (g0 n1). The other 6 nights all completed a deciding rehearsal.
- **Secondary: the defer gate binds more often in lineage 6.**
  - The baseline would-defer is 5× lineage 5's. The cause is monitor-unsure ticks: T444 (a slide bench) and a held-out task
    run 9-10 per cell. T444's lineage-6 seeds run 510 s/cell, against 261 s in lineage 5.
  - The same library on the same 84 cells varies by 0.05-0.36 per order between rehearsals. Jane's longer ladders end
    in unsure give-ups.
  - It decided no night alone: g0 n0's deciding rehearsal failed both the floor (+1) and the gate (2.53 > 2.40).
    1d19 n1's second rehearsal failed both too.

## What would and would not help

- **(a) Rehearsal analogues from the train pool.**
  - For jam, snag and tipped, the analogues already exist (T458, T444/T459 and a held-out task, T419/T430). Jane already puts 28-48
    of them in each full rehearsal, and they are ≥ 90 % twin-done. Drawing more of them adds no headroom.
  - For stacked, push and the night-lit cage there is no train analogue to draw.
  - **Not supported as stated.** It works only if the train pool gains train-only analogues of the missing dev
    situations. That is an exam (pool) change, so it applies at the 6 → 7 boundary.
- **(b) A floor scaled to rehearsal size.**
  - **Not supported.** The floor's power is the same as in lineages 4 and 5, and it is ≥ 0.98 for a +5 one-family fix.
  - A floor of 1 raises the null ship rate from 0.08-0.16 to 0.31-0.37. A size-scaled floor at 84 cells is the
    current floor.
- **(c) What the data shows.**
  - Measure the twin headroom of a library_in before its nights: G, the graduated-task twin rate, dead cells. Read
    lineage-6 nights against it, not as evidence about a candidate's crystallizer.
  - Give the next pool a twin-visible pocket that resembles the first-time failures. That is the draft D89 below.
- **Not recommended:** a required candidate on an older start library. It would ship, as L5 g2 did, by re-earning a
  known fix. That is regression and relearning, not progress, and L5 g2 already ran that experiment: hybrid-rs shipped
  4/6, while hybrid-rs-2 on the same pool and days shipped 0/6.

## Draft pre-registration (not committed to docs/decisions; Hegemon decides)

A draft (D89: a headroom check before a generation's nights from lineage 6 gen 3, and train-only analogues of the
stacked / push / night-room situations in lineage 7's train pool) is at `/data/jane-hegemon/diag/night-stall-l6-prereg.md`.
It is not registered and not in `docs/decisions`; Hegemon decides and commits it.

**Scripts and outputs:** `/data/jane-hegemon/diag/night_stall_*.py`, `.json`, `night_stall_l6_table.md` (read-only on runs/).
