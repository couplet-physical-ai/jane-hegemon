"""R2-AS4-S1 v4: Astra's v3 findings (council/reviews/astra-g4-static-completeness-v3.md, 3d4a19d1) and the council's
unknown-token rule (DECISIONS.md, Dec 7), each through the REAL stage path with the completion OFF (S1 stands alone):

  1. an unexpected raw lane row (a token of no released cell) is filtered out of the score inputs on EVERY night,
     night 0 included, before the D27 merge; it has exactly ONE integrity disposition (one carrier row, one counted
     integrity event in the record, the event feed and the report), never a foreign RunScore for the core (v3: night 0
     gave 66 rows, the foreign original AND a carrier, "2 unexpected rows", and the real core refused the final);
  2. the reconciliation is driven by the RELEASED cell set and the facts of ALL raw nights: a gap on night 0 plus a
     duplicate of the same cell on night 1 is the ambiguous, named duplicate (v3: "apparatus" only);
  3. exact types and values: a rep 0.75 / false / "0", a token that is not a string, a seed 800.75 / true / "800" is
     never coerced into the released cell (v3: rep 0.75 or false for #0 gave a COMPLETE "Era 2 O 1.000").

`python3 -m stage.tests.test_static_complete_v4 rows <case>` prints the two final held-out arms' rows of one case as
JSON, for pack/test/static-complete-v4.test.ts (the same rows through the REAL hegemon core finalPass).
"""
from __future__ import annotations

import importlib.util
import json
import sys
import unittest

from stage import staticcomplete as SC
from stage.tests.test_static_complete import CH, NUMHEAD, REPO, SE
from stage.tests.test_static_complete_v3 import Base

UNKNOWN = "H13-deadbeef"


def unknown(rows: list[dict], tok: str = UNKNOWN) -> list[dict]:
    """Astra's fixture: one extra dict(rows[0], scenario=<a fresh synthetic token>)."""
    return rows + [dict(rows[0], scenario=tok)]


def lineages():
    sys.path.insert(0, str(REPO / "scripts"))
    try:
        spec = importlib.util.spec_from_file_location("lineages_sc4", REPO / "scripts" / "lineages.py")
        L = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(L)
    finally:
        sys.path.remove(str(REPO / "scripts"))
    return L


class V4Base(Base):
    def released_ids(self) -> set[str]:
        return {c["scenario"] for c in self.cells}

    def assert_no_foreign(self, rows: dict) -> None:
        """No row the core would refuse "outside split" (hegemon core/loop.ts evaluateArm)."""
        for tag, rs in rows.items():
            self.assertEqual([r["scenarioId"] for r in rs if r["scenarioId"] not in self.released_ids()], [], tag)

    def carriers(self, rs: list[dict]) -> list[dict]:
        return [r for r in rs if (r.get("metrics") or {}).get("quarantined") == "unexpected"]

    def integrity(self, tag: str) -> dict:
        return json.loads(SC.integrity_path(self.run_dir, tag).read_text())

    def events(self, kind: str) -> list[dict]:
        p = self.run_dir / "events.jsonl"
        return [e for e in (json.loads(x) for x in p.read_text().splitlines()) if e.get("event") == kind] if p.is_file() else []


