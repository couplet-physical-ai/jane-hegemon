"""L13 chain judge carry (lot L0, jh-l13-suite-kit): a chain referee's stage block travels result -> lane row ->
RunScore metrics (stage_credit, chain_success, run_score, ...) -> the per-family report (P = credit) and the chains
summary; the exam key `chain_run_score: "half"` makes the RunScore score the run score; a failed start check makes the
row invalid; rows without a stage block (every task up to lineage 12, family 9 included) are exactly as before."""
from __future__ import annotations

import unittest
from unittest import mock

from stage import families as FAM
from stage import lanes as L
from stage import refarm as RF
from stage import round as R
from stage.tests.test_families import era2_exam, spec
from stage.tests.test_lanes import spec as lane_spec
from tasks.kit import chainjudge as C
from tasks.kit.tests import test_chainjudge as TC


def judged(**kw) -> dict:
    kit = kw.pop("kit", None)
    hs = kw.pop("hs", TC.hands())
    return TC.run(TC.task(), TC.job(**kw), hs, kit=kit)


def res(gt: dict) -> dict:
    return {"valid": True, "success": gt["success"], "gt": gt, "hook_results": {}}


def lane_row(gt: dict) -> dict:
    row = {"scenario": "T991/nominal/reg", "rep": 0, "valid": True, "success": gt["success"], "strict": gt["success"]}
    row["subgoals"] = L.subgoals_row(res(gt))
    return row


class Carry(unittest.TestCase):
    def test_family9_row_unchanged(self):
        sg = {"of": 4, "in_order": 3, "reached": 3, "frac": 0.75, "times": {}, "goals": {}}
        self.assertEqual(L.subgoals_row(res({"success": False, "checks": [], "subgoals": sg})),
                         {"of": 4, "in_order": 3, "reached": 3, "frac": 0.75})
        self.assertEqual(R.stage_metrics({"of": 4, "frac": 0.75}), {})
        self.assertIsNone(L.stage_start_invalid(res({"success": False, "subgoals": sg})))

    def test_row_carries_the_goal_vector(self):
        gt = judged(door_early=12.0)
        st = L.subgoals_row(res(gt))["stages"]
        self.assertEqual(st["goal_reached"], [1, 1, 1, 0, 1, 1, 1, 1])
        self.assertEqual(st["goal_stage"], list(range(8)))
        self.assertEqual(len(st["weights"]), 8)
        self.assertEqual(st["hot_contacts"], 0)
        self.assertEqual(set(st) - {"hot_contacts"}, set(L.STAGE_ROW_KEYS))

    def test_metrics_and_score(self):
        gt = judged(door_early=12.0)
        rows = [lane_row(gt)]
        rs = R.to_runscores(rows, [], "t")
        m = rs[0]["metrics"]
        self.assertEqual(m["stage_credit"], 0.85)
        self.assertEqual(m["chain_success"], 0.0)
        self.assertEqual(m["run_score"], 0.425)
        self.assertEqual(m["stage_first_failed"], 4)
        self.assertEqual(m["stage_style"], "XXXXXHHR")
        self.assertEqual(rs[0]["score"], 0.0)                  # without the exam key: the 0/1 success, as before
        with mock.patch.object(R, "EXAM", {**R.EXAM, "chain_run_score": "half"}):
            self.assertEqual(R.to_runscores(rows, [], "t")[0]["score"], 0.425)
        with mock.patch.object(R, "EXAM", {**R.EXAM, "chain_run_score": "mean"}):
            with self.assertRaises(ValueError):
                R.to_runscores(rows, [], "t")
        self.assertEqual(RF.runscores(rows)[0]["score"], 0.0)
        self.assertEqual(RF.runscores(rows, {"chain_run_score": "half"})[0]["score"], 0.425)

    def test_start_cell(self):
        kit = {"tid": "T999", "seed": 960000, "condition": "start:K5"}
        good = judged(kit=kit, start_k5=True, t_end=20.0, hs=TC.hands(t_end=20.0))
        m = R.stage_metrics(L.subgoals_row(res(good)))
        self.assertEqual(m["stage_start"], 5)
        self.assertNotIn("chain_success", m)                   # a segment says nothing about the whole chain
        bad = judged(kit=kit, start_k5=True, door_at_start=1.5, t_end=20.0, hs=TC.hands(t_end=20.0))
        self.assertTrue(L.stage_start_invalid(res(bad)).startswith(C.START_INVALID))
        row = L.build_row(lane_spec("nominal", 1), res(bad), {})
        self.assertFalse(row["valid"])
        self.assertTrue(row["invalid_reason"].startswith(C.START_INVALID))
        self.assertEqual(L.STAGE_START_INVALID, C.START_INVALID)

    def test_family_P_is_credit_and_chains_summary(self):
        e = era2_exam(families=[0, 1, 3, 9])
        e["first_time"]["tasks"]["T991"] = spec(9)
        e["first_time"]["dev"].append("T991")
        full = R.to_runscores([lane_row(judged()), {**lane_row(judged(door_early=12.0)), "rep": 1}], [], "t")
        rows = [{**r, "part": "first_time"} for r in full]
        rows.append({"scenarioId": "T501/nominal/reg", "rep": 0, "score": 1.0, "valid": True, "part": "known",
                     "metrics": {}})
        fam = FAM.per_family(rows, e)
        self.assertEqual(fam["9"]["P"], 0.925)                 # mean credit (1.0, 0.85), not subgoal_frac
        self.assertEqual(fam["9"]["CS"], 0.5)
        s = FAM.summary(rows, e)
        self.assertEqual(s["chains"]["stage_credit"], 0.925)
        self.assertEqual(s["chains"]["run_score"], 0.7125)
        self.assertEqual(s["chains"]["full_cells"], 2)
        self.assertIn("chains: stage credit 0.925", FAM.line(s, ""))

    def test_no_chain_rows_no_chain_keys(self):
        e = era2_exam(families=[0, 1, 3, 9])
        rows = [{"scenarioId": "T501/nominal/reg", "rep": 0, "score": 1.0, "valid": True, "part": "known", "metrics": {}}]
        s = FAM.summary(rows, e)
        self.assertNotIn("chains", s)
        self.assertNotIn("chains:", FAM.line(s, ""))


if __name__ == "__main__":
    unittest.main()
