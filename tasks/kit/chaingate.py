"""Two chain rules of families.md (section 3 guard 4 and section 5.2 gates 4 / 6) as code over reference rows (lot L0b,
jh-l13-suite-kit2). Pure; reads results, writes nothing.

    python3 -m tasks.kit.chaingate headroom  DIR_OR_RESULT ... [--chain-bar 0.60] [--seg-bar 0.80]
    python3 -m tasks.kit.chaingate startgap  DIR_OR_RESULT ... [--task tasks/<T>/task.json] [--bar 0.15]

Input rows: a result.json (the referee's `gt` with `subgoals.stages`, `start_check`, `end_states`) or a lane row
(`subgoals.stages` / `stages`, as stage/lanes.py writes it). Rows without a stage block are skipped (not a chain).
INVALID rows (valid false, an invalid_reason, or a failed stage-start check) never count: they are retried, never
scored (families.md section 3).

- **Headroom** (D83 + section 3, gate 6): the reference's chain success over FULL-CHAIN cells <= 0.60, AND its mean
  stage credit on EACH segment (stage-start) cell group <= 0.80 (each segment must carry headroom, not only the
  compounded product). A rule with no rows to read is not passed (`ok` false, `why` says what is missing).
- **Start gap** (section 3 guard 4): for each stage start (stages j..end): segment success from the start minus the
  conditional success of the same stages inside full chains (among full-chain cells whose stage j-1 passed, the share
  with stages j..end all passed); a gap > 0.15 sends the start back for re-harvest. Credit is reported the same way.
  With `--task`, the POSE gap too: the authored start layout's object positions vs the real end states full-chain
  cells left at stage j-1 (`gt.end_states`; result.json only), per object median and max mm.
"""
from __future__ import annotations

import argparse
import json
import math
import statistics
import sys
from pathlib import Path

CHAIN_BAR = 0.60
SEG_BAR = 0.80
GAP_BAR = 0.15


# ------------------------------------------------------------------------------------------------ rows
def cell(r: dict) -> dict | None:
    """One row -> {start, end, window, ids, credit, success, chain_success, passed, full, valid, why, condition, seed,
    end_states}; None = no stage block (not a chain row)."""
    if not isinstance(r, dict):
        return None
    gt = r.get("gt") if isinstance(r.get("gt"), dict) else {}
    sg = gt.get("subgoals") if isinstance(gt.get("subgoals"), dict) else (r.get("subgoals") if isinstance(r.get("subgoals"), dict) else {})
    st = sg.get("stages") if isinstance(sg.get("stages"), dict) else r.get("stages")
    if not isinstance(st, dict) or not st.get("ids"):
        return None
    sc = gt.get("start_check") if isinstance(gt.get("start_check"), dict) else None
    why = ""
    if r.get("valid") is False:
        why = str(r.get("invalid_reason") or "invalid")
    elif r.get("invalid_reason"):
        why = str(r["invalid_reason"])
    elif sc is not None and sc.get("valid") is False:
        why = str(sc.get("why") or "stage start not satisfied")
    start = int(st.get("start") or 1)
    full = bool(st.get("full_chain", start == 1 and sc is None))
    cond = (sc or {}).get("condition") or (((r.get("params") or {}).get("kit") or {}).get("condition")) or \
        (None if full else f"K{start}")
    return {"start": start, "end": start + int(st.get("window") or len(st["ids"])) - 1, "ids": list(st["ids"]),
            "credit": float(st.get("credit") or 0.0), "success": bool(st.get("success")),
            "chain_success": st.get("chain_success"), "passed": [int(p) for p in st.get("passed") or []],
            "full": full, "valid": not why, "why": why, "condition": cond if not full else "full",
            "seed": r.get("seed"), "end_states": gt.get("end_states") or {}}


def load(paths: list[str]) -> list[dict]:
    """Every result.json under each path (a dir, recursively) or each file (a result.json, or a .jsonl of rows)."""
    out = []
    for p in paths:
        P = Path(p)
        files = sorted(P.rglob("result.json")) if P.is_dir() else [P]
        for f in files:
            if f.suffix == ".jsonl":
                out += [json.loads(x) for x in f.read_text().splitlines() if x.strip()]
            else:
                out.append(json.loads(f.read_text()))
    return out


