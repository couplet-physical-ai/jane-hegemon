#!/usr/bin/env python3
"""S4 of the fair-night-lanes fix (overseer ruling 2, Nov 30; stage/nightreserve.py), per night rehearsal send. Read-only.

    timeout 120 python3 scripts/night_reserve_report.py /data/jane-hegemon/runs/lineage-12 [--gen N] [--json]
                                                        [--launch-s 2.1] [--slack-s 30] [--gate-max-s 150]

One block per first-pass job of a night's rehearsal (arms rehearse-<tag>-new / -old; a cached old leg runs no job and
has no block), from RUN/night-reserve.jsonl (`night-dispatch`, written by the job's first dispatch = its send) and the
run's events.jsonl (arm-started, lane-launched, shift-started / shift-scored of that job):

  (i)   lanes held by non-night jobs on the rehearsal kind's boxes at the send <= N - R (the record's other_lanes,
        n_pool, r). PASS / MISS.
  (ii)  no first-pass cell waits for a lane: per cell, its launch time (its lane's launch for the lane's first cell;
        the previous cell's result on that lane for a later one) minus the job's own launch floor
        (send + gate wait + lane position x LAUNCH_S; gate wait = first lane launch - send, the D108 per-job box gates,
        at most GATE_MAX_S = 150 s: measured 75-131 s with no contention, so a later first launch is a lane wait;
        position = the lane's index in launch order) <= SLACK_S for >= 95 % of the cells. PASS / MISS. A send that found
        fewer free lanes than cells is flagged.
  (iii) for information: the share of the cells launched within 2 min and within 5 min of the send.
Also: the `held` lines (non-night jobs the reserve held back) during the night, and the repeats (-r1, -r2) as info.

The amended S4 (l12-world/exam.md, 06:4xZ Nov 30) is (i) + (ii), (iii) reported. A miss on the first tested night of a
generation goes to the overseer at once. Reads only RUN/night-reserve.jsonl and RUN/events.jsonl; prints arm names
and candidate ids only (no task ids)."""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

FIRST_PASS = re.compile(r"^rehearse-[0-9a-f]{8}-(new|old)$")
REPEAT = re.compile(r"^rehearse-[0-9a-f]{8}-(new|old)-r\d+$")


def ts(s: str) -> float:
    s = str(s).rstrip("Z")
    fmt = "%Y-%m-%dT%H:%M:%S.%f" if "." in s else "%Y-%m-%dT%H:%M:%S"
    return datetime.strptime(s, fmt).replace(tzinfo=timezone.utc).timestamp()


def hm(t: float) -> str:
    return datetime.fromtimestamp(t, timezone.utc).strftime("%H:%M:%SZ")


def read_jsonl(p: Path) -> list[dict]:
    out = []
    try:
        with open(p) as f:
            for ln in f:
                try:
                    out.append(json.loads(ln))
                except ValueError:
                    continue
    except OSError:
        pass
    return out


def events_of(run: Path, jobs: set[str], arms: set[tuple]) -> dict:
    """{job: {"launched": [(t, lane, cells)], "started": {lane: [(t, cell)]}, "scored": {lane: [(t, cell)]}},
    "arm_started": {(candidate, arm): t}} from events.jsonl (one pass)."""
    out: dict = {"jobs": {j: {"launched": [], "started": {}, "scored": {}} for j in jobs}, "arm_started": {}}
    lane_job: dict[str, str] = {}
    try:
        f = open(run / "events.jsonl")
    except OSError:
        return out
    with f:
        for ln in f:
            if '"lane-launched"' in ln:
                e = json.loads(ln)
                if e.get("job") in jobs:
                    out["jobs"][e["job"]]["launched"].append((ts(e["ts"]), e.get("lane"), int(e.get("cells") or 1)))
                    lane_job[e.get("lane")] = e["job"]
            elif '"shift-started"' in ln or '"shift-scored"' in ln:
                e = json.loads(ln)
                j = lane_job.get(e.get("lane"))
                if j:
                    key = "started" if e["event"] == "shift-started" else "scored"
                    out["jobs"][j][key].setdefault(e["lane"], []).append((ts(e["ts"]), e.get("cell_key")))
            elif '"arm-started"' in ln:
                e = json.loads(ln)
                k = (e.get("candidate"), e.get("arm"))
                if k in arms and k not in out["arm_started"]:
                    out["arm_started"][k] = ts(e["ts"])
    return out


def cell_launches(ev: dict) -> list[tuple[float, int]]:
    """[(launch time, lane position)] per cell of a job: a lane's first cell at the lane's launch; a later cell on the
    same lane when the cell before it got its result (shift-scored), else at its own shift-started."""
    out = []
    for pos, (tl, lane, n) in enumerate(sorted(ev["launched"])):
        scored = sorted(ev["scored"].get(lane, []))
        started = sorted(ev["started"].get(lane, []))
        for i in range(n):
            if i == 0:
                out.append((tl, pos))
            elif i - 1 < len(scored):
                out.append((scored[i - 1][0], pos))
            elif i < len(started):
                out.append((started[i][0], pos))
            else:
                out.append((float("inf"), pos))   # not started yet
    return out


