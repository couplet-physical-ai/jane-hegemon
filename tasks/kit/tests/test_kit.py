"""The first-time task kit (tasks/kit), stdlib only: base_episode's contract, layouts, seeds, the per-episode stage
text, the lane's batch module and the bundle's task allowlist. No lab tree, no Isaac, no network."""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import tasks.kit as K
from tasks.kit import stage as KS
from ci import withheld as WH

ROOT = Path(__file__).resolve().parents[2]


FIXTURE = Path(__file__).resolve().parent / "fixture"     # T399: a test-only package (no scene, never shipped)


def tasks_with_package() -> list[Path]:
    """The repo's task packages plus the fixture (CI has the fixture even before any task is committed)."""
    return [d for d in K.task_dirs(ROOT) + K.task_dirs(FIXTURE) if not is_dyn(d)]


def is_dyn(td: Path) -> bool:
    """An L13 DYNAMICS package (kind dynamics): no setting layer, no routine; tasks/kit/tests/test_dyn.py covers it."""
    return K.load(td).get("kind") == "dynamics"


class BaseEpisode(unittest.TestCase):
    def test_every_package_compiles_every_cell(self):
        dirs = tasks_with_package()
        self.assertTrue(dirs, "no task packages under tasks/")
        for td in dirs:
            if WH.subtest_skip(self, WH.isaac_reason(td), task=td.name):
                continue
            t = K.load(td)
            for c in t["conditions"]:
                for p in t["profiles"]:
                    s = K.base_episode(td, c, p, K.seed_for(t, c, p, 16))
                    self.assertEqual(s["task"], t["id"])
                    self.assertEqual(s["batch_module"], "tasks.kit.batch")
                    for k in K.COMPILER_FIELDS:
                        self.assertNotIn(k, s, f"{t['id']}: base_episode set {k}")
                    self.assertEqual(s["params"]["kit"]["condition"], c)
                    self.assertEqual(s["scene_sha256"], t["scene_sha256"])

    def test_deterministic_and_side_effect_free(self):
        td = next(d for d in tasks_with_package() if not WH.isaac_reason(d))   # the first one, unless its USD is withheld
        before = {p: p.stat().st_mtime_ns for p in td.rglob("*") if p.is_file()}
        a = K.base_episode(td, "nominal", "reg", 960016)
        b = K.base_episode(td, "nominal", "reg", 960016)
        self.assertEqual(json.dumps(a, sort_keys=True), json.dumps(b, sort_keys=True))
        self.assertEqual(before, {p: p.stat().st_mtime_ns for p in td.rglob("*") if p.is_file()})
        c = K.base_episode(td, "nominal", "reg", 960017)
        self.assertNotEqual(a["params"]["kit"]["layout"], c["params"]["kit"]["layout"])

    def test_refuses_unknown_condition_or_profile(self):
        td = tasks_with_package()[0]
        with self.assertRaises(ValueError):
            K.base_episode(td, "v:nope", "reg", 960016)
        with self.assertRaises(ValueError):
            K.base_episode(td, "nominal", "medium", 960016)

    def test_setting_layer_matches_its_hash(self):
        for td in K.task_dirs(ROOT):
            t = K.load(td)
            if is_dyn(td) or WH.subtest_skip(self, WH.isaac_reason(td, dressed_only=False), task=td.name):
                continue
            self.assertEqual(K.file_sha(td / K.SETTING), t["scene_sha256"]["isaac"], f"{t['id']}: rebuild (tasks.kit.build)")

    def test_work_orders_name_no_id_and_pass_the_veil(self):
        from veil import core as V
        for td in tasks_with_package():
            t = K.load(td)
            wo = t["work_order"]
            self.assertNotIn(t["id"], wo)
            self.assertEqual(V.lint(wo, where=t["id"]), [], t["id"])
            self.assertNotIn(t["id"], t.get("station_label", ""))


