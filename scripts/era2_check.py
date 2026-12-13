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

Sealed-text lint (D132 ruling 8, the freeze's half; lineage 12 on, with --exam): no box package and no lane-bundle
file names a sealed task. The sealed ids are read in memory only (stage.cellpkg.sealed_all: every committed revision of
every exam file, the --exam file included; before the Vault draw that is every first-time task of the exam, since any
of them may be sealed) and never printed: the lint reports COUNTS only (sealed ids, packages, files, lines). Box
packages = the exam's graduated, first-time (dev or, before the draw, every one that may become dev) and carried tasks
whose package is in the checkout, as the box gets them (stage.cellpkg.strip_text when the exam / the operator file
sets task_package_text stripped, else as is), checked with the packager's own stage.cellpkg.sealed_text_check (a
package naming its own id is not a hit). Bundle files = stage.box.SRC_PATHS + KIT_PATHS as shipped (under
task_packages per_cell the kit's tests and *.md stay off the box), as is. --sealed-private FILE (mode 0600, never
under $JH_ROOT/runs) gets the locations: file and line, the sealed ids as labels A, B, ... (a package file's path names
its own task: before the draw that may be a first-time task, hence the private file). scripts/
freeze.sh runs `check-ready --exam ... --sealed-lint-only` before the Vault draw from lineage 12 on.
"""
from __future__ import annotations

import json
import os
import re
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


SEALED_LINT_FROM = 12   # D132 ruling 8: "for lineage 12's freeze"


def exam_lineage(exam_path: str | Path | None) -> int | None:
    """The lineage of an exam file from its name (pack/exams/lineage-N.json, a copy lineage-N.<x>.json); None if none."""
    m = re.search(r"lineage-(\d+)", Path(str(exam_path or "")).name)
    return int(m.group(1)) if m else None


def box_package_tids(exam: dict) -> list[str]:
    """Every task whose package may reach a lane box under this exam: graduated (known), first-time dev, and every
    first-time / carried task (before the draw any may become dev; after it the sealed ones have left the checkout)."""
    ft = exam.get("first_time") or {}
    ids = (set((exam.get("graduated") or {}).get("tasks") or {}) | set(ft.get("tasks") or {}) | set(ft.get("dev") or [])
           | set((exam.get("first_time_carry") or {}).get("tasks") or {}))
    return sorted(t for t in ids if re.match(r"^T\d{3,4}$", str(t)))   # tasks/tid.py TID_RE


def _skip(rel: Path, lean: bool, in_kit: bool) -> bool:
    import fnmatch
    from stage import cellpkg as CP   # noqa: PLC0415
    if any(fnmatch.fnmatch(part, pat) for part in rel.parts for pat in CP.IGNORE):
        return True
    # as stage.box.build_src's git archive under the key: :(exclude)tasks/kit/tests, :(exclude,glob)tasks/kit/**/*.md
    return lean and in_kit and (rel.parts[:3] == ("tasks", "kit", "tests") or rel.suffix == ".md")


def package_tar(tids: list[str], tasks_dir: Path, strip: bool) -> tuple[bytes, int]:
    """In memory, the packages' text files as the box gets them (members <TID>/<rel>; binary files left out, as
    sealed_text_check skips them) -> (tar bytes, text files)."""
    import io
    import tarfile
    from stage import cellpkg as CP   # noqa: PLC0415
    buf, n = io.BytesIO(), 0
    with tarfile.open(fileobj=buf, mode="w") as tf:
        for t in tids:
            src = Path(tasks_dir) / t
            for p in sorted(src.rglob("*")):
                rel = p.relative_to(src)
                if not p.is_file() or p.is_symlink() or _skip(rel, False, False):
                    continue
                data = p.read_bytes()
                if b"\0" in data[:8192]:   # binary (USD crate, textures): sealed_text_check skips it too
                    continue
                if strip:
                    try:
                        data = CP.strip_text(rel.as_posix(), data)
                    except Exception:   # noqa: BLE001 - text the stripper cannot parse: check it as is (stricter)
                        pass
                ti = tarfile.TarInfo(f"{t}/{rel.as_posix()}")
                ti.size = len(data)
                tf.addfile(ti, io.BytesIO(data))
                n += 1
    return buf.getvalue(), n


def bundle_tar(repo: Path, lean: bool) -> tuple[bytes, int]:
    """In memory, the lane bundle's own text files (stage.box SRC_PATHS + KIT_PATHS, as shipped) -> (tar bytes, files)."""
    import io
    import tarfile
    from stage import box as B   # noqa: PLC0415
    buf, n = io.BytesIO(), 0
    with tarfile.open(fileobj=buf, mode="w") as tf:
        for top in (*B.SRC_PATHS, *B.KIT_PATHS):
            s = Path(repo) / top
            files = [s] if s.is_file() else sorted(p for p in s.rglob("*") if p.is_file()) if s.is_dir() else []
            for p in files:
                rel = p.relative_to(repo)
                if p.is_symlink() or _skip(rel, lean, rel.parts[:2] == ("tasks", "kit")):
                    continue
                data = p.read_bytes()
                if b"\0" in data[:8192]:
                    continue
                ti = tarfile.TarInfo(f"_bundle/{rel.as_posix()}")   # '_bundle' is no task: every sealed id counts
                ti.size = len(data)
                tf.addfile(ti, io.BytesIO(data))
                n += 1
    return buf.getvalue(), n


