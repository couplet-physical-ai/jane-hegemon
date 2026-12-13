"""R2-AS4-S2 v5: the completion's blind projection is total on raw lane-cache entries
(council/reviews/astra-g4-static-completeness-v4.md, "One S2-only mismatch").

Astra read synthetic per-night JSON arm caches through the REAL stage.round.arm (no test double, no deserialization of
its own): 64 normal rows on every night, and on the first seed night one extra entry that is no row object. With S2 OFF
the final is "64 of 64 paired cells; 1 malformed row" with one integrity record; with S2 v4 ON, sealedcomplete._project
called `.get` on the entry (`null`, an array) and raised AttributeError before the validator: no seed eval, no
integrity record. v5: an entry that is no JSON object becomes a sentinel in the projection, its contents never read;
the raw entry stays untouched for S1's accounting, whose shared validator (SC.row_identity) calls it malformed.

Every case here goes through the real arm cache reader (stage.round.arm with its cache present; a lane launch would be
a failure: run_cells is replaced by a refusal) and must give, with S2 ON and OFF alike, the same committed rows, the
same line, the same integrity record and no re-run. `rows <case> <on|off>` prints the two arms' rows for the pack's
core test (pack/test/sealed-completion-v5.test.ts).
"""
from __future__ import annotations

import copy
import json
import sys
import unittest
from unittest import mock

from stage import round as R
from stage import sealedcomplete as SCOMP
from stage import staticcomplete as SC
from stage.tests.test_sealed_completion import NIGHTS, Base
from stage.tests.test_static_complete import CH, SE

# The non-row entries. Their contents are bait: the array holds a whole valid row of a released cell, the string is a
# released token, the number a released seed. None of it may be read as an identity, a seed or an outcome.
CASES = ("null", "array", "string", "number", "object")


def entry(case: str, rows: list[dict]):
    return {"null": None, "array": [copy.deepcopy(rows[0])], "string": rows[0]["scenario"], "number": rows[0]["seed"],
            "object": {}}[case]


def plain_row(c: dict) -> dict:
    return {"scenario": c["scenario"], "rep": c["rep"], "seed": c["seed"], "valid": True, "success": True,
            "strict": True, "usd": 0.0, "invalid_reason": None, "attempts": 2}


