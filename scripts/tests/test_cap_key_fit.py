"""Exam key night.cap_min (lineage 13+, Amendment 13; jh-l13-nightkey) in the wave-fit check: scripts/capacity_plan.py
fit_lines (and scripts/rulings_due.py's probe through it) sizes the night window from the exam's cap when the key is
there, else 120 (the seed recipe's night_max_min) exactly as before."""
from __future__ import annotations

import json
import unittest
from pathlib import Path

from scripts.tests.test_capacity_plan import CP
from ci import withheld as WH

REPO = Path(__file__).resolve().parents[2]
EXAM11 = WH.exam(11)


class CapKeyFit(unittest.TestCase):
    def test_default_is_120_for_every_frozen_exam(self):
        for p in WH.all_exams():
            stem = p.stem.removeprefix("lineage-")
            if stem.isdigit() and int(stem) >= 13:
                continue
            self.assertEqual(CP.exam_cap_min(json.loads(p.read_text())), 120.0, p.name)
        self.assertEqual(CP.fit_lines(EXAM11, 4, 96), CP.fit_lines(EXAM11, 4, 96, cap_min=120.0))

    def test_the_key_widens_the_window(self):
        l13 = {**EXAM11, "night": {**EXAM11["night"], "cap_min": 150}}
        self.assertEqual(CP.exam_cap_min(l13), 150.0)
        ok, lines = CP.fit_lines(l13, 4, 96)
        self.assertEqual((ok, lines), CP.fit_lines(EXAM11, 4, 96, cap_min=150.0))
        self.assertIn("(cap 150 - send", lines[-1])
        self.assertEqual(CP.fit_lines(l13, 4, 96, cap_min=120.0), CP.fit_lines(EXAM11, 4, 96))   # an explicit cap wins


if __name__ == "__main__":
    unittest.main()