def report(run: Path, gen: int | None = None, launch_s: float = 2.1, slack_s: float = 30.0,
           gate_max_s: float = 150.0) -> list[dict]:
    recs = read_jsonl(run / "night-reserve.jsonl")
    nd = [r for r in recs if r.get("event") == "night-dispatch" and (FIRST_PASS.match(str(r.get("arm") or ""))
                                                                    or REPEAT.match(str(r.get("arm") or "")))]
    held = [r for r in recs if r.get("event") == "held"]
    jobs = {r["job"] for r in nd}
    ev = events_of(run, jobs, {(r.get("candidate"), r.get("arm")) for r in nd})
    out = []
    for r in sorted(nd, key=lambda x: float(x.get("t") or 0)):
        e = ev["jobs"].get(r["job"]) or {"launched": [], "started": {}, "scored": {}}
        send = ev["arm_started"].get((r.get("candidate"), r.get("arm")), float(r.get("t") or 0))
        cl = cell_launches(e)
        first = min((t for t, _p, _n in e["launched"]), default=None)
        gate = (first - send) if first is not None else None
        exc = [t - (send + min(gate or 0, gate_max_s) + pos * launch_s) for t, pos in cl]
        n = int(r.get("cells") or len(cl) or 0)
        cap = int(r.get("n_pool") or 0) - int(r.get("r") or 0)
        row = {"candidate": r.get("candidate"), "arm": r.get("arm"), "night": r.get("night"), "job": r["job"],
               "repeat": bool(REPEAT.match(str(r.get("arm") or ""))), "send": send, "cells": n,
               "n_pool": r.get("n_pool"), "R": r.get("R"), "r": r.get("r"), "reserve": r.get("reserve"),
               "other_lanes": r.get("other_lanes"), "night_lanes": r.get("night_lanes"), "free": r.get("free"),
               "i_cap": cap, "i_pass": r.get("other_lanes") is not None and int(r["other_lanes"]) <= cap,
               "gate_s": gate, "lanes": len(e["launched"]), "launched_cells": sum(1 for t, _p in cl if t != float("inf")),
               "ii_share": (sum(1 for x in exc if x <= slack_s) / n) if n else None,
               "within_2min": (sum(1 for t, _p in cl if t - send <= 120) / n) if n else None,
               "within_5min": (sum(1 for t, _p in cl if t - send <= 300) / n) if n else None,
               "flags": []}
        row["ii_pass"] = row["ii_share"] is not None and row["ii_share"] >= 0.95 and row["launched_cells"] >= n
        if gate is not None and gate > gate_max_s:
            row["flags"].append(f"first launch +{gate:.0f}s > the gate floor max {gate_max_s:.0f}s: the rest is a lane wait")
        if r.get("free") is not None and int(r["free"]) < n:
            row["flags"].append(f"send found {r['free']} free lanes for {n} cells")
        if r.get("reserve") == "off":
            row["flags"].append("reserve OFF (kill switch) at the send")
        t_end = max([t for t, _p in cl if t != float("inf")] or [send])
        row["held_during"] = sorted({h.get("job") for h in held if send - 3600 * 2 <= float(h.get("t") or 0) <= t_end})
        out.append(row)
    if gen is not None:
        out = [x for x in out if str(x["candidate"] or "").startswith(f"g{gen}-")]
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("run", nargs="?", default="/data/jane-hegemon/runs/lineage-12")
    ap.add_argument("--gen", type=int)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--launch-s", type=float, default=2.1, help="sequential launch time per lane (measured median 2.1 s)")
    ap.add_argument("--slack-s", type=float, default=30.0)
    ap.add_argument("--gate-max-s", type=float, default=150.0, help="the D108 gate floor at most (measured 75-131 s)")
    a = ap.parse_args(argv)
    rows = report(Path(a.run), a.gen, a.launch_s, a.slack_s, a.gate_max_s)
    if a.json:
        print(json.dumps(rows, indent=1, default=str))
        return 0
    if not rows:
        print(f"no night-dispatch records in {a.run}/night-reserve.jsonl (the fix not live yet, or no night sent since)")
        return 0
    for x in rows:
        tag = "repeat (info)" if x["repeat"] else "first pass"
        print(f"{x['candidate']} night {x['night']} {x['arm']} ({tag}): send {hm(x['send'])}, {x['cells']} cells")
        print(f"  (i)   non-night lanes on the rehearsal kind at the send {x['other_lanes']} <= N-R {x['i_cap']} "
              f"(N {x['n_pool']}, R {x['r']} of {x['R']}, reserve {x['reserve']}; free {x['free']}, night {x['night_lanes']}): "
              f"{'PASS' if x['i_pass'] else 'MISS'}")
        if x["ii_share"] is not None:
            print(f"  (ii)  cells within {a.slack_s:.0f}s of their launch floor (gate {x['gate_s'] if x['gate_s'] is None else round(min(x['gate_s'], a.gate_max_s))}s"
                  f" + position x {a.launch_s}s): {x['ii_share']:.0%} ({x['launched_cells']}/{x['cells']} launched, "
                  f"{x['lanes']} lanes): {'PASS' if x['ii_pass'] else 'MISS'}")
            print(f"  (iii) launched within 2 min {x['within_2min']:.0%}, within 5 min {x['within_5min']:.0%}")
        for fl in x["flags"]:
            print(f"  FLAG  {fl}")
        if x["held_during"]:
            print(f"  held back by the reserve meanwhile: {', '.join(x['held_during'])}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
