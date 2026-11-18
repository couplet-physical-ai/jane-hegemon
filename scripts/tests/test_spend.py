"""scripts/spend.py's budget stop in a temp run root (no AWS): RUN/STOP `budget: ...` exactly once, only at or over
budget - reserve, never over another STOP, on the lineage the driver (scripts/lineages.py) watches.

    timeout 300 python3 -m unittest discover -s scripts/tests
"""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[2]


def load(name: str, rel: str):
    spec = importlib.util.spec_from_file_location(name, REPO / rel)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


S = load("spend_under_test", "scripts/spend.py")
L = load("lineages_for_spend_test", "scripts/lineages.py")


def total(usd: float) -> dict:
    return {"as_of": "2026-11-20T10:00:00Z", "total": usd, "budget": 5000.0, "remaining": round(5000.0 - usd, 2),
            "alert": usd >= 4000, "alert_threshold": 4000.0, "budget_stop": usd >= 4600, "stop_at": 4600.0,
            "stop_reserve": 400.0, "by_category": {k: 0.0 for k in S.CATS}, "by_lineage": {}, "by_campaign": {},
            "burn_usd_per_h": 1.0, "live": {"running": [], "stopped": []}, "core_vs_tracker": {}, "boxes": [],
            "warnings": [], "gaps": []}


class BudgetStop(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jh-spend-"))
        self.runs, self.out = self.tmp / "runs", self.tmp / "spend"
        self.p = mock.patch.multiple(S, RUNS=self.runs, OUT=self.out, BUDGET=5000.0, STOP_RESERVE=400.0, STOP_AT=4600.0,
                                     ALERT_AT=4000.0)
        self.p.start()
        self.r2 = self.lineage(2, started=True)

    def tearDown(self):
        self.p.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def lineage(self, n: int, started: bool, ended: bool = False) -> Path:
        r = self.runs / f"lineage-{n}"
        r.mkdir(parents=True, exist_ok=True)
        (r / "ADOPTION-RULE.md").write_text("rule\n")
        if started:
            (r / "state.json").write_text("{}")
        if ended:
            (r / "ended.json").write_text("{}")
        return r

    def ledger(self, r: Path) -> list[dict]:
        p = r / "change-ledger.jsonl"
        return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []

    def test_below_the_line_nothing(self):
        for usd in (418.74, 4000.0, 4599.99):
            self.assertIsNone(S.budget_stop(total(usd)))
        self.assertFalse((self.r2 / "STOP").exists())
        self.assertFalse((self.out / "BUDGET-STOP").exists())
        self.assertEqual(self.ledger(self.r2), [])

    def test_at_the_line_stop_written_exactly_once(self):
        self.out.mkdir()
        S.budget_stop(total(4600.0))
        txt = (self.r2 / "STOP").read_text()
        self.assertEqual(txt, "budget: honest total $4600.00 of $5000 crossed $4600 (scripts/spend.py "
                              "2026-11-20T10:00:00Z); the generation in flight finishes, then the lineage ends\n")
        self.assertTrue(txt.startswith(L.BUDGET_STOP))
        marker = (self.out / "BUDGET-STOP").read_text()
        led = self.ledger(self.r2)
        self.assertEqual(len(led), 1)
        self.assertEqual({k: led[0][k] for k in ("side", "actor", "kind", "subject")},
                         {"side": "teacher", "actor": "spend-tracker", "kind": "note", "subject": "budget"})
        for usd in (4610.0, 4700.0):                      # later runs: nothing new
            S.budget_stop(total(usd))
        self.assertEqual((self.r2 / "STOP").read_text(), txt)
        self.assertEqual((self.out / "BUDGET-STOP").read_text(), marker)
        self.assertEqual(len(self.ledger(self.r2)), 1)
        self.assertEqual(sorted(p.name for p in self.r2.iterdir()), ["ADOPTION-RULE.md", "STOP", "change-ledger.jsonl",
                                                                      "state.json"])

    def test_another_stop_is_never_overwritten(self):
        self.out.mkdir()
        (self.r2 / "STOP").write_text("D28 rollout: boundary restart\n")
        did = S.budget_stop(total(4650.0))
        self.assertIn("not overwritten", did)
        self.assertEqual((self.r2 / "STOP").read_text(), "D28 rollout: boundary restart\n")
        self.assertTrue((self.out / "BUDGET-STOP").exists())
        self.assertEqual(len(self.ledger(self.r2)), 1)
        S.budget_stop(total(4660.0))
        self.assertEqual((self.r2 / "STOP").read_text(), "D28 rollout: boundary restart\n")
        (self.r2 / "STOP").unlink()                      # its owner lifts it while we are still over the line
        S.budget_stop(total(4670.0))
        self.assertTrue((self.r2 / "STOP").read_text().startswith("budget: honest total $4670.00"))
        self.assertEqual(len(self.ledger(self.r2)), 1)

    def test_write_runs_the_stop_and_the_alert(self):
        S.write(total(4605.0))
        self.assertTrue((self.r2 / "STOP").exists())
        self.assertTrue((self.out / "ALERT-4000").exists())
        self.assertTrue((self.out / "BUDGET-STOP").exists())
        self.assertEqual([r["subject"] for r in self.ledger(self.r2)], ["budget", "budget"])
        self.assertIn("over the budget stop", (self.out / "SUMMARY.md").read_text())
        S.write(total(4606.0))
        self.assertEqual(len(self.ledger(self.r2)), 2)

    def test_active_lineage_choice_agrees_with_the_driver(self):
        def driver():
            with mock.patch.object(L, "RUNS", self.runs):
                kind, n = L.active_lineage()
            return self.runs / f"lineage-{n}" if kind == "active" else None

        r1 = self.lineage(1, started=True)                       # superseded: lineage 2 started, no ended.json
        r3 = self.lineage(3, started=False)                      # frozen, not started
        (self.runs / "lineage-4").mkdir()                        # no rule yet
        (self.runs / "lineage-2-old").mkdir()                    # not a lineage dir
        layouts = [
            ("2 open", lambda: None, self.r2),
            ("2 ended, 3 frozen", lambda: (self.r2 / "ended.json").write_text("{}"), r3),
            ("3 started", lambda: (r3 / "state.json").write_text("{}"), r3),
            ("all ended", lambda: [(r / "ended.json").write_text("{}") for r in (r1, r3)], None),
        ]
        for name, change, want in layouts:
            change()
            with self.subTest(name):
                self.assertEqual(S.driver_lineage(), want)
                self.assertEqual(driver(), want)
        self.assertIsNotNone(S.budget_stop(total(4700.0)))      # no active lineage: nothing written anywhere
        self.assertFalse(any((r / "STOP").exists() for r in (r1, self.r2, r3)))
        self.assertTrue((self.out / "BUDGET-STOP").exists())


if __name__ == "__main__":
    unittest.main()


class BudgetDefaults(unittest.TestCase):
    def test_felipes_10k_budget_alert_at_8000_stop_at_9200(self):
        """D57 (Nov 18): $10,000 total, alert $8,000, budget stop $9,200 (D38's 92 %), when no env override is set."""
        with mock.patch.dict(os.environ, {}):
            for k in ("JH_BUDGET_USD", "JH_BUDGET_ALERT_USD", "JH_BUDGET_STOP_RESERVE_USD"):
                os.environ.pop(k, None)
            m = load("spend_defaults_under_test", "scripts/spend.py")
        self.assertEqual((m.BUDGET, m.ALERT_AT, m.STOP_RESERVE, m.STOP_AT), (10000.0, 8000.0, 800.0, 9200.0))
