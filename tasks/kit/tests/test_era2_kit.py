"""D99 Era-2 kit modules (era2-fam-a): articulated props (family 3), in-hand reorienting (family 7), precise lab handling
(family 8). Stdlib parts always run; the frame math and referee kinds need numpy (the Orb venv: run with
/data/jane-hegemon/orbsrc/orb-venv/bin/python -m unittest tasks.kit.tests.test_era2_kit), the build hook pxr too."""
from __future__ import annotations

import importlib.util
import json
import math
import tempfile
import unittest
from pathlib import Path

import tasks.kit as K
from tasks.kit import articulated as A
from tasks.kit import labhandle as LH
from tasks.kit import stage as KS

ROOT = Path(__file__).resolve().parents[2]
HAVE_NP = importlib.util.find_spec("numpy") is not None
HAVE_PXR = importlib.util.find_spec("pxr") is not None

DRAWER = {"id": "box_drawer", "body": "drawer", "joint": "slide", "type": "prismatic", "anchor": [0.6, 0.0, 0.84],
          "dir": [-1.0, 0.0, 0.0], "damping": 25.0, "affordances": {"handle": [0.5, 0.0, 0.85]}}
LID = {"id": "case_lid", "body": "lid", "joint": "hinge", "type": "revolute", "anchor": [0.5, 0.1, 0.9],
       "dir": [0.0, -1.0, 0.0], "damping": 0.2}


class Specs(unittest.TestCase):
    def test_no_joint_limits_accepted(self):
        for k in ("limit", "lower", "upper"):
            with self.assertRaises(ValueError):
                A.specs({"id": "T999", "articulated": [{**DRAWER, k: 0.2}]})
        with self.assertRaises(ValueError):
            A.specs({"id": "T999", "articulated": [{**DRAWER, "type": "spherical"}]})

    def test_revolute_drive_is_per_degree_in_usd(self):
        d = A.to_usd_drive(LID)
        self.assertEqual(d["kind"], "angular")
        self.assertAlmostEqual(d["damping"], 0.2 * math.pi / 180, places=12)
        self.assertEqual(A.to_usd_drive(DRAWER)["damping"], 25.0)

    def test_joint_overs_text(self):
        t = {"id": "T999", "articulated": [DRAWER, LID]}
        ov = A.joint_overs(t, {"drawer/slide": {"damping": 90.0}, "lid/hinge": {"stiffness": 1.0, "target": math.pi / 2}})
        self.assertIn('over "slide"', ov["drawer"])
        self.assertIn("float drive:linear:physics:damping = 90.0", ov["drawer"])
        self.assertIn("drive:angular:physics:targetPosition = 90.0", ov["lid"])
        with self.assertRaises(ValueError):
            A.joint_overs(t, {"drawer/nope": {"damping": 1.0}})
        with self.assertRaises(ValueError):
            A.joint_overs(t, {"drawer/slide": {"lower": 0.0}})


