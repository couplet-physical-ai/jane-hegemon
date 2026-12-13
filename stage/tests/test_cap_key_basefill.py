"""Exam key night.cap_min (lineage 13+, Amendment 13; jh-l13-nightkey) at the round driver: stage/round.py basefill sizes
its one-night-cap deadline from night.run.night_cap_min, so with the key the fill and the night both run to the exam's
cap; without it (every frozen exam) the recipe's night_max_min, exactly as before. Stand-in lineage-12 round of
test_basefill (no fleet, network or model)."""
from __future__ import annotations

import datetime as dt
import time
import unittest

from stage.tests.test_basefill import L12, Stand


class DefaultPath(Stand):
    exam = L12   # no night.cap_min: the recipe's 10 min

    def test_fill_deadline_is_the_recipes_cap(self):
        t0 = time.time()
        self.fill()
        ev = [e for e in self.events() if e["event"] == "basefill-started"]
        self.assertEqual(ev[0]["cap_min"], 10)
        (job,) = self.old_jobs(self.jobs)
        self.assertLessEqual(job["timeout_s"], 10 * 60 + (time.time() - t0) + 1)
        self.assertGreater(job["timeout_s"], 10 * 60 - 60)


class KeyHonoured(Stand):
    exam = {**L12, "night": {**L12["night"], "cap_min": 150}}

    def test_fill_and_night_run_to_the_exams_cap(self):
        self.fill()
        ev = [e for e in self.events() if e["event"] == "basefill-started"]
        self.assertEqual(ev[0]["cap_min"], 150)
        (job,) = self.old_jobs(self.jobs)
        self.assertGreater(job["timeout_s"], 150 * 60 - 60)
        self.assertLessEqual(job["timeout_s"], 150 * 60 + 1)
        t0 = time.time()
        res = self.night()
        self.assertEqual(res["hard_cap"]["cap_min"], 150)
        deadline = dt.datetime.fromisoformat(res["hard_cap"]["deadline"]).timestamp()
        self.assertGreaterEqual(deadline, t0 + 150 * 60 - 1)
        self.assertLess(deadline, time.time() + 150 * 60 + 1)


if __name__ == "__main__":
    unittest.main()
