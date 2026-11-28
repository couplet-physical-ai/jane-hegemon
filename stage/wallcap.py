"""Episode wall caps at 480 Hz x 64 (L12 boundary item, diag/l12-set-cost.md 08:50Z Nov 28; exam key
`episode_wall: "480x64"`; jh-l12-boundary-js).

Why: at 480 x 64 an episode's wall time grows ~3-4x (l12-world/cost-6lane.md). Every wall cap the lane path and the
validation batch set was sized for the 240 x 32 world, and the lab batch (learning/eval/batch.py run_one) RE-RUNS an
episode in place when its `timeout` cuts it ("no result (timeout or crash)" counts as infra: a second attempt in the
same dir, then an invalid row with no trace of why). The SET/analogue batches lost episodes exactly so (a fixed 2400 s).

What the key does (absent: every cap, lane script and row exactly as before):
1. every cap is today's cap x SLOWDOWN, rounded up to the minute (the margins the 240 world ran with, scaled by the
   worst measured slowdown):
   - the lane episode cap (stage/lanes.py EPISODE_TIMEOUT_S 3600, the --episode-timeout of every lane batch; the lab
     takes max(it, the task's episode_timeout_s), and every task.json says 2400 or 3600): 3600 x 4.03 -> 14,520 s.
     A task's own episode_timeout_s (a 240-world number) is scaled the same way and the lane takes the larger, so the
     lab's max() never undercuts the derived cap;
   - the lane's stall watchdog (STALL_S 600: an episode log silent this long is wedged): 600 x 4.03 -> 2,460 s;
   - the rehearsal tail cut-off (stage/round.py REHEARSAL_TAIL_S 1200): 1200 x 4.03 -> 4,860 s;
   - the validation batch's episode cap (tasks/validate.py 2400) and batch budget (5400): 9,720 s and 21,780 s;
   - the lane's expected episode rate for the starvation check (EXPECTED_EPISODE_S 300, not a cap): x WALL_RATIO_MAX
     3.59 -> 1,080 s;
2. an episode cut by a wall cap (the episode's `timeout`, or the stall watchdog) is written as a TIMED-OUT result in
   its own dir (tasks/kit/wallbatch.py, box side: valid false, timed_out true, the cap, the wall seconds, the reason),
   so the lab batch returns it instead of re-running it in place, and the runner sees it as an INVALID row with that
   reason (its own retry, if any, runs in a fresh dir; the cut attempt is kept aside, stage/lanes.py _scored).

MEASURED (jh-l12-cost, set-2 g7.8xlarge, 6 lanes busy, nothing else on the GPU; scratch/jh-l12-cost/summary.json and
window.json; re-read by scratch/jh-l12-boundary-js/wallcap_measure.py -> wallcap-measure.json):
- physics ms per 1/240 s tick, all-6-busy window, 480/64 vs 240/32, per scene: T984 86.83/22.02 (3.94) and
  86.43/22.18 (3.90), T994 94.31/25.55 (3.69) and 95.16/25.88 (3.68), T937 94.04/24.34 (3.86) and 95.71/24.20 (3.95),
  T932 99.10/27.68 (3.58) and 99.87/27.86 (3.58), T965 97.82/24.36 (4.02) and 98.58/24.48 (4.03), T953 94.78/23.94
  (3.96) and 94.60/24.16 (3.92); 6 x T984 whole runs 81.50/22.55 (3.61). Worst: 4.03 = SLOWDOWN.
- whole-episode wall, same cell, same load, 480/64 vs 240/32: 3.02-3.59 (worst T965 679.5/189.2 s) = WALL_RATIO_MAX;
  lower than the physics ratio because rendering, planning and Jane's calls do not scale with the rate.
- wall per simulated second at 480/64, 6 lanes: 15.75-24.38 s (worst T953 386.9 s / 15.87 sim-s); 240/32: 4.93-7.88.
  A full-length 480 s horizon (the longest any task.json has) at the worst rate is 11,702 s < 14,520; a 240 s horizon
  (186 of 256 tasks) 5,851 s (2.5x margin for Jane's waits).
- the longest silence between two episode.log lines: 480/64 282.5 s (T965 wiping stroke; 78.4 s at 240/32, x3.60),
  every other scene <= 102.6 s: the 2,460 s watchdog keeps 8.7x (today 600 / 78.4 = 7.7x).
"""
from __future__ import annotations

