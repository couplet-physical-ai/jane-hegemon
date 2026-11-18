"""The hand skill's end-to-end smoke (D59; docs/concepts/vla-skill.md "Smoke"): a toy VLA candidate on train cells.

    python3 -m vla.smoke --step train    # the real gen-level job (vla/job.py run_for_round) on a jh-vla box
    python3 -m vla.smoke --step day      # train cells: the toy library (decide() asks for the hand skill on a recovery)
                                         # with the trained skill, and the same cells with the plain library, no skill
    python3 -m vla.smoke --step report   # decision / chunk latency, invocations, chunks run, control back, success

The toy candidate: Jane's harness + `vla/config.json` (scope recovery, goal regrasp, the archive sources only: a smoke
run has no recordings yet), and a library `r2` = the base r1 whose decide() adds {"skill": {"name": "vla", "goal":
"regrasp"}} to a retry / regrasp it decides (the hook honours at most max_per_shift a shift). Never under
runs/lineage-*; the exam is lineage 4's (with its `vla` key) minus MuJoCo routing (the skill needs camera images).
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import copy
import json
import os
import shutil
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
CAND = "g0-vla-smoke"
BASE = "g0-plain"
BASE_LIB = Path("/data/jane-hegemon/libs/base-r1")
# train cells where the scripted routine fails an attempt (lineage 3's day shifts: decide() is asked) + two nominal
SCENARIOS = ("P4a/v2:cart_parked_badly/reg", "P4a/v2:pose_far/hard", "P4a/v1:pose_far/reg", "P4a/nominal/hard",
             "P4a/v1:obstacle_mid_reach/reg", "P4a/v2:stall_long/reg", "P4a/nominal/reg", "P4a/v1:nudge_ball/reg")
# batch 2: the (scenario, rep) cells whose lineage-3 day shift failed (the scripted routine needs several attempts)
BATCH2 = (("P4a/v1:pose_far/reg", 1), ("P4a/v2:pose_far/hard", 1), ("P4a/nominal/hard", 1),
          ("P4a/v1:obstacle_mid_reach/reg", 1), ("P4a/v1:light_change/hard", 1), ("P4a/v1:different_ball/hard", 0),
          ("P4a/v2:hand_steal_relocate/hard", 1), ("P4a/v2:cart_parked_badly/hard", 0))

CONFIG = {"scope": "recovery",
          "invoke": {"on": ["give_up"], "after_attempt": 2, "max_per_shift": 2, "goal": "regrasp"},
          "max_s": 20,
          "data": {"sources": {"teacher": 0.0, "shifts": 0.0, "recovered": 0.0, "archive": 1.0, "corrections": 1.0},
                   "tasks": "all", "rebalance": "scene", "max_share": 0.5},
          "model": {"cams": ["top", "wrist_l", "wrist_r"], "width": 256, "layers": 6, "expert_width": 128,
                    "flow_steps": 10, "steps": 8000, "batch": 64, "lr": 0.0003, "ema": 0.999, "vision": "tune"}}

R2 = r'''"""r2 = r1, but a retry or regrasp that r1 decides also asks for the hand skill (regrasp) before the next attempt."""
from .r1 import R1


class R2(R1):
    version = "r2"

    def decide(self, task, verdict, att, history, sensors, frames, stage):
        d = super().decide(task, verdict, att, history, sensors, frames, stage)
        if isinstance(d, dict) and d.get("action") in ("RETRY_STAGE", "REGRASP"):
            d = dict(d)
            d["skill"] = {"name": "vla", "goal": "regrasp"}
            d["reflex"] = f"{d.get('reflex') or 'r1'}+hand"
        return d


def make(sup):
    return R2(sup)
'''


def log(msg: str) -> None:
    print(f"{time.strftime('%H:%M:%SZ', time.gmtime())} {msg}", flush=True)


def smoke_exam(run: Path) -> Path:
    e = copy.deepcopy(json.loads((REPO / "pack" / "exams" / "lineage-4.json").read_text()))
    if not e.get("vla"):
        raise SystemExit("lineage-4.json has no vla key")
    e.pop("routing", None)
    p = run / "exam.json"
    p.write_text(json.dumps(e, indent=1))
    return p


def cand_dir(run: Path) -> Path:
    d = run / "cand" / CAND
    if not d.exists():
        shutil.copytree(REPO / "jane", d)
        (d / "vla").mkdir(exist_ok=True)
        (d / "vla" / "config.json").write_text(json.dumps(CONFIG, indent=1) + "\n")
    return d


def toy_library(run: Path) -> Path:
    d = run / "libs" / "r2-hand"
    if not d.exists():
        shutil.copytree(BASE_LIB, d, ignore=shutil.ignore_patterns("__pycache__"))
        (d / "library" / "r2.py").write_text(R2)
    return d


def cells(R, batch: int = 1) -> list[dict]:
    pool = R.train_cells()
    out = []
    for s, rep in ([(s, 0) for s in SCENARIOS] if batch == 1 else BATCH2):
        c = next((c for c in pool if c["scenario"] == s and c["rep"] == rep), None)
        if c is None:
            raise SystemExit(f"{s}: not a train cell of this exam")
        out.append(c)
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="vla.smoke")
    ap.add_argument("--run", default="/data/jane-hegemon/runs/smoke-vla-l4")
    ap.add_argument("--step", required=True, choices=["train", "day", "report"])
    ap.add_argument("--campaigns", default="jh-vla")
    ap.add_argument("--l2", action="store_true", help="L2 (Jev) on in the day cells (default off: no LLM spend)")
    ap.add_argument("--batch", type=int, default=1, choices=[1, 2])
    a = ap.parse_args(argv)
    run = Path(a.run)
    if "/runs/lineage-" in str(run):
        raise SystemExit("never under runs/lineage-*")
    run.mkdir(parents=True, exist_ok=True)
    os.environ["JH_EXAM"] = str(smoke_exam(run))
    os.environ["JH_LANE_CAMPAIGNS"] = a.campaigns
    os.environ.setdefault("JH_VLA_CAMPAIGNS", a.campaigns)
    from stage import round as R   # reads JH_EXAM at import
    cd = cand_dir(run)
    if a.step == "train":
        from vla import job as VJ
        exam = json.loads(Path(os.environ["JH_EXAM"]).read_text())

        def ev(e):
            with open(run / "events.jsonl", "a") as f:
                f.write(json.dumps({**e, "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}) + "\n")
            log(json.dumps(e)[:400])
        rec = VJ.run_for_round(run, CAND, cd, exam, runner=VJ.Runner(campaigns=a.campaigns), event=ev)
        print(json.dumps({k: v for k, v in (rec or {}).items() if k not in ("config",)}, indent=1, default=str)[:6000])
        return 0 if rec and rec.get("ok") else 1
    if a.step == "day":
        cs = cells(R, a.batch)
        sfx = "" if a.batch == 1 else f"-b{a.batch}"
        lib = toy_library(run)
        log(f"day: {len(cs)} train cells, toy library + hand skill, and the plain library without it (L2 {'on' if a.l2 else 'off'})")
        with cf.ThreadPoolExecutor(2) as ex:
            f1 = ex.submit(R.arm, run, CAND, "day", "train", cs, lib, a.l2, cd, False, "day-hand" + sfx)
            time.sleep(5)
            f2 = ex.submit(R.arm, run, BASE, "day", "train", cs, BASE_LIB, a.l2, REPO / "jane", False, "day-plain" + sfx)
            rows1, rows2 = f1.result(), f2.result()
        log(f"hand: {sum(1 for r in rows1 if r.get('success'))}/{len(rows1)}; plain: {sum(1 for r in rows2 if r.get('success'))}/{len(rows2)}")
    rep = report(run)
    (run / "smoke-report.json").write_text(json.dumps(rep, indent=1))
    print(json.dumps(rep, indent=1)[:8000])
    return 0


def _pct(xs: list[float], q: float):
    xs = sorted(x for x in xs if x is not None)
    if not xs:
        return None
    return round(xs[min(len(xs) - 1, int(q * (len(xs) - 1) + 0.5))], 2)


def report(run: Path) -> dict:
    out = {"train": None, "arms": {}}
    vj = run / "rounds" / CAND / "vla.json"
    if vj.exists():
        v = json.loads(vj.read_text())
        out["train"] = {k: v.get(k) for k in ("ok", "cached", "ckpt_sha256", "usd", "gpu_min", "box", "run_s", "metrics",
                                             "data_diversity", "selection", "manifest")}
    for cand, name in ((CAND, "day-hand"), (BASE, "day-plain"), (CAND, "day-hand-b2"), (BASE, "day-plain-b2")):
        p = run / "rounds" / cand / "arms" / f"{name}.json"
        if not p.exists():
            continue
        rows = json.loads(p.read_text())
        cells, dec_ms, chunk_ms = [], [], []
        for r in rows:
            res = _result(run, cand, name, r)
            cr = ((res or {}).get("hook_results") or {}).get("crystal") or {}
            v = cr.get("vla") or {}
            runs = v.get("runs") or []
            t_att = [float(x.get("t0") or 0) for x in cr.get("attempts") or [] if isinstance(x, dict)]
            # control came back: the routine's next attempt started after the skill ended (or the shift succeeded)
            back = [x for x in runs if any(t >= float(x.get("t") or 0) + float(x.get("s") or 0) - 0.05 for t in t_att)
                    or r.get("success")]
            motion = [_motion(run, cand, name, r, x) for x in runs]
            cells.append({"scenario": r.get("scenario"), "seed": r.get("seed"), "valid": r.get("valid"),
                          "success": r.get("success"), "failure_mode": r.get("failure_mode"),
                          "l1_ms_p95": r.get("l1_ms_p95"), "attempts": len(cr.get("attempts") or []),
                          "skill_runs": runs, "motion": motion, "control_returned": f"{len(back)}/{len(runs)}" if runs else None,
                          "vla": {k: v.get(k) for k in ("invocations", "chunks", "abstains", "errors", "library_requests",
                                                        "chunk_ms_p50", "chunk_ms_p95", "decide_ms_p50",
                                                        "decide_ms_p95", "record") if k in v}})
            dec_ms += [x for x in (v.get("decide_ms") or [])]
            chunk_ms += [x for x in (v.get("chunk_ms") or [])]
        out["arms"][name] = {"cells": cells, "n": len(rows), "valid": sum(1 for r in rows if r.get("valid")),
                             "success": sum(1 for r in rows if r.get("valid") and r.get("success")),
                             "l1_ms_p95_median": _pct([r.get("l1_ms_p95") for r in rows], 0.5),
                             "decide_ms_p50": _pct(dec_ms, 0.5), "decide_ms_p95": _pct(dec_ms, 0.95),
                             "chunk_ms_p50": _pct(chunk_ms, 0.5), "chunk_ms_p95": _pct(chunk_ms, 0.95),
                             "usd": round(sum(float(r.get("usd") or 0) for r in rows), 3)}
    return out


def _motion(run: Path, cand: str, name: str, row: dict, sk: dict) -> dict | None:
    """Did the arms execute the skill's chunks? From the cell's trace.json (the executor's 30 Hz joint log): joint
    travel (sum of |dq|, rad) and largest excursion from the start pose per arm, gripper range (m), and how far the
    item moved, inside [t, t + s] of the skill run."""
    d = run / "rounds" / cand / "shifts" / name
    tp = next(iter(sorted(d.glob(f"**/{row.get('cell_key')}/trace.json"))), None) if row.get("cell_key") else None
    if tp is None:
        return None
    tr = json.loads(tp.read_text())
    t0, t1 = float(sk.get("t") or 0), float(sk.get("t") or 0) + float(sk.get("s") or 0)
    ex = [e for e in tr.get("exec") or [] if t0 - 1e-6 <= float(e.get("t", -1)) <= t1 + 1e-6]
    out = {"frames": len(ex)}
    for side in ("left", "right"):
        qs = [e.get(f"{side}_q") for e in ex if e.get(f"{side}_q")]
        gs = [float(e[f"{side}_g"]) for e in ex if e.get(f"{side}_g") is not None]
        if len(qs) > 1:
            out[side] = {"travel_rad": round(sum(sum(abs(b - a) for a, b in zip(q0, q1)) for q0, q1 in zip(qs, qs[1:])), 3),
                         "max_excursion_rad": round(max(max(abs(b - a) for a, b in zip(qs[0], q)) for q in qs), 3),
                         "grip_range_m": round(max(gs) - min(gs), 4) if gs else None}
    ps = [e["p"] for e in tr.get("trace") or [] if t0 <= float(e.get("t", -1)) <= t1 and e.get("p")]
    if len(ps) > 1:
        out["item_moved_mm"] = round(1000 * sum((b - a) ** 2 for a, b in zip(ps[0], ps[-1])) ** 0.5, 1)
    return out


def _result(run: Path, cand: str, name: str, row: dict) -> dict | None:
    d = run / "rounds" / cand / "shifts" / name
    for p in sorted(d.glob(f"**/{row.get('cell_key')}/result.json")) if row.get("cell_key") else []:
        return json.loads(p.read_text())
    return None


if __name__ == "__main__":
    sys.exit(main())
