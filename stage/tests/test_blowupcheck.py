"""The lane path's fail-loud blow-up check (lineage 12+, exam key `blowup_check`; stage/blowupcheck.py, stage/lanes.py).

Recorded examples: two lineage-11 lane episodes, trimmed (fixtures_blowup/: a P4a cell that is clean, and T984
nominal reg s960000, whose 22 g red tube ends on the floor in every repeat), and the server-log line the SET backpack
runs printed when their PhysX state went non-finite (diag/silent-freeze-scan.md). Each defect is put into a copy of a
recorded episode and must make it INVALID; the clean one must pass; a check that cannot run is apparatus.
"""
from __future__ import annotations

import copy
import json
import tempfile
import unittest
from unittest import mock
from pathlib import Path

from stage import blowupcheck as BC
from stage import lanes as L

FIX = Path(__file__).resolve().parent / "fixtures_blowup"
# recorded (silent-freeze-scan.md, jh-set-backpack F2c / O4p / O2b): one line per invalid body per frame
WARN_LINE = ("2026-11-27T19:27:36Z [Warning] [omni.physx.plugin] Invalid PhysX transform detected for "
             "/World/Era2/pouch/zip/L000 (position or orientation is not finite)")
SERVER_OK = ["[Info] [omni.kit.app] startup", "openyam-bench server: ws://127.0.0.1:9020 ready",
             "[Warning] [omni.hydra] Mesh /World/Setting/x has no normals"]


def _ep(d: Path, name: str, server: list[str] | None = SERVER_OK, mutate=None) -> Path:
    rec = json.loads((FIX / f"{name}.json").read_text())
    tr, res = copy.deepcopy(rec["trace"]), copy.deepcopy(rec["result"])
    if mutate:
        mutate(tr, res)
    ep = d / name
    ep.mkdir(parents=True, exist_ok=True)
    (ep / "trace.json").write_text(json.dumps(tr))
    (ep / "result.json").write_text(json.dumps(res))
    if server is not None:
        (ep / "server_9020.log").write_text("\n".join(server) + "\n")
    ns: dict = {}
    exec(BC.DIGEST_PY, ns)          # noqa: S102 - the probe's own box-side function, as the probe runs it
    ns["jh_digest"](str(ep))
    return ep


class Digest(unittest.TestCase):
    def test_counts_the_whole_log_and_stays_bounded(self):
        with tempfile.TemporaryDirectory() as d:
            lines = SERVER_OK + [f"[Info] step {i}" for i in range(50_000)] + [WARN_LINE] * 20_000 + ["[Error] [omni.physx] x"]
            ep = _ep(Path(d), "p4a_ok", lines)
            dg = json.loads((ep / BC.DIGEST).read_text())
            f = dg["files"][0]
            self.assertEqual((f["warn"], f["errors"], f["lines"]), (20_000, 1, len(lines)))
            self.assertEqual(len(f["warn_first"]), 10)
            self.assertLessEqual(len((ep / BC.DIGEST).read_text()), BC.DIGEST_MAX_BYTES)
            self.assertFalse((ep / "server_9020.log.tmp").exists())
            # written once: a second probe pass leaves it as it is
            before = (ep / BC.DIGEST).read_text()
            (ep / "server_9020.log").write_text("changed\n")
            ns: dict = {}
            exec(BC.DIGEST_PY, ns)   # noqa: S102
            ns["jh_digest"](str(ep))
            self.assertEqual((ep / BC.DIGEST).read_text(), before)

    def test_no_digest_before_the_result(self):
        with tempfile.TemporaryDirectory() as d:
            ep = Path(d) / "x"
            ep.mkdir()
            (ep / "server_1.log").write_text(WARN_LINE + "\n")
            ns: dict = {}
            exec(BC.DIGEST_PY, ns)   # noqa: S102
            ns["jh_digest"](str(ep))
            self.assertFalse((ep / BC.DIGEST).exists())

    def test_the_probe_carries_the_digest(self):
        self.assertIn("def jh_digest", L.PROBE)
        compile(L.PROBE.replace("QJSON", repr("{}")), "probe", "exec")
        self.assertNotIn("server_log_digest", " ".join(L.PULL_EXCLUDE))   # pulled with the episode, the log itself not


