"""The serverless IMAGE probe (D61, research step 4): does SageMaker serverless customization (SFT + LoRA on a hub VLM)
accept image rows? Builds a tiny SFT set from TRAIN examples of a vlm dataset, in the verl multi-turn SFT format the
recipe reads (verl 0.7 MultiTurnSFTDataset: `messages` + `images`, one `<image>` placeholder per image, images as
dicts qwen_vl_utils.fetch_image understands: {"image": "data:image/jpeg;base64,..."}, the stored JPEG bytes exactly),
uploads it content-addressed under sagemaker/vlm/serverless-probe/, and submits ONE job.

    python -m vlm.sm.serverless_probe build DATASET_DIR OUT_DIR [--train 64 --val 16]   # local only, no AWS
    python -m vlm.sm.serverless_probe go DATASET_DIR OUT_DIR --model qwen3-5-4b [--wait-min 60] [--max-usd X]

Row: {"messages": [{"role": "user", "content": "<image>" x len(cams) + "\\n" + vlm.key.prompt(q, ctx, cams)},
                   {"role": "assistant", "content": <the target's argmax letter>}],
      "images": [{"image": "data:image/jpeg;base64,<the frame>"}, ...]  (cams in vlm.key.CAMS order)}
The recipe's global_batch_size is at least 64 and verl drops the last partial batch, so fewer than 64 train rows would
be zero optimizer steps (no image is ever read): the probe uses 64 train rows (C.SERVERLESS_MODELS[..]["min_train_rows"]).
"""
from __future__ import annotations

import base64
import hashlib
import json
import sys
import time
from pathlib import Path

from vlm import key as K
from vlm.sm import config as C

PROBE_PREFIX = f"{C.PREFIX}serverless-probe/"
RUN = "smoke-vlm-probe"
PROBE_CFG = {"model": {"lr": 1e-4, "epochs": 1, "lora_r": 8, "lora_alpha": 16, "batch": 64}}
TOKENS_PER_IMAGE_MAX = 400          # generous upper bound for a <= 256 px frame (32 px per merged token: ~48)
JOBS_LOG = Path("/data/jane-hegemon/vlm/jobs.jsonl")


def answer_letter(ex: dict) -> str:
    """The letter of the target's argmax (ties: the first choice in the question's order)."""
    opts = K.options(ex["q"])
    tgt = ex["target"]
    best = max(opts, key=lambda lc: (float(tgt.get(lc[1], 0.0)), -K.LETTERS.index(lc[0])))
    return best[0]


def row_of(ex: dict, dataset: Path) -> dict:
    cams = [c for c in K.CAMS if c in ex["images"]]
    imgs = []
    for c in cams:
        b = (Path(dataset) / ex["images"][c]).read_bytes()
        imgs.append({"image": "data:image/jpeg;base64," + base64.b64encode(b).decode()})
    text = "<image>" * len(cams) + "\n" + K.prompt(ex["q"], ex.get("ctx"), cams)
    return {"messages": [{"role": "user", "content": text}, {"role": "assistant", "content": answer_letter(ex)}],
            "images": imgs}


def pick(examples: list[dict], n: int) -> list[dict]:
    """n examples, deterministic: by id within each question, round-robin over questions (sorted)."""
    by: dict[str, list] = {}
    for e in sorted(examples, key=lambda e: e["id"]):
        if e.get("q") in K.QUESTIONS and K.QUESTIONS[e["q"]]["choices"] and "top" in e.get("images", {}):
            by.setdefault(e["q"], []).append(e)
    out, i = [], 0
    qs = sorted(by)
    while len(out) < n and any(i < len(by[q]) for q in qs):
        for q in qs:
            if i < len(by[q]) and len(out) < n:
                out.append(by[q][i])
        i += 1
    return out


