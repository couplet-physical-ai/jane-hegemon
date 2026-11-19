"""mj-rehearse scratch: the MuJoCo re-run plan for lineage-2/3 night rehearsals (TRAIN cells only).

Writes plan.json: {"rehearsals": [...], "jobs": [...]}; each job = one library on a list of train cells (Isaac specs).
"""
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

RUNS = Path("/data/jane-hegemon/runs")
OUT = Path("/data/jane-hegemon/mjpar")
BASE_SHA = "ca293f89"
BASE_DIR = "/data/jane-hegemon/libs/base-r1"

D33 = ["nominal", "v1:different_ball", "v1:friction_low", "v1:distractors_near", "v1:nudge_boat", "v2:stall_short",
       "v2:stall_long", "v2:missing_object"]
D24_PASS_EXTRA = ["v1:pose_far", "v2:pose_far", "v2:cart_parked_badly"]
D24_FAIL = ["v1:nudge_ball", "v1:cart_offset", "v1:obstacle_mid_reach"]
H11 = D33 + D24_PASS_EXTRA
PORTED = H11 + D24_FAIL


def cond_of(scenario: str) -> str:
    return scenario.split("/")[1]


def main():
    idx = json.loads((OUT / "libindex.json").read_text())
    rehearsals = []
    for ln in (2, 3):
        for rd in sorted((RUNS / f"lineage-{ln}" / "rounds").iterdir()):
            nj = rd / "night" / "night.json"
            if not nj.exists():
                continue
            night = json.loads(nj.read_text())
            base_round = rd.name.split(".n")[0]
            for r in night.get("rehearsals") or []:
                if r.get("status") not in ("ok", "cutoff") or not r.get("sha"):
                    continue
                f = rd / "night" / "rehearsals" / f"rehearsal-{r['n']}.json"
                if not f.exists():
                    print("no file", f, file=sys.stderr)
                    continue
                sha8 = r["sha"][:8]
                rehearsals.append({"lineage": ln, "round": rd.name, "base_round": base_round, "n": r["n"],
                                   "status": r["status"], "orders": r["orders"], "sha8": sha8,
                                   "lib_dir": (idx.get(sha8) or [None])[0], "file": str(f),
                                   "night_wins": r.get("wins"), "night_losses": r.get("losses")})
    # spec index per base round: (library module prefix, cell_key) -> spec path
    spec_idx: dict = {}
    for br in sorted({(r["lineage"], r["base_round"]) for r in rehearsals}):
        sd = RUNS / f"lineage-{br[0]}" / "rounds" / br[1] / "shifts"
        for arm in sorted(sd.glob("rehearse-*")):
            for cell in arm.iterdir():
                p = cell / "spec.json"
                if not p.exists():
                    continue
                s = json.loads(p.read_text())
                pref = s["crystal"]["library"].split(".")[0]
                spec_idx.setdefault((br[0], br[1], pref, s["cell_key"]), str(p))
    jobs: dict = {}   # (lineage, sha8) -> {cells: {cell_key: spec_path}}
    missing = Counter()
    for r in rehearsals:
        if not r["lib_dir"]:
            continue
        cells = json.loads(Path(r["file"]).read_text())["cells"]
        for c in cells:
            cond = cond_of(c["scenario"])
            if cond not in PORTED:
                continue
            if r["lineage"] == 3 and cond in D33:
                continue   # already ran on MuJoCo in lineage 3 (D33)
            ck = f"P4a-{cond.replace(':', '_')}-{c['scenario'].split('/')[2]}-s{c['seed']}"
            for sha, kind in ((r["sha8"], "new"), (BASE_SHA, "old")):
                p = spec_idx.get((r["lineage"], r["base_round"], f"jhlib_{sha}", ck))
                if p is None:
                    missing[(r["lineage"], kind)] += 1
                    continue
                # the old library's cells are the same in every lineage (same train block); one job per lineage
                key = (r["lineage"], sha)
                j = jobs.setdefault(key, {"lineage": r["lineage"], "sha8": sha,
                                          "lib_dir": BASE_DIR if sha == BASE_SHA else r["lib_dir"], "cells": {}})
                j["cells"].setdefault(ck, p)
    plan = {"rehearsals": rehearsals, "jobs": [{**j, "cells": dict(sorted(j["cells"].items()))} for j in jobs.values()]}
    (OUT / "plan.json").write_text(json.dumps(plan, indent=1))
    n_cells = sum(len(j["cells"]) for j in plan["jobs"])
    by_cond = Counter(cond_of_ck(ck) for j in plan["jobs"] for ck in j["cells"])
    print(f"rehearsals {len(rehearsals)} (with lib {sum(1 for r in rehearsals if r['lib_dir'])}); jobs {len(plan['jobs'])}; "
          f"cells {n_cells}; missing specs {dict(missing)}")
    print("by cond", dict(sorted(by_cond.items())))
    print("base jobs", [(j['lineage'], len(j['cells'])) for j in plan['jobs'] if j['sha8'] == BASE_SHA])


def cond_of_ck(ck: str) -> str:
    m = re.match(r"P4a-(.+)-(reg|hard)-s\d+$", ck)
    c = m.group(1)
    return c.replace("_", ":", 1) if c.startswith(("v1_", "v2_")) else c


if __name__ == "__main__":
    main()
