"""The look skill's leak check (D61): what a VLM training job may read, file by file, before anything leaves this host.
Like night/trainset.py and vla/manifest.py (and their LeakError); frozen into the exam digest with the `vlm` key.

    man = build_manifest(dataset_dir, examples, exam, cells=...)   # every file and every cell checked (or LeakError)
    verify(dataset_dir, man, exam)                                # right before upload: nothing added/removed/changed,
                                                                  # every cell still train, holdback never in train
    sha256sums(man)                                               # `sha256sum -c` input for the job side

Dataset dir (vlm/data.py writes it; nothing in it is a link or a special file):

    train.jsonl / holdback.jsonl     one example per line (docs/concepts/vlm-skill.md, the vlm-common contract)
    images/<sha256>.jpg              the logged JPEG bytes exactly (the name is the content's sha256)
    manifest.json                    written by vlm/data.py from build_manifest (+ counts, diversity, config sha)

Refused (LeakError, fail closed): a link, a special file or any other name in the dir; an image whose bytes are not
its name; an example whose cell is not a train cell of the exam (night.trainset.cell_problem; an older lineage's base-task
cell is judged for its train block on its own lineage's exam and here only for its seed and kept condition:
archived_cell_problem), whose cell path is not
a run's train shift dir (or has a split word, or is under /data/jane-hegemon/sealed or the Vault), whose task is P1
or a first-time task; a held-back cell's example in train.jsonl or a train cell's in holdback.jsonl; one scene
(scenario#seed: rehearsals replay a day's scenes) in both splits; an example
naming an image that is not in the dir; a malformed example (question, choices, target).
Stdlib only.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path

from night.trainset import RUNS_ROOT, LeakError, _walk, cell_problem, sha256_file, split_words
from stage import firsttime as FT
from vlm import key as K

__all__ = ["LeakError", "build_manifest", "verify", "sha256sums", "holdback_of", "SCHEMA"]

SCHEMA = "vlm-dataset/1"
SPLITS = ("train", "holdback")
FILE = re.compile(r"^(?:train\.jsonl|holdback\.jsonl|images/[0-9a-f]{64}\.jpg)$")
IMAGE = re.compile(r"^images/([0-9a-f]{64})\.jpg$")
CELL = re.compile(r"^lineage-\d+/(?:shared/(?:day|rehearse)-[^/]+|rounds/[^/]+/shifts/(?:day[^/]*|rehearse-[^/]+))"
                  r"/[^/]+$")
# a multi-scene set episode (D68, data/multiscene): ms/<task>/<condition>/s<seed>
MS_CELL = re.compile(r"^ms/(P4a|T\d{3,4})/[A-Za-z0-9_:.-]+/s\d+$")   # tasks/tid.py TID
SEALED_ROOTS = ("/data/jane-hegemon/sealed", "/data/jane-hegemon/vault")
FORBIDDEN_TASKS = ("P1",)
CHECKS = ["night.trainset.cell_problem (the exam)", "train shift dir, no split word", "not sealed / Vault",
          "not P1, not a first-time task",
          "whole scenes held back (sha256(scenario#seed) % holdback_mod; no scene in both splits)"]
MS_CHECKS = ["multi-scene cells: data.multiscene.leak.row_problem now (P4a: a train cell at offsets 2..15; T<nnn>: a task "
             "in the dropped pool now, on a seed of 880000-889999 outside every split / Vault / first-time range)",
             "multi-scene held back by room when ms_holdout_scenes is set"]


HOLDBACK_BY = "scenario#seed"


def holdback_key(cell: str, scenario=None, seed=None) -> str:
    """What a cell is held back by: f'{scenario}#{seed}' (its initial scene: rehearsals replay the day's (scenario,
    seed) many times, so every replay of one scene lands in the same split); the cell id only when the cell has no
    scenario or seed (counted by the callers as a fallback)."""
    if scenario is None or seed is None or seed == "":
        return cell
    return f"{scenario}#{int(seed)}"


def holdback_of(cell: str, mod: int, scenario=None, seed=None) -> bool:
    """A whole scene is held back when int(sha256(holdback_key)[:8], 16) % mod == 0 (holdback_key: '<scenario>#<seed>',
    else the cell id '<lineage>/<path under the run>'). Manifests before `holdback_by` held back by cell id only."""
    k = holdback_key(cell, scenario, seed)
    return int(hashlib.sha256(k.encode()).hexdigest()[:8], 16) % int(mod) == 0


def _cell_holdback(name: str, rec: dict, mod, by: str | None, ms_scenes=None) -> bool:
    if ms_scenes and MS_CELL.match(name):
        return rec.get("scene") in set(ms_scenes)
    if by == HOLDBACK_BY:
        return holdback_of(name, mod, rec.get("scenario"), rec.get("seed"))
    return holdback_of(name, mod)                  # manifests from before the scene rule: by cell id


_holdback = holdback_of


def _rel_ok(rel: str) -> bool:
    return bool(rel) and not rel.startswith("/") and ".." not in rel.split("/") and "\\" not in rel


def cell_path_problem(cell: str, real_dir: str | None = None) -> str | None:
    """A cell id ('<lineage>/<path under the run>') that is not a run's train shift dir, or has a split word, or
    (when its realpath is given) lies under a sealed root -> why; else None."""
    if not isinstance(cell, str) or not _rel_ok(cell) or not CELL.match(cell):
        return f"{cell!r}: not a run's train shift dir"
    w = split_words(cell)
    if w:
        return f"{cell}: looks like {w} material"
    if real_dir:
        for r in SEALED_ROOTS:
            r = os.path.realpath(r)
            if real_dir == r or real_dir.startswith(r + "/"):
                return f"{cell}: under {r}"
    return None


def _ms_cell_problem(cell: str, rec: dict, exam: dict) -> str | None:
    """A multi-scene set cell (D68): the set's own leak rules, re-read now (pools, seeds, sealed roots)."""
    from data.multiscene import leak as ML  # noqa: PLC0415
    if rec.get("split") != "train":
        return f"{cell}: split {rec.get('split')!r}"
    d = rec.get("dir")
    if d and ML._under(d):
        return f"{cell}: under a sealed root"
    task = str(rec.get("scenario")).split("/")[0]
    if cell.split("/")[1] != task or not cell.endswith(f"/s{int(rec.get('seed'))}"):
        return f"{cell}: not its record's {rec.get('scenario')} s{rec.get('seed')}"
    why = ML.row_problem(task, str(rec.get("scenario")), int(rec.get("seed")), exam, ML.sources()["kit"])
    return f"{cell}: {why}" if why else None


