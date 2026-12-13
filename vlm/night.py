"""The look skill's night refresh (lineage 4+, exam `night.vlm_refresh`, D67; docs/concepts/vlm-skill.md "Night
distillation (v2)"): the night continues a VLM candidate's adapter on the day's train shifts and keeps it only if it is
better on the day's held-back orders and no worse on the candidate's own fixed held-back set.

    from vlm import night as VN
    k = VN.exam_key(exam)                         # the exam's night.vlm_refresh, normalised, or None (no refresh at all)
    rest, blk = VN.split_config(obj)              # a candidate's vlm/config.json -> (the v1 config, its `night` block)
    n = VN.check_config(blk, k)                   # the block, normalised (default off), or ValueError
    s = VN.build_set(dest, run, day_dirs, exam, vcfg, n, job_dataset)   # the night's set (see "The set")
    d = VN.decide(rows_day, before_day, after_day, rows_fixed, before_fixed, after_fixed)   # the ship rule
    look = VN.library_look(run, lib_pkg, look, exam)   # the adapter a library names (models/look.json), verified

    python3 -m vlm.night check-config < {"config": text, "key": exam vlm, "refresh": exam night.vlm_refresh}

**The set** (`build_set`). The day's train cells only (vlm/data.py cell_check on every shift dir: train split, train
phase, the exam's and its own lineage's cell checks, no first-time task), their examples (vlm/data.py cell_examples)
distilled: the lab's own labels on every logged frame (`where`, `placed`, `hand` where the cell has hand events) are
kept; a Jev or Jane answer to a question the lab labels on that frame is kept only when it agrees with the label and
then carries the label; the other answers (`monitor`, `next`, `go_on`, `hand` without a label) carry Jev's (Jane's)
answer. Whole scenes are split as the candidate's job split them (vlm/manifest.py holdback_of, the exam's
`holdback_mod`): the day's held-back scenes are the day slice (checked, never trained on). Replay: `replay` x the day's
training rows drawn from the candidate's own job set (its train.jsonl), so the update does not forget the other
conditions. The fixed held-back set: at most FIXED_PER_Q rows a question of the job set's holdback.jsonl (fixed per
candidate: the same rows every night). Both dirs pass vlm/manifest.py build_manifest + verify (the frozen train-only
check) before anything leaves the driver.

**The ship rule** (`decide`, pre-registered). Tables per question (vlm/train/metrics.py table), refreshed vs current:
- day slice: `wins` = the questions vlm/train/metrics.py `enabled(after, before)` names (enough rows, two classes of
  >= 5, higher balanced accuracy, no lower coverage at 95 % precision); `losses` = `enabled(before, after)`;
- fixed held-back set: a question (>= ENABLE_MIN_N rows, two classes of >= ENABLE_MIN_CLASS) regresses when its
  balanced accuracy falls by more than its tolerance, max(FIXED_TOL_BAL, FIXED_TOL_ROWS / (K x n_min)) (K classes,
  n_min the smallest class of >= ENABLE_MIN_CLASS rows: one answer of that class), or its coverage at 95 % precision
  falls by more than FIXED_TOL_COV;
- ship = at least one win, no loss, no regression. Otherwise the current adapter stays.

Frozen into the exam digest with the key (pack.ts vlmRefreshFiles). Stdlib only (the pack lint, the night driver,
the round driver and the tests import it).
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import random
import re
import shutil
import time
from collections import Counter
from pathlib import Path

from vlm import key as K

# ------------------------------------------------------------------------------------------------ the exam key
KEY_NAME = "vlm_refresh"                   # exam night.vlm_refresh
KEY_DEFAULTS = {"max_min": 10, "max_usd": 0.5}
KEY_BOUNDS = {"max_min": (1, 30, True), "max_usd": (0.05, 5.0, False)}

# ------------------------------------------------------------------------------------------------ the candidate's block
CONFIG_BLOCK = "night"                     # vlm/config.json `night`
# lr 1e-5 (D67 smoke, Nov 19, lineage 3's train day-41267e1c3961): a fresh optimizer at 1e-4 or 5e-5 knocked the
# trained adapter off its optimum (`where` fell 6 points on the fixed set even when training on the job's own rows
# only); at 1e-5 `where`, `hand` and `placed` rose and only `monitor`'s 5-row PAUSE class fell
CONFIG_DEFAULTS = {"on": False, "epochs": 1, "lr": 1e-5, "batch": 16, "replay": 1.0, "max_rows": 4000, "max_min": 10,
                   "sources": {"jev": 1.0, "jane": 1.0, "gt": 0.5}}
CONFIG_BOUNDS = {"epochs": (1, 3, True), "lr": (1e-6, 1e-3, False), "batch": (1, 32, True), "replay": (0.0, 3.0, False),
                 "max_rows": (100, 12000, True), "max_min": (1, 30, True)}
NIGHT_SOURCES = ("jev", "jane", "gt")      # no teacher at night (no offline relabel)
SOURCE_WEIGHT = (0.0, 10.0)

# ------------------------------------------------------------------------------------------------ the set and the rule
GT_QUESTIONS = ("where", "placed", "hand")   # questions the lab labels (vlm/data.py cell_examples `gt` rows)
FIXED_PER_Q = 300                          # the fixed held-back rows a question (a fixed draw by row id)
DAY_SLICE_PER_Q = 600                      # the day slice's rows a question, at most
FIXED_TOL_BAL = 0.01                       # "no regression" on the fixed set: balanced accuracy falls by at most
FIXED_TOL_ROWS = 1                         # max(1 point, 1 answer of its smallest class of >= ENABLE_MIN_CLASS rows)
FIXED_TOL_COV = 0.02                       # and coverage at 95 % precision by at most 2 points
DRAW = "vlm-night/1"                       # the salt of every fixed draw

# ------------------------------------------------------------------------------------------------ the adapter record
POINTER = "models/look.json"               # in a library: the look model it runs with (written by the night)
POINTER_FORMAT = "jh-look/1"
STORE = "vlm-night"                        # <models root>/<run>/vlm-night/<sha256> (+ <sha256>.json, index.jsonl)


def models_root() -> Path:
    return Path(os.environ.get("JH_MODELS_ROOT", "/data/jane-hegemon/models"))


def _num(v, lo, hi, what: str, integer: bool):
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise ValueError(f"{what}: want a number in [{lo}, {hi}]")
    if integer and int(v) != v:
        raise ValueError(f"{what}: want an integer in [{lo}, {hi}]")
    if not lo <= v <= hi:
        raise ValueError(f"{what}: {v} is outside [{lo}, {hi}]")
    return int(v) if integer else float(v)


def check_key(k) -> dict:
    """The exam's night.vlm_refresh -> normalised ({"max_min", "max_usd"}), or ValueError."""
    if not isinstance(k, dict):
        raise ValueError("night.vlm_refresh: want an object {max_min, max_usd}")
    bad = sorted(set(k) - set(KEY_DEFAULTS) - {"_doc"})
    if bad:
        raise ValueError(f"night.vlm_refresh: unknown keys {bad} (allowed: {sorted(KEY_DEFAULTS)})")
    out = dict(KEY_DEFAULTS)
    for f, (lo, hi, integer) in KEY_BOUNDS.items():
        out[f] = _num(k.get(f, KEY_DEFAULTS[f]), lo, hi, f"night.vlm_refresh.{f}", integer)
    return out


