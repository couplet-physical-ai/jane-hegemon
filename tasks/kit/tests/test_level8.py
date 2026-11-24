"""Dressing level 8 (D99 note 20, era2-render): level 7's scene with the sensor's linear response; stdlib only."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from tasks.kit import stage as KS
from tasks.kit.realism import level7, level8

LAB_CLD = ('#usda 1.0\n(\n    customLayerData = {\n        dictionary renderSettings = {\n'
           '            bool "rtx:post:histogram:enabled" = 0\n            double "rtx:post:tonemap:fNumber" = 5\n'
           '            int "rtx:post:tonemap:op" = 6\n        }\n    }\n)\n'
           'def PhysicsScene "PhysicsScene" (\n)\n{\n}\n')


def _lab(d: Path) -> Path:
    lab = d / "lab"
    (lab / "scenes" / "stage").mkdir(parents=True)
    (lab / KS.LAB_STAGE).write_text(LAB_CLD)
    return lab


class Level8(unittest.TestCase):
    def test_key(self):
        k = level8.key()
        self.assertRegex(k, r"^kit8-[0-9a-f]{8}$")
        self.assertNotEqual(k, level7.key())

    def test_one_setting_linear(self):
        self.assertEqual(level8.render_settings(), {"rtx:post:tonemap:op": 1})
        self.assertEqual(level8.LAB_SETTINGS, {"/" + k.replace(":", "/"): v for k, v in level8.RENDER.items()})
        self.assertEqual(level8.LAB_LOOK, "sensor-linear-v1")

    def test_apply_root(self):
        cld = KS._block(LAB_CLD, LAB_CLD.index("{", LAB_CLD.index("customLayerData")))
        out = level8.apply_root(cld)
        self.assertIn('int "rtx:post:tonemap:op" = 1', out)
        self.assertNotIn('int "rtx:post:tonemap:op" = 6', out)
        self.assertEqual(out.replace("op\" = 1", "op\" = 6"), cld)
        with self.assertRaises(ValueError):
            level8.apply_root(cld.replace('int "rtx:post:tonemap:op" = 6', ""))

    def test_stage_text_lower_levels_unchanged_level8_one_line(self):
        """Levels 1-3 never see level 8; at level 8 the episode text differs from level 7's by the one root line."""
        with tempfile.TemporaryDirectory() as d:
            lab = _lab(Path(d))
            iso = Path(d) / "isaac"
            iso.mkdir()
            for f in ("setting.usda", "realism.usda", "realism3.usda", "realism4.usda", "realism7.usda"):
                (iso / f).write_text("#usda 1.0\n")
            setting = iso / "setting.usda"
            kit = {"condition": "nominal", "seed": 1, "layout": {"items": {}, "lights": {}, "joints": {}}}
            t1 = {"id": "T999"}
            self.assertIn('"rtx:post:tonemap:op" = 6', KS.stage_text(t1, setting, kit, lab))
            rz = {"l7_key": "kit7-aaaaaaaa", "l8_key": "kit8-bbbbbbbb"}
            t7 = {"id": "T999", "dressing_level": 7, "realism": rz}
            t8 = {"id": "T999", "dressing_level": 8, "realism": rz}
            KS_level4_root = KS._level4_root
            try:   # isolate the level-4 merge (needs veil.lighting + a level-4 task); level 8 must not touch it
                KS._level4_root = lambda task, cld, st, seed: (cld, {})
                s7 = KS.stage_text(t7, setting, {**kit, "dressing": "kit7-aaaaaaaa"}, lab)
                s8 = KS.stage_text(t8, setting, {**kit, "dressing": "kit8-bbbbbbbb"}, lab)
            finally:
                KS._level4_root = KS_level4_root
            d8 = [ln for ln in s8.splitlines() if ln not in s7.splitlines()]
            d7 = [ln for ln in s7.splitlines() if ln not in s8.splitlines()]
            self.assertEqual([x.strip() for x in d8], ['int "rtx:post:tonemap:op" = 1'])
            self.assertEqual([x.strip() for x in d7], ['int "rtx:post:tonemap:op" = 6'])

    def test_sublayers_need_the_level8_key(self):
        with tempfile.TemporaryDirectory() as d:
            iso = Path(d) / "isaac"
            iso.mkdir()
            for f in ("setting.usda", "realism.usda", "realism3.usda", "realism4.usda", "realism7.usda"):
                (iso / f).write_text("#usda 1.0\n")
            t = {"id": "T999", "dressing_level": 8, "realism": {"l7_key": "kit7-aaaaaaaa", "l8_key": "kit8-bbbbbbbb"}}
            s8 = KS.sublayers(t, iso / "setting.usda", {"dressing": "kit8-bbbbbbbb"})
            s7 = KS.sublayers({**t, "dressing_level": 7}, iso / "setting.usda", {"dressing": "kit7-aaaaaaaa"})
            self.assertEqual(s7, s8)
            with self.assertRaises(ValueError):
                KS.sublayers(t, iso / "setting.usda", {"dressing": "kit7-aaaaaaaa"})
            self.assertEqual(level8.task_key(t), "kit8-bbbbbbbb")
            self.assertEqual(level8.task_key({**t, "dressing_level": 7}), "kit7-aaaaaaaa")

    def test_select_needs_level7(self):
        with tempfile.TemporaryDirectory() as d:
            td = Path(d) / "T999"
            td.mkdir()
            (td / "task.json").write_text(json.dumps({"id": "T999", "dressing_level": 4}))
            with self.assertRaises(SystemExit):
                level8.select(td)
            (td / "task.json").write_text(json.dumps({"id": "T999", "dressing_level": 7,
                                                      "realism": {"l7_key": "kit7-aaaaaaaa"}}))
            rep = level8.select(td)
            t = json.loads((td / "task.json").read_text())
            self.assertEqual((t["dressing_level"], t["realism"]["l8_key"]), (8, level8.key()))
            self.assertEqual(rep["l7_key"], "kit7-aaaaaaaa")


if __name__ == "__main__":
    unittest.main()
