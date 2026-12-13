"""L13 dynamics cells at night (scoring.md section 9 "night ship rule", l13-build.md B4; jh-l13-dynwire): a dynamics
row (stage/lanes.py dyn_row: valid, `dyn`, `score` = the run score) is a WIN when new - current >= 0.1, a LOSS when
<= -0.1, else a tie; repeated, a library's outcome is the median run score of a strict majority of finished runs; a cut
repeat is decided only when every completion agrees. Static rows are scored, repeated, decided and tabled exactly as
night/spool.py at 89914cce (loaded beside the current one, on random row sets). No fleet, network or model."""
from __future__ import annotations

import importlib.util
import json
import os
import random
import shutil
import subprocess
import sys
import tempfile
import time as _time
import unittest
from pathlib import Path

import night.spool as NS
from night import run as NR
from night.spool import CLIENT, RehearsalService, decided_at_cap, score, score_repeated
from veil.core import lint
from veil.logs import hits
from veil.tests.fixtures import make_library

REPO = Path(__file__).resolve().parents[2]
BASE_COMMIT = "89914cce"
_BASE = {}


def base_spool():
    if "m" in _BASE:
        return _BASE["m"]
    r = subprocess.run(["git", "-C", str(REPO), "show", f"{BASE_COMMIT}:night/spool.py"], capture_output=True, text=True,
                       timeout=30, env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
    if r.returncode != 0:
        raise unittest.SkipTest(f"git show {BASE_COMMIT}: {r.stderr.strip()[:200]}")
    d = Path(tempfile.mkdtemp(prefix="spool-base-"))
    f = d / "spool_base.py"
    f.write_text(r.stdout)
    spec = importlib.util.spec_from_file_location("spool_base", f)
    m = importlib.util.module_from_spec(spec)
    sys.modules["spool_base"] = m   # its dataclasses look their module up
    spec.loader.exec_module(m)
    shutil.rmtree(d, ignore_errors=True)
    _BASE["m"] = m
    return m


def cell(i: int) -> dict:
    return {"scenario": f"T1350/nominal/o{i}", "seed": 940100 + i}


def drow(c: dict, sc: float | None) -> dict:
    """A dynamics row with run score `sc`; None = cut at the deadline."""
    if sc is None:
        return {**c, "valid": False, "success": False, "cutoff": True, "invalid_reason": "job timeout"}
    return {**c, "valid": True, "success": sc >= 0.6, "score": sc, "strict": sc >= 0.6,
            "dyn": {"run_score": sc, "K": 5, "worst_k": 2}}


def wo(cells):
    return {(c["scenario"], c["seed"]): f"WO-{1000 + i}" for i, c in enumerate(cells)}


class Rule(unittest.TestCase):
    def test_margin(self):
        cases = [(0.5, 0.4, "win"), (0.55, 0.45, "win"), (0.45, 0.4, ""), (0.4, 0.45, ""), (0.4, 0.5, "loss"),
                 (0.3, 0.45, "loss"), (1.0, 0.0, "win"), (0.35, 0.3, ""), (0.6, 0.5, "win"), (0.7, 0.8, "loss"),
                 (0.5, 0.5, "")]
        cells = [cell(i) for i in range(len(cases))]
        res = {"new": [drow(c, a) for c, (a, _, _) in zip(cells, cases)],
               "old": [drow(c, b) for c, (_, b, _) in zip(cells, cases)]}
        sc = score(cells, res, wo(cells))
        got = {o["work_order"]: ("win" if o["win"] else "loss" if o["loss"] else "") for o in sc["orders"]}
        self.assertEqual([got[f"WO-{1000 + i}"] for i in range(len(cases))], [w for *_, w in cases])
        self.assertEqual((sc["wins"], sc["losses"], sc["paired"]), (4, 3, len(cases)))

    def test_invalid_is_not_run(self):
        cells = [cell(0), cell(1)]
        res = {"new": [drow(cells[0], 0.9), {**cells[1], "valid": False, "invalid_reason": "apparatus: x"}],
               "old": [{**cells[0], "valid": False}, drow(cells[1], 0.0)]}
        sc = score(cells, res, wo(cells))
        self.assertEqual((sc["wins"], sc["losses"], sc["paired"]), (0, 0, 0))
        self.assertEqual({o["new"] for o in sc["orders"]} | {o["old"] for o in sc["orders"]},
                         {"score 0.9", "not run", "score 0"})

    def test_repeats_take_the_median(self):
        cells = [cell(i) for i in range(4)]
        first = {"new": [drow(c, s) for c, s in zip(cells, (0.6, 0.6, 0.6, 0.4))],
                 "old": [drow(c, s) for c, s in zip(cells, (0.4, 0.4, 0.4, 0.4))]}
        rr = [{"new": [drow(c, s) for c, s in zip(cells[:3], (0.6, 0.4, None))],
               "old": [drow(c, s) for c, s in zip(cells[:3], (0.4, 0.45, None))]},
              {"new": [drow(c, s) for c, s in zip(cells[:3], (0.2, 0.4, None))],
               "old": [drow(c, s) for c, s in zip(cells[:3], (0.4, 0.5, None))]}]
        sc = score_repeated(cells, first, rr, wo(cells), 2)
        by = {o["work_order"]: o for o in sc["orders"]}
        # order 0: new 0.6, 0.6, 0.2 -> 0.6; old 0.4 -> win. order 1: new 0.6, 0.4, 0.4 -> 0.4; old 0.4, 0.45, 0.5 ->
        # 0.45: tie. order 2: only the first run finished (1 of 3): not run on both. order 3: tie, never repeated.
        self.assertEqual([(by[f"WO-{1000 + i}"]["new"], by[f"WO-{1000 + i}"]["old"]) for i in range(4)],
                         [("score 0.6", "score 0.4"), ("score 0.4", "score 0.45"), ("not run", "not run"),
                          ("score 0.4", "score 0.4")])
        self.assertEqual((sc["wins"], sc["losses"], sc["first_pass_wins"]), (1, 0, 3))
        txt = NS.table_repeated(sc, 1, 2, "lib", 2)
        self.assertIn("repeated: new run scores 0.6, 0.6, 0.2, current 0.4, 0.4, 0.4 (the median counts)", txt)
        self.assertIn("win (run score +0.20; 0.1 or more decides)", txt)
        self.assertEqual((lint(txt), hits(txt)), ([], []))
        self.assertEqual((lint(NS.table(score(cells, first, wo(cells)), 1, 2, "lib")), []), ([], []))

    def test_ship_check_reads_the_dynamics_wins(self):
        cells = [cell(i) for i in range(6)]
        res = {"new": [drow(c, s) for c, s in zip(cells, (0.6, 0.7, 0.5, 0.4, 0.4, 0.4))],
               "old": [drow(c, 0.4) for c in cells]}
        sc = score(cells, res, wo(cells))

        snap = make_library(Path(tempfile.mkdtemp(prefix="dynship-snap-")), k=2)
        self.addCleanup(shutil.rmtree, snap, True)

        class Last:
            score, orders, snapshot = sc, list(range(6)), snap
        ok, why, _ = NR.ship_check(Last, 6, {"ship": {"wins_minus_losses_min": 3, "full_set_frac": 1.0}}, 1,
                                   need_test=False)
        self.assertEqual(sc["wins"] - sc["losses"], 3)
        self.assertEqual((ok, why), (True, "ok"))
        sc2 = score(cells, {**res, "new": [drow(c, 0.45) for c in cells]}, wo(cells))   # +0.05 everywhere: all ties

        class Last2:
            score, orders, snapshot = sc2, list(range(6)), snap
        ok2, why2, _ = NR.ship_check(Last2, 6, {"ship": {"wins_minus_losses_min": 1, "full_set_frac": 1.0}}, 1,
                                     need_test=False)
        self.assertFalse(ok2)
        self.assertIn("wins - losses = 0 < 1", why2)


class DecidedAtCap(unittest.TestCase):
    def setUp(self):
        self.cells = [cell(i) for i in range(3)]
        self.first = {"new": [drow(c, 0.6) for c in self.cells], "old": [drow(c, 0.4) for c in self.cells]}

    def test_open_repeat_that_cannot_change_the_order(self):
        # order 0 repeated: new 0.6, 0.6, (open); old 0.4, 0.4, (open): medians stay 0.6 / 0.4 -> a win whatever ends
        rr = [{"new": [drow(c, 0.6) for c in self.cells], "old": [drow(c, 0.4) for c in self.cells]},
              {"new": [drow(c, None) for c in self.cells], "old": [drow(c, None) for c in self.cells]}]
        d = decided_at_cap(self.cells, self.first, rr, 2, floor=3)
        self.assertEqual((d["decided"], d["wl"]), ("win", [3, 3]))

    def test_open_repeat_that_can(self):
        # new 0.6, 0.4, (open); old 0.4, 0.5, (open): the open runs decide win / tie / loss -> not decided at 3
        rr = [{"new": [drow(c, 0.4) for c in self.cells], "old": [drow(c, 0.5) for c in self.cells]},
              {"new": [drow(c, None) for c in self.cells], "old": [drow(c, None) for c in self.cells]}]
        d = decided_at_cap(self.cells, self.first, rr, 2, floor=3)
        self.assertIsNone(d["decided"])
        self.assertEqual(d["wl"][1], 3)
        self.assertLess(d["wl"][0], 0)   # every order can still end a loss
        self.assertEqual(decided_at_cap(self.cells, self.first, rr, 2, floor=4)["decided"], "loss")


class StaticIsTheBaseCommits(unittest.TestCase):
    """Random static rehearsals (done / not done / disturbed station / invalid / cut, l1_unsure counts): every score,
    repeat score, cap decision and table the base commit's."""

    def rows(self, rnd, cells, cut=False):
        out = []
        for c in cells:
            k = rnd.random()
            if cut and k < 0.15:
                out.append({**c, "valid": False, "success": False, "cutoff": True, "invalid_reason": "job timeout"})
            elif k < 0.25:
                out.append({**c, "valid": False, "success": False, "invalid_reason": "apparatus"})
            else:
                r = {**c, "valid": True, "success": rnd.random() < 0.5, "strict": True, "l1_unsure": rnd.randint(0, 3)}
                if rnd.random() < 0.2:
                    r["failure_mode"] = "disturbed station"
                    r["success"] = False
                out.append(r)
        return out

    def test_random_rehearsals(self):
        B = base_spool()
        rnd = random.Random(1350)
        gate = {"ratio": 1.25, "slack": 0.5}
        for trial in range(150):
            cells = [{"scenario": f"P4a/nominal/o{i}", "seed": 940100 + i} for i in range(rnd.randint(1, 12))]
            w = wo(cells)
            first = {"new": self.rows(rnd, cells), "old": self.rows(rnd, cells)}
            rr = [{"new": self.rows(rnd, cells, cut=True), "old": self.rows(rnd, cells, cut=True)}
                  for _ in range(rnd.choice((1, 2)))]
            R = len(rr)
            self.assertEqual(NS.score(cells, first, w), B.score(cells, first, w), trial)
            a, b = NS.score_repeated(cells, first, rr, w, R), B.score_repeated(cells, first, rr, w, R)
            self.assertEqual(a, b, trial)
            self.assertEqual(NS.table_repeated(a, 1, 2, "lib", 2), B.table_repeated(b, 1, 2, "lib", 2), trial)
            self.assertEqual(NS.table(NS.score(cells, first, w), 1, 2, "lib"), B.table(B.score(cells, first, w), 1, 2, "lib"))
            for kw in ({}, {"defer_gate": gate}, {"defer_gate": gate, "defer_mode": "cap"}, {"repeats_skipped": True}):
                self.assertEqual(NS.decided_at_cap(cells, first, rr, R, floor=2, **kw),
                                 B.decided_at_cap(cells, first, rr, R, floor=2, **kw), (trial, kw))
            for st in (["done", "not done", None], ["not run", None, None], ["done", "done", "disturbed station"]):
                self.assertEqual(NS._majorities(st, 3), B._majorities(st, 3))
                self.assertEqual(NS.majority([s for s in st if s], 3), B.majority([s for s in st if s], 3))


class Service(unittest.TestCase):
    """RehearsalService end to end with dynamics rows: the veiled table, wins / losses by the margin, the response."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jh-dynship-"))
        self.work = self.tmp / "work"
        (self.work / "bin").mkdir(parents=True)
        (self.work / "bin" / "rehearse").write_text(CLIENT)
        make_library(self.work / "lib")
        self.base = make_library(self.tmp / "base")
        self.spool = self.tmp / "spool"
        (self.spool / "req").mkdir(parents=True)
        self.orders = {f"WO-100{i}": {"scenario": f"T1350/nominal/o{i}", "seed": 940100 + i, "rep": 0} for i in range(4)}
        self.new = [0.6, 0.6, 0.45, 0.2]   # win, win, tie, loss against 0.4
        self.events = []

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def rig(self, cells, lib, base, rerun=0, deadline=None, **kw):
        return {"new": [{**drow(c, self.new[int(c["scenario"][-1])]), "usd": 0.1} for c in cells],
                "old": [{**drow(c, 0.4), "usd": 0.1} for c in cells]}

    def test_rehearsal(self):
        s = RehearsalService(spool=self.spool, orders=self.orders, rehearse_fn=self.rig, baseline_pkg=self.base,
                             snap_root=self.tmp / "snaps", copy_in=lambda a, b: shutil.copytree(a, b, symlinks=True),
                             max_rehearsals=3, max_cells=84, work_inside=str(self.work), on_event=self.events.append,
                             deadline=_time.time() + 60, rerun_discordant=2, ship_bar=1, ship_need=4,
                             rerun_min_s=0.1)
        s._handle("r1", {"id": "r1", "library": f"{self.work}/lib", "orders": "all"})
        r = s.done[0]
        self.assertEqual(r.status, "ok")
        self.assertEqual(r.score["repeats_run"], 2)
        self.assertEqual((r.score["wins"], r.score["losses"]), (2, 1))   # the repeats agree with the first pass
        resp = json.loads((self.spool / "resp" / "r1.json").read_text())
        self.assertEqual((resp["wins"], resp["losses"]), (2, 1))
        self.assertIn("win (run score +0.20; 0.1 or more decides)", resp["text"])
        self.assertIn("loss (run score -0.20; 0.1 or more decides)", resp["text"])
        self.assertIn("tie (run score +0.05; 0.1 or more decides)", resp["text"])
        self.assertEqual((lint(resp["text"]), hits(json.dumps(resp))), ([], []))


if __name__ == "__main__":
    unittest.main()