EXAMS_DIR = Path(__file__).resolve().parents[1] / "pack" / "exams"
LINEAGE1_EXAM = EXAMS_DIR.parent / "exam.json"      # lineage 1 ran on the original exam file (no lineage-1.json)
_EXAM_CACHE: dict = {}


def own_exam(lineage: str, exams_dir=None) -> dict | None:
    """The exam lineage `lineage` ran on: <exams_dir>/<lineage>.json (lineage 1: pack/exam.json, or <exams_dir>/exam.json
    for a test dir); None when unknown or unreadable. Cached by (path, mtime, size)."""
    d = Path(exams_dir) if exams_dir is not None else EXAMS_DIR
    p = d / f"{lineage}.json"
    if not p.is_file() and lineage == "lineage-1":
        p = LINEAGE1_EXAM if d == EXAMS_DIR else d / "exam.json"
    try:
        st = p.stat()
        k = (str(p), st.st_mtime_ns, st.st_size)
        if k not in _EXAM_CACHE:
            _EXAM_CACHE[k] = json.loads(p.read_text())
        e = _EXAM_CACHE[k]
    except (OSError, ValueError):
        return None
    return e if isinstance(e, dict) else None


def _unblocked(exam: dict) -> dict:
    """The exam without its per-scenario train blocks: cell_problem then checks only the seed (train split, no dev, guard,
    parity or held-out seed, no forbidden block, not the Vault's held-out block), the token, the task and whether the
    condition and profile are kept."""
    return {**exam, "seed_scheme": {}, "seeds": {k: v for k, v in (exam.get("seeds") or {}).items() if k != "train"}}


