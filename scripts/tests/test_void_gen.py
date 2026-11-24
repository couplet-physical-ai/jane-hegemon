"""D113 rule 3 (lineage 10+, branch l10-gate-closed; driver patch lineages/lineage-10/gate-closed-driver.patch): a void
generation is no verdict. The era-2 step end rule (end_after_gen) does not fire on it and applies at the next generation's
verdict instead (the lineage goes straight on); the verdict rows say void, never "champion retained". Either flavour of
record: the core's `void` (hegemon core with Pack.voidGeneration) or, with an older core, the pack's gens/gen-K/void.json."""
from __future__ import annotations

import json

from scripts.tests.test_era2 import Era2EndRule
# the module the test world patches (RUNS, DRIVER_DIR): `from scripts import lineages` is a second, UNPATCHED copy whose
# override_path(10) is the live driver dir's seed-override-lineage-10.json (jh-gate-review: never touch it from a test)
from scripts.tests.test_lineages import L


class VoidGeneration(Era2EndRule):
    def setUp(self):
        super().setUp()
        self.assertTrue(str(L.DRIVER_DIR).startswith(str(self.tmp)) and str(L.RUNS).startswith(str(self.tmp)))   # never the live dirs

    def void(self, g: int, core: bool = True):
        gd = self.run9 / "gens" / f"gen-{g}"
        gd.mkdir(parents=True, exist_ok=True)
        rec = {"gen": g, "winner": None, "at": "2026-11-24T20:00:00Z", "candidates": []}
        if core:
            rec["void"] = "D113 rule 3: the same-generation champion repeat was short"
        (gd / "record.json").write_text(json.dumps(rec))
        (gd / "void.json").write_text(json.dumps({"gen": g, "void": True, "cause": "the same-generation champion repeat was short"}))

    def test_a_void_end_gen_does_not_end_the_lineage_the_next_verdict_does(self):
        for core in (True, False):
            with self.subTest(core=core):
                for p in (self.run9 / "gens").glob("gen-*/*.json"):
                    p.unlink()
                if L.override_path(10).exists():
                    L.override_path(10).unlink()
                if (self.run9 / "END-REQUEST").exists():
                    (self.run9 / "END-REQUEST").unlink()
                self.stops.clear()
                self.state("g0-jane-harness-seed")
                self.void(1, core)
                d: dict = {}
                self.assertIsNone(self.d.end_rule(9, d, "jane-lineage-9"))   # gen 1 void: no end, nothing stopped
                self.assertEqual(self.stops, [])
                self.assertFalse(L.override_path(10).exists())
                self.assertIn("1", d.get("end_rule_void", {}))
                (self.run9 / "gens" / "gen-2").mkdir(parents=True, exist_ok=True)
                (self.run9 / "gens" / "gen-2" / "record.json").write_text(json.dumps({"gen": 2, "winner": None}))
                out = self.d.end_rule(9, d, "jane-lineage-9")              # gen 2's verdict: the step ends there
                self.assertIn("fired at gen 2", out)
                self.assertEqual(self.stops, ["jane-lineage-9"])

    def test_verdict_rows_say_void(self):
        self.void(1)
        rows = L.verdict_rows(self.run9)
        self.assertEqual([(r["gen"], r["decision"], r["class"]) for r in rows], [(1, "void", "void")])
        self.assertIn("**void** (D113 rule 3)", rows[0]["line"])
        self.assertNotIn("retained by", rows[0]["line"])
        self.assertIsNone(L.gen_void(self.run9, 2))


    def test_rule_11_last_md_says_void_until_the_next_verdict(self):
        """D113 rule 11: Hegemon is told at the first void (LAST.md; the pack's `generation-void` event is the event)."""
        self.assertEqual(L.void_lines(), [])   # no void.json anywhere (every lineage before 10): nothing
        self.void(1)
        self.d.last_md("running")
        last = (L.DRIVER_DIR / "LAST.md").read_text()
        self.assertIn("VOID: lineage-9 gen 1 (D113 rule 3): the same-generation champion repeat was short", last)
        self.assertIn("before gen 2 finishes (D113 rule 11)", last)
        g2 = self.run9 / "gens" / "gen-2"
        g2.mkdir(parents=True, exist_ok=True)
        (g2 / "void.json").write_text(json.dumps({"gen": 2, "void": True, "cause": "short again"}))
        (g2 / "record.json").write_text(json.dumps({"gen": 2, "winner": None, "void": "D113 rule 3: short again"}))
        lines = L.void_lines()   # gen 1's line ends at gen 2's record; gen 2's line says it is the second in a row
        self.assertEqual(len(lines), 1)
        self.assertIn("lineage-9 gen 2 (the SECOND void in a row)", lines[0])
        (self.run9 / "gens" / "gen-3").mkdir(parents=True, exist_ok=True)
        (self.run9 / "gens" / "gen-3" / "record.json").write_text(json.dumps({"gen": 3, "winner": None}))
        self.assertEqual(L.void_lines(), [])
        (self.run9 / "gens" / "gen-3" / "record.json").unlink()
        (self.run9 / "ended.json").write_text("{}")   # an ended lineage's old void is no news
        self.assertEqual(L.void_lines(), [])

    def test_a_real_end_is_not_swallowed(self):
        """No void file: a retained generation 1 still ends the step lineage at once (and the D113 code reads nothing)."""
        self.state("g0-jane-harness-seed")
        self.verdict(None)
        d: dict = {}
        out = self.d.end_rule(9, d, "jane-lineage-9")
        self.assertIn("fired at gen 1", out)
        self.assertEqual(self.stops, ["jane-lineage-9"])
        self.assertNotIn("end_rule_void", d)


if __name__ == "__main__":
    import unittest
    unittest.main()