class V4UnknownToken(V4Base):
    """Astra v3 point 1 + the council's unknown-token rule."""

    def test_unknown_row_on_night_0_is_one_carrier_and_one_integrity_event(self):
        self.edit[("champ", 0)] = unknown
        rows = self.run_final()
        self.assertEqual(len(rows[CH]), 65)                     # v3: 66 (the foreign original AND its carrier)
        self.assert_no_foreign(rows)
        self.assertEqual(len(self.carriers(rows[CH])), 1)
        line = self.seed_line()
        self.assertIn("NOT ADOPTED: final incomplete (64 of 64 paired cells; 1 unexpected row)", line)
        self.assertIn("integrity events 1", line)
        self.assertIsNone(NUMHEAD.search(line))
        rec = self.integrity(CH)
        self.assertEqual((rec["type"], rec["occurrences"], rec["by_night"]), ("integrity", 1, {"0": 1}))
        e = rec["events"][0]
        self.assertEqual((e["type"], e["token"], e["night"], e["arm"], e["occurrence"]), ("integrity", UNKNOWN, 0, CH, 1))
        self.assertFalse(SC.integrity_path(self.run_dir, SE).exists())   # a clean arm writes no record

    def test_unknown_row_on_night_1_is_the_same_disposition(self):
        self.edit[("champ", 1)] = unknown
        rows = self.run_final()
        self.assertEqual(len(rows[CH]), 65)
        self.assert_no_foreign(rows)
        self.assertIn("(64 of 64 paired cells; 1 unexpected row)", self.seed_line())
        self.assertIn("integrity events 1", self.seed_line())
        self.assertEqual([(e["night"], e["occurrence"]) for e in self.integrity(CH)["events"]], [(1, 1)])

    def test_unknown_rows_on_both_nights(self):
        self.edit[("champ", 0)] = unknown
        self.edit[("champ", 1)] = lambda rows: unknown(rows, "H13-0badf00d")
        rows = self.run_final()
        self.assertEqual(len(rows[CH]), 66)                     # 64 cells + one carrier per occurrence (v3: 67)
        self.assert_no_foreign(rows)
        self.assertEqual(len(self.carriers(rows[CH])), 2)
        self.assertIn("(64 of 64 paired cells; 2 unexpected rows)", self.seed_line())   # v3: 3 unexpected rows
        self.assertEqual([(e["token"], e["night"], e["occurrence"]) for e in self.integrity(CH)["events"]],
                         [(UNKNOWN, 0, 1), ("H13-0badf00d", 1, 2)])

    def test_two_unknowns_on_one_night(self):
        self.edit[("seed", 0)] = lambda rows: unknown(unknown(rows), "H13-0badf00d")
        rows = self.run_final()
        self.assertEqual(len(rows[SE]), 66)                     # v3: 68 rows, "4 unexpected rows"
        self.assert_no_foreign(rows)
        self.assertIn("(64 of 64 paired cells; 2 unexpected rows)", self.seed_line())
        self.assertIn("integrity events 2", self.seed_line())
        self.assertEqual(self.integrity(SE)["by_night"], {"0": 2})

    def test_integrity_event_count_in_record_feed_report_and_driver(self):
        self.edit[("champ", 0)] = unknown
        self.edit[("seed", 2)] = lambda rows: unknown(unknown(rows), "H13-0badf00d")
        self.run_final()
        ev = self.events("sealed-integrity")
        self.assertEqual(sorted((e["arm"], e["night"], e["occurrence"]) for e in ev),
                         [(CH, 0, 1), (SE, 2, 1), (SE, 2, 2)])
        self.run_final()   # the arms evaluated again (a resume): the same events, never counted twice
        self.assertEqual(len(self.events("sealed-integrity")), 3)
        rep = SC.integrity_report(self.run_dir)
        self.assertEqual((rep["type"], rep["occurrences"], rep["arms"][CH]["occurrences"], rep["arms"][SE]["occurrences"]),
                         ("integrity", 3, 1, 2))
        L = lineages()
        ir = L.sealed_integrity_report(self.run_dir)
        self.assertEqual(ir["occurrences"], 3)
        txt = L.sealed_integrity_line(ir)
        self.assertIn("integrity events 3", txt)
        self.assertIn(f"{CH} night 0 token {UNKNOWN}", txt)
        fe = [e for e in self.events("first-time") if e.get("tag") == SE or e.get("arm") == SE]
        self.assertTrue(any((e.get("sealed_static") or {}).get("integrity_events") == 3 for e in self.events("first-time")),
                        fe)

    def test_carry_drops_a_foreign_merged_row_so_each_occurrence_counts_once(self):
        """Even if a caller hands carry_lane_facts the merge of the RAW rows, the foreign RunScore never survives."""
        per = [[{"scenario": c["scenario"], "rep": c["rep"], "seed": c["seed"], "valid": True} for c in self.cells]
               for _ in range(2)]
        per[0].append(dict(per[0][0], scenario=UNKNOWN))
        merged = [{"scenarioId": r["scenario"], "rep": r["rep"], "runId": "x", "score": 1.0, "valid": True, "metrics": {}}
                  for r in per[0]]
        out = SC.carry_lane_facts(self.cells, per, merged, [0, 1], CH)
        self.assertEqual(len(out), 65)
        self.assertEqual(sum(1 for r in out if r["scenarioId"] == UNKNOWN), 0)
        self.assertEqual([r["metrics"]["integrity"]["occurrence"] for r in self.carriers(out)], [1])


