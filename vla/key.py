"""The hand skill's exam key and candidate config (lineage 4+, exam `vla`, D59; docs/concepts/vla-skill.md).

    from vla import key as VK
    k = VK.exam_key(exam)              # the exam's `vla` block, normalised, or None (no key: nothing changes)
    cfg = VK.check_config(obj, k)      # a candidate's vla/config.json, normalised, or ValueError (with the bounds)

Frozen into the exam digest (pack/pack.ts frozenFiles) when the key is on. Stdlib only: the pack lint, the round
driver, the box hook and the training job all read the same schema.
"""
from __future__ import annotations

import copy
import hashlib
import json

# ------------------------------------------------------------------------------------------------ fixed by the design
ACTION_SPACE = "bench14"   # the simulator's own joint order (rig20.bench14): per arm finger_joint1 (m) FIRST, then
ACTION_DIM = 14            # joint1..joint6 (rad); left then right. What bench.act takes and what the state reads.
CAMS = ("top", "wrist_l", "wrist_r")
CONFIG_FILE = "vla/config.json"   # in Jane's harness (candidate dir root = jane/)
SKILL_NAME = "vla"                # the skill's id on the decide wire ({"skill": {"name": "vla", ...}})
JANE_NAME = "hand"                # what Jane sees (events, shift logs): "the hand skill"
GOALS = ("work_order", "regrasp", "reorient", "place")
GOAL_TEXT = {"work_order": "", "regrasp": "Grasp the item again, then", "reorient": "Turn the item upright, then",
             "place": "Place the item again, then"}   # prefixed to the work order (Veil-clean, verb first)
SCOPES = ("recovery", "attempt")
TRIGGERS = ("give_up", "repeat")
SOURCES = ("teacher", "shifts", "recovered", "archive", "corrections")

# ------------------------------------------------------------------------------------------------ the exam key
KEY_DEFAULTS = {
    "train": {"max_usd_per_candidate": 15.0, "max_gpu_min": 90, "box_class": "gpu", "min_gpu_gb": 16},
    "per_gen": 1,
    "chunk": {"horizon": 16, "execute": 5, "action_hz": 15},
    "decision_p95_ms": 50,
    "record": {"train_cells": False, "hz": 15, "px": 96},
}
KEY_BOUNDS = {
    "train.max_usd_per_candidate": (0.5, 50.0), "train.max_gpu_min": (5, 240), "train.min_gpu_gb": (4, 96),
    "per_gen": (0, 1), "chunk.horizon": (4, 64), "chunk.execute": (1, 64), "chunk.action_hz": (1, 30),
    "decision_p95_ms": (1, 1000), "record.hz": (1, 30), "record.px": (32, 256),
}
KEY_FIELDS = ("train", "per_gen", "chunk", "decision_p95_ms", "encoder", "record", "archive", "_doc")


def _num(v, lo, hi, where: str, integer: bool = False):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not lo <= v <= hi or (integer and v != int(v)):
        raise ValueError(f"{where} = {v!r}: want {'an integer' if integer else 'a number'} in [{lo}, {hi}]")
    return int(v) if integer else float(v)


