#!/usr/bin/env python3
"""Capacity plan of a lineage (D63, lineage 4+): how many Isaac lanes its nights need so no night is starved, what the
spot headroom allows today, and how many nights may run at once. The lineage driver (scripts/lineages.py) writes it to
runs/lineage-N/capacity.json when it starts lineage N >= 4 and keeps the fleet at `planned_lanes` while the lineage
runs (the warm pool); scripts/capacity_check.py logs capacity incidents against the same `planned_lanes`; the round
driver (stage/round.py night_slot, JH_NIGHT_SLOTS) runs at most `nights_max` nights at once.

    python3 scripts/capacity_plan.py N [--candidates K] [--no-fleet] [--json]     (read-only: prints the plan)

The model (docs/findings/2026-11-19-generation-timing.md "Lane-starved vs normal pace"; decision D63):
- a full rehearsal pass is `max_cells` orders (the seed recipe's, 84) on BOTH libraries; the exam's routing (D33) sends
  the L2-off cells of the gated conditions to MuJoCo, the rest to Isaac (lineage 4: 52 Isaac + 32 MuJoCo orders);
- an Isaac rehearsal cell costs ISAAC_CELL_MIN lane-minutes (lineage 3 gen 0, the last normal-pace night: 2,328
  lane-min over 427 Isaac rehearsal cells, server start and tail included), a MuJoCo one MJ_CELL_MIN (337 / 162);
- a night is fed when its full pass takes PASS_TARGET_MIN (three passes and Jane's own ~25 min of work fit the
  120-min night): lanes_per_night = ceil(2 x Isaac orders x ISAAC_CELL_MIN / PASS_TARGET_MIN); it is starved below
  the pool in which a full pass still ends inside the night, PASS_MAX_MIN: lanes_per_night_min;
- nights in flight = candidates x the exam's nights (gen >= 1 starts every night at once: the day is cached);
- planned_lanes = min(nights x lanes_per_night, what the fleet can reach on spot today: the campaign's running lanes
  + what `fleet plan` would start or launch, us-east-1 -> us-east-2 -> us-west-2; never a quota request);
- nights_max = min(nights, planned_lanes // lanes_per_night_min): with fewer lanes than that, nights queue (whole,
  never starved), every night 0 first.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import subprocess
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
CAMPAIGN = os.environ.get("JH_LANE_CAMPAIGN", "jh-l1")
ISAAC_CELL_MIN = 5.45
MJ_CELL_MIN = 2.08
PASS_TARGET_MIN = 60.0
PASS_MAX_MIN = 90.0
DEFAULT_MAX_CELLS = 84
BASIS = ("lineage 3 gen 0 rehearsal shifts (runs/lineage-3/events.jsonl): Isaac 2,328 lane-min / 427 cells, MuJoCo "
         "337 / 162; full pass = max_cells orders x 2 libraries; target pass 60 min, starved above 90 min")


def iso(t: float | None = None) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() if t is None else t))


def train_scenarios(exam: dict) -> list[str]:
    return [f"{exam['task']}/{c}/{p}" for c in exam["conditions"] for p in exam["profiles"]]


def pass_orders(exam: dict, max_cells: int = DEFAULT_MAX_CELLS) -> tuple[int, int]:
    """(Isaac orders, MuJoCo orders) of a full rehearsal pass: the train cells (scenarios x train_reps), at most
    max_cells of them, split by the exam's routing exactly as the lane runner splits them (L2 off)."""
    if str(REPO) not in sys.path:
        sys.path.insert(0, str(REPO))
    from stage import routing  # noqa: PLC0415

    reps = int((exam.get("seeds") or {}).get("train_reps") or len((exam.get("seeds") or {}).get("train") or []) or 1)
    sc = train_scenarios(exam)
    mj = sum(1 for s in sc if routing.route_scenario(s, False, exam.get("routing")) == "mujoco") * reps
    total = len(sc) * reps
    scale = min(1.0, max_cells / total) if total else 1.0
    mj_n = round(mj * scale)
    return round(total * scale) - mj_n, mj_n


