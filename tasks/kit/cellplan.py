"""Cell plans for chain tasks that respect cost (L13 lot L0, jh-l13-suite-kit; families.md section 5.5, kit-survey
section 3). Pure python; no lab tree.

For a chain-judged task (tasks/kit/chainjudge.py) the plan is: M full-chain cells (condition `nominal` or a named
condition) and N short stage-start cells per declared start (`gt_cfg.chain.starts`), each with its sim seconds, its
lane-hours from the measured rates, and the wall cap the task needs; `fits` checks that an exam of chains fits a lane
budget (total lane-hours and the makespan of a longest-first schedule on L lanes inside a wall window).

Per-stage sim seconds, first found: measured (median of `gt.subgoals.stages.dt` over teacher results, `--measured`),
the stage's `gt_cfg.chain.stages.<id>.sim_s`, else DEFAULT_STAGE_S (15 s: chain 1A's 14 stages ~210 sim s).

    python3 -m tasks.kit.cellplan plan tasks/<T>/task.json [--full 2] [--per-start 4] [--measured r1.json ...]
    python3 -m tasks.kit.cellplan fits tasks/<T1>/task.json tasks/<T2>/task.json ... --lanes 8 --wall-h 9 [--budget-h 150]
"""
from __future__ import annotations

import argparse
import heapq
import json
import math
import statistics
import sys
from pathlib import Path

from . import chainjudge as C

# measured rates (kit-survey section 3): wall s per sim s per lane, Tokyo g6e loaded, full physics 480 x 64
WALL_PER_SIM_MEDIAN = 30.7
WALL_PER_SIM_P90 = 41.1
DEFAULT_STAGE_S = 15.0
BOOT_WALL_S = 120.0          # lane boot + settle + teardown per cell (a short cell's floor; ~11 lane-min today's cell)
LANE_CAP_S = 14520           # stage/wallcap.py: the lane episode cap at 480 x 64 (3600 x 4.03)
SLOWDOWN = 4.03              # stage/wallcap.py: a task's episode_timeout_s is scaled by this


def measured_stage_s(results: list[dict]) -> dict[str, float]:
    """{stage id: median sim s} from referee dicts (result.json `gt`) of full-chain teacher runs (passed stages only)."""
    by: dict[str, list[float]] = {}
    for gt in results:
        st = ((gt or {}).get("subgoals") or {}).get("stages") or {}
        for sid, d, p in zip(st.get("ids") or [], st.get("dt") or [], st.get("passed") or []):
            if d is not None and p:
                by.setdefault(sid, []).append(float(d))
    return {k: statistics.median(v) for k, v in by.items()}


def stage_seconds(task: dict, measured: dict | None = None) -> list[tuple[str, float, str]]:
    """[(stage id, sim s, source)] for every stage: measured | card | default."""
    out = []
    for s in C.stage_list(task):
        if measured and s["id"] in measured:
            out.append((s["id"], float(measured[s["id"]]), "measured"))
        elif C._num(s.get("sim_s")):
            out.append((s["id"], float(s["sim_s"]), "card"))
        else:
            out.append((s["id"], DEFAULT_STAGE_S, "default"))
    return out


def cell_cost(sim_s: float, wall_per_sim: float = WALL_PER_SIM_MEDIAN) -> dict:
    wall = sim_s * wall_per_sim + BOOT_WALL_S
    return {"sim_s": round(sim_s, 1), "wall_s": round(wall), "lane_h": round(wall / 3600.0, 3)}


def wall_cap(sim_s: float) -> dict:
    """The wall a cell needs: 1.5 x its p90 wall (families.md 5.2 item 5, before the teacher's p90 is measured: the p90
    rate), the task.json `episode_timeout_s` that gives it after wallcap.py's x4.03, and whether the lane's default
    14,520 s cap already covers it."""
    need = 1.5 * (sim_s * WALL_PER_SIM_P90 + BOOT_WALL_S)
    ets = int(math.ceil(need / SLOWDOWN / 60.0) * 60)
    return {"need_wall_s": round(need), "episode_timeout_s": ets, "lane_default_covers": need <= LANE_CAP_S}


