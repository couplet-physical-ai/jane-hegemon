"""The kit's delivered-load read-back (tasks/kit/delivered.py; jh-l12-delivered, overseer 13:19Z / 13:44Z Nov 29) on
synthetic step series: the momentum balance (force and torque, torque-free tumbling), gravity, the contact report
(normal points, friction anchors, actor0 / actor1 signs, a missing-anchor count, internal pairs), the articulation
link's incoming joint force, the hand's contacts ("hand force included"), the settle window, the 1 N / 0.05 N m
component floor, the 90 % fault and the 110 % relabel, the drive-side reading, a body PhysX put to sleep, any physics
rate, and the probe hook's options. Stdlib only."""
from __future__ import annotations

import argparse
import math
import types
import unittest

from tasks.kit import delivered as D

I3 = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))
G = (0.0, 0.0, -9.81)


def diag(a, b, c):
    return ((a, 0.0, 0.0), (0.0, b, 0.0), (0.0, 0.0, c))


def hdr(a0, a1, off, n, foff=0, fn=0):
    return types.SimpleNamespace(actor0=a0, actor1=a1, contact_data_offset=off, num_contact_data=n,
                                 friction_anchors_offset=foff, num_friction_anchors_data=fn)


def pt(J, x=(0.0, 0.0, 0.0)):
    return types.SimpleNamespace(impulse=J, position=x)


def state(m, v, w=(0.0, 0.0, 0.0), I=I3, com=(0.0, 0.0, 0.0)):
    return D.BodyState(m, com, I, v, w)


def free_series(rec, body, m, I_diag, F, tau, n, h, g=G, csum_fn=None, v0=(0.0, 0.0, 0.0), w0=(0.0, 0.0, 0.0)):
    """Integrate a body under F (+ gravity) and tau (diagonal inertia, world-aligned) and feed the recorder."""
    v, w = list(v0), list(w0)
    rec.add({body: state(m, v, w, diag(*I_diag))}, {})
    for _ in range(n):
        for i in range(3):
            v[i] += (F[i] / m + g[i]) * h
            w[i] += tau[i] / I_diag[i] * h
        rec.add({body: state(m, v, w, diag(*I_diag))}, csum_fn() if csum_fn else {})


class Momentum(unittest.TestCase):
    def test_free_body_force_and_torque(self):
        h = 1 / 480
        rec = D.Recorder(["b"], h)
        rec.phase("push", stated={"b": {"force": [20, 0, 0], "torque": [0, 0, 0.1]}})
        free_series(rec, "b", 0.1, (4e-5, 4e-5, 4e-5), (20, 0, 0), (0, 0, 0.1), 48, h)
        s = rec.summary()[-1]["bodies"]["b"]
        self.assertAlmostEqual(s["force"]["sustained"][0], 20.0, places=3)
        self.assertAlmostEqual(s["force"]["sustained"][2], 0.0, places=3)   # gravity is not a delivered load
        self.assertAlmostEqual(s["torque"]["sustained"][2], 0.1, places=4)
        self.assertEqual(s["delivered_ratio"], {"force_x": 1.0, "torque_z": 1.0})
        self.assertFalse(s["delivered_fault"])

    def test_free_fall_reads_zero(self):
        h = 1 / 240
        rec = D.Recorder(["b"], h)
        rec.phase("fall")
        free_series(rec, "b", 0.05, (1e-5,) * 3, (0, 0, 0), (0, 0, 0), 30, h)
        s = rec.summary()[-1]["bodies"]["b"]
        self.assertEqual([abs(x) for x in s["force"]["sustained"]], [0.0, 0.0, 0.0])
        self.assertNotIn("delivered_fault", s)   # nothing stated, nothing judged

    def test_torque_free_tumbling_reads_zero(self):
        """An anisotropic body spinning freely: I_world changes with its attitude, L = I w stays constant."""
        h = 1 / 480
        rec = D.Recorder(["b"], h)
        Ib = diag(1e-3, 2e-3, 3e-3)
        L = (2e-3, 1e-3, 3e-3)
        for k in range(30):
            a = 0.3 * k
            R = ((math.cos(a), -math.sin(a), 0.0), (math.sin(a), math.cos(a), 0.0), (0.0, 0.0, 1.0))
            Iw = D.world_inertia(R, I3, Ib)
            # w = I_world^-1 L (Iw = R Ib R^T -> inverse R Ib^-1 R^T)
            Ibi = diag(1 / 1e-3, 1 / 2e-3, 1 / 3e-3)
            Iwi = D._mm(D._mm(R, Ibi), D._T(R))
            w = D._mv(Iwi, L)
            rec.add({"b": D.BodyState(1.0, (0, 0, 0), Iw, (0.0, 0.0, -9.81 * h * k), w)}, {})
        s = rec.summary()[-1]["bodies"]["b"]
        for x in s["torque"]["peak"] + s["force"]["peak"]:
            self.assertAlmostEqual(x, 0.0, places=6)

    def test_any_rate(self):
        for hz in (240, 480, 960, 1920):
            h = 1 / hz
            rec = D.Recorder(["b"], h)
            rec.phase("push", stated={"b": {"force": [0, 3, 0]}})
            free_series(rec, "b", 0.05, (1e-5,) * 3, (0, 3, 0), (0, 0, 0), int(0.1 * hz), h)
            s = rec.summary()[-1]["bodies"]["b"]
            self.assertEqual(s["delivered_ratio"], {"force_y": 1.0}, hz)
            self.assertEqual(rec.block()["rate_hz"], float(hz))


