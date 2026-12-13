"""The look skill's distillation set (D61, docs/concepts/vlm-skill.md "The data"): train cells only.

    cells = scan(runs_root, exam, lineages)            # train cells of the lineages' runs (spec.json only), refusals
    exs = cell_examples(cell)                           # one cell's examples: jev / jane / gt, every question
    sel = select(cfg, key, exam, exs)                   # sources, questions, max_per_cell, holdback, rebalance
    out = build(dest, config=..., exam=...)             # the dataset dir (vlm-common contract) + manifest.json

    python3 -m vlm.data build --dest DIR [--config FILE] [--exam FILE] [--runs DIR] [--lineages lineage-1,...]
    python3 -m vlm.data build --into PARENT ...        # the dir is PARENT/<manifest sha16>
    python3 -m vlm.data stats --dest DIR

**Which cells.** Under `runs/lineage-*/`: `shared/day-*/<cell>`, `shared/rehearse-*/<cell>` (the base rehearsals),
`rounds/*/shifts/<shift>/<cell>` (day links, rehearsals `rehearse-*-new` / `-old`; the same dirs also hold dev and
guard shifts, which are refused) and `rounds/*/_void-night-*/shifts/*/<cell>` (scanned, refused: a voided night).
A cell counts ONLY if, in this order and reading nothing but its spec.json:
its path (relative to the run, after links) has no split word (`night.trainset.split_words`), is no superseded
`_attempts` / voided `_void*` dir, its realpath is inside its run and not under /data/jane-hegemon/sealed or the Vault;
its spec says split train (floor and jh) and phase day / rehearse; `night.trainset.cell_problem(cell, exam)` is None
for the exam given (lineage 4 by default) AND for the cell's own lineage's exam (`pack/exams/lineage-N.json`;
lineage 1 ran on `pack/exam.json`); the task is not P1 and not a first-time task (T<nnn>); the cell finished
(result.json and jev_calls.jsonl exist). Frames, labels and traces of any other cell are never opened.
TODO: first-time tasks' train cells exist only after graduation; admit graduated T<nnn> train cells then
(cell_problem already knows graduated scenarios), with their compiled work order as the `task` context.

**Examples** (one per question asked of a logged frame triple; `crystal_frames/<n>_<tag>_<cam>.jpg`, cams by suffix):
- `jev`: rows src `l2` (or no src) with ok and a non-empty `log`: monitor -> `monitor` (its `probs`, normalised over
  the three choices) and `hand` (yes = `hand`); decide -> `next` (`probs`, else one-hot `choice`) and `hand` when
  present; accept -> `go_on` (`p_go_on`, else one-hot `go_on`); hold -> `hand`.
- `jane`: rows src `l2j` kind decide, ok, not `sent: false` -> `next`, one-hot of the row's `choice` (Jane's answer;
  `why` / `jev` / `trigger` are not used). Other Jane rows are skipped.
- `gt`: every row's logged triple (any src, L1 included: L1 answers are never labels, only their frames) -> `where`
  and `placed` from the cell's `trace.json` at t = the row's `t_obs` (else `t_apply`): the nearest entry with
  |dt| <= 0.15 s, else no ground truth. Regions: air -> gripper, dish -> source, boat / boat_rim -> target,
  bench -> bench, floor -> unseen (the lab floor below the bench), no `p` -> unseen; unknown -> skipped (counted).
  placed = yes iff region boat and the item is still (speed from the neighbouring trace entries < 5 mm/s); boat_rim
  and every other region -> no; no `p`, or boat without a speed -> no `placed` example. `upright`: none for P4a
  (the ball has no orientation).
Context: task = the work order text as Jev gets it (the supervisor's TASK_TEXT), stage = the row's `stage`, failure =
a decide row's `failure`, check = an accept row's `check`.
- `multiscene` (D68, only when the candidate weights it and the exam key pins `data.multiscene_set`): the ground truth
  of the multi-scene train-only set (data/multiscene: dressed P4a train seeds and the dropped first-time tasks' rooms),
  `hand`, `where`, `placed`, `upright` per frame triple, context task = the row's work order, stage = its step caption.
  The set is re-checked on every build (files by sha256, pools re-read: rows of a task that left the dropped pool are
  left out). Cells `ms/<task>/<condition>/s<seed>` (one episode), held back by the same scene rule, or by room
  (`ms_holdout_scenes`, the leave-scene-out test). With any of them in the training part, every question's training
  rows are cut so no room (the ledger's scene type; P4a = lab bench) holds more than `data.max_scene_share` (<= 0.5,
  D60), after the per-question cap too.

Stdlib only; the diversity's Vendi runs night/embed.py in a separate interpreter that has torch (JH_VLM_EMBED_PYTHON,
default the jlib-cache venv), on at most 512 top frames, and is skipped with a reason when there is none.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path

from night import diversity as DV
from night import trainset as TS
from stage import firsttime as FT
from vlm import key as K
from vlm import manifest as M

REPO = Path(__file__).resolve().parents[1]
RUNS_ROOT = TS.RUNS_ROOT
EXAMS_DIR = REPO / "pack" / "exams"
DEFAULT_EXAM = EXAMS_DIR / "lineage-4.json"
LINEAGE1_EXAM = REPO / "pack" / "exam.json"      # lineage 1 ran on the original exam file (no lineage-1.json)
DEFAULT_LINEAGES = ("lineage-1", "lineage-2", "lineage-3", "lineage-4")
SEALED_ROOTS = ("/data/jane-hegemon/sealed", "/data/jane-hegemon/vault")
SCAN_GLOBS = ("shared/*/*", "rounds/*/shifts/*/*", "rounds/*/_void-night*/shifts/*/*")
TRAIN_PHASES = ("day", "rehearse")
FORBIDDEN_TASKS = ("P1",)
# the cell path patterns a train cell may have (relative to its run, after links)
CELL_PATH = re.compile(r"^(?:shared/(?:day|rehearse)-[^/]+|rounds/[^/]+/shifts/(?:day[^/]*|rehearse-[^/]+))/[^/]+$")
# learning/vla/jev/supervisor.py TASK_TEXT (the lab tree, read only): what Jev's prompt and the hook call the task
TASK_TEXT = {"P4a": "move the white ceramic ball (densetone) from its sample dish into the alumina boat"}
REGION = {"air": "gripper", "dish": "source", "boat": "target", "boat_rim": "target", "bench": "bench",
          "floor": "unseen"}
GT_DT_S = 0.15
STILL_MM_S = 5.0
SOURCE_ORDER = {"jev": 0, "jane": 1, "teacher": 2, "gt": 3, "multiscene": 3}
MS_QUESTIONS = ("hand", "where", "placed", "upright")
P4A_SCENE = "lab bench"     # tasks/diversity-ledger.json scene_type of P4a
FRAME = re.compile(r"^crystal_frames/[A-Za-z0-9_.-]+_(top|wrist_l|wrist_r)\.jpe?g$")
EMBED_PYTHON = os.environ.get("JH_VLM_EMBED_PYTHON", "/data/jane-hegemon/jlib-cache/venv/bin/python")
VENDI_MAX = 512
SCHEMA = "vlm-dataset/1"


# ------------------------------------------------------------------------------------------------ helpers
def _read_json(p: Path):
    try:
        return json.loads(Path(p).read_text())
    except (OSError, ValueError):
        return None


def _rows(p: Path) -> list:
    out = []
    try:
        text = Path(p).read_text(errors="replace")
    except OSError:
        return out
    for line in text.splitlines():
        try:
            r = json.loads(line)
        except ValueError:
            continue
        if isinstance(r, dict):
            out.append(r)
    return out


def _sha(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


def _dumps(obj) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


holdback_of = M.holdback_of   # whole scenes: int(sha256(scenario#seed)[:8], 16) % holdback_mod == 0 (vlm/manifest.py)


def lineage_exam(lineage: str, exams_dir: Path = EXAMS_DIR) -> dict | None:
    """The exam the lineage ran on: pack/exams/<lineage>.json (lineage 1: pack/exam.json); None when unknown."""
    p = Path(exams_dir) / f"{lineage}.json"
    if not p.is_file() and lineage == "lineage-1":
        p = LINEAGE1_EXAM if Path(exams_dir) == EXAMS_DIR else Path(exams_dir) / "exam.json"
    return _read_json(p) if p.is_file() else None


def _under(path: str, roots) -> bool:
    for r in roots:
        r = os.path.realpath(r)
        if path == r or path.startswith(r + "/"):
            return True
    return False


# ------------------------------------------------------------------------------------------------ cells
def cell_check(run: Path, cdir: Path, exam: dict, own_exam: dict | None, sealed_roots=SEALED_ROOTS):
    """-> (cell record, None) or (None, (reason bucket, detail)). Judged by the cell's real path (links resolved: a
    shift dir that links to a shared day is that day's cell); reads only its spec.json, and only after the path
    checks."""
    real = os.path.realpath(cdir)
    rrun = os.path.realpath(run)
    if _under(real, sealed_roots):
        return None, ("sealed", real)
    if not real.startswith(rrun + "/"):
        return None, ("outside the run", real)
    rel = os.path.relpath(real, rrun)
    w = TS.split_words(rel)
    if w:
        return None, (f"split word '{w}' in path", rel)
    if "/_attempts" in "/" + rel or "/_void" in "/" + rel:
        return None, ("superseded attempt or voided night", rel)
    if not CELL_PATH.match(rel):
        return None, ("not a train shift dir", rel)
    spec = _read_json(Path(real) / "spec.json")
    if not isinstance(spec, dict):
        return None, ("unreadable spec", rel)
    fl, jh = spec.get("floor") or {}, spec.get("jh") or {}
    if fl.get("split") != "train" or jh.get("split", "train") != "train":
        return None, (f"spec split {fl.get('split')!r}", rel)
    if fl.get("phase") not in TRAIN_PHASES:
        return None, (f"spec phase {fl.get('phase')!r}", rel)
    cell = {"scenario": fl.get("scenario"), "seed": fl.get("cell_seed", jh.get("seed"))}
    why = TS.cell_problem(cell, exam)
    if why and own_exam is not None:   # an older lineage's train block is judged on its own exam (l10-vlm-cells)
        why = M.archived_cell_problem(cell, exam, own_exam)
    if why:
        return None, ("cell_problem (exam)", f"{rel}: {why}")
    if own_exam is None:
        return None, ("no exam for its lineage", rel)
    why = TS.cell_problem(cell, own_exam)
    if why:
        return None, ("cell_problem (own lineage's exam)", f"{rel}: {why}")
    scen, seed = str(cell["scenario"]), int(cell["seed"])
    task, cond, prof = scen.split("/")
    if task in FORBIDDEN_TASKS:
        return None, (f"task {task}", rel)
    if FT.tid_of(scen) or re.match(r"^T\d+$", task):
        return None, ("first-time task", rel)
    if not (Path(real) / "jev_calls.jsonl").is_file() or not (Path(real) / "result.json").is_file():
        return None, ("unfinished cell (no result.json / jev_calls.jsonl)", rel)
    return {"cell": f"{run.name}/{rel}", "dir": real, "lineage": run.name, "scenario": scen, "seed": seed,
            "task": task, "condition": cond, "profile": prof, "phase": fl.get("phase"), "split": "train",
            "spec_task": spec.get("task") or task}, None


def scan(runs_root=RUNS_ROOT, exam: dict | None = None, lineages=DEFAULT_LINEAGES, exams_dir: Path = EXAMS_DIR,
         sealed_roots=SEALED_ROOTS, refused: Counter | None = None, problems: list | None = None) -> list[dict]:
    """The train cells of the lineages' runs (see the module doc), deduplicated by realpath, sorted by cell id.
    Refusals are counted by reason in `refused` and listed in `problems` (when given)."""
    exam = exam if exam is not None else json.loads(DEFAULT_EXAM.read_text())
    seen, out = set(), []
    for lin in lineages:
        run = Path(runs_root) / lin
        if not run.is_dir():
            continue
        own = lineage_exam(lin, exams_dir)
        cands = sorted({p for g in SCAN_GLOBS for p in run.glob(g) if (p / "spec.json").is_file()})
        for cdir in cands:
            real = os.path.realpath(cdir)
            if real in seen:
                continue
            seen.add(real)
            rec, why = cell_check(run, cdir, exam, own, sealed_roots)
            if rec is None:
                if refused is not None:
                    refused[why[0]] += 1
                if problems is not None:
                    problems.append({"path": f"{lin}/{os.path.relpath(cdir, run)}", "reason": why[0],
                                     "detail": why[1]})
                continue
            out.append(rec)
    return sorted(out, key=lambda c: c["cell"])


# ------------------------------------------------------------------------------------------------ examples
def _norm(probs: dict, choices: list) -> dict | None:
    try:
        vals = {c: max(0.0, float((probs or {}).get(c) or 0.0)) for c in choices}
    except (TypeError, ValueError):
        return None
    tot = sum(vals.values())
    if not tot > 0:
        return None
    return {c: round(v / tot, 6) for c, v in vals.items()}


def _onehot(choice, choices: list) -> dict | None:
    return {c: (1.0 if c == choice else 0.0) for c in choices} if choice in choices else None


def _yesno(p) -> dict | None:
    try:
        p = float(p)
    except (TypeError, ValueError):
        return None
    if not 0.0 <= p <= 1.0:
        return None
    return {"yes": round(p, 6), "no": round(1.0 - p, 6)}


def frames_of(row: dict, cdir: Path) -> dict | None:
    """The row's logged triple -> {cam: absolute path} (top required; every path a plain file inside the cell)."""
    out = {}
    for rel in row.get("log") or []:
        m = FRAME.match(str(rel))
        if not m:
            return None
        p = Path(cdir) / rel
        if p.is_symlink() or not p.is_file():
            return None
        out[m.group(1)] = str(p)
    return out if "top" in out else None


