"""D131 (amends D42 item 8): a rehearsal the night's end stops counts when its result can no longer change.

decided_at_cap on built cases (decided win, decided loss, open on wins - losses, open only on the defer bound, decided
only if an unfinished cell went one way, first pass incomplete, repeats skipped under rerun_min_s), the two real cases of
lineage 11 generation 0 rebuilt from their rows under the three defer readings (strict is D131's; cap and finished are
tested, not adopted), and RehearsalService ending a rehearsal at the hard cap as decided or cut. No fleet, network or
model."""
from __future__ import annotations

import json
import shutil
import tempfile
import time as _time
import unittest
from pathlib import Path

import night.spool as NS
from night.spool import CLIENT, RehearsalService, decided_at_cap, defer_score, score_repeated
from veil.core import lint
from veil.logs import hits
from veil.tests.fixtures import make_library

HERE = Path(__file__).resolve().parent
GATE = {"ratio": 1.25, "slack": 0.5}   # lineage 11's exam night.defer_gate (as lineage 3's)
REAL = json.loads((HERE / "data" / "cutoff_l11_g0.json").read_text())


def cell(i: int) -> dict:
    return {"scenario": f"P4a/nominal/o{i}", "seed": 940100 + i}


def row(c: dict, done: bool | None, unsure: int = 0) -> dict:
    """done True / False = a finished shift (done / not done); None = cut at the deadline."""
    if done is None:
        return {**c, "valid": False, "success": False, "cutoff": True, "invalid_reason": "job timeout"}
    return {**c, "valid": True, "success": bool(done), "strict": True, "l1_unsure": unsure}


def case(first: list[tuple], reps: list[list[tuple]]):
    """first: per order (new, old); reps: per repeat, per order (new, old) for the discordant orders only (the rig runs
    repeats on those). -> (cells, first rows, reruns)."""
    cells = [cell(i) for i in range(len(first))]
    f = {"new": [row(c, a) for c, (a, _) in zip(cells, first)], "old": [row(c, b) for c, (_, b) in zip(cells, first)]}
    disc = [c for c, (a, b) in zip(cells, first) if a is not None and b is not None and bool(a) != bool(b)]
    reruns = [{"new": [row(c, a) for c, (a, _) in zip(disc, r)], "old": [row(c, b) for c, (_, b) in zip(disc, r)]}
              for r in reps]
    return cells, f, reruns


