# Generation timing: where the hours go (Nov 19)

**Question.** Felipe (Nov 18): how long does each stage of a Hegemon ↔ Jane generation take, where does the time go,
and how fast could a generation be?

**Answer.** A finished generation takes **4.6 h** (median of the 4 drafted generations; gen 0 takes 4.9–6.5 h).
**The night is half of it**: 2.0–2.9 h on the critical path, and Jane spends **69–86 % of every night waiting for her
own rehearsals** to come back from the simulator. The model itself is 12–18 % of the night. **Dev scoring is next**
(71–135 min), and **35–45 % of a dev arm is its tail**: the last 10 % of the cells. The drafter at effort `high` takes
4 min. A rehearsal cut to a shorter tail, more of the rig on MuJoCo, per-night dev starts, a speculative tail and a warm
pool would bring a generation to about **2 h** (1.6 h when the day is cached), about **2.3× faster**, without touching
the exam.

**Update (Nov 19, D63).**
- **Not measurement-neutral after all.** Two of the wins above change Jane's night: the 75-min cap and more
  rehearsals on MuJoCo. They are now proposals for lineage 5.
- **Lineage 4's dev is bigger.** First-time and graduated cells, on 6 libraries, make dev lane-bound at ~2.5 h on the
  60 lanes spot can reach today.
