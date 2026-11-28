"""floor/touch.py with the exam key `touch_record` (lineage 12+): every force move recorded and given its physics
block, the per-step wrist push lines, the moves' lines, the frame cache, Jane's realtime keys, and the shift log.

    python -m unittest floor.tests.test_touchrecord -v          (stdlib; a small fake of the lab's force_moves)

The fake mirrors physical-ai-lab robots/lab_autonomy/force_moves.py (ff45e74): the WristSensor client over a
`wrist.read` request that answers the mean since the previous read, the guarded move, the force-hold slide (its
approach through the module's own guarded_move), each reading the wrist once per frame and keeping the lab's traces.
The world: a bench at z = 0 of 5 N/mm, friction 0.5, the hand weighing 9 N.
"""
from __future__ import annotations

import logging
import math
import sys
import types
import unittest

from floor import touch as T

FPS = 30.0
K_N_PER_M, MU, WEIGHT = 5000.0, 0.5, 9.0


class Arr(list):
    """A numpy array's truth test: ambiguous for more than one element (the kit routines pass arrays)."""
    def __bool__(self):
        raise ValueError("The truth value of an array with more than one element is ambiguous")


class World:
    def __init__(self):
        self.z = {"left": 0.004, "right": 0.05}
        self.x = {"left": 0.0, "right": 0.0}
        self.vx = {"left": 0.0, "right": 0.0}
        self.carry = {"left": 0.0, "right": 0.0}

    def push(self, arm):
        fn = K_N_PER_M * max(0.0, -self.z[arm])
        fx = -MU * fn * (1 if self.vx[arm] > 0 else -1 if self.vx[arm] < 0 else 0)
        return [fx, 0.0, fn]

    def load(self, arm):   # the wrist's load (hand frame = bench frame here): weight down, the push up
        p = self.push(arm)
        return [p[0], p[1], p[2] - WEIGHT - self.carry[arm]]


class Capture:
    def __init__(self):
        self.overlay = {"caption": "approach"}


class Ex:
    def __init__(self, world):
        self.w, self.t, self.spf, self.dt = world, 0.0, 8, 1 / 240
        self.capture = Capture()
        self.hooks: list = []

    def frame(self):
        self.t = round(self.t + 1 / FPS, 6)
        for h in self.hooks:
            h.on_frame(None, self, self.t)
        return {"state": None, "trips": {}}


class Vec(list):   # the numpy arithmetic floor/touch.py's wrist_force uses on a torque
    def __sub__(self, o):
        return Vec([a - b for a, b in zip(self, o)])

    def __rmul__(self, k):
        return Vec([k * a for a in self])


class Reading:
    def __init__(self, t, force, torque, R, n=1, force_std=None):
        self.t, self.force, self.torque, self.R, self.n = t, list(force), Vec(torque), R, n
        self.force_std = force_std or [0.0, 0.0, 0.0]

    @property
    def force_world(self):
        return list(self.force)


class WristSensor:
    def __init__(self, ex):
        self.ex = ex
        self.bias, self.bias_torque, self.last = {}, {}, {}
        self.requests = 0

    def _request(self, arms):
        self.requests += 1
        return {a: {"t": self.ex.t, "force": self.ex.w.load(a), "torque": [0.0, 0.0, 0.0],
                    "R_world_hand": [[1, 0, 0], [0, 1, 0], [0, 0, 1]], "n": 8, "force_std": [0.01, 0.01, 0.01]}
                for a in arms}

    def read(self, side):
        r = self._request([side])[side]
        rd = Reading(r["t"], r["force"], r["torque"], r["R_world_hand"], r["n"], r["force_std"])
        self.last[side] = rd
        return rd

    def tare(self, ex, side, frames=6):
        self.read(side)
        F = []
        for _ in range(frames):
            ex.frame()
            F.append(self.read(side).force_world)
        self.bias[side] = [sum(c) / len(F) for c in zip(*F)]
        self.bias_torque[side] = Vec([0.0, 0.0, 0.0])
        return self.bias[side]

    def contact_of(self, side, rd):
        b = self.bias.get(side, [0.0, 0.0, 0.0])
        return [a - c for a, c in zip(rd.force_world, b)]

    def contact(self, ex, side):
        return self.contact_of(side, self.read(side))