class V4ReleasedCellsDriveTheReconciliation(V4Base):
    """Astra v3 point 2: a leading gap never erases a later quarantine reason."""

    def test_gap_on_night_0_and_duplicate_on_night_1_is_the_named_ambiguous_duplicate(self):
        c = self.cells[5]
        k = (c["scenario"], c["rep"])
        self.edit[("champ", 0)] = lambda rows: [r for r in rows if (r["scenario"], r["rep"]) != k]
        self.edit[("champ", 1)] = lambda rows: rows + [dict(next(r for r in rows if (r["scenario"], r["rep"]) == k))]
        rows = self.run_final()
        line = self.seed_line()
        self.assertIn("NOT ADOPTED: final incomplete (63 of 64 paired cells; 1 duplicate row), ambiguous 1", line)   # v3: apparatus
        bad = [r for r in rows[CH] if not r["valid"]]
        self.assertEqual([(r["scenarioId"], r["rep"], r["metrics"]["quarantined"], r["metrics"]["invalid_class"],
                           r["metrics"]["lane_missing_nights"]) for r in bad], [(k[0], k[1], "duplicate", "ambiguous", [0])])
        self.assertEqual(len(rows[CH]), 64)

    def test_gap_on_night_0_and_invalid_ambiguous_on_night_1_takes_the_worst(self):
        c = self.cells[6]
        k = (c["scenario"], c["rep"])
        self.edit[("champ", 0)] = lambda rows: [r for r in rows if (r["scenario"], r["rep"]) != k]
        self.edit[("champ", 1)] = lambda rows: [dict(r, valid=False, invalid_reason="harness exception: boom")
                                                if (r["scenario"], r["rep"]) == k else r for r in rows]
        rows = self.run_final()
        self.assertIn("(63 of 64 paired cells), ambiguous 1", self.seed_line())    # v3: "apparatus" (night 0's gap only)
        r = next(x for x in rows[CH] if (x["scenarioId"], x["rep"]) == k)
        self.assertEqual((r["valid"], r["metrics"]["invalid_class"], r["metrics"]["lane_missing_nights"]),
                         (False, "ambiguous", [0]))

    def test_gap_on_night_0_and_real_blowup_on_night_1_is_ambiguous(self):
        """Fable (gate4-fable "Static completeness v3", left for v4 1): the blow-up form of the same cause; v3: apparatus."""
        from stage.tests.test_static_complete_v3 import real_row
        c = self.cells[8]
        k = (c["scenario"], c["rep"])
        self.edit[("seed", 0)] = lambda rows: [r for r in rows if (r["scenario"], r["rep"]) != k]
        self.put("seed", 1, 8, "blowup")
        rows = self.run_final()
        self.assertIn("NOT ADOPTED: final incomplete (63 of 64 paired cells), ambiguous 1 |", self.seed_line())
        r = next(x for x in rows[SE] if (x["scenarioId"], x["rep"]) == k)
        self.assertEqual((r["valid"], r["metrics"]["invalid_class"], r["metrics"]["lane_missing_nights"]),
                         (False, "ambiguous", [0]))
        self.assertTrue(real_row)

    def test_gap_on_every_night_stays_missing_apparatus(self):
        c = self.cells[7]
        k = (c["scenario"], c["rep"])
        for n in range(3):
            self.edit[("seed", n)] = lambda rows: [r for r in rows if (r["scenario"], r["rep"]) != k]
        self.run_final()
        self.assertIn("NOT ADOPTED: final incomplete (63 of 64 paired cells), apparatus |", self.seed_line())


