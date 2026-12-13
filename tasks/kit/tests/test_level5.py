"""Kit realism level 5 (D79: real item meshes over level 4): opt-in, only under its exam key, visual only; levels 1-4
unchanged.

The visual-only proof on composed stages (tasks.kit.realism.check at level 5) needs pxr and runs in the Orb venv; it is
exercised on a scratch copy of a level-2 task when pxr is importable and the lab tree is present.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import math
import re
import shutil
import tempfile
import unittest
from pathlib import Path

import tasks.kit as K
from tasks.kit import stage as KS
from tasks.kit.realism import level3 as L3
from tasks.kit.realism import level4 as L4
from tasks.kit.realism import level5 as L5
from tasks.kit.tests.test_level4 import LAB, SETTING
from ci import withheld as WH

ROOT = Path(__file__).resolve().parents[2]
HAVE_NP = importlib.util.find_spec("numpy") is not None


def _iso(d: str, names=("setting.usda", "realism.usda", "realism3.usda", "realism4.usda", "realism5.usda")) -> Path:
    iso = Path(d) / "isaac"
    iso.mkdir()
    for n in names:
        (iso / n).write_text(SETTING if n == "setting.usda" else "#usda 1.0\n")
    return iso


class KeyTest(unittest.TestCase):
    def test_key_format_and_files(self):
        self.assertRegex(L5.key(), re.compile(r"^kit5-[0-9a-f]{8}$"))
        for f in ("level4.py", "level3.py", "assets4/manifest.json", "assets5/manifest.json"):
            self.assertIn(f, L5.KEY_FILES)

    def test_assets_match_their_manifests_with_provenance(self):
        WH.require_withheld(WH.CARTONS, "the NVIDIA-licensed carton assets (fetched by the realism prep)")
        self.assertEqual(L5.verify_assets(), [])
        rows = L5.manifest()["files"]
        for r in rows:
            self.assertTrue(r.get("licence"), r["file"])
            self.assertTrue(r.get("source_url"), r["file"])
            self.assertRegex(r["sha256"], r"^[0-9a-f]{64}$")
        for site, h in L5.SITE_HDRI5.items():
            self.assertNotIn(site, L4.SITE_HDRI)               # level 5 adds sites, never re-lights level 4's
            self.assertTrue(any(r["file"] == f"hdri/{h}_1k.hdr" for r in rows), site)
        lib = L5.models()
        for cls, _ in L5.CLASSES:
            self.assertIn(cls, lib, cls)
        for cls, ms in lib.items():
            for m in ms:
                for k in ("diff", "rough", "normal", "detail"):
                    self.assertTrue((L5.ASSETS / "models" / m["model"] / f"{k}.jpg").exists(), (m["model"], k))

    def test_exam_accepts_level3_4_5_keys_only(self):
        from stage.round import exam_kit_dressing
        for k in (L3.key(), L4.key(), L5.key()):
            self.assertEqual(exam_kit_dressing({"tasks_kit": {"dressing": k}}), k)
        with self.assertRaises(ValueError):
            exam_kit_dressing({"tasks_kit": {"dressing": "kit5-00000000"}})

    def test_task_key(self):
        r = {"l3_key": "a", "l4_key": "b", "l5_key": "c"}
        self.assertIsNone(L5.task_key({"dressing_level": 2, "realism": r}))
        self.assertEqual(L5.task_key({"dressing_level": 3, "realism": r}), "a")
        self.assertEqual(L5.task_key({"dressing_level": 4, "realism": r}), "b")
        self.assertEqual(L5.task_key({"dressing_level": 5, "realism": r}), "c")


class SublayerTest(unittest.TestCase):
    T = {"id": "T999", "dressing_level": 5, "realism": {"l3_key": "kit3-abcdef01", "l4_key": "kit4-abcdef01",
                                                         "l5_key": "kit5-abcdef01"}}

    def test_level5_needs_its_key(self):
        with tempfile.TemporaryDirectory() as d:
            iso = _iso(d)
            s = iso / "setting.usda"
            for kit in (None, {}, {"dressing": "kit3-abcdef01"}, {"dressing": "kit4-abcdef01"}, {"dressing": "kit5-0"}):
                with self.assertRaises(ValueError):
                    KS.sublayers(self.T, s, kit)
            lines = KS.sublayers(self.T, s, {"dressing": "kit5-abcdef01"}).splitlines()
            self.assertEqual([x.strip() for x in lines], [f"@{(iso / n).resolve()}@," for n in
                                                          ("realism5.usda", "realism3.usda", "realism.usda")]
                             + [f"@{s.resolve()}@"])    # level 5 stands in for level 4's layer

    def test_level5_needs_its_layer_not_level4s(self):
        with tempfile.TemporaryDirectory() as d:
            iso = _iso(d, ("setting.usda", "realism.usda", "realism3.usda", "realism4.usda"))
            with self.assertRaises(ValueError):
                KS.sublayers(self.T, iso / "setting.usda", {"dressing": "kit5-abcdef01"})
        with tempfile.TemporaryDirectory() as d:
            iso = _iso(d, ("setting.usda", "realism.usda", "realism3.usda", "realism5.usda"))
            self.assertEqual(len(KS.sublayers(self.T, iso / "setting.usda", {"dressing": "kit5-abcdef01"}).splitlines()), 4)

    def test_levels_3_and_4_unchanged(self):
        with tempfile.TemporaryDirectory() as d:
            iso = _iso(d)
            s = iso / "setting.usda"
            for lvl, k, n in ((3, "kit3-abcdef01", 3), (4, "kit4-abcdef01", 4)):
                t = {**self.T, "dressing_level": lvl}
                lines = KS.sublayers(t, s, {"dressing": k}).splitlines()
                self.assertEqual(len(lines), n)
                self.assertFalse(any("realism5" in x for x in lines))
                with self.assertRaises(ValueError):
                    KS.sublayers(t, s, {"dressing": "kit5-abcdef01"})

    def test_stage_text_level5_has_level4s_light(self):
        if not (LAB / KS.LAB_STAGE).exists():
            self.skipTest("no lab tree")
        with tempfile.TemporaryDirectory() as d:
            iso = _iso(d)
            kit = {"seed": 960016, "layout": {"items": {}}}
            a = KS.stage_text(self.T, iso / "setting.usda", {**kit, "dressing": "kit5-abcdef01"}, LAB)
            b = KS.stage_text({**self.T, "dressing_level": 4}, iso / "setting.usda", {**kit, "dressing": "kit4-abcdef01"}, LAB)
        for k in L4.RENDER:
            self.assertIn(f'"{k}"', a)
        self.assertEqual(a.count("inputs:exposure"), b.count("inputs:exposure"))


class ChoiceTest(unittest.TestCase):
    def test_classify(self):
        self.assertEqual(L5.classify("ultrasonic cleaner"), "device")
        self.assertEqual(L5.classify("hand sanitizer pump bottle"), "bottle")
        self.assertEqual(L5.classify("milk pitcher"), "jug")
        self.assertEqual(L5.classify("parts bin"), "bin")
        self.assertEqual(L5.classify("croissant / muffin"), "pastry")
        self.assertEqual(L5.classify("frame warmer"), "device")
        self.assertIsNone(L5.classify("tray riser"))          # a part of something else
        self.assertIsNone(L5.classify("sharps bin lid"))
        self.assertIsNone(L5.classify("lensmeter base"))
        self.assertIsNone(L5.classify("offcut in the bin"))
        self.assertIsNone(L5.classify("white laminate top"))
        self.assertEqual(L5.classify("coolant bottle 500 ml white HDPE with a blue cap", part_words=False), "bottle")

    @unittest.skipUnless(HAVE_NP, "numpy not importable (run under the Orb venv)")
    def test_distortion_and_turns(self):
        self.assertAlmostEqual(L5.distortion([0.2, 0.1, 0.1], [0.4, 0.2, 0.2], 0), 0.0)
        self.assertAlmostEqual(L5.distortion([0.1, 0.2, 0.1], [0.4, 0.2, 0.2], 90), 0.0)
        self.assertAlmostEqual(L5.distortion([0.1, 0.2, 0.1], [0.4, 0.2, 0.2], 0), math.log(4))

    @unittest.skipUnless(HAVE_NP, "numpy not importable (run under the Orb venv)")
    def test_choose_never_too_distorted_and_avoids_taken(self):
        rows = [{"model": "a", "size_m": [0.1, 0.1, 0.1]}, {"model": "b", "size_m": [0.1, 0.1, 0.12]}]
        self.assertIsNone(L5.choose(rows, [1.0, 0.1, 0.1], 0, set()))
        r, t = L5.choose(rows, [0.1, 0.1, 0.1], 0, set())
        self.assertIn(r["model"], ("a", "b"))
        taken = {(m, t) for m in ("a",) for t in L5.TURNS}
        for h in range(8):
            self.assertEqual(L5.choose(rows, [0.1, 0.1, 0.1], h, taken)[0]["model"], "b")


class PinTest(unittest.TestCase):
    def test_level5_tasks_are_pinned_and_keyed(self):
        for td in K.task_dirs(ROOT):
            t = json.loads((td / "task.json").read_text())
            if int(t.get("dressing_level") or 1) != 5:   # level 6 (D87) is pinned by realism6 (test_level6)
                continue
            self.assertEqual(L5.realism5_sha(td), (t.get("scene_sha256") or {}).get("realism5"), td.name)
            self.assertRegex((t.get("realism") or {}).get("l5_key") or "", r"^kit5-[0-9a-f]{8}$", td.name)


class VisualOnlyTest(unittest.TestCase):
    def test_composed_stages_level5(self):
        try:
            import pxr  # noqa: F401
        except ImportError:
            self.skipTest("pxr not importable (run under the Orb venv)")
        if not LAB.exists():
            self.skipTest("no lab tree")
        src = ROOT / "T437"
        if not (src / "isaac" / "realism.usda").exists():
            self.skipTest("T437's level-2 layer is not built in this checkout")
        from tasks.kit.realism.check import check_task
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "tasks").mkdir()
            (Path(d) / "tasks" / "kit").symlink_to(ROOT / "kit")          # the layers reference the kit's assets
            td = Path(d) / "tasks" / src.name
            shutil.copytree(src, td, ignore=shutil.ignore_patterns("build", "dressing", "__pycache__"))
            t = json.loads((td / "task.json").read_text())
            t["dressing_level"] = 3
            (td / "task.json").write_text(json.dumps(t, indent=1) + "\n")
            L3.pin(td, L3.build_task(td))
            t = json.loads((td / "task.json").read_text())
            t["dressing_level"] = 5
            (td / "task.json").write_text(json.dumps(t, indent=1) + "\n")
            rep = L5.build_task(td)
            L5.pin(td, rep)
            self.assertEqual(rep["key"], L5.key())
            self.assertGreaterEqual(len(rep["meshes"]["stock"]) + len(rep["meshes"]["items"]), 3)
            first = L5.realism5_sha(td)
            L5.build_task(td)                                  # deterministic
            self.assertEqual(first, L5.realism5_sha(td))
            r = check_task(td, LAB, Path(d) / "work")
        self.assertTrue(r["ok"], json.dumps(r, default=str)[:2000])
        self.assertEqual(r["level"], 5)
        for c in r["conditions"].values():
            self.assertGreaterEqual(c["fit5"]["meshes"], 3)
            self.assertEqual(c["fit5"]["n_violations"], 0)


class CheckCatchesTest(unittest.TestCase):
    def test_check_refuses_physics_on_an_added_prim(self):
        from tasks.kit.realism.check import _l5_added
        self.assertTrue(_l5_added("/World/Setting/bench/l5_visual_3/geom"))
        self.assertTrue(_l5_added("/World/Props/bottle/l5_visual_0"))
        self.assertFalse(_l5_added("/World/Setting/bench/visual_3"))
        self.assertFalse(_l5_added("/World/Bench/l5_x"))


if __name__ == "__main__":
    unittest.main()