class Stage(unittest.TestCase):
    def test_no_joints_no_change_and_joints_nested_in_the_prop(self):
        """Every existing task's episode text is untouched (the layout's joints are empty); a condition's joint change
        lands inside the prop's own `over` (one prim spec per prop)."""
        with tempfile.TemporaryDirectory() as d:
            lab = Path(d) / "lab"
            (lab / "scenes" / "stage").mkdir(parents=True)
            (lab / KS.LAB_STAGE).write_text('#usda 1.0\n(\n    customLayerData = {\n        dictionary renderSettings = {\n'
                                            '        }\n    }\n)\ndef PhysicsScene "PhysicsScene" (\n)\n{\n}\n')
            setting = Path(d) / "setting.usda"
            setting.write_text("#usda 1.0\n")
            t = {"id": "T999", "articulated": [DRAWER]}
            kit = {"condition": "nominal", "seed": 1,
                   "layout": {"items": {"drawer": {"at": [0.6, 0.0, 0.84], "orient": [1, 0, 0, 0]}}, "lights": {}, "joints": {}}}
            plain = KS.stage_text(t, setting, kit, lab)
            self.assertNotIn('over "slide"', plain)
            kit2 = json.loads(json.dumps(kit))
            kit2["layout"]["joints"] = {"drawer/slide": {"damping": 90.0}}
            txt = KS.stage_text(t, setting, kit2, lab)
            self.assertEqual(txt.count('over "drawer"'), 1)
            self.assertIn("drive:linear:physics:damping = 90.0", txt)
            self.assertEqual(txt.replace(A.joint_overs(t, kit2["layout"]["joints"])["drawer"], ""), plain)

    def test_finger_pads_variant_only_when_asked(self):
        """task.json finger_pads selects the cell's finger_pads variant on /World/Bench; absent, the text is unchanged."""
        with tempfile.TemporaryDirectory() as d:
            lab = Path(d) / "lab"
            (lab / "scenes" / "stage").mkdir(parents=True)
            (lab / KS.LAB_STAGE).write_text('#usda 1.0\n(\n    customLayerData = {\n        dictionary renderSettings = {\n'
                                            '        }\n    }\n)\ndef PhysicsScene "PhysicsScene" (\n)\n{\n}\n')
            setting = Path(d) / "setting.usda"
            setting.write_text("#usda 1.0\n")
            kit = {"condition": "nominal", "seed": 1, "layout": {"items": {}, "lights": {}, "joints": {}}}
            plain = KS.stage_text({"id": "T999"}, setting, kit, lab)
            self.assertNotIn("finger_pads", plain)
            self.assertIn('variants = {\n            string lift_height = "max"', plain)
            txt = KS.stage_text({"id": "T999", "finger_pads": "compliant"}, setting, kit, lab)
            self.assertIn('string finger_pads = "compliant"\n            string lift_height = "max"', txt)
            self.assertEqual(txt.replace('\n            string finger_pads = "compliant"', ""), plain)

    def test_actuators_variant_only_when_asked(self):
        """task.json actuators selects the cell's actuators variant on /World/Bench (D103); absent, the text is unchanged;
        a lab pin whose cell has no actuators variant set, or an unknown value, is refused."""
        with tempfile.TemporaryDirectory() as d:
            lab = Path(d) / "lab"
            (lab / "scenes" / "stage").mkdir(parents=True)
            (lab / KS.LAB_STAGE).write_text('#usda 1.0\n(\n    customLayerData = {\n        dictionary renderSettings = {\n'
                                            '        }\n    }\n)\ndef PhysicsScene "PhysicsScene" (\n)\n{\n}\n')
            (lab / KS.CELL).parent.mkdir(parents=True, exist_ok=True)
            (lab / KS.CELL).write_text('#usda 1.0\ndef Xform "OpenYAMCell" (\n)\n{\n    variantSet "finger_pads" = {\n    }\n}\n')
            setting = Path(d) / "setting.usda"
            setting.write_text("#usda 1.0\n")
            kit = {"condition": "nominal", "seed": 1, "layout": {"items": {}, "lights": {}, "joints": {}}}
            plain = KS.stage_text({"id": "T999"}, setting, kit, lab)
            self.assertNotIn("actuators", plain)
            with self.assertRaises(ValueError):   # an old lab pin: the selection would be ignored silently
                KS.stage_text({"id": "T999", "actuators": "recorded"}, setting, kit, lab)
            (lab / KS.CELL).write_text('#usda 1.0\ndef Xform "OpenYAMCell" (\n)\n{\n    variantSet "actuators" = {\n    }\n}\n')
            with self.assertRaises(ValueError):   # the first build (lab 68cf311): no drive envelope
                KS.stage_text({"id": "T999", "actuators": "recorded"}, setting, kit, lab)
            (lab / KS.CELL).write_text('#usda 1.0\ndef Xform "OpenYAMCell" (\n)\n{\n    variantSet "actuators" = {\n'
                                       '        "recorded" {\n            over "j" (\n                prepend apiSchemas = '
                                       '["PhysxDrivePerformanceEnvelopeAPI:angular"]\n            ) {\n            }\n'
                                       '        }\n    }\n}\n')
            with self.assertRaises(ValueError):
                KS.stage_text({"id": "T999", "actuators": "stiff"}, setting, kit, lab)
            self.assertEqual(KS.stage_text({"id": "T999"}, setting, kit, lab), plain)
            txt = KS.stage_text({"id": "T999", "actuators": "recorded"}, setting, kit, lab)
            self.assertIn('variants = {\n            string actuators = "recorded"\n            string lift_height = "max"', txt)
            self.assertEqual(txt.replace('\n            string actuators = "recorded"', ""), plain)
            both = KS.stage_text({"id": "T999", "actuators": "recorded", "finger_pads": "compliant"}, setting, kit, lab)
            self.assertIn('string actuators = "recorded"\n            string finger_pads = "compliant"\n'
                          '            string lift_height = "max"', both)

    def test_resqueeze_world_key_only_when_asked(self):
        """task.json resqueeze: true writes the lineage-10 world key (D99 note 17) into the root layer; absent, unchanged."""
        with tempfile.TemporaryDirectory() as d:
            lab = Path(d) / "lab"
            (lab / "scenes" / "stage").mkdir(parents=True)
            (lab / KS.LAB_STAGE).write_text('#usda 1.0\n(\n    customLayerData = {\n        dictionary renderSettings = {\n'
                                            '        }\n    }\n)\ndef PhysicsScene "PhysicsScene" (\n)\n{\n}\n')
            setting = Path(d) / "setting.usda"
            setting.write_text("#usda 1.0\n")
            kit = {"condition": "nominal", "seed": 1, "layout": {"items": {}, "lights": {}, "joints": {}}}
            plain = KS.stage_text({"id": "T999"}, setting, kit, lab)
            self.assertNotIn("exowatt:resqueeze", plain)
            txt = KS.stage_text({"id": "T999", "resqueeze": True}, setting, kit, lab)
            self.assertIn('customLayerData = {\n        string "exowatt:resqueeze" = "1"', txt)
            self.assertEqual(txt.replace('\n        string "exowatt:resqueeze" = "1"', ""), plain)

    def test_era2_prototypes_compile(self):
        for tid, fam in (("T931", 3), ("T971", 7), ("T981", 8)):
            td = ROOT / "tasks" / tid
            if not (td / "task.json").exists():
                continue
            t = K.load(td)
            self.assertEqual(t.get("family"), fam)
            self.assertNotEqual(t.get("pool"), "ready", f"{tid} is a prototype, never READY")
            for c in t["conditions"]:
                for p in t["profiles"]:
                    spec = K.base_episode(td, c, p, K.seed_for(t, c, p, 16))
                    self.assertEqual(spec["task"], tid)