def est_tokens(rows: list[dict]) -> int:
    """An upper estimate of the tokens in `rows`: text bytes / 2 (+ template) and TOKENS_PER_IMAGE_MAX per image."""
    t = 0
    for r in rows:
        text = sum(len(m["content"].encode()) for m in r["messages"])
        t += text // 2 + 64 + TOKENS_PER_IMAGE_MAX * len(r["images"])
    return t


def build(dataset, out, n_train: int = 64, n_val: int = 16) -> dict:
    """Write train-<sha>.jsonl / validation-<sha>.jsonl (TRAIN split rows only, disjoint) into `out`."""
    dataset, out = Path(dataset), Path(out)
    exs = [json.loads(line) for line in (dataset / "train.jsonl").read_text().splitlines() if line.strip()]
    chosen = pick(exs, n_train + n_val)
    if len(chosen) < n_train + n_val:
        raise ValueError(f"only {len(chosen)} usable train examples, want {n_train + n_val}")
    out.mkdir(parents=True, exist_ok=True)
    res = {"dataset": str(dataset), "files": {}}
    for split, part in (("train", chosen[:n_train]), ("validation", chosen[n_train:])):
        rows = [row_of(e, dataset) for e in part]
        body = "".join(json.dumps(r, sort_keys=True, separators=(",", ":")) + "\n" for r in rows).encode()
        sha = hashlib.sha256(body).hexdigest()
        p = out / f"{split}-{sha}.jsonl"
        p.write_bytes(body)
        res["files"][split] = {"path": str(p), "sha256": sha, "bytes": len(body), "rows": len(rows),
                               "images": sum(len(r["images"]) for r in rows), "est_tokens": est_tokens(rows),
                               "ids": [e["id"] for e in part], "questions": sorted({e["q"] for e in part})}
    return res


def ensure_package_group(sm, group: str) -> dict:
    """Create the model package group if absent (tagged); never modifies an existing one."""
    try:
        d = sm.describe_model_package_group(ModelPackageGroupName=group)
        return {"group": group, "arn": d.get("ModelPackageGroupArn"), "created": False}
    except Exception as e:  # noqa: BLE001
        if not (C.is_not_found(e) or "does not exist" in str(e)):
            raise
    r = sm.create_model_package_group(
        ModelPackageGroupName=group,
        ModelPackageGroupDescription="jane-hegemon look skill (D61): serverless customization outputs",
        Tags=C.tags(C.CAMPAIGN_SMOKE, RUN, "package-group"))
    return {"group": group, "arn": r.get("ModelPackageGroupArn"), "created": True}


def job_logs(logs, name: str, limit: int = 10000) -> list[str]:
    """Every CloudWatch line of the job's /aws/sagemaker/TrainingJobs streams (bounded)."""
    out = []
    streams = logs.describe_log_streams(logGroupName="/aws/sagemaker/TrainingJobs", logStreamNamePrefix=name,
                                        limit=50).get("logStreams", [])
    for s in streams:
        tok = None
        while len(out) < limit:
            kw = {"logGroupName": "/aws/sagemaker/TrainingJobs", "logStreamName": s["logStreamName"],
                  "startFromHead": True}
            if tok:
                kw["nextToken"] = tok
            r = logs.get_log_events(**kw)
            out += [f"{s['logStreamName']}\t{ev['message']}" for ev in r.get("events", [])]
            if r.get("nextForwardToken") == tok or not r.get("events"):
                break
            tok = r.get("nextForwardToken")
    return out


IMAGE_HINTS = ("image", "pixel_values", "grid_thw", "vision", "visual", "multi_modal", "<image>", "fetch_image",
               "processor")