class Compile(unittest.TestCase):
    """The kit through ft-plumbing's compiler (stage/ftexam.py, the contract's interface), on the fixture."""

    def test_compile_ft_cells_with_the_kit(self):
        from stage import ftexam
        with tempfile.TemporaryDirectory() as d:
            lib = Path(d) / "lib"
            (lib / "library").mkdir(parents=True)
            (lib / "library" / "r1.py").write_text("# r1\n")
            t = K.load(FIXTURE / "T399")
            cells = [{"scenario": f"T399/{c}/{p}", "rep": 0, "seed": K.seed_for(t, c, p, 0)}
                     for c in t["conditions"] for p in t["profiles"]]
            specs = ftexam.compile_ft_cells(cells, "dev", "dev-off", False, library_pkg=lib, tasks_root=FIXTURE,
                                            candidate="c1")
            self.assertEqual(len(specs), 4)
            s = specs[1]
            self.assertEqual((s["task"], s["seed"], s["batch_module"]), ("T399", 960020, "tasks.kit.batch"))
            self.assertEqual(s["floor"]["work_order"], t["work_order"])
            self.assertEqual(s["floor"]["ft_task"], "T399")
            self.assertEqual(s["ft_station"], t["station_label"])
            with self.assertRaises(ftexam.Refused):    # D41: +16..+19 never compile as scored dev cells
                ftexam.compile_ft_cells([{"scenario": "T399/nominal/reg", "rep": 0, "seed": 960016}], "dev",
                                        "dev-off", False, library_pkg=lib, tasks_root=FIXTURE)


class Seeds(unittest.TestCase):
    def test_contract_formula(self):
        t = {"conditions": ["nominal", "v:x"]}
        self.assertEqual(K.seed_for(t, "nominal", "reg", 0), 960000)
        self.assertEqual(K.seed_for(t, "nominal", "hard", 16), 960036)
        self.assertEqual(K.seed_for(t, "v:x", "reg", 19), 960059)
        with self.assertRaises(ValueError):
            K.seed_for(t, "nominal", "reg", 20)


class Layout(unittest.TestCase):
    TASK = {"id": "T999", "layout": {
        "items": {"tote": {"at": [0.5, 0.0, 0.78], "yaw_deg": 90, "jitter_xy": [0, 0]},
                  "box": {"rel": "tote", "at": [0.1, 0.0, 0.80]},
                  "spare": {"at": [0.3, 0.3, 0.8]}},
        "conditions": {"v:gone": {"items": {"spare": {"absent": True}}, "lights": {"lamp": {"scale": 0.5}}}}}}

    def test_relative_item_rides_on_its_base(self):
        lay = K.layout(self.TASK, "nominal", 1)
        bx = lay["items"]["box"]
        self.assertAlmostEqual(bx["at"][0], 0.5, places=4)
        self.assertAlmostEqual(bx["at"][1], 0.1, places=4)
        self.assertAlmostEqual(bx["yaw_deg"], 90.0, places=3)

    def test_condition_overrides(self):
        lay = K.layout(self.TASK, "v:gone", 1)
        self.assertTrue(lay["items"]["spare"]["absent"])
        self.assertEqual(lay["lights"], {"lamp": {"scale": 0.5}})