class Res:
    def __init__(self, ok, reason, t0, t1, info):
        self.ok, self.reason, self.t_start, self.t_end, self.info = ok, reason, t0, t1, info


def make_fm():
    fm = types.ModuleType("lab_autonomy.force_moves")
    fm.WristSensor = WristSensor

    def sensor_for(ex):
        s = getattr(ex, "_wrist_sensor", None)
        if s is None:
            s = ex._wrist_sensor = WristSensor(ex)
        return s

    def unit(v):
        n = math.sqrt(sum(x * x for x in v))
        return [x / n for x in v]

    def guarded_move(ex, side, direction, *, force=3.0, speed=0.01, max_travel=0.10, tare=True, sensor=None,
                     confirm=1, alpha=1.0):
        sensor = sensor or fm.sensor_for(ex)
        if tare or side not in sensor.bias:
            sensor.tare(ex, side)
        u = unit(direction)
        z0, t0, s, trace = ex.w.z[side], ex.t, 0.0, []
        while True:
            s = min(s + speed / FPS, max_travel)
            ex.w.z[side] = z0 + s * u[2]
            ex.frame()
            Fc = sensor.contact(ex, side)
            raw = -sum(a * b for a, b in zip(Fc, u))
            trace.append([round(ex.t, 4), round(s, 5), round(raw, 3)])
            if raw >= force:
                break
            if s >= max_travel - 1e-12:
                return Res(False, "no contact within the travel", t0, ex.t, {"contact": False, "travel": s,
                                                                              "trace": trace})
        return Res(True, "", t0, ex.t, {"contact": True, "force": raw, "travel": s, "trace": trace,
                                        "tcp": [ex.w.x[side], 0.0, ex.w.z[side]]})

    def force_hold_move(ex, side, normal, stroke, *, force=5.0, speed=0.02, approach_travel=0.08, lift=0.01,
                        tare=True, sensor=None, give_at=None):
        sensor = sensor or fm.sensor_for(ex)
        if tare or side not in sensor.bias:
            sensor.tare(ex, side)
        g = fm.guarded_move(ex, side, [-x for x in normal], force=min(1.0, 0.3 * force), max_travel=approach_travel,
                            tare=False, sensor=sensor)
        if not g.ok:
            return Res(False, f"approach: {g.reason}", g.t_start, ex.t, {"approach": g.info})
        trace, fs, z_touch, L = [], [], ex.w.z[side], math.sqrt(sum(x * x for x in stroke))
        s = 0.0
        for i in range(20 + int(L / (speed / FPS)) + 1):
            settle = i < 20
            ex.w.z[side] = min(z_touch, -min(force / K_N_PER_M, (i + 1) * force / K_N_PER_M / 10))   # the hold
            if not settle:
                s = min(L, s + speed / FPS)
                ex.w.x[side] = s
                ex.w.vx[side] = speed
            if give_at is not None and s > give_at * L:
                ex.w.z[side] = 0.0005          # the surface gave way under the pad
            ex.frame()
            Fc = sensor.contact(ex, side)
            fn = Fc[2]
            trace.append([round(ex.t, 4), round(ex.w.x[side], 5), 0.0, round(ex.w.z[side], 5), round(fn, 3)])
            if not settle:
                fs.append(fn)
        ex.w.vx[side] = 0.0
        for _ in range(9):   # lift off: frames, no reads
            ex.w.z[side] = 0.02
            ex.frame()
        return Res(True, "", g.t_start, ex.t, {"approach": g.info, "force_mean": sum(fs) / len(fs), "trace": trace})

    def spiral_search(ex, side, axis, **kw):
        return Res(False, "spiral ended without the part sinking", ex.t, ex.t, {"found": False})

    fm.sensor_for, fm.guarded_move, fm.force_hold_move, fm.spiral_search = sensor_for, guarded_move, force_hold_move, \
        spiral_search
    return fm


