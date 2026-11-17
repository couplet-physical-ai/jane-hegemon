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
                    if r.id == rid and r.status not in ("ok", "refused"):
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
            check_snapshot(snap)
        except (SnapshotError, OSError, subprocess.SubprocessError) as e:
            reh.status, reh.error, reh.t1 = "refused", str(e)[:200], time.time()
            msg = str(e) if isinstance(e, SnapshotError) else "the library folder could not be read"
            self._respond(rid, {"id": rid, "status": "refused", "text": f"not run: {msg}\n"})
            self._status()
            return
        reh.snapshot, reh.sha = snap, tree_sha(snap)
        if self.on_event:
            self.on_event({"what": "rehearsal-started", "n": n, "id": rid, "orders": len(orders), "sha": reh.sha})
        res = self.rehearse_fn([dict(c) for c in reh.cells], str(snap), str(self.baseline_pkg))
        reh.rows = res
        sc = score(reh.cells, res, self.wo_of)
        reh.score, reh.status, reh.t1 = sc, "ok", time.time()
        if self.veil_logs:
            try:
                self.veil_logs(reh, res)
            except (OSError, ValueError, VeilError) as e:
                if self.on_event:
                    self.on_event({"what": "rehearsal-logs-failed", "n": n, "error": repr(e)[:200]})
        left = max(0, self.max_rehearsals - self.used())
        text = table(sc, n, left, lib.replace(self.work_inside + "/", "") or "lib")
        self._respond(rid, {"id": rid, "status": "ok", "text": text, "wins": sc["wins"], "losses": sc["losses"],
                            "orders": sc["orders"], "rehearsal": n, "left": left})
        self._status()
        if self.on_event:
            self.on_event({"what": "rehearsal-finished", "n": n, "id": rid, "wins": sc["wins"], "losses": sc["losses"],
                           "paired": sc["paired"], "wall_s": round(reh.t1 - reh.t0, 1)})

    def wait(self, timeout_s: float) -> None:
        t_end = time.time() + timeout_s
        for t in self.threads:
            t.join(timeout=max(0.0, t_end - time.time()))

    def last_ok(self) -> Rehearsal | None:
        ok = [r for r in self.done if r.status == "ok"]
        return max(ok, key=lambda r: r.n) if ok else None

    def last(self) -> Rehearsal | None:
        runs = [r for r in self.done if r.status != "refused"]
        return max(runs, key=lambda r: r.n) if runs else None