def _trace(cdir: Path) -> list:
    t = _read_json(Path(cdir) / "trace.json")
    tr = t.get("trace") if isinstance(t, dict) else t
    return [e for e in tr or [] if isinstance(e, dict) and isinstance(e.get("t"), (int, float))]


HAND_IN_S = 0.5     # a frame counts as "hand in view" this long after the hand's start and before its end
HAND_OUT_S = 1.0    # and as "no hand" only this far from every hand window (the edges get no label)


def hand_windows(cdir: Path) -> list[tuple[float, float]] | None:
    """The person's-hand windows of a cell from its trace.json events (the lab's own record): a chaos_tick `hand`
    (start, sim time) to its `hand_done` (end); a start that was skipped (no pose found) has no window; a start without
    an end ends at its plan's t_end. None: the cell has no hand event at all (no ground truth for `hand` here)."""
    t = _read_json(Path(cdir) / "trace.json")
    evs = t.get("events") if isinstance(t, dict) else None
    out, start, seen = [], None, False
    for e in sorted((e for e in evs or [] if isinstance(e, dict) and e.get("event") == "chaos_tick"
                     and isinstance(e.get("t"), (int, float))), key=lambda e: e["t"]):
        info = e.get("info") or {}
        if "hand" in info:
            seen = True
            if info.get("skip"):
                continue
            plan = info.get("plan") or {}
            t_end = plan.get("t_end")
            start = (float(e["t"]), float(e["t"]) + float(t_end) - float(info.get("t_rel") or 0.0)
                     if isinstance(t_end, (int, float)) else None)
        elif "hand_done" in info and start is not None:
            out.append((start[0], float(e["t"])))
            start = None
    if start is not None and start[1] is not None:
        out.append(start)
    return out if seen else None


