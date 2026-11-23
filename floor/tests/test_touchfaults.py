"""floor/touchfaults.py: the wrist sensor's faults on hard cells of an era-2 exam (stage/variants/touch.toml,
stage/touchspec.py, floor/touch.py's hook).

    python -m unittest floor.tests.test_touchfaults -v        (stdlib; the lab's force_moves is faked)
"""
from __future__ import annotations

import dataclasses
import json
import math
import sys
import types
import unittest
from pathlib import Path

from floor import touch as T
from floor import touchfaults as TF
from stage import touchspec as TS

REPO = Path(__file__).resolve().parents[2]
HARD = TF.load_profiles()["hard"]
CELL = ("P4a/v1:pose_far/hard", 966003)


@dataclasses.dataclass
class Rd:
    t: float
    force: list
    torque: list
    R: object = "R"
    n: int = 8
    force_std: list = dataclasses.field(default_factory=lambda: [0.01, 0.01, 0.01])


class Ex:
    """A fake executor: 30 Hz frames, a true load that ramps up from frame 60 (a hand pressing a surface)."""

    def __init__(self):
        self.t = 2.0
        self.bench = object()

    def frame(self):
        self.t += 1.0 / 30


def true_load(ex, side):
    k = round((ex.t - 2.0) * 30)
    fz = -9.0 + (0.05 * (k - 60) if k > 60 else 0.0)
    return Rd(ex.t, Vec([0.0, 0.0 if side == "left" else 0.5, fz]), Vec([0.0, 0.01, 0.0]))


def fake_fm():
    fm = types.ModuleType("lab_autonomy.force_moves")

    class WristSensor:
        def __init__(self, bench):
            self.bench, self.bias, self.bias_torque, self.last = bench, {}, {}, {}
            self.ex = None

        def read(self, side):
            rd = true_load(self.ex, side)
            self.last[side] = rd
            return rd

        def tare(self, ex, side, frames=6):
            self.read(side)
            acc = [0.0, 0.0, 0.0]
            for _ in range(frames):
                ex.frame()
                acc = [a + b for a, b in zip(acc, self.read(side).force)]
            self.bias[side] = [a / frames for a in acc]
            self.bias_torque[side] = [0.0, 0.0, 0.0]
            return self.bias[side]

        def contact_of(self, side, rd):
            return Vec([a - b for a, b in zip(rd.force, self.bias.get(side, [0, 0, 0]))])

        def contact(self, ex, side):
            return self.contact_of(side, self.read(side))

    def sensor_for(ex):
        s = getattr(ex, "_wrist_sensor", None)
        if s is None:
            s = ex._wrist_sensor = WristSensor(ex.bench)
        s.ex = ex
        return s

    class Res:
        def __init__(self, ok, reason, info):
            self.ok, self.reason, self.info, self.t_start, self.t_end = ok, reason, info, 0.0, 1.0

    def guarded_move(ex, side, direction, force=3.0, speed=0.01, max_travel=0.1, sensor=None, **_):
        """The controls layer's loop shape: tare, then one frame + one contact read per step, stop on the push."""
        sensor = sensor or sensor_for(ex)
        sensor.tare(ex, side)
        trace = []
        for _ in range(240):
            ex.frame()
            fa = -sensor.contact(ex, side)[2] * (-1 if direction[2] < 0 else 1)
            trace.append(round(fa, 4))
            if fa >= force:
                return Res(True, "", {"contact": True, "force": fa, "trace": trace, "frames": len(trace)})
        return Res(False, "no contact within the travel", {"contact": False, "trace": trace})

    fm.WristSensor, fm.sensor_for, fm.guarded_move = WristSensor, sensor_for, guarded_move
    fm.force_hold_move = fm.spiral_search = lambda *a, **k: Res(False, "x", {})
    return fm


class Vec(list):
    def __sub__(self, o):
        return Vec([a - b for a, b in zip(self, o)])

    def __rmul__(self, k):
        return Vec([k * a for a in self])

    def __mul__(self, k):
        return Vec([k * a for a in self])


def spec(profile="hard", cell=CELL):
    exam = {"era": 2, "sense_touch": TF.load_profiles()}
    s = {"hooks": ["floor.hook:make_hook"], "seed": cell[1],
         "floor": {"scenario": cell[0], "profile": profile, "cell_seed": cell[1]}}
    return TS.apply(exam, [s])[0]