def check_key(key) -> dict:
    """The exam's `vla` block -> its normalised form, or ValueError. `encoder` {name, sha256} is required (the frozen
    instrument asset); `archive` {manifest_sha256} is optional (no archive data without it)."""
    if not isinstance(key, dict):
        raise ValueError(f"vla: want an object, got {key!r}")
    bad = sorted(set(key) - set(KEY_FIELDS))
    if bad:
        raise ValueError(f"vla: unknown keys {bad}")
    out = copy.deepcopy(KEY_DEFAULTS)
    for k, v in key.items():
        if k == "_doc":
            continue
        if isinstance(out.get(k), dict):
            if not isinstance(v, dict):
                raise ValueError(f"vla.{k}: want an object")
            unknown = sorted(set(v) - set(out[k]))
            if unknown:
                raise ValueError(f"vla.{k}: unknown keys {unknown}")
            out[k].update(v)
        else:
            out[k] = v
    for path, (lo, hi) in KEY_BOUNDS.items():
        a, _, b = path.partition(".")
        integer = path not in ("train.max_usd_per_candidate",)
        if b:
            out[a][b] = _num(out[a][b], lo, hi, f"vla.{path}", integer)
        else:
            out[a] = _num(out[a], lo, hi, f"vla.{path}", integer)
    if out["chunk"]["execute"] > out["chunk"]["horizon"]:
        raise ValueError("vla.chunk.execute must be <= vla.chunk.horizon")
    if out["train"]["box_class"] != "gpu":
        raise ValueError('vla.train.box_class: only "gpu"')
    if not isinstance(out["record"]["train_cells"], bool):
        raise ValueError("vla.record.train_cells: want true or false")
    enc = key.get("encoder")
    if not isinstance(enc, dict) or not _sha(enc.get("sha256")) or not isinstance(enc.get("name"), str):
        raise ValueError('vla.encoder: want {"name": str, "sha256": <64 hex>} (the frozen encoder asset)')
    out["encoder"] = {"name": enc["name"], "sha256": enc["sha256"]}
    arc = key.get("archive")
    if arc is not None:
        if not isinstance(arc, dict) or not _sha(arc.get("manifest_sha256")) or set(arc) - {"manifest_sha256"}:
            raise ValueError('vla.archive: want {"manifest_sha256": <64 hex>}')
        out["archive"] = {"manifest_sha256": arc["manifest_sha256"]}
    return out


def _sha(s) -> bool:
    return isinstance(s, str) and len(s) == 64 and all(c in "0123456789abcdef" for c in s)


def exam_key(exam: dict) -> dict | None:
    """The exam's `vla` key, normalised; None when absent (lineages 1-3, lineage 4 without it)."""
    k = (exam or {}).get("vla")
    return check_key(k) if k else None


# ------------------------------------------------------------------------------------------------ the candidate config
CONFIG_DEFAULTS = {
    "scope": "recovery",
    "invoke": {"on": ["give_up"], "after_attempt": 2, "max_per_shift": 2, "goal": "work_order"},
    "max_s": 20,
    "data": {"sources": {"teacher": 1.0, "shifts": 1.0, "recovered": 2.0, "archive": 0.5, "corrections": 0.5},
             "tasks": "all", "rebalance": "scene", "max_share": 0.5},
    "model": {"cams": ["top", "wrist_l", "wrist_r"], "width": 256, "layers": 6, "expert_width": 128,
              "flow_steps": 10, "steps": 8000, "batch": 64, "lr": 0.0003, "ema": 0.999, "vision": "tune"},
}
CONFIG_BOUNDS = {
    "invoke.after_attempt": (1, 5, True), "invoke.max_per_shift": (1, 4, True), "max_s": (2, 60, False),
    "data.max_share": (0.05, 1.0, False),
    "model.width": (128, 384, True), "model.layers": (2, 8, True), "model.expert_width": (64, 256, True),
    "model.flow_steps": (2, 20, True), "model.steps": (200, 40000, True), "model.batch": (8, 256, True),
    "model.lr": (1e-5, 3e-3, False), "model.ema": (0.0, 0.9999, False),
}
SOURCE_WEIGHT = (0.0, 10.0)
CONFIG_FIELDS = ("scope", "invoke", "max_s", "data", "model")


