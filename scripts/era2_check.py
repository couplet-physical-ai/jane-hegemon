"""`scripts/era2.py check-ready`: every READY Era-2 task (and, with --exam, every task of a step exam) compiles and
dry-builds at this checkout, so a later shared-kit change cannot break a READY task silently (Nov 24: a kit change
made every T914 episode raise KeyError 'y' on main, a57dfc9; nothing local had caught it).

Per task (a stdlib + the repo's own modules; no box, no simulator):
1. compile: tasks.kit.base_episode for every condition x profile x validation offset +16..+19 (D41; it re-checks the
   package's pinned scene hashes: setting, realism layers) and stage.ftexam.compile_ft_cells on the same cells (the
   first-time compiler, validation mode, L2 off); with --exam also stage.round.exam_hooks under that exam (kit
   restore, dressing, hooks, floor.touch for era 2);
2. stage: tasks.kit.stage.write_stage of every cell against the lab tree (--lab, default the exam's lab_commit, else
   main's): the episode stage text the box would write (pure text);
3. dry build (the lab venv, a subprocess): import the task's routine and referee, make the routine object without a
   bench (no __init__: its config attributes only) and call every config accessor the class has (fit_cfg, fit,
   key_cfg, rib_cfg, wants_top_pts, ro_cfg, us_cfg, sl_cfg, in_cfg, any_slide). An accessor that needs the bench or
   the scene (AttributeError on a missing runtime attribute) is skipped; any other exception is a FAIL: that is
   exactly how a kit change misreading a task's settings shows (T914 before a57dfc9: fit() -> KeyError 'y').

Exit 0 when every task passes, 1 otherwise (2 when the lab venv or tree is missing for step 3 and --no-build was not
given). Output: one line per task, --json for the full record.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
LAB_ROOT = Path(os.environ.get("JH_LAB_ROOT", "/data/jane-hegemon/lab"))
LAB_PYTHON = os.environ.get("JH_LAB_PYTHON", str(Path.home() / "src/physical-ai-lab/.venv/bin/python"))
ACCESSORS = ("fit_cfg", "fit", "key_cfg", "rib_cfg", "wants_top_pts", "ro_cfg", "us_cfg", "sl_cfg", "in_cfg",
             "any_slide")   # pure config readers of the kit's routine classes (tasks/kit/*routine*.py)
STUB_MODULES = ("msgpack",)   # box-side wire codecs the lab venv lacks; never called by a config accessor

SWEEP = r'''
import importlib, importlib.util, json, sys, types
for n in STUBS:
    try:
        __import__(n)
    except ImportError:
        sys.modules[n] = types.ModuleType(n)
out = {}
for tid, td, meta in JOBS:
    r = {"called": [], "skipped": [], "errors": []}
    try:
        mod, _, attr = meta["routine"].partition(":")
        spec = importlib.util.spec_from_file_location(f"chk_{tid}_routine", f"{td}/routine.py")
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        cls = getattr(m, attr or "Routine")
        gmod, _, gattr = meta["gt"].partition(":")
        gspec = importlib.util.spec_from_file_location(f"chk_{tid}_gt", f"{td}/gt.py")
        g = importlib.util.module_from_spec(gspec)
        gspec.loader.exec_module(g)
        if gattr and not callable(getattr(g, gattr, None)):
            r["errors"].append(f"referee {meta['gt']}: no callable {gattr}")
        o = cls.__new__(cls)
        rc = meta.get("routine_cfg") or {}
        steps = list(rc.get("steps") or [{k: rc[k] for k in ("target", "pick", "place", "place_check", "aside", "say") if k in rc}])
        for k, v in {"meta": meta, "rc": rc, "seed": 960016, "task_dir": td, "steps": steps, "cur": steps[0] if steps else {},
                     "kit": None, "obstacles": [], "placed": {}, "held": None, "withheld_fired": [], "spot": None,
                     "mainline": False, "report_fn": None, "next_action": None}.items():
            try:
                setattr(o, k, v)
            except Exception:
                pass
        for name in ACCESSORS:
            f = getattr(cls, name, None)
            if not callable(f):
                continue
            try:
                getattr(o, name)()
                r["called"].append(name)
            except AttributeError as e:
                r["skipped"].append(f"{name}: {e}"[:160])
            except TypeError as e:
                if "positional argument" in str(e) or "required" in str(e):
                    r["skipped"].append(f"{name}: needs arguments")
                else:
                    r["errors"].append(f"{name}: TypeError: {e}"[:300])
            except Exception as e:
                r["errors"].append(f"{name}: {type(e).__name__}: {e}"[:300])
    except Exception as e:
        r["errors"].append(f"import: {type(e).__name__}: {e}"[:300])
    out[tid] = r
print("SWEEP=" + json.dumps(out))
'''


def ready_era2(tasks_dir: Path) -> list[str]:
    """READY Era-2 tasks: task.json pool "ready" and a family other than 0 (stage/families.py numbering)."""
    out = []
    for p in sorted(Path(tasks_dir).glob("T*/task.json")):
        try:
            t = json.loads(p.read_text())
        except ValueError:
            continue
        if t.get("pool") == "ready" and t.get("family") not in (None, 0):
            out.append(t["id"])
    return out


def exam_tids(exam: dict) -> list[str]:
    g = (exam.get("graduated") or {}).get("tasks") or {}
    f = (exam.get("first_time") or {}).get("tasks") or {}
    return sorted(set(g) | set(f))


def compile_task(td: Path, lab: Path, exam: dict | None, stage_dir: Path) -> dict:
    import tasks.kit as K
    from stage import ftexam
    from tasks import validate as V
    from tasks.kit.stage import write_stage
    rec: dict = {"cells": 0, "specs": 0, "stages": 0, "errors": []}
    try:
        t = K.load(td)
        cells = V.cells(t)
        base = [K.base_episode(td, c["scenario"].split("/")[1], c["scenario"].split("/")[2], c["seed"]) for c in cells]
        rec["cells"] = len(base)
        specs = ftexam.compile_ft_cells(cells, "dev", "check-ready", False, library="learning.novel.library.r1",
                                        validation=True, tasks_root=td.parent)
        if exam is not None:
            from stage import round as R
            specs = R.exam_hooks(exam, specs)
        rec["specs"] = len(specs)
        if len(specs) != len(base):
            rec["errors"].append(f"compile: {len(specs)} specs for {len(base)} cells")
        if exam is None:   # D66: a dressing-level-3+ task's cells carry its own key (the exam's, under --exam)
            specs = V.dressed(t, specs)
        for s in specs:
            p = write_stage(t, td, s["params"]["kit"], stage_dir / t["id"], lab)
            if not p.read_text().strip():
                rec["errors"].append(f"stage {p.name}: empty")
            rec["stages"] += 1
    except Exception as e:  # noqa: BLE001 - every failure is the task's finding
        rec["errors"].append(f"compile: {type(e).__name__}: {e}"[:400])
    return rec


def dry_build(tids: list[str], tasks_dir: Path, lab: Path, python: str = LAB_PYTHON) -> dict:
    jobs = []
    for tid in tids:
        td = Path(tasks_dir) / tid
        jobs.append((tid, str(td), json.loads((td / "task.json").read_text())))
    py = os.pathsep.join([str(REPO), str(lab / "robots"), str(lab / "robots/vendor/openyam-bench"), str(lab)])
    env = {**os.environ, "PYTHONPATH": py, "OMP_NUM_THREADS": "2", "OPENBLAS_NUM_THREADS": "2", "MKL_NUM_THREADS": "2"}
    with tempfile.TemporaryDirectory(prefix="era2-sweep-") as d:
        (Path(d) / "jobs.json").write_text(json.dumps(jobs))
        code = (f"import json\nSTUBS = {STUB_MODULES!r}\nACCESSORS = {ACCESSORS!r}\n"
                f"JOBS = json.load(open({str(Path(d) / 'jobs.json')!r}))\n{SWEEP}")
        (Path(d) / "sweep.py").write_text(code)
        p = subprocess.run(["timeout", "600", python, str(Path(d) / "sweep.py")], capture_output=True, text=True,
                           env=env, cwd=str(REPO), stdin=subprocess.DEVNULL)
    for ln in p.stdout.splitlines():
        if ln.startswith("SWEEP="):
            return json.loads(ln[6:])
    return {tid: {"called": [], "skipped": [], "errors": [f"dry build did not run (rc {p.returncode}): "
                                                           f"{(p.stderr or p.stdout)[-300:]}"]} for tid in tids}


def check_ready(tasks_dir: Path = REPO / "tasks", exam: dict | None = None, lab: str | None = None,
                tids: list[str] | None = None, build: bool = True) -> dict:
    tasks_dir = Path(tasks_dir)
    want = list(tids or [])
    if not want:
        want = sorted(set(ready_era2(tasks_dir)) | set(exam_tids(exam) if exam else []))
    commit = lab or (exam or {}).get("lab_commit")
    if not commit:
        from stage import exam as X
        commit = X.lab_commit()
    labdir = LAB_ROOT / str(commit)
    res: dict = {"lab": str(commit), "tasks": {}, "ok": True}
    with tempfile.TemporaryDirectory(prefix="era2-check-") as d:
        for tid in want:
            res["tasks"][tid] = compile_task(tasks_dir / tid, labdir, exam, Path(d))
    if build:
        if not labdir.is_dir() or not Path(LAB_PYTHON).exists():
            res["build_missing"] = f"lab tree {labdir} or lab venv {LAB_PYTHON} missing"
        else:
            sw = dry_build(want, tasks_dir, labdir)
            for tid in want:
                res["tasks"][tid]["build"] = sw.get(tid) or {"errors": ["no dry-build result"]}
                res["tasks"][tid]["errors"] += [f"build: {e}" for e in res["tasks"][tid]["build"].get("errors") or []]
    res["ok"] = all(not r["errors"] for r in res["tasks"].values())
    if exam:   # a task and the task that supersedes it (task.json `supersedes`) never in one exam
        from scripts import era2 as E2  # noqa: PLC0415
        res["supersede"] = E2.supersede_problems(exam, tasks_dir)
        res["ok"] = res["ok"] and not res["supersede"]
    return res


def text(res: dict) -> str:
    out = [f"check-ready at lab {res['lab']}: {len(res['tasks'])} task(s)"]
    for tid, r in res["tasks"].items():
        b = r.get("build") or {}
        out.append(f"  {tid}: {'ok' if not r['errors'] else 'FAIL'}  cells {r['cells']}, specs {r['specs']}, stages "
                   f"{r['stages']}" + (f", accessors {len(b.get('called') or [])} called / {len(b.get('skipped') or [])} "
                                      f"skipped" if b else "")
                   + ("".join(f"\n      {e}" for e in r["errors"])))
    for x in res.get("supersede") or []:
        out.append(f"  FAIL {x}")
    if res.get("build_missing"):
        out.append(f"  dry build NOT run: {res['build_missing']}")
    out.append("check-ready: " + ("PASS" if res["ok"] and not res.get("build_missing") else "FAIL"))
    return "\n".join(out)
