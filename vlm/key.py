"""The look skill's exam key, candidate config and question enum (lineage 4+, exam `vlm`, D61; docs/concepts/vlm-skill.md).

    from vlm import key as K
    k = K.exam_key(exam)               # the exam's `vlm` block, normalised, or None (no key: nothing changes)
    cfg = K.check_config(obj, k)       # a candidate's vlm/config.json, normalised, or ValueError (with the bounds)
    K.QUESTIONS["monitor"]             # {"choices": [...], "text": ...}: the closed enum (jl-core LookQuestion)
    K.prompt(q, ctx)                   # the text the model sees (training and serving build it here, nowhere else)

Frozen into the exam digest (pack/pack.ts frozenFiles) when the key is on. Stdlib only: the pack lint, the round
driver, the box hook, the SageMaker job and the training script all read the same schema.
"""
from __future__ import annotations

import copy
import hashlib
import json
import re

# ------------------------------------------------------------------------------------------------ fixed by the design
CONFIG_FILE = "vlm/config.json"   # in Jane's harness (candidate dir root = jane/)
SKILL_NAME = "vlm"                # the skill's id in the driver (rounds/<id>/vlm.json, models/<run>/vlm/...)
JANE_NAME = "look"                # what Jane sees: "the look skill"
CAMS = ("top", "wrist_l", "wrist_r")
LETTERS = "ABCDEFGH"              # choices are shown as lettered options; the model answers one letter (one token)

# The question enum. `choices` are the typed answers (the supervisor's own action words, or plain words); `text` is
# the question (written from the Jev question texts, Veil-clean); `ctx` the context fields the prompt carries.
QUESTIONS: dict[str, dict] = {
    "monitor": {"choices": ["CONTINUE", "PAUSE", "ABORT_STAGE"], "ctx": ("task", "stage"),
                "text": "What should the robot do right now? CONTINUE: nothing unexpected. PAUSE: a person's hand or "
                        "arm is near the gripper or in its path. ABORT_STAGE: what it carries fell or was knocked out, "
                        "or what it reaches for was moved."},
    "hand": {"choices": ["yes", "no"], "ctx": ("task", "stage"),
             "text": "Is a person's hand or arm (skin or glove, not the robot's grey arms) visible inside the bench "
                     "work area in the top camera?"},
    "next": {"choices": ["RETRY_STAGE", "REGRASP", "REPLAN_TO_OBSERVED", "WAIT_CLEAR", "GIVE_UP"],
             "ctx": ("task", "stage", "failure"),
             "text": "The robot's program just stopped without success. What next? RETRY_STAGE: things are where "
                     "expected, repeat. REGRASP: the item slipped or dropped but is reachable. REPLAN_TO_OBSERVED: the "
                     "item or the target was moved. WAIT_CLEAR: a person's hand is in the work area. GIVE_UP: retrying "
                     "cannot help."},
    "go_on": {"choices": ["GO_ON", "STOP"], "ctx": ("task", "stage", "check"),
              "text": "The robot's own check is unsure about its last motion. Is it safe to go on with the next step?"},
    "where": {"choices": ["gripper", "source", "target", "bench", "unseen"], "ctx": ("task", "stage"),
              "text": "Where is the item the robot works on? gripper: held up by the robot. source: in its starting "
                      "container. target: at its destination. bench: loose on the bench. unseen: not visible."},
    "placed": {"choices": ["yes", "no"], "ctx": ("task", "stage"),
               "text": "Is the item resting at its destination?"},
    "upright": {"choices": ["yes", "no"], "ctx": ("task", "stage"),
                "text": "Is the item standing upright?"},
    "obstacle": {"choices": ["yes", "no"], "ctx": ("task", "stage"),
                 "text": "Is something other than the item and the robot blocking the robot's path?"},
    "label": {"choices": [], "ctx": ("task",), "text": "What does the label on the item say?"},
}
SETTLE_KINDS = ("monitor", "hand", "decide", "accept")   # crystal's question kinds the hook may put the skill in front of
KIND_QUESTION = {"monitor": "monitor", "hand": "hand", "decide": "next", "accept": "go_on"}
SOURCES = ("jev", "jane", "gt", "teacher", "multiscene")   # teacher: the offline relabel (vlm/label.py), kept where it
# agrees with gt; multiscene: ground truth of the multi-scene train-only set (data/multiscene, D68), only with the exam
# key's data.multiscene_set
BACKENDS = ("sagemaker-job", "sagemaker-serverless")

