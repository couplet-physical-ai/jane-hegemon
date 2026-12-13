"""What a night's GPU training job may read (lineage 4+, exam `night.gpu_train`, D53): a train-only manifest and the
leak checks, plus the exam key's schema. Frozen into the exam digest by pack/pack.ts gpuTrainFiles when the key is on.

The night's workspace holds only train material (veil.logs.check_train refuses anything else). A training job sends a
copy of part of that workspace to a shared GPU box, which also holds lane results of every split (dev, guard, held-out
cells run there). So the job's inputs are checked a second time, file by file, before anything leaves this host:

    snap = snapshot(work / "shiftlogs", orders, exam)     # at workspace build time, before Jane runs: every shift-log
                                                          # file's sha256, each work order's cell, all train-checked
    man = build_manifest(bundle, snap, exam)               # at job time: the copied bundle against that snapshot
    verify(bundle, man)                                    # right before upload (and sha256sum on the box after it)

Bundle layout (a host dir; nothing in it is a link):

    work/shiftlogs/...      a copy of the workspace's shift logs: every file must equal the morning's (sha256), and
                            every work order must map to a train cell of this exam
    work/lib/...            a copy of Jane's library (code + model files)
    work/jobs/<name>/...    the job's own code (train.py) and earlier outputs

Refused (LeakError, fail closed): any cell outside the exam's train blocks (stage/exam.py SPLITS train, every
FORBIDDEN range, the Vault's held-out block 970000-979999), a first-time or held-out task (exam first_time tasks /
dev / F-tokens; graduated tasks are known and allowed), a shift-log file that changed or is not the morning's, a
calls.jsonl row naming a work order that is not a train order, a picture outside shiftlogs/ that is not one of the
morning's frames, a raw lane artefact (result.json, jev_calls.jsonl, episode.log, spec.json, crystal_frames) anywhere,
a link or special file, a source path inside a run dir or with split words, and oversize inputs.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path

from stage import exam as EX
from stage import firsttime as FT
from vault import core as VC

# ------------------------------------------------------------------------------------------------ the exam key
KEY_BOUNDS = {"max_usd_per_night": (0.0, 50.0), "max_min": (1, 480), "max_job_min": (1, 240), "min_gpu_gb": (1, 96),
              "max_library_mb": (1, 400)}
KEY_DEFAULTS = {"max_job_min": 30, "min_gpu_gb": 8, "max_library_mb": 200, "box_class": "gpu"}


class LeakError(ValueError):
    """A training input that is not provably train material (never sent anywhere). `jane`: the reason in workspace
    terms when it is about a file of hers (a path under work/); None when it is about a cell (never shown to her)."""

    def __init__(self, msg: str, jane: str | None = None):
        super().__init__(msg)
        self.jane = jane


def check_key(key) -> dict:
    """The exam's `night.gpu_train` block -> its normalised form, or ValueError. Shape:
    {"max_usd_per_night": X, "max_min": Y, "max_job_min": Z, "box_class": "gpu", "min_gpu_gb": G, "max_library_mb": M}
    (the first two required)."""
    if not isinstance(key, dict):
        raise ValueError(f"night.gpu_train: want an object, got {key!r}")
    bad = sorted(set(key) - set(KEY_BOUNDS) - {"box_class"})
    if bad:
        raise ValueError(f"night.gpu_train: unknown keys {bad}")
    out = dict(KEY_DEFAULTS)
    out.update(key)
    for k in ("max_usd_per_night", "max_min"):
        if k not in key:
            raise ValueError(f"night.gpu_train: {k} is required")
    for k, (lo, hi) in KEY_BOUNDS.items():
        v = out[k]
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not lo <= v <= hi:
            raise ValueError(f"night.gpu_train.{k} = {v!r}: want a number in [{lo}, {hi}]")
    if out["box_class"] != "gpu":
        raise ValueError("night.gpu_train.box_class: only \"gpu\"")
    out["max_job_min"] = min(out["max_job_min"], out["max_min"])
    return {k: out[k] for k in ("max_usd_per_night", "max_min", "max_job_min", "box_class", "min_gpu_gb",
                                "max_library_mb")}


# ------------------------------------------------------------------------------------------------ cells
RAW_NAMES = {"result.json", "jev_calls.jsonl", "episode.log", "spec.json", "crystal_frames", "hook_results.json",
             "cells.json", "heldout", "plan.json"}
LOG_NAMES = {"calls.jsonl", "order.json", "shift.log", "index.md", "digest.md"}
SPLIT_WORDS = ("heldout", "held-out", "holdout", "/dev-", "/dev/", "/guard", "learning/chaos", "/results/")
SPLIT_TOKENS = {"dev", "guard", "heldout", "holdout", "held", "parity", "final", "sealed", "vault", "ft"}
RUNS_ROOT = "/data/jane-hegemon/runs"
IMAGE_MAGIC = (b"\xff\xd8\xff", b"\x89PNG\r\n\x1a\n", b"GIF87a", b"GIF89a", b"BM", b"II*\x00", b"MM\x00*")
MAX_SHIFTLOG_MB, MAX_JOB_MB = 400, 200
WO_DIR = re.compile(r"^WO-[A-Za-z0-9]{1,6}(-\d+)?$")
JOB_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,39}$")


def _in(seed: int, lo: int, hi: int) -> bool:
    return lo <= seed <= hi


def cell_problem(cell: dict, exam: dict) -> str | None:
    """None if (scenario, seed) is a train cell this exam may train on, else why not. Train = the seed is in the train
    split (stage/exam.py SPLITS), in none of the forbidden blocks nor the Vault's held-out block, and inside the train
    block of a known scenario of this exam (its condition and profile); first-time and held-out tasks never are."""
    try:
        scen, seed = str(cell["scenario"]), int(cell["seed"])
    except (KeyError, TypeError, ValueError):
        return f"unreadable cell {cell!r}"
    lo, hi = EX.SPLITS["train"]
    train_pages = ((lo, hi), *EX.SPLIT_PAGES.get("train", ()))
    if not any(_in(seed, a, b) for a, b in train_pages):
        return f"{scen} s{seed}: seed outside the train split"
    for other in ("dev", "guard", "parity", "heldout"):
        if _in(seed, *EX.SPLITS[other]):
            return f"{scen} s{seed}: a {other} seed"
        for a, b in EX.SPLIT_PAGES.get(other, ()):
            if _in(seed, a, b):
                return f"{scen} s{seed}: a {other} seed"
    for flo, fhi, what in EX.FORBIDDEN:
        if _in(seed, flo, fhi):
            return f"{scen} s{seed}: inside {what}"
    if _in(seed, VC.SEED_LO, VC.SEED_HI):
        return f"{scen} s{seed}: inside the Vault's held-out block"
    if FT.is_ft_token(scen) or "@" in scen:
        return f"{scen}: a sealed or first-time token"
    parts = scen.split("/")
    if len(parts) != 3:
        return f"{scen}: not task/condition/profile"
    task, cond, prof = parts
    # L14 Gate 3 (R2-FA2-B / R2-FA2-B-A1 rev 3): dynamics practice train cells (selected cells ONLY!)
    from stage import dyncells as DC  # noqa: PLC0415
    if DC.is_any_dyn(task, exam):
        if not DC.train_block(exam):
            return f"{scen}: exam dynamics task has no train split"
        if task in (DC.block(exam).get("tasks") or {}) and not DC.fallback_option_a_enabled(exam):
            return f"{scen}: exam dynamics task refused on train unless fallback_step_3_option_a=True"
        if not DC.is_train_task(task, exam):
            return f"{scen}: not a dynamics practice task of this exam"
        if scen not in DC.train_scenarios(exam):
            return f"{scen}: not a dynamics practice scenario of this exam"
        # Strict membership in the exam's exact selected dynamics train cells (refuses unselected neighbor seeds!)
        valid_seeds = {int(c["seed"]) for c in DC.train_cells(exam) if c["scenario"] == scen}
        if seed in valid_seeds:
            return None
        return f"{scen} s{seed}: not one of this exam's selected dynamics practice train cells"
    if FT.tid_of(scen):
        if not _in(seed, lo, hi):
            return f"{scen} s{seed}: seed outside the train split"
        ft = set((FT.block(exam) or {}).get("tasks") or {}) | set(FT.dev_tids(exam))
        if task in ft or task not in FT.graduated_tids(exam):
            return f"{scen}: a first-time task"
        if scen not in FT.graduated_scenarios(exam, "train"):
            return f"{scen}: not a graduated scenario of this exam"
        try:
            start = FT.seed_of("train", FT.task_spec(exam, task), scen, 0)
        except FT.FirstTimeError as e:
            return f"{scen}: {e}"
        if start <= seed < start + FT.STRIDE:
            return None
        # D90 (lineage 8+): a repaired train cell's seed is the exam's own `train_repair` seed for this scenario (drawn
        # in the train range by scripts/trainrepair.py, off the block); exactly those seeds, train only
        fix = ((FT.task_spec(exam, task).get("train_repair") or {}).get(f"{cond}/{prof}") or {})
        if any(isinstance(v, dict) and v.get("seed") is not None and int(v["seed"]) == seed for v in fix.values()):
            return None
        return f"{scen} s{seed}: not in this task's train block"
    if task != exam.get("task"):
        return f"{scen}: task {task} is not this exam's"
    if not _in(seed, lo, hi):
        return f"{scen} s{seed}: seed outside the train split"
    conds, profs = list(exam.get("conditions") or []), list(exam.get("profiles") or [])
    if cond not in conds or prof not in profs:
        return f"{scen}: not a known scenario of this exam"
    sch = exam.get("seed_scheme") or {}
    seeds = exam.get("seeds") or {}
    if sch.get("kind") == "per-cell":
        stride = int(sch.get("stride", 20))
        base = int(seeds.get("train_base", lo)) - int(seeds.get("train_base", lo)) % stride
        start = base + stride * (conds.index(cond) * len(profs) + profs.index(prof))
        if not start <= seed < start + stride:
            return f"{scen} s{seed}: not in this scenario's train block"
    elif seeds.get("train") and seed not in [int(s) for s in seeds["train"]]:
        return f"{scen} s{seed}: not one of the exam's train seeds"
    return None


def split_words(path: str) -> str | None:
    """A split word in a path (a substring of SPLIT_WORDS, or a SPLIT_TOKENS token of any component split on - _ .:
    `dev-off`, `g0-guard`, `heldout`, `final-...`), else None."""
    low = str(path).lower() + "/"
    for w in SPLIT_WORDS:
        if w in low:
            return w.strip("/")
    for comp in low.split("/"):
        for tok in re.split(r"[-_.]", comp):
            if tok in SPLIT_TOKENS:
                return tok
    return None


def source_problem(path) -> str | None:
    """A source of training input must be the night's own workspace: never a run dir, never split material."""
    p = os.path.realpath(str(path))
    if p == RUNS_ROOT or p.startswith(RUNS_ROOT + "/"):
        return f"{p}: a run dir (copy the night's workspace instead)"
    w = split_words(p)
    return f"{p}: looks like {w} material" if w else None


