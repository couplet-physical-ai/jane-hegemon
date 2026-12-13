"""mj-rehearse driver: re-run lineage-2/3 night-rehearsal TRAIN cells on MuJoCo lanes (campaign jh-mjpar).

Each job = one library on its ported cells, the cells' recorded Isaac specs as is (stage/mjlanes.lane_spec drops the
Isaac transport), through stage.lanes.run_job with backend "mujoco" on our own CPU boxes. Never launches boxes (the
operator brings jh-mjpar boxes up by hand); never touches jh-mj / jh-l1.

    python3 run.py check                 # specs, harness and library shas (no boxes)
    python3 run.py phase1 [--workers N]  # every library r0 + the base library r0..r2
    python3 run.py reruns FILE           # FILE: [{"lineage", "sha8", "rep", "cells": [cell_key, ...]}]
"""
import argparse
import concurrent.futures as cf
import json
import os
import sys
import time
import traceback
from pathlib import Path

WT = Path("/data/jane-hegemon/wt/mj-rehearse")
sys.path.insert(0, str(WT))
os.environ.setdefault("JH_MJ_LANE_CAMPAIGNS", "jh-mjpar")
os.environ.setdefault("GIT_TERMINAL_PROMPT", "0")

from stage import exam as X  # noqa: E402
from stage import lanes as L  # noqa: E402
from stage import mjlanes as M  # noqa: E402

OUT = Path("/data/jane-hegemon/mjpar")
RUN = OUT / "run"
SCENE = "4ef1f048297e1a88fb822ae4eee624bf374ff874404518f6aa472d80989596dc"
BASE = "ca293f89"
CAMPAIGN = "jh-mjpar"


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%SZ', time.gmtime())}] mjpar: {msg}", file=sys.stderr, flush=True)


class Fleet(M.MjFleetView):
    """Our jh-mjpar CPU boxes only; never brings a box up (FLEET_DIR/mj-autoscale.json is the lineage's, jh-mj)."""

    def want(self, n_todo: int, now: float | None = None) -> str:
        if time.time() - self._said > 600:
            self._said = time.time()
            log(f"{n_todo} cell(s) waiting, no free {CAMPAIGN} lane (no autoscale here)")
        return "no-file"


def specs_for(job: dict, keys: list[str] | None = None) -> list[dict]:
    out = []
    for ck, p in job["cells"].items():
        if keys is not None and ck not in keys:
            continue
        s = json.loads(Path(p).read_text())
        assert s["cell_key"] == ck and s["crystal"]["l2"] == "off" and s["floor"]["split"] == "train", p
        assert s["crystal"]["library"].startswith(f"jhlib_{job['sha8']}."), (p, s["crystal"]["library"])
        assert 940100 <= int(s["seed"]) <= 940999, p
        out.append(s)
    return out


def harness_of(specs: list[dict]) -> tuple[str, str]:
    hs = {(s["jh"]["harness_dir"], s["floor"]["realtime"]["harness_sha8"]) for s in specs}
    assert len(hs) == 1, hs
    return hs.pop()


def make_job(job: dict, rep: int, keys: list[str] | None = None) -> dict:
    specs = specs_for(job, keys)
    hdir, hsha = harness_of(specs)
    got = X.harness_sha8(Path(hdir))
    if got != hsha:
        raise RuntimeError(f"harness {hdir}: sha {got} != the specs' {hsha}")
    lib = OUT / "libs" / job["sha8"]
    ln = job["lineage"]
    jid = f"mjpar-L{ln}-{job['sha8']}-r{rep}"
    j = {"id": jid, "run_dir": str(RUN), "phase": "rehearse", "l2_on": False, "cells": specs,
         "out_dir": str(RUN / f"L{ln}" / job["sha8"] / f"r{rep}"), "events_path": str(RUN / "events.jsonl"),
         "candidate": f"mjpar-L{ln}", "split": "train", "max_attempts": 2, "library_pkg": str(lib),
         "harness_dir": hdir, "backend": "mujoco", "scene_sha256": SCENE, "lab_commit": "cb81121",
         "expected_episode_s": 150, "arm": f"mjpar-{job['sha8']}-r{rep}"}
    if ln == 3:
        j["blowup"] = "invalid"   # lineage 3's exam key (D30), as its nights ran
    return j


FLEET = None
OPS = None


def run_one(j: dict) -> dict:
    t0 = time.time()
    out = Path(j["out_dir"])
    if (out / "rows.json").exists():
        return {"id": j["id"], "skipped": True}
    try:
        rows = L.run_job(j, fleet=FLEET, ops=OPS)
    except Exception as e:  # noqa: BLE001
        log(f"{j['id']}: FAILED {e!r}\n{traceback.format_exc()}")
        return {"id": j["id"], "error": repr(e)}
    out.mkdir(parents=True, exist_ok=True)
    (out / "rows.json").write_text(json.dumps(rows, indent=1))
    ok = sum(1 for r in rows if r.get("valid"))
    log(f"{j['id']}: {ok}/{len(rows)} valid in {time.time() - t0:.0f} s")
    return {"id": j["id"], "n": len(rows), "valid": ok, "wall_s": round(time.time() - t0)}


def main() -> None:
    global FLEET, OPS
    ap = argparse.ArgumentParser()
    ap.add_argument("what", choices=["check", "phase1", "reruns"])
    ap.add_argument("file", nargs="?")
    ap.add_argument("--workers", type=int, default=10)
    ap.add_argument("--only", default="")
    a = ap.parse_args()
    plan = json.loads((OUT / "plan.json").read_text())
    jobs = plan["jobs"]
    todo = []
    if a.what in ("check", "phase1"):
        for job in sorted(jobs, key=lambda j: (-len(j["cells"]), j["lineage"], j["sha8"])):
            reps = [0, 1, 2] if job["sha8"] == BASE else [0]
            for rep in reps:
                todo.append(make_job(job, rep))
    else:
        byk = {(j["lineage"], j["sha8"]): j for j in jobs}
        for x in json.loads(Path(a.file).read_text()):
            todo.append(make_job(byk[(x["lineage"], x["sha8"])], int(x["rep"]), x["cells"]))
    if a.only:
        todo = [j for j in todo if any(s in j["id"] for s in a.only.split(","))]
    log(f"{len(todo)} jobs, {sum(len(j['cells']) for j in todo)} cells")
    if a.what == "check":
        for j in todo:
            print(j["id"], len(j["cells"]), j["harness_dir"], j["library_pkg"])
        return
    RUN.mkdir(parents=True, exist_ok=True)
    FLEET = Fleet(campaigns=CAMPAIGN)
    OPS = M.MjBoxOps(scene_sha256=SCENE)
    res = []
    with cf.ThreadPoolExecutor(max_workers=a.workers) as ex:
        futs = {ex.submit(run_one, j): j["id"] for j in todo}
        for f in cf.as_completed(futs):
            r = f.result()
            res.append(r)
            log(f"done {len(res)}/{len(todo)}: {r}")
    (RUN / f"summary-{a.what}-{int(time.time())}.json").write_text(json.dumps(res, indent=1))


if __name__ == "__main__":
    main()
