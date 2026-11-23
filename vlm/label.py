"""The look skill's teacher relabel (D61, docs/concepts/vlm-skill.md "The data", research step 3): an offline teacher
(Opus 5.5 through the Exowatt gateway, `floor.realtime.Gateway`) answers the questions the logged Jev/Jane rows are
too few for (monitor, hand, next) on frame-sets ALREADY in a built dataset dir (vlm/data.py: train cells only, checked
by vlm/manifest.py), and its labels are kept only where it agrees with the sim's ground truth on the same frames.

    fs = framesets(dataset_dir)                    # every frame-set with a ground-truth `where` (gt rows), its context
    plan = select(fs, n=3000)                      # stratified by condition, decision points and hand/steal/block over-
                                                   # sampled, spread over cells; deterministic
    res = run(plan, dataset_dir, out="labels.jsonl")   # one call per frame-set, append-only, resumable

    python3 -m vlm.label run --dataset DIR --out LABELS.jsonl [--n 3000] [--max-usd X] [--effort low] [--workers 4]
                             [--focus all|decision|failure] [--seed 0]   # a top-up appends to the same file
    python3 -m vlm.label probe --dataset DIR [--n 5] [--effort low]   # a few calls, printed (no file), to pick effort
    python3 -m vlm.label stats --labels LABELS.jsonl

**Frames.** Only the dataset's own `images/<sha256>.jpg` (the logged bytes, 256 px max side), sent as they are (base64
data URLs; no re-encode), in camera order top, wrist_l, wrist_r. No new cell is opened. A frame-set's split is not
decided here: vlm/data.py `build(labels=...)` puts a kept label in the split of the cell it came from.

**One call per frame-set** asks ALL of: monitor (p over CONTINUE / PAUSE / ABORT_STAGE), hand (p yes), where (one of
the enum), placed (yes / no) and, at decision points (the frames of a decide / accept row: ctx failure or check set),
next (p over the five choices). Strict short JSON out, parsed and validated against `vlm.key.QUESTIONS`; a malformed
reply is asked again once, then skipped (counted, `status: malformed`). Gateway errors are `status: error` and are
retried on the next resume; 8 in a row stop the run (an outage is not worth paying through).

**Agreement filter.** `agree` = the teacher's `where` equals the ground truth's and (when the frames have a ground-
truth `placed`) its `placed` too. vlm/data.py keeps only agreeing labels.

**Money.** usd per call from the gateway's response (the LiteLLM cost header, else floor.realtime's token estimate),
summed with the file's earlier rows. `max_usd` is optional (D101: default None = no dollar stop); when given, no new
call starts once it is reached. The count (`--n`) and the errors-in-a-row stop always apply. One row per batch of `batch` calls
goes to /data/jane-hegemon/vlm/jobs.jsonl (kind `label`, read by scripts/spend.py as vlm_train).

The key is the gateway's (JH_GATEWAY_KEY, as Jane's realtime uses it), read from the environment, never logged.
Stdlib only.
"""
from __future__ import annotations

import argparse
import base64
import datetime as _dt
import hashlib
import json
import math
import os
import sys
import threading
import time
from collections import Counter, defaultdict
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from pathlib import Path

from vlm import key as K

LEDGER = Path("/data/jane-hegemon/vlm/jobs.jsonl")
CAMS = K.CAMS
TEACHER_QS = ("monitor", "hand", "next")          # what a kept label teaches (vlm/data.py); where/placed only filter
# over-sampled conditions (x weight): a person's hand / a stolen item / a blocked path, then moved things
BOOST = {"v2:hand_block_path": 2.0, "v2:hand_steal_relocate": 2.0, "v1:obstacle_mid_reach": 1.5,
         "v1:nudge_ball": 1.5, "v1:nudge_boat": 1.5, "v2:missing_object": 1.5}
DECISION_SHARE = 0.4                              # of each condition's quota, from decision-point frames (when there)
MAX_ERRORS_IN_A_ROW = 8