class _LabFake(unittest.TestCase):
    def setUp(self):
        self._saved = {k: sys.modules.get(k) for k in ("lab_autonomy", "lab_autonomy.force_moves")}
        fm = fake_fm()
        pkg = types.ModuleType("lab_autonomy")
        pkg.force_moves = fm
        sys.modules["lab_autonomy"], sys.modules["lab_autonomy.force_moves"] = pkg, fm
        self.fm = fm

    def tearDown(self):
        for k, v in self._saved.items():
            if v is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = v

    def run_arm(self, s, policy_frames=150, move_at=None):
        """One arm of a cell: before_policy (the shift-start tare), the policy clock, a sensor reading every 5 frames
        (decisions), optionally a guarded move. -> (sensor readings, move answer, hook results)."""
        ex = Ex()
        sup = types.SimpleNamespace(_sensors=lambda: {"left_gripper_opening_mm": 40.0})
        ctx = types.SimpleNamespace(hooks=[sup], t0=None)
        h = T.make_hook(s)
        ctx.hooks.append(h)
        h.on_start(ctx, None, None)
        h.before_policy(ctx, ex, None)
        ctx.t0 = ex.t
        reads, move = [], None
        for k in range(policy_frames):
            ex.frame()
            if k % 5 == 0:
                reads.append(sup._sensors())
            if move_at is not None and k == move_at:
                move = sup.touch.move_until_contact("left", [0, 0, -1], force_n=3.0)
        return reads, move, h.after_policy(ctx, ex, None), ex


class ProfilesTest(unittest.TestCase):
    def test_toml_compiles_reg_none_hard_on(self):
        p = TF.load_profiles()
        self.assertEqual(set(p), {"reg", "hard"})
        self.assertFalse(TF.is_on(p["reg"]))
        self.assertTrue(TF.is_on(p["hard"]))
        self.assertEqual(TF.describe(p["reg"]), "none")

    def test_hard_values_realistic(self):
        h = HARD
        self.assertTrue(0.1 <= h["noise_n"] <= 0.3)                       # typical 6-axis F/T noise
        self.assertTrue(0 < h["noise_nm"] <= 0.02)
        self.assertTrue(0 < h["bias_n"] <= 2.0)
        lo, hi = h["drift_n_per_min"]
        self.assertTrue(0 < lo <= hi <= 2.0)                                # 1-2 N over minutes
        self.assertTrue(0 < h["spike_per_s"] <= 0.2)
        self.assertTrue(0 < h["spike_n"][0] <= h["spike_n"][1] <= 10.0)    # under the controls layer's 60 N stop
        self.assertTrue(0 < h["dropout_per_min"] <= 2.0)
        self.assertTrue(0.5 <= h["dropout_s"][0] <= h["dropout_s"][1] <= 1.5)
        self.assertTrue(1 <= h["lag_frames"][0] <= h["lag_frames"][1] <= 3)

    def test_schema_refuses(self):
        with self.assertRaises(TF.TouchFaultError):
            TF.compile_profile({"noise": 0.2})
        with self.assertRaises(TF.TouchFaultError):
            TF.compile_profile({"noise_n": "x"})
        with self.assertRaises(TF.TouchFaultError):
            TF.compile_profile({"noise_n": -1})

    def test_draws_in_range(self):
        for seed in range(966000, 966040):
            tf = TF.TouchFaults("P4a/nominal/hard", seed, HARD)
            for arm in TF.ARMS:
                self.assertIn(tf.lag(arm), (1, 2))
                bf, bt = tf.bias(arm)
                self.assertTrue(all(abs(x) <= 1.0 for x in bf) and all(abs(x) <= 0.02 for x in bt))
                d = math.sqrt(sum(x * x for x in tf.drift(arm, 60.0)[0]))
                self.assertTrue(0.5 - 1e-9 <= d <= 1.0 + 1e-9)
                self.assertEqual(tf.drift(arm, -3.0)[0], [0.0, 0.0, 0.0])
        tf = TF.TouchFaults(*CELL, HARD)
        sch = tf.schedule(600.0)["left"]
        self.assertTrue(10 <= len(sch["spikes"]) <= 60)                     # 0.05/s over 10 min ~ 30
        for a, b in sch["dropouts"]:
            self.assertTrue(0.8 - 1e-3 <= b - a <= 1.2 + 1e-3)
        for fi in range(0, 18000):
            sp = tf.spike("left", fi)
            if sp:
                m = math.sqrt(sum(x * x for x in sp[0]))
                self.assertTrue(2.0 - 1e-9 <= m <= 8.0 + 1e-9)
        n_spike_frames = sum(1 for fi in range(18000) if tf.spike("left", fi))
        self.assertEqual(n_spike_frames, len(sch["spikes"]))               # each spike: exactly one frame

    def test_deterministic_per_cell(self):
        a, b = TF.TouchFaults(*CELL, HARD), TF.TouchFaults(*CELL, HARD)
        c = TF.TouchFaults(CELL[0], CELL[1] + 1, HARD)
        self.assertEqual(a.schedule(300.0), b.schedule(300.0))
        self.assertEqual([a.offset("left", "run", i) for i in range(200)], [b.offset("left", "run", i) for i in range(200)])
        self.assertNotEqual(a.schedule(300.0), c.schedule(300.0))
        self.assertNotEqual(a.bias("left"), a.bias("right"))


