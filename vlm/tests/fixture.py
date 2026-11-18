"""A small runs tree for vlm/data.py and vlm/manifest.py tests: train cells next to dev, guard, first-time, sealed
and P1 cells (stdlib only; frames are tiny JPEG-magic byte strings)."""
from __future__ import annotations

import json
import os
from pathlib import Path

EXAM = {"task": "P4a", "conditions": ["nominal", "v1:nudge_ball"], "profiles": ["reg", "hard"],
        "seed_scheme": {"kind": "per-cell", "stride": 20}, "seeds": {"train_base": 940100}}
LIN = "lineage-3"
DAY = "shared/day-aaa"
REH = "rounds/g1-x/shifts/rehearse-abc-new"
MAIN = f"{LIN}/{DAY}/P4a-nominal-reg-s940100"


def jpeg(tag: str) -> bytes:
    return b"\xff\xd8\xff\xe0" + tag.encode() + b"\xff\xd9"


def spec(scenario: str, seed: int, split: str = "train", phase: str = "day") -> dict:
    task = scenario.split("/")[0]
    return {"task": task, "seed": seed, "floor": {"scenario": scenario, "cell_seed": seed, "split": split,
                                                  "phase": phase, "profile": scenario.split("/")[2]},
            "jh": {"scenario": scenario, "seed": seed, "split": split, "phase": phase}}


def trace() -> dict:
    """0..10 s every 0.1 s: dish < 1.5, air < 2.5, bench < 3.5, boat moving < 4.5, boat still < 5.5, boat_rim < 6.5,
    floor < 7.5, then no position."""
    out = []
    for i in range(101):
        t = round(i * 0.1, 3)
        if t < 1.5:
            reg, p = "dish", [0.4, 0.1, 0.03]
        elif t < 2.5:
            reg, p = "air", [0.3, 0.0, 0.1]
        elif t < 3.5:
            reg, p = "bench", [0.3, -0.2, 0.02]
        elif t < 4.5:
            reg, p = "boat", [0.2 + 0.01 * i, -0.1, 0.04]      # 100 mm/s
        elif t < 5.5:
            reg, p = "boat", [0.2, -0.1, 0.04]
        elif t < 6.5:
            reg, p = "boat_rim", [0.2, -0.12, 0.08]
        elif t < 7.5:
            reg, p = "floor", [0.5, 0.5, -0.7]
        else:
            reg, p = None, None
        out.append({"t": t, "p": p, "region": reg})
    return {"t0": 0.0, "trace": out}


def cell(root: Path, rel: str, scenario: str, seed: int, rows: list, split: str = "train", phase: str = "day",
         frame_tag: str | None = None) -> Path:
    d = Path(root) / rel
    (d / "crystal_frames").mkdir(parents=True, exist_ok=True)
    (d / "spec.json").write_text(json.dumps(spec(scenario, seed, split, phase)))
    (d / "result.json").write_text(json.dumps({"success": True}))
    (d / "trace.json").write_text(json.dumps(trace()))
    n = 0
    out = []
    for r in rows:
        r = dict(r)
        if r.pop("_log", False):
            tag = r.pop("_tag", "m1")
            log = []
            for cam in ("top", "wrist_l", "wrist_r"):
                n += 1
                name = f"crystal_frames/{n:05d}_{tag}_{cam}.jpg"
                (d / name).write_bytes(jpeg(f"{frame_tag or rel}|{n}"))
                log.append(name)
            r["log"] = log
        out.append(r)
    (d / "jev_calls.jsonl").write_text("".join(json.dumps(r) + "\n" for r in out))
    return d


MAIN_ROWS = [
    {"kind": "monitor", "src": "l2", "ok": True, "t_obs": 1.0, "stage": "grasp: approach", "_log": True,
     "probs": {"CONTINUE": 0.6, "PAUSE": 0.3, "ABORT_STAGE": 0.3}, "hand": 0.25},
    {"kind": "decide", "src": "l2", "ok": True, "t_obs": 2.0, "stage": "lift", "failure": "slipped", "_log": True,
     "_tag": "d2", "probs": {"RETRY_STAGE": 0.1, "REGRASP": 0.7, "REPLAN_TO_OBSERVED": 0.1, "WAIT_CLEAR": 0.05,
                             "GIVE_UP": 0.05}, "hand": 0.1},
    {"kind": "decide", "src": "l2", "ok": True, "t_obs": 3.0, "failure": "x", "choice": "REGRASP", "_log": True},
    {"kind": "accept", "src": "l2", "ok": True, "t_apply": 4.0, "check": "ball 3 mm off", "p_go_on": 0.7,
     "_log": True},
    {"kind": "hold", "src": "l2", "ok": True, "t_apply": 5.0, "hand": 0.2, "_log": True},
    {"kind": "decide", "src": "l2j", "ok": True, "sent": True, "t_apply": 6.0, "choice": "REPLAN_TO_OBSERVED",
     "why": "moved", "_log": True},
    {"kind": "monitor", "src": "l1", "ok": True, "t_obs": 7.0, "probs": {"CONTINUE": 1.0}, "_log": True},
    {"kind": "monitor", "src": "l1", "ok": True, "t_obs": 7.1, "probs": {"CONTINUE": 1.0}, "log": []},
    {"kind": "monitor", "src": "l2", "ok": False, "t_obs": 8.0, "_log": True},
    {"kind": "monitor", "src": "l1", "ok": True, "t_obs": 50.0, "_log": True},
]


def make(root: Path, n_rehearse: int = 8) -> dict:
    """-> {"runs", "exams", "sealed", "exam"}."""
    root = Path(root)
    runs, exams, sealed = root / "runs", root / "exams", root / "sealed"
    exams.mkdir(parents=True)
    (exams / f"{LIN}.json").write_text(json.dumps(EXAM))
    run = runs / LIN
    cell(run, f"{DAY}/P4a-nominal-reg-s940100", "P4a/nominal/reg", 940100, MAIN_ROWS)
    l1 = [{"kind": "monitor", "src": "l1", "ok": True, "t_obs": 1.0 + k, "_log": True} for k in range(3)]
    for i in range(n_rehearse):
        # the same frames in every rehearsal cell (frame_tag): content-addressed, stored once
        cell(run, f"{REH}/P4a-nominal-reg-s94010{i}", "P4a/nominal/reg", 940100 + i, l1, phase="rehearse",
             frame_tag="same")
    os.symlink(run / DAY, run / "rounds/g1-x/shifts/day")                    # a shift dir linking to the day
    # never train
    cell(run, "rounds/g1-x/shifts/dev-off/P4a-nominal-reg-s960010", "P4a/nominal/reg", 960010, l1, split="dev",
         phase="dev-off")
    cell(run, f"{REH}/P4a-nominal-hard-s960011", "P4a/nominal/hard", 960011, l1, phase="rehearse")   # dev seed
    cell(run, "rounds/g1-x/shifts/g0-guard/P4a-nominal-reg-s961010", "P4a/nominal/reg", 961010, l1, split="guard",
         phase="g0-guard")
    cell(run, f"{DAY}/T401-nominal-reg-s940100", "T401/nominal/reg", 940100, l1)
    cell(run, f"{DAY}/P1-nominal-reg-s940100", "P1/nominal/reg", 940100, l1)
    s = cell(sealed, "x/P4a-nominal-hard-s940120", "P4a/nominal/hard", 940120, l1)
    os.symlink(s, run / DAY / "P4a-nominal-hard-s940120")
    return {"runs": runs, "exams": exams, "sealed": sealed, "exam": EXAM}
