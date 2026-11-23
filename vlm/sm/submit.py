"""Upload, build, preflight, submit, wait for and meter the look skill's SageMaker jobs (D61). Stdlib + lazy boto3.

    from vlm.sm import submit as S, config as C
    cl = C.clients()
    base = S.upload_tar(base_dir, "base", cl.s3)            # or S.put_once(cl.s3, tar_path, C.tar_key("base", sha), sha)
    data = S.upload_tar(dataset_dir, "data", cl.s3)
    code = S.upload_code(["vlm/__init__.py", "vlm/key.py", ...], "vlm.train.entry", cl.s3)
    plan = S.plan_job(run=..., candidate=..., campaign=..., code=code, base=base, dataset=data, config=cfg,
                      key=exam_vlm_key, mode="train", digest=...)
    S.preflight(plan, cl) -> [problems]        # read-only
    S.submit(plan, cl)                          # refuses on any problem; idempotent by job name
    d = S.wait(cl.sagemaker, name, deadline_s)  # bounded; past the deadline: StopTrainingJob, then bounded wait
    S.meter(d, plan["price"]["usd_h"])

CLI: python -m vlm.sm.submit preflight|submit PLAN.json [--dry-run] | wait NAME --deadline-s N | stop NAME |
     meter NAME | describe NAME

Script mode under network isolation: the code tarball comes in as the `code` channel and
`sagemaker_submit_directory` points at its local path (what the SageMaker SDK does for isolated jobs); the toolkit runs
the generated shim `jh_vlm_entry.py`, which puts the code root and any vendored wheels on sys.path and runs the entry
module with NO argv (the entry reads /opt/ml/input/config/hyperparameters.json; every value there is a JSON string).
"""
from __future__ import annotations

import gzip
import hashlib
import io
import json
import os
import sys
import tarfile
import tempfile
import time
from pathlib import Path

from vlm.sm import config as C

REPO = Path(__file__).resolve().parents[2]
TMP_ROOT = Path(os.environ.get("JH_VLM_TMP", "/data/jane-hegemon/vlm/tmp"))
SHIM = "jh_vlm_entry.py"
TERMINAL = ("Completed", "Failed", "Stopped")
ACTIVE = ("InProgress", "Stopping")
CHANNEL_ROOT = "/opt/ml/input/data"


class SubmitError(RuntimeError):
    pass


def log(msg: str) -> None:
    print(f"{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())} vlm-sm: {msg}", file=sys.stderr, flush=True)


def sha256_file(p) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def _tmpdir() -> str | None:
    try:
        TMP_ROOT.mkdir(parents=True, exist_ok=True)
        return str(TMP_ROOT)
    except OSError:
        return None


# ------------------------------------------------------------------------------------------------ deterministic tars
def _members(src: Path) -> list[tuple[str, Path]]:
    """[(arcname, path)] of the regular files under src, sorted; a link or special file is refused."""
    out = []
    for dirpath, dirnames, filenames in os.walk(src, followlinks=False):
        for d in list(dirnames):
            if os.path.islink(os.path.join(dirpath, d)):
                raise SubmitError(f"refusing a symlinked directory in a tarball: {os.path.join(dirpath, d)}")
        for f in filenames:
            p = Path(dirpath) / f
            if p.is_symlink() or not p.is_file():
                raise SubmitError(f"refusing a link or special file in a tarball: {p}")
            out.append((p.relative_to(src).as_posix(), p))
    return sorted(out)


def _add(tf: tarfile.TarFile, arcname: str, data: bytes | None = None, path: Path | None = None) -> None:
    ti = tarfile.TarInfo(arcname)
    ti.mtime, ti.uid, ti.gid, ti.uname, ti.gname, ti.mode = 0, 0, 0, "", "", 0o644
    if data is not None:
        ti.size = len(data)
        tf.addfile(ti, io.BytesIO(data))
    else:
        ti.size = path.stat().st_size
        with open(path, "rb") as f:
            tf.addfile(ti, f)


def deterministic_tar(entries: list[tuple[str, object]], dest, gz: bool = False) -> dict:
    """Write [(arcname, Path | bytes)] as a tar (sorted names, mtime 0, uid/gid 0, mode 0644, regular files only;
    gz: gzip with mtime 0 and no file name). -> {"sha256", "bytes", "files"}. Same input bytes, same tar bytes."""
    names = [a for a, _ in entries]
    if len(set(names)) != len(names):
        raise SubmitError("duplicate names in a tarball")
    for a in names:
        if a.startswith("/") or ".." in a.split("/") or not a:
            raise SubmitError(f"bad tar member name {a!r}")
    dest = Path(dest)
    with open(dest, "wb") as raw:
        z = gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0) if gz else None
        with tarfile.open(fileobj=z or raw, mode="w", format=tarfile.GNU_FORMAT) as tf:
            for arc, src in sorted(entries, key=lambda e: e[0]):
                if isinstance(src, (bytes, bytearray)):
                    _add(tf, arc, data=bytes(src))
                else:
                    _add(tf, arc, path=Path(src))
        if z:
            z.close()
    return {"sha256": sha256_file(dest), "bytes": dest.stat().st_size, "files": len(entries)}


