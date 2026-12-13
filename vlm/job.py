"""The look skill's gen-level training job (D61, docs/concepts/vlm-skill.md): one per VLM candidate, before its day.

    from vlm import job as MJ
    rec = MJ.run_for_round(run, cand_id, cand_dir, exam)    # stage/round.py skill_phase (SKILL_JOBS["vlm"])
        -> None (no key, or no vlm/config.json in the candidate: the round is exactly as before)
        -> rounds/<id>/vlm.json  {"ok": true, "ckpt_sha256" (the stored adapter tar), "ckpt_local", "base_sha256",
                                  "base_local", "config", "config_sha256", "enabled", "cached", "usd", "gpu_min",
                                  "billing": "service", "job", "evaluate", "data", ...}
        -> rounds/<id>/vlm-invalid.json (the candidate is screened out, never scored; pack.ts dropNoChange)

    python3 -m vlm.job run --run RUN --cand-id ID --cand-dir DIR [--exam FILE] [--campaign C] [--fake]

Steps: (1) cache: an adapter for the sha256 of the normalised config + the base in the models store is reused (a
promoted config: no job, no spend); (2) the train-only distillation set (vlm.data.build: every cell re-checked by
vlm.manifest; LeakError = refused) with its D60 diversity; fewer than the key's min_examples training rows = invalid;
(3) the dataset, the code and the pinned base go to S3 (content-addressed, put once) and one SageMaker training job
runs (vlm.sm.submit: preflight, claim, CreateTrainingJob with the key's instance / spot / max_minutes, network
isolation; the job trains, then scores the held-back train cells against the untuned base); (4) finalize: the adapter
by sha256 in the models store and the archive bucket (vlm.sm.finalize / register), the job in jobs.jsonl;
(5) metering: BillableTimeInSeconds x the instance's on-demand price, failed jobs included (vlm.json `usd`, billing
"service": scripts/spend.py adds the ledger's jobs to vlm_train). A failed, stopped or overrun job, or one that
returns no adapter = invalid (D61, as D59).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import traceback
from pathlib import Path

from vlm import key as K

REPO = Path(__file__).resolve().parents[1]
STAGE_ROOT = Path(os.environ.get("JH_VLM_STAGE", "/data/jane-hegemon/vlm/stage"))
BASES = Path(os.environ.get("JH_VLM_BASES", "/data/jane-hegemon/models/vlm-base"))
WHEELS = Path(os.environ.get("JH_VLM_WHEELS", "/data/jane-hegemon/vlm/wheels"))
RUNS_ROOT = Path(os.environ.get("JH_RUNS", "/data/jane-hegemon/runs"))
# the offline teacher relabel of train frames (vlm/label.py; kept rows become `teacher` examples; its sha256 is in the
# dataset's manifest). Absent: no teacher examples.
LABELS = Path(os.environ.get("JH_VLM_LABELS", "/data/jane-hegemon/vlm/label/labels.jsonl"))
# which teacher labels are kept: `occluded` = where/placed agree with ground truth, or the teacher sees a hand and calls
# the item unseen while ground truth has it on the bench (the hand hides it): the only way the minority answers (hand
# yes, PAUSE, WAIT_CLEAR) reach ~100 examples (label worker, Nov 18: strict keeps 13 hand-yes, occluded 108)
TEACHER_AGREE = os.environ.get("JH_VLM_TEACHER_AGREE", "occluded")
# what the training job's code tarball carries (the entry is the `model` worker's vlm/train/entry.py)
CODE_PATHS = ["vlm/__init__.py", "vlm/key.py", "vlm/train", "floor/__init__.py", "floor/vlmnet.py"]
ENTRY = "vlm.train.entry"
WAIT_SLACK_S = 900          # past MaxRuntimeInSeconds (+ the spot wait) before the driver stops waiting and stops it


def log(msg: str) -> None:
    print(f"{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())} vlm-job: {msg}", file=sys.stderr, flush=True)


def _jdump(p: Path, obj) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(f".{p.name}.tmp")
    tmp.write_text(json.dumps(obj, indent=1, default=str) + "\n")
    tmp.replace(p)


def candidate_config(cand_dir: Path | None) -> str | None:
    p = Path(cand_dir) / K.CONFIG_FILE if cand_dir else None
    return p.read_text() if p and p.is_file() else None


def invalid(rd: Path, why: str, **kw) -> dict:
    rec = {"ok": False, "invalid": True, "why": why, "billing": "service", **kw,
           "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    _jdump(rd / "vlm-invalid.json", rec)
    return rec


def base_local(key: dict) -> Path:
    p = BASES / f"{key['base']['sha256']}.tar"
    if not p.is_file():
        raise FileNotFoundError(f"the pinned base {key['base']['name']} ({key['base']['sha256'][:12]}) is not in {BASES}")
    return p


def enabled_of(evaluate: dict | None) -> list[str]:
    """The questions the tuned model beat the untuned base on (the job's evaluate.json `enabled`), within the enum."""
    en = (evaluate or {}).get("enabled") or []
    return [q for q in en if q in K.QUESTIONS]


def campaign_of(run: Path) -> str:
    """The lineage's lane campaign for a lineage run (jh-l<N>), else the skill's own (jh-vlm)."""
    n = Path(run).name
    return f"jh-l{n.split('-')[1]}" if n.startswith("lineage-") and n.split("-")[1].isdigit() else "jh-vlm"


class Pipeline:
    """The SageMaker side (vlm.sm), behind one object so tests can stand in for it."""

    def __init__(self, profile: str | None = None):
        from vlm.sm import config as C  # noqa: PLC0415 - boto3 only here
        self.C = C
        self.cl = C.clients(profile or os.environ.get("AWS_PROFILE"))

    def dataset(self, dest: Path, cfg: dict, exam: dict) -> dict:
        from vlm import data as VD  # noqa: PLC0415
        return VD.build(dest, RUNS_ROOT, config=cfg, exam=exam, labels=LABELS if LABELS.is_file() else None,
                        teacher_agree=TEACHER_AGREE)

    def train(self, *, run: Path, cand_id: str, cfg: dict, cfg_sha: str, key: dict, dataset_dir: Path,
              campaign: str, event) -> dict:
        from vlm.sm import finalize as SF  # noqa: PLC0415
        from vlm.sm import submit as SS  # noqa: PLC0415
        C, cl = self.C, self.cl
        ds = SS.upload_tar(dataset_dir, "data", cl.s3)
        code = SS.upload_code(CODE_PATHS, ENTRY, cl.s3, wheels=sorted(WHEELS.glob("*.whl")))
        base = {"uri": C.s3_uri(C.tar_key("base", key["base"]["sha256"])), "sha256": key["base"]["sha256"]}
        plan = SS.plan_job(run=Path(run).name, candidate=cand_id, campaign=campaign, code=code, base=base, dataset=ds,
                           config=cfg, key=key)
        sub = SS.submit(plan, cl)
        event({"event": "vlm-train-started", "candidate": cand_id, "job": plan["name"], "status": sub["status"],
               "instance": key["train"]["instance"], "spot": key["train"]["spot"],
               "max_minutes": key["train"]["max_minutes"]})
        stop = plan["request"]["StoppingCondition"]
        d = SS.wait(cl.sagemaker, plan["name"], float(stop.get("MaxWaitTimeInSeconds") or stop["MaxRuntimeInSeconds"])
                    + WAIT_SLACK_S)
        m = SS.meter(d, (plan.get("price") or {}).get("usd_h"))
        out = {"job": plan["name"], "status": d.get("TrainingJobStatus"), "failure": d.get("FailureReason"),
               "meter": m, "dataset": ds, "code": code["sha256"]}
        if d.get("TrainingJobStatus") != "Completed":
            from vlm.sm import register as RG  # noqa: PLC0415
            RG.record_job(RG.job_record(d, m, plan=plan))
            return out
        stored = SF.finalize(d, cl, run=str(run), cfg_sha=cfg_sha, plan=plan,
                             extra={"config": cfg, "base_sha256": key["base"]["sha256"]})
        return {**out, "stored": stored}


def run_for_round(run: Path, cand_id: str, cand_dir: Path | None, exam: dict, fake: bool = False,
                  runner: Pipeline | None = None, event=None, campaign: str | None = None) -> dict | None:
    """The phase before a candidate's day. None: no key or no vlm/config.json (the round is exactly as before).
    Otherwise vlm.json (ok) or vlm-invalid.json (screened out). Resumable: a finished record is returned as is."""
    key = K.exam_key(exam)
    text = candidate_config(cand_dir)
    if key is None or text is None:
        return None
    run, rd = Path(run), Path(run) / "rounds" / cand_id
    for name in ("vlm.json", "vlm-invalid.json"):
        p = rd / name
        if p.exists():
            return json.loads(p.read_text())
    ev = event or (lambda e: None)
    try:   # D67: the `night` block (vlm/night.py) is the night's, never part of the trained config or its cache key
        from vlm import night as VN
        rest, blk = VN.split_config(json.loads(text))
        VN.check_config(blk, VN.exam_key(exam))
        cfg = K.check_config(rest, key)
    except ValueError as e:
        return invalid(rd, f"config: {e}")
    cfg_sha = K.config_sha(cfg, key["base"]["sha256"])
    base = {"config": cfg, "config_sha256": cfg_sha, "base_sha256": key["base"]["sha256"], "billing": "service"}
    if fake:   # JH_FAKE rounds: no job, no model; the skill never runs in fake rows
        rec = {"ok": True, "fake": True, **base, "usd": 0.0, "gpu_min": 0.0}
        _jdump(rd / "vlm.json", rec)
        return rec
    t0 = time.time()
    try:
        from vlm.sm import register as RG  # noqa: PLC0415
        hit = RG.cached(run, cfg_sha)
        if hit:
            rec = {"ok": True, "cached": True, **base, "ckpt_sha256": hit["sha256"], "ckpt_local": hit["path"],
                   "base_local": str(base_local(key)), "enabled": enabled_of(hit.get("evaluate")), "usd": 0.0,
                   "gpu_min": 0.0, "evaluate": hit.get("evaluate"), "data_diversity": hit.get("data_diversity")}
            _jdump(rd / "vlm.json", rec)
            ev({"event": "vlm-train", "candidate": cand_id, "cached": True, "ckpt": hit["sha256"][:12], "usd": 0.0})
            return rec
        return _train(run, rd, cand_id, cfg, cfg_sha, key, exam, base, runner or Pipeline(), ev,
                      campaign or campaign_of(run))
    except Exception as e:  # noqa: BLE001 - any failure = invalid, with the reason
        log(f"{cand_id}: {e!r}\n{traceback.format_exc()[-1500:]}")
        rec = invalid(rd, f"{type(e).__name__}: {e}"[:400], **base, usd=0.0, wall_s=round(time.time() - t0, 1))
        ev({"event": "vlm-train", "candidate": cand_id, "ok": False, "why": rec["why"][:300], "usd": 0.0})
        return rec


def _train(run, rd, cand_id, cfg, cfg_sha, key, exam, base, pipe: Pipeline, ev, campaign: str) -> dict:
    bl = base_local(key)
    STAGE_ROOT.mkdir(parents=True, exist_ok=True)
    dest = STAGE_ROOT / Path(run).name / cand_id / f"dataset-{int(time.time())}"
    ds = pipe.dataset(dest, cfg, exam)
    n_train = int(((ds.get("counts") or {}).get("examples") or {}).get("train") or 0)
    data = {k: ds.get(k) for k in ("manifest_sha256", "counts", "frames", "bytes", "refused", "dropped")}
    if n_train < key["data"]["min_examples"]:
        return invalid(rd, f"too little training data ({n_train} rows < {key['data']['min_examples']})", **base,
                       usd=0.0, data=data)
    out = pipe.train(run=run, cand_id=cand_id, cfg=cfg, cfg_sha=cfg_sha, key=key, dataset_dir=Path(ds["dest"]),
                     campaign=campaign, event=ev)
    m = out.get("meter") or {}
    usd = float(m.get("usd") or 0.0)
    meter = {"usd": round(usd, 4), "gpu_min": round(float(m.get("billable_s") or 0) / 60.0, 2), "job": out.get("job"),
             "instance": m.get("instance"), "billable_s": m.get("billable_s"), "price_usd_h": m.get("price_usd_h")}
    stored = out.get("stored")
    if out.get("status") != "Completed" or not stored:
        why = out.get("failure") or f"the job ended {out.get('status')} without an adapter"
        ev({"event": "vlm-train", "candidate": cand_id, "ok": False, "why": str(why)[:300], **meter})
        return invalid(rd, str(why)[:400], **base, **meter, data=data)
    evaluate = stored.get("evaluate")
    rec = {"ok": True, "cached": False, **base, "ckpt_sha256": stored["sha256"], "ckpt_local": stored["path"],
           "base_local": str(bl), "enabled": enabled_of(evaluate), **meter, "evaluate": evaluate,
           "metrics": stored.get("metrics"), "data": data, "data_diversity": ds.get("data_diversity"),
           "archive_uri": stored.get("archive_uri")}
    _jdump(rd / "vlm.json", rec)
    ev({"event": "vlm-train", "candidate": cand_id, "ok": True, "ckpt": stored["sha256"][:12],
        "enabled": rec["enabled"], **meter})
    return rec


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="vlm.job")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--run", required=True)
    r.add_argument("--cand-id", required=True)
    r.add_argument("--cand-dir", required=True)
    r.add_argument("--exam", default=os.environ.get("JH_EXAM"))
    r.add_argument("--campaign", default=None)
    r.add_argument("--fake", action="store_true")
    a = ap.parse_args(argv)
    exam = json.loads(Path(a.exam).read_text())
    run = Path(a.run)

    def ev(e):
        run.mkdir(parents=True, exist_ok=True)
        with open(run / "events.jsonl", "a") as f:
            f.write(json.dumps({**e, "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}) + "\n")
    rec = run_for_round(run, a.cand_id, Path(a.cand_dir), exam, fake=a.fake, event=ev, campaign=a.campaign)
    print(json.dumps(rec, indent=1, default=str))
    return 0 if rec and rec.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
