#!/usr/bin/env python3
"""jh-l13-nightcap: lineage 12's measured night walls (read-only) -> numbers for research/L13/variance-plan.md.

Reads runs/lineage-12/events.jsonl only (dream-started / dream-finished / rehearsal-started / rehearsal-repeats-started
/ rehearsal-finished / rehearsal-cutoff / note resume / night-void / capacity-incident) and state.json-free labels from
gens/gen-*/required.json. Numbers only (no task ids, packages, lanes). Writes out/walls.json and prints tables.
"""
import glob
import json
import math
import statistics as st
from datetime import datetime
from pathlib import Path

LIN = Path("/data/jane-hegemon/runs/lineage-12")
OUT = Path(__file__).resolve().parent / "out"


def ts(s):
    return datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").timestamp()


def arm_of(cid):
    if cid.startswith("g0-"):
        return "champion"
    for p in glob.glob(str(LIN / "gens/gen-*/required.json")):
        for c in (json.load(open(p)).get("candidates") or []):
            if c.get("id") == cid:
                return "null" if "null" in (c.get("label") or "") else "candidate"
    return "candidate"


def pct(xs, q):
    """Linear-interpolated percentile (numpy 'linear', type 7)."""
    xs = sorted(xs)
    if not xs:
        return None
    h = (len(xs) - 1) * q
    lo, hi = math.floor(h), math.ceil(h)
    return xs[lo] + (xs[hi] - xs[lo]) * (h - lo)


