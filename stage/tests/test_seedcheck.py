"""stage/seedcheck.py (D40): the pre-freeze seed-overlap check on a fake run root."""
from __future__ import annotations

import contextlib
import io
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from stage import seedcheck as S

REPO = Path(__file__).resolve().parents[2]
L1 = json.loads((REPO / "pack" / "exam.json").read_text())
L2 = json.loads((REPO / "pack" / "exams" / "lineage-2.json").read_text())
L3 = json.loads((REPO / "pack" / "exams" / "lineage-3.json").read_text())


class SeedCheck(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jh-seedcheck-"))
        self.root = self.tmp / "root"
        (self.root / "runs").mkdir(parents=True)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def exam(self, e: dict, name="lineage-3.json") -> Path:
        p = self.tmp / name
        p.write_text(json.dumps(e))
        return p

    def main(self, *argv) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = S.main([*argv, "--root", str(self.root)])
        return rc, out.getvalue(), err.getvalue()

    def test_exam_seeds_of_every_lineage(self):
        e1 = S.exam_seeds(L1)
        self.assertEqual(e1["dev-off"], {960000, 960001, 960002})
        self.assertEqual(e1["guard"], {961000, 961001, 961002})
        e2 = S.exam_seeds(L2)
        self.assertEqual(len(e2["dev-off"]), 168)
        self.assertEqual({s % 20 for s in e2["dev-off"] | e2["guard"]}, {0, 1, 2, 3})
        e3 = S.exam_seeds(L3)
        self.assertEqual((len(e3["dev-off"]), len(e3["dev-on"]), len(e3["guard"])), (182, 42, 84))
        self.assertTrue(e3["dev-on"] <= e3["dev-off"])
        self.assertFalse((e3["dev-off"] | e3["guard"]) & (e1["dev-off"] | e1["guard"] | e2["dev-off"] | e2["guard"]))

    def test_scan_reads_scalars_lists_and_jsonl_and_skips_tool_seeds(self):
        d = self.root / "runs" / "x"
        d.mkdir()
        (d / "a.json").write_text(json.dumps({"rows": [{"seed": 960004}, {"cell_seed": 960005}], "rng": {"seed": 7}}))
        (d / "b.jsonl").write_text('{"event": "arm", "seed":960006}\n{"seeds": [960007, 961004]}\n')
        (d / "c.json").write_text(json.dumps({"held": {"tok": {"seeds": [970001, 970002]}}}, indent=1))
        (d / "notes.txt").write_text('"seed": 960008\n')
        self.assertEqual(S.scan_dir(d), {960004, 960005, 960006, 960007, 961004, 970001, 970002})

    def test_overlap_fails_with_counts_per_source_and_clean_passes(self):
        x = self.exam(L3)
        (self.root / "runs" / "dress-l3").mkdir()
        (self.root / "runs" / "dress-l3" / "rows.json").write_text(json.dumps([{"seed": 960000}, {"seed": 960021}]))
        rc, out, _ = self.main("--exam", str(x), "--lineage", "3")
        self.assertEqual(rc, 0, out)
        self.assertIn("seed check: PASS", out)
        used = json.loads((self.root / "seeds" / "used.json").read_text())
        self.assertEqual(used["sources"]["runs/dress-l3"]["seeds"], [960000, 960021])
        # 960024 = P4a/nominal/hard (cell 1) dev rep 0 of lineage 3 (960004 + 20); 961004 = its first guard seed
        (self.root / "runs" / "dress-l3" / "rows.json").write_text(json.dumps([{"seed": 960024}, {"seed": 961004}]))
        rc, out, err = self.main("--exam", str(x), "--lineage", "3")
        self.assertEqual(rc, 1)
        self.assertRegex(out, r"runs/dress-l3 +used +2 +overlap 2  <-- OVERLAP")
        self.assertIn("seed check: FAIL (1 source(s) overlap", err)

    def test_own_run_dir_is_not_history(self):
        (self.root / "runs" / "lineage-3").mkdir()
        (self.root / "runs" / "lineage-3" / "rows.json").write_text(json.dumps([{"seed": 960004}]))
        rc, out, _ = self.main("--exam", str(self.exam(L3)), "--lineage", "3")
        self.assertEqual(rc, 0, out)
        self.assertNotIn("runs/lineage-3", out)
        self.assertIn("runs/lineage-3", self.main("--exam", str(self.exam(L3)), "--lineage", "4")[1])

    def test_an_earlier_exams_seeds_overlap(self):
        # lineage 3 at lineage 2's seed bases (the old copy the dress rehearsal ran) collides with lineage 2's exam
        e = {**L3, "seeds": {**L3["seeds"], "dev_base": 960000, "guard_base": 961000},
             "seed_scheme": {"kind": "per-cell", "stride": 20}}
        rc, out, _ = self.main("--exam", str(self.exam(e)), "--lineage", "3")
        self.assertEqual(rc, 1)
        self.assertRegex(out, r"lineage-2 exam \(pack/exams/lineage-2.json\) dev-off +used +168 +overlap 126")   # 14 x 1 + 28 x 4 of the 6 reps

    def test_seeds_the_frozen_compiler_refuses_fail(self):
        # dev 980000 / guard 981000 lie outside stage/exam.py's dev / guard ranges (also after D81's pages 963000-965999
        # and D99 note 2's 966000-968999, and above the held-out block): every arm would die at compile time
        e = {**L3, "seeds": {**L3["seeds"], "dev_base": 980000, "guard_base": 981000},
             "seed_scheme": {"kind": "per-cell", "stride": 20}}
        rc, _, err = self.main("--exam", str(self.exam(e)), "--lineage", "3")
        self.assertEqual(rc, 1)
        self.assertIn("refused by the frozen compiler", err)

    def test_reserved_smoke_offsets_are_refused_for_a_lineage(self):
        # D41: +16..+19 of every block are smoke / test offsets; a lineage that owns or lands on them fails the freeze
        e = {**L3, "seeds": {**L3["seeds"], "dev_base": 960016, "guard_base": 961004},
             "seed_scheme": {"kind": "per-cell", "stride": 20, "owned": {"dev": [16, 19], "guard": [4, 7]}},
             "dev_reps": {**L3["dev_reps"], "default": 4}}
        rc, _, err = self.main("--exam", str(self.exam(e)), "--lineage", "3")
        self.assertEqual(rc, 1)
        self.assertIn("reserved smoke/test (D41) offsets +16..+19", err)
        self.assertIn("seed(s) at the reserved", err)

    def test_skipped_without_seed_check(self):
        rc, out, _ = self.main("--exam", str(self.exam(L2, "lineage-2.json")), "--lineage", "2")
        self.assertEqual(rc, 0)
        self.assertIn("skipped", out)
        self.assertFalse((self.root / "seeds").exists())

    def test_scan_error_fails_closed(self):
        d = self.root / "runs" / "x"
        d.mkdir()
        bad = d / "rows.json"
        bad.write_text('{"seed": 960004}')
        bad.chmod(0)
        try:
            if bad.stat().st_mode & 0o444 or __import__("os").access(bad, __import__("os").R_OK):
                self.skipTest("running as a user that can read mode-000 files")
            rc, _, err = self.main("--exam", str(self.exam(L3)), "--lineage", "3")
            self.assertEqual(rc, 3)
            self.assertIn("scan error", err)
        finally:
            bad.chmod(0o644)


if __name__ == "__main__":
    unittest.main()
