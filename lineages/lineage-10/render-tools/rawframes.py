"""era2-feed (copied from era2-realism's frames7.py, unchanged except: RAW frames, no camera model, logged at 640 px,
short horizon; run from the era2-feed worktree root = the old look as on main). Original doc:
era2-realism: render the canary probe cells of several tasks (as built in this worktree, e.g. dressing level 7) on one
box, exactly as tasks.reference runs them (frozen reference library + harness, L2 off, the Jane stack's crystal
frames), but only the 6 cells the canary takes its probes from (tasks.validate.task_probes order). Run from the
worktree root:

    python3 frames7.py --box i-... --lanes N --port0 P --out DIR T913 T936 ...

-> DIR/frames/out/<TID>/.../s<seed>/crystal_frames and DIR/probes.json {tid: [[probe, seed, frames dir], ...]}.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, os.getcwd())
from tasks import kit as K  # noqa: E402
from tasks import reference as REF  # noqa: E402
from tasks import validate as V  # noqa: E402


def probe_cells(t: dict, n: int = V.N_PROBES) -> list[tuple[str, int]]:
    out = []
    for off in V.OFFSETS:
        for c in t["conditions"]:
            for p in t["profiles"]:
                if len(out) >= n:
                    return out
                out.append((f"{c.replace(':', '-')}-{p}-{off}", K.seed_for(t, c, p, off)))
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("tids", nargs="+")
    ap.add_argument("--box", required=True)
    ap.add_argument("--lanes", type=int, required=True)
    ap.add_argument("--port0", type=int, required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--teacher", type=int, default=0, help="run the scripted teacher (check 1's cells, first N) instead")
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    ref = REF.reference_dir()
    REF.verify(ref)
    lib, har = REF.staged(ref)
    specs, cells, tasks = [], {}, {}
    for tid in a.tids:
        td = V.REPO / "tasks" / tid
        t = K.load(td)
        tasks[tid] = t
        if a.teacher:
            sp = V.teacher_specs(td, t)[:a.teacher]
            pc = [(f"teacher-{i}", int(s["seed"])) for i, s in enumerate(sp)]
        else:
            pc = probe_cells(t)[:int(os.environ.get("RAW_CELLS", "99"))]
            seeds = {s for _, s in pc}
            sp = [s for s in REF.specs_for(td, t, lib, har) if int(s["seed"]) in seeds]
        if len(sp) != len(pc):
            raise SystemExit(f"{tid}: {len(sp)} specs for {len(pc)} probe cells")
        for s in sp:
            dr = ((s.get("params") or {}).get("kit") or {}).get("dressing")
            if int(t.get("dressing_level") or 1) >= 3 and not dr:
                raise SystemExit(f"{tid}: spec without dressing key")
        for s in sp:   # era2-feed: raw frames (camera model off), logged at full size, opening scene only
            s["crystal"] = {**s["crystal"], "log_side": 640}
            s["floor"] = {**s["floor"], "camera": False}
            s["horizon_s"] = float(os.environ.get("RAW_HORIZON_S", "25"))
        specs += sp
        cells[tid] = pc
        print(tid, "level", t.get("dressing_level"), "key", (sp[0]["params"]["kit"].get("dressing")), len(sp), "cells",
              flush=True)
    t0 = tasks[a.tids[0]]
    bx = V.Boxed(a.box, out, t0, V.REPO / "tasks" / a.tids[0])
    allow = out / "allowlist-exam.json"
    allow.write_text(json.dumps({"first_time": {"tasks": {tid: {"conditions": t["conditions"], "profiles": t["profiles"],
                                                                  "backend": t.get("backend") or {}}
                                                            for tid, t in tasks.items()},
                                                "dev": list(a.tids), "reps": 1}}))
    os.environ["JH_EXAM"], os.environ["JH_TASKS_DIR"] = str(allow), str(V.REPO / "tasks")
    import shutil
    sdir, sver = bx.B.build_src(src_dir=V.REPO)
    try:
        for tid in a.tids:
            if not (sdir / "tasks" / tid / "isaac" / "setting.usda").exists():
                raise SystemExit(f"bundle has no tasks/{tid}/isaac")
        bx.content = bx.B.src_content(sver)
        bx.B._put_bundle(bx.box, sdir, bx.content)
    finally:
        shutil.rmtree(sdir, ignore_errors=True)
    print("bundle", sver, "on", bx.box.name, "lab", bx.commit, flush=True)
    if not a.teacher:
        bx.B.install_library(bx.box, lib)
        bx.B.install_harness(bx.box, har)
    t1 = time.time()
    d = bx.batch("teacher" if a.teacher else "rawframes", specs, a.lanes, a.port0, budget_s=3600)
    print("batch done", round(time.time() - t1), "s ->", d, flush=True)
    res = {}
    for tid, pc in cells.items():
        res[tid] = []
        for name, seed in pc:
            hits = sorted((d / "out").glob(f"{tid}/*/*/s{seed}/crystal_frames"))
            res[tid].append([name, seed, str(hits[0]) if hits else None])
    rows = V.results(d)
    (out / "results.json").write_text(json.dumps(rows, indent=0, default=str))
    for tid, t in tasks.items():
        print(tid, "learnability-style:", json.dumps(V.check_learnability(t, [r for r in rows if str(r.get("task") or
                                                                                                tid) == tid])))
    (out / "probes.json").write_text(json.dumps({"lab_commit": bx.commit, "box": bx.box.name, "probes": res}, indent=1))
    print(json.dumps({t: sum(1 for x in v if x[2]) for t, v in res.items()}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
