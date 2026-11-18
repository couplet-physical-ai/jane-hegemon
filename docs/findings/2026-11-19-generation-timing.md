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
