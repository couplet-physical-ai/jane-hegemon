"""stage.wallrates: derive (and merge) the per-scene apparatus rate table stage/wallcap_rates.json (exam key
`episode_wall`, stage/wallcap.py "Per-scene apparatus rate"; jh-l12-policy-clock, extends
scratch/jh-l12-timeout-split/derive_r.py from one global R to one row per scene).

    python -m stage.wallrates DIR [DIR ...] --source "<label>" [--out stage/wallcap_rates.json] [--replace] [--dry-run]

Each DIR is one FINISHED 480/64 episode dir from a FULL box (every lane busy: the load the cap must hold under; the
caller picks the dirs, this tool cannot see the load): result.json (wall_s, sim_s), episode.log, the call logs, and
spec.json in the dir or its parent (the cost runs keep it one level up). Per episode, as derive_r.py did:
  policy_s  = the planner's plan_ms + the "planners ready in X s" line (episode.log) + every end-of-policy call log's
              blocking latency (tasks/kit/wallbatch.py's classes: an async monitor and an injected row are not
              blocking; complete for a finished episode);
  rate      = (wall_s - policy_s) / sim_s   (apparatus wall s per sim s).
Per scene (stage/wallcap.py scene_keys: the task id), the row is the WORST rate x MARGIN (1.25, the cost gate's margin),
rounded UP to 0.01. Merge (default): a scene's existing row is kept when its worst rate is at least the new one, so
re-running with new dirs only ever raises a row; --replace writes the new rows alone. Read-only on the dirs; never fit
to an outcome (the rows come from finished runs' own clocks, not from how cuts were classified). Stdlib only.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

from stage import wallcap as WC
from tasks.kit import wallbatch as W


def _json(p: Path) -> dict | None:
    try:
        v = json.loads(p.read_text())
    except (OSError, ValueError):
        return None
    return v if isinstance(v, dict) else None


def measure(d: Path) -> dict | None:
    """One finished episode dir -> {scene, run, wall_s, sim_s, policy_s, rate}, None when it is not a usable run (no
    result, a cut or invalid row, no sim time, no scene)."""
    d = Path(d)
    res = _json(d / "result.json")
    spec = _json(d / "spec.json") or _json(d.parent / "spec.json") or {}
    if not res or res.get("timed_out") or res.get("valid") is False:
        return None
    try:
        wall, sim = float(res["wall_s"]), float(res["sim_s"])
    except (KeyError, TypeError, ValueError):
        return None
    keys = WC.scene_keys({**spec, "task": spec.get("task") or res.get("task")})
    if not keys or not sim > 0:
        return None
    log = W._read(d / "episode.log")
    plan = sum(float(x) for x in W._PLAN.findall(log)) / 1000.0
    ready = sum(float(x) for x in W._READY.findall(log))
    calls = 0.0
    for f in sorted(d.glob("*calls*.jsonl")):
        for ln in W._read(f).splitlines():
            try:
                r = json.loads(ln)
            except ValueError:
                continue
            if isinstance(r, dict):
                calls += W._call_wall_s(r)[0]
    pol = plan + ready + calls
    run = d.name if d.name != "ep" else d.parent.name
    return {"scene": keys[-1], "run": run, "wall_s": wall, "sim_s": sim, "policy_s": round(pol, 3),
            "rate": round((wall - pol) / sim, 3)}


def rows_of(ms: list[dict], source: str) -> dict:
    out: dict = {}
    for m in ms:
        r = out.setdefault(m["scene"], {"worst_rate": -1.0, "worst_run": None, "n": 0, "sources": [source]})
        r["n"] += 1
        if m["rate"] > r["worst_rate"]:
            r["worst_rate"], r["worst_run"] = m["rate"], m["run"]
    for r in out.values():
        r["r_app"] = math.ceil(r["worst_rate"] * WC.MARGIN * 100 - 1e-9) / 100.0
    return {k: {"r_app": v["r_app"], "worst_rate": v["worst_rate"], "worst_run": v["worst_run"], "n": v["n"],
                "sources": v["sources"]} for k, v in sorted(out.items())}


def merge(old: dict, new: dict) -> dict:
    out = {k: dict(v) for k, v in old.items()}
    for k, v in new.items():
        o = out.get(k)
        if o is None:
            out[k] = dict(v)
            continue
        srcs = list(dict.fromkeys(list(o.get("sources") or []) + list(v.get("sources") or [])))
        keep = o if float(o.get("worst_rate") or 0) >= float(v["worst_rate"]) else v
        out[k] = {**keep, "n": int(o.get("n") or 0) + int(v["n"]), "sources": srcs}
    return dict(sorted(out.items()))


DOC = ("Per-scene apparatus rate for the TIMED-OUT split (stage/wallcap.py; exam key episode_wall): each row = the "
       "worst "
       "apparatus wall s per sim s of that scene over finished full-box 480/64 episodes x 1.25 (stage/wallrates.py). A "
       "scene without a row uses the global R_APP and the classification says 'rate: global'. Set before a lineage.")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m stage.wallrates")
    ap.add_argument("dirs", nargs="+")
    ap.add_argument("--source", required=True, help="where the dirs come from (kept on every row)")
    ap.add_argument("--out", default=str(WC.RATES_FILE))
    ap.add_argument("--replace", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    ms, skipped = [], 0
    for x in a.dirs:
        m = measure(Path(x))
        if m is None:
            skipped += 1
        else:
            ms.append(m)
    new = rows_of(ms, a.source)
    out = Path(a.out)
    old = {} if a.replace else WC.load_rates(out)
    rows = new if a.replace else merge(old, new)
    for k, v in rows.items():
        print(f"{k}: r_app {v['r_app']} (worst {v['worst_rate']} {v['worst_run']}, n {v['n']})")
    print(f"{len(ms)} episode(s) used, {skipped} skipped (no result, cut / invalid, no sim time or scene)")
    if not a.dry_run:
        doc = {"doc": DOC, "margin": WC.MARGIN, "global_r_app": WC.R_APP, "rates": rows}
        tmp = out.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(doc, indent=1) + "\n")
        tmp.replace(out)
        print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
