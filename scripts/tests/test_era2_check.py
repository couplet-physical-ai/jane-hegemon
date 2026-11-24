"""scripts/era2.py check-ready (scripts/era2_check.py): READY Era-2 tasks compile and dry-build at this checkout, and a
shared-kit change of the T914 kind (a kit path misreading a task's own settings: before a57dfc9 every T914 episode
raised KeyError 'y' in insertion.fit_of) is caught without a box.

    timeout 600 python3 -m unittest scripts.tests.test_era2_check
"""
from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path

from scripts import era2_check as EC

REPO = Path(__file__).resolve().parents[2]
LAB = EC.LAB_ROOT / "b069f37"
HAVE_BUILD = LAB.is_dir() and Path(EC.LAB_PYTHON).exists()

# the pre-a57dfc9 KeyedFit: fit() went through the insertion kit's keyed path with T914's own rib block as `key`
PRE_FIX = '''from tasks.kit import insertion as I
from tasks.kit.fits_routine import KeyedFit


class Routine(KeyedFit):
    def fit(self):
        return I.fit_of(self.fit_cfg())
'''


class ReadyList(unittest.TestCase):
    def test_ready_era2_lists_ready_family_tasks_only(self):
        r = EC.ready_era2(REPO / "tasks")
        self.assertIn("T911", r)
        self.assertNotIn("T912", r)   # dropped (canary)
        for t in r:
            tj = json.loads((REPO / "tasks" / t / "task.json").read_text())
            self.assertEqual(tj["pool"], "ready")
            self.assertNotIn(tj.get("family"), (None, 0))


@unittest.skipUnless(HAVE_BUILD, f"needs the lab tree {LAB} and the lab venv {EC.LAB_PYTHON}")
class DryBuild(unittest.TestCase):
    def test_current_t914_and_t911_pass(self):
        res = EC.check_ready(REPO / "tasks", None, "b069f37", ["T911", "T914"])
        self.assertTrue(res["ok"], EC.text(res))
        self.assertIn("fit", res["tasks"]["T914"]["build"]["called"])

    def test_a_t914_kind_kit_crash_is_caught(self):
        d = Path(tempfile.mkdtemp(prefix="era2-check-test-"))
        try:
            shutil.copytree(REPO / "tasks" / "T914", d / "T914")
            (d / "T914" / "routine.py").write_text(PRE_FIX)
            sw = EC.dry_build(["T914"], d, LAB)
            errs = sw["T914"]["errors"]
            self.assertTrue(any(e.startswith("fit: KeyError") for e in errs), errs)
        finally:
            shutil.rmtree(d, ignore_errors=True)



LAB_SRC = Path.home() / "src/physical-ai-lab"


@unittest.skipUnless((LAB_SRC / ".git").exists(), "needs the lab repo")
class LabPin(unittest.TestCase):
    def test_pin_moves_forward_only(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("era2_pin_t", REPO / "scripts" / "era2.py")
        E2 = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(E2)
        e = {"lab_commit": "cce64b7"}
        r = E2.set_lab_pin(e, "b069f37", "cce64b7", LAB_SRC)
        self.assertEqual(e["lab_commit"], "b069f37")
        self.assertEqual(r, {"from": "cce64b7", "to": "b069f37", "ancestor_checked": True})
        with self.assertRaises(SystemExit):
            E2.set_lab_pin({"lab_commit": "cce64b7"}, "cb81121", "cce64b7", LAB_SRC)   # older: refused


if __name__ == "__main__":
    unittest.main()