def _mean(v):
    return round(sum(v) / len(v), 4) if v else None


# ------------------------------------------------------------------------------------------------ the headroom rule
def headroom(rows: list[dict], chain_bar: float = CHAIN_BAR, seg_bar: float = SEG_BAR) -> dict:
    """{ok, why, full: {n, chain_success, credit, ok}, segments: {condition: {stages, n, credit, success, ok}},
    invalid: n}: families.md 5.2 gate 6 over reference rows."""
    cs = [c for c in (cell(r) for r in rows) if c is not None]
    inv = sum(1 for c in cs if not c["valid"])
    cs = [c for c in cs if c["valid"]]
    full = [c for c in cs if c["full"]]
    fs = _mean([float(bool(c["chain_success"] if c["chain_success"] is not None else c["success"])) for c in full])
    out_full = {"n": len(full), "chain_success": fs, "credit": _mean([c["credit"] for c in full]),
                "ok": None if fs is None else fs <= chain_bar + 1e-9}
    segs: dict = {}
    for c in cs:
        if c["full"]:
            continue
        g = segs.setdefault(c["condition"], {"stages": f"{c['ids'][0]}-{c['ids'][-1]}", "_c": [], "_s": []})
        g["_c"].append(c["credit"])
        g["_s"].append(float(c["success"]))
    for g in segs.values():
        g["n"] = len(g["_c"])
        g["credit"] = _mean(g.pop("_c"))
        g["success"] = _mean(g.pop("_s"))
        g["ok"] = g["credit"] <= seg_bar + 1e-9
    why = []
    if not full:
        why.append("no valid full-chain reference cell")
    elif not out_full["ok"]:
        why.append(f"reference chain success {fs} > {chain_bar}")
    if not segs:
        why.append("no valid segment (stage-start) reference cell")
    why += [f"segment {k} ({g['stages']}) reference credit {g['credit']} > {seg_bar}" for k, g in sorted(segs.items())
            if not g["ok"]]
    return {"ok": not why, "why": "; ".join(why), "chain_bar": chain_bar, "seg_bar": seg_bar, "full": out_full,
            "segments": dict(sorted(segs.items())), "invalid": inv}


# ------------------------------------------------------------------------------------------------ the start gap
def _authored(task: dict, condition: str, seed) -> dict:
    """{object: [x, y, z]} of the start's authored layout at a seed (tasks.kit.layout, CPU)."""
    from . import layout as kit_layout   # noqa: PLC0415

    lay = kit_layout(task, condition, int(seed) if seed is not None else 960000)
    return {n: [float(v) for v in it["at"]] for n, it in (lay.get("items") or {}).items()
            if isinstance(it, dict) and it.get("at") and not it.get("absent")}


