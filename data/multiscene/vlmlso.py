"""The look skill's leave-room-out test on the multi-scene set (D68): three SageMaker jobs with the D61 recipe.

    AWS_PROFILE=exowatt-sso python3 -m data.multiscene.vlmlso plan  --set SHA [--out DIR]     # folds, configs, no spend
    AWS_PROFILE=exowatt-sso python3 -m data.multiscene.vlmlso build --set SHA --job P|A|B --out DIR
    AWS_PROFILE=exowatt-sso python3 -m data.multiscene.vlmlso train --job P|A|B --out DIR     # one job (blocking)
    python3 -m data.multiscene.vlmlso report --out DIR                                        # per question x room

Jobs (same base, recipe and per-question budget as vlm-l4's smoke 2, D61: config {} with data.questions = hand,
where, placed, the questions the set labels and the lineage cells label too; the lineages' train cells + the offline
teacher labels):
- P: P4a only. The set's rows are all held back (every room, the lab bench too), so the training rows are the lineage
  cells' alone.
- A: P4a + the set's lab bench (dressed P4a, a lab-bench station) and fold 2's rooms; held back: fold 1's rooms. B: the
  reverse. No room above 50 % per question.
Held back in every job: the lineage cells' held-back scenes (the exam's holdback_mod, at most 600 a question: the same
rows in all three) and the held-back rooms' rows (at most 120 a room and question, a fixed draw: the same rows in P and
in the fold that holds the room back). A and B never hold back the lab bench (P4a's room).
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import sys
import time
from collections import Counter
from pathlib import Path

from . import REPO, ROOT
from . import build as MB

RUN = "msdata-lso"
CAMPAIGN = "jh-msdata"
QUESTIONS = ["hand", "where", "placed"]
LABELS = Path(os.environ.get("JH_VLM_LABELS", "/data/jane-hegemon/vlm/label/labels.jsonl"))
SMOKE2 = Path("/data/jane-hegemon/vlm/smoke/e2e2/smoke-vlm-e2e2/rounds/g0-vlm/vlm.json")
P4A_ROOM = "lab bench"


# the SageMaker quota is one job per instance type and market: the three jobs run side by side on the same GPU (A10G)
INSTANCE = {"P": ("ml.g5.xlarge", False), "A": ("ml.g5.xlarge", True), "B": ("ml.g5.xlarge", False)}   # B: g5.2xlarge waited 45 min for capacity (Nov 19, 05:14Z)


def exam_with(set_sha: str, job: str | None = None) -> dict:
    e = json.loads((REPO / "pack" / "exams" / "lineage-4.json").read_text())
    e["vlm"] = copy.deepcopy(e["vlm"])
    e["vlm"].setdefault("data", {})["multiscene_set"] = set_sha
    if job is not None:
        it, spot = INSTANCE[job]
        e["vlm"]["train"] = dict(e["vlm"]["train"], instance=it, spot=spot)
    return e


def folds(set_dir: Path) -> tuple[list[str], list[str]]:
    """The rooms other than the lab bench, split in two by alternating down the row counts (balanced folds)."""
    _, rows = MB.load_set(set_dir, verify_files=False)
    c = Counter(r["scene"] for r in rows if r["scene"] != P4A_ROOM)
    order = sorted(c, key=lambda s: (-c[s], s))
    return sorted(order[0::2]), sorted(order[1::2])


def config(job: str) -> dict:
    cfg = copy.deepcopy(json.loads(SMOKE2.read_text())["config"]) if SMOKE2.is_file() else {}
    cfg.setdefault("data", {})["questions"] = list(QUESTIONS)
    src = cfg["data"].setdefault("sources", {"jev": 1.0, "jane": 1.0, "gt": 0.5, "teacher": 1.0})
    src["multiscene"] = float(src.get("gt", 0.5))      # ground truth weighs the same, whichever room it comes from
    return cfg


def holdout(job: str, f1: list[str], f2: list[str]) -> list[str]:
    """P holds back every room of the set, the lab bench too (its dressed P4a and lab-bench station rows): P trains on
    the lineage cells alone. A and B hold back one fold each and train on the other fold plus the set's lab bench."""
    return {"P": sorted(f1 + f2 + [P4A_ROOM]), "A": f1, "B": f2}[job]


def build(set_sha: str, job: str, out: Path) -> dict:
    from vlm import data as VD
    set_dir = MB.find_set(set_sha)
    f1, f2 = folds(set_dir)
    dest = Path(out) / f"dataset-{job}"
    res = VD.build(dest, VD.RUNS_ROOT, config=config(job), exam=exam_with(set_sha),
                   labels=LABELS if LABELS.is_file() else None, teacher_agree="occluded",
                   ms_holdout_scenes=holdout(job, f1, f2))
    rec = {"job": job, "set": set_sha, "folds": [f1, f2], "holdout": holdout(job, f1, f2), "dataset": str(dest),
           "manifest_sha256": res["manifest_sha256"], "counts": res["counts"], "dropped": res.get("dropped")}
    (Path(out) / f"dataset-{job}.json").write_text(json.dumps(rec, indent=1))
    return rec


