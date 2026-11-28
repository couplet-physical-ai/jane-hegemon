"""The lane's batch under the exam key `episode_wall` (L12 boundary; stage/wallcap.py): the lane's own batch module
unchanged, except that an episode cut by a wall cap is written as a TIMED-OUT result in its own dir instead of being
re-run in place.

    python -m tasks.kit.wallbatch --inner <batch module> --plan plan.json --out DIR --lanes 1 --port0 8790 --episode-timeout S

Why: learning.eval.batch run_one runs each episode as `timeout <cap> python -m <episode module> --spec <dir>/spec.json`;
when the cap cuts it there is no result.json, the batch records "no result (timeout or crash)" as infra and runs the
episode AGAIN in the same dir (and a resumed batch once more), and the final row says nothing of the cap. Here every
subprocess.run of the batch process is wrapped: an episode run that `timeout` ended (exit 124, or the run's own
TimeoutExpired, or 137 at or past the cap) or that the lane's stall watchdog killed (its STALLS line names the spec)
leaves a result.json {timed_out: true, timed_out_cause, wall_cap_s, wall_s, the accounting; INVALID with reason
"timed out (apparatus): ..." / "timed out (unattributed; treated as apparatus): ...", or a scored failure when the
policy ran out of time (below)}. The lab batch then returns that row as final (not infra), a resumed batch counts it
finished, and stage/lanes.py sees the row (an INVALID one is retried in a fresh dir; a policy-caused one is final). Nothing else changes: every other subprocess call, every
episode that wrote its own result, and the inner module are untouched. Stdlib only.

The cut is split by the EPISODE'S OWN time accounting (overseer ruling Nov 28 ~11:45Z; rule, numbers and sources in
stage/wallcap.py, the constants below are the same values, a test pins them):
- policy_s = the policy's own wall time from the episode dir: the live policy clock first (policy_clock.jsonl,
  floor/policyclock.py, written as each call is recorded; used when its last heartbeat is within CLOCK_FRESH_S of the
  cut), else every end-of-policy call log (*calls*.jsonl): each BLOCKING call's latency (an async monitor row, kind
  monitor not answered by the library inline, is not blocking: the sim stepped on meanwhile) + the planner's plan_ms (episode.log) + the "planners ready in X s" setup line. Unlogged policy
  compute (perception, the executor's own work, a drawn latency that replaced a longer real call) is NOT counted: an
  undercount, biased toward apparatus, which the ruling prefers when unsure;
- sim_reached_s = the last sim time episode.log logged ("[t=...]"), or the used clock's last t_sim when larger;
  apparatus_s = wall_s - policy_s;
- allowance_s = SETUP_S + sim_reached_s x the cell's rate (the spec's `wall_rate`: its scene's row of
  stage/wallcap_rates.json; without one the global R_APP, the worst measured apparatus wall s per sim s at 480 x 64 on
  a full 6-lane box x 1.25, and the classification says "rate: global");
- POLICY iff the accounting is complete (sim time logged, and the call logs the policy kind should leave are there)
  and apparatus_s <= allowance_s: a SCORED FAILURE (valid true, success false, failure_mode "timed_out_policy"), never
  retried; APPARATUS iff complete and apparatus_s > allowance_s: INVALID "timed out (apparatus): ..." (retried in a
  fresh dir); else UNATTRIBUTED: INVALID "timed out (unattributed; treated as apparatus): ..." (retried, flagged);
- a stall-watchdog cut: apparatus, unless a call log shows a policy call in flight (a row marked in_flight true; no
  writer emits one today), then the policy's, naming the call; the last episode.log line is recorded either way.
"""
from __future__ import annotations

import importlib
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

INNER = ("learning.eval.batch", "tasks.kit.batch", "veil.dressing.batch", "veil.lighting.batch")
EPISODE_MODULES = ("learning.eval.episode", "tasks.kit.episode")
TIMED_OUT = "timed out"      # = stage/wallcap.py TIMED_OUT
R_APP = 30.37                # = stage/wallcap.py R_APP (apparatus wall s per sim s, worst full-6-lane 480/64 run x 1.25)
SETUP_S = 85                 # = stage/wallcap.py SETUP_S (boot/setup allowance, worst measured x 1.25)
CAUSE_PREFIX = {"policy": f"{TIMED_OUT} (policy)", "apparatus": f"{TIMED_OUT} (apparatus)",
                "unattributed": f"{TIMED_OUT} (unattributed; treated as apparatus)"}   # = stage/wallcap.py CAUSE_PREFIX