def build(exam: dict, candidates: int = 3, achievable: int | None = None, max_cells: int = DEFAULT_MAX_CELLS,
          campaign: str = CAMPAIGN, now: float | None = None, source: str = "") -> dict:
    isaac, mj = pass_orders(exam, max_cells)
    per = max(1, math.ceil(2 * isaac * ISAAC_CELL_MIN / PASS_TARGET_MIN))
    per_min = max(1, math.ceil(2 * isaac * ISAAC_CELL_MIN / PASS_MAX_MIN))
    nights = max(1, int(candidates) * max(1, int(exam.get("nights") or 1)))
    need = nights * per
    planned = need if achievable is None else max(0, min(need, int(achievable)))
    nights_max = max(1, min(nights, planned // per_min))
    mj_per = math.ceil(2 * mj * MJ_CELL_MIN / PASS_TARGET_MIN) if mj else 0
    why = (f"{nights} nights in flight x {per} Isaac lanes a night (full pass {2 * isaac} Isaac cells x "
           f"{ISAAC_CELL_MIN} lane-min in {PASS_TARGET_MIN:.0f} min) = {need}; spot reachable today "
           f"{'unknown' if achievable is None else achievable}; nights_max {nights_max} (a night is starved below "
           f"{per_min} lanes)")
    return {"campaign": campaign, "planned_lanes": planned, "lanes_needed": need, "lanes_per_night": per,
            "lanes_per_night_min": per_min, "nights_in_flight": nights, "nights_max": nights_max,
            "achievable_spot_lanes": achievable, "pass_orders": {"isaac": isaac, "mujoco": mj, "max_cells": max_cells},
            "mujoco_lanes_needed": nights * mj_per, "basis": BASIS, "set_by": "lineages (D63 capacity plan)",
            "at": iso(now), "why": why, **({"achievable_source": source} if source else {})}


def fleet_reach(campaign: str, lanes: int, cwd: Path = REPO, timeout: int = 420) -> tuple[int | None, str]:
    """Isaac lanes the campaign can have on spot today: its running lanes + what `fleet plan` (read-only) would start
    or launch toward `lanes`. (None, why) when the plan cannot be read."""
    try:
        r = subprocess.run([sys.executable, "-m", "fleet", "plan", "--campaign", campaign, "--lanes", str(lanes),
                            "--hours", "4", "--json"], cwd=cwd, capture_output=True, text=True, timeout=timeout,
                           stdin=subprocess.DEVNULL, env={**os.environ, "AWS_PAGER": ""})
        d = json.loads(r.stdout[r.stdout.index("{"):])
        return int(d.get("lanes_existing") or 0) + int(d.get("lanes_planned") or 0), "fleet plan (spot)"
    except (subprocess.SubprocessError, ValueError, OSError) as e:
        return None, f"fleet plan failed: {e!r}"[:200]


def live_lanes(status: dict, campaign: str) -> int:
    """Lanes of the campaign's running, ready boxes (fleet status.json; the same count scripts/capacity_check.py uses)."""
    return sum(int(b.get("lanes") or 0) for b in status.get("boxes") or []
               if b.get("campaign") == campaign and b.get("state") == "running" and b.get("ready"))


def max_cells_of(recipe: Path) -> int:
    try:
        return int(json.loads(recipe.read_text()).get("max_cells") or DEFAULT_MAX_CELLS)
    except (OSError, ValueError, TypeError, AttributeError):
        return DEFAULT_MAX_CELLS


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("n", type=int)
    ap.add_argument("--candidates", type=int, default=3)
    ap.add_argument("--campaign", default=CAMPAIGN)
    ap.add_argument("--no-fleet", action="store_true", help="skip `fleet plan` (achievable unknown)")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    exam_p = REPO / "pack" / "exams" / f"lineage-{a.n}.json"
    exam = json.loads(exam_p.read_text())
    mc = max_cells_of(REPO / "jane" / "skills" / "crystallizer" / "recipe.json")
    need = build(exam, a.candidates, None, mc, a.campaign)["lanes_needed"]
    reach, src = (None, "") if a.no_fleet else fleet_reach(a.campaign, need)
    plan = build(exam, a.candidates, reach, mc, a.campaign, source=src)
    print(json.dumps(plan, indent=1) if a.json else "\n".join(f"{k}: {v}" for k, v in plan.items()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
