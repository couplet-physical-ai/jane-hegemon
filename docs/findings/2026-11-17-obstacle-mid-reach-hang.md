# Finding: P4a `v1:obstacle_mid_reach` episodes freeze at ~29.5 s after "resume: park right"

**Owner of the fix:** physical-ai-lab (`robots/lab_autonomy/resume.py` / the Isaac eval server), lab tree `cb81121`.
**Seen by:** jane-hegemon lineage 1, gen 0 (Nov 17, 2026). **Status:** open; jane-hegemon works around it (below).

## What happens

The episode stops making progress partway through a shift and never finishes: the episode log goes silent, the sim
clock stops at t ≈ 29.5 s, the episode client sits at ~14 % CPU and the Isaac eval server (`serve_eval.py`) at ~180 %
CPU. Nothing else is logged until the batch's per-episode wall cap (60 min) kills it, after which `learning.eval.batch`
scores the cell `no result (timeout or crash)` (infra). Both freezes followed the same sequence:

```
vla.jev withheld branch would fire: T1.retry_after_pick_fail (no collision-free grasp with both fingers clear of the fixture walls)
lab_autonomy.transfer [t=28.4] linear {'label': 'resume: back right out', 'side': 'right', 'waypoints': 14, ...}
lab_autonomy.transfer [t=29.5] plan   {'label': 'resume: park right', 'side': 'right', 'waypoints': 2, 'duration': 1.36-1.62, 'plan_ms': 111-153, 'capacity_ok': True, ...}
<silence>
```

The park plan itself succeeds (`plan_ms` ~110-150, `capacity_ok`); the hang is in executing it (or right after), so
`resume.park()` (`resume.py:798`, `plan_and_go(... timeout=10.0)`) never returns. The planning timeout does not cover
execution.

## Repro seeds (lab `cb81121`, task P4a, scripted policy + the jane-hegemon floor hook, L1 library = Jane r2)

| # | when (UTC) | cell | phase | box | log silent when killed |
|---|---|---|---|---|---|
| 1 | Nov 17 04:05 | `P4a/v1:obstacle_mid_reach/reg`, seed **940101** | rehearsal (L2 off) | jh-l1-2 (g7.8xlarge) | 30 min |
| 2 | Nov 17 05:25 | `P4a/v1:obstacle_mid_reach/reg`, seed **960000** | dev, L2 on | jh-l1-3 (g7.8xlarge) | 16 min |

Not deterministic: the retry of #1 on the same box ran to the end (`dropped_on_bench`, 414 s). Specs (complete
`spec.json`, the retry's logs) are in `/data/jane-hegemon/findings/obstacle-mid-reach-hang/` on devbox-farce. To
reproduce without the jane-hegemon stack, run the same scenario through `learning.eval.batch` with
`chaos=obstacle_mid_reach`, seeds 940101 and 960000, several times each, and watch for an episode log that stops after
`resume: park right`.

Other `obstacle_mid_reach` shifts in the same lineage ran 15-30 min (one valid hard shift: 1643 s), far longer than
the ~4 min median; the resume path around the obstacle is where they spend it.

## jane-hegemon side (not a fix)

- Lane stall watchdog (`stage/lanes.py`, c6b78a4 + exact-PID follow-up): an episode whose log is silent 10 min is
  stopped (exact PID from the batch's own process tree); the batch re-attempts, then scores it invalid (infra).
- A hang is therefore an invalid cell, not a failure, which is the batch's existing rule for `no result`. If the hang
  turns out to be caused by the L1 library (a reflex that never returns) rather than the server, it should be scored
  as the robot freezing (a failure); that needs the lab fix to tell the two apart.
