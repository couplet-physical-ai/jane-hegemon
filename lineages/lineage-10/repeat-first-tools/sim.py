#!/usr/bin/env python3
"""Lane-scheduler simulation for the champion repeat's job key `lanes_first` (D105; branch l10-repeat-first).

    python3 lineages/lineage-10/repeat-first-tools/sim.py [--out DIR] [--small] [--json]

Runs the REAL stage/lanes.py JobRun dispatch/poll code (no ssh, no boxes) on a simulated fleet, twice, on identical cell
durations and an identical (seeded) job polling order: once without the key (today: the repeat competes as an ordinary
arm) and once with `lanes_first` on the repeat's arms. Prints when the repeat, each candidate's dev arms and a night's
rehearsal finish in each run.

Default shape = lineage 9 generation 1 as recorded (runs/lineage-9/events.jsonl, Nov 24): 80 lanes (20 boxes x 4),
the fleet-wide L2-on cap 44, three candidates whose dev arms start at +0, +33 and +83 min (2 nights each: 559 L2-off +
140 L2-on cells per night), the champion repeat at +22 min (2 nights: 559 L2-off + 108 L2-on), one candidate's
nights' rehearsals (2 x 120 cells) from +10 min, JH_REHEARSAL_FIRST=1 and JH_TAIL_PACK=1 as lineage 4+, two cells per
lane. Lane time per cell: the recorded lineage-9 generation-1 Isaac dev episode wall_s deciles (median 167 s) + 30 s
server boot, drawn per cell from a seeded generator. Each job polls every 30 s (POLL_S) in a shuffled order per tick.
--small: 16 lanes, cap 8, a tenth of the cells (the unit test's shape).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import shutil
import sys
import tempfile
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO))

# lineage 9 gen 1, Isaac dev shift-scored wall_s deciles (10 % .. 90 %), plus the min/max seen (s)
WALL_Q = [60.0, 87.1, 109.1, 128.0, 145.9, 166.8, 190.1, 218.7, 248.5, 291.7, 420.0]
BOOT_S = 30.0
TICK_S = 30.0


def cell_seconds(key: str) -> float:
    """A cell's lane time, a pure function of its key (both runs see the same durations)."""
    r = random.Random(int(hashlib.sha256(key.encode()).hexdigest()[:12], 16))
    i = r.randrange(len(WALL_Q) - 1)
    return BOOT_S + WALL_Q[i] + r.random() * (WALL_Q[i + 1] - WALL_Q[i])


def spec(job: str, i: int) -> dict:
    seed = 960000 + i
    sid = f"P4a/{job}/reg"
    return {"task": "P4a", "policy": "scripted", "seed": seed, "chaos": None, "params": {},
            "hooks": ["floor.hook:make_hook"], "crystal": {"library": "jhlib_x.library.r1", "l2": "off"},
            "floor": {"scenario": sid, "profile": "reg", "cell_seed": seed},
            "cell_key": f"P4a-{job}-reg-s{seed}", "jh": {"scenario": sid, "rep": 0, "seed": seed}}


class SimFleet:
    def __init__(self, n_boxes: int, fit: int):
        self._boxes = [{"id": f"i-{i}", "ip": f"10.0.0.{i}", "name": f"jh-{i}", "type": "g7e.4xlarge", "region": "us-east-2",
                        "usd_h": 2.0, "lanes_fit": fit, "lanes_ours": 0, "starved": False, "role": "own"}
                       for i in range(n_boxes)]

    def boxes(self):
        return [dict(b) for b in self._boxes]

    def rebalance(self):
        return []

    def box_any(self, _box_id):
        return None