def exam_key(exam: dict | None) -> dict | None:
    """The exam's night.vlm_refresh, normalised; None without it. It needs the look skill (exam `vlm`) and the night's
    GPU jobs (exam night.gpu_train: the refresh runs on the same boxes, inside the same budget): ValueError otherwise."""
    k = ((exam or {}).get("night") or {}).get(KEY_NAME)
    if k is None:
        return None
    if not (exam or {}).get("vlm"):
        raise ValueError("night.vlm_refresh needs the look skill (exam vlm)")
    if not ((exam or {}).get("night") or {}).get("gpu_train"):
        raise ValueError("night.vlm_refresh needs the night's GPU jobs (exam night.gpu_train)")
    return check_key(k)


def split_config(obj):
    """A candidate's parsed vlm/config.json -> (the config without its `night` block, the block or None). vlm/key.py
    check_config (frozen with the look skill) knows nothing of `night`: every reader strips it here first."""
    if not isinstance(obj, dict) or CONFIG_BLOCK not in obj:
        return obj, None
    rest = {k: v for k, v in obj.items() if k != CONFIG_BLOCK}
    return rest, obj[CONFIG_BLOCK]


def check_config(blk, key: dict | None) -> dict:
    """The `night` block -> normalised (absent: the defaults, off), or ValueError naming the field and its bounds. A
    block in a lineage whose exam has no night.vlm_refresh is refused (the night cannot refresh the look model)."""
    where = f"{K.CONFIG_FILE}: {CONFIG_BLOCK}"
    if blk is None:
        return copy.deepcopy(CONFIG_DEFAULTS)
    if key is None:
        raise ValueError(f"{where}: this lineage's night cannot refresh the look model (exam night.vlm_refresh)")
    if not isinstance(blk, dict):
        raise ValueError(f"{where}: want an object")
    bad = sorted(set(blk) - set(CONFIG_DEFAULTS))
    if bad:
        raise ValueError(f"{where}: unknown keys {bad} (allowed: {sorted(CONFIG_DEFAULTS)})")
    out = copy.deepcopy(CONFIG_DEFAULTS)
    if "on" in blk:
        if not isinstance(blk["on"], bool):
            raise ValueError(f"{where}.on: want true or false")
        out["on"] = blk["on"]
    for f, (lo, hi, integer) in CONFIG_BOUNDS.items():
        out[f] = _num(blk.get(f, CONFIG_DEFAULTS[f]), lo, hi, f"{where}.{f}", integer)
    if "sources" in blk:
        src = blk["sources"]
        if not isinstance(src, dict) or not src or set(src) - set(NIGHT_SOURCES):
            raise ValueError(f"{where}.sources: want weights for some of {list(NIGHT_SOURCES)}")
        out["sources"] = {s: _num(w, *SOURCE_WEIGHT, f"{where}.sources.{s}", False) for s, w in sorted(src.items())}
        if not any(w > 0 for w in out["sources"].values()):
            raise ValueError(f"{where}.sources: at least one weight > 0")
    return out