class Sup:
    def __init__(self):
        self.reads = 0

    def _sensors(self):
        self.reads += 1
        return {"left_gripper_opening_mm": 40.0}


class Lines(logging.Handler):
    def __init__(self):
        super().__init__(logging.INFO)
        self.lines = []

    def emit(self, record):
        self.lines.append((record.name, record.getMessage()))


class RecordTest(unittest.TestCase):
    def setUp(self):
        self._saved = {k: sys.modules.get(k) for k in ("lab_autonomy", "lab_autonomy.force_moves")}
        self.fm = make_fm()
        pkg = types.ModuleType("lab_autonomy")
        pkg.force_moves = self.fm
        sys.modules["lab_autonomy"] = pkg
        sys.modules["lab_autonomy.force_moves"] = self.fm
        self.cap = Lines()
        for n in ("floor.touchlog", "floor.wristlog"):
            lg = logging.getLogger(n)
            lg.addHandler(self.cap)
            lg.setLevel(logging.INFO)

    def tearDown(self):
        for n in ("floor.touchlog", "floor.wristlog"):
            logging.getLogger(n).removeHandler(self.cap)
        for k, v in self._saved.items():
            if v is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = v

    def _start(self, record=True):
        w = World()
        ex = Ex(w)
        sup = Sup()
        ctx = types.SimpleNamespace(hooks=[sup], t0=0.0)
        h = T.make_hook({"touch": {"record": True}} if record else {})
        ctx.hooks.append(h)
        ex.hooks.append(h)
        h.on_start(ctx, None, None)
        h.before_policy(ctx, ex, None)
        return h, ex, sup, ctx

    def test_routine_slide_is_recorded_once_with_physics(self):
        h, ex, sup, ctx = self._start()
        orig = h.touch.rec.saved["force_hold_move"]
        self.assertIsNot(self.fm.force_hold_move, orig)          # wrapped for the shift
        for _ in range(5):
            ex.frame()
        ex.capture.overlay["caption"] = "wipe: stroke 1"
        r = self.fm.force_hold_move(ex, "left", Arr([0.0, 0.0, 1.0]), Arr([0.04, 0.0, 0.0]), force=5.0,
                                    sensor=h.touch.sensor)               # as a kit routine calls it (numpy arrays)
        self.assertTrue(r.ok)
        ph = r.info["physics"]
        moves = [m for n, m in self.cap.lines if n == "floor.touchlog"]
        self.assertEqual(h.touch.rec.errors, 0)
        self.assertEqual(len(moves), 1, moves)                   # the inner approach is the outer move's
        self.assertTrue(moves[0].startswith("[t=") and " press_and_slide {'arm': 'left', 'finished': True" in moves[0])
        self.assertNotIn("'by'", moves[0])
        self.assertEqual(ph["contact"]["made"], [0.0])
        self.assertEqual(ph["contact"]["lost"], [])
        self.assertAlmostEqual(ph["push_n"]["mean"], 5.0, delta=0.6)
        self.assertTrue(ph["grip_ratio"]["sliding"])
        self.assertAlmostEqual(ph["grip_ratio"]["value"], MU, delta=0.03)
        self.assertAlmostEqual(ph["stiffness_n_per_mm"]["value"], K_N_PER_M / 1000, delta=0.3)
        self.assertEqual(ph["gave_way"], [])
        self.assertAlmostEqual(ph["load_change_n"]["value"], 0.0, delta=0.05)
        self.assertEqual(h.touch.last["left"]["move"], "press_and_slide")
        ex.capture.overlay["caption"] = "lift"
        ex.frame()
        res = h.after_policy(ctx, ex, None)
        self.assertIs(self.fm.force_hold_move, orig)              # restored
        self.assertEqual(res["record"]["moves"], 1)
        steps = [m for n, m in self.cap.lines if n == "floor.wristlog"]
        self.assertEqual(len(steps), 3, steps)                   # approach, wipe: stroke 1, lift
        self.assertIn("'step': 'wipe: stroke 1'", steps[1])
        rec = eval(steps[1].split(" push ", 1)[1])               # the shift log's dict style
        self.assertGreater(rec["left_peak"], 4.0)
        self.assertNotIn("right", rec)                           # the idle hand felt nothing: left out
        self.assertEqual(eval(steps[0].split(" push ", 1)[1]), {"step": "approach"})

    def test_library_call_answers_physics_and_says_who_asked(self):
        h, ex, sup, ctx = self._start()
        r = sup.touch.press_and_slide("left", [0, 0, 1], [0.03, 0, 0], force_n=5.0)
        self.assertTrue(r["ok"])
        self.assertIn("physics", r)
        self.assertIn("grip_ratio", r["physics"])
        moves = [m for n, m in self.cap.lines if n == "floor.touchlog"]
        self.assertIn("'by': 'library'", moves[-1])
        r = sup.touch.call({"op": "move_until_contact", "arm": "right", "direction": [0, 0, -1], "force_n": 3.0})
        self.assertTrue(r["ok"])
        self.assertAlmostEqual(r["physics"]["contact"]["made"][0], 0.5, delta=0.02)   # 50 mm of 100 mm travel
        self.assertIsNone(r["physics"]["load_change_n"])         # still pressed: not measurable
        z = sup.touch.zero_wrist("right")
        self.assertIn("physics", z)
        self.assertIn(" zero_wrist {'arm': 'right', 'finished': True, 'by': 'library'",
                      [m for n, m in self.cap.lines if n == "floor.touchlog"][-1])
        wf = sup.touch.wrist_force("left")
        self.assertEqual(wf["physics"]["frames"], 1)
        keys = T.last_touch_keys(sup.touch, ex.t)
        self.assertEqual(set(keys), {"left_last_touch", "right_last_touch"})
        self.assertEqual(keys["right_last_touch"]["move"], "move_until_contact")

    def test_a_monitor_read_in_the_same_frame_is_not_a_second_frame(self):
        """The supervisor's monitor reads the sensors (both wrists) on frames inside a move: the move's record keeps one
        reading per frame (the frame cache serves both the same values)."""
        h, ex, sup, ctx = self._start()

        class Monitor:
            def on_frame(self, ctx_, ex_, t):
                sup._sensors()   # the touch hook's wrapper: Touch.sensors() -> wrist_force per arm

        ex.hooks.insert(0, Monitor())
        r = self.fm.force_hold_move(ex, "left", [0, 0, 1], [0.04, 0, 0], force=5.0)
        rows = len(r.info["approach"]["trace"]) + len(r.info["trace"])
        self.assertEqual(r.info["physics"]["frames"], rows)
        self.assertEqual(r.info["physics"]["gave_way"], [])
        h.after_policy(ctx, ex, None)

    def test_gave_way_and_lost_load(self):
        h, ex, sup, ctx = self._start()
        r = self.fm.force_hold_move(ex, "left", [0, 0, 1], [0.04, 0, 0], force=5.0, give_at=0.5)
        ph = r.info["physics"]
        self.assertEqual(len(ph["gave_way"]), 1, ph)
        self.assertAlmostEqual(ph["gave_way"][0]["at"], 0.5, delta=0.05)
        ex.w.carry["left"] = 0.0
        h.after_policy(ctx, ex, None)

    def test_frame_cache_one_request_a_frame(self):
        h, ex, sup, ctx = self._start()
        s = h.touch.sensor
        n0 = s.requests
        for _ in range(10):
            ex.frame()
            sup._sensors()        # a decision's sensors in the same frame: served the frame's reading
        self.assertEqual(s.requests - n0, 10)
        h.after_policy(ctx, ex, None)

    def test_off_without_the_key(self):
        h, ex, sup, ctx = self._start(record=False)
        orig = self.fm.force_hold_move
        self.assertFalse(h.touch.recording)
        s = h.touch.sensor
        n0 = s.requests
        for _ in range(5):
            ex.frame()
        self.assertEqual(s.requests, n0)            # no frame reads
        r = sup.touch.press_and_slide("left", [0, 0, 1], [0.03, 0, 0])
        self.assertNotIn("physics", r)
        self.assertIs(self.fm.force_hold_move, orig)
        self.assertEqual(self.cap.lines, [])
        self.assertNotIn("record", h.after_policy(ctx, ex, None))
        self.assertEqual(T.last_touch_keys(sup.touch, ex.t), {})