class SimOps:
    """A lane runs its cells one after another: boot + episode per cell (cell_seconds), from its launch time."""

    def __init__(self, clock):
        self.clock = clock
        self.lanes: dict[str, dict] = {}

    def ensure_ready(self, b, job, probe=None):
        return True

    def gpu(self, box_id):
        return "RTX PRO 6000"

    def launch(self, b, lane):
        t, sched = self.clock(), {}
        for s in lane["specs"]:
            d = cell_seconds(s["cell_key"])
            sched[s["cell_key"]] = (t, t + d)
            t += d
        self.lanes[lane["name"]] = sched
        return 1

    def probe(self, b, q):
        now, out = self.clock(), {"hydrated": True, "ready": {"ready": True}, "lanes": {}}
        for name in q:
            sched = self.lanes.get(name)
            if sched is None:
                out["lanes"][name] = {"pid": None, "alive": False, "cells": {}}
                continue
            cells = {k: {"claim": a, "spec": a, "result": z if z <= now else None} for k, (a, z) in sched.items() if a <= now}
            alive = any(z > now for _, z in sched.values())
            out["lanes"][name] = {"pid": 1, "alive": alive, "exit": None if alive else "0", "cells": cells}
        return out

    def pull(self, b, run, rel, dest):
        res = {"valid": True, "success": True, "success_referee": True, "success_referee_strict": True, "wall_s": 200.0,
               "invalid_reason": None, "failure_mode": None,
               "hook_results": {"crystal": {"llm_calls": 0, "llm_calls_jev": 0, "llm_calls_jane": 0, "l1_ms_p95": 4.5,
                                            "floor": {"realtime_calls": 0, "realtime_usd": 0.0}},
                                "floor": {"realtime_calls": 0, "realtime_usd": 0.0}}}
        dest.mkdir(parents=True, exist_ok=True)
        (dest / "result.json").write_text(json.dumps(res))
        return res

    def stop(self, b, lanes_):
        pass

    def cleanup(self, b, name):
        pass


def plan(small: bool) -> tuple[int, int, int, list[dict]]:
    """(boxes, lanes per box, L2-on cap, jobs: {id, group, start_s, n, l2, phase, split, first})."""
    f = 10 if small else 1
    off, on, ron, reh = 559 // f, 140 // f, 108 // f, 120 // f
    jobs = []
    for c, t0 in (("cA", 0), ("cB", 33 * 60), ("cC", 83 * 60)):
        for night in (0, 1):
            sfx = "" if night == 0 else f"-n{night}"
            jobs.append({"id": f"{c}-dev-off{sfx}", "group": c, "start_s": t0, "n": off, "l2": False, "phase": "dev-off",
                         "split": "dev"})
            jobs.append({"id": f"{c}-dev-on{sfx}", "group": c, "start_s": t0, "n": on, "l2": True, "phase": "dev-on",
                         "split": "dev"})
    for night in (0, 1):
        sfx = "" if night == 0 else f"-n{night}"
        jobs.append({"id": f"rep-off{sfx}", "group": "repeat", "start_s": 22 * 60, "n": off, "l2": False,
                     "phase": f"g1-champ-repeat-off{sfx}", "split": "dev", "first": True})
        jobs.append({"id": f"rep-on{sfx}", "group": "repeat", "start_s": 22 * 60, "n": ron, "l2": True,
                     "phase": f"g1-champ-repeat-on{sfx}", "split": "dev", "first": True})
        jobs.append({"id": f"cD-rehearse{sfx}", "group": "night", "start_s": 10 * 60, "n": reh, "l2": False,
                     "phase": "rehearse", "split": "train"})
    return (4, 4, 8, jobs) if small else (20, 4, 44, jobs)


