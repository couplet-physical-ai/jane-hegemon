"""D99 note 13: the lineage-9 identity proof for the void-v1 change, plus a report-only view of what void-v1 would say.

    python3 scripts/canary_void_identity.py [--old-ref origin/main]

Loads tasks/validate.py at --old-ref (git show) and the working tree's, and recomputes combine_windows, pooled_outcome
and set_pool for every tasks/T9xx/task.json with canary windows: prints one line per task and "identical: N/N" (exit
1 if any differs). Then, report-only, void-v1 over the same stored windows (per-arm lost rates from the sealed
records; "fixed 7" counts a probe re-run by the old empty second pass on its first run). Read-only; no model calls.
"""
import argparse, copy, importlib.util, json, subprocess, sys, tempfile
from pathlib import Path
WT = Path(__file__).resolve().parents[1]; sys.path.insert(0, str(WT))
from tasks import validate as NEW  # noqa: E402
from tasks import canary_refusals as CR  # noqa: E402
ap = argparse.ArgumentParser(); ap.add_argument("--old-ref", default="origin/main"); args = ap.parse_args()
_src = subprocess.run(["git", "-C", str(WT), "show", f"{args.old_ref}:tasks/validate.py"], capture_output=True, text=True,
                      check=True, timeout=60, stdin=subprocess.DEVNULL).stdout
_tmp = Path(tempfile.mkdtemp()) / "validate_old.py"; _tmp.write_text(_src)
spec = importlib.util.spec_from_file_location("validate_old", _tmp)
OLD = importlib.util.module_from_spec(spec); spec.loader.exec_module(OLD)
dumps = lambda x: json.dumps(x, sort_keys=True)
rows, view = [], []
for p in sorted((WT / "tasks").glob("T9[0-9][0-9]/task.json")):
    t = json.loads(p.read_text()); tid = t["id"]
    can = (t.get("validation") or {}).get("canary") or {}
    if not can: continue
    pooled = OLD.pooled_admission(tid); assert pooled == NEW.pooled_admission(tid)
    rule = NEW.canary_rule_of(t); lin = t.get("authored_for") if rule else None
    res = {"task": tid, "af": t.get("authored_for"), "rule_new": rule, "recorded": can.get("outcome")}
    same = True
    for br in ("vs_dressed", "vs_undressed"):
        b = can.get(br) or {}
        wins = b.get("windows") or []
        if not wins: continue
        prev = {"windows": wins[:-1]}
        last = {**wins[-1]}
        o = OLD.combine_windows(copy.deepcopy(prev), copy.deepcopy(last), pooled)
        n9 = NEW.combine_windows(copy.deepcopy(prev), copy.deepcopy(last), pooled)            # lineage-9 rule
        nd = NEW.combine_windows(copy.deepcopy(prev), copy.deepcopy(last), pooled, rule, lin)   # dispatch by authored_for
        po, pn = OLD.pooled_outcome(wins), NEW.pooled_outcome(wins)
        same &= dumps(o) == dumps(n9) and dumps(po) == dumps(pn) and (rule is not None or dumps(o) == dumps(nd))
        res[br] = o["outcome"]
        if br == "vs_dressed": res["recomputed_new"] = nd["outcome"]
    t1, t2 = copy.deepcopy(t), copy.deepcopy(t)
    same &= dumps(OLD.set_pool(t1)) == dumps(NEW.set_pool(t2))
    res["identical"] = same
    rows.append(res)
    # report-only: void-v1 over the same stored windows
    vw = []
    for wd in (can.get("vs_dressed") or {}).get("windows") or []:
        tdir = Path(wd["dir"]); dres = Path(wd["control_run"]) if wd.get("control_run") else None
        und = dres.parent / "control" if dres else None
        arms = {}
        for name, d in (("task", tdir), ("control_dressed", dres), ("control", und)):
            if d is None or not (d / "reality-questions.json").is_file(): continue
            doc = json.loads((d / "reality-questions.json").read_text())
            lo = NEW.lost_of(doc); r = CR.arm_refusals(d, doc) or {}
            # fixed-7 view: a probe that had the old empty second pass is counted on its FIRST run (no second pass)
            first_lost, n = 0, 0
            for pr in doc["probes"]:
                f1 = d / pr["probe"] / "canary.empty-1.json"; f = f1 if f1.is_file() else d / pr["probe"] / "canary.json"
                c = json.loads(f.read_text()) if f.is_file() else {"answers": []}
                for a in c.get("answers") or []:
                    n += 1; first_lost += CR.answer_calls(a)[2]
            arms[name] = {"lost_rate": lo["lost_rate"], "lost": lo["lost"], "answers": lo["answers"],
                          "calls": r.get("calls"), "refused": r.get("refused_calls"), "second_pass_calls": r.get("second_pass_calls"),
                          "fixed7_lost": first_lost, "fixed7_rate": round(first_lost / n, 3) if n else None}
        void_kept = any(a["lost_rate"] > NEW.LOST_MAX for a in arms.values())
        void_f7 = any((a["fixed7_rate"] or 0) > NEW.LOST_MAX for a in arms.values())
        vw.append({**wd, "window": NEW.VOID if void_kept and not wd.get("instrument_blind") else wd["window"],
                   "lineage": None, "_arms": arms, "_void_f7": void_f7, "_orig": wd["window"]})
    if vw:
        clean = [{k: v for k, v in x.items() if not k.startswith("_")} for x in vw]
        o = NEW.pooled_outcome_void(clean, None) if pooled else None
        f7 = [{**c, "window": NEW.VOID if x["_void_f7"] and not x.get("instrument_blind") else x["_orig"]} for c, x in zip(clean, vw)]
        o7 = NEW.pooled_outcome_void(f7, None) if pooled else None
        view.append({"task": tid, "af": t.get("authored_for"), "recorded": can.get("outcome"),
                     "void_v1_kept": o and o["outcome"], "void_v1_fixed7": o7 and o7["outcome"],
                     "windows": [(Path(x["dir"]).parent.name, x["_orig"], {k: (a["lost_rate"], a["fixed7_rate"]) for k, a in x["_arms"].items()}) for x in vw]})
for r in rows: print(r)
print(f"identical: {sum(r['identical'] for r in rows)}/{len(rows)}")
print()
for v in view: print(v["task"], v["af"], "| recorded:", v["recorded"], "| void-v1 (records as kept):", v["void_v1_kept"], "| void-v1 (fixed 7, no 2nd pass):", v["void_v1_fixed7"]); [print("    ", w) for w in v["windows"]]
sys.exit(0 if all(r["identical"] for r in rows) else 1)
