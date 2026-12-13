"""Kit realism level 6 (D87 trial 1: an authored NVIDIA prop as a non-box hero, over level 4): opt-in, only under its
exam key, visual only; levels 1-5 unchanged; a variant's level-4 part is its base task's.

The visual-only proof on composed stages (tasks.kit.realism.check at level 6) needs pxr and runs in the Orb venv; it is
exercised on T590 (D87 trial 1 arm S, a variant of T490) when pxr is importable and the lab tree is present.
"""
from __future__ import annotations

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
from tasks.kit.realism import level6 as L6
from tasks.kit.tests.test_level4 import LAB, SETTING
from ci import withheld as WH

ROOT = Path(__file__).resolve().parents[2]
HAVE_NP = importlib.util.find_spec("numpy") is not None
NAMES6 = ("setting.usda", "realism.usda", "realism3.usda", "realism4.usda", "realism5.usda", "realism6.usda")


def _iso(d: str, names=NAMES6) -> Path:
    iso = Path(d) / "isaac"
    iso.mkdir()
    for n in names:
        (iso / n).write_text(SETTING if n == "setting.usda" else "#usda 1.0\n")
    return iso


class KeyTest(unittest.TestCase):
    def test_key_format_and_files(self):
        self.assertRegex(L6.key(), re.compile(r"^kit6-[0-9a-f]{8}$"))
        for f in ("level6.py", "level5.py", "level4.py", "level3.py", "assets4/manifest.json", "assets5/manifest.json",
                  "assets6/manifest.json"):
            self.assertIn(f, L6.KEY_FILES)
        self.assertNotEqual(L6.key(), L5.key())

    def test_assets_match_their_manifests_with_provenance_and_licence(self):
        WH.require_withheld(WH.CARTONS, "the NVIDIA-licensed carton assets (fetched by the realism prep)")
        self.assertEqual(L6.verify_assets(), [])
        rows = L6.manifest()["files"]
        for r in rows:
            self.assertIn("CC BY 4.0", r.get("licence") or "", r["file"])
            self.assertTrue(r.get("source_url"), r["file"])
            self.assertRegex(r["sha256"], r"^[0-9a-f]{64}$")
        models = [r for r in rows if r["kind"] == "model"]
        self.assertTrue(models)
        for m in models:
            self.assertTrue(m["source_url"].startswith("https://omniverse-content-production.s3-us-west-2.amazonaws.com/"
                                                       "Assets/Isaac/6.1/Isaac/SimReady/"), m["model"])
            self.assertRegex(m["licence_sha256"], r"^[0-9a-f]{64}$")
            self.assertTrue((L6.ASSETS / m["file"]).exists())
        self.assertTrue((L6.ASSETS / "NOTICE.md").exists())

    def test_exam_accepts_level3_to_6_keys_only(self):
        from stage.round import exam_kit_dressing
        for k in (L3.key(), L4.key(), L5.key(), L6.key()):
            self.assertEqual(exam_kit_dressing({"tasks_kit": {"dressing": k}}), k)
        with self.assertRaises(ValueError):
            exam_kit_dressing({"tasks_kit": {"dressing": "kit6-00000000"}})

    def test_task_key(self):
        r = {"l3_key": "a", "l4_key": "b", "l5_key": "c", "l6_key": "d"}
        self.assertIsNone(L6.task_key({"dressing_level": 2, "realism": r}))
        for lvl, k in ((3, "a"), (4, "b"), (5, "c"), (6, "d")):
            self.assertEqual(L6.task_key({"dressing_level": lvl, "realism": r}), k)
            if lvl < 6:
                self.assertEqual(L6.task_key({"dressing_level": lvl, "realism": r}),
                                 L5.task_key({"dressing_level": lvl, "realism": r}))


