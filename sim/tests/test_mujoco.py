"""sim/ unit tests (unittest). Pure-python parts always run; the model / backend parts skip cleanly without mujoco, the
Orb build (orb/lab-p4a/build, sim/mujoco/build.sh) or the lab's openyam_bench on PYTHONPATH.

    python -m unittest discover -s sim/tests -t .
"""
from __future__ import annotations

import importlib.util
import json
import math
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HAVE_MJ = importlib.util.find_spec("mujoco") is not None
HAVE_OYB = importlib.util.find_spec("openyam_bench") is not None
HAVE_NP = importlib.util.find_spec("numpy") is not None
SCENE = ROOT / "orb" / "lab-p4a" / "build" / "mujoco" / "scene.xml"


class TestRouting(unittest.TestCase):
    def test_rgb_goes_to_isaac(self):
        from sim.mujoco import routing as R

        for c, (needs, _, _) in R.P4A.items():
            r = R.route("P4a", c)
            if "rgb" in needs:
                self.assertEqual(r["backend"], "isaac", c)

    def test_ported_physics_conditions_run_on_mujoco_for_parity(self):
        from sim.mujoco import routing as R

        for c in ("nominal", "nudge_ball", "nudge_boat", "friction_low", "cart_offset", "pose_far"):
            self.assertEqual(R.route("P4a", c)["backend"], "mujoco", c)

    def test_stage_compiler_needs_a_passed_gate(self):
        from sim.mujoco import routing as R

        for c in R.P4A:
            r = R.route("P4a", c, require_parity=True)
            if r["backend"] == "mujoco":
                p = R.parity(c)
                self.assertTrue(p and p.get("pass"), c)

    def test_jane_stack_needs_both_gates(self):
        from sim.mujoco import routing as R

        for c in R.P4A:
            j = R.route("P4a", c, require_parity=True, stack="jane")
            if j["backend"] == "mujoco":
                self.assertEqual(R.route("P4a", c, require_parity=True)["backend"], "mujoco", c)
                self.assertTrue((R.jane_parity(c) or {}).get("route_mujoco"), c)
            self.assertEqual(R.route("P4a", c, require_parity=True, stack="jane", l2_on=True)["backend"], "isaac", c)
        # the scripted default is unchanged by the Jane-stack gate
        self.assertEqual(R.route("P4a", "pose_far", require_parity=True)["backend"], "mujoco")
        self.assertEqual(R.route("P4a", "pose_far", require_parity=True, stack="jane")["backend"], "isaac")
        self.assertEqual(R.jane_parity("nudge_boat")["route_mujoco"], True)

    def test_other_tasks_stay_on_isaac(self):
        from sim.mujoco import routing as R

        self.assertEqual(R.route("P2", "nominal")["backend"], "isaac")


class TestNoLimitsInOrb(unittest.TestCase):
    """HARD RULE: no joint range / effort / velocity limit in any robot model source (vendor ranges = reference data)."""

    def test_orb_sources_have_no_joint_limits(self):
        bad = []
        for f in (ROOT / "orb").rglob("*.orb"):
            depth, in_joint = 0, []
            for i, line in enumerate(f.read_text().splitlines(), 1):
                s = line.split("#")[0]
                if re.match(r'\s*joint\s+"', s):
                    in_joint.append(depth)
                if in_joint and re.match(r"\s*(range|effort|velocity|lower|upper)\s*=", s):
                    bad.append(f"{f.relative_to(ROOT)}:{i}: {line.strip()}")
                depth += s.count("{") - s.count("}")
                while in_joint and depth <= in_joint[-1]:
                    in_joint.pop()
        self.assertEqual(bad, [])

    @unittest.skipUnless(SCENE.exists(), "no Orb build (sim/mujoco/build.sh)")
    def test_mjcf_has_no_limits(self):
        x = SCENE.read_text()
        for attr in ("range=", "ctrlrange=", "forcerange=", "actuatorfrcrange=", 'limited="true"', 'ctrllimited="true"', 'forcelimited="true"'):
            self.assertNotIn(attr, x, attr)

    @unittest.skipUnless((SCENE.parent.parent / "usd" / "scene.usda").exists(), "no Orb USD build")
    def test_usd_has_no_limits(self):
        txt = (SCENE.parent.parent / "usd" / "scene.usda").read_text()
        for line in txt.splitlines():
            for attr in ("physics:lowerLimit", "physics:upperLimit", "maxForce", "maxJointVelocity"):
                if attr in line and "=" in line:
                    v = line.split("=", 1)[1].strip()
                    self.assertTrue(v in ("inf", "-inf") or "inf" in v, line)