class Contacts(unittest.TestCase):
    def test_resting_block_contacts_carry_mg(self):
        h, m = 1 / 480, 0.1
        owner = {7: "blk"}
        J = m * 9.81 * h
        rep = ([hdr(7, 99, 0, 4)], [pt((0, 0, J / 4))] * 4, [])
        rec = D.Recorder(["blk"], h)
        rec.phase("rest")
        rec.add({"blk": state(m, (0, 0, 0))}, {})
        for _ in range(20):
            cs = D.contact_sums(*rep, owner, h)
            rec.add({"blk": state(m, (0, 0, 0))}, cs)
        s = rec.summary()[-1]["bodies"]["blk"]
        self.assertAlmostEqual(s["force"]["sustained"][2], 0.0, places=6)
        self.assertAlmostEqual(s["contact_force"]["sustained"][2], 0.981, places=6)

    def test_actor1_sign_and_internal_pairs(self):
        h = 0.01
        owner = {1: "a", 2: "b", 3: "b"}
        heads = [hdr(1, 2, 0, 1), hdr(2, 3, 1, 1)]   # a|b, then b|b (two shapes of one body: internal, skipped)
        data = [pt((0, 0, 0.01)), pt((5, 5, 5))]
        cs = D.contact_sums(heads, data, [], owner, h)
        self.assertEqual(cs["a"]["f"], (0.0, 0.0, 1.0))      # +J on actor0
        self.assertEqual(cs["b"]["f"], (0.0, 0.0, -1.0))     # -J on actor1
        self.assertEqual(cs["b"]["n"], 1)

    def test_friction_anchors_counted_and_missing_ones_flagged(self):
        h = 0.01
        owner = {1: "a"}
        heads = [hdr(1, 50, 0, 1, foff=0, fn=2)]
        data = [pt((0, 0, 0.02))]
        anchors = [pt((-0.01, 0, 0)), pt((-0.005, 0, 0))]
        cs = D.contact_sums(heads, data, anchors, owner, h)
        self.assertEqual([round(x, 9) for x in cs["a"]["f"]], [-1.5, 0.0, 2.0])
        self.assertEqual(cs["_miss"], 0)
        cs2 = D.contact_sums(heads, data, [], owner, h)       # not the step's first full read: no anchors
        self.assertEqual(cs2["_miss"], 1)
        self.assertEqual(cs2["a"]["f"], (0.0, 0.0, 2.0))
        rec = D.Recorder(["a"], h)
        rec.add({"a": state(1, (0, 0, 0))}, cs2)
        self.assertEqual(rec.block()["anchor_misses"], 1)

    def test_pressed_and_pushed_sideways_on_a_table(self):
        """20 N down and 3 N sideways held by static friction: the delivered load is the press and the push; the
        contacts (normal + friction anchor) carry it and m g."""
        h, m = 1 / 480, 0.1
        owner = {7: "blk"}
        rec = D.Recorder(["blk"], h)
        rec.phase("press+side", stated={"blk": {"force": [3, 0, -20]}})
        rec.add({"blk": state(m, (0, 0, 0))}, {})
        for _ in range(30):
            rep = ([hdr(99, 7, 0, 1, 0, 1)], [pt((0, 0, -(20 + m * 9.81) * h))], [pt((3 * h, 0, 0))])  # block = actor1
            rec.add({"blk": state(m, (0, 0, 0))}, D.contact_sums(*rep, owner, h))
        s = rec.summary()[-1]["bodies"]["blk"]
        self.assertEqual(s["delivered_ratio"], {"force_x": 1.0, "force_z": 1.0})
        self.assertAlmostEqual(s["contact_force"]["sustained"][0], -3.0, places=6)
        self.assertFalse(s["delivered_fault"])

    def test_contact_moment_about_the_com(self):
        """A plate turned by a drive against a stop: the stop's contact couple balances the drive torque, the plate is
        still: tau_ext = the drive's delivered torque (the contact's moment is taken about the COM, not the origin)."""
        h = 1 / 480
        owner = {5: "plate"}
        com = (6.0, 1.0, 0.41)
        x = (6.04, 1.02, 0.41)               # the stop contact, 4 cm from the COM along x
        Fy = -3.0 / 0.04                     # the stop pushes -y: moment -3 N m about z
        rec = D.Recorder(["plate"], h)
        rec.phase("hold", stated={"plate": {"torque": [0, 0, 3.0]}})
        rec.add({"plate": D.BodyState(0.5, com, I3, (0, 0, 0), (0, 0, 0))}, {})
        for _ in range(30):
            rep = ([hdr(5, 77, 0, 1)], [pt((0, Fy * h, 0), x)], [])
            rec.add({"plate": D.BodyState(0.5, com, I3, (0, 0, 0), (0, 0, 0))}, D.contact_sums(*rep, owner, h))
        s = rec.summary()[-1]["bodies"]["plate"]
        self.assertAlmostEqual(s["torque"]["sustained"][2], 3.0, places=6)
        self.assertEqual(s["delivered_ratio"], {"torque_z": 1.0})


