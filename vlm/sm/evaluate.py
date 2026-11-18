"""Eval-only look-skill jobs for a stored adapter, and the one-line summary of an evaluate.json (D61).

    from vlm.sm import evaluate as EV
    plan = EV.plan_eval(run=..., candidate=..., campaign=..., code=code, base=base, dataset=data, stored=ckpt_rec,
                        config=cfg, key=exam_vlm_key)     # mode=eval, channel `adapter` = the archive copy
    out = EV.run_eval(plan, cl, deadline_s)           # submit, wait, meter, fetch evaluate.json, record the job
    EV.summary(evaluate_json)                         # "n=420 agree=0.812 | monitor n=200 agree=0.850 ... | p95 23 ms"

    python -m vlm.sm.evaluate summary evaluate.json
"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

from vlm.sm import config as C
from vlm.sm import submit as S

_AGREE = ("agreement", "balanced_accuracy", "bacc", "accuracy", "acc")
_SHARE = ("answered_share", "share_at_min_p", "share_confident", "coverage")
_SHARE_AGREE = ("answered_agreement", "agreement_at_min_p", "confident_agreement")


def _first(d: dict, names):
    for n in names:
        v = d.get(n) if isinstance(d, dict) else None
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            return float(v)
    return None


def _per_question(ev: dict) -> dict:
    for k in ("questions", "per_question", "by_question"):
        v = ev.get(k)
        if isinstance(v, dict):
            return v
    return {}


def summary(ev: dict | None) -> str:
    """The one-line numbers of an evaluate.json: overall n/agreement, per question n, agreement (with the target's
    argmax, or balanced accuracy), the share answered at p >= min_p and its agreement, gt accuracy, the enabled
    questions and the latency p50/p95. Tolerant of missing fields (prints what is there)."""
    if not isinstance(ev, dict):
        return "no evaluate.json"
    parts = []
    qs = _per_question(ev)
    tuned = ev.get("tuned") if isinstance(ev.get("tuned"), dict) else None
    if not qs and tuned:
        qs = _per_question(tuned)
    n_all = sum(int(v.get("n", 0) or 0) for v in qs.values() if isinstance(v, dict))
    head = f"n={int(ev.get('n', n_all) or 0)}"
    a = _first(ev, _AGREE) if _first(ev, _AGREE) is not None else (_first(tuned, _AGREE) if tuned else None)
    if a is not None:
        head += f" agree={a:.3f}"
    parts.append(head)
    for q in sorted(qs):
        v = qs[q]
        if not isinstance(v, dict):
            continue
        s = f"{q} n={int(v.get('n', 0) or 0)}"
        x = _first(v, _AGREE)
        if x is not None:
            s += f" agree={x:.3f}"
        sh, sa = _first(v, _SHARE), _first(v, _SHARE_AGREE)
        if sh is not None:
            s += f" ans={sh:.2f}" + (f"@{sa:.3f}" if sa is not None else "")
        g = _first(v, ("gt_accuracy", "gt_acc"))
        if g is not None:
            s += f" gt={g:.3f}"
        parts.append(s)
    en = ev.get("enabled")
    if isinstance(en, (list, dict)):
        parts.append("enabled=[" + ",".join(sorted(en)) + "]")
    lat = ev.get("latency_ms") or ev.get("latency") or {}
    if isinstance(lat, dict) and (lat.get("p50") is not None or lat.get("p95") is not None):
        parts.append(f"p50/p95 {lat.get('p50')}/{lat.get('p95')} ms")
    return " | ".join(parts)


def adapter_input(stored: dict) -> dict:
    """The `adapter` channel of a stored adapter: its archive copy (models/<run>/vlm/<cfg16>/<sha256>)."""
    uri = stored.get("archive_uri") or C.s3_uri(C.model_key(stored["run"], stored["cfg_sha"], stored["sha256"]))
    return {"uri": uri, "sha256": stored["sha256"]}


def plan_eval(*, run: str, candidate: str, campaign: str, code: dict, base: dict, dataset: dict, stored: dict,
              config: dict, key: dict, **kw) -> dict:
    return S.plan_job(run=run, candidate=candidate, campaign=campaign, code=code, base=base, dataset=dataset,
                      config=config, key=key, mode="eval", adapter=adapter_input(stored), **kw)


def wait_budget(plan: dict) -> float:
    """How long our side waits for a job: its runtime cap, the spot wait, and 10 min for provisioning/upload."""
    sc = plan["request"]["StoppingCondition"]
    return float(max(sc["MaxRuntimeInSeconds"], sc.get("MaxWaitTimeInSeconds", 0)) + 600)


def run_eval(plan: dict, cl, deadline_s: float | None = None, poll_s: float = 30, **wait_kw) -> dict:
    """Submit (idempotent), wait (bounded), meter, fetch evaluate.json and metrics.json, record the job in jobs.jsonl.
    -> {"job": record, "evaluate", "metrics", "summary"}; a job that did not complete returns evaluate None."""
    from vlm.sm import finalize as F
    from vlm.sm import register as RG
    S.submit(plan, cl)
    d = S.wait(cl.sagemaker, plan["name"], deadline_s or wait_budget(plan), poll_s, **wait_kw)
    m = S.meter(d, (plan.get("price") or {}).get("usd_h"))
    ev = metrics = None
    if d.get("TrainingJobStatus") == "Completed":
        with tempfile.TemporaryDirectory(dir=S._tmpdir()) as td:
            out = F.fetch_outputs(d, cl.s3, td, require_adapter=False)
            ev, metrics = out["evaluate"], out["metrics"]
    job = RG.record_job({**RG.job_record(d, m, plan=plan, evaluate=ev),
                         "adapter_sha256": plan.get("expect", {}).get("adapter")})
    return {"job": job, "evaluate": ev, "metrics": metrics, "summary": summary(ev), "meter": m}


def main(argv=None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) != 2 or args[0] != "summary":
        print("usage: python -m vlm.sm.evaluate summary EVALUATE.json", file=sys.stderr)
        return 2
    print(summary(json.loads(Path(args[1]).read_text())))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