class Scan(unittest.TestCase):
    def test_recorded_clean_episode_passes(self):
        with tempfile.TemporaryDirectory() as d:
            s = BC.scan(_ep(Path(d), "p4a_ok"))
            self.assertEqual(s["verdict"], "ok", s)
            self.assertEqual(s["m"]["physx_invalid_lines"], 0)
            self.assertLess(s["m"]["max_body_speed_mps"], BC.SPEED_MPS)

    def test_invalid_physx_transform_line(self):
        with tempfile.TemporaryDirectory() as d:
            s = BC.scan(_ep(Path(d), "p4a_ok", SERVER_OK + [WARN_LINE] * 3))
            self.assertEqual(s["verdict"], "blowup")
            self.assertIn("3 'Invalid PhysX transform' line(s)", s["why"][0])

    def test_physx_capacity_overflow_line(self):
        """A GPU capacity overflow means missed contacts (SET padlock, Nov 28): INVALID, counted separately."""
        ovf = ("2026-11-28T05:40:01Z [9,912ms] [Error] [omni.physx.plugin] PhysX error: The application needs to increase "
               "PxGpuDynamicsMemoryConfig::totalAggregatePairsCapacity to 2048 , otherwise, the simulation will miss "
               "interactions")
        with tempfile.TemporaryDirectory() as d:
            s = BC.scan(_ep(Path(d), "p4a_ok", SERVER_OK + [ovf] * 2))
            self.assertEqual(s["verdict"], "blowup")
            self.assertEqual(s["m"]["physx_overflow_lines"], 2)
            self.assertTrue(any("capacity-overflow" in w for w in s["why"]), s["why"])
            s = BC.scan(_ep(Path(d) / "b", "p4a_ok", SERVER_OK))
            self.assertEqual(s["m"]["physx_overflow_lines"], 0)

    def test_recorded_tube_off_the_table(self):
        with tempfile.TemporaryDirectory() as d:
            s = BC.scan(_ep(Path(d), "t984_tube_on_floor"))
            # Hegemon Nov 28: off the table alone is a scored failure (pointer), never INVALID
            self.assertEqual(s["verdict"], "ok")
            self.assertIn("snap:tube_red off the table (from 0.816 m to 0.010 m above the floor)", s["m"]["pointers"])

    def test_non_finite_pose(self):
        def nan(tr, res):
            tr["trace"][5]["p"] = [float("nan"), 0.1, 0.0]
        with tempfile.TemporaryDirectory() as d:
            s = BC.scan(_ep(Path(d), "p4a_ok", mutate=nan))
            self.assertEqual(s["verdict"], "blowup")
            self.assertTrue(any("non-finite" in w for w in s["why"]))

    def test_body_thrown(self):
        def throw(tr, res):
            a = tr["trace"][10]
            b = tr["trace"][11]
            b["st"] = dict(b["st"])
            k = sorted(b["st"])[0]
            b["st"][k] = [a["st"][k][0] + 0.6 * (b["t"] - a["t"]) * 10, a["st"][k][1], a["st"][k][2]]
        with tempfile.TemporaryDirectory() as d:
            s = BC.scan(_ep(Path(d), "p4a_ok", mutate=throw))
            self.assertEqual(s["verdict"], "blowup")
            self.assertTrue(any("m/s between two 10 Hz samples" in w for w in s["why"]), s["why"])

    def test_robot_frozen(self):
        def freeze(tr, res):
            ex = tr["exec"]
            for i in range(10, 45):      # 35 frames at 30 Hz = 1.13 s, every reading repeated
                ex[i] = {**ex[10], "t": ex[i]["t"]}
        with tempfile.TemporaryDirectory() as d:
            s = BC.scan(_ep(Path(d), "p4a_ok", mutate=freeze))
            self.assertEqual(s["verdict"], "blowup")
            self.assertGreaterEqual(s["m"]["robot_frozen_s"], 1.0)

    def test_watch_prop_off_table_below_floor_and_far(self):
        def watch(tr, res):
            for i, e in enumerate(tr["trace"]):
                e["w"] = {"cap": [0.5, 0.0, 0.80 if i < 20 else 0.03], "bolt": [0.5, 0.1, 0.80 if i < 20 else -0.2],
                          "jar": [0.5 + (3.5 if i > 30 else 0.0) * i / 40, 0.2, 0.80]}
        with tempfile.TemporaryDirectory() as d:
            s = BC.scan(_ep(Path(d), "p4a_ok", mutate=watch))
            w = " | ".join(s["why"])
            self.assertIn("pointer: w:cap off the table", w)   # named beside the decisive ones
            self.assertIn("w:bolt below the floor", w)
            self.assertIn("w:jar", w)

    def test_dropped_on_the_floor_from_the_floor_is_not_off_the_table(self):
        def floor_ball(tr, res):      # P4a's ball_on_floor: the ball starts on the floor
            for e in tr["trace"]:
                e["w"] = {"ball": [0.3, 0.0, 0.03]}
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(BC.scan(_ep(Path(d), "p4a_ok", mutate=floor_ball))["verdict"], "ok")

    # criterion 6 (Hegemon, Nov 28: silent blow-ups with no warning line, the part tipped but stayed on the table)
    def _robot(self, mutate) -> dict:
        with tempfile.TemporaryDirectory() as d:
            return BC.scan(_ep(Path(d), "p4a_ok", mutate=mutate))

    def test_recorded_robot_is_within_every_bound(self):
        s = self._robot(None)
        self.assertLess(s["m"]["joint_speed_max"][0], BC.JOINT_SPEED_RAD_S)
        self.assertLess(s["m"]["wrist_roll_speed_max"][0], BC.WRIST_ROLL_RAD_S)
        self.assertGreater(s["m"]["finger_min_m"][0], BC.FINGER_DEFAULT_NORMAL_M)
        self.assertEqual(s["m"]["pointers"], ["kick check not run (gap: no episode.log)"])   # the fixture carries no episode.log: named
        self.assertLess(s["m"]["tau_ceiling_ratio_max"][0], BC.TAU_SPIKE_X)

    @staticmethod
    def _jump(side, j, rad_s, i=40, stay=False):
        """Frame i+1's joint j moved at rad_s from frame i: a one-frame glitch (back at frame i+2), or with `stay` a
        step that stays (every later frame shifted by the same amount)."""
        def f(tr, res):
            ex = tr["exec"]
            dt = ex[i + 1]["t"] - ex[i]["t"]
            off = ex[i][f"{side}_q"][j - 1] + rad_s * dt - ex[i + 1][f"{side}_q"][j - 1]
            for k in range(i + 1, 60 if stay else i + 2):
                q = list(ex[k][f"{side}_q"])
                q[j - 1] += off
                ex[k] = {**ex[k], f"{side}_q": q}
        return f

    def test_arm_joint_jump(self):
        s = self._robot(self._jump("left", 2, 8.0, stay=True))
        self.assertEqual(s["verdict"], "blowup")
        self.assertTrue(any(w.startswith("left J2 at 8.0 rad/s") for w in s["why"]), s["why"])
        self.assertEqual(self._robot(self._jump("left", 2, 5.0, stay=True))["verdict"], "ok")
        self.assertEqual(self._robot(self._jump("left", 5, 5.5, stay=True))["verdict"], "ok")
        s = self._robot(self._jump("left", 2, 5.0))         # 5 rad/s out and back in one frame: a glitch
        self.assertTrue(any(w.startswith("left J2 jumped") for w in s["why"]), s["why"])

    def test_wrist_roll_has_its_own_bound(self):
        def ramp(peak):        # a planned wrist roll: a smooth bell over 9 frames (L11: up to 12.9 rad/s)
            def f(tr, res):
                ex = tr["exec"]
                prof = [0.5, 3.7, 7.3, 10.4, 1.0, 10.4, 7.3, 3.7, 0.5]
                q = ex[30]["right_q"][5]
                for i, v in enumerate(prof):
                    k = 31 + i
                    q += (peak if v == 1.0 else v * peak / 12.9) / 30.0
                    ex[k] = {**ex[k], "right_q": [*ex[k]["right_q"][:5], q]}
                for k in range(31 + len(prof), 60):
                    ex[k] = {**ex[k], "right_q": [*ex[k]["right_q"][:5], q]}
            return f
        self.assertEqual(self._robot(ramp(12.9))["verdict"], "ok")
        s = self._robot(ramp(22.0))
        self.assertEqual(s["verdict"], "blowup")
        self.assertTrue(any("wrist roll J6 at 22.0" in w for w in s["why"]), s["why"])

    def test_unramped_jump_of_any_joint(self):
        s = self._robot(self._jump("right", 6, 9.0))          # below J6's bound, but out of nothing in one frame
        self.assertEqual(s["verdict"], "blowup")
        self.assertTrue(any(w.startswith("right J6 jumped: its velocity changed by 18.0 rad/s") for w in s["why"]),
                        s["why"])

    def test_a_reset_between_frames_is_not_a_jump(self):
        def gap(tr, res):
            ex = tr["exec"]
            for k in range(41, len(ex)):                  # 1 rad, but 0.5 s later (a reset / restart pre-roll)
                q = list(ex[k]["left_q"])
                q[0] += 1.0
                ex[k] = {**ex[k], "t": ex[k]["t"] + 0.5, "left_q": q}
        self.assertEqual(self._robot(gap)["verdict"], "ok")

    # the kick (Hegemon Nov 28): measured against the commanded motion, read from the routine's own move log
    MOVE = ("2026-11-26 06:57:49,141 lab_autonomy.transfer [t={t:.2f}] linear {{'label': 'x', 'side': '{side}', "
            "'waypoints': 3, 'duration': {d}, 'capacity_ok': True, 'timing': 'contact'}}")

    @staticmethod
    def _hold_from_40(tr, rad_s=0.0, joint=5):
        """The left arm holds still from frame 40 on; joint `joint` moves at rad_s for 5 frames (0.17 s) from 50."""
        ex = tr["exec"]
        hold = list(ex[40]["left_q"])
        for k in range(40, 60):
            q = list(hold)
            n = min(max(k - 49, 0), 5)
            q[joint - 1] += rad_s * (ex[49 + n]["t"] - ex[49]["t"]) if n else 0.0
            ex[k] = {**ex[k], "left_q": q}

    def _jump_into_hold(self, tr):
        self._hold_from_40(tr, 3.8)

    def _kick_ep(self, d: Path, mutate, logged_move_over_kick: bool = False) -> Path:
        ep = _ep(d, "p4a_ok", mutate=mutate)
        ex = json.loads((ep / "trace.json").read_text())["exec"]
        t40, t50 = ex[40]["t"], ex[50]["t"]
        lines = [self.MOVE.format(t=ex[0]["t"], side="left", d=round(t40 - 0.4 - ex[0]["t"], 2)),
                 self.MOVE.format(t=ex[0]["t"], side="right", d=60.0)]
        if logged_move_over_kick:
            lines.append(self.MOVE.format(t=t50 - 0.1, side="left", d=0.5))
        (ep / "episode.log").write_text("Warning: x\n" + "\n".join(lines) + "\n")
        return ep

    def _kick(self, rad_s, logged_move_over_kick: bool, joint=5):
        with tempfile.TemporaryDirectory() as d:
            return BC.scan(self._kick_ep(Path(d), lambda tr, res: self._hold_from_40(tr, rad_s, joint),
                                         logged_move_over_kick))

    def test_kick_while_the_arm_holds(self):
        s = self._kick(3.8, False)
        self.assertEqual(s["verdict"], "blowup")
        self.assertTrue(any(w.startswith("left J5 kicked: 3.8 rad/s while its arm had no commanded move") for w in s["why"]),
                        s["why"])
        self.assertEqual(s["m"]["commanded_moves"], {"left": 1, "right": 1})

    def test_the_same_motion_commanded_is_no_kick(self):
        self.assertEqual(self._kick(3.8, True)["verdict"], "ok")
        self.assertEqual(self._kick(1.5, False)["verdict"], "ok")      # below the hold bound

    def test_no_move_log_is_a_named_gap(self):
        with tempfile.TemporaryDirectory() as d:
            ep = _ep(Path(d), "p4a_ok")                     # no episode.log: commanded motion unknown
            s = BC.scan(ep)
            self.assertIsNone(s["m"]["commanded_moves"])
            self.assertEqual(s["m"]["hold_coverage"], {"left": "gap: no episode.log", "right": "gap: no episode.log"})
            self.assertEqual(s["verdict"], "ok")
            self.assertIn("kick check not run (gap: no episode.log)", s["m"]["pointers"])
            (ep / "episode.log").write_text("x learning.eval.episode EPISODE P4a vla seed 3\n")
            self.assertEqual(BC.scan(ep)["m"]["hold_coverage"]["left"], "gap: policy vla logs no plan/linear move")

    def test_scripted_with_no_move_line_holds_throughout(self):
        def still(tr, res):                                  # the routine commanded nothing: the arms stand still
            for k, f in enumerate(tr["exec"]):
                tr["exec"][k] = {**f, "left_q": tr["exec"][0]["left_q"], "right_q": tr["exec"][0]["right_q"],
                                 "left_g": 0.044, "right_g": 0.044}
        with tempfile.TemporaryDirectory() as d:
            ep = _ep(Path(d), "p4a_ok", mutate=still)
            (ep / "episode.log").write_text("2026 learning.eval.episode EPISODE T873 scripted seed 940161\n")
            s = BC.scan(ep)
            self.assertEqual(s["m"]["hold_coverage"]["right"], "scripted, no move commanded: hold throughout")
            self.assertEqual(s["verdict"], "ok")
            tr = json.loads((ep / "trace.json").read_text())
            Scan._jump("left", 4, 3.0, i=30, stay=True)(tr, {})
            (ep / "trace.json").write_text(json.dumps(tr))
            s = BC.scan(ep)
            self.assertEqual(s["verdict"], "blowup")
            self.assertTrue(any(w.startswith("left J4 kicked: 3.0 rad/s") for w in s["why"]), s["why"])

    def test_closing_hand_transient_is_a_pointer_not_a_kick(self):
        """B': T937's drawer-handle close drags the wrist (2-4.4 rad/s) while the same hand's finger falls 8 -> -9 mm."""
        def close(tr, res):
            ex = tr["exec"]
            for k in range(40, 60):                          # open, then the left hand closes from frame 46 (16 mm)
                ex[k] = {**ex[k], "left_g": max(0.044 - 0.0025 * max(k - 45, 0), 0.028)}
        def kick_while_closing(tr, res):
            close(tr, res)
            self._jump_into_hold(tr)
        with tempfile.TemporaryDirectory() as d:
            ep = self._kick_ep(Path(d), kick_while_closing)
            s = BC.scan(ep)
            self.assertEqual(s["verdict"], "ok", s["why"])
            tr = s["m"]["closing_hand_transients"]["left"]
            self.assertEqual((tr["events"], tr["joint"]), (1, 5))
            self.assertAlmostEqual(tr["max_rad_s"], 3.8, places=1)
            self.assertTrue(any(p.startswith("closing-hand transient: left J5 up to 3.8 rad/s") for p in s["m"]["pointers"]))
            rows = [{"task": "T937", "blowup_check": s}, {"task": "T937", "blowup_check": s}, {"task": "T994", "blowup_check": {}}]
            self.assertEqual(BC.transients_by_task(rows), {"T937": {"left": {"episodes": 2, "events": 2, "max_rad_s": 3.8}}})

    def test_commanded_q_per_frame_replaces_the_proxy(self):
        """Once the lab logs `<side>_q_cmd` per frame: measured against commanded at any time, no move log needed."""
        def cmd(follow: bool):
            def f(tr, res):
                ex = tr["exec"]
                for k, fr in enumerate(ex):
                    ex[k] = {**fr, "left_q_cmd": list(fr["left_q"]), "right_q_cmd": list(fr["right_q"])}
                Scan._jump("left", 3, 4.0, i=20, stay=True)(tr, res)      # the measured joint 3 jumps at frame 21
                if follow:                                                 # ... as commanded
                    for k in range(21, 60):
                        ex[k] = {**ex[k], "left_q_cmd": list(ex[k]["left_q"])}
            return f
        with tempfile.TemporaryDirectory() as d:
            s = BC.scan(_ep(Path(d) / "a", "p4a_ok", mutate=cmd(True)))
            self.assertEqual(s["m"]["hold_coverage"], {"left": "commanded q per frame", "right": "commanded q per frame"})
            self.assertEqual(s["verdict"], "ok")
            s = BC.scan(_ep(Path(d) / "b", "p4a_ok", mutate=cmd(False)))
            self.assertEqual(s["verdict"], "blowup")
            self.assertTrue(any(w.startswith("left J3 kicked: 3.6 rad/s faster than its commanded speed") for w in s["why"]),
                            s["why"])                    # 4.0 measured against the nearest recorded command (0.4)

    def test_commanded_target_step_is_no_kick(self):
        """jh-l12-cost Nov 28 (T937/T965 at 480): the commanded target STEPS in one frame (a new plan re-anchored to the
        measured pose, or a first waypoint that jumps) and the servo does not follow: not a kick. A measured jump that
        no nearby command explains still is."""
        def step(reanchor: bool, kick: bool):
            def f(tr, res):
                ex = tr["exec"]
                for k, fr in enumerate(ex):
                    ex[k] = {**fr, "left_q_cmd": list(fr["left_q"]), "right_q_cmd": list(fr["right_q"])}
                # the commanded joint 4 target leaps 0.33 rad at frame 21 (9.9 rad/s over one 1/30 s frame) and stays
                for k in range(21, len(ex)):
                    q = list(ex[k]["right_q_cmd"]); q[3] = q[3] - 0.33; ex[k] = {**ex[k], "right_q_cmd": q}
                if reanchor:          # the plan re-anchors: the command returns to the measured pose next frame
                    for k in range(22, len(ex)):
                        ex[k] = {**ex[k], "right_q_cmd": list(ex[k]["right_q"])}
                if kick:              # an unexplained measured jump of joint 2 later on
                    Scan._jump("right", 2, 4.0, i=40, stay=True)(tr, res)
            return f
        with tempfile.TemporaryDirectory() as d:
            s = BC.scan(_ep(Path(d) / "a", "p4a_ok", mutate=step(True, False)))
            self.assertEqual(s["verdict"], "ok", s["why"])
            s = BC.scan(_ep(Path(d) / "b", "p4a_ok", mutate=step(True, True)))
            self.assertEqual(s["verdict"], "blowup")
            self.assertTrue(any(w.startswith("right J2 kicked") for w in s["why"]), s["why"])

    def test_finger_below_its_task_normal_is_a_pointer_only(self):
        def g(v, kick=False):
            def f(tr, res):
                tr["exec"][50] = {**tr["exec"][50], "right_g": v}
                if kick:
                    Scan._jump("left", 2, 8.0, stay=True)(tr, res)
            return f
        s = self._robot(g(-0.0181))        # an empty hand that kept closing (no end stop): never a blow-up alone (P4a)
        self.assertEqual(s["verdict"], "ok")
        self.assertIn("right finger reading -18.1 mm, below", s["m"]["pointers"][0])
        s = self._robot(g(-0.0181, kick=True))   # with a kick it is named beside the verdict
        self.assertEqual(s["verdict"], "blowup")
        self.assertTrue(any(w.startswith("pointer: right finger reading -18.1 mm") for w in s["why"]), s["why"])
        self.assertEqual(self._robot(g(0.0060))["m"]["pointers"], ["kick check not run (gap: no episode.log)"])   # P4a's normal closed: 7.3 mm

    def test_finger_normal_is_the_tasks_own(self):
        n, src = BC.finger_normal("T914")
        self.assertAlmostEqual(n, -0.0115, places=4)      # T914's rig reads -11.4/-11.5 mm closed in every cell
        self.assertGreater(BC.finger_normal("P4a")[0], 0.005)
        self.assertIn("T914", src)
        self.assertEqual(BC.finger_normal("T000")[0], BC.FINGER_DEFAULT_NORMAL_M)

    def test_torque_spike(self):
        def tq(j, v):
            def f(tr, res):
                tau = list(tr["exec"][20]["left_tau"])
                tau[j - 1] = v
                tr["exec"][20] = {**tr["exec"][20], "left_tau": tau}
            return f
        self.assertEqual(self._robot(tq(2, -80.0))["verdict"], "ok")               # 2.9 x 28
        s = self._robot(tq(5, 35.0))                                                 # 3.5 x 10
        self.assertEqual(s["verdict"], "blowup")
        self.assertIn("left J5 torque reading 3.5 x its recorded ceiling 10 N m", s["why"][0])

    def test_capacity_trip_at_blowup_speed(self):
        line = "step failed: capacity trip on joint{}: |tau| {} N*m (peak 40.0), |dq| {} rad/s"
        with tempfile.TemporaryDirectory() as d:
            ep = _ep(Path(d), "p4a_ok")
            (ep / "episode.log").write_text("x\n" + line.format(4, "6.10", "5.20") + "\n")
            self.assertEqual(BC.scan(ep)["verdict"], "ok")                          # an ordinary trip: the policy's
            (ep / "episode.log").write_text(line.format(2, "41.30", "19.85") + "\n")
            s = BC.scan(ep)
            self.assertEqual(s["verdict"], "blowup")
            self.assertIn("capacity trip on J2 at |dq| 19.9 rad/s", s["why"][0])

    def test_prop_flung_at_a_release_lands_on_the_table(self):
        def fling(tr, res):        # the watch: on the table throughout, 7 m/s PhysX speed at one 10 Hz sample only
            for i, e in enumerate(tr["trace"]):
                e["w"] = {"cap": [0.5, 0.0, 0.80], "jar": [0.5, 0.2, 0.80 + (0.05 if i == 21 else 0.0)]}
                e["wv"] = {"cap": 0.0, "jar": 7.0 if i == 21 else 0.01}
        with tempfile.TemporaryDirectory() as d:
            s = BC.scan(_ep(Path(d), "p4a_ok", mutate=fling))
        self.assertEqual(s["verdict"], "blowup")
        self.assertTrue(any(w.startswith("wv:jar (PhysX speed at t") and "7.00 m/s" in w for w in s["why"]), s["why"])

    def test_cannot_run_is_apparatus(self):
        with tempfile.TemporaryDirectory() as d:
            ep = _ep(Path(d), "p4a_ok", server=None)          # no server log at all
            s = BC.scan(ep)
            self.assertEqual(s["verdict"], "apparatus")
            (ep / BC.DIGEST).unlink()
            self.assertEqual(BC.scan(ep)["why"], ["no server-log digest"])
            self.assertEqual(BC.scan(ep, backend="mujoco")["verdict"], "ok")   # MuJoCo: no PhysX log to read

    def test_key(self):
        self.assertIsNone(BC.key({}))
        self.assertEqual(BC.key({"blowup_check": "v1"}), "v1")
        with self.assertRaises(ValueError):
            BC.key({"blowup_check": "on"})


