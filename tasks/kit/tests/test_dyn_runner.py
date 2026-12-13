"""L13 DYNAMICS runner (B3) end to end on a fake lab backend: the stage the runner writes is parsed back into the hook
spec, the reflex object is loaded from it the way the lab hook loads it, and K attempts run through reset / park /
settle / release / judge, writing att<k>.json.gz, arm/a<k>.npz, rows.jsonl and result.json.

Needs numpy (the box runner uses it): run with a python that has it, e.g.
    /data/jane-hegemon/scratch/jh-l13-dyn/demo/venv/bin/python -m unittest tasks.kit.tests.test_dyn_runner
"""
from __future__ import annotations

import importlib.util
import json
import math
import tempfile
import unittest
from pathlib import Path

try:
    import numpy as np
except ImportError:  # pragma: no cover - the CI image
    np = None

from tasks.kit.dyn import judge as DJ
from tasks.kit.dyn import spec as DS

REPO = Path(__file__).resolve().parents[3]
PKG = REPO / "tasks" / "T1350"

LAB_STAGE = '''#usda 1.0
(
    customLayerData = {
        string lab = "fake"
    }
    defaultPrim = "World"
)
def Xform "World"
{
    def PhysicsScene "PhysicsScene" (
        prepend apiSchemas = ["PhysxSceneAPI"]
    )
    {
        custom uint physxScene:timeStepsPerSecond = 480
        uint physxScene:maxPositionIterationCount = 64
    }
}
'''

STOPPER = '''
import json
def abi_version():
    return 1
class Reflex:
    def __init__(self, kind, cfg):
        self.q = json.loads(cfg)["q_park"]
    def name(self):
        return "fake:stop@1"
    def reset(self, seed):
        pass
    def tick(self, obs, cmd):
        cmd[:] = 0.0
        cmd[:6] = self.q
        return 0
'''


class O:
    def __init__(self, **k):
        self.__dict__.update(k)


class FakeHook:
    def __init__(self, spec):
        self.spec = spec
        ms = importlib.util.spec_from_file_location(spec["module"], spec["so"])
        mod = importlib.util.module_from_spec(ms)
        ms.loader.exec_module(mod)
        assert int(mod.abi_version()) == 1
        self.reflex = mod.Reflex(spec["kind"], json.dumps(spec["config"]))
        self.cmd = np.zeros(20)
        self.obs = np.zeros(136)
        self.reset(0)

    def reset(self, seed, t0=None):
        self.reflex.reset(int(seed))
        self._t, self._q, self.n, self.missed = [], [], 0, 0

    def tick(self, t, q):
        self._t.append(t)
        self._q.append(np.r_[q, 0.0, 0.0])
        self.n += 1
        if self.reflex.tick(self.obs, self.cmd) != 0:
            self.missed += 1

    def states(self):
        names = [f"follower_l_joint{i}" for i in range(1, 7)] + ["follower_l_finger_joint1", "follower_l_finger_joint2"]
        return dict(t=np.asarray(self._t), q=np.asarray(self._q).reshape(-1, 8), link_X=np.zeros((len(self._t), 0, 7)),
                    dof_names=names, link_names=[])

    def info(self):
        return dict(reflex=self.reflex.name(), ticks=self.n, missed=self.missed, overruns=0, errors=0, first_error=None,
                    p50_us=10.0, p99_us=20.0, max_us=30.0)


class FakeCTR:
    def __init__(self):
        self.pairs = []

    def read(self, clear=True, props_every=0, statics=False):
        p, self.pairs = self.pairs, []
        return {"pairs": p, "steps": 4}


