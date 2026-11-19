"""The multi-scene set's episode plan (devbox side): which episodes, on which seeds, with which hook.

    plan = make_plan(exam, lab)        # {"episodes": [spec, ...], "sources": {...}}  (after leak.sources() re-checks)

P4a: the lineage-4 exam's P4a scenarios `P4A_CONDITIONS` x profile reg, at the train-block offsets P4A_OFFSETS, under
the exam's lab dressing (veil.lab_dressing); the person conditions (v2:hand_*) bring the lab's own hand, the others get
ours on `P4A_HAND_EVERY`-th episode. Base episodes from the lab's own plan builder, as stage/exam.py builds them.

Dropped first-time tasks: every task leak.sources() admits (pool "dropped" now), every condition, profile reg, offsets
0..KIT_SEEDS-1 of the task's slots in the block 880000-889999 (data.multiscene.kit_seed); the person's hand on every
episode but one in KIT_NOHAND_EVERY (no-hand episodes keep the "no" answers honest across rooms).
"""
from __future__ import annotations

import copy
import json
from pathlib import Path

from . import P4A_OFFSETS, REPO, kit_seed, p4a_seed
from . import leak as L

P4A_CONDITIONS = ("nominal", "v2:hand_block_path", "v2:hand_steal_relocate", "v1:light_change", "v2:light_flicker",
                  "v1:distractors_near")
P4A_HAND_EVERY = 2          # our hand on every 2nd non-person P4a episode
KIT_SEEDS = 8               # per (task, condition)
KIT_NOHAND_EVERY = 4        # one episode in 4 without the hand
HOOK = "data.multiscene.rec:make_hook"
HAND = {"visits": 3, "first_s": (2.0, 7.0), "gap_s": (6.0, 14.0)}


def kit_track(t: dict) -> list[str]:
    """The props whose poses the hook records: the task's layout items (stage frame), plus the frames of its regions."""
    names = list((t.get("layout") or {}).get("items") or {})
    for c in (t.get("gt_cfg") or {}).get("checks") or []:
        f = (c.get("region") or {}).get("frame")
        if f and f not in names:
            names.append(f)
    return names


def _hero(t: dict):
    from .rec import hero_item  # noqa: PLC0415 - stdlib-only at import (numpy only inside functions)
    return hero_item(t)


def kit_episodes(tasks: dict, seeds_per: int = KIT_SEEDS) -> list[dict]:
    """tasks = {TID: task dir} (leak.sources()["kit"]) -> episode specs."""
    from tasks import kit as K  # noqa: PLC0415

    out = []
    for tid, td in sorted(tasks.items()):
        t = K.load(Path(td))
        item = _hero(t)
        for ci, cond in enumerate(t["conditions"]):
            for off in range(seeds_per):
                seed = kit_seed(tid, ci, "reg", off)
                s = K.base_episode(Path(td), cond, "reg", seed)
                hand = None if (off % KIT_NOHAND_EVERY) == KIT_NOHAND_EVERY - 1 else dict(HAND)
                s["hooks"] = [HOOK]
                s["video"] = False
                s["ms"] = {"kind": "kit", "scenario": f"{tid}/{cond}/reg", "hand": hand, "item": item,
                           "track": kit_track(t), "task_meta": {k: t[k] for k in ("routine_cfg", "gt_cfg") if k in t}}
                s["jh"] = {"scenario": f"{tid}/{cond}/reg", "seed": seed, "split": "train", "source": "multiscene"}
                out.append(s)
    return out


def p4a_episodes(exam: dict, lab: Path, python: str | None = None, conditions=P4A_CONDITIONS,
                 offsets=P4A_OFFSETS, plan=None) -> list[dict]:
    from stage import exam as EX  # noqa: PLC0415

    dress = (exam.get("veil") or {}).get("lab_dressing")
    if not dress:
        raise ValueError("the exam pins no veil.lab_dressing: no dressed P4a episodes")
    cells = []
    for cond in conditions:
        if cond not in exam["conditions"]:
            raise ValueError(f"P4a condition {cond} is not in the exam")
        for off in offsets:
            cells.append((cond, p4a_seed(exam, cond, "reg", off), off))
    for cond, seed, _ in cells:
        EX.check_seed(seed, "train")
    base = (plan or EX.plan_base)([s for _, s, _ in cells], Path(lab), python)
    fam = EX.v2_families(Path(lab)) if plan is None else {}
    out = []
    n_other = 0
    for cond, seed, off in cells:
        s = copy.deepcopy(base[seed])
        if cond == "nominal":
            s["chaos"] = None
        elif cond.startswith("v1:"):
            s["chaos"] = {"name": cond[3:], "params": None}
        else:
            s["chaos"] = {"name": cond, "params": None}
            if fam:
                s["family"] = EX.check_family(cond, fam)
        person = cond.startswith("v2:hand_")
        hand = None
        if not person:
            n_other += 1
            hand = dict(HAND) if n_other % P4A_HAND_EVERY == 0 else None
        s["video"] = False
        s["hooks"] = [*(s.get("hooks") or []), HOOK]
        s["lab_dressing"] = dress
        s["ms"] = {"kind": "p4a", "scenario": f"P4a/{cond}/reg", "hand": hand, "item": "densetone",
                   "track": ["densetone", "sample_dish"], "person": person}
        s["jh"] = {"scenario": f"P4a/{cond}/reg", "seed": seed, "split": "train", "source": "multiscene"}
        out.append(s)
    return out


def make_plan(exam: dict, lab: Path, python: str | None = None, tasks_root: Path | None = None,
              seeds_per: int = KIT_SEEDS, p4a_offsets=P4A_OFFSETS, only: list[str] | None = None) -> dict:
    src = L.sources(tasks_root)
    kit = {t: d for t, d in src["kit"].items() if not only or t in only}
    eps = kit_episodes(kit, seeds_per)
    if not only or "P4a" in only:
        eps = p4a_episodes(exam, lab, python, offsets=p4a_offsets) + eps
    L.check_plan(eps, exam, tasks_root)
    return {"episodes": eps, "sources": src}


def main(argv=None) -> int:
    import argparse

    ap = argparse.ArgumentParser(prog="python3 -m data.multiscene.plan")
    ap.add_argument("--exam", default=str(REPO / "pack" / "exams" / "lineage-4.json"))
    ap.add_argument("--lab", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--only", default="")
    ap.add_argument("--seeds-per", type=int, default=KIT_SEEDS)
    a = ap.parse_args(argv)
    exam = json.loads(Path(a.exam).read_text())
    p = make_plan(exam, Path(a.lab), seeds_per=a.seeds_per, only=[x for x in a.only.split(",") if x] or None)
    Path(a.out).write_text(json.dumps({"episodes": p["episodes"]}, indent=1))
    print(json.dumps({"episodes": len(p["episodes"]), "kit_tasks": sorted(p["sources"]["kit"]),
                      "refused": p["sources"]["refused"]}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