def _digest_v3(ep: Path) -> None:
    """The probe's digest at version 3 (blowup_check v2), replacing the v2 digest _ep wrote."""
    (ep / BC.DIGEST).unlink()
    ns: dict = {}
    exec(BC.DIGEST_PY, ns)          # noqa: S102
    ns["jh_digest"](str(ep), ver=BC.DIGEST_V3)


class V2(unittest.TestCase):
    """blowup_check v2 (L12 boundary): apparatus integrity, cap over-turn, PhysX error classes (digest v3), reversal
    kicks (report-only). v1 ignores all of them."""

    def _scan(self, d: Path, name="p4a_ok", server=SERVER_OK, mutate=None, key="v2", v3=True, log=None) -> dict:
        ep = _ep(d, name, server, mutate)
        if v3:
            _digest_v3(ep)
        if log is not None:
            (ep / "episode.log").write_text(log)
        return BC.scan(ep, key=key)

    def test_clean_episode_passes_and_v1_is_unchanged(self):
        with tempfile.TemporaryDirectory() as d:
            s1 = self._scan(Path(d) / "a", key=None, v3=False)
            s1b = self._scan(Path(d) / "b", key="v1", v3=False)
            self.assertEqual(s1, s1b)
            self.assertNotIn("reversal_kicks", s1["m"])
            self.assertNotIn("physx_error_classes", s1["m"])
            s2 = self._scan(Path(d) / "c")
            self.assertEqual(s2["verdict"], "ok", s2["why"])
            self.assertNotIn("reason", s2)
            self.assertEqual(s2["m"]["physx_error_classes"], dict.fromkeys((*BC.OVERFLOW_CLASSES, "physx_error_other"), 0))
            self.assertEqual(s2["m"]["digest_version"], 3)
            self.assertEqual({k: s2["m"]["reversal_kicks"][k]["events"] for k in ("left", "right")}, {"left": 0, "right": 0})
            for k, v in s1["m"].items():          # every v1 measure is the same under v2
                self.assertEqual(s2["m"][k], v, k) if k not in ("digest_version", "pointers") else None

    def test_apparatus_integrity_false_is_invalid(self):
        def tether(ok):
            def f(tr, res):
                res["gt"] = {**(res.get("gt") or {}), "apparatus": {"tether_intact": ok, "note": "x"}}
            return f
        with tempfile.TemporaryDirectory() as d:
            s = self._scan(Path(d) / "a", mutate=tether(False))
            self.assertEqual(s["verdict"], "blowup")
            self.assertEqual(s["reason"], "apparatus: integrity: tether_intact false")
            self.assertIn("apparatus integrity broken: tether_intact false", s["why"])
            self.assertEqual(s["m"]["apparatus_intact"], {"tether_intact": False})
            ok = self._scan(Path(d) / "b", mutate=tether(True))
            self.assertEqual(ok["verdict"], "ok")
            self.assertEqual(ok["m"]["apparatus_intact"], {"tether_intact": True})
            self.assertEqual(self._scan(Path(d) / "c", mutate=tether(False), key="v1", v3=False)["verdict"], "ok")

    def test_cap_over_turn_past_50_deg_is_invalid(self):
        def cap(deg):
            def f(tr, res):
                res["gt"] = {**(res.get("gt") or {}), "cap": {"turn_past_seat_deg": deg}}
            return f
        with tempfile.TemporaryDirectory() as d:
            s = self._scan(Path(d) / "a", mutate=cap(63.4))
            self.assertEqual(s["verdict"], "blowup")
            self.assertEqual(s["reason"], "apparatus: cap over-turn: 63.4 deg past its seat > 50")
            self.assertEqual(s["m"]["cap_turn_past_seat_deg"], 63.4)
            ok = self._scan(Path(d) / "b", mutate=cap(20.0))      # the ruled ~20 deg at 480/64: admitted, logged
            self.assertEqual(ok["verdict"], "ok")
            self.assertEqual(ok["m"]["cap_turn_past_seat_deg"], 20.0)
            self.assertEqual(self._scan(Path(d) / "c", mutate=cap(50.0))["verdict"], "ok")   # the bound itself passes
            self.assertEqual(self._scan(Path(d) / "d", mutate=cap(63.4), key="v1", v3=False)["verdict"], "ok")

    def test_physics_comes_first_in_the_reason(self):
        def both(tr, res):
            res["gt"] = {"apparatus": {"tether_intact": False}}
        with tempfile.TemporaryDirectory() as d:
            s = self._scan(Path(d), server=SERVER_OK + [WARN_LINE], mutate=both)
            self.assertEqual(s["reason"], BC.REASON_PHYSICS)
            self.assertIn("apparatus integrity broken: tether_intact false", s["why"])

    def test_physx_error_classes_per_episode(self):
        lines = {   # PhysX 5 GPU messages (the SET padlock line, and the buffer / broad-phase families)
            "capacity": "[Error] [omni.physx.plugin] PhysX error: The application needs to increase "
                        "PxGpuDynamicsMemoryConfig::foundLostAggregatePairsCapacity to 1300",
            "miss": "[Error] [omni.physx.plugin] PhysX error: ..., otherwise, the simulation will miss interactions",
            "buffer": "[Error] [omni.physx.plugin] PhysX error: Contact buffer overflow detected, please increase its size "
                      "to at least 1572864 in the scene desc!",
            "stack": "[Error] [omni.physx.plugin] PhysX error: PxGpuDynamicsMemoryConfig::collisionStackSize buffer "
                     "overflow detected, please increase its size to at least 72222224. Contacts have been dropped.",
            "broad": "[Error] [omni.physx.plugin] PhysX error: GPU broadphase: found pair count exceeds the maximum number",
            "other": "[Error] [omni.physx.plugin] PhysX error: PxRigidDynamic::setGlobalPose: pose is not valid.",
        }
        with tempfile.TemporaryDirectory() as d:
            s = self._scan(Path(d) / "a", server=SERVER_OK + list(lines.values()))
            self.assertEqual(s["m"]["physx_error_classes"],
                             {"capacity": 1, "miss_interactions": 1, "broadphase": 1, "buffer_overflow": 2,
                              "physx_error_other": 1})
            self.assertEqual(s["m"]["physx_overflow_lines"], 5)          # each overflow line once
            self.assertEqual(s["verdict"], "blowup")
            self.assertEqual(s["reason"], BC.REASON_PHYSICS)
            self.assertIn("pointer: 1 other PhysX [Error] line(s) in the server log", s["why"])
            # what digest v2 (v1's) missed: a capacity line without the miss-interactions tail and the buffer overflows
            s1 = self._scan(Path(d) / "b", server=SERVER_OK + [lines["capacity"], lines["buffer"], lines["stack"]],
                            key="v1", v3=False)
            self.assertEqual(s1["m"]["physx_overflow_lines"], 0)
            s2 = self._scan(Path(d) / "c", server=SERVER_OK + [lines["capacity"], lines["buffer"], lines["stack"]])
            self.assertEqual(s2["m"]["physx_overflow_lines"], 3)
            self.assertEqual(s2["verdict"], "blowup")
            # an other-PhysX error alone is a pointer, never decisive
            s3 = self._scan(Path(d) / "e", server=SERVER_OK + [lines["other"]])
            self.assertEqual(s3["verdict"], "ok")
            self.assertIn("1 other PhysX [Error] line(s) in the server log", s3["m"]["pointers"])

    def test_digest_v2_is_unchanged(self):
        with tempfile.TemporaryDirectory() as d:
            ep = _ep(Path(d), "p4a_ok", SERVER_OK + [WARN_LINE])
            dg = json.loads((ep / BC.DIGEST).read_text())
            self.assertEqual(dg["v"], 2)
            self.assertNotIn("classes", dg["files"][0])
            _digest_v3(ep)
            dg3 = json.loads((ep / BC.DIGEST).read_text())
            self.assertEqual(dg3["v"], 3)
            self.assertEqual({k: v for k, v in dg3["files"][0].items() if k != "classes"}, dg["files"][0])

    @staticmethod
    def _reversal(cmd_follows: bool = False, closing: bool = True, swing: float = 3.5):
        """The left J5 swings +swing -> -swing rad/s over two frames while the arm holds (frames 50-54), and (closing)
        while the left hand closes: B' exempts the kick (closing-hand transient), the reversal is counted."""
        def f(tr, res):
            ex = tr["exec"]
            hold = list(ex[40]["left_q"])
            dt = ex[51]["t"] - ex[50]["t"]
            off = {51: swing * dt, 52: 2 * swing * dt, 53: swing * dt}
            for k in range(40, 60):
                q = list(hold)
                q[4] += off.get(k, 0.0)
                ex[k] = {**ex[k], "left_q": q}
                if closing:
                    ex[k]["left_g"] = max(0.044 - 0.0025 * max(k - 45, 0), 0.028)
                if cmd_follows:
                    ex[k]["left_q_cmd"] = list(q)
            if cmd_follows:
                for k in [*range(0, 40), *range(60, len(ex))]:
                    ex[k] = {**ex[k], "left_q_cmd": list(ex[k]["left_q"])}
                for k in range(len(ex)):
                    ex[k] = {**ex[k], "right_q_cmd": list(ex[k]["right_q"])}
        return f

    def _kick_log(self, d: Path, mutate, key="v2"):
        ep = _ep(d, "p4a_ok", mutate=mutate)
        _digest_v3(ep)
        ex = json.loads((ep / "trace.json").read_text())["exec"]
        t40 = ex[40]["t"]
        mv = Scan.MOVE
        (ep / "episode.log").write_text("\n".join([mv.format(t=ex[0]["t"], side="left", d=round(t40 - 0.4 - ex[0]["t"], 2)),
                                                   mv.format(t=ex[0]["t"], side="right", d=60.0)]) + "\n")
        return BC.scan(ep, key=key)

    def test_reversal_kick_is_report_only(self):
        with tempfile.TemporaryDirectory() as d:
            s = self._kick_log(Path(d) / "a", self._reversal())
            self.assertEqual(s["verdict"], "ok", s["why"])               # B': the closing hand exempts the kick
            rv = s["m"]["reversal_kicks"]["left"]
            self.assertEqual((rv["events"], rv["joint"], rv["closing"]), (1, 5, True))
            self.assertAlmostEqual(rv["max_rad_s"], 7.0, places=1)
            self.assertTrue(any(p.startswith("reversal kick (report-only): left J5 +3.5 -> -3.5 rad/s within 0.07 s")
                                for p in s["m"]["pointers"]), s["m"]["pointers"])
            rows = [{"task": "T937", "blowup_check": s}]
            self.assertEqual(BC.transients_by_task(rows)["T937"]["reversal_kicks"],
                             {"left": {"episodes": 1, "events": 1, "max_rad_s": 7.0}})
            # the same swing commanded (q_cmd follows it): not a reversal kick
            s = self._kick_log(Path(d) / "b", self._reversal(cmd_follows=True))
            self.assertEqual(s["m"]["reversal_kicks"]["left"]["events"], 0)
            # a smaller swing (5 rad/s): none
            s = self._kick_log(Path(d) / "c", self._reversal(swing=2.5))
            self.assertEqual(s["m"]["reversal_kicks"]["left"]["events"], 0)
            # no closing hand: the kick rule already decides it (decisive), and the reversal is named beside it
            s = self._kick_log(Path(d) / "e", self._reversal(closing=False))
            self.assertEqual(s["verdict"], "blowup")
            self.assertTrue(any(w.startswith("pointer: reversal kick") for w in s["why"]), s["why"])
            # v1: no reversal measure at all
            self.assertNotIn("reversal_kicks", self._kick_log(Path(d) / "f", self._reversal(), key=None)["m"])

    def test_key_values(self):
        self.assertEqual(BC.key({"blowup_check": "v2"}), "v2")
        from stage import round as R
        self.assertEqual(R.exam_job_keys({"blowup": "invalid", "blowup_check": "v2"})["blowup_check"], "v2")