def hand_at(windows: list[tuple[float, float]], t: float) -> str | None:
    """"yes" inside a window (HAND_IN_S from its edges), "no" HAND_OUT_S away from every window, else None."""
    if t is None:
        return None
    if any(a + HAND_IN_S <= t <= b - HAND_IN_S for a, b in windows):
        return "yes"
    if all(t < a - HAND_OUT_S or t > b + HAND_OUT_S for a, b in windows):
        return "no"
    return None


def _speed_mm_s(tr: list, i: int) -> float | None:
    """|dp|/dt from the neighbouring entries (central difference; one side at the ends), mm/s."""
    def pos(j):
        return tr[j].get("p") if 0 <= j < len(tr) else None
    a, b = (i - 1, i + 1)
    if pos(a) is None:
        a = i
    if pos(b) is None:
        b = i
    if a == b or pos(a) is None or pos(b) is None:
        return None
    dt = float(tr[b]["t"]) - float(tr[a]["t"])
    if dt <= 0:
        return None
    d = sum((float(x) - float(y)) ** 2 for x, y in zip(pos(b), pos(a))) ** 0.5
    return d * 1000.0 / dt


def gt_at(tr: list, t: float, skipped: Counter | None = None) -> dict | None:
    """{"where": choice, "placed": "yes"/"no"/None} from the trace entry nearest to t (|dt| <= 0.15 s), else None."""
    if not tr or t is None:
        return None
    i = min(range(len(tr)), key=lambda j: (abs(float(tr[j]["t"]) - t), j))
    if abs(float(tr[i]["t"]) - t) > GT_DT_S:
        if skipped is not None:
            skipped["gt: no trace entry within 0.15 s"] += 1
        return None
    e = tr[i]
    if e.get("p") is None:
        return {"where": "unseen", "placed": None, "region": None}
    reg = e.get("region")
    if reg not in REGION:
        if skipped is not None:
            skipped[f"gt: unknown region {reg!r}"] += 1
        return None
    placed = "no"
    if reg == "boat":
        v = _speed_mm_s(tr, i)
        placed = None if v is None else ("yes" if v < STILL_MM_S else "no")
    return {"where": REGION[reg], "placed": placed, "region": reg}