class SublayerTest(unittest.TestCase):
    T = {"id": "T999", "dressing_level": 6, "realism": {"l3_key": "kit3-abcdef01", "l4_key": "kit4-abcdef01",
                                                         "l5_key": "kit5-abcdef01", "l6_key": "kit6-abcdef01"}}

    def test_level6_needs_its_key(self):
        with tempfile.TemporaryDirectory() as d:
            iso = _iso(d)
            s = iso / "setting.usda"
            for kit in (None, {}, {"dressing": "kit3-abcdef01"}, {"dressing": "kit4-abcdef01"},
                        {"dressing": "kit5-abcdef01"}, {"dressing": "kit6-0"}):
                with self.assertRaises(ValueError):
                    KS.sublayers(self.T, s, kit)
            lines = KS.sublayers(self.T, s, {"dressing": "kit6-abcdef01"}).splitlines()
            self.assertEqual([x.strip() for x in lines], [f"@{(iso / n).resolve()}@," for n in
                                                          ("realism6.usda", "realism3.usda", "realism.usda")]
                             + [f"@{s.resolve()}@"])    # level 6 stands in for level 4's layer

    def test_level6_needs_its_layer(self):
        with tempfile.TemporaryDirectory() as d:
            iso = _iso(d, ("setting.usda", "realism.usda", "realism3.usda", "realism4.usda", "realism5.usda"))
            with self.assertRaises(ValueError):
                KS.sublayers(self.T, iso / "setting.usda", {"dressing": "kit6-abcdef01"})

    def test_levels_3_to_5_unchanged(self):
        with tempfile.TemporaryDirectory() as d:
            iso = _iso(d)
            s = iso / "setting.usda"
            for lvl, k, n, layer in ((3, "kit3-abcdef01", 3, "realism3"), (4, "kit4-abcdef01", 4, "realism4"),
                                     (5, "kit5-abcdef01", 4, "realism5")):
                t = {**self.T, "dressing_level": lvl}
                lines = KS.sublayers(t, s, {"dressing": k}).splitlines()
                self.assertEqual(len(lines), n)
                self.assertIn(layer, lines[0])
                self.assertFalse(any("realism6" in x for x in lines))
                with self.assertRaises(ValueError):
                    KS.sublayers(t, s, {"dressing": "kit6-abcdef01"})

    def test_stage_text_level6_has_level4s_light(self):
        if not (LAB / KS.LAB_STAGE).exists():
            self.skipTest("no lab tree")
        with tempfile.TemporaryDirectory() as d:
            iso = _iso(d)
            kit = {"seed": 960016, "layout": {"items": {}}}
            a = KS.stage_text(self.T, iso / "setting.usda", {**kit, "dressing": "kit6-abcdef01"}, LAB)
            b = KS.stage_text({**self.T, "dressing_level": 4}, iso / "setting.usda", {**kit, "dressing": "kit4-abcdef01"}, LAB)
        for k in L4.RENDER:
            self.assertIn(f'"{k}"', a)
        self.assertEqual(a.replace("realism6", "realism4"), b)   # only the layer differs


class ChoiceTest(unittest.TestCase):
    def test_classify(self):
        self.assertEqual(L6.classify("fan box: white printed board box of a 70 mm cooling fan"), "fan")
        self.assertEqual(L6.classify("black 70 mm square fan with a grey hub"), "fan")
        self.assertEqual(L6.classify("ultrasonic cleaner"), "device")
        self.assertIsNone(L6.classify("foam kitting tray"))

    @unittest.skipUnless(HAVE_NP, "numpy not importable (run under the Orb venv)")
    def test_choose_least_distorted_then_name_then_turn(self):
        rows = [{"model": "b", "size_m": [0.2, 0.1, 0.05]}, {"model": "a", "size_m": [0.1, 0.2, 0.05]}]
        r, t, d = L6.choose(rows, [0.2, 0.1, 0.05])
        self.assertEqual((r["model"], t), ("a", 90))            # a at 90 and b at 0 tie at 0: a by name
        self.assertAlmostEqual(d, 0.0)
        self.assertIsNone(L6.choose(rows, [1.0, 0.01, 0.01]))
        lib = L6.models()
        r, t, d = L6.choose(lib["device"], [0.072, 0.072, 0.03])
        self.assertEqual(r["model"], "detector_thermal_fire_a01")
        self.assertLessEqual(d, 0.05)
        self.assertAlmostEqual(d, min(L5.distortion([0.072, 0.072, 0.03], r["size_m"], tt) for tt in L6.TURNS))

    def test_hero_names(self):
        self.assertEqual(L6.hero_names({"routine_cfg": {"target": {"name": "fan_box"}}}), ["fan_box"])
        self.assertEqual(L6.hero_names({"realism": {"l6_items": ["x", "y"]}, "routine_cfg": {"target": {"name": "z"}}}),
                         ["x", "y"])
        self.assertEqual(L6.hero_names({"realism": {"l6_items": {"x": "m"}}}), ["x"])
        t = json.loads((ROOT / "T590" / "task.json").read_text())
        self.assertEqual(t["realism"]["l6_items"], {"fan_box": "detector_thermal_fire_a01"})   # D87 addendum

    def test_variant_base(self):
        self.assertEqual(L6._base({"id": "T590", "variant_of": "T490"})["id"], "T490")
        self.assertEqual(L6._base({"id": "T590"})["id"], "T590")


