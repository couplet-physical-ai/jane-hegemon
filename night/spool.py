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
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import re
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
    rehearse --status           rehearsals used and left tonight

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
        print(open(p).read() if os.path.exists(p) else "{}")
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


def _done(row: dict | None) -> str:
    if not row or not row.get("valid", True):
        return "not run"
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
        win = new == "done" and old in ("not done", "disturbed station")
        loss = old == "done" and new in ("not done", "disturbed station")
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
                     win=new == "done" and old in NOT_DONE, loss=old == "done" and new in NOT_DONE)
            reran += 1
        paired += o["new"] != "not run" and o["old"] != "not run"
        wins += o["win"]
        losses += o["loss"]
        orders.append(o)
    usd = fp["usd"] + sum(float(r.get("usd") or 0) for x in reruns for rows in rows_by_arm(x).values() for r in rows)
    return {"orders": orders, "wins": wins, "losses": losses, "paired": paired, "usd": round(usd, 4),
            "first_pass_wins": fp["wins"], "first_pass_losses": fp["losses"], "first_pass_paired": fp["paired"],
            "reran": reran, "rerun": int(rerun), "repeats_run": len(reruns)}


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
    L = [f"rehearsal {n}: {lib_name} vs the robot's current library, fast layer alone, {len(sc['orders'])} orders",
         "", "| work order | new | current | |", "|---|---|---|---|"]
    for o in sorted(sc["orders"], key=lambda o: o["work_order"]):
        mark = "win" if o["win"] else "loss" if o["loss"] else ""
        if o.get("repeated"):
            rn, ro = (sum(s != "not run" for s in o[x]) for x in ("runs_new", "runs_old"))
            dn, do = (sum(s == "done" for s in o[x]) for x in ("runs_new", "runs_old"))
            rep = f"repeated: new done {dn} of {rn}, current done {do} of {ro}"
            mark = f"{mark}, {rep}" if mark else rep
        elif o.get("discordant"):
            mark = f"first time: new {o['first_new']}, current {o['first_old']}; not repeated"
        L.append(f"| {o['work_order']} | {o['new']} | {o['old']} | {mark} |")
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
          *error_lines(sc.get("l1_errors")),
          f"rehearsals left tonight: {left}"]
    return "\n".join(L) + "\n"


def table(sc: dict, n: int, left: int, lib_name: str) -> str:
    L = [f"rehearsal {n}: {lib_name} vs the robot's current library, fast layer alone, {len(sc['orders'])} orders",
         "", "| work order | new | current | |", "|---|---|---|---|"]
    for o in sorted(sc["orders"], key=lambda o: o["work_order"]):
        mark = "win" if o["win"] else "loss" if o["loss"] else ""
        L.append(f"| {o['work_order']} | {o['new']} | {o['old']} | {mark} |")
    nd = sum(o["new"] == "done" for o in sc["orders"])
    od = sum(o["old"] == "done" for o in sc["orders"])
    L += ["", f"done: new {nd}, current {od}; wins {sc['wins']}, losses {sc['losses']}, "
              f"wins - losses = {sc['wins'] - sc['losses']}; both ran: {sc['paired']} of {len(sc['orders'])}",
          *(defer_lines(sc["defer"]) if sc.get("defer") else []),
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
    cut: dict | None = None      # hard cap (D42): {cells_done, cells_cut} of a rehearsal the night's end stopped
    gate: dict | None = None     # D56 (exam night.library): the code gate's answer for this library, when there is one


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
    code_gate: object = None     # D56 (exam night.library): fn(snapshot, n) -> {"ok", "gate", "text", "error"}, run on
                                 # the snapshot before its rehearsal; a failed check refuses it (it does not count)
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
        reh.snapshot, reh.sha = snap, tree_sha(snap)
        if self.on_event:
            self.on_event({"what": "rehearsal-started", "n": n, "id": rid, "orders": len(orders), "sha": reh.sha})
        try:
            if self.hard_cap:   # D42: the first pass ends by the night's deadline too (never started past it)
                res = {"new": [], "old": []} if self._past() else \
                    self.rehearse_fn([dict(c) for c in reh.cells], str(snap), str(self.baseline_pkg), deadline=self.deadline)
            else:
                res = self.rehearse_fn([dict(c) for c in reh.cells], str(snap), str(self.baseline_pkg))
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
        reruns: list = []
        left_s = None if self.deadline is None else self.deadline - time.time()
        if disc and left_s is not None and left_s < self.rerun_min_s:
            if self.on_event:
                self.on_event({"what": "rehearsal-repeats-skipped", "n": reh.n, "id": rid, "orders": len(disc),
                               "left_s": round(left_s, 1)})
        elif disc:
            if self.on_event:
                self.on_event({"what": "rehearsal-repeats-started", "n": reh.n, "id": rid, "orders": len(disc),
                               "repeats": R, "left_s": None if left_s is None else round(left_s, 1)})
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
            if errs:
                raise errs[0]
            reruns = out
        reh.rows = {**rows_by_arm(first), "reruns": reruns}
        return score_repeated(reh.cells, first, reruns, self.wo_of, R)

    def _past(self) -> bool:
        return self.deadline is not None and time.time() >= self.deadline

    def _cutoff(self, reh: Rehearsal, rid: str, first, sc: dict | None) -> None:
        """D42: the night ended before this rehearsal's answer was in. Its lane jobs stopped at the deadline (their
        unfinished cells end invalid, `cutoff`). It ends "cutoff": the rows and the counts of what did finish are kept
        for the record, and it never counts toward shipping (last_ok() takes "ok" only)."""
        if sc is None:
            sc = (score_repeated(reh.cells, first, [], self.wo_of, self.rerun_discordant) if self.rerun_discordant
                  else score(reh.cells, first, self.wo_of))
        idx = {a: _index(rows) for a, rows in rows_by_arm(first).items()}

        def finished(arm: str, c: dict) -> bool:
            r = idx[arm].get((str(c["scenario"]), int(c["seed"])))
            return r is not None and not r.get("cutoff")

        done = sum(1 for c in reh.cells if finished("new", c) and finished("old", c))
        reh.cut = {"cells_done": done, "cells_cut": len(reh.cells) - done}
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
