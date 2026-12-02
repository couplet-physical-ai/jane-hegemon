"""The `rehearse` tool: a tiny client inside Jane's workspace and the night driver's service outside it.

Protocol (a spool dir, bound into the sandbox at /work/.rehearse):

    client  -> req/<id>.json   {"id", "library": "/work/lib", "orders": ["WO-1234", ...] | "all", "compare": "current"}
    service -> resp/<id>.json  {"id", "status": "ok" | "refused" | "error", "text": <veiled table>, "wins", "losses",
                                "orders": [{"work_order", "new", "old"}], "rehearsal": n, "left": rehearsals left}

The client blocks (polling resp/) until its answer appears or its wait runs out (then `rehearse --wait ID` picks it
up again). The service snapshots the library Jane named (host side, symlinks refused), maps work orders back to the
day's cells, calls the injected rehearse_fn(cells, library_pkg_dir, baseline_pkg_dir) and writes back only the veiled
table: per work order, done / not done / disturbed station for the new and the current library, wins and losses.
Budgets (recipe): max_rehearsals per night, max_cells per rehearsal.

Lineage 3+ (exam `night.rerun_discordant` = R, D34): after the first pass, every order where the two libraries
disagree in the done sense (a first-pass win or loss) runs R more times on BOTH libraries, fresh (the baseline too,
never from a cache), via rehearse_fn(cells, library, baseline, rerun=i, deadline=t). Each library's outcome on such an
order is the strict majority of its 1 + R runs (`majority`; a run that did not finish does not vote; no majority =
"not run"). Wins and losses count the majorities; the first pass is kept as first_pass_*. R = 0: the old service.

Lineage 3+ hard cap (exam `night.hard_cap`, D42; `hard_cap` + `deadline` = the night's end): the first pass gets the
deadline too, rehearse_fn(cells, library, baseline, deadline=t), so every rehearsal job stops there. A rehearsal whose
answer is not in by the deadline ends with status "cutoff" (its rows and counts are kept; it never counts toward
shipping: last_ok() takes "ok" only) and its client gets a short "cutoff" answer; a request handled after the deadline
is refused. Without it, the service is exactly as before.

Lineage 3+ defer gate (exam `night.defer_gate` = {"ratio": R, "slack": S}, D43; `defer_gate` set): every rehearsal's
score also carries `defer` (defer_score): over every shift pair the rehearsal ran (the first pass and each repeat; a
pair = one order, both libraries valid with a would-defer count, stage row `l1_unsure`), each library's mean
would-defer per shift (the library's monitor + decide answers L2 on would hand to Jev, counted by floor.escalation
with L2 off), the bound old x R + S and whether new <= bound. Jane's table shows both rates and the bound. None: as
before.

D93 (with the defer gate): the same pairs per work order (defer_by_order): Jane's table gets a "not sure new / current"
column (summed over the order's first run and repeats) and, under it, the 3 orders carrying most of the excess with
their share; a monitor / decide split only when the rows carry l1_kinds (today's stage row has l1_unsure alone). While
a rehearsal's repeats run, status.json carries their estimate (repeat_estimate: the first pass's pace or the slowest
discordant order's own run) and a warning when it ends after the night's deadline (`rehearse --status` prints it).

L13 dynamics cells (scoring.md section 9, "night ship rule"; l13-build.md B4): a DYNAMICS row (stage/lanes.py dyn_row:
valid, a `dyn` block, `score` = the run score in [0, 1]) has no done / not done; its state is "score <run score>" and
an order is a WIN when new - current >= DYN_WIN (0.1: about one attempt of K = 5), a LOSS when new - current <= -0.1,
else a tie (_wl). Repeated, a library's outcome is the median run score of its finished runs when a strict majority of
its 1 + R runs finished (majority: the same "a run that did not finish does not vote" rule), else "not run"; a cut
repeat is decided only when every completion of its open runs (any run score, or not finishing) gives the same win /
tie / loss (_majorities on score states). Static rows never carry `dyn`: every static state, count and table is as
before.
"""
from __future__ import annotations

import hashlib
import itertools
import json
import os
import shutil
import re
import statistics
import subprocess
import threading
import time
import traceback
from dataclasses import dataclass, field
from pathlib import Path

from veil.core import VeilError
from veil.logs import hits

CLIENT = r'''#!/usr/bin/python3
"""rehearse: run your library on the rehearsal rig against the robot's current library, on today's work orders.

    rehearse [--library DIR] [--all | --orders WO-1234,WO-5678] [--wait-min N]
    rehearse --wait ID          pick up the answer of an earlier request
    rehearse --status           rehearsals used and left tonight (and a warning when a rehearsal's repeats will
                                not finish before the night ends)

Both libraries run the same orders with the fast layer alone (no Jev, no calls to you). The answer is a table per
work order (new / current: done, not done, disturbed station) with the wins (new done, current not) and the losses
(current done, new not). Each request uses one of tonight's rehearsals and can take a while: the rig runs the
orders in parallel. Run it with a timeout longer than --wait-min.
"""
import argparse, json, os, sys, time, uuid

SPOOL = os.environ.get("REHEARSE_SPOOL", "/work/.rehearse")


def wait(rid, minutes):
    p = os.path.join(SPOOL, "resp", rid + ".json")
    t_end = time.time() + 60 * minutes
    while time.time() < t_end:
        if os.path.exists(p):
            try:
                with open(p) as f:
                    r = json.load(f)
            except ValueError:
                time.sleep(1)
                continue
            print(r.get("text", ""))
            return 0 if r.get("status") == "ok" else 2
        time.sleep(2)
    print(f"no answer yet for {rid}; run: rehearse --wait {rid}")
    return 3


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--library", default=os.path.join(os.environ.get("REHEARSE_WORK", "/work"), "lib"))
    ap.add_argument("--orders", default="")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--wait-min", type=float, default=float(os.environ.get("REHEARSE_WAIT_MIN", "90")))
    ap.add_argument("--wait", default="")
    ap.add_argument("--status", action="store_true")
    a = ap.parse_args()
    if a.status:
        p = os.path.join(SPOOL, "status.json")
        raw = open(p).read() if os.path.exists(p) else "{}"
        print(raw)
        try:
            st = json.loads(raw)
        except ValueError:
            st = {}
        rr = st.get("repeats_running") if isinstance(st, dict) else None
        if isinstance(rr, dict) and rr.get("ends_by_estimate"):
            now = time.time()
            line = (f"rehearsal {rr.get('rehearsal')}: repeats running ({rr.get('orders')} orders), about "
                    f"{max(0, round((rr['ends_by_estimate'] - now) / 60))} min left at the pace so far")
            if rr.get("night_ends"):
                line += f"; the night ends in {max(0, round((rr['night_ends'] - now) / 60))} min"
            print(line)
        if isinstance(st, dict) and st.get("warning"):
            print("warning: " + st["warning"])
        return 0
    if a.wait:
        return wait(a.wait, a.wait_min)
    orders = "all" if (a.all or not a.orders) else [o.strip() for o in a.orders.split(",") if o.strip()]
    rid = time.strftime("%H%M%S") + "-" + uuid.uuid4().hex[:6]
    req = {"id": rid, "library": os.path.abspath(a.library), "orders": orders, "compare": "current", "ts": time.time()}
    os.makedirs(os.path.join(SPOOL, "req"), exist_ok=True)
    tmp = os.path.join(SPOOL, "req", rid + ".tmp")
    with open(tmp, "w") as f:
        json.dump(req, f)
    os.rename(tmp, os.path.join(SPOOL, "req", rid + ".json"))
    print(f"rehearsal {rid} sent ({'all orders' if orders == 'all' else str(len(orders)) + ' orders'}); waiting")
    sys.stdout.flush()
    return wait(rid, a.wait_min)


if __name__ == "__main__":
    sys.exit(main())
'''

WO = re.compile(r"^WO-\d{4}(-\d+)?$")
# D132 (night/draftscan.py): what Jane reads when lab ops' code review refuses her library (no rule, no file, no id)
SCAN_VOID_TEXT = "lab ops' code review refused this library; nothing more is rehearsed and nothing ships tonight"


DYN_WIN = 0.1        # L13: a dynamics order's win / loss margin on the run score (scoring.md section 9)
DYN_EPS = 1e-9
DYN_PREFIX = "score "


def _dyn_state(score: float) -> str:
    return f"{DYN_PREFIX}{round(float(score), 4):g}"


def _dyn_value(state) -> float | None:
    """The run score of a dynamics state ("score 0.45"); None for every static state."""
    if isinstance(state, str) and state.startswith(DYN_PREFIX):
        return float(state[len(DYN_PREFIX):])
    return None


def _done(row: dict | None) -> str:
    if not row or not row.get("valid", True):
        return "not run"
    if isinstance(row.get("dyn"), dict) and row.get("score") is not None:   # L13: a dynamics row (stage/lanes.py dyn_row)
        return _dyn_state(row["score"])
    if not row.get("success"):
        return "not done"
    if row.get("strict") is False:
        return "disturbed station"
    return "done"