def check_config(obj, key: dict | None) -> dict:
    """A candidate's vla/config.json (parsed) -> normalised, or ValueError naming the field and its bounds. With no
    exam key the file is refused (this lineage has no hand skill)."""
    if key is None:
        raise ValueError(f"{CONFIG_FILE}: this lineage has no hand skill (exam vla)")
    if not isinstance(obj, dict):
        raise ValueError(f"{CONFIG_FILE}: want an object")
    bad = sorted(set(obj) - set(CONFIG_FIELDS))
    if bad:
        raise ValueError(f"{CONFIG_FILE}: unknown keys {bad} (allowed: {list(CONFIG_FIELDS)})")
    out = copy.deepcopy(CONFIG_DEFAULTS)
    for k, v in obj.items():
        if isinstance(out[k], dict):
            if not isinstance(v, dict):
                raise ValueError(f"{CONFIG_FILE}: {k}: want an object")
            unknown = sorted(set(v) - set(out[k]))
            if unknown:
                raise ValueError(f"{CONFIG_FILE}: {k}: unknown keys {unknown} (allowed: {sorted(out[k])})")
            out[k].update(v)
        else:
            out[k] = v
    if out["scope"] not in SCOPES:
        raise ValueError(f"{CONFIG_FILE}: scope {out['scope']!r}: want one of {list(SCOPES)}")
    inv = out["invoke"]
    if not isinstance(inv["on"], list) or not inv["on"] or any(t not in TRIGGERS for t in inv["on"]):
        raise ValueError(f"{CONFIG_FILE}: invoke.on: want a non-empty list of {list(TRIGGERS)}")
    if inv["goal"] not in GOALS:
        raise ValueError(f"{CONFIG_FILE}: invoke.goal {inv['goal']!r}: want one of {list(GOALS)}")
    for path, (lo, hi, integer) in CONFIG_BOUNDS.items():
        a, _, b = path.partition(".")
        if b:
            out[a][b] = _num(out[a][b], lo, hi, f"{CONFIG_FILE}: {path}", integer)
        else:
            out[a] = _num(out[a], lo, hi, f"{CONFIG_FILE}: {path}", integer)
    src = out["data"]["sources"]
    if not isinstance(src, dict) or not src or set(src) - set(SOURCES):
        raise ValueError(f"{CONFIG_FILE}: data.sources: want weights for some of {list(SOURCES)}")
    for s, w in src.items():
        _num(w, *SOURCE_WEIGHT, f"{CONFIG_FILE}: data.sources.{s}")
    if not any(float(w) > 0 for w in src.values()):
        raise ValueError(f"{CONFIG_FILE}: data.sources: at least one weight > 0")
    if out["data"]["tasks"] not in ("all", "same"):
        raise ValueError(f"{CONFIG_FILE}: data.tasks: want \"all\" or \"same\"")
    if out["data"]["rebalance"] not in ("scene", "none"):
        raise ValueError(f"{CONFIG_FILE}: data.rebalance: want \"scene\" or \"none\"")
    cams = out["model"]["cams"]
    if not isinstance(cams, list) or not cams or len(set(cams)) != len(cams) or any(c not in CAMS for c in cams):
        raise ValueError(f"{CONFIG_FILE}: model.cams: want distinct names from {list(CAMS)}")
    if "top" not in cams:
        raise ValueError(f"{CONFIG_FILE}: model.cams: the top camera is required")
    if out["model"]["vision"] not in ("tune", "frozen"):
        raise ValueError(f"{CONFIG_FILE}: model.vision: want \"tune\" or \"frozen\"")
    return out


def config_sha(text: str) -> str:
    """The checkpoint cache key: the sha256 of the config's normalised JSON (whitespace and key order do not count)."""
    obj = json.loads(text) if isinstance(text, str) else text
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def instruction(work_order: str, goal: str) -> str:
    """The text the model is conditioned on: the work order as Jane gets it (verb included), with the sub-goal's verb
    phrase first for a sub-goal."""
    pre = GOAL_TEXT[goal]
    return f"{pre} {work_order}".strip() if pre else work_order


def _cli(argv=None) -> int:
    """`python3 -m vla.key check-config` with {"config": <text>, "key": <exam vla block or null>} on stdin: prints ok
    (exit 0) or the problem (exit 1). The pack's lint calls it, so the schema lives in one place."""
    import sys
    args = list(sys.argv[1:] if argv is None else argv)
    if args != ["check-config"]:
        print("usage: python3 -m vla.key check-config < {\"config\": text, \"key\": obj}", file=sys.stderr)
        return 2
    req = json.loads(sys.stdin.read() or "{}")
    try:
        key = check_key(req["key"]) if req.get("key") else None
        try:
            cfg = json.loads(req.get("config") or "")
        except ValueError as e:
            raise ValueError(f"{CONFIG_FILE}: invalid JSON ({e})") from e
        check_config(cfg, key)
    except ValueError as e:
        print(str(e))
        return 1
    print("ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(_cli())
