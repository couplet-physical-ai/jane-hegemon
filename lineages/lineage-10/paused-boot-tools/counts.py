"""Per run: success, strict, and the controls layer's events, from each cell's result.json + episode.log.
    python3 counts.py DIR [DIR ...]       (a run dir holding */result.json somewhere below)
    python3 counts.py --pairs A B         (paired flips on cells valid in both, keyed condition/profile/seed)"""
import json
import re
import sys
from pathlib import Path

PAT = {"capacity_trip": re.compile(r"capacity trip on joint(\d)"), "thermal_trip": re.compile(r"thermal trip on joint(\d)"),
       "precheck_refused": re.compile(r"capacity check failed|'capacity_ok': False"),
       "timeout_stall": re.compile(r"trajectory timeout")}


def cell(f: Path) -> dict:
    r = json.loads(f.read_text())
    log = (f.parent / "episode.log").read_text(errors="replace") if (f.parent / "episode.log").exists() else ""
    ev = {k: len(p.findall(log)) for k, p in PAT.items()}
    joints = {k: sorted(set(p.findall(log))) for k, p in PAT.items() if k.endswith("trip")}
    ct = r.get("capacity_trips") or {}
    tr = f.parent / "trace.json"
    peak = {"left": [0.0] * 6, "right": [0.0] * 6}
    at_ceiling = over_monitor = 0
    fails = []
    if tr.exists():
        T = json.loads(tr.read_text())
        for fr in T.get("exec") or []:
            for s in ("left", "right"):
                tau = fr.get(f"{s}_tau") or [0.0] * 6
                peak[s] = [max(a, abs(b)) for a, b in zip(peak[s], tau)]
                at_ceiling += any(abs(x) >= 27.5 for x in tau[:3]) or any(abs(x) >= 9.8 for x in tau[3:])
                over_monitor += bool((fr.get("over_peak") or {}).get(s))
        for e in T.get("events") or []:
            js = json.dumps(e)
            if "trip" in js or "timeout" in js or "capacity check failed" in js or e.get("event", "").endswith("_failed"):
                fails.append(js[:240])
        for k, pt in PAT.items():
            ev_k = sum(len(pt.findall(x)) for x in fails)
            log += "\n" * 0
            if ev_k:
                log += "\n" + "\n".join(fails)
                break
    key = f"{r.get('condition') or 'nominal'}/{(r.get('jh') or {}).get('profile') or r.get('profile') or ''}/s{r.get('seed')}"
    out_extra = {"peak_tau": {s: [round(x, 2) for x in v] for s, v in peak.items()}, "frames_at_ceiling": at_ceiling,
                 "frames_over_monitor_peak": over_monitor, "failed_events": fails[:6]}
    ev = {k: len(p.findall(log)) for k, p in PAT.items()}
    return {**out_extra, "key": key, "valid": r.get("valid"), "success": bool(r.get("success")), "strict": bool(r.get("success_strict")),
            "mode": r.get("failure_mode"), "reason": (r.get("robot_reason") or "")[:120], "monitor_trips": sum(int(v or 0) for v in ct.values() if isinstance(v, (int, float))),
            "tq": r.get("peak_torque_ratio_max"), "dq": r.get("peak_speed_ratio_max"), **ev, "trip_joints": joints}


def rows(d: str) -> dict:
    return {c["key"]: c for c in (cell(f) for f in sorted(Path(d).rglob("result.json")))}


def summary(d: str) -> dict:
    rs = rows(d)
    v = [r for r in rs.values() if r["valid"]]
    s = {"dir": d, "cells": len(rs), "valid": len(v), "success": sum(r["success"] for r in v), "strict": sum(r["strict"] for r in v),
         "cells_with_monitor_trip": sum(1 for r in v if r["monitor_trips"]),
         **{f"cells_with_{k}": sum(1 for r in v if r[k]) for k in PAT}, **{f"events_{k}": sum(r[k] for r in v) for k in PAT},
         "peak_torque_ratio_max": max([r["tq"] or 0 for r in v] or [0]), "peak_speed_ratio_max": max([r["dq"] or 0 for r in v] or [0]),
         "trip_joints": sorted({j for r in v for js in r["trip_joints"].values() for j in js}),
         "peak_tau_per_joint": {s: [max(r["peak_tau"][s][j] for r in v) if v else 0 for j in range(6)] for s in ("left", "right")},
         "cells_with_frames_at_ceiling": sum(1 for r in v if r["frames_at_ceiling"]),
         "cells_with_frames_over_monitor_peak": sum(1 for r in v if r["frames_over_monitor_peak"]),
         "cells_with_failed_events": sum(1 for r in v if r["failed_events"]),
         "modes": {}}
    for r in v:
        s["modes"][r["mode"]] = s["modes"].get(r["mode"], 0) + 1
    return s


if __name__ == "__main__":
    a = sys.argv[1:]
    if a and a[0] == "--pairs":
        ra, rb = rows(a[1]), rows(a[2])
        ks = sorted(k for k in ra if k in rb and ra[k]["valid"] and rb[k]["valid"])
        print(json.dumps({"n": len(ks), "a": sum(ra[k]["success"] for k in ks), "b": sum(rb[k]["success"] for k in ks),
                          "a_only": [k for k in ks if ra[k]["success"] and not rb[k]["success"]],
                          "b_only": [k for k in ks if rb[k]["success"] and not ra[k]["success"]],
                          "strict_a": sum(ra[k]["strict"] for k in ks), "strict_b": sum(rb[k]["strict"] for k in ks)}, indent=1))
    else:
        for d in a:
            print(json.dumps(summary(d)))