class Surfaces(unittest.TestCase):
    """v2 criteria 12 (through the support it started on) and 13 (unexplained displacement); Hegemon 11:00Z Nov 28:
    silent 480/64 blow-ups scored valid (a held container thrown 1-3.4 m, one ending inside the bench)."""
    TASK = {"id": "TX", "routine_cfg": {"pick": {"center": [0.45, 0.0], "half": [0.10, 0.10], "surface_z": 0.786},
                                        "sink": {"center": [0.45, 0.05], "half": [0.03, 0.03], "surface_z": 0.70},
                                        "place": {"center": [0.30, -0.20], "half": [0.02, 0.02], "surface_z": 0.79}}}
    SPEC = {"params": {"kit": {"tid": "TX", "layout": {"items": {"box": {"at": [0.45, -0.02, 0.83]},
                                                                  "gone": {"absent": True}}}}}}

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        (self.tmp / "repo" / "tasks" / "TX").mkdir(parents=True)
        (self.tmp / "repo" / "tasks" / "TX" / "task.json").write_text(json.dumps(self.TASK))
        self._repo = mock.patch.object(BC, "REPO", self.tmp / "repo")
        self._repo.start()

    def tearDown(self):
        self._repo.stop()
        self._tmp.cleanup()

    def _scan(self, name, final=None, watch=None, still=False, spec=SPEC, key="v2"):
        def f(tr, res):
            if final is not None:
                res["gt"] = {**(res.get("gt") or {}), "objects": {"box": [*final, 0.0, 0.0, 0.0, 1.0]}}
            if watch is not None:
                for e, w in zip(tr["trace"], watch):
                    e["w"] = {"box": w}
            if still:
                ex = tr["exec"]
                for i in range(len(ex)):
                    ex[i] = {**ex[i], "left_q": list(ex[0]["left_q"]), "right_q": list(ex[0]["right_q"]),
                             "left_tau": list(ex[0]["left_tau"]), "right_tau": list(ex[0]["right_tau"]),
                             "left_g": ex[0]["left_g"], "right_g": ex[0]["right_g"]}
                    if i % 2:   # tiny reading noise, so the robot is not 'frozen'
                        ex[i]["left_tau"] = [x + 0.01 for x in ex[i]["left_tau"]]
        ep = _ep(self.tmp / name, "p4a_ok", mutate=f)
        if spec is not None:
            (ep / "spec.json").write_text(json.dumps(spec))
        return BC.scan(ep, key=key)

    def test_support_of(self):
        regs, starts, src = BC.task_surfaces(self.tmp, self.SPEC)
        self.assertEqual(len(regs), 3)
        self.assertEqual(starts, {"box": [0.45, -0.02, 0.83]})
        self.assertTrue(src.startswith("tasks/TX/task.json routine_cfg (3 surfaces)"))
        s, foot = BC.support_of(regs, [0.45, -0.02, 0.83])
        self.assertEqual(s, 0.786)
        self.assertEqual(sorted(r[4] for r in foot), [0.786, 0.79])   # within 5 mm: the same deck (L11 tasks: 0.786 / 0.79)
        self.assertIsNone(BC.support_of(regs, [0.45, 0.0, 1.30]))   # nothing within 0.30 m below

    def test_final_pose_inside_the_bench_is_invalid(self):
        s = self._scan("in", final=[0.45, 0.02, 0.436])         # 0.35 m below the top, over the bench's work area
        self.assertEqual(s["verdict"], "blowup", s["why"])
        self.assertEqual(s["reason"], BC.REASON_PHYSICS)
        self.assertTrue(any(w.startswith("box through its support: centre 0.350 m below the top of the surface it "
                                         "started on") and w.endswith("at its final pose") for w in s["why"]), s["why"])
        self.assertEqual(self._scan("v1", final=[0.45, 0.02, 0.436], key=None)["verdict"], "ok")

    def test_places_that_are_not_penetrations(self):
        for name, final in (("ontop", [0.40, 0.05, 0.80]),        # on the bench
                            ("floor", [0.45, 0.02, 0.05]),        # on the floor under it: off the table (a pointer)
                            ("outside", [0.80, 0.30, 0.43]),      # outside every declared region (a lower shelf)
                            ("sink", [0.45, 0.05, 0.72])):        # on a lower declared surface (the sink)
            s = self._scan(name, final=final)
            self.assertEqual(s["verdict"], "ok", (name, s["why"]))
        s = self._scan("sinkdeep", final=[0.45, 0.05, 0.60])     # 0.10 m below the sink's own surface
        self.assertEqual(s["verdict"], "blowup", s["why"])

    def test_watch_two_samples_or_the_end(self):
        n = 45
        one = [[0.45, -0.02, 0.83]] * 10 + [[0.45, 0.0, 0.70]] + [[0.45, 0.0, 0.83]] * (n - 11)
        self.assertEqual(self._scan("one", watch=one)["verdict"], "ok")          # one sample: not judged alone
        two = [[0.45, -0.02, 0.83]] * 10 + [[0.45, 0.0, 0.70]] * 2 + [[0.45, 0.0, 0.83]] * (n - 12)
        s = self._scan("two", watch=two)
        self.assertEqual(s["verdict"], "blowup")
        self.assertTrue(any("for two 10 Hz samples" in w for w in s["why"]), s["why"])

    def test_no_support_geometry_is_named(self):
        self.assertEqual(self._scan("nospec", spec=None)["m"]["support_geometry"], "gap: no spec.json in the episode dir")
        self.assertTrue(self._scan("notkit", spec={"params": {}})["m"]["support_geometry"].startswith("gap: not a kit cell"))
        self.assertTrue(self._scan("badtid", spec={"params": {"kit": {"tid": "../x"}}})["m"]["support_geometry"]
                        .startswith("gap: not a kit cell"))

    def test_unexplained_displacement(self):
        n = 45
        jump = [[0.45, -0.02, 0.83]] * 20 + [[0.45 + 0.2 * k, -0.02, 0.83] for k in range(1, 4)] + [[1.05, -0.02, 0.83]] * (n - 23)
        s = self._scan("still", watch=jump, still=True, spec={"params": {}})   # 2 m/s while both arms hold
        self.assertEqual(s["verdict"], "blowup", s["why"])
        self.assertTrue(any(w.startswith("unexplained displacement: w:box moved 2.00 m/s horizontally") for w in s["why"]),
                        s["why"])
        self.assertEqual(s["m"]["unexplained_max"]["bound_mps"], BC.UNEXPLAINED_SLACK_MPS)
        # the recorded P4a episode's own arm motion explains its task object, and a still body: ok
        ok = self._scan("rec", watch=[[0.45, -0.02, 0.83]] * n, spec={"params": {}})
        self.assertEqual(ok["verdict"], "ok", ok["why"])
        self.assertLess(ok["m"]["unexplained_max"]["ratio"], 1.0)
        # a body falling straight down (gravity's), or sliding on the floor: never judged here
        fall = [[0.45, -0.02, 0.83]] * 20 + [[0.45, -0.02, max(0.83 - 0.25 * k, 0.05)] for k in range(1, n - 19)]
        self.assertFalse(any(w.startswith("unexplained") for w in self._scan("fall", watch=fall, still=True,
                                                                             spec={"params": {}})["why"]))
        slide = [[0.45 + 0.2 * k, -0.02, 0.04] for k in range(n)]
        self.assertFalse(any(w.startswith("unexplained") for w in self._scan("slide", watch=slide, still=True,
                                                                              spec={"params": {}})["why"]))

    def test_lane_path_passes_the_cell_spec(self):
        """stage/lanes.py JobRun._blowup_meta under v2 hands the cell's own spec (params.kit) to the scan, so the support
        geometry never depends on the pulled spec.json."""
        def f(tr, res):
            res["gt"] = {"objects": {"box": [0.45, 0.02, 0.436, 0, 0, 0, 1]}}
        ep = _ep(self.tmp / "lane", "p4a_ok", mutate=f)
        stub = type("J", (), {})()
        stub.job, stub.out, stub.specs = {"blowup_check": "v2"}, ep.parent, {ep.name: self.SPEC}
        m = L.JobRun._blowup_meta(stub, ep.name, None)
        self.assertEqual(m["blowup_scan"]["verdict"], "blowup")
        self.assertTrue(m["blowup_scan"]["m"]["support_geometry"].startswith("tasks/TX/task.json"))
        stub.job = {"blowup_check": "v1"}
        self.assertNotIn("support_geometry", L.JobRun._blowup_meta(stub, ep.name, None)["blowup_scan"]["m"])

    def test_arm_motion_bound(self):
        ex = [{"t": i / 30, "left_q": [0.3 * i, 0, 0, 0, 0, 0.0], "right_q": [0.0] * 6} for i in range(10)]
        mo = BC.arm_motion(ex)
        self.assertAlmostEqual(mo[-1][1], BC.HAND_REACH_M * 9.0, places=6)     # 0.3 rad per 1/30 s on J1
        ex6 = [{"t": i / 30, "left_q": [0, 0, 0, 0, 0, 0.3 * i], "right_q": [0.0] * 6} for i in range(10)]
        self.assertAlmostEqual(BC.arm_motion(ex6)[-1][1], BC.WRIST_RADIUS_M * 9.0, places=6)


