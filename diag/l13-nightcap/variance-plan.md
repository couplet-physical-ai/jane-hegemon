# L13 variance plan, part 1: the night cap (prereg Amendment 13) and the night count (jh-l13-nightcap, Dec 2 2026)

Worker jh-l13-nightcap for Hegemon, 20:45-23:15Z Dec 2 (brief `briefs/jh-l13-build-common2.md`; build items B11 and B10
of `research/L13/l13-build.md`). Read-only on lineage 12's run directory. Labels: **[measured]** = computed by me today
from the file named; **[estimate]** = a model, its basis named. Scripts and outputs: `scratch/jh-l13-nightcap/`
(`walls.py` -> `out/walls.json`, `capfit.py` -> `out/capfit.json`, `l13recheck.py` + `run.sh` + `draws.sh` ->
`out/l13recheck-*.json`). No task id of the first-time list appears in this file.

## 0. The answer first

1. **Recommended night cap for L13's static nights: 150 min, together with `night.resume_once.min_left_min` 30 -> 60.**
   The pair keeps the resume window exactly as it was in lineage 12 (Jane is resumed only when her session ends by
   itself in the first 90 min) and turns the extra 30 min into room for rehearsals already in flight. On lineage 12's
   30 nights it would have cut **0** rehearsals (against 2 cut at 120), changed no night's start, and added about
   10 min (upper estimate 30 min) to the lineage's total night time.
2. **Basis [measured]:** lineage 12's 28 nights with a rehearsal ran 53.5-121.0 min (p50 98.2, p90 118.8, p95 120.5);
   generation 1 (scoring beside the nights, the condition lineage 13's gen 1 repeats) p50 107.7, p90 120.4. The 2
   rehearsals cut at 120 needed about 123 and 128 min (central) / 129 and 142 min (upper). In the resampled model the
   share of nights with a rehearsal cut is 10.1 % at 120 min, **0.6-0.9 % at 150 min** (all nights), 0-0.8 % (gen 1
   nights alone).
3. **The cap is not an exam key today.** It is the candidate harness's `skills/crystallizer/recipe.json` `night_max_min`
   (120 in g0-jane-harness-seed, the seed Amendment 20 fixes; Jane may change it within 30-240, `pack/pack.ts`
   BOUNDS). Moving it to 150 needs a route Hegemon / the overseer must choose (section 4): a new exam key that sets the
   night's cap, or a seed override that Amendment 20 does not allow as written. **Open.**
4. **The night count [measured, B10]:** lineage 13's recheck (lineage 12's recheck with lineage 12's 29 scored nights
   added) decides **n 12 with sigma_N 0.021 (lean row)** on every one of the 6 possible Vault draws of the dry exam
   (the night model's own n 12; the exam shape asks only 10). That is lower than lineage 12's frozen 14 / 0.023. It
   covers the STATIC suite only: half of OVERALL is K_D, whose night-to-night spread is not measured (B8). My
   recommendation: **keep 14 / 16 / 2 and sigma_n 0.023 until B8 measures the dynamics part**, then re-run this
   recheck with OVERALL nights (section 6).
5. **Dynamics cells' walls: not measured yet** (B6). Section 7 is the placeholder and says how they enter the cap.

## 1. What a lineage-12 night was (the mechanism that sets its wall)

From `night/run.py` (docstring, `_run_night`) and the exam `night` key of lineage 12 (carried unchanged by the step-5
plan): one deadline D = start + `night_max_min` (`hard_cap: true`, D42): Jane is stopped at D, every rehearsal job is
bounded by D, a rehearsal not finished by D ends `cutoff` and never counts. The seed recipe allows **2 rehearsals** a
night (`max_rehearsals` 2). `resume_once` {W 7, M 30}: when Jane's session ends by itself with a rehearsal unused, at
least M min left and the last rehearsal's wins - losses below W, the session is continued once; the cap does not move.
A night therefore is: Jane's first work (first rehearsal starts at 10-27 min), rehearsal 1 (first pass of up to 84
orders on the night lanes, then the repeats of its discordant orders), Jane's second work (often after a resume),
rehearsal 2, a short tail. Nights ran one at a time (`lineages/lineage-12/capacity-plan.json` nights_max 1) on the
jh-l1 lanes (132 planned, 84 held as the night reserve).

