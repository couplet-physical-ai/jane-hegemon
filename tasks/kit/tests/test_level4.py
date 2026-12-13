"""Kit realism level 4 (light and carton meshes): opt-in, only under its exam key, visual only; levels 1-3 unchanged.

The visual-only proof on composed stages (tasks.kit.realism.check at level 4) needs pxr and runs in the Orb venv; it
is exercised on a scratch copy of a level-2 task when pxr is importable and the lab tree is present.
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import tempfile
import unittest
from pathlib import Path

import tasks.kit as K
from tasks.kit import stage as KS
from tasks.kit.realism import level3 as L3
from tasks.kit.realism import level4 as L4
from ci import withheld as WH

ROOT = Path(__file__).resolve().parents[2]
LAB = Path("/data/jane-hegemon/lab/cb81121")
SETTING = """#usda 1.0
def Xform "World"
{
    def Xform "Lights"
    {
        def DomeLight "ambient"
        {
            float inputs:colorTemperature = 4000
            bool inputs:enableColorTemperature = 1
            float inputs:intensity = 0.03
        }

        def RectLight "troffer"
        {
            float inputs:colorTemperature = 4000
            bool inputs:enableColorTemperature = 1
            float inputs:intensity = 795.77
        }

        def DiskLight "exit_sign"
        {
            color3f inputs:color = (1, 0.2, 0.2)
            float inputs:intensity = 100
        }
    }
}
"""


def _iso(d: str, upto: int = 4) -> Path:
    iso = Path(d) / "isaac"
    iso.mkdir()
    names = ("setting.usda", "realism.usda", "realism3.usda", "realism4.usda")[:upto]
    for n in names:
        (iso / n).write_text(SETTING if n == "setting.usda" else "#usda 1.0\n")
    return iso


class KeyTest(unittest.TestCase):
    def test_key_format_and_files(self):
        self.assertRegex(L4.key(), re.compile(r"^kit4-[0-9a-f]{8}$"))
        self.assertIn("level3.py", L4.KEY_FILES)      # the layer under it is part of what the key names
        self.assertIn("assets4/manifest.json", L4.KEY_FILES)

    def test_assets_match_their_manifest(self):
        WH.require_withheld(WH.CARTONS, "the NVIDIA-licensed carton assets (fetched by the realism prep)")
        self.assertEqual(L4.verify_assets(), [])
        m = L4.manifest()["files"]
        for r in m:
            self.assertTrue(r.get("licence"), r["file"])
            self.assertTrue(r.get("source_url"), r["file"])
        for site, h in L4.SITE_HDRI.items():
            self.assertTrue(any(r["file"] == f"hdri/{h}_1k.hdr" for r in m), site)

    def test_exam_accepts_level3_and_level4_keys_only(self):
        from stage.round import exam_kit_dressing
        self.assertEqual(exam_kit_dressing({"tasks_kit": {"dressing": L4.key()}}), L4.key())
        self.assertEqual(exam_kit_dressing({"tasks_kit": {"dressing": L3.key()}}), L3.key())
        with self.assertRaises(ValueError):
            exam_kit_dressing({"tasks_kit": {"dressing": "kit4-00000000"}})

    def test_task_key(self):
        self.assertIsNone(L4.task_key({"dressing_level": 2, "realism": {"l3_key": "a", "l4_key": "b"}}))
        self.assertEqual(L4.task_key({"dressing_level": 3, "realism": {"l3_key": "a", "l4_key": "b"}}), "a")
        self.assertEqual(L4.task_key({"dressing_level": 4, "realism": {"l3_key": "a", "l4_key": "b"}}), "b")


class SublayerTest(unittest.TestCase):
    def test_level4_needs_its_key(self):
        with tempfile.TemporaryDirectory() as d:
            iso = _iso(d)
            s = iso / "setting.usda"
            t = {"id": "T999", "dressing_level": 4, "realism": {"l3_key": "kit3-abcdef01", "l4_key": "kit4-abcdef01"}}
            for kit in (None, {}, {"dressing": "kit3-abcdef01"}, {"dressing": "kit4-00000000"}):
                with self.assertRaises(ValueError):
                    KS.sublayers(t, s, kit)
            lines = KS.sublayers(t, s, {"dressing": "kit4-abcdef01"}).splitlines()
            self.assertEqual([x.strip() for x in lines], [f"@{(iso / n).resolve()}@," for n in
                                                          ("realism4.usda", "realism3.usda", "realism.usda")]
                             + [f"@{s.resolve()}@"])

    def test_level4_needs_its_layer(self):
        with tempfile.TemporaryDirectory() as d:
            iso = _iso(d, upto=3)
            with self.assertRaises(ValueError):
                KS.sublayers({"id": "T999", "dressing_level": 4, "realism": {"l4_key": "k"}}, iso / "setting.usda",
                             {"dressing": "k"})

    def test_level3_unchanged(self):
        with tempfile.TemporaryDirectory() as d:
            iso = _iso(d)
            s = iso / "setting.usda"
            t = {"id": "T999", "dressing_level": 3, "realism": {"l3_key": "kit3-abcdef01", "l4_key": "kit4-abcdef01"}}
            lines = KS.sublayers(t, s, {"dressing": "kit3-abcdef01"}).splitlines()
            self.assertEqual(len(lines), 3)
            with self.assertRaises(ValueError):
                KS.sublayers(t, s, {"dressing": "kit4-abcdef01"})


class StageTextTest(unittest.TestCase):
    def setUp(self):
        if not (LAB / KS.LAB_STAGE).exists():
            self.skipTest("no lab tree")

    def _text(self, lvl: int, seed: int = 960016) -> str:
        with tempfile.TemporaryDirectory() as d:
            iso = _iso(d)
            t = {"id": "T999", "dressing_level": lvl, "realism": {"l3_key": "k3", "l4_key": "k4"}}
            kit = {"seed": seed, "layout": {"items": {}}, "dressing": {3: "k3", 4: "k4"}.get(lvl)}
            return KS.stage_text(t, iso / "setting.usda", kit, LAB).replace(d, "<d>")

    def test_levels_below_4_have_no_render_or_light_additions(self):
        for lvl in (1, 2, 3):
            txt = self._text(lvl)
            self.assertNotIn("rtx:ambientOcclusion", txt)
            self.assertNotIn("inputs:exposure", txt)

    def test_level4_render_settings_and_seed_variation(self):
        a, b = self._text(4, 960016), self._text(4, 960017)
        for k in L4.RENDER:
            self.assertIn(f'"{k}"', a)
        self.assertIn('"rtx:post:tonemap:fNumber"', a)        # the cameras' own settings stay
        self.assertEqual(a.count("inputs:exposure"), 2)       # troffer + exit sign, never the dome
        self.assertNotIn('over "ambient"', a)
        self.assertNotEqual(a, b)
        self.assertEqual(a, self._text(4, 960016))            # deterministic per seed

    def test_seed_variation_bounds(self):
        for seed in range(960000, 960040):
            for name, v in L4.seed_light_overs(SETTING, seed).items():
                self.assertLessEqual(abs(v["exposure"]), L4.EXP_MAX)
                self.assertLessEqual(abs(v["d_mired"]), L4.MIRED_MAX)
                if name == "troffer":
                    y = 0.2126 * v["color"][0] + 0.7152 * v["color"][1] + 0.0722 * v["color"][2]
                    self.assertAlmostEqual(y, 1.0, places=3)

    def test_render_keys_allowed(self):
        from veil.lighting import render_key_ok
        self.assertTrue(all(render_key_ok(k) for k in L4.render_settings()))
        self.assertFalse(any("expos" in k or "tonemap" in k or "histogram" in k for k in L4.RENDER))


class ColourTest(unittest.TestCase):
    def test_mired_tint(self):
        self.assertEqual(L4.mired_tint(4000.0, 0.0), (1.0, 1.0, 1.0))
        warm, cool = L4.mired_tint(4000.0, 8.0), L4.mired_tint(4000.0, -8.0)
        self.assertGreater(warm[0], 1.0)
        self.assertLess(warm[2], 1.0)
        self.assertLess(cool[0], 1.0)
        self.assertGreater(cool[2], 1.0)
        r, g, b = L4.blackbody_rgb(6500.0)
        self.assertLess(max(abs(r - 1), abs(b - 1)), 0.1)     # near the sRGB white point


class GeometryTest(unittest.TestCase):
    def setUp(self):
        try:
            import numpy  # noqa: F401
        except ImportError:
            self.skipTest("numpy not importable (run under the Orb venv)")

    def test_cartons_fill_the_unit_cube_z_up(self):
        import numpy as np
        WH.require_withheld(WH.CARTONS, "the NVIDIA-licensed carton assets (fetched by the realism prep)")
        protos = json.loads((L4.ASSETS / "cartons" / "protos.json").read_text())
        self.assertEqual(sorted(protos), sorted(L4.CARTONS))
        for k, p in protos.items():
            for flip in (False, True):
                P, N, cnt, idx, st = L4.carton_geometry(p, flip)
                np.testing.assert_allclose(P.min(0), [-0.5] * 3, atol=1e-6)
                np.testing.assert_allclose(P.max(0), [0.5] * 3, atol=1e-6)
                top = P[:, 2] >= 0.5 - 1e-6
                self.assertGreater(N[top][:, 2].mean(), 0.5, k)
                self.assertEqual(len(idx), 3 * len(cnt))
                self.assertEqual(len(st), len(P))

    def test_orb_comments(self):
        c = L4.orb_comments(ROOT / "T420")
        hit = [v for v in c.values() if "boxed" in v[0]]
        self.assertTrue(hit)
        self.assertTrue(all(v[2] == "box" and v[1] for v in hit))


class PinTest(unittest.TestCase):
    def test_level4_tasks_are_pinned_and_keyed(self):
        for td in K.task_dirs(ROOT):
            t = json.loads((td / "task.json").read_text())
            if int(t.get("dressing_level") or 1) != 4:   # level 5 (D79) is pinned by realism5 (test_level5)
                continue
            if WH.subtest_skip(self, WH.isaac_reason(td), task=td.name):
                continue
            self.assertEqual(L4.realism4_sha(td), (t.get("scene_sha256") or {}).get("realism4"), td.name)
            self.assertRegex((t.get("realism") or {}).get("l4_key") or "", r"^kit4-[0-9a-f]{8}$", td.name)


class VisualOnlyTest(unittest.TestCase):
    def test_composed_stages_level4(self):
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
                    and not t.get("dressing_local") and (t.get("realism") or {}).get("site") in L4.SITE_HDRI:
                src = td
                break
        if src is None:
            self.skipTest("no level-2 task of a level-4 site without local dressing in this checkout")
        from tasks.kit.realism.check import check_task
        with tempfile.TemporaryDirectory() as d:
            td = Path(d) / "tasks" / src.name
            shutil.copytree(src, td, ignore=shutil.ignore_patterns("build", "dressing", "__pycache__"))
            t = json.loads((td / "task.json").read_text())
            t["dressing_level"] = 3
            (td / "task.json").write_text(json.dumps(t, indent=1) + "\n")
            L3.pin(td, L3.build_task(td))
            t = json.loads((td / "task.json").read_text())
            t["dressing_level"] = 4
            (td / "task.json").write_text(json.dumps(t, indent=1) + "\n")
            rep = L4.build_task(td)
            L4.pin(td, rep)
            self.assertEqual(rep["key"], L4.key())
            again = hashlib.sha256((td / L4.LAYER4).read_bytes()).hexdigest()
            L4.build_task(td)                                  # deterministic
            self.assertEqual(again, L4.realism4_sha(td))
            r = check_task(td, LAB, Path(d) / "work")
        self.assertTrue(r["ok"], json.dumps(r, default=str)[:2000])
        self.assertEqual(r["level"], 4)


if __name__ == "__main__":
    unittest.main()
