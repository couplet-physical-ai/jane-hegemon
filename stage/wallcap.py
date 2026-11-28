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
   its own dir (tasks/kit/wallbatch.py, box side: timed_out true, the cap, the wall seconds, the cause, the accounting),
   so the lab batch returns it instead of re-running it in place;
3. the TIMED-OUT result is split by the EPISODE'S OWN time accounting (overseer ruling Nov 28 ~11:45Z, section
   "TIMED-OUT split" below): POLICY-caused = a scored failure (valid true, success false, failure_mode
   "timed_out_policy", never retried); APPARATUS-caused = INVALID "timed out (apparatus): ...", retried in a fresh
   dir (the cut attempt kept aside under _attempts/, stage/lanes.py _scored); UNATTRIBUTED = INVALID "timed out
   (unattributed; treated as apparatus): ...", retried, flagged (timed_out_cause "unattributed"), counted per arm in
   the generation report (stage/round.py episode_counts -> pack/invalidgate.ts).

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

TIMED-OUT split (jh-l12-timeout-split; the box-side code is tasks/kit/wallbatch.py accounting/classify/mark, which
carries the same constants, pinned by stage/tests/test_wallcap.py):
- WHAT A CUT EPISODE DIR HOLDS (read on lineage 11 lane dirs and the 480 cost runs, read-only): episode.log (wall-clock
  stamps; "[t=<sim s>]" on the lab's lines; planner "plan" lines carry plan_ms; one "environment + planners ready in X
  s" line), spec.json, sandbox.json, the server's own log server_<port>.log (box side only: the pull drops it), and NO
  result.json. trace.json, jev_calls.jsonl and jev_events.json are written only when the policy ends
  (learning/vla/jev/supervisor.py after_policy -> _save), so a hooked episode cut DURING its policy has no call log.
  The lab logs NO server step time per episode (the cost runs' ms-per-tick came from their own timing wrapper,
  scratch/jh-l12-cost/stage/l12serve.py L12_TIMING, not from the lab), so the apparatus side is measured as
  wall - policy, as below.
- policy_s = every call log's (*calls*.jsonl) BLOCKING latency (the L1 library inline, Jev decide / accept / hold, Jane
  realtime l2j: the robot waits each; an async Jev monitor row, kind monitor not from the library, is not counted: the
  sim steps on meanwhile; an injected outage / 429 made no real call: 0; `latency_ms_wall` when a drawn latency
  replaced the measured one) + the planner's plan_ms + the planners-ready line. NOT counted: unlogged policy compute
  (perception, the executor's own work): an undercount, biased toward apparatus, which the ruling prefers.
- sim_reached_s = the last "[t=...]" sim time in episode.log; apparatus_s = wall_s - policy_s.
- allowance_s = SETUP_S + sim_reached_s x R_APP.
  R_APP = 30.37 = 24.293 x 1.25: the worst apparatus wall s per sim s of the 24 runs of the four FULL 6-lane 480/64
  batches (B1, B3, B5, B9; set-2 g7.8xlarge, lab 0c3f528): T953-nominal-hard-s940120 (B3) wall 386.9 s - policy 1.374
  s (plan_ms + planners-ready; the cost runs ran the scripted policy with no hook, no call log) = 385.5 s over 15.87 sim
  s = 24.293; the other 23 runs 15.59-24.19. x 1.25 = the cost gate's 25 % margin rule.
  SETUP_S = 85 = ceil(67.5 x 1.25): the worst wall from an episode's start (its EPISODE line's clock time minus its
  wall_s) to its first sim-stamped log line, over the 24 runs (max 20.5 s) and all 4,968 lineage 11 lane episodes of
  round g2 dev-on*/dev-off* (hooked: library + hook load; max 67.5 s, P4a-v1_different_ball-hard-s967140 dev-off,
  p50 11.0 s). That wall includes the short pre-policy settle (t0 ~0.5-1.7 sim s), also inside sim_reached_s x R_APP:
  a small over-allowance, stated.
  Derived by scratch/jh-l12-timeout-split/derive_r.py -> derive_r.json (read-only; never fit to an outcome).
