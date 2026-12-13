"""Kit realism level 3 (D66): opt-in, only under its exam key, render geometry only, and nothing below it changes.

The visual-only proof on composed stages (tasks.kit.realism.check at level 3) needs pxr and runs in the Orb venv; it
is exercised here on a scratch copy of a level-2 task when pxr is importable and the lab tree is present.
"""
from __future__ import annotations

import json
import re
import shutil
import tempfile
import unittest
from pathlib import Path

import tasks.kit as K
from tasks.kit import stage as KS
from tasks.kit.realism import level3 as L3
from ci import withheld as WH

ROOT = Path(__file__).resolve().parents[2]
LAB = Path("/data/jane-hegemon/lab/cb81121")


def _iso(d: str, l3: bool = True) -> Path:
    iso = Path(d) / "isaac"
    iso.mkdir()
    for n in ("setting.usda", "realism.usda") + (("realism3.usda",) if l3 else ()):
        (iso / n).write_text("#usda 1.0\n")
    return iso


class KeyTest(unittest.TestCase):
    def test_key_format(self):
        self.assertRegex(L3.key(), re.compile(r"^kit3-[0-9a-f]{8}$"))

    def test_exam_key_fails_closed(self):
        from stage.round import exam_kit_dressing
        self.assertIsNone(exam_kit_dressing({}))
        self.assertIsNone(exam_kit_dressing({"tasks_kit": {"restore_branch": True}}))
        self.assertEqual(exam_kit_dressing({"tasks_kit": {"dressing": L3.key()}}), L3.key())
        with self.assertRaises(ValueError):
            exam_kit_dressing({"tasks_kit": {"dressing": "kit3-00000000"}})

    def test_exam_hook_marks_kit_cells_only(self):
        from stage.round import kit_dressing
        specs = [{"task": "T420", "params": {"kit": {"layout": 1}}}, {"task": "P4a", "params": {"x": 1}}, {"task": "P4b"}]
        out = kit_dressing(specs, "kit3-abcdef01")
        self.assertEqual(out[0]["params"]["kit"], {"layout": 1, "dressing": "kit3-abcdef01"})
        self.assertEqual(out[1:], specs[1:])
        self.assertNotIn("dressing", specs[0]["params"]["kit"])   # input untouched


class SublayerTest(unittest.TestCase):
    def test_levels_1_and_2_ignore_the_key(self):
        with tempfile.TemporaryDirectory() as d:
            iso = _iso(d)
            s = iso / "setting.usda"
            for kit in (None, {}, {"dressing": L3.key()}):
                self.assertEqual(KS.sublayers({"id": "T999"}, s, kit), f"        @{s.resolve()}@")
                self.assertEqual(KS.sublayers({"id": "T999", "dressing_level": 2}, s, kit),
                                 f"        @{(iso / 'realism.usda').resolve()}@,\n        @{s.resolve()}@")

    def test_level3_needs_its_key(self):
        with tempfile.TemporaryDirectory() as d:
            iso = _iso(d)
            s = iso / "setting.usda"
            t = {"id": "T999", "dressing_level": 3, "realism": {"l3_key": "kit3-abcdef01"}}
            for kit in (None, {}, {"dressing": "kit3-00000000"}):
                with self.assertRaises(ValueError):
                    KS.sublayers(t, s, kit)
            with self.assertRaises(ValueError):   # a task built without a key never runs at level 3
                KS.sublayers({"id": "T999", "dressing_level": 3}, s, {"dressing": None})
            lines = KS.sublayers(t, s, {"dressing": "kit3-abcdef01"}).splitlines()
            self.assertEqual([x.strip() for x in lines], [f"@{(iso / 'realism3.usda').resolve()}@,",
                                                          f"@{(iso / 'realism.usda').resolve()}@,", f"@{s.resolve()}@"])

    def test_level3_needs_its_layer(self):
        with tempfile.TemporaryDirectory() as d:
            iso = _iso(d, l3=False)
            with self.assertRaises(ValueError):
                KS.sublayers({"id": "T999", "dressing_level": 3, "realism": {"l3_key": "k"}}, iso / "setting.usda",
                             {"dressing": "k"})