def cell_examples(cell: dict, skipped: Counter | None = None) -> list[dict]:
    """Every example of one train cell (all sources, all questions; select() filters). Each example follows the
    dataset contract plus '_frames' {cam: absolute path} (dropped when written)."""
    skipped = skipped if skipped is not None else Counter()
    cdir = Path(cell["dir"])
    rows = _rows(cdir / "jev_calls.jsonl")
    tr = None
    hw = hand_windows(cdir)   # ground truth for `hand` only in cells with hand events (both answers, balanced-ish)
    task_text = TASK_TEXT.get(cell["task"], cell["spec_task"])
    out = []

    def add(i, q, src, target, frames, row, t):
        if target is None:
            skipped[f"{src}: no usable target for {q}"] += 1
            return
        out.append({
            "id": _sha(f"{cell['cell']}\0{i}\0{q}\0{src}")[:16], "q": q, "choices": list(K.QUESTIONS[q]["choices"]),
            "target": target, "_frames": frames,
            "ctx": {"task": task_text, "stage": str(row.get("stage") or ""),
                    "failure": str(row.get("failure") or "") if row.get("kind") == "decide" else "",
                    "check": str(row.get("check") or "") if row.get("kind") == "accept" else ""},
            "source": src, "cell": cell["cell"], "_scenario": cell["scenario"], "_seed": cell["seed"],
            "meta": {"task": cell["task"], "condition": cell["condition"], "profile": cell["profile"],
                     "lineage": cell["lineage"], "t_obs": t}})

    for i, row in enumerate(rows):
        if not row.get("log"):
            continue
        frames = frames_of(row, cdir)
        if frames is None:
            skipped["row: frames missing, not a plain file, or no top camera"] += 1
            continue
        t = row.get("t_obs", row.get("t_apply"))
        t = float(t) if isinstance(t, (int, float)) else None
        src, kind = row.get("src"), row.get("kind")
        if src in ("l2", None):
            if row.get("ok") is False:
                skipped["jev: ok false"] += 1
            elif kind == "monitor":
                add(i, "monitor", "jev", _norm(row.get("probs"), K.QUESTIONS["monitor"]["choices"]), frames, row, t)
                add(i, "hand", "jev", _yesno(row.get("hand")), frames, row, t)
            elif kind == "decide":
                ch = K.QUESTIONS["next"]["choices"]
                add(i, "next", "jev", _norm(row["probs"], ch) if row.get("probs") else _onehot(row.get("choice"), ch),
                    frames, row, t)
                if row.get("hand") is not None:
                    add(i, "hand", "jev", _yesno(row.get("hand")), frames, row, t)
            elif kind == "accept":
                if row.get("p_go_on") is not None:
                    p = _yesno(row.get("p_go_on"))
                    tgt = {"GO_ON": p["yes"], "STOP": p["no"]} if p else None
                else:
                    tgt = _onehot({True: "GO_ON", False: "STOP"}.get(row.get("go_on")), ["GO_ON", "STOP"])
                add(i, "go_on", "jev", tgt, frames, row, t)
            elif kind == "hold":
                add(i, "hand", "jev", _yesno(row.get("hand")), frames, row, t)
            else:
                skipped[f"jev: kind {kind!r}"] += 1
        elif src == "l2j":
            if kind != "decide":
                skipped[f"jane: kind {kind!r}"] += 1
            elif row.get("ok") is False or row.get("sent") is False:
                skipped["jane: ok or sent false"] += 1
            else:
                add(i, "next", "jane", _onehot(row.get("choice"), K.QUESTIONS["next"]["choices"]), frames, row, t)
        # ground truth on the frames of every row (L1 included)
        if hw is not None:
            h = hand_at(hw, t)
            if h is not None:
                add(i, "hand", "gt", _onehot(h, ["yes", "no"]), frames, row, t)
        if tr is None:
            tr = _trace(cdir)
        g = gt_at(tr, t, skipped)
        if g is None:
            continue
        add(i, "where", "gt", _onehot(g["where"], K.QUESTIONS["where"]["choices"]), frames, row, t)
        if g["placed"] is not None:
            add(i, "placed", "gt", _onehot(g["placed"], ["yes", "no"]), frames, row, t)
    return out


# ------------------------------------------------------------------------------------------------ the multi-scene set
def multiscene_set(key: dict | None):
    """The set dir the exam key pins (data.multiscene_set), or None."""
    sha = ((key or {}).get("data") or {}).get("multiscene_set")
    if not sha:
        return None
    from data.multiscene import build as MB  # noqa: PLC0415
    return MB.find_set(sha)


def multiscene_examples(key: dict | None, exam: dict, skipped: Counter | None = None) -> tuple[list[dict], dict, dict]:
    """(examples, cell records by cell id, info) of the pinned multi-scene set; nothing when the key pins none."""
    skipped = skipped if skipped is not None else Counter()
    d = multiscene_set(key)
    if d is None:
        return [], {}, {}
    from data.multiscene import build as MB  # noqa: PLC0415
    from data.multiscene import leak as ML  # noqa: PLC0415
    man, rows = MB.load_set(d)
    rows, gone = ML.admitted_rows(rows, exam)
    sha = MB.set_sha(d)
    out, cells = [], {}
    for r in rows:
        cell = f"ms/{r['episode']}"
        cells.setdefault(cell, {"cell": cell, "lineage": "multiscene", "split": "train", "seed": int(r["seed"]),
                                "scenario": r["scenario"], "task": r["task"], "phase": "multiscene",
                                "dir": str(d), "set": sha, "scene": r["scene"]})
        frames = {c: str(d / rel) for c, rel in (r.get("frames") or {}).items() if c in K.CAMS}
        if "top" not in frames:
            skipped["multiscene: no top frame"] += 1
            continue
        for q in MS_QUESTIONS:
            ans = (r.get("labels") or {}).get(q)
            if ans is None:
                continue
            tgt = _onehot(ans, K.QUESTIONS[q]["choices"])
            if tgt is None:
                skipped[f"multiscene: answer {ans!r} for {q}"] += 1
                continue
            out.append({"id": _sha(f"{cell}\0{r['k']}\0{q}\0multiscene")[:16], "q": q,
                        "choices": list(K.QUESTIONS[q]["choices"]), "target": tgt, "_frames": frames,
                        "ctx": {"task": r["work_order"], "stage": str(r.get("stage") or ""), "failure": "", "check": ""},
                        "source": "multiscene", "cell": cell, "_scenario": r["scenario"], "_seed": int(r["seed"]),
                        "meta": {"task": r["task"], "condition": f"{r['task']}:{r['condition']}", "profile": "reg",
                                 "lineage": "multiscene", "t_obs": r.get("t"), "scene": r["scene"],
                                 "lighting": r["lighting"]}})
    info = {"set": sha, "rows": len(rows), "left_out": gone, "examples": len(out), "cells": len(cells)}
    return out, cells, info


def scene_of(e: dict) -> str | None:
    """An example's room (the ledger's scene type): its meta's, else P4a's (every lineage cell is the P4a bench)."""
    m = e.get("meta") or {}
    return m.get("scene") or (P4A_SCENE if m.get("task") == "P4a" else None)


