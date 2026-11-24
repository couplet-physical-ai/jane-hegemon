"""`python -m stage <cmd>`: the exam compiler, box provisioning and the lane runner (stage/README.md).

    python -m stage compile --scenarios P4a/nominal/reg P4a/v2:stall_long/hard --seeds 960000 960001 --split dev \
        --phase dev-on --l2 on (--library-pkg DIR | --library MODULE) [--harness-dir DIR] [--candidate ID] \
        [--release RUN/heldout/cells.json] [--lab-commit C] [--video] -o plan.json
    python -m stage lab [--commit C]                      build /data/jane-hegemon/lab/<commit> (git archive, read-only)
    python -m stage prepare --box i-... [--lab-commit C] [--src-ref origin/main | --src-dir DIR] [--lib DIR]...
                            [--wait-hydrate] [--jev-check]
    python -m stage install-library --box i-... DIR      -> prints jhlib_<sha8>
    python -m stage run-job JOB.json                      rows JSON on stdout (last line); events to job.events_path
    python -m stage status [--reap] [--json]              our lanes per box (ledger), L2-on reservations vs the cap
    python -m stage smoke --box i-... [--hook floor|crystal] [--out DIR]   1 episode: P4a nominal reg, train 940100, L2 off
    python -m stage purge-packages (--box i-... | --campaign C) [--dry-run] [--runs-age-h 6] [--keep c...] [--keep-want] [-v]
                            D108 rules 7, 11: task packages, episode stages and run dirs no live lane, process, reserved
                            lane or active job uses (stage/cellpkg.py); at every boundary and after every final.
                            --dry-run only lists; refused for real on jh-era2-* (authoring) boxes
    python -m stage scan-packages (--box i-... | --campaign C)   every task package on the box vs the live lanes' cells

Exit codes: 0 ok, 2 refused (sealed seed, forbidden task/condition, not our box), 1 error.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path


def _compile(a) -> int:
    from . import exam

    kw = dict(library_pkg=Path(a.library_pkg) if a.library_pkg else None, library=a.library,
              harness_dir=Path(a.harness_dir) if a.harness_dir else None, candidate=a.candidate, release=a.release,
              video=a.video, lab=exam.lab_dir(a.lab_commit) if a.lab_commit else None)
    if a.cells:
        cells = json.loads(Path(a.cells).read_text())
        specs = exam.compile_cells(cells, a.split, a.phase, a.l2 == "on", **kw)
    else:
        specs = exam.compile_scenarios(a.scenarios, [int(s) for s in a.seeds], a.split, a.phase, a.l2 == "on", **kw)
    Path(a.out).write_text(json.dumps({"episodes": specs}, indent=1, default=str))
    print(f"{len(specs)} episodes -> {a.out}")
    return 0


def _job_rows_table(rows: list[dict]) -> str:
    out = []
    for r in rows:
        out.append(f"{r['scenario']:<34} s{r['seed']} valid={r['valid']} success={r['success']} strict={r['strict']} "
                   f"llm={r['llm_calls']} l1p95={r['l1_ms_p95']} wall={r['wall_s']} lane_s={r['lane_s']} "
                   f"usd={r['usd']} box={r['box']}"
                   + (f" lib_errors={r['l1_errors_total']}" if "l1_errors_total" in r else "")
                   + f" {r.get('invalid_reason') or ''}")
    return "\n".join(out)


def _smoke(a) -> int:
    """One real episode through the whole path: compile (P4a nominal reg, train seed 940100, L2 off, the r1 library
    installed as a jhlib package) -> run_job on the fleet -> one row."""
    from . import box as B
    from . import exam, lanes

    lib = Path(a.lib) if a.lib else None
    if lib is None:
        lab = exam.lab_dir()
        lib = Path("/data/jane-hegemon/smoke/libs/r1")
        if not (lib / "library" / "r1.py").exists():
            (lib / "library").mkdir(parents=True, exist_ok=True)
            (lib / "models").mkdir(parents=True, exist_ok=True)
            (lib / "library" / "__init__.py").write_text("")
            for f in ("r1.py", "test_r1.py"):
                (lib / "library" / f).write_bytes((lab / "learning/novel/library" / f).read_bytes())
            for f in ("hand_r1.json", "monitor_r1.json"):
                (lib / "models" / f).write_bytes((lab / "learning/novel/models" / f).read_bytes())
    specs = exam.compile_cells([{"scenario": "P4a/nominal/reg", "seed": 940100, "rep": 0}], "train", "smoke", False,
                               library_pkg=lib, candidate="smoke")
    if a.hook == "crystal":   # before floor/ lands: the frozen crystal hook (same CrystalSupervisor base)
        for s in specs:
            s["hooks"] = ["learning.novel.crystal:make_hook"]
    out = Path(a.out or f"/data/jane-hegemon/smoke/runs/stage-smoke-{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}")
    out.mkdir(parents=True, exist_ok=True)
    job = {"id": f"stage-smoke-{out.name}", "run_dir": str(out), "phase": "smoke", "l2_on": False, "cells": specs,
           "out_dir": str(out / "shifts"), "events_path": str(out / "events.jsonl"), "candidate": "smoke",
           "split": "train", "max_attempts": 1, "library_pkg": str(lib), "harness_dir": None}
    if a.box:   # pin the smoke to one box: a fleet view with only that box
        fv = lanes.FleetView()
        base = fv.boxes

        def only():
            return [b for b in base() if b["id"] == a.box]
        fv.boxes = only
    else:
        fv = None
    t0 = time.time()
    rows = lanes.run_job(job, fleet=fv)
    print(_job_rows_table(rows))
    print(f"smoke wall {time.time() - t0:.0f} s; out {out}")
    print(json.dumps(rows))
    return 0 if rows and rows[0]["valid"] else 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m stage", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("compile")
    c.add_argument("--scenarios", nargs="*", default=[])
    c.add_argument("--seeds", nargs="*", default=[])
    c.add_argument("--cells", help="JSON list of {scenario, rep, seed[, real_scenario]} instead of --scenarios x --seeds")
    c.add_argument("--split", required=True)
    c.add_argument("--phase", required=True)
    c.add_argument("--l2", choices=["on", "off"], required=True)
    c.add_argument("--library-pkg")
    c.add_argument("--library")
    c.add_argument("--harness-dir")
    c.add_argument("--candidate")
    c.add_argument("--release")
    c.add_argument("--lab-commit")
    c.add_argument("--video", action="store_true")
    c.add_argument("-o", "--out", required=True)
    lb = sub.add_parser("lab")
    lb.add_argument("--commit")
    p = sub.add_parser("prepare")
    p.add_argument("--box", required=True, help="an own fleet box id (i-...) or a guest-pool name")
    p.add_argument("--lab-commit")
    p.add_argument("--src-ref", default=None, help="default: JH_SRC_REF, else origin/main")
    p.add_argument("--src-dir")
    p.add_argument("--lib", action="append", default=[])
    p.add_argument("--wait-hydrate", action="store_true")
    p.add_argument("--jev-check", action="store_true")
    il = sub.add_parser("install-library")
    il.add_argument("--box", required=True)
    il.add_argument("dir")
    r = sub.add_parser("run-job")
    r.add_argument("job")
    s = sub.add_parser("status")
    s.add_argument("--reap", action="store_true")
    s.add_argument("--json", action="store_true")
    sm = sub.add_parser("smoke")
    sm.add_argument("--box")
    sm.add_argument("--hook", choices=["floor", "crystal"], default="floor")
    sm.add_argument("--lib")
    sm.add_argument("--out")
    from . import cellpkg as _CP
    for name in ("purge-packages", "scan-packages"):   # D108 rules 7, 11 (stage/cellpkg.py)
        _CP.add_args(sub.add_parser(name), name == "purge-packages")
    a = ap.parse_args(argv)

    from . import exam
    try:
        if a.cmd == "compile":
            return _compile(a)
        if a.cmd == "lab":
            from . import box as B
            print(B.build_lab(a.commit))
            return 0
        if a.cmd == "prepare":
            from . import box as B
            b = B.resolve(a.box)
            rep = B.prepare(b, a.lab_commit, a.src_ref, Path(a.src_dir) if a.src_dir else None, a.wait_hydrate,
                            a.jev_check, [Path(x) for x in a.lib])
            print(json.dumps(rep, indent=1))
            return 0 if rep.get("ready") else 1
        if a.cmd == "install-library":
            from . import box as B
            print(B.install_library(B.resolve(a.box), Path(a.dir)))
            return 0
        if a.cmd == "run-job":
            from . import lanes
            job = json.loads(Path(a.job).read_text())
            rows = lanes.run_job(job)
            print(_job_rows_table(rows), file=sys.stderr)
            print(json.dumps(rows))
            return 0
        if a.cmd == "status":
            from . import lanes
            st = lanes.status(reap=a.reap)
            if a.json:
                print(json.dumps(st, indent=1))
            else:
                print(f"L2-on lanes {st['l2_on']['lanes']}/{st['l2_on']['cap']} (fleet-wide)")
                for bid, d in sorted(st["boxes"].items()):
                    print(f"{bid}: {d['lanes']} lanes ({d['l2_on']} L2-on); jobs {', '.join(d['jobs'])}")
                if not st["boxes"]:
                    print("no lanes reserved")
            return 0
        if a.cmd == "smoke":
            return _smoke(a)
        if a.cmd in ("purge-packages", "scan-packages"):
            from . import cellpkg as CP
            return CP.run_args(a.cmd.split("-")[0], a)
    except exam.Refused as e:
        print(f"refused: {e}", file=sys.stderr)
        return 2
    except SystemExit:
        raise
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