# ------------------------------------------------------------------------------------------------ the snapshot
def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def is_image(p: Path) -> bool:
    try:
        with open(p, "rb") as f:
            head = f.read(16)
    except OSError:
        return False
    return any(head.startswith(m) for m in IMAGE_MAGIC) or (head[:4] == b"RIFF" and head[8:12] == b"WEBP")


def _walk(root: Path):
    """Every entry under root (sorted); links and special files raise LeakError."""
    for dp, dns, fns in os.walk(root, followlinks=False):
        dns.sort()
        for n in list(dns):
            if os.path.islink(os.path.join(dp, n)):
                r = os.path.relpath(os.path.join(dp, n), root)
                raise LeakError(f"{r} is a link", jane=f"not sent: {r} is a link (copy files instead)")
        for n in sorted(fns):
            p = Path(dp) / n
            if p.is_symlink():
                raise LeakError(f"{p.relative_to(root)} is a link", jane=f"not sent: {p.relative_to(root)} is a link "
                                                                          "(copy files instead)")
            if not p.is_file():
                raise LeakError(f"{p.relative_to(root)} is not a plain file",
                                jane=f"not sent: {p.relative_to(root)} is not a plain file")
            yield p


def snapshot(shiftlogs: Path, orders: list[dict], exam: dict) -> dict:
    """The morning's shift logs (built by veil.logs.build_shiftlogs from train shifts only), checked a second time:
    every work order maps to a train cell of `exam` and its source shift dir is no split material; every file is
    hashed. -> {"orders": {WO: {scenario, seed, rep}}, "files": {rel: sha256}, "frames": [sha256], "bytes": n}.
    `orders` = build_shiftlogs()["orders"] ({name, cell, dir, ...})."""
    shiftlogs = Path(shiftlogs)
    out_orders = {}
    for o in orders:
        name, cell = str(o.get("name")), dict(o.get("cell") or {})
        if not WO_DIR.match(name):
            raise LeakError(f"work order {name!r}: not a work-order name")
        why = cell_problem(cell, exam)
        if why:
            raise LeakError(f"work order {name}: {why}")
        if o.get("dir"):
            why = _shift_dir_problem(o["dir"])
            if why:
                raise LeakError(f"work order {name}: {why}")
        out_orders[name] = {"scenario": cell["scenario"], "seed": int(cell["seed"]), "rep": cell.get("rep")}
    files, frames, total = {}, set(), 0
    for p in _walk(shiftlogs):
        rel = str(p.relative_to(shiftlogs))
        top = rel.split("/", 1)[0]
        if "/" in rel and top not in out_orders:
            raise LeakError(f"shiftlogs/{rel}: folder {top} is not one of today's work orders")
        if p.name in RAW_NAMES:
            raise LeakError(f"shiftlogs/{rel}: a raw lane file")
        sha = sha256_file(p)
        files[rel] = sha
        total += p.stat().st_size
        if is_image(p):
            frames.add(sha)
    if "calls.jsonl" in files:
        _check_calls(shiftlogs / "calls.jsonl", out_orders)
    return {"orders": out_orders, "files": files, "frames": sorted(frames), "bytes": total}