class V5RealArmCache(Base):
    """The two final held-out arms read their per-night lane rows from JSON arm caches through the real R.arm."""

    def write_caches(self, case: str | None):
        for cand, tag in (("champ", CH), ("seed", SE)):
            for k in range(NIGHTS):
                rows = [plain_row(c) for c in self.cells]
                if case is not None and cand == "seed" and k == 0:   # the first seed night: one extra raw entry
                    rows = rows + [entry(case, rows)]
                name = tag if k == 0 else f"{tag}-n{k}"
                (self.run_dir / "rounds" / cand / "arms" / f"{name}.json").write_text(json.dumps(rows))

    def no_launch(self, *a, **kw):
        raise AssertionError("a lane job was launched: every arm here is read from its cache")

    def run_real(self, case: str | None, on: bool) -> dict:
        """The final through the real _do_eval / do_eval and the REAL stage.round.arm (its cache reader)."""
        self.write_caches(case)
        self.manifest("on" if on else "off")
        out = {}
        env = {"JH_HELDOUT_TOKENS": "", "JH_FT_HELDOUT_TOKENS": "", "JH_SCORING_PLAN": "", "JH_REHEARSE_CAP": "",
               "JH_REHEARSE_OUT": ""}
        patches = [mock.patch.object(R, "EXAM", self.exam), mock.patch.dict("os.environ", env),
                   mock.patch.object(R, "heldout_cells", self.fake_heldout_cells),
                   mock.patch.object(R, "run_cells", self.no_launch),
                   mock.patch.object(SCOMP, "REPO", self.tmp / "repo")]
        for p in patches:
            p.start()
        try:
            self.assertEqual(R.arm.__module__, "stage.round")
            for tag, cand in ((CH, "champ"), (SE, "seed")):
                rows = R.do_eval(self.run_dir, cand, self.tmp, "heldout", tag, self.tmp / "scen.json", False)
                (self.run_dir / "evals" / f"{tag}.json").write_text(json.dumps(rows))
                out[tag] = rows
        finally:
            for p in reversed(patches):
                p.stop()
        return out

    def outcome(self, case: str, on: bool) -> dict:
        rows = self.run_real(case, on)
        se_eval = self.run_dir / "evals" / f"{SE}.json"
        ip = SC.integrity_path(self.run_dir, SE)
        o = {"rows": json.dumps(rows, sort_keys=True), "line": self.seed_line().split(": ", 1)[1],
             "seed_eval": se_eval.is_file(), "integrity": ip.read_text() if ip.is_file() else None,
             "champ_integrity": SC.integrity_path(self.run_dir, CH).is_file(),
             "events": [{k: v for k, v in e.items() if k not in ("t", "ts", "at", "time")}
                        for e in self.events("sealed-integrity")],
             "complete_caches": sorted(p.name for p in self.run_dir.glob("rounds/*/arms/*-complete.json")),
             "n_seed_rows": len(rows[SE])}
        if on:
            rec = json.loads((self.run_dir / "heldout" / f"completion-{SE}.json").read_text())
            self.assertEqual((rec["retries"], rec["launches"]), (0, 0), case)
        else:
            self.assertFalse((self.run_dir / "heldout" / f"completion-{SE}.json").exists(), case)
        return o

    def check_case(self, case: str):
        on = self.outcome(case, True)
        self.tearDown()
        self.setUp()
        off = self.outcome(case, False)
        self.assertEqual(on, off, f"{case}: S2 ON and OFF differ")          # v4: ON raised AttributeError in _project
        self.assertTrue(on["seed_eval"], case)
        self.assertIn("NOT ADOPTED: final incomplete (64 of 64 paired cells; 1 malformed row)", on["line"], case)
        self.assertIn("integrity events 1", on["line"], case)
        rec = json.loads(on["integrity"])
        self.assertEqual(rec["occurrences"], 1, case)
        ev = rec["events"][0]
        self.assertEqual((ev["kind"], ev["night"], ev["night_pos"], ev["occurrence"]), ("malformed", 0, 0, 1), case)
        self.assertEqual((ev["token"], ev["rep"]), (None, None), case)     # nothing of the entry is read or recorded
        self.assertFalse(on["champ_integrity"], case)
        self.assertEqual(len(on["events"]), 1, case)
        self.assertEqual(on["complete_caches"], [], case)                   # nothing to re-run: no re-run
        self.assertEqual(on["n_seed_rows"], 65, case)                       # 64 cells + ONE carrier
        return on

    def test_null_entry_on_the_first_seed_night(self):
        self.check_case("null")

    def test_array_entry_on_the_first_seed_night(self):
        self.check_case("array")

    def test_string_entry_on_the_first_seed_night(self):
        self.check_case("string")

    def test_number_entry_on_the_first_seed_night(self):
        self.check_case("number")

    def test_empty_object_entry_on_the_first_seed_night(self):
        o = self.check_case("object")
        self.assertIn("token is NoneType", o["integrity"])

    def test_non_object_entries_are_never_inspected_by_the_decision(self):
        """The projection reads nothing of a non-object entry: an entry that raises on every access is still the
        sentinel, and decide plans nothing on the clean night it sits in."""

        class Trap(list):
            def __getattribute__(self, k):
                if k in ("__class__",):
                    return object.__getattribute__(self, k)
                raise AssertionError(f"the projection read {k!r} of a non-object entry")

            def __iter__(self):
                raise AssertionError("the projection iterated a non-object entry")

            def __len__(self):
                raise AssertionError("the projection measured a non-object entry")

        per = [[plain_row(c) for c in self.cells] for _ in range(2)]
        per[0].append(Trap())
        self.assertEqual([len(p) for p in SCOMP.decide(self.cells, per)], [0, 0])
        self.assertIs(SCOMP._project(None), SCOMP.NOT_A_ROW)
        self.assertNotIsInstance(SCOMP.NOT_A_ROW, dict)
        self.assertEqual(SC.row_identity(SCOMP.NOT_A_ROW, SC.released(self.cells))[0], "malformed")

    def test_a_gap_beside_a_non_object_entry_is_still_rerun_once(self):
        """The sentinel names no token, so it displaces no cell: a genuine gap on the same night is re-run once (S2 ON),
        and the entry is still its one malformed occurrence."""
        self.write_caches("null")
        p = self.run_dir / "rounds" / "seed" / "arms" / f"{SE}.json"
        rows = json.loads(p.read_text())
        gone = rows.pop(3)
        p.write_text(json.dumps(rows))
        launched = []

        def rerun_cells(run, cand_id, phase, split, cells, *a, **kw):
            launched.append([(c["scenario"], c["rep"], c["seed"]) for c in cells])
            return [plain_row(c) for c in cells]

        self.manifest("on")
        env = {"JH_HELDOUT_TOKENS": "", "JH_FT_HELDOUT_TOKENS": "", "JH_SCORING_PLAN": "", "JH_REHEARSE_CAP": "",
               "JH_REHEARSE_OUT": ""}
        with mock.patch.object(R, "EXAM", self.exam), mock.patch.dict("os.environ", env), \
                mock.patch.object(R, "heldout_cells", self.fake_heldout_cells), \
                mock.patch.object(R, "run_cells", rerun_cells), mock.patch.object(SCOMP, "REPO", self.tmp / "repo"):
            for tag, cand in ((CH, "champ"), (SE, "seed")):
                rows = R.do_eval(self.run_dir, cand, self.tmp, "heldout", tag, self.tmp / "scen.json", False)
                (self.run_dir / "evals" / f"{tag}.json").write_text(json.dumps(rows))
        self.assertEqual(launched, [[(gone["scenario"], gone["rep"], gone["seed"])]])
        line = self.seed_line()
        self.assertIn("NOT ADOPTED: final incomplete (64 of 64 paired cells; 1 malformed row)", line)
        self.assertEqual(json.loads(SC.integrity_path(self.run_dir, SE).read_text())["occurrences"], 1)


    def test_a_resume_after_an_interruption_commits_null_and_array(self):
        """Fable (gate4-fable.md, S2 v4): v4's AttributeError repeats on every resume (a halt, which the council rule
        forbids). With the switch ON, a null / array entry beside a genuine gap on the first seed night: the process is
        killed right after the durable reservation, then resumed through the real arm cache reader. The resume
        launches the reserved re-run exactly once and commits "64 of 64 paired cells; 1 malformed row" with the
        integrity record (v4: AttributeError before the reservation, and again on the resume)."""
        from stage.tests.test_sealed_completion import Killed
        for case in ("null", "array"):
            self.write_caches(case)
            p = self.run_dir / "rounds" / "seed" / "arms" / f"{SE}.json"
            rows = json.loads(p.read_text())
            gone = rows.pop(3)
            p.write_text(json.dumps(rows))
            launched = []

            def rerun_cells(run, cand_id, phase, split, cells, *a, **kw):
                launched.append([(c["scenario"], c["rep"], c["seed"]) for c in cells])
                return [plain_row(c) for c in cells]

            def hit(point):
                if point == "after-reservation":
                    SCOMP._POINT = None
                    raise Killed(point)

            self.manifest("on")
            env = {"JH_HELDOUT_TOKENS": "", "JH_FT_HELDOUT_TOKENS": "", "JH_SCORING_PLAN": "", "JH_REHEARSE_CAP": "",
                   "JH_REHEARSE_OUT": ""}
            with mock.patch.object(R, "EXAM", self.exam), mock.patch.dict("os.environ", env), \
                    mock.patch.object(R, "heldout_cells", self.fake_heldout_cells), \
                    mock.patch.object(R, "run_cells", rerun_cells), mock.patch.object(SCOMP, "REPO", self.tmp / "repo"):
                try:
                    SCOMP._POINT = hit
                    with self.assertRaises(Killed, msg=case):   # v4: AttributeError in decide, before any reservation
                        for tag, cand in ((CH, "champ"), (SE, "seed")):
                            out = R.do_eval(self.run_dir, cand, self.tmp, "heldout", tag, self.tmp / "scen.json", False)
                            (self.run_dir / "evals" / f"{tag}.json").write_text(json.dumps(out))
                finally:
                    SCOMP._POINT = None
                self.assertEqual(launched, [], case)
                self.assertFalse((self.run_dir / "evals" / f"{SE}.json").exists(), case)
                for tag, cand in ((CH, "champ"), (SE, "seed")):   # the resume: the same final, the same caches
                    out = R.do_eval(self.run_dir, cand, self.tmp, "heldout", tag, self.tmp / "scen.json", False)
                    (self.run_dir / "evals" / f"{tag}.json").write_text(json.dumps(out))
            self.assertEqual(launched, [[(gone["scenario"], gone["rep"], gone["seed"])]], case)   # once, on the resume
            self.assertIn("NOT ADOPTED: final incomplete (64 of 64 paired cells; 1 malformed row)", self.seed_line(), case)
            rec = json.loads(SC.integrity_path(self.run_dir, SE).read_text())
            self.assertEqual((rec["occurrences"], rec["events"][0]["kind"]), (1, "malformed"), case)
            self.assertEqual(len(out), 65, case)
            self.tearDown()
            self.setUp()


def _rows_case(case: str, mode: str) -> dict:
    """The two arms' rows of one case through the real arm cache reader, for the pack's core test."""
    if case not in CASES or mode not in ("on", "off"):
        raise SystemExit(f"usage: rows {{{'|'.join(CASES)}}} {{on|off}}")
    t = V5RealArmCache("run_real")
    t.setUp()
    try:
        return t.run_real(case, mode == "on")
    finally:
        t.tearDown()


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "rows":
        import contextlib
        import io
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            out = _rows_case(sys.argv[2], sys.argv[3])
        sys.stdout.write(json.dumps(out))
    else:
        unittest.main()
