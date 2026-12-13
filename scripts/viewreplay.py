#!/usr/bin/env python3
"""Decision identity of a library under the wide view (lineages 1-9) and the narrow view (D108 rule 3, exam key
`library_view: "narrow"`, floor/view.py), on logged questions: the night's code-gate replay (night/jlreplay.py: one
library copy per cell, made with the gate's `floor_sup`, every logged monitor / hold / accept / decide question with
its frames, sensors, caption and failure text, plus default_decide on every decide) put to two copies side by side:

- wide:   make(floor_sup(task_id)), decide(task_id, ...), S.TASK_TEXT a plain table with the cell's order under its id;
- narrow: make(CellView(floor_sup(task_id))) through floor.view.LibView, decide(kind, ...), S.TASK_TEXT the narrow
          registration's table (tasks/kit/register.py _Orders: the order under "kit").

Every answer must be equal (jlreplay.same: numbers within 1e-4; a recovery callable compared by its repr).

    python3 scripts/viewreplay.py collect --out SET CELL_DIR ...      (devbox: copy rows + frames of cell dirs)
    python3 scripts/viewreplay.py run --lib PKG --set SET [--out report.json]   (where the library's module loads:
                                                                     an x86_64 lane box, lab tree + repo on sys.path)
    python3 scripts/viewreplay.py box --box i-... --lib PKG --set SET  (devbox: installs the library as a lane does,
                                                                     ships SET + this repo's floor/ tasks/kit/ night/,
                                                                     runs `run` on the box in the lanes' python)

A cell dir is an episode output dir (spec.json, jev_calls.jsonl, crystal_frames/). Monitor rows are thinned to every
--monitor-every-th (decide, accept and hold rows are all kept). Exit 0 identical, 1 a difference, 2 could not run.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
import time
import types
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
KINDS = ("monitor", "hold", "accept", "decide")


# ------------------------------------------------------------------------------------------------ collect (devbox)
def collect(out: Path, cells: list[Path], monitor_every: int = 6) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    meta = []
    for i, c in enumerate(cells):
        try:
            spec = json.loads((c / "spec.json").read_text())
            rows = [json.loads(x) for x in (c / "jev_calls.jsonl").read_text().splitlines() if x.strip()]
        except (OSError, ValueError):
            continue
        rows = [r for r in rows if r.get("kind") in KINDS]
        keep, nmon = [], 0
        for r in rows:
            if r["kind"] == "monitor":
                nmon += 1
                if nmon % monitor_every:
                    continue
            keep.append(r)
        if not keep:
            continue
        name = f"c{i:04d}"
        (out / name).mkdir(exist_ok=True)
        for r in keep:
            for rel in r.get("log") or []:
                src = c / rel
                if src.is_file():
                    dst = out / name / rel
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(src, dst)
            r["dir"] = name
        (out / name / "rows.jsonl").write_text("".join(json.dumps(r) + "\n" for r in keep))
        fl = spec.get("floor") or {}
        meta.append({"cell": name, "task": spec.get("task"), "scenario": fl.get("scenario"),
                     "work_order": fl.get("work_order") or "", "rows": len(keep),
                     "kinds": {k: sum(1 for r in keep if r["kind"] == k) for k in KINDS}})
    (out / "cells.json").write_text(json.dumps(meta, indent=1))
    return {"cells": len(meta), "rows": sum(m["rows"] for m in meta)}


# ------------------------------------------------------------------------------------------------ run (box)
def _cmp(a):
    """An answer with every callable replaced by the repr of the library's own callable (floor.view keeps it as
    __wrapped__), addresses stripped: a recovery is compared by what it is, not where it lives."""
    if isinstance(a, dict):
        return {k: _cmp(v) for k, v in a.items()}
    if isinstance(a, (list, tuple)):
        return [_cmp(v) for v in a]
    if callable(a):
        return re.sub(r" at 0x[0-9a-f]+", "", repr(getattr(a, "__wrapped__", a)))
    return a


def _module(lib: Path):
    import importlib  # noqa: PLC0415
    sys.path.insert(0, str(lib.parent))
    shims = sorted(int(m.group(1)) for p in (lib / "library").glob("r*.py") if (m := re.fullmatch(r"r(\d+)\.py", p.name)))
    return importlib.import_module(f"{lib.name}.library.r{shims[-1]}"), f"r{shims[-1]}"


def run(lib: Path, sset: Path, out: Path | None = None) -> int:
    sys.path.insert(0, str(REPO))
    from floor import view as V  # noqa: PLC0415
    from learning.vla.jev import supervisor as S  # noqa: PLC0415
    from night import jlreplay as JR  # noqa: PLC0415
    from tasks.kit import register as RG  # noqa: PLC0415

    m, shim = _module(lib)
    plain = dict(S.TASK_TEXT)
    cells = json.loads((sset / "cells.json").read_text())
    rep: dict = {"library": lib.name, "shim": shim, "cells": [], "rows": 0, "answers": 0, "equal": 0, "diffs": [],
                 "answers_by": {}}
    fcache: dict = {}
    t0 = time.time()
    for c in cells:
        tid, order = str(c["task"]), c["work_order"] or None
        kind = V.kind_of(tid)
        wide_tt = dict(plain)
        if order:
            wide_tt[tid] = order
        RG._NARROW["names"] = {tid} if kind == V.KIT else set()
        narrow_tt = RG._Orders(plain)
        if order:
            narrow_tt[tid] = order
        S.TASK_TEXT = wide_tt
        wide = m.make(JR.floor_sup(tid))
        S.TASK_TEXT = narrow_tt
        view = V.cell_view(JR.floor_sup(tid))
        narrow = V.LibView(m.make(view), view, view.task)
        rows = [json.loads(x) for x in (sset / c["cell"] / "rows.jsonl").read_text().splitlines() if x.strip()]
        n_eq = n_ans = 0
        for i, r in enumerate(rows):
            frames = JR.load_frames(r, sset, fcache)
            calls = [r["kind"]] + (["default_decide"] if r["kind"] == "decide" else [])
            for kind_ in calls:
                outs = []
                for arm, lb, tt, task in (("wide", wide, wide_tt, tid), ("narrow", narrow, narrow_tt, tid)):
                    S.TASK_TEXT = tt
                    args = JR.call_args({**r, "kind": "decide" if kind_ == "default_decide" else r["kind"]}, task,
                                        frames)
                    if kind_ == "default_decide":
                        args = args[:3]
                    try:
                        a = getattr(lb, kind_)(*args)
                    except Exception as e:  # noqa: BLE001 - an error is an answer too: it must match
                        a = {"error": f"{type(e).__name__}: {e}"}
                    outs.append(JR.comparable(_cmp(a)))
                n_ans += 1
                w = outs[0]
                tag = ("none" if w is None else "error" if isinstance(w, dict) and "error" in w else
                       str(w.get("reflex") or w.get("action") or w.get("rule") or "answer") if isinstance(w, dict)
                       else "answer")
                if kind_ in ("decide", "default_decide", "accept"):
                    key = f"{kind_}:{tag}"
                    rep["answers_by"][key] = rep["answers_by"].get(key, 0) + 1
                else:
                    key = f"{kind_}:{'none' if w is None else 'answer'}"
                    rep["answers_by"][key] = rep["answers_by"].get(key, 0) + 1
                if JR.same(outs[0], outs[1]):
                    n_eq += 1
                elif len(rep["diffs"]) < 20:
                    rep["diffs"].append({"cell": c["cell"], "scenario": c["scenario"], "row": i, "call": kind_,
                                         "wide": outs[0], "narrow": outs[1]})
        rep["cells"].append({"cell": c["cell"], "scenario": c["scenario"], "kind": kind, "rows": len(rows),
                             "answers": n_ans, "equal": n_eq})
        rep["rows"] += len(rows)
        rep["answers"] += n_ans
        rep["equal"] += n_eq
    S.TASK_TEXT = plain
    rep["wall_s"] = round(time.time() - t0, 1)
    rep["ok"] = rep["answers"] > 0 and rep["equal"] == rep["answers"]
    txt = json.dumps(rep, indent=1, default=str)
    if out:
        Path(out).write_text(txt)
    print("VIEWREPLAY " + json.dumps({k: rep[k] for k in ("library", "shim", "rows", "answers", "equal", "ok",
                                                         "wall_s")}))
    return 0 if rep["ok"] else 1


# ------------------------------------------------------------------------------------------------ box (devbox)
def box(box_id: str, lib: Path, sset: Path, lab: str) -> int:
    sys.path.insert(0, str(REPO))
    from scripts import jlseed as JS  # noqa: PLC0415
    from stage import box as B  # noqa: PLC0415
    b = B.own_box(box_id)
    prefix = B.install_library(b, lib)
    home = "jh/viewreplay"
    B.bash(b, f"rm -rf ~/{home} && mkdir -p ~/{home}/repo/scripts ~/{home}/set", 60)
    for rel in ("floor", "tasks/__init__.py", "tasks/kit", "night", "veil", "scripts/viewreplay.py"):
        src = REPO / rel
        dest = f"{home}/repo/{rel}" + ("/" if src.is_dir() else "")
        B.bash(b, f"mkdir -p ~/{home}/repo/{Path(rel).parent}", 30)
        if B.rsync(b, str(src) + ("/" if src.is_dir() else ""), dest, 300, extra=["--exclude", "__pycache__",
                                                                                   "--exclude", "tests"]):
            raise SystemExit(f"rsync {rel} failed")
    if B.rsync(b, f"{sset}/", f"{home}/set/", 900):
        raise SystemExit("rsync of the replay set failed")
    py = JS.BOX_PYTHON
    lab_dir = f"~/jh/lab/{lab}"
    rc, o, e = B.bash(b, py + f"cd ~/{home} && PYTHONPATH={lab_dir}:{lab_dir}/robots:$HOME/{home}/repo "
                              f"OMP_NUM_THREADS=2 timeout 2400 $PY repo/scripts/viewreplay.py run "
                              f"--lib ~/jh/libs/{prefix} --set set --out report.json 2>err.log; echo RC=$?; "
                              f"tail -3 err.log", 2500)
    print(o[-3000:])
    if B.rsync(b, f"{home}/report.json", str(sset.parent / f"{sset.name}.report.json"), 120, down=True) == 0:
        print(f"report: {sset.parent / (sset.name + '.report.json')}")
    mm = re.search(r"RC=(\d+)", o)
    return int(mm.group(1)) if mm else 2


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("collect")
    c.add_argument("--out", required=True)
    c.add_argument("--monitor-every", type=int, default=6)
    c.add_argument("cells", nargs="+")
    r = sub.add_parser("run")
    r.add_argument("--lib", required=True)
    r.add_argument("--set", required=True)
    r.add_argument("--out")
    b = sub.add_parser("box")
    b.add_argument("--box", required=True)
    b.add_argument("--lib", required=True)
    b.add_argument("--set", required=True)
    b.add_argument("--lab", default="0c2757a")
    a = ap.parse_args(argv)
    if a.cmd == "collect":
        print(json.dumps(collect(Path(a.out), [Path(x) for x in a.cells], a.monitor_every)))
        return 0
    if a.cmd == "run":
        return run(Path(a.lib).resolve(), Path(a.set).resolve(), Path(a.out) if a.out else None)
    return box(a.box, Path(a.lib), Path(a.set).resolve(), a.lab)


if __name__ == "__main__":
    os.environ.setdefault("OMP_NUM_THREADS", "2")
    raise SystemExit(main())