def cap_scenes(rows: list[dict], max_share: float, seed: int, dropped: Counter) -> list[dict]:
    """Per question, no room above max_share of the rows: how many each room keeps is night.diversity.rebalance's
    answer on scene_of; which ones, answers first (Jev, Jane, the teacher), then ground truth, in a fixed draw."""
    out = []
    for q in sorted({e["q"] for e in rows}):
        part = sorted((e for e in rows if e["q"] == q), key=lambda e: e["id"])
        n = Counter(scene_of(e) for e in DV.rebalance(part, scene_of, float(max_share), rng=0))
        by: dict = {}
        for e in part:
            by.setdefault(scene_of(e), []).append(e)
        for room, es in by.items():
            es = sorted(es, key=lambda e: (SOURCE_ORDER[e["source"]], _sha(f"{seed}\0scene\0{e['id']}")))
            out += es[:n.get(room, 0)]
        dropped["max_scene_share"] += len(part) - sum(n.values())
    return out


# ------------------------------------------------------------------------------------------------ teacher labels
TEACHER_AGREE = ("strict", "occluded")


def teacher_agrees(r: dict, rule: str = "strict") -> bool:
    """strict: vlm/label.py's `agree` (where and placed match the ground truth). occluded: also a frame-set where the
    teacher sees a person's hand (p >= 0.5) and says the item is not visible while the ground truth has it on the
    bench (a hand over or holding the item hides it; the strict rule drops exactly the hand frames)."""
    if r.get("status") != "ok" or not isinstance(r.get("teacher"), dict):
        return False
    if r.get("agree") is True:
        return True
    t, g = r["teacher"], r.get("gt") or {}
    return (rule == "occluded" and t.get("where") == "unseen" and float(t.get("hand") or 0.0) >= 0.5
            and g.get("where") not in (None, "unseen"))


def read_teacher(path, rule: str = "strict") -> list[dict]:
    """vlm/label.py's labels.jsonl -> the KEPT rows (the latest row per (frame-set key, cell) that agrees with the
    ground truth under `rule`, teacher_agrees)."""
    from vlm import label as LB
    if rule not in TEACHER_AGREE:
        raise ValueError(f"teacher agreement rule {rule!r}: want one of {list(TEACHER_AGREE)}")
    last = {}
    for r in LB.read_labels(path):
        last[(r["key"], str(r.get("cell")))] = r
    return [r for _, r in sorted(last.items()) if teacher_agrees(r, rule)]


def teacher_examples(exs: list[dict], labels: list[dict], skipped: Counter | None = None) -> list[dict]:
    """Kept teacher labels -> examples (source `teacher`): monitor (soft), hand (soft yes/no) and, at a decision
    point, next (soft). A label counts only when its cell is among these examples' cells AND its frame-set (the images'
    sha256s) is a logged triple of that cell (no new frames, no new cells): the example takes that row's frames, cell,
    context and meta, so it lands in the same split. Targets are the enum's choices only (no teacher text)."""
    skipped = skipped if skipped is not None else Counter()
    by_cell: dict = {}
    for r in labels:
        by_cell.setdefault(r.get("cell"), []).append(r)
    cells = {}
    for e in exs:
        if e["cell"] in by_cell:
            cells.setdefault(e["cell"], []).append(e)
    skipped["teacher: cell not in this set"] += sum(len(v) for c, v in by_cell.items() if c not in cells)
    hashes: dict = {}

    def key_of(e):
        imgs = {}
        for cam, p in e["_frames"].items():
            if p not in hashes:
                hashes[p] = hashlib.sha256(Path(p).read_bytes()).hexdigest()
            imgs[cam] = hashes[p]
        return ":".join(imgs.get(c, "") for c in K.CAMS)

    out = []
    for cell, es in sorted(cells.items()):
        tmpl: dict = {}
        for e in sorted(es, key=lambda e: e["id"]):
            k = key_of(e)
            t = tmpl.get(k)
            if t is None or (not t["ctx"].get("failure") and e["ctx"].get("failure")):
                tmpl[k] = e
        for r in by_cell[cell]:
            e = tmpl.get(r["key"])
            if e is None:
                skipped["teacher: frame-set not logged in its cell"] += 1
                continue
            tch = r["teacher"]
            tgts = {"monitor": _norm(tch.get("monitor"), K.QUESTIONS["monitor"]["choices"]), "hand": _yesno(tch.get("hand"))}
            if tch.get("next") and e["ctx"].get("failure"):
                tgts["next"] = _norm(tch["next"], K.QUESTIONS["next"]["choices"])
            for q, tgt in tgts.items():
                if tgt is None or set(tgt) != set(K.QUESTIONS[q]["choices"]):
                    skipped[f"teacher: bad target for {q}"] += 1
                    continue
                out.append({"id": _sha(f"{cell}\0teacher\0{r['key']}\0{q}")[:16], "q": q,
                            "choices": list(K.QUESTIONS[q]["choices"]), "target": tgt, "_frames": e["_frames"],
                            "ctx": dict(e["ctx"]),
                            "source": "teacher", "cell": cell, "_scenario": e.get("_scenario"),
                            "_seed": e.get("_seed"), "meta": dict(e["meta"])})
    return out


# ------------------------------------------------------------------------------------------------ selection
MS_HOLD_PER_ROOM = 120     # D68: held-back multi-scene rows per room and question (the eval's per-room slice)


