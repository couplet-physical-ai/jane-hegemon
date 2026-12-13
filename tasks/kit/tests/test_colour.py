"""The lineage-12 kit colour fix (tasks/kit/colour.py, tasks/kit/build.py linear_looks, tasks/kit/colourfix.py).

Stdlib part (always runs): the sRGB decode, the Orb look-name rule, the refusal of a colour of unknown origin, the
layer stamp, and that every task layer in the repo carries the stamp (the regeneration landed for every task).
pxr part (skipped without pxr; run it under the Orb venv): a fresh build of a synthetic Orb scene with the fix equals
the old build + colourfix (byte for byte), finishes copies and texture scales follow, and a stamped layer is never
decoded twice.
"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tasks.kit import colour as COL
from tasks import tid as TIDS  # noqa: E402
from ci import withheld as WH

ROOT = Path(__file__).resolve().parents[2]          # tasks/


class Decode(unittest.TestCase):
    def test_envelope_oak_example(self):
        # the fault as found (17:34Z Nov 27): #3a2a1e went in as linear 0.227 (pale oak); its linear value is 0.042
        r, g, b = COL.hex_linear("#3a2a1e")
        self.assertAlmostEqual(58 / 255, 0.2275, places=4)
        self.assertAlmostEqual(r, 0.04231, places=5)
        self.assertAlmostEqual(g, 0.02315, places=5)
        self.assertAlmostEqual(b, 0.01298, places=5)

    def test_reference_points_and_round_trip(self):
        self.assertEqual(COL.srgb_to_linear(0.0), 0.0)
        self.assertAlmostEqual(COL.srgb_to_linear(1.0), 1.0, places=12)
        self.assertAlmostEqual(COL.srgb_to_linear(0.5), 0.21404, places=5)      # mid grey #808080 ~ 0.216
        self.assertAlmostEqual(COL.srgb_to_linear(0.04045), 0.04045 / 12.92, places=12)   # the linear toe
        for k in range(256):
            v = k / 255
            self.assertAlmostEqual(COL.linear_to_srgb(COL.srgb_to_linear(v)), v, places=9)
            if 0 < k < 255:
                self.assertLess(COL.srgb_to_linear(v), v)    # every interior colour gets darker, never lighter

    def test_look_names(self):
        self.assertEqual(COL.look_name("c_58_42_30_255"), "c_58_42_30_255")
        self.assertEqual(COL.look_name("desk_top_c_58_42_30_255_f0"), "c_58_42_30_255")
        self.assertIsNone(COL.look_name("phys_desk"))
        self.assertIsNone(COL.look_name("tex_label"))
        self.assertEqual(COL.look_bytes("c_107_107_105_255"), (107, 107, 105))

    def test_decode_look(self):
        # Orb names a look by round(c * 255): a float colour [0.42, 0.42, 0.41] is c_107_107_105 (half a byte away)
        lin, changed = COL.decode_look("c_107_107_105_255", (0.42, 0.42, 0.41))
        self.assertTrue(changed)
        self.assertAlmostEqual(lin[0], COL.srgb_to_linear(0.42), places=12)
        # a value already decoded is kept (never decoded twice), black and white do not move
        again, changed2 = COL.decode_look("c_107_107_105_255", lin)
        self.assertFalse(changed2)
        self.assertEqual(again, lin)
        self.assertFalse(COL.decode_look("c_0_0_0_255", (0.0, 0.0, 0.0))[1])
        self.assertFalse(COL.decode_look("c_255_255_255_255", (1.0, 1.0, 1.0))[1])
        # a colour that is neither the name's sRGB value nor its decode has an unknown origin: refused, not guessed
        with self.assertRaises(COL.ColourError):
            COL.decode_look("c_107_107_105_255", (0.30, 0.42, 0.41))

    def test_stamp_is_read_from_the_header_only(self):
        head = '#usda 1.0\n(\n    customLayerData = {\n        string "exowatt:colour_space" = "linear"\n    }\n)\n\ndef Xform "World"\n{\n}\n'
        self.assertTrue(COL.text_is_linear(head))
        self.assertFalse(COL.text_is_linear(head.replace('"linear"', '"srgb"')))
        body = '#usda 1.0\n(\n)\n\ndef Xform "World" (\n    customData = {\n        string "exowatt:colour_space" = "linear"\n    }\n)\n{\n}\n'
        self.assertFalse(COL.text_is_linear(body))


class RepoLayers(unittest.TestCase):
    def test_every_task_setting_layer_is_decoded(self):
        """The world change is applied to every task that can enter an exam at once (python3 -m tasks.kit.colourfix):
        a layer left in the old colour space would put two worlds into one exam. Dropped tasks keep theirs."""
        from tasks.kit import colourfix as CF
        WH.require_withheld("tasks/T*/isaac", "generated Isaac USD of the task packages")
        tids = CF.scope_tids(ROOT)
        self.assertGreater(len(tids), 100)
        self.assertEqual([t for t in tids if CF.needs_fix(ROOT / t)], [])
        self.assertTrue(CF.in_scope({"pool": "ready"}) and CF.in_scope({"pool": "prototype"}))
        self.assertTrue(CF.in_scope({"family": 3}))
        self.assertFalse(CF.in_scope({"pool": "dropped", "family": 3}) or CF.in_scope({}))

    def test_task_json_pins_the_decoded_layer(self):
        import hashlib
        for td in TIDS.task_dirs(ROOT, need=None):
            p = td / "isaac" / "setting.usda"
            if not p.exists():
                continue
            pin = (json.loads((td / "task.json").read_text()).get("scene_sha256") or {}).get("isaac")
            if pin is not None:
                self.assertEqual(hashlib.sha256(p.read_bytes()).hexdigest(), pin, f"{td.name}: setting.usda != pin")


LAB_STAGE = ('#usda 1.0\n(\n    customLayerData = {\n        dictionary renderSettings = {\n'
             '            double "rtx:post:tonemap:fNumber" = 5\n        }\n    }\n)\ndef Xform "World"\n{\n'
             '    def PhysicsScene "PhysicsScene" (\n        prepend apiSchemas = ["PhysxSceneAPI"]\n    )\n    {\n'
             '        custom bool physxScene:enableGPUDynamics = 1\n    }\n}\n')
SETTING_OLD = '#usda 1.0\n(\n    customLayerData = {\n        string "exowatt:task" = "T999"\n    }\n)\n\ndef Xform "World"\n{\n}\n'
SETTING_NEW = SETTING_OLD.replace('        string "exowatt:task"', '        string "exowatt:colour_space" = "linear"\n        string "exowatt:task"')


class ExamKey(unittest.TestCase):
    """Exam tasks_kit.colour "linear" (lineage 12+): every kit cell carries params.kit.colour and the box refuses an
    undecoded setting layer; absent (lineages 1-11): specs and stage text exactly as before."""

    def test_round_key(self):
        from stage import round as R
        self.assertIsNone(R.exam_kit_colour({}))
        self.assertIsNone(R.exam_kit_colour({"tasks_kit": {"dressing": "x"}}))
        self.assertEqual(R.exam_kit_colour({"tasks_kit": {"colour": "linear"}}), "linear")
        with self.assertRaises(ValueError):
            R.exam_kit_colour({"tasks_kit": {"colour": "srgb"}})
        specs = [{"task": "P4a", "params": {}}, {"task": "T984", "params": {"kit": {"seed": 1}}}]
        out = R.kit_colour(specs, "linear")
        self.assertEqual(out[0], specs[0])
        self.assertEqual(out[1]["params"]["kit"], {"seed": 1, "colour": "linear"})
        self.assertNotIn("colour", specs[1]["params"]["kit"])           # the input is not mutated

    def _stage(self, d: Path, setting: str, kit_extra: dict) -> str:
        from tasks.kit import stage as KS
        lab = d / "lab"
        (lab / "scenes/stage").mkdir(parents=True, exist_ok=True)
        (lab / "robots").mkdir(exist_ok=True)
        (lab / "robots/openyam_cell.usda").write_text("#usda 1.0\n")
        (lab / KS.LAB_STAGE).write_text(LAB_STAGE)
        (d / "T999/isaac").mkdir(parents=True, exist_ok=True)
        (d / "T999/isaac/setting.usda").write_text(setting)
        kit = {"condition": "nominal", "seed": 1, "layout": {"items": {}}, **kit_extra}
        return KS.stage_text({"id": "T999"}, d / "T999/isaac/setting.usda", kit, lab)

    def test_box_refuses_an_undecoded_layer_only_under_the_key(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            before = self._stage(d, SETTING_OLD, {})                        # lineages 1-11: no key, runs as before
            self.assertIn("physxScene:enableGPUDynamics = 1", before)
            with self.assertRaises(ValueError):
                self._stage(d, SETTING_OLD, {"colour": "linear"})
            with self.assertRaises(ValueError):
                self._stage(d, SETTING_NEW, {"colour": "srgb"})
            after = self._stage(d, SETTING_NEW, {"colour": "linear"})
            self.assertEqual(after, self._stage(d, SETTING_NEW, {}))       # the key adds no line to the stage

    def test_conformance_row(self):
        from stage import conformance as C
        self.assertFalse(C.kit_colour_wanted({}))
        self.assertTrue(C.kit_colour_wanted({"world_marker": {"values": {"kit_colour": "linear"}}}))
        self.assertEqual(C.colour_problems({"graduated": {"tasks": ["T984", "T461"]}}), [])
        WH.require_withheld("tasks/T301/isaac", "generated Isaac USD of T301")
        self.assertEqual(C.colour_problems({"graduated": {"tasks": ["T984"]}, "first_time": {"tasks": {"T301": {}}}}),
                         ["T301"])     # a pool-less Era-1 task keeps its old layer: refused if an exam ever names it


def _has_pxr() -> bool:
    try:
        import pxr  # noqa: F401
        return True
    except ImportError:
        return False


ORB_SCENE = """#usda 1.0
(
    defaultPrim = "Scene"
    metersPerUnit = 1
    upAxis = "Z"
)

