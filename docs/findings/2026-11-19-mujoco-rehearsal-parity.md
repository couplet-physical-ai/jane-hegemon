# MuJoCo rehearsals: do the night's decisions survive the backend? (Nov 19)

**Question** (overseer, Nov 18, after [generation timing](2026-11-19-generation-timing.md): night rehearsals are 62-75 % of
every night). Can more of Jane's night rehearsals run on MuJoCo CPU lanes (2.6-4.2× faster per cell) instead of Isaac
without changing the night's ship decisions? Train cells only (the day's train shift, seeds 940100-940999).

**What already runs where.** Lineage 3 and the lineage-4 exam carry D33's `routing` key, so a rehearsal's L2-off cells of
the 8 Jane-stack-gated conditions already run on MuJoCo (32 of 84 orders; checked: every lineage-3 rehearsal arm has
52 `isaac` and 32 `mujoco` rows). Those 8 were never checked at the level of the night's decision. Lineage 2 ran every
rehearsal cell on Isaac. D24's scripted gate passed 11 of the 14 ported conditions; the other 7 conditions need RGB
and cannot run on MuJoCo at all.

## Pre-registered criteria

Written and committed **before any MuJoCo result of this study existed** (this section is not edited afterwards; the
commit that adds it is the timestamp). The criteria are the overseer's; the operational definitions below are fixed
here.

**Data.**
- Isaac side, no new Isaac runs: every lineage-2 and lineage-3 rehearsal (`night/night.json` `rehearsals[]`, status
  `ok` or `cutoff`) whose rehearsed library is still on disk byte for byte (its `sha` = `files_sha` of a library dir under
  `/data`): 51 of 72. Rows: `night/rehearsals/rehearsal-<n>.json` (`new`, `old`, `reruns`), i.e. exactly what the night
  scored.
- MuJoCo side: the same cells (scenario, seed, rep), the same compiled specs (each cell's recorded Isaac `spec.json`,
  through `stage/mjlanes.py` `lane_spec`, as a routed lane runs it), the same library pair (the rehearsed library; the
  base library `ca293f89`, which is every lineage-2/3 night's current library), L2 off, scene `4ef1f048297e`, on our
  own CPU boxes (campaign `jh-mjpar`) through `stage.lanes.run_job` (`backend: "mujoco"`). Base library: 3 runs of
  every ported train cell (first pass + 2 repeats). Rehearsed libraries: 1 run of every ported cell they rehearsed,
  plus 2 repeats of the orders a lineage-3 night would repeat (D34: discordant in the MuJoCo first pass).
- Lineage 3's 8 D33 conditions already ran on MuJoCo in the night (no Isaac row exists); they are not re-run.

**Routings compared** (the route is per condition, both libraries alike, as D33):
- **H11 (the proposal under test)**: the 11 D24-PASS conditions on MuJoCo: nominal, v1:nudge_boat, v1:friction_low,
  v1:pose_far, v1:different_ball, v1:distractors_near, v2:pose_far, v2:cart_parked_badly, v2:stall_short,
  v2:stall_long, v2:missing_object. Isaac keeps the 3 D24-FAIL conditions (v1:nudge_ball, v1:cart_offset,
  v1:obstacle_mid_reach) and the 7 RGB conditions. 44 of 84 orders on MuJoCo.
- **H8 (the live D33 routing, a check, not a proposal)**: the 8 Jane-stack-gated conditions; lineage-2 rehearsals only.
- H14 (all ported conditions, FAIL ones included): reported for information only, never proposed.

No other condition set is evaluated or proposed after the results (no post-hoc selection).

**Outcome sense.** The night's own: `night/spool.py` `_done` (done / not done / disturbed station / not run); win = new
done and current not done; loss = the reverse.

1. **Decision agreement (the one that matters).** Unit: every rehearsal with status `ok` that covered all 84 orders
   (the only ones that can ship: every recipe has `full_set_frac` 1) and whose library is on disk. Isaac decision = the
   night's: W − L as the night computed it (lineage 2: first pass; lineage 3: D34 majorities with the repeats the night
   ran) ≥ the bar (`ship_bar`: lineage 2: 0, every recipe floor is 0; lineage 3: 2), and for lineage 3 the D43 defer gate
   on the rehearsal's pairs. MuJoCo decision = the same rehearsal with the moved orders' outcomes from MuJoCo (lineage 3:
   their D34 majorities from the MuJoCo repeats; the defer gate on the pairs that stay on Isaac, because MuJoCo rows carry
   no would-defer count), every other order exactly as the night ran it. For lineage 3 the comparison is the recorded
   night (H8 already on MuJoCo) against H11.
   - **Pass**: the same decision in ≥ 90 % of rehearsals, **and** no rehearsal where Isaac says loses (W − L < 0) and
     MuJoCo says ships. At least 12 rehearsals (expected: 21 lineage-2 + 2 lineage-3 = 23, so cut-off ones are not
     needed for this criterion).
   - Reported too, not gating: the same for subset rehearsals (W − L sign and bar), and H8 / H14 on lineage 2.