def select(cfg: dict, key: dict | None, exam: dict | None, examples: list[dict], seed: int = 0,
           ms_holdout_scenes=None, ms_hold_per_room: int = MS_HOLD_PER_ROOM) -> dict:
    """The candidate's data block over the examples -> {"train": [...], "holdback": [...], "dropped": {...}}.
    Sources with weight > 0 (weight = the source's), the config's questions, at most `max_per_cell` per (cell,
    question) (Jev, then Jane, then the teacher, then ground truth; a fixed draw within a source), whole scenes held
    back (`holdback_of` on the cell's scenario#seed with the key's `holdback_mod`; by cell id only for a cell without
    them, counted in holdback_fallback_cells), then the train part `rebalance`d per question by condition or task to
    `max_share` (night.diversity.rebalance; the held-back part is never rebalanced: it is the eval). With multi-scene
    examples in the training part, no room above `max_scene_share` per question, and the per-question cap keeps each
    room's share; `ms_holdout_scenes` holds multi-scene cells back by room instead of by the scene hash, and the
    held-back multi-scene rows are capped per room (`ms_hold_per_room`), not by the exam's per-question cap (which
    still caps the lineage cells' held-back rows). Deterministic."""
    d = cfg["data"]
    srcw = {s: float(w) for s, w in d["sources"].items() if float(w) > 0}
    qs = set(K.questions_of(cfg))
    mod = int(((key or {}).get("data") or K.KEY_DEFAULTS["data"])["holdback_mod"])
    dropped = Counter()
    groups: dict = {}
    for e in examples:
        if e["source"] not in srcw:
            dropped["source not in the config"] += 1
            continue
        if e["q"] not in qs:
            dropped["question not in the config"] += 1
            continue
        groups.setdefault((e["cell"], e["q"]), []).append(e)
    cap = int(d["max_per_cell"])
    kept = []
    for (cell, q), es in sorted(groups.items()):
        es = sorted(es, key=lambda e: (SOURCE_ORDER[e["source"]], _sha(f"{seed}\0{e['id']}")))
        dropped["max_per_cell"] += max(0, len(es) - cap)
        for e in es[:cap]:
            kept.append(dict(e, weight=srcw[e["source"]]))
    hb, fallback = {}, 0
    ms_out = set(ms_holdout_scenes or ())
    for e in kept:
        if e["cell"] not in hb and e["source"] == "multiscene" and ms_out:
            hb[e["cell"]] = scene_of(e) in ms_out
            continue
        if e["cell"] not in hb:
            hb[e["cell"]] = holdback_of(e["cell"], mod, e.get("_scenario"), e.get("_seed"))
            if M.holdback_key(e["cell"], e.get("_scenario"), e.get("_seed")) == e["cell"]:
                fallback += 1
    train = [e for e in kept if not hb[e["cell"]]]
    hold = [e for e in kept if hb[e["cell"]]]
    if d["rebalance"] != "none":
        axis = d["rebalance"]
        out = []
        for q in sorted({e["q"] for e in train}):
            part = sorted((e for e in train if e["q"] == q), key=lambda e: e["id"])
            keep = DV.rebalance(part, lambda e: e["meta"][axis], float(d["max_share"]),
                                rng=random.Random(int(_sha(f"{seed}\0{q}")[:8], 16)))
            dropped[f"rebalance by {axis}"] += len(part) - len(keep)
            out += keep
        train = out
    # per-question caps (D61): the candidate's `max_per_question` on train, the exam's `holdback_per_question` on the
    # eval (an instrument: the same eval size for every candidate); answers first (Jev, Jane, teacher), then ground truth
    ms_on = any(e["source"] == "multiscene" for e in train)
    if ms_on:      # D68: no room above max_scene_share, and the per-question cap keeps each room's share
        train = cap_scenes(train, float(d.get("max_scene_share", 0.5)), seed, dropped)
        train = _cap_per_question_by_scene(train, int(d["max_per_question"]), seed, dropped)
    else:
        train = _cap_per_question(train, int(d["max_per_question"]), seed, "train", dropped)
    hcap = int(((key or {}).get("data") or K.KEY_DEFAULTS["data"]).get("holdback_per_question")
               or K.KEY_DEFAULTS["data"]["holdback_per_question"])
    ms_hold = [e for e in hold if e["source"] == "multiscene"]
    hold = _cap_per_question([e for e in hold if e["source"] != "multiscene"], hcap, seed, "holdback", dropped)
    if ms_hold:    # D68: the held-back multi-scene rows, at most ms_hold_per_room a room and question (same rows in
        by_room: dict = {}   # every dataset built from the set: a fixed order within each room)
        for e in ms_hold:
            by_room.setdefault(scene_of(e), []).append(e)
        for room, es in sorted(by_room.items(), key=lambda kv: str(kv[0])):
            hold += _cap_per_question(es, int(ms_hold_per_room), seed, "holdback, multi-scene", dropped)
    return {"train": sorted(train, key=lambda e: e["id"]), "holdback": sorted(hold, key=lambda e: e["id"]),
            "dropped": dict(sorted(dropped.items())), "holdback_mod": mod, "holdback_fallback_cells": fallback}


def _largest_remainder(sizes: dict, total: int) -> dict:
    n = sum(sizes.values())
    if n <= total:
        return dict(sizes)
    exact = {k: total * v / n for k, v in sizes.items()}
    out = {k: int(x) for k, x in exact.items()}
    for k in sorted(sizes, key=lambda k: (-(exact[k] - out[k]), str(k)))[:total - sum(out.values())]:
        out[k] += 1
    return out


def _cap_per_question_by_scene(rows: list[dict], cap: int, seed: int, dropped: Counter) -> list[dict]:
    """D68: at most `cap` per question, each room keeping its share (largest remainder). Within a room: first what the
    room alone would keep under the per-question cap (answers first: Jev, Jane, the teacher, then ground truth, in a
    fixed draw), then, when its quota is smaller, the same source mix scaled down (so a room's ground truth is not cut
    to nothing by the answers ahead of it). A cut never raises a room's share."""
    out = []
    for q in sorted({e["q"] for e in rows}):
        part = [e for e in rows if e["q"] == q]
        if len(part) <= cap:
            out += part
            continue
        by: dict = {}
        for e in part:
            by.setdefault(str(scene_of(e)), []).append(e)
        exact = {r: cap * len(v) / len(part) for r, v in by.items()}
        quota = {r: int(x) for r, x in exact.items()}
        for r in sorted(by, key=lambda r: (-(exact[r] - quota[r]), r))[:cap - sum(quota.values())]:
            quota[r] += 1
        for r, es in sorted(by.items()):
            es = sorted(es, key=lambda e: (SOURCE_ORDER[e["source"]], _sha(f"{seed}\0cap\0{e['id']}")))[:cap]
            if quota[r] < len(es):
                per = _largest_remainder(Counter(e["source"] for e in es), quota[r])
                taken: Counter = Counter()
                keep = []
                for e in es:
                    if taken[e["source"]] < per[e["source"]]:
                        taken[e["source"]] += 1
                        keep.append(e)
                es = keep
            out += es
        dropped["max per question (train)"] += len(part) - cap
    return out


def _cap_per_question(rows: list[dict], cap: int, seed: int, split: str, dropped: Counter) -> list[dict]:
    out = []
    for q in sorted({e["q"] for e in rows}):
        part = sorted((e for e in rows if e["q"] == q),
                      key=lambda e: (SOURCE_ORDER[e["source"]], _sha(f"{seed}\0cap\0{e['id']}")))
        dropped[f"max per question ({split})"] += max(0, len(part) - cap)
        out += part[:cap]
    return out


# ------------------------------------------------------------------------------------------------ diversity
AXES = ("task", "condition", "profile", "question", "source", "scene", "lighting", "verb", "cell")