import math

KEY_VALUES = ("480x64",)
SLOWDOWN = 4.03            # worst measured 480/64 / 240/32 physics ms per tick on a full 6-lane box (T965, all-6-busy)
WALL_RATIO_MAX = 3.59      # worst measured whole-episode wall ratio, same cell and load (T965 679.5 / 189.2 s)
LANE_EPISODE_S_240 = 3600  # stage/lanes.py EPISODE_TIMEOUT_S: today's lane cap (the effective cap of every task)
STALL_S_240 = 600          # stage/lanes.py STALL_S: today's box-side stall watchdog
TAIL_S_240 = 1200          # stage/round.py REHEARSAL_TAIL_S: today's rehearsal tail cut-off
VALIDATE_EPISODE_S_240 = 2400   # tasks/validate.py: today's validation batch episode cap
VALIDATE_BUDGET_S_240 = 5400    # tasks/validate.py batch(): today's batch budget
EXPECTED_EPISODE_S_240 = 300    # stage/lanes.py EXPECTED_EPISODE_S (the starvation check's expected rate, not a cap)
TIMED_OUT = "timed out"         # the reason prefix of a TIMED-OUT row (tasks/kit/wallbatch.py writes it)


def key(exam_or_job: dict) -> str | None:
    """The exam's / job's `episode_wall` ("480x64"), None when absent (lineages 1-11). Any other value fails closed."""
    v = (exam_or_job or {}).get("episode_wall")
    if v is None:
        return None
    if not isinstance(v, str) or v not in KEY_VALUES:
        raise ValueError(f"episode_wall {v!r}: want one of {list(KEY_VALUES)} or absent")
    return v


def scaled(s_240: float) -> int:
    """A 240-world wall cap at 480 x 64: x SLOWDOWN, rounded up to the minute."""
    return int(math.ceil(float(s_240) * SLOWDOWN / 60.0) * 60)


def episode_cap_s(specs: list[dict] | None = None, base_s: float = LANE_EPISODE_S_240) -> int:
    """The episode wall cap of a lane (or batch) at 480 x 64: the larger of today's cap and every spec's own
    episode_timeout_s (a kit task's, 240-world), scaled. The lab batch takes max(this, the task's own unscaled cap), so
    the derived cap is never undercut."""
    caps = [float(base_s)] + [float(s["episode_timeout_s"]) for s in specs or []
                              if isinstance(s.get("episode_timeout_s"), (int, float)) and not isinstance(s.get("episode_timeout_s"), bool)]
    return scaled(max(caps))


STALL_S = scaled(STALL_S_240)                       # 2460
TAIL_S = scaled(TAIL_S_240)                         # 4860
VALIDATE_EPISODE_S = scaled(VALIDATE_EPISODE_S_240)  # 9720
VALIDATE_BUDGET_S = scaled(VALIDATE_BUDGET_S_240)    # 21780
EXPECTED_EPISODE_S = int(math.ceil(EXPECTED_EPISODE_S_240 * WALL_RATIO_MAX / 60.0) * 60)   # 1080


def job_keys(exam: dict) -> dict:
    """stage/round.py exam_job_keys: {"episode_wall": "480x64"} with the key, else {} (the job unchanged)."""
    k = key(exam)
    return {"episode_wall": k} if k else {}


def lane_keys(job: dict, specs: list[dict]) -> dict:
    """stage/lanes.py: the lane fields under the job key (the lane's episode cap from its own specs, the stall watchdog,
    the expected rate, and `wall_cap` = the box-side TIMED-OUT marking); {} without it (the lane exactly as before)."""
    if not key(job):
        return {}
    return {"episode_timeout": episode_cap_s(specs), "stall_s": STALL_S, "expected_per_h": 3600.0 / EXPECTED_EPISODE_S,
            "wall_cap": key(job)}
