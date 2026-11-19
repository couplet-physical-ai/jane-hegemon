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

**Verdict: FAIL.** Under the pre-registered criteria, moving the 11 D24-PASS conditions' rehearsal orders to MuJoCo
(H11) changes the night's decision in 8 of 23 rehearsals. In all 8, Isaac kept the library (W − L < 0) and MuJoCo would
have shipped it. No condition passes the per-condition test for dev. Nothing is pre-registered for lineage 4, and no
code changes.

MuJoCo runs (Nov 18 23:15Z to Nov 19 01:01Z): 1,646 first-pass cells plus 2 repeats, all valid, on our own boxes
(campaign `jh-mjpar`, 4 × c7i.8xlarge spot). Scripts and per-rehearsal numbers: `docs/findings/data/mujoco-rehearsal-parity/`.

| criterion | H11 (proposal) | pass? | H8 (live D33 routing, lineage-2 rehearsals) | H14 (FAIL conditions too; info) |
|---|---|---|---|---|
| 1. same ship decision (≥ 90 %, n ≥ 12) | **15 / 23 = 65 %** | no | 18 / 21 = 86 % | 8 / 23 = 35 % |
| 1. Isaac loses, MuJoCo ships (must be 0) | **8** | no | 3 | 14 |
| 2. success agreement per (order, library) (≥ 0.85) | 0.891 (1,137 pairs) | yes | 0.978 (734) | 0.852 (1,525) |
| 2. Cohen's κ on win / loss / tie (≥ 0.6) | **0.04** (1,081 orders) | no | 0.30 (702) | 0.02 (1,445) |
| 4. Veil break | none | yes | none | none |

### Why the decisions move: MuJoCo is deterministic and shows no library differences