def _items(examples: list[dict], meta: dict) -> list[dict]:
    from night import divjob as DJ
    out = []
    for e in examples:
        it = DJ.item(f"{e['meta']['task']}/{e['meta']['condition']}/{e['meta']['profile']}", e["cell"], meta)
        it.update(question=e["q"], source=e["source"], cell=e["cell"])
        out.append(it)
    return out


def label_diversity(examples: list[dict], meta: dict | None = None) -> dict:
    """{"by": "examples", "n", "axes": {axis: night.diversity.summary}} (effective number per axis)."""
    from night import divjob as DJ
    meta = DJ.ledger_meta() if meta is None else meta
    items = _items(examples, meta)
    return {"by": "examples", "n": len(items),
            "axes": {a: DV.summary(DV.axis_counts(items, a)) for a in AXES}, "ledger": bool(meta)}


def pick_vendi_frames(examples: list[dict], max_n: int = VENDI_MAX) -> list[tuple[str, str]]:
    """<= max_n distinct top frames (image rel path) spread round-robin over the cells -> [(cell, rel)]."""
    per: dict = {}
    for e in sorted(examples, key=lambda e: e["id"]):
        rel = e["images"]["top"]
        lst = per.setdefault(e["cell"], [])
        if rel not in lst:
            lst.append(rel)
    out, seen, k = [], set(), 0
    cells = sorted(per)
    while len(out) < max_n and any(k < len(per[c]) for c in cells):
        for c in cells:
            if len(out) < max_n and k < len(per[c]) and per[c][k] not in seen:
                seen.add(per[c][k])
                out.append((c, per[c][k]))
        k += 1
    return out


def visual_diversity(dataset: Path, examples: list[dict], python: str | None = None, max_n: int = VENDI_MAX,
                     timeout_s: int = 900) -> dict:
    """Vendi over <= max_n top frames with the pinned DINOv2-small (night/embed.py, run by an interpreter with torch;
    CPU, 4 threads). -> night.embed's result, or {"error": why} (measurement only, never raises)."""
    py = python or EMBED_PYTHON
    if not py or not Path(py).exists():
        return {"error": f"no interpreter with torch for night/embed.py ({py}); set JH_VLM_EMBED_PYTHON"}
    picked = pick_vendi_frames(examples, max_n)
    if not picked:
        return {"error": "no frames"}
    stage = Path(tempfile.mkdtemp(prefix=".vendi-", dir=str(Path(dataset).parent)))
    try:
        for c, rel in picked:
            d = stage / _sha(c)[:12]
            d.mkdir(exist_ok=True)
            shutil.copyfile(Path(dataset) / rel, d / (Path(rel).stem + "_top.jpg"))
        env = dict(os.environ, PYTHONPATH=str(REPO), OMP_NUM_THREADS="4", MKL_NUM_THREADS="4",
                   CUDA_VISIBLE_DEVICES="")
        r = subprocess.run([py, "-m", "night.embed", "--root", str(stage), "--max", str(max_n)], cwd=str(REPO),
                           env=env, capture_output=True, text=True, timeout=timeout_s, stdin=subprocess.DEVNULL)
        for line in r.stdout.splitlines():
            if line.startswith("DIVERSITY "):
                return json.loads(line[len("DIVERSITY "):])
        return {"error": f"no result (rc {r.returncode}): {(r.stderr or r.stdout)[-300:]}"}
    except (OSError, subprocess.SubprocessError, ValueError) as e:
        return {"error": f"{type(e).__name__}: {e}"[:300]}
    finally:
        shutil.rmtree(stage, ignore_errors=True)


# ------------------------------------------------------------------------------------------------ build
def _counts(sel: dict) -> dict:
    out = {}
    for split in ("train", "holdback"):
        c: dict = {}
        for e in sel[split]:
            c.setdefault(e["q"], Counter())[e["source"]] += 1
        out[split] = {q: dict(sorted(v.items())) for q, v in sorted(c.items())}
    out["examples"] = {s: len(sel[s]) for s in ("train", "holdback")}
    out["cells"] = {s: len({e["cell"] for e in sel[s]}) for s in ("train", "holdback")}
    return out


def _write_atomic(p: Path, data: bytes) -> None:
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_bytes(data)
    tmp.replace(p)