# ------------------------------------------------------------------------------------------------ the exam key
KEY_DEFAULTS = {
    "train": {"backend": "sagemaker-job", "instance": "ml.g6.xlarge", "spot": False, "max_usd_per_candidate": 6.0,
              "max_minutes": 60, "region": "us-east-1"},
    "per_gen": 1,
    "serve": {"where": "lane-gpu", "decision_p95_ms": 50, "inline": ["monitor", "hand", "next", "go_on"],
              "background": ["where", "placed"], "background_every": 3},
    "data": {"holdback_mod": 7, "min_examples": 200, "holdback_per_question": 600, "multiscene_set": ""},
}
KEY_BOUNDS = {
    "train.max_usd_per_candidate": (0.5, 60.0, False), "train.max_minutes": (10, 240, True), "per_gen": (0, 1, True),
    "serve.decision_p95_ms": (1, 1000, True), "serve.background_every": (1, 100, True), "data.holdback_mod": (3, 50, True), "data.min_examples": (10, 100000, True),
    "data.holdback_per_question": (20, 100000, True),
}
KEY_FIELDS = ("train", "per_gen", "serve", "base", "data", "_doc")
_INSTANCE = re.compile(r"^ml\.[a-z0-9]+\.[0-9]*x?large$")


def _num(v, lo, hi, where: str, integer: bool = False):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not lo <= v <= hi or (integer and v != int(v)):
        raise ValueError(f"{where} = {v!r}: want {'an integer' if integer else 'a number'} in [{lo}, {hi}]")
    return int(v) if integer else float(v)


def _sha(s, n: int = 64) -> bool:
    return isinstance(s, str) and len(s) == n and all(c in "0123456789abcdef" for c in s)


def _merge(out: dict, src: dict, where: str) -> dict:
    for k, v in src.items():
        if k == "_doc":
            continue
        if isinstance(out.get(k), dict):
            if not isinstance(v, dict):
                raise ValueError(f"{where}.{k}: want an object")
            unknown = sorted(set(v) - set(out[k]))
            if unknown:
                raise ValueError(f"{where}.{k}: unknown keys {unknown} (allowed: {sorted(out[k])})")
            out[k].update(v)
        else:
            out[k] = v
    return out


def check_key(key) -> dict:
    """The exam's `vlm` block -> its normalised form, or ValueError. `base` {name, hf, revision (40 hex), sha256} is
    required (the pinned base model: an instrument asset)."""
    if not isinstance(key, dict):
        raise ValueError(f"vlm: want an object, got {key!r}")
    bad = sorted(set(key) - set(KEY_FIELDS))
    if bad:
        raise ValueError(f"vlm: unknown keys {bad}")
    out = _merge(copy.deepcopy(KEY_DEFAULTS), {k: v for k, v in key.items() if k != "base"}, "vlm")
    for path, (lo, hi, integer) in KEY_BOUNDS.items():
        a, _, b = path.partition(".")
        if b:
            out[a][b] = _num(out[a][b], lo, hi, f"vlm.{path}", integer)
        else:
            out[a] = _num(out[a], lo, hi, f"vlm.{path}", integer)
    t = out["train"]
    if t["backend"] not in BACKENDS:
        raise ValueError(f"vlm.train.backend {t['backend']!r}: want one of {list(BACKENDS)}")
    if not isinstance(t["instance"], str) or not _INSTANCE.match(t["instance"]):
        raise ValueError(f"vlm.train.instance {t['instance']!r}: want a SageMaker instance type (ml.<family>.<size>)")
    if not isinstance(t["spot"], bool):
        raise ValueError("vlm.train.spot: want true or false")
    if t["region"] != "us-east-1":
        raise ValueError("vlm.train.region: only us-east-1 (the archive bucket's region)")
    s = out["serve"]
    if s["where"] not in ("lane-gpu",):
        raise ValueError('vlm.serve.where: only "lane-gpu" (in the episode process on the lane box\'s GPU)')
    for f in ("inline", "background"):
        v = s[f]
        if not isinstance(v, list) or len(set(v)) != len(v) or any(q not in QUESTIONS for q in v):
            raise ValueError(f"vlm.serve.{f}: want distinct names from {list(QUESTIONS)}")
    if "label" in s["inline"]:
        raise ValueError("vlm.serve.inline: label is never inline (a generation, background only)")
    ms = out["data"]["multiscene_set"]
    if ms != "" and not _sha(ms):
        raise ValueError('vlm.data.multiscene_set: want "" or the set\'s manifest sha256 (64 hex; data/multiscene)')
    if set(s["inline"]) & set(s["background"]):
        raise ValueError("vlm.serve: a question is inline or background, not both")
    b = key.get("base")
    if (not isinstance(b, dict) or set(b) - {"name", "hf", "revision", "sha256"} or not isinstance(b.get("name"), str)
            or not isinstance(b.get("hf"), str) or not _sha(b.get("revision"), 40) or not _sha(b.get("sha256"))):
        raise ValueError('vlm.base: want {"name": str, "hf": "<org/model>", "revision": <40 hex>, "sha256": <64 hex>}')
    out["base"] = {k: b[k] for k in ("name", "hf", "revision", "sha256")}
    return out