class TouchSpecTest(unittest.TestCase):
    def test_hard_gets_the_table_reg_nothing(self):
        self.assertEqual(spec("hard")["touch"]["faults"], HARD)
        self.assertNotIn("touch", spec("reg"))
        self.assertEqual(spec("hard")["hooks"][-1], TS.TOUCH_HOOK)

    def test_no_sense_touch_same_as_before(self):
        s = {"hooks": [], "floor": {"profile": "hard"}}
        out = TS.apply({"era": 2}, [s])[0]
        self.assertEqual(out, {"hooks": [TS.TOUCH_HOOK], "floor": {"profile": "hard"}})
        self.assertIs(TS.apply({}, [s])[0], s)

    def test_lineage8_untouched(self):
        exam = json.loads((REPO / "pack" / "exams" / "lineage-8.json").read_text())
        self.assertNotIn("sense_touch", exam)
        specs = [{"hooks": ["floor.hook:make_hook"], "floor": {"profile": "hard"}}]
        self.assertIs(TS.apply(exam, specs), specs)


class SensorTest(_LabFake):
    def test_reg_readings_byte_identical(self):
        r_none, m_none, res_none, _ = self.run_arm({"hooks": [], "floor": {"scenario": CELL[0], "cell_seed": CELL[1]}},
                                                   move_at=100)
        r_reg, m_reg, res_reg, ex = self.run_arm(spec("reg"), move_at=100)
        self.assertEqual(json.dumps(r_reg), json.dumps(r_none))
        self.assertEqual(json.dumps(m_reg), json.dumps(m_none))
        self.assertNotIn("faults", res_reg)
        self.assertIs(type(ex._wrist_sensor), self.fm.WristSensor)

    def test_hard_paired_arms_identical_and_different_from_reg(self):
        a = self.run_arm(spec("hard"), move_at=100)
        b = self.run_arm(spec("hard"), move_at=100)
        reg = self.run_arm(spec("reg"), move_at=100)
        self.assertEqual(json.dumps(a[0]), json.dumps(b[0]))
        self.assertEqual(json.dumps(a[1]), json.dumps(b[1]))
        self.assertEqual(a[2]["faults"]["schedule"], b[2]["faults"]["schedule"])
        self.assertNotEqual(json.dumps(a[0]), json.dumps(reg[0]))
        self.assertTrue(a[2]["faults"]["installed"])
        json.dumps(a[2])

    def test_the_moves_read_the_faulty_sensor(self):
        reads, move, res, ex = self.run_arm(spec("hard"), move_at=100)
        s = self.fm.sensor_for(ex)
        self.assertIsInstance(s, self.fm.WristSensor)
        self.assertIs(type(s).__name__, "FaultyWristSensor")
        self.assertIsNotNone(move)
        _, mreg, _, _ = self.run_arm(spec("reg"), move_at=100)
        self.assertTrue(move["ok"] and mreg["ok"])
        # the guarded move stops on the faulty reading: a different push and stop frame than the exact reading's
        self.assertNotEqual((move["force"], move["frames"]), (mreg["force"], mreg["frames"]))
        self.assertGreaterEqual(res["faults"]["reads"], move["frames"] + 6 + 30)   # its tare + every step + decisions

    def _sensor(self, s, clock):
        tf = TF.from_spec(s)
        sens = TF.sensor_class(self.fm)(object(), tf, clock)
        return tf, sens

    def test_lag_delivers_the_reading_n_frames_back(self):
        s = spec("hard")
        tf, sens = self._sensor(s, None)
        ex = Ex()
        sens.ex = ex
        t = {"v": 0.0}
        sens.clock = lambda: ("run", t["v"])
        n = {a: tf.lag(a) for a in TF.ARMS}
        got = {}
        for k in range(0, 40):
            t["v"] = (k + 0.5) / 30
            ex.t = 2.0 + k / 30
            rd = sens.read("left")
            got[k] = rd
        for k in range(10, 40):
            if tf.dropout("left", (k + 0.5) / 30) is not None:
                continue
            src = k - n["left"]
            want = true_load(types.SimpleNamespace(t=2.0 + src / 30), "left").force
            off = tf.offset("left", "run", src)[0]
            self.assertEqual([round(x, 9) for x in got[k].force], [round(a + b, 9) for a, b in zip(want, off)])
            self.assertEqual(got[k].t, 2.0 + src / 30)

    def test_dropout_holds_the_last_value(self):
        # find a cell + time with a dropout window early on (Poisson; draws are fixed per cell)
        for seed in range(966000, 967000):
            tf = TF.TouchFaults("P4a/nominal/hard", seed, HARD)
            w = tf.f.windows_until("touch:dropout:left", HARD["dropout_per_min"] / 60, HARD["dropout_s"], 60.0)
            if w and w[0][0] > 1.0:
                break
        else:
            self.fail("no dropout in 1000 cells")
        s = spec("hard", ("P4a/nominal/hard", seed))
        tf, sens = self._sensor(s, None)
        ex = Ex()
        sens.ex = ex
        t = {"v": 0.0}
        sens.clock = lambda: ("run", t["v"])
        t0, t1 = w[0]
        out = []
        k = 0
        while k / 30 < t1 + 0.5:
            t["v"] = k / 30
            ex.t = 2.0 + k / 30
            out.append((k / 30, sens.read("left")))
            k += 1
        before = [rd for tt, rd in out if tt < t0 - 1e-6][-1]
        inside = [rd for tt, rd in out if t0 + 1e-6 < tt < t1 - 0.04]
        after = [rd for tt, rd in out if tt > t1 + 0.1]
        self.assertGreater(len(inside), 15)
        for rd in inside:
            self.assertEqual(rd.force, before.force)                       # the same packet, noise and all
            self.assertEqual(rd.t, before.t)
        self.assertNotEqual(after[-1].force, before.force)
        self.assertGreater(tf.stats["dropout_reads"], 15)