class StageText(unittest.TestCase):
    def test_stage_has_the_lab_scene_cell_and_layout(self):
        with tempfile.TemporaryDirectory() as d:
            lab = Path(d) / "lab"
            (lab / "scenes/stage").mkdir(parents=True)
            (lab / "robots").mkdir()
            (lab / "robots/openyam_cell.usda").write_text("#usda 1.0\n")
            (lab / KS.LAB_STAGE).write_text('#usda 1.0\n(\n    customLayerData = {\n        dictionary renderSettings = {\n'
                                            '            double "rtx:post:tonemap:fNumber" = 5\n        }\n    }\n)\n'
                                            'def Xform "World"\n{\n    def PhysicsScene "PhysicsScene" (\n'
                                            '        prepend apiSchemas = ["PhysxSceneAPI"]\n    )\n    {\n'
                                            '        custom bool physxScene:enableGPUDynamics = 1\n    }\n}\n')
            td = Path(d) / "T999"
            (td / "isaac").mkdir(parents=True)
            (td / "isaac/setting.usda").write_text('#usda 1.0\ndef Xform "World"\n{\n    def Xform "Lights"\n    {\n'
                                                   '        def RectLight "lamp"\n        {\n'
                                                   '            float inputs:intensity = 1000\n        }\n    }\n}\n')
            kit = {"condition": "v:gone", "seed": 960016, "layout": K.layout(Layout.TASK, "v:gone", 960016)}
            txt = KS.stage_text({"id": "T999"}, td / "isaac/setting.usda", kit, lab)
            self.assertIn("physxScene:enableGPUDynamics = 1", txt)
            self.assertIn("rtx:post:tonemap:fNumber", txt)
            self.assertIn(str((lab / "robots/openyam_cell.usda").resolve()), txt)
            self.assertIn('string lift_height = "max"', txt)
            self.assertIn('over "spare" (\n            active = false', txt)
            self.assertIn("float inputs:intensity = 500.0", txt)
            for bad in ("limit", "clamp"):
                self.assertNotIn(bad, txt.lower())

    def test_physics_hz_key(self):
        """task.json physics_hz authors the task's rate on its stage; absent (or the lab's own rate) = byte-identical."""
        with tempfile.TemporaryDirectory() as d:
            lab = Path(d) / "lab"
            (lab / "scenes/stage").mkdir(parents=True)
            (lab / "robots").mkdir()
            (lab / "robots/openyam_cell.usda").write_text("#usda 1.0\n")
            scene = ('#usda 1.0\n(\n    customLayerData = {\n    }\n)\ndef Xform "World"\n{\n    def PhysicsScene "PhysicsScene" (\n'
                     '        prepend apiSchemas = ["PhysxSceneAPI"]\n    )\n    {\n        custom bool physxScene:enableGPUDynamics = 1\n'
                     '        custom uint physxScene:maxPositionIterationCount = 64\n'
                     '        custom uint physxScene:timeStepsPerSecond = 480\n    }\n}\n')
            (lab / KS.LAB_STAGE).write_text(scene)
            td = Path(d) / "T999"
            (td / "isaac").mkdir(parents=True)
            (td / "isaac/setting.usda").write_text('#usda 1.0\ndef Xform "World"\n{\n    def Xform "Lights"\n    {\n'
                                                   '        def RectLight "lamp"\n        {\n'
                                                   '            float inputs:intensity = 1000\n        }\n    }\n}\n')
            kit = {"condition": "v:gone", "seed": 960016, "layout": K.layout(Layout.TASK, "v:gone", 960016)}
            base = KS.stage_text({"id": "T999"}, td / "isaac/setting.usda", kit, lab)
            self.assertIn("timeStepsPerSecond = 480", base)
            self.assertEqual(KS.stage_text({"id": "T999", "physics_hz": 480}, td / "isaac/setting.usda", kit, lab), base)
            for hz in (960, 240):
                txt = KS.stage_text({"id": "T999", "physics_hz": hz}, td / "isaac/setting.usda", kit, lab)
                self.assertEqual(txt, base.replace("timeStepsPerSecond = 480", f"timeStepsPerSecond = {hz}"))
                self.assertIn("maxPositionIterationCount = 64", txt)
            for bad in (500, 120, 0, -240, 480.5, "960", True):
                with self.assertRaises(ValueError, msg=bad):
                    KS.stage_text({"id": "T999", "physics_hz": bad}, td / "isaac/setting.usda", kit, lab)
            (lab / KS.LAB_STAGE).write_text(scene.replace("        custom uint physxScene:timeStepsPerSecond = 480\n", ""))
            with self.assertRaises(ValueError):
                KS.stage_text({"id": "T999", "physics_hz": 960}, td / "isaac/setting.usda", kit, lab)
            self.assertNotIn("timeStepsPerSecond", KS.stage_text({"id": "T999"}, td / "isaac/setting.usda", kit, lab))


class LaneBatchModule(unittest.TestCase):
    def test_kit_specs_switch_the_batch_module(self):
        from stage import lanes as L
        self.assertEqual(L.batch_module([{"task": "P4a"}]), "learning.eval.batch")
        self.assertEqual(L.batch_module([{"task": "P4a"}, {"task": "T301", "batch_module": "tasks.kit.batch"}]), "tasks.kit.batch")
        with self.assertRaises(ValueError):
            L.batch_module([{"batch_module": "os"}])


class BundleTasks(unittest.TestCase):
    def test_no_exam_no_task_packages(self):
        from stage import box as B
        with mock.patch.dict(os.environ, {"JH_EXAM": ""}):
            self.assertEqual(B.bundle_task_dirs(), {})
        self.assertIn("tasks/kit", B.KIT_PATHS)


if __name__ == "__main__":
    unittest.main()