def check_text(text: str, vkey: dict | None, rkey: dict | None) -> tuple[dict, dict]:
    """A candidate's vlm/config.json text -> (the v1 config normalised by vlm/key.py, the night block normalised)."""
    try:
        obj = json.loads(text)
    except ValueError as e:
        raise ValueError(f"{K.CONFIG_FILE}: invalid JSON ({e})") from e
    rest, blk = split_config(obj)
    vcfg = K.check_config(rest, vkey)
    return vcfg, check_config(blk, rkey)


def night_config(cand_dir, key: dict | None, vkey: dict | None) -> dict | None:
    """The candidate's night block when the refresh is on for it (key on, vlm/config.json with night.on), else None."""
    if key is None or cand_dir is None:
        return None
    p = Path(cand_dir) / K.CONFIG_FILE
    if not p.is_file():
        return None
    _, n = check_text(p.read_text(), vkey, key)
    return n if n["on"] else None


# ------------------------------------------------------------------------------------------------ the set
def _sha(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


def _top(t: dict) -> str:
    return max(t, key=t.get)


def distill(examples: list[dict], counts: Counter | None = None) -> list[dict]:
    """vlm/data.py cell_examples rows of the day -> the night's rows: the lab's labels kept; a Jev/Jane answer to a
    question the lab labels on that very frame kept only if it agrees (then it carries the label, `agreed`); the other
    answers as they are. Teacher rows never (there is no relabel at night)."""
    counts = counts if counts is not None else Counter()
    gt = {}
    for e in examples:
        if e["source"] == "gt":
            gt[(e["cell"], e["_frames"].get("top"), e["q"])] = e["target"]
    out = []
    for e in examples:
        s = e["source"]
        if s == "gt":
            out.append(e)
            counts["gt"] += 1
            continue
        if s not in ("jev", "jane"):
            counts[f"{s}: not a night source"] += 1
            continue
        g = gt.get((e["cell"], e["_frames"].get("top"), e["q"])) if e["q"] in GT_QUESTIONS else None
        if g is None:
            out.append(e)
            counts[f"{s}: answer kept"] += 1
        elif _top(e["target"]) == _top(g):
            out.append(dict(e, target=dict(g), agreed=True))
            counts[f"{s}: agreed with the label"] += 1
        else:
            counts[f"{s}: disagreed with the label (dropped)"] += 1
    return out


def _pick(rows: list[dict], n: int, salt: str) -> list[dict]:
    """A fixed draw of n rows (by row id), in id order."""
    if len(rows) <= n:
        return sorted(rows, key=lambda r: r["id"])
    keep = sorted(rows, key=lambda r: _sha(f"{DRAW}\0{salt}\0{r['id']}"))[:n]
    return sorted(keep, key=lambda r: r["id"])


def _cap(rows: list[dict], per_q: int, salt: str) -> list[dict]:
    out = []
    for q in sorted({r["q"] for r in rows}):
        out += _pick([r for r in rows if r["q"] == q], per_q, f"{salt}\0{q}")
    return sorted(out, key=lambda r: r["id"])


def _jsonl(p: Path) -> list[dict]:
    if not p.is_file():
        return []
    return [json.loads(x) for x in p.read_text().splitlines() if x.strip()]


def _dump(rows: list[dict]) -> bytes:
    return "".join(json.dumps(r, sort_keys=True, separators=(",", ":")) + "\n" for r in rows).encode()


def _copy_image(src: Path, dest: Path, by_path: dict) -> str:
    if str(src) not in by_path:
        data = src.read_bytes()
        if not data.startswith(b"\xff\xd8\xff"):
            raise ValueError(f"{src}: not a JPEG")
        h = hashlib.sha256(data).hexdigest()
        p = dest / "images" / f"{h}.jpg"
        if not p.exists():
            p.write_bytes(data)
        by_path[str(src)] = f"images/{h}.jpg"
    return by_path[str(src)]


def day_cells(run: Path, day_dirs, exam: dict, refused: Counter | None = None, exams_dir=None,
              sealed_roots=None) -> list[dict]:
    """The train cells of the night's day shift dirs (vlm/data.py cell_check on each; links resolved)."""
    from vlm import data as VD
    refused = refused if refused is not None else Counter()
    own = VD.lineage_exam(Path(run).name, *([Path(exams_dir)] if exams_dir else []))
    sealed = tuple(sealed_roots) if sealed_roots is not None else VD.SEALED_ROOTS
    seen, out = set(), []
    for d in day_dirs:
        for c in sorted(Path(d).iterdir()):
            if not (c / "spec.json").is_file():
                continue
            real = os.path.realpath(c)
            if real in seen:
                continue
            seen.add(real)
            rec, why = VD.cell_check(Path(run), c, exam, own, sealed)
            if rec is None:
                refused[why[0]] += 1
                continue
            out.append(rec)
    return sorted(out, key=lambda c: c["cell"])


def build_set(dest, run, day_dirs, exam: dict, vcfg: dict, ncfg: dict, job_dataset=None, vkey: dict | None = None,
              runs_root=None, exams_dir=None, sealed_roots=None) -> dict:
    """The night's two dataset dirs under `dest` (vlm-common contract, vlm/manifest.py checked):
    dest/set   train.jsonl = the day's training rows (+ replay rows), holdback.jsonl = the day slice;
    dest/fixed holdback.jsonl = the fixed held-back set (empty without the job's set).
    -> {"set", "fixed", "counts", "rows", "refused", "skipped", "distill", "cells", "manifest_sha256", ...}."""
    from vlm import data as VD
    from vlm import manifest as M
    t0 = time.time()
    dest, run = Path(dest), Path(run)
    vkey = vkey if vkey is not None else K.exam_key(exam)
    jd = Path(job_dataset) if job_dataset else None
    try:   # the scenes the candidate's job held back stay held back: its manifest's mod (the exam key's, frozen)
        jman = json.loads((jd / "manifest.json").read_text()) if jd is not None else {}
    except (OSError, ValueError):
        jman = {}
    mod = int(jman.get("holdback_mod") or ((vkey or {}).get("data") or K.KEY_DEFAULTS["data"])["holdback_mod"])
    qs = set(K.questions_of(vcfg))
    srcw = {s: float(w) for s, w in ncfg["sources"].items() if float(w) > 0}
    refused, skipped, dist = Counter(), Counter(), Counter()
    cells = day_cells(run, day_dirs, exam, refused, exams_dir, sealed_roots)
    exs = []
    for c in cells:
        exs += VD.cell_examples(c, skipped)
    rows = [e for e in distill(exs, dist) if e["q"] in qs and e["source"] in srcw]
    for e in rows:
        e["weight"] = srcw[e["source"]]
    hb = {c["cell"]: M.holdback_of(c["cell"], mod, c["scenario"], c["seed"]) for c in cells}
    day_train = [e for e in rows if not hb[e["cell"]]]
    day_slice = _cap([e for e in rows if hb[e["cell"]]], DAY_SLICE_PER_Q, "slice")
    cap = int(ncfg["max_rows"])
    replay_n = int(round(float(ncfg["replay"]) * len(day_train)))
    if len(day_train) + replay_n > cap:          # the cap keeps the day's share
        share = len(day_train) / max(1, len(day_train) + replay_n)
        day_train = _pick(day_train, int(cap * share), "day")
        replay_n = cap - len(day_train)
    replay = []
    if jd is not None and replay_n > 0:   # each with the weight it had in the job's training (row x source weight)
        vw = vcfg["data"]["sources"]
        today = {c["cell"] for c in cells} | {e["id"] for e in rows}   # never today's own cells or rows again
        cand = [dict(r, weight=float(r.get("weight", 1.0)) * float(vw.get(r.get("source"), 0.0)))
                for r in _jsonl(jd / "train.jsonl") if r["q"] in qs and r["cell"] not in today and r["id"] not in today]
        replay = _pick([r for r in cand if r["weight"] > 0], replay_n, "replay")
    fixed = _cap([r for r in _jsonl(jd / "holdback.jsonl") if r["q"] in qs], FIXED_PER_Q, "fixed") if jd else []
    # ---- write
    sd, fd = dest / "set", dest / "fixed"
    for d in (sd, fd):
        if d.exists() and any(d.iterdir()):
            raise FileExistsError(f"{d}: not empty")
        (d / "images").mkdir(parents=True, exist_ok=True)
    by_path, by_path_f = {}, {}

    def day_row(e, d, bp):
        imgs = {cam: _copy_image(Path(p), d, bp) for cam, p in e["_frames"].items() if cam in K.CAMS}
        return {k: v for k, v in dict(e, images=imgs).items() if not k.startswith("_")}

    def job_row(r, d, bp):
        imgs = {cam: _copy_image(jd / rel, d, bp) for cam, rel in (r.get("images") or {}).items()}
        return dict(r, images=imgs, replay=True)

    out_train = [day_row(e, sd, by_path) for e in day_train] + [job_row(r, sd, by_path) for r in replay]
    out_slice = [day_row(e, sd, by_path) for e in day_slice]
    out_train.sort(key=lambda r: r["id"])
    out_fixed = [job_row(r, fd, by_path_f) for r in fixed]
    for r in out_fixed:
        r.pop("replay", None)
    (sd / "train.jsonl").write_bytes(_dump(out_train))
    (sd / "holdback.jsonl").write_bytes(_dump(out_slice))
    (fd / "train.jsonl").write_bytes(b"")
    (fd / "holdback.jsonl").write_bytes(_dump(out_fixed))
    # ---- the frozen train-only checks (every cell re-checked against this exam), then the manifests
    recs = {c["cell"]: c for c in cells}
    rr = runs_root if runs_root is not None else M.RUNS_ROOT
    man = M.build_manifest(sd, out_train + out_slice, exam, cells=recs, holdback_mod=mod, runs_root=rr)
    man_f = M.build_manifest(fd, out_fixed, exam, holdback_mod=mod, runs_root=rr)
    counts = {"train": _qs_counts(out_train), "day_slice": _qs_counts(out_slice), "fixed": _qs_counts(out_fixed)}
    for d, m in ((sd, man), (fd, man_f)):
        m.update(night={"format": DRAW, "counts": counts, "distill": dict(sorted(dist.items()))})
        text = json.dumps(m, indent=1, sort_keys=True) + "\n"
        (d / "manifest.json").write_text(text)
        M.verify(d, m, exam)
    return {"set": str(sd), "fixed": str(fd), "counts": counts,
            "rows": {"day_train": len(day_train), "replay": len(replay), "day_slice": len(out_slice),
                     "fixed": len(out_fixed), "train": len(out_train)},
            "cells": {"day": len(cells), "day_slice": sum(1 for v in hb.values() if v)},
            "refused": dict(sorted(refused.items())), "skipped": dict(sorted(skipped.items())),
            "distill": dict(sorted(dist.items())), "holdback_mod": mod,
            "manifest_sha256": _sha((sd / "manifest.json").read_text()),
            "fixed_manifest_sha256": _sha((fd / "manifest.json").read_text()),
            "frames": len(set(by_path.values())), "wall_s": round(time.time() - t0, 1)}


def _qs_counts(rows: list[dict]) -> dict:
    c: dict = {}
    for r in rows:
        c.setdefault(r["q"], Counter())["replay" if r.get("replay") else r["source"]] += 1
    return {q: dict(sorted(v.items())) for q, v in sorted(c.items())}


def job_dataset(run, cand_id: str, look: dict, manifest_sha256: str | None = None, stage_root=None) -> Path | None:
    """The set the candidate's adapter was trained on (vlm/job.py STAGE_ROOT/<run>/<cand>/dataset-*; a cached adapter's
    set may sit under another candidate of the run): the one whose manifest.json has `manifest_sha256` (vlm.json
    data.manifest_sha256), else the newest with the trained config's config_sha256. None if none is left on disk (then
    there is no fixed held-back set, and no refresh)."""
    root = Path(stage_root or os.environ.get("JH_VLM_STAGE", "/data/jane-hegemon/vlm/stage")) / Path(run).name
    want = K.config_sha(look["config"])
    dirs = sorted((root / cand_id).glob("dataset-*"), reverse=True) + sorted(root.glob("*/dataset-*"), reverse=True)
    for d in dirs:
        try:
            text = (d / "manifest.json").read_text()
            m = json.loads(text)
        except (OSError, ValueError):
            continue
        if not (d / "holdback.jsonl").is_file():
            continue
        if manifest_sha256 and _sha(text) == manifest_sha256:
            return d
        if not manifest_sha256 and m.get("config_sha256") == want:
            return d
    return None


# ------------------------------------------------------------------------------------------------ the ship rule
def tables(rows: list[dict], probs: list[list[float]], min_p: float = 0.85) -> dict:
    """Per-question metric tables (vlm/train/metrics.py table) of choice probabilities against the rows' targets."""
    from vlm.train import metrics as MT
    per: dict = {}
    for r, p in zip(rows, probs):
        ch = K.QUESTIONS[r["q"]]["choices"]
        t = [float((r.get("target") or {}).get(c, 0.0)) for c in ch]
        i = max(range(len(ch)), key=lambda j: p[j])
        ti = max(range(len(ch)), key=lambda j: t[j])
        per.setdefault(r["q"], []).append({"truth": ch[ti], "pred": ch[i], "conf": p[i], "score": p[0]})
    out = {}
    for q, v in sorted(per.items()):
        ch = K.QUESTIONS[q]["choices"]
        out[q] = MT.table(v, min_p, positive=ch[0] if len(ch) == 2 else None)
        out[q]["right_by_class"] = {c: sum(1 for x in v if x["truth"] == c and x["pred"] == c)
                                    for c in sorted({x["truth"] for x in v})}
    return out


def _eligible(t: dict) -> bool:
    from vlm.train import metrics as MT
    tc = t.get("truth_counts") or {}
    return t.get("n", 0) >= MT.ENABLE_MIN_N and t.get("balanced_accuracy") is not None and \
        sum(1 for v in tc.values() if v >= MT.ENABLE_MIN_CLASS) >= 2


def tolerance(t: dict) -> float:
    """A question's balanced-accuracy tolerance on the fixed set: 1 point, or one answer of its smallest class of
    >= ENABLE_MIN_CLASS rows (balanced accuracy weighs that answer 1 / (K x n_min)), whichever is larger."""
    from vlm.train import metrics as MT
    tc = t.get("truth_counts") or {}
    big = [n for n in tc.values() if n >= MT.ENABLE_MIN_CLASS]
    return max(FIXED_TOL_BAL, FIXED_TOL_ROWS / (len(tc) * min(big))) if big and tc else FIXED_TOL_BAL


def regressions(before: dict, after: dict) -> list[str]:
    """The fixed set's questions where the refreshed adapter is worse than the tolerance allows (tables() rows)."""
    from vlm.train import metrics as MT
    out = []
    for q in sorted(before):
        b, a = before[q], after.get(q) or {}
        if not _eligible(b):
            continue
        if (a.get("balanced_accuracy") or 0.0) < b["balanced_accuracy"] - tolerance(b) - 1e-12 or \
                (a.get("coverage_at_95") or 0.0) < (b.get("coverage_at_95") or 0.0) - FIXED_TOL_COV - 1e-12:
            out.append(q)
    return out


def decide(day_before: dict, day_after: dict, fixed_before: dict, fixed_after: dict) -> dict:
    """The pre-registered rule over per-question tables -> {"ship", "why", "wins", "losses", "regressions",
    "checked_day", "checked_fixed"}."""
    from vlm.train import metrics as MT
    wins = MT.enabled(day_after, day_before)
    losses = MT.enabled(day_before, day_after)
    reg = regressions(fixed_before, fixed_after)
    checked_day = sorted(q for q, t in day_before.items() if _eligible(t))
    checked_fixed = sorted(q for q, t in fixed_before.items() if _eligible(t))
    if not checked_fixed:
        ok, why = False, "no fixed held-back question has enough rows to check"
    elif reg:
        ok, why = False, f"worse on the fixed held-back set: {', '.join(reg)}"
    elif losses:
        ok, why = False, f"worse on the day slice: {', '.join(losses)}"
    elif not wins:
        ok, why = False, ("not better on any question of the day slice" if checked_day
                          else "no question of the day slice has enough rows to check")
    else:
        ok, why = True, f"better on the day slice ({', '.join(wins)}), no worse on the fixed held-back set"
    return {"ship": ok, "why": why, "wins": wins, "losses": losses, "regressions": reg, "checked_day": checked_day,
            "checked_fixed": checked_fixed,
            "tol": {q: round(tolerance(fixed_before[q]), 4) for q in checked_fixed} | {"coverage_at_95": FIXED_TOL_COV}}


# ------------------------------------------------------------------------------------------------ the store + pointer
def store_dir(run) -> Path:
    return models_root() / Path(run).name / STORE


def store_record(run, sha256: str) -> dict | None:
    """The record of a refreshed adapter in this run's store, checked against the tarball's bytes; None if absent."""
    if not re.fullmatch(r"[0-9a-f]{64}", str(sha256 or "")):
        return None
    d = store_dir(run)
    try:
        rec = json.loads((d / f"{sha256}.json").read_text())
    except (OSError, ValueError):
        return None
    p = d / sha256
    if not p.is_file() or rec.get("sha256") != sha256 or _file_sha(p) != sha256:
        return None
    return {**rec, "path": str(p)}


def _file_sha(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 22), b""):
            h.update(b)
    return h.hexdigest()