def build(dest, runs_root=RUNS_ROOT, config: dict | None = None, exam: dict | None = None,
          lineages=DEFAULT_LINEAGES, exams_dir: Path = EXAMS_DIR, sealed_roots=SEALED_ROOTS, seed: int = 0,
          embed: bool = True, embed_python: str | None = None, ledger: dict | None = None, labels=None,
          teacher_agree: str = "strict", ms_holdout_scenes=None) -> dict:
    """Build the dataset dir at `dest` (must not exist or be empty): images content-addressed (the logged bytes,
    deduplicated), train.jsonl / holdback.jsonl sorted by id, manifest.json (vlm/manifest.py, every cell re-checked).
    `labels`: vlm/label.py's labels.jsonl; its kept rows become `teacher` examples (teacher_examples) and the file is
    listed in the manifest by sha256.
    -> {"dest", "manifest_sha256", "counts", "refused", "skipped", "frames", "bytes", "wall_s"}."""
    t0 = time.time()
    exam = exam if exam is not None else json.loads(DEFAULT_EXAM.read_text())
    key = K.exam_key(exam)
    cfg = K.check_config(config or {}, key) if key else _check_config_nokey(config or {})
    dest = Path(dest)
    if dest.exists() and any(dest.iterdir()):
        raise FileExistsError(f"{dest}: not empty")
    refused, problems, skipped = Counter(), [], Counter()
    cells = scan(runs_root, exam, lineages, exams_dir, sealed_roots, refused, problems)
    exs = []
    for c in cells:
        exs += cell_examples(c, skipped)
    lab = None
    if labels:
        kept = read_teacher(labels, teacher_agree)
        tex = teacher_examples(exs, kept, skipped)
        exs += tex
        lab = {"file": Path(labels).name, "sha256": TS.sha256_file(Path(labels)), "kept_rows": len(kept),
               "agree_rule": teacher_agree, "examples": len(tex), "framesets_used": len({e["_frames"]["top"] for e in tex})}
    ms_cells, ms_info = {}, {}
    if float(cfg["data"]["sources"].get("multiscene", 0) or 0) > 0:
        mex, ms_cells, ms_info = multiscene_examples(key, exam, skipped)
        exs += mex
    sel = select(cfg, key, exam, exs, seed, ms_holdout_scenes=ms_holdout_scenes)
    (dest / "images").mkdir(parents=True, exist_ok=True)
    by_path: dict = {}
    total = 0
    for split in ("train", "holdback"):
        for e in sel[split]:
            imgs = {}
            for cam in K.CAMS:
                src = e["_frames"].get(cam)
                if src is None:
                    continue
                if src not in by_path:
                    data = Path(src).read_bytes()
                    if not data.startswith(b"\xff\xd8\xff"):
                        raise ValueError(f"{src}: not a JPEG")
                    h = hashlib.sha256(data).hexdigest()
                    p = dest / "images" / f"{h}.jpg"
                    if not p.exists():
                        _write_atomic(p, data)
                        total += len(data)
                    by_path[src] = f"images/{h}.jpg"
                imgs[cam] = by_path[src]
            e["images"] = imgs
    rows = {s: [{k: v for k, v in e.items() if not k.startswith("_")} for e in sel[s]] for s in ("train", "holdback")}
    for s in ("train", "holdback"):
        _write_atomic(dest / f"{s}.jsonl", "".join(_dumps(r) + "\n" for r in rows[s]).encode())
    div = {"train": label_diversity(rows["train"], ledger), "holdback": label_diversity(rows["holdback"], ledger)}
    visual = visual_diversity(dest, rows["train"], embed_python) if embed else {"error": "not measured (embed off)"}
    embed_s = visual.pop("wall_s", None)
    visual.pop("s", None)            # timings vary run to run: kept out of the manifest (its sha names the set)
    div["train"]["visual"] = visual
    from night import divjob as DJ
    cell_recs = {c["cell"]: c for c in cells}
    cell_recs.update(ms_cells)
    man = M.build_manifest(dest, rows["train"] + rows["holdback"], exam, cells=cell_recs,
                           holdback_mod=sel["holdback_mod"], ms_holdout_scenes=ms_holdout_scenes, exams_dir=exams_dir)
    man.update(counts=_counts(sel), diversity=div, data_diversity=DJ.public(div["train"]),
               config_sha256=K.config_sha(cfg), dropped=sel["dropped"], refused=dict(sorted(refused.items())),
               skipped=dict(sorted(skipped.items())), holdback_fallback_cells=sel["holdback_fallback_cells"])
    if lab:
        man["labels"] = lab
    if ms_info:
        man["multiscene"] = ms_info
    text = json.dumps(man, indent=1, sort_keys=True) + "\n"
    _write_atomic(dest / "manifest.json", text.encode())
    M.verify(dest, man, exam, exams_dir)
    return {"dest": str(dest), "manifest_sha256": hashlib.sha256(text.encode()).hexdigest(), "counts": man["counts"],
            "refused": man["refused"], "skipped": man["skipped"], "dropped": man["dropped"],
            "frames": len(set(by_path.values())), "bytes": total, "wall_s": round(time.time() - t0, 1),
            "embed_wall_s": embed_s, "data_diversity": man["data_diversity"],
            "problems": problems}


def _check_config_nokey(obj: dict) -> dict:
    """An exam without the `vlm` key (lineage 4 before the key is frozen in): the config's schema with a placeholder
    key, so the set can be built and inspected ahead of the key."""
    base = {"name": "x", "hf": "x/x", "revision": "0" * 40, "sha256": "0" * 64}
    return K.check_config(obj, K.check_key({"base": base}))


def stats(dest) -> dict:
    """A built dataset dir -> its manifest's counts, cells, files and diversity (numbers only)."""
    man = json.loads((Path(dest) / "manifest.json").read_text())
    hb = sum(1 for c in man["cells"].values() if c.get("holdback"))
    return {"counts": man.get("counts"), "cells": {"train": len(man["cells"]) - hb, "holdback": hb},
            "files": len(man["files"]), "bytes": sum(f["bytes"] for f in man["files"].values()),
            "data_diversity": man.get("data_diversity"), "refused": man.get("refused"), "dropped": man.get("dropped")}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python3 -m vlm.data")
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    g = b.add_mutually_exclusive_group(required=True)
    g.add_argument("--dest")
    g.add_argument("--into", help="parent dir: the dataset lands in PARENT/<manifest sha16>")
    b.add_argument("--config")
    b.add_argument("--exam", default=str(DEFAULT_EXAM))
    b.add_argument("--runs", default=RUNS_ROOT)
    b.add_argument("--lineages", default=",".join(DEFAULT_LINEAGES))
    b.add_argument("--no-embed", action="store_true")
    b.add_argument("--labels", help="vlm/label.py labels.jsonl: its kept rows become `teacher` examples")
    b.add_argument("--teacher-agree", choices=TEACHER_AGREE, default="strict")
    b.add_argument("--problems", help="write every refused cell (cell, reason) here as JSONL")
    b.add_argument("--ms-holdout-scenes", default="", help="comma list of rooms whose multi-scene cells are held back "
                   "(the leave-scene-out test)")
    s = sub.add_parser("stats")
    s.add_argument("--dest", required=True)
    a = ap.parse_args(argv)
    if a.cmd == "stats":
        print(json.dumps(stats(a.dest), indent=1, sort_keys=True))
        return 0
    cfg = json.loads(Path(a.config).read_text()) if a.config else {}
    exam = json.loads(Path(a.exam).read_text())
    if a.into:
        Path(a.into).mkdir(parents=True, exist_ok=True)
        dest = Path(tempfile.mkdtemp(prefix=".build-", dir=a.into))
    else:
        dest = Path(a.dest)
    res = build(dest, a.runs, cfg, exam, [x for x in a.lineages.split(",") if x], embed=not a.no_embed, labels=a.labels,
                teacher_agree=a.teacher_agree,
                ms_holdout_scenes=[x for x in a.ms_holdout_scenes.split(",") if x] or None)
    if a.into:
        final = Path(a.into) / res["manifest_sha256"][:16]
        if final.exists():
            shutil.rmtree(dest)
            res["note"] = "already built (identical manifest)"
        else:
            dest.rename(final)
        res["dest"] = str(final)
    probs = res.pop("problems")
    if a.problems:
        Path(a.problems).write_text("".join(json.dumps(p) + "\n" for p in probs))
    print(json.dumps(res, indent=1, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