class Era2PlanTest(unittest.TestCase):
    def test_step1_exam_carries_sense_touch(self):
        sys.path.insert(0, str(REPO / "scripts"))
        import era2  # noqa: PLC0415
        e8 = json.loads((REPO / "pack" / "exams" / "lineage-8.json").read_text())
        out = era2.plan_step(1, 9, e8, REPO / "tasks", {}, set())
        self.assertEqual(out["exam"]["sense_touch"], {"reg": TF.load_profiles()["reg"], "hard": HARD})
        self.assertEqual(out["report"]["sense_touch"]["reg"], "none")
        self.assertIn("lag 1-2 frames", era2.text_report(out["report"]))
        self.assertFalse([p for p in out["report"]["problems"] if "sense_touch" in p])


class VeilTest(unittest.TestCase):
    def test_what_jane_reads_passes(self):
        from veil import core
        # the keys and calls Jane sees are unchanged; the hook's report keys and the doc's library section pass too
        rep = TF.report(TF.TouchFaults(*CELL, HARD), types.SimpleNamespace(t0=0.0), types.SimpleNamespace(t=30.0))
        self.assertEqual(core.lint(" ".join(rep) + " " + " ".join(rep["schedule"]["left"])), [])
        doc = (REPO / "docs" / "concepts" / "touch.md").read_text()
        api = doc.split("<!-- jane -->")[1].split("<!-- /jane -->")[0]
        self.assertEqual(core.lint(api), [])


if __name__ == "__main__":
    unittest.main()
