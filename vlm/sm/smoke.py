"""The look skill's SageMaker plumbing smoke (D61): one tiny real job with the probe entry, end to end.

    AWS_PROFILE=example-sso python -m vlm.sm.smoke            # dry: build the plan, preflight, print; no job
    AWS_PROFILE=example-sso python -m vlm.sm.smoke --go       # role ensure, submit, wait, meter, finalize, register
        [--attempt N] [--instance ml.g5.xlarge] [--on-demand]  # another job name / instance / no managed spot

Fake base and dataset channels (a few bytes, under sagemaker/vlm/smoke/), the probe entry (vlm/sm/probe_entry.py),
ml.g6.xlarge managed spot, 10 minutes at most (worst case [cost]), campaign jh-vlm, run smoke-vlm-sm. The adapter the
probe writes is fake; it is registered like a real one under models/smoke-vlm-sm/vlm/.
"""
from __future__ import annotations

import copy
import json
import sys
import tempfile
from pathlib import Path

from vlm import key as K
from vlm.sm import config as C
from vlm.sm import finalize as FZ
from vlm.sm import role as R
from vlm.sm import submit as S

RUN, CAND, CAMPAIGN = "smoke-vlm-sm", "probe", C.CAMPAIGN_SMOKE
CODE = ["vlm/__init__.py", "vlm/key.py", "vlm/sm"]


def smoke_key(max_minutes: int = 10, max_usd: float = 1.0, instance: str = "ml.g6.xlarge", spot: bool = True) -> dict:
    k = copy.deepcopy(K.KEY_DEFAULTS)
    k["train"].update({"max_minutes": max_minutes, "max_usd_per_candidate": max_usd, "instance": instance,
                       "spot": spot})
    return k


def build(cl, attempt: int = 0, instance: str = "ml.g6.xlarge", spot: bool = True) -> dict:
    with tempfile.TemporaryDirectory(dir=S._tmpdir()) as td:
        b, d = Path(td) / "base", Path(td) / "data"
        b.mkdir()
        d.mkdir()
        (b / "README.txt").write_text("vlm-sm smoke: a stand-in for the base snapshot\n")
        (d / "train.jsonl").write_text('{"id": "0000000000000000", "q": "hand"}\n')
        (d / "holdback.jsonl").write_text("")
        base = S.upload_tar(b, "smoke", cl.s3)
        data = S.upload_tar(d, "smoke", cl.s3)
    code = S.upload_code(CODE, "vlm.sm.probe_entry", cl.s3)
    cfg = K.check_config({}, smoke_key())
    return S.plan_job(run=RUN, candidate=CAND, campaign=CAMPAIGN, code=code, base=base, dataset=data, config=cfg,
                      key=smoke_key(instance=instance, spot=spot), attempt=attempt, pricing_client=cl.pricing)


def main(argv=None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    go = "--go" in args
    attempt = int(args[args.index("--attempt") + 1]) if "--attempt" in args else 0
    cl = C.clients()
    if go:
        print(json.dumps({"role": R.ensure(cl.iam)}, indent=1), flush=True)
    instance = args[args.index("--instance") + 1] if "--instance" in args else "ml.g6.xlarge"
    plan = build(cl, attempt, instance, spot="--on-demand" not in args)
    probs = S.preflight(plan, cl)
    print(json.dumps({"name": plan["name"], "request": plan["request"], "problems": probs,
                      "worst_case_usd": S.worst_case_usd(plan)}, indent=1, default=str), flush=True)
    if not go or probs:
        return 0 if not probs else 1
    print(json.dumps(S.submit(plan, cl)), flush=True)
    d = S.wait(cl.sagemaker, plan["name"], 2400, poll_s=20)
    m = S.meter(d, plan["price"]["usd_h"])
    out = {"status": d.get("TrainingJobStatus"), "secondary": d.get("SecondaryStatus"),
           "failure": d.get("FailureReason"), "meter": m, "jh": d.get("_jh"),
           "transitions": d.get("SecondaryStatusTransitions")}
    print(json.dumps(out, indent=1, default=str), flush=True)
    if d.get("TrainingJobStatus") != "Completed":
        from vlm.sm import register as RG
        RG.record_job(RG.job_record(d, m, plan=plan))
        return 1
    cfg_sha = K.config_sha(json.loads(json.loads(plan["request"]["HyperParameters"]["config"])), plan["expect"]["base"])
    rec = FZ.finalize(d, cl, run=RUN, cfg_sha=cfg_sha, plan=plan, price_usd_h=plan["price"]["usd_h"])
    print(json.dumps({"stored": rec["path"], "sha256": rec["sha256"], "archive": rec.get("archive_uri"),
                      "probe": {k: (rec.get("metrics") or {}).get(k) for k in
                                ("channel_sha_ok", "network", "gpu", "hyperparameters_all_strings", "argv")}},
                     indent=1, default=str), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
