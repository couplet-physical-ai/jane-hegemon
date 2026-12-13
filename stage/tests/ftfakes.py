"""Synthetic first-time tasks for tests only (tasks/fake-* shape, written into a temp dir; never real tasks).

make_tasks(root, n) writes n packages T9xx/ (task.json with neutral work text, a scene stub, routine/gt stubs) and
returns (tasks dict for the exam block, words). fake_base_episode is a stand-in for tasks.kit.base_episode."""
from __future__ import annotations

import json
from pathlib import Path

WORDS = [("teapot", "saucer"), ("lantern", "hook"), ("marble", "funnel"), ("spindle", "bobbin"), ("pebble", "basin"),
         ("ribbon", "spool"), ("thimble", "cushion"), ("whistle", "lanyard")]


def make_tasks(root: Path, n: int = 6, first: int = 901) -> dict:
    tasks = {}
    for i in range(n):
        tid = f"T{first + i}"
        a, b = WORDS[i % len(WORDS)]
        conds = ["nominal", f"v:{a}_slips"]
        d = root / tid
        d.mkdir(parents=True, exist_ok=True)
        tj = {"id": tid, "title": f"Move the {a} onto the {b}", "setting": "workshop", "lighting": "even",
              "objects": [a, b], "goal": f"the {a} rests on the {b}",
              "challenges": [{"condition": conds[1], "what": f"the {a} slips"}], "conditions": conds,
              "profiles": ["reg", "hard"], "backend": {c: "isaac" for c in conds}, "orb": "scene.orb",
              "routine": "routine:run", "gt": "gt:judge", "horizon_s": 60, "episode_timeout_s": 600,
              "work_order": f"Please place the {a} on the {b} at the second bench.",
              "validation": {"learnability": {"pass": True}}}
        (d / "task.json").write_text(json.dumps(tj, indent=1))
        (d / "scene.orb").write_text(f"scene {a}\n")
        (d / "routine.py").write_text("def run(*a, **k):\n    return None\n")
        (d / "gt.py").write_text("def judge(*a, **k):\n    return {'success': True}\n")
        tasks[tid] = {"conditions": conds, "profiles": ["reg", "hard"], "backend": {c: "isaac" for c in conds}}
    return tasks


def fake_base_episode(task_dir: Path, condition: str, profile: str, seed: int) -> dict:
    tj = json.loads((Path(task_dir) / "task.json").read_text())
    if condition not in tj["conditions"]:
        raise ValueError(condition)
    return {"task": tj["id"], "seed": int(seed), "policy": "scripted", "routine": tj["routine"], "gt": tj["gt"],
            "horizon_s": tj["horizon_s"], "timeout_s": tj["episode_timeout_s"], "condition": condition,
            "scene_sha256": "0" * 64}


def ft_block(tasks: dict, **extra) -> dict:
    return {"tasks": tasks, "dev_on_reps": [0], "draw": {"heldout_frac": 0.4, "min_heldout": 2, "min_tasks": 4},
            "power": {"sd": 0.215, "se_k": 0.0123, "budget_frac": 0.4, "max_reps": 10, "min_reps": 2, "z_ni": 2.56},
            **extra}