- POLICY iff complete (sim time logged, and the call logs the policy kind should leave are present: a scripted
  episode with a hook leaves jev_calls.jsonl, one without none; any other policy kind is not known: never complete)
  and apparatus_s <= allowance_s (the sim side ran at its measured worst rate or better, so the overrun is the
  policy's); APPARATUS iff complete and apparatus_s > allowance_s; else UNATTRIBUTED.
- A stall-watchdog cut (episode log silent): apparatus, unless a call log shows a policy call in flight (a row marked
  `in_flight: true`; no writer emits one today), then the policy's, naming the call; the last episode.log line is
  recorded either way. A row without a latency (the library's own hold / accept / default-decide bookkeeping) is no
  call in flight and counts 0 s.
- CONSEQUENCE TODAY (stated plainly): every lane cell is hooked (floor.hook), and its call log appears only when the
  policy ends, so a cut DURING the policy is UNATTRIBUTED (retried, flagged) and only a cut after the policy ended
  (the referee's tail) can be split; no lab record shows a call in flight. A POLICY split of a hooked cell needs a
  call log appended as each call returns (and a row when one starts): a hook/lab change, not made here. -> Made by
  the live policy clock below (jh-l12-policy-clock).

Live policy clock (jh-l12-policy-clock, Nov 28; only under the key):
- spec_keys (stage/round.py exam_hooks, last): every cell with a floor block gets the extra hook CLOCK_HOOK
  (floor/policyclock.py) after its own hooks; every cell gets `wall_rate` {r_app, rate} (below). Without the key the
  specs are the same list, byte for byte. conformance.expected adds CLOCK_HOOK to hooks_allowed under the key.
- floor/policyclock.py swaps the call list of the episode's supervisor (any hook holding a list `calls`) for a list
  whose append also writes the record to CLOCK_FILE in the episode dir AT ONCE: {t_wall (monotonic s since the hook
  was made), t_sim, kind, src, latency_ms}, flushed per line; a heartbeat line every HEARTBEAT_S of wall from a daemon
  thread; start (t_epoch) / policy_start / policy_end lines. The planner's plan_ms stays in episode.log (written live).
- tasks/kit/wallbatch.py accounting reads CLOCK_FILE FIRST: complete when it exists and its last heartbeat is within
  CLOCK_FRESH_S of wall before the cut (placed on the clock by the start line's t_epoch); policy_s = plan_ms +
  planners-ready (episode.log) + the clock's blocking calls (the same classes as above); sim_reached_s = the larger of
  episode.log's last [t=] and the clock's last t_sim. A stale clock (or none) falls back to the end-of-policy call logs
  as before; anything not complete stays UNATTRIBUTED (apparatus, retried, flagged).
- Per-scene apparatus rate: RATES_FILE (stage/wallcap_rates.json) keyed by task (or task/variant), each row the worst
  measured apparatus wall s per sim s of that scene x MARGIN (stage/wallrates.py derives and merges it from finished
  full-box 480/64 episode dirs; the L12 re-baselines fill it). rate_for(spec): the scene's row, else the global worst
  (R_APP, or a slower table row) with the classification marked "rate: global". The rate rides in the spec (`wall_rate`) because the box bundle has no
  stage/. The table is set before a lineage; changing it mid-lineage changes how cuts are scored (an exam change).
"""
from __future__ import annotations

import json
import math
import os
from pathlib import Path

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
# the TIMED-OUT split (see "TIMED-OUT split" above; tasks/kit/wallbatch.py carries the same values)
R_APP = 30.37   # apparatus wall s per sim s: worst full-6-lane 480/64 run (T953 B3, 24.293) x 1.25 (the GLOBAL rate)
SETUP_S = 85    # boot/setup allowance: worst start-to-first-sim-line wall (L11 lane P4a, 67.5 s) x 1.25, rounded up
CAUSES = ("policy", "apparatus", "unattributed")
CAUSE_PREFIX = {"policy": f"{TIMED_OUT} (policy)", "apparatus": f"{TIMED_OUT} (apparatus)",
                "unattributed": f"{TIMED_OUT} (unattributed; treated as apparatus)"}


def cause_of(res_or_row: dict | None) -> str | None:
    """The TIMED-OUT cause of a result / lane row ("policy", "apparatus", "unattributed"), None when it was not cut.
    A cut marked before the split (reason "timed out: ...", no cause) is apparatus (da4dadf5's rule)."""
    r = res_or_row or {}
    c = r.get("timed_out_cause")
    if c in CAUSES:
        return c
    if r.get("timed_out") or str(r.get("invalid_reason") or "").startswith(TIMED_OUT + ":"):
        return "apparatus"
    return None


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


# ------------------------------------------------------------ live policy clock + per-scene rate (jh-l12-policy-clock)
CLOCK_HOOK = "floor.policyclock:make_hook"
CLOCK_FILE = "policy_clock.jsonl"   # = floor/policyclock.py CLOCK_FILE = tasks/kit/wallbatch.py CLOCK_FILE
HEARTBEAT_S = 30.0                  # = floor/policyclock.py HEARTBEAT_S
CLOCK_FRESH_S = 60.0                # = tasks/kit/wallbatch.py CLOCK_FRESH_S: a heartbeat this recent before the cut
MARGIN = 1.25                       # the cost gate's 25 % margin rule (R_APP's, and every table row's)
RATES_FILE = Path(__file__).with_name("wallcap_rates.json")


def load_rates(path: str | os.PathLike | None = None) -> dict:
    """{scene key: row} of RATES_FILE (every row has `r_app` > 0); {} when the file has no rows."""
    p = Path(path) if path else RATES_FILE
    try:
        doc = json.loads(p.read_text())
    except FileNotFoundError:
        return {}
    rows = doc.get("rates") if isinstance(doc, dict) else None
    if not isinstance(rows, dict):
        raise ValueError(f"{p}: want {{\"rates\": {{scene: {{\"r_app\": ...}}}}}}")
    for k, r in rows.items():
        v = (r or {}).get("r_app") if isinstance(r, dict) else None
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not v > 0:
            raise ValueError(f"{p}: rates[{k!r}].r_app {v!r}: want a number > 0")
    return rows


def scene_keys(spec: dict) -> list[str]:
    """The rate table keys a cell is looked up under, most specific first: "<task>/<variant>", "<task>". The variant is
    the scenario's second part ("P4a/v1:pose_far/hard" -> "pose_far", "T914/nominal/hard" -> "nominal")."""
    task = str(spec.get("task") or "")
    if not task:
        return []
    sc = str((spec.get("floor") or {}).get("scenario") or (spec.get("jh") or {}).get("scenario") or "")
    parts = sc.split("/")
    var = parts[1].split(":")[-1] if len(parts) > 1 and parts[0] == task else ""
    return ([f"{task}/{var}"] if var else []) + [task]


def global_rate(rates: dict) -> float:
    """The global worst rate: R_APP, or a table row's when a re-baseline measured a slower scene."""
    return max([R_APP] + [float(r["r_app"]) for r in rates.values()])


def rate_for(spec: dict, rates: dict | None = None) -> dict:
    """{"r_app": apparatus wall s per sim s, "rate": "scene <key>" | "global"} of one cell."""
    rows = load_rates() if rates is None else rates
    for k in scene_keys(spec):
        if k in rows:
            return {"r_app": float(rows[k]["r_app"]), "rate": f"scene {k}"}
    return {"r_app": global_rate(rows), "rate": "global"}


def spec_keys(exam: dict, specs: list[dict]) -> list[dict]:
    """stage/round.py exam_hooks, last: under the key every cell gets `wall_rate` and every floor cell the clock hook;
    without it the same list (byte-identical specs)."""
    if not key(exam):
        return specs
    rows = load_rates()
    out = []
    for s in specs:
        s = {**s, "wall_rate": rate_for(s, rows)}
        hooks = list(s.get("hooks") or [])
        if "floor" in s and CLOCK_HOOK not in hooks:
            s["hooks"] = hooks + [CLOCK_HOOK]
        out.append(s)
    return out