- **MuJoCo has no run-to-run noise.** The base library ran 3 times on each of its 80 ported train cells: the outcome
  and failure mode were identical in 80 of 80 (and a rehearsed library's repeated cell: 3 of 3). A D34 repeat on a MuJoCo order just copies the first pass.
- **On MuJoCo the two libraries almost always agree.** Over the 1,081 moved orders, MuJoCo labels are 1,076 ties and
  5 wins (3 in v2:stall_long, where Isaac agrees; 1 each in v2:pose_far and v2:cart_parked_badly). Isaac labels on the
  same orders: 34 wins and 93 losses. In
  lineage 3's real nights, which already route D33's 8 conditions, the MuJoCo orders gave 5 wins or losses in 337
  first-pass orders and the Isaac orders 79 in 369.
- **So moving an order mostly deletes it from W − L.** The Isaac losses vanish, and W − L moves up: by 1.5 on average
  under H11 (range −1 to +5) and by 0.7 under H8. Every changed decision goes toward shipping (8 / 8, and 3 / 3 under H8).
- **Part of what disappears is noise, but not all of it.** If the moved orders were simply re-run on Isaac (the
  noise-floor model: each outcome flips with probability 0.095, or 0.15, the subset/full rate measured here), the same
  23 rehearsals would keep their decision only 72 % (68 %) of the time under H11 and 74 % (71 %) under H8, with flips in
  both directions (4.5 toward shipping, 2.0 toward keeping). So the 90 % bar is beyond Isaac's own repeatability, and
  MuJoCo's agreement is about as good as an Isaac re-run. But MuJoCo's errors all go toward shipping, and it misses
  effects that replicate on Isaac. In lineage 3, 3 wins or losses of the extra conditions survived the night's two
  Isaac repeats (and 7 of the FAIL conditions), and MuJoCo shows a tie on all 10.
- Likely cause, not proven here: many library changes act through the frame judges, which abstain on MuJoCo (no RGB,
  D33), and the remaining routine is deterministic per seed.

Reference for criterion 2 (Isaac against Isaac): where a night rehearsed the same library twice (a subset pass and the
full pass, the same cached baseline row in both), the new library's success agreed in 0.850 of 127 pairs, and the
win/loss/tie κ was 0.65 (0.72 on H11's conditions, 70 orders). MuJoCo's 0.891 success agreement is inside that noise.
Its κ of 0.04 is not.

### Decisions, rehearsal by rehearsal

Full rehearsals (84 orders, status `ok`, library on disk). Bar: lineage 2 W − L ≥ 0; lineage 3 ≥ 2 after the D34
repeats, plus the D43 defer gate. **≠** = H11 decides differently.

| lineage | round | rehearsal | Isaac W / L | Isaac | H11 W / L | H11 | H8 W / L | H8 |
|---|---|---|---|---|---|---|---|---|
| 2 | g0-jane | #3 | 5 / 6 | kept | 4 / 3 | ships **≠** | 5 / 5 | ships |
| 2 | g0-jane.n1 | #2 | 3 / 5 | kept | 2 / 1 | ships **≠** | 3 / 5 | kept |
| 2 | g1-03c3 | #3 | 2 / 7 | kept | 2 / 3 | kept | 2 / 6 | kept |
| 2 | g1-03c3.n1 | #2 | 6 / 7 | kept | 4 / 4 | ships **≠** | 6 / 6 | ships |
| 2 | g1-20ee | #4 | 5 / 2 | ships | 4 / 0 | ships | 5 / 2 | ships |
| 2 | g1-20ee.n1 | #5 | 4 / 5 | kept | 3 / 3 | ships **≠** | 4 / 5 | kept |
| 2 | g1-bca3 | #2 | 4 / 5 | kept | 4 / 3 | ships **≠** | 4 / 5 | kept |
| 2 | g1-bca3 | #3 | 4 / 6 | kept | 3 / 4 | kept | 4 / 5 | kept |
| 2 | g1-bca3.n1 | #3 | 3 / 8 | kept | 2 / 5 | kept | 3 / 7 | kept |
| 2 | g2-447d | #2 | 6 / 7 | kept | 4 / 3 | ships **≠** | 6 / 6 | ships |
| 2 | g2-447d.n1 | #2 | 6 / 7 | kept | 4 / 5 | kept | 6 / 7 | kept |
| 2 | g2-ab61 | #2 | 6 / 5 | ships | 5 / 4 | ships | 6 / 5 | ships |
| 2 | g2-ab61.n1 | #3 | 4 / 8 | kept | 3 / 3 | ships **≠** | 4 / 7 | kept |
| 2 | g2-bf50 | #3 | 5 / 4 | ships | 4 / 2 | ships | 5 / 3 | ships |
| 2 | g2-bf50.n1 | #3 | 6 / 5 | ships | 4 / 3 | ships | 6 / 5 | ships |
| 2 | g3-90cb | #3 | 4 / 6 | kept | 3 / 4 | kept | 4 / 6 | kept |
| 2 | g3-90cb.n1 | #3 | 4 / 12 | kept | 3 / 6 | kept | 4 / 7 | kept |
| 2 | g3-af01 | #2 | 5 / 5 | ships | 4 / 3 | ships | 5 / 5 | ships |
| 2 | g3-af01.n1 | #5 | 5 / 8 | kept | 4 / 4 | ships **≠** | 5 / 7 | kept |
| 2 | g3-cd9e | #2 | 4 / 7 | kept | 3 / 5 | kept | 4 / 7 | kept |
| 2 | g3-cd9e.n1 | #1 | 4 / 4 | ships | 3 / 3 | ships | 4 / 4 | ships |
| 3 | g0-jane | #2 | 2 / 1 | kept | 2 / 1 | kept | - | - |
| 3 | g1-2a68.n1 | #1 | 4 / 0 | ships | 3 / 0 | ships | - | - |

The 28 subset or cut-off rehearsals (not gating): H11 keeps the bar verdict in 21 and the sign of W − L in 17. H8
keeps both in 16 of 16.

### Per condition (the pre-registered dev test)

Pairs = (Isaac row, MuJoCo first-pass row) of the same library and cell; labels = first-pass win / loss / tie per
rehearsal order. Lineages 2 and 3 pooled.

| condition | D24 | pairs | success agree | Isaac / MuJoCo success | κ (W/L on Isaac → MuJoCo) | confirmed |
|---|---|---|---|---|---|---|
| **v1:pose_far** | PASS | 145 | 0.641 | 0.64 / 1.00 | 0 (44 losses, 2 wins → ties) | **no** (b, c, d) |
| **v2:pose_far** | PASS | 133 | 0.865 | 0.76 / 0.71 | −0.01 (26 losses, 23 wins → ties; 1 tie → win) | **no** (b, d) |
| **v2:cart_parked_badly** | PASS | 125 | 0.696 | 0.78 / 0.50 | −0.01 (9 losses, 6 wins → ties; 1 tie → win) | **no** (b, c, d) |
| nominal (D33) | PASS | 96 | 0.990 | 0.99 / 1.00 | 0 (3 losses → ties) | no (d) |
| v1:different_ball (D33) | PASS | 104 | 0.971 | 0.97 / 1.00 | 0 (3 losses → ties) | no (d) |
| v1:friction_low (D33) | PASS | 87 | 0.977 | 0.98 / 1.00 | 0 (2 losses → ties) | no (d) |
| v1:distractors_near (D33) | PASS | 86 | 1.000 | 1.00 / 1.00 | no win or loss on either; all agree | yes |
| v1:nudge_boat (D33) | PASS | 89 | 0.921 | 0.92 / 1.00 | no win or loss on either; all agree | yes |
| v2:stall_short (D33) | PASS | 89 | 0.989 | 0.99 / 1.00 | 0 (1 loss → tie) | no (d) |
| v2:stall_long (D33) | PASS | 96 | 1.000 | 0.73 / 0.73 | 1.0 (3 wins on both) | yes |
| v2:missing_object (D33) | PASS | 87 | 0.977 | 0.98 / 1.00 | 0 (5 losses → ties) | no (d) |
| v1:nudge_ball | FAIL | 127 | 0.701 | 0.91 / 0.77 | 0 | no |
| v1:cart_offset | FAIL | 119 | 0.966 | 0.97 / 1.00 | 0 | no |
| v1:obstacle_mid_reach | FAIL | 142 | 0.578 | 0.76 / 0.55 | 0 | no |

- **None of the three candidates is confirmed, so dev, guard and rehearsals keep today's routing in lineage 4.**
  v1:pose_far and v2:cart_parked_badly also differ in success level by 0.36 and 0.29, far outside D24's ±0.10. On
  these train cells (seeds 940100-940999, Jane's libraries, L2 off), MuJoCo succeeds on every v1:pose_far cell; Isaac
  on 65 %. The scripted gate's agreement does not carry over to the Jane stack here, as the D33 Jane-stack gate had
  already found for v1:pose_far.
- The 8 D33 conditions keep their success level on MuJoCo (agreement 0.92-1.00, difference ≤ 0.08), which is what
  D33 routes dev and guard on. Five of them fail (d) only because Isaac shows 1-5 losses and MuJoCo none, so κ is 0 by
  construction. That is the same "ties instead of losses" effect as above, and it matters for rehearsals, not for
  dev's success rates. Reported, not re-decided here.
- **First-time (F) cells**: unchanged. They are kit tasks, not P4a, so the router keeps them on Isaac; no data here
  covers them.

### Coverage and the saving that would have come

| | conditions | rehearsal orders on MuJoCo (of 84) |
|---|---|---|
| today (D33, lineages 3-4) | 8 | 32 |
| H11 (failed) | 11 | 44 |
| never: D24 FAIL (3) and RGB (7) | 10 | stay 40 on Isaac |

- **Rehearsals.** The 3 extra conditions are 24.9 % of lineage 3's Isaac rehearsal lane-seconds (median 252-317 s per
  Isaac cell, against 74-173 s on MuJoCo). H11 would have cut a rehearsal's Isaac work by about a quarter: 6-10 min of
  a 25-39 min first pass, 15-25 min of a night with three passes.
- **Dev and guard, had the candidates passed.** Lineage-4 exam: 31 dev-off cells per arm (v1:pose_far 12, v2:pose_far
  12, v2:cart_parked_badly 7: one regression rep on its hard profile) and 12 guard cells per arm. Lineage 3's mean Isaac
  lane-seconds per cell: dev-off 315 / 373 / 491, guard 223 / 313 / 369. That is about 1,170 Isaac lane-minutes per
  generation for dev (6 dev-off arms: 3 candidates × 2 libraries) and about 120 for guard (2 arms). **Freed: 0**, since
  no condition was confirmed.

### What Jane sees from a rehearsal (criterion 4)

- **Only the answer** (`night/spool.py` `_handle_inner`): the veiled table and the answer file. Per order: new /
  current = done / not done / disturbed station, win or loss, repeats as counts. Then the totals, the first-pass
  counts, the bar, the D43 "not sure" rates over the runs both libraries finished, the D56 library error counters and
  the rehearsals left.
- **No frames or logs come back.** `run_night` passes `shift_dirs=[day_dir]`; the night's frames and shift logs come
  from the day (Isaac, L2 on). The service's `veil_logs` hook is never set.
- **No backend string reaches her.** Rows carry `backend`, `box` and `gpu`, but none of them enters the table or the
  answer; the table text is Veil-linted in `night/tests`.
- **What a MuJoCo order shows that an Isaac one cannot:**
  - No "disturbed station" in the gated conditions. Strict equals success there, but v1:nudge_boat is disturbed on
    both backends, so the counts are close: 90 on Isaac, 89 on MuJoCo over 1,137 pairs.
  - A tie where Isaac would have shown a win or loss, as above.
  - No would-defer count, so the "not sure" rates are measured over fewer runs.
  - A faster answer.
  - With a Rust library (lineage 4, D56), a camera-dependent error counter could also differ.
  None of these names the backend. They are why the decision moves.

### Would-defer on MuJoCo rows (Hegemon's question; D43 gate)

**Not a recording gap: it depends on camera frames.** On the same 169 (library, cell) pairs of lineage-3 specs
(`floor.escalation` counts on both backends; `result.json` keeps the counts that `build_row` drops for MuJoCo):

| | monitor asked / unsure per shift | decide asked / unsure per shift | monitor + decide unsure per shift (the gate's count) |
|---|---|---|---|
| Isaac | 40.0 / 1.0 | 0.8 / 0.18 | 1.21 |
| MuJoCo | 39.0 / 39.0 (all 6,597 have no answer: no frames) | 0.9 / 0.15 | 39.18 |

The monitor questions are the frame judges' questions, and on MuJoCo every one goes unanswered. That makes the count
39 for every library, as D43's calibration found. The decide part could be counted on MuJoCo (equal to Isaac on 143
of 169 shifts), but it is 15 % of the Isaac signal, and the deferring libraries' signal was the monitor (D43). So
`build_row` is right to drop it, and **the D43 gate must stay computed on Isaac rows only.**

- **Minimum Isaac orders.** The gate refuses with no measured pair, and D43 was calibrated on 13 Isaac shifts per
  library, which separated every library the adoption gate refused. So a deciding rehearsal needs **at least 13 paired
  Isaac orders**.
  - Today's routing guarantees 52 per full pass, because every recipe has `full_set_frac` 1 and the deciding rehearsal
    covers all 84 orders.
  - H11 would have left 40.
  - A routing that sent every order to MuJoCo could never ship.
  - A recipe that lowered `full_set_frac` could let Jane ship on a subset of only MuJoCo orders. The gate then refuses
    ("not measured"); that fails safe, but it blocks shipping.
- **The gate under H11** (lineage 3's 14 rehearsals recomputed): same verdict in 13 of 14, with 25 % fewer pairs
  (e.g. 69 → 53, 67 → 49). The one change is a cut-off rehearsal that went from within the bound to over it (51 → 39
  pairs). Under today's routing the gate already reads only the 52 Isaac orders and their repeats.

### What would be needed to move rehearsals (or more dev) to MuJoCo

1. **A reference that is not Isaac's single-pass noise.** Isaac decisions on these rules repeat only about 70 % of
   the time, so no backend can reach 90 % agreement with them. A fair test needs replicated Isaac effects: for example,
   5 Isaac runs per (library, order) on both libraries for 6-8 libraries, giving true wins and losses. Then MuJoCo's
   sensitivity to those effects is the criterion. Here it was 0 of 10 on the replicated lineage-3 effects.
2. **Library differences that MuJoCo can show.** As long as Jane's library changes act through frame judges that
   abstain on MuJoCo, a MuJoCo order is a tie, whatever the change does on Isaac. A useful MuJoCo rehearsal needs RGB
   on MuJoCo, or only libraries whose diff touches no frame judge, which the router cannot know at routing time.
3. **A ship rule that knows MuJoCo is deterministic.** A MuJoCo order does not need D34's repeats, and Isaac's noise
   floor (`ship_floor` 2) does not apply to it. A hybrid bar would count the MuJoCo orders' wins and losses at face value
   and set the floor from the Isaac orders' noise alone.
4. **Physics work before v1:pose_far or v2:cart_parked_badly move anywhere.** With the Jane stack on train cells,
   their success levels differ by 0.36 and 0.29.

**For the live D33 routing (H8: already in lineages 3 and 4).** On lineage 2's rehearsals it fails the same decision
criterion (18 / 21, 3 one-way flips toward shipping). In lineage 3's real nights its 32 MuJoCo orders carried 5 wins
or losses in 337. Dev and guard on D33 are unaffected: success agreement there is 0.92-1.00. But a night's rehearsal
decision currently rests almost entirely on its 52 Isaac orders. This is a finding for Hegemon to weigh at the next
lineage boundary, not a change made here (the lineage-3 exam is frozen; the lineage-4 exam is Hegemon's).

**Cost.** $5.04 of the $30 budget at the controller's planned spot price ($0.74/h): 4 c7i.8xlarge boxes for 1.6 h,
one of them 0.3 h longer for the 2 repeats. Every `jh-mjpar` box is terminated. No Isaac box, no `jh-l1` or `jh-mj` lane.