class V4ExactTypes(V4Base):
    """Astra v3 point 3: exact JSON types and values, never coerced."""

    def sub(self, cand, night, i, **over):
        c = self.cells[i]
        self.edit[(cand, night)] = lambda rows: [dict(r, **over) if (r["scenario"], r["rep"]) == (c["scenario"], c["rep"])
                                                 else r for r in rows]
        return c

    def test_rep_075_or_false_for_rep_0_is_never_the_cell(self):
        for bad in (0.75, False, 0.0, "0"):
            c = self.sub("champ", 1, 0, rep=bad)
            rows = self.run_final()
            line = self.seed_line()
            self.assertNotIn("Era 2 O 1.000", line, bad)              # v3: COMPLETE "Era 2 O 1.000"
            self.assertIn("NOT ADOPTED: final incomplete (63 of 64 paired cells; 1 malformed row), ambiguous 1", line, bad)
            self.assertNotIn("duplicate", line, bad)
            r = next(x for x in rows[CH] if (x["scenarioId"], x["rep"]) == (c["scenario"], 0))
            self.assertEqual((r["valid"], r["metrics"]["invalid_class"], r["metrics"]["lane_displaced_nights"]),
                             (False, "ambiguous", [1]), bad)
            self.assertEqual([e["rep"] for e in self.integrity(CH)["events"]], [bad], bad)
            self.assert_no_foreign(rows)
            self.tearDown()
            self.setUp()

    def test_rep_true_or_075_beside_the_valid_row_is_malformed_not_duplicate(self):
        """Fable (gate4-fable "Static completeness v3", left for v4 3): v3 named this "duplicate" (int(0.75) == 0, True == 1)."""
        for bad in (True, 0.75, False, "1"):
            self.edit[("seed", 2)] = lambda rows, b=bad: rows + [dict(rows[1] if b in (True, "1") else rows[0], rep=b)]
            self.run_final()
            line = self.seed_line()
            self.assertIn("NOT ADOPTED: final incomplete (64 of 64 paired cells; 1 malformed row)", line, bad)
            self.assertNotIn("duplicate", line, bad)
            self.assertEqual([(e["kind"], e["rep"]) for e in self.integrity(SE)["events"]], [("malformed", bad)], bad)
            self.tearDown()
            self.setUp()

    def test_rep_out_of_range_is_unexpected(self):
        for bad in (4, -1):
            self.edit[("seed", 2)] = lambda rows, b=bad: rows + [dict(rows[0], rep=b)]
            self.run_final()
            self.assertIn("(64 of 64 paired cells; 1 unexpected row)", self.seed_line(), bad)
            self.assertEqual([e["kind"] for e in self.integrity(SE)["events"]], ["unexpected"], bad)
            self.tearDown()
            self.setUp()

    def test_a_token_that_is_not_a_string_is_unexpected(self):
        self.edit[("champ", 0)] = lambda rows: rows + [dict(rows[0], scenario=13)]
        rows = self.run_final()
        self.assertIn("(64 of 64 paired cells; 1 malformed row)", self.seed_line())
        self.assert_no_foreign(rows)

    def test_seed_not_an_exact_int_is_conflicting(self):
        for bad in (900000.0, 900000.75, True, "900000"):
            self.sub("seed", 1, 0, seed=bad)
            self.run_final()
            self.assertIn("(63 of 64 paired cells; 1 conflicting row), ambiguous 1", self.seed_line(), bad)
            self.tearDown()
            self.setUp()

    def test_row_identity_is_the_one_check(self):
        want = SC.released(self.cells)
        c = self.cells[0]
        ok = {"scenario": c["scenario"], "rep": 0, "seed": c["seed"]}
        self.assertEqual(SC.row_identity(ok, want)[:2], ("cell", (c["scenario"], 0)))
        for over, st in (({"rep": 0.75}, "malformed"), ({"rep": False}, "malformed"), ({"rep": 0.0}, "malformed"),
                         ({"rep": "0"}, "malformed"), ({"scenario": 7}, "malformed"), ({"rep": 4}, "unexpected"),
                         ({"scenario": "H13-deadbeef"}, "unexpected"), ({"seed": c["seed"] + 0.75}, "conflicting"),
                         ({"seed": float(c["seed"])}, "conflicting"), ({"seed": None}, "conflicting")):
            self.assertEqual(SC.row_identity({**ok, **over}, want)[0], st, over)
        with self.assertRaises(SC.SealedManifestError):
            SC.released([dict(c, rep=0.0)])


class V4FinalReportWording(unittest.TestCase):
    """Astra v3: a known-only incomplete final (core: every held-out part null) is never "no final" / "not run"."""

    def test_known_only_incomplete_final_is_withheld_not_no_final(self):
        L = lineages()
        s = {"heldout_incomplete": {"known": "incomplete (47 of 48 paired static cells)"}, "f_heldout": None}
        cell = L.ft_heldout_cell(s, "")
        self.assertTrue(cell.startswith("withheld: the final ran once and is incomplete"), cell)
        self.assertNotIn("no final", cell)
        self.assertEqual(L.ft_heldout_cell({"f_heldout": None}, ""), "")   # no final at all: as before
        self.assertIn("0.500 (seed 0.400)", L.ft_heldout_cell({"f_heldout": 0.5, "f_heldout_seed": 0.4}, ""))


def _rows_case(case: str) -> dict:
    """The rows of one case, for the pack's core test (the real stage path, S2 off)."""
    t = V4Base("run_final")
    t.setUp()
    try:
        if case == "night0":
            t.edit[("champ", 0)] = unknown
        elif case == "night1":
            t.edit[("champ", 1)] = unknown
        elif case == "both":
            t.edit[("champ", 0)] = unknown
            t.edit[("seed", 1)] = lambda rows: unknown(rows, "H13-0badf00d")
        elif case == "rep075":
            c = t.cells[0]
            t.edit[("champ", 1)] = lambda rows: [dict(r, rep=0.75) if (r["scenario"], r["rep"]) == (c["scenario"], 0)
                                                 else r for r in rows]
        elif case == "reptrue":   # Fable: v3 named it "duplicate"
            t.edit[("seed", 1)] = lambda rows: rows + [dict(rows[1], rep=True)]
        elif case == "gapblowup":   # Fable: v3 labelled it plain "apparatus"
            c = t.cells[8]
            t.edit[("seed", 0)] = lambda rows: [r for r in rows if (r["scenario"], r["rep"]) != (c["scenario"], c["rep"])]
            t.put("seed", 1, 8, "blowup")
        elif case != "clean":
            raise SystemExit(f"unknown case {case}")
        return t.run_final()
    finally:
        t.tearDown()


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "rows":
        import contextlib
        import io
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            out = _rows_case(sys.argv[2])
        sys.stdout.write(json.dumps(out))
    else:
        unittest.main()