CALL_LOGS_HOOKED = ("jev_calls.jsonl",)   # what a hooked scripted episode leaves (learning/vla/jev/supervisor.py _save)
CLOCK_FILE = "policy_clock.jsonl"        # = stage/wallcap.py CLOCK_FILE: the live policy clock (floor/policyclock.py)
CLOCK_FRESH_S = 60.0                     # = stage/wallcap.py CLOCK_FRESH_S: a heartbeat this recent before the cut
_SIMT = re.compile(r"\[t=(-?\d+(?:\.\d+)?)\]")
_PLAN = re.compile(r"'plan_ms': (\d+(?:\.\d+)?)")
_READY = re.compile(r"planners ready in (\d+(?:\.\d+)?) s")


def episode_spec(argv) -> tuple[Path, int] | None:
    """(the spec path, the cap in s) of an episode run `timeout <cap> <python> -m <episode module> ... --spec <path>`,
    else None (any other command passes through untouched)."""
    if not isinstance(argv, (list, tuple)) or len(argv) < 6 or str(argv[0]) != "timeout":
        return None
    a = [str(x) for x in argv]
    if "-m" not in a or "--spec" not in a:
        return None
    i, j = a.index("-m"), a.index("--spec")
    if i + 1 >= len(a) or a[i + 1] not in EPISODE_MODULES or j + 1 >= len(a):
        return None
    try:
        cap = int(float(a[1]))
    except ValueError:
        return None
    return Path(a[j + 1]), cap


def _stalled(spec: Path) -> str | None:
    """The lane's stall watchdog line for this episode (lane.sh writes "$L/STALLS": '... killing episode pid N
    (<spec>)'), searched in the spec's parent dirs; None when it was not the watchdog."""
    for d in spec.parents:
        f = d / "STALLS"
        if f.is_file():
            try:
                lines = [ln for ln in f.read_text(errors="replace").splitlines() if f"({spec})" in ln]
            except OSError:
                return None
            return lines[-1][:300] if lines else None
    return None


def _read(p: Path) -> str:
    try:
        return p.read_text(errors="replace")
    except OSError:
        return ""


def expected_call_logs(spec: dict) -> list[str] | None:
    """The call logs the episode's policy kind leaves: a scripted episode with a hook (floor.hook / crystal / jev: a Jev
    supervisor) leaves jev_calls.jsonl, one without a hook none; None for any other policy kind (not known here, so the
    accounting can never be complete)."""
    if spec.get("policy") != "scripted":
        return None
    return list(CALL_LOGS_HOOKED) if spec.get("hooks") else []


def _call_wall_s(r: dict) -> tuple[float, str]:
    """(the wall seconds a call row blocked the episode, its class): blocking / async (not counted) / injected (no
    real call: an injected outage or 429 skips it) / unmeasured (no latency: the library's own bookkeeping rows, e.g.
    an L1 hold, accept or default decide) / failed (ok false or an error: not counted, see below) / in_flight (a row marked `in_flight: true`, i.e. a call log written as each
    call starts; no writer does that today)."""
    if r.get("in_flight") is True:
        return 0.0, "in_flight"
    if r.get("kind") == "monitor" and r.get("src") != "l1":
        return 0.0, "async"        # the async Jev monitor (AsyncJev): the sim steps on while it runs
    if r.get("injected") in ("outage", "r429"):
        return 0.0, "injected"
    if r.get("ok") is False or r.get("error"):
        # a FAILED call (Hegemon Nov 28): an outage, a 429, a transport timeout - real or injected, which the lab's
        # records cannot tell apart today (they drop `injected` and `latency_ms_wall`) - is not the policy's own
        # compute; its wall time is left on the apparatus side (the ruling: when unsure, apparatus). A parse failure
        # of a model answer also lands here: an undercount of policy time, the same direction.
        return 0.0, "failed"
    v = r.get("latency_ms_wall", r.get("latency_ms"))
    if v is None:
        return 0.0, "unmeasured"
    try:
        return max(0.0, float(v)) / 1000.0, "blocking"
    except (TypeError, ValueError):
        return 0.0, "unreadable"


