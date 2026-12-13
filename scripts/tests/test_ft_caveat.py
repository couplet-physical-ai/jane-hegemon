"""A lineage's first-time caveat (overseer, Nov 18): lineage 3's F is nominal-only (the kit bug), labelled wherever it
appears: FIRST-TIME.md cells and note, the trend line, STATUS's first-time block, and the summary carries it."""
from __future__ import annotations

import unittest
from pathlib import Path

from scripts.tests.test_lineages import L

TABLE = """# First-time

| lineage | first-time tasks (dev / held-out) | F dev, gen 0 (seed) | F dev, final champion | F held-out, final | target line | note |
|---|---|---|---|---|---|---|
| 3 | 2 / 2 (R 6) | | | | ≥ +0.10 over gen 0 | first batch |
| 4 | | | | | ≥ +0.10 over lineage 3 | |
"""


class Caveat(unittest.TestCase):
    def s(self, n: int, **kw) -> dict:
        base = {"dev_tasks": 2, "heldout_tasks": 2, "R": 6, "f_gen0": 0.507, "f_champion": 0.507, "gen": 1,
                "champion": "c", "f_heldout": 0.41, "f_heldout_seed": 0.40}
        cav = L.ft_caveat(Path(f"/x/runs/lineage-{n}"))
        return {**base, **({"caveat": cav} if cav else {}), **kw}

    def test_lineage_3_is_labelled_everywhere_and_4_is_not(self):
        self.assertIn("nominal-only F", L.ft_caveat(Path("/x/runs/lineage-3")))
        self.assertIsNone(L.ft_caveat(Path("/x/runs/lineage-4")))
        t = L.first_time_row(TABLE, 3, self.s(3))
        t = L.first_time_row(t, 4, self.s(4, f_heldout=0.55))
        row3 = next(ln for ln in t.splitlines() if ln.startswith("| 3 |"))
        row4 = next(ln for ln in t.splitlines() if ln.startswith("| 4 |"))
        self.assertEqual(row3.count("(nominal-only F: kit bug)"), 3)
        self.assertIn("**kit bug: challenge recovery impossible", row3)
        self.assertNotIn("kit bug", row4)
        again = L.first_time_row(t, 3, self.s(3))   # idempotent: the note is not repeated
        self.assertEqual(next(ln for ln in again.splitlines() if ln.startswith("| 3 |")), row3)
        self.assertIn("3 0.410 (nominal-only F: kit bug), 4 0.550;", L.trend_line(t))


if __name__ == "__main__":
    unittest.main()
