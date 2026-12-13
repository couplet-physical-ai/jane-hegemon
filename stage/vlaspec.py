"""stage.vlaspec: the hand skill's cell specs (lineage 4+, exam key `vla`, D59; docs/concepts/vla-skill.md).

    specs = apply(exam, specs)                          # stage/round.py exam_hooks (no skill)
    skill = skill_spec(run, cand_id, cand_dir, exam)    # a VLA candidate's trained skill, or None
    specs = apply(exam, specs, skill)                   # + the skill on every cell of that candidate
    job["vla_skill"] = job_skill(skill)                 # what the lane runner installs (stage/box.py install_skill)

No `vla` key in the exam: `apply` returns the specs untouched (the same list). With the key:
- `vla.record.train_cells`: every train-split spec gets `floor.vla_record` {hz, px, cams, source} and the hook
  floor.vla:make_hook (in place of stage.exam.HOOK, floor.escalation's or floor.liberrors'). Nothing else changes.
- with a skill: every spec (train and the rest: the day runs with the skill installed) gets `floor.vla` {ckpt,
  ckpt_sha256, encoder, encoder_sha256 (box paths ~/jh/vla/<sha8>/<file>), config (normalised), chunk (the exam's),
  work_order (first-time cells: the compiled, Veil-checked one; else None = the task text Jane gets), goal_text} and
  the same hook.
Stdlib only (the round driver).
"""
from __future__ import annotations

import json
from pathlib import Path

from vla import key as VK

VLA_HOOK = "floor.vla:make_hook"
# stage.exam.HOOK, stage.round.REPEAT_HOOK and LIBERR_HOOK: floor.vla is their subclass
SWAP = ("floor.hook:make_hook", "floor.escalation:make_hook", "floor.liberrors:make_hook")
SKILL_FILE = "vla.json"            # rounds/<cand_id>/vla.json, written by the round's training phase
INVALID_FILE = "vla-invalid.json"


def _box_home() -> str:
    from stage.exam import BOX_HOME  # noqa: PLC0415
    return BOX_HOME


def _hook(s: dict) -> dict:
    return {**s, "hooks": [VLA_HOOK if h in SWAP else h for h in s.get("hooks") or []]}


def _split(s: dict) -> str | None:
    return (s.get("floor") or {}).get("split") or (s.get("jh") or {}).get("split")


def box_path(sha256: str, local: str) -> str:
    return f"{_box_home()}/jh/vla/{sha256[:8]}/{Path(local).name}"


def apply(exam: dict, specs: list[dict], skill: dict | None = None) -> list[dict]:
    key = VK.exam_key(exam)
    if key is None:
        return specs
    rec = key["record"]
    record = {"hz": rec["hz"], "px": rec["px"], "cams": list(VK.CAMS), "source": "shifts"} if rec["train_cells"] else None
    if record is None and skill is None:
        return specs
    out = []
    for s in specs:
        if "floor" not in s:
            out.append(s)
            continue
        fl = dict(s["floor"])
        touched = False
        if record is not None and _split(s) == "train":
            fl["vla_record"] = dict(record)
            touched = True
        if skill is not None:
            fl["vla"] = {"ckpt": box_path(skill["ckpt_sha256"], skill["ckpt_local"]), "ckpt_sha256": skill["ckpt_sha256"],
                         "encoder": box_path(skill["encoder_sha256"], skill["encoder_local"]),
                         "encoder_sha256": skill["encoder_sha256"], "config": skill["config"],
                         "chunk": dict(key["chunk"]), "work_order": fl.get("work_order") if fl.get("ft_task") else None,
                         "goal_text": dict(VK.GOAL_TEXT)}
            touched = True
        out.append(_hook({**s, "floor": fl}) if touched else s)
    return out


def skill_spec(run: Path, cand_id: str, cand_dir: Path | None, exam: dict) -> dict | None:
    """rounds/<cand_id>/vla.json -> the skill dict apply() takes, or None (not a VLA candidate). Fails closed
    (ValueError): no exam key, an invalid candidate, missing files, a sha or config that does not match."""
    rd = Path(run) / "rounds" / cand_id
    if (rd / INVALID_FILE).exists():
        raise ValueError(f"{cand_id}: the hand skill's training failed ({INVALID_FILE}): the candidate is invalid")
    p = rd / SKILL_FILE
    if not p.exists():
        return None
    key = VK.exam_key(exam)
    if key is None:
        raise ValueError(f"{cand_id}: {SKILL_FILE} but this exam has no vla key")
    rec = json.loads(p.read_text())
    if rec.get("ok") is False:
        raise ValueError(f"{p}: the hand skill's training did not finish ok")
    if rec.get("fake"):   # a JH_FAKE round: no model, the skill never runs in fake rows
        return None
    for k in ("ckpt_sha256", "ckpt_local", "encoder_sha256", "encoder_local", "config"):
        if not rec.get(k):
            raise ValueError(f"{p}: missing {k}")
    for k in ("ckpt_sha256", "encoder_sha256"):
        if not VK._sha(rec[k]):
            raise ValueError(f"{p}: {k} is not a sha256")
    if rec["encoder_sha256"] != key["encoder"]["sha256"]:
        raise ValueError(f"{p}: encoder {rec['encoder_sha256'][:12]} is not the exam's {key['encoder']['sha256'][:12]}")
    for k in ("ckpt_local", "encoder_local"):
        if not Path(rec[k]).is_file():
            raise ValueError(f"{p}: {k} {rec[k]} is not a file")
    cfg = VK.check_config(rec["config"], key)
    if cand_dir is not None and (Path(cand_dir) / VK.CONFIG_FILE).is_file():
        mine = VK.check_config(json.loads((Path(cand_dir) / VK.CONFIG_FILE).read_text()), key)
        if VK.config_sha(mine) != VK.config_sha(cfg):
            raise ValueError(f"{cand_id}: {VK.CONFIG_FILE} differs from the config the skill was trained for")
    return {"ckpt_sha256": rec["ckpt_sha256"], "ckpt_local": str(rec["ckpt_local"]),
            "encoder_sha256": rec["encoder_sha256"], "encoder_local": str(rec["encoder_local"]), "config": cfg}


def job_skill(skill: dict) -> dict:
    """The job's `vla_skill`: the files the lane runner installs on every box (local path, sha256, box path)."""
    return {"files": [{"local": skill[f"{k}_local"], "sha256": skill[f"{k}_sha256"],
                       "box": box_path(skill[f"{k}_sha256"], skill[f"{k}_local"])} for k in ("ckpt", "encoder")]}
