"""D99 note 4: an era-2 night's README points Jane to reference/touch.md, the jane section of docs/concepts/touch.md
(night/touchdoc.py); an Era-1 night (lineage 8's exam) is exactly as before. Veil-clean.

    timeout 600 python3 -m unittest night.tests.test_touchdoc
"""
from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from night import run as R
from night import touchdoc as TD
from night.tests import test_night as TN
from veil import core

REPO = Path(__file__).resolve().parents[2]


class Doc(unittest.TestCase):
    def test_only_an_era2_exam_gets_it(self):
        for exam in (None, {}, {"era": 1}, {"era": "x"}, json.loads((REPO / "pack/exams/lineage-8.json").read_text())):
            self.assertIsNone(TD.for_exam(exam))
        d = TD.for_exam({"era": 2})
        ref = d["reference"][TD.REFERENCE]
        self.assertTrue(ref.startswith("## The wrist force reading and force moves"))
        self.assertNotIn("<!--", ref)
        for name in ("sup.touch.wrist_force(arm)", "left_wrist_force_n", "spiral_search", "ask_touch", "MoveUntilContact",
                     "Sensors::wrist(arm)"):
            self.assertIn(name, ref)
        self.assertIn(TD.REFERENCE, d["readme"])
        self.assertEqual(TD.for_exam({"era": 3})["readme"], d["readme"])

    def test_touch_record_adds_the_physics_section(self):
        """Lineage 12+ (exam touch_record): the reference gets "What the hand felt" (the physics block, the shift log's
        force lines) and the README a paragraph; without the key (lineage 11's exam) nothing changes."""
        base = TD.for_exam({"era": 2})
        self.assertEqual(TD.for_exam({"era": 2, "touch_record": False}), base)
        self.assertEqual(TD.for_exam({"era": 2, "touch_record": "yes"}), base)
        d = TD.for_exam({"era": 2, "touch_record": True})
        ref = d["reference"][TD.REFERENCE]
        self.assertTrue(ref.startswith(base["reference"][TD.REFERENCE]))
        self.assertNotIn("<!--", ref)
        for name in ("physics", "push_n", "side_n", "grip_ratio", "stiffness_n_per_mm", "gave_way", "load_change_n",
                     "wrist push", "touch <move>", "_last_touch"):
            self.assertIn(name, ref)
        self.assertTrue(d["readme"].startswith(base["readme"]))
        self.assertEqual(core.lint(d["readme"]), [])
        self.assertEqual(core.lint(ref), [])
        self.assertIsNone(TD.for_exam({"touch_record": True}))   # Era 1: nothing

    def test_veil_clean(self):
        d = TD.for_exam({"era": 2})
        self.assertEqual(core.lint(d["readme"]), [])
        self.assertEqual(core.lint(d["reference"][TD.REFERENCE]), [])

    def test_a_doc_without_its_section_is_an_error(self):
        with tempfile.TemporaryDirectory() as t:
            p = Path(t) / "touch.md"
            p.write_text("# no section\n")
            with self.assertRaises(ValueError):
                TD.for_exam({"era": 2}, doc=p)

    def test_run_reads_the_exam(self):
        with tempfile.TemporaryDirectory() as t:
            e8 = json.loads((REPO / "pack/exams/lineage-8.json").read_text())
            p = Path(t) / "exam.json"
            p.write_text(json.dumps(e8))
            with mock.patch.dict(os.environ, {"JH_EXAM": str(p)}):
                self.assertIsNone(R.touch_doc())
                p.write_text(json.dumps({**e8, "era": 2}))
                self.assertEqual(R.touch_doc(), TD.for_exam({"era": 2}))
            with mock.patch.dict(os.environ, {"JH_EXAM": str(Path(t) / "missing.json")}):
                self.assertIsNone(R.touch_doc())


class Night(TN.FakeNight):
    """A whole (fake) night under an era-2 exam and under lineage 8's: the workspace Jane reads."""

    def run_with(self, exam: dict):
        t = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, t, ignore_errors=True)
        p = t / "exam.json"
        p.write_text(json.dumps(exam))
        with mock.patch.dict(os.environ, {"JH_EXAM": str(p)}):
            res, evs, calls, tmp, rd = self.night("ship")
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        return res, rd / "night" / "workspace"

    def test_era2_night_has_the_reference_and_the_paragraph(self):
        e8 = json.loads((REPO / "pack/exams/lineage-8.json").read_text())
        res, ws = self.run_with({**e8, "era": 2})
        self.assertTrue(res["shipped"], res["ship_reason"])
        self.assertEqual((ws / "reference" / "touch.md").read_text(), TD.for_exam({"era": 2})["reference"][TD.REFERENCE])
        readme = (ws / "README.md").read_text()
        self.assertIn("**The wrist force reading.**", readme)
        res1, ws1 = self.run_with(e8)
        self.assertFalse((ws1 / "reference" / "touch.md").exists())
        readme1 = (ws1 / "README.md").read_text()
        self.assertNotIn("wrist force", readme1)
        clock = re.compile(r"\d{1,2}:\d{2}")   # the night's end time, minutes apart between the two nights
        self.assertEqual(clock.sub("", readme.replace(TD.README, "")), clock.sub("", readme1))

    # the inherited FakeNight tests run in test_night; not again here
    test_ships_a_winning_library = test_keeps_on_a_losing_rehearsal = test_keeps_when_the_test_fails = None
    test_keeps_on_a_partial_rehearsal = test_keeps_without_rehearsal = test_a_failed_night_cleans_up_and_raises = None
    test_ships_what_was_rehearsed = None


if __name__ == "__main__":
    unittest.main()
