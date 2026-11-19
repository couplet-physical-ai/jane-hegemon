# Isaac lanes per g7.8xlarge: 6 vs 8 (Nov 19)

**Answer.** Eight lanes are measurement-neutral on train cells: every pre-registered criterion passes. But they add
only **+4 %** throughput: the GPU is ~90 % busy at 6 lanes, so per-cell lane time rises 27 %. They also cut GPU
memory headroom from 7.6 to 1.9 GB, which skill candidates (VLA/VLM) would need. **Lineage 4 stays at 6 lanes per
box** (D64).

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

## Results (Nov 19, 00:16–03:46Z)

**Verdict: PASS on every pre-registered criterion, but 8 lanes buy only +4 % throughput. Lineage 4 stays at 6 lanes
per g7.8xlarge** (overseer ruling, recorded in [D64](../decisions/index.md)).

All four runs scored all 82 cells valid, with no retry, no physics blow-up and no lane lost.

| criterion | result | pass |
|---|---|---|
| 1. agreement | noise floor F = agree(A6, B6) = 0.890 (n = 82), so Isaac is not deterministic per seed; threshold F − max(0.05, 1.645·√(F(1−F)/n)) = 0.834; **agree8 = 0.909** (A8–A6 0.927, B8–B6 0.866, A8–B6 0.890, B8–A6 0.951) | yes |
| 2. no direction | same-box discordants: "6 succeeds, 8 fails" 8, "8 succeeds, 6 fails" 9; exact sign test p = 1.0 | yes |
| 3. episode time | median `wall_s` 362 s at 8 vs 323 s at 6: **ratio 1.12** | yes |
| 4. L1 latency | 95th percentile of the cells' `l1_ms_p95` at 8 lanes: **17 ms** (14 ms at 6) | yes |
| 5. lane failures at 8 | **0** | yes |

**Reported, not criteria:**

| | A6 | B6 | A8 | B8 |
|---|---|---|---|---|
| success (of 82) | 74 | 71 | 74 | 72 |
| median episode `wall_s` | 323 | 323 | 366 | 361 |
| median lane time per cell (`lane_s`) | 345 | 335 | 429 | 434 |
| median server start and pull per cell | 11 s | 10 s | 39 s | 44 s |
| steady cells per box-hour (8th to 74th cell) | 49.9 | 53.1 | 54.4 | 52.8 |
| first start → last cell (min) | 102.5 | 92.5 | 91.5 | 95.9 |
| GPU memory peak / median (MB of 32,623) | 24,785 / 23,297 | 25,041 / 24,028 | 29,100 / 28,077 | 30,680 / 27,133 |
| GPU utilization (median) | 87 % | 91 % | 92 % | 89 % |
| load (1-min, median, 32 vCPU) | 13.8 | 13.9 | 17.5 | 16.5 |

- **Throughput.** 8 lanes give **+4 %** cells per box-hour (mean 53.6 vs 51.5), not +33 %. Lane time per cell rises
  27 %: episodes take 12 % longer, and server start goes from ~11 s to ~42 s. The GPU already runs at ~90 % with 6
  lanes, so the box is GPU-bound and two more lanes mostly queue for it. The 82-cell job took 93.7 vs 97.5 min.
- **GPU memory.** Headroom shrinks from 7.6 GB (6 lanes) to 1.9 GB (8 lanes). A lane's Isaac server peaks at ~4.0 GB.
- **Not measured.** Candidates with a learned skill (VLA [D59], VLM [D61]) load their models on the lane's GPU. At 8
  lanes that memory is not there, and an out-of-memory would hit only those candidates' cells: a measurement
  confound. Re-measure with a skill candidate's cells before 8 lanes are ever used.
- **Apparatus finding** (the deviation above). `P4a-v2_hand_block_path-hard` at seeds 940680–940681 runs ~11× slower
  than real time after a NaN in the planner's Cartesian step (`planner.cartesian: cannot convert float NaN to
  integer`). It happens at 6 and at 8 lanes, and holds a lane for up to the episode timeout (1 h each). Lineage 4's
  train shifts and nights will hit it too.
  Root cause and fix: [hand_block_path NaN](2026-11-19-hand-exit-blowup.md) (the chaos hand's exit teleport;
  lab `cce64b7` for lineage 4).
- Per condition, 14 of 82 cells were not unanimous across the four runs, at most 2 per condition. They were mostly
  the hard profile of nudge_ball, pose_far and obstacle_mid_reach, and hand_block_path reg: the same cells the
  lineage-2 noise floor names.

**Data.** `/data/jane-hegemon/speed2/`:
- `results.json` (`score.py`, the criteria exactly as registered) and `throughput.json`;
- `run/<job>/rows.json` (rows) and `run/events.jsonl`;
- `gpu-samples.jsonl` (the 20 s sampler);
- `run.py`, the driver.

Two g7.8xlarge spot boxes (us-east-1d, us-east-2a), campaign `jh-speed2`: 3.9 h and 4.1 h, about $11.7 (fleet
estimate, compute and root EBS). Both terminated 04:02Z.

[D59]: ../decisions/index.md
[D61]: ../decisions/index.md