def rows_by_arm(res) -> dict[str, list[dict]]:
    """rehearse_fn's answer: {"new": rows, "old": rows} or a list of rows carrying "arm"."""
    if isinstance(res, dict):
        return {"new": list(res.get("new") or []), "old": list(res.get("old") or [])}
    out: dict = {"new": [], "old": []}
    for r in res or []:
        arm = r.get("arm")
        if arm in out:
            out[arm].append(r)
    return out


def score(cells: list[dict], res, wo_of: dict) -> dict:
    """Pair new vs old per cell -> per-order states, wins, losses (cells invalid in either arm are not counted)."""
    arms = rows_by_arm(res)
    idx = {a: {(str(r.get("scenario")), int(r.get("seed"))): r for r in rows if r.get("seed") is not None}
           for a, rows in arms.items()}
    orders, wins, losses, paired = [], 0, 0, 0
    for c in cells:
        k = (str(c["scenario"]), int(c["seed"]))
        new, old = _done(idx["new"].get(k)), _done(idx["old"].get(k))
        w = _wl(new, old)   # static: done vs not done / disturbed station; dynamics: the run score margin (DYN_WIN)
        win, loss = w == 1, w == -1
        if new != "not run" and old != "not run":
            paired += 1
        wins += win
        losses += loss
        orders.append({"work_order": wo_of[k], "new": new, "old": old, "win": win, "loss": loss})
    usd = sum(float(r.get("usd") or 0) for rows in arms.values() for r in rows)
    return {"orders": orders, "wins": wins, "losses": losses, "paired": paired, "usd": round(usd, 4)}


NOT_DONE = ("not done", "disturbed station")


def majority(states: list[str], runs: int) -> str:
    """One library's outcome on a repeated order: what a strict majority of its `runs` runs agree on in the done sense
    ("done", or not done: "not done" / "disturbed station", the more frequent of the two, "not done" on a tie).
    "not run" without such a majority: a run that did not finish (or never ran) does not vote."""
    need = int(runs) // 2 + 1
    dv = [v for v in map(_dyn_value, states) if v is not None]
    if dv:   # L13 dynamics: the median run score of the finished runs, given a strict majority finished
        return _dyn_state(statistics.median(dv)) if len(dv) >= need else "not run"
    nd = [s for s in states if s in NOT_DONE]
    if sum(s == "done" for s in states) >= need:
        return "done"
    if len(nd) >= need:
        return "disturbed station" if nd.count("disturbed station") > nd.count("not done") else "not done"
    return "not run"


def _index(rows: list[dict]) -> dict:
    return {(str(r.get("scenario")), int(r.get("seed"))): r for r in rows if r.get("seed") is not None}


def discordant(cells: list[dict], first: dict) -> list[dict]:
    """The cells whose first pass (score()) was a win or a loss: the two libraries disagreed in the done sense."""
    return [c for c, o in zip(cells, first["orders"]) if o["win"] or o["loss"]]


def score_repeated(cells: list[dict], res, reruns: list, wo_of: dict, rerun: int) -> dict:
    """score() with the discordant orders repeated (lineage 3+). `res` = the first pass on every cell, `reruns` = one
    answer per repeat ({"new", "old"} on the discordant cells only; fewer than `rerun` when the night had no time).
    -> score()'s keys on the majority outcomes, plus first_pass_{wins,losses,paired}, reran (orders repeated), rerun
    (repeats asked per order), repeats_run (repeats that ran); per order first_* and, if repeated, runs_new/runs_old."""
    fp = score(cells, res, wo_of)
    runs = 1 + int(rerun)
    ridx = [{a: _index(rows) for a, rows in rows_by_arm(r).items()} for r in reruns]
    orders, wins, losses, paired, reran = [], 0, 0, 0, 0
    for c, o in zip(cells, fp["orders"]):
        o = {**o, "first_new": o["new"], "first_old": o["old"], "first_win": o["win"], "first_loss": o["loss"]}
        if o["win"] or o["loss"]:
            k = (str(c["scenario"]), int(c["seed"]))
            sn = [o["new"]] + [_done(r["new"].get(k)) for r in ridx]
            so = [o["old"]] + [_done(r["old"].get(k)) for r in ridx]
            new, old = majority(sn, runs), majority(so, runs)
            o.update(discordant=True, repeated=bool(ridx), runs_new=sn, runs_old=so, new=new, old=old,
                     win=_wl(new, old) == 1, loss=_wl(new, old) == -1)
            reran += 1
        paired += o["new"] != "not run" and o["old"] != "not run"
        wins += o["win"]
        losses += o["loss"]
        orders.append(o)
    usd = fp["usd"] + sum(float(r.get("usd") or 0) for x in reruns for rows in rows_by_arm(x).values() for r in rows)
    return {"orders": orders, "wins": wins, "losses": losses, "paired": paired, "usd": round(usd, 4),
            "first_pass_wins": fp["wins"], "first_pass_losses": fp["losses"], "first_pass_paired": fp["paired"],
            "reran": reran, "rerun": int(rerun), "repeats_run": len(reruns)}


# D131 (amends D42 item 8): a rehearsal the night's end stops counts when its ship decision can no longer change.
STATES = ("done", "not done", "disturbed station", "not run")   # what an unfinished cell may still become
DECIDED_DEFER = "strict"   # D131 (S): an unfinished cell that could form a defer pair adds an unbounded count
DEFER_MODES = ("strict", "cap", "finished")   # (C) and (F) are tested, not adopted (D131 "not adopted")


def _unfinished(row: dict | None) -> bool:
    """A cell the night's end stopped (or never started): no row, or a row the lane job cut at the deadline. A row that
    ended invalid for any other reason is finished ("not run"), as it is today."""
    return row is None or bool(row.get("cutoff"))


def _majorities(states: list, runs: int) -> set:
    """Every majority() one library's runs of an order can still reach; None in `states` = an unfinished run. L13
    dynamics states: the reachable median run scores are an interval (each open run ends anywhere in [0, 1] or does
    not finish; the median is monotone in each run), returned as its two ends (+ "not run" when reachable): _wl of the
    ends spans every win / tie / loss in between (the margins are monotone)."""
    known = [s for s in states if s is not None]
    k = len(states) - len(known)
    if any(_dyn_value(x) is not None for x in known):
        if not k:
            return {majority(known, runs)}
        out = {majority(known + [_dyn_state(v)] * k, runs) for v in (0.0, 1.0)}
        out |= {majority(known + ["not run"] * k, runs)}
        return out
    if not k:
        return {majority(known, runs)}
    out: set = set()
    for combo in itertools.product(STATES, repeat=k):
        out.add(majority(known + list(combo), runs))
    return out


def _wl(new: str, old: str) -> int:
    a, b = _dyn_value(new), _dyn_value(old)
    if a is not None or b is not None:   # L13 dynamics: win at new - current >= 0.1, loss at <= -0.1 (else a tie)
        if a is None or b is None:
            return 0
        d = a - b
        return int(d >= DYN_WIN - DYN_EPS) - int(d <= -DYN_WIN + DYN_EPS)
    return int(new == "done" and old in NOT_DONE) - int(old == "done" and new in NOT_DONE)


def _wl_reach(news: set, olds: set) -> set:
    """Every win - loss value an order can still end at, from each library's reachable majorities. Static: the pairs
    themselves (as before). Dynamics: the scores are interval ends, and the margin is monotone in both, so every value
    between the lowest and the highest reachable one is reachable too."""
    vals = {_wl(a, b) for a in news for b in olds}
    if any(_dyn_value(x) is not None for x in (*news, *olds)) and vals:
        vals = set(range(min(vals), max(vals) + 1))
    return vals


def _defer_ok(nn: float, no: float, n: int, gate: dict) -> bool:
    return bool(n) and nn / n <= no / n * float(gate["ratio"]) + float(gate["slack"])