@unittest.skipUnless(HAVE_NP, "numpy missing")
class TestContactMath(unittest.TestCase):
    def test_restitution_to_dampratio(self):
        from sim.mujoco.model import restitution_to_dampratio

        for e in (0.1, 0.45, 0.7, 0.84):
            z = restitution_to_dampratio(e)
            self.assertAlmostEqual(math.exp(-math.pi * z / math.sqrt(1 - z * z)), e, places=6)
        self.assertEqual(restitution_to_dampratio(0.0), 1.0)


@unittest.skipUnless(HAVE_MJ and SCENE.exists(), "mujoco or the Orb build missing")
class TestModel(unittest.TestCase):
    def test_model_has_no_limits_and_the_station(self):
        from sim.mujoco import model as M

        b = M.build()
        rep = M.model_report(b)
        self.assertEqual(rep["limited_joints"], [])
        self.assertEqual(rep["ctrllimited_actuators"], [])
        self.assertEqual(rep["forcelimited_actuators"], [])
        self.assertEqual(rep["nu"], 14)
        self.assertAlmostEqual(rep["timestep"], 1 / 480)
        for body in (M.BALL, M.DISH, M.BOAT, "bench_mobile_3"):
            self.assertIn(body, [b.model.body(i).name for i in range(b.model.nbody)])

    def test_actuators_recorded_bounds_only_the_motor_torque(self):
        """D103: default build has no actuator-force range anywhere; actuators="recorded" bounds each arm joint's total
        actuator torque (gravity compensation routed through the actuator) at its motor's recorded ceiling and adds no
        joint range, ctrl range or actuator force range."""
        from sim.mujoco import model as M

        self.assertEqual(M.model_report(M.build())["actfrclimited_joints"], [])
        with self.assertRaises(ValueError):
            M.build(actuators="stiff")
        b = M.build(actuators="recorded")
        rep = M.model_report(b)
        self.assertEqual(rep["limited_joints"], [])
        self.assertEqual(rep["ctrllimited_actuators"], [])
        self.assertEqual(rep["forcelimited_actuators"], [])
        self.assertEqual(len(rep["actfrclimited_joints"]), 14)
        m = b.model
        for side in ("l", "r"):
            pre = f"bench/{'left' if side == 'l' else 'right'}_arm/follower_{side}_"
            for k in range(1, 7):
                j = m.joint(pre + f"joint{k}")
                self.assertEqual(list(m.jnt_actfrcrange[j.id]), [-M.RECORDED_CEILING[k], M.RECORDED_CEILING[k]])
                self.assertTrue(m.jnt_actgravcomp[j.id])
            self.assertEqual(list(m.jnt_actfrcrange[m.joint(pre + "finger_joint1").id]), [-571.6, 571.6])
        self.assertEqual(b.meta["applied"]["actuators"]["variant"], "recorded")

    def test_missing_object_removes_bodies_and_their_meshes(self):
        from sim.mujoco import model as M

        names = ["paper_bag_on_bench_mobile_3", "power_unit_black_case"]
        b = M.build(overrides={"remove": names})
        bodies = [b.model.body(i).name for i in range(b.model.nbody)]
        for n in names:
            self.assertNotIn(n, bodies)
        self.assertEqual(b.meta["applied"]["removed"], names)
        self.assertIn(M.BOAT, bodies)

    @unittest.skipUnless((ROOT / "orb/lab-props/build/mujoco/scene.xml").exists(), "no lab-props build")
    def test_distractors_attach_at_their_spots(self):
        import mujoco
        import numpy as np

        from sim.mujoco import model as M

        ds = [{"name": "chaos_distractor_0", "asset": "ss_crucible_4in", "xy": [-2.665, 0.185], "yaw_deg": 33.0},
              {"name": "chaos_distractor_1", "asset": "sic_foam_sample", "xy": [-2.578, 0.098], "yaw_deg": 120.0}]
        b = M.build(overrides={"distractors": ds})
        d = mujoco.MjData(b.model)
        mujoco.mj_forward(b.model, d)
        for dd in ds:
            i = b.model.body(f"{dd['name']}/{dd['asset']}").id
            self.assertTrue(np.allclose(d.xpos[i], [*dd["xy"], 0.865], atol=1e-6))
        self.assertAlmostEqual(float(b.model.body_mass[b.model.body("chaos_distractor_0/ss_crucible_4in").id]), 1.8564446, places=5)
        self.assertEqual(b.meta["scene_sha256"], M.build().meta["scene_sha256"])  # the station itself is unchanged

    def test_dr_moves_cart_dish_boat_and_ball(self):
        import numpy as np

        from sim.mujoco import model as M

        p = {"cart": {"xy": [-1.98, 0.25], "yaw_deg": 181.0}, "dish": {"xy": [-2.43, 0.12], "yaw_deg": 30.0, "z": 0.865},
             "boat": {"xy": [-2.235, 0.37], "yaw_deg": 2.0, "z": 0.865},
             "ball": {"size": "d19", "mass_kg": None, "static_mu": 0.15, "dynamic_mu": 0.14}}
        b = M.build(params=p)
        m = b.model
        br = m.body("bench/bracket/bracket")
        self.assertTrue(np.allclose(m.body_pos[br.id][:2], [-1.98, 0.25], atol=1e-6))
        self.assertTrue(np.allclose(m.body_pos[m.body(M.DISH).id][:2], [-2.43, 0.12]))
        self.assertAlmostEqual(b.meta["applied"]["ball"]["radius"], 0.01434 * 0.01902 / 0.028, places=6)
        self.assertAlmostEqual(b.meta["applied"]["ball"]["contact_mu"], 0.5 * (0.15 + 0.5))