class Rows(unittest.TestCase):
    SPEC = {"seed": 960000, "cell_key": "T984/nominal/reg#0", "jh": {"scenario": "T984/nominal/reg", "rep": 0}}

    def test_without_the_key_rows_are_unchanged(self):
        res = {"valid": True, "success": False, "failure_mode": "gt_fail:x", "lane_boot": "paused", "boot_steps": 0}
        row = L.build_row(self.SPEC, res, {}, "invalid", "paused")
        self.assertNotIn("blowup_check", row)
        self.assertTrue(row["valid"])
        self.assertIsNone(row["invalid_reason"])

    def test_blowup_is_invalid_never_a_score(self):
        res = {"valid": True, "success": True, "lane_boot": "paused", "boot_steps": 0}
        scan = {"verdict": "blowup", "why": ["w:cap off the table"], "m": {}}
        row = L.build_row(self.SPEC, res, {"blowup_scan": scan}, "invalid", "paused")
        self.assertFalse(row["valid"])
        self.assertFalse(row["success"])
        self.assertEqual(row["invalid_reason"], L.BLOWUP_INVALID)          # final: no retry (blowup "invalid")
        self.assertEqual(row["blowup_check"], scan)
        ok = L.build_row(self.SPEC, res, {"blowup_scan": {"verdict": "ok", "why": [], "m": {}}}, "invalid", "paused")
        self.assertTrue(ok["valid"] and ok["success"])
        self.assertEqual(ok["blowup_check"]["verdict"], "ok")

    def test_check_that_cannot_run_is_retried_apparatus(self):
        res = {"valid": True, "success": True, "lane_boot": "paused", "boot_steps": 0}
        scan = {"verdict": "apparatus", "why": ["no server-log digest"], "m": {}}
        row = L.build_row(self.SPEC, res, {"blowup_scan": scan}, "invalid", "paused")
        self.assertFalse(row["valid"])
        self.assertTrue(row["invalid_reason"].startswith(L.BLOWUP_CHECK_INVALID))
        self.assertNotEqual(row["invalid_reason"], L.BLOWUP_INVALID)

    def test_v2_reasons_and_cap_field(self):
        res = {"valid": True, "success": True, "lane_boot": "paused", "boot_steps": 0}
        for reason in ("apparatus: integrity: tether_intact false", "apparatus: cap over-turn: 63.4 deg past its seat > 50"):
            scan = {"verdict": "blowup", "why": ["x"], "m": {"cap_turn_past_seat_deg": 63.4}, "reason": reason}
            row = L.build_row(self.SPEC, res, {"blowup_scan": scan}, "invalid", "paused")
            self.assertFalse(row["valid"])
            self.assertEqual(row["invalid_reason"], reason)
            self.assertTrue(row["invalid_reason"].startswith(BC.FINAL_V2_PREFIXES))
            self.assertEqual(row["cap_turn_past_seat_deg"], 63.4)
        ok = L.build_row(self.SPEC, res, {"blowup_scan": {"verdict": "ok", "why": [], "m": {"cap_turn_past_seat_deg": 12.0}}},
                         "invalid", "paused")
        self.assertTrue(ok["valid"])
        self.assertEqual(ok["cap_turn_past_seat_deg"], 12.0)
        v1 = L.build_row(self.SPEC, res, {"blowup_scan": {"verdict": "ok", "why": [], "m": {}}}, "invalid", "paused")
        self.assertNotIn("cap_turn_past_seat_deg", v1)
        self.assertFalse(BC.REASON_PHYSICS.startswith(BC.FINAL_V2_PREFIXES))
        self.assertEqual(BC.REASON_PHYSICS, L.BLOWUP_INVALID)

    def test_probe_digest_version(self):
        self.assertIn("jh_digest(d, ver=", L.PROBE)
        compile(L.PROBE.replace("QJSON", repr("{}")), "probe", "exec")

    def test_round_keys(self):
        from stage import round as R
        self.assertNotIn("blowup_check", R.exam_job_keys({"blowup": "invalid"}))
        self.assertEqual(R.exam_job_keys({"blowup": "invalid", "blowup_check": "v1"})["blowup_check"], "v1")


