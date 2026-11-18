"""Training-data diversity for GPU training jobs (D60, lineage 4+): measurement only, never a gate.

Before a night GPU training job runs (night.gpu TrainService) — and before the VLA job (D59, worker vla-l4) — two
numbers are taken over its training data and logged with the job (its log, night.json) and next to every checkpoint it
produced (`models/checkpoints.json`):

- the effective number (night.diversity, Hill q=1) per metadata axis of its frames: task, condition, profile, scene
  type, lighting label and verb (the last three from tasks/diversity-ledger.json, by task), and the clips (work orders);
- a Vendi score over the frames' embeddings by the pinned frozen encoder (night.embed, DINOv2-small), run on the GPU box
  in the job's sandbox before the job.

    from night import divjob
    m = divjob.measure_manifest(manifest)               # a night.trainset manifest (or anything with "files"/"cells")
    m = divjob.measure_cells(cells, weights=None)       # [{"scenario": "P4a/nominal/reg", ...}], one weight per cell
    m["visual"] = <night.embed result>                  # {"vendi_frames", "vendi_clips", "frames", "clips", ...}
    divjob.log_line(m)                                  # one line in plain words (Veil-clean: shown to Jane)
    divjob.public(m)                                    # numbers only (night.json, checkpoints.json, events)

Leak rule: the job's own manifest (train cells only, already checked by night.trainset) and authoring metadata; never a
scored result. Labels (task ids, conditions) appear only in the driver-side record, never in Jane's line or files.
"""
from __future__ import annotations

import json
from pathlib import Path

from night.diversity import axis_counts, effective_number

REPO = Path(__file__).resolve().parents[1]
LEDGER = REPO / "tasks" / "diversity-ledger.json"
AXES = ("task", "condition", "profile", "scene", "lighting", "verb", "clip")
# Jane's words for the axes (her line and files): no internal names
WORDS = {"task": "kinds of work", "condition": "situations", "profile": "conditions", "scene": "rooms",
         "lighting": "light", "verb": "actions", "clip": "work orders"}


def ledger_meta(path: Path = LEDGER) -> dict:
    """{task: {"scene", "lighting", "verbs"}} from the public ledger ({} when unreadable: measurement fails open)."""
    try:
        d = json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return {}
    return {e["task"]: {"scene": e.get("scene_type"), "lighting": e.get("lighting_label"), "verbs": e.get("verbs") or []}
            for e in d.get("tasks") or [] if e.get("task")}


def item(scenario: str, clip: str | None = None, meta: dict | None = None) -> dict:
    """One training example's labels from its scenario `task/condition/profile` (+ the ledger's per-task labels)."""
    parts = str(scenario).split("/")
    task, cond, prof = (parts + [None, None, None])[:3]
    m = (meta or {}).get(task) or {}
    return {"task": task, "condition": cond, "profile": prof, "scene": m.get("scene"), "lighting": m.get("lighting"),
            "verb": list(m.get("verbs") or []) or None, "clip": clip}


def _axes(items: list[dict], weights: list[float] | None = None) -> dict:
    out = {}
    for a in AXES:
        if weights is None:
            c = axis_counts(items, a)
        else:
            c = axis_counts([dict(it, _w=w) for it, w in zip(items, weights)], a, "_w")
        out[a] = {"effective": round(effective_number(c), 3), "distinct": len(c),
                  "largest": (max(c.items(), key=lambda kv: (kv[1], str(kv[0])))[0] if c else None)}
    return out


def measure_cells(cells: list[dict], weights: list[float] | None = None, meta: dict | None = None) -> dict:
    """Cells ({"scenario", optional "clip"/"order"}) -> {"by": "cells", "n", "axes"}. `weights`: e.g. frames per cell."""
    meta = ledger_meta() if meta is None else meta
    items = [item(c.get("scenario", ""), c.get("clip") or c.get("order") or f"{c.get('scenario')}#{c.get('seed')}", meta)
             for c in cells]
    return {"by": "cells", "n": len(items), "axes": _axes(items, weights), "ledger": bool(meta)}


def measure_manifest(manifest: dict, meta: dict | None = None) -> dict:
    """A night.trainset manifest -> per-axis effective numbers over its frames (each frame weighs 1; its labels from
    its work order's cell), or over its cells when it carries no frame."""
    meta = ledger_meta() if meta is None else meta
    frames = [e for e in manifest.get("files") or [] if e.get("kind") == "frame" and e.get("scenario")]
    if frames:
        items = [item(e["scenario"], e.get("order"), meta) for e in frames]
        return {"by": "frames", "n": len(items), "axes": _axes(items), "ledger": bool(meta)}
    return measure_cells(list(manifest.get("cells") or []), meta=meta)


def public(m: dict | None) -> dict | None:
    """Numbers only (no label): for night.json, models/checkpoints.json and events."""
    if not m or (m.get("error") and not m.get("axes")):
        return None
    out = {"by": m.get("by"), "n": m.get("n"),
           "effective": {a: v["effective"] for a, v in (m.get("axes") or {}).items()},
           "distinct": {a: v["distinct"] for a, v in (m.get("axes") or {}).items()}}
    v = m.get("visual") or {}
    if v:
        out["vendi"] = {k: v.get(k) for k in ("vendi_frames", "vendi_frames_raw", "vendi_clips", "frames", "clips",
                                              "encoder", "encoder_sha256") if v.get(k) is not None}
        out["vendi"]["measured"] = v.get("vendi_frames") is not None
    return out


def log_line(m: dict | None) -> str:
    """One line in plain words for the job's printout (shown to Jane; numbers and fixed words only)."""
    if not m:
        return "data variety: not measured\n"
    ax = m.get("axes") or {}
    parts = [f"{WORDS[a]} {ax[a]['effective']:.1f}" for a in ("task", "verb", "scene", "lighting", "condition",
                                                               "profile", "clip") if a in ax and ax[a]["distinct"]]
    unit = "pictures" if m.get("by") == "frames" else "work orders"
    s = f"data variety ({m.get('n')} {unit}; effective number = how many equally common groups): " + ", ".join(parts)
    v = m.get("visual") or {}
    if v.get("vendi_frames") is not None:
        s += (f"; picture variety (Vendi, fixed image model, {v.get('frames')} pictures from {v.get('clips')} work "
              f"orders): {v['vendi_frames']:.1f} (per work order {v.get('vendi_clips') or 0:.1f})")
    elif v.get("error"):
        s += "; picture variety: not measured"
    return s + "\n"


def jane_module() -> str:
    """night/diversity.py as Jane's `bin/diversity.py` (standalone, Veil-clean: night/tests/test_diversity.py)."""
    return (Path(__file__).with_name("diversity.py")).read_text()
