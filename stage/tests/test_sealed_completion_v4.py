"""R2-AS4-S2 v4: the completion step on the v4 identity rules (council/reviews/astra-g4-static-completeness-v3.md
3d4a19d1, points 1-3 and design asks 1-2), with the switch ON:

  - an unexpected raw lane row (unknown token, rep 0.75 / false / out of range, a token that is not a string) on any
    night, night 0 included, is never planned, never re-run, and has its ONE integrity disposition (S1 v4): the final
    is NOT ADOPTED, incomplete, named; S2 ON and OFF give the same rows;
  - a released cell it displaces on that night is never re-run (an invalid identity is never repaired into a
    retry-eligible gap);
  - a gap on night 0 plus a duplicate of the same cell on night 1 is the named ambiguous duplicate, never re-run;
  - the re-run's rows - fresh, cached and resumed - go through the SAME validator as the raw rows
    (stage/staticcomplete.py row_identity): rep 0.5 / false / 0.0, seed 800.75 / 800.0 / true are refused, never
    coerced by int() (v3: accepted as #0 / the reserved 800).
"""
from __future__ import annotations

import json
import unittest

from stage import sealedcomplete as SCOMP
from stage import staticcomplete as SC
from stage.tests.test_sealed_completion import Killed, Row, lane_row
from stage.tests.test_sealed_completion_v3 import V3Base
from stage.tests.test_static_complete import CH, SE

UNKNOWN = "H13-deadbeef"


def with_unknown(rows, tok=UNKNOWN):
    return rows + [Row(dict(rows[0], scenario=tok))]


class V4Base(V3Base):
    def released_ids(self):
        return {c["scenario"] for c in self.cells}

    def both(self):
        """The final with the switch ON, then the same fixture with S1 alone (OFF): the rows must be the same."""
        on = self.run_final()
        on_line, on_reruns = self.seed_line(), self.reruns()
        extra = dict(getattr(self, "extra", {}))
        self.tearDown()
        self.setUp()
        self.extra = extra
        off = self.run_final(off_completion=True)
        self.assertEqual(json.dumps(on, sort_keys=True), json.dumps(off, sort_keys=True))
        self.assertEqual(on_line.split(": ", 1)[1], self.seed_line().split(": ", 1)[1])
        return on, on_line, on_reruns


class V4UnknownNeverRerun(V4Base):
    def test_unknown_row_on_night_0_with_s2_on_and_off(self):
        self.extra = {("champ", CH): with_unknown}                  # night 0's arm cache is `final-champ-heldout`
        rows, line, rr = self.both()
        self.assertEqual(rr, [])
        self.assertEqual(len(rows[CH]), 65)                         # v3: 66 rows, "2 unexpected rows"
        self.assertEqual([r["scenarioId"] for r in rows[CH] if r["scenarioId"] not in self.released_ids()], [])
        self.assertIn("NOT ADOPTED: final incomplete (64 of 64 paired cells; 1 unexpected row)", line)
        self.assertIn("integrity events 1", line)

    def test_unknown_row_on_night_1(self):
        self.extra = {("champ", f"{CH}-n1"): with_unknown}
        rows, line, rr = self.both()
        self.assertEqual((rr, len(rows[CH])), ([], 65))
        self.assertIn("(64 of 64 paired cells; 1 unexpected row)", line)

    def test_unknown_rows_on_both_nights_and_two_on_one_night(self):
        self.extra = {("champ", CH): with_unknown, ("seed", f"{SE}-n2"): lambda rows: with_unknown(with_unknown(rows), "H13-0badf00d")}
        rows, line, rr = self.both()
        self.assertEqual((rr, len(rows[CH]), len(rows[SE])), ([], 65, 66))
        self.assertIn("(64 of 64 paired cells; 3 unexpected rows)", line)
        self.assertIn("integrity events 3", line)
        self.assertEqual(SC.integrity_report(self.run_dir)["occurrences"], 3)

    def test_a_malformed_identity_row_in_decide_never_crashes_and_is_never_planned(self):
        per = [[lane_row(c, True) for c in self.cells] for _ in range(2)]
        per[0].append(Row({**per[0][0], "rep": "x"}))   # v3: int("x") raised ValueError inside decide
        per[1].append(Row({**per[1][0], "scenario": 7}))
        self.assertEqual([len(p) for p in SCOMP.decide(self.cells, per)], [0, 0])


class V4GapThenDuplicate(V4Base):
    def test_gap_on_night_0_duplicate_on_night_1_is_ambiguous_and_not_rerun(self):
        c = self.cells[5]
        k = (c["scenario"], c["rep"])
        self.extra = {("champ", CH): lambda rows: [r for r in rows if (r["scenario"], r["rep"]) != k],
                      ("champ", f"{CH}-n1"): lambda rows: rows + [Row(dict(next(r for r in rows if (r["scenario"], r["rep"]) == k)))]}
        rows, line, rr = self.both()
        self.assertEqual(rr, [])                                    # quarantined: never re-run (night 0's gap neither)
        self.assertIn("NOT ADOPTED: final incomplete (63 of 64 paired cells; 1 duplicate row), ambiguous 1", line)   # v3: apparatus