2. **Per-order agreement** (H11's moved orders; lineage 2 and 3 pooled; cut-off lineage-3 rehearsals included on their
   finished orders).
   - **Success agreement ≥ 0.85**: pairs (Isaac row, MuJoCo first-pass row) of the same (library, cell), both valid,
     `success` equal. Each distinct Isaac row counts once (the cached baseline row that every lineage-2 night reused is one
     pair, not 21).
   - **Cohen's κ ≥ 0.6** on the paired first-pass win / loss / tie labels: per (rehearsal, moved order) with both
     libraries valid on both backends, the Isaac label against the MuJoCo label.
   - Reported, not gating: the done-sense agreement, per condition, and the same statistics for Isaac against Isaac
     where the same (library, cell) ran twice on Isaac (lineage-3 repeats, duplicated baseline cells): the noise ceiling.
3. **Condition coverage.** Which conditions the train orders cover; the share of rehearsal cells that move under H11 (and
   that D33 already moves); the expected night saving from the lineage-3 rehearsals' recorded Isaac lane-seconds and
   wall times. FAIL / RGB conditions never move.
4. **Night-visible differences.** What Jane receives from a rehearsal (table, answer file, frames, logs), checked in
   code; what a MuJoCo order can show that an Isaac one cannot (or lacks); the Veil (no backend string reaches her). A
   Veil break fails the study regardless of 1-2.

**Verdict.** PASS = criteria 1 and 2 both hold for H11 and criterion 4 finds no Veil break. Then H11 is pre-registered
for lineage 4 as an exam key. Otherwise FAIL: the numbers are recorded here and nothing changes.

## Pre-registered addendum: per-condition routing for lineage 4 (dev, guard, rehearsals)

Added Nov 19 00:10Z on an overseer ruling relayed by Hegemon, **before any Isaac-MuJoCo comparison of this study was
computed** (the MuJoCo first pass was 70 % done; only raw MuJoCo outcomes had been seen, never paired with Isaac).
Not edited afterwards. For this deliverable it replaces the sentence "No other condition set is evaluated or proposed
after the results" above: the per-condition rule below is fixed now, so it is not a post-hoc selection.

**Today's split (lineage-4 exam = lineage 3's D33 `routing` key).** L2-off cells (dev-off, guard, rehearsals) of the 8
Jane-stack-gated conditions run on MuJoCo; every L2-on cell (day, dev-on) and the other 13 conditions run on Isaac.
Of those 13, 7 need RGB (v1:light_change, v1:camera_noise, v1:camera_dropout, v2:camera_dropouts, v2:light_flicker,
v2:hand_block_path, v2:hand_steal_relocate) and stay on Isaac; 3 failed D24 (v1:nudge_ball, v1:cart_offset,
v1:obstacle_mid_reach) and stay on Isaac. **Candidates: v1:pose_far, v2:pose_far, v2:cart_parked_badly** (D24 PASS,
no RGB, still on Isaac).

**Per-condition test** on this study's train-cell data (lineage 2 and 3 pooled; pairs and labels exactly as in
criterion 2: each distinct Isaac row against the MuJoCo first-pass row of the same library and cell, both valid). A
condition is **confirmed** when all four hold:
- (a) at least 40 valid pairs;
- (b) success agreement ≥ 0.90;
- (c) |Isaac success rate − MuJoCo success rate| ≤ 0.10 over those pairs (D24's second clause: dev scores absolute
  success);
- (d) Cohen's κ ≥ 0.6 on the condition's paired first-pass win / loss / tie labels; if neither backend shows a single
  win or loss in that condition (κ undefined), (d) holds only if every label agrees.

**Use.** A candidate condition that is confirmed moves its L2-off cells (dev-off, guard, the night's rehearsals) to
MuJoCo in the lineage-4 proposal, whatever the overall verdict above; one that is not stays on Isaac. L2-on cells never
move. The 8 D33 conditions get the same test as a check of the live routing (reported, not re-decided here); the 3
D24-FAIL conditions are reported only and never move. **First-time (F) cells** stay on the backend they have: they are
kit tasks, not P4a, so the router keeps them on Isaac, and no parity data of this study covers them. **Saving** is
reported as Isaac lane-minutes freed per generation: dev-off (3 candidates × 2 libraries) and guard, from lineage 3's
recorded Isaac lane-seconds per condition and the lineage-4 exam's dev and guard cell counts.

## Results

(Pending: the MuJoCo runs start after the commit that adds the section above.)