def put_once(s3, path, key: str, sha: str, bucket: str = C.BUCKET) -> dict:
    """Upload a file to a content-addressed key only if absent (head first). An existing object must carry the same
    sha256 metadata; anything else is refused (never overwrite). -> {"uri", "key", "sha256", "bytes", "uploaded"}."""
    size = Path(path).stat().st_size
    try:
        h = s3.head_object(Bucket=bucket, Key=key)
    except Exception as e:  # noqa: BLE001
        if not C.is_not_found(e):
            raise
        h = None
    if h is not None:
        have = (h.get("Metadata") or {}).get("sha256")
        if have != sha or int(h.get("ContentLength", -1)) != size:
            raise SubmitError(f"s3://{bucket}/{key} exists with sha256 {have!r} / {h.get('ContentLength')} bytes, "
                              f"want {sha} / {size}: refusing to overwrite")
        return {"uri": C.s3_uri(key, bucket), "key": key, "sha256": sha, "bytes": size, "uploaded": False}
    s3.upload_file(str(path), bucket, key, ExtraArgs={"Metadata": {"sha256": sha},
                                                      "Tagging": f"exowatt%3Aproject={C.PROJECT}"})
    return {"uri": C.s3_uri(key, bucket), "key": key, "sha256": sha, "bytes": size, "uploaded": True}


def upload_tar(src_dir, kind: str, s3, bucket: str = C.BUCKET) -> dict:
    """A directory as a deterministic tar (names relative to the dir) at sagemaker/vlm/<kind>/...<sha256>.tar, uploaded
    only if absent. -> {"uri", "key", "sha256", "bytes", "files", "uploaded"}."""
    src = Path(src_dir)
    if not src.is_dir():
        raise SubmitError(f"not a directory: {src}")
    with tempfile.TemporaryDirectory(dir=_tmpdir()) as td:
        t = Path(td) / "x.tar"
        info = deterministic_tar(_members(src), t)
        out = put_once(s3, t, C.tar_key(kind, info["sha256"]), info["sha256"], bucket)
    return {**out, "files": info["files"]}


def shim_source(entry_module: str) -> str:
    if not all(p.isidentifier() for p in entry_module.split(".")):
        raise SubmitError(f"entry module {entry_module!r}: want a dotted module name")
    return f'''"""Generated by vlm/sm/submit.py: the SageMaker script-mode program. Puts the code root and vendored wheels on
sys.path and runs {entry_module} with no argv (hyperparameters: /opt/ml/input/config/hyperparameters.json)."""
import glob
import os
import runpy
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
paths = [ROOT] + sorted(glob.glob(os.path.join(ROOT, "wheels", "*.whl")))
sys.path[:0] = paths
os.environ["PYTHONPATH"] = os.pathsep.join(paths + [p for p in os.environ.get("PYTHONPATH", "").split(os.pathsep) if p])
os.environ.setdefault("JH_VLM_SAGEMAKER", "1")
sys.argv = [os.path.join(ROOT, *"{entry_module}".split(".")) + ".py"]
runpy.run_module("{entry_module}", run_name="__main__", alter_sys=True)
'''


def code_tarball(paths: list[str], entry_module: str, dest, repo: Path = REPO, wheels: list = ()) -> dict:
    """sourcedir.tar.gz: the repo paths (relative, as given; directories expand to their regular files, __pycache__
    skipped), vendored wheels under wheels/, and the shim. Deterministic."""
    entries: list[tuple[str, object]] = []
    for rel in paths:
        p = (Path(repo) / rel)
        if Path(rel).is_absolute() or ".." in Path(rel).parts:
            raise SubmitError(f"code path {rel!r}: want a path relative to the repo")
        if p.is_dir():
            entries += [(f"{Path(rel).as_posix()}/{a}", f) for a, f in _members(p)
                        if "__pycache__" not in a.split("/") and not a.endswith(".pyc")]
        elif p.is_file() and not p.is_symlink():
            entries.append((Path(rel).as_posix(), p))
        else:
            raise SubmitError(f"code path {rel!r} is missing (or a link)")
    for w in wheels:
        w = Path(w)
        if not w.is_file() or w.suffix != ".whl":
            raise SubmitError(f"wheel {w}: want a .whl file")
        entries.append((f"wheels/{w.name}", w))
    if any(a == "requirements.txt" for a, _ in entries):
        raise SubmitError("no requirements.txt at the code root: the job has no network (vendor wheels instead)")
    entries.append((SHIM, shim_source(entry_module).encode()))
    return deterministic_tar(entries, dest, gz=True)