@unittest.skipUnless(HAVE_MJ and HAVE_OYB and SCENE.exists(), "mujoco, openyam_bench (lab tree) or the Orb build missing")
class TestBackend(unittest.TestCase):
    def test_holds_home_reads_depth_refuses_rgb(self):
        import numpy as np
        from openyam_bench.description import default_description
        from openyam_bench.server.backend import ArmCommand, Unsupported

        from sim.mujoco.backend import MuJoCoBackend

        be = MuJoCoBackend(default_description("mujoco"))
        be.start()
        try:
            r0 = be.read()
            cmd = {s: ArmCommand("position", r0[s].q, np.zeros(6), None, r0[s].gripper_q, 0.0) for s in ("left", "right")}
            for _ in range(120):
                be.write(cmd)
                be.tick()
            r1 = be.read()
            for s in ("left", "right"):
                self.assertLess(float(np.abs(r1[s].q - r0[s].q).max()), 2e-3)
            self.assertAlmostEqual(be.now(), 0.5, places=6)
            with self.assertRaises(Unsupported):
                be.read_camera("top", depth=False)
            try:
                f = be.read_camera("top", depth=True)
            except Exception as e:  # noqa: BLE001 - no GL on this machine (MUJOCO_GL)
                self.skipTest(f"no offscreen GL: {e!r}")
            self.assertEqual(f.depth.shape, (480, 640))
            self.assertFalse(f.rgb.any())
            ms = {m["id"]: m for m in be.machines()}
            # the DR placements survive the backend's reset (regression: Orb's keyframe held the nominal poses)
            be2 = MuJoCoBackend(default_description("mujoco"), params={"dish": {"xy": [-2.43, 0.12], "yaw_deg": 30.0, "z": 0.865},
                                                                      "boat": {"xy": [-2.235, 0.37], "yaw_deg": 2.0, "z": 0.865}})
            be2.start()
            be2.reset(1)
            self.assertTrue(np.allclose(be2._body_pose_lab("sample_dish/body")[:2, 3], [-2.43, 0.12], atol=1e-6))
            self.assertTrue(np.allclose(be2._body_pose_lab("alumina_boat_crucible/body")[:2, 3], [-2.235, 0.37], atol=1e-6))
            be2.close()
            self.assertEqual(len([k for k in ms["alumina_boat_crucible"]["affordances"] if "aff_ball_" in k]), 6)
        finally:
            be.close()


