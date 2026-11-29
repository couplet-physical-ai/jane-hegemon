"""scripts/rehearse.py (D106 whole-generation rehearsal): path refusals, the stage table's exit rule, and its static
stages on lineage 9's real exam and seed (read-only)."""
from __future__ import annotations

import argparse
import importlib.util
import os
import shutil
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("rehearse", REPO / "scripts" / "rehearse.py")
RH = importlib.util.module_from_spec(spec)
spec.loader.exec_module(RH)
L9 = Path("/data/jane-hegemon/runs/lineage-9")


def args(out, **kw):
    a = dict(exam="pack/exams/lineage-9.json", seed_harness=str(L9 / "seed-harness"), seed_library=str(L9 / "seed-library"),
             out=str(out), repo=str(REPO), lanes_campaign=None, boxes=None, book=0, worker="t", lab_commit=None, cap=16,
             night_min=25, candidates=1, refarm_lanes=1, refarm_cap=8, max_min=10, carry=None, champion_repeat=False,
             allow_start_library=False, stage=None, resume=False, min_lanes=3, wait_lanes=0, no_live_operator_files=True,
             nights=1)
    a.update(kw)
    return argparse.Namespace(**a)


class Refusals(unittest.TestCase):
    def test_out_under_runs_vault_sealed(self):
        for bad in ("/data/jane-hegemon/runs/rehearse-x", "/data/jane-hegemon/vault/x", "/data/jane-hegemon/sealed/x",
                    "/data/jane-hegemon/driver/x"):
            r = RH.Rehearsal(args(bad))
            with self.assertRaises(SystemExit):
                r.preflight()
            self.assertFalse(Path(bad).exists())

    def test_seed_under_vault(self):
        with tempfile.TemporaryDirectory() as td:
            r = RH.Rehearsal(args(Path(td) / "o", seed_library="/data/jane-hegemon/vault/lib"))
            with self.assertRaises(SystemExit):
                r.preflight()


class FarmIdempotent(unittest.TestCase):
    def test_farm_twice_with_the_core_absent(self):
        """farm() runs once per stage; with no hegemon core on the host (CI, a sandboxed HOME) its 'hegemon' link dangles,
        and the second call must keep it, not fail with FileExistsError (the scripts suite's known red until 03:3xZ Nov 29)."""
        with tempfile.TemporaryDirectory() as td:
            old = RH.CORE
            RH.CORE = Path(td) / "absent" / "hegemon" / "core" / "cli.ts"
            try:
                r = RH.Rehearsal(args(Path(td) / "o"))
                f1 = r.farm()
                f2 = r.farm()
                self.assertEqual(f1, f2)
                self.assertTrue((f2 / "hegemon").is_symlink())
                self.assertEqual(os.readlink(f2 / "hegemon"), str(RH.CORE.resolve().parent.parent))
                self.assertEqual((f2 / "jh").resolve(), REPO.resolve())
            finally:
                RH.CORE = old


class TableRule(unittest.TestCase):
    def test_exit_rule(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td)
            r = RH.Rehearsal(args(out))
            r.table = RH.Table(out)
            r.table.put("preflight", "real", "ok", 1, True)
            r.table.put("refarm", "D83", "the exam has no first-time block", 0, None, {"reason": "no first_time"})
            self.assertEqual(r.report(), 0)                    # a skip with its reason is not a failure
            r.table.put("core", "x", "no lanes", 0, None)      # a skip without a reason is
            self.assertEqual(r.report(), 1)
            r.table.put("core", "x", "ran", 3, True)
            r.table.put("gen0-day", "x", "0 cells", 0, False)  # an empty result is a FAIL row
            self.assertEqual(r.report(), 1)
            self.assertIn("| gen0-day |", (out / "TABLE.md").read_text())

    def test_a_requested_stage_without_a_row_fails(self):
        with tempfile.TemporaryDirectory() as td:
            r = RH.Rehearsal(args(Path(td)))
            r.table = RH.Table(Path(td))
            r.table.put("conformance-g0", "real", "ok", 1, True)
            r.requested = ["conformance-g0", "core"]
            self.assertEqual(r.report(), 1)
            self.assertIn("| core | requested | FAIL: DID NOT RUN", (Path(td) / "TABLE.md").read_text())

    def test_night_gate_without_a_night_is_a_fail_row(self):
        with tempfile.TemporaryDirectory() as td:
            r = RH.Rehearsal(args(Path(td)))
            r.table = RH.Table(Path(td))
            r.night_gate()
            self.assertIs(r.table.get("night-gate")["ok"], False)

    def test_substitution_first_line(self):
        with tempfile.TemporaryDirectory() as td:
            r = RH.Rehearsal(args(Path(td), lab_commit="0c2757a"))
            r.table = RH.Table(Path(td))
            r.table.put("preflight", "real", "ok", 1, True)
            r.report()
            first = (Path(td) / "TABLE.md").read_text().splitlines()[0]
            self.assertTrue(first.startswith("lab substituted 0c2757a for b069f37"))


@unittest.skipUnless(L9.joinpath("seed-library").is_dir() and shutil.which("node"), "needs lineage 9's seed and node")
class StaticStagesOnLineage9(unittest.TestCase):
    def test_required_and_usetime(self):
        with tempfile.TemporaryDirectory(dir="/data/jane-hegemon/scratch") as td:
            r = RH.Rehearsal(args(Path(td) / "o"))
            r.preflight()
            r.required()
            row = r.table.get("required")
            self.assertTrue(row["ok"], row)
            self.assertIn("required candidates: none", row["result"])
            self.assertTrue((Path(td) / "o" / "libs" / "rounds").is_dir())          # outs in scratch,
            self.assertTrue((Path(td) / "o" / "libs" / "base-r1").is_symlink() or
                            not Path("/data/jane-hegemon/libs/base-r1").exists())   # inputs read as the lineage reads them


if __name__ == "__main__":
    os.environ.setdefault("OMP_NUM_THREADS", "2")
    unittest.main()
