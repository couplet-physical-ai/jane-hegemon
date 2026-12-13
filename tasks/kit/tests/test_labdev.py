"""tasks.kit.labdev (L13 lot L3): the lab devices in kit scenes. CPU only.

    python3 -m pytest tasks/kit/tests/test_labdev.py          # judge / spec tests (no pxr needed)
    ORB venv python (pxr):  the build tests run too (composition, weld pose, start poses, static report)
"""
from __future__ import annotations

import json
import math
import tempfile
import unittest
from pathlib import Path

from tasks.kit import labdev as LD
from tasks.kit.labdev import common as C
from tasks.kit.labdev import furnace as FUR

try:
    import numpy as np
    from tasks.kit.labdev import balance as BAL
    from tasks.kit.labdev import caliper as CAL
    HAVE_NP = True
except ImportError:   # the balance / caliper judges need numpy (the lab tree's python / Orb venv); the stdlib CI python
    HAVE_NP = False   # runs the spec / furnace / dispatch / trace tests (pure python) and skips the rest
NEED_NP = unittest.skipUnless(HAVE_NP, "numpy not installed: needs the lab tree's python (Orb venv)")

try:
    import pxr  # noqa: F401
    HAVE_PXR = True
except ImportError:
    HAVE_PXR = False
HAVE_LAB = (C.LAB_TREE / "assets" / "equipment" / "bench_scale_ne" / "bench_scale_ne.usda").exists()


def T_at(x, y, z, yaw=0.0):
    return np.array(C.place_T([x, y, z], yaw), float)


class Spec(unittest.TestCase):
    @NEED_NP   # device_spec imports the device modules (balance / caliper: numpy)
    def test_known_devices_and_keys(self):
        t = {"id": "TX", "labdev": [{"device": "bench_scale_ne", "at": [0.4, 0, 0.78]}]}
        self.assertEqual(len(C.device_spec(t)), 1)
        with self.assertRaises(ValueError):
            C.device_spec({"labdev": [{"device": "oven", "at": [0, 0, 0]}]})
        with self.assertRaises(ValueError):
            C.device_spec({"labdev": [{"device": "bench_scale_ne", "at": [0, 0]}]})
        with self.assertRaises(ValueError):   # one of each device
            C.device_spec({"labdev": [{"device": "bench_scale_ne", "at": [0, 0, 0]}] * 2})

    @NEED_NP   # device_spec imports the device modules (balance / caliper: numpy)
    def test_no_limits_d103(self):
        for bad in ({"device": "digital_caliper", "at": [0, 0, 0], "start": {"slide": 0.05}, "stand": {"limit": 1}},
                    {"device": "furnace_carbolite", "at": [0, 0, 0], "state": {"max_force": 3}},
                    {"device": "furnace_carbolite", "at": [0, 0, 0], "speed_clamp": 1}):
            with self.assertRaises(ValueError):
                C.device_spec({"labdev": [bad]})

    def test_quat_roundtrip(self):
        for yaw in (0, 37, 90, 180, -135):
            R = C.rz(yaw)
            w, x, y, z = C.quat_wxyz_of(R)
            self.assertAlmostEqual(w * w + x * x + y * y + z * z, 1.0, places=9)
            self.assertAlmostEqual(2 * math.degrees(math.atan2(z, w)) % 360, yaw % 360, places=6)


