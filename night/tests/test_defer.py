"""The night's defer gate (D43, exam night.defer_gate): the deciding rehearsal's new library may hand on (would-defer,
stage row l1_unsure) at most old x ratio + slack answers per shift, over every shift pair the rehearsal ran (first pass
+ repeats). Without the key nothing changes (lineage 2's goldens: test_rule.Lineage2Unchanged). Fake rigs only."""
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from night.run import defer_gate, night_rule, readme, ship_check
from night.spool import RehearsalService, defer_lines, defer_score, table, table_repeated
from night.tests import l2_golden as G
from veil.core import lint
from veil.logs import hits
from veil.tests.fixtures import make_library

GATE = {"ratio": 1.25, "slack": 0.5}
RULE = {"rerun_discordant": 2, "ship_floor": 2, "hard_cap": True}
RULE_G = {**RULE, "defer_gate": GATE}


def cell(i: int) -> dict:
    return {"scenario": f"P4a/c{i}/reg", "seed": 940100 + i, "rep": 0}


def r(c: dict, unsure=None, valid=True, **kw) -> dict:
    return {**c, "valid": valid, "success": True, "strict": True,
            **({} if unsure is None else {"l1_unsure": unsure, "l1_answers": 40}), **kw}


class Score(unittest.TestCase):
    def test_pairs_over_first_pass_and_repeats(self):
        cs = [cell(i) for i in range(4)]
        first = {"new": [r(cs[0], 4), r(cs[1], 2), r(cs[2], 9, valid=False), r(cs[3], 1)],
                 "old": [r(cs[0], 0), r(cs[1], 1), r(cs[2], 0), r(cs[3])]}          # c2 invalid, c3 unmeasured
        reruns = [{"new": [r(cs[0], 6)], "old": [r(cs[0], 0)]},
                  {"new": [r(cs[0], 2, cutoff=True)], "old": [r(cs[0], 0)]}]           # a cut repeat never counts
        d = defer_score(cs, {**first, "reruns": reruns}, GATE)
        self.assertEqual((d["pairs"], d["new_total"], d["old_total"], d["unmeasured"]), (3, 12, 1, 1))
        self.assertEqual((d["new"], d["old"], d["bound"], d["ok"]), (4.0, 0.333, 0.917, False))
        ok = defer_score(cs[:2], {"new": [r(cs[0], 1), r(cs[1], 0)], "old": [r(cs[0], 0), r(cs[1], 1)]}, GATE)
        self.assertEqual((ok["new"], ok["old"], ok["bound"], ok["ok"]), (0.5, 0.5, 1.125, True))
        # equal to the bound passes; nothing measured never passes; a list of rows with "arm" works too
        eq = defer_score(cs[:1], [{**r(cs[0], 3), "arm": "new"}, {**r(cs[0], 2), "arm": "old"}], {"ratio": 1, "slack": 1})
        self.assertTrue(eq["ok"])
        none = defer_score(cs, {"new": [r(c) for c in cs], "old": [r(c) for c in cs]}, GATE)
        self.assertEqual((none["pairs"], none["new"], none["ok"], none["unmeasured"]), (0, None, False, 4))

    def test_rule_validation(self):
        self.assertEqual(night_rule(RULE_G), {**RULE, "defer_gate": {"ratio": 1.25, "slack": 0.5}})
        self.assertEqual(night_rule(RULE), RULE)            # lineage 3 without the key: unchanged
        self.assertIsNone(defer_gate(night_rule(RULE)))
        self.assertIsNone(defer_gate(None))
        for bad in ({"ratio": 0.5, "slack": 0.5}, {"ratio": 1.25}, {"ratio": 1.25, "slack": -1}, {"ratio": "x", "slack": 1},
                    {"ratio": 1.25, "slack": 0.5, "extra": 1}, [1.25, 0.5]):
            with self.assertRaises(ValueError):
                night_rule({**RULE, "defer_gate": bad})