def make_fake(log):
    def make(lab, stage):
        txt = Path(stage).read_text()
        line = next(x for x in txt.splitlines() if "exowatt:dyn_reflex" in x)
        spec = json.loads(json.loads(line.split("=", 1)[1].strip()))
        assert "physxScene:timeStepsPerSecond = 960" in txt
        log["spec"] = spec
        hook = FakeHook(spec)
        base = np.array([0.07974, 0.3055, 0.88201])
        ball = O(name="stone_ball", p=np.zeros(3), v=np.zeros(3))
        q = np.asarray(spec["config"]["q_park"], float)
        ctr = FakeCTR()

        def set_poses(positions, orientations):
            ball.p = np.asarray(positions[0], float)

        def set_vel(linear_velocities, angular_velocities):
            ball.v = np.asarray(linear_velocities[0], float)

        view = O(set_world_poses=set_poses, set_velocities=set_vel)
        arms = {"left": O(view=O(get_dof_positions=lambda: O(numpy=lambda: np.r_[q, 0.0, 0.0])))}
        be = O(_dyn=hook, _episode_reset=None, _contact_trace=ctr, _physx={"episode_reset": {"tier": "recreate"}},
               physics_dt=1 / 960, dt=1 / 240, _t=0.0, _props={"stone_ball": ball}, _arms=arms,
               description=O(stage_from_world=[0, 0, 0, 0, 0, 0, 1], arms={"left": O(base_pose=list(base) + [0, 0, 0, 1])}))
        be._prop_state = lambda b: O(pose=O(position=b.p.copy()), linear_velocity=b.v.copy())
        be._prop_view = lambda b: view
        be.set_joint_state = lambda side, qq, g: None
        be.reset = lambda seed: (log.setdefault("resets", []).append(seed), be._dyn.reset(seed) if be._dyn else None)

        def tick():
            dt = be.dt
            if be._dyn is not None:
                be._dyn.tick(be._t, q)
                ctr.pairs = [["follower_l_hand", "follower_l_link5", 0.0, 0.0, 1, 4]]
            sp = float(np.linalg.norm(ball.v[:2]))
            if sp > 0:   # rolling resistance-like decel
                nv = max(0.0, sp - 0.04 * dt)
                ball.v[:2] *= nv / sp
            ball.p = ball.p + ball.v * dt
            st = ball.p - base + np.array([0, 0, 0.75])
            stopper = be._dyn is not None and be._dyn.reflex.name() == "fake:stop@1"
            if stopper and 0.30 <= st[0] <= 0.45 and abs(st[1]) <= 0.2 and sp > 0:
                ball.v[:] = 0.0
                ctr.pairs.append(["follower_l_left_finger", "/World/Props/stone_ball/geom", 3.0, 5.0, 1, 2])
            be._t += dt

        srv = O(_tick=tick, arms={"left": O(q_target=None, gripper_target=None)})
        return be, srv
    return make


@unittest.skipUnless(np is not None, "numpy is not on this machine's python (the box runner needs it)")
class Runner(unittest.TestCase):
    def lab(self, tmp):
        lab = Path(tmp) / "lab"
        (lab / "scenes/stage").mkdir(parents=True)
        (lab / "robots").mkdir()
        (lab / "scenes/stage/physical_ai_lab_stage.usda").write_text(LAB_STAGE)
        (lab / "robots/openyam_cell.usda").write_text("#usda 1.0\n")
        (lab / "REVISION.json").write_text(json.dumps({"repo_commit": "9ddb6bf4319aee354da0c690ea3f01c32c8bfa92"}))
        return lab

    def test_hold_episode_scores_do_nothing(self):
        from tasks.kit.dyn import runner as DR
        with tempfile.TemporaryDirectory() as tmp:
            lab, log = self.lab(tmp), {}
            e = DS.episode_spec(PKG, "nominal", "reg", 960000, DS.reflex_hold())
            res = DR.run_episode(e, Path(tmp) / "ep", PKG, lab, make_server=make_fake(log), log=lambda *a: None)
            self.assertTrue(res["valid"], res.get("invalid_reason"))
            self.assertEqual(res["dyn"]["run_score"], 0.0)
            self.assertEqual(log["spec"]["kind"], "hold")
            self.assertEqual(log["resets"], [DS.attempt_seed(960000, k) for k in range(5)])
            for k in range(5):
                self.assertTrue((Path(tmp) / "ep" / f"att{k}.json.gz").is_file())
                z = np.load(Path(tmp) / "ep" / "arm" / f"a{k}.npz")
                self.assertEqual(z["q"].shape[1], 8)
            # the saved states re-judge to the same result (the devbox pull side)
            again = DJ.judge_dir(Path(tmp) / "ep", DS.load(PKG))
            self.assertEqual(again["dyn"]["credits"], res["dyn"]["credits"])
            self.assertEqual([a["zero_class"] != [] for a in res["dyn"]["attempts"]], [True] * 5)
            rows = [json.loads(x) for x in (Path(tmp) / "ep" / "rows.jsonl").read_text().splitlines()]
            self.assertEqual([r["kind"] for r in rows], ["boot", "frames"] + ["attempt"] * 5)

    def test_stopper_episode_and_determinism(self):
        from tasks.kit.dyn import runner as DR
        with tempfile.TemporaryDirectory() as tmp:
            lab = self.lab(tmp)
            so = Path(tmp) / "fake_stop.py"
            so.write_text(STOPPER)
            src = {"source": "object", "so": str(so), "module": "fake_stop", "kind": "roll_stop"}
            e = DS.episode_spec(PKG, "v:lat20", "reg", 960081, src)
            r1 = DR.run_episode(e, Path(tmp) / "a", PKG, lab, make_server=make_fake({}), log=lambda *a: None)
            r2 = DR.run_episode(e, Path(tmp) / "b", PKG, lab, make_server=make_fake({}), log=lambda *a: None)
            self.assertTrue(r1["valid"], r1.get("invalid_reason"))
            self.assertGreater(r1["dyn"]["task_successes"], 0)
            self.assertEqual(r1["traj_shas"], r2["traj_shas"])
            self.assertEqual(r1["dyn"]["credits"], r2["dyn"]["credits"])
            a = next(x for x in r1["dyn"]["attempts"] if x["task_success"])
            self.assertEqual(a["ball_peak_N"], 5.0)
            self.assertTrue(math.isclose(a["ball_sustained_N"], 3.0 / 12, rel_tol=1e-9) or a["ball_sustained_N"] <= 3.0)

    def test_wrong_lab_and_altered_package_are_apparatus(self):
        from tasks.kit.dyn import runner as DR
        with tempfile.TemporaryDirectory() as tmp:
            lab = self.lab(tmp)
            (lab / "REVISION.json").write_text(json.dumps({"repo_commit": "83bd93649ff4cf32c1534e253b18c67d656d9922"}))
            e = DS.episode_spec(PKG, "nominal", "reg", 960000, DS.reflex_hold())
            with self.assertRaises(DR.Apparatus):
                DR.run_episode(e, Path(tmp) / "ep", PKG, lab, make_server=make_fake({}), log=lambda *a: None)
            lab = self.lab(Path(tmp) / "x")
            e["params"]["dyn"]["package_sha256"] = "0" * 64
            with self.assertRaises(DR.Apparatus):
                DR.run_episode(e, Path(tmp) / "ep2", PKG, lab, make_server=make_fake({}), log=lambda *a: None)