def train(job: str, out: Path, attempt: int = 0) -> dict:
    from vlm import job as VJ
    from vlm import key as K
    rec = json.loads((Path(out) / f"dataset-{job}.json").read_text())
    exam = exam_with(rec["set"], job)
    key = K.exam_key(exam)
    cfg = K.check_config(config(job), key)
    cfg_sha = K.config_sha(cfg, key["base"]["sha256"])
    log = open(Path(out) / f"events-{job}.jsonl", "a")

    def ev(e):
        log.write(json.dumps({"ts": time.time(), **e}) + "\n")
        log.flush()
    pipe = VJ.Pipeline()
    cand = f"lso-{job}" + (f"r{attempt}" if attempt else "")
    for tries in range(12):       # one g5.xlarge at a time if the quota says so: wait for our other job
        try:
            res = pipe.train(run=Path(RUN), cand_id=cand, cfg=cfg, cfg_sha=cfg_sha, key=key,
                             dataset_dir=Path(rec["dataset"]), campaign=CAMPAIGN, event=ev)
            break
        except Exception as e:  # noqa: BLE001
            if "quota" not in str(e) or tries == 11:
                raise
            ev({"event": "waiting for quota", "why": str(e)[:300]})
            time.sleep(300)
    out_rec = {"job": job, "cfg_sha": cfg_sha, **{k: v for k, v in res.items() if k != "stored"}}
    st = res.get("stored") or {}
    out_rec["evaluate"] = st.get("evaluate")
    out_rec["metrics"] = st.get("metrics")
    out_rec["adapter_sha256"] = st.get("sha256") or st.get("ckpt_sha256")
    (Path(out) / f"result-{job}.json").write_text(json.dumps(out_rec, indent=1, default=str))
    return out_rec


def _ba(t: dict | None):
    if not t:
        return None
    for k in ("balanced_accuracy", "bal_acc", "bacc"):
        if t.get(k) is not None:
            return t[k]
    return None


def report(out: Path) -> dict:
    """{question: {room: {"n", "P", "ms" (the fold that held the room out), "base"}}} of balanced accuracy, plus the
    lineage cells' P4a rows for P, A and B."""
    res = {j: json.loads((Path(out) / f"result-{j}.json").read_text()) for j in ("P", "A", "B")
           if (Path(out) / f"result-{j}.json").is_file()}
    ds = {j: json.loads((Path(out) / f"dataset-{j}.json").read_text()) for j in res}
    tab: dict = {}
    for j, r in res.items():
        ev = r.get("evaluate") or {}
        for side in ("tuned", "base"):
            for q, rooms in ((ev.get(side) or {}).get("by_scene") or {}).items():
                for room, t in rooms.items():
                    cell = tab.setdefault(q, {}).setdefault(room, {})
                    name = j if side == "tuned" else f"base-{j}"
                    cell[name] = {"bal_acc": _ba(t), "n": t.get("n"), "auroc": t.get("auroc"),
                                  "agreement": t.get("agreement") or t.get("accuracy")}
    out_rec = {"folds": (ds.get("A") or ds.get("P") or {}).get("folds"), "table": tab}
    (Path(out) / "report.json").write_text(json.dumps(out_rec, indent=1, sort_keys=True))
    return out_rec


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python3 -m data.multiscene.vlmlso")
    ap.add_argument("cmd", choices=("plan", "build", "train", "report"))
    ap.add_argument("--set", default="")
    ap.add_argument("--job", default="P", choices=("P", "A", "B"))
    ap.add_argument("--out", default=str(ROOT / "lso" / "vlm"))
    ap.add_argument("--attempt", type=int, default=0, help="a new job name (the old one stopped or failed)")
    a = ap.parse_args(argv)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    if a.cmd == "plan":
        f1, f2 = folds(MB.find_set(a.set))
        print(json.dumps({"folds": [f1, f2], "config": config("A"), "holdout": {j: holdout(j, f1, f2) for j in "PAB"}},
                         indent=1))
    elif a.cmd == "build":
        print(json.dumps(build(a.set, a.job, out), indent=1, default=str)[:4000])
    elif a.cmd == "train":
        r = train(a.job, out, a.attempt)
        print(json.dumps({k: r.get(k) for k in ("job", "status", "failure", "meter", "adapter_sha256")}, indent=1,
                         default=str))
    else:
        print(json.dumps(report(out), indent=1)[:6000])
    return 0


if __name__ == "__main__":
    sys.exit(main())