def simulate(with_key: bool, small: bool = False, out: Path | None = None, seed: int = 7) -> dict:
    from stage import lanes  # noqa: PLC0415

    n_boxes, fit, cap, jobs = plan(small)
    tmp = Path(tempfile.mkdtemp(prefix=f"jh-firstsim-{int(with_key)}-", dir=str(out) if out else None))
    t = [1_800_000_000.0]
    env = {"FLEET_DIR": str(tmp / "fleet"), "JH_STAGE_DIR": str(tmp / "stage"), "JH_REHEARSAL_FIRST": "1",
           "JH_TAIL_PACK": "1"}
    drop = ("JH_TAIL_DUP", "JH_DEV_SPECULATE", "JH_TIMING_EVENTS", "JH_REHEARSE_BOXES", "JH_REHEARSE_OUT",
            "JH_REFERENCE_ARM_BOXES", "JH_EXAM")
    try:
        with mock.patch.dict(os.environ, env), mock.patch.object(lanes, "PORT_COOLDOWN_S", 0), \
                mock.patch.object(lanes, "CELLS_PER_LANE", 2), mock.patch.object(lanes.JobRun, "save", lambda self: None), \
                mock.patch.object(lanes, "log", lambda msg: None):
            for k in drop:
                os.environ.pop(k, None)
            clock = lambda: t[0]  # noqa: E731
            fleet, ops, ledger = SimFleet(n_boxes, fit), SimOps(clock), lanes.Ledger(cap=cap)
            runs: dict[str, lanes.JobRun] = {}
            t0 = t[0]
            finish: dict[str, float] = {}
            rng = random.Random(seed)
            pending = sorted(jobs, key=lambda j: j["start_s"])
            while pending or runs:
                now_s = t[0] - t0
                while pending and pending[0]["start_s"] <= now_s:
                    j = pending.pop(0)
                    job = {"id": j["id"], "run_dir": str(tmp / "run"), "phase": j["phase"], "l2_on": j["l2"],
                           "cells": [spec(j["id"], i) for i in range(j["n"])], "out_dir": str(tmp / "out" / j["id"]),
                           "events_path": str(tmp / "run" / "events.jsonl"), "candidate": j["group"], "split": j["split"],
                           "max_attempts": 2, "lab_commit": "cb81121"}
                    if with_key and j.get("first"):
                        job["lanes_first"] = True
                    jr = lanes.JobRun(job, fleet=fleet, ops=ops, ledger=ledger, sleep=lambda s: None, now=clock)
                    jr.resume()
                    jr.adopt()
                    runs[j["id"]] = jr
                order = sorted(runs)
                rng.shuffle(order)
                boxes = {b["id"]: b for b in fleet.boxes()}
                for jid in order:
                    jr = runs[jid]
                    jr.poll(boxes)
                    if jr.done():
                        jr.finish()
                        finish[jid] = t[0] - t0
                        del runs[jid]
                        continue
                    jr.dispatch(boxes)
                t[0] += TICK_S
                if t[0] - t0 > 72 * 3600:
                    raise RuntimeError("simulation did not finish in 72 h")
        groups: dict[str, dict] = {}
        for j in jobs:
            g = groups.setdefault(j["group"], {"start_min": j["start_s"] / 60, "end_min": 0.0, "cells": 0})
            g["end_min"] = max(g["end_min"], finish[j["id"]] / 60)
            g["cells"] += j["n"]
        for g in groups.values():
            g["took_min"] = round(g["end_min"] - g["start_min"], 1)
            g["end_min"] = round(g["end_min"], 1)
        return {"with_key": with_key, "lanes": n_boxes * fit, "l2_cap": cap, "groups": groups,
                "generation_end_min": round(max(finish.values()) / 60, 1)}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", help="scratch dir for the simulated runs (default: the system temp dir)")
    ap.add_argument("--small", action="store_true")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    res = [simulate(False, a.small, Path(a.out) if a.out else None), simulate(True, a.small, Path(a.out) if a.out else None)]
    if a.json:
        print(json.dumps(res, indent=1))
        return 0
    print(f"{res[0]['lanes']} lanes, L2-on cap {res[0]['l2_cap']}; minutes from the first dev arm's start")
    print(f"{'group':8} {'cells':>6} {'start':>6} | {'end (no key)':>12} {'took':>6} | {'end (key)':>10} {'took':>6}")
    for g in ("repeat", "cA", "cB", "cC", "night"):
        x, y = res[0]["groups"][g], res[1]["groups"][g]
        print(f"{g:8} {x['cells']:6d} {x['start_min']:6.0f} | {x['end_min']:12.1f} {x['took_min']:6.1f} | "
              f"{y['end_min']:10.1f} {y['took_min']:6.1f}")
    print(f"generation end: {res[0]['generation_end_min']} min without the key, {res[1]['generation_end_min']} with it")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