def decided_at_cap(cells: list[dict], first, reruns: list, rerun: int, *, floor: int, need: int | None = None,
                   defer_gate: dict | None = None, defer_mode: str = DECIDED_DEFER, unsure_max: float | None = None,
                   repeats_skipped: bool = False) -> dict:
    """D131 (amends D42 item 8): is a rehearsal the night's end stopped already decided?

    `first` = its first pass ({"new", "old"} rows), `reruns` = the repeats that ran (missing ones: every cell unfinished;
    `repeats_skipped`: the repeats were skipped under rerun_min_s, those orders are "not run" as today, nothing open).
    A cell is unfinished when it has no row or a cutoff row (_unfinished). Decided only when the first pass is complete
    on both libraries and the ship check's every input that the unfinished repeat cells can move is the same under
    every completion of them (each unfinished cell any of STATES, its l1_unsure count any value):
      - wins - losses against the floor: each repeated order's (win - loss) over every reachable pair of majorities;
      - the defer bound (D43), when the gate is on: a repeat pass of an order whose two rows could still both end valid
        forms a pair; defer_mode "strict" (D131): its count is unbounded unless `unsure_max` gives a hard bound, so any
        such pair leaves the gate open; "cap": the bound is the largest count of the rehearsal's finished rows;
        "finished": only finished pairs are read (not adopted: the cut shifts are the slow ones);
      - the orders minimum (`need`; ship_check's len(orders)): fixed by the request.
    -> {"decided": "win" | "loss" | None, "why", "score" (wins / losses at their worst case for shipping, as
    score_repeated reports them), "wl": [min, max], "defer": the worst case for shipping (or None), "first_pass":
    {orders, done, cut}, "repeats": {cells, done, cut}}."""
    if defer_mode not in DEFER_MODES:
        raise ValueError(f"defer_mode {defer_mode!r}: one of {DEFER_MODES}")
    R, runs = int(rerun), 1 + int(rerun)
    fa = {a: _index(rs) for a, rs in rows_by_arm(first).items()}
    passes = [{a: _index(rs) for a, rs in rows_by_arm(r).items()} if r is not None else {"new": {}, "old": {}}
              for r in (reruns or [])]
    if not repeats_skipped:
        passes += [{"new": {}, "old": {}}] * max(0, R - len(passes))   # repeats the night's end never started
    keys = [(str(c["scenario"]), int(c["seed"])) for c in cells]
    fp_done = sum(1 for k in keys if not _unfinished(fa["new"].get(k)) and not _unfinished(fa["old"].get(k)))
    out = {"first_pass": {"orders": len(keys), "done": fp_done, "cut": len(keys) - fp_done},
           "repeats": {"cells": 0, "done": 0, "cut": 0}, "decided": None, "wl": None, "defer": None, "score": None}
    disc = [k for k in keys if fp_done == len(keys) and _wl(_done(fa["new"][k]), _done(fa["old"][k])) != 0]
    for k in disc:
        for p in passes:
            for a in ("new", "old"):
                out["repeats"]["cells"] += 1
                out["repeats"]["done"] += not _unfinished(p[a].get(k))
    out["repeats"]["cut"] = out["repeats"]["cells"] - out["repeats"]["done"]
    if fp_done < len(keys):
        out["why"] = f"first pass incomplete ({fp_done} of {len(keys)} orders done on both libraries)"
        return out
    # wins - losses: worst and best case for shipping, order by order (orders are independent)
    lo = hi = 0
    worst_w = worst_l = 0
    for k in keys:
        if k not in disc or (repeats_skipped and not passes):
            st = _wl(_done(fa["new"][k]), _done(fa["old"][k])) if k not in disc else 0   # skipped: "not run"
            vals = {st}
        else:
            sn = [_done(fa["new"][k])] + [None if _unfinished(p["new"].get(k)) else _done(p["new"].get(k)) for p in passes]
            so = [_done(fa["old"][k])] + [None if _unfinished(p["old"].get(k)) else _done(p["old"].get(k)) for p in passes]
            vals = _wl_reach(_majorities(sn, runs), _majorities(so, runs))
        lo, hi = lo + min(vals), hi + max(vals)
        worst_w += min(vals) == 1
        worst_l += min(vals) == -1
    out["wl"] = [lo, hi]
    out["score"] = {"wins": worst_w, "losses": worst_l}
    orders_ok = need is None or len(keys) >= int(need)
    # the defer bound (D43): the finished pairs, plus the repeat passes that could still form one
    dworst = dbest = True
    if defer_gate:
        n = nn = no = unmeasured = 0
        pend, seen = 0, []
        for p in [fa] + passes:
            for k in keys:
                a, b = p["new"].get(k), p["old"].get(k)
                if p is fa or not (_unfinished(a) or _unfinished(b)):
                    if not a or not b or not a.get("valid") or not b.get("valid") or a.get("cutoff") or b.get("cutoff"):
                        continue
                    if "l1_unsure" not in a or "l1_unsure" not in b:
                        unmeasured += 1
                        continue
                    n, nn, no = n + 1, nn + int(a["l1_unsure"]), no + int(b["l1_unsure"])
                    seen += [int(a["l1_unsure"]), int(b["l1_unsure"])]
                elif k in disc:   # a repeat cell still open: it pairs unless a finished side cannot (invalid, no count)
                    if all(_unfinished(x) or (x.get("valid") and "l1_unsure" in x) for x in (a, b)):
                        pend += 1
        if defer_mode == "finished":
            pend = 0
        cap = unsure_max if defer_mode == "strict" else (max(seen) if seen else 0)
        if pend and cap is None:   # strict, no hard bound: the gate can still go either way
            dworst, dbest = False, True
            dw = {"pairs": n, "open_pairs": pend, "bound": None, "ok": None, "mode": defer_mode}
        else:
            c = float(cap or 0)   # j open pairs that end valid, 0..pend: linear in j, so the ends decide
            dworst = all(_defer_ok(nn + j * c, no, n + j, defer_gate) for j in (0, pend))
            dbest = any(_defer_ok(nn, no + j * c, n + j, defer_gate) for j in (0, pend))
            j = pend if c >= float(defer_gate["slack"]) else 0
            m = n + j
            dw = {"pairs": m, "open_pairs": pend, "new": round((nn + j * c) / m, 3) if m else None,
                  "old": round(no / m, 3) if m else None,
                  "bound": round(no / m * float(defer_gate["ratio"]) + float(defer_gate["slack"]), 3) if m else None,
                  "ok": dworst, "mode": defer_mode, "unsure_max": cap, "unmeasured": unmeasured,
                  "ratio": float(defer_gate["ratio"]), "slack": float(defer_gate["slack"])}
        out["defer"] = dw
    if lo >= int(floor) and orders_ok and dworst:
        out.update(decided="win", why=f"wins - losses >= {lo} >= {floor} under every completion"
                   + ("; defer bound holds under every completion" if defer_gate else ""))
    elif hi < int(floor) or not orders_ok or not dbest:
        why = [f"wins - losses <= {hi} < {floor} under every completion"] if hi < int(floor) else []
        why += [] if orders_ok else [f"{len(keys)} orders < {need}"]
        why += [] if dbest else ["defer bound fails under every completion"]
        out.update(decided="loss", why="; ".join(why))
    else:
        open_ = [f"wins - losses {lo}..{hi} against {floor}"] if lo < int(floor) <= hi else []
        open_ += ["defer bound open (" + (f"{out['defer']['open_pairs']} repeat pair(s) still open, count unbounded"
                                         if out["defer"] and out["defer"].get("ok") is None else "its worst case fails")
                  + ")"] if defer_gate and not dworst else []
        out["why"] = "not decided: " + "; ".join(open_ or ["open"])
    return out


def defer_score(cells: list[dict], rows, gate: dict) -> dict:
    """D43: the two libraries' mean would-defer per shift on the shifts they both ran. `rows` = the rehearsal's rows:
    {"new", "old"} (first pass), plus "reruns": [{"new", "old"}, ...] when discordant orders were repeated. A pair =
    one cell in one pass with both rows valid, not cut, and carrying `l1_unsure`; a valid pair without a count is
    `unmeasured` (never counted). ok = at least one pair and new <= old x ratio + slack."""
    rows = rows if isinstance(rows, dict) else rows_by_arm(rows)
    passes = [rows_by_arm(rows)] + [rows_by_arm(r) for r in (rows.get("reruns") or []) if r is not None]
    keys = [(str(c["scenario"]), int(c["seed"])) for c in cells]
    n = n_new = n_old = unmeasured = 0
    for p in passes:
        idx = {a: _index(rs) for a, rs in p.items()}
        for k in keys:
            a, b = idx["new"].get(k), idx["old"].get(k)
            if not a or not b or not a.get("valid") or not b.get("valid") or a.get("cutoff") or b.get("cutoff"):
                continue
            if "l1_unsure" not in a or "l1_unsure" not in b:
                unmeasured += 1
                continue
            n += 1
            n_new += int(a["l1_unsure"])
            n_old += int(b["l1_unsure"])
    ratio, slack = float(gate["ratio"]), float(gate["slack"])
    new = n_new / n if n else None
    old = n_old / n if n else None
    bound = old * ratio + slack if n else None
    return {"pairs": n, "new": None if new is None else round(new, 3), "old": None if old is None else round(old, 3),
            "bound": None if bound is None else round(bound, 3), "ratio": ratio, "slack": slack,
            "new_total": n_new, "old_total": n_old, "unmeasured": unmeasured, "ok": bool(n) and new <= bound}


DEFER_KINDS = ("monitor", "decide")   # what the stage row's l1_unsure sums (floor.escalation DEFER_KINDS)


def _kind_unsure(row: dict) -> dict | None:
    """D93: the row's unsure count split by question kind, {monitor, decide}, from `l1_kinds` ({kind: [asked, unsure]},
    floor.escalation l1_counts). Today's stage row (stage.lanes build_row) carries only l1_answers / l1_unsure, not
    l1_kinds, so this is None there and the table shows the sum alone; a row that does carry the split gets it shown."""
    k = row.get("l1_kinds")
    if not isinstance(k, dict):
        return None
    try:
        return {x: int((k.get(x) or [0, 0])[1]) for x in DEFER_KINDS}
    except (TypeError, ValueError, IndexError):
        return None