def plan(task: dict, full: int = 2, per_start: int = 4, measured: dict | None = None,
         full_condition: str = "nominal") -> dict:
    """The cell plan of one chain task (see the module doc)."""
    errs = C.check(task)
    secs = stage_seconds(task, measured)
    ids = [s for s, _, _ in secs]
    cells = []
    tot = sum(v for _, v, _ in secs)
    cells += [{"kind": "full", "condition": full_condition, "stages": [1, len(ids)], "n": int(full), **cell_cost(tot)}]
    for c, st in sorted(C.starts(task).items(), key=lambda kv: (kv[1]["k"] or 0, kv[0])):
        if not st["k"]:
            continue
        s = sum(v for _, v, _ in secs[st["k"] - 1: st["end"]])
        cells.append({"kind": "start", "condition": c, "stages": [st["k"], st["end"]], "n": int(per_start),
                      "harvested": bool(st["harvested_from"]), **cell_cost(s)})
    lane_h = sum(c["n"] * c["lane_h"] for c in cells)
    covered = set()
    for c in cells:
        if c["kind"] == "start":
            covered |= set(range(c["stages"][0], c["stages"][1] + 1))
    return {"task": task.get("id"), "stages": len(ids), "sim_s_full": round(tot, 1),
            "stage_s": [{"id": s, "sim_s": round(v, 1), "source": src} for s, v, src in secs],
            "cells": cells, "n_cells": sum(c["n"] for c in cells), "lane_h": round(lane_h, 2),
            "wall_cap": wall_cap(tot), "stages_without_start_cell": [i + 1 for i in range(len(ids)) if i + 1 not in covered],
            "check_errors": errs}


def makespan(jobs_wall_s: list[float], lanes: int) -> float:
    """Longest-first list schedule on `lanes` identical lanes: the finishing time (s)."""
    h = [0.0] * max(1, int(lanes))
    for w in sorted(jobs_wall_s, reverse=True):
        heapq.heapreplace(h, h[0] + w)
    return max(h)


def fits(plans: list[dict], lanes: int, wall_h: float, budget_h: float | None = None) -> dict:
    """Does an exam of chain cells fit: total lane-hours <= budget (when given) and the longest-first makespan on
    `lanes` lanes <= wall_h; and no single cell longer than the window."""
    walls = [c["wall_s"] for p in plans for c in p["cells"] for _ in range(c["n"])]
    tot = sum(walls) / 3600.0
    ms = makespan(walls, lanes) / 3600.0 if walls else 0.0
    longest = max(walls) / 3600.0 if walls else 0.0
    why = []
    if budget_h is not None and tot > budget_h + 1e-9:
        why.append(f"lane-hours {tot:.1f} > budget {budget_h:.1f}")
    if ms > wall_h + 1e-9:
        why.append(f"makespan {ms:.2f} h on {lanes} lanes > window {wall_h:.2f} h")
    if longest > wall_h + 1e-9:
        why.append(f"one cell alone needs {longest:.2f} h > window")
    return {"ok": not why, "why": why, "cells": len(walls), "lane_h": round(tot, 2), "makespan_h": round(ms, 2),
            "longest_cell_h": round(longest, 2), "lanes": lanes, "wall_h": wall_h, "budget_h": budget_h}


def _load(p: str) -> dict:
    return json.loads(Path(p).read_text())


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="tasks.kit.cellplan")
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("plan")
    a.add_argument("task")
    a.add_argument("--full", type=int, default=2)
    a.add_argument("--per-start", type=int, default=4)
    a.add_argument("--measured", nargs="*", default=[], help="result.json files of full-chain teacher runs")
    b = sub.add_parser("fits")
    b.add_argument("tasks", nargs="+")
    b.add_argument("--full", type=int, default=2)
    b.add_argument("--per-start", type=int, default=4)
    b.add_argument("--lanes", type=int, required=True)
    b.add_argument("--wall-h", type=float, required=True)
    b.add_argument("--budget-h", type=float)
    ns = ap.parse_args(argv)
    if ns.cmd == "plan":
        res = [(_load(p).get("gt") or _load(p)) for p in ns.measured]
        out = plan(_load(ns.task), ns.full, ns.per_start, measured_stage_s(res) if res else None)
    else:
        out = fits([plan(_load(t), ns.full, ns.per_start) for t in ns.tasks], ns.lanes, ns.wall_h, ns.budget_h)
    print(json.dumps(out, indent=1))
    return 0 if (ns.cmd == "plan" or out["ok"]) else 2


if __name__ == "__main__":
    sys.exit(main())