class Rack(unittest.TestCase):
    def test_cells_and_clearance(self):
        cells = LH.rack_cells([0.42, -0.34], 2, 4, 0.026)
        self.assertEqual(len(cells), 8)
        self.assertEqual(cells[0], [0.407, -0.301])          # front row, +y first
        self.assertEqual(cells[4], [0.433, -0.301])          # the cell behind it
        txt = LH.rack_orb("rack", [0.42, -0.34], 0.792, 2, 4, 0.022, 0.004, 0.03)
        self.assertEqual(txt.count('collision "box"'), 1 + 2 * (3 + 5))   # base + walls + ridges
        self.assertIn("rpy = [0, 45, 0] deg", txt)


@unittest.skipUnless(HAVE_NP, "numpy not installed (CI plain image)")
class Math(unittest.TestCase):
    def test_joint_locals_identity_body(self):
        import numpy as np
        T = np.eye(4)
        T[:3, 3] = DRAWER["anchor"]
        L = A.joint_locals(DRAWER, T)
        self.assertTrue(np.allclose(L["pos1"], 0))
        self.assertTrue(np.allclose(np.abs(L["rot0"]), [0, 0, 0, 1]))   # +X of the joint = world -X
        self.assertEqual(L["rot0"], L["rot1"])

    def test_hinge_angle_and_turn_about(self):
        import numpy as np
        axis_pt, axis = [0.574, 0.05, 0.866], [0.0, 0.0, -1.0]   # a door on the left front edge, + opens toward +Y
        closed = [0.502, -0.085, 0.877]
        T = np.eye(4)
        T[:3, 3] = closed
        for deg in (0.0, 35.0, 90.0, 100.0):
            Tk = A.turn_about(T, axis_pt, axis, math.radians(deg))
            self.assertAlmostEqual(math.degrees(A.hinge_angle(axis_pt, axis, closed, Tk[:3, 3])), deg, places=6)
            self.assertAlmostEqual(float(Tk[2, 3]), closed[2], places=9)   # a vertical hinge keeps the bar's height
        self.assertTrue(np.allclose(A.turn_about(T, axis_pt, axis, math.radians(90))[:3, 3], [0.439, 0.122, 0.877]))
        self.assertAlmostEqual(math.degrees(A.hinge_angle(axis_pt, axis, closed, [0.574 + 0.072, 0.05 + 0.135, 0.0])), 180.0)
        # the leaf's sweep (clear the swing): a carton in front of the cabinet is in the 0..103 degree sweep, one set
        # aside at the deck's right end is not, nor is one past the goal
        leaf, R = [0.0, -1.0, 0.0], 0.218
        self.assertTrue(A.in_sweep([[0.49, -0.005, 0.9]], axis_pt, axis, leaf, 0.0, math.radians(103), R))
        self.assertFalse(A.in_sweep([[0.38, -0.16, 0.9]], axis_pt, axis, leaf, 0.0, math.radians(103), R))
        self.assertFalse(A.in_sweep([[0.45, 0.07, 0.9]], axis_pt, axis, leaf, 0.0, math.radians(80), R))
        self.assertTrue(A.in_sweep([[0.45, 0.07, 0.9]], axis_pt, axis, leaf, math.radians(100), 0.0, R))   # closing

    def test_face_up_and_in_slot(self):
        import numpy as np

        from tasks.kit.inhand import face_up_ok
        T = np.eye(4)
        self.assertTrue(face_up_ok(T, [0, 0, 1]))
        self.assertFalse(face_up_ok(T, [0, 0, -1]))
        th = math.radians(20)
        T[:3, :3] = [[1, 0, 0], [0, math.cos(th), -math.sin(th)], [0, math.sin(th), math.cos(th)]]
        self.assertFalse(face_up_ok(T, [0, 0, 1], 15))
        self.assertTrue(face_up_ok(T, [0, 0, 1], 25))
        c = {"slots": [[0.407, -0.301]], "floor_z": 0.792, "height": 0.06, "tol_xy": 0.003, "tol_z": 0.004, "max_tilt_deg": 6}
        S = np.eye(4)
        S[:3, 3] = [0.408, -0.302, 0.822]
        self.assertTrue(LH.in_slot_ok(S, c))
        S[2, 3] = 0.835   # resting on the ridges, not seated
        self.assertFalse(LH.in_slot_ok(S, c))

    def test_face_up_toward_and_either(self):
        """T975's marked end facing out (`toward`), a held-out task's box on either long edge (`either`); the plain form unchanged."""
        import numpy as np

        from tasks.kit.inhand import face_up_ok
        th = math.radians(170)   # turned about Z: +X now points nearly -X
        T = np.eye(4)
        T[:3, :3] = [[math.cos(th), -math.sin(th), 0], [math.sin(th), math.cos(th), 0], [0, 0, 1]]
        self.assertTrue(face_up_ok(T, [1, 0, 0], 35, [-1, 0, 0]))
        self.assertFalse(face_up_ok(T, [1, 0, 0], 5, [-1, 0, 0]))
        self.assertFalse(face_up_ok(np.eye(4), [1, 0, 0], 35, [-1, 0, 0]))
        R = np.eye(4)   # on its long edge: item +Y down
        R[:3, :3] = np.array([[1, 0, 0], [0, 0, 1], [0, -1, 0]])
        self.assertFalse(face_up_ok(R, [0, 1, 0], 15))
        self.assertTrue(face_up_ok(R, [0, 1, 0], 15, either=True))
        self.assertFalse(face_up_ok(np.eye(4), [0, 1, 0], 15, either=True))   # lying flat
        self.assertTrue(face_up_ok(np.eye(4), [0, 0, 1], 15, None, False))

    def test_chain_at_face_up_toward(self):
        """The chain judge's `at` (multistep.at_ok) passes `toward` / `either` on to face_up_ok, as tasks.kit.gt does: a
        marked end facing +y (T1301 S4) on a coupon lying flat, its local +y turned to world +y."""
        from tasks.kit import multistep as MS
        at = {"kind": "face_up", "object": "c", "axis": [0, 1, 0], "toward": [0, 1, 0], "max_tilt_deg": 30}
        s = math.sin(math.radians(46)); c = math.cos(math.radians(46))   # noqa: E702 - yaw 92 deg: local +y -> world -x
        snap = {"obj": {"c": [0.3, 0.0, 0.8, 0.0, 0.0, 0.0, 1.0]}}
        snap2 = {"obj": {"c": [0.3, 0.0, 0.8, 0.0, 0.0, s, c]}}
        ok1, ok2 = MS.at_ok(at, snap, None), MS.at_ok(at, snap2, None)
        self.assertTrue(ok1)
        self.assertFalse(ok2)