def main():
    nights = {}   # (cand, night) -> dict
    caps = []
    for line in open(LIN / "events.jsonl"):
        if '"event"' not in line:
            continue
        try:
            e = json.loads(line)
        except ValueError:
            continue
        ev = e.get("event")
        key = (e.get("candidate"), e.get("night"))
        if ev == "dream-started":
            nights[key] = {"cand": key[0], "night": key[1], "gen": e.get("gen"), "start": ts(e["ts"]),
                           "cap_min": e.get("night_max_min"), "reh": [], "resume": None, "cut": []}
        elif ev in ("rehearsal-started", "rehearsal-repeats-started", "rehearsal-finished", "rehearsal-cutoff") and key in nights:
            n = nights[key]
            if ev == "rehearsal-started":
                n["reh"].append({"n": e.get("n"), "t0": ts(e["ts"]) - n["start"], "orders": e.get("orders")})
            elif ev == "rehearsal-repeats-started":
                for r in n["reh"]:
                    if r["n"] == e.get("n"):
                        r["rep_t0"] = ts(e["ts"]) - n["start"]
                        r["rep_orders"] = e.get("orders")
            else:
                for r in n["reh"]:
                    if r["n"] == e.get("n"):
                        r["t1"] = ts(e["ts"]) - n["start"]
                        r["wall_s"] = e.get("wall_s")
                        r["status"] = "cutoff" if ev == "rehearsal-cutoff" else "ok"
                        if ev == "rehearsal-cutoff":
                            r["repeats"] = e.get("repeats")
                            r["first_pass"] = e.get("first_pass")
                            n["cut"].append(r["n"])
        elif ev == "note" and e.get("actor") == "night" and key in nights and e.get("resume"):
            nights[key]["resume"] = e["resume"].get("at_min")
        elif ev == "dream-finished" and key in nights:
            n = nights[key]
            n.update(end=ts(e["ts"]), wall_min=e.get("wall_s", 0) / 60, shipped=e.get("shipped"),
                     rehearsals=e.get("rehearsals"), rehearsals_cut=e.get("rehearsals_cut"), reason=e.get("reason"),
                     finished=e["ts"])
        elif ev == "capacity-incident":
            caps.append(e)
    rows = sorted((n for n in nights.values() if "wall_min" in n), key=lambda n: n["start"])
    for n in rows:
        n["arm"] = arm_of(n["cand"])
        n["last_reh_end_min"] = max([r.get("t1", 0) for r in n["reh"]] or [0]) / 60
        n["jane_tail_min"] = n["wall_min"] - n["last_reh_end_min"] if n["reh"] else n["wall_min"]
        n["first_reh_start_min"] = (n["reh"][0]["t0"] / 60) if n["reh"] else None
    W = [n["wall_min"] for n in rows]
    full = [n["wall_min"] for n in rows if n["rehearsals"]]   # nights with >= 1 rehearsal (not the 2 early-ended)
    g0 = [n["wall_min"] for n in rows if n["gen"] == 0 and n["rehearsals"]]
    g1 = [n["wall_min"] for n in rows if n["gen"] == 1 and n["rehearsals"]]
    reh = [r for n in rows for r in n["reh"] if r.get("status") == "ok"]
    rw = [r["wall_s"] / 60 for r in reh]

    def summ(xs):
        return {"n": len(xs), "mean": st.mean(xs), "sd": st.stdev(xs) if len(xs) > 1 else 0, "p50": pct(xs, .5),
                "p75": pct(xs, .75), "p90": pct(xs, .9), "p95": pct(xs, .95), "max": max(xs), "min": min(xs)}

    out = {"nights": [{k: n.get(k) for k in ("gen", "arm", "night", "cap_min", "wall_min", "rehearsals", "rehearsals_cut",
                                             "shipped", "first_reh_start_min", "last_reh_end_min", "jane_tail_min",
                                             "resume", "finished")} | {"reh": n["reh"]} for n in rows],
           "all": summ(W), "with_rehearsal": summ(full), "g0": summ(g0), "g1": summ(g1), "rehearsal_wall_min": summ(rw)}
    # each rehearsal's end offset; 'needed' end for a cut rehearsal = its start + the median full-rehearsal wall of
    # rehearsals with repeats (a cut rehearsal was always cut inside its repeats round)
    rep_walls = [r["wall_s"] / 60 for r in reh if r.get("rep_t0") is not None]
    rep_round = [(r["t1"] - r["rep_t0"]) / 60 for r in reh if r.get("rep_t0") is not None]
    out["repeat_round_min"] = summ(rep_round)
    out["rehearsal_with_repeats_min"] = summ(rep_walls)
    # counterfactual caps: a night "reaches" cap C if its wall (as run, under 120) or its needed end exceeds C
    cf = {}
    for C in (90, 100, 105, 110, 115, 120, 125, 130, 135, 140, 150, 160, 180):
        hit, cutn = 0, 0
        for n in rows:
            ends = []
            for r in n["reh"]:
                if r.get("status") == "ok":
                    ends.append(r["t1"] / 60)
                elif r.get("status") == "cutoff":
                    # needed = repeats round start + p90 repeat round wall (pessimistic for the cut)
                    ends.append((r.get("rep_t0", r["t0"]) / 60) + pct(rep_round, .9))
            cut_here = sum(1 for x in ends if x > C)
            cutn += cut_here
            hit += 1 if cut_here else 0
        cf[C] = {"nights_with_a_cut": hit, "rehearsals_cut": cutn}
    out["counterfactual"] = cf
    out["capacity_incidents_during_nights"] = sum(1 for c in caps if c.get("state") == "started" and c.get("nights_running"))
    OUT.mkdir(exist_ok=True)
    (OUT / "walls.json").write_text(json.dumps(out, indent=1, default=str))
    print("gen arm night wall reh cut ship first_reh last_reh_end tail resume")
    for n in rows:
        print(f"{n['gen']} {n['arm']:9s} {n['night']:>2} {n['wall_min']:6.1f} {n['rehearsals']} {n['rehearsals_cut']} "
              f"{'y' if n['shipped'] else 'n'} {n['first_reh_start_min'] or 0:5.1f} {n['last_reh_end_min']:6.1f} "
              f"{n['jane_tail_min']:5.1f} {n['resume']}")
    for k in ("all", "with_rehearsal", "g0", "g1", "rehearsal_wall_min", "repeat_round_min", "rehearsal_with_repeats_min"):
        print(k, {a: (round(b, 1) if isinstance(b, float) else b) for a, b in out[k].items()})
    print("counterfactual", cf)
    print("capacity incidents started while a night ran:", out["capacity_incidents_during_nights"])


if __name__ == "__main__":
    main()
