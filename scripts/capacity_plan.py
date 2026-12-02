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

On-demand fill (D64, lineage 4+; the plan's pre-registered `on_demand` block: {lanes_target, regions, lanes_floor}):
the fleet aims at lanes_target (>= the nights' need; the lanes beyond it serve dev), spot first (lanes_spot), then
on-demand G in `regions` only (lanes_on_demand), cheapest per lane first, within today's on-demand quota headroom
(never a quota request); planned_lanes = lanes_spot + lanes_on_demand. No dollar cap (D101: no budget; an old block's
`usd_h_cap_extra` is ignored). Without the block: exactly the D63 plan.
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
    """`od` (D64): the pre-registered on-demand block {lanes_target, regions, lanes_floor}; `od_reach`: what
    `fleet plan --on-demand-ok --od-region ...` reached today {lanes_on_demand, usd_h_on_demand} (None: unknown).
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
        floor = od.get("lanes_floor")
        fill_to = target if floor is None else max(0, min(target, int(floor)))
        od_lanes = max(0, min(fill_to - spot, int((od_reach or {}).get("lanes_on_demand") or 0)))
        planned = spot + od_lanes
        extra = {"lanes_target": target, "lanes_spot": spot, "lanes_on_demand": od_lanes,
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
                f"{extra['lanes_on_demand']} ({'/'.join(extra['od_regions'])})")
    return {"campaign": campaign, "planned_lanes": planned, "lanes_needed": need, "lanes_per_night": per,
            "lanes_per_night_min": per_min, "nights_in_flight": nights, "nights_max": nights_max,
            "achievable_spot_lanes": achievable, "pass_orders": {"isaac": isaac, "mujoco": mj, "max_cells": max_cells},
            "baseline_cached": bool(baseline_cached),
            "mujoco_lanes_needed": nights * mj_per, **extra, "basis": BASIS,
            "set_by": "lineages (D63 capacity plan" + (" + D64 on-demand fill)" if od else ")"),
            "at": iso(now), "why": why, **({"achievable_source": source} if source else {})}


# ---- the night model from the exam's day shape and measured rehearsal numbers, and the wave-fit check (lineage 12 on;
# jh-l11-g0-rerun, Nov 25). build() above keeps the D63 night model (24 orders, no repeats, 5.45 lane-min) so the
# capacity.json of a running or restarted lineage does not change; this model is what a freeze should be checked with.
MEASURED = {   # lineage 11 generation 0, 12 nights (diag/l11-g0-nights-void.md sections 1-2b)
    "orders_per_night": 65.2,          # first-pass orders Jane sent, mean of 12 nights (55-84; the recipe allows 84)
    "discordant_share": 190 / 782,     # first-pass orders the two libraries disagreed on (repeated on both, D34)
    "lane_min_per_cell": {"4500": 96 / 10.3},   # all-in, 96 RTX PRO 4500 lanes finished 10.3 cells/min (9.32)
    "send_min": 25.0,                  # the median first send (+22 .. +31 min after the night's start)
    "tail_min": 15.0,                  # the repeat tail kept back from the cap
    "source": "lineage 11 g0 (Nov 25): 1,665 valid rehearsal rows; diag/l11-g0-nights-void.md",
}
FIT_MARGIN = 0.25   # the overseer's ruling (Nov 25): waves with at least 25 % margin


def day_orders(exam: dict) -> int:
    """The day's work orders (stage/round.py train_cells: the known task's scenarios x train_reps + the graduated
    tasks' train cells, D44): what Jane can pick a rehearsal from."""
    if str(REPO) not in sys.path:
        sys.path.insert(0, str(REPO))
    from stage import firsttime as FT  # noqa: PLC0415
    n = int((exam.get("seeds") or {}).get("train_reps") or len((exam.get("seeds") or {}).get("train") or []) or 1)
    out = len(train_scenarios(exam)) * n
    grad = FT.graduated_scenarios(exam)
    if grad:
        out += len(FT.graduated_cells(exam, "train", grad, lambda _s: n))
    return out


def night_model(exam: dict, max_cells: int = DEFAULT_MAX_CELLS, measured: dict | None = None,
                orders: float | None = None, baseline_cached: bool = True) -> dict:
    """Rehearsal cells one night sends and what one cell costs on the rehearsal GPU kind. orders: `orders` if given,
    else min(the measured mean, the recipe's max_cells, the day's orders); first pass = orders on the new library (+
    orders on the old one unless the baseline is cached, D64); repeats = discordant orders x the exam's
    night.rerun_discordant x 2 libraries (D34)."""
    m = {**MEASURED, **(measured or {})}
    gk = exam.get("gpu_kinds") or {}
    kind = str((gk.get("rehearsal") or {}).get("kind") or gk.get("default") or "4500") if isinstance(gk, dict) else "4500"
    reps = int((exam.get("night") or {}).get("rerun_discordant") or 0)
    day = day_orders(exam)
    o = float(orders) if orders is not None else min(float(m["orders_per_night"]), float(max_cells), float(day))
    first = o * (1 if baseline_cached else 2)
    rep = o * float(m["discordant_share"]) * reps * 2
    lmpc = (m["lane_min_per_cell"] or {}).get(kind) or max((m["lane_min_per_cell"] or {}).values() or [ISAAC_CELL_MIN])
    return {"orders": round(o, 1), "day_orders": day, "first_pass_cells": round(first, 1), "repeat_cells": round(rep, 1),
            "cells": round(first + rep, 1), "repeats": reps, "discordant_share": round(float(m["discordant_share"]), 3),
            "kind": kind, "lane_min_per_cell": round(float(lmpc), 2), "send_min": float(m["send_min"]),
            "tail_min": float(m["tail_min"]), "source": m["source"]}


def wave_fit(model: dict, nights_at_once: int, lanes: int, cap_min: float = 120.0, margin: float = FIT_MARGIN) -> dict:
    """Does a wave of `nights_at_once` nights fit its rehearsals on `lanes` lanes of the rehearsal kind inside the night
    cap with `margin`? Window = cap - the first send - the repeat tail; need = nights x cells x lane-min per cell /
    lanes. -> {ok, margin, need_min, window_min, largest_wave (the most nights at once that still fit)}."""
    window = float(cap_min) - model["send_min"] - model["tail_min"]
    per = model["cells"] * model["lane_min_per_cell"] / max(1, int(lanes))

    def m_of(k: int) -> float:
        return window / (k * per) - 1 if k * per > 0 else float("inf")
    k_max = 0
    while k_max < 1000 and m_of(k_max + 1) >= margin:
        k_max += 1
    mk = m_of(int(nights_at_once))
    return {"ok": mk >= margin, "nights_at_once": int(nights_at_once), "lanes": int(lanes), "margin": round(mk, 3),
            "need_min": round(int(nights_at_once) * per, 1), "window_min": round(window, 1), "largest_wave": k_max,
            "required_margin": margin}


def exam_cap_min(exam: dict, default: float = 120.0) -> float:
    """The night cap the wave fit uses: the exam's night.cap_min (lineage 13+, Amendment 13; night/run.py night_cap_min)
    when present, else `default` (the seed recipe's night_max_min, 120): every exam through lineage 12 as before."""
    v = (exam.get("night") or {}).get("cap_min") if isinstance(exam.get("night"), dict) else None
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else float(default)


def fit_lines(exam: dict, nights_at_once: int, lanes: int, max_cells: int = DEFAULT_MAX_CELLS,
              cap_min: float | None = None, **kw) -> tuple[bool, list[str]]:
    """`cap_min` None: the exam's cap (exam_cap_min)."""
    cap_min = exam_cap_min(exam) if cap_min is None else float(cap_min)
    model = night_model(exam, max_cells, **kw)
    f = wave_fit(model, nights_at_once, lanes, cap_min)
    lines = [f"night model: {model['orders']} orders ({model['day_orders']} in the day, max {max_cells}), "
             f"{model['first_pass_cells']} first-pass + {model['repeat_cells']} repeat cells = {model['cells']} cells, "
             f"{model['lane_min_per_cell']} lane-min a cell on the {model['kind']} kind ({model['source']})",
             f"wave fit: {f['nights_at_once']} nights at once on {f['lanes']} lanes need {f['need_min']} min of a "
             f"{f['window_min']}-min window (cap {cap_min:g} - send {model['send_min']:g} - tail {model['tail_min']:g}): "
             f"margin {f['margin'] * 100:.0f} % (required {f['required_margin'] * 100:.0f} %) -> "
             f"{'FITS' if f['ok'] else 'DOES NOT FIT'}; the largest wave that fits: {f['largest_wave']}"]
    return f["ok"], lines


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


def fleet_reach_od(campaign: str, lanes: int, regions=OD_REGIONS, cwd: Path = REPO,
                   timeout: int = 420) -> tuple[int | None, dict | None, str]:
    """D64: (spot-reachable lanes, {lanes_on_demand, usd_h_on_demand}, source) toward `lanes` with the on-demand fill:
    one read-only `fleet plan --on-demand-ok --od-region ...`; spot first, then on-demand within the quota headroom
    (no dollar cap, D101). (None, None, why) when the plan cannot be read."""
    try:
        r = subprocess.run([sys.executable, "-m", "fleet", "plan", "--campaign", campaign, "--lanes", str(lanes),
                            "--hours", "4", "--on-demand-ok",
                            *[x for reg in regions for x in ("--od-region", reg)], "--json"],
                           cwd=cwd, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL,
                           env={**os.environ, "AWS_PAGER": ""})
        d = json.loads(r.stdout[r.stdout.index("{"):])
        od = int(d.get("lanes_on_demand_planned") or 0) + int(d.get("lanes_on_demand_existing") or 0)
        total = int(d.get("lanes_existing") or 0) + int(d.get("lanes_planned") or 0)
        return total - od, {"lanes_on_demand": od, "usd_h_on_demand": float(d.get("od_usd_h") or 0)}, \
            f"fleet plan (spot + on-demand in {'/'.join(regions)})"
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
    ap.add_argument("--fit", type=int, metavar="NIGHTS", help="only the wave-fit check: NIGHTS at once (exit 1: does not "
                    "fit the rehearsal lanes inside the night cap with 25 %% margin; prints the largest wave that does)")
    ap.add_argument("--lanes", type=int, default=96, help="with --fit: lanes of the rehearsal kind (default 96)")
    ap.add_argument("--cap-min", type=float, default=None, help="with --fit: the night cap (default: the exam's "
                    "night.cap_min, else 120 = the seed recipe's night_max_min)")
    ap.add_argument("--send-min", type=float, default=None, help="with --fit: the first send (default: measured median 25)")
    a = ap.parse_args(argv)
    exam_p = REPO / "pack" / "exams" / f"lineage-{a.n}.json"
    exam = json.loads(exam_p.read_text())
    mc = max_cells_of(REPO / "jane" / "skills" / "crystallizer" / "recipe.json")
    if a.fit is not None:
        ok, lines = fit_lines(exam, a.fit, a.lanes, mc, a.cap_min,
                              measured={"send_min": a.send_min} if a.send_min is not None else None)
        print("\n".join(lines))
        return 0 if ok else 1
    od = (json.loads(p.read_text()).get("on_demand") if (p := REPO / f"lineages/lineage-{a.n}/capacity-plan.json").exists()
          else None)
    need = build(exam, a.candidates, None, mc, a.campaign, od=od)
    target = need.get("lanes_target") or need["lanes_needed"]
    odr = None
    if a.no_fleet:
        reach, src = None, ""
    elif od:
        reach, odr, src = fleet_reach_od(a.campaign, target, tuple(od.get("regions") or OD_REGIONS))
    else:
        reach, src = fleet_reach(a.campaign, target)
    plan = build(exam, a.candidates, reach, mc, a.campaign, source=src, od=od, od_reach=odr)
    print(json.dumps(plan, indent=1) if a.json else "\n".join(f"{k}: {v}" for k, v in plan.items()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
