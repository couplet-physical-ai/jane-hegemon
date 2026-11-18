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
