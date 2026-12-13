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
            rep = ([hdr(5, 77, 0, 1, 0, 1)], [pt((0, Fy * h, 0), x)], [pt((0.0, 0.0, 0.0), x)])   # + its (idle) anchor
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


ALL = ((True, True, True), (True, True, True))


class SelfCheck(unittest.TestCase):
    """The read reports itself UNRELIABLE (no ratio, no fault) when its own consistency fails (overseer ruling, Nov 29):
    known-load balance, truncated report, absent / missing friction anchors. Unreliable outranks fault."""

    def _static(self, applied_tau, contact_tau, known=ALL, stated=None, n=40, h=1 / 720, extra=None, sat=None):
        """A still body (a key in a keyway): a KNOWN applied torque about y; the report's contacts carry contact_tau
        about y (a couple at +-4 mm in x, so no net force)."""
        owner = {5: "key"}
        rec = D.Recorder(["key"], h, g=(0.0, 0.0, 0.0))
        rec.phase("turn", stated={"key": {"torque": [0, stated if stated is not None else applied_tau, 0]}})
        rec.add({"key": state(0.008, (0, 0, 0))}, {})
        Fz = contact_tau / 0.008   # tau_y = z Fx - x Fz: +Fz at x=-4 mm and -Fz at x=+4 mm
        for _ in range(n):
            rep = ([hdr(5, 70, 0, 1, 0, 1), hdr(5, 71, 1, 1, 1, 1)],
                   [pt((0, 0, Fz * h), (-0.004, 0, 0)), pt((0, 0, -Fz * h), (0.004, 0, 0))],
                   [pt((0, 0, 0), (-0.004, 0, 0)), pt((0, 0, 0), (0.004, 0, 0))])
            cs = D.contact_sums(*rep, owner, h)
            if extra:
                extra(cs)
            rec.add({"key": state(0.008, (0, 0, 0))}, cs, applied={"key": ((0, 0, 0), (0, applied_tau, 0))},
                    known={"key": known}, saturated=sat)
        return rec

    def test_balance_closes_when_every_contact_is_read(self):
        rec = self._static(3.0, -3.0)
        s = rec.summary()[-1]["bodies"]["key"]
        self.assertAlmostEqual(s["torque"]["sustained"][1], 3.0, places=4)
        self.assertNotIn("delivered_unreliable", s)
        self.assertEqual(s["delivered_ratio"], {"torque_y": 1.0})
        self.assertEqual(s["self_check"]["balance"]["torque_y"]["residual"], 0.0)
        self.assertFalse(rec.block()["delivered_unreliable"])

    def test_an_unread_moment_is_unreliable_never_a_confident_low_number(self):
        """The padlock signature: 3 N m known applied, the report's contacts carry 1.31: delivered 1.31 would be a
        confident 0.436 FAULT; the balance against the known load does not close, so it is UNRELIABLE instead."""
        rec = self._static(3.0, -1.31)
        p = rec.summary()[-1]
        s = p["bodies"]["key"]
        self.assertTrue(s["delivered_unreliable"])
        self.assertIn("momentum balance does not close on torque_y", s["unreliable_reasons"][0])
        self.assertIsNone(s["delivered_ratio"])
        self.assertEqual(s["ratio_unreliable"], {"torque_y": 0.4367})
        self.assertFalse(s["delivered_fault"])       # unreliable outranks fault
        self.assertTrue(p["delivered_unreliable"])
        self.assertFalse(p["delivered_fault"])
        b = rec.block()
        self.assertTrue(b["delivered_unreliable"])
        self.assertFalse(b["delivered_fault"])

    def test_a_component_a_joint_can_carry_is_judged_as_before(self):
        """The room-anchored yielding drive: its joint carries torque_y (mask off), so no balance on it: 0.124 of 3 N m
        delivered is a real FAULT, not unreliable."""
        rec = self._static(0.0, -0.124, known=((True, True, True), (True, False, True)), stated=3.0)
        s = rec.summary()[-1]["bodies"]["key"]
        self.assertNotIn("delivered_unreliable", s)
        self.assertNotIn("torque_y", s["self_check"]["balance"])
        self.assertTrue(s["delivered_fault"])
        self.assertEqual(s["delivered_ratio"], {"torque_y": 0.0413})

    def test_no_known_mask_no_balance_check(self):
        rec = D.Recorder(["b"], 1 / 480)
        rec.phase("p", stated={"b": {"torque": [0, 0, 3.0]}})
        free_series(rec, "b", 0.5, (1e-3,) * 3, (0, 0, 0), (0, 0, 0.1), 30, 1 / 480)
        s = rec.summary()[-1]["bodies"]["b"]
        self.assertTrue(s["delivered_fault"])
        self.assertTrue(s["self_check"]["balance"].startswith("n/a"))

    def test_absent_anchors_make_the_read_unreliable(self):
        def drop(cs):
            cs["_miss"] = 2
            cs["key"]["miss"] = 2
        s = self._static(3.0, -3.0, extra=drop).summary()[-1]["bodies"]["key"]
        self.assertTrue(s["delivered_unreliable"])
        self.assertTrue(any("friction anchors absent" in r for r in s["unreliable_reasons"]))
        self.assertIsNone(s["delivered_ratio"])

    def test_loaded_header_without_anchors_is_counted_and_unreliable(self):
        h = 1 / 480
        cs = D.contact_sums([hdr(5, 70, 0, 2)], [pt((0, 0, 0.01)), pt((0, 0, 0.01))], [], {5: "key"}, h)
        self.assertEqual(cs["key"]["anchorless"], 1)
        self.assertEqual(cs["_miss"], 0)          # the old miss count could not see it (no anchor announced)
        idle = D.contact_sums([hdr(5, 70, 0, 1)], [pt((0, 0, 0.0))], [], {5: "key"}, h)
        self.assertEqual(idle["key"]["anchorless"], 0)   # an unloaded point needs no friction
        rec = D.Recorder(["key"], h)
        rec.phase("p")
        for _ in range(20):
            rec.add({"key": state(0.1, (0, 0, 0))}, cs)
        s = rec.summary()[-1]["bodies"]["key"]
        self.assertTrue(s["delivered_unreliable"])
        self.assertEqual(s["self_check"]["anchorless_headers"], 19)

    def test_truncated_report_is_unreliable(self):
        s = self._static(3.0, -3.0, sat="1048576 contact points >= gpuMaxRigidContactCount 1048576").summary()[-1]
        self.assertTrue(s["delivered_unreliable"])
        self.assertTrue(any("contact report truncated" in r for r in s["unreliable_reasons"]))

    def test_hand_push_is_not_a_balance_error(self):
        """A body pushed only by the hand (no applied load): delivered = the hand's contacts, residual 0."""
        h, m = 1 / 480, 1.0
        owner = {3: "blk"}
        rec = D.Recorder(["blk"], h, g=(0.0, 0.0, 0.0))
        rec.phase("push", stated={"blk": {"force": [4.0, 0, 0]}})
        v = 0.0
        rec.add({"blk": state(m, (v, 0, 0))}, {})
        for _ in range(30):
            v += 4.0 / m * h
            rep = ([hdr(3, 9, 0, 1, 0, 1)], [pt((4.0 * h, 0, 0))], [pt((0, 0, 0))])   # actor1 = the hand: +4 N on blk
            cs = D.contact_sums(*rep, owner, h, hand=lambda a: a == 9)
            rec.add({"blk": state(m, (v, 0, 0))}, cs, applied={}, known={"blk": ALL})
        s = rec.summary()[-1]["bodies"]["blk"]
        self.assertEqual(s["remark"], D.HAND_NOTE)
        self.assertNotIn("delivered_unreliable", s)
        self.assertEqual(s["delivered_ratio"], {"force_x": 1.0})

    def test_single_joint_push_is_accounted_for_and_an_unread_twist_is_caught(self):
        """The padlock's DVg pattern: the key held by a D6 that only pushes (14.1 N along the keyway y, anchor 30 mm
        from the COM, 2 mm off axis): its push's moment r x F about x/z is accounted for; a known 3 N m about y with
        the contacts carrying 3 closes; with the contacts carrying 1.31 it does not -> unreliable, no fault."""
        h, m = 1 / 720, 0.008
        r = (0.0, -0.03, -0.002)
        Fj = (0.0, -14.1, 0.0)
        Mj = D._cross(r, Fj)
        for c_tau, unrel in ((-3.0, False), (-1.31, True)):
            rec = D.Recorder(["key"], h, g=(0.0, 0.0, 0.0))
            rec.phase("turn", stated={"key": {"torque": [0, 3.0, 0]}})
            rec.add({"key": state(m, (0, 0, 0))}, {})
            for _ in range(40):
                # contacts: the joint's push and moment balanced (+14.1 y, -Mj) plus the couple about y
                cs = {"key": {"f": (0.0, 14.1, 0.0), "t0": D._add(D._mul(Mj, -1.0), (0.0, c_tau, 0.0)), "n": 4,
                              "fh": (0.0, 0.0, 0.0), "t0h": (0.0, 0.0, 0.0), "nh": 0, "miss": 0, "pts": 8, "anc": 4,
                              "anchorless": 0}, "_miss": 0}
                rec.add({"key": state(m, (0, 0, 0))}, cs, applied={"key": ((0, 0, 0), (0, 3.0, 0))},
                        known={"key": ((True, False, True), ALL[1], r)})
            s = rec.summary()[-1]["bodies"]["key"]
            self.assertEqual(bool(s.get("delivered_unreliable")), unrel, c_tau)
            self.assertAlmostEqual(s["self_check"]["balance"]["torque_x"]["residual"], 0.0, places=4)
            if unrel:
                self.assertIsNone(s["delivered_ratio"])
                self.assertFalse(s["delivered_fault"])
            else:
                self.assertEqual(s["delivered_ratio"], {"torque_y": 1.0})

    def test_d6_joint_load_capability(self):
        """IsaacDelivered._known on a key held by a D6 hand (stub attributes): free rotations, push drive along the
        keyway (world y) through an anchor off the COM: torque_y and force x/z are free of joint loads; force_y (the
        push) and torque x/z (its line of action off the COM) are not. A disabled joint carries nothing; a revolute
        may carry everything."""
        A = lambda v: types.SimpleNamespace(Get=lambda: v)   # noqa: E731
        dl = object.__new__(D.IsaacDelivered)
        dl.h = 1 / 720
        Ry = ((0.0, 1.0, 0.0), (1.0, 0.0, 0.0), (0.0, 0.0, -1.0))   # joint X -> world y
        attrs = {"drive:transX:physics:stiffness": A(666.0), "drive:transX:physics:damping": A(5.0),
                 "drive:rotX:physics:stiffness": A(0.0), "drive:rotX:physics:damping": A(1.7e-4),
                 "drive:rotY:physics:stiffness": A(0.0), "drive:rotY:physics:damping": A(0.0)}
        dl.mj = {"key": [{"path": "/hand", "d6": True, "pos": (0.0, 0.0, 0.0), "R": Ry, "attrs": attrs}]}
        s = D.BodyState(0.008, (0.001, 0.03, 0.002), I3, (0, 0, 0), (0, 0, 0))
        fm, tm, r, nt = dl._known("key", s, I3, (0.0, 0.0, 0.0))
        self.assertEqual(nt, ())
        self.assertEqual(fm, (True, False, True))
        self.assertEqual(tm, (True, True, True))       # one anchor: its push's moment r x F is accounted for
        self.assertEqual([round(x, 6) for x in r], [-0.001, -0.03, -0.002])
        two = dict(attrs)
        dl.mj["key"].append({"path": "/hand2", "d6": True, "pos": (0.0, 0.01, 0.0), "R": Ry, "attrs": two})
        fm2, tm2 = dl._known("key", s, I3, (0.0, 0.0, 0.0))   # two anchors: the push masks what its line reaches
        self.assertEqual(tm2, (False, True, False))
        dl.mj["key"].pop()
        attrs["drive:rotX:physics:stiffness"] = A(86.0)
        self.assertEqual(dl._known("key", s, I3, (0, 0, 0))[1], (True, False, True))   # a stiff twist: torque_y masked
        attrs["drive:rotX:physics:stiffness"] = A(0.0)
        # the same 0.01 N m s/rad twist damping on the padlock's 8 g key (I ~ 1e-7 kg m^2): c h / I ~ 139, solver-stiff
        light = D.BodyState(0.008, (0.001, 0.03, 0.002), diag(1e-7, 1e-7, 1e-7), (0, 0, 0), (0, 0, 0))
        k = dl._known("key", light, I3, (0, 0, 0))
        self.assertEqual(k[1], (True, False, True))
        self.assertIn("rotX: damping-only drive is solver-stiff", k[3][0])
        attrs["physics:jointEnabled"] = A(False)
        self.assertEqual(dl._known("key", s, I3, (0, 0, 0)), ALL)
        dl.mj["key"] = [{"path": "/rev", "d6": False, "pos": (0, 0, 0), "R": I3, "attrs": {}}]
        self.assertEqual(dl._known("key", s, I3, (0, 0, 0)), ((False,) * 3, (False,) * 3))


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