def read_clock(d: Path, now: float) -> dict | None:
    """The live policy clock (CLOCK_FILE, floor/policyclock.py) of an episode dir at the cut (`now`: epoch s), None
    when there is none: {fresh, heartbeat_age_s, rows (the call lines), t_sim (the largest), why}. Fresh = its last
    heartbeat is within CLOCK_FRESH_S of wall before the cut (the start line's t_epoch places the cut on the clock).
    A torn last line (the cut came mid-write) is skipped."""
    p = d / CLOCK_FILE
    if not p.is_file():
        return None
    start = hb = None
    rows, tsim, bad = [], None, 0
    for ln in _read(p).splitlines():
        try:
            r = json.loads(ln)
        except ValueError:
            bad += 1
            continue
        if not isinstance(r, dict):
            continue
        k = r.get("kind")
        if k == "start":
            start = start or r
        elif k == "heartbeat":
            hb = r
        elif k not in ("policy_start", "policy_end"):
            rows.append(r)
        t = r.get("t_sim")
        if isinstance(t, (int, float)) and not isinstance(t, bool):
            tsim = t if tsim is None else max(tsim, t)
    e0 = (start or {}).get("t_epoch")
    t_cut = float(now) - float(e0) if isinstance(e0, (int, float)) and not isinstance(e0, bool) else None
    hb_t = (hb or {}).get("t_wall")
    age = round(t_cut - float(hb_t), 1) if t_cut is not None and isinstance(hb_t, (int, float)) else None
    fresh = age is not None and age <= CLOCK_FRESH_S
    why = (f"{CLOCK_FILE}: last heartbeat {age} s before the cut" if age is not None else
           f"{CLOCK_FILE}: no start line" if t_cut is None else f"{CLOCK_FILE}: no heartbeat")
    return {"fresh": fresh, "heartbeat_age_s": age, "rows": rows, "t_sim": tsim, "unreadable": bad, "why": why}


def wall_rate(spec: dict) -> tuple[float, str]:
    """(apparatus wall s per sim s, its label) of the cell: the spec's `wall_rate` (stage/wallcap.py spec_keys: the
    scene's row of stage/wallcap_rates.json, or the global rate), else the global R_APP, "global"."""
    w = spec.get("wall_rate")
    v = w.get("r_app") if isinstance(w, dict) else None
    if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0:
        return float(v), str(w.get("rate") or "scene")
    return R_APP, "global"