@NEED_NP
class Balance(unittest.TestCase):
    def m(self, **st):
        base = {"reading_g": 312.41, "stable": True, "doors_closed": True, "power": True, "tare_g": 0.0}
        base.update(st)
        T_pan = T_at(0.45, 0.10, 0.873)
        return {"id": "bench_scale_ne", "state": base, "joints": {}, "affordances": {"pan/aff_pan": {"T_world": T_pan.tolist()}}}

    def score(self, m, c, objs):
        poses = {k: (T_at(*v), None) for k, v in objs.items()}
        return BAL.gt_ok(m, c, lambda n: poses[n], {"_S_W": np.eye(4)})

    def test_reading_vs_truth(self):
        c = {"kind": "labdev_balance", "objects": ["cube"], "truth_g": 312.4, "tol_g": 0.05}
        ok, nums = self.score(self.m(), c, {"cube": (0.46, 0.11, 0.90)})
        self.assertTrue(ok, nums)
        self.assertAlmostEqual(nums["err_g"], 0.01, places=4)
        self.assertFalse(self.score(self.m(reading_g=312.6), c, {"cube": (0.46, 0.11, 0.90)})[0])

    def test_unstable_open_door_off_pan(self):
        c = {"kind": "labdev_balance", "objects": ["cube"], "truth_g": 312.4}
        self.assertFalse(self.score(self.m(stable=False), c, {"cube": (0.45, 0.10, 0.90)})[0])
        self.assertFalse(self.score(self.m(doors_closed=False), c, {"cube": (0.45, 0.10, 0.90)})[0])
        self.assertTrue(self.score(self.m(doors_closed=False), {**c, "doors_closed": False}, {"cube": (0.45, 0.10, 0.90)})[0])
        self.assertFalse(self.score(self.m(), c, {"cube": (0.53, 0.10, 0.90)})[0])   # 80 mm off the pan centre
        self.assertFalse(self.score(self.m(power=False), c, {"cube": (0.45, 0.10, 0.90)})[0])

    def test_unread_pose_fails(self):
        ok, nums = BAL.gt_ok(self.m(), {"objects": ["cube"], "truth_g": 312.4}, None, {})
        self.assertFalse(ok)
        self.assertEqual(nums["on_pan"], "unread")

    def test_mass_rule(self):
        self.assertAlmostEqual(BAL.MIN_LOAD_KG, 0.02258, places=5)
        for mkg in BAL.TOUCHING["pan"]:
            self.assertLessEqual(max(mkg, BAL.PAN_MASS_KG) / min(mkg, BAL.PAN_MASS_KG), 10.0)


class Furnace(unittest.TestCase):
    def m(self, q=0.0, **st):
        base = {"power": True, "program_state": "end", "timer_state": "end", "chamber_temp_c": 901.0, "door_open": False,
                "sample_count": 1, "setpoint_c": 900.0, "display": "901 End"}
        base.update(st)
        return {"id": "furnace_carbolite", "state": base, "joints": {"door_lift": q}}

    def test_done(self):
        c = {"kind": "labdev_furnace_run", "program_state": ["end"], "door_closed": True, "power": True,
             "min_chamber_c": 880, "sample_count": 1, "setpoint_c": 900}
        self.assertTrue(FUR.gt_ok(self.m(), c, None, {})[0])
        self.assertFalse(FUR.gt_ok(self.m(program_state="control"), c, None, {})[0])
        self.assertFalse(FUR.gt_ok(self.m(q=0.02, door_open=True), c, None, {})[0])
        self.assertFalse(FUR.gt_ok(self.m(sample_count=0), c, None, {})[0])
        self.assertFalse(FUR.gt_ok(self.m(chamber_temp_c=700.0), c, None, {})[0])

    def test_trace_sample(self):
        s = FUR.trace_sample(self.m(q=0.3))
        self.assertEqual(s["door_lift"], 0.3)
        self.assertEqual(set(FUR.TRACE_FIELDS) <= set(s), True)