def main(argv=None) -> int:
    import argparse
    from vlm.sm import role as R
    from vlm.sm import submit as S
    ap = argparse.ArgumentParser(prog="python -m vlm.sm.serverless_probe")
    ap.add_argument("cmd", choices=("build", "go"))
    ap.add_argument("dataset")
    ap.add_argument("out")
    ap.add_argument("--train", type=int, default=64)
    ap.add_argument("--val", type=int, default=16)
    ap.add_argument("--model", default="qwen3-5-4b", choices=sorted(C.SERVERLESS_MODELS))
    ap.add_argument("--wait-min", type=float, default=60)
    ap.add_argument("--max-usd", type=float, default=None,
                    help="optional dollar cap on the job's worst case (default: none, D101; --wait-min still bounds it)")
    ap.add_argument("--attempt", type=int, default=0)
    a = ap.parse_args(argv)
    built = build(a.dataset, a.out, a.train, a.val)
    print(json.dumps({k: {kk: vv for kk, vv in v.items() if kk != "ids"} for k, v in built["files"].items()},
                     indent=1))
    if a.cmd == "build":
        return 0
    cl = C.clients()
    m = C.serverless_model(a.model)
    ups = {}
    for split, f in built["files"].items():
        key = f"{PROBE_PREFIX}{split}-{f['sha256']}.jsonl"
        ups[split] = S.put_once(cl.s3, f["path"], key, f["sha256"])
    print(json.dumps(ups, indent=1))
    ens = R.ensure(cl.iam, m.get("role_arn", C.ROLE_ARN).rsplit("/", 1)[-1])
    print(json.dumps(ens, indent=1))
    if ens["changed"]:
        time.sleep(20)          # IAM propagation before SageMaker assumes a new/changed role
    print(json.dumps(ensure_package_group(cl.sagemaker, m["package_group"]), indent=1))
    hub = cl.sagemaker.describe_hub_content(HubName=m["hub"], HubContentType="Model", HubContentName=m["model"])
    rec = S.recipe_from_hub(hub, m["recipe"])
    if m.get("hub_version") and rec["version"] != m["hub_version"]:
        print(f"note: hub is at {rec['version']}, pinned {m['hub_version']}", file=sys.stderr)
    plan = S.plan_serverless(run=RUN, candidate=a.model, campaign=C.CAMPAIGN_SMOKE, recipe=rec, train=ups["train"],
                             validation=ups["validation"], config=PROBE_CFG, key={"train": {"max_usd_per_candidate": None}}, attempt=a.attempt,
                             model=a.model, est_tokens=sum(f["est_tokens"] for f in built["files"].values()),
                             max_usd=a.max_usd)
    out = Path(a.out)
    (out / "plan.json").write_text(json.dumps(plan, indent=1, sort_keys=True, default=str))
    sub = S.submit(plan, cl)
    print(json.dumps(sub, indent=1))
    t0 = time.time()
    d = S.wait(cl.sagemaker, plan["name"], a.wait_min * 60, poll_s=60, stop_wait_s=600)
    met = S.meter(d)
    (out / "describe.json").write_text(json.dumps(d, indent=1, default=str))
    import boto3  # the venv only
    logs = boto3.Session(profile_name=cl._profile, region_name=C.REGION).client("logs")
    lines = job_logs(logs, plan["name"])
    (out / "job.log").write_text("\n".join(lines) + "\n")
    hits = [ln for ln in lines if any(h in ln.lower() for h in IMAGE_HINTS)]
    (out / "image-lines.log").write_text("\n".join(hits) + "\n")
    rec_out = {"job": plan["name"], "kind": "train", "campaign": C.CAMPAIGN_SMOKE, "run": RUN, "usd": met.get("usd"),
               "billable_tokens": met.get("billable_tokens"), "backend": "sagemaker-serverless", "model": a.model,
               "status": d.get("TrainingJobStatus"), "failure": d.get("FailureReason"),
               "wall_s": round(time.time() - t0), "price_per_token": C.serverless_token_price(rec["arn"]),
               "price_source": C.SERVERLESS_PRICES_SOURCE}
    with JOBS_LOG.open("a") as fh:
        fh.write(json.dumps(rec_out, sort_keys=True) + "\n")
    print(json.dumps({**rec_out, "log_lines": len(lines), "image_lines": len(hits), "meter": met}, indent=1))
    return 0 if d.get("TrainingJobStatus") == "Completed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