def archived_cell_problem(cell: dict, exam: dict, own: dict | None) -> str | None:
    """A base-task train cell of an older lineage against the current `exam` (l10-vlm-cells; the D106 sweep's skew 1).
    Era 2 step 1 (scripts/era2.py) cut the base task's conditions and re-indexed the kept ones, so the per-scenario
    train block (stage/exam.py's per-cell scheme: block = condition index x profiles + profile index) moved for every
    kept condition but nominal. An older cell's train block is a fact of the exam it ran on, so it is judged there.
    Admitted iff cell_problem(exam) passes, or: its own lineage's exam (`own`) passes it in full AND the current exam
    passes its seed (split, forbidden blocks, Vault block) and still has its task, condition and profile. A cut
    condition stays refused. Never admits what cell_problem(exam) refuses for a seed. -> None or why not."""
    why = cell_problem(cell, exam)
    if why is None or own is None or own == exam:
        return why
    task = str(cell.get("scenario")).split("/")[0]
    if task != exam.get("task") or task != own.get("task") or FT.tid_of(str(cell.get("scenario"))):
        return why
    if cell_problem(cell, _unblocked(exam)) is not None:   # a seed, a token, a cut condition: refused as before
        return why
    o = cell_problem(cell, own)
    return f"{why}; and on its own lineage's exam: {o}" if o else None


def _cell_problem(cell: str, rec: dict, exam: dict, exams_dir=None) -> str | None:
    if isinstance(cell, str) and MS_CELL.match(cell):
        return _ms_cell_problem(cell, rec, exam)
    why = cell_path_problem(cell, rec.get("dir"))
    if why:
        return why
    if rec.get("split") != "train":
        return f"{cell}: split {rec.get('split')!r}"
    c = {"scenario": rec.get("scenario"), "seed": rec.get("seed")}
    why = cell_problem(c, exam) and archived_cell_problem(c, exam, own_exam(cell.split("/", 1)[0], exams_dir))
    if why:
        return f"{cell}: {why}"
    task = str(rec.get("scenario")).split("/")[0]
    if task in FORBIDDEN_TASKS:
        return f"{cell}: task {task}"
    if FT.tid_of(str(rec.get("scenario"))) or re.match(r"^T\d+$", task):
        return f"{cell}: a first-time task"
    return None


def _spec_record(cell: str, runs_root) -> dict:
    lin, rel = cell.split("/", 1)
    d = Path(runs_root) / lin / rel
    try:
        spec = json.loads((d / "spec.json").read_text())
    except (OSError, ValueError) as e:
        raise LeakError(f"{cell}: spec.json unreadable ({e})") from e
    fl, jh = spec.get("floor") or {}, spec.get("jh") or {}
    split = fl.get("split") if jh.get("split", fl.get("split")) == fl.get("split") else "mixed"
    return {"scenario": fl.get("scenario"), "seed": fl.get("cell_seed", jh.get("seed")), "split": split,
            "phase": fl.get("phase"), "lineage": lin, "dir": os.path.realpath(d)}