@NEED_NP
class Caliper(unittest.TestCase):
    def m(self, q=0.0502, **st):
        base = {"reading_mm": 50.02, "zero_mm": 0.0, "power": True}
        base.update(st)
        T_meas = T_at(0.40, -0.10, 0.80325) @ T_at(0, 0, 0, 33.0)   # an affordance frame's own rotation is ignored
        T_beam = T_at(0.40 + 0.150, -0.10 + 0.032, 0.80325)
        return {"id": "digital_caliper", "state": base, "joints": {"slide": q},
                "affordances": {"body/aff_measure": {"T_world": T_meas.tolist()}, "body/aff_beam": {"T_world": T_beam.tolist()}}}

    def score(self, m, c, at):
        return CAL.gt_ok(m, c, lambda n: (T_at(*at), None), {"_S_W": np.eye(4)})

    def test_reading(self):
        c = {"kind": "labdev_caliper", "object": "cube", "truth_mm": 50.0, "tol_mm": 0.2}
        self.assertTrue(self.score(self.m(), c, (0.425, -0.11, 0.825))[0])
        self.assertFalse(self.score(self.m(reading_mm=50.31), c, (0.425, -0.11, 0.825))[0])
        self.assertFalse(self.score(self.m(), c, (0.48, -0.11, 0.825))[0])       # beyond the open jaw
        self.assertFalse(self.score(self.m(zero_mm=3.0), c, (0.425, -0.11, 0.825))[0])   # zeroed at the wrong opening
        self.assertTrue(self.score(self.m(zero_mm=3.0, reading_mm=50.0), {**c, "zero_any": True}, (0.425, -0.11, 0.825))[0])

    def test_measure_frame_yaw(self):
        for yaw in (0.0, 90.0, 180.0, -37.0):
            P = np.array(C.place_T([0.3, 0.1, 0.8], yaw), float)
            pm = C.apply_T(P.tolist(), [0.0, -0.024, 0.00325])
            pb = C.apply_T(P.tolist(), [0.150, 0.008, 0.00325])
            T = CAL.measure_frame(pm, pb)
            spec = C.apply_T(P.tolist(), [0.025, -0.024 - 0.01, 0.025])
            self.assertTrue(CAL.between_jaws(T_at(*spec), T, 0.0502), yaw)
            far = C.apply_T(P.tolist(), [0.070, -0.034, 0.025])
            self.assertFalse(CAL.between_jaws(T_at(*far), T, 0.0502), yaw)

    def test_stand_rule(self):
        self.assertGreaterEqual(CAL.STAND["plate_h"], 0.010)


class Dispatch(unittest.TestCase):
    class Bench:
        def __init__(self, ms):
            self.ms = ms

    def test_state_kind(self):
        cache = {"_machines": {"furnace_carbolite": {"state": {"door_open": False, "chamber_temp_c": 30.0}}}}
        ok, nums = C.gt_ok(None, {"kind": "labdev_state", "machine": "furnace_carbolite", "attr": "door_open", "eq": False}, cache)
        self.assertTrue(ok)
        self.assertFalse(C.gt_ok(None, {"kind": "labdev_state", "machine": "furnace_carbolite", "attr": "chamber_temp_c",
                                        "min": 100}, cache)[0])
        self.assertEqual(set(LD.KINDS), {"labdev_state", "labdev_balance", "labdev_furnace_run", "labdev_caliper"})


class TraceHooks(unittest.TestCase):
    def test_pairs_sample_pred(self):
        preds = [{"kind": "labdev_state", "machine": "furnace_carbolite", "attr": "program_state", "eq": "end"},
                 {"kind": "joint", "machine": "furnace_carbolite", "joint": "door_lift", "max": 0.005},
                 {"state": "bench_scale_ne/reading_g", "at_goal": "weighed"}]
        pairs = C.state_pairs(preds)
        self.assertEqual(pairs, {("furnace_carbolite", "program_state"), ("bench_scale_ne", "reading_g")})
        ms = {"furnace_carbolite": {"state": {"program_state": "end", "door_open": False}},
              "bench_scale_ne": {"state": {"reading_g": 300.0004}}}
        smp = {"state": C.sample_state(ms, pairs)}
        self.assertEqual(smp["state"], {"bench_scale_ne/reading_g": 300.0004, "furnace_carbolite/program_state": "end"})
        self.assertTrue(C.at_state_ok(smp, preds[0]))
        self.assertFalse(C.at_state_ok({"state": {}}, preds[0]))   # unread = not reached
        self.assertTrue(C.at_state_ok(smp, {"kind": "labdev_state", "machine": "bench_scale_ne", "attr": "reading_g",
                                            "min": 299.95, "max": 300.05}))


