"""Store a look-skill adapter by sha256 and record its job (D61; the store layout of vla/job.py put_checkpoint).

    /data/jane-hegemon/models/<run>/vlm/<config sha16>/<sha256>      the adapter tar, read-only (JH_MODELS_ROOT)
                                                   .../index.jsonl     every registration, appended
                                                   .../checkpoints.json the latest record (sha256, bytes, metrics,
                                                                        evaluate, diversity, job, meter)
    s3://exowatt-jane-hegemon-archive/models/<run>/vlm/<config sha16>/<sha256>   the archive copy (head first, never
                                                                        overwritten)
    /data/jane-hegemon/vlm/jobs.jsonl                                   one line per job (JH_VLM_JOBS)
"""
from __future__ import annotations

import json
import os
import shutil
import time
from pathlib import Path

from vlm.sm import config as C
from vlm.sm import submit as S


def models_root() -> Path:
    return Path(os.environ.get("JH_MODELS_ROOT", "/data/jane-hegemon/models"))


def jobs_log() -> Path:
    return Path(os.environ.get("JH_VLM_JOBS", "/data/jane-hegemon/vlm/jobs.jsonl"))


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _jdump(p: Path, obj) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(f".{p.name}.tmp-{os.getpid()}")
    tmp.write_text(json.dumps(obj, indent=1, default=str) + "\n")
    tmp.replace(p)


def _append(p: Path, obj) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "a") as f:
        f.write(json.dumps(obj, default=str, sort_keys=True) + "\n")


def store_dir(run, cfg_sha: str) -> Path:
    return models_root() / Path(run).name / "vlm" / C._sha(cfg_sha)[:16]


def cached(run, cfg_sha: str) -> dict | None:
    """The adapter already stored for this config sha in this run (a promoted candidate's, a resumed round's), checked
    against its sha256; None otherwise."""
    d = store_dir(run, cfg_sha)
    try:
        rec = json.loads((d / "checkpoints.json").read_text())
    except (OSError, ValueError):
        return None
    p = d / str(rec.get("sha256", "-"))
    return rec if p.is_file() and S.sha256_file(p) == rec.get("sha256") else None


def put_adapter(run, cfg_sha: str, src, rec: dict, s3=None, bucket: str = C.BUCKET) -> dict:
    """Copy src into the store as <sha256> (read-only; an existing file of that name is kept, never rewritten), append
    index.jsonl, write checkpoints.json, and (with s3) put the archive copy if absent."""
    d = store_dir(run, cfg_sha)
    d.mkdir(parents=True, exist_ok=True)
    sha = S.sha256_file(src)
    dst = d / sha
    if dst.exists():
        if S.sha256_file(dst) != sha:
            raise OSError(f"{dst} exists and does not match its name; refusing to touch it")
    else:
        tmp = d / f".{sha}.tmp-{os.getpid()}"
        shutil.copyfile(src, tmp)
        if S.sha256_file(tmp) != sha:
            tmp.unlink()
            raise OSError("adapter copy does not match its sha256")
        os.chmod(tmp, 0o444)
        tmp.replace(dst)
    out = {**rec, "sha256": sha, "bytes": dst.stat().st_size, "path": str(dst), "run": Path(run).name,
           "cfg_sha": cfg_sha, "ts": _now()}
    if s3 is not None:
        key = C.model_key(Path(run).name, cfg_sha, sha)
        up = S.put_once(s3, dst, key, sha, bucket)
        out["archive_uri"], out["archive_uploaded"] = up["uri"], up["uploaded"]
    _append(d / "index.jsonl", out)
    _jdump(d / "checkpoints.json", out)
    return out


def job_record(describe: dict, meter: dict, plan: dict | None = None, evaluate: dict | None = None) -> dict:
    """The one-line job record (jobs.jsonl, checkpoints.json `job`, the round's vlm.json)."""
    tags = {}
    for t in describe.get("Tags", []) or (plan or {}).get("request", {}).get("Tags", []):
        tags[t["Key"]] = t["Value"]
    plan = plan or {}
    from vlm.sm import evaluate as EV
    return {"ts": _now(), "name": describe.get("TrainingJobName"), "arn": describe.get("TrainingJobArn"),
            "status": describe.get("TrainingJobStatus"), "secondary": describe.get("SecondaryStatus"),
            "failure": describe.get("FailureReason"),
            "campaign": plan.get("campaign") or tags.get("jh:campaign"), "run": plan.get("run") or tags.get("jh:run"),
            "candidate": plan.get("candidate") or tags.get("jh:candidate"),
            "mode": plan.get("mode") or tags.get("jh:mode"), "backend": plan.get("backend", "sagemaker-job"),
            "instance": meter.get("instance"), "spot": meter.get("spot"), "billable_s": meter.get("billable_s"),
            "training_s": meter.get("training_s"), "usd": meter.get("usd"), "price_usd_h": meter.get("price_usd_h"),
            "artifact": (describe.get("ModelArtifacts") or {}).get("S3ModelArtifacts"),
            "start": describe.get("TrainingStartTime"), "end": describe.get("TrainingEndTime"),
            "evaluate": EV.summary(evaluate) if evaluate else None}


def record_job(rec: dict) -> dict:
    _append(jobs_log(), rec)
    return rec
