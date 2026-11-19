"""D72: the 3-task first-time fallback in stage/firsttime.py (the exam key `first_time.draw.fallback`, the split sizes
with carried sealed tasks held out first, the honest plan) and its paragraph in the rule (stage/ftrule.py).
Synthetic tasks only; no network.

    timeout 120 python3 -m unittest stage.tests.test_ft_fallback
"""
from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path

from stage import firsttime as FT
from stage import ftrule
from stage.tests import ftfakes

REPO = Path(__file__).resolve().parents[2]
L3 = json.loads((REPO / "pack" / "exams" / "lineage-3.json").read_text())
FB = {"min_tasks": 3, "min_dev": 1, "sealed_carried": "heldout"}
DRAW = {"heldout_frac": 0.4, "min_heldout": 2, "min_tasks": 4, "fallback": FB}


class SplitSizes(unittest.TestCase):
    def test_without_the_key_nothing_changes(self):
        for n in (0, 1, 2, 3):
            with self.assertRaises(FT.FirstTimeError):
                FT.split_sizes(n)
            with self.assertRaises(FT.FirstTimeError):
                FT.split_sizes(n, {"heldout_frac": 0.4, "min_heldout": 2, "min_tasks": 4})
        self.assertEqual([FT.split_sizes(n) for n in (4, 5, 6, 10)], [(2, 2), (2, 3), (2, 4), (4, 6)])
        self.assertIsNone(FT.fallback(None, 3))
        self.assertIsNone(FT.fallback({}, 3))

    def test_three_tasks_with_the_key(self):
        self.assertEqual(FT.split_sizes(3, DRAW), (2, 1))
        self.assertEqual(FT.split_sizes(3, DRAW, sealed=2), (2, 1))   # 2 carried sealed + 1 fresh
        self.assertEqual(FT.split_sizes(3, DRAW, sealed=1), (2, 1))   # 1 sealed + 2 fresh: one more drawn
        with self.assertRaises(FT.FirstTimeError):                    # 3 sealed: dev would need an unsealed one
            FT.split_sizes(3, DRAW, sealed=3)
        for n in (0, 1, 2):                                           # <= 2: no block (D52)
            with self.assertRaises(FT.FirstTimeError):
                FT.split_sizes(n, DRAW)
            self.assertIsNone(FT.fallback(DRAW, n))

    def test_four_or_more_unchanged_with_the_key(self):
        self.assertEqual([FT.split_sizes(n, DRAW) for n in (4, 5, 6, 10)], [(2, 2), (2, 3), (2, 4), (4, 6)])
        for n in (4, 5, 10):
            self.assertIsNone(FT.fallback(DRAW, n))

    def test_bad_keys_refused(self):
        for bad in ({"min_tasks": 4}, {"min_tasks": 2}, {"min_dev": 0}, {"sealed_carried": "dev"}, {"oops": 1}, "yes"):
            with self.assertRaises(FT.FirstTimeError, msg=bad):
                FT.check_fallback({**DRAW, "fallback": bad})


class Plan(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="ft-fallback-"))
        self.tasks = ftfakes.make_tasks(self.tmp / "tasks", 3)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def exam(self, draw=DRAW):
        e = json.loads(json.dumps(L3))
        e["first_time"] = {**ftfakes.ft_block({"T903": self.tasks["T903"]}), "draw": draw}
        return e

    def test_plan_is_honest_and_marked(self):
        sealed = {t: self.tasks[t] for t in ("T901", "T902")}      # specs read inside the Vault, never in the exam
        p = FT.plan_power(self.exam(), ["T903"], ["T901", "T902"], sealed)
        self.assertEqual(p["fallback"], "3-task (D72)")
        self.assertEqual(p["note"], "F dev rests on 1 task; generalization claims need held-out")
        self.assertEqual((p["k_f"], p["k_f_heldout"]), (4, 8))
        self.assertEqual(p["R"], 10)                                 # 4 x 11 = 44 <= 0.4 x 224: R at its ceiling
        self.assertAlmostEqual(p["se_f"], round(0.215 / 40 ** 0.5, 4))
        self.assertAlmostEqual(p["tol_f"], round(2.56 * 0.215 / 40 ** 0.5, 4))
        self.assertAlmostEqual(p["mde80_f"], round((1.2816 + 0.8416) * 0.215 / 40 ** 0.5, 4))
        self.assertAlmostEqual(p["se_f_heldout"], round(0.215 / 80 ** 0.5, 4))
        self.assertLessEqual(p["cost_frac"], 0.4)
        # the same split without the key (a 4-task batch shape) carries no mark
        q = FT.plan_power(self.exam(draw={}), ["T903", "T902"], ["T901"], sealed)
        self.assertNotIn("fallback", q)

    def test_rule_paragraph(self):
        e = self.exam()
        p = FT.plan_power(e, ["T903"], ["T901", "T902"], {t: self.tasks[t] for t in ("T901", "T902")})
        e["first_time"].update(dev=["T903"], reps=p["R"], heldout_reps=p["R"], plan=p, heldout_tokens_file="",
                               tasks={"T903": self.tasks["T903"]}, sealed_carry={"lineage": 3, "tasks": 2},
                               split_draw={"n": 3, "heldout": 2, "dev": 1, "seed_sha256": "ab" * 32, "vault": "x/y",
                                           "sealed_carried": 2, "sealed_from_lineage": "3", "fallback": p["fallback"]})
        tpl = (REPO / "pack" / "ADOPTION-RULE.lineage-3.md").read_text()
        filled = ftrule.fill(tpl, e)
        self.assertNotIn("{{FT_", filled)
        self.assertIn("**The 3-task (D72) fallback**", filled)
        self.assertIn("carried sealed from lineage 3", filled)
        self.assertIn(f"tol_F {p['tol_f']}", filled)
        self.assertIn("F dev rests on 1 task; generalization claims need held-out", filled)
        for t in ("T901", "T902"):
            self.assertNotIn(t, filled)
        sec = filled[filled.index("## First-time tasks"):]
        self.assertLess(sec.index("8. **Graduation**"), sec.index("9. **The 3-task"))
        # a normal draw: the rule reads exactly as before D72
        e2 = json.loads(json.dumps(e))
        e2["first_time"]["plan"].pop("fallback")
        self.assertNotIn("D72", ftrule.fill(tpl, e2))


if __name__ == "__main__":
    unittest.main()