def exam_key(exam: dict) -> dict | None:
    """The exam's `vlm` key, normalised; None when absent (lineages 1-3, lineage 4 without it)."""
    k = (exam or {}).get("vlm")
    return check_key(k) if k else None


# ------------------------------------------------------------------------------------------------ the candidate config
CONFIG_DEFAULTS = {
    "settle": {"kinds": ["monitor", "hand", "decide", "accept"], "min_p": 0.85, "l2_off": "replace_unsure"},
    "data": {"sources": {"jev": 1.0, "jane": 1.0, "gt": 0.5, "teacher": 1.0}, "questions": "all", "rebalance": "condition",
             "max_share": 0.4, "max_per_cell": 40, "max_per_question": 3000, "max_scene_share": 0.5},
    "model": {"lora_r": 16, "lora_alpha": 32, "lora_dropout": 0.05, "targets": "attn_mlp", "epochs": 2, "lr": 0.0002,
              "batch": 16, "image_px": 256, "cams": ["top", "wrist_l", "wrist_r"], "tune_connector": False},
}
CONFIG_BOUNDS = {
    "settle.min_p": (0.5, 0.999, False), "data.max_share": (0.05, 1.0, False), "data.max_per_cell": (1, 1000, True),
    "data.max_scene_share": (0.05, 0.5, False),     # D60 cap: no room above half the training rows (D68)
    "data.max_per_question": (10, 100000, True),
    "model.lora_r": (2, 128, True), "model.lora_alpha": (1, 256, True), "model.lora_dropout": (0.0, 0.5, False),
    "model.epochs": (1, 10, True), "model.lr": (1e-6, 1e-3, False), "model.batch": (1, 128, True),
    "model.image_px": (128, 1024, True),
}
SOURCE_WEIGHT = (0.0, 10.0)
CONFIG_FIELDS = ("settle", "data", "model")
TRAINED = tuple(q for q in QUESTIONS if q not in ("obstacle", "label"))   # questions with labels in v1