class CatchUp(unittest.TestCase):
    """v2 criterion 6 catch-up (jh-l12-kickcheck, Nov 29): a measured-vs-commanded excess that the joint's own servo
    explains (a lag held under load, then a move TOWARD the command, servo-sized, no overshoot past the lag) is FLAGGED
    (m.catch_up_events), never decisive. Every other kick stays decisive; v1 is unchanged."""

    @staticmethod
    def _servo(e0: float, n: int, wn: float = 30.0, zeta: float = 0.25, dt: float = 1 / 30) -> list:
        """The error of a damped servo released from rest at e0 (2nd order, the lab's J5: kp 12, I ~0.013 kg m^2), at
        n frames after the release."""
        import math
        wd = wn * math.sqrt(1 - zeta ** 2)
        return [e0 * math.exp(-zeta * wn * k * dt) * (math.cos(wd * k * dt) + zeta / math.sqrt(1 - zeta ** 2)
                                                      * math.sin(wd * k * dt)) for k in range(n)]

    @classmethod
    def _lag(cls, profile):
        """Both arms log q_cmd = q per frame; the right arm (still in the recording) holds; from frame 5 its J5 command
        is constant and the measured J5 = command - profile[k - 5] (0 after the profile ends: back on its command)."""
        def f(tr, res):
            ex = tr["exec"]
            for k, fr in enumerate(ex):
                ex[k] = {**fr, "left_q_cmd": list(fr["left_q"]), "right_q_cmd": list(fr["right_q"])}
            c = ex[5]["right_q"][4]
            for k in range(5, 60):
                e = profile[k - 5] if k - 5 < len(profile) else 0.0
                q, qc = list(ex[k]["right_q"]), list(ex[k]["right_q_cmd"])
                qc[4] = c
                q[4] = c - e
                ex[k] = {**ex[k], "right_q": q, "right_q_cmd": qc}
        return f

    @classmethod
    def hooked(cls, e0=0.185, build=10, hold=14):
        """yz559e-like: the lag builds over `build` frames (0.555 rad/s for 0.185 rad: slower than a kick), is held
        still for `hold` frames, then the servo catches up (overshoot ~0.08 rad, under the lag)."""
        return [e0 * k / build for k in range(build)] + [e0] * hold + cls._servo(e0, 55 - build - hold)

    def _scan(self, d: Path, mutate, key="v2") -> dict:
        ep = _ep(d, "p4a_ok", mutate=mutate)
        _digest_v3(ep)
        return BC.scan(ep, key=key)

    def test_yz559e_recorded_frames_catch_up_is_flagged_not_a_kick(self):
        ex = json.loads((FIX / "yz559e_catchup_exec.json").read_text())["exec"]
        old = BC.robot_measures(ex, None, None)                      # v1 / origin/main aedb078b: decisive
        self.assertEqual(BC.robot_problems(old), ["right J5 kicked: 3.2 rad/s faster than its commanded speed (t 104.0 s; "
                                                  "bound 2.0)"])
        m = BC.robot_measures(ex, None, None, reversal=True, catchup=True)
        self.assertEqual(BC.robot_problems(m), [])
        self.assertLess(m["hold_speed_max"][0], BC.HOLD_KICK_RAD_S)
        cu = m["catch_up_events"]["right"]
        self.assertEqual((cu["joint"], cu["t"], cu["events"]), (5, 104.0, 1))   # J6 (0.11 rad lag) caught up too
        self.assertAlmostEqual(cu["max_rad_s"], 3.165, places=3)
        self.assertAlmostEqual(cu["lag_rad"], 0.1845, places=4)       # 0.185 rad behind its constant command
        self.assertGreaterEqual(cu["held_s"], 0.9)                     # held through the carry (from the frames' start)
        self.assertAlmostEqual(cu["overshoot_rad"], 0.0666, places=4)  # under the lag
        self.assertNotIn("left", m["catch_up_events"])
        self.assertTrue(any(p.startswith("catch-up (flagged): right J5 3.2 rad/s toward its command after a 0.18")
                            for p in BC.robot_pointers(m, "T785")), BC.robot_pointers(m, "T785"))
        rows = [{"task": "T785", "blowup_check": {"m": m}}]
        self.assertEqual(BC.transients_by_task(rows)["T785"]["catch_up_events"],
                         {"right": {"episodes": 1, "events": 1, "max_rad_s": 3.165}})

    def test_catch_up_is_flagged_in_v2_and_still_invalid_in_v1(self):
        with tempfile.TemporaryDirectory() as d:
            s = self._scan(Path(d) / "a", self._lag(self.hooked()))
            self.assertEqual(s["verdict"], "ok", s["why"])
            cu = s["m"]["catch_up_events"]["right"]
            self.assertEqual(cu["joint"], 5)
            self.assertGreater(cu["max_rad_s"], BC.HOLD_KICK_RAD_S)
            self.assertAlmostEqual(cu["lag_rad"], 0.185, places=3)
            self.assertTrue(any(p.startswith("catch-up (flagged): right J5") for p in s["m"]["pointers"]))
            s1 = self._scan(Path(d) / "b", self._lag(self.hooked()), key=None)   # v1: exactly as before
            self.assertEqual(s1["verdict"], "blowup")
            self.assertTrue(any(w.startswith("right J5 kicked") for w in s1["why"]), s1["why"])
            self.assertNotIn("catch_up_events", s1["m"])
            s0 = self._scan(Path(d) / "c", None)                              # nothing fired: an empty record
            self.assertEqual(s0["m"]["catch_up_events"], {})

    def test_kick_away_from_the_command_with_no_lag_is_invalid(self):
        away = [0.0] * 10 + [-0.12 * k for k in range(1, 4)] + [-0.36] * 50     # 3.6 rad/s away, then stays off
        with tempfile.TemporaryDirectory() as d:
            s = self._scan(Path(d) / "a", self._lag(away))
            self.assertEqual(s["verdict"], "blowup")
            self.assertTrue(any(w.startswith("right J5 kicked: 3.6 rad/s faster than its commanded speed") for w in s["why"]),
                            s["why"])
            self.assertEqual(s["m"]["catch_up_events"], {})

    def test_kick_toward_the_command_without_a_held_lag_is_invalid(self):
        # a 0.08 rad lag appears in two frames (1.2 rad/s: no kick) and is closed at once (no lag held under load)
        quick = [0.0] * 10 + [0.04, 0.08] + [0.0] * 40
        with tempfile.TemporaryDirectory() as d:
            s = self._scan(Path(d) / "a", self._lag(quick))
            self.assertEqual(s["verdict"], "blowup")
            self.assertTrue(any(w.startswith("right J5 kicked: 2.4 rad/s") for w in s["why"]), s["why"])
            ex = json.loads((Path(d) / "a" / "p4a_ok" / "trace.json").read_text())["exec"]
            vs = [(b["t"], [(y - x) / (b["t"] - a["t"]) for x, y in zip(a["right_q"], b["right_q"])],
                   [(y - x) / (b["t"] - a["t"]) for x, y in zip(a["right_q_cmd"], b["right_q_cmd"])])
                  for a, b in zip(ex, ex[1:])]
            self.assertTrue(BC.catch_up(ex, vs, "right", 4, 16)["why"].startswith("no lag held"))

    def test_faster_than_its_servo_or_overshooting_is_invalid(self):
        # a 0.03 rad lag held, then a 6 rad/s 'catch-up': J5's servo can give at most 1.25 x 0.03 x 65.5 = 2.5 rad/s
        fast = [0.003 * k for k in range(11)] + [0.03] * 10 + [-0.17, -0.17, -0.17] + [0.0] * 30
        # a 0.1 rad lag held, then thrown 0.25 rad past the command (a servo released from rest stops short of its lag)
        over = [0.01 * k for k in range(11)] + [0.1] * 10 + [0.0, -0.1, -0.2, -0.25, -0.25, -0.2, -0.1] + [0.0] * 20
        with tempfile.TemporaryDirectory() as d:
            for i, prof, why in ((0, fast, "faster than its servo"), (1, over, "overshot past its lag")):
                s = self._scan(Path(d) / str(i), self._lag(prof))
                self.assertEqual(s["verdict"], "blowup", why)
                self.assertTrue(any(w.startswith("right J5 kicked") for w in s["why"]), s["why"])
                self.assertEqual(s["m"]["catch_up_events"], {}, why)

    def test_the_analogue_silent_blowups_stay_invalid_under_v2(self):
        """Criterion 6's motivation (Hegemon Nov 28, an analogue author's silent blow-ups: kicks of 3.6-4.3 rad/s on a
        holding arm, the part tipped, no warning line), as this file's fixtures model them: a 3.8 rad/s hold kick (move
        log proxy) and a 3.6 rad/s measured-vs-commanded kick out of a still, on-command arm. Both stay INVALID under v2
        with the catch-up rule (no lag before them: nothing for a servo to catch up)."""
        scan = Scan()
        with tempfile.TemporaryDirectory() as d:
            ep = scan._kick_ep(Path(d) / "a", lambda tr, res: scan._hold_from_40(tr, 3.8), False)
            _digest_v3(ep)
            s = BC.scan(ep, key="v2")
            self.assertEqual(s["verdict"], "blowup")
            self.assertTrue(any(w.startswith("left J5 kicked: 3.8 rad/s while its arm had no commanded move")
                                for w in s["why"]), s["why"])
            for v in (3.6, 4.3):              # measured vs commanded: the arm on its command, then a kick from nothing
                def kick(tr, res, v=v):
                    ex = tr["exec"]
                    for k, fr in enumerate(ex):
                        ex[k] = {**fr, "left_q_cmd": list(fr["left_q"]), "right_q_cmd": list(fr["right_q"])}
                    Scan._jump("right", 3, v, i=20, stay=True)(tr, res)
                s = self._scan(Path(d) / f"b{v}", kick)
                self.assertEqual(s["verdict"], "blowup", v)
                self.assertTrue(any(w.startswith(f"right J3 kicked: {v:.1f} rad/s faster than its commanded speed")
                                    for w in s["why"]), s["why"])
                self.assertEqual(s["m"]["catch_up_events"], {})

    def test_lag_pushed_on_slowly_up_to_the_release_is_a_catch_up(self):
        """Amendment A (jh-l12-kickcheck, after the counts): T861 (L12 deep audit, 4 SUCCESS episodes) had its wrist pushed
        off its command at 0.5-0.6 rad/s for 0.3 s right up to the release, and T785 980483 at 480 Hz at 1.0-1.3 rad/s
        (drive torque = kp e throughout): a load, not a kick; the return is a catch-up. A lag built by a move faster than
        the kick bound is no such load: the return stays decisive (and the build-up is a kick of its own)."""
        t861 = [0.0186 * k for k in range(8)] + self._servo(0.13, 47)            # 0.56 rad/s away, then released
        yv480 = [0.04 * k for k in range(8)] + self._servo(0.30, 47, wn=16.0, zeta=0.45)  # 1.2 rad/s away, released
        # (a held part: ~2.4 rad/s back, 0.05 rad overshoot, as recorded)
        kicked = [0.0, 0.1, 0.2, 0.3, 0.3] + self._servo(0.30, 50)          # 3 rad/s away: a kick, held 1 frame
        with tempfile.TemporaryDirectory() as d:
            for i, prof in enumerate((t861, yv480)):
                s = self._scan(Path(d) / str(i), self._lag(prof))
                self.assertEqual(s["verdict"], "ok", s["why"])
                self.assertGreater(s["m"]["catch_up_events"]["right"]["max_rad_s"], BC.HOLD_KICK_RAD_S)
            s = self._scan(Path(d) / "k", self._lag(kicked))
            self.assertEqual(s["verdict"], "blowup")
            self.assertTrue(any(w.startswith("right J5 kicked") for w in s["why"]), s["why"])
            self.assertEqual(s["m"]["catch_up_events"], {})

    def test_omega_n_from_the_arm_model(self):
        self.assertEqual([round(w) for w in BC.OMEGA_N_RAD_S], [101, 29, 72, 104, 65, 113])
        # the hooked wrist (yz559e): 0.185 rad x J5's bound >> the 3.2 rad/s it reached; 2 rad/s needs >= E_j of lag
        self.assertGreater(BC.CATCHUP_MARGIN * 0.185 * BC.OMEGA_N_RAD_S[4], 3.2)
        self.assertAlmostEqual(BC.HOLD_KICK_RAD_S / (BC.CATCHUP_MARGIN * BC.OMEGA_N_RAD_S[4]), 0.0244, places=4)


