"""Seeded faults: determinism across arms, latency fit, outage / 429 windows, async client, sensing faults.

    python -m unittest discover -s floor/tests -t . -v
"""
from __future__ import annotations

import unittest

from floor.tests import fakes  # noqa: F401 - path + stubs first
from floor.tests.fakes import HARD, REG, SCENARIO, SEED, FakeJev
from floor import faults as F


def _pct(xs, q):
    v = sorted(xs)
    return v[int(round((len(v) - 1) * q / 100))]


class Clock:
    def __init__(self, t=0.0):
        self.t = t

    def __call__(self):
        return self.t


def _inside(f: F.Faults, name: str, t_max: float = 3600.0, step: float = 0.05):
    """First policy time inside a window of stream `name` (outage / r429) and outside the other stream."""
    t = 0.0
    while t < t_max:
        o, r = f.outage(t) is not None, f.r429(t) is not None
        if (o and name == "outage") or (r and not o and name == "r429"):
            return t
        t += step
    raise AssertionError(f"no {name} window within {t_max} s")


class TestDeterminism(unittest.TestCase):
    def test_same_cell_same_draws(self):
        a, b = F.Faults(SCENARIO, SEED, HARD), F.Faults(SCENARIO, SEED, HARD)
        self.assertEqual([a.latency_ms("decide", i) for i in range(50)], [b.latency_ms("decide", i) for i in range(50)])
        self.assertEqual(a.windows_until("outage", 1 / 60, [0.8, 1.2], 600), b.windows_until("outage", 1 / 60, [0.8, 1.2], 600))
        c = F.Faults(SCENARIO, SEED + 1, HARD)
        d = F.Faults(SCENARIO.replace("hard", "reg"), SEED, HARD)
        self.assertNotEqual([a.latency_ms("decide", i) for i in range(5)], [c.latency_ms("decide", i) for i in range(5)])
        self.assertNotEqual([a.latency_ms("decide", i) for i in range(5)], [d.latency_ms("decide", i) for i in range(5)])

    def test_rng_is_sha256_of_scenario_and_seed(self):
        import hashlib
        import struct

        f = F.Faults(SCENARIO, SEED, HARD)
        root = hashlib.sha256(f"{SCENARIO}|{SEED}".encode()).digest()
        h = hashlib.sha256(root + b"|lat|decide|0").digest()
        self.assertAlmostEqual(f.u("lat", "decide", 0), (struct.unpack(">Q", h[:8])[0] + 0.5) / 2 ** 64)

    def test_two_arms_different_call_counts_see_the_same_world(self):
        """Arm A asks Jev a monitor question every 1/3 s and decides at 3 points; arm B (L1 handles the monitor)
        only decides. The decides get identical latencies and identical outage / 429 verdicts."""
        ta = [5.0, 41.3, 77.9, 130.2]
        res = {}
        for arm, monitor in (("A", True), ("B", False)):
            f, clk, inner = F.Faults(SCENARIO, SEED, HARD), Clock(), FakeJev()
            fj = F.FaultyJev(inner, f, clk)
            out, t = [], 0.0
            for td in ta:
                while monitor and t < td:
                    clk.t = t
                    fj.ask({}, {"action": {}, "hand": {}})
                    t += 1 / 3
                clk.t = td
                r = fj.ask({}, {"next": {}})
                out.append((r.get("ok"), r.get("injected"), round(r["latency_ms"], 6)))
            res[arm] = (out, inner.n["decide"], inner.n["monitor"])
        self.assertEqual(res["A"][0], res["B"][0])
        self.assertGreater(res["A"][2], 300)
        self.assertEqual(res["B"][2], 0)

    def test_windows_do_not_depend_on_query_order(self):
        a, b = F.Faults(SCENARIO, SEED, HARD), F.Faults(SCENARIO, SEED, HARD)
        a.outage(500.0)  # one far query
        for t in range(0, 500):  # many incremental queries
            b.outage(float(t))
        self.assertEqual(a.windows_until("outage", 1 / 60, [0.8, 1.2], 500), b.windows_until("outage", 1 / 60, [0.8, 1.2], 500))