def upload_code(paths: list[str], entry_module: str, s3, repo: Path = REPO, wheels: list = (),
                bucket: str = C.BUCKET) -> dict:
    """The script-mode code tarball at sagemaker/vlm/code/<sha256>/sourcedir.tar.gz (absent-only). -> {"uri" (the
    channel prefix), "key", "sha256", "bytes", "program", "entry", "uploaded"}."""
    with tempfile.TemporaryDirectory(dir=_tmpdir()) as td:
        t = Path(td) / "sourcedir.tar.gz"
        info = code_tarball(paths, entry_module, t, repo, wheels)
        out = put_once(s3, t, C.code_key(info["sha256"]), info["sha256"], bucket)
    return {**out, "uri": out["uri"].rsplit("/", 1)[0] + "/", "program": SHIM, "entry": entry_module,
            "files": info["files"]}


# ------------------------------------------------------------------------------------------------ requests
def _channel(name: str, uri: str) -> dict:
    return {"ChannelName": name, "InputMode": "File", "CompressionType": "None",
            "DataSource": {"S3DataSource": {"S3DataType": "S3Prefix", "S3Uri": uri,
                                            "S3DataDistributionType": "FullyReplicated"}}}


def _hp(v) -> str:
    """A hyperparameter value: a JSON string (the SageMaker SDK's convention; the toolkit decodes it)."""
    return json.dumps(v, sort_keys=True, separators=(",", ":"))