class Rehearsal(unittest.TestCase):
    """The recorded lineage-2 rehearsal (84 orders, first pass 5 W / 2 L) under the lineage-3 rule plus the gate; every
    row gets a would-defer count: the new library hands on `k_new` per shift, the current one 1 (odd seeds) or 0."""

    def setUp(self):
        self.fx = json.loads(G.FIXTURE.read_text())
        self.tmp = Path(tempfile.mkdtemp(prefix="jh-defer-"))
        self.work = self.tmp / "work"
        lib = make_library(self.work / "lib")
        (lib / "library" / "r2.py").write_text("from .r1 import *  # noqa\n")
        (lib / "library" / "test_r2.py").write_text("")
        self.base = make_library(self.tmp / "base")
        self.events = []

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def rehearse(self, k_new: int, rule=RULE_G, rerun=2):
        def rig(cells, lib, base, rerun=0, deadline=None):
            keys = {(c["scenario"], int(c["seed"])) for c in cells}
            pick = lambda a: [dict(x) for x in self.fx["rows"][a] if (x["scenario"], int(x["seed"])) in keys]  # noqa: E731
            new = [{**x, "l1_unsure": k_new} for x in pick("new")]
            old = [{**x, "l1_unsure": int(x["seed"]) % 2} for x in pick("old")]
            return {"new": new, "old": old}

        spool = self.tmp / "spool"
        (spool / "req").mkdir(parents=True, exist_ok=True)
        svc = RehearsalService(spool=spool, orders=self.fx["orders"], rehearse_fn=rig, baseline_pkg=self.base,
                               snap_root=self.tmp / "snaps", copy_in=lambda s, d: shutil.copytree(s, d, symlinks=True),
                               max_rehearsals=3, max_cells=84, work_inside=str(self.work), on_event=self.events.append,
                               rerun_discordant=rerun, ship_bar=2, defer_gate=defer_gate(night_rule(rule)))
        svc._handle("r1", {"id": "r1", "library": f"{self.work}/lib", "orders": "all"})
        return svc, json.loads((spool / "resp" / "r1.json").read_text())

    def test_gate_refuses_a_library_that_hands_on_more(self):
        svc, resp = self.rehearse(3)
        d = svc.last_ok().score["defer"]
        valid_first = sum(1 for a, b in zip(self.fx["rows"]["new"], self.fx["rows"]["old"]) if a["valid"] and b["valid"])
        self.assertEqual(d["pairs"], valid_first + 2 * 7)             # first pass + 2 repeats of the 7 discordant orders
        self.assertEqual(d["new"], 3.0)
        self.assertFalse(d["ok"])
        recipe = {"max_cells": 84, "ship": {"wins_minus_losses_min": 0, "full_set_frac": 1.0}}
        ok, why, _ = ship_check(svc.last_ok(), 84, recipe, 1, night_rule(RULE_G))
        self.assertFalse(ok)
        self.assertRegex(why, r"^defer gate: new 3\.00/shift > old 0\.\d\d x 1\.25 \+ 0\.5 = \d\.\d\d \(\d+ paired shifts\)$")
        # what Jane reads: both libraries' rates, the bound, the verdict; veil-clean (text and the whole answer)
        text = resp["text"]
        self.assertIn(f"per order: new 3.00, current {d['old']:.2f}, over the {d['pairs']} runs both libraries finished",
                      text)
        self.assertIn(f"lab ops ships only if new is at most current x 1.25 + 0.5 = {d['bound']:.2f}: over the bound", text)
        self.assertEqual(resp["not_sure_per_order"]["new"], 3.0)
        self.assertEqual(lint(text), [])
        self.assertEqual(hits(json.dumps(resp)), [])
        fin = [e for e in self.events if e["what"] == "rehearsal-finished"][-1]
        self.assertEqual(fin["defer"], {k: d[k] for k in ("pairs", "new", "old", "bound", "ok")})
        self.assertNotIn("not_sure_per_order", fin)

    def test_gate_passes_r1_like_noise(self):
        svc, resp = self.rehearse(0)
        d = svc.last_ok().score["defer"]
        self.assertTrue(d["ok"])
        recipe = {"max_cells": 84, "ship": {"wins_minus_losses_min": 0, "full_set_frac": 1.0}}
        self.assertEqual(ship_check(svc.last_ok(), 84, recipe, 1, night_rule(RULE_G))[:2], (True, "ok"))
        self.assertIn("within the bound", resp["text"])

    def test_without_the_key_nothing_changes(self):
        """Lineage 3 without defer_gate: no `defer` in the score, the table and the ship decision as before."""
        a, ra = self.rehearse(3, rule=RULE)
        self.assertNotIn("defer", a.last_ok().score)
        self.assertNotIn("not sure", ra["text"])
        self.assertNotIn("not_sure_per_order", ra)
        recipe = {"max_cells": 84, "ship": {"wins_minus_losses_min": 0, "full_set_frac": 1.0}}
        self.assertEqual(ship_check(a.last_ok(), 84, recipe, 1, night_rule(RULE))[:2], (True, "ok"))
        # a score without `defer` under the gate is "not measured", never a pass
        self.assertEqual(ship_check(a.last_ok(), 84, recipe, 1, night_rule(RULE_G))[:2],
                         (False, "defer gate: not measured on any shift both libraries ran"))

    def test_single_pass_table(self):
        svc, resp = self.rehearse(3, rerun=0)
        self.assertIn("not sure (questions the fast layer would hand on to Jev on a normal shift), per order", resp["text"])
        self.assertEqual(lint(resp["text"]), [])