class TestLatency(unittest.TestCase):
    def test_reg_fit(self):
        f = F.Faults(SCENARIO, SEED, REG)
        xs = [f.latency_ms("monitor", i) for i in range(20000)]
        self.assertGreaterEqual(min(xs), 96.0)
        self.assertAlmostEqual(_pct(xs, 50), 120.0, delta=3.0)
        self.assertAlmostEqual(_pct(xs, 95), 210.0, delta=10.0)

    def test_hard_tail(self):
        f = F.Faults(SCENARIO, SEED, HARD)
        xs = [f.latency_ms("monitor", i) for i in range(20000)]
        tail = sum(1 for x in xs if x >= 400) / len(xs)
        self.assertAlmostEqual(tail, 0.08, delta=0.012)
        self.assertLessEqual(max(xs), 1500.0)

    def test_latency_replaced_and_wall_kept(self):
        f, inner = F.Faults(SCENARIO, SEED, REG), FakeJev(lat_ms=777.0)
        fj = F.FaultyJev(inner, f, Clock(3.0))
        r = fj.ask({}, {"next": {}})
        self.assertTrue(r["ok"])
        self.assertEqual(r["latency_ms_wall"], 777.0)
        self.assertAlmostEqual(r["latency_ms"], f.latency_ms("decide", 0))
        self.assertEqual(f.stats["latency"], 1)

    def test_no_faults_passes_through(self):
        f, inner = F.Faults(SCENARIO, SEED, None), FakeJev(lat_ms=321.0)
        r = F.FaultyJev(inner, f, Clock(1.0)).ask({}, {"next": {}})
        self.assertEqual(r["latency_ms"], 321.0)
        self.assertEqual(f.stats, {"latency": 0, "outage": 0, "r429": 0})

    def test_real_error_kept_and_counted(self):
        f, inner = F.Faults(SCENARIO, SEED, REG), FakeJev(error="http_429: slow down", lat_ms=55.0)
        r = F.FaultyJev(inner, f, Clock(1.0)).ask({}, {"next": {}})
        self.assertFalse(r["ok"])
        self.assertEqual(r["latency_ms"], 55.0)
        self.assertEqual(f.real, {"errors": 1, "r429": 1})


class TestWindows(unittest.TestCase):
    def test_reg_has_no_outage_or_429(self):
        f = F.Faults(SCENARIO, SEED, REG)
        self.assertTrue(all(f.outage(t / 10) is None and f.r429(t / 10) is None for t in range(6000)))

    def test_outage_rate_and_duration(self):
        f = F.Faults(SCENARIO, SEED, HARD)
        w = f.windows_until("outage", 1 / 60, [0.8, 1.2], 3600.0)
        self.assertAlmostEqual(len(w), 60, delta=20)  # 1 / min over an hour
        self.assertTrue(all(0.8 - 1e-3 <= b - a <= 1.2 + 1e-3 for a, b in w))

    def test_outage_skips_the_call(self):
        f, inner = F.Faults(SCENARIO, SEED, HARD), FakeJev()
        t_in = _inside(f, "outage")
        k, t0, t1 = f.outage(t_in)
        clk = Clock(t_in)
        fj = F.FaultyJev(inner, f, clk)
        r = fj.ask({}, {"next": {}})
        self.assertEqual(inner.n["decide"], 0)  # the real call never happened
        self.assertFalse(r["ok"])
        self.assertEqual(r["injected"], "outage")
        self.assertIn("timed out", r["error"])
        self.assertEqual(r["latency_ms"], 4000.0)  # the client's own timeout path
        clk.t = t1 + 1e-6
        if f.outage(clk.t) is None and f.r429(clk.t) is None:
            r2 = fj.ask({}, {"next": {}})
            self.assertTrue(r2["ok"])
            self.assertEqual(inner.n["decide"], 1)
        self.assertEqual(f.stats["outage"], 1)

    def test_429_is_a_fast_error(self):
        f, inner = F.Faults(SCENARIO, SEED, HARD), FakeJev()
        t_in = _inside(f, "r429")  # an outage wins when both overlap; this moment is 429 only
        r = F.FaultyJev(inner, f, Clock(t_in)).ask({}, {"go_on": {}})
        self.assertEqual(inner.n["accept"], 0)
        self.assertEqual(r["injected"], "r429")
        self.assertIn("429", r["error"])
        self.assertEqual(r["latency_ms"], 96.0)
        _, t0, t1 = f.r429(t_in)
        self.assertTrue(1.0 - 1e-3 <= t1 - t0 <= 3.0 + 1e-3)

    def test_async_client(self):
        f, inner = F.Faults(SCENARIO, SEED, HARD), FakeJev(lat_ms=50.0)
        clk = Clock(_inside(f, "outage"))
        aj = F.FaultyAsyncJev(F.FaultyJev(inner, f, clk))
        self.assertTrue(aj.submit({"t": 1}, {}, {"action": {}, "hand": {}}))
        self.assertFalse(aj.busy())  # skipped call: no thread, no request
        (tag, res), = aj.poll()
        self.assertEqual((tag["t"], res["injected"], res["latency_ms"]), (1, "outage", 4000.0))
        self.assertEqual(inner.n["monitor"], 0)
        clk.t = 0.01 if f.outage(0.01) is None and f.r429(0.01) is None else clk.t
        if f.outage(clk.t) is None:
            self.assertTrue(aj.submit({"t": 2}, {}, {"action": {}, "hand": {}}))
            aj.wait(5.0)
            (tag, res), = aj.poll()
            self.assertTrue(res["ok"])
            self.assertEqual(res["latency_ms_wall"], 50.0)
            self.assertEqual(inner.n["monitor"], 1)

    def test_kind_of(self):
        self.assertEqual(F.kind_of({"next": {}, "hand": {}}), "decide")
        self.assertEqual(F.kind_of({"go_on": {}}), "accept")
        self.assertEqual(F.kind_of({"action": {}, "hand": {}, "hand_box": {}}), "monitor")
        self.assertEqual(F.kind_of({"hand": {}}), "hold")


