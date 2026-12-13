"""L13 DYNAMICS cells: the T1350 package (B1), the kit judge (B2), the lane batch (B3), FR-dyn (B5). Stdlib only.

    python3 -m unittest tasks.kit.tests.test_dyn
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tasks.kit.dyn import judge as DJ
from tasks.kit.dyn import spec as DS

REPO = Path(__file__).resolve().parents[3]
PKG = REPO / "tasks" / "T1350"
XENG5 = Path("/data/jane-hegemon/scratch/jh-l13-dyn/xeng5")
LAB_REPO = Path("/home/operator/src/physical-ai-lab")
LAB_TREE = Path("/data/jane-hegemon/lab/9ddb6bf4319aee354da0c690ea3f01c32c8bfa92")


def task():
    return DS.load(PKG)


def rec(n=1100, release=0.1, rest_at=None, fell=False, q=None, contacts=(), ball_force=None, hook=None, k=0):
    """A synthetic attempt record: the ball rolls in along x and rests at `rest_at` from tick 300 on."""
    t = task()
    J = t["dyn"]["judge"]
    dt = 1 / 240
    R, zt = 0.014, 0.75
    P, V = [], []
    for i in range(n):
        if rest_at is not None and i >= 300:
            p, v = [rest_at[0], rest_at[1], zt + R], 0.0
        else:
            p, v = [0.9 - 0.3 * i * dt, 0.0, zt + R], 0.3
        if fell and i >= 600:
            p = [p[0], p[1], zt + R - 0.05]
        P.append(p)
        V.append(v)
    meta = dict(seed=7680000 + k, k=k, side="front", speed=0.3, release=release, dt=dt, ball_r=R, zt_station=zt,
                ticks_expected=n, t_end=n * dt)
    r = dict(meta=meta, ball_p=P, ball_speed=V, ball_force=ball_force or [0.0] * n, ball_force_max=[0.0] * n,
             q_deg=q or [[0.0, 100.0, 100.0, -90.0, 0.0, 0.0]] * n, contacts=list(contacts),
             hook=hook or dict(reflex="rust:trap@0.4", ticks=n, missed=0, overruns=0, errors=0, first_error=None))
    r["runner_success"] = DJ.task_verdict(r, J)["success"]
    return r


class Package(unittest.TestCase):
    def test_loads_and_kit_shape(self):
        t = task()
        self.assertEqual(t["id"], "T1350")
        self.assertEqual(t["conditions"], ["nominal", "v:lat0", "v:lat20"])
        self.assertEqual(t["profiles"], ["reg", "hard"])
        self.assertEqual(t["exam_profiles"], ["reg"])
        self.assertEqual(t["physics_hz"], 960)
        self.assertEqual(t["dyn"]["lab_commit"], "9ddb6bf")
        self.assertEqual((t["dyn"]["K"], t["dyn"]["worst_k"]), (5, 2))
        self.assertTrue(DS.is_dynamics(t))
        self.assertIn(PKG, DS.tasks_in(REPO / "tasks"))

    def test_seeds_are_the_kit_scheme_and_attempts_distinct(self):
        t = task()
        self.assertEqual(DS.cell_seed(t, "nominal", "reg", 0), 960000)
        self.assertEqual(DS.cell_seed(t, "v:lat0", "reg", 3), 960043)
        self.assertEqual(DS.cell_seed(t, "v:lat20", "reg", 16), 960096)
        seeds = {DS.attempt_seed(DS.cell_seed(t, c, "reg", o), k) for c in t["conditions"] for o in range(20) for k in range(5)}
        self.assertEqual(len(seeds), 3 * 20 * 5)

    def test_launcher_deterministic_and_in_spec(self):
        t = task()
        a = DS.attempts(t, 960000, "reg")
        self.assertEqual(a, DS.attempts(t, 960000, "reg"))
        self.assertNotEqual(a, DS.attempts(t, 960001, "reg"))
        L = t["dyn"]["launcher"]
        sides = set()
        for s in range(960000, 960200):
            for x in DS.attempts(t, s, "reg"):
                sides.add(x["side"])
                self.assertTrue(0.2 <= x["speed"] <= 0.5)
                self.assertTrue(0.0 <= x["release"] <= 0.3)
                self.assertAlmostEqual(math.hypot(*x["v0"]), x["speed"], places=12)
                if x["side"] == "front":
                    self.assertEqual(x["p0"][0], L["front_x"])
                else:
                    self.assertEqual(abs(x["p0"][1]), L["side_y"])
        self.assertEqual(sides, {"front", "left", "right"})
        # a pinned draw: the launcher's stream may never change under a frozen exam
        x = DS.launch(t, 7680000, "reg")
        self.assertEqual(x["side"], "front")
        self.assertAlmostEqual(x["speed"], 0.43887783216239157, places=15)

    def test_gate_page_is_never_an_exam_seed(self):
        from stage import exam as X
        t = task()
        seeds = [DS.gate_seed(t, c, "reg", o) for c in t["conditions"] for o in range(20)]
        self.assertEqual((min(seeds), max(seeds)), (980000, 980099))
        for s in seeds:
            for split in ("dev", "guard", "heldout", "train", "parity"):
                with self.assertRaises(X.Refused):
                    X.check_seed(s, split)
        with self.assertRaises(ValueError):
            DS.gate_seed(t, "nominal", "reg", 20)

    def test_episode_spec(self):
        e = DS.episode_spec(PKG, "v:lat20", "reg", 960080, DS.reflex_library("jhlib_0123abcd"))
        self.assertEqual(e["batch_module"], "tasks.kit.dynbatch")
        self.assertEqual(e["policy"], "scripted")
        d = e["params"]["dyn"]
        self.assertEqual((d["tid"], d["latency_s"], d["K"], d["physics_hz"]), ("T1350", 0.020, 5, 960))
        self.assertEqual(len(d["attempts"]), 5)
        self.assertEqual(d["tracker"]["rate_hz"], 200.0)
        o = DS.episode_spec(PKG, "nominal", "reg", 960000, DS.reflex_ref("oracle"))
        self.assertEqual(o["policy"], "oracle")
        self.assertEqual(o["params"]["dyn"]["tracker"]["latency_s"], 0.0)
        with self.assertRaises(ValueError):
            DS.episode_spec(PKG, "v:nope", "reg", 960000, DS.reflex_hold())
        with self.assertRaises(ValueError):
            DS.episode_spec(PKG, "nominal", "reg", 960000, {"source": "mystery"})

    def test_public_config_has_no_planner_knobs(self):
        pub = DS.public_config(PKG, "nominal")
        for k in ("robot", "q_park", "ceil", "table_z", "ball_r", "band", "tracker", "action_latency_s", "joint_ref_rad"):
            self.assertIn(k, pub)
        knobs = json.loads((PKG / "ref/trap04_knobs.json").read_text())
        self.assertFalse(set(knobs) & (set(pub) - {"sigma_m"}), "planner knobs leak into the public config")
        self.assertEqual(pub["band"], [0.25, 0.5, 0.25])

    @unittest.skipUnless((XENG5 / "trap04_cfg_lat10.json").exists(), "the xeng5 cards' configs (/data) are not on this machine")
    def test_oracle_and_trap_config_rebuild_the_carded_one(self):
        for lat, f in ((0.0, "trap04_cfg_lat0.json"), (0.010, "trap04_cfg_lat10.json"), (0.020, "trap04_cfg_lat20.json")):
            card = json.loads((XENG5 / f).read_text())
            cond = {0.0: "v:lat0", 0.010: "nominal", 0.020: "v:lat20"}[lat]
            orc = DS.ref_config(PKG, "oracle", cond)
            ovr = DS.ref_manifest(PKG, "oracle")["override"]
            self.assertEqual(orc, {**card, **ovr})   # the oracle (rust:oracle@1): trap@0.4's card + its privileged knobs
            self.assertEqual(orc["sigma_m"], 0.0005)
            self.assertAlmostEqual(orc["a_rr"], 0.005 * 9.81 / 1.4, places=12)
            self.assertEqual(DS.ref_config(PKG, "trap04", cond), card)   # the carded reflex, exactly

    def test_frdyn_frozen_by_digest(self):
        m = DS.ref_manifest(PKG, "frdyn")
        self.assertEqual(hashlib.sha256((PKG / m["object"]).read_bytes()).hexdigest(), m["object_sha256"])
        self.assertEqual(m["object_sha256"][:8], "85245502")   # xeng5: dyn-reflex 3231bb0, rebuilt bit-identical
        cfgs = [DS.ref_config(PKG, "frdyn", c) for c in task()["conditions"]]
        self.assertTrue(all(c == cfgs[0] for c in cfgs), "FR-dyn has a fixed latency offset: one config for every cell")
        self.assertEqual((cfgs[0]["sigma_a"], cfgs[0]["window_s"], cfgs[0]["d_cush"], cfgs[0]["action_latency_s"]),
                         (1e-4, 0.1, 0.005, 0.010))
        self.assertEqual(DS.episode_spec(PKG, "v:lat20", "reg", 960080, DS.reflex_ref("frdyn"))["params"]["dyn"]["tracker"],
                         task()["dyn"]["tracker"])

    def test_package_digest_covers_the_object(self):
        d0 = DS.package_digest(PKG)
        with tempfile.TemporaryDirectory() as tmp:
            dst = Path(tmp) / "T1350"
            subprocess.run(["cp", "-r", str(PKG), str(dst)], check=True, timeout=60)
            self.assertEqual(DS.package_digest(dst), d0)
            b = bytearray((dst / "ref/jldyn_rs.abi3.so").read_bytes())
            b[1000] ^= 1
            (dst / "ref/jldyn_rs.abi3.so").write_bytes(bytes(b))
            self.assertNotEqual(DS.package_digest(dst), d0)

    def test_run_score(self):
        self.assertEqual(DS.run_score([1, 1, 1, 1, 1]), 1.0)
        self.assertEqual(DS.run_score([0, 0, 0, 0, 0]), 0.0)
        self.assertAlmostEqual(DS.run_score([1, 1, 1, 1, 0]), 0.5 * 0.8 + 0.5 * 0.5)
        self.assertAlmostEqual(DS.run_score([1, 1, 1, 0, 0]), 0.3)
        self.assertEqual(math.ceil(5 / 3), 2)


class Judge(unittest.TestCase):
    J = None

    def setUp(self):
        self.J = task()["dyn"]["judge"]

    def test_success_and_task_miss(self):
        a = DJ.judge_attempt(rec(rest_at=(0.40, 0.0)), self.J)
        self.assertTrue(a["success"], a)
        self.assertIsNone(a["invalid"])
        b = DJ.judge_attempt(rec(rest_at=(0.20, 0.0)), self.J)   # short of the band
        self.assertFalse(b["success"])
        self.assertTrue(b["rules"]["task"])
        r = rec(rest_at=(0.40, 0.0), n=500)
        r["meta"]["ticks_expected"] = 1100
        c = DJ.judge_attempt(r, self.J)
        self.assertIn("short record", c["invalid"])

    def test_hold_needs_a_full_second(self):
        r = rec(rest_at=(0.40, 0.0), n=300 + 239)
        r["meta"]["ticks_expected"] = 539
        r["runner_success"] = False
        self.assertTrue(DJ.judge_attempt(r, self.J)["rules"]["task"])
        r = rec(rest_at=(0.40, 0.0), n=300 + 241)
        r["meta"]["ticks_expected"] = 541
        self.assertTrue(DJ.judge_attempt(r, self.J)["success"])

    def test_fell_off(self):
        a = DJ.judge_attempt(rec(rest_at=(0.40, 0.0), fell=True), self.J)
        self.assertTrue(a["fell"])
        self.assertTrue(a["rules"]["task"])

    def test_joint_range(self):
        q = [[0.0, 100.0, 100.0, -90.0, 0.0, 0.0]] * 1100
        q = q[:500] + [[0.0, 100.0, 100.0, -95.4, 0.0, 0.0]] + q[501:]
        self.assertFalse(DJ.judge_attempt(rec(rest_at=(0.4, 0), q=q), self.J)["rules"]["range"])   # 0.4 deg past: inside the tol
        q[500] = [0.0, 100.0, 100.0, -95.6, 0.0, 0.0]
        a = DJ.judge_attempt(rec(rest_at=(0.4, 0), q=q), self.J)
        self.assertTrue(a["rules"]["range"])
        self.assertFalse(a["success"])
        self.assertAlmostEqual(a["max_excess_deg"][3], 0.6, places=6)

    def contact(self, link, other, f):
        return dict(link=link, other=other, f_max=f, steps=10, points_max=1, t_first=1.0, t_last=1.1)

    def test_contact_classes(self):
        self.assertEqual(DJ.classify("follower_l_left_finger", "follower_l_right_finger"), "jaw")
        self.assertEqual(DJ.classify("follower_l_left_finger", "/World/Props/stone_ball/geom"), "ball")
        self.assertEqual(DJ.classify("follower_l_hand", "follower_l_link5"), "self")
        self.assertEqual(DJ.classify("follower_l_link0", "/World/Bench/left_arm/bracket/mount"), "self")
        self.assertEqual(DJ.classify("follower_l_link0", "/World/Bench/bracket/plate"), "mount")
        self.assertEqual(DJ.classify("follower_l_left_finger", "/World/Table/top"), "tip_table")
        self.assertEqual(DJ.classify("follower_l_link4", "/World/Table/top"), "strike")
        self.assertEqual(DJ.classify("follower_l_left_finger", "/World/Rig/post"), "strike")

    def test_strike_self_and_zero_pose_class(self):
        C = self.contact
        a = DJ.judge_attempt(rec(rest_at=(0.4, 0), contacts=[C("follower_l_hand", "follower_l_link5", 0.0),
                                                            C("follower_l_left_finger", "follower_l_right_finger", 50.0)]), self.J)
        self.assertTrue(a["success"], a)
        self.assertEqual(len(a["zero_class"]), 1)
        a = DJ.judge_attempt(rec(rest_at=(0.4, 0), contacts=[C("follower_l_hand", "follower_l_link5", 3.0)]), self.J)
        self.assertTrue(a["rules"]["self"])
        a = DJ.judge_attempt(rec(rest_at=(0.4, 0), contacts=[C("follower_l_link3", "follower_l_link6", 0.1)]), self.J)
        self.assertTrue(a["rules"]["self"])
        a = DJ.judge_attempt(rec(rest_at=(0.4, 0), contacts=[C("follower_l_link4", "/World/Table/top", 0.5)]), self.J)
        self.assertTrue(a["rules"]["strike"])
        self.assertFalse(a["success"])

    def test_fingertip_force(self):
        C = self.contact
        a = DJ.judge_attempt(rec(rest_at=(0.4, 0), contacts=[C("follower_l_left_finger", "/World/Table/top", 68.9)]), self.J)
        self.assertTrue(a["success"])
        a = DJ.judge_attempt(rec(rest_at=(0.4, 0), contacts=[C("follower_l_left_finger", "/World/Table/top", 69.5)]), self.J)
        self.assertTrue(a["rules"]["tipF"])
        self.assertFalse(a["tip_over_near"])

    def test_ball_sustained_window(self):
        bf = [0.0] * 1100
        for i in range(400, 411):          # 11 ticks (45.8 ms) at 120 N: the 12-tick (50 ms) mean is 110 N
            bf[i] = 120.0
        a = DJ.judge_attempt(rec(rest_at=(0.4, 0), ball_force=bf), self.J)
        self.assertTrue(a["rules"]["ballF"])
        bf = [0.0] * 1100
        for i in range(400, 406):          # 6 ticks at 120 N: the 50 ms mean 60 N (a momentary impact: reported only)
            bf[i] = 120.0
        a = DJ.judge_attempt(rec(rest_at=(0.4, 0), ball_force=bf), self.J)
        self.assertFalse(a["rules"]["ballF"])
        self.assertEqual(DJ.window_max_mean([1, 2, 3], 12), 2.0)

    def test_missed_and_overrun_share(self):
        h = dict(reflex="x", ticks=1000, missed=10, overruns=0, errors=0)
        self.assertFalse(DJ.judge_attempt(rec(rest_at=(0.4, 0), hook=h), self.J)["rules"]["missed"])
        h["missed"] = 11
        self.assertTrue(DJ.judge_attempt(rec(rest_at=(0.4, 0), hook=h), self.J)["rules"]["missed"])
        h = dict(reflex="x", ticks=1000, missed=0, overruns=11, errors=0)
        self.assertTrue(DJ.judge_attempt(rec(rest_at=(0.4, 0), hook=h), self.J)["rules"]["overrun"])

    def test_invalid_is_not_a_failure(self):
        r = rec(rest_at=(0.4, 0))
        r["contacts"] = None
        self.assertEqual(DJ.judge_attempt(r, self.J)["invalid"], "contact report off")
        r = rec(rest_at=(0.4, 0))
        r["ball_p"][10] = [float("nan"), 0, 0.764]
        self.assertEqual(DJ.judge_attempt(r, self.J)["invalid"], "non-finite state")
        r = rec(rest_at=(0.4, 0))
        r["ball_speed"][10] = 40.0
        self.assertIn("blow-up", DJ.judge_attempt(r, self.J)["invalid"])
        r = rec(rest_at=(0.4, 0))
        r["runner_success"] = False
        self.assertIn("task verdict differs", DJ.judge_attempt(r, self.J)["invalid"])
        r = rec(rest_at=(0.4, 0))
        r["ball_speed"][10] = 10.5                       # over BLOWUP_SPEED on the table: a blow-up
        self.assertIn("blow-up", DJ.judge_attempt(r, self.J)["invalid"])
        r = rec(rest_at=(0.4, 0))
        r["ball_p"][10], r["ball_speed"][10] = [0.6, 0.0, 0.85], 10.5   # above the table: still a blow-up
        self.assertIn("blow-up", DJ.judge_attempt(r, self.J)["invalid"])
        r = rec(rest_at=(0.4, 0))
        r["ball_p"][10], r["ball_speed"][10] = [0.6, 0.0, 0.764 - 0.003], 10.5   # inside the 4 mm line: on the table
        self.assertIn("blow-up", DJ.judge_attempt(r, self.J)["invalid"])
        r = rec(rest_at=(0.4, 0))
        r["ball_p"][10] = [float("inf"), 0.0, -7.0]       # non-finite is checked on every tick, off the table too
        self.assertEqual(DJ.judge_attempt(r, self.J)["invalid"], "non-finite state")

    def test_free_fall_off_the_table_is_a_valid_miss(self):
        """The live hold gate (s980080 att 2): a missed ball rolls off the table top and falls freely to z = -7.1 m at
        12.4 m/s before the attempt ends. Gravity gives that speed; it is a task failure (credit 0), not a blow-up."""
        n, dt, zt, R = 963, 1 / 240, 0.75, 0.014
        r = rec(n=n)
        P, V = r["ball_p"], r["ball_speed"]
        t_off = 500                                    # rolls off the edge at 1.0 m/s, then free fall
        for i in range(t_off, n):
            t = (i - t_off) * dt
            vz = 9.81 * t
            P[i] = [P[t_off - 1][0] - 1.0 * t, 0.0, zt + R - 0.5 * 9.81 * t * t]
            V[i] = math.hypot(1.0, vz)
        self.assertLess(P[-1][2], -7.0)
        self.assertGreater(V[-1], 12.0)
        r["runner_success"] = DJ.task_verdict(r, self.J)["success"]
        a = DJ.judge_attempt(r, self.J)
        self.assertIsNone(a["invalid"])
        self.assertEqual(a["credit"], 0.0)
        self.assertTrue(a["rules"]["task"])
        self.assertTrue(a["fell"])
        # the same fall with a 10.5 m/s spike before it left the table top is still a blow-up
        r["ball_speed"][t_off - 5] = 10.5
        self.assertIn("blow-up", DJ.judge_attempt(r, self.J)["invalid"])

    def test_task_verdict_differs_is_invalid(self):
        r = rec(rest_at=(0.4, 0))
        r["runner_success"] = False
        self.assertIn("task verdict differs", DJ.judge_attempt(r, self.J)["invalid"])
        r = rec(rest_at=(0.4, 0), hook=dict(reflex="rust:trap@0.4", ticks=1100, missed=3, overruns=0, errors=3, first_error="x"))
        self.assertIn("frozen reference errored", DJ.judge_attempt(r, self.J, source="frdyn")["invalid"])
        self.assertIsNone(DJ.judge_attempt(r, self.J, source="library")["invalid"])   # the candidate's own error: judged
        self.assertEqual(DJ.judge_attempt(None, self.J)["invalid"], "attempt record missing")

    def test_episode(self):
        t = task()
        recs = [rec(rest_at=(0.4, 0), k=0), rec(rest_at=(0.2, 0), k=1), rec(rest_at=(0.4, 0.1), k=2),
                rec(rest_at=(0.45, -0.2), k=3), rec(rest_at=(0.6, 0), k=4)]
        e = DJ.judge_episode(recs, t)
        self.assertTrue(e["valid"])
        self.assertEqual(e["dyn"]["credits"], [1.0, 0.0, 1.0, 1.0, 0.0])
        self.assertAlmostEqual(e["score"], 0.3)
        self.assertEqual(e["dyn"]["fail_by_rule"]["task"], 2)
        self.assertFalse(e["success"])
        bad = list(recs)
        bad[3] = None
        e = DJ.judge_episode(bad, t)
        self.assertFalse(e["valid"])
        self.assertIsNone(e["score"])
        self.assertIn("attempt", e["invalid_reason"])
        lines = DJ.card_lines([DJ.judge_episode(recs, t)])
        self.assertEqual((lines["attempts"], lines["successes"], lines["joint_range"]["inside"]), (5, 3, 5))

    def test_attempt_file_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            r = rec(rest_at=(0.4, 0))
            DJ.write_attempt(Path(tmp) / "att0.json.gz", r)
            self.assertEqual(DJ.read_attempt(Path(tmp) / "att0.json.gz"), r)
            self.assertIsNone(DJ.read_attempt(Path(tmp) / "att9.json.gz"))


FAKE_RUNNER = '''
import json, sys, time, os
a = sys.argv
spec, out = a[a.index("--spec") + 1], a[a.index("--out") + 1]
mode = os.environ.get("FAKE_MODE", "ok")
if mode == "hang":
    time.sleep(60)
if mode == "crash":
    sys.exit(3)
json.dump({"valid": True, "score": 0.7, "success": False, "dyn": {"run_score": 0.7}}, open(out + "/result.json", "w"))
'''


class Batch(unittest.TestCase):
    def test_ep_rel_matches_lanes(self):
        from stage import lanes as LN
        from tasks.kit import dynbatch as DB
        for src in (DS.reflex_library("jhlib_x"), DS.reflex_ref("frdyn"), DS.reflex_ref("oracle"), DS.reflex_hold()):
            e = DS.episode_spec(PKG, "v:lat0", "reg", 960040, src)
            self.assertEqual(DB.ep_rel(e), LN.ep_rel(e))

    def test_run_one_ok_crash_timeout(self):
        from tasks.kit import dynbatch as DB
        e = DS.episode_spec(PKG, "nominal", "reg", 960000, DS.reflex_hold())
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "fakerun.py").write_text(FAKE_RUNNER)
            env0 = dict(os.environ)
            os.environ["PYTHONPATH"] = tmp + os.pathsep + env0.get("PYTHONPATH", "")
            try:
                os.environ["FAKE_MODE"] = "ok"
                r = DB.run_one(e, Path(tmp) / "out", 30, runner="fakerun")
                self.assertTrue(r["valid"])
                self.assertTrue((Path(tmp) / "out" / DB.ep_rel(e) / "spec.json").is_file())
                os.environ["FAKE_MODE"] = "crash"
                r = DB.run_one(e, Path(tmp) / "out", 30, runner="fakerun")
                self.assertFalse(r["valid"])
                self.assertIn("rc 3", r["invalid_reason"])
                os.environ["FAKE_MODE"] = "hang"
                r = DB.run_one(e, Path(tmp) / "out", 2, runner="fakerun")
                self.assertFalse(r["valid"])
                self.assertTrue(r["timed_out"])
            finally:
                os.environ.clear()
                os.environ.update(env0)

    def test_plan_refuses_static_specs(self):
        from tasks.kit import dynbatch as DB
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "plan.json").write_text(json.dumps({"episodes": [{"task": "T399", "seed": 960000}]}))
            self.assertEqual(DB.main(["--plan", str(Path(tmp) / "plan.json"), "--out", tmp]), 2)


class Stage(unittest.TestCase):
    @unittest.skipUnless((LAB_REPO / ".git").exists(), "the lab repo (physical-ai-lab, lab-l13) is not on this machine")
    def test_stage_from_the_lab_l13_tree(self):
        from tasks.kit.dyn import runner as DR
        txt = subprocess.run(["git", "-C", str(LAB_REPO), "show", "9ddb6bf:scenes/stage/physical_ai_lab_stage.usda"],
                             capture_output=True, text=True, timeout=60, env={**os.environ, "GIT_TERMINAL_PROMPT": "0"}).stdout
        t = task()
        e = DS.episode_spec(PKG, "v:lat20", "reg", 960080, DS.reflex_ref("frdyn"))
        r = DR.resolve_reflex(e["params"]["dyn"], PKG)
        hs = DR.hook_spec(t, e["params"]["dyn"], r)
        s = DR.stage_text(txt, "/lab/robots/openyam_cell.usda", t, hs)
        self.assertIn("physxScene:timeStepsPerSecond = 960", s)
        self.assertNotIn("timeStepsPerSecond = 480", s)
        self.assertIn('double "exowatt:c_rr" = 0.005', s)
        self.assertIn("float physxRigidBody:angularDamping = 0\n", s)
        line = next(x for x in s.splitlines() if "exowatt:dyn_reflex" in x)
        spec = json.loads(json.loads(line.split("=", 1)[1].strip()))
        self.assertEqual((spec["kind"], spec["action_latency_s"], spec["rate_hz"], spec["mode"]), ("trap", 0.02, 240.0, "measure"))
        self.assertEqual(spec["config"]["action_latency_s"], 0.010)   # FR-dyn's fixed latency offset
        self.assertEqual(spec["frame_origin"], [0.07974, 0.3055, -0.70999])
        self.assertTrue(spec["arm_states"])

    @unittest.skipUnless((XENG5 / "xg_run4.py").exists() and (LAB_TREE / "scenes").is_dir(),
                         "the carded driver (scratch xeng5) or the lab tree /data/jane-hegemon/lab/9ddb6bf... is not on this machine")
    def test_stage_is_the_carded_one(self):
        """G-D3's premise: the packaged episode stage is xg_run4.write_stage's (the 70 / 100 PhysX card), byte for
        byte but the doc line, for the same hook spec."""
        import importlib.util
        from tasks.kit.dyn import runner as DR
        env = {"JH_LH_LAB": str(LAB_TREE), "JH_LH_BASE": "0.07974,0.3055,0.88201", "JH_RS_CRR": "0.005", "JH_XG_HZ": "960",
               "JH_XG_CFG": str(XENG5 / "trap04_cfg_lat10.json"), "JH_XG_ORIGIN": "0.07974,0.3055,-0.70999"}
        old_env, old_argv = dict(os.environ), list(sys.argv)
        with tempfile.TemporaryDirectory() as tmp:
            os.environ.update(env)
            sys.argv = ["xg_run4.py", "trap", str(Path(tmp) / "out")]
            try:
                sp = importlib.util.spec_from_file_location("xg_run4_card", XENG5 / "xg_run4.py")
                xg = importlib.util.module_from_spec(sp)
                sp.loader.exec_module(xg)
                t = task()
                for cond, src in (("nominal", "oracle"), ("v:lat20", "frdyn")):
                    e = DS.episode_spec(PKG, cond, "reg", 960016, DS.reflex_ref(src))
                    hs = DR.hook_spec(t, e["params"]["dyn"], DR.resolve_reflex(e["params"]["dyn"], PKG))
                    a = xg.write_stage(Path(tmp) / "xg.usda", hs).read_text()
                    b = DR.stage_text((LAB_TREE / "scenes/stage/physical_ai_lab_stage.usda").read_text(),
                                      str((LAB_TREE / "robots/openyam_cell.usda").resolve()), t, hs)
                    strip = lambda s: [ln.rstrip() for ln in s.splitlines() if ln.strip() and "doc =" not in ln]  # noqa: E731
                    self.assertEqual(strip(a), strip(b), cond)
            finally:
                os.environ.clear()
                os.environ.update(old_env)
                sys.argv = old_argv

    def test_resolve_reflex(self):
        from tasks.kit.dyn import runner as DR
        d = DS.episode_spec(PKG, "nominal", "reg", 960000, DS.reflex_hold())["params"]["dyn"]
        self.assertEqual(DR.resolve_reflex(d, PKG)["kind"], "hold")
        with tempfile.TemporaryDirectory() as tmp:
            lib = Path(tmp) / "jhlib_abcd1234" / "library"
            lib.mkdir(parents=True)
            os.environ["JH_DYN_LIBS"] = tmp
            try:
                d = DS.episode_spec(PKG, "nominal", "reg", 960000, DS.reflex_library("jhlib_abcd1234"))["params"]["dyn"]
                r = DR.resolve_reflex(d, PKG)
                self.assertEqual(r["kind"], "hold")
                self.assertIn("no built module", r["absent"])
                so = lib / "jlib.abi3.so"
                so.write_bytes(b"not an object")
                man = {"artifact": "library/jlib.abi3.so", "sha256": hashlib.sha256(b"not an object").hexdigest()}
                (lib / "build.json").write_text(json.dumps(man))
                r = DR.resolve_reflex(d, PKG, probe_fn=lambda *a: {"ok": False, "why": "no attribute 'Reflex'"})
                self.assertEqual(r["kind"], "hold")
                self.assertIn("no 'roll_stop' reflex", r["absent"])
                r = DR.resolve_reflex(d, PKG, probe_fn=lambda *a: {"ok": True, "name": "jane:stop@1"})
                self.assertEqual((r["kind"], r["module"], r["name"]), ("roll_stop", "jlib", "jane:stop@1"))
                self.assertIn("robot", r["config"])
                so.write_bytes(b"altered")
                with self.assertRaises(DR.Apparatus):
                    DR.resolve_reflex(d, PKG, probe_fn=lambda *a: {"ok": True})
            finally:
                os.environ.pop("JH_DYN_LIBS", None)

    def test_probe_hold_module(self):
        from tasks.kit.dyn import runner as DR
        r = DR.probe(str(DR.HOLD), "jl_dyn_hold", "hold", {"q_park": [0] * 6})
        self.assertEqual(r, {"ok": True, "name": "hold@1"})
        r = DR.probe(str(DR.HOLD) + ".missing", "x", "hold", {})
        self.assertFalse(r["ok"])

    def test_frozen_object_altered_is_apparatus(self):
        from tasks.kit.dyn import runner as DR
        with tempfile.TemporaryDirectory() as tmp:
            dst = Path(tmp) / "T1350"
            subprocess.run(["cp", "-r", str(PKG), str(dst)], check=True, timeout=60)
            d = DS.episode_spec(dst, "nominal", "reg", 960000, DS.reflex_ref("frdyn"))["params"]["dyn"]
            self.assertEqual(DR.resolve_reflex(d, dst)["kind"], "trap")
            (dst / "ref/jldyn_rs.abi3.so").write_bytes(b"x")
            with self.assertRaises(DR.Apparatus):
                DR.resolve_reflex(d, dst)

    def test_package_digest_invariant_to_cellpkg_strip(self):
        from stage import cellpkg as CP
        self.assertEqual(DS.TASK_JSON_DROP, CP.TASK_JSON_DROP)
        with tempfile.TemporaryDirectory() as tmp:
            dst = Path(tmp) / "T1350"
            subprocess.run(["cp", "-r", str(PKG), str(dst)], check=True, timeout=60)
            raw_d = DS.package_digest(dst)
            for rel in DS.PACKAGE_FILES:
                p = dst / rel
                if p.exists() and rel.endswith((".json", ".py")):
                    p.write_bytes(CP.strip_text(rel, p.read_bytes()))
            self.assertEqual(DS.package_digest(dst), raw_d)
            tj = json.loads((dst / "task.json").read_text())
            tj["horizon_s"] = float(tj.get("horizon_s", 30.0)) + 1.0
            (dst / "task.json").write_text(json.dumps(tj))
            self.assertNotEqual(DS.package_digest(dst), raw_d)


if __name__ == "__main__":
    unittest.main()
