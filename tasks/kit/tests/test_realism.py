"""Kit realism level 2 (D55): opt-in only, pinned, and the stage writer's level-1 output is unchanged.

The visual-only proof on composed stages (tasks.kit.realism.check, the D48 compare) needs pxr and runs in the Orb venv;
it is exercised here when pxr is importable.
"""
from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path

import tasks.kit as K
from tasks.kit import stage as KS
from ci import withheld as WH

ROOT = Path(__file__).resolve().parents[2]
LAB = Path("/data/jane-hegemon/lab/cb81121")


def _level2_tasks() -> list[Path]:
    return [d for d in K.task_dirs(ROOT) if int(json.loads((d / "task.json").read_text()).get("dressing_level") or 1) >= 2]


class SublayerTest(unittest.TestCase):
    def test_level1_is_the_setting_alone(self):
        setting = ROOT / "T302" / "isaac" / "setting.usda"
        for t in ({"id": "T302"}, {"id": "T302", "dressing_level": 1}, {"id": "T302", "dressing_level": None}):
            self.assertEqual(KS.sublayers(t, setting), f"        @{setting.resolve()}@")

    def test_level2_puts_realism_over_the_setting(self):
        with tempfile.TemporaryDirectory() as d:
            iso = Path(d) / "isaac"
            iso.mkdir()
            (iso / "setting.usda").write_text("#usda 1.0\n")
            with self.assertRaises(ValueError):
                KS.sublayers({"id": "T999", "dressing_level": 2}, iso / "setting.usda")
            (iso / "realism.usda").write_text("#usda 1.0\n")
            lines = KS.sublayers({"id": "T999", "dressing_level": 2}, iso / "setting.usda").splitlines()
            self.assertEqual(lines[0].strip(), f"@{(iso / 'realism.usda').resolve()}@,")
            self.assertEqual(lines[1].strip(), f"@{(iso / 'setting.usda').resolve()}@")


class PinTest(unittest.TestCase):
    def test_level2_tasks_are_pinned_and_checked(self):
        for td in _level2_tasks():
            t = K.load(td)
            self.assertTrue((t.get("realism") or {}).get("site"), td.name)
            if WH.subtest_skip(self, WH.isaac_reason(td), task=td.name):
                continue
            self.assertEqual(K.realism_sha(td), (t.get("scene_sha256") or {}).get("realism"), td.name)
            spec = K.base_episode(td, t["conditions"][0], t["profiles"][0], K.seed_for(t, t["conditions"][0], t["profiles"][0], 16))
            self.assertEqual(spec["task"], t["id"])

    def test_a_changed_layer_is_refused(self):
        tds = _level2_tasks()
        if not tds:
            self.skipTest("no level-2 task in this checkout")
        WH.require_withheld(tds[0] / "isaac", f"generated Isaac USD of {tds[0].name}")
        with tempfile.TemporaryDirectory() as d:
            td = Path(d) / tds[0].name
            shutil.copytree(tds[0], td, ignore=shutil.ignore_patterns("build", "dressing"))
            with open(td / "isaac" / "realism.usda", "a") as f:
                f.write("\n")
            t = K.load(td)
            with self.assertRaises(ValueError):
                K.base_episode(td, t["conditions"][0], t["profiles"][0], 960016)


class VisualOnlyTest(unittest.TestCase):
    def test_composed_stages(self):
        try:
            import pxr  # noqa: F401
        except ImportError:
            self.skipTest("pxr not importable (run under the Orb venv)")
        if not LAB.exists():
            self.skipTest("no lab tree")
        from tasks.kit.realism.check import check_task

        for td in _level2_tasks():
            with tempfile.TemporaryDirectory() as d:
                r = check_task(td, LAB, Path(d))
            self.assertTrue(r["ok"], json.dumps(r, default=str)[:2000])


if __name__ == "__main__":
    unittest.main()


class PrimNameTest(unittest.TestCase):
    """A setting with no dome or distant light gets walls named by side ('wall+x'): those must become valid prim names,
    and every name that was already valid (every committed layer's) must stay as it was."""

    def test_wall_sides_become_valid_names(self):
        from tasks.kit.realism.build import prim_name
        self.assertEqual(prim_name("wall+x"), "wall_px")
        self.assertEqual(prim_name("cove-y"), "cove_ny")
        self.assertEqual(prim_name("d_recept plate.1"), "d_recept_plate_1")

    def test_valid_names_unchanged(self):
        import re
        from tasks.kit.realism.build import prim_name
        for n in ("floor_tape", "bin_liner", "waste_bin", "Shelf_03", "wb_face", "d_recept_plate"):
            self.assertEqual(prim_name(n), n)
            self.assertRegex(prim_name(n), re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$"))