def _check_example(e: dict, where: str) -> None:
    q = e.get("q")
    if q not in K.QUESTIONS or not K.QUESTIONS[q]["choices"]:
        raise LeakError(f"{where}: question {q!r}")
    ch = K.QUESTIONS[q]["choices"]
    if e.get("choices") != ch:
        raise LeakError(f"{where}: choices {e.get('choices')!r} are not {q}'s")
    t = e.get("target")
    if not isinstance(t, dict) or set(t) != set(ch) or any(not isinstance(v, (int, float)) or v < 0 for v in t.values()) \
            or abs(sum(t.values()) - 1.0) > 1e-3:
        raise LeakError(f"{where}: target {t!r}")
    if e.get("source") not in K.SOURCES:
        raise LeakError(f"{where}: source {e.get('source')!r}")
    imgs = e.get("images")
    if not isinstance(imgs, dict) or "top" not in imgs or set(imgs) - set(K.CAMS):
        raise LeakError(f"{where}: images {imgs!r}")
    for rel in imgs.values():
        if not isinstance(rel, str) or not _rel_ok(rel) or not IMAGE.match(rel):
            raise LeakError(f"{where}: image path {rel!r}")
    if not isinstance(e.get("id"), str) or not re.match(r"^[0-9a-f]{16}$", e["id"]):
        raise LeakError(f"{where}: id {e.get('id')!r}")


def _read_split(dataset: Path, split: str) -> list[dict]:
    p = Path(dataset) / f"{split}.jsonl"
    out = []
    if not p.is_file():
        return out
    for i, line in enumerate(p.read_text().splitlines()):
        if not line.strip():
            continue
        try:
            out.append(json.loads(line))
        except ValueError as e:
            raise LeakError(f"{split}.jsonl line {i + 1}: not JSON") from e
    return out


def _files(dataset: Path) -> dict:
    files = {}
    for p in _walk(Path(dataset)):
        rel = str(p.relative_to(dataset))
        if rel == "manifest.json":
            continue
        if not _rel_ok(rel) or not FILE.match(rel):
            raise LeakError(f"{rel}: not a dataset file (train.jsonl, holdback.jsonl, images/<sha256>.jpg)")
        sha = sha256_file(p)
        m = IMAGE.match(rel)
        if m and m.group(1) != sha:
            raise LeakError(f"{rel}: its bytes are not its name (sha256 {sha[:16]})")
        files[rel] = {"sha256": sha, "bytes": p.stat().st_size}
    return dict(sorted(files.items()))


def _check_splits(split_rows: dict, cells: dict, files: dict, mod: int | None, by: str | None = None,
                  ms_scenes=None) -> None:
    seen = set()
    for split, rows in split_rows.items():
        for i, e in enumerate(rows):
            where = f"{split}.jsonl line {i + 1}"
            _check_example(e, where)
            if e["id"] in seen:
                raise LeakError(f"{where}: duplicate id {e['id']}")
            seen.add(e["id"])
            c = cells.get(e.get("cell"))
            if c is None:
                raise LeakError(f"{where}: cell {e.get('cell')!r} is not a checked train cell")
            if bool(c.get("holdback")) != (split == "holdback"):
                raise LeakError(f"{where}: cell {e['cell']} is {'held back' if c.get('holdback') else 'a train cell'}")
            if mod and _cell_holdback(e["cell"], c, mod, by, ms_scenes) != bool(c.get("holdback")):
                raise LeakError(f"{where}: cell {e['cell']} breaks the holdback rule (mod {mod})")
            for rel in e["images"].values():
                if rel not in files:
                    raise LeakError(f"{where}: image {rel} is not in the dataset")
    if by == HOLDBACK_BY:            # no scene in both splits
        scene = {}
        for name, c in cells.items():
            k = holdback_key(name, c.get("scenario"), c.get("seed"))
            if scene.setdefault(k, bool(c.get("holdback"))) != bool(c.get("holdback")):
                raise LeakError(f"scene {k} is in both splits")