- **What the shipped levers give.** About 4.6 h per lineage-4 generation with 3 candidates measured, and ~3.8 h with
  2. See [Lineage 4: what shipped](#lineage-4-what-shipped-d63-and-the-25-h-budget).

**Update (Nov 19, D64/D65).** Lineage 4 runs everything on Isaac (D65), the night stays at 120 min, and the target is
~3.5–4 h. D64's levers (speculative dev, the on-demand fill to 80 lanes, the cached baseline counted once) bring a
generation to **~4.0 h at 80 lanes / 4.2 h at 70** with 3 candidates measured. 8 lanes per box is neutral but adds
only 4 % and is not used. See [Lineage 4 under D65](#lineage-4-under-d65-with-d64-nov-19-speed-l4b).

Data: `scripts/timing.py` over `runs/lineage-{1,2,3}` (`abf7626`), as of Nov 18 21:20Z, lineage 3 in gen 1. Every number
below comes from `python3 scripts/timing.py show` or the derived intervals (`timing.jsonl`, schema in
[Observability](../concepts/observability.md#generation-timing-nov-18)). No running lineage was changed.

## Per generation (critical path)

The critical path is the stage the generation was waiting on at each moment (the candidate whose round ends last).
Minutes.

| lineage | gen | wall | draft | day | night | dev | guard | restart | lost | outcome |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | 0 | 6.5 h | | 64 | 192 | 77 | 54 | | | ok |
| 1 | 1 | 3.3 h | 3 | 0 (cached) | 156 | 39 | | | | ok |
| 1 | 2 | 15 m | 10 | | 4 | | | | | stopped (end of lineage 1) |
| 2 | 0 | 5.2 h | | 45 | 131 | 83 | 56 | | | ok |
| 2 | 1 | 6.4 h | 4 | 68 | 160 | 135 | | 15 | | ok |
| 2 | 2 | 4.5 h | 4 | 0 (cached) | 173 | 95 | | | | ok |
| 2 | 3 | 4.6 h | 4 | 0 (cached) | 174 | 95 | | | | ok |
| 3 | 0 | 4.9 h | | 68 | 120 | 71 | 32 | | | ok |
| 3 | 1 | 4.6 h so far | 81 (77 failed) | 17 | 120 | running | | 32 | 32 | open |

Per stage across the 7 finished generations: night median **2.6 h** (p90 2.9 h), dev **83 min** (p90 1.6 h), day 66 min
when it runs (p90 68), guard 54 min (gen 0 only so far: no candidate has passed selection), draft 4 min. No generation
has had a champion re-score yet (no promotion).

## The top 5 time sinks

1. **Jane waiting on rehearsals in the night: ~1.6–2.1 h per generation.** Night wall median 90 / 128 / 120 min
   (lineages 1 / 2 / 3; lineage 3 runs the D42 hard cap of 120 min). Of it, tool calls that wait on the rig
   (`rehearse … --wait`, `sleep 900; cat reh2.txt`, poll loops) are 69 % / 78 % / 86 %; model latency 18 % / 12 % / 14 %
   (about 75 calls a night, 12 s each); other tools (builds, tests, scripts) the rest. A first-pass rehearsal takes
   25–39 min (median; p90 64–78 min), a lineage-3 repeat 19 min, and 8 of 35 lineage-3 rehearsal passes hit the
   night's deadline (`cutoff`).
2. **The tail of every scored arm: 13–40 min per arm.** The time after 90 % of an arm's cells were scored is 34–45 % of
   a dev arm's wall time and 57–68 % of a guard arm's. Isaac episodes have a median of 223–283 s but a p90 of
   ~500 s and a maximum of 2,000–3,100 s. Two cells per lane (`CELLS_PER_LANE`) make a straggling lane two episodes
   long.
3. **Isaac episode speed.** A P4a shift simulates ~14 s of robot time in a median of ~270 s of wall time (≈ 20× slower
   than real time). The episode log shows perception and planning steps of 5–30 s each between sim steps. On MuJoCo the
   same kinds of cells take 64–102 s (median), 2.6–4.2× faster. This is the unit cost under the night, the day, dev and
   guard alike.
4. **Waiting for a lane: up to 31 % of an arm (lineage 3).** Box-wait share of the arm's wall time: 1–2 % in lineages
   1–2, but 19 % (day), 29 % (dev) and 31 % (guard) in lineage 3. Lineage 3 gen 0's day waited 15 min for its first
   episode while the fleet came up, and gen 1 runs 3 candidates × 2 nights, whose 12 dev arms and their rehearsals
   contend for the same lanes. Simulator start inside a lane is **not** a sink: 10 s median, p90 19–34 s.
5. **Restarts, failed drafts and lost nights: 2.3 h in lineage 3 gen 1 alone.** Five failed drafts (xhigh: content
   filtered; non-streaming Converse dropped at ~15 min) cost 77 min; 10 process restarts left the lineage down for
   32 min in total (2–3 min per driver restart; 7–12 min for a boundary restart that waited on a fix); one OOM restart
   killed four nights 32 min in, which re-ran whole (32 min lost). Lineage 2 gen 1 lost 15 min to an unexpected unit
   exit.

Not sinks: the drafter at effort `high` with streaming (4 min), the verdict (seconds), simulator start (10 s), and
gen ≥ 1's day when the candidates' realtime skill is unchanged (the shared cache serves it in 0 min).

## Concrete wins, per stage

Estimated saving on the critical path of a typical drafted generation (4.6 h). None changes the exam, the referee or
any frozen file; the night and rehearsal changes alter Jane's training conditions, so they land between lineages
(an exam key for the night ones), never mid-lineage.

| stage | win | evidence | saving |
|---|---|---|---|
| night | **Rehearsals on MuJoCo where parity holds.** Lineage 3 routes 5 of 14 to 32 of 84 rehearsal cells to MuJoCo; a MuJoCo shift takes 64 s median vs 267 s on Isaac. Routing every parity-passing condition (the rehearsal is Jane's feedback, never scored) makes a first pass ~2× faster | rehearsal first pass 25–39 min | 30–45 min |
| night | **Rehearsal tail cutoff 1,200 s → 300 s** (`tail_cutoff.after_s`, rehearsals only; already invalid-no-retry) and 1 cell per lane at the tail | a pass waits up to 20 min for its last 10 % | 10–15 min |
| night | **A 75-min night cap** once rehearsals are 2× faster: the same three rehearsals fit (cap is an exam key: next lineage only) | Jane waits 69–86 % of the night | 45 min |
| dev / guard | **Speculative tail**: when 90 % of an arm is scored, duplicate the unfinished cells on idle lanes and keep the first valid result (the seed is the same; the referee is unchanged) | tail 34–45 % (dev), 57–68 % (guard) | 20–30 min |
| dev | **Start each night's dev arms when that night ends**, not when both have (`stage/round.py` waits on both today) | a candidate's two nights end a median 28 min apart (0–76) | 10–25 min |
| dev | **Lane packing**: one cell per lane for the last 20 % of an arm's cells; per-box lanes from measured free GPU/vCPU (D18) | box wait 29 % of a lineage-3 dev arm | 10–20 min |
| day / all | **Warm pool**: bring the lanes up while the drafter writes (it takes 4 min; boxes take ~15 min from stopped) and keep them up across the generation boundary | lineage 3 gen 0: 15 min to the first episode | 10–15 min (when the fleet is cold) |
| guard | **Run gen 0's guard alongside its dev** (both arms are the seed's; nothing waits on the dev result) | g0-guard 32–56 min after dev | 30–55 min (gen 0 only) |
| draft | Keep effort `high` + streaming (done, `6b6aa76`, hegemon #15); a filtered or dropped draft is re-sent in-process, never a process restart | 77 min of failed drafts in lineage 3 gen 1 | up to 80 min when it bites |
| restarts | Deploy boundary restarts at the generation boundary only; `OOMPolicy=continue` (done, `fa740ff`); the driver's restart delay 2–3 min → 30 s | 32 min down + 32 min lost in lineage 3 gen 1 | 30–60 min when it bites |
| episode | Faster Isaac episodes (perception/planning between sim steps take 5–30 s each; fewer camera renders per decision) | 20× slower than real time | the biggest lever for everything, but it touches the lab tree, which is human-owned |

## How fast could a generation be?

Critical path of a drafted generation, today's median vs. with the wins above (same exam, same cells, same night
structure):

| stage | today (median) | with the wins |
|---|---|---|
| draft | 4 min | 4 min (boxes warming meanwhile) |
| day | 0 (cached) – 68 min | 0 (cached) – 25 min (MuJoCo-routed, speculative tail) |
| night | 2.6 h | 60–75 min (rehearsals 2× faster, 75-min cap) |
| dev | 83 min | 35–40 min (speculative tail, per-night start, packing) |
| guard | 0 (no pass) – 54 min | 0 – 25 min |
| restarts / lost | 0 – 2.3 h | ~0 |
| **total** | **4.6 h** | **~2.0 h** (1.6 h with a cached day) |

The floor without changing what a night is: one rehearsal round trip is the slowest episode of the pass (p90 ~8 min on
Isaac, ~4 min on MuJoCo), and a night needs about three of them plus Jane's own work (~25 min of model time), so a
night under ~45 min would cut rehearsals, not waiting. A generation of draft 4 + day 25 + night 45 + dev 35 ≈
**1.8 h** is the practical floor with today's episode speed; a 2× faster Isaac episode would take it to ~1.2 h.

## Caveats

- Lineages 1–3 have no explicit draft-start, lane-wait or stage events; their intervals are derived from logs and
  marked `log` / `inferred`. Lineage 4+ writes the timing events (`JH_TIMING_EVENTS=1`).
- Lineage 2's arm events have no `arm` field, so its two nights' dev arms share a key: their `parts` overlap (a
  union of both arms' shifts), not their wall times.
- "Waiting on rehearsals" counts Jane's tool calls that wait (`rehearse --wait`, `sleep`, poll loops); she sometimes
  does useful work in a background shell meanwhile, which this counts as waiting.
- 7 finished generations is a small sample; the medians move as lineage 3 runs.

## Why a training night misses the 2 h cap (lineage 3 gen 1, Hegemon's case)

`g1-fce9b31bf7a7df7c` ("hand-checker-from-own-audit") hit the 120-min cap on both nights with no
completed rehearsal: its 84-order passes were cut at 43 and 45 of 84 pairs. Night time from Jane's
own session (unions of wall time; Jane runs tool calls in parallel, so nothing is counted twice;
`scripts/timing.py` `night_parts`):

| night | wall | Jane thinking (model) | in-night training (+ its evals) | waiting on rehearsals | other tools + overhead |
|---|---|---|---|---|---|
| fce9b31 n0 | 120 m | 23 m | 18 m | 77 m | 2 m |
| fce9b31 n1 | 120 m | 20 m | 38 m | 59 m | 3 m |
| 2a68389 n0 / n1 (no training) | 120 / 119 m | 9 / 16 m | 0 | 110 / 102 m | 2 m |
| 76f1183 n0 / n1 | 120 / 120 m | 11 / 18 m | 8 / 9 m | 85 / 89 m | 17 / 4 m |
| all lineage-2 nights (20) | median 128 m | 12 % | 5 % | 62 % | 21 % |
| all finished lineage-3 nights (8) | median 120 m | 13 % | 8 % | 75 % | 4 % |

Rehearsal wall time vs order count (night.json `rehearsals[]`, first passes and repeats):

| lineage | orders | passes | wall median | max | outcome |
|---|---|---|---|---|---|
| 2 | ≤ 20 | 27 | 24 m | 128 m | 25 ok, 2 refused |
| 2 | 51–84 | 31 | 68 m | 103 m | all ok |
| 3 | ≤ 20 | 5 | 85 m | 102 m | 3 ok, 2 cut |
| 3 | 51–84 | 10 | 70 m | 110 m | 3 ok, **7 cut** (33–46 of 84 pairs) |

**The cause is rig throughput, not the night's length.** An 84-order pass is 168 cells (new and old
library). During gen 1's nights (19:20–21:20Z) six nights (3 candidates × 2) shared **5 boxes**:
a median of **13 rehearsal shifts running at once fleet-wide**, about 2 lanes per night, 3.7 cells a
minute for everyone. Lineage 2's comparable window had 9 boxes and a median of **43.5** at once, and
lineage 3's gen 0 night (one candidate) 23. At 2 lanes a 168-cell pass needs ~5.6 h. Small passes
show the same contention: ≤ 20 orders took a median of 85 min in lineage 3 vs 24 min in lineage 2.
Training is not what broke it: fce9b31 trained for 18–38 min, and the candidate that trained 0 min
(2a68389) waited 102–110 min and was cut too.

What would let a training night finish within the cap (largest first; the first two are
fleet/orchestration changes, the rest change the night's rules and land between lineages):

1. **Size the fleet to the nights**: lanes ≥ (nights in flight) × (cells per pass) × (episode
   minutes) / (minutes the night leaves for rehearsing). 6 nights × 168 cells × ~4 min / 60 min ≈
   **67 lanes** (≈ 12 g7e boxes at 6 lanes, or MuJoCo CPU lanes for the routed conditions). With
   5 boxes, gen 1 had about a fifth of that. The fleet controller should scale on queued rehearsal
   cells, not only on arms, and `cell(s) waiting: fleet up --class cpu` (MuJoCo, 5–38 cells
   queued in gen 1) should launch before the night starts.
2. **Rehearsal lane packing and fair share**: give each night's pass a guaranteed lane share
   (1/N of the fleet) and one cell per lane for its last 20 %, so six nights do not each get a
   dribble and none completes. A pass that cannot finish before the night's deadline at the
   current rate should be told so at submit time (Jane can then send a subset).
3. **Subset rehearsal by default**: a stratified 24-order subset (2 per condition × 12) is
   48 cells, about 1/3.5 of a full pass; Jane already does this on her own (14–17-order passes).
   The ship rule's paired wins − losses then needs its floor rescaled (an exam key, next
   lineage).
4. **Move training out of the night**: a gen-level training phase (as the VLA hand skill's
   `vla_phase` already does before the day) trains the candidate's model once on the day's
   logs, so the night spends its 2 h on library work and rehearsals; fce9b31 would get 18–38 min
   back. Useful, but on its own it would not have saved gen 1 (the no-training candidate was cut
   as well).
5. **More of the rehearsal on MuJoCo** where parity holds (2.6–4.2× faster per cell, CPU lanes
   that do not compete with Isaac's GPUs).

## Lane-starved vs normal pace (capacity incidents)

Lineage 3 gen 1 ran inside a **capacity incident**: the fleet tick's idle sweep stopped two of the
campaign's boxes (jh-l1-8 at 18:17:15Z, jh-l1-9 at 18:22:54Z, 12 lanes) during the 18:11–18:23Z
restart gap, and nothing brought them back until jh-l1-2/-3/-4 were started at 21:44Z (lanes up
about 21:47Z): 42 → 30 → 48 lanes. `scripts/timing.py` now derives that interval from the fleet
controller's own `fleet/mutations.jsonl` (provenance `log`) and records it on the generation
(`capacity[]`, `starved_s`); from lineage 4 on `scripts/capacity_check.py` writes
`capacity-incident` events instead. Of gen 1's critical path so far, **2.7 h overlapped the
incident**: day 17 min, both nights' 2.0 h, dev 25 min, i.e. every minute of work after the
restart ran lane-starved.

Separating the two paces:

| | normal pace (lineage 2 g0–g3, lineage 3 g0) | lane-starved (lineage 3 g1, 30 of 42 lanes, 6 nights) |
|---|---|---|
| rehearsal shifts running at once (fleet) | median 23–43.5 | median **13** |
| full 84-order pass | median 68–70 min, all completed | 7 of 10 **cut** at 33–46 of 84 pairs |
| ≤ 20-order pass | median 24 min | median 85 min |
| night share waiting on rehearsals | 62 % (L2), 75 % (L3 g0) | 82–91 % |

Every number earlier in this page (the 4.6 h median, the per-stage medians, the top-5 sinks, the
~2 h estimate) is from **finished** generations, which are all normal-pace: gen 1 of lineage 3 is
still open and is not in them. The capacity incident is a failure to be fixed (never let the idle
sweep stop a campaign's boxes while its lineage has a generation open; `capacity_check.py` now
reports it within 10 min), not a pace to plan for. With the plan's 48 lanes the six nights of a
3-candidate generation still need ~67 lanes for full 84-order passes to finish (see above).

## Lineage 4: what shipped (D63) and the 2.5 h budget

The overseer's target for lineage 4 is **≤ 2.5 h per generation**. [D63](../decisions/index.md) ships the levers
that only move when work starts or where it runs: per-night dev, gen 0's guard alongside its dev, rehearsals first at
dispatch, one cell per lane in the tail, lost-lane-only duplicates, the warm pool and a capacity plan with a
concurrent-night cap. All are env flags that `lineage.sh` sets for lineage 4+ only. Before and after per lever, from
`timing.jsonl` and the event logs:

| lever | evidence | saving per generation |
|---|---|---|
| per-night dev | a candidate's two nights ended a median 45 min apart in lineage 2 (13–76); in lineage 3, under the D42 hard cap, within 1 min | 0–45 min; ~0 when both nights run to the cap, as all of lineage 3's did |
| gen 0 guard with dev | g0-guard ran 54 / 56 / 32 min after dev (lineages 1 / 2 / 3); in parallel it adds ~15 % to the dev phase's lane load | ~20–30 min, gen 0 only |
| rehearsals first | lineage 2 g1: one candidate's dev ran 70 min beside another's nights; a learned-skill candidate's night starts after its training job, beside the others' dev | 0 directly; keeps a late night's rehearsal pool, and what it ships, independent of the other candidates' dev |
| tail packing | simulated dispatch over 31 Isaac dev/guard arms of lineages 2–3 | 0.5–1 min per arm |
| lost-lane duplicates | a lost lane hit a tail cell in 2 of 178 (lineage 2) and 0 of 157 (lineage 3) tail cells | ~1–2 min expected; 5–15 min when a box dies under a critical tail |
| warm pool | lineage 3 g0's day waited 15 min for the fleet; g1 ran 3.5 h on 30 of 42 lanes after an idle sweep | 10–15 min at a cold start; a capacity incident bounded to ~30 min instead of hours |
| capacity plan, 48 → 60 lanes | dev is lane-bound (below); 60 = the nights' need and today's spot reach | dev ~20 % faster; nights fed (a full pass in ~60 min instead of cut) |

**Dev is lane-bound, and lineage 4's dev is bigger than lineage 3's.**
- **Per library.** ~250 Isaac cells: 126 known L2-off, 42 L2-on, and the first-time and graduated cells (lineage 3:
  72 + 12). A cell takes about 6 lane-minutes (lineage 3 gen 0: 504 Isaac dev cells in 71 min on 42 lanes).
- **Per generation, 3 candidates measured.** 6 libraries ≈ 9,000 lane-min, **~2.5 h on 60 lanes**; ~1.7 h when D28
  screens one candidate.
- **Lineage 3 gen 1,** 2 candidates on 30–48 lanes, had scored 619 of 1,008 Isaac dev cells after 130 min.

**Per-stage budget** (minutes, a drafted generation with a cached day):

| stage | lineage 3, normal pace | lineage 4 with D63, 60 lanes | a 2.5 h generation | what would get there |
|---|---|---|---|---|
| draft | 4 | 4 | 4 | |
| learned-skill training + day | 0 (cached) | 0; a VLA/VLM candidate adds its training (VLA ~10–16 min measured, VLM ≤ 90 min cap) and its own day (45–68 min) before its night | 0 | not neutral (the skill trains on what the day needs) |
| night | 120 (the cap) | 120 | 75 | proposal 7 below, with proposal 6 so the passes fit |
| dev | 71 (1 candidate) – 130+ (2) | ~150 (3 measured), ~100 (2) | ~65 | about 2.5× fewer dev lane-min per lane: ~90 lanes (on-demand G headroom; spot is used up), and more dev cells on MuJoCo or fewer dev cells or candidates (exam and search-breadth decisions) |
| guard | 0 (no passer) | 0 / ~25 with a passer | 0–10 | |
| **total** | ~3.3 h with one candidate's dev (gen 0's shape); gen 1 still open at 4.6 h+ | **~4.6 h (3 measured), ~3.8 h (2)** | **2.5 h** | |

**So the shipped set does not reach 2.5 h.** It takes about 35–45 min off a lineage-4 generation (against ~5.3 / 4.4 h
on 48 lanes without it) and removes the starved-night failure mode. The rest needs Hegemon's decisions: the night cap,
MuJoCo rehearsals, more lanes (spend), and the dev load (exam). One open measurement could help without touching the
exam: lanes per box. g7.8xlarge runs 6 Isaac lanes (the cap) on 32 vCPU, and D18's rule of one lane per 4 free vCPU
allows 8. Whether per-episode wall time and outcomes hold at 7–8 lanes is unmeasured; if they do, that is +17–33 %
dev throughput on the same boxes.

## Lineage 4 under D65, with D64 (Nov 19, speed-l4b)

**Three overseer rulings change the budget:**
- MuJoCo parity failed, so lineage 4 runs everything on Isaac
  ([D65](../decisions/index.md#d65-lineage-4-runs-everything-on-isaac-no-mujoco-routing-nov-19)).
- The 75-minute night is not happening.
- ~3.5–4 h a generation is accepted, and speed comes only from lane count and packing.

[D64](../decisions/index.md#d64-speculative-dev-during-the-nights-on-demand-fill-lanes-per-box-lineage-4-nov-19)
adds speculative dev (A) and the on-demand fill (C). It measured 8 lanes per box (B): neutral, but +4 % throughput,
so it is not used.

**Model** (every constant from lineage 3 gen 0; script `/data/jane-hegemon/speed2/analysis/projection3.py`):
- **Night.** 120 min, the D42 cap; every lineage-3 night ran to it.
- **A full pass is the new library's 84 Isaac orders.** The baseline is the lineage's shared cache, counted once
  (D64). Each order takes 5.45 lane-min, so a pass is fed at 8 lanes (≤ 60 min) and starved below 6 (> 90 min).
- **Dev.** 306 Isaac cells per library: 182 known L2-off (D65 adds the 8 formerly routed conditions' 56), 42 L2-on,
  and ~82 first-time and graduated cells (lineage 3's count, an assumption until lineage 4 freezes its tasks). Each
  costs 4.6 raw lane-min, plus a 15-min tail per dev stage. That model gives lineage 3 gen 0's measured 71 min on
  42 lanes. 6 libraries (3 candidates measured, the overseer's case) = 8,450 lane-min.
- **Speculative dev** gets only each night's opening window: all-Isaac rehearsals fill every lane once they start
  (~19 lanes a night at lineage 3's pace). That window is lanes × 9 lane-min, and saves ~8 min.
- **Guard** (only when a candidate passes): 2 × 84 Isaac cells.

**Per stage, minutes** (a drafted generation with a cached day):

| lanes | lanes / night (plan) | nights at once | full pass | draft | night | dev | guard (a passer) | **total, 3 measured** | 2 measured (D28 screens one) |
|---|---|---|---|---|---|---|---|---|---|
| 60 | 8 (starved < 6) | 6 | ~46 min | 4 | 120 | 148 | 28 | **4.5 h** (5.0 with a passer) | 3.75 h |
| 70 | 8 (starved < 6) | 6 | ~39 min | 4 | 120 | 128 | 26 | **4.2 h** (4.6) | 3.5 h |
| 80 | 8 (starved < 6) | 6 | ~34 min | 4 | 120 | 113 | 25 | **3.95 h** (4.4) | 3.35 h |

- **Without the cached baseline counted once** (D63's count: 16 lanes a night, starved below 11), 60 lanes run only
  5 nights at once. The sixth queues for 120 min, and a generation takes 5.0 h. At 70–80 lanes nothing changes.
- **Rehearsals all on Isaac but dev routed as D33 (case ii).** This is not what D65 chose and is shown only for
  comparison: 4.1 / 3.8 / 3.6 h at 60 / 70 / 80 lanes.
- **8 lanes per box** would take ~5 min off dev (+4 % throughput). It is not used: no switch.
- **So ~4 h is reached at 80 lanes** with 3 candidates measured, and 3.4–3.75 h when D28 screens one. Dev is the long
  pole: ~1,400 lane-min per library.

**Fleet and $/h** (`fleet plan`, Nov 19 02:20Z; spot prices move by the hour):
- **Today's G spot headroom is zero in all three regions.** Others' campaigns, plus this worker's two measurement
  boxes, which are terminated now and give 12 lanes back. On-demand G: us-east-2 64 vCPU (2 g7.8xlarge); us-east-1
  none now (104 of 128 used by others; it had 56 at 23:55Z); Tokyo stays out.

| fleet | how | compute + EBS $/h |
|---|---|---|
| 48 (lineage 3's jh-l1 today) | 8 g7.8xlarge spot | ~$10.4 |
| 60 | + 2 g7.8xlarge on-demand, us-east-2 | ~$19 |
| 70–72 | + 12 spot lanes back (us-east-1/2) | ~$21–23 |
| 80 | + one more on-demand box when us-east-1 has headroom (cap $15/h on-demand) | ~$25–28 |

- A generation of ~4 h on 70–80 lanes costs ~$90–110 of fleet.
- The capacity plan aims at 80 (`lanes_target`). The warm pool keeps it there, and it releases on-demand boxes first.

## Lineage 4 gen 0, measured (Nov 19, Hegemon)

Source: `runs/lineage-4/timing.jsonl` (`generation-timing`, `stage-timing`), the round log. Seed round only, 2 Rust
nights, 66-72 Isaac lanes (54 spot + 12-18 on-demand under the 70-lane floor).

| stage | wall | note |
|---|---|---|
| day (fresh: L4's first day, all-Isaac) | 62 min | 108 shifts; later generations re-read the shared day cache, except a new start library (D78), which needs its own day |
| lost to the staging race + restart | 21 min | night 1 died on `passwd.tmp` (fixed 7dff5ec); the round was re-run, the day from the cache |
| nights (2 in parallel) | 112 / 117 min | both ran to within minutes of the 120-min cap; Rust code gate 45-60 s per library; rehearsals won 11-1 and 10-0 (82 paired) |
| dev + gen 0's guard, both libraries | 80 min | dev L2-off 350 cells per library (68-80 min), L2-on 70 (52-59 min), guard 108 (48-50 min), all in parallel |
| **generation** | **4 h 40 min** (3 h 17 min from the restart, day cached) | |

- **The model holds.** Projected at 70 lanes: night 120 + dev 128 + guard 26 for 3 measured candidates. Measured for
  one candidate with two libraries: 117 + 80 (dev and guard overlapped). Dev per library ~1,400 lane-min, as modelled.
- **Speculative dev (D64) wasted its pair this time:** both nights shipped, so the 420 cells it ran on library_in
  (1,580 lane-min) measured a library no night kept. It ran at the lowest priority on lanes the rehearsals left idle,
  so its marginal cost was the box time already paid, not wall time. Keep it: it pays whenever a night keeps
  library_in, which was most nights of lineages 2-3. Its discarded rows also gave a free operator diagnostic: the raw
  seed library on the same dev cells, L2 off, 232/347 vs the two night libraries' 256 and 249 (first-time 88/168 vs 108
  and 107): lineage 4's Rust nights lift the seed, mostly on first-time cells.
- **Expected for gen 1+** (3 candidates, cached or shared day, nights in parallel): night ~117 + dev ~128 ≈ 4.1 h at 70
  lanes, ~3.5 h when D28 screens one. Gen 1's three candidates all start from the hybrid library (D78), so they share
  one new day (~60 min): ~5 h for gen 1.

## Proposals for lineage 5 (not measurement-neutral)

**Overseer, Nov 19:** neither proposal happens. MuJoCo rehearsal parity failed
([parity](2026-11-19-mujoco-rehearsal-parity.md)), and the night stays at 120 min. Kept as the record of what was
considered.

Both change what Jane experiences in her night, so each needs an exam key decided between lineages, never mid-lineage
and never selected by a score. Hegemon decides.

**6. Night rehearsals on MuJoCo (H11).**
- **The change.** Route the rehearsal cells of the 11 D24-PASS conditions to MuJoCo: 44 of 84 orders, against D33's
  32 today. Do it with an exam key scoped to the night's rehearsal arms. Dev, guard and held-out keep D33's routing.
- **Parity requirement.** D24's scripted gate passed 11 of 14 ported conditions. Jane's night decides on paired wins
  and losses, so parity must hold at the level of the ship decision: the worker mj-rehearse's pre-registered criteria
  ([MuJoCo rehearsal parity](2026-11-19-mujoco-rehearsal-parity.md): decision agreement, per-order agreement and
  kappa, coverage, night-visible differences). No key without a pass on those criteria.
- **Expected saving.** Isaac orders per pass 52 → 40. A full pass on a 10-lane night goes from ~57 to ~44 min, and
  Isaac lanes needed per night from 10 to 8 (48 for six nights, so the 60-lane spot reach then leaves 12 lanes for
  dev). The MuJoCo part moves to CPU boxes, which use a separate quota: about 3 CPU lanes a night. On its own it
  shortens the night only when Jane ends before the cap. Its real value is that the next proposal fits.

**7. A 75-minute night cap (do not change it in a running lineage).** The cap is part of the measured night: the
recipe's `night_max_min` (a student-domain knob in `[30, 240]`) and D42's hard deadline.
- **Recommendation.** Seed lineage 5 with `night_max_min` 75, through the seed harness, which is decided before the
  freeze. Optionally add an exam bound so that candidates cannot draft it back up.
- **Expected saving.** 45 min a generation, the largest single saving left.
- **Preconditions:**
  1. **The passes must fit.** A typical night is one full pass, one round of D34 repeats (~15–20 min) and Jane's own
     ~10–25 min of model time. At 10 Isaac lanes that is ~57 + 19 + 15 ≈ 91 min without H11 (cut at 75) and ~44 +
     15 + 15 ≈ 74 min with H11. So H11 must pass first, or each night needs a ~15-lane pool (90 lanes for six,
     beyond spot reach).
  2. **Rescale the ship rule.** D34's ship floor (wins − losses ≥ 2) was set for full passes. If shorter nights push
     Jane to subset passes, the floor needs rescaling under its own exam key, pre-registered.
  3. **Tell the drafter.** The time-budget dossier (`pack/timebudget.ts`) and Jane's README carry the new cap, so the
     drafter and Jane plan for 75 min.
  4. **Measure, don't select.** Measure the effect on the lineage's own seed under the same exam digest, and never
     choose the cap by the score it produces.

- ~~Quarantine the train cell `P4a/v2:hand_block_path/hard` seed 940680~~ **Withdrawn (Nov 19, 18:05Z): it was the
  lab-commit bug, not the cell.** Lineage 4's boxes ran lab cb81121 although the exam pins cce64b7 (the chaos-v2 hand
  exit fix): `stage/exam.py` (frozen) reads `lab_commit` from `pack/exam.json`; fixed e6163a1 (JH_LAB_COMMIT from the
  lineage exam, the job's lab_commit). On cce64b7 the same cell ended normally in 270 s (success) and 528 s (an ordinary
  failure, `dropped_back_in_dish`), as the NaN-planner check had seen (545 s). No second failure mode; nothing to change
  for lineage 5.

- **Fixed (Nov 20, 02:40Z, overseer): the speculative dev-on's UTC-date gate.** D64 used a speculative dev-on only when
  its first start, its last row and the adopting night's end fell on one UTC date, because Jane's realtime prompt
  carries the box's date. In lineage 4 gen 2 the generation straddled 00:00Z, and two speculative dev-on arms whose
  cells were all valid were discarded and re-run: g2-c101fe8c (00:19Z, 70 cells, 349.5 lane-min) and g2-0154ea22
  (01:55Z, 70 cells, 345.4 lane-min), about 695 lane-min in all, roughly 1 h of the generation's critical path at the
  L2-on cap (44 lanes) and ~$8 of fleet. The gate was stricter than any other arm's: the night's own dev-on it replaces,
  every other dev arm and the champion's paired arms cross midnight or run on other dates ungated. Now the pair is
  keyed on the round (`stage/round.py` `Speculation._take`): used whatever dates it spans, the dates recorded in
  `spec.json` `dev_on_days`. No frozen file and no exam key changed, so lineage 4's digest is unchanged. It applies
  to rounds started after the fix (gen 3 on), and lineage 5 inherits it with no pre-registration. Pinning the prompt's
  date to the round's start date would remove the date as a nuisance for every arm, but it is a frozen-file change
  (`floor/realtime.py`, `floor/hook.py`). It is not needed for this fix and is not pre-registered.

- **Speculative dev: early stop when every night will ship (Nov 20, ~06:50Z, overseer).** With Rust nights a seed's
  nights ship: both did in lineage 4 gen 0 and lineage 5 gen 0, and the speculative pairs were discarded (420 cells,
  1,580 lane-min, $8.31 of realtime; 400 cells, 1,718 lane-min, $6.20), as was g2-eb3ca5b2's in lineage 4 gen 2 (36
  cells, $1.06). The pair now stops once every night's latest finished rehearsal already passes that night's own ship
  test (D64 "Early stop", `stage/round.py` `Speculation.check_margins`). It is measurement-neutral, needs no exam key,
  and applies to rounds started after it landed.
  - **Backtest on lineages 4-5 (8 speculating rounds):**
    - No false stop: in all five rounds whose pair a night adopted, the rule never fired.
    - In lineage 5 gen 0 it would have fired at 05:10Z, after 219 of the 400 cells: 181 cells and ~460 lane-min saved, about 45 %.
    - In lineage 4 gen 0 the pair had finished all 431 cells (12:54-13:59Z) before the first rehearsal result (14:22Z), so nothing is saved.
    - g2-eb3ca5b2's 36 cells also ran before its first rehearsal.
  - **The limit:** the waste accrues in the first hour of a night, before any rehearsal has an answer.
  - **Two signals, compared:**
    - A first-pass margin (before the D34 repeats) would fire about 10 min earlier (242 cells saved in lineage 5 gen 0) but predicts shipping worse: per night it fired on 8 nights and 2 did not ship, against 1 of 12 for the post-repeat result.
    - The rule uses the post-repeat result, the night's own ship test.
  - **The other option, rejected:** preemptible speculation, where a real cell kills a started speculative cell. D64 rejected it because the survivors are biased toward short episodes, and it would not save lane time anyway, only move it off the critical path.
  - **What is actually wasted:** idle warm lanes are paid for by the 70-lane floor whether or not they run cells. The real cost of a discarded pair is the dev-on realtime spend ($6-8 per gen 0) and at most one cell's wait for a job that arrives while a speculative cell runs.

- **The second dev pass when both nights keep `library_in` is a replicate, not a duplicate (Nov 20, ~11:45Z, overseer
  question; nothing changed).** Both passes run the same cells, the same seeds and the same library and harness. The
  episodes are still not deterministic (Isaac physics, the camera faults, Jane's L2-on answers). In lineage 4 gen 1,
  where all six nights kept `library_in`, the two passes disagreed on 4.3-5.7 % of the 350 L2-off cells and on
  5.7-11.4 % of the 70 L2-on cells per candidate.
  - **What D27 does with them.** It scores every cell as the mean of the two passes (0, 0.5 or 1) on both arms, to cut
    per-cell variance.
  - **What scoring one pass and reusing it would change:**
    - The candidate's cells become 0/1 while the champion's stay averaged.
    - The regression gate counts cell-nights, so it would count one loss twice.
    - The net-cells first-time gate counts half cells.
  - **Verdict.** Not measurement-neutral, and a scoring change mid-lineage. Kept.
  - **Cost.** About one dev pair per non-shipping candidate (~580 cells, ~1 h of a 70-lane fleet, ~$6-8 of L2-on
    realtime).