class Decided(unittest.TestCase):
    def test_decided_win(self):
        # 3 wins in the first pass, each repeated twice; one repeat cell of order 0 cut, but its other two runs agree
        cells, f, rr = case([(True, False)] * 3 + [(True, True)] * 2,
                            [[(True, False), (True, False), (True, False)], [(None, False), (True, False), (True, False)]])
        d = decided_at_cap(cells, f, rr, 2, floor=2, need=5)
        self.assertEqual((d["decided"], d["wl"], d["score"]), ("win", [3, 3], {"wins": 3, "losses": 0}))
        self.assertEqual((d["first_pass"], d["repeats"]), ({"orders": 5, "done": 5, "cut": 0},
                                                           {"cells": 12, "done": 11, "cut": 1}))

    def test_decided_loss(self):
        # one win and one loss closed, the third order open: at most 1 - 0 ... W - L <= 1 < floor 2 whatever happens
        cells, f, rr = case([(True, False), (False, True), (True, False)],
                            [[(True, False), (False, True), (None, None)], [(True, False), (False, True), (None, None)]])
        d = decided_at_cap(cells, f, rr, 2, floor=2)
        self.assertEqual((d["decided"], d["wl"]), ("loss", [-1, 1]))
        self.assertIn("< 2 under every completion", d["why"])

    def test_open_on_wins_minus_losses_is_not_decided(self):
        # two orders each with one repeat run left on both libraries: each can still end win or not
        # orders 0 and 1: the first repeat disagreed with the first pass, the second never finished on either library
        cells, f, rr = case([(True, False)] * 3, [[(False, True), (False, True), (True, False)],
                                                   [(None, None), (None, None), (True, False)]])
        d = decided_at_cap(cells, f, rr, 2, floor=2)
        self.assertIsNone(d["decided"])
        self.assertEqual(d["wl"], [-1, 3])
        self.assertIn("wins - losses -1..3 against 2", d["why"])

    def test_decided_only_if_an_unfinished_cell_goes_one_way_is_not_decided(self):
        # W - L is 1 closed + one order whose last old run decides it: 2 if that run is not done, 1 if done: still cut
        cells, f, rr = case([(True, False), (True, False)], [[(True, False), (True, True)], [(True, False), (True, None)]])
        d = decided_at_cap(cells, f, rr, 2, floor=2)
        self.assertEqual((d["decided"], d["wl"]), (None, [1, 2]))

    def test_open_only_on_the_defer_bound(self):
        # wins - losses closed at 3 (floor 2), one repeat cell cut whose other side finished valid: a defer pair can
        # still form with any count: strict (D131) -> not decided; without the gate -> a decided win
        cells, f, rr = case([(True, False)] * 3, [[(True, False)] * 3, [(None, False), (True, False), (True, False)]])
        d = decided_at_cap(cells, f, rr, 2, floor=2, defer_gate=GATE)
        self.assertEqual((d["decided"], d["wl"]), (None, [3, 3]))
        self.assertEqual((d["defer"]["open_pairs"], d["defer"]["ok"]), (1, None))
        self.assertIn("defer bound open", d["why"])
        self.assertEqual(decided_at_cap(cells, f, rr, 2, floor=2)["decided"], "win")
        # a HARD bound, if one were shown (unsure_max), makes it a worst-case computation: 0 per shift -> decided
        self.assertEqual(decided_at_cap(cells, f, rr, 2, floor=2, defer_gate=GATE, unsure_max=0)["decided"], "win")
        # an invalid finished side cannot pair: nothing open on the defer bound
        rr[1]["old"][0].update(valid=False, success=False, invalid_reason="infra")
        self.assertEqual(decided_at_cap(cells, f, rr, 2, floor=2, defer_gate=GATE)["decided"], "win")

    def test_first_pass_incomplete_is_not_decided(self):
        cells, f, rr = case([(True, False)] * 4 + [(None, False)], [])
        d = decided_at_cap(cells, f, rr, 2, floor=2)
        self.assertIsNone(d["decided"])
        self.assertEqual(d["first_pass"], {"orders": 5, "done": 4, "cut": 1})
        self.assertIn("first pass incomplete (4 of 5", d["why"])

    def test_no_repeat_started_is_open(self):
        # the first pass is in, the night ends before any repeat: 3 first-pass wins can each still become not run
        cells, f, rr = case([(True, False)] * 3, [])
        d = decided_at_cap(cells, f, rr, 2, floor=2)
        self.assertEqual((d["decided"], d["wl"], d["repeats"]["cut"]), (None, [-3, 3], 12))

    def test_repeats_skipped_under_rerun_min_s_are_not_run(self):
        # rerun_min_s skipped the repeats (today's rule: those orders count as not run): nothing is open, 0 < 2
        cells, f, rr = case([(True, False)] * 3, [])
        d = decided_at_cap(cells, f, rr, 2, floor=2, repeats_skipped=True)
        self.assertEqual((d["decided"], d["wl"]), ("loss", [0, 0]))

    def test_orders_minimum(self):
        cells, f, rr = case([(True, False)] * 3, [[(True, False)] * 3, [(True, False), (True, False), (None, False)]])
        self.assertEqual(decided_at_cap(cells, f, rr, 2, floor=2, need=3)["decided"], "win")
        self.assertEqual(decided_at_cap(cells, f, rr, 2, floor=2, need=4)["decided"], "loss")

    def test_all_finished_is_the_ordinary_score(self):
        cells, f, rr = case([(True, False), (False, True), (True, False), (True, True)],
                            [[(True, False), (False, True), (True, True)], [(True, False), (True, True), (False, True)]])
        wo = {(c["scenario"], c["seed"]): f"WO-{i}" for i, c in enumerate(cells)}
        sc = score_repeated(cells, f, rr, wo, 2)
        d = decided_at_cap(cells, f, rr, 2, floor=0, defer_gate=GATE)
        self.assertEqual((d["wl"], d["score"]), ([sc["wins"] - sc["losses"]] * 2,
                                                 {"wins": sc["wins"], "losses": sc["losses"]}))
        ds = defer_score(cells, {**f, "reruns": rr}, GATE)
        self.assertEqual((d["defer"]["pairs"], d["defer"]["ok"]), (ds["pairs"], ds["ok"]))

    def test_bad_mode(self):
        with self.assertRaises(ValueError):
            decided_at_cap([], {"new": [], "old": []}, [], 2, floor=2, defer_mode="loose")


