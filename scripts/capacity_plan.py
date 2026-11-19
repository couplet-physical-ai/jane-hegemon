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
- the cached baseline counts once (D64, approved Nov 19): a pass's "old" side is the lineage's base library, L2 off,
  in one shared cache per lineage (stage/round.py `shared_cells`, `run/shared/rehearse-base-<sha>.json`, keyed by
  cell). Every round starts from that base library, so the baseline cells run once, in gen 0's first passes, and every
  later pass of every night reads them: a night's pass costs the new library's orders only (`baseline_cached`, the
  default; False = the D63 count, both libraries). Gen 0 has one candidate (2 nights), so its one-off baseline fits in
  the pool sized for 6 nights.

On-demand fill (D64, lineage 4+; the plan's pre-registered `on_demand` block: {lanes_target, usd_h_cap_extra,
regions}): the fleet aims at lanes_target (>= the nights' need; the lanes beyond it serve dev), spot first
(lanes_spot), then on-demand G in `regions` only (lanes_on_demand), whose list price never exceeds usd_h_cap_extra $/h
above the spot pool, within today's on-demand quota headroom (never a quota request); planned_lanes = lanes_spot +
lanes_on_demand. Without the block: exactly the D63 plan.
With `lanes_floor` in the block (overseer, Nov 19): on-demand fills only up to the floor (the lineage's lane minimum),
never toward lanes_target: lanes_on_demand = min(lanes_floor - lanes_spot, what on-demand reaches) when spot falls short
of the floor, else 0; spot still aims at lanes_target. The warm pool (scripts/lineages.py keep_warm) adds on-demand only
while the live lanes are under the floor and releases idle on-demand boxes once spot keeps the floor.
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
OD_REGIONS = ("us-east-1", "us-east-2")   # D64: on-demand fill only here (the devbox and the gateway tunnel's side)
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
    from stage import rehearsalroute, routing  # noqa: PLC0415

    reps = int((exam.get("seeds") or {}).get("train_reps") or len((exam.get("seeds") or {}).get("train") or []) or 1)
    sc = train_scenarios(exam)
    rt = rehearsalroute.routing_for(exam, rehearsalroute.PHASE)   # night.rehearsal_backend "isaac": every order on Isaac
    mj = sum(1 for s in sc if routing.route_scenario(s, False, rt) == "mujoco") * reps
    total = len(sc) * reps
    scale = min(1.0, max_cells / total) if total else 1.0
    mj_n = round(mj * scale)
    return round(total * scale) - mj_n, mj_n


def build(exam: dict, candidates: int = 3, achievable: int | None = None, max_cells: int = DEFAULT_MAX_CELLS,
          campaign: str = CAMPAIGN, now: float | None = None, source: str = "", od: dict | None = None,
          od_reach: dict | None = None, baseline_cached: bool = True) -> dict:
    """`od` (D64): the pre-registered on-demand block {lanes_target, usd_h_cap_extra, regions}; `od_reach`: what
    `fleet plan --on-demand-ok --od-max-usd-h` reached today {lanes_on_demand, usd_h_on_demand} (None: unknown).
    `baseline_cached`: a pass costs the new library's orders only (the baseline is the lineage's shared cache)."""
    isaac, mj = pass_orders(exam, max_cells)
    libs = 1 if baseline_cached else 2
    per = max(1, math.ceil(libs * isaac * ISAAC_CELL_MIN / PASS_TARGET_MIN))
    per_min = max(1, math.ceil(libs * isaac * ISAAC_CELL_MIN / PASS_MAX_MIN))
    nights = max(1, int(candidates) * max(1, int(exam.get("nights") or 1)))
    need = nights * per
    extra: dict = {}
    if od:
        target = max(need, int(od.get("lanes_target") or need))
        spot = target if achievable is None else max(0, min(target, int(achievable)))
        cap = float(od.get("usd_h_cap_extra") or 0)
        floor = od.get("lanes_floor")
        fill_to = target if floor is None else max(0, min(target, int(floor)))
        od_lanes = max(0, min(fill_to - spot, int((od_reach or {}).get("lanes_on_demand") or 0))) if cap > 0 else 0
        planned = spot + od_lanes
        extra = {"lanes_target": target, "lanes_spot": spot, "lanes_on_demand": od_lanes, "usd_h_cap_extra": cap,
                 **({"od_floor": fill_to} if floor is not None else {}),
                 "usd_h_on_demand": round(float((od_reach or {}).get("usd_h_on_demand") or 0), 3) if od_lanes else 0.0,
                 "od_regions": list(od.get("regions") or OD_REGIONS)}
    else:
        planned = need if achievable is None else max(0, min(need, int(achievable)))
    nights_max = max(1, min(nights, planned // per_min))
    mj_per = math.ceil(libs * mj * MJ_CELL_MIN / PASS_TARGET_MIN) if mj else 0
    why = (f"{nights} nights in flight x {per} Isaac lanes a night (full pass {libs * isaac} Isaac cells"
           f"{' (the baseline cached once)' if baseline_cached else ''} x "
           f"{ISAAC_CELL_MIN} lane-min in {PASS_TARGET_MIN:.0f} min) = {need}; spot reachable today "
           f"{'unknown' if achievable is None else achievable}; nights_max {nights_max} (a night is starved below "
           f"{per_min} lanes)")
    if od:
        why += (f"; on-demand fill (D64): target {extra['lanes_target']}"
                f"{', on-demand only up to the floor %d' % extra['od_floor'] if 'od_floor' in extra else ''}, spot {extra['lanes_spot']} + on-demand "
                f"{extra['lanes_on_demand']} (${extra['usd_h_on_demand']}/h, cap ${extra['usd_h_cap_extra']:g}/h, "
                f"{'/'.join(extra['od_regions'])})")
    return {"campaign": campaign, "planned_lanes": planned, "lanes_needed": need, "lanes_per_night": per,
            "lanes_per_night_min": per_min, "nights_in_flight": nights, "nights_max": nights_max,
            "achievable_spot_lanes": achievable, "pass_orders": {"isaac": isaac, "mujoco": mj, "max_cells": max_cells},
            "baseline_cached": bool(baseline_cached),
            "mujoco_lanes_needed": nights * mj_per, **extra, "basis": BASIS,
            "set_by": "lineages (D63 capacity plan" + (" + D64 on-demand fill)" if od else ")"),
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


def fleet_reach_od(campaign: str, lanes: int, cap: float, regions=OD_REGIONS, cwd: Path = REPO,
                   timeout: int = 420) -> tuple[int | None, dict | None, str]:
    """D64: (spot-reachable lanes, {lanes_on_demand, usd_h_on_demand}, source) toward `lanes` with the on-demand fill:
    one read-only `fleet plan --on-demand-ok --od-max-usd-h cap --od-region ...`; spot first, on-demand within the
    cap. (None, None, why) when the plan cannot be read."""
    try:
        r = subprocess.run([sys.executable, "-m", "fleet", "plan", "--campaign", campaign, "--lanes", str(lanes),
                            "--hours", "4", "--on-demand-ok", "--od-max-usd-h", f"{float(cap):g}",
                            *[x for reg in regions for x in ("--od-region", reg)], "--json"],
                           cwd=cwd, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL,
                           env={**os.environ, "AWS_PAGER": ""})
        d = json.loads(r.stdout[r.stdout.index("{"):])
        od = int(d.get("lanes_on_demand_planned") or 0) + int(d.get("lanes_on_demand_existing") or 0)
        total = int(d.get("lanes_existing") or 0) + int(d.get("lanes_planned") or 0)
        return total - od, {"lanes_on_demand": od, "usd_h_on_demand": float(d.get("od_usd_h") or 0)}, \
            f"fleet plan (spot + on-demand <= ${float(cap):g}/h in {'/'.join(regions)})"
    except (subprocess.SubprocessError, ValueError, OSError) as e:
        return None, None, f"fleet plan failed: {e!r}"[:200]


def od_boxes(status: dict, campaign: str, fleet_state: dict | None = None) -> list[dict]:
    """The campaign's running on-demand boxes (fleet status.json `lifecycle`), newest (last started) first: the start
    time from fleet state.json `boxes[id].last_start_at` / `launched_at` when given."""
    recs = (fleet_state or {}).get("boxes") or {}

    def started(b: dict) -> float:
        r = recs.get(b.get("id")) or {}
        return float(r.get("last_start_at") or r.get("launched_at") or b.get("launched_at") or 0)
    return sorted((b for b in status.get("boxes") or [] if b.get("campaign") == campaign and b.get("state") == "running"
                   and b.get("lifecycle") == "on-demand"), key=lambda b: -started(b))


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
    od = (json.loads(p.read_text()).get("on_demand") if (p := REPO / f"lineages/lineage-{a.n}/capacity-plan.json").exists()
          else None)
    need = build(exam, a.candidates, None, mc, a.campaign, od=od)
    target = need.get("lanes_target") or need["lanes_needed"]
    odr = None
    if a.no_fleet:
        reach, src = None, ""
    elif od:
        reach, odr, src = fleet_reach_od(a.campaign, target, float(od.get("usd_h_cap_extra") or 0),
                                         tuple(od.get("regions") or OD_REGIONS))
    else:
        reach, src = fleet_reach(a.campaign, target)
    plan = build(exam, a.candidates, reach, mc, a.campaign, source=src, od=od, od_reach=odr)
    print(json.dumps(plan, indent=1) if a.json else "\n".join(f"{k}: {v}" for k, v in plan.items()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