class V4GapThenBlowup(V4Base):
    def test_gap_on_night_0_blowup_on_night_1_is_ambiguous_and_not_rerun(self):
        """Fable's blow-up form: the night-0 gap is apparatus, the night-1 blow-up ambiguous; the cell is ambiguous.
        S2 re-runs the night-0 gap once (an apparatus fact); the blow-up night is never re-run; still ambiguous."""
        from stage.tests.test_static_complete_v3 import real_row
        c = self.cells[8]
        k = (c["scenario"], c["rep"])
        blow = Row(real_row(self.tmp, c, "blowup"))
        self.extra = {("seed", SE): lambda rows: [r for r in rows if (r["scenario"], r["rep"]) != k],
                      ("seed", f"{SE}-n1"): lambda rows: [blow if (r["scenario"], r["rep"]) == k else r for r in rows]}
        self.run_final()
        self.assertEqual([(x["night"], x["cells"]) for x in self.reruns()], [(0, [(k[0], k[1], c["seed"])])])
        self.assertIn("NOT ADOPTED: final incomplete (63 of 64 paired cells), ambiguous 1 |", self.seed_line())
        self.tearDown()
        self.setUp()
        self.extra = {("seed", SE): lambda rows: [r for r in rows if (r["scenario"], r["rep"]) != k],
                      ("seed", f"{SE}-n1"): lambda rows: [blow if (r["scenario"], r["rep"]) == k else r for r in rows]}
        self.run_final(off_completion=True)
        self.assertIn("NOT ADOPTED: final incomplete (63 of 64 paired cells), ambiguous 1 |", self.seed_line())   # v3: apparatus


class V4ExactTypesRaw(V4Base):
    def test_rep_075_or_false_on_night_1_is_never_complete_and_never_rerun(self):
        for bad in (0.75, False):
            c = self.cells[0]
            self.extra = {("champ", f"{CH}-n1"): lambda rows, b=bad: [Row(dict(r, rep=b)) if (r["scenario"], r["rep"]) == (c["scenario"], 0)
                                                                       else r for r in rows]}
            rows = self.run_final()
            line = self.seed_line()
            self.assertNotIn("Era 2 O 1.000", line, bad)            # v3: COMPLETE "Era 2 O 1.000" with S2 ON
            self.assertEqual(self.reruns(), [], bad)                # the displaced #0 is never repaired by a re-run
            self.assertIn("(63 of 64 paired cells; 1 malformed row), ambiguous 1", line, bad)
            self.tearDown()
            self.setUp()

    def test_raw_seed_80075_is_conflicting_and_not_rerun(self):
        c = self.cells[2]
        self.faults[("seed", 1, c["scenario"], 2)] = [{**lane_row(c, False, "infra: x"), "seed": c["seed"] + 0.75}]
        self.run_final()
        self.assertEqual(self.reruns(), [])
        self.assertIn("(63 of 64 paired cells; 1 conflicting row), ambiguous 1", self.seed_line())


class V4ExactTypesRerunRows(V4Base):
    """The re-run's rows (fresh, cached, resumed) through the same validator."""

    def setUp(self):
        super().setUp()
        self.c = self.cells[0]
        self.faults[("champ", 1, self.c["scenario"], 0)] = [False, True]   # night 1 invalid (apparatus); one re-run

    def tearDown(self):
        SCOMP._POINT = None
        super().tearDown()

    def batch(self):
        c = self.c
        return {"cells": [{"token": c["scenario"], "rep": 0, "seed_sha256": SCOMP._seed_sha(c["seed"])}]}

    def test_check_rows_refuses_every_coerced_identity(self):
        c, b = self.c, self.batch()
        good = {"scenario": c["scenario"], "rep": 0, "seed": c["seed"], "valid": True}
        self.assertEqual(list(SCOMP._check_rows([good], b, "t")), [(c["scenario"], 0)])
        for over in ({"rep": 0.5}, {"rep": False}, {"rep": 0.0}, {"rep": "0"}, {"seed": c["seed"] + 0.75},
                     {"seed": float(c["seed"])}, {"seed": str(c["seed"])}, {"scenario": None}):
            with self.assertRaises(SCOMP.CompletionError, msg=over):   # v3: rep 0.5 / false as #0, 800.75 as 800
                SCOMP._check_rows([{**good, **over}], b, "t")
        with self.assertRaises(SCOMP.CompletionError):
            SCOMP._seed_sha(800.75)
        with self.assertRaises(SCOMP.CompletionError):
            SCOMP._seed_sha(True)

    def test_fresh_rerun_rows_with_rep_false_are_refused(self):
        tok = self.c["scenario"]
        self.extra = {("champ", f"{CH}-n1-complete"): lambda rows: [Row(dict(r, rep=False)) if r["scenario"] == tok else r
                                                                   for r in rows]}
        with self.assertRaises(SCOMP.CompletionError) as cm:
            self.run_final()
        self.assertIn("no reserved cell", str(cm.exception))

    def test_cached_rerun_rows_with_a_fractional_seed_are_refused(self):
        self.run_final()
        p = self.run_dir / "rounds" / "champ" / "arms" / f"{CH}-n1-complete.json"
        rows = json.loads(p.read_text())
        rows[0]["seed"] = rows[0]["seed"] + 0.75
        p.write_text(json.dumps(rows))
        for t in (CH, SE):
            (self.run_dir / "evals" / f"{t}.json").unlink(missing_ok=True)
        with self.assertRaises(SCOMP.CompletionError) as cm:
            self.run_final()
        self.assertIn("another seed", str(cm.exception))

    def test_resumed_rerun_rows_with_rep_05_are_refused(self):
        def hit(point):
            if point == "after-launch-returned":
                SCOMP._POINT = None
                raise Killed(point)
        SCOMP._POINT = hit
        with self.assertRaises(Killed):
            self.run_final()
        rec = json.loads((self.run_dir / "heldout" / f"completion-{CH}.json").read_text())
        self.assertEqual(rec["batches"][0]["status"], "launching")
        p = self.run_dir / "rounds" / "champ" / "arms" / f"{CH}-n1-complete.json"
        rows = json.loads(p.read_text())
        rows[0]["rep"] = 0.5
        p.write_text(json.dumps(rows))
        with self.assertRaises(SCOMP.CompletionError):
            self.run_final()


if __name__ == "__main__":
    unittest.main()