class StillFreeze(unittest.TestCase):
    """v2 criterion 3 bounded (criterion 14, jh-l12-freezefix Nov 29): a both-arm frozen window is decisive only when an
    arm was commanded to move over it, its command is unknown, a watched prop's transform stops while PhysX says it
    moves, or the server log has the non-finite line; a robot at rest commanded still is a pointer (m.still_freezes).
    v1 is unchanged."""
    FROZEN = "robot frozen for"

    def _scan(self, d: Path, name="t917_still_freeze_exec", mutate=None, key="v2", log=None, server=SERVER_OK):
        ep = _ep(d, name, server, mutate)
        _digest_v3(ep)
        if log is not None:
            (ep / "episode.log").write_text(log)
        return BC.scan(ep, key=key)

    def _frozen(self, s):
        return [w for w in s["why"] if w.startswith(self.FROZEN)]

    def test_t917_recorded_rest_is_a_pointer_not_a_blowup(self):
        # regress set7 T917 s960106 (lab 559f33f): both arms parked, q_cmd and g_cmd constant, 24.10-26.17 s
        with tempfile.TemporaryDirectory() as d:
            s1 = self._scan(Path(d) / "a", key=None)
            self.assertEqual(s1["verdict"], "blowup")                  # v1: unchanged
            self.assertEqual(self._frozen(s1), ["robot frozen for 2.07 s (every joint, torque and finger reading "
                                                "bit-identical)"])
            self.assertNotIn("still_freezes", s1["m"])
            s2 = self._scan(Path(d) / "b")
            self.assertEqual(s2["verdict"], "ok", s2["why"])
            self.assertAlmostEqual(s2["m"]["robot_frozen_s"], 2.067, places=3)
            self.assertEqual(s2["m"]["robot_frozen_moving_s"], 0.0)
            for side in ("left", "right"):
                sf = s2["m"]["still_freezes"][side]
                self.assertEqual((sf["events"], sf["t"], sf["source"]), (1, 24.1, "commanded q per frame"))
                self.assertAlmostEqual(sf["max_s"], 2.067, places=3)
            self.assertTrue(any(p.startswith("robot at rest (still freeze, not a blow-up): both arms unchanged at the "
                                             "recorded resolution for 2.07 s from t 24.1 s") for p in s2["m"]["pointers"]),
                            s2["m"]["pointers"])
            rows = [{"task": "T917", "blowup_check": s2}]
            self.assertEqual(BC.transients_by_task(rows)["T917"]["still_freezes"]["left"],
                             {"episodes": 1, "events": 1, "max_s": 2.067})

    @staticmethod
    def _in_window(fr):
        return 24.1 <= fr["t"] <= 26.17

    def test_frozen_while_commanded_to_move_is_invalid(self):
        def plan(tr, res):         # the left arm's command streams a plan (J2 at 0.4 rad/s from 24.4 s); the readings stay frozen
            for fr in tr["exec"]:
                if self._in_window(fr) and fr["t"] >= 24.4:
                    qc = list(fr["left_q_cmd"])
                    qc[1] = round(qc[1] + 0.4 * (fr["t"] - 24.4), 4)
                    fr["left_q_cmd"] = qc
        with tempfile.TemporaryDirectory() as d:
            s = self._scan(Path(d) / "a", mutate=plan)
            self.assertEqual(s["verdict"], "blowup")
            self.assertEqual(s["reason"], BC.REASON_PHYSICS)
            w = self._frozen(s)
            self.assertEqual(len(w), 1, s["why"])
            self.assertIn("from t 24.10 s while the left arm was commanded to move (its commanded J2 target moved 0.707 rad "
                          "from t 24.43 s, unanswered 1.73 s)", w[0])
            self.assertAlmostEqual(s["m"]["robot_frozen_moving_s"], 2.067, places=3)
            self.assertEqual(s["m"]["still_freezes"], {})

    def test_small_command_steps_inside_the_resting_band_stay_still(self):
        def anchor(tr, res):       # a plan start re-anchored to the measured pose: a step of the resting error (0.005 rad)
            for fr in tr["exec"]:
                if self._in_window(fr) and fr["t"] >= 25.0:
                    qc = list(fr["right_q_cmd"])
                    qc[1] = round(qc[1] + 0.005, 4)
                    fr["right_q_cmd"] = qc
        with tempfile.TemporaryDirectory() as d:
            s = self._scan(Path(d) / "a", mutate=anchor)
            self.assertEqual(s["verdict"], "ok", s["why"])
            self.assertIn("right", s["m"]["still_freezes"])

    def test_gripper_target_moving_while_frozen_is_invalid(self):
        def grip(tr, res):
            for fr in tr["exec"]:
                if self._in_window(fr) and fr["t"] >= 25.0:
                    fr["right_g_cmd"] = 0.0
        with tempfile.TemporaryDirectory() as d:
            s = self._scan(Path(d) / "a", mutate=grip)
            self.assertEqual(s["verdict"], "blowup")
            self.assertIn("while the right arm was commanded to move (its gripper target moved 40.0 mm from t 25.00 s, "
                          "unanswered 1.17 s)", self._frozen(s)[0])

    def test_a_command_on_the_windows_last_frames_is_what_ends_it(self):
        # amendment B: deepaudit T872 s960101 (3465305): the gripper target steps +2 mm on the window's last frame and the
        # finger answers in the next one; a joint target that starts 2 frames before the end is answered too; 4 frames
        # (0.133 s) unanswered is a freeze
        def step(n, key, j=None, d=0.0021):
            def f(tr, res):
                ex = tr["exec"]
                last = max(i for i, fr in enumerate(ex) if self._in_window(fr))
                for fr in ex[last - n:]:
                    if j is None:
                        fr[key] = round(fr[key] + d, 4)
                    else:
                        c = list(fr[key])
                        c[j] = round(c[j] + 0.05, 4)
                        fr[key] = c
            return f
        with tempfile.TemporaryDirectory() as d:
            for name, mut, want in (("grip last frame", step(0, "right_g_cmd"), "ok"),
                                    ("J2 2 frames", step(2, "left_q_cmd", 1), "ok"),
                                    ("J2 4 frames", step(4, "left_q_cmd", 1), "blowup"),
                                    ("grip 4 frames", step(4, "right_g_cmd"), "blowup")):
                s = self._scan(Path(d) / name.replace(" ", "_"), mutate=mut)
                self.assertEqual(s["verdict"], want, (name, s["why"]))

    def test_stale_watched_prop_or_the_physx_line_keeps_it_invalid(self):
        def stale(tr, res):        # PhysX says the box moves at 0.3 m/s, its pose is not being written
            for e in tr["trace"]:
                e["w"] = {"box": [0.4, -0.3, 0.83]}
                e["wv"] = {"box": 0.3 if self._in_window(e) else 0.0}
        with tempfile.TemporaryDirectory() as d:
            s = self._scan(Path(d) / "a", mutate=stale)
            self.assertEqual(s["verdict"], "blowup")
            self.assertIn("and w:box read an unchanged pose at t 24.13-24.23 s while its PhysX speed read 0.30 / 0.30 m/s",
                          self._frozen(s)[0])
            s = self._scan(Path(d) / "b", server=SERVER_OK + [WARN_LINE])
            self.assertEqual(s["verdict"], "blowup")
            self.assertIn("with 1 'Invalid PhysX transform' line(s) in the server log", self._frozen(s)[0])

    def test_original_fixture_without_a_command_source_stays_invalid(self):
        # the criterion's own fixture (test_robot_frozen): an L11 P4a frame copied over 35 frames, no q_cmd, no move log
        def freeze(tr, res):
            ex = tr["exec"]
            for i in range(10, 45):
                ex[i] = {**ex[10], "t": ex[i]["t"]}
        with tempfile.TemporaryDirectory() as d:
            for k, key in enumerate((None, "v1", "v2")):
                s = self._scan(Path(d) / str(k), name="p4a_ok", mutate=freeze, key=key)
                self.assertEqual(s["verdict"], "blowup", key)
                self.assertGreaterEqual(s["m"]["robot_frozen_s"], 1.0)
                self.assertEqual(len(self._frozen(s)), 1, s["why"])
            self.assertIn("and the left arm's command is unknown (gap: no episode.log)", self._frozen(s)[0])

    def test_move_log_proxy(self):
        # the T917 frames without their commanded q (an older tree): the routine's move log is the command source
        def proxy(tr, res):
            tr["exec"] = [{k: v for k, v in fr.items() if not k.endswith("_cmd")} for fr in tr["exec"] if 24.0 <= fr["t"] <= 26.25]
        head = ("x EPISODE T917/nominal scripted seed 960106\n"
                "x lab_autonomy.transfer [t=22.57] plan {'label': 'park right', 'side': 'right', 'waypoints': 2, 'duration': 1.1}\n"
                "x lab_autonomy.transfer [t=23.70] plan {'label': 'park right', 'side': 'right', 'waypoints': 2, 'duration': 0.12}\n"
                "x lab_autonomy.transfer [t=26.17] plan {'label': 'look again', 'side': 'left', 'waypoints': 2, 'duration': 1.23}\n")
        plan = "x lab_autonomy.transfer [t={t}] plan {{'label': 'go', 'side': 'left', 'waypoints': 2, 'duration': {d}}}\n"
        close = "x lab_autonomy.transfer [t={t}] close {{'side': 'right', 'finger': 0.01}}\n"
        with tempfile.TemporaryDirectory() as d:
            cases = {"as recorded (moves end before, the next starts at its last frame)": (head, "ok"),
                     "a plan inside": (head + plan.format(t=24.5, d=1.0), "blowup"),
                     "a plan ending 0.05 s into it": (head + plan.format(t=23.0, d=1.15), "ok"),
                     "a close inside": (head + close.format(t=25.0), "blowup"),
                     "a close at its last frame": (head + close.format(t=26.1), "ok"),
                     "scripted, no move line": ("x EPISODE T917/nominal scripted seed 960106\n", "ok"),
                     "no log": (None, "blowup")}
            for k, (log, want) in cases.items():
                s = self._scan(Path(d) / str(len(k)) / k[:8].replace(" ", "_"), mutate=proxy, log=log)
                self.assertEqual(s["verdict"], want, (k, s["why"]))
                self.assertEqual(bool(self._frozen(s)), want == "blowup", (k, s["why"]))
                if want == "ok":
                    self.assertEqual(s["m"]["still_freezes"]["left"]["source"], "move log", k)
            s = self._scan(Path(d) / "why", mutate=proxy, log=head + plan.format(t=24.5, d=1.0))
            self.assertIn("while the left arm was commanded to move (a planned move at 24.50-25.50 s in its move log)",
                          self._frozen(s)[0])
            s = self._scan(Path(d) / "gap", mutate=proxy)
            self.assertIn("and the left arm's command is unknown (gap: no episode.log)", self._frozen(s)[0])

    def test_windows(self):
        ex = [{"t": round(k / 30, 4), "left_q": [0.0], "right_q": [0.0], "left_tau": [0.0], "right_tau": [0.0],
               "left_g": 0.0, "right_g": 0.0} for k in range(100)]
        for k in range(40, 45):
            ex[k] = {**ex[k], "left_q": [0.001 * k]}
        self.assertEqual(BC.frozen_windows(ex), [(0, 39), (45, 99)])
        self.assertEqual(BC.frozen_windows(ex[:31]), [(0, 30)])        # exactly 1.0 s
        self.assertEqual(BC.frozen_windows(ex[:30]), [])