def accounting(d: Path, spec: dict, wall_s: float, now: float | None = None) -> dict:
    """The episode's own time accounting after a cut (see the module doc): policy_s, sim_reached_s, apparatus_s,
    allowance_s, whether it is complete, the in-flight calls, the last log line and the sources. The live policy clock
    (CLOCK_FILE) is read first; when it is missing or stale, the end-of-policy call logs (*calls*.jsonl) as before."""
    log = _read(d / "episode.log")
    sims = [float(x) for x in _SIMT.findall(log)]
    sim = max(sims) if sims else None
    plans = [float(x) for x in _PLAN.findall(log)]
    ready = [float(x) for x in _READY.findall(log)]
    clock = read_clock(d, time.time() if now is None else now)
    calls_s, n = 0.0, {}
    flight = []

    def tally(name: str, rows) -> None:
        nonlocal calls_s
        for r in rows:
            if not isinstance(r, dict):
                continue
            s, cls = _call_wall_s(r)
            calls_s += s
            n[cls] = n.get(cls, 0) + 1
            if cls == "in_flight":
                flight.append(f"{name}: {r.get('kind')} {r.get('src') or ''} from sim t "
                              f"{r.get('t_obs', r.get('t_submit', r.get('t_sim')))}".replace("  ", " "))

    need = expected_call_logs(spec)
    if clock is not None and clock["fresh"]:
        logs = [CLOCK_FILE]
        tally(CLOCK_FILE, clock["rows"])
        n["unreadable"] = n.get("unreadable", 0) + clock["unreadable"]
        missing = []
        if clock["t_sim"] is not None:
            sim = clock["t_sim"] if sim is None else max(sim, float(clock["t_sim"]))
    else:
        logs = sorted(p.name for p in d.glob("*calls*.jsonl"))
        for name in logs:
            rows = []
            for ln in _read(d / name).splitlines():
                try:
                    rows.append(json.loads(ln))
                except ValueError:
                    n["unreadable"] = n.get("unreadable", 0) + 1
            tally(name, rows)
        missing = None if need is None else [x for x in need if x not in logs]
    r_app, rate = wall_rate(spec)
    policy_s = sum(plans) / 1000.0 + sum(ready) + calls_s
    allowance = SETUP_S + sim * r_app if sim is not None else None
    lines = [x for x in log.splitlines() if x.strip()]
    gaps = []
    if sim is None:
        gaps.append("no sim time in episode.log")
    if need is None:
        gaps.append(f"policy kind {spec.get('policy')!r}: its call logs are not known")
    elif missing:
        gaps.append(f"call log(s) missing: {', '.join(missing)}" + (f" ({clock['why']}: stale)" if clock else ""))
    return {"policy_s": round(policy_s, 1), "sim_reached_s": sim, "apparatus_s": round(float(wall_s) - policy_s, 1),
            "allowance_s": round(allowance, 1) if allowance is not None else None, "complete": not gaps, "gaps": gaps,
            "in_flight": flight, "last_log_line": lines[-1][:300] if lines else None, "rate": rate, "r_app": r_app,
            "sources": {"sim_reached": "episode.log: the last [t=...] sim time" + (
                            f", or {CLOCK_FILE}'s last t_sim when larger" if logs == [CLOCK_FILE] else ""),
                        "policy": [f"episode.log plan_ms: {len(plans)} planner line(s), {sum(plans) / 1000.0:.1f} s",
                                   f"episode.log planners-ready: {len(ready)} line(s), {sum(ready):.1f} s",
                                   *(f"{x}: {calls_s:.1f} s over {n.get('blocking', 0)} blocking row(s); not counted: "
                                     f"{n.get('async', 0)} async monitor, {n.get('injected', 0)} injected (no real call), "
                                     f"{n.get('unmeasured', 0)} without a latency, {n.get('in_flight', 0)} in flight"
                                     for x in logs[:1]),
                                   *(f"also read: {x}" for x in logs[1:])],
                        "clock": clock["why"] + (" (used)" if logs == [CLOCK_FILE] else " (stale: not used)")
                                 if clock else f"no {CLOCK_FILE}",
                        "expected_call_logs": need,
                        "not_counted": "unlogged policy compute (perception, the executor, a drawn latency that replaced "
                                       "a longer real call, a call still in flight at the cut): an undercount, biased "
                                       "toward apparatus",
                        "allowance": f"SETUP_S {SETUP_S} s + sim_reached_s x {r_app} (rate: {rate}; stage/wallcap.py)"}}


def _boot(d: Path) -> dict:
    """The boot of a cut episode, which never wrote its own lane_boot / boot_steps (D109 rule 2): what the lane asked
    (LAB_BOOT, this batch process's environment, as the lab's episode reads it) and, from the episode's own server log
    (server_<port>.log, in the episode dir box-side), the mode it booted in: a server that says mode=paused ran no
    physics until the episode asked (boot_steps 0); without that line boot_steps stays None and the lane's boot check
    refuses the row (apparatus, retried)."""
    want = os.environ.get("LAB_BOOT")
    if not want:
        return {}
    srv = " ".join(_read(p)[-200000:] for p in sorted(d.glob("server_*.log")))
    m = re.search(r"openyam-bench server: .*?mode=(\w+)", srv)
    mode = m.group(1) if m else None
    return {"lane_boot": want, "boot_steps": 0 if mode == "paused" else None,
            "boot_source": f"LAB_BOOT={want}; server log mode={mode}" if mode else f"LAB_BOOT={want}; no server log mode line"}


def classify(acc: dict, stall: str | None) -> tuple[str, str]:
    """(cause, why) of a cut from its accounting: "policy" / "apparatus" / "unattributed" (see the module doc)."""
    num = (f"wall {acc['wall_s']:.0f} s, policy {acc['policy_s']:.1f} s, apparatus {acc['apparatus_s']:.0f} s, "
           f"sim reached {acc['sim_reached_s']} s, allowance {acc['allowance_s']} s, rate: {acc.get('rate', 'global')}")
    if stall:
        if acc["in_flight"]:
            return "policy", f"the lane's stall watchdog cut it while a policy call was in flight ({acc['in_flight'][0]}); {stall}"
        return "apparatus", f"the lane's stall watchdog cut it (episode log silent; {stall}; last line: {acc['last_log_line']})"
    cap = f"the episode's wall cap {acc['wall_cap_s']} s cut it after {acc['wall_s']:.0f} s"
    if not acc["complete"]:
        return "unattributed", f"{cap}; accounting incomplete ({'; '.join(acc['gaps'])}); {num}"
    if acc["apparatus_s"] <= acc["allowance_s"]:
        return "policy", f"{cap}; the sim side ran within its measured worst rate, the overrun is the policy's; {num}"
    return "apparatus", f"{cap}; the sim side ran slower than its measured worst rate; {num}"