class RealCases(unittest.TestCase):
    """Lineage 11 generation 0, nights base (84 orders, 70 of 72 repeat cells) and n6 (55 orders, 39 of 48)."""

    def real(self, name: str):
        d = REAL[name]
        cells = [{"scenario": r["scenario"], "seed": r["seed"]} for r in d["new"]]
        first = {"new": d["new"], "old": d["old"]}
        reruns = [{"new": d["new-r1"], "old": d["old-r1"]}, {"new": d["new-r2"], "old": d["old-r2"]}]
        return cells, first, reruns

    def test_base(self):
        cells, first, rr = self.real("base")
        res = {m: decided_at_cap(cells, first, rr, 2, floor=2, need=51, defer_gate=GATE, defer_mode=m)
               for m in NS.DEFER_MODES}
        s = res["strict"]
        self.assertEqual((s["wl"], s["score"]), ([15, 15], {"wins": 15, "losses": 0}))   # closed on wins and losses
        self.assertEqual((s["first_pass"], s["repeats"]), ({"orders": 84, "done": 84, "cut": 0},
                                                           {"cells": 72, "done": 70, "cut": 2}))
        self.assertEqual((s["decided"], s["defer"]["open_pairs"]), (None, 2))   # D131 (strict): not decided
        self.assertEqual(res["cap"]["decided"], "win")       # (C) needs 58 per open shift, the largest seen is 28
        self.assertEqual(res["cap"]["defer"]["unsure_max"], 28)
        self.assertEqual(res["finished"]["decided"], "win")  # (F) 0.61 <= 1.581 on the 118 finished pairs
        self.assertEqual((res["finished"]["defer"]["pairs"], res["finished"]["defer"]["bound"]), (118, 1.581))

    def test_n6(self):
        cells, first, rr = self.real("n6")
        res = {m: decided_at_cap(cells, first, rr, 2, floor=2, need=51, defer_gate=GATE, defer_mode=m)
               for m in NS.DEFER_MODES}
        s = res["strict"]
        self.assertEqual(s["wl"][0], 9)                      # at least 9 - 0 whatever the open cells do
        self.assertEqual((s["first_pass"], s["repeats"]), ({"orders": 55, "done": 55, "cut": 0},
                                                           {"cells": 48, "done": 39, "cut": 9}))
        self.assertEqual((s["decided"], s["defer"]["open_pairs"]), (None, 9))
        self.assertIsNone(res["cap"]["decided"])             # (C) needs 9.5 per open shift, the largest seen is 25
        self.assertEqual(res["finished"]["decided"], "win")  # (F) 0.686 <= 1.839 on the 70 finished pairs


