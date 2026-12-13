"""A real night on a few existing shift dirs, with a stand-in rehearsal rig (no fleet, no GPU): phi as jane in the
sandbox, the real workspace, the real ship rule. Spend: Jane's tokens only (a 3-shift night was [cost], 102 s).

    python -m night.smoke --run /data/jane-hegemon/smoke/<name> --library PKG --shift DIR [--shift DIR ...]
                          [--cap-min 15] [--train-min 940000] [--tag s1] [--lab-commit cb81121]

The stand-in rig replays each shift's own outcome for the current library and, if the rehearsed library has a new
rK.py, turns the first not-done order into done (one win), so the ship path is exercised. Runs only under
/data/jane-hegemon/smoke/ (run dirs under runs/ are live on the console).
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path

from night.run import run_night
from veil.logs import load_shift, outcome, shift_dirs

REPO = Path(__file__).resolve().parents[1]


def replay_rig(dirs: list[Path]):
    truth = {}
    for d in shift_dirs(dirs):
        s = load_shift(d)
        if s is not None:
            truth[(s.scenario, s.seed)] = outcome(s.result)
    calls = []

    def rehearse_fn(cells, lib, base):
        calls.append({"cells": cells, "lib": str(lib), "base": str(base), "t": time.time()})
        ks = [int(m.group(1)) for p in (Path(lib) / "library").glob("r*.py") if (m := re.fullmatch(r"r(\d+)\.py", p.name))]
        kb = [int(m.group(1)) for p in (Path(base) / "library").glob("r*.py") if (m := re.fullmatch(r"r(\d+)\.py", p.name))]
        newer = bool(ks and kb and max(ks) > max(kb))
        new, old, flipped = [], [], False
        for c in cells:
            o = truth[(c["scenario"], int(c["seed"]))]
            ok, strict = o != "not done", o == "done"
            old.append({**c, "valid": True, "success": ok, "strict": strict, "usd": 0.0})
            if newer and not ok and not flipped:
                ok, strict, flipped = True, True, True
            new.append({**c, "valid": True, "success": ok, "strict": strict, "usd": 0.0})
        return {"new": new, "old": old}
    return rehearse_fn, calls


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--run", required=True)
    ap.add_argument("--library", required=True)
    ap.add_argument("--shift", action="append", required=True)
    ap.add_argument("--harness", default=str(REPO / "jane"))
    ap.add_argument("--cap-min", type=int, default=15)
    ap.add_argument("--max-rehearsals", type=int, default=2)
    ap.add_argument("--train-min", type=int, default=940100)
    ap.add_argument("--tag", default="s1")
    ap.add_argument("--lab-commit", default="cb81121")
    a = ap.parse_args(argv)
    run = Path(a.run).resolve()
    if not str(run).startswith("/data/jane-hegemon/smoke/"):
        print("night.smoke runs only under /data/jane-hegemon/smoke/", file=sys.stderr)
        return 2
    dirs = [Path(x) for x in a.shift]
    rig, calls = replay_rig(dirs)
    recipe = json.loads((REPO / "jane/skills/crystallizer/recipe.json").read_text())
    recipe.update({"night_max_min": a.cap_min, "max_rehearsals": a.max_rehearsals, "rehearse_wait_max_min": 5})
    rd = run / "rounds" / a.tag
    res = run_night(rd, Path(a.library), dirs, Path(a.harness), recipe, rig, library_out=rd / "library-out",
                    events_path=run / "events.jsonl", candidate=a.tag,
                    driver={"runtime": {"lab_commit": a.lab_commit}, "train_min": a.train_min,
                            "wo_map": str(run / "veil" / "work-orders.json")})
    (rd / "smoke-calls.json").write_text(json.dumps(calls, indent=1))
    print(json.dumps({k: res[k] for k in ("shipped", "ship_reason", "usd", "wall_s", "agent_wall_s", "agent_rc",
                                          "agent_killed", "rehearsal", "version_out", "lint")}, indent=1, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