class PinTest(unittest.TestCase):
    def test_level6_tasks_are_pinned_and_keyed_and_never_pool_entries(self):
        n = 0
        for td in K.task_dirs(ROOT):
            t = json.loads((td / "task.json").read_text())
            if int(t.get("dressing_level") or 1) < 6:
                continue
            n += 1
            if WH.subtest_skip(self, WH.isaac_reason(td), task=td.name):
                continue
            self.assertEqual(L6.realism6_sha(td), (t.get("scene_sha256") or {}).get("realism6"), td.name)
            self.assertRegex((t.get("realism") or {}).get("l6_key") or "", r"^kit6-[0-9a-f]{8}$", td.name)
            self.assertNotIn("pool", t, f"{td.name}: a level-6 trial arm is never a pool entry (D87)")
        self.assertGreaterEqual(n, 1)

    def test_t590_is_t490_but_the_hero(self):
        a, b = ROOT / "T490", ROOT / "T590"
        ta, tb = json.loads((a / "task.json").read_text()), json.loads((b / "task.json").read_text())
        self.assertEqual(tb["variant_of"], "T490")
        for k in ("setting", "lighting", "objects", "goal", "challenges", "conditions", "profiles", "backend", "layout",
                  "routine_cfg", "gt_cfg", "work_order", "station_label", "bench", "hero", "finishes", "dressing",
                  "dressing_local", "horizon_s", "episode_timeout_s"):
            self.assertEqual(ta[k], tb[k], k)
        for k in ("mjcf", "usd", "isaac", "realism", "realism_maps", "realism3"):
            self.assertEqual(ta["scene_sha256"][k], tb["scene_sha256"][k], k)
        for rel in ("isaac/setting.usda", "isaac/realism.usda", "isaac/realism3.usda", "scene.orb"):
            if rel.startswith("isaac/") and WH.subtest_skip(self, WH.isaac_reason(a, dressed_only=False), rel=rel):
                continue
            self.assertEqual((a / rel).read_bytes(), (b / rel).read_bytes(), rel)


class TrialArmsTest(unittest.TestCase):
    def test_t591_is_t490_byte_for_byte(self):
        a, b = ROOT / "T490", ROOT / "T591"
        ta, tb = json.loads((a / "task.json").read_text()), json.loads((b / "task.json").read_text())
        self.assertEqual((tb["variant_of"], tb["trial"]["arm"]), ("T490", "B"))
        self.assertNotIn("pool", tb)
        drop = ("id", "variant_of", "trial", "validation", "pool", "routine", "gt")
        self.assertEqual({k: v for k, v in ta.items() if k not in drop}, {k: v for k, v in tb.items() if k not in drop})
        for k in ("routine", "gt"):
            self.assertEqual(tb[k], ta[k].replace("tasks.T490.", "tasks.T591."))
        for rel in ("isaac/setting.usda", "isaac/realism.usda", "isaac/realism3.usda", "isaac/realism4.usda", "scene.orb"):
            if rel.startswith("isaac/") and WH.subtest_skip(self, WH.isaac_reason(a, dressed_only=False), rel=rel):
                continue
            self.assertEqual((a / rel).read_bytes(), (b / rel).read_bytes(), rel)

    def test_arms_import_their_own_package(self):
        # the box bundle carries only the arm's package (stage.firsttime.bundle_tids): never point at T490's modules
        for tid in ("T590", "T591"):
            t = json.loads((ROOT / tid / "task.json").read_text())
            for k in ("routine", "gt"):
                self.assertTrue(t[k].startswith(f"tasks.{tid}."), (tid, k, t[k]))
                mod, attr = t[k].split(":")
                self.assertTrue((ROOT / tid / (mod.rsplit(".", 1)[1] + ".py")).exists())

    def test_arms_draw_the_base_tasks_layout(self):
        t490, t590, t591 = (K.load(ROOT / x) for x in ("T490", "T590", "T591"))
        for c in t490["conditions"]:
            for seed in (960016, 960037, 960079):
                self.assertEqual(K.layout(t490, c, seed), K.layout(t590, c, seed))
                self.assertEqual(K.layout(t490, c, seed), K.layout(t591, c, seed))
        self.assertNotEqual(K.layout(t490, "nominal", 960016), K.layout({**t490, "id": "T592"}, "nominal", 960016))

    def test_a_trial_arm_never_gets_a_pool(self):
        from tasks.validate import set_pool
        v = {"passed": True, "canary": {"vs_dressed": {"outcome": "pass"}}}
        self.assertEqual(set_pool({"id": "T999", "validation": v})["pool"], "ready")
        self.assertNotIn("pool", set_pool({"id": "T590", "trial": {"arm": "S"}, "validation": v, "pool": "ready"}))
        self.assertNotIn("pool", set_pool({"id": "T591", "trial": {"arm": "B"}, "validation": {"dropped": "x"}}))