if __name__ == "__main__":
    unittest.main()


@unittest.skipUnless(np is not None, "numpy is not on this machine's python (the box runner needs it)")
class Gates(unittest.TestCase):
    def test_plan_rejudge_verdict_same_noise_xeng(self):
        from tasks.kit.dyn import gates as G
        from tasks.kit.dyn import runner as DR
        pl = G.plan("T1350", "frdyn", ["nominal", "v:lat20"], [16, 17])
        self.assertEqual(len(pl["episodes"]), 4)
        self.assertEqual({e["params"]["dyn"]["reflex"]["source"] for e in pl["episodes"]}, {"frdyn"})
        self.assertEqual(G._offsets("16-19"), [16, 17, 18, 19])
        with tempfile.TemporaryDirectory() as tmp:
            lab = Runner().lab(tmp)
            so = Path(tmp) / "fake_stop.py"
            so.write_text(STOPPER)
            src = {"source": "object", "so": str(so), "module": "fake_stop", "kind": "roll_stop"}
            for run in ("A", "B"):
                for c, s in (("nominal", 960016), ("v:lat20", 960096)):
                    e = DS.episode_spec(PKG, c, "reg", s, src)
                    e["scenario"] = f"T1350/{c}/reg"
                    DR.run_episode(e, Path(tmp) / run / f"T1350/nominal/object/s{s}", PKG, lab, make_server=make_fake({}),
                                   log=lambda *a: None)
            j = G.rejudge(Path(tmp) / "A")
            self.assertEqual(len(j["rows"]), 2)
            self.assertEqual(j["mismatches"], [])
            self.assertEqual(j["unjudged_attempts"], 0)
            v = G.verdict("oracle", Path(tmp) / "A")
            self.assertIn("T1350/nominal/reg", v["per_scenario"])
            self.assertEqual(G.same(Path(tmp) / "A", Path(tmp) / "B")["pass_"], True)
            nz = G.noise(Path(tmp) / "A", Path(tmp) / "B")
            self.assertEqual(nz["paired_n"], 2)
            self.assertEqual(nz["paired_mean"], 0.0)
            x = G.xeng(Path(tmp) / "A", Path(tmp) / "X")
            self.assertEqual(x["attempts"], 10)
            rows = [json.loads(r) for r in (Path(tmp) / "X/rows.jsonl").read_text().splitlines()]
            self.assertEqual(rows[0]["seed"], 0)
            self.assertEqual(len(rows[0]["contacts"][0]), 7)
            self.assertTrue((Path(tmp) / "X/arm/seed0009.npz").exists())