def _shift_dir_problem(d: str) -> str | None:
    w = split_words(d)
    return f"source shift {d} looks like {w} material" if w else None


def _check_calls(p: Path, orders: dict) -> int:
    n = 0
    for i, line in enumerate(p.read_text(errors="replace").splitlines()):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except ValueError as e:
            raise LeakError(f"calls.jsonl line {i + 1}: not JSON") from e
        wo = row.get("work_order")
        if wo not in orders:
            raise LeakError(f"calls.jsonl line {i + 1}: work order {wo!r} is not one of today's train orders")
        d = str(row.get("dir") or "")
        if d and d.rstrip("/").rsplit("/", 1)[-1] != wo:
            raise LeakError(f"calls.jsonl line {i + 1}: frames folder {d} is not its work order's")
        n += 1
    return n


# ------------------------------------------------------------------------------------------------ the manifest
def build_manifest(bundle: Path, snap: dict, exam: dict, job: str, max_lib_mb: float = 200.0,
                   max_job_mb: float = MAX_JOB_MB) -> dict:
    """Check a job bundle (layout in the module doc) against the morning's snapshot. -> the manifest (every input
    file: path, sha256, bytes, kind, and for shift-log files the work order, its cell and split), or LeakError."""
    bundle = Path(bundle)
    if not JOB_NAME.match(job):
        raise LeakError(f"job name {job!r}")
    work = bundle / "work"
    top = sorted(os.listdir(bundle)) if bundle.is_dir() else []
    if [x for x in top if x != "work"]:
        raise LeakError(f"bundle carries {[x for x in top if x != 'work']}")
    allowed = {"shiftlogs", "lib", "jobs"}
    stations = (snap.get("stations") or {}).get("files")   # D68 (exam night.frames_extra): this morning's station files
    if stations is not None:
        allowed.add("stations")
    if work.is_dir() and set(os.listdir(work)) - allowed:
        raise LeakError(f"bundle work/ carries {sorted(set(os.listdir(work)) - allowed)}")
    if (work / "jobs").is_dir() and sorted(os.listdir(work / "jobs")) != [job]:
        raise LeakError(f"bundle jobs/ must hold exactly {job}")
    for d in ("shiftlogs", "lib", f"jobs/{job}"):
        if not (work / d).is_dir() or (work / d).is_symlink():
            raise LeakError(f"bundle work/{d} missing")
    orders = snap.get("orders") or {}
    for dp, dns, _fns in os.walk(work, followlinks=False):
        for n in dns:
            r = os.path.relpath(os.path.join(dp, n), work)
            if n in RAW_NAMES:
                raise LeakError(f"{r}: a raw lane folder", jane=f"not sent: {r} is not a folder of yours")
            if os.path.dirname(r) == "shiftlogs" and n not in orders:
                raise LeakError(f"{r}: not one of this morning's work orders",
                                jane=f"not sent: {r} was not in this morning's shift logs")
    frames = set(snap.get("frames") or [])
    entries, sizes = [], {"shiftlogs": 0, "lib": 0, "jobs": 0, **({"stations": 0} if stations is not None else {})}
    for p in _walk(work):
        rel = str(p.relative_to(work))
        area = rel.split("/", 1)[0]
        if any(part in RAW_NAMES for part in Path(rel).parts):
            raise LeakError(f"{rel}: a raw lane file", jane=f"not sent: {rel} is not a file of yours")
        sha, size = sha256_file(p), p.stat().st_size
        sizes[area] += size
        ent = {"path": rel, "sha256": sha, "bytes": size}
        if area == "shiftlogs":
            srel = rel.split("/", 1)[1]
            want = (snap.get("files") or {}).get(srel)
            if want is None:
                raise LeakError(f"{rel}: not one of this morning's shift-log files",
                                jane=f"not sent: {rel} was not in this morning's shift logs (keep your files under jobs/)")
            if want != sha:
                raise LeakError(f"{rel}: changed since this morning", jane=f"not sent: {rel} changed since this morning")
            wo = srel.split("/", 1)[0] if "/" in srel else None
            if wo is not None:
                cell = orders.get(wo)
                if cell is None:
                    raise LeakError(f"{rel}: work order {wo} is not a train order")
                why = cell_problem(cell, exam)
                if why:
                    raise LeakError(f"{rel}: {why}")
                ent.update(order=wo, scenario=cell["scenario"], seed=cell["seed"], split="train")
            ent["kind"] = "frame" if is_image(p) else "log"
            if p.name == "calls.jsonl":
                _check_calls(p, orders)
        elif area == "stations":
            srel = rel.split("/", 1)[1]
            if stations.get(srel) != sha:
                raise LeakError(f"{rel}: not one of this morning's station files",
                                jane=f"not sent: {rel} is not one of this morning's station files")
            ent["kind"] = "station-frame" if is_image(p) else "station-log"
        else:
            if is_image(p):
                if sha not in frames and sha not in set((stations or {}).values()):
                    raise LeakError(f"{rel}: a picture that is not one of this morning's frames",
                                    jane=f"not sent: {rel} is a picture that is not one of this morning's frames "
                                         "(read pictures from shiftlogs/ in the job)")
                ent["kind"] = "frame-copy"
            elif p.name in LOG_NAMES:
                if sha not in set((snap.get("files") or {}).values()):
                    raise LeakError(f"{rel}: a shift-log file that is not one of this morning's",
                                    jane=f"not sent: {rel} looks like a shift-log file but is not one of this morning's")
                ent["kind"] = "log-copy"
            else:
                ent["kind"] = "lib" if area == "lib" else "code"
        entries.append(ent)
    if sizes["shiftlogs"] > MAX_SHIFTLOG_MB * 1e6:
        raise LeakError("shift logs over the size cap")
    if sizes["lib"] > max_lib_mb * 1e6:
        raise LeakError(f"lib/ is over {max_lib_mb:g} MB", jane=f"not sent: lib/ is over {max_lib_mb:g} MB")
    if sizes["jobs"] > max_job_mb * 1e6:
        raise LeakError(f"jobs/{job} is over {max_job_mb:g} MB", jane=f"not sent: jobs/{job} is over {max_job_mb:g} MB")
    cells = sorted({(e["scenario"], e["seed"]) for e in entries if "seed" in e})
    return {"schema": "jane-hegemon.gpu-train.manifest/v1", "job": job, "files": entries,
            "cells": [{"scenario": s, "seed": sd, "split": "train"} for s, sd in cells],
            "counts": {k: sum(1 for e in entries if e["kind"] == k) for k in
                       ("frame", "log", "lib", "code", "frame-copy", "log-copy")
                       + (("station-frame", "station-log") if stations is not None else ())},
            "bytes": sizes, "train_only": True,
            "checks": ["stage.exam.SPLITS train", "stage.exam.FORBIDDEN", "vault held-out block",
                       "first-time tasks", "morning snapshot sha256", "calls.jsonl work orders",
                       "pictures outside shiftlogs", "raw lane files", "links"]}


def verify(bundle: Path, manifest: dict) -> None:
    """The bundle is exactly the manifest (no file added, removed or changed since it was built)."""
    work = Path(bundle) / "work"
    want = {e["path"]: e["sha256"] for e in manifest["files"]}
    got = {str(p.relative_to(work)): sha256_file(p) for p in _walk(work)}
    if got != want:
        extra = sorted(set(got) - set(want))[:3]
        gone = sorted(set(want) - set(got))[:3]
        diff = sorted(k for k in set(got) & set(want) if got[k] != want[k])[:3]
        raise LeakError(f"bundle changed since its manifest (added {extra}, removed {gone}, changed {diff})")


def sha256sums(manifest: dict) -> str:
    """`sha256sum -c` input for the box side (paths relative to the bundle's work/)."""
    return "".join(f"{e['sha256']}  {e['path']}\n" for e in manifest["files"])
