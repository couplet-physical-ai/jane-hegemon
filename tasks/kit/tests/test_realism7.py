"""Kit realism level 7 (D99 notes 10-11, lineage 10): opt-in only under its own key, over level 4, and nothing a
level-2 to -6 task composes moves. The visual-only proof (level7 --check) and the in-place rebuild proof need pxr (the
Orb venv) and are run by `python3 -m tasks.kit.realism.level7 <TID> --check`."""
from __future__ import annotations

import json
import re
import shutil
import tempfile
import unittest
from pathlib import Path

import tasks.kit as K
from tasks.kit import stage as KS
from tasks.kit.realism import level4, level6, level7

ROOT = Path(__file__).resolve().parents[2]


class Level7KeyTest(unittest.TestCase):
    def test_key_shape_and_distinct(self):
        k = level7.key()
        self.assertRegex(k, r"^kit7-[0-9a-f]{8}$")
        self.assertNotEqual(k, level4.key())

    def test_task_key_falls_through_below_7(self):
        for t in ({"dressing_level": 4, "realism": {"l4_key": "kit4-x", "l7_key": "kit7-y"}},
                  {"dressing_level": 6, "realism": {"l6_key": "kit6-z"}}):
            self.assertEqual(level7.task_key(t), level6.task_key(t))
        self.assertEqual(level7.task_key({"dressing_level": 7, "realism": {"l4_key": "kit4-x", "l7_key": "kit7-y"}}),
                         "kit7-y")


class Level7SublayerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        (self.tmp / "isaac").mkdir()
        for f in ("setting.usda", "realism.usda", "realism3.usda", "realism4.usda", "realism7.usda"):
            (self.tmp / "isaac" / f).write_text("#usda 1.0\n")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_level7_over_level4_only_under_its_key(self):
        t = {"id": "TX", "dressing_level": 7, "realism": {"l3_key": "kit3-a", "l4_key": "kit4-b", "l7_key": "kit7-c"}}
        setting = self.tmp / "isaac" / "setting.usda"
        txt = KS.sublayers(t, setting, {"dressing": "kit7-c"})
        layers = re.findall(r"@([^@]+)@", txt)
        self.assertEqual([Path(x).name for x in layers],
                         ["realism7.usda", "realism4.usda", "realism3.usda", "realism.usda", "setting.usda"])
        with self.assertRaises(ValueError):
            KS.sublayers(t, setting, {"dressing": "kit4-b"})
        with self.assertRaises(ValueError):
            KS.sublayers(t, setting, None)

    def test_level4_unchanged_by_level7_files(self):
        t = {"id": "TX", "dressing_level": 4, "realism": {"l3_key": "kit3-a", "l4_key": "kit4-b", "l7_key": "kit7-c"}}
        setting = self.tmp / "isaac" / "setting.usda"
        txt = KS.sublayers(t, setting, {"dressing": "kit4-b"})
        self.assertNotIn("realism7", txt)


class NoMainTaskAtLevel7Test(unittest.TestCase):
    def test_no_committed_task_selects_level7(self):
        """Level 7 is a lineage-10 look: no task on main selects it until the 9->10 boundary rebuild."""
        for d in K.task_dirs(ROOT):
            t = json.loads((d / "task.json").read_text())
            self.assertNotEqual(int(t.get("dressing_level") or 1), 7, d.name)


if __name__ == "__main__":
    unittest.main()