@unittest.skipUnless(HAVE_NP and HAVE_PXR and HAVE_LAB, "needs numpy + pxr (the Orb venv) and the lab pin")
class Build(unittest.TestCase):
    """Compose each device as tasks.kit.build would, from a temp package dir; open the written layer from disk."""

    def build(self, spec):
        from pxr import Sdf, Usd, UsdGeom
        d = Path(tempfile.mkdtemp(prefix="labdev-"))
        (d / "isaac").mkdir()
        task = {"id": "TX", "labdev": [spec]}
        layer = Sdf.Layer.CreateAnonymous(".usda")
        st = Usd.Stage.Open(layer)
        UsdGeom.SetStageUpAxis(st, UsdGeom.Tokens.z)
        UsdGeom.Xform.Define(st, "/World")
        LD.author(st, task, d)
        out = d / "isaac" / "setting.usda"
        out.write_text(layer.ExportToString())
        return d, task, Usd.Stage.Open(str(out))

    def test_compose_weld_start(self):
        from pxr import Usd, UsdGeom, UsdPhysics
        for spec, joint, q in (({"device": "bench_scale_ne", "at": [0.45, 0.2, 0.78], "yaw_deg": 180,
                                 "start": {"door_top_slide": -0.12}}, "door_top_slide", -0.12),
                               ({"device": "furnace_carbolite", "at": [0.9, 0.0, 0.42], "yaw_deg": 180,
                                 "start": {"door_lift": 0.30}, "state": {"time_scale": 600.0}}, "door_lift", 0.30),
                               ({"device": "digital_caliper", "at": [0.40, -0.10, 0.80], "start": {"slide": 0.08}}, "slide", 0.08)):
            dev = spec["device"]
            d, task, st = self.build(spec)
            rp = C.root_path(dev)
            root = st.GetPrimAtPath(rp)
            self.assertTrue(root.IsValid(), dev)
            info = root.GetCustomDataByKey("exowatt")
            self.assertIn("state_api", info)
            self.assertEqual(info.get("id", root.GetName()), dev)   # MachinesPlugin's machine id
            self.assertTrue(st.GetPrimAtPath(f"{rp}/body").HasAPI(UsdPhysics.RigidBodyAPI))
            # the weld's world frame = the body's stage pose
            J = UsdPhysics.FixedJoint(st.GetPrimAtPath(f"/World/Devices/{dev}_at/labdev_mount"))
            Tb = UsdGeom.Xformable(st.GetPrimAtPath(f"{rp}/body")).ComputeLocalToWorldTransform(Usd.TimeCode.Default())
            p0 = J.GetLocalPos0Attr().Get()
            for i in range(3):
                self.assertAlmostEqual(float(p0[i]), float(Tb.ExtractTranslation()[i]), places=5)
            self.assertEqual(J.GetBody0Rel().GetTargets(), [])
            # start opening: the moving link moved by q along its axis (in the stage frame: axis rotated by yaw)
            f = C.asset_facts(dev)
            jj = f["joints"][joint]
            link = st.GetPrimAtPath(f"{rp}/{jj['body1']}")
            pl = UsdGeom.Xformable(link).ComputeLocalToWorldTransform(Usd.TimeCode.Default()).ExtractTranslation()
            P = C.place_T(spec["at"], spec.get("yaw_deg") or 0)
            want = C.apply_T(P, [f["links"][jj["body1"]]["T"][i][3] + q * jj["axis"][i] for i in range(3)])
            for i in range(3):
                self.assertAlmostEqual(float(pl[i]), want[i], places=5, msg=f"{dev} {joint}")
            # copied asset is byte-identical to the lab pin's
            self.assertEqual(task["labdev_assets"]["sha256"][f"{dev}/{dev}.usda"], f["sha256"])
            for k, v in (spec.get("state") or {}).items():
                self.assertEqual(root.GetAttribute(f"exowatt:{k}").Get(), v)
            if dev == "digital_caliper":   # the default presliding input, in the asset's float type
                a = root.GetAttribute("exowatt:slide_presliding_m")
                self.assertEqual(str(a.GetTypeName()), "float")
                self.assertAlmostEqual(a.Get(), 0.0001, places=7)
                self.assertTrue(st.GetPrimAtPath(f"/World/Devices/{dev}_at/stand_plate").HasAPI(UsdPhysics.CollisionAPI))

    def test_revolute_start(self):
        from pxr import Gf, Usd, UsdGeom
        spec = {"device": "furnace_carbolite", "at": [0.9, 0.2, 0.30], "yaw_deg": 180, "start": {"rocker_pivot": -0.435}}
        d, task, st = self.build(spec)
        rp = C.root_path("furnace_carbolite")
        f = C.asset_facts("furnace_carbolite")
        jj = f["joints"]["rocker_pivot"]
        body = UsdGeom.Xformable(st.GetPrimAtPath(f"{rp}/body")).ComputeLocalToWorldTransform(Usd.TimeCode.Default())
        rock = UsdGeom.Xformable(st.GetPrimAtPath(f"{rp}/rocker")).ComputeLocalToWorldTransform(Usd.TimeCode.Default())
        rel = rock * body.GetInverse()                     # the rocker in the body frame (Gf row vectors)
        ang = Gf.Rotation(rel.ExtractRotation())
        axis = Gf.Vec3d(*jj["axis"])
        self.assertAlmostEqual(abs(ang.GetAngle()), math.degrees(0.435), places=3)
        self.assertAlmostEqual(abs(Gf.Dot(ang.GetAxis(), axis)), 1.0, places=6)
        signed = ang.GetAngle() * (1 if Gf.Dot(ang.GetAxis(), axis) > 0 else -1)
        self.assertAlmostEqual(math.radians(signed), -0.435, places=5)   # the joint's own sign convention
        # the pivot (anchor) did not move
        anchor_w = body.Transform(Gf.Vec3d(*jj["anchor"]))
        self.assertLess((rock.ExtractTranslation() - anchor_w).GetLength(), 1e-6)

    def test_overlap_refused(self):
        from pxr import Gf, Usd, UsdGeom, UsdPhysics
        spec = {"device": "digital_caliper", "at": [0.40, -0.10, 0.80]}
        d, task, st = self.build(spec)
        self.assertEqual(C.overlaps(st), {"digital_caliper": []})   # alone: clear
        cube = UsdGeom.Cube.Define(st, "/World/Setting/tray_wall")   # a static wall through the jaws
        cube.CreateSizeAttr(1.0)
        UsdGeom.Xformable(cube).AddTranslateOp().Set(Gf.Vec3d(0.45, -0.10, 0.81))
        UsdGeom.Xformable(cube).AddScaleOp().Set(Gf.Vec3f(0.005, 0.3, 0.03))
        UsdPhysics.CollisionAPI.Apply(cube.GetPrim())
        hits = C.overlaps(st)["digital_caliper"]
        self.assertEqual([h[0] for h in hits], ["/World/Setting/tray_wall"])

    def test_static_report(self):
        for dev in C.DEVICES:
            r = C.static_report(dev)
            self.assertEqual(r["limits_authored"], [], dev)
            if dev != "furnace_carbolite":   # the furnace's door vs specimens is a judged-only pair (report)
                self.assertLessEqual(r["max_ratio"] or 0, 10.0, (dev, r["mass_ratios"]))
        json.dumps(C.static_report("bench_scale_ne"))


if __name__ == "__main__":
    unittest.main()
