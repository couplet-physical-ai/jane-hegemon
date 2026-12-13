"""D54: the exam key veil.lab_lighting ("<name>-<sha8>", lineage 5+, over veil.lab_dressing) reaches every P4a cell
through stage/round.py exam_hooks as the spec's `lab_lighting`, and the lane then runs veil.lighting.batch. Lineage 2, 3
and 4 cells, specs and batch module are byte-identical to before; an unknown or mismatched layer, or a lighting key
without a dressing, fails closed."""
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
from veil import lighting as VL
from ci import withheld as WH

REPO = Path(__file__).resolve().parents[2]
EXAMS = {n: WH.exam(n) for n in (2, 3, 4)}
if not isinstance(EXAMS[4], WH.Withheld):
    EXAMS[4]["night"].pop("library", None)   # D56: lineage 4 runs Rust nights (night.library, Nov 19); these tests use Python fixtures: the "without" baseline drops it
LID = VL.layer_id("p4a")


class LightingKey(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jh-light-"))
        lab = self.tmp / "lab"
        (lab / "learning/chaos/v2").mkdir(parents=True)
        cells = [{"family": f, "scenario": s, "task": "P4a", "seeds": [910000]} for s, f in FAM.items()]
        (lab / "learning/chaos/v2/suite_cells.json").write_text(json.dumps({"meta": {}, "cells": cells}))
        lib = self.tmp / "lib"
        (lib / "library").mkdir(parents=True)
        (lib / "library/__init__.py").write_text("")
        (lib / "library/r1.py").write_text("# r1\n")
        cs = [{"scenario": "P4a/nominal/reg", "rep": 0, "seed": 960000},
              {"scenario": "P4a/v1:light_change/reg", "rep": 0, "seed": 960200},
              {"scenario": "P4a/v2:light_flicker/hard", "rep": 1, "seed": 960001}]
        self.specs = exam.compile_cells(cs, "dev", "dev-off", False, lab=lab, plan=fake_plan, library_pkg=lib)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _before(self, e: dict) -> list[dict]:
        """exam_hooks as it was before D54 (main at 08d4639): the dressing tag, then the hook rewrite."""
        from stage.exam import HOOK

        specs = copy.deepcopy(self.specs)
        dress = (e.get("veil") or {}).get("lab_dressing")
        if dress:
            specs = [{**s, "lab_dressing": dress} if s.get("task") in R.DRESSED_TASKS else s for s in specs]
        if "repeat_family" in (e.get("escalation_triggers") or ()):
            specs = [{**s, "hooks": [R.REPEAT_HOOK if h == HOOK else h for h in s.get("hooks") or []]} for s in specs]
        return specs

    def test_lineages_2_3_4_specs_and_batch_module_unchanged(self):
        for n, e in EXAMS.items():
            self.assertNotIn("lab_lighting", e.get("veil") or {})
            self.assertIsNone(R.exam_lab_lighting(e))
            out = R.exam_hooks(e, copy.deepcopy(self.specs))
            self.assertEqual(json.dumps(out, sort_keys=True), json.dumps(self._before(e), sort_keys=True), n)
            self.assertTrue(all("lab_lighting" not in s for s in out))
            want = LN.DRESSING_BATCH if (e.get("veil") or {}).get("lab_dressing") else "learning.eval.batch"
            self.assertEqual(LN.batch_module(out), want, n)
            lane = {"name": "jh-x", "run": "/home/ubuntu/jh/runs/x", "port": 8790, "specs": out, "episode_timeout": 3600,
                    "l2_on": False, "lab_commit": "cb81121", "expected_per_h": 10.0}
            self.assertIn(f"python -u -m {want} --plan", LN.launch_script(lane))
            self.assertNotIn("veil.lighting", LN.launch_script(lane))

    def test_key_reaches_every_p4a_cell_and_nothing_else_changes(self):
        l4 = EXAMS[4]
        e = {**l4, "veil": {**l4["veil"], "lab_lighting": LID}}
        base = R.exam_hooks(l4, copy.deepcopy(self.specs))
        out = R.exam_hooks(e, copy.deepcopy(self.specs))
        for s, s0 in zip(out, base):
            self.assertEqual(s["lab_lighting"], LID)
            self.assertEqual(s["lab_dressing"], l4["veil"]["lab_dressing"])
            self.assertEqual({k: v for k, v in s.items() if k != "lab_lighting"}, s0)   # chaos, hooks, floor, params
        self.assertEqual(LN.batch_module(out), LN.LIGHTING_BATCH)
        ft = {**copy.deepcopy(self.specs[0]), "task": "T301", "batch_module": "tasks.kit.batch"}
        mixed = R.exam_hooks(e, [ft, copy.deepcopy(self.specs[1])])
        self.assertNotIn("lab_lighting", mixed[0])
        self.assertNotIn("lab_dressing", mixed[0])
        self.assertEqual(mixed[1]["lab_lighting"], LID)
        self.assertEqual(LN.batch_module(mixed), LN.LIGHTING_BATCH)
        lane = {"name": "jh-x", "run": "/home/ubuntu/jh/runs/x", "port": 8790, "specs": out, "episode_timeout": 3600,
                "l2_on": False, "lab_commit": "cb81121", "expected_per_h": 10.0}
        self.assertIn("python -u -m veil.lighting.batch --plan", LN.launch_script(lane))

    def test_without_dressing_or_tampered_fails_closed(self):
        with self.assertRaises(ValueError):
            R.exam_hooks({**EXAMS[3], "veil": {"lab_lighting": LID}}, copy.deepcopy(self.specs))
        dress = EXAMS[4]["veil"]["lab_dressing"]
        for bad in ("p4a", "p4a-00000000", "nope-12345678"):
            with self.assertRaises(ValueError):
                R.exam_hooks({**EXAMS[4], "veil": {"lab_dressing": dress, "lab_lighting": bad}}, copy.deepcopy(self.specs))


if __name__ == "__main__":
    unittest.main()