class StepsTest(unittest.TestCase):
    def test_spike_is_no_peak_and_quiet_arms_are_left_out(self):
        st = T.Steps()
        cap = Lines()
        lg = logging.getLogger("floor.wristlog")
        lg.addHandler(cap)
        lg.setLevel(logging.INFO)
        try:
            st.step("carry")
            for i in range(10):
                st.feed(i / FPS, "left", [0.0, 0.0, 8.0 if i == 4 else -2.0])   # a held part, one 8 N spike
                st.feed(i / FPS, "right", [0.1, 0.0, 0.2 if i != 4 else 0.9])   # a hand at rest (under 1 N)
            st.step("place")
            st.feed(1.0, "left", [0.0, 0.0, 0.1])
            st.flush()
        finally:
            lg.removeHandler(cap)
        a = eval(cap.lines[0][1].split(" push ", 1)[1])
        self.assertEqual(a, {"step": "carry", "left": [0.0, 0.0, -2.0], "left_peak": 2.0})
        b = eval(cap.lines[1][1].split(" push ", 1)[1])
        self.assertEqual(b["step"], "place")
        self.assertEqual(b["left"], [0.0, 0.0, -2.0])          # median of the last 3: the part still reads


class ShiftLogTest(unittest.TestCase):
    def test_lines_reach_the_shift_log_veil_clean(self):
        import datetime as dt

        from veil import logs as VL
        from veil.core import lint
        text = "\n".join([
            "2026-11-28 01:00:00,000 lab_autonomy.transfer [t=1.00] plan {'label': 'pre-grasp'}",
            "2026-11-28 01:00:01,000 floor.wristlog [t=2.50] push {'step': 'grasp: approach', 'left': [0.1, 0.0, 1.2], "
            "'left_peak': 1.4, 'right': [0.0, 0.0, 0.0], 'right_peak': 0.1}",
            "2026-11-28 01:00:02,000 floor.touchlog [t=3.25] press_and_slide {'arm': 'left', 'finished': False, "
            "'reason': 'approach: no contact within the travel', 'physics': {'frames': 12, 'gave_way': []}}",
            "2026-11-28 01:00:03,000 floor.touch touch record off: x",
        ])
        out = VL.shift_log(text, VL.ShiftClock(dt.datetime(2026, 11, 28, 9, 0, 0)))
        lines = out.strip().split("\n")
        self.assertEqual(len(lines), 3, out)
        self.assertTrue(lines[1].startswith("09:00:02 wrist push {'step': 'grasp: approach'"))
        self.assertTrue(lines[2].startswith("09:00:03 touch press_and_slide {'arm': 'left'"))
        self.assertEqual(lint(out), [])


class HookKeysTest(unittest.TestCase):
    def test_realtime_sensors_carry_the_last_move(self):
        from floor.tests import fakes  # noqa: F401 - the crystal stub when the lab is not importable
        from floor import hook as H
        touch = types.SimpleNamespace(last={"left": {"move": "press_and_slide", "finished": True, "t_end": 10.0,
                                                     "physics": {"frames": 3}}})
        dummy = types.SimpleNamespace(touch=touch)
        ex = types.SimpleNamespace(t=12.5)
        out = H.FloorSupervisor._touch_keys(dummy, ex, {"left_wrist_force_n": [0.0, 0.0, 1.0]})
        self.assertEqual(out["left_wrist_force_n"], [0.0, 0.0, 1.0])
        self.assertEqual(out["left_last_touch"], {"move": "press_and_slide", "finished": True, "ago_s": 2.5,
                                                  "physics": {"frames": 3}})
        self.assertEqual(H.FloorSupervisor._touch_keys(types.SimpleNamespace(), ex, {"a": 1}), {"a": 1})


if __name__ == "__main__":
    unittest.main()