class Words(unittest.TestCase):
    def test_readme_and_table_lines_veil_clean(self):
        for rule in (RULE_G, {**RULE_G, "defer_gate": {"ratio": 2, "slack": 1}}):
            t = readme(1, 84, {}, "06:00", 120, night_rule(rule))
            self.assertEqual(lint(t.replace("learning.novel.judges", "")), [], t)
            self.assertIn("Handing on: when your fast layer is not sure of a question", t)
            g = night_rule(rule)["defer_gate"]
            self.assertIn(f"{g['ratio']:g} times as often as r1 plus {g['slack']:g} per order", t)
        self.assertNotIn("Handing on", readme(1, 84, {}, "06:00", 120, night_rule(RULE)))
        for d in ({"pairs": 0}, {"pairs": 30, "new": 4.2, "old": 0.3, "bound": 0.875, "ratio": 1.25, "slack": 0.5, "ok": False},
                  {"pairs": 30, "new": 0.2, "old": 0.3, "bound": 2.5, "ratio": 5.0, "slack": 1.0, "ok": True}):
            for line in defer_lines(d):
                self.assertEqual(lint(line), [], line)
                self.assertEqual(hits(line), [], line)
        sc = {"orders": [], "wins": 0, "losses": 0, "paired": 0, "first_pass_wins": 0, "first_pass_losses": 0, "reran": 0,
              "rerun": 2, "repeats_run": 0}
        self.assertEqual(table_repeated(sc, 1, 2, "lib", 2), table_repeated({**sc}, 1, 2, "lib", 2))
        self.assertNotIn("not sure", table(sc, 1, 2, "lib") + table_repeated(sc, 1, 2, "lib", 2))


class FakeNight(unittest.TestCase):
    """A whole fake night under the lineage-3 rule + the gate: same wins, the library that hands on more stays home."""

    def night(self, k_new: int) -> dict:
        def rig(cells, library_pkg_dir, baseline_pkg_dir, rerun=0, deadline=None):
            new = [{**c, "valid": True, "success": True, "strict": True, "usd": 0.07, "l1_unsure": k_new} for c in cells]
            old = [{**c, "valid": True, "success": False, "strict": True, "usd": 0.07, "l1_unsure": 1} for c in cells]
            return {"new": new, "old": old}

        return G.fake_night("ship", rehearse_fn=rig, rule={"rerun_discordant": 2, "ship_floor": 2, "defer_gate": GATE})

    def test_ship_and_refuse(self):
        hi, lo = self.night(5), self.night(1)
        self.assertFalse(hi["res"]["shipped"])
        self.assertEqual(hi["res"]["ship_reason"], "defer gate: new 5.00/shift > old 1.00 x 1.25 + 0.5 = 1.75 (12 paired shifts)")
        self.assertTrue(lo["res"]["shipped"], lo["res"]["ship_reason"])
        for got, k in ((hi, 5), (lo, 1)):
            res = got["res"]
            self.assertEqual(res["rule"]["defer_gate"], GATE)
            self.assertEqual((res["rehearsal"]["defer"]["new"], res["rehearsal"]["defer"]["old"]), (k, 1.0))
            self.assertEqual(res["rehearsals"][0]["defer"]["pairs"], 12)    # 4 orders x (first pass + 2 repeats)
            fin = got["events"][-1]
            self.assertEqual((fin["event"], fin["rehearsal_defer_new"], fin["rehearsal_defer_old"],
                              fin["rehearsal_defer_bound"], fin["rehearsal_defer_pairs"]), ("dream-finished", k, 1.0, 1.75, 12))
            self.assertIn("Handing on:", got["readme"])
            self.assertIn("Handing on:", got["system_prompt"])
            self.assertIn("not sure (questions the fast layer would hand on to Jev", got["report"])
            for t in (got["readme"], got["report"]):   # the system prompt: run_night's own check (harness allow-list)
                self.assertEqual(hits(t.replace("learning.novel.judges", "")), [])


if __name__ == "__main__":
    unittest.main()