class TestSensing(unittest.TestCase):
    def test_sensors_noise_and_bias(self):
        f = F.Faults(SCENARIO, SEED, HARD)
        s = {"left_gripper_opening_mm": 24.0, "left_gripper_effort": 0.5, "left_gripper_closed_on_object": True,
             "right_gripper_opening_mm": None, "right_gripper_effort": 0.3, "right_arm_moving": False}
        a, b = f.sensors(s, 2.0), f.sensors(s, 2.0)
        self.assertEqual(a, b)  # same frame, same reading
        self.assertIsNone(a["right_gripper_opening_mm"])
        self.assertIs(a["left_gripper_closed_on_object"], True)
        self.assertNotEqual(a["left_gripper_opening_mm"], 24.0)
        xs = [f.sensors(s, t / 30)["left_gripper_opening_mm"] - 24.0 for t in range(3000)]
        mean = sum(xs) / len(xs)
        self.assertAlmostEqual(abs(mean), 1.0, delta=0.08)  # the bias, sign drawn per cell
        sd = (sum((x - mean) ** 2 for x in xs) / len(xs)) ** 0.5
        self.assertAlmostEqual(sd, 0.6, delta=0.08)
        self.assertEqual(f.sensors(s, 1.0), F.Faults(SCENARIO, SEED, HARD).sensors(s, 1.0))
        self.assertEqual(F.Faults(SCENARIO, SEED, REG).sensors(s, 1.0), s)

    def test_freeze_windows(self):
        f = F.Faults(SCENARIO, SEED, HARD)
        w = f.windows_until("freeze:top", 0.02, [0.5, 1.5], 3600.0)
        self.assertAlmostEqual(len(w), 72, delta=25)  # 0.02 / s over an hour
        self.assertNotEqual(w, f.windows_until("freeze:wrist_l", 0.02, [0.5, 1.5], 3600.0))

    @unittest.skipUnless(fakes.HAVE_NUMPY and fakes.HAVE_PIL, "numpy + PIL")
    def test_frame_faults_shape_and_determinism(self):
        import numpy as np

        f = F.Faults(SCENARIO, SEED, HARD)
        rgb = (np.random.default_rng(3).random((260, 416, 3)) * 255).astype(np.uint8)
        a, b = f.frame("top", rgb, 1.0), f.frame("top", rgb, 1.0)
        self.assertEqual((a.shape, a.dtype), (rgb.shape, np.uint8))
        self.assertTrue(np.array_equal(a, b))
        self.assertGreater(float(np.abs(a.astype(int) - rgb).mean()), 1.0)
        rgba = np.concatenate([rgb, np.full((260, 416, 1), 255, np.uint8)], axis=-1)
        self.assertEqual(f.frame("wrist_l", rgba, 1.0).shape, (260, 416, 4))
        self.assertTrue(np.array_equal(F.Faults(SCENARIO, SEED, REG).frame("top", rgb, 1.0), rgb))
        self.assertEqual(f.sense_stats["jpeg"], 3)


if __name__ == "__main__":
    unittest.main()
