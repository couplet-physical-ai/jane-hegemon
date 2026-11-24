"""D45: the exam key veil.camera_model ("usb-v2", lineage 3+) reaches every cell through stage/round.py exam_hooks: the
spec's floor.camera.model says usb-v2 and the hook is floor.escalation (which runs veil/camera2.py). Lineage-2 cells
and specs are byte-identical to before; an unknown model fails closed."""
from __future__ import annotations

import copy
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from stage import box as B
from stage import exam
from stage import round as R
from stage.tests.test_exam import FAM, fake_plan

REPO = Path(__file__).resolve().parents[2]
L2 = json.loads((REPO / "pack" / "exams" / "lineage-2.json").read_text())
L3 = json.loads((REPO / "pack" / "exams" / "lineage-3.json").read_text())


class CameraKey(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jh-cam-"))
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

    def test_lineage2_specs_byte_identical(self):
        before = json.dumps(self.specs, sort_keys=True)
        out = R.exam_hooks(L2, copy.deepcopy(self.specs))
        self.assertEqual(json.dumps(out, sort_keys=True), before)
        self.assertNotIn("camera_model", L2.get("veil") or {})
        self.assertIsNone(R.exam_camera_model(L2))
        self.assertTrue(all("camera" not in s["floor"] for s in out))
        self.assertEqual(B.job_mods({"cells": out}), [])

    def test_v2_key_reaches_every_cell(self):
        e = {**L3, "veil": {**(L3.get("veil") or {}), "camera_model": "usb-v2"}}
        out = R.exam_hooks(e, copy.deepcopy(self.specs))
        for s, s0 in zip(out, self.specs):
            self.assertEqual(s["floor"]["camera"], {"model": "usb-v2"})
            self.assertEqual(s["hooks"], [R.REPEAT_HOOK])
            rest = {k: v for k, v in s["floor"].items() if k != "camera"}
            self.assertEqual(rest, s0["floor"])   # nothing else in the cell changes
        self.assertEqual(B.job_mods({"cells": out}), ["floor.escalation"])
        # without the repeat trigger the key still brings the hook that runs v2
        e2 = {k: v for k, v in e.items() if k != "escalation_triggers"}
        self.assertEqual(R.exam_hooks(e2, copy.deepcopy(self.specs))[0]["hooks"], [R.REPEAT_HOOK])

    def test_imx678_key_reaches_every_cell(self):
        """D99 notes 10-11 (lineage 10+): veil.camera_model imx678-v1 reaches every cell the same way as usb-v2 (the
        hook floor.escalation runs veil/camera3.py once lineages/lineage-10/boundary.patch is applied)."""
        e = {**L3, "veil": {**(L3.get("veil") or {}), "camera_model": "imx678-v1"}}
        self.assertEqual(R.exam_camera_model(e), "imx678-v1")
        out = R.exam_hooks(e, copy.deepcopy(self.specs))
        for s, s0 in zip(out, self.specs):
            self.assertEqual(s["floor"]["camera"], {"model": "imx678-v1"})
            self.assertEqual(s["hooks"], [R.REPEAT_HOOK])
            self.assertEqual({k: v for k, v in s["floor"].items() if k != "camera"}, s0["floor"])
        e2 = {k: v for k, v in e.items() if k != "escalation_triggers"}
        self.assertEqual(R.exam_hooks(e2, copy.deepcopy(self.specs))[0]["hooks"], [R.REPEAT_HOOK])

    def test_lineage3_without_the_key_keeps_v1(self):
        e = {**L3, "veil": {k: v for k, v in (L3.get("veil") or {}).items() if k != "camera_model"}}
        out = R.exam_hooks(e, copy.deepcopy(self.specs))
        self.assertTrue(all("camera" not in s["floor"] for s in out))
        self.assertEqual(out[0]["hooks"], [R.REPEAT_HOOK])

    def test_explicit_v1_and_unknown_model(self):
        e = {**L2, "veil": {"camera_model": "usb-v1"}}
        self.assertEqual(json.dumps(R.exam_hooks(e, copy.deepcopy(self.specs)), sort_keys=True),
                         json.dumps(self.specs, sort_keys=True))
        with self.assertRaises(ValueError):
            R.exam_hooks({**L3, "veil": {"camera_model": "usb-v3"}}, self.specs)

    def test_first_time_specs_too(self):
        """A first-time spec (stage/ftexam.py: the frozen compiler's fields + ft_task / work_order) gets the key the
        same way: exam_hooks runs on every spec of a job in run_cells, known and first-time alike."""
        ft = copy.deepcopy(self.specs[0])
        ft["floor"].update({"scenario": "T301/nominal/reg", "ft_task": "T301", "work_order": "Please place the part."})
        e = {**L3, "veil": {"camera_model": "usb-v2"}}
        out = R.exam_hooks(e, [ft])[0]
        self.assertEqual((out["floor"]["camera"], out["hooks"], out["floor"]["ft_task"]),
                         ({"model": "usb-v2"}, [R.REPEAT_HOOK], "T301"))


if __name__ == "__main__":
    unittest.main()