def deadline_for(max_runtime_s: int) -> int:
    """When the entry stops training (s after start): leaves the save + evaluate margin inside MaxRuntimeInSeconds."""
    return max(60, int(max_runtime_s) - max(240, int(max_runtime_s) // 5))


def job_request(*, name: str, run: str, candidate: str, campaign: str, instance: str, spot: bool, max_minutes: int,
                code: dict, base: dict, dataset: dict | None, config: dict, mode: str = "train",
                adapter: dict | None = None, min_p: float = 0.85, deadline_s: int | None = None,
                image: str = C.IMAGE, role_arn: str = C.ROLE_ARN, extra_hp: dict | None = None,
                bucket: str = C.BUCKET) -> dict:
    """The CreateTrainingJob request (backend `sagemaker-job`). Every hyperparameter is a string (JSON-encoded)."""
    C.image_parts(image)
    if mode not in ("train", "eval"):
        raise SubmitError(f"mode {mode!r}: want train or eval")
    if mode == "eval" and not adapter:
        raise SubmitError("an eval job needs the adapter channel")
    runtime = int(max_minutes) * 60
    if runtime < 300:
        raise SubmitError("max_minutes: want >= 5")
    chans = [_channel("code", code["uri"]), _channel("base", base["uri"])]
    if dataset:
        chans.append(_channel("dataset", dataset["uri"]))
    if adapter:
        chans.append(_channel("adapter", adapter["uri"]))
    hp = {"sagemaker_program": code["program"],
          "sagemaker_submit_directory": f"{CHANNEL_ROOT}/code/sourcedir.tar.gz",
          "sagemaker_region": C.REGION, "sagemaker_container_log_level": 20,
          "config": json.dumps(config, sort_keys=True, separators=(",", ":")), "mode": mode,
          "deadline_s": int(deadline_s if deadline_s is not None else deadline_for(runtime)), "min_p": float(min_p),
          "base_sha256": base["sha256"], "dataset_sha256": (dataset or {}).get("sha256", ""),
          **({"adapter_sha256": adapter["sha256"]} if adapter else {}), **(extra_hp or {})}
    hps = {k: _hp(v) for k, v in hp.items()}
    if any(len(v) > 2500 for v in hps.values()):
        raise SubmitError("a hyperparameter is longer than SageMaker's 2500 characters")
    stop = {"MaxRuntimeInSeconds": runtime}
    req = {
        "TrainingJobName": name,
        "RoleArn": role_arn,
        "AlgorithmSpecification": {"TrainingImage": image, "TrainingInputMode": "File",
                                   "EnableSageMakerMetricsTimeSeries": False},
        "HyperParameters": hps,
        "InputDataConfig": chans,
        "OutputDataConfig": {"S3OutputPath": C.s3_uri(f"{C.PREFIX}jobs/", bucket)},
        "ResourceConfig": {"InstanceType": instance, "InstanceCount": 1, "VolumeSizeInGB": C.VOLUME_GB},
        "StoppingCondition": stop,
        "EnableNetworkIsolation": True,
        "EnableManagedSpotTraining": bool(spot),
        "Environment": {"JH_VLM_SAGEMAKER": "1", "PYTHONDONTWRITEBYTECODE": "1"},
        "Tags": C.tags(campaign, run, candidate, {"jh:mode": mode}),
    }
    if spot:
        stop["MaxWaitTimeInSeconds"] = runtime + min(runtime, 3600)   # waiting for capacity is not billed
        req["CheckpointConfig"] = {"S3Uri": C.s3_uri(C.job_prefix(name) + "checkpoints/", bucket),
                                   "LocalPath": "/opt/ml/checkpoints"}
    return req


SERVERLESS_HP_ENUMS = {"lora_rank": (8, 16, 32, 64, 128), "lora_alpha": (16, 32, 64, 128, 256),
                       "global_batch_size": (128, 256, 512, 1024)}


def _snap(v: int, allowed: tuple) -> int:
    return min(allowed, key=lambda a: (abs(a - v), a))


def recipe_from_hub(describe: dict, recipe_name: str = C.SERVERLESS["recipe"]) -> dict:
    """{"arn", "version", "recipe", "sequence_length"} from a DescribeHubContent answer (or a saved hub document wrapped
    as {"HubContentArn", "HubContentVersion", "HubContentDocument"}); SubmitError if the recipe is missing or not
    SFT + LoRA FineTuning."""
    doc = describe.get("HubContentDocument", {})
    doc = json.loads(doc) if isinstance(doc, str) else doc
    arn, ver = describe.get("HubContentArn", ""), describe.get("HubContentVersion", "")
    if not arn or not ver:
        raise SubmitError("hub content has no ARN or version")
    rs = [r for r in doc.get("RecipeCollection", []) if r.get("Name") == recipe_name]
    if not rs:
        raise SubmitError(f"hub content {arn} has no recipe {recipe_name}")
    r = rs[0]
    if (r.get("Type") != "FineTuning" or r.get("CustomizationTechnique") != C.SERVERLESS["technique"]
            or r.get("Peft") != C.SERVERLESS["peft"]):
        raise SubmitError(f"recipe {recipe_name} is not FineTuning SFT/LORA")
    return {"arn": arn, "version": ver, "recipe": recipe_name, "sequence_length": r.get("SequenceLength"),
            "metering": r.get("ServerlessMeteringType")}


def serverless_request(*, name: str, run: str, candidate: str, campaign: str, recipe: dict, train_uri: str,
                       validation_uri: str, config: dict, role_arn: str | None = None, bucket: str = C.BUCKET,
                       model: str | None = None, extra_hp: dict | None = None) -> dict:
    """The CreateTrainingJob request for `sagemaker-serverless` (ServerlessJobConfig FineTuning SFT/LoRA on a hub VLM),
    like agent-core's `_sagemaker_request`: no ResourceConfig, no image, a model package group for the result.
    `model`: a C.SERVERLESS_MODELS name (None = C.SERVERLESS); its role and hyperparameter enums apply. `extra_hp`:
    further recipe override params (e.g. dataset_max_len), sent as strings."""
    sm = C.serverless_model(model)
    role_arn = role_arn or sm.get("role_arn", C.ROLE_ARN)
    en = sm.get("hp_enums", SERVERLESS_HP_ENUMS)
    m = config["model"]
    hp = {"learning_rate": float(m["lr"]), "max_epochs": int(m["epochs"]),
          "lora_rank": _snap(int(m["lora_r"]), en["lora_rank"]),
          "lora_alpha": _snap(int(m["lora_alpha"]), en["lora_alpha"]),
          "global_batch_size": _snap(int(m["batch"]), en["global_batch_size"]), **(extra_hp or {})}
    sjc = {"JobType": "FineTuning", "BaseModelArn": recipe["arn"], "CustomizationTechnique": sm["technique"],
           "Peft": sm["peft"]}
    if recipe.get("sequence_length"):
        sjc["SequenceLength"] = recipe["sequence_length"]
    return {
        "TrainingJobName": name,
        "RoleArn": role_arn,
        "InputDataConfig": [_channel("train", train_uri), _channel("validation", validation_uri)],
        "OutputDataConfig": {"S3OutputPath": C.s3_uri(f"{C.PREFIX}jobs/", bucket)},
        "StoppingCondition": {"MaxRuntimeInSeconds": sm["max_runtime_s"]},
        "ServerlessJobConfig": sjc,
        "ModelPackageConfig": {"ModelPackageGroupArn":
                               f"arn:aws:sagemaker:{C.REGION}:{C.ACCOUNT}:model-package-group/{sm['package_group']}"},
        "HyperParameters": {k: str(v) for k, v in hp.items()},
        "Tags": C.tags(campaign, run, candidate, {"jh:mode": "train", "jh:backend": "sagemaker-serverless"}),
    }


def plan_job(*, run: str, candidate: str, campaign: str, code: dict, base: dict, dataset: dict | None, config: dict,
             key: dict, mode: str = "train", adapter: dict | None = None, digest: str | None = None,
             attempt: int = 0, pricing_client=None, max_minutes: int | None = None, **kw) -> dict:
    """A plan: the request plus what preflight checks it against. `key` is the exam's normalised `vlm` block (its
    `train` caps); the job name is deterministic in (config, base, dataset, adapter, code, mode, attempt)."""
    t = key["train"]
    if t["backend"] != "sagemaker-job":
        raise SubmitError(f"plan_job builds sagemaker-job requests; the key says {t['backend']}")
    digest = digest or C.job_digest(json.dumps(config, sort_keys=True), base["sha256"], (dataset or {}).get("sha256"),
                                    (adapter or {}).get("sha256"), code["sha256"], mode, attempt)
    name = C.job_name(run, candidate, digest, mode)
    pr = C.price_info(t["instance"], pricing_client)
    req = job_request(name=name, run=run, candidate=candidate, campaign=campaign, instance=t["instance"],
                      spot=t["spot"], max_minutes=int(max_minutes or t["max_minutes"]), code=code, base=base,
                      dataset=dataset, config=config, mode=mode, adapter=adapter,
                      min_p=config.get("settle", {}).get("min_p", 0.85), **kw)
    expect = {"code": code["sha256"], "base": base["sha256"]}
    if dataset:
        expect["dataset"] = dataset["sha256"]
    if adapter:
        expect["adapter"] = adapter["sha256"]
    return {"backend": "sagemaker-job", "name": name, "request": req, "max_usd": float(t["max_usd_per_candidate"]),
            "price": pr, "expect": expect, "run": run, "candidate": candidate, "campaign": campaign, "mode": mode}


def plan_serverless(*, run: str, candidate: str, campaign: str, recipe: dict, train: dict, validation: dict,
                    config: dict, key: dict, attempt: int = 0, model: str | None = None,
                    est_tokens: int | None = None, max_usd: float | None = None,
                    extra_hp: dict | None = None) -> dict:
    """A `sagemaker-serverless` plan. Token-metered: the worst case is `est_tokens` (the caller's upper estimate of
    tokens per epoch, images included) x epochs x the pinned per-token price x SERVERLESS_SAFETY; with no price or no
    estimate it is unknown and preflight refuses (fail closed). `model`: a C.SERVERLESS_MODELS name (None = the
    original C.SERVERLESS, whose digest and name are unchanged). D101: `max_usd` None with the key's
    `max_usd_per_candidate` None (the probe without --max-usd) = no dollar cap: preflight skips the worst-case check."""
    cap = key["train"].get("max_usd_per_candidate") if max_usd is None else max_usd
    parts = [json.dumps(config, sort_keys=True), recipe["arn"], train["sha256"], validation["sha256"], "serverless",
             attempt]
    if model is not None or extra_hp:
        parts += [model, json.dumps(extra_hp or {}, sort_keys=True)]
    digest = C.job_digest(*parts)
    name = C.job_name(run, candidate, digest, "train")
    req = serverless_request(name=name, run=run, candidate=candidate, campaign=campaign, recipe=recipe,
                             train_uri=train["uri"], validation_uri=validation["uri"], config=config, model=model,
                             extra_hp=extra_hp)
    plan = {"backend": "sagemaker-serverless", "name": name, "request": req,
            "max_usd": None if cap is None else float(cap),
            "price": {"usd_h": None, "per_token": C.serverless_token_price(recipe["arn"])},
            "expect": {"train": train["sha256"], "validation": validation["sha256"]}, "run": run,
            "candidate": candidate, "campaign": campaign, "mode": "train"}
    if model is not None:
        plan["serverless_model"] = model
    if est_tokens is not None:
        plan["est_tokens"] = int(est_tokens)
    return plan


SERVERLESS_SAFETY = 2.0     # the token estimate is ours, the count is the service's: budget twice the estimate


# ------------------------------------------------------------------------------------------------ preflight
def _object_key(uri: str, channel: str) -> tuple[str, str]:
    b, k = C.s3_parts(uri)
    return b, (k + "sourcedir.tar.gz" if channel == "code" else k)


def _quota(sq, instance: str, spot: bool) -> float | None:
    want = f"{instance} for {'spot ' if spot else ''}training job usage"
    kw = {"ServiceCode": "sagemaker", "MaxResults": 100}
    for _ in range(50):
        r = sq.list_service_quotas(**kw)
        for q in r.get("Quotas", []):
            if q.get("QuotaName") == want:
                return float(q.get("Value", 0))
        if not r.get("NextToken"):
            return None
        kw["NextToken"] = r["NextToken"]
    return None


def _active_ours(sm, instance: str, spot: bool) -> list[str]:
    """Our active jobs (jh-vlm-*) on this instance type that count against the same quota (spot and on-demand
    training quotas are separate)."""
    out = []
    for status in ACTIVE:
        kw = {"StatusEquals": status, "NameContains": C.NAME_PREFIX, "MaxResults": 100}
        for _ in range(20):
            r = sm.list_training_jobs(**kw)
            for s in r.get("TrainingJobSummaries", []):
                n = s.get("TrainingJobName", "")
                if n.startswith(C.NAME_PREFIX):
                    d = sm.describe_training_job(TrainingJobName=n)
                    if (d.get("ResourceConfig", {}).get("InstanceType") == instance
                            and bool(d.get("EnableManagedSpotTraining")) == spot):
                        out.append(n)
            if not r.get("NextToken"):
                break
            kw["NextToken"] = r["NextToken"]
    return sorted(set(out))


def job_exists(sm, name: str) -> dict | None:
    try:
        return sm.describe_training_job(TrainingJobName=name)
    except Exception as e:  # noqa: BLE001
        if C.is_not_found(e):
            return None
        raise


def worst_case_usd(plan: dict) -> float | None:
    req = plan["request"]
    if plan["backend"] == "sagemaker-serverless":
        per, est = (plan.get("price") or {}).get("per_token"), plan.get("est_tokens")
        if not per or not est:
            return None
        epochs = int(req.get("HyperParameters", {}).get("max_epochs", "1"))
        return est * max(1, epochs) * float(per) * SERVERLESS_SAFETY
    usd_h = (plan.get("price") or {}).get("usd_h")
    if plan["backend"] != "sagemaker-job" or not usd_h:
        return None
    return req["StoppingCondition"]["MaxRuntimeInSeconds"] / 3600.0 * float(usd_h)


def preflight(plan: dict, cl) -> list[str]:
    """Read-only checks; the list of problems ([] = go). Role and trust, every input object present with the expected
    sha256 metadata, the image digest pullable, the job name unused, the instance quota > 0 and not used up by our own
    active jobs, and the worst case (MaxRuntimeInSeconds x price) within the candidate's cap. Fail closed: a check
    that errors is a problem."""
    from vlm.sm import role as R
    req, probs = plan["request"], []

    def check(what, fn):
        try:
            fn()
        except Exception as e:  # noqa: BLE001 - any failed check is a refusal
            probs.append(f"{what}: {C.error_code(e)}: {e}")

    def role():
        name = req["RoleArn"].rsplit("/", 1)[-1]
        st = R.show(cl.iam, name)
        if st and st["arn"] != req["RoleArn"]:
            probs.append(f"role ARN {st['arn']} != {req['RoleArn']}")
        probs.extend(R.problems(st, name))
    check("role", role)

    def inputs():
        for ch in req["InputDataConfig"]:
            cname = ch["ChannelName"]
            b, k = _object_key(ch["DataSource"]["S3DataSource"]["S3Uri"], cname)
            want = plan.get("expect", {}).get(cname)
            try:
                h = cl.s3.head_object(Bucket=b, Key=k)
            except Exception as e:  # noqa: BLE001
                probs.append(f"input {cname}: s3://{b}/{k} {'missing' if C.is_not_found(e) else C.error_code(e)}")
                continue
            have = (h.get("Metadata") or {}).get("sha256")
            if want and have != want:
                probs.append(f"input {cname}: s3://{b}/{k} sha256 {have!r} != expected {want}")
            if want and want not in k:
                probs.append(f"input {cname}: key {k} is not content-addressed by {want}")
    check("inputs", inputs)

    if plan["backend"] == "sagemaker-job":
        def image():
            reg, region, repo, digest = C.image_parts(req["AlgorithmSpecification"]["TrainingImage"])
            r = cl.ecr.describe_images(registryId=reg, repositoryName=repo, imageIds=[{"imageDigest": digest}])
            if not r.get("imageDetails"):
                probs.append(f"image {digest} not found in {reg}/{repo}")
        check("image", image)

        def quota():
            rc = req["ResourceConfig"]
            spot = bool(req.get("EnableManagedSpotTraining"))
            q = _quota(cl.service_quotas, rc["InstanceType"], spot)
            if not q or q <= 0:
                probs.append(f"quota for {rc['InstanceType']} {'spot ' if spot else ''}training is {q} (never request "
                             f"an increase; pick an instance with quota)")
                return
            busy = _active_ours(cl.sagemaker, rc["InstanceType"], spot)
            if len(busy) >= q:
                probs.append(f"quota {q:g} for {rc['InstanceType']} is used by our active jobs {busy}")
        check("quota", quota)
        if req["StoppingCondition"].get("MaxWaitTimeInSeconds", 1 << 30) < req["StoppingCondition"]["MaxRuntimeInSeconds"]:
            probs.append("spot MaxWaitTimeInSeconds < MaxRuntimeInSeconds")
        if not req.get("EnableNetworkIsolation"):
            probs.append("network isolation is off")
    else:
        def hub():
            m = C.serverless_model(plan.get("serverless_model"))
            d = cl.sagemaker.describe_hub_content(HubName=m["hub"], HubContentType="Model", HubContentName=m["model"])
            r = recipe_from_hub(d, m["recipe"])
            if r["arn"] != req["ServerlessJobConfig"]["BaseModelArn"]:
                probs.append(f"hub model is now {r['arn']}, the request has {req['ServerlessJobConfig']['BaseModelArn']}")
        check("hub", hub)

    usd = worst_case_usd(plan)
    if "max_usd" in plan and plan["max_usd"] is None:
        pass                      # D101: a plan made without a dollar cap (serverless probe); time bounds still apply
    elif usd is None:
        probs.append(f"price unknown for {plan['backend']} (fail closed: no price, no job)")
    elif plan.get("max_usd") is None or usd > float(plan["max_usd"]) + 1e-9:
        how = (f"{plan.get('est_tokens')} tokens x epochs x ${plan['price'].get('per_token')}/token x {SERVERLESS_SAFETY}"
               if plan["backend"] == "sagemaker-serverless" else
               f"MaxRuntimeInSeconds x ${plan['price']['usd_h']}/h")
        probs.append(f"worst case ${usd:.2f} ({how}) exceeds the cap ${plan.get('max_usd')}")

    def unused():
        if job_exists(cl.sagemaker, req["TrainingJobName"]) is not None:
            probs.append(f"job {req['TrainingJobName']} already exists")
    check("job name", unused)
    return probs


# ------------------------------------------------------------------------------------------------ submit
def _claim(cl, plan: dict, bucket: str) -> None:
    """jobs/<name>/request.json, written once (If-None-Match). An existing claim must be this same request."""
    key = C.job_prefix(plan["name"]) + "request.json"
    body = json.dumps({"plan": plan, "claimed": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())},
                      sort_keys=True, indent=1, default=str).encode()
    try:
        cl.s3.put_object(Bucket=bucket, Key=key, Body=body, ContentType="application/json", IfNoneMatch="*")
    except Exception as e:  # noqa: BLE001
        if C.error_code(e) not in ("PreconditionFailed", "412", "ConditionalRequestConflict"):
            raise
        old = json.loads(cl.s3.get_object(Bucket=bucket, Key=key)["Body"].read())
        if old.get("plan", {}).get("request") != plan["request"]:
            raise SubmitError(f"s3://{bucket}/{key} claims a different request for {plan['name']}; refusing") from e


def submit(plan: dict, cl, bucket: str = C.BUCKET) -> dict:
    """Create the job once. Describe first: an existing job of this name is returned (never a second job). Then
    preflight (refuse on any problem), the claim, CreateTrainingJob (ResourceInUse = already submitted)."""
    name = plan["name"]
    have = job_exists(cl.sagemaker, name)
    if have is not None:
        log(f"{name}: already submitted ({have.get('TrainingJobStatus')})")
        return {"status": "exists", "name": name, "arn": have.get("TrainingJobArn"),
                "job_status": have.get("TrainingJobStatus")}
    probs = preflight(plan, cl)
    if probs:
        raise SubmitError(f"preflight refused {name}: " + "; ".join(probs))
    _claim(cl, plan, bucket)
    try:
        r = cl.sagemaker.create_training_job(**plan["request"])
    except Exception as e:  # noqa: BLE001
        if C.error_code(e) == "ResourceInUse":
            d = job_exists(cl.sagemaker, name) or {}
            return {"status": "exists", "name": name, "arn": d.get("TrainingJobArn"),
                    "job_status": d.get("TrainingJobStatus")}
        raise
    log(f"{name}: submitted")
    return {"status": "submitted", "name": name, "arn": r.get("TrainingJobArn")}


def wait(sm, name: str, deadline_s: float, poll_s: float = 30, stop_wait_s: float = 900,
         clock=time.monotonic, sleep=time.sleep) -> dict:
    """Poll DescribeTrainingJob until a terminal status or `deadline_s`; past the deadline StopTrainingJob and wait (at
    most `stop_wait_s`) for it to stop. Returns the last describe; `_jh` {"stopped_by_wait", "stop_timeout", "polls"}."""
    t0, polls, stopped = clock(), 0, False
    while True:
        d = sm.describe_training_job(TrainingJobName=name)
        polls += 1
        st = d.get("TrainingJobStatus")
        if st in TERMINAL:
            return {**d, "_jh": {"stopped_by_wait": stopped, "stop_timeout": False, "polls": polls}}
        if not stopped and clock() - t0 >= deadline_s:
            log(f"{name}: past the {deadline_s:.0f} s deadline ({st}); stopping")
            if st != "Stopping":
                try:
                    sm.stop_training_job(TrainingJobName=name)
                except Exception as e:  # noqa: BLE001
                    log(f"{name}: stop: {C.error_code(e)}: {e}")
            stopped, t_stop = True, clock()
        if stopped and clock() - t_stop >= stop_wait_s:
            return {**d, "_jh": {"stopped_by_wait": True, "stop_timeout": True, "polls": polls}}
        left = (deadline_s - (clock() - t0)) if not stopped else stop_wait_s - (clock() - t_stop)
        sleep(max(1.0, min(poll_s, left)))


def stop(sm, name: str) -> dict:
    d = sm.describe_training_job(TrainingJobName=name)
    if d.get("TrainingJobStatus") == "InProgress":
        sm.stop_training_job(TrainingJobName=name)
        return {"name": name, "stopping": True}
    return {"name": name, "stopping": False, "status": d.get("TrainingJobStatus")}


def meter(describe: dict, price_usd_h: float | None = None) -> dict:
    """What the job cost. sagemaker-job: usd = BillableTimeInSeconds x the on-demand price / 3600 (spot savings are
    already in the billable seconds). serverless: billable tokens; usd from a pinned per-token price or None
    (`metered: "tokens"`; a budget treats None as fail-closed)."""
    if describe.get("ServerlessJobConfig") or describe.get("ServerlessTrainingJobConfig"):
        cfg = describe.get("ServerlessJobConfig") or describe.get("ServerlessTrainingJobConfig")
        tok = describe.get("BillableTokenCount")
        if tok is None:
            tok = (describe.get("TrainingMetrics") or {}).get("BillableTokenCount")
        per = C.serverless_token_price(cfg.get("BaseModelArn", ""))
        return {"metered": "tokens", "billable_tokens": None if tok is None else int(tok),
                "usd": None if per is None or tok is None else int(tok) * per, "instance": None, "price_usd_h": None}
    rc = describe.get("ResourceConfig", {})
    inst = rc.get("InstanceType")
    if price_usd_h is None and inst in C.PRICES:
        price_usd_h = C.PRICES[inst]
    billable = int(describe.get("BillableTimeInSeconds") or 0)
    training = int(describe.get("TrainingTimeInSeconds") or 0)
    count = int(rc.get("InstanceCount") or 1)
    usd = None if price_usd_h is None else round(billable * count * float(price_usd_h) / 3600.0, 6)
    spot = bool(describe.get("EnableManagedSpotTraining"))
    return {"metered": "seconds", "billable_s": billable, "training_s": training, "instance": inst,
            "instance_count": count, "price_usd_h": price_usd_h, "usd": usd, "spot": spot,
            "spot_savings": round(1 - billable / training, 4) if spot and training else 0.0}


# ------------------------------------------------------------------------------------------------ CLI
def _jsonable(d: dict) -> dict:
    return json.loads(json.dumps(d, default=str))


def main(argv=None) -> int:
    import argparse
    ap = argparse.ArgumentParser(prog="python -m vlm.sm.submit")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for c in ("preflight", "submit"):
        p = sub.add_parser(c)
        p.add_argument("plan", help="a plan JSON (plan_job's output)")
        p.add_argument("--dry-run", action="store_true", help="print the request; no AWS write")
    p = sub.add_parser("wait")
    p.add_argument("name")
    p.add_argument("--deadline-s", type=float, required=True)
    p.add_argument("--poll-s", type=float, default=30)
    for c in ("stop", "meter", "describe"):
        sub.add_parser(c).add_argument("name")
    a = ap.parse_args(argv)
    cl = C.clients()
    if a.cmd in ("preflight", "submit"):
        plan = json.loads(Path(a.plan).read_text())
        if a.dry_run:
            print(json.dumps(plan["request"], indent=1, sort_keys=True))
            if a.cmd == "submit":
                return 0
        probs = preflight(plan, cl)
        if a.cmd == "preflight" or probs:
            print(json.dumps({"name": plan["name"], "problems": probs, "worst_case_usd": worst_case_usd(plan)}, indent=1))
            return 0 if not probs else 1
        print(json.dumps(submit(plan, cl), indent=1))
        return 0
    if a.cmd == "wait":
        d = wait(cl.sagemaker, a.name, a.deadline_s, a.poll_s)
        print(json.dumps({"status": d.get("TrainingJobStatus"), "jh": d.get("_jh"), "meter": meter(d)}, indent=1))
        return 0 if d.get("TrainingJobStatus") == "Completed" else 1
    if a.cmd == "stop":
        print(json.dumps(stop(cl.sagemaker, a.name)))
        return 0
    d = cl.sagemaker.describe_training_job(TrainingJobName=a.name)
    print(json.dumps(meter(d) if a.cmd == "meter" else _jsonable(d), indent=1, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
