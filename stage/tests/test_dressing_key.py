"""D48: the exam key veil.lab_dressing ("<name>-<sha8>", lineage 4+) reaches every P4a cell through stage/round.py
exam_hooks as the spec's `lab_dressing`, and the lane then runs veil.dressing.batch. Lineage-2 and lineage-3 cells and
specs are byte-identical to before; an unknown or mismatched layer fails closed."""
from __future__ import annotations

import copy
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from stage import exam
from stage import lanes as LN
from stage import round as R
from stage.tests.test_exam import FAM, fake_plan
from veil import dressing as VD

REPO = Path(__file__).resolve().parents[2]
L2 = json.loads((REPO / "pack" / "exams" / "lineage-2.json").read_text())
L3 = json.loads((REPO / "pack" / "exams" / "lineage-3.json").read_text())
LID = VD.layer_id("p4a")


class DressingKey(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jh-dress-"))
        lab = self.tmp / "lab"
        (lab / "learning/chaos/v2").mkdir(parents=True)
        cells = [{"family": f, "scenario": s, "task": "P4a", "seeds": [910000]} for s, f in FAM.items()]
        (lab / "learning/chaos/v2/suite_cells.json").write_text(json.dumps({"meta": {}, "cells": cells}))
        lib = self.tmp / "lib"
        (lib / "library").mkdir(parents=True)
        (lib / "library/__init__.py").write_text("")
        (lib / "library/r1.py").write_text("# r1\n")
        cs = [{"scenario": "P4a/nominal/reg", "rep": 0, "seed": 960000},
              {"scenario": "P4a/v1:distractors_near/hard", "rep": 1, "seed": 960001}]
        self.specs = exam.compile_cells(cs, "dev", "dev-off", False, lab=lab, plan=fake_plan, library_pkg=lib)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_lineage2_and_lineage3_specs_byte_identical(self):
        from stage.exam import HOOK

        # what exam_hooks gave before D48: lineage 2 the compiler's specs, lineage 3 the same with the repeat hook (D32)
        before = {"L2": self.specs, "L3": [{**s, "hooks": [R.REPEAT_HOOK if h == HOOK else h for h in s["hooks"]]}
                                           for s in self.specs]}
        for name, e in (("L2", L2), ("L3", L3)):
            self.assertNotIn("lab_dressing", e.get("veil") or {})
            self.assertIsNone(R.exam_lab_dressing(e))
            out = R.exam_hooks(e, copy.deepcopy(self.specs))
            self.assertEqual(json.dumps(out, sort_keys=True), json.dumps(before[name], sort_keys=True), name)
            self.assertTrue(all("lab_dressing" not in s for s in out))
            self.assertEqual(LN.batch_module(out), "learning.eval.batch")
        # lineage 2 has no trigger and no camera key: its specs are exactly the compiler's
        self.assertEqual(json.dumps(R.exam_hooks(L2, copy.deepcopy(self.specs)), sort_keys=True),
                         json.dumps(self.specs, sort_keys=True))

    def test_key_reaches_every_p4a_cell_and_nothing_else_changes(self):
        e = {**L3, "veil": {**(L3.get("veil") or {}), "lab_dressing": LID}}
        base = R.exam_hooks(L3, copy.deepcopy(self.specs))
        out = R.exam_hooks(e, copy.deepcopy(self.specs))
        for s, s0 in zip(out, base):
            self.assertEqual(s["lab_dressing"], LID)
            self.assertEqual({k: v for k, v in s.items() if k != "lab_dressing"}, s0)   # hooks, floor, params: as before
        self.assertEqual(LN.batch_module(out), LN.DRESSING_BATCH)
        # mixed lane (a first-time kit spec + a dressed P4a spec): the dressing batch, which wraps the kit's
        ft = {**copy.deepcopy(self.specs[0]), "task": "T301", "batch_module": "tasks.kit.batch"}
        mixed = R.exam_hooks(e, [ft, copy.deepcopy(self.specs[1])])
        self.assertNotIn("lab_dressing", mixed[0])
        self.assertEqual(mixed[1]["lab_dressing"], LID)
        self.assertEqual(LN.batch_module(mixed), LN.DRESSING_BATCH)
        lane = {"name": "jh-x", "run": "/home/ubuntu/jh/runs/x", "port": 8790, "specs": out, "episode_timeout": 3600,
                "l2_on": False, "lab_commit": "cb81121", "expected_per_h": 10.0}
        self.assertIn("python -u -m veil.dressing.batch --plan", LN.launch_script(lane))
        self.assertIn("python -u -m learning.eval.batch --plan", LN.launch_script({**lane, "specs": base}))

    def test_unknown_or_tampered_layer_fails_closed(self):
        for bad in ("p4a", "p4a-00000000", "nope-12345678", "P4A-" + LID.split("-")[1]):
            with self.assertRaises(ValueError):
                R.exam_hooks({**L3, "veil": {"lab_dressing": bad}}, copy.deepcopy(self.specs))

    def test_unknown_batch_module_still_refused(self):
        with self.assertRaises(ValueError):
            LN.batch_module([{"batch_module": "x.y", "lab_dressing": LID}])


if __name__ == "__main__":
    unittest.main()