def check_config(obj, key: dict | None) -> dict:
    """A candidate's vlm/config.json (parsed) -> normalised, or ValueError naming the field and its bounds. With no
    exam key the file is refused (this lineage has no look skill)."""
    if key is None:
        raise ValueError(f"{CONFIG_FILE}: this lineage has no look skill (exam vlm)")
    if not isinstance(obj, dict):
        raise ValueError(f"{CONFIG_FILE}: want an object")
    bad = sorted(set(obj) - set(CONFIG_FIELDS))
    if bad:
        raise ValueError(f"{CONFIG_FILE}: unknown keys {bad} (allowed: {list(CONFIG_FIELDS)})")
    out = _merge(copy.deepcopy(CONFIG_DEFAULTS), obj, CONFIG_FILE)
    for path, (lo, hi, integer) in CONFIG_BOUNDS.items():
        a, _, b = path.partition(".")
        out[a][b] = _num(out[a][b], lo, hi, f"{CONFIG_FILE}: {path}", integer)
    j = out["settle"]
    if not isinstance(j["kinds"], list) or len(set(j["kinds"])) != len(j["kinds"]) or any(k not in SETTLE_KINDS for k in j["kinds"]):
        raise ValueError(f"{CONFIG_FILE}: settle.kinds: want distinct names from {list(SETTLE_KINDS)} (may be empty)")
    if j["l2_off"] not in ("replace_unsure", "off"):
        raise ValueError(f'{CONFIG_FILE}: settle.l2_off: want "replace_unsure" or "off"')
    d = out["data"]
    src = d["sources"]
    if not isinstance(src, dict) or not src or set(src) - set(SOURCES):
        raise ValueError(f"{CONFIG_FILE}: data.sources: want weights for some of {list(SOURCES)}")
    for s, w in src.items():
        _num(w, *SOURCE_WEIGHT, f"{CONFIG_FILE}: data.sources.{s}")
    if not any(float(w) > 0 for w in src.values()):
        raise ValueError(f"{CONFIG_FILE}: data.sources: at least one weight > 0")
    if float(src.get("multiscene", 0) or 0) > 0 and key and not (key.get("data") or {}).get("multiscene_set"):
        raise ValueError(f"{CONFIG_FILE}: data.sources.multiscene: this lineage offers no multi-scene set "
                         "(exam vlm.data.multiscene_set)")
    qs = d["questions"]
    if qs != "all" and (not isinstance(qs, list) or not qs or any(q not in TRAINED for q in qs)):
        raise ValueError(f'{CONFIG_FILE}: data.questions: want "all" or a list of {list(TRAINED)}')
    if d["rebalance"] not in ("condition", "task", "none"):
        raise ValueError(f'{CONFIG_FILE}: data.rebalance: want "condition", "task" or "none"')
    m = out["model"]
    if m["targets"] not in ("attn", "attn_mlp"):
        raise ValueError(f'{CONFIG_FILE}: model.targets: want "attn" or "attn_mlp"')
    cams = m["cams"]
    if not isinstance(cams, list) or not cams or len(set(cams)) != len(cams) or any(c not in CAMS for c in cams):
        raise ValueError(f"{CONFIG_FILE}: model.cams: want distinct names from {list(CAMS)}")
    if "top" not in cams:
        raise ValueError(f"{CONFIG_FILE}: model.cams: the top camera is required")
    if not isinstance(m["tune_connector"], bool):
        raise ValueError(f"{CONFIG_FILE}: model.tune_connector: want true or false")
    return out


def config_sha(text, base_sha256: str = "") -> str:
    """The adapter cache key: the sha256 of the config's normalised JSON (whitespace and key order do not count) and
    the base's sha256 (a new base never reuses an adapter)."""
    obj = json.loads(text) if isinstance(text, str) else text
    blob = json.dumps(obj, sort_keys=True, separators=(",", ":")) + "\0" + base_sha256
    return hashlib.sha256(blob.encode()).hexdigest()


def questions_of(cfg: dict) -> list[str]:
    qs = cfg["data"]["questions"]
    return list(TRAINED) if qs == "all" else list(qs)


# ------------------------------------------------------------------------------------------------ the prompt
def options(q: str) -> list[tuple[str, str]]:
    """[(letter, choice)] for a choice question."""
    return [(LETTERS[i], c) for i, c in enumerate(QUESTIONS[q]["choices"])]


def prompt(q: str, ctx: dict | None = None, cams=CAMS) -> str:
    """The question text after the images: context lines (only the question's own ctx fields, each one line, at most
    240 characters), the question, the lettered choices and the instruction to answer with one letter. Identical in
    training (vlm/data.py examples) and serving (floor/vlmnet.py)."""
    spec = QUESTIONS[q]
    ctx = ctx or {}
    names = {"top": "the fixed camera over the bench", "wrist_l": "the left gripper camera",
             "wrist_r": "the right gripper camera"}
    lines = ["Images, in order: " + "; ".join(names[c] for c in cams) + "."]
    words = {"task": "Work order", "stage": "Robot's current step", "failure": "Why the program stopped",
             "check": "The robot's own check"}
    for f in spec["ctx"]:
        v = " ".join(str(ctx.get(f) or "").split())[:240]
        if v:
            lines.append(f"{words[f]}: {v}")
    lines.append(spec["text"])
    if spec["choices"]:
        lines += [f"{a}) {c}" for a, c in options(q)]
        lines.append("Answer with one letter.")
    return "\n".join(lines)


def _cli(argv=None) -> int:
    """`python3 -m vla.key check-config`-style: `python3 -m vlm.key check-config` with {"config": <text>, "key": <exam
    vlm block or null>} on stdin: prints ok (exit 0) or the problem (exit 1). The pack's lint calls it."""
    import sys
    args = list(sys.argv[1:] if argv is None else argv)
    if args != ["check-config"]:
        print("usage: python3 -m vlm.key check-config < {\"config\": text, \"key\": obj}", file=sys.stderr)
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
