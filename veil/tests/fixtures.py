"""Synthetic shift dirs shaped like learning.eval episode dirs pulled by the lane runner, with every known leak planted."""
from __future__ import annotations

import json
from pathlib import Path

# a tiny JPEG skeleton: SOI, APP0 (JFIF), APP1 (EXIF carrying a leak), COM (a leak), DQT stub, SOS + data, EOI
def _seg(marker: int, payload: bytes) -> bytes:
    return bytes([0xFF, marker]) + (len(payload) + 2).to_bytes(2, "big") + payload


JPEG = (b"\xff\xd8" + _seg(0xE0, b"JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00")
        + _seg(0xE1, b"Exif\x00\x00seed 940100 sim\x00") + _seg(0xFE, b"isaac render\x00") + _seg(0xDB, b"\x00\x00")
        + b"\xff\xda\x00\x02" + b"\x12\x34\x56\x78" + b"\xff\xd9")

LOG = """2026-11-16 21:45:05,956 lab_autonomy.collision environment_from_usd: 1425 colliders
2026-11-16 21:45:05,997 lab_autonomy.transfer environment + planners ready in 1.7 s
2026-11-16 21:45:28,382 lab_autonomy.transfer [t=1.05] grip_check {'ok': True}
2026-11-16 21:45:32,052 lab_autonomy.transfer [t=4.39] pick_failed {'reason': 'no straight-line path (descend to hover)'}
2026-11-16 21:45:33,000 vla.jev withheld branch would fire: T1.retry_after_pick_fail (x)
2026-11-16 21:45:34,000 learning.eval.episode EPISODE P4a scripted seed 940100 camera_dropout: success=True
2026-11-16 21:45:35,000 novel.r1 r1 search failed: ValueError('x')
2026-11-16 21:45:36,000 lab_autonomy.transfer [t=9.5] note {'caption': 'heating: thermal model x60 (1 s = 1.0 min)'}
2026-11-16 21:45:37,000 lab_autonomy.transfer [t=9.6] note {'where': 'sim_t 4.2 in the simulator'}
"""


