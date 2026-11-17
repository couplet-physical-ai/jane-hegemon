"""sim/parity/jane.py (Jane-stack parity, stdlib only): the MuJoCo spec is the Isaac cell's spec minus the Isaac
transport, sealed seeds are refused, and the paired table counts agreement the GATE.md way.

    python -m unittest discover -s sim/tests -t .
"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from sim.parity import jane as J

ISAAC_SPEC = {
    "task": "P4a", "policy": "scripted", "seed": 960001, "holdout_index": None, "params": {"seed": 960001, "ball": {"size": "d25"}},
    "chaos": {"name": "pose_far", "params": None}, "video": False, "round": None, "dev": True, "suite": "dev:chaos_v1",
    "hooks": ["floor.hook:make_hook"], "jev": {"mode": "jev"},
    "crystal": {"library": "jhlib_5a49b0d4.library.r2", "l2": "off", "log_frames": True},
    "floor": {"scenario": "P4a/v1:pose_far/hard", "profile": "hard", "cell_seed": 960001, "realtime": {"on": False},
              "faults": {"sense": {"jpeg_q": [35, 60]}}},
    "cell_key": "P4a-v1_pose_far-hard-s960001", "jh": {"seed": 960001, "phase": "dev-off"},
    "target": "ws://127.0.0.1:8900", "out": "/home/ubuntu/jh/runs/x", "stage": "learning/eval/_gen/x.usda",
    "server_env": {"LAB_GPU": "1"}, "server_script": "learning/eval/serve_eval.py",
}


def _row(success: bool, valid: bool = True, mode: str | None = None) -> dict:
    return {"valid": valid, "success_referee": success, "success_referee_strict": success, "failure_mode": mode or ("success" if success else "no_contact"),
            "hooks": ["crystal", "floor"], "hook_results": {"crystal": {"questions": {"monitor:l1": 3}, "attempts": [{"reason": "", "jev_next": None}],
                                                                       "withheld_fired": [], "library": "r2", "l2": "off"},
                                                            "floor": {"profile": "hard", "faults_applied": {"grip": 1}}}}


class TestSpec(unittest.TestCase):
    def test_isaac_transport_dropped_hook_kept(self):
        s = J.mujoco_spec(ISAAC_SPEC, "abc")
        for k in J.ISAAC_ONLY:
            self.assertNotIn(k, s)
        for k in ("params", "chaos", "hooks", "jev", "crystal", "floor", "cell_key", "seed"):
            self.assertEqual(s[k], ISAAC_SPEC[k], k)
        self.assertEqual(s["expect_scene_sha256"], "abc")
        self.assertEqual(s["jh"]["backend"], "mujoco")
        self.assertEqual(s["jh"]["isaac_cell"], "P4a-v1_pose_far-hard-s960001")
        self.assertIn("target", ISAAC_SPEC)  # the input is not mutated

    def test_sealed_seeds_refused(self):
        for bad in (900000, 930500, 955555, 959999):
            with self.assertRaises(SystemExit):
                J.mujoco_spec({**ISAAC_SPEC, "seed": bad, "floor": {"cell_seed": bad}})
        self.assertEqual(J.check_seed(960002), 960002)

    def test_names(self):
        self.assertEqual(J.cell_dir_name("v2:stall_long", "reg", 960000), "P4a-v2_stall_long-reg-s960000")
        self.assertEqual(J.chaos_name("v1:pose_far"), "pose_far")
        self.assertEqual(J.chaos_name("v2:pose_far"), "v2_pose_far")
        self.assertEqual(J.chaos_name("nominal"), "nominal")


class TestCompare(unittest.TestCase):
    def test_paired_table(self):
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            isaac, mj = t / "isaac", t / "mj"
            # isaac: s0 ok, s1 ok, s2 fail; mujoco: s0 ok, s1 fail, s2 fail (invalid s2 on neither side)
            for s, (ri, rm) in zip((960000, 960001, 960002), ((True, True), (True, False), (False, False))):
                di = isaac / J.cell_dir_name("v1:pose_far", "hard", s)
                dm = mj / "P4a" / "pose_far" / "scripted" / f"s{s}"
                for d, ok in ((di, ri), (dm, rm)):
                    d.mkdir(parents=True)
                    (d / "result.json").write_text(json.dumps(_row(ok)))
                (di / "spec.json").write_text(json.dumps({**ISAAC_SPEC, "seed": s}))
            res = J.compare(isaac, {"hard": mj}, ["v1:pose_far"], [960000, 960001, 960002])
            t_ = res["per_condition"]["v1:pose_far"]
            self.assertEqual(t_["n"], 3)
            self.assertAlmostEqual(t_["agree"], 0.6667, places=3)
            self.assertAlmostEqual(t_["abs_diff"], 0.3333, places=3)
            self.assertEqual((t_["detail"]["isaac_only"], t_["detail"]["mujoco_only"]), (1, 0))
            self.assertEqual(t_["detail"]["status"], "pending")
            self.assertEqual([d["cell"] for d in res["discordant"]], ["P4a-v1_pose_far-hard-s960001"])
            self.assertEqual(res["pooled"]["n"], 3)
            self.assertIn("pooled", J.md_table(res))
            plan = J.plan(isaac, ["v1:pose_far"], [960000, 960001], ["hard"], "sha")
            self.assertEqual(len(plan["hard"]), 2)
            with self.assertRaises(SystemExit):  # no Isaac row for reg: refused, never invented
                J.plan(isaac, ["v1:pose_far"], [960000], ["reg"], None)

    def test_profile_consistency(self):
        def pair(prof, seed, i_ok, m_ok):
            return {"cell": f"{prof}{seed}", "condition": "c", "profile": prof, "seed": seed,
                    "isaac": J.summary(_row(i_ok)), "mujoco": J.summary(_row(m_ok))}

        pc = J.profile_consistency([pair("reg", 1, True, True), pair("hard", 1, False, True),
                                    pair("reg", 2, True, False), pair("hard", 2, True, False)])
        self.assertEqual(pc["isaac"], {"n": 2, "agree": 0.5, "differ": ["c/s1"]})
        self.assertEqual(pc["mujoco"]["agree"], 1.0)

    def test_invalid_rows_not_paired(self):
        pairs = [{"cell": "a", "condition": "c", "profile": "reg", "seed": 1, "isaac": J.summary(_row(True)),
                  "mujoco": J.summary(_row(False, valid=False))}]
        t = J.table(pairs)
        self.assertEqual(t["n"], 0)
        self.assertEqual(t["detail"]["invalid"]["mujoco"], 1)


if __name__ == "__main__":
    unittest.main()