## 2. Lineage 12's measured night walls (all 30 dream-finished lines)

Source: `runs/lineage-12/events.jsonl` (dream-started / dream-finished / rehearsal-* / resume notes), the same rows as
`l12-world/cap-cuts.md` (29 rows at 23:55Z Dec 1, plus the candidate's night 13). Every night had `night_max_min` 120.

| set | n | mean | sd | min | p50 | p75 | p90 | p95 | max |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| every night | 30 | 91.5 | 26.6 | 10.3 | 94.9 | 108.3 | 118.5 | 120.4 | 121.0 |
| nights with a rehearsal | 28 | 97.1 | 16.6 | 53.5 | 98.2 | 109.0 | 118.8 | 120.5 | 121.0 |
| generation 0 (champion) | 12 | 88.6 | 14.9 | 53.5 | 91.7 | 98.1 | 101.9 | 103.2 | 104.7 |
| generation 1 (candidate 14 + null 2) | 16 | 103.4 | 15.3 | 70.1 | 107.7 | 114.5 | 120.4 | 120.8 | 121.0 |
| one rehearsal, start to end (51 completed) | 51 | 37.3 | 12.0 | 15.0 | 36.3 | 45.6 | 49.5 | 51.7 | 82.1 |
| its repeats round alone (32 with repeats) | 32 | 14.7 | 4.8 | 8.5 | 15.3 | 18.4 | 18.7 | 19.2 | 29.4 |

Percentiles: linear interpolation (type 7). The two nights without a rehearsal (champion nights 0 and 13: 16.8 and
10.3 min) are early ends (night 0 voided as an apparatus loss; night 13 Jane's own script over its memory cap).
Generation 1 runs ~15 min longer per night: box occupancy (scoring lanes beside the night lanes, 2.41 min per extra
lane on the box; `scratch/jh-l12-nightwall/head.md`). Lineage 13's gen 1 has the same scoring-beside-nights pattern,
so **generation 1's walls are the ones to size against**.

**The cuts at 120 min** (both generation 1, candidate arm; `rehearsal-cutoff` events):

| night | resumed at | rehearsal 2 start | first pass | repeats at the cut | needed end, central / upper [estimate] | effect |
|---|---:|---:|---|---|---|---|
| 2 | 59.4 | 62.3 | 84 of 84 done, 5 wins 0 losses | 18 of 20 done, 2 cut | 122.9 / 128.7 | night shipped rehearsal 1's library; the cut rehearsal had the better first pass (cap-cuts.md) |
| 11 | 78.4 | 84.1 | 51 of 51 done, 4 wins 0 losses | 8 of 16 done, 8 cut | 127.8 / 142.3 | night did not ship; the cut rehearsal was "not decided" (0..4 against 2) |

Central = the measured wall at the cut + the cut repeat cells at that rehearsal's own repeat rate; upper = its repeats
start + the slowest repeats round seen in lineage 12 (29.4 min). A third night touched the cap without a cut (the
null's night 0: rehearsal 2 ended at 118.7, night 120.0). Late resumes are the common cause: of 10 resumed nights, the
two cut ones were resumed at 59.4 and 78.4 min and then needed 63.5 and 49.4 min (central) to finish their rehearsal.

## 3. The sizing method and its result

**Model** (`capfit.py`). A rehearsal is cut iff S + D > C: S = the start offset of the night's last rehearsal
(Jane-paced), D = its wall as needed (box-paced; cut ones: central / upper as above), C = the cap. Jane's own tail
after her last rehearsal is stopped at the cap with no rehearsal lost, so it is reported, not counted.
(i) **As run**: each night keeps its own S and D. (ii) **Resampled**: S and D drawn independently, with replacement,
from the 28 nights (and from the 16 gen-1 nights alone), 200,000 draws, seed 13: it lets a late start meet a slow
rehearsal, which lineage 12 had only twice.

| cap C (min) | as run: nights cut, central / upper (of 28) | resampled, all nights: share cut, central / upper | resampled, gen 1 only |
|---:|---|---|---|
| 110 | 4 / 4 | 19.5 % / 21.3 % | 30.1 % / 32.0 % |
| 120 (lineage 12) | 2 / 2 | 10.1 % / 11.5 % | 14.2 % / 17.3 % |
| 130 | 0 / 1 | 4.7 % / 5.4 % | 6.3 % / 8.3 % |
| 140 | 0 / 1 | 1.9 % / 2.3 % | 1.2 % / 2.4 % |
| **150** | **0 / 0** | **0.6 % / 0.9 %** | **0.0 % / 0.8 %** |
| 160 | 0 / 0 | 0.4 % / 0.4 % | 0.0 % / 0.0 % |
| 180 | 0 / 0 | 0.0 % / 0.0 % | 0.0 % / 0.0 % |

Needed end of the last rehearsal, resampled: p95 129.7 / p99 146.8 min (central, all nights); gen 1 p95 132.2 / p99
142.8 (upper 148.6). **"Rare by design" read as: at most one cut expected over a lineage's ~30 nights, i.e. a
per-night share ≤ ~3 % under the gen-1 upper column.** 140 min meets it narrowly (2.4 %, ~0.7 expected cuts in 30
nights); **150 min meets it with room (≤ 0.9 %, ~0.25 expected cuts)**; above 150 buys little (160: 0.4 %).

**Why the resume key moves with it.** The resume rule grants a resume when ≥ M min are left. At cap 150 with M 30,
a session ending by itself up to 120 min would be resumed and then need ~45-64 min for a rehearsal, i.e. a new
cut source that lineage 12 never had (its candidate night 8 ended by itself at 118.3 min with a rehearsal unused: at
150 / 30 it could have been resumed at ~118 and its rehearsal cut at 150). With **M 60**, resumes happen only for sessions ending by
90 min, the same window as lineage 12's 120 - 30; every lineage-12 resume (10 of them, 40.0-78.4 min) is still
granted, and the post-resume rehearsal gets ≥ 60 min, more than every needed span measured from the resume to the
rehearsal's end (26-64 min central; upper 69 for one).

**What cap 150 + M 60 would have done to lineage 12's 30 nights** [as run]: the 2 cut rehearsals
finish (needed 122.9-142.3 ≤ 150), so 2 nights (candidate 2 and 11) would have been decided by their second
rehearsal instead of their first (night 2 could have shipped the other library; night 11 could have shipped or
not); the same 10 resumes; the other 28 nights end exactly as they did (each ended ≤ 120 by itself or at the cap with no rehearsal in
flight: the null's night 0 at 120.0 could have run its tail up to 30 min longer). Added night time over the lineage:
**~10 min central, ~30 min upper** (+ up to 30 min for each night where Jane works on to the cap: 1 of 30 in lineage
12). Nights stay one at a time, so the worst case is 30 min a night (14 nights x 30 = 7 h for a full generation);
measured behaviour says almost none of it is used.

**Caveat: Jane is told the deadline** (D42 tells her the rule; `night.clock_lines` prints the minutes left). A longer
cap may change how she paces a night (more work before the first rehearsal). Lineage 12 gives no data at another cap.
So: read lineage 13's first 4 nights' S (first rehearsal start: lineage 12 p50 16.3 gen 0, 18.8 gen 1, max 26.7)
and walls against the table above; if S drifts by more than ~15 min, re-run `capfit.py` on lineage 13's own nights.

## 4. How the cap would reach the nights (OPEN: a ruling)

`night/run.py` reads the cap only from the candidate's recipe (`cap_min = recipe night_max_min`, clamped 5-240); the
exam's `night` key has no cap field (`night_rule` accepts rerun_discordant, ship_floor, hard_cap, defer_gate, tz,
gpu_train, library, rehearsal_backend, vlm_refresh, frames_extra, local_end, ship_style, resume_once, clock_lines);
`stage/round.py` uses the same recipe value for the basefill deadline. Routes:
- **(a) an exam key** (e.g. `night.cap_min` 150, read by `night_rule` and `_run_night`, overriding the recipe value
  for every arm; digest-pinned with the exam). The seed stays byte-identical (Amendment 20) and every candidate is
  held to the same cap. Needs code + tests in `night/run.py` / `stage/round.py` (not in any L13 worker's files today:
  Hegemon assigns) and a line in the Jane-facing rule text that already prints the cap.
- **(b) a lineage-13 seed override of `recipe.json` night_max_min 150** (lineage 12's seed override carried a
  recipe.json): no code, but it edits the seed Amendment 20 fixes "exactly as D99 writes it": not allowed without the
  overseer.
- (c) leave 120 and raise only M: fewer cuts but fewer resumes (M 60 at 120 would have refused 6 of lineage 12's 10
  resumes; 2 of those nights shipped the resumed rehearsal's library): not recommended.
**Recommendation: (a), cap 150, M 60, before the freeze.** If (a) cannot land in time: 120 / M 30 as lineage 12, and
every report states the expected cut rate (~10-14 % of nights).

## 5. The box hold and the lane plan

The static suite is lineage 12's (same tasks moved one step, 76-84 orders a rehearsal, `max_cells` 84), on the same
lanes (jh-l1, 132 planned, nights one at a time, l13-build.md section 5), on lab 9ddb6bf whose static path is inert
(G-S4 still to show equal walls). So lineage 12's walls are the right proxy for the static nights. The dynamics
validation boxes (C7 (i): 4 L40S, separate from jh-l1) do not add co-runners on the night lanes; if dynamics cells
move onto jh-l1 lanes instead (C7 (ii)), each co-running lane on a night box adds ~2.4 min to a rehearsal run
(head.md), and section 3 must be re-run. The capacity plan's `nights_max` stays 1 (lineage 12's rule: "raise to 2 only
on a measured two-night pass"); `scripts/capacity_plan.py --fit` takes the cap as `--cap-min` and must be given the
new value when it is used.

## 6. The night count for lineage 13 (B10, the recheck)

`scratch/jh-l13-nightcap/l13recheck.py` = lineage 12's `scratch/jh-l12-recheck/l12recheck.py` (imported, its model
and lineage 11's recheck.py byte copy unchanged), with three inputs swapped: (1) section 1 adds lineage 12's nights:
each arm's night libraries scored on the same dev cells (`runs/lineage-12/evals/g0-dev.json`: the champion's 13 kept
nights; `g1-<candidate>-dev.json` 14; `g1-<null>-dev.json` 2; per-night 0/1 scores from `metrics.night_ids` /
`night_scores`), the champion repeat and guard evals not read; (2) section 2 builds lineage 13's post-boundary shape
from the dry exam + lineage 12's exam (P4a + the plan's graduated + lineage 12's graduated + its first-time dev tasks,
capped per family; the plan's 4 first-time tasks; lineage 12's carry would be capped out of family 0 either way), with
rates from lineage 12's champion (= lineage 13's seed); (3) section 3's resume W over lineages 9-12's shipped nights.
The nightsim / search model (`scratch/jh-l11-nights/`, cleaned out of scratch) is restored read-only from the archive
(`s3://example-jane-hegemon-archive/other/scratch/jh-l11-nights/`) into `scratch/jh-l13-nightcap/deps/`.
Dry exam: written in my worktree by
`JH_RUNS=/data/jane-hegemon/runs timeout 900 python3 scripts/era2.py plan --step 5 --targets <lineage 12's> --lab-commit 9ddb6bf --lanes 132 --write`
(`wt/jh-l13-nightcap`, e2bb06b2; log `scratch/jh-l13-nightcap/plan5-write.log`: "step exam ready: yes"; copy
`scratch/jh-l13-nightcap/lineage-13.DRY-plan-only.json`, sha256 bd2f3753...). Weak nights judged per arm (the basis of
lineage 12's frozen 0.023, D134).

| run | Era-2 nights (weak) | core O / K / F | sigma_N (binds) | night model n | shape n | decided n | resume W |
|---|---|---|---|---:|---:|---:|---:|
| base (dev = n_f - 1) | 83 (5): L9 8, L10 8, L11 38, L12 29 (1) | 0.0110 / 0.0063 / 0.0210 | 0.021 (lean, reps 3) | 12 | 10 | **12** | **6** |
| each of the 6 Vault draws (family 0: 2 dev of 3; the family-6 extra dev or held out) | same | same | 0.021 | 12 | 10 | **12** on all 6 | 6 |
| --no-carry (lineage 12's carry left out, C10) | same | same | 0.021 | 12 | 10 | **12** | 6 |
| sensitivity: weak nights by start library (D121 as first written; D134 ruled per arm for lineage 12) | 83 (19; L11 17) | 0.0169 / 0.0065 / 0.0338 | 0.073 | 14 (cap, shortfall: power 0 at +0.02) | - | 14 (cap) | 6 |

**The count = the largest any draw decides = 12** (the 13:46Z Nov 25 rule): night_counts {champion_g0 12, candidate
12, null 2}, nights 12, night_gate sigma_n 0.021, min_baseline 12 / min_candidate 10 (lineage 12's n / n-2 pattern).
Against lineage 12's frozen values (14 / 0.023) this LOWERS the count, because lineage 12's own 29 nights were tight
(core O 0.011; 1 weak night of 29: the champion's night 1, O 0.893 against its median 0.939, the night whose library
c7270ff6 seeds lineage 13; Amendment 20 records that library's first-time loss). Two things argue against lowering now:
(1) the rule that ran in lineages 11-12 only ever raised the count; (2) **OVERALL = ½ STATIC + ½ K_D in lineage 13**,
and the night-to-night spread of K_D is unmeasured: B8 (two night libraries on the same dynamics cells) gives it; one
noisy rung under half the weight can raise sigma_N well above 0.021. Recommendation: **keep 14 / 16 / 2 and sigma_n
0.023 until B8**, then re-run `l13recheck.py` with OVERALL night rows (a section-1 input of dynamics night pairs: not
built, no data) and write the larger of the two. The resume W the recheck gives is **6** (median last wins - losses of
the shipped nights of lineages 9-12 = 13, halved, at least the ship floor 2; lineage 12 had 7 from lineages 9-11).

Reproduce (each ~70 s, bounded 8 GB / 1.5 CPU):
`cd /data/jane-hegemon/scratch/jh-l13-nightcap && timeout 3100 ./run.sh --exam lineage-13.DRY-plan-only.json --tag base`;
all draws: `timeout 5400 ./draws.sh`. Re-run on the WRITTEN exam (after gapfix's seed patch and the ruled keys) before
the freeze: the shape does not depend on the seeds; it does on the graduated / first-time lists.

## 7. DYNAMICS cells' walls (placeholder, filled after B6)

Not measured. What is known [read: l13-build.md section 5, xeng.md 7.3]: one R1 attempt at 960 Hz ~47 s alone on an
L40S, 2-3 lanes per GPU efficient; a K = 5 episode ~4-5 min of a lane. To fill after B6, on the lane kind that runs
dynamics cells:
- per-cell wall (K = 5 attempts incl. the `recreate` reset) p50 / p90 / max, alone and at 2-3 lanes a GPU;
- whether night rehearsals carry dynamics cells (B9) and on which lanes; if yes, a rehearsal's D becomes the max of
  its static and dynamics sends (parallel lanes) or their sum (shared lanes): re-run `capfit.py` with that D;
- the night count: section 6's OVERALL re-run with B8's dynamics night pairs.
| quantity | value | source |
|---|---|---|
| dynamics cell wall, p50 / p90 / max | (B6) | |
| dynamics cells per rehearsal | (B9) | |
| rehearsal wall with dynamics, p50 / p90 | (B6 + B9) | |
| cap from the re-run of section 3 | (if > 150: the larger) | |
| K_D night-to-night SD, sigma_N for OVERALL | (B8) | |

## 8. Sources and what I ran
Read: `briefs/jh-l13-build-common2.md`; `research/L13/l13-build.md` sections 0-9; prereg Amendments 7, 13, 20;
`diag/l11-l12-gap-procedure.md` (checklist 2, 5, 6, 9, rulings 1-5), `diag/l12-l13-gap-procedure.md` step 5;
`scratch/jh-l12-nightwall/{head,table}.md`; `l12-world/cap-cuts.md`, `scratch/jh-l12-capcuts/capcuts.py`;
`scratch/jh-l12-recheck/{l12recheck,recheck}.py` and `out/`; `scratch/gap/l12_keys.py`;
`scratch/jh-l12-exam/keys-ruled.l12.json`; `lineages/lineage-12/capacity-plan.json`; `night/run.py`, `night/resume.py`,
`stage/round.py`, `scripts/capacity_plan.py`, `pack/pack.ts` (BOUNDS) at e2bb06b2; `runs/lineage-12/{events.jsonl,
evals/g0-dev.json, evals/g1-*-dev.json, seed-harness/skills/crystallizer/recipe.json}` (read-only).
Ran (controller host, nice 10): the step-5 plan in my worktree; `walls.py`; `capfit.py`; `l13recheck.py` x 9.
