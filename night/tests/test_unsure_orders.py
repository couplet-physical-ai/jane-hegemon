"""D93: Jane sees not-sure counts per order. The rehearsal table's per-order column (new / current, summed over the
first pass and the repeats as defer_score pairs them), the top 3 orders by share of the excess, the monitor / decide
split only when rows carry l1_kinds, the README's "Handing on" lines, lab-check's per-order counts on the replay, and
`rehearse --status` warning when the repeats cannot finish before the night ends. Fake rigs only."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from night import jlbuild as JL
from night.run import night_rule, readme
from night.spool import (CLIENT, Rehearsal, RehearsalService, defer_by_order, defer_score, repeat_estimate,
                         repeat_status, table, table_repeated, unsure_order_lines)
from night.tests import l2_golden as G
from night.tests.test_jl import GENERIC_LIKE, replay_logs, write
from veil.core import lint
from veil.logs import hits
from veil.tests.fixtures import make_library

REPO = Path(__file__).resolve().parents[2]
GATE = {"ratio": 1.25, "slack": 0.5}
RULE_G = {"rerun_discordant": 2, "ship_floor": 2, "hard_cap": True, "defer_gate": GATE}


def cell(i: int) -> dict:
    return {"scenario": f"P4a/c{i}/reg", "seed": 940100 + i, "rep": 0}


def r(c: dict, unsure=None, valid=True, **kw) -> dict:
    return {**c, "valid": valid, "success": True, "strict": True,
            **({} if unsure is None else {"l1_unsure": unsure, "l1_answers": 40}), **kw}


CS = [cell(i) for i in range(5)]
WO = {(c["scenario"], c["seed"]): f"WO-{1000 + i}" for i, c in enumerate(CS)}
# WO-1000 runs away (first pass + 2 repeats), WO-1001 a little over, WO-1002 under, WO-1003 unmeasured, WO-1004 invalid
ROWS = {"new": [r(CS[0], 200), r(CS[1], 5), r(CS[2], 0), r(CS[3]), r(CS[4], 50, valid=False)],
        "old": [r(CS[0], 3), r(CS[1], 2), r(CS[2], 4), r(CS[3], 1), r(CS[4], 0)],
        "reruns": [{"new": [r(CS[0], 60)], "old": [r(CS[0], 2)]},
                   {"new": [r(CS[0], 9, cutoff=True)], "old": [r(CS[0], 1)]}]}   # a cut repeat never counts


def score_of(cells, rerun=0) -> dict:
    orders = [{"work_order": WO[(c["scenario"], c["seed"])], "new": "done", "old": "done", "win": False, "loss": False}
              for c in cells]
    sc = {"orders": orders, "wins": 0, "losses": 0, "paired": len(cells)}
    if rerun:
        sc.update(first_pass_wins=0, first_pass_losses=0, reran=0, rerun=rerun, repeats_run=0)
    return sc


class PerOrder(unittest.TestCase):
    def test_sums_match_defer_score_and_top3(self):
        do = defer_by_order(CS, ROWS, WO)
        d = defer_score(CS, ROWS, GATE)
        self.assertEqual((do["new_total"], do["old_total"]), (d["new_total"], d["old_total"]))
        self.assertEqual(do["orders"]["WO-1000"], {"new": 260, "old": 5, "pairs": 2})
        self.assertEqual(do["orders"]["WO-1001"], {"new": 5, "old": 2, "pairs": 1})
        self.assertNotIn("WO-1003", do["orders"])   # unmeasured
        self.assertNotIn("WO-1004", do["orders"])   # invalid
        self.assertEqual(do["excess"], 265 - 11)
        self.assertEqual([t["work_order"] for t in do["top"]], ["WO-1000", "WO-1001"])   # only orders over current
        self.assertEqual(do["top"][0]["share"], round(100 * 255 / 254, 1))
        self.assertIsNone(do["kinds"])   # today's stage row: l1_unsure only, no monitor / decide split

    def test_table_column_and_lines(self):
        do = defer_by_order(CS, ROWS, WO)
        for t in (table({**score_of(CS), "defer": defer_score(CS, ROWS, GATE), "defer_orders": do}, 1, 2, "lib"),
                  table_repeated({**score_of(CS, 2), "defer": defer_score(CS, ROWS, GATE), "defer_orders": do},
                                 1, 2, "lib", 2)):
            self.assertIn("| work order | new | current | not sure new / current | |", t)
            self.assertIn("| WO-1000 | done | done | 260 / 5 |  |", t)
            self.assertIn("| WO-1003 | done | done | - |  |", t)
            self.assertIn("+254 (265 vs 11); the orders that carry most of it: WO-1000 100 % (260 vs 5 over 2 runs), "
                          "WO-1001 1.2 % (5 vs 2 over 1 run)", t)
            self.assertIn("a share over 100 %", t)
            self.assertNotIn("monitor", t)
            self.assertEqual(lint(t), [], t)
            self.assertEqual(hits(t), [], t)
        # without per-order counts (no gate, or no row measured): the table as before
        plain = table(score_of(CS), 1, 2, "lib")
        self.assertIn("| work order | new | current | |", plain)
        self.assertEqual(plain, table({**score_of(CS), "defer_orders": {"orders": {}}}, 1, 2, "lib"))

    def test_top3_of_many_and_no_excess(self):
        cs = [cell(i) for i in range(5)]
        wo = {(c["scenario"], c["seed"]): f"WO-{2000 + i}" for i, c in enumerate(cs)}
        rows = {"new": [r(c, 10 + i) for i, c in enumerate(cs)], "old": [r(c, 0) for c in cs]}
        do = defer_by_order(cs, rows, wo)
        self.assertEqual([t["work_order"] for t in do["top"]], ["WO-2004", "WO-2003", "WO-2002"])
        self.assertEqual([t["share"] for t in do["top"]], [round(100 * x / 60, 1) for x in (14, 13, 12)])
        under = defer_by_order(cs, {"new": rows["old"], "old": rows["new"]}, wo)
        self.assertEqual(under["top"], [])
        self.assertIn("not over the current one in total", unsure_order_lines(under)[0])

    def test_monitor_decide_split_when_rows_carry_it(self):
        k = lambda m, d: {"l1_kinds": {"monitor": [50, m], "decide": [5, d], "accept": [1, 0], "hold": [3, 1]}}  # noqa: E731
        rows = {"new": [r(CS[0], 12, **k(10, 2)), r(CS[1], 1, **k(1, 0))],
                "old": [r(CS[0], 3, **k(3, 0)), r(CS[1], 2, **k(1, 1))]}
        do = defer_by_order(CS[:2], rows, WO)
        self.assertEqual(do["kinds"], {"new": {"monitor": 11, "decide": 2}, "old": {"monitor": 4, "decide": 1}})
        t = table({**score_of(CS[:2]), "defer_orders": do}, 1, 2, "lib")
        self.assertIn("| WO-1000 | done | done | 12 / 3 (monitor 10 / 3, decide 2 / 0) |  |", t)
        self.assertIn("not sure by question: monitor new 11, current 4; decide new 2, current 1", t)
        self.assertEqual(lint(t), [])
        # one row without the split: no split anywhere (never a partial one)
        rows["old"][1].pop("l1_kinds")
        self.assertIsNone(defer_by_order(CS[:2], rows, WO)["kinds"])
        self.assertNotIn("monitor", table({**score_of(CS[:2]), "defer_orders": defer_by_order(CS[:2], rows, WO)},
                                          1, 2, "lib"))


class Service(unittest.TestCase):
    """The service under the gate puts `defer_orders` in the score and the column in Jane's table; while repeats run,
    status.json warns when they will not finish before the night ends."""

    def setUp(self):
        self.fx = json.loads(G.FIXTURE.read_text())
        self.tmp = Path(tempfile.mkdtemp(prefix="jh-d93-"))
        self.work = self.tmp / "work"
        lib = make_library(self.work / "lib")
        (lib / "library" / "r2.py").write_text("from .r1 import *  # noqa\n")
        (lib / "library" / "test_r2.py").write_text("")
        self.base = make_library(self.tmp / "base")
        self.spool = self.tmp / "spool"
        (self.spool / "req").mkdir(parents=True, exist_ok=True)
        self.seen = []

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def svc(self, deadline=None, lane_s=0.0):
        def rig(cells, lib, base, rerun=0, deadline=None):
            if rerun:   # what Jane would read with `rehearse --status` while the repeats run
                self.seen.append(json.loads((self.spool / "status.json").read_text()))
            keys = {(c["scenario"], int(c["seed"])) for c in cells}
            pick = lambda a: [dict(x) for x in self.fx["rows"][a] if (x["scenario"], int(x["seed"])) in keys]  # noqa: E731
            return {"new": [{**x, "l1_unsure": 3, "lane_s": lane_s} for x in pick("new")],
                    "old": [{**x, "l1_unsure": int(x["seed"]) % 2, "lane_s": lane_s} for x in pick("old")]}

        s = RehearsalService(spool=self.spool, orders=self.fx["orders"], rehearse_fn=rig, baseline_pkg=self.base,
                             snap_root=self.tmp / "snaps", copy_in=lambda a, b: shutil.copytree(a, b, symlinks=True),
                             max_rehearsals=3, max_cells=84, work_inside=str(self.work), rerun_discordant=2,
                             ship_bar=2, defer_gate=night_rule(RULE_G)["defer_gate"], deadline=deadline)
        s._handle("r1", {"id": "r1", "library": f"{self.work}/lib", "orders": "all"})
        return s, json.loads((self.spool / "resp" / "r1.json").read_text())

    def test_table_in_the_answer(self):
        s, resp = self.svc()
        sc = s.last_ok().score
        self.assertEqual((sc["defer_orders"]["new_total"], sc["defer_orders"]["old_total"]),
                         (sc["defer"]["new_total"], sc["defer"]["old_total"]))
        self.assertIn("| work order | new | current | not sure new / current | |", resp["text"])
        self.assertIn("the orders that carry most of it:", resp["text"])
        self.assertEqual(lint(resp["text"]), [])
        self.assertEqual(hits(json.dumps(resp)), [])
        self.assertEqual(len(self.seen), 2)
        self.assertNotIn("warning", self.seen[0])   # no deadline: nothing to warn about
        self.assertNotIn("repeats_running", json.loads((self.spool / "status.json").read_text()))

    def test_status_warns_when_repeats_cannot_finish(self):
        self.svc(deadline=time.time() + 1200, lane_s=3000.0)   # the slowest discordant order took 50 min the first time
        st = self.seen[0]
        self.assertEqual(st["repeats_running"]["estimate_s"], 3000.0)
        self.assertIn("rehearsal 1's repeats (7 orders, twice more on each library) need about 50 min", st["warning"])
        self.assertIn("they will not finish in time", st["warning"])
        self.assertEqual(lint(st["warning"]), [])
        self.assertEqual(hits(st["warning"]), [])
        end = json.loads((self.spool / "status.json").read_text())   # the repeats are over: no warning left
        self.assertNotIn("warning", end)
        self.assertNotIn("repeats_running", end)

    def test_status_quiet_when_repeats_fit(self):
        self.svc(deadline=time.time() + 3600, lane_s=60.0)
        self.assertIn("repeats_running", self.seen[0])
        self.assertNotIn("warning", self.seen[0])


class StatusParts(unittest.TestCase):
    def test_estimate_and_status(self):
        cs = [cell(i) for i in range(10)]
        first = {"new": [r(c, 0, lane_s=100.0) for c in cs], "old": [r(c, 0, wall_s=90.0) for c in cs]}
        self.assertEqual(repeat_estimate(cs, first, cs[:2], 2, 1000.0), 400.0)    # pace: 1000 s x 2 x 2 / 10
        first["new"][1]["lane_s"] = 900.0
        self.assertEqual(repeat_estimate(cs, first, cs[:2], 2, 1000.0), 900.0)    # the slowest order's own run
        self.assertEqual(repeat_estimate(cs, first, cs[2:3], 2, 10.0), 100.0)
        reh = Rehearsal(2, "x", None, None, [], [], repeats={"orders": 2, "repeats": 2, "t0": 1000.0, "est_s": 900.0})
        st = repeat_status([reh], 1600.0, 1100.0)
        self.assertEqual(st["repeats_running"]["ends_by_estimate"], 1900.0)
        self.assertIn("need about 15 min", st["warning"])
        self.assertIn("the night ends 10 min after they started", st["warning"])
        self.assertIn("does not count", st["warning"])
        self.assertIn("count as not run", repeat_status([reh], 1600.0, 1100.0, hard=False)["warning"])
        self.assertNotIn("warning", repeat_status([reh], 2000.0, 1100.0))
        self.assertNotIn("warning", repeat_status([reh], None, 1100.0))
        self.assertEqual(repeat_status([Rehearsal(1, "y", None, None, [], [])], 1600.0, 1100.0), {})

    def test_client_prints_the_warning(self):
        tmp = Path(tempfile.mkdtemp(prefix="jh-d93c-"))
        try:
            (tmp / "rehearse").write_text(CLIENT)
            now = time.time()
            st = {"rehearsals_used": 1, "rehearsals_left": 2,
                  "repeats_running": {"rehearsal": 1, "orders": 3, "repeats": 2, "started": now, "estimate_s": 1800,
                                      "ends_by_estimate": now + 1800, "night_ends": now + 600},
                  "warning": "rehearsal 1's repeats will not finish in time"}
            (tmp / "status.json").write_text(json.dumps(st))
            out = subprocess.run([sys.executable, str(tmp / "rehearse"), "--status"], capture_output=True, text=True,
                                 timeout=30, env={**os.environ, "REHEARSE_SPOOL": str(tmp)}).stdout
            self.assertEqual(json.loads(out.splitlines()[0]), st)   # the JSON line as before
            self.assertIn("repeats running (3 orders), about 30 min left at the pace so far; the night ends in 10 min", out)
            self.assertIn("warning: rehearsal 1's repeats will not finish in time", out)
            (tmp / "status.json").write_text('{"rehearsals_left": 3}')
            out = subprocess.run([sys.executable, str(tmp / "rehearse"), "--status"], capture_output=True, text=True,
                                 timeout=30, env={**os.environ, "REHEARSE_SPOOL": str(tmp)}).stdout
            self.assertEqual(out, '{"rehearsals_left": 3}\n')
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class Readme(unittest.TestCase):
    def test_handing_on_lines(self):
        recipe = {"night_max_min": 120, "max_rehearsals": 3, "max_cells": 84,
                  "ship": {"wins_minus_losses_min": 0, "full_set_frac": 1.0}}
        for n in (3, 7):
            rule = night_rule(json.loads((REPO / "pack" / "exams" / f"lineage-{n}.json").read_text())["night"])
            t = readme(1, 84, recipe, "06:00", 120, rule)
            if (rule.get("library") or {}).get("lang") == "rust":
                t = JL.readme(t, 1, JL.check_key({"lang": "rust"}))
            flat = " ".join(t.split())
            self.assertIn("The count is a sum per shift", flat)
            self.assertIn("one order stuck in a recovery loop", flat)
            self.assertIn("can carry the whole mean", flat)
            self.assertIn("new recovery steps ask the monitor again", flat)
            self.assertIn("check a suspect order with `rehearse --orders WO-1234` before a full rehearsal", flat)
            clean = t.replace("learning.novel.judges", "")
            self.assertEqual(lint(clean), [], n)
            self.assertEqual(hits(clean), [], n)
        no_gate = readme(1, 84, recipe, "06:00", 120, night_rule({"rerun_discordant": 2, "ship_floor": 2}))
        self.assertNotIn("sum per shift", no_gate)


class LabCheck(unittest.TestCase):
    """lab-check's replay step: the runtime's replay (unchanged) through the wrapper, plus per-order counts."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jh-d93l-"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_wrapper(self, lib_src: str) -> tuple[int, dict, str]:
        rt = self.tmp / "rt"
        rt.mkdir()
        shutil.copyfile(REPO / "night" / "jlreplay.py", rt / "replay.py")
        write(self.tmp / "lib" / "library" / "__init__.py", "")
        write(self.tmp / "lib" / "library" / "r1.py", lib_src)
        logs = replay_logs(self.tmp / "logs", {"WO-1001": "P4a", "WO-1002": "P4a"})
        rows = [json.loads(x) for x in (logs / "calls.jsonl").read_text().splitlines()]
        for x in rows:   # today: WO-1001's monitor question went to Jev
            x["src"] = "l2" if (x["work_order"], x["kind"]) == ("WO-1001", "monitor") else "l1"
        write(logs / "calls.jsonl", "".join(json.dumps(x) + "\n" for x in rows))
        code = JL.LAB_UNSURE_PY.replace("@S_RUST@", str(rt))
        p = subprocess.run([sys.executable, "-", str(self.tmp / "lib"), str(logs), str(self.tmp / "replay.json"), "50",
                            str(self.tmp / "unsure.txt")], input=code, capture_output=True, text=True, timeout=120)
        txt = (self.tmp / "unsure.txt").read_text() if (self.tmp / "unsure.txt").exists() else ""
        return p.returncode, json.loads((self.tmp / "replay.json").read_text()), txt

    def test_counts_per_order(self):
        # monitor answers None (unsure), decide confident on P4a: new 1 per order (the monitor), current 1 on WO-1001
        rc, rep, txt = self.run_wrapper(GENERIC_LIKE)
        self.assertEqual(rc, 0, rep.get("summary"))
        self.assertTrue(rep["ok"])
        self.assertIn("monitor + decide, 4 replayed", txt)
        self.assertIn("total new 2, current 1", txt)
        self.assertIn("  WO-1002  new 1  current 0  (of 2)", txt)
        self.assertIn("  WO-1001  new 1  current 1  (of 2)", txt)
        self.assertEqual(lint(txt), [])
        self.assertEqual(hits(txt), [])

    def test_same_verdict_as_the_plain_replay(self):
        rc, rep, _ = self.run_wrapper(GENERIC_LIKE.replace('"confident": True}\n\n    def default_decide',
                                                           '"confident": 3}\n\n    def default_decide'))
        self.assertEqual(rc, 1)
        self.assertIn("confident is not true/false", rep["summary"])

    def test_script_carries_it(self):
        s = JL.lab_check_script(JL.check_key({"lang": "rust"}))
        self.assertIn("import replay as R", s)
        self.assertIn("cat /tmp/lab-check.unsure.txt", s)
        self.assertFalse(hits(s))
        p = subprocess.run(["bash", "-n"], input=s, text=True, capture_output=True, timeout=30)
        self.assertEqual(p.returncode, 0, p.stderr)


if __name__ == "__main__":
    unittest.main()