def sealed_text_lint(exam: dict, exam_path: str | Path, tasks_dir: Path = REPO / "tasks", repo: Path = REPO,
                     sealed: set[str] | None = None, private: Path | None = None) -> dict:
    """D132 r8 at the freeze: counts only (no id, no file of a package). -> {ok, sealed, packages, package_files,
    bundle_files, text, hits: {package: {files, lines}, bundle: {files, lines}}, error?}."""
    from stage import cellpkg as CP   # noqa: PLC0415
    rec: dict = {"ok": False, "sealed": 0, "packages": 0, "packages_absent": 0, "package_files": 0, "bundle_files": 0,
                 "text": None, "hits": {"package": {"files": 0, "lines": 0}, "bundle": {"files": 0, "lines": 0}}}
    try:
        if sealed is None:
            CP._SEALED_ALL.pop(str(exam_path), None)
            sealed = set(CP.sealed_all(str(exam_path)))
        strip = CP.text_on(exam, str(exam_path))
        lean = CP.on(exam)
    except (CP.CellPkgError, OSError, ValueError) as e:   # the message names no id (sealed_tids / text_on errors)
        rec["error"] = f"sealed set or package-text mode unreadable: {type(e).__name__}"
        return rec
    rec["sealed"], rec["text"] = len(sealed), ("stripped" if strip else "as is")
    if not sealed:
        rec["error"] = "no sealed set to check against (refusing, as the packager does)"
        return rec
    want = box_package_tids(exam)
    have = [t for t in want if (Path(tasks_dir) / t).is_dir()]
    rec["packages"], rec["packages_absent"] = len(have), len(want) - len(have)
    locs: list[dict] = []
    for kind in ("package", "bundle"):
        bad, nfiles = [], 0
        # one package at a time (the box packages are ~1 GB on disk, mostly binary): memory stays one package's text
        for data, k in ((package_tar([t], Path(tasks_dir), strip) for t in have) if kind == "package"
                        else [bundle_tar(Path(repo), lean)]):
            nfiles += k
            bad += CP.sealed_text_check(data, set(sealed))
        rec[f"{kind}_files"] = nfiles
        rec["hits"][kind] = {"files": len({b.rsplit(":", 2)[0] for b in bad}), "lines": len(bad)}
        for b in bad:
            member, ln, ids = b.rsplit(":", 2)
            locs.append({"kind": kind, "file": member.removeprefix("_bundle/") if kind == "bundle" else f"tasks/{member}",
                         "line": int(ln), "ids": ids.strip().removeprefix("id ")})
    if private is not None:   # file + line + labels; a package file's path names its own task, never a sealed one it names
        from stage import neverheld as NH   # noqa: PLC0415
        NH.write_private(Path(private), {"labels": "A, B, ... = the sealed ids in sorted order (never written)",
                                         "hits": locs})
    rec["ok"] = not locs
    return rec