def Xform "Scene"
{
    def Xform "World"
    {
        def Scope "Looks"
        {
            def Material "c_58_42_30_255"
            {
                token outputs:surface.connect = </Scene/World/Looks/c_58_42_30_255/Shader.outputs:surface>
                def Shader "Shader"
                {
                    uniform token info:id = "UsdPreviewSurface"
                    color3f inputs:diffuseColor = (0.227451, 0.164706, 0.117647)
                    float inputs:opacity = 1
                    float inputs:roughness = 0.55
                    token outputs:surface
                }
            }
            def Material "c_107_107_105_255"
            {
                token outputs:surface.connect = </Scene/World/Looks/c_107_107_105_255/Shader.outputs:surface>
                def Shader "Shader"
                {
                    uniform token info:id = "UsdPreviewSurface"
                    color3f inputs:diffuseColor = (0.42, 0.42, 0.41)
                    float inputs:opacity = 1
                    float inputs:roughness = 0.55
                    token outputs:surface
                }
            }
            def Material "c_255_255_255_255"
            {
                token outputs:surface.connect = </Scene/World/Looks/c_255_255_255_255/Shader.outputs:surface>
                def Shader "Shader"
                {
                    uniform token info:id = "UsdPreviewSurface"
                    color3f inputs:diffuseColor = (1, 1, 1)
                    float inputs:opacity = 1
                    float inputs:roughness = 0.55
                    token outputs:surface
                }
            }
        }
        def Xform "desk"
        {
            def Cube "top" (
                prepend apiSchemas = ["MaterialBindingAPI"]
            )
            {
                rel material:binding = </Scene/World/Looks/c_58_42_30_255>
                double size = 1
                double3 xformOp:scale = (1.2, 0.6, 0.03)
                uniform token[] xformOpOrder = ["xformOp:scale"]
            }
            def Cube "leg" (
                prepend apiSchemas = ["MaterialBindingAPI"]
            )
            {
                rel material:binding = </Scene/World/Looks/c_107_107_105_255>
                double size = 1
                double3 xformOp:scale = (0.04, 0.04, 0.7)
                uniform token[] xformOpOrder = ["xformOp:scale"]
            }
        }
        def Xform "card"
        {
            def Cube "face" (
                prepend apiSchemas = ["MaterialBindingAPI"]
            )
            {
                rel material:binding = </Scene/World/Looks/c_255_255_255_255>
                double size = 1
                double3 xformOp:scale = (0.1, 0.07, 0.002)
                uniform token[] xformOpOrder = ["xformOp:scale"]
            }
        }
    }
}
"""
TASK = {"id": "T000", "finishes": [{"colors": ["#3a2a1e"], "roughness": 0.6, "texture": "wood"},
                                   {"items": ["desk"], "of_color": ["#6b6b69"], "metallic": 0.4}]}


@unittest.skipUnless(_has_pxr(), "pxr not importable (run under the Orb venv)")
class BuildEqualsFix(unittest.TestCase):
    def _task(self, d: Path) -> Path:
        td = d / "T000"
        (td / "build" / "usd").mkdir(parents=True)
        (td / "build" / "usd" / "scene.usda").write_text(ORB_SCENE)
        (td / "task.json").write_text(json.dumps(TASK, indent=1) + "\n")
        return td

    def test_fresh_build_equals_old_build_plus_colourfix(self):
        from tasks.kit import build as B
        from tasks.kit import colourfix as CF
        ir = {"items": {"desk": {"body": "static"}, "card": {"body": "static"}}, "parts": {}}
        with tempfile.TemporaryDirectory() as d:
            new_td = self._task(Path(d) / "new")
            B.setting_layer(new_td, ir, CF.setting_path(new_td))
            old_td = self._task(Path(d) / "old")
            with mock.patch.object(B, "linear_looks", lambda stage, scope="/World/SettingLooks": 0), \
                    mock.patch.dict(B.COL.__dict__, {"MARK_KEY": "exowatt:x_unused", "MARK_VALUE": "x"}):
                B.setting_layer(old_td, ir, CF.setting_path(old_td))
            old_txt = CF.setting_path(old_td).read_text()
            old_txt = old_txt.replace('        string "exowatt:x_unused" = "x"\n', "")
            CF.setting_path(old_td).write_text(old_txt)
            self.assertTrue(CF.needs_fix(old_td))
            self.assertIn("(0.227451, 0.164706, 0.117647)", old_txt)       # the fault, as every layer had it
            rep = CF.fix_setting(old_td)
            self.assertEqual(rep["looks"], 3)      # the oak, the grey, the finishes copy of the grey (white: no change)
            self.assertEqual(CF.setting_path(old_td).read_text(), CF.setting_path(new_td).read_text())
            self.assertFalse(CF.needs_fix(old_td))
            # never twice: a second run changes nothing
            again = CF.fix_setting(old_td)
            self.assertTrue(again.get("already"))
            self.assertEqual(CF.setting_path(old_td).read_text(), CF.setting_path(new_td).read_text())

    def test_values_scales_and_copies_are_linear(self):
        from pxr import Usd, UsdShade

        from tasks.kit import build as B
        from tasks.kit import colourfix as CF
        ir = {"items": {"desk": {"body": "static"}, "card": {"body": "static"}}, "parts": {}}
        with tempfile.TemporaryDirectory() as d:
            td = self._task(Path(d))
            B.setting_layer(td, ir, CF.setting_path(td))
            st = Usd.Stage.Open(str(CF.setting_path(td)))
            want = COL.hex_linear("#3a2a1e")
            for m in ("c_58_42_30_255", "c_107_107_105_255", "desk_c_107_107_105_255_f1", "c_255_255_255_255"):
                sh = UsdShade.Shader(st.GetPrimAtPath(f"/World/SettingLooks/{m}/Shader"))
                v = sh.GetInput("diffuseColor").Get()
                sc = UsdShade.Shader(st.GetPrimAtPath(f"/World/SettingLooks/{m}/tex")).GetInput("scale").Get()
                for i in range(3):
                    self.assertAlmostEqual(float(sc[i]), float(v[i]), places=7, msg=m)   # the texture tint follows
                if m == "c_58_42_30_255":
                    for i in range(3):
                        self.assertAlmostEqual(float(v[i]), want[i], places=5)
                elif m == "c_255_255_255_255":
                    self.assertEqual(tuple(v), (1.0, 1.0, 1.0))
                else:
                    self.assertAlmostEqual(float(v[0]), COL.srgb_to_linear(0.42), places=6, msg=m)
            self.assertTrue(COL.text_is_linear(CF.setting_path(td).read_text()))


if __name__ == "__main__":
    unittest.main()