def start_gap(rows: list[dict], task: dict | None = None, bar: float = GAP_BAR) -> dict:
    """{ok, starts: {condition: {stages, n, success, credit, cond_n, cond_success, cond_credit, gap, credit_gap, ok,
    pose?}}}: per stage start, segment success minus the conditional success of the same stages inside full chains
    (families.md section 3 guard 4). `ok` None = not decidable yet (no full-chain cell reached the start)."""
    cs = [c for c in (cell(r) for r in rows) if c is not None and c["valid"]]
    full = [c for c in cs if c["full"]]
    out: dict = {}
    for c in cs:
        if c["full"]:
            continue
        g = out.setdefault(c["condition"], {"start": c["start"], "end": c["end"], "stages": f"{c['ids'][0]}-{c['ids'][-1]}",
                                            "prev": None, "_s": [], "_c": [], "_seeds": []})
        g["_s"].append(float(c["success"]))
        g["_c"].append(c["credit"])
        g["_seeds"].append(c["seed"])
    for cond, g in out.items():
        a, b = g["start"], g["end"]   # 1-based, inclusive (stage indexes in the full chain)
        reached = [f for f in full if a >= 2 and len(f["passed"]) >= b and f["passed"][a - 2]]
        prev_id = full[0]["ids"][a - 2] if full and a >= 2 and len(full[0]["ids"]) >= a - 1 else None
        if prev_id is None and task is not None and a >= 2:   # no full row yet: the task's own stage list
            from .chainjudge import stage_list   # noqa: PLC0415
            ids = [x["id"] for x in stage_list(task)]
            prev_id = ids[a - 2] if len(ids) >= a - 1 else None
        g["prev"] = prev_id
        cond_s = [float(all(f["passed"][a - 1:b])) for f in reached]
        cond_c = []
        for f in reached:   # the same stages' credit inside the full chain (equal weights: the full row's weights
            k = f["passed"][a - 1:b]   # are not on every row; passed share is what a segment row also carries)
            cond_c.append(sum(k) / len(k) if k else 0.0)
        seg_s, seg_c = _mean(g.pop("_s")), _mean(g.pop("_c"))
        g.update(n=len(g["_seeds"]), success=seg_s, credit=seg_c, cond_n=len(reached), cond_success=_mean(cond_s),
                 cond_pass_share=_mean(cond_c))
        g["gap"] = None if g["cond_success"] is None else round(seg_s - g["cond_success"], 4)
        g["ok"] = None if g["gap"] is None else g["gap"] <= bar + 1e-9
        if g["gap"] is None:
            g["why"] = (f"no valid full-chain cell passed stage {prev_id or a - 1} yet: the gap cannot be shown"
                        if a >= 2 else "a head segment (starts at stage 1): no gap to show")
        elif not g["ok"]:
            g["why"] = f"gap {g['gap']} > {bar}: re-harvest the start"
        if task is not None and prev_id is not None:
            g["pose"] = pose_gap(task, cond, g["_seeds"][0], [f["end_states"].get(prev_id) for f in full])
        g.pop("_seeds")
    oks = [g["ok"] for g in out.values()]
    ok = False if False in oks else (None if (not oks or None in oks) else True)
    return {"ok": ok, "bar": bar, "starts": dict(sorted(out.items())), "full_n": len(full)}


def pose_gap(task: dict, condition: str, seed, ends: list[dict | None]) -> dict:
    """{n (real end states), objects: {name: {median_mm, max_mm}}}: the authored start layout's positions vs the end
    states full-chain cells really left at the previous stage (only objects both name)."""
    ends = [e for e in ends if isinstance(e, dict) and e.get("obj")]
    if not ends:
        return {"n": 0, "objects": {}, "why": "no full-chain end state at the previous stage yet"}
    try:
        auth = _authored(task, condition, seed)
    except Exception as e:  # noqa: BLE001 - a layout that does not build is reported, not raised
        return {"n": len(ends), "objects": {}, "why": f"authored layout: {type(e).__name__}: {e}"[:200]}
    objs: dict = {}
    for n, p in auth.items():
        d = [1e3 * math.dist(p, [float(v) for v in e["obj"][n][:3]]) for e in ends if n in e["obj"]]
        if d:
            objs[n] = {"median_mm": round(statistics.median(d), 1), "max_mm": round(max(d), 1)}
    return {"n": len(ends), "objects": dict(sorted(objs.items()))}


# ------------------------------------------------------------------------------------------------ CLI
def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python3 -m tasks.kit.chaingate", description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    h = sub.add_parser("headroom")
    h.add_argument("paths", nargs="+")
    h.add_argument("--chain-bar", type=float, default=CHAIN_BAR)
    h.add_argument("--seg-bar", type=float, default=SEG_BAR)
    g = sub.add_parser("startgap")
    g.add_argument("paths", nargs="+")
    g.add_argument("--task", default=None)
    g.add_argument("--bar", type=float, default=GAP_BAR)
    a = ap.parse_args(argv)
    rows = load(a.paths)
    if a.cmd == "headroom":
        out = headroom(rows, a.chain_bar, a.seg_bar)
    else:
        t = json.loads(Path(a.task).read_text()) if a.task else None
        out = start_gap(rows, t, a.bar)
    print(json.dumps(out, indent=1))
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