class Articulated(unittest.TestCase):
    def test_incoming_joint_force_removed(self):
        """A link hanging still on its joint: the joint carries m g; without removing it the link would read +m g."""
        h, m = 1 / 480, 0.5
        rec = D.Recorder(["key"], h)
        rec.phase("hang")
        rec.add({"key": state(m, (0, 0, 0))}, {})
        for _ in range(10):
            rec.add({"key": state(m, (0, 0, 0))}, {}, joints={"key": ((0, 0, m * 9.81), (0, 0, 0))})
        s = rec.summary()[-1]["bodies"]["key"]
        self.assertAlmostEqual(s["force"]["sustained"][2], 0.0, places=6)
        self.assertAlmostEqual(s["joint_force"]["sustained"][2], 4.905, places=6)
        rec2 = D.Recorder(["key"], h)
        for _ in range(20):
            rec2.add({"key": state(m, (0, 0, 0))}, {}, asleep=set())   # awake (the adapter says so), joint not removed
        self.assertAlmostEqual(rec2.summary()[-1]["bodies"]["key"]["force"]["sustained"][2], 4.905, places=6)

    def test_drive_side_reading_and_fault(self):
        h = 1 / 480
        rec = D.Recorder([], h)
        rec.phase("turn", stated={"Dh": {"force": 3.0}, "Dy": {"force": 3.0}})
        for k in range(48):
            rec.add({}, {}, drives={"Dh": 2.97, "Dy": 0.08})
        d = rec.summary()[-1]["drives"]
        self.assertFalse(d["Dh"]["delivered_fault"])
        self.assertAlmostEqual(d["Dh"]["delivered_ratio"], 0.99, places=4)
        self.assertTrue(d["Dy"]["delivered_fault"])
        self.assertTrue(rec.block()["delivered_fault"])


