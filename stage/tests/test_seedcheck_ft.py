"""D44: stage/seedcheck.py keys first-time and graduated tasks by (task, seed); the sealed validation runs are scanned
for seeds only; P4a stays raw-seed. Synthetic tasks only."""
from __future__ import annotations

import io
import json
import shutil
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from stage import firsttime as FT
from stage import seedcheck as SC
from stage.tests import ftfakes
from stage.tests.test_firsttime import frozen_exam

REPO = Path(__file__).resolve().parents[2]


class FirstTimeSeedCheck(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="ft-seeds-"))
        self.tasks = ftfakes.make_tasks(self.tmp / "tasks", 6)
        self.dev = sorted(self.tasks)[:4]
        self.e = frozen_exam(self.tasks, self.dev)
        self.root = self.tmp / "root"
        (self.root / "runs" / "lineage-2").mkdir(parents=True)
        (self.root / "runs" / "lineage-2" / "rows.json").write_text(json.dumps([{"scenario": "P4a/nominal/reg", "seed": 960000}]))
        v = self.root / "sealed" / "ft-validate" / self.dev[0]
        v.mkdir(parents=True)
        (v / "rows.jsonl").write_text(json.dumps({"scenario": f"{self.dev[0]}/nominal/reg", "seed": 960016}) + "\n")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_fresh_by_task_seed_even_where_p4a_used_the_raw_seed(self):
        r = SC.ft_check(self.e, 3, self.root, REPO)
        self.assertEqual(r["n"], len(FT.dev_off_cells(self.e)))       # dev-on cells are dev-off rep 0 layouts
        self.assertEqual(sum(r["overlaps"].values()), 0)               # P4a's raw 960000 is another task's layout
        self.assertEqual(r["problems"], [])
        self.assertEqual(len(r["sources"][f"sealed/ft-validate/{self.dev[0]}"]), 1)

    def test_overlap_in_a_run_dir_and_at_validation_offsets(self):
        (self.root / "runs" / "probe").mkdir()
        (self.root / "runs" / "probe" / "x.json").write_text(json.dumps({"rows": [{"scenarioId": f"{self.dev[1]}/nominal/hard", "seed": 960021}]}))
        r = SC.ft_check(self.e, 3, self.root, REPO)
        self.assertEqual(r["overlaps"]["runs/probe"], 1)
        bad = json.loads(json.dumps(self.e))
        bad["first_time"]["reps"] = 18                                 # offsets +0..+17 reach +16..+19
        r = SC.ft_check(bad, 3, self.root, REPO)
        self.assertTrue(any("validation offsets" in p for p in r["problems"]))
        self.assertGreaterEqual(r["overlaps"][f"sealed/ft-validate/{self.dev[0]}"], 1)

    def test_main_reports_and_keeps_sealed_seeds_out_of_used_json(self):
        ex = self.tmp / "lineage-3.json"
        ex.write_text(json.dumps(self.e))
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            rc = SC.main(["--exam", str(ex), "--lineage", "3", "--root", str(self.root), "--used-out", str(self.tmp / "used.json")])
        self.assertEqual(rc, 0, err.getvalue())
        self.assertIn("keyed by (task, seed)", out.getvalue())
        used = json.loads((self.tmp / "used.json").read_text())
        self.assertEqual(used["first_time"]["sources"][f"sealed/ft-validate/{self.dev[0]}"], {"count": 1})

    def test_no_block_no_first_time_check(self):
        e = json.loads((REPO / "pack" / "exams" / "lineage-3.json").read_text())
        e.pop("first_time", None)                                      # lineage 3 is frozen with a block (D44/D47)
        self.assertEqual(SC.ft_check(e, 3, self.root, REPO), {})


if __name__ == "__main__":
    unittest.main()
