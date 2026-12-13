"""D58: the exam key tasks_kit.restore_branch (lineage 4+) reaches every first-time kit cell through stage/round.py
exam_hooks as `params.kit.restore_branch`; P4a cells and every other field are untouched, and an exam without the key
(lineages 1-3, and lineage 4 until Hegemon adds it) leaves the specs exactly as before."""
from __future__ import annotations

import copy
import json
import unittest
from pathlib import Path

from stage import round as R
from stage.exam import HOOK
from ci import withheld as WH

REPO = Path(__file__).resolve().parents[2]
EXAMS = {n: WH.exam(n) for n in (2, 3, 4)}
if not isinstance(EXAMS[4], WH.Withheld):
    EXAMS[4]["night"].pop("library", None)   # D56: lineage 4 runs Rust nights (night.library, Nov 19); these tests use Python fixtures: the "without" baseline drops it


def specs() -> list[dict]:
    kit = {"tid": "T401", "condition": "v:tipped", "profile": "reg", "seed": 960036, "layout": {"items": {}}}
    ft = {"task": "T401", "seed": 960036, "batch_module": "tasks.kit.batch", "params": {"kit": kit}, "hooks": [HOOK],
          "floor": {"scenario": "T401/v:tipped/reg"}, "jev": {"mode": "jev"}}
    p4a = {"task": "P4a", "seed": 960000, "params": {"setup": "x"}, "hooks": [HOOK], "floor": {"scenario": "P4a/nominal/reg"}}
    return [ft, p4a]


def without_key(e: dict) -> dict:
    e = copy.deepcopy(e)
    (e.get("tasks_kit") or {}).pop("restore_branch", None)
    return e


class KitRestoreKey(unittest.TestCase):
    def test_no_key_leaves_specs_as_before(self):
        for n, e in EXAMS.items():
            e = without_key(e)
            self.assertFalse(R.exam_kit_restore(e), n)
            out = R.exam_hooks(e, specs())
            self.assertTrue(all("restore_branch" not in (s.get("params") or {}).get("kit", {}) for s in out), n)
            # what exam_hooks gave before D58: only the hook swap (lineage 3+) and the P4a dressing/lighting tags
            ref = specs()
            if "repeat_family" in (e.get("escalation_triggers") or ()) or R.exam_camera_model(e) == "usb-v2":
                ref = [{**s, "hooks": [R.REPEAT_HOOK if h == HOOK else h for h in s["hooks"]]} for s in ref]
            got = [{k: v for k, v in s.items() if k not in ("lab_dressing", "lab_lighting", "floor")} for s in out]
            want = [{k: v for k, v in s.items() if k != "floor"} for s in ref]
            self.assertEqual(json.dumps(got, sort_keys=True), json.dumps(want, sort_keys=True), n)
        # lineages 2 and 3 never carry the key
        for n in (2, 3):
            self.assertNotIn("tasks_kit", EXAMS[n])
        # lineage 4 carries it, pre-registered before its freeze (Hegemon, Nov 18)
        self.assertTrue(R.exam_kit_restore(EXAMS[4]))

    def test_key_reaches_every_kit_cell_and_nothing_else(self):
        for n in (3, 4):
            base = without_key(EXAMS[n])
            e = {**base, "tasks_kit": {"restore_branch": True}}
            self.assertTrue(R.exam_kit_restore(e))
            before = R.exam_hooks(base, specs())
            out = R.exam_hooks(e, specs())
            ft, p4a = out
            self.assertIs(ft["params"]["kit"]["restore_branch"], True)
            ft["params"]["kit"].pop("restore_branch")
            self.assertEqual(json.dumps(out, sort_keys=True), json.dumps(before, sort_keys=True), n)
        self.assertEqual(R.kit_restore([{"task": "P4a", "params": {}}]), [{"task": "P4a", "params": {}}])
        self.assertFalse(R.exam_kit_restore({"tasks_kit": {"restore_branch": False}}))
        self.assertFalse(R.exam_kit_restore({}))

    def test_input_specs_are_not_mutated(self):
        s = specs()
        snap = json.dumps(s, sort_keys=True)
        R.exam_hooks({"tasks_kit": {"restore_branch": True}}, s)
        self.assertEqual(json.dumps(s, sort_keys=True), snap)


if __name__ == "__main__":
    unittest.main()