def mark(spec: Path, cap: int, rc: int | None, wall_s: float) -> dict | None:
    """Write the TIMED-OUT result of an episode cut by its wall cap or by the stall watchdog, split by cause; None
    (nothing written) when the episode left its own result.json or ended for any other reason."""
    d = spec.parent
    if (d / "result.json").exists():
        return None
    stall = _stalled(spec) if rc not in (None, 124) else None
    cut = rc is None or rc == 124 or (rc == 137 and wall_s >= cap - 1)
    if not cut and not stall:
        return None
    try:
        s = json.loads(spec.read_text())
    except (OSError, ValueError):
        s = {}
    s = s if isinstance(s, dict) else {}
    acc = {**accounting(d, s, wall_s), "wall_s": round(float(wall_s), 1), "wall_cap_s": int(cap)}
    cause, why = classify(acc, stall)
    why = f"{CAUSE_PREFIX[cause]}: {why}"[:400]
    row = {"task": s.get("task"), "policy": s.get("policy"), "seed": s.get("seed"), "timed_out": True,
           "timed_out_cause": cause, "wall_cap_s": int(cap), "wall_s": acc["wall_s"], "exit": rc,
           "policy_s": acc["policy_s"], "apparatus_s": acc["apparatus_s"], "sim_reached_s": acc["sim_reached_s"],
           "allowance_s": acc["allowance_s"], "rate": acc["rate"], "r_app": acc["r_app"],
           "accounting": {k: acc[k] for k in ("complete", "gaps", "in_flight",
                                                                                 "last_log_line", "sources")}}
    if cause == "policy":   # a scored failure: the policy ran out of time, never retried (no free re-roll)
        row.update(valid=True, success=False, success_referee=False, success_strict=False,
                   failure_mode="timed_out_policy", invalid_reason=None, timed_out_reason=why, **_boot(d))
    else:                   # INVALID (apparatus; unattributed is treated as apparatus and flagged): retried, fresh dir
        row.update(valid=False, success=False, failure_mode="timed_out", invalid_reason=why)
    tmp = d / "result.json.tmp"
    tmp.write_text(json.dumps(row, indent=1))
    tmp.replace(d / "result.json")
    print(f"[wallbatch] {s.get('task')} seed {s.get('seed')}: {why}", flush=True)
    return row


def wrap(run):
    """subprocess.run with the TIMED-OUT marking of episode runs."""
    def wrapped(argv, *a, **k):
        ep = episode_spec(argv)
        if ep is None:
            return run(argv, *a, **k)
        t0 = time.monotonic()
        try:
            p = run(argv, *a, **k)
        except subprocess.TimeoutExpired:
            mark(ep[0], ep[1], None, time.monotonic() - t0)
            raise
        mark(ep[0], ep[1], p.returncode, time.monotonic() - t0)
        return p
    wrapped._jh_wallcap = True
    return wrapped


def install() -> None:
    """Wrap subprocess.run for this (batch) process: learning.eval.batch calls it through its module global
    `subprocess` (or tasks.kit.batch's proxy, which calls subprocess.run), so every episode run passes here."""
    if not getattr(subprocess.run, "_jh_wallcap", False):
        subprocess.run = wrap(subprocess.run)


def main(argv=None) -> int:
    a = list(argv if argv is not None else sys.argv[1:])
    if "--inner" not in a or a.index("--inner") + 1 >= len(a):
        raise SystemExit("tasks.kit.wallbatch: --inner <batch module> is required")
    i = a.index("--inner")
    inner = a[i + 1]
    del a[i:i + 2]
    if inner not in INNER:
        raise SystemExit(f"tasks.kit.wallbatch: unknown inner batch {inner!r} (want one of {list(INNER)})")
    install()
    return importlib.import_module(inner).main(a)


if __name__ == "__main__":
    sys.exit(main())