class PropSeriesV2(unittest.TestCase):
    """jh-l12-propwatch (Nov 29): criteria 4, 5, 7, 12 and 13 still bite on the L12 trace format, and the near-misses
    pass. Synthetic episodes in the exam lanes' shape: a kit cell's 10 Hz entries carry only `t`, the watch `w` (stage
    frame) and its PhysX speed `wv` (tasks/kit/register.py `_watch`; the non-kit floor cells get the same keys from
    tasks/kit/propwatch.py), the executor frames 30 Hz (q, tau, g; `parked` = the L12 rest: bit-identical readings with
    the commanded q per frame constant), a clean server-log digest (v3), the cell's spec with a task whose declared
    work surface (0.786 m) holds the props. A P4a-style entry (`p`, `st`, robot frame) for the task object and
    stations."""
    TASK = Surfaces.TASK
    SPEC = {"params": {"kit": {"tid": "TX", "layout": {"items": {"box": {"at": [0.45, -0.02, 0.83]},
                                                                  "cap": {"at": [0.40, 0.05, 0.80]}}}}}}
    REST = [0.45, -0.02, 0.83]
    N = 80                  # 8 s of 10 Hz samples

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        (self.tmp / "repo" / "tasks" / "TX").mkdir(parents=True)
        (self.tmp / "repo" / "tasks" / "TX" / "task.json").write_text(json.dumps(self.TASK))
        self._repo = mock.patch.object(BC, "REPO", self.tmp / "repo")
        self._repo.start()

    def tearDown(self):
        self._repo.stop()
        self._tmp.cleanup()

    @staticmethod
    def _exec(arms: str, secs: float = 8.0) -> list:
        """30 Hz executor frames. still: held, a 0.01 N m torque flicker (L11-like); parked: bit-identical, commanded
        still (the L12 rest, criterion 3's still freeze); fast: left J1 turning at 2 rad/s (hand bound 0.8 x 2 + 0.5)."""
        q0 = [0.0, 0.5, 0.6, 0.0, 0.3, 0.0]
        out = []
        for k in range(int(secs * 30) + 1):
            t = round(k / 30, 4)
            lq = [2.0 * t if arms == "fast" and j == 0 else v for j, v in enumerate(q0)]
            f = {"t": t, "left_q": [round(v, 4) for v in lq], "right_q": list(q0), "left_tau": [0.5, 4.2, 3.1, 0.2, 0.1, 0.0],
                 "right_tau": [0.5, 4.2, 3.1, 0.2, 0.1, 0.0], "left_g": 0.02, "right_g": 0.02}
            if arms == "still" and k % 2:
                f["left_tau"] = [x + 0.01 for x in f["left_tau"]]
            if arms == "parked":
                f.update(left_q_cmd=list(q0), right_q_cmd=list(q0), left_g_cmd=0.02, right_g_cmd=0.02)
            out.append(f)
        return out

    def _scan(self, name, w=None, wv=None, arms="still", p=None, st=None, key="v2", spec=SPEC, res=None):
        """w / wv: {prop: [per-sample value]}; p: [per-sample robot-frame xyz]; st: {station: [...]}."""
        trace = []
        for i in range(self.N):
            e = {"t": round(0.1 * i, 3)}
            if w is not None:
                e["w"] = {n: v[i] for n, v in w.items()}
                e["wv"] = {n: (wv or {}).get(n, [0.0] * self.N)[i] for n in w}
            if p is not None:
                e["p"] = p[i]
            if st is not None:
                e["st"] = {n: v[i] for n, v in st.items()}
            trace.append(e)
        ep = self.tmp / name
        ep.mkdir(parents=True)
        (ep / "trace.json").write_text(json.dumps({"t0": 0.0, "trace": trace, "exec": self._exec(arms)}))
        (ep / "result.json").write_text(json.dumps(res or {"task": "TX", "valid": True, "success": True, "gt": {}}))
        (ep / "server_9020.log").write_text("\n".join(SERVER_OK) + "\n")
        ns: dict = {}
        exec(BC.DIGEST_PY, ns)          # noqa: S102 - the probe's own box-side digest, version 3
        ns["jh_digest"](str(ep), ver=BC.DIGEST_V3)
        if spec is not None:
            (ep / "spec.json").write_text(json.dumps(spec))
        return BC.scan(ep, key=key)

    def _rest(self, xyz=None):
        return [list(xyz or self.REST) for _ in range(self.N)]

    def _calm(self):
        return {"box": self._rest(), "cap": self._rest([0.40, 0.05, 0.80])}

    def test_calm_l12_episode_passes(self):
        for arms in ("still", "parked", "fast"):
            s = self._scan(f"calm-{arms}", w=self._calm(), arms=arms)
            self.assertEqual(s["verdict"], "ok", (arms, s["why"]))
            self.assertTrue(s["m"]["support_geometry"].startswith("tasks/TX/task.json"))
        self.assertTrue(self._scan("parked-ptr", w=self._calm(), arms="parked")["m"]["still_freezes"])   # criterion 14

    def test_c4_watch_prop_jump_over_5_mps(self):
        def jump(v):          # straight up between samples 30 and 31 (vertical: criterion 13 never judges it), stays up
            z = [0.83] * 31 + [0.83 + 0.1 * v] * (self.N - 31)
            return {"box": [[0.45, -0.02, zz] for zz in z], "cap": self._rest([0.40, 0.05, 0.80])}
        s = self._scan("c4", w=jump(6.0))
        self.assertEqual(s["verdict"], "blowup", s["why"])
        self.assertEqual(s["reason"], BC.REASON_PHYSICS)
        self.assertIn("w:box at 6.00 m/s between two 10 Hz samples", s["why"])
        self.assertEqual(s["m"]["max_body_speed_mps"], 6.0)
        near = self._scan("c4-near", w=jump(4.5))
        self.assertEqual(near["verdict"], "ok", near["why"])
        self.assertEqual(near["m"]["max_body_speed_mps"], 4.5)

    def test_c4_task_object_and_station(self):
        p0 = [0.45, 0.10, 0.04]                        # robot frame (floor -0.842): on the bench
        def up(v):
            return [list(p0) for _ in range(31)] + [[p0[0], p0[1], p0[2] + 0.1 * v] for _ in range(self.N - 31)]
        s = self._scan("c4p", p=up(5.5))
        self.assertEqual(s["verdict"], "blowup", s["why"])
        self.assertIn("p:task_object at 5.50 m/s between two 10 Hz samples", s["why"])
        s = self._scan("c4st", st={"sample_dish": up(5.5)})
        self.assertEqual(s["verdict"], "blowup", s["why"])
        self.assertIn("st:sample_dish at 5.50 m/s between two 10 Hz samples", s["why"])
        self.assertEqual(self._scan("c4p-near", p=up(4.5), st={"sample_dish": up(4.5)})["verdict"], "ok")

    def test_c7_physx_speed_with_calm_poses(self):
        def fling(v):
            sp = [0.0] * self.N
            sp[40] = v
            return {"box": sp}
        s = self._scan("c7", w=self._calm(), wv=fling(5.5))
        self.assertEqual(s["verdict"], "blowup", s["why"])
        self.assertIn("wv:box (PhysX speed at t 4.0 s) at 5.50 m/s between two 10 Hz samples", s["why"])
        near = self._scan("c7-near", w=self._calm(), wv=fling(4.9))
        self.assertEqual(near["verdict"], "ok", near["why"])
        self.assertEqual(near["m"]["max_body_speed_mps"], 4.9)
        sp = [0.0] * self.N
        sp[40] = None                                 # a failed read is missing, never a speed
        self.assertEqual(self._scan("c7-none", w=self._calm(), wv={"box": sp})["verdict"], "ok")

    def test_c13_prop_sliding_with_the_arms_still_or_parked(self):
        slide = [[0.45 + 0.15 * max(0, min(i, 40) - 30), -0.02, 0.83] for i in range(self.N)]   # 1.5 m/s for 1 s
        for arms in ("still", "parked"):
            s = self._scan(f"c13-{arms}", w={"box": slide, "cap": self._rest([0.40, 0.05, 0.80])}, arms=arms)
            self.assertEqual(s["verdict"], "blowup", (arms, s["why"]))
            self.assertTrue(any(x.startswith("unexplained displacement: w:box moved 1.50 m/s horizontally") for x in s["why"]),
                            (arms, s["why"]))
            self.assertEqual(s["m"]["unexplained_max"]["bound_mps"], BC.UNEXPLAINED_SLACK_MPS)
        s = self._scan("c13-fast", w={"box": slide, "cap": self._rest([0.40, 0.05, 0.80])}, arms="fast")
        self.assertEqual(s["verdict"], "ok", s["why"])        # an arm moving 2.1 m/s explains a 1.5 m/s slide
        self.assertAlmostEqual(s["m"]["unexplained_max"]["bound_mps"], 2.1, places=2)
        # the task object `p` the same (robot frame), and the near-miss under the slack (0.45 m/s, arms parked)
        pslide = [[x - 0.0, y, -0.012] for x, y, _ in slide]
        self.assertEqual(self._scan("c13p", p=pslide, arms="parked")["verdict"], "blowup")
        crawl = [[0.45 + 0.045 * max(0, min(i, 40) - 30), -0.02, 0.83] for i in range(self.N)]
        near = self._scan("c13-near", w={"box": crawl, "cap": self._rest([0.40, 0.05, 0.80])}, arms="parked")
        self.assertEqual(near["verdict"], "ok", near["why"])

    def test_c5_on_the_watch(self):
        cap = self._rest([0.40, 0.05, 0.80])
        down = [[0.45, -0.02, max(0.83 - 0.3 * max(0, i - 30), -0.10)] for i in range(self.N)]   # through the floor
        s = self._scan("c5-below", w={"box": down, "cap": cap})
        self.assertEqual(s["verdict"], "blowup", s["why"])
        self.assertIn("w:box below the floor (-0.100 m)", s["why"])
        # off the table, then sliding along the floor (never judged by 13: on the floor) 3.2 m from its start
        def away(dist):
            return [[0.45, -0.02, 0.83]] * 30 + [[0.45, -0.02, 0.43], [0.45, -0.02, 0.05]] + \
                   [[0.45 + min(dist, 0.4 * k), -0.02, 0.05] for k in range(1, self.N - 31)]
        s = self._scan("c5-far", w={"box": away(3.2), "cap": cap})
        self.assertEqual(s["verdict"], "blowup", s["why"])
        self.assertIn("w:box 3.20 m from where it started", s["why"])
        self.assertTrue(any(x.startswith("pointer: w:box off the table") for x in s["why"]), s["why"])
        near = self._scan("c5-near", w={"box": away(2.9), "cap": cap})       # off the table only: a pointer, scored
        self.assertEqual(near["verdict"], "ok", near["why"])

    def test_c12_on_the_watch(self):
        cap = self._rest([0.40, 0.05, 0.80])
        sink = [list(self.REST)] * 40 + [[0.45, 0.0, 0.70]] * 2 + [list(self.REST)] * (self.N - 42)   # 2 samples in
        s = self._scan("c12", w={"box": sink, "cap": cap})
        self.assertEqual(s["verdict"], "blowup", s["why"])
        self.assertTrue(any(x.startswith("box through its support: centre 0.086 m below the top") and
                            x.endswith("for two 10 Hz samples") for x in s["why"]), s["why"])
        one = [list(self.REST)] * 40 + [[0.45, 0.0, 0.70]] + [list(self.REST)] * (self.N - 41)
        self.assertEqual(self._scan("c12-one", w={"box": one, "cap": cap})["verdict"], "ok")
        shallow = [list(self.REST)] * 40 + [[0.45, 0.0, 0.76]] * 5 + [list(self.REST)] * (self.N - 45)   # 26 mm in
        self.assertEqual(self._scan("c12-near", w={"box": shallow, "cap": cap})["verdict"], "ok")

    def test_recorded_set_t785_tub_thrown_off_the_table(self):
        # SET container smoke-0459-yc T785 s980483 (ff45e74): the tub 3.07 m away on the floor after the arms parked
        with tempfile.TemporaryDirectory() as d:
            ep = _ep(Path(d), "set_t785_tub_thrown")
            _digest_v3(ep)
            for key in ("v2", None):
                s = BC.scan(ep, key=key)
                self.assertEqual(s["verdict"], "blowup", (key, s["why"]))
                self.assertIn("tub moved 3.07 m (drift_mm)", s["why"])
                self.assertTrue(any(x.startswith("pointer: snap:tub off the table") for x in s["why"]), s["why"])
            self.assertEqual(BC.scan(ep, key="v2")["reason"], BC.REASON_PHYSICS)

    def test_tau_ceiling_v2_is_the_motor_peak(self):
        def scan(name, key, j, v):
            ep = _ep(self.tmp / name, "p4a_ok", mutate=lambda tr, res: tr["exec"].__setitem__(
                20, {**tr["exec"][20], "left_tau": [v if k == j - 1 else x for k, x in enumerate(tr["exec"][20]["left_tau"])]}))
            _digest_v3(ep)
            return BC.scan(ep, key=key)
        self.assertEqual(BC.TAU_CEILING_NM_V2, (28.0, 28.0, 28.0, 7.0, 7.0, 7.0))
        self.assertEqual(BC.TAU_CEILING_NM, (28.0, 28.0, 28.0, 10.0, 10.0, 10.0))      # v1 unchanged
        s = scan("v2j5", "v2", 5, 22.0)                                                 # 3.14 x 7
        self.assertEqual(s["verdict"], "blowup", s["why"])
        self.assertIn("left J5 torque reading 3.1 x its recorded ceiling 7 N m", s["why"][0])
        self.assertEqual(s["m"]["tau_ceiling_nm"], [28.0, 28.0, 28.0, 7.0, 7.0, 7.0])
        v1 = scan("v1j5", "v1", 5, 22.0)                                                # 2.2 x 10
        self.assertEqual(v1["verdict"], "ok", v1["why"])
        self.assertNotIn("tau_ceiling_nm", v1["m"])
        self.assertEqual(scan("v2j5n", "v2", 5, 20.9)["verdict"], "ok")                 # 2.99 x 7
        self.assertEqual(scan("v2j2", "v2", 2, -80.0)["verdict"], "ok")                 # J1-J3 still 28 N m

    def test_prop_watch_hook_reaches_the_non_kit_floor_cells(self):
        from stage import conformance as C
        from stage import round as R
        p4a = {"task": "P4a", "params": {"task": "T1"}, "floor": {"scenario": "P4a/nominal/reg"},
               "hooks": ["floor.hook:make_hook"]}
        kit = {"task": "T521", "params": {"kit": {"tid": "T521"}}, "floor": {"scenario": "T521/nominal/reg"},
               "hooks": ["floor.hook:make_hook"]}
        bare = {"task": "P4a", "params": {"task": "T1"}}                    # no floor block: no hooks added
        for k in ("v1", "v2"):
            out = R.exam_hooks({"blowup_check": k}, [p4a, kit, bare])
            self.assertEqual(out[0]["hooks"], ["floor.hook:make_hook", BC.PROPWATCH_HOOK], k)
            self.assertNotIn("watch", out[0]["params"])
            self.assertEqual(out[1]["hooks"], ["floor.hook:make_hook"], k)
            self.assertEqual(out[1]["params"]["kit"]["watch"], k)
            self.assertNotIn("hooks", out[2])
            self.assertIn(BC.PROPWATCH_HOOK, C.expected({"blowup_check": k})["hooks_allowed"])
        self.assertEqual(R.exam_hooks({}, [p4a, kit, bare]), [p4a, kit, bare])          # no key: untouched
        self.assertNotIn(BC.PROPWATCH_HOOK, C.expected({})["hooks_allowed"])
        self.assertEqual(R.exam_hooks({"blowup_check": "v2"}, R.exam_hooks({"blowup_check": "v2"}, [p4a]))[0]["hooks"],
                         ["floor.hook:make_hook", BC.PROPWATCH_HOOK])                    # idempotent
        self.assertTrue(BC.propwatch_cell(p4a) and not BC.propwatch_cell(kit) and not BC.propwatch_cell(bare))


if __name__ == "__main__":
    unittest.main()