def sealed_lint_text(lint: dict, n: int | None) -> str:
    h = lint["hits"]
    return (f"  sealed-text lint (D132 r8, lineage {n}): {lint['sealed']} sealed id(s) read in memory, never printed; "
            f"{lint['packages']} box package(s) ({lint['package_files']} text files, text {lint['text']}; "
            f"{lint['packages_absent']} not in the checkout), {lint['bundle_files']} bundle text file(s): naming a sealed "
            f"task: "
            f"package files {h['package']['files']} ({h['package']['lines']} lines), bundle files {h['bundle']['files']} "
            f"({h['bundle']['lines']} lines) -> {'ok' if lint['ok'] else 'FAIL'}"
            + (f" ({lint['error']})" if lint.get("error") else ""))


def check_ready(tasks_dir: Path = REPO / "tasks", exam: dict | None = None, lab: str | None = None,
                tids: list[str] | None = None, build: bool = True, exam_path: str | Path | None = None,
                lineage: int | None = None, sealed_lint_only: bool = False,
                sealed_private: Path | None = None) -> dict:
    tasks_dir = Path(tasks_dir)
    n = lineage if lineage is not None else exam_lineage(exam_path)
    lint = None
    if exam is not None and exam_path is not None and n is not None and n >= SEALED_LINT_FROM:
        lint = sealed_text_lint(exam, exam_path, tasks_dir, tasks_dir.resolve().parent, private=sealed_private)
    if sealed_lint_only:
        if lint is None:
            lint = {"ok": False, "error": f"no lint: needs --exam of lineage >= {SEALED_LINT_FROM}", "sealed": 0,
                    "packages": 0, "packages_absent": 0, "package_files": 0, "bundle_files": 0, "text": None,
                    "hits": {"package": {"files": 0, "lines": 0}, "bundle": {"files": 0, "lines": 0}}}
        return {"lab": None, "tasks": {}, "ok": lint["ok"], "sealed_lint": lint, "lineage": n}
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
    if lint is not None:
        res["sealed_lint"], res["lineage"] = lint, n
        res["ok"] = res["ok"] and lint["ok"]
    return res


def text(res: dict) -> str:
    if res.get("lab") is None and "sealed_lint" in res:   # --sealed-lint-only
        return "\n".join(["check-ready (sealed-text lint only):", sealed_lint_text(res["sealed_lint"], res.get("lineage")),
                          "check-ready: " + ("PASS" if res["ok"] else "FAIL")])
    out = [f"check-ready at lab {res['lab']}: {len(res['tasks'])} task(s)"]
    for tid, r in res["tasks"].items():
        b = r.get("build") or {}
        out.append(f"  {tid}: {'ok' if not r['errors'] else 'FAIL'}  cells {r['cells']}, specs {r['specs']}, stages "
                   f"{r['stages']}" + (f", accessors {len(b.get('called') or [])} called / {len(b.get('skipped') or [])} "
                                      f"skipped" if b else "")
                   + ("".join(f"\n      {e}" for e in r["errors"])))
    for x in res.get("supersede") or []:
        out.append(f"  FAIL {x}")
    if res.get("sealed_lint"):
        out.append(sealed_lint_text(res["sealed_lint"], res.get("lineage")))
    if res.get("build_missing"):
        out.append(f"  dry build NOT run: {res['build_missing']}")
    out.append("check-ready: " + ("PASS" if res["ok"] and not res.get("build_missing") else "FAIL"))
    return "\n".join(out)