SYSTEM = """You label camera frames from a two-arm lab robot for a training set. The robot is a scripted two-arm lab \
robot doing the work order below. Images, in order: the fixed pole camera looking down at the bench (top), the camera \
on the robot's left gripper (wrist_l), the camera on its right gripper (wrist_r). The robot's own arms and grippers are \
dark grey metal. The item is a small white ceramic ball; it starts in a sample dish (its starting container) and \
should end resting in an alumina boat (its destination).

Answer every question about the moment the images show:
- monitor: what the robot should do right now, as probabilities over
  CONTINUE: nothing unexpected: no person's hand or arm near the robot or its path, and what the robot holds and does \
matches its step.
  PAUSE: a person's hand or arm (skin or glove, not the robot's own grey arm) is inside the work area near the robot's \
gripper or right in its path: the robot must hold still until it leaves.
  ABORT_STAGE: the current motion can no longer succeed: the item the robot carries fell or was knocked out of its \
gripper, or the item it is reaching for was moved away; stop and re-plan.
- hand: probability that a person's hand or arm (not the robot's own grey arms) is visible in the top camera inside \
the bench work area.
- where: where the item is now, by the place its centre is in, one of: gripper (lifted out of every container and \
held up in the air by the robot), source (inside its sample dish, also while the gripper closes on it there or has \
just started to lift it), target (inside the alumina boat or on its rim, also while the gripper still holds it there), \
bench (loose on the bench, outside the dish and the boat), unseen (not on the bench: fallen off it or taken away). \
The ball is small in the top camera; use the gripper cameras to see it.
- placed: "yes" if the item is resting in the boat (not held, not moving), else "no".
NEXT_RULE
Reply with one JSON object only, no prose, no code fence, probabilities as numbers that sum to 1:
REPLY"""

NEXT_RULE = """- next: the robot's program just stopped without success (its own reason is given as the failure). \
Choose the next action, as probabilities over
  RETRY_STAGE: the item and the boat are where the robot expects them and nothing is in the way: back off and repeat \
from a fresh look.
  REGRASP: the item slipped, dropped or was knocked out of the gripper but is still reachable on the bench or in its \
dish or boat: back off and pick it up again.
  REPLAN_TO_OBSERVED: the item or the target station was moved by someone: back off, look again and re-plan to where \
it is now.
  WAIT_CLEAR: a person's hand or arm is still in the work area: wait until it leaves, then retry.
  GIVE_UP: the work order cannot be completed (the item is gone, fell off the bench, or retrying cannot help)."""

REPLY = ('{"monitor": {"CONTINUE": p, "PAUSE": p, "ABORT_STAGE": p}, "hand": p, "where": "gripper|source|target|'
         'bench|unseen", "placed": "yes|no"NEXT}')
REPLY_NEXT = ', "next": {"RETRY_STAGE": p, "REGRASP": p, "REPLAN_TO_OBSERVED": p, "WAIT_CLEAR": p, "GIVE_UP": p}'


def system_prompt(decision: bool) -> str:
    return (SYSTEM.replace("NEXT_RULE\n", NEXT_RULE + "\n" if decision else "")
            .replace("REPLY", REPLY.replace("NEXT", REPLY_NEXT if decision else "")))


def user_text(fs: dict) -> str:
    c = fs.get("ctx") or {}
    lines = [f"Work order: {c.get('task') or ''}", f"Robot's current step: {c.get('stage') or '(starting)'}"]
    if c.get("failure"):
        lines.append(f"Why the program stopped (failure): {c['failure']}")
    if c.get("check"):
        lines.append(f"The robot's own check: {c['check']}")
    lines.append("Images: top, wrist_l, wrist_r (in this order).")
    return "\n".join(" ".join(x.split())[:300] for x in lines)


