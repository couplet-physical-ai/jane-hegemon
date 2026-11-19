"""stage.vlmspec: the look skill's cell specs (lineage 4+, exam key `vlm`, D61; docs/concepts/vlm-skill.md).

    look = skill_spec(run, cand_id, cand_dir, exam)     # a VLM candidate's trained skill, or None
    specs = apply(exam, specs, look)                    # stage/round.py exam_hooks, after stage.vlaspec.apply
    job["vlm_skill"] = job_look(look)                   # what the lane runner installs (stage/box.py install_skill)

No `vlm` key in the exam, or no look skill: `apply` returns the specs untouched (the same list). With both, every
spec (the day runs with the skill installed, and so do rehearsals, dev, guard, re-scores and the final) gets
`floor.vlm` {base (the extracted base dir on the box), base_sha256, adapter, adapter_sha256, config (normalised),
serve (the exam's), enabled (the questions the tuned model won on held-back train shifts), server (D76: the box's look
server for this base, floor/lookserve.py; the lane starts it, stage/lanes.py look_targets)} and the hook
floor.vlm:make_hook (in place of stage.exam.HOOK, floor.escalation's, floor.liberrors' or floor.vla's: floor.vlm is
their subclass). Box paths: ~/jh/vlm/<sha8>/<file>; both files are tarballs (the base snapshot; the stored adapter, a deterministic tar
of adapter/, named by its sha256 without a suffix: vlm/sm/finalize.py) and are unpacked next to themselves, into
<sha8>/x/. Stdlib only.
"""
from __future__ import annotations

import json
from pathlib import Path

from vlm import key as K

VLM_HOOK = "floor.vlm:make_hook"
SWAP = ("floor.hook:make_hook", "floor.escalation:make_hook", "floor.liberrors:make_hook", "floor.vla:make_hook")
SKILL_FILE = "vlm.json"            # rounds/<cand_id>/vlm.json, written by the round's skill phase (vlm/job.py)
INVALID_FILE = "vlm-invalid.json"


def _box_home() -> str:
    from stage.exam import BOX_HOME  # noqa: PLC0415
    return BOX_HOME


def box_path(sha256: str, local: str) -> str:
    return f"{_box_home()}/jh/vlm/{sha256[:8]}/{Path(local).name}"


def box_extracted(sha256: str) -> str:
    """Where a tarball installed at box_path(sha256, ...) is extracted (stage/box.py install_skill, `extract`)."""
    return f"{_box_home()}/jh/vlm/{sha256[:8]}/x"




def apply(exam: dict, specs: list[dict], look: dict | None = None) -> list[dict]:
    key = K.exam_key(exam)
    if key is None or look is None:
        return specs
    block = {"base": box_extracted(look["base_sha256"]), "base_sha256": look["base_sha256"],
             "adapter": box_extracted(look["adapter_sha256"]), "adapter_sha256": look["adapter_sha256"],
             "config": look["config"], "serve": dict(key["serve"]), "enabled": list(look.get("enabled") or []),
             # D76: every episode asks the box's one look server (one model copy for the box's lanes), never its own
             "server": {"base_sha256": look["base_sha256"]}}
    out = []
    for s in specs:
        if "floor" not in s:
            out.append(s)
            continue
        out.append({**s, "floor": {**s["floor"], "vlm": json.loads(json.dumps(block))},
                    "hooks": [VLM_HOOK if h in SWAP else h for h in s.get("hooks") or []]})
    return out


def skill_spec(run: Path, cand_id: str, cand_dir: Path | None, exam: dict) -> dict | None:
    """rounds/<cand_id>/vlm.json -> the look dict apply() takes, or None (not a VLM candidate, or a fake round). Fails
    closed (ValueError): no exam key, an invalid candidate, missing files, a sha or config that does not match."""
    rd = Path(run) / "rounds" / cand_id
    if (rd / INVALID_FILE).exists():
        raise ValueError(f"{cand_id}: the look skill's training failed ({INVALID_FILE}): the candidate is invalid")
    p = rd / SKILL_FILE
    if not p.exists():
        return None
    key = K.exam_key(exam)
    if key is None:
        raise ValueError(f"{cand_id}: {SKILL_FILE} but this exam has no vlm key")
    rec = json.loads(p.read_text())
    if rec.get("ok") is False:
        raise ValueError(f"{p}: the look skill's training did not finish ok")
    if rec.get("fake"):
        return None
    for k in ("ckpt_sha256", "ckpt_local", "base_sha256", "base_local"):
        if not rec.get(k):
            raise ValueError(f"{p}: missing {k}")
    if not isinstance(rec.get("config"), dict):
        raise ValueError(f"{p}: missing config")
    for k in ("ckpt_sha256", "base_sha256"):
        if not K._sha(rec[k]):
            raise ValueError(f"{p}: {k} is not a sha256")
    if rec["base_sha256"] != key["base"]["sha256"]:
        raise ValueError(f"{p}: base {rec['base_sha256'][:12]} is not the exam's {key['base']['sha256'][:12]}")
    for k in ("ckpt_local", "base_local"):
        if not Path(rec[k]).is_file():
            raise ValueError(f"{p}: {k} {rec[k]} is not a file")
    cfg = K.check_config(rec["config"], key)
    if cand_dir is not None and (Path(cand_dir) / K.CONFIG_FILE).is_file():
        from vlm import night as VN   # D67: the `night` block is not part of the trained config
        mine = K.check_config(VN.split_config(json.loads((Path(cand_dir) / K.CONFIG_FILE).read_text()))[0], key)
        if K.config_sha(mine) != K.config_sha(cfg):
            raise ValueError(f"{cand_id}: {K.CONFIG_FILE} differs from the config the skill was trained for")
    enabled = [q for q in (rec.get("enabled") or []) if q in K.QUESTIONS]
    return {"adapter_sha256": rec["ckpt_sha256"], "adapter_local": str(rec["ckpt_local"]),
            "base_sha256": rec["base_sha256"], "base_local": str(rec["base_local"]), "config": cfg, "enabled": enabled}


def job_look(look: dict) -> dict:
    """The job's `vlm_skill`: the files the lane runner installs on every box (local path, sha256, box path; both are
    tarballs, unpacked on the box)."""
    return {"files": [{"local": look[f"{k}_local"], "sha256": look[f"{k}_sha256"],
                       "box": box_path(look[f"{k}_sha256"], look[f"{k}_local"]), "extract": True}
                      for k in ("base", "adapter")]}