@unittest.skipUnless(HAVE_NP and HAVE_PXR, "pxr/numpy not installed (the Orb venv has them)")
class Build(unittest.TestCase):
    def test_author_joint_drive_machine_affordance(self):
        from pxr import Usd, UsdGeom, UsdPhysics
        st = Usd.Stage.CreateInMemory()
        UsdGeom.Xform.Define(st, "/World")
        b = UsdGeom.Xform.Define(st, "/World/Props/drawer")
        b.AddTranslateOp().Set((0.6, 0.0, 0.84))
        UsdPhysics.RigidBodyAPI.Apply(b.GetPrim())
        paths = A.author(st, {"id": "T999", "articulated": [DRAWER]})
        j = st.GetPrimAtPath(paths[0])
        self.assertTrue(j.IsA(UsdPhysics.PrismaticJoint))
        self.assertFalse(j.GetAttribute("physics:lowerLimit").HasAuthoredValue())
        self.assertFalse(j.GetAttribute("physics:upperLimit").HasAuthoredValue())
        self.assertEqual(j.GetAttribute("drive:linear:physics:damping").Get(), 25.0)
        self.assertEqual(j.GetAttribute("drive:linear:physics:stiffness").Get(), 0.0)
        self.assertEqual(b.GetPrim().GetCustomDataByKey("exowatt")["id"], "box_drawer")
        aff = st.GetPrimAtPath("/World/Props/drawer/aff_handle")
        self.assertTrue(aff.IsValid())


if __name__ == "__main__":
    unittest.main()