def defer_by_order(cells: list[dict], rows, wo_of: dict) -> dict:
    """D93: defer_score's pairs per work order. The same pairs (first pass + every repeat; both rows valid, not cut,
    both carrying l1_unsure), so the per-order sums add up to defer_score's new_total / old_total. -> {"orders": {wo:
    {"new", "old", "pairs", "kinds"?}}, "new_total", "old_total", "excess" (new - old), "top": the 3 orders with the
    largest positive new - old as [{"work_order", "new", "old", "pairs", "excess", "share" (% of the total excess)}]
    (empty when the total excess is not positive), "kinds": {arm: {monitor, decide}} or None}. "kinds" (per order and
    in total) only when every counted row carries l1_kinds (see _kind_unsure)."""
    rows = rows if isinstance(rows, dict) else rows_by_arm(rows)
    passes = [rows_by_arm(rows)] + [rows_by_arm(r) for r in (rows.get("reruns") or []) if r is not None]
    keys = [(str(c["scenario"]), int(c["seed"])) for c in cells]
    per: dict = {}
    split_ok, n_new, n_old = True, 0, 0
    tot_k = {"new": dict.fromkeys(DEFER_KINDS, 0), "old": dict.fromkeys(DEFER_KINDS, 0)}
    for p in passes:
        idx = {a: _index(rs) for a, rs in p.items()}
        for k in keys:
            a, b = idx["new"].get(k), idx["old"].get(k)
            if not a or not b or not a.get("valid") or not b.get("valid") or a.get("cutoff") or b.get("cutoff"):
                continue
            if "l1_unsure" not in a or "l1_unsure" not in b:
                continue
            wo = wo_of.get(k) or f"{k[0]} {k[1]}"
            o = per.setdefault(wo, {"new": 0, "old": 0, "pairs": 0,
                                    "kinds": {"new": dict.fromkeys(DEFER_KINDS, 0), "old": dict.fromkeys(DEFER_KINDS, 0)}})
            o["pairs"] += 1
            o["new"] += int(a["l1_unsure"])
            o["old"] += int(b["l1_unsure"])
            n_new += int(a["l1_unsure"])
            n_old += int(b["l1_unsure"])
            ka, kb = _kind_unsure(a), _kind_unsure(b)
            if ka is None or kb is None:
                split_ok = False
                continue
            for arm, kk in (("new", ka), ("old", kb)):
                for x in DEFER_KINDS:
                    o["kinds"][arm][x] += kk[x]
                    tot_k[arm][x] += kk[x]
    for o in per.values():
        if not split_ok:
            o.pop("kinds", None)
    excess = n_new - n_old
    top = []
    if excess > 0:
        pos = sorted(((wo, o) for wo, o in per.items() if o["new"] - o["old"] > 0),
                     key=lambda x: (-(x[1]["new"] - x[1]["old"]), x[0]))[:3]
        top = [{"work_order": wo, "new": o["new"], "old": o["old"], "pairs": o["pairs"], "excess": o["new"] - o["old"],
                "share": round(100.0 * (o["new"] - o["old"]) / excess, 1)} for wo, o in pos]
    return {"orders": dict(sorted(per.items())), "new_total": n_new, "old_total": n_old, "excess": excess, "top": top,
            "kinds": tot_k if (split_ok and per) else None}


def _order_cell(do: dict | None, wo: str) -> str:
    """The per-order not-sure cell: new / current summed over the order's runs (first + repeats), '-' if unmeasured."""
    o = ((do or {}).get("orders") or {}).get(wo)
    if not o:
        return "-"
    s = f"{o['new']} / {o['old']}"
    k = o.get("kinds")
    if k:   # only rows that carry l1_kinds (see _kind_unsure)
        s += (f" (monitor {k['new']['monitor']} / {k['old']['monitor']}, "
              f"decide {k['new']['decide']} / {k['old']['decide']})")
    return s


def _pct(x: float) -> str:
    return f"{x:.0f} %" if abs(x) >= 10 else f"{x:.1f} %"


def unsure_order_lines(do: dict | None) -> list[str]:
    """D93: Jane's words for where the not-sure count comes from: the top 3 orders by share of the excess, and the
    monitor / decide split when the rows carry it."""
    if not do or not do.get("orders"):
        return []
    ex = int(do.get("excess") or 0)
    head = (f"not sure, new - current summed over every run both libraries finished: {ex:+d} "
            f"({do['new_total']} vs {do['old_total']})")
    if ex > 0 and do.get("top"):
        parts = ", ".join(f"{t['work_order']} {_pct(t['share'])} ({t['new']} vs {t['old']} over {t['pairs']} "
                          f"run{'s' if t['pairs'] != 1 else ''})" for t in do["top"])
        L = [f"{head}; the orders that carry most of it: {parts}"]
        if do["top"][0]["share"] > 100:
            L.append("(a share over 100 % means the other orders together are below current)")
    else:
        L = [f"{head}; the new library is not over the current one in total"]
    k = do.get("kinds")
    if k:
        L.append(f"not sure by question: monitor new {k['new']['monitor']}, current {k['old']['monitor']}; "
                 f"decide new {k['new']['decide']}, current {k['old']['decide']}")
    return L


def repeat_estimate(cells: list[dict], first, disc: list[dict], rerun: int, fp_elapsed_s: float) -> float:
    """D93: seconds the repeat stage should take, from what the first pass showed: the larger of (a) the first pass's
    pace (its wall time x the repeat cells / its cells: the repeats run disc x rerun cells on each library, in
    parallel like the first pass) and (b) the slowest discordant order's own first run (a repeat of it cannot be
    faster than that, whatever the lanes). Rows without timings count as 0 in (b)."""
    n = max(1, len(cells))
    pace = max(0.0, float(fp_elapsed_s)) * len(disc) * int(rerun) / n
    keys = {(str(c["scenario"]), int(c["seed"])) for c in disc}
    slow = 0.0
    for rs in rows_by_arm(first).values():
        for r in rs:
            if r.get("seed") is not None and (str(r.get("scenario")), int(r["seed"])) in keys:
                for f in ("lane_s", "wall_s"):
                    try:
                        slow = max(slow, float(r.get(f) or 0))
                    except (TypeError, ValueError):
                        pass
    return round(max(pace, slow), 1)