class Sleep(unittest.TestCase):
    def test_a_sleeping_body_is_counted_not_read(self):
        """PhysX puts a resting body to sleep: no contact pair, velocities exactly zero. Read as momentum it would show a
        phantom +m g; it is counted asleep instead (nothing acts on a sleeping body)."""
        h, m = 1 / 480, 0.157
        rec = D.Recorder(["pin"], h)
        rec.phase("settle")
        rec.add({"pin": state(m, (0, 0, 1e-7))}, {})          # the last awake step: a residual velocity
        for _ in range(40):
            rec.add({"pin": state(m, (0, 0, 0))}, {})       # asleep from here (the onset step included)
        s = rec.summary()[-1]["bodies"]["pin"]
        self.assertEqual(s["asleep_steps"], 40)
        self.assertEqual(s["steps"], 0)
        self.assertEqual(s["force"]["sustained"], [None, None, None])
        self.assertEqual(s["force"]["peak"], [None, None, None])
        # a resting body with its contact pair is awake: read (contacts carry m g, F_ext 0)
        rec2 = D.Recorder(["pin"], h)
        rec2.add({"pin": state(m, (0, 0, 0))}, {})
        for _ in range(40):
            cs = D.contact_sums([hdr(1, 9, 0, 1)], [pt((0, 0, m * 9.81 * h))], [], {1: "pin"}, h)
            rec2.add({"pin": state(m, (0, 0, 0))}, cs)
        s2 = rec2.summary()[-1]["bodies"]["pin"]
        self.assertNotIn("asleep_steps", s2)
        self.assertAlmostEqual(s2["force"]["sustained"][2], 0.0, places=6)


class Rules(unittest.TestCase):
    def _turn(self, delivered, stated=3.0, n=48, h=1 / 480):
        """A body whose angular momentum grows by `delivered` N m per s (no contacts): tau_ext = delivered."""
        rec = D.Recorder(["k"], h)
        rec.phase("turn", stated={"k": {"torque": [0, 0, stated]}})
        free_series(rec, "k", 0.5, (1e-3,) * 3, (0, 0, 0), (0, 0, delivered), n, h)
        return rec.summary()[-1]["bodies"]["k"]

    def test_ninety_percent_fault(self):
        self.assertTrue(self._turn(0.1)["delivered_fault"])         # the echo: 3 N m stated, 0.1 delivered
        self.assertFalse(self._turn(2.73)["delivered_fault"])       # 91 %
        s = self._turn(2.6)                                         # 87 %
        self.assertTrue(s["delivered_fault"])
        self.assertEqual(s["fault_components"], ["torque_z"])
        self.assertTrue(self._turn(-3.0)["delivered_fault"])        # the wrong way: ratio -1
        o = self._turn(3.6)                                         # 120 %: relabel, not a fault
        self.assertFalse(o["delivered_fault"])
        self.assertTrue(o["delivered_over"])

    def test_component_floor(self):
        h = 1 / 480
        rec = D.Recorder(["b"], h)
        rec.phase("p", stated={"b": {"force": [20, 0.5, 0], "torque": [0.04, 0, 0]}})
        free_series(rec, "b", 0.1, (1e-4,) * 3, (20, 0, 0), (0, 0, 0), 30, h)
        s = rec.summary()[-1]["bodies"]["b"]
        self.assertEqual(list(s["delivered_ratio"]), ["force_x"])   # 0.5 N and 0.04 N m are under the floor
        self.assertFalse(s["delivered_fault"])

    def test_settle_window(self):
        """A 5 ms spike at the phase start is in the peak, not in the sustained median (20 ms settle)."""
        h = 1 / 1920
        rec = D.Recorder(["b"], h)
        rec.add({"b": state(0.1, (0, 0, 0))}, {})
        rec.phase("p", stated={"b": {"force": [10, 0, 0]}})
        v = 0.0
        for k in range(192):
            F = 40.0 if k < 10 else 10.0
            v += F / 0.1 * h
            rec.add({"b": state(0.1, (v, 0, -9.81 * h * (k + 1)))}, {})
        s = rec.summary()[-1]["bodies"]["b"]
        self.assertAlmostEqual(s["force"]["peak"][0], 40.0, places=3)
        self.assertAlmostEqual(s["force"]["sustained"][0], 10.0, places=3)
        self.assertEqual(s["sustained_steps"], 192 - round(0.020 * 1920))

    def test_hand_force_included(self):
        """The robot hand pushes the part 5 N +x through contact: not subtracted (the hand's push IS the delivered
        load), summed apart, and the phase says so; the table's contact is subtracted."""
        h, m = 1 / 480, 0.2
        owner = {3: "part"}
        hand = {11: True, 12: True}
        rec = D.Recorder(["part"], h)
        rec.phase("hand push", stated={"part": {"force": [5, 0, 0]}})
        v = 0.0
        rec.add({"part": state(m, (0, 0, 0))}, {})
        for _ in range(30):
            v += 5.0 / m * h
            rep = ([hdr(3, 11, 0, 1), hdr(12, 3, 1, 1), hdr(3, 99, 2, 1)],
                   [pt((2.5 * h, 0, 0)), pt((-2.5 * h, 0, 0)), pt((0, 0, m * 9.81 * h))], [])
            cs = D.contact_sums(*rep, owner, h, hand=lambda a: hand.get(a, False))
            rec.add({"part": state(m, (v, 0, 0))}, cs)
        ph = rec.summary()[-1]
        s = ph["bodies"]["part"]
        self.assertEqual(s["remark"], D.HAND_NOTE)
        self.assertEqual(ph["hand"], D.HAND_NOTE)
        self.assertAlmostEqual(s["force"]["sustained"][0], 5.0, places=4)
        self.assertAlmostEqual(s["hand_force"]["sustained"][0], 5.0, places=4)
        self.assertAlmostEqual(s["contact_force"]["sustained"][2], m * 9.81, places=4)
        self.assertFalse(s["delivered_fault"])

    def test_block_shape(self):
        rec = D.Recorder(["b"], 1 / 480)
        b = rec.block({"read": {"x": 1}})
        for k in ("method", "frame", "rate_hz", "settle_s", "ratio_min", "phases", "delivered_fault", "anchor_misses"):
            self.assertIn(k, b)
        self.assertEqual(b["ratio_min"], 0.9)
        self.assertEqual(b["settle_s"], 0.02)