def make_shift(root: Path, scenario: str, seed: int, *, success=True, strict=True, valid=True, rep=0,
               split="train", calls: list | None = None, floor_block=True, floor_wo: str | None = None) -> Path:
    d = root / f"{scenario.replace('/', '_')}_{seed}"
    (d / "crystal_frames").mkdir(parents=True, exist_ok=True)
    task, cond, profile = (scenario.split("/") + ["reg"])[:3]
    result = {
        "task": task, "policy": "scripted", "suite": "train:chaos_v2", "family": "hand", "condition": cond,
        "seed": seed, "valid": valid, "success": success, "success_referee": success,
        "success_referee_strict": strict, "success_strict": strict, "failure_mode_referee": "dropped",
        "robot_reason": "", "success_robot": success, "sim_s": 34.3, "policy_end_s": 33.8,
        "stage": f"learning/eval/_gen/run/{cond}/ep_T1_s{seed}.usda",
        "hook_results": {"crystal": {
            "library": "r1", "l2": "on", "questions": {"monitor:l1": 2, "decide:l1": 1, "monitor:l2": 1},
            "withheld_fired": [{"id": "T1.retry_after_pick_fail", "reason": "x"}],
            "attempts": [
                {"n": 1, "t0": 1.0, "t1": 4.4, "success": False,
                 "reason": "withheld:T1.retry_after_pick_fail: no straight-line path (descend to hover)",
                 "withheld_fired": [{"id": "T1.retry_after_pick_fail"}],
                 "jev_next": {"action": "RETRY_STAGE", "reflex": "r1:approach:precheck", "src": "l1"},
                 "reflex_run": {"variant": "precheck", "allowed_deg": [15.0]}},
                {"n": 2, "t0": 7.7, "t1": 34.8, "success": success, "reason": "" if success else "placement not verified"},
            ]}},
    }
    if floor_wo:
        result["hook_results"]["floor"] = {"work_order": floor_wo, "profile": profile, "realtime_calls": 1}
        result["hook_results"]["crystal"]["attempts"][0]["jev_next"]["src"] = "l2j"
    spec = {"task": task, "seed": seed, "params": {"prompt": "Pick up the white ball from the dish, then place the ball "
                                                              "in the alumina boat", "split": "dev", "seed": seed}}
    if floor_block:
        spec["floor"] = {"scenario": scenario, "profile": profile, "cell_seed": seed, "split": split, "phase": "day",
                         "rep": rep}
    (d / "result.json").write_text(json.dumps(result))
    (d / "spec.json").write_text(json.dumps(spec))
    rows = calls if calls is not None else [
        {"kind": "monitor", "src": "l1", "t_obs": 1.05, "ok": True, "stage": "inspect densetone: wrist camera",
         "sensors": {"left_gripper_opening_mm": 88.0}, "choice": "CONTINUE", "probs": {"CONTINUE": 0.99},
         "hand": 0.01, "log": ["crystal_frames/00001_m1_top.jpg"], "usage": {"input_tokens": 3}},
        {"kind": "decide", "src": "l1", "t_apply": 4.39, "ok": True,
         "failure": "withheld:T1.retry_after_pick_fail: no straight-line path (descend to hover)",
         "choice": "RETRY_STAGE", "reflex": "r1:approach:precheck", "log": ["crystal_frames/00002_d1_top.jpg"],
         "stage": "grasp: approach", "withheld": ["T1.retry_after_pick_fail"], "sim_t": 4.39, "seed": seed},
        {"kind": "monitor", "src": "l2", "t_obs": 8.55, "ok": True, "stage": "heating: thermal model x60 (1 s = 1.0 min)",
         "choice": "PAUSE", "probs": {"CONTINUE": 0.4, "PAUSE": 0.6}, "hand": 0.7, "hand_box": None,
         "log": ["crystal_frames/00003_m2_top.jpg"], "dir": f"/data/robo-novel/runs/x/{cond}/s{seed}"},
        {"kind": "accept", "src": "l1", "id": "T1.recentre_iterate", "go_on": True, "p_go_on": 0.85,
         "check": "ball still 1.0 mm off the aim", "log": []},
    ] + ([{"kind": "decide", "src": "l2j", "t_apply": 20.0, "ok": True, "choice": "REGRASP", "why": "the ball sits in "
           "the dish", "prompt": "a long veiled prompt", "usd": 0.02, "usage": {"input": 9}, "failure": "grasp missed"}]
         if floor_wo else [])
    (d / "jev_calls.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    for name in ("00001_m1_top.jpg", "00002_d1_top.jpg", "00003_m2_top.jpg"):
        (d / "crystal_frames" / name).write_bytes(JPEG)
    (d / "episode.log").write_text(LOG)
    (d / "trace.json").write_text(json.dumps({"seed": seed, "sim": True}))
    return d


def make_day(root: Path, n: int = 4, seeds=(940100, 940101)) -> list[Path]:
    conds = ["nominal", "v2:stall_long", "v1:nudge_ball", "v2:hand_block_path"]
    out = []
    i = 0
    for c in conds:
        for p in ("reg", "hard"):
            for k, s in enumerate(seeds):
                if i >= n:
                    return out
                out.append(make_shift(root, f"P4a/{c}/{p}", s, success=(i % 3 != 2), strict=(i % 4 != 1), rep=k))
                i += 1
    return out


def make_library(root: Path, k: int = 1) -> Path:
    """A library package {library/__init__.py, library/rK.py, library/test_rK.py, models/*} that needs no lab code."""
    (root / "library").mkdir(parents=True, exist_ok=True)
    (root / "models").mkdir(exist_ok=True)
    (root / "library" / "__init__.py").write_text('"""Versioned libraries (round 0 = the mainline)."""\n')
    (root / "library" / f"r{k}.py").write_text(
        f'"""Round {k} library, built from the r0 train-pool log (seed 940000, sim verified)."""\n'
        "from pathlib import Path\n\n"
        "HAND = str(Path(__file__).resolve().parents[1] / 'models' / 'hand.json')  # the judge head\n\n\n"
        f"class R{k}:\n"
        f"    version = 'r{k}'\n\n"
        "    def __init__(self, sup):\n"
        "        self.sup = sup\n\n"
        "    def default_decide(self, task, verdict, att):\n"
        "        # chaos: a retry recovered 23/182 episodes\n"
        "        return {'action': 'RETRY_STAGE', 'reflex': 'default:retry'}\n\n\n"
        f"def make(sup):\n    return R{k}(sup)\n")
    (root / "library" / f"test_r{k}.py").write_text(
        "import unittest\n"
        f"from library import r{k} as R\n\n\n"
        "class T(unittest.TestCase):\n"
        "    def test_default(self):\n"
        "        self.assertEqual(R.make(None).default_decide('P4a', {}, {})['action'], 'RETRY_STAGE')\n")
    (root / "models" / "hand.json").write_text(json.dumps({"rows": 10, "episodes": 4, "band": [0.05, 0.5],
                                                           "source": ["/data/robo-novel/l3/r0/calls.jsonl"],
                                                           "coef": [0.1, 0.2]}))
    return root
