# Isaac lanes per g7.8xlarge: 6 vs 8 (Nov 19)

**Question** (overseer, worker speed-l4b, Feads robot-l07). A g7.8xlarge runs 6 Isaac lanes today (`fleet/config.py`
`LANE_CAP`, and `lane_gpu_mb` 5,000 MiB against 32 GB of GPU memory). D18's rule of one lane per 4 free vCPU allows 8
on its 32 vCPU. Eight lanes would give +33 % Isaac throughput per box, and dev is lane-bound
([generation timing](2026-11-19-generation-timing.md#lineage-4-what-shipped-d63-and-the-25-h-budget)). That is neutral
only if episode outcomes, episode time and L1 latency do not change with the load. Does 8 lanes per box pass?

## Pre-registration (committed before any episode of this measurement ran)

**Cells.** The 84 train cells of the lineage-4 exam (`pack/exams/lineage-4.json`): P4a, 21 conditions x 2 profiles x
train reps 0..1, at the exam's train seeds (940100 + 20 x cell index + rep). Train only: no dev, guard or held-out seed
is run. Compiled exactly as a night's rehearsal arm: `stage.exam.compile_cells` (split train, phase rehearse, L2 off)
and `stage.round.exam_hooks` with the lineage-4 exam, so every cell carries the lab dressing `p4a-6bdcf7b1` and the
VLA recording hook (`floor.vla`), as lineage 4 runs its train cells. Library: the current champion's, lineage 3's seed
library `base-r1` (`ca293f89`); harness: lineage 3's seed harness. All 84 cells on Isaac (no routing: the question is
about Isaac lanes). No tail cutoff, `max_attempts` 2, the exam's `blowup: invalid` (D30).

**Design.** Two g7.8xlarge spot boxes of campaign `jh-speed2` (one in us-east-1, one in us-east-2), crossover:

| box | run 1 | run 2 |
|---|---|---|
| A (`jh-jh-speed2-1`) | 6 lanes | 8 lanes |
| B (`jh-jh-speed2-2`) | 8 lanes | 6 lanes |

Each run is one lane job held to one box with the box's `lanes_fit` forced to N (`/data/jane-hegemon/speed2/run.py`).
Both boxes run at the same time; nothing else runs on them. A sampler records GPU memory used, GPU utilization, load and
free RAM on each box every 20 s.

**Definitions.**
- A cell's outcome is its referee `success`. Two runs are compared on the cells valid in both.
- `agree(X, Y)` = the share of those cells with the same outcome.
- The noise floor `F = agree(A6, B6)`: two 6-lane runs of the same cells.
- `agree8` = the mean of the four 8-vs-6 agreements: A8-A6, B8-B6, A8-B6, B8-A6.
- Episode time = the row's `wall_s` (the episode, without the server boot), valid rows.
- L1 latency = the row's `l1_ms_p95` (the episode's L1 decide/checker p95).
- A lane failure = a lost lane, a retried cell (attempt 2), an invalid row for any reason other than a D30 physics
  blow-up, a CUDA or host out-of-memory in an episode or server log, or an Isaac server that failed to start.

**Pass criteria.** 8 lanes pass only when all of these hold:

1. **Outcome agreement.** If `F >= 0.95` (Isaac repeats itself per seed): `agree8 >= 0.95`. Otherwise (Isaac is not
   deterministic per seed; lineage 2 measured 0.88-0.91 between two runs of the same library,
   [rehearsal noise floor](2026-11-17-rehearsal-noise-floor.md)): `agree8 >= F - max(0.05, 1.645 x sqrt(F(1-F)/n))`,
   n = the cells valid in both 6-lane runs.
2. **No direction.** On the same-box pairs (A8-A6 and B8-B6 pooled), the discordant cells split evenly: a two-sided
   exact sign test of "6 succeeds, 8 fails" against "8 succeeds, 6 fails" has p >= 0.05.
3. **Episode time.** The median episode time at 8 lanes over the median at 6 lanes (each pooled over both boxes)
   `<= 1.15`.
4. **L1 latency.** The 95th percentile over the 8-lane cells of `l1_ms_p95` `<= 50 ms`.
5. **Zero lane failures** at 8 lanes.

Reported, not criteria: GPU memory used (peak and median) and headroom against the GPU's total, GPU utilization,
load, per-box results, success rates, physics blow-ups, the 8-vs-8 agreement, and Isaac cells per box-hour at each
setting.

**If it passes:** a lineage-4+ switch for Isaac lanes per g7.8xlarge (8), with the warm pool and capacity plan updated,
a decision note and tests. **If it fails:** recorded here; lineage 4 keeps 6.

## Deviation (recorded Nov 19 02:20Z, before run 2 started; no run-2 episode had run)

In run 1, both boxes (A at 6 lanes, B at 8) were stuck on the same lane: `P4a-v2_hand_block_path-hard-s940680`, then
`-s940681` queued behind it on the same lane. On A the episode reached sim time 104 s after ~19 min of wall time (~11×
slower than real time), with a NaN planner error (`planner.cartesian: cannot convert float NaN to integer`) before it.
Under the lane's limits (`--episode-timeout` 3600 s, lane timeout 9,600 s) the pair could hold its lane until ~04:00Z
in both runs, and again in run 2, which would push past the boxes' shutoff and this worker's budget.

So:
- both cells are dropped from all four runs, the same way at 6 and at 8 lanes: run 1's two lanes are stopped by their
  recorded pids, and run 2 runs the other 82 cells;
- the comparison is on those 82 cells;
- the two cells are reported as an apparatus finding (a lineage-4 train cell that runs ~11× slower than real time in
  both settings), not as a lane failure at either setting;
- every criterion and definition above is unchanged.

## Results

(pending)
