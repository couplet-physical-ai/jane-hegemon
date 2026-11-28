"""L12 boundary, exam key `invalid_task_gate` (overseer ruling Nov 28; pack/invalidgate.ts reads it): every RunScore
carries its cell's INVALID episode count, keyed on each episode's own invalid flag and reason (never a task id); a cell
that never ran (a cut-off) is no episode. Without the key the RunScores are exactly as before."""
from __future__ import annotations

import unittest
from unittest import mock

from stage import round as R


def _row(scen: str, rep: int, valid: bool = True, success: bool = True, **kw) -> dict:
    return {"scenario": scen, "rep": rep, "valid": valid, "success": success and valid, "strict": False, "usd": 0.0,
            "l1_ms_p95": 10.0, "llm_calls": 0, **kw}


GATE = {"invalid_task_gate": {"max_frac": 0.05}}


class Key(unittest.TestCase):
    def test_parse(self):
        self.assertIsNone(R.invalid_gate({}))
        self.assertEqual(R.invalid_gate(GATE), 0.05)
        for bad in (True, {}, {"max_frac": "0.05"}, {"max_frac": 0}, {"max_frac": 1.0}, {"max_frac": True}):
            with self.assertRaises(ValueError):
                R.invalid_gate({"invalid_task_gate": bad})


class Counts(unittest.TestCase):
    def test_episode_counts(self):
        rows = [_row("T781/x/reg", 0, False, invalid_reason="apparatus: cap over-turn: 63.0 deg past its seat > 50"),
                _row("T781/x/reg", 0, True), None,
                _row("T781/x/reg", 0, False, cutoff=True, invalid_reason="night cutoff")]
        self.assertEqual(R.episode_counts(rows), {"episodes": 2, "episodes_invalid": 1,
                                                  "invalid_reason": "apparatus: cap over-turn: 63.0 deg past its seat > 50"})
        self.assertEqual(R.episode_counts([_row("a/x/reg", 0)]), {"episodes": 1, "episodes_invalid": 0})
        self.assertEqual(R.episode_counts([_row("c/x/reg", 0, cap_turn_past_seat_deg=20.04),
                                           _row("c/x/reg", 0, False, cap_turn_past_seat_deg=63.4,
                                                invalid_reason="apparatus: cap over-turn: 63.4 deg past its seat > 50")]),
                         {"episodes": 2, "episodes_invalid": 1, "cap_turn_past_seat_deg_max": 63.4,
                          "invalid_reason": "apparatus: cap over-turn: 63.4 deg past its seat > 50"})

    def test_without_the_key_runscores_are_unchanged(self):
        off = [_row("a/x/reg", 0), _row("b/x/reg", 0, False, invalid_reason="apparatus: physics blow-up")]
        on = [_row("a/x/reg", 0)]
        with mock.patch.object(R, "EXAM", {k: v for k, v in R.EXAM.items() if k != "invalid_task_gate"}):
            plain = R.to_runscores(off, on, "g1-x-dev")
        with mock.patch.object(R, "EXAM", {**R.EXAM, **GATE}):
            keyed = R.to_runscores(off, on, "g1-x-dev")
        for p, k in zip(plain, keyed):
            extra = {x: k["metrics"][x] for x in set(k["metrics"]) - set(p["metrics"])}
            self.assertEqual({**k, "metrics": {x: v for x, v in k["metrics"].items() if x in p["metrics"]}}, p)
            self.assertTrue(set(extra) <= {"episodes", "episodes_invalid", "invalid_reason", "cap_turn_past_seat_deg_max"},
                            extra)
        self.assertEqual(keyed[0]["metrics"]["episodes"], 2)            # its L2-off and L2-on episodes
        self.assertEqual(keyed[1]["metrics"]["episodes_invalid"], 1)
        self.assertEqual(keyed[1]["metrics"]["invalid_reason"], "apparatus: physics blow-up")
        self.assertNotIn("episodes", plain[0]["metrics"])

    def test_nights_sum(self):
        n0 = [_row("a/x/reg", 0), _row("b/x/reg", 0)]
        n1 = [_row("a/x/reg", 0, False, invalid_reason="timed out (apparatus): wall cap 14520 s (lineage 12 episode_wall 480x64)"),
              _row("b/x/reg", 0)]
        n2 = [_row("a/x/reg", 0, False, invalid_reason="apparatus: integrity: tether_intact false"),
              _row("b/x/reg", 0, False, cutoff=True, invalid_reason="night cutoff")]
        with mock.patch.object(R, "EXAM", {**R.EXAM, **GATE}):
            rs = R.to_runscores_nights([n0, n1, n2], [], "g1-x-dev")
        a, b = rs
        self.assertEqual((a["metrics"]["episodes"], a["metrics"]["episodes_invalid"]), (3, 2))
        self.assertEqual(a["metrics"]["invalid_reason"], "timed out (apparatus): wall cap 14520 s (lineage 12 episode_wall 480x64); "
                                                         "apparatus: integrity: tether_intact false")
        self.assertEqual((b["metrics"]["episodes"], b["metrics"]["episodes_invalid"]), (2, 0))   # the cut-off never ran
        self.assertFalse(a["valid"])
        with mock.patch.object(R, "EXAM", {k: v for k, v in R.EXAM.items() if k != "invalid_task_gate"}):
            plain = R.to_runscores_nights([n0, n1, n2], [], "g1-x-dev")
        self.assertNotIn("episodes", plain[0]["metrics"])


if __name__ == "__main__":
    unittest.main()