class Service(unittest.TestCase):
    """RehearsalService at the hard cap: the repeats run into the deadline with one cell cut (real time)."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jh-d131-"))
        self.work = self.tmp / "work"
        (self.work / "bin").mkdir(parents=True)
        (self.work / "bin" / "rehearse").write_text(CLIENT)
        make_library(self.work / "lib")
        self.base = make_library(self.tmp / "base")
        self.spool = self.tmp / "spool"
        (self.spool / "req").mkdir(parents=True)
        self.orders = {f"WO-100{i}": {"scenario": f"P4a/nominal/o{i}", "seed": 940100 + i, "rep": 0} for i in range(4)}
        self.events = []
        self.old_done = [False, False, False, True]   # first pass: 3 wins, 1 tie
        self.cut_rerun: dict = {}                     # rerun -> cells index cut in the new arm

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def rig(self, cells, lib, base, rerun=0, deadline=None, **kw):
        new = [{**c, "valid": True, "success": True, "strict": True, "l1_unsure": 0, "usd": 0.1} for c in cells]
        old = [{**c, "valid": True, "success": self.old_done[int(c["scenario"][-1])], "strict": True, "l1_unsure": 1,
                "usd": 0.1} for c in cells]
        if rerun and rerun in self.cut_rerun:   # the lanes stop at the deadline
            _time.sleep(max(0.0, deadline - _time.time()) + 0.05)
            new[self.cut_rerun[rerun]].update(valid=False, success=False, cutoff=True, invalid_reason="job timeout")
            new[self.cut_rerun[rerun]].pop("l1_unsure")
        return {"new": new, "old": old}

    def svc(self, **kw) -> RehearsalService:
        return RehearsalService(spool=self.spool, orders=self.orders, rehearse_fn=self.rig, baseline_pkg=self.base,
                                snap_root=self.tmp / "snaps", copy_in=lambda s, d: shutil.copytree(s, d, symlinks=True),
                                max_rehearsals=3, max_cells=84, work_inside=str(self.work), on_event=self.events.append,
                                deadline=_time.time() + 0.5, hard_cap=True, rerun_discordant=2, ship_bar=2,
                                rerun_min_s=0.1, ship_need=4, **kw)

    def resp(self, rid: str) -> dict:
        return json.loads((self.spool / "resp" / f"{rid}.json").read_text())

    def test_decided_win_counts(self):
        self.cut_rerun = {2: 0}
        s = self.svc()
        s._handle("r1", {"id": "r1", "library": f"{self.work}/lib", "orders": "all"})
        r = s.done[0]
        self.assertEqual(r.status, "ok")
        self.assertIs(s.last_ok(), r)                        # it counts toward shipping
        self.assertEqual((r.score["wins"], r.score["losses"], r.score["decided_at_cap"]), (3, 0, "win"))
        self.assertEqual((r.cut["cells_done"], r.cut["first_pass"], r.cut["repeats"], r.cut["decided"]),
                         (4, {"orders": 4, "done": 4, "cut": 0}, {"cells": 12, "done": 11, "cut": 1}, "win"))
        resp = self.resp("r1")
        self.assertEqual((resp["status"], resp["decided"]), ("ok", "win"))
        self.assertEqual((lint(resp["text"]), hits(json.dumps(resp))), ([], []))
        ev = [e for e in self.events if e["what"] == "rehearsal-finished"]
        self.assertEqual([(e["decided_at_cap"], e["wl_range"]) for e in ev], [("win", [3, 3])])
        self.assertFalse(any(e["what"] == "rehearsal-cutoff" for e in self.events))

    def test_open_on_defer_is_cut(self):
        self.cut_rerun = {2: 0}
        s = self.svc(defer_gate=GATE)
        s._handle("r1", {"id": "r1", "library": f"{self.work}/lib", "orders": "all"})
        r = s.done[0]
        self.assertEqual((r.status, r.cut["decided"]), ("cutoff", None))
        self.assertIsNone(s.last_ok())
        self.assertIn("defer bound open", r.cut["why"])
        self.assertEqual(self.resp("r1")["status"], "cutoff")
        ev = [e for e in self.events if e["what"] == "rehearsal-cutoff"]
        self.assertEqual([(e["cells_done"], e["repeats"]) for e in ev], [(4, {"cells": 12, "done": 11, "cut": 1})])

    def test_open_on_wins_minus_losses_is_cut(self):
        self.old_done = [False, False, True, True]          # 2 wins: one open order can take W - L below the floor
        self.cut_rerun = {1: 0, 2: 0}
        s = self.svc()
        s._handle("r1", {"id": "r1", "library": f"{self.work}/lib", "orders": "all"})
        r = s.done[0]
        self.assertEqual((r.status, r.cut["decided"], r.cut["repeats"]), ("cutoff", None, {"cells": 8, "done": 6, "cut": 2}))
        self.assertIsNone(s.last_ok())


if __name__ == "__main__":
    unittest.main()