@unittest.skipUnless(HAVE_NP, "numpy missing")
class TestParityCompare(unittest.TestCase):
    """The gate arithmetic of sim/parity/compare.py on synthetic run dirs (no traces: trajectory distance None)."""

    def _run(self, root: Path, outcomes: dict[int, bool | None]):
        for seed, ok in outcomes.items():
            d = root / "P4a" / "nominal" / "scripted" / f"s{seed}"
            d.mkdir(parents=True)
            row = {"seed": seed, "valid": ok is not None, "success_referee": bool(ok), "success_referee_strict": bool(ok),
                   "gt": {"gt_final": [0.0, 0.0, 0.0]}, "wall_s": 10}
            (d / "result.json").write_text(json.dumps(row))

    def test_gate(self):
        import tempfile

        from sim.parity import compare as C

        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            seeds = range(962000, 962022)
            iso = {s: s % 10 != 0 for s in seeds}  # 962000, 962010, 962020 fail
            muj = dict(iso)
            muj[962001] = False  # one discordant
            muj[962021] = None  # invalid on MuJoCo: not scored
            self._run(t / "i", iso)
            self._run(t / "m", muj)
            (r,) = C.compare(t / "i", t / "m")
            self.assertEqual(r["n"], 21)
            self.assertEqual(r["discordant"], 1)
            self.assertAlmostEqual(r["agree"], round(20 / 21, 3))
            self.assertTrue(r["pass"])
            self.assertEqual(r["detail"]["invalid"]["mujoco"], [962021])
            for k in ("condition", "n", "isaac", "mujoco", "agree", "discordant", "traj_mm_p50", "pass"):
                self.assertIn(k, r)
            # 4 more discordant seeds: agreement 16/21 < 0.85 -> fail
            for s in (962002, 962003, 962004, 962005):
                (t / "m" / "P4a" / "nominal" / "scripted" / f"s{s}" / "result.json").write_text(
                    json.dumps({"seed": s, "valid": True, "success_referee": False, "success_referee_strict": False}))
            (r,) = C.compare(t / "i", t / "m")
            self.assertFalse(r["pass"])
            self.assertEqual(r["detail"]["status"], "fail")

    def test_pending_below_20(self):
        import tempfile

        from sim.parity import compare as C

        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            self._run(t / "i", {s: True for s in range(962000, 962010)})
            self._run(t / "m", {s: True for s in range(962000, 962010)})
            (r,) = C.compare(t / "i", t / "m")
            self.assertFalse(r["pass"])
            self.assertEqual(r["detail"]["status"], "pending")

    def test_plan_refuses_other_seeds(self):
        from sim.parity import plan as P

        with self.assertRaises(SystemExit):
            P.episodes(["nominal"], [940100])
        self.assertEqual(len(P.episodes(["nominal", "nudge_ball"], [962000, 962999])), 4)


if __name__ == "__main__":
    unittest.main()