class Hook(unittest.TestCase):
    def test_options(self):
        ap = argparse.ArgumentParser()
        D.add_args(ap)
        a = ap.parse_args(["--delivered", "/World/a, /World/b", "--delivered-hand", "/World/Bench/left_arm"])
        self.assertEqual(D.bodies_arg(a.delivered), ["/World/a", "/World/b"])
        self.assertEqual(D.bodies_arg(a.delivered_hand), ["/World/Bench/left_arm"])
        self.assertEqual(a.delivered_settle_ms, 20.0)
        self.assertIsNone(D.from_args(ap.parse_args([]), stage=None))   # off: no recorder, nothing touched

    def test_server_started_through_the_entry(self):
        """probe.py --delivered: learning.eval.batch.Server.start's server Popen runs tasks/kit/delivered_serve.py with
        the lab's script and the bodies in its environment; any other Popen passes through; restored after."""
        from tasks.kit import delivered_serve as DS

        calls = []
        fake = types.SimpleNamespace(subprocess=types.SimpleNamespace(Popen=lambda args, *a, **kw: calls.append((args, kw))))
        orig = fake.subprocess.Popen
        server = ["timeout", "7200", "/py", "-u", "/lab/learning/eval/serve_eval.py", "serve", "--backend", "isaac"]
        with DS.through(fake, ["pin"], ["/World/Bench/left_arm"], settle_s=0.03):
            fake.subprocess.Popen(list(server), env={"LAB_GPU": "1"})
            fake.subprocess.Popen(["nvidia-smi"])
        self.assertIs(fake.subprocess.Popen, orig)
        (a1, kw1), (a2, kw2) = calls
        self.assertEqual(a1[4], str(DS.HERE))
        self.assertEqual(a1[5:], server[5:])
        env = kw1["env"]
        self.assertEqual(env[DS.ENV_SCRIPT], server[4])
        self.assertEqual(env[DS.ENV_BODIES], "pin")
        self.assertEqual(env[DS.ENV_HAND], "/World/Bench/left_arm")
        self.assertEqual(env[DS.ENV_SETTLE], "0.03")
        self.assertEqual(env["LAB_GPU"], "1")
        self.assertEqual(a2, ["nvidia-smi"])
        self.assertNotIn("env", kw2)


if __name__ == "__main__":
    unittest.main()