class GeometryTest(unittest.TestCase):
    def setUp(self):
        try:
            import numpy  # noqa: F401
        except ImportError:
            self.skipTest("numpy not importable (run under the Orb venv)")

    def test_rounded_box_stays_in_its_box(self):
        import numpy as np
        hm = np.array([0.2, 0.1, 0.125])
        r = L3.radius(2 * hm)
        self.assertAlmostEqual(r, L3.R_MAX)
        P, N, cnt, idx, fdir, fcls = L3.rounded_box(hm, r, L3.bands_for(2 * hm))
        self.assertTrue((np.abs(P) <= hm + 1e-9).all())
        np.testing.assert_allclose(np.abs(P).max(0), hm, atol=1e-9)       # the faces are where they were
        np.testing.assert_allclose(np.linalg.norm(N, axis=1), 1.0, atol=1e-9)
        self.assertEqual(len(idx), 4 * len(cnt))
        self.assertEqual(len(fcls), len(cnt))
        self.assertIn(1, fcls)                      # edge faces
        self.assertIn(2, fcls)                      # grime bands
        self.assertIn(0, fcls)                      # flat faces

    def test_radius_rule(self):
        self.assertAlmostEqual(L3.radius([0.002, 1, 1]), L3.R_MIN)
        self.assertAlmostEqual(L3.radius([0.008, 1, 1]), 0.002)
        self.assertAlmostEqual(L3.radius([0.5, 1, 1]), L3.R_MAX)
        self.assertEqual(L3.bands_for([0.01, 0.05, 1.0]), [])

    def test_box_frame(self):
        import numpy as np
        cube = np.array([[x, y, z] for x in (-0.5, 0.5) for y in (-0.5, 0.5) for z in (-0.5, 0.5)] * 3, float)
        c, h = L3.box_frame(cube)
        np.testing.assert_allclose(h, [0.5, 0.5, 0.5])
        self.assertIsNone(L3.box_frame(cube[:8]))


class PinTest(unittest.TestCase):
    def test_level3_tasks_are_pinned_and_keyed(self):
        for td in K.task_dirs(ROOT):
            t = json.loads((td / "task.json").read_text())
            if int(t.get("dressing_level") or 1) < 3 or WH.subtest_skip(self, WH.isaac_reason(td), task=td.name):
                continue
            self.assertEqual(L3.realism3_sha(td), (t.get("scene_sha256") or {}).get("realism3"), td.name)
            self.assertRegex((t.get("realism") or {}).get("l3_key") or "", r"^kit3-[0-9a-f]{8}$", td.name)


class VisualOnlyTest(unittest.TestCase):
    def test_composed_stages_level3(self):
        try:
            import pxr  # noqa: F401
        except ImportError:
            self.skipTest("pxr not importable (run under the Orb venv)")
        if not LAB.exists():
            self.skipTest("no lab tree")
        src = None
        for td in K.task_dirs(ROOT):
            t = json.loads((td / "task.json").read_text())
            if int(t.get("dressing_level") or 1) == 2 and (td / "isaac" / "realism.usda").exists() \
                    and not t.get("dressing_local"):
                src = td
                break
        if src is None:
            self.skipTest("no level-2 task without local dressing in this checkout")
        from tasks.kit.realism.check import check_task
        with tempfile.TemporaryDirectory() as d:
            td = Path(d) / "tasks" / src.name
            shutil.copytree(src, td, ignore=shutil.ignore_patterns("build", "dressing", "__pycache__"))
            t = json.loads((td / "task.json").read_text())
            t["dressing_level"] = 3
            (td / "task.json").write_text(json.dumps(t, indent=1) + "\n")
            rep = L3.build_task(td)
            L3.pin(td, rep)
            self.assertEqual(rep["key"], L3.key())
            r = check_task(td, LAB, Path(d) / "work")
        self.assertTrue(r["ok"], json.dumps(r, default=str)[:2000])
        self.assertEqual(r["level"], 3)


if __name__ == "__main__":
    unittest.main()
