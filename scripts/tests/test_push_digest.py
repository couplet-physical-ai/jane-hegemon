"""scripts/push_digest.py (push.sh's digest check): the ACTIVE lineage's digest from a fake runs dir, recomputed with a
fake core CLI (prints the digest it is told for the exam file it is given); match / MISMATCH / no active lineage.

    timeout 120 python3 -m unittest scripts.tests.test_push_digest
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "push_digest.py"
FAKE_CLI = """const fs = require("fs");
const e = JSON.parse(fs.readFileSync(process.env.JH_EXAM, "utf8"));
console.log(`pack jane: exam ${e.fake_digest} (dev 1, guard 1, held-out 1, reps 4)`);
"""


@unittest.skipUnless(shutil.which("node"), "needs node")
class PushDigest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jh-pd-"))
        self.runs, self.repo = self.tmp / "runs", self.tmp / "repo"
        (self.repo / "pack/exams").mkdir(parents=True)
        self.cli = self.tmp / "cli.cjs"
        self.cli.write_text(FAKE_CLI)
        for n, dig in ((8, "d87bbb958f745d2d"), (9, "3e916a01b933ca60")):
            (self.repo / f"pack/exams/lineage-{n}.json").write_text(json.dumps({"fake_digest": dig}))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def lineage(self, n, digest, started=True, ended=False):
        r = self.runs / f"lineage-{n}"
        r.mkdir(parents=True)
        (r / "ADOPTION-RULE.md").write_text(f"# Lineage {n}\nExam digest `{digest}` (pack `jane`)\n")
        if started:
            (r / "lineage.log").write_text("x\n")
        if ended:
            (r / "ended.json").write_text("{}")

    def run_(self, *args):
        env = {**os.environ, "HEGEMON_CORE": str(self.cli), "JH_RUNS": str(self.runs)}
        r = subprocess.run([sys.executable, str(SCRIPT), "--repo", str(self.repo), *args], capture_output=True,
                           text=True, env=env, timeout=120)
        return r.returncode, r.stdout.strip()

    def test_the_active_lineage_matches(self):
        self.lineage(8, "d87bbb958f745d2d", ended=True)
        self.lineage(9, "3e916a01b933ca60")
        self.lineage(10, "0000000000000000", started=False)   # frozen, not started: not active
        rc, out = self.run_()
        self.assertEqual(rc, 0, out)
        self.assertIn("lineage 9 (active) exam digest 3e916a01b933ca60: match", out)

    def test_a_moved_digest_is_a_mismatch(self):
        self.lineage(9, "3e916a01b933ca60")
        (self.repo / "pack/exams/lineage-9.json").write_text(json.dumps({"fake_digest": "1111111111111111"}))
        rc, out = self.run_()
        self.assertEqual(rc, 3)
        self.assertIn("MISMATCH", out)
        self.assertIn("tell Hegemon", out)

    def test_a_superseded_lineage_1_or_a_refreeze_is_not_active(self):
        self.lineage(1, "1111111111111111")                   # never ended (as the real lineage 1)
        self.lineage(8, "d87bbb958f745d2d", ended=True)
        (self.runs / "lineage-9").mkdir()                      # re-freezing: no ADOPTION-RULE.md for now
        rc, out = self.run_()
        self.assertEqual(rc, 0)
        self.assertIn("no active lineage", out)

    def test_no_active_lineage_no_check(self):
        self.lineage(8, "d87bbb958f745d2d", ended=True)
        rc, out = self.run_()
        self.assertEqual(rc, 0)
        self.assertIn("no active lineage", out)
        self.assertEqual(len(out.splitlines()), 1)

    def test_explicit_digest_without_exam_takes_the_active_lineage(self):
        self.lineage(9, "3e916a01b933ca60")
        rc, out = self.run_("--expect", "3e916a01b933ca60")
        self.assertEqual(rc, 0, out)
        self.assertIn("lineage-9 (given) exam digest 3e916a01b933ca60: match", out)
        rc, out = self.run_("--expect", "d87bbb958f745d2d")
        self.assertEqual(rc, 3)

    def test_explicit_digest_still_works(self):
        rc, out = self.run_("--expect", "d87bbb958f745d2d", "--exam", "lineage-8")
        self.assertEqual(rc, 0, out)
        self.assertIn("lineage-8 (given) exam digest d87bbb958f745d2d: match", out)


if __name__ == "__main__":
    unittest.main()