def build_manifest(dataset_dir, examples: list[dict], exam: dict, cells: dict | None = None,
                   holdback_mod: int | None = None, runs_root=RUNS_ROOT, ms_holdout_scenes=None,
                   exams_dir=None) -> dict:
    """Check a written dataset dir and its examples -> the manifest ({"schema", "files": {rel: {sha256, bytes}},
    "cells": {cell: {lineage, split, seed, task, scenario, phase, holdback, n, check}}, "holdback_mod", "checks"}),
    or LeakError. `examples` must be exactly the dir's train.jsonl + holdback.jsonl rows; `cells` = vlm/data.py scan
    records by cell id (else each cell's spec.json is read under `runs_root`)."""
    dataset = Path(dataset_dir)
    files = _files(dataset)
    split_rows = {s: _read_split(dataset, s) for s in SPLITS}
    ids = sorted(e.get("id") for rows in split_rows.values() for e in rows)
    if ids != sorted(str(e.get("id")) for e in examples):
        raise LeakError("the dataset's train.jsonl + holdback.jsonl are not the examples given")
    held = {e["cell"] for e in split_rows["holdback"]}
    out_cells = {}
    for name in sorted({e.get("cell") for e in examples}):
        rec = dict((cells or {}).get(name) or _spec_record(name, runs_root))
        why = _cell_problem(name, rec, exam, exams_dir)
        if why:
            raise LeakError(why)
        n = sum(1 for e in examples if e.get("cell") == name)
        out_cells[name] = {"lineage": rec.get("lineage") or name.split("/", 1)[0], "split": "train",
                           "seed": int(rec["seed"]), "scenario": rec["scenario"],
                           "task": str(rec["scenario"]).split("/")[0], "phase": rec.get("phase"),
                           "holdback": (_cell_holdback(name, rec, holdback_mod, HOLDBACK_BY, ms_holdout_scenes)
                                        if holdback_mod else name in held), "n": n,
                           "check": "ok"}
        if MS_CELL.match(name):
            out_cells[name].update(scene=rec.get("scene"), set=rec.get("set"))
    by = HOLDBACK_BY if holdback_mod else None
    ms = sorted(ms_holdout_scenes or ())
    _check_splits(split_rows, out_cells, files, holdback_mod, by, ms)
    fallback = sum(1 for n, c in out_cells.items() if holdback_key(n, c["scenario"], c["seed"]) == n)
    out = {"schema": SCHEMA, "files": files, "cells": out_cells, "holdback_mod": holdback_mod,
           "holdback_by": by, "holdback_fallback": fallback, "checks": CHECKS, "train_only": True}
    if any(MS_CELL.match(n) for n in out_cells):
        out.update(checks=CHECKS + MS_CHECKS, ms_holdout_scenes=ms)
    return out


def verify(dataset_dir, manifest: dict, exam: dict, exams_dir=None) -> None:
    """The dataset dir is exactly the manifest (every file re-hashed, nothing added or missing, no link, no absolute
    or '..' path), every cell still passes the checks for `exam`, and no held-back cell's example is in train.jsonl
    (nor a train cell's in holdback.jsonl). -> None, or LeakError."""
    dataset = Path(dataset_dir)
    if manifest.get("schema") != SCHEMA:
        raise LeakError(f"manifest schema {manifest.get('schema')!r}")
    want = manifest.get("files") or {}
    for rel in want:
        if not _rel_ok(rel) or not FILE.match(rel):
            raise LeakError(f"manifest lists {rel!r}: not a dataset path")
    got = _files(dataset)
    if got != want:
        extra = sorted(set(got) - set(want))[:3]
        gone = sorted(set(want) - set(got))[:3]
        diff = sorted(k for k in set(got) & set(want) if got[k] != want[k])[:3]
        raise LeakError(f"dataset changed since its manifest (added {extra}, removed {gone}, changed {diff})")
    cells = manifest.get("cells") or {}
    for name, rec in cells.items():
        why = _cell_problem(name, rec, exam, exams_dir)
        if why:
            raise LeakError(why)
    _check_splits({s: _read_split(dataset, s) for s in SPLITS}, cells, got, manifest.get("holdback_mod"),
                  manifest.get("holdback_by"), manifest.get("ms_holdout_scenes"))


def sha256sums(manifest: dict) -> str:
    """`sha256sum -c` input for the job side (paths relative to the dataset dir)."""
    return "".join(f"{v['sha256']}  {rel}\n" for rel, v in sorted(manifest["files"].items()))
