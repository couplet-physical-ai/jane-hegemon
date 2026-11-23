"""D99 family 9: a multi-goal task's partial credit travels result -> lane row -> RunScore metrics -> the per-family
report as `P` (sub-goals reached in order), beside an unchanged all-or-nothing score; rows without it are unchanged."""
from __future__ import annotations

import unittest

from stage import families as FAM
from stage import lanes as L
from stage import round as R

from stage.tests.test_families import era2_exam, spec


def res(success: bool, sg: dict | None) -> dict:
    gt = {"success": success, "checks": []}
    if sg is not None:
        gt["subgoals"] = sg
    return {"valid": True, "success": success, "gt": gt, "hook_results": {}}


class PartialCredit(unittest.TestCase):
    def test_subgoals_row(self):
        self.assertIsNone(L.subgoals_row(res(True, None)))
        self.assertIsNone(L.subgoals_row({"gt": {"error": "x"}}))
        sg = {"of": 4, "in_order": 3, "reached": 3, "frac": 0.75, "times": {"a": 1.0}, "goals": {}}
        self.assertEqual(L.subgoals_row(res(False, sg)), {"of": 4, "in_order": 3, "reached": 3, "frac": 0.75})

    def test_runscore_metric_only_with_subgoals(self):
        off = [{"scenario": "T991/nominal/reg", "rep": 0, "valid": True, "success": False, "strict": False,
                "subgoals": {"of": 4, "in_order": 3, "reached": 3, "frac": 0.75}},
               {"scenario": "T501/nominal/reg", "rep": 0, "valid": True, "success": True, "strict": True}]
        rs = R.to_runscores(off, [], "t")
        self.assertEqual(rs[0]["score"], 0.0)                 # success stays all-or-nothing
        self.assertEqual(rs[0]["metrics"]["subgoal_frac"], 0.75)
        self.assertNotIn("subgoal_frac", rs[1]["metrics"])

    def test_family_P(self):
        e = era2_exam(families=[0, 1, 3, 9])
        e["first_time"]["tasks"]["T991"] = spec(9)
        e["first_time"]["dev"].append("T991")
        rows = [{"scenarioId": "T991/nominal/reg", "rep": 0, "score": 0.0, "valid": True, "part": "first_time",
                 "metrics": {"subgoal_frac": 0.75}},
                {"scenarioId": "T991/nominal/reg", "rep": 1, "score": 1.0, "valid": True, "part": "first_time",
                 "metrics": {"subgoal_frac": 1.0}},
                {"scenarioId": "T501/nominal/reg", "rep": 0, "score": 1.0, "valid": True, "part": "known", "metrics": {}}]
        fam = FAM.per_family(rows, e)
        self.assertEqual(fam["9"]["F"], 0.5)
        self.assertEqual(fam["9"]["P"], 0.875)
        self.assertNotIn("P", fam["0"])                        # no multi-goal rows: the entry is unchanged
        line = FAM.line(FAM.summary(rows, e), "")
        self.assertIn("sub-goals 0.875", line)


if __name__ == "__main__":
    unittest.main()