class VisualOnlyTest(unittest.TestCase):
    def _need(self):
        try:
            import pxr  # noqa: F401
        except ImportError:
            self.skipTest("pxr not importable (run under the Orb venv)")
        if not LAB.exists():
            self.skipTest("no lab tree")

    def test_variant_layer_is_its_bases_level4_but_the_hero(self):
        self._need()
        r = L6.variant_diff(ROOT / "T590", ROOT / "T490")
        self.assertTrue(r["ok"], r)
        self.assertGreater(r["hero_specs_changed_or_added"], 0)

    def test_composed_stages_level6_and_rebuild(self):
        self._need()
        from tasks.kit.realism.check import check_task
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "tasks").mkdir()
            (Path(d) / "tasks" / "kit").symlink_to(ROOT / "kit")          # the layers reference the kit's assets
            for src in (ROOT / "T490", ROOT / "T590"):
                shutil.copytree(src, Path(d) / "tasks" / src.name, ignore=shutil.ignore_patterns("build", "dressing", "__pycache__"))
            td = Path(d) / "tasks" / "T590"
            rep = L6.build_task(td)                                    # deterministic: the committed layer again
            self.assertEqual(rep["key"], L6.key())
            self.assertEqual(rep["sha256"], L6.realism6_sha(ROOT / "T590"))
            self.assertEqual(rep["level4_as"], "T490")
            self.assertEqual([h["model"] for h in rep["hero"]["items"]], ["detector_thermal_fire_a01"])
            r = check_task(td, LAB, Path(d) / "work")
        self.assertTrue(r["ok"], json.dumps(r, default=str)[:2000])
        self.assertEqual(r["level"], 6)
        for c in r["conditions"].values():
            self.assertEqual(c["fit6"]["heroes"], 1)
            self.assertEqual(c["fit6"]["n_violations"], 0)


class CheckCatchesTest(unittest.TestCase):
    def test_added_paths(self):
        from tasks.kit.realism.check import _added_ok, _l6_added
        self.assertTrue(_l6_added("/World/Props/fan_box/l6_visual_0/geom_1"))
        self.assertFalse(_l6_added("/World/Setting/bench/l6_visual_3"))      # level 6 adds only beside task items
        self.assertFalse(_added_ok("/World/Props/fan_box/l6_visual_0", 5))   # level 5 never allows l6_ prims
        self.assertTrue(_added_ok("/World/Props/fan_box/l6_visual_0", 6))
        self.assertTrue(_added_ok("/World/Props/bottle/l5_visual_0", 5))
        self.assertFalse(_added_ok("/World/Props/bottle/l5_visual_0", 4))

    def test_fit6_catches_a_visible_item_visual(self):
        try:
            from pxr import Sdf, Usd, UsdGeom  # noqa: F401
        except ImportError:
            self.skipTest("pxr not importable (run under the Orb venv)")
        from tasks.kit.realism.check import fit6
        with tempfile.TemporaryDirectory() as d:
            def stage(name, hide):
                st = Usd.Stage.CreateNew(str(Path(d) / name))
                UsdGeom.Xform.Define(st, "/World/Props/item")
                for v in ("visual_0", "visual_1"):
                    m = UsdGeom.Mesh.Define(st, f"/World/Props/item/{v}")
                    m.CreatePointsAttr([(-0.5, -0.5, -0.5), (0.5, 0.5, 0.5), (0.5, -0.5, 0.5), (-0.5, 0.5, -0.5)])
                    m.AddScaleOp().Set((0.072, 0.072, 0.03))
                    if hide and (v == "visual_0" or hide == "all"):
                        m.CreateVisibilityAttr("invisible")
                c = UsdGeom.Cube.Define(st, "/World/Props/item/collision")
                c.CreateSizeAttr(1.0)
                from pxr import UsdPhysics
                UsdPhysics.CollisionAPI.Apply(c.GetPrim())
                c.AddScaleOp().Set((0.072, 0.072, 0.03))
                if hide:
                    x = UsdGeom.Xform.Define(st, "/World/Props/item/l6_visual_0")
                    x.GetPrim().SetCustomDataByKey("exowatt:kit6", {"model": "m", "turn": 0, "replaces": "visual_0"})
                    g = UsdGeom.Mesh.Define(st, "/World/Props/item/l6_visual_0/geom_0")
                    g.CreatePointsAttr([(-0.036, -0.036, -0.015), (0.036, 0.036, 0.015)])
                st.Save()
                return str(Path(d) / name)
            plain = stage("a.usda", None)
            self.assertEqual(fit6(plain, stage("b.usda", "all"))["n_violations"], 0)
            self.assertEqual(fit6(plain, stage("c.usda", "body"))["n_violations"], 1)     # the band still shows


if __name__ == "__main__":
    unittest.main()