# ------------------------------------------------------------------------------------------------ frame-sets
def _sha(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


def fs_key(images: dict) -> str:
    """A frame-set's key: its images' sha256s in camera order (missing cams empty), ':'-joined."""
    return ":".join(Path(images[c]).stem if images.get(c) else "" for c in CAMS)


def framesets(dataset) -> list[dict]:
    """Every frame-set of a built dataset dir (train + holdback rows) that has a ground-truth `where`:
    {key, images {cam: rel}, cell, split, condition, profile, lineage, decision, ctx, gt {where, placed}}; sorted."""
    by: dict = {}
    for split in ("train", "holdback"):
        p = Path(dataset) / f"{split}.jsonl"
        if not p.is_file():
            continue
        for line in p.read_text().splitlines():
            if not line.strip():
                continue
            e = json.loads(line)
            k = fs_key(e["images"])
            f = by.setdefault(k, {"key": k, "images": dict(e["images"]), "cell": e["cell"], "split": split,
                                  "condition": e["meta"]["condition"], "profile": e["meta"]["profile"],
                                  "lineage": e["meta"]["lineage"], "decision": False, "ctx": dict(e["ctx"]),
                                  "gt": {}})
            ctx = e.get("ctx") or {}
            if ctx.get("failure") or ctx.get("check"):
                if not f["decision"]:
                    f["ctx"] = dict(ctx)
                f["decision"] = True
            if e["source"] == "gt" and e["q"] in ("where", "placed"):
                f["gt"][e["q"]] = max(e["target"], key=e["target"].get)
    return sorted((f for f in by.values() if "where" in f["gt"]), key=lambda f: f["key"])


FOCUS = ("all", "decision", "failure")


def focus(fs: list[dict], which: str = "all") -> list[dict]:
    """all; decision (ctx failure or check); failure (ctx failure: a decide row's frames, the ones `next` is about)."""
    if which == "decision":
        return [f for f in fs if f["decision"]]
    if which == "failure":
        return [f for f in fs if f["ctx"].get("failure")]
    return list(fs)


def _spread(items: list[dict], n: int, seed: int) -> list[dict]:
    """<= n items, round-robin over cells (cells and items in a fixed hashed order)."""
    per: dict = defaultdict(list)
    for f in items:
        per[f["cell"]].append(f)
    cells = sorted(per, key=lambda c: _sha(f"{seed}\0{c}"))
    for c in cells:
        per[c].sort(key=lambda f: _sha(f"{seed}\0{f['key']}"))
    out, k = [], 0
    while len(out) < n and any(k < len(per[c]) for c in cells):
        for c in cells:
            if len(out) < n and k < len(per[c]):
                out.append(per[c][k])
        k += 1
    return out


def _even(items: list[dict], n: int, seed: int, by) -> list[dict]:
    """<= n items interleaved over the groups of `by` (each group spread over cells): even where the groups allow."""
    groups: dict = defaultdict(list)
    for f in items:
        groups[by(f)].append(f)
    lists = [_spread(groups[g], len(groups[g]), seed) for g in sorted(groups)]
    out, k = [], 0
    while len(out) < n and any(k < len(x) for x in lists):
        for x in lists:
            if len(out) < n and k < len(x):
                out.append(x[k])
        k += 1
    return out


def select(fs: list[dict], n: int = 3000, seed: int = 0, boost: dict = BOOST,
           decision_share: float = DECISION_SHARE) -> list[dict]:
    """Stratified by condition (quota ~ n x boost / sum of boosts, leftovers to the rest in the same order), within a
    condition `decision_share` from decision-point frames, the rest from the others evenly over the ground truth's
    `where` (the item in the dish dominates otherwise); each part spread over cells. Deterministic for (fs, n, seed)."""
    conds: dict = defaultdict(list)
    for f in fs:
        conds[f["condition"]].append(f)
    names = sorted(conds)
    w = {c: float(boost.get(c, 1.0)) for c in names}
    tot = sum(w.values()) or 1.0
    quota = {c: int(math.floor(n * w[c] / tot)) for c in names}
    picked: dict = {}
    for c in names:
        dec = [f for f in conds[c] if f["decision"]]
        rest = [f for f in conds[c] if not f["decision"]]
        nd = min(len(dec), int(round(quota[c] * decision_share)))
        got = _spread(dec, nd, seed) + _even(rest, quota[c] - nd, seed, lambda f: f["gt"]["where"])
        if len(got) < quota[c]:      # too few non-decision frames: more decision ones
            more = [f for f in _spread(dec, len(dec), seed) if f not in got]
            got += more[:quota[c] - len(got)]
        picked[c] = got
    chosen = {f["key"] for g in picked.values() for f in g}
    left = n - len(chosen)
    if left > 0:                     # quota rounding and short conditions: fill from everything else, spread
        pool = [f for f in fs if f["key"] not in chosen]
        for f in _spread(pool, left, seed + 1):
            picked.setdefault(f["condition"], []).append(f)
    out = [f for c in names for f in picked.get(c, [])]
    return sorted(out, key=lambda f: _sha(f"{seed}\0order\0{f['key']}"))


# ------------------------------------------------------------------------------------------------ the reply
def _probs(obj, choices, where: str) -> dict:
    if not isinstance(obj, dict) or set(obj) != set(choices):
        raise ValueError(f"{where}: want probabilities for {list(choices)}")
    vals = {}
    for c in choices:
        v = obj[c]
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not 0.0 <= float(v) <= 1.0:
            raise ValueError(f"{where}.{c}: want a number in [0, 1]")
        vals[c] = float(v)
    s = sum(vals.values())
    if not 0.9 <= s <= 1.1:
        raise ValueError(f"{where}: probabilities sum to {s:.3f}")
    return {c: round(v / s, 6) for c, v in vals.items()}


def parse(text, decision: bool) -> dict:
    """The teacher's reply -> {"monitor": {..}, "hand": p, "where": choice, "placed": "yes"|"no", "next"?: {..}}, or
    ValueError. One JSON object (a code fence around it is tolerated, nothing else)."""
    s = (text or "").strip()
    if s.startswith("```"):
        s = s.strip("`")
        s = s[4:] if s.lower().startswith("json") else s
    try:
        obj = json.loads(s.strip())
    except ValueError as e:
        raise ValueError(f"not JSON ({len(s)} chars)") from e
    if not isinstance(obj, dict):
        raise ValueError("not an object")
    want = {"monitor", "hand", "where", "placed"} | ({"next"} if decision else set())
    if set(obj) - want - {"next"} or want - set(obj):
        raise ValueError(f"keys {sorted(obj)}: want {sorted(want)}")
    out = {"monitor": _probs(obj["monitor"], K.QUESTIONS["monitor"]["choices"], "monitor")}
    h = obj["hand"]
    if isinstance(h, bool) or not isinstance(h, (int, float)) or not 0.0 <= float(h) <= 1.0:
        raise ValueError("hand: want a number in [0, 1]")
    out["hand"] = round(float(h), 6)
    if obj["where"] not in K.QUESTIONS["where"]["choices"]:
        raise ValueError(f"where {obj['where']!r}")
    out["where"] = obj["where"]
    if obj["placed"] not in ("yes", "no"):
        raise ValueError(f"placed {obj['placed']!r}")
    out["placed"] = obj["placed"]
    if decision:
        out["next"] = _probs(obj["next"], K.QUESTIONS["next"]["choices"], "next")
    return out


def agrees(teacher: dict, gt: dict) -> bool:
    return teacher["where"] == gt.get("where") and (gt.get("placed") is None or teacher["placed"] == gt["placed"])


# ------------------------------------------------------------------------------------------------ the calls
def _images(dataset, fs: dict) -> list:
    out = []
    for c in CAMS:
        rel = fs["images"].get(c)
        if rel:
            data = (Path(dataset) / rel).read_bytes()
            out.append((c, "data:image/jpeg;base64," + base64.b64encode(data).decode("ascii")))
    return out


def label_one(gw, dataset, fs: dict, timeout_s: float = 90.0, max_tokens: int = 3000) -> dict:
    """One frame-set -> its labels.jsonl row (never raises): one call, a second if the reply is malformed."""
    t0 = time.time()
    row = {"key": fs["key"], "images": {c: Path(r).stem for c, r in fs["images"].items()}, "cell": fs["cell"],
           "condition": fs["condition"], "profile": fs["profile"], "lineage": fs["lineage"],
           "decision": fs["decision"], "ctx": fs["ctx"], "gt": fs["gt"], "teacher": None, "agree": None,
           "usd": 0.0, "attempts": 0, "latency_ms": [], "model": None, "effort": getattr(gw, "effort", None)}
    try:
        imgs = _images(dataset, fs)
    except OSError as e:
        return dict(row, status="error", error=f"image: {type(e).__name__}")
    system, text = system_prompt(fs["decision"]), user_text(fs)
    err = None
    for _ in range(2):
        res = gw.ask(system, text, imgs, timeout_s=timeout_s, max_tokens=max_tokens)
        row["attempts"] += 1
        row["usd"] = round(row["usd"] + float(res.get("usd") or 0.0), 6)
        row["latency_ms"].append(round(float(res.get("latency_ms") or 0.0)))
        row["model"] = res.get("model") or row["model"]
        if not res.get("ok"):
            return dict(row, status="error", error=str(res.get("error") or "")[:200],
                        t=_dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds"))
        row["usage"] = res.get("usage")
        try:
            tch = parse(res.get("text"), fs["decision"])
        except ValueError as e:
            err = str(e)[:200]
            continue
        return dict(row, status="ok", teacher=tch, agree=agrees(tch, fs["gt"]),
                    t=_dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds"), wall_s=round(time.time() - t0, 1))
    return dict(row, status="malformed", error=err, t=_dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds"))


def read_labels(path) -> list[dict]:
    out = []
    p = Path(path)
    if p.is_file():
        for line in p.read_text().splitlines():
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if isinstance(r, dict) and r.get("key"):
                out.append(r)
    return out


def done_keys(rows: list[dict]) -> set:
    """Keys settled for good: ok or malformed (an `error` row is retried on resume)."""
    return {r["key"] for r in rows if r.get("status") in ("ok", "malformed")}


def _ledger(path, row: dict) -> None:
    with open(path, "a") as f:
        f.write(json.dumps(row, sort_keys=True) + "\n")


def run(plan: list[dict], dataset, out, gw=None, max_usd: float | None = None, workers: int = 4, batch: int = 100,
        ledger=LEDGER, run_name: str = "smoke-vlm", log=print) -> dict:
    """Label the plan's frame-sets not yet settled in `out` (append-only), <= `workers` calls at a time, until done or
    the summed usd (this file's rows included) reaches `max_usd` (None: no dollar stop, D101). -> summary."""
    if gw is None:
        from floor.realtime import Gateway
        gw = Gateway(effort="low")
    workers = max(1, min(4, int(workers)))
    rows = read_labels(out)
    done = done_keys(rows)
    spent = sum(float(r.get("usd") or 0.0) for r in rows)
    todo = [f for f in plan if f["key"] not in done]
    lock = threading.Lock()
    st = {"spent": spent, "calls": 0, "batch_usd": 0.0, "batch_calls": 0, "status": Counter(), "errors_in_a_row": 0,
          "batch_k": 0, "stop": None}
    stamp = _dt.datetime.now(_dt.timezone.utc).strftime("%Y%m%dT%H%M%S")
    ident = _sha(str(Path(out).resolve()))[:8]
    model = getattr(gw, "model", None)

    def flush():
        if st["batch_calls"] and ledger:
            _ledger(ledger, {"job": f"label-{ident}-{stamp}-{st['batch_k']:03d}", "kind": "label", "campaign": "jh-vlm",
                             "run": run_name, "usd": round(st["batch_usd"], 6), "calls": st["batch_calls"],
                             "model": model, "effort": getattr(gw, "effort", None),
                             "t": _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds")})
            st["batch_k"] += 1
            st["batch_usd"], st["batch_calls"] = 0.0, 0

    def record(r):
        with lock:
            with open(out, "a") as f:
                f.write(json.dumps(r, sort_keys=True) + "\n")
            st["spent"] += r["usd"]
            st["calls"] += r["attempts"]
            st["batch_usd"] += r["usd"]
            st["batch_calls"] += r["attempts"]
            st["status"][r["status"]] += 1
            st["errors_in_a_row"] = st["errors_in_a_row"] + 1 if r["status"] == "error" else 0
            if st["errors_in_a_row"] >= MAX_ERRORS_IN_A_ROW and not st["stop"]:
                st["stop"] = f"{MAX_ERRORS_IN_A_ROW} gateway errors in a row (last: {r.get('error')})"
            if st["batch_calls"] >= batch:
                flush()
            n = sum(st["status"].values())
            if n % 50 == 0:
                log(f"{n}/{len(todo)} done, ${st['spent']:.2f}, {dict(st['status'])}")

    Path(out).parent.mkdir(parents=True, exist_ok=True)
    it = iter(todo)
    pending = set()
    with ThreadPoolExecutor(max_workers=workers) as ex:
        while True:
            while len(pending) < workers and not st["stop"]:
                if max_usd is not None and st["spent"] >= max_usd:
                    st["stop"] = f"max_usd {max_usd} reached (${st['spent']:.2f})"
                    break
                f = next(it, None)
                if f is None:
                    break
                pending.add(ex.submit(label_one, gw, dataset, f))
            if not pending:
                break
            finished, pending = wait(pending, return_when=FIRST_COMPLETED)
            for fut in finished:
                record(fut.result())
    with lock:
        flush()
    return summary(read_labels(out)) | {"stopped": st["stop"], "this_run": {"calls": st["calls"],
                                                                            "status": dict(st["status"])}}


# ------------------------------------------------------------------------------------------------ stats
def summary(rows: list[dict]) -> dict:
    """Latest row per key: status counts, usd (every row), agreement per condition and per ground-truth where,
    teacher argmax balance of the kept labels."""
    last = {}
    for r in rows:
        last[r["key"]] = r
    ok = [r for r in last.values() if r.get("status") == "ok"]
    kept = [r for r in ok if r.get("agree")]
    by_c, by_w = defaultdict(lambda: [0, 0]), defaultdict(lambda: [0, 0])
    for r in ok:
        by_c[r["condition"]][0] += 1
        by_c[r["condition"]][1] += bool(r["agree"])
        by_w[r["gt"]["where"]][0] += 1
        by_w[r["gt"]["where"]][1] += bool(r["agree"])
    bal: dict = {q: Counter() for q in TEACHER_QS}
    for r in kept:
        t = r["teacher"]
        bal["monitor"][max(t["monitor"], key=t["monitor"].get)] += 1
        bal["hand"]["yes" if t["hand"] >= 0.5 else "no"] += 1
        if t.get("next"):
            bal["next"][max(t["next"], key=t["next"].get)] += 1
    return {"framesets": len(last), "status": dict(Counter(r.get("status") for r in last.values())),
            "usd": round(sum(float(r.get("usd") or 0.0) for r in rows), 4),
            "calls": sum(int(r.get("attempts") or 0) for r in rows), "ok": len(ok), "kept": len(kept),
            "agree_rate": round(len(kept) / len(ok), 4) if ok else None,
            "agree_by_condition": {c: {"n": v[0], "agree": round(v[1] / v[0], 3)} for c, v in sorted(by_c.items())},
            "agree_by_gt_where": {c: {"n": v[0], "agree": round(v[1] / v[0], 3)} for c, v in sorted(by_w.items())},
            "kept_balance": {q: dict(sorted(v.items())) for q, v in bal.items()}}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python3 -m vlm.label")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("run", "probe", "plan"):
        p = sub.add_parser(name)
        p.add_argument("--dataset", required=True)
        p.add_argument("--n", type=int, default=3000)
        if name == "probe":
            p.add_argument("--calls", type=int, default=5)
            p.add_argument("--skip", type=int, default=0)
        p.add_argument("--seed", type=int, default=0)
        p.add_argument("--effort", default="low")
        p.add_argument("--focus", choices=FOCUS, default="all",
                       help="select from these frame-sets only (failure: frames of a decide row, for `next`)")
        p.add_argument("--model", default=None)
        if name == "run":
            p.add_argument("--out", required=True)
            p.add_argument("--max-usd", type=float, default=None, help="optional dollar stop (default: none, D101)")
            p.add_argument("--workers", type=int, default=4)
            p.add_argument("--batch", type=int, default=100)
            p.add_argument("--run", default="smoke-vlm")
    s = sub.add_parser("stats")
    s.add_argument("--labels", required=True)
    a = ap.parse_args(argv)
    if a.cmd == "stats":
        print(json.dumps(summary(read_labels(a.labels)), indent=1, sort_keys=True))
        return 0
    plan = select(focus(framesets(a.dataset), a.focus), a.n, a.seed)
    if a.cmd == "plan":
        print(json.dumps({"n": len(plan), "by_condition": dict(sorted(Counter(f["condition"] for f in plan).items())),
                          "decision": sum(f["decision"] for f in plan), "cells": len({f["cell"] for f in plan}),
                          "gt_where": dict(Counter(f["gt"]["where"] for f in plan))}, indent=1))
        return 0
    from floor.realtime import MODEL, Gateway
    gw = Gateway(model=a.model or MODEL, effort=a.effort)
    if not gw.configured():
        print("no gateway key in the environment (JH_GATEWAY_KEY)", file=sys.stderr)
        return 2
    if a.cmd == "probe":
        dec, rest = [f for f in plan if f["decision"]], [f for f in plan if not f["decision"]]
        nd = min(2, a.calls)
        picks = dec[a.skip:a.skip + nd] + rest[a.skip:a.skip + a.calls - nd]
        tot = 0.0
        for f in picks:
            r = label_one(gw, a.dataset, f)
            tot += r["usd"]
            print(json.dumps({k: r.get(k) for k in ("status", "error", "teacher", "gt", "agree", "usd", "latency_ms",
                                                    "attempts", "usage", "model", "condition", "decision")}))
        print(f"probe: {len(picks)} frame-sets, ${tot:.4f}, effort {a.effort}")
        if LEDGER and tot:
            _ledger(LEDGER, {"job": f"label-probe-{a.effort}-{_dt.datetime.now(_dt.timezone.utc):%Y%m%dT%H%M%S}",
                             "kind": "label", "campaign": "jh-vlm", "run": "smoke-vlm", "usd": round(tot, 6),
                             "calls": len(picks), "model": gw.model, "effort": a.effort})
        return 0
    res = run(plan, a.dataset, a.out, gw, a.max_usd, a.workers, a.batch, run_name=a.run,
              log=lambda m: print(f"{_dt.datetime.now(_dt.timezone.utc):%H:%MZ} {m}", flush=True))
    print(json.dumps(res, indent=1, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