def put_adapter(run, tar: Path, rec: dict) -> dict:
    """The refreshed adapter tarball -> the store by sha256 (read-only; never rewritten), its record next to it."""
    d = store_dir(run)
    d.mkdir(parents=True, exist_ok=True)
    sha = _file_sha(tar)
    dst = d / sha
    if not dst.exists():
        tmp = d / f".{sha}.tmp-{os.getpid()}"
        shutil.copyfile(tar, tmp)
        if _file_sha(tmp) != sha:
            tmp.unlink()
            raise OSError("adapter copy does not match its sha256")
        os.chmod(tmp, 0o444)
        tmp.replace(dst)
    out = {**rec, "sha256": sha, "bytes": dst.stat().st_size, "run": Path(run).name,
           "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    rp = d / f"{sha}.json"
    if not rp.exists():   # first record wins (a re-run of the same bytes keeps it)
        tmp = rp.with_name(f".{rp.name}.tmp-{os.getpid()}")
        tmp.write_text(json.dumps(out, indent=1, sort_keys=True) + "\n")
        tmp.replace(rp)
    with open(d / "index.jsonl", "a") as f:
        f.write(json.dumps(out, sort_keys=True) + "\n")
    return {**out, "path": str(dst)}


def pointer_text(sha256: str) -> str:
    """models/look.json: the look model a library runs with. Jane reads it; it names no path and no internal word."""
    return json.dumps({"format": POINTER_FORMAT, "look_model": sha256,
                       "note": "the station's look model, refreshed at night from the day's answers"}, indent=1) + "\n"


def read_pointer(lib_pkg) -> str | None:
    """The adapter sha256 a library package names (models/look.json), None without one; ValueError if malformed."""
    p = Path(lib_pkg) / POINTER
    if not p.is_file():
        return None
    try:
        obj = json.loads(p.read_text())
    except ValueError as e:
        raise ValueError(f"{POINTER}: not JSON ({e})") from e
    sha = obj.get("look_model") if isinstance(obj, dict) else None
    if obj.get("format") != POINTER_FORMAT or not re.fullmatch(r"[0-9a-f]{64}", str(sha or "")):
        raise ValueError(f"{POINTER}: want {{format: {POINTER_FORMAT}, look_model: <sha256>}}")
    return sha


def resolve(run, lib_pkg, look: dict | None, exam: dict) -> tuple[dict | None, str]:
    """-> (the look dict the library's cells run with, how). Unchanged without the key, without a look skill or
    without a pointer; a pointer whose record is from another candidate's trained adapter (another root or base: the
    library came from a candidate with another look skill) is ignored; a pointer with no shipped record in this run's
    store is refused (ValueError: fail closed)."""
    if look is None or exam_key(exam) is None:
        return look, "unchanged"
    sha = read_pointer(lib_pkg)
    if sha is None:
        return look, "unchanged"
    if sha == look["adapter_sha256"]:
        return look, "the trained adapter"
    rec = store_record(run, sha)
    if rec is None or not rec.get("ship"):
        raise ValueError(f"{POINTER}: names a look model this run's night never shipped ({sha[:12]})")
    if rec.get("root_sha256") != look["adapter_sha256"] or rec.get("base_sha256") != look["base_sha256"] or \
            rec.get("config_sha256") != K.config_sha(look["config"]):
        return look, "ignored: refreshed from another look skill"
    return {**look, "adapter_sha256": sha, "adapter_local": rec["path"], "refreshed": True,
            "parent_sha256": rec.get("parent_sha256")}, "refreshed"


def library_look(run, lib_pkg, look: dict | None, exam: dict) -> dict | None:
    """stage/round.py run_cells: resolve() without the reason."""
    return resolve(run, lib_pkg, look, exam)[0]


# ------------------------------------------------------------------------------------------------ CLI
def _cli(argv=None) -> int:
    """`python3 -m vlm.night check-config` with {"config": text, "key": exam vlm or null, "refresh": exam
    night.vlm_refresh or null} on stdin: prints ok (exit 0) or the problem (exit 1). The pack's lint calls it."""
    import sys
    args = list(sys.argv[1:] if argv is None else argv)
    if args != ["check-config"]:
        print('usage: python3 -m vlm.night check-config < {"config": text, "key": obj, "refresh": obj}', file=sys.stderr)
        return 2
    req = json.loads(sys.stdin.read() or "{}")
    try:
        vkey = K.check_key(req["key"]) if req.get("key") else None
        rkey = check_key(req["refresh"]) if req.get("refresh") else None
        check_text(req.get("config") or "", vkey, rkey)
    except ValueError as e:
        print(str(e))
        return 1
    print("ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(_cli())