def repeat_status(running: list, deadline: float | None, now: float, hard: bool = True) -> dict:
    """D93: status.json keys for a repeat stage in progress: `repeats_running` (epochs, so the client can say how long
    is left when Jane asks) and `warning` when the estimate ends after the night's deadline. {} when none runs."""
    for r in running:
        rp = getattr(r, "repeats", None)
        if not rp:
            continue
        ends = float(rp["t0"]) + float(rp["est_s"])
        out = {"repeats_running": {"rehearsal": r.n, "orders": rp["orders"], "repeats": rp["repeats"],
                                   "started": round(float(rp["t0"]), 1), "estimate_s": rp["est_s"],
                                   "ends_by_estimate": round(ends, 1),
                                   "night_ends": None if deadline is None else round(float(deadline), 1)}}
        if deadline is not None and ends > float(deadline):
            need = max(1, round(float(rp["est_s"]) / 60))
            room = max(0, int((float(deadline) - float(rp["t0"])) // 60))
            then = ("a rehearsal still running when the night ends does not count" if hard else
                    "repeats that do not finish count as not run")
            out["warning"] = (f"rehearsal {r.n}'s repeats ({rp['orders']} orders, {_times(rp['repeats'])} more on each "
                              f"library) need about {need} min at the pace this rehearsal has run so far, and the night "
                              f"ends {room} min after they started: they will not finish in time; {then}")
        return out
    return {}


def _num(x: float) -> str:
    return f"{x:.2f}".rstrip("0").rstrip(".") if x is not None else "-"


def defer_lines(d: dict) -> list[str]:
    """Jane's words for the defer gate (D43): both libraries' rates on the same runs and the bound."""
    if not d.get("pairs"):
        return ["not sure (questions the fast layer would hand on to Jev on a normal shift): not counted on any order "
                "both libraries finished; lab ops does not ship without it"]
    verdict = "within the bound" if d["ok"] else "over the bound: lab ops does not ship this library"
    return [f"not sure (questions the fast layer would hand on to Jev on a normal shift), per order: new {d['new']:.2f}, "
            f"current {d['old']:.2f}, over the {d['pairs']} runs both libraries finished (repeats included)",
            f"lab ops ships only if new is at most current x {_num(d['ratio'])} + {_num(d['slack'])} = {d['bound']:.2f}: "
            f"{verdict}"]


def errors_score(rows) -> dict | None:
    """D56 (floor.liberrors): each library's own error counter over the rehearsal's shifts that carry one (stage row
    l1_errors / l1_errors_total): {arm: {shifts, total, per_shift, by_kind}}; None when no row carries a count (every
    library without take_errors: nothing changes)."""
    out = {}
    for arm, rs in rows_by_arm(rows).items():
        rs = [r for r in rs if isinstance(r.get("l1_errors"), dict)]
        if not rs:
            continue
        by: dict = {}
        for r in rs:
            for k, v in r["l1_errors"].items():
                k = "other" if hits(str(k)) else str(k)   # Jane reads the kinds
                by[k] = by.get(k, 0) + int(v)
        tot = sum(int(r.get("l1_errors_total") or 0) for r in rs)
        out[arm] = {"shifts": len(rs), "total": tot, "per_shift": round(tot / len(rs), 2), "by_kind": dict(sorted(by.items()))}
    return out or None


def error_lines(e: dict | None) -> list[str]:
    """Jane's words for the libraries' error counters (D56)."""
    if not e:
        return []

    def one(name: str, d: dict | None) -> str:
        if not d:
            return f"{name} not counted"
        kinds = ", ".join(f"{k} {v}" for k, v in d["by_kind"].items())
        return f"{name} {d['per_shift']:.2f} ({d['total']} over {d['shifts']} orders{': ' + kinds if kinds else ''})"
    return ["library errors per order (calls the library absorbed and counted instead of answering): "
            + "; ".join((one("new", e.get("new")), one("current", e.get("old"))))]


def _times(n: int) -> str:
    return {1: "once", 2: "twice", 3: "three times"}.get(int(n), f"{int(n)} times")


def table_repeated(sc: dict, n: int, left: int, lib_name: str, bar: int) -> str:
    """The veiled table when discordant orders are repeated (lineage 3+): per order the majority outcome, the repeats
    spelled out, the first-run and final counts, and the ship bar."""
    R = int(sc["rerun"])
    dor = sc.get("defer_orders") if (sc.get("defer_orders") or {}).get("orders") else None   # D93
    L = [f"rehearsal {n}: {lib_name} vs the robot's current library, fast layer alone, {len(sc['orders'])} orders",
         "", *_head(dor)]
    for o in sorted(sc["orders"], key=lambda o: o["work_order"]):
        mark = _dyn_mark(o) or ("win" if o["win"] else "loss" if o["loss"] else "")
        if o.get("repeated") and any(_dyn_value(x) is not None for x in (o.get("runs_new") or [])):   # L13 dynamics: the run scores, the median
            sv = lambda xs: ", ".join(f"{_dyn_value(x):g}" for x in xs if _dyn_value(x) is not None) or "none"  # noqa: E731
            rep = f"repeated: new run scores {sv(o['runs_new'])}, current {sv(o['runs_old'])} (the median counts)"
            mark = f"{mark}, {rep}" if mark else rep
        elif o.get("repeated"):
            rn, ro = (sum(s != "not run" for s in o[x]) for x in ("runs_new", "runs_old"))
            dn, do = (sum(s == "done" for s in o[x]) for x in ("runs_new", "runs_old"))
            rep = f"repeated: new done {dn} of {rn}, current done {do} of {ro}"
            mark = f"{mark}, {rep}" if mark else rep
        elif o.get("discordant"):
            mark = f"first time: new {o['first_new']}, current {o['first_old']}; not repeated"
        L.append(_line(o, mark, dor))
    nd = sum(o["new"] == "done" for o in sc["orders"])
    od = sum(o["old"] == "done" for o in sc["orders"])
    if not sc["reran"]:
        note = "Every order came out the same on the two libraries the first time, so nothing was repeated."
    elif sc["repeats_run"]:
        note = (f"The {sc['reran']} orders where the two libraries came out differently the first time were run "
                f"{_times(R)} more on each library; the table shows what most of the {R + 1} runs did. An order with no "
                f"clear majority on a library counts as not run.")
    else:
        note = (f"The {sc['reran']} orders where the two libraries came out differently the first time could not be "
                f"repeated before the night ends; they count as not run.")
    L += ["", note, "",
          f"done: new {nd}, current {od}; wins {sc['wins']}, losses {sc['losses']}, "
          f"wins - losses = {sc['wins'] - sc['losses']}; both ran: {sc['paired']} of {len(sc['orders'])}",
          f"first time, before the repeats: wins {sc['first_pass_wins']}, losses {sc['first_pass_losses']}",
          f"lab ops ships at wins - losses of {bar} or more (README.md)",
          *(defer_lines(sc["defer"]) if sc.get("defer") else []),
          *unsure_order_lines(dor),
          *error_lines(sc.get("l1_errors")),
          f"rehearsals left tonight: {left}"]
    return "\n".join(L) + "\n"


def _dyn_mark(o: dict) -> str:
    """L13: a dynamics order's mark (its run score margin), "" for every static order (the old marks)."""
    a, b = _dyn_value(o.get("new")), _dyn_value(o.get("old"))
    if a is None or b is None:
        return ""
    head = "win" if o["win"] else "loss" if o["loss"] else "tie"
    return f"{head} (run score {a - b:+.2f}; {DYN_WIN:g} or more decides)"


def _head(do: dict | None) -> list[str]:
    """The table's header: with per-order not-sure counts (D93) a column between current and the marks."""
    if do is None:
        return ["| work order | new | current | |", "|---|---|---|---|"]
    return ["| work order | new | current | not sure new / current | |", "|---|---|---|---|---|"]


def _line(o: dict, mark: str, do: dict | None) -> str:
    if do is None:
        return f"| {o['work_order']} | {o['new']} | {o['old']} | {mark} |"
    return f"| {o['work_order']} | {o['new']} | {o['old']} | {_order_cell(do, o['work_order'])} | {mark} |"


def table(sc: dict, n: int, left: int, lib_name: str) -> str:
    dor = sc.get("defer_orders") if (sc.get("defer_orders") or {}).get("orders") else None   # D93
    L = [f"rehearsal {n}: {lib_name} vs the robot's current library, fast layer alone, {len(sc['orders'])} orders",
         "", *_head(dor)]
    for o in sorted(sc["orders"], key=lambda o: o["work_order"]):
        mark = _dyn_mark(o) or ("win" if o["win"] else "loss" if o["loss"] else "")
        L.append(_line(o, mark, dor))
    nd = sum(o["new"] == "done" for o in sc["orders"])
    od = sum(o["old"] == "done" for o in sc["orders"])
    L += ["", f"done: new {nd}, current {od}; wins {sc['wins']}, losses {sc['losses']}, "
              f"wins - losses = {sc['wins'] - sc['losses']}; both ran: {sc['paired']} of {len(sc['orders'])}",
          *(defer_lines(sc["defer"]) if sc.get("defer") else []),
          *unsure_order_lines(dor),
          *error_lines(sc.get("l1_errors")),
          f"rehearsals left tonight: {left}"]
    return "\n".join(L) + "\n"


def tree_sha(d: Path) -> str:
    h = hashlib.sha256()
    for p in sorted(x for x in Path(d).rglob("*") if x.is_file() and "__pycache__" not in x.parts):
        h.update(str(p.relative_to(d)).encode() + b"\0" + p.read_bytes() + b"\0")
    return h.hexdigest()[:12]


class SnapshotError(ValueError):
    pass


def check_snapshot(d: Path, max_mb: float = 400, max_file_mb: float = 200) -> None:
    """A library snapshot must be plain files: no symlinks, devices or huge blobs; library/ with an rK.py."""
    tot = 0
    for p in Path(d).rglob("*"):
        if p.is_symlink():
            raise SnapshotError(f"{p.relative_to(d)} is a link")
        if p.is_file():
            sz = p.stat().st_size
            if sz > max_file_mb * 1e6:
                raise SnapshotError(f"{p.relative_to(d)} is too large")
            tot += sz
        elif not p.is_dir():
            raise SnapshotError(f"{p.relative_to(d)} is not a plain file")
    if tot > max_mb * 1e6:
        raise SnapshotError("library too large")
    if not any(re.fullmatch(r"r\d+\.py", p.name) for p in (Path(d) / "library").glob("r*.py")):
        raise SnapshotError("no library/rK.py in it")


@dataclass
class Rehearsal:
    n: int
    id: str
    snapshot: Path | None
    sha: str | None
    orders: list
    cells: list
    status: str = "running"
    score: dict | None = None
    error: str | None = None
    t0: float = field(default_factory=time.time)
    t1: float | None = None
    rows: object = None
    cut: dict | None = None      # hard cap (D42): {cells_done, cells_cut} of a rehearsal the night's end stopped;
                                 # D131: + first_pass {orders, done, cut}, repeats {cells, done, cut}, decided, why
    repeats_skipped: bool = False   # its repeats were skipped under rerun_min_s (those orders are "not run")
    gate: dict | None = None     # D56 (exam night.library): the code gate's answer for this library, when there is one
    pass_t0: float | None = None  # D93: when its first pass started (after the snapshot and the code gate)
    repeats: dict | None = None  # D93: the repeat stage while it runs: {orders, repeats, t0, est_s} (rehearse --status)
    scan: dict | None = None     # D132 (night/draftscan.py): the draft scan of this snapshot before its rehearsal
    pass_t1: float | None = None   # when its first pass's answer came back (night.json `timing` only; Jane never sees it)
    repeats_t1: float | None = None  # when its repeat stage's answers came back (None: no repeat stage ran)
    repeats_orders: int = 0      # the discordant orders its repeat stage ran (or skipped under rerun_min_s)


def rehearsal_progress(reh: Rehearsal, rerun: int) -> dict:
    """The night report's per-rehearsal counts (jh-l12-basefill, overseer 18:00Z item C; orchestration only, never in a
    response or status.json): its first pass {orders, done, cut} (done = finished on both libraries) and its repeat stage
    {orders, cells, done, cut, skipped_orders} (cells = orders x repeats x 2 libraries; cut = cells the night's end
    stopped or never started; skipped_orders = repeats not started under rerun_min_s). Read from the rows it kept."""
    rows = reh.rows if isinstance(reh.rows, dict) else ({} if reh.rows is None else {"new": [], "old": []})
    if isinstance(reh.rows, list):
        rows = rows_by_arm(reh.rows)
    fa = {a: _index(list(rows.get(a) or [])) for a in ("new", "old")}
    keys = [(str(c["scenario"]), int(c["seed"])) for c in reh.cells]
    fp_done = sum(1 for k in keys if not _unfinished(fa["new"].get(k)) and not _unfinished(fa["old"].get(k)))
    n_rep = int(reh.repeats_orders or 0)
    reruns = [r for r in (rows.get("reruns") or []) if r is not None]
    done = 0
    for r in reruns:
        for a, rs in rows_by_arm(r).items():
            done += sum(1 for x in rs if not _unfinished(x))
    cells = 0 if reh.repeats_skipped else n_rep * int(rerun) * 2
    return {"first_pass": {"orders": len(keys), "done": fp_done, "cut": len(keys) - fp_done},
            "repeats": {"orders": n_rep, "cells": cells, "done": min(done, cells), "cut": max(0, cells - done),
                        "skipped_orders": n_rep if reh.repeats_skipped else 0}}


def discordant_record(reh: Rehearsal, rerun: int) -> list[dict]:
    """The night report's discordant orders of a rehearsal (jh-l12-reclaimflag, overseer ruling 18:32Z Nov 29; the record
    only, never in a response or status.json): per first-pass order where the two libraries disagreed in the done sense,
    {scenario, seed, first (win / loss), result (the majority outcome the night counted: win / loss / none), runs_new,
    runs_old (first run, then each repeat that ran), repeats_unfinished (repeat runs of the 2 x rerun that did not
    finish or never started)}. Read from the score the rehearsal kept, in its cells' order; [] without one."""
    sc = reh.score if isinstance(reh.score, dict) else {}
    out = []
    for c, o in zip(reh.cells, sc.get("orders") or []):
        fw, fl = o.get("first_win", o.get("win")), o.get("first_loss", o.get("loss"))
        if not (o.get("discordant") or fw or fl):
            continue
        rn, ro = list(o.get("runs_new") or [o.get("new")]), list(o.get("runs_old") or [o.get("old")])
        ran = sum(s not in (None, "not run") for s in rn[1:] + ro[1:])
        out.append({"scenario": str(c["scenario"]), "seed": int(c["seed"]), "first": "win" if fw else "loss",
                    "result": "win" if o.get("win") else "loss" if o.get("loss") else "none", "runs_new": rn,
                    "runs_old": ro, "repeats_unfinished": max(0, 2 * int(rerun) - ran)})
    return out


@dataclass
class RehearsalService:
    """Driver side of the spool. `copy_in(inside_path, dst)` copies Jane's library (sandbox path) to a host dir."""

    spool: Path
    orders: dict                 # WO -> cell {scenario, seed, rep}
    rehearse_fn: object
    baseline_pkg: Path
    snap_root: Path
    copy_in: object
    max_rehearsals: int = 3
    max_cells: int = 84
    work_inside: str = "/work"
    on_event: object = None      # fn(dict) for the driver's log / events
    veil_logs: object = None     # fn(rehearsal, rows) -> None: veiled rehearsal shift logs (optional)
    rerun_discordant: int = 0    # lineage 3+ (exam night.rerun_discordant): repeats of each discordant order, both arms
    ship_bar: int | None = None  # the night's wins - losses bar (shown in the table, recorded in the events)
    deadline: float | None = None  # epoch s: the night's last moment for rehearsal shifts (repeats are bounded by it)
    rerun_min_s: float = 300.0   # no repeats start with less than this left before the deadline
    hard_cap: bool = False       # D42: `deadline` is the night's end for every rehearsal job; later answers do not count
    defer_gate: dict | None = None  # D43 (exam night.defer_gate): {"ratio", "slack"}; the score carries `defer`
    max_mb: float | None = None  # D53 (exam night.gpu_train): the library size cap (total and per file); None = 400 / 200
    ship_need: int | None = None  # D131: the ship rule's orders minimum (night/run.py ship_check `need`)
    decided_defer: str = DECIDED_DEFER   # D131: the defer treatment of the decided test (strict; cap / finished tested)
    unsure_max: float | None = None   # D131: a HARD bound on a shift's unsure count, if one is ever shown (None: none)
    code_gate: object = None     # D56 (exam night.library): fn(snapshot, n) -> {"ok", "gate", "text", "error"}, run on
                                 # the snapshot before its rehearsal; a failed check refuses it (it does not count)
    draft_scan: object = None    # D132 (night/draftscan.py): fn(snapshot, tag) -> {"ok", "reason", ...}, run after the
                                 # code gate (source and built module both in the snapshot), before any rehearsal cell;
                                 # not ok (a hit, or the scan could not run): nothing more is rehearsed, the night ends
    scan_void: dict | None = None  # set by the first draft scan that is not ok: {"n", "reason"} (the night's ship reason)
    done: list = field(default_factory=list)
    seen: set = field(default_factory=set)
    threads: list = field(default_factory=list)
    lock: threading.Lock = field(default_factory=threading.Lock)

    def __post_init__(self):
        self.wo_of = {(str(c["scenario"]), int(c["seed"])): wo for wo, c in self.orders.items()}
        (self.spool / "resp").mkdir(parents=True, exist_ok=True)
        os.chmod(self.spool / "resp", 0o755)
        self._status()

    def used(self) -> int:
        # a rehearsal the rig failed to run ("error") is not Jane's: it never counts against tonight's budget
        return len([r for r in self.done if r.status not in ("refused", "error")])

    def _status(self) -> None:
        st = {"rehearsals_used": self.used(), "rehearsals_left": max(0, self.max_rehearsals - self.used()),
              "max_orders_per_rehearsal": self.max_cells, "orders_today": len(self.orders)}
        try:   # D93: a repeat stage that will not finish before the night ends (keys only while one runs)
            st.update(repeat_status([r for r in list(self.done) if r.status == "running"], self.deadline, time.time(),
                                    bool(self.hard_cap)))
        except (KeyError, TypeError, ValueError, AttributeError):
            pass
        p = self.spool / "resp" / "status.json"
        p.write_text(json.dumps(st))
        os.chmod(p, 0o644)
        # the client reads <spool>/status.json; resp/ is the dir we own, so mirror it there via a link-free copy
        try:
            (self.spool / "status.json").write_text(json.dumps(st))
        except OSError:
            pass

    def _respond(self, rid: str, body: dict) -> None:
        text = body.get("text", "")
        if hits(text):  # the table is built from WO ids and fixed words; fail closed anyway
            body = {"id": rid, "status": "error", "text": "the rehearsal rig could not report this run\n"}
        p = self.spool / "resp" / f"{rid}.json"
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(body))
        os.chmod(tmp, 0o644)
        tmp.replace(p)

    def _read_req(self, p: Path) -> dict | None:
        try:
            return json.loads(p.read_text())
        except PermissionError:
            r = subprocess.run(["sudo", "-n", "cat", str(p)], capture_output=True, text=True, timeout=30)
            return json.loads(r.stdout) if r.returncode == 0 else None
        except (OSError, ValueError):
            return None

    def poll(self) -> None:
        rq = self.spool / "req"
        if not rq.is_dir():
            return
        for p in sorted(rq.glob("*.json")):
            rid = p.stem
            if rid in self.seen or not re.fullmatch(r"[\w\-]{1,40}", rid):
                continue
            self.seen.add(rid)
            req = self._read_req(p)
            if req is None:
                continue
            t = threading.Thread(target=self._handle, args=(rid, req), daemon=True, name=f"rehearse-{rid}")
            t.start()
            self.threads.append(t)

    def _refuse(self, rid: str, why: str) -> None:
        with self.lock:
            self.done.append(Rehearsal(len(self.done) + 1, rid, None, None, [], [], status="refused", error=why))
        self._respond(rid, {"id": rid, "status": "refused", "text": f"not run: {why}\n"})
        self._status()

    def _handle(self, rid: str, req: dict) -> None:
        try:
            self._handle_inner(rid, req)
        except Exception as e:  # noqa: BLE001 - a broken rehearsal is an error answer, never a crash of the night
            with self.lock:
                for r in self.done:
                    if r.id == rid and r.status not in ("ok", "refused", "cutoff"):
                        r.status, r.error, r.t1 = "error", repr(e)[:200], time.time()
            self._status()
            if self.on_event:
                self.on_event({"what": "rehearsal-error", "id": rid, "error": repr(e)[:300],
                               "trace": traceback.format_exc()[-1500:]})
            self._respond(rid, {"id": rid, "status": "error",
                                "text": "the rehearsal rig failed on this run; it does not count against tonight's rehearsals\n"})

    def _handle_inner(self, rid: str, req: dict) -> None:
        if self.scan_void is not None:   # D132: a voided night rehearses nothing more
            return self._refuse(rid, SCAN_VOID_TEXT)
        orders = req.get("orders", "all")
        if orders == "all":
            orders = sorted(self.orders)
        if not isinstance(orders, list) or not orders:
            return self._refuse(rid, "name the orders (--orders WO-1234,...) or use --all")
        bad = [o for o in orders if not isinstance(o, str) or not WO.match(o) or o not in self.orders]
        if bad:
            return self._refuse(rid, "unknown work orders: " + ", ".join(sorted(str(b) for b in bad)[:10]))
        orders = sorted(set(orders))
        # two orders can be the same job (a shift that was repeated in the day): rehearse each job once
        seen, uniq = set(), []
        for o in orders:
            c = self.orders[o]
            k = (str(c.get("scenario")), int(c.get("seed", -1)))
            if k not in seen:
                seen.add(k)
                uniq.append(o)
        orders = uniq
        if len(orders) > self.max_cells:
            return self._refuse(rid, f"at most {self.max_cells} orders per rehearsal ({len(orders)} asked)")
        if self.hard_cap and self._past():   # D42: nothing starts after the night's end
            return self._refuse(rid, "the night has ended")
        lib = str(req.get("library") or f"{self.work_inside}/lib")
        if not (lib == self.work_inside or lib.startswith(self.work_inside + "/")) or ".." in lib.split("/"):
            return self._refuse(rid, f"the library must be a folder under {self.work_inside}")
        with self.lock:
            if self.used() >= self.max_rehearsals:
                refuse = True
            else:
                refuse = False
                n = self.used() + 1
                reh = Rehearsal(n, rid, None, None, orders, [self.orders[o] for o in orders])
                self.done.append(reh)
        if refuse:
            return self._refuse(rid, f"tonight's {self.max_rehearsals} rehearsals are used up")
        self._status()
        snap = self.snap_root / f"rehearsal-{n}"
        if snap.exists():   # left by a rehearsal the rig failed (its number is reused: it did not count)
            shutil.rmtree(snap, ignore_errors=True)
        try:
            self.copy_in(lib, snap)
            check_snapshot(snap) if self.max_mb is None else check_snapshot(snap, self.max_mb, self.max_mb)
        except (SnapshotError, OSError, subprocess.SubprocessError) as e:
            reh.status, reh.error, reh.t1 = "refused", str(e)[:200], time.time()
            msg = str(e) if isinstance(e, SnapshotError) else "the library folder could not be read"
            self._respond(rid, {"id": rid, "status": "refused", "text": f"not run: {msg}\n"})
            self._status()
            return
        if self.code_gate is not None:   # D56: build, clippy, replay; the gate installs the built module into snap
            g = self.code_gate(snap, n)
            reh.gate = g
            if not g.get("ok"):
                st = "error" if g.get("error") else "refused"
                reh.status, reh.error, reh.t1 = st, str(g.get("text") or "")[:300], time.time()
                self._respond(rid, {"id": rid, "status": st, "check": g.get("gate"),
                                    "text": f"not run: {g.get('text')}\n"})
                self._status()
                if self.on_event:
                    self.on_event({"what": "rehearsal-code-check-failed", "n": n, "id": rid, "check": g.get("gate"),
                                   "error": g.get("error"), "text": str(g.get("text") or "")[:300]})
                return
        if self.draft_scan is not None:   # D132 condition 2: the draft scan, before any rehearsal cell runs
            with self.lock:
                void = self.scan_void
            sc = None
            if void is None:
                try:
                    sc = self.draft_scan(snap, f"rehearsal-{n}")
                except Exception as e:  # noqa: BLE001 - a scan that cannot run is a hit (fail closed)
                    sc = {"ok": False, "reason": f"scan: could not run ({type(e).__name__})"}
                reh.scan = sc
                if not sc.get("ok"):
                    with self.lock:
                        if self.scan_void is None:
                            self.scan_void = {"n": n, "reason": str(sc.get("reason") or "scan: hit")[:300]}
                        void = self.scan_void
            if void is not None:
                reh.status, reh.error, reh.t1 = "refused", str(void["reason"])[:300], time.time()
                self._respond(rid, {"id": rid, "status": "refused", "text": f"not run: {SCAN_VOID_TEXT}\n"})
                self._status()
                if self.on_event:
                    self.on_event({"what": "rehearsal-scan-void", "n": n, "id": rid, "reason": void["reason"]})
                return
        accept = getattr(self.code_gate, "accepted", None)
        if callable(accept):   # G1: the gate passed and the draft scan (if any) passed: its build cache may stay
            accept(n)
        reh.snapshot, reh.sha = snap, tree_sha(snap)
        reh.pass_t0 = time.time()
        if self.on_event:
            self.on_event({"what": "rehearsal-started", "n": n, "id": rid, "orders": len(orders), "sha": reh.sha})
        try:
            if self.hard_cap:   # D42: the first pass ends by the night's deadline too (never started past it)
                res = {"new": [], "old": []} if self._past() else \
                    self.rehearse_fn([dict(c) for c in reh.cells], str(snap), str(self.baseline_pkg), deadline=self.deadline)
            else:
                res = self.rehearse_fn([dict(c) for c in reh.cells], str(snap), str(self.baseline_pkg))
            reh.pass_t1 = time.time()
        except SnapshotError as e:   # the rig's library check (stage/round.py): no box would install it; Jane is told
            reh.status, reh.error, reh.t1 = "refused", str(e)[:300], time.time()
            self._respond(rid, {"id": rid, "status": "refused", "text": f"not run: {e}\n"})
            self._status()
            if self.on_event:
                self.on_event({"what": "rehearsal-refused", "n": n, "id": rid, "error": str(e)[:300]})
            return
        reh.rows = res
        if self.hard_cap and self._past():
            return self._cutoff(reh, rid, res, None)
        if self.rerun_discordant:
            sc = self._repeat(reh, rid, res)
        else:
            sc = score(reh.cells, res, self.wo_of)
        if self.defer_gate:   # D43: both libraries' would-defer on the shifts they both ran (first pass + repeats)
            sc["defer"] = defer_score(reh.cells, reh.rows, self.defer_gate)
            try:   # D93: the same pairs per work order (the table's column and the top 3); never fails a rehearsal
                dor = defer_by_order(reh.cells, reh.rows, self.wo_of)
                if dor["orders"]:   # nothing measured: the score (and rehearsal-N.json) as before
                    sc["defer_orders"] = dor
            except (KeyError, TypeError, ValueError) as e:
                if self.on_event:
                    self.on_event({"what": "rehearsal-defer-orders-failed", "n": n, "error": repr(e)[:200]})
        errs = errors_score(reh.rows)
        if errs is not None:   # D56: the libraries' own error counters (rows carry them only under floor.liberrors)
            sc["l1_errors"] = errs
        if self.hard_cap and self._past():   # its repeats ran into the night's end
            return self._cutoff(reh, rid, res, sc)
        reh.score, reh.status, reh.t1 = sc, "ok", time.time()
        if self.veil_logs:
            try:
                self.veil_logs(reh, res)
            except (OSError, ValueError, VeilError) as e:
                if self.on_event:
                    self.on_event({"what": "rehearsal-logs-failed", "n": n, "error": repr(e)[:200]})
        left = max(0, self.max_rehearsals - self.used())
        name = lib.replace(self.work_inside + "/", "") or "lib"
        rep = {k: sc[k] for k in ("first_pass_wins", "first_pass_losses", "reran")} if self.rerun_discordant else {}
        if self.defer_gate:
            d = sc["defer"]
            rep["not_sure_per_order"] = {"new": d["new"], "current": d["old"], "bound": d["bound"], "runs": d["pairs"],
                                         "within_bound": d["ok"]}
        if errs is not None:
            rep["library_errors"] = {("current" if a == "old" else a): v for a, v in errs.items()}
        text = table_repeated(sc, n, left, name, int(self.ship_bar or 0)) if self.rerun_discordant else table(sc, n, left, name)
        self._respond(rid, {"id": rid, "status": "ok", "text": text, "wins": sc["wins"], "losses": sc["losses"],
                            "orders": sc["orders"], "rehearsal": n, "left": left, **rep})
        self._status()
        if self.on_event:
            extra = {**rep, "rerun": sc["rerun"], "repeats_run": sc["repeats_run"], "orders": len(sc["orders"]),
                     "ship_floor": self.ship_bar} if self.rerun_discordant else {}
            if self.defer_gate:
                extra.pop("not_sure_per_order", None)
                extra["defer"] = {k: sc["defer"][k] for k in ("pairs", "new", "old", "bound", "ok")}
            if errs is not None:
                extra.pop("library_errors", None)
                extra["l1_errors"] = {a: {k: v[k] for k in ("shifts", "total")} for a, v in errs.items()}
            self.on_event({"what": "rehearsal-finished", "n": n, "id": rid, "wins": sc["wins"], "losses": sc["losses"],
                           "paired": sc["paired"], "wall_s": round(reh.t1 - reh.t0, 1), **extra})

    def _repeat(self, reh: Rehearsal, rid: str, first) -> dict:
        """Lineage 3+: run the first pass's discordant orders `rerun_discordant` more times on both libraries (fresh
        shifts, in parallel, each bounded by the night's deadline) and score the majorities. No time left before the
        deadline: no repeats, and those orders count as not run. A rig failure in a repeat fails the rehearsal (an error
        answer that does not count against tonight's rehearsals), as in the first pass."""
        R = int(self.rerun_discordant)
        disc = discordant(reh.cells, score(reh.cells, first, self.wo_of))
        reh.repeats_orders = len(disc)
        reruns: list = []
        left_s = None if self.deadline is None else self.deadline - time.time()
        if disc and left_s is not None and left_s < self.rerun_min_s:
            reh.repeats_skipped = True
            if self.on_event:
                self.on_event({"what": "rehearsal-repeats-skipped", "n": reh.n, "id": rid, "orders": len(disc),
                               "left_s": round(left_s, 1)})
        elif disc:
            if self.on_event:
                self.on_event({"what": "rehearsal-repeats-started", "n": reh.n, "id": rid, "orders": len(disc),
                               "repeats": R, "left_s": None if left_s is None else round(left_s, 1)})
            try:   # D93: how long the repeats will take at the first pass's pace, for `rehearse --status`
                reh.repeats = {"orders": len(disc), "repeats": R, "t0": time.time(),
                               "est_s": repeat_estimate(reh.cells, first, disc, R, time.time() - (reh.pass_t0 or reh.t0))}
                self._status()
            except (KeyError, TypeError, ValueError, OSError):
                reh.repeats = None
            out: list = [None] * R
            errs: list = []

            def one(i: int) -> None:
                try:
                    out[i - 1] = rows_by_arm(self.rehearse_fn([dict(c) for c in disc], str(reh.snapshot),
                                                              str(self.baseline_pkg), rerun=i, deadline=self.deadline))
                except BaseException as e:  # noqa: BLE001 - re-raised below, in the rehearsal's own thread
                    errs.append(e)

            ts = [threading.Thread(target=one, args=(i,), daemon=True, name=f"rehearse-{rid}-r{i}") for i in range(1, R + 1)]
            for t in ts:
                t.start()
            for t in ts:
                t.join()
            reh.repeats_t1 = time.time()
            reh.repeats = None
            self._status()
            if errs:
                raise errs[0]
            reruns = out
        reh.rows = {**rows_by_arm(first), "reruns": reruns}
        return score_repeated(reh.cells, first, reruns, self.wo_of, R)

    def _past(self) -> bool:
        return self.deadline is not None and time.time() >= self.deadline

    def _cutoff(self, reh: Rehearsal, rid: str, first, sc: dict | None) -> None:
        """D42: the night ended before this rehearsal's answer was in. Its lane jobs stopped at the deadline (their
        unfinished cells end invalid, `cutoff`). D131 (amends D42 item 8): when its result can no longer change
        (decided_at_cap: the first pass complete and every part of the ship check the same over every completion of
        the unfinished cells) it ends as decided and counts (status "ok", wins and losses at their worst case for
        shipping; a decided loss is a finished loss). Otherwise it ends "cutoff": the rows and the counts of what did
        finish are kept for the record, and it never counts toward shipping (last_ok() takes "ok" only)."""
        if sc is None:
            sc = (score_repeated(reh.cells, first, [], self.wo_of, self.rerun_discordant) if self.rerun_discordant
                  else score(reh.cells, first, self.wo_of))
        reruns = list(reh.rows.get("reruns") or []) if isinstance(reh.rows, dict) and "reruns" in reh.rows else []
        dec = decided_at_cap(reh.cells, first, reruns, int(self.rerun_discordant or 0), floor=int(self.ship_bar or 0),
                             need=self.ship_need, defer_gate=self.defer_gate, defer_mode=self.decided_defer,
                             unsure_max=self.unsure_max, repeats_skipped=reh.repeats_skipped)
        done = dec["first_pass"]["done"]
        reh.cut = {"cells_done": done, "cells_cut": len(reh.cells) - done, "first_pass": dec["first_pass"],
                   "repeats": dec["repeats"], "decided": dec["decided"], "why": dec["why"]}
        if dec["decided"]:
            return self._decided(reh, rid, sc, dec)
        reh.score, reh.status, reh.t1 = sc, "cutoff", time.time()
        left = max(0, self.max_rehearsals - self.used())
        text = (f"rehearsal {reh.n}: the night ended before this rehearsal finished ({done} of {len(reh.cells)} orders "
                f"done on both libraries). It was stopped there and does not count; lab ops goes by the last rehearsal "
                f"that finished.\nrehearsals left tonight: {left}\n")
        self._respond(rid, {"id": rid, "status": "cutoff", "text": text, "rehearsal": reh.n, "left": left})
        self._status()
        if self.on_event:
            self.on_event({"what": "rehearsal-cutoff", "n": reh.n, "id": rid, "orders": len(reh.cells), **reh.cut,
                           "wins": sc["wins"], "losses": sc["losses"], "paired": sc["paired"],
                           "wall_s": round(reh.t1 - reh.t0, 1)})

    def _decided(self, reh: Rehearsal, rid: str, sc: dict, dec: dict) -> None:
        """D131: a rehearsal the night's end stopped whose result can no longer change: it counts as finished, with its
        wins and losses (and the defer bound) at their worst case for shipping."""
        sc = {**sc, "wins": dec["score"]["wins"], "losses": dec["score"]["losses"], "wl_range": dec["wl"],
              "decided_at_cap": dec["decided"]}
        if self.defer_gate and dec.get("defer") is not None:
            sc["defer"] = dec["defer"]
        reh.score, reh.status, reh.t1 = sc, "ok", time.time()
        left = max(0, self.max_rehearsals - self.used())
        text = (f"rehearsal {reh.n}: the night ended before its last runs finished ({dec['repeats']['done']} of "
                f"{dec['repeats']['cells']} repeat runs done); no outcome of the rest could change the result, so it "
                f"counts as finished: wins {sc['wins']}, losses {sc['losses']} (the least favourable count).\n"
                f"rehearsals left tonight: {left}\n")
        self._respond(rid, {"id": rid, "status": "ok", "text": text, "wins": sc["wins"], "losses": sc["losses"],
                            "rehearsal": reh.n, "left": left, "decided": dec["decided"]})
        self._status()
        if self.on_event:
            self.on_event({"what": "rehearsal-finished", "n": reh.n, "id": rid, "wins": sc["wins"],
                           "losses": sc["losses"], "paired": sc.get("paired"), "orders": len(reh.cells),
                           "wall_s": round(reh.t1 - reh.t0, 1), "decided_at_cap": dec["decided"], "wl_range": dec["wl"],
                           "first_pass": dec["first_pass"], "repeats": dec["repeats"], "why": dec["why"],
                           **({"defer": {k: sc["defer"].get(k) for k in ("pairs", "new", "old", "bound", "ok")}}
                              if self.defer_gate and sc.get("defer") else {})})

    def wait(self, timeout_s: float) -> None:
        t_end = time.time() + timeout_s
        for t in self.threads:
            t.join(timeout=max(0.0, t_end - time.time()))

    def wait_until(self, t_end: float) -> None:
        """D42: wait for every rehearsal thread until the epoch t_end (short joins against this module's clock)."""
        while time.time() < t_end:
            alive = [t for t in self.threads if t.is_alive()]
            if not alive:
                return
            alive[0].join(timeout=min(1.0, max(0.0, t_end - time.time())))

    def alive(self) -> int:
        """Rehearsal threads (and so their lane jobs) still running."""
        return sum(1 for t in self.threads if t.is_alive())

    def last_ok(self) -> Rehearsal | None:
        ok = [r for r in self.done if r.status == "ok"]
        return max(ok, key=lambda r: r.n) if ok else None

    def last(self) -> Rehearsal | None:
        runs = [r for r in self.done if r.status != "refused"]
        return max(runs, key=lambda r: r.n) if runs else None
