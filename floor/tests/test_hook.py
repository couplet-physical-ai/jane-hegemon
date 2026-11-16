"""floor.hook.FloorSupervisor: escalation triggers, budget, Veil fail-closed, fail-open, L2 off, latency-faithful waits,
fault injection through the hook, sensing faults on what L1 / L2 see, the hook_results["floor"] reporter.

Runs against the real CrystalSupervisor when physical-ai-lab is importable, else against the stub in fakes.py.

    python -m unittest discover -s floor/tests -t . -v
"""
from __future__ import annotations

import tempfile
import types
import unittest

from floor.tests import fakes
from floor.tests.fakes import HARD, REG, SCENARIO, SEED, FakeGateway, FakeJev, build, failed_attempt
from floor import hook as H
from veil.core import shift_slot, lint
import re

GIVE_UP = ("GIVE_UP", {"GIVE_UP": 0.9, "RETRY_STAGE": 0.1})
LOW = ("RETRY_STAGE", {"RETRY_STAGE": 0.45, "REGRASP": 0.40, "GIVE_UP": 0.15})
SURE = ("RETRY_STAGE", {"RETRY_STAGE": 0.85, "REGRASP": 0.1})
ACCEPT_ID, ACCEPT_REASON = "T1.recentre_iterate", "T1.recentre_iterate: ball 5.1 mm off the aim after one side-step"


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = self._tmp.name

    def tearDown(self):
        self._tmp.cleanup()

    def decide(self, **kw):
        h, ctx, ex, bench = build(self.tmp, **kw)
        att = failed_attempt(h)
        t0 = ex.t
        act = h._decide(ex, {"success": False, "reason": att["reason"]}, att)
        return h, ctx, ex, act, t0

    def finish(self, h, ctx, ex):
        out = h.after_policy(ctx, ex, None)
        return out, h.reporter.after_policy(ctx, ex, None)


class TestL2Off(Base):
    def test_nothing_calls_jev_or_jane(self):
        h, ctx, ex, act, _ = self.decide(l2="off", faults=HARD)
        self.assertIsNone(h.jev)
        self.assertIsNone(h.aj)
        self.assertIsNone(h.rt)
        self.assertEqual((act["action"], act["src"]), ("GIVE_UP", "l1"))
        self.assertFalse(h._accept(ACCEPT_ID, ACCEPT_REASON))
        out, fl = self.finish(h, ctx, ex)
        self.assertEqual((out["llm_calls"], out["llm_calls_jane"]), (0, 0))
        self.assertEqual(fl["jev_injected"], {"latency": 0, "outage": 0, "r429": 0})
        self.assertEqual((fl["realtime_on"], fl["realtime_calls"], fl["l2"]), (False, 0, "off"))

    def test_sensing_faults_still_apply(self):
        h, ctx, ex, bench = build(self.tmp, l2="off", faults=HARD)
        s = h._sensors()
        raw = fakes.StubCrystal._sensors(h)
        self.assertNotEqual(s["left_gripper_opening_mm"], raw["left_gripper_opening_mm"])
        self.assertEqual(s["left_gripper_closed_on_object"], raw["left_gripper_closed_on_object"])


class TestDecide(Base):
    def test_confident_jev_is_final(self):
        h, ctx, ex, act, _ = self.decide(jev=FakeJev(decide=SURE))
        self.assertEqual((act["action"], act["src"]), ("RETRY_STAGE", "l2"))
        self.assertEqual(h.rt.gw.requests, [])

    def test_give_up_escalates_and_robot_waits(self):
        gw = FakeGateway(lat_ms=6400.0)
        h, ctx, ex, act, t0 = self.decide(jev=FakeJev(decide=GIVE_UP), gateway=gw)
        self.assertEqual((act["action"], act["src"]), ("REGRASP", "l2j"))
        self.assertEqual(act["jev"]["action"], "GIVE_UP")
        self.assertGreaterEqual(ex.t - t0, 6.4 + 0.09)  # Jev's drawn latency (>= 96 ms) + Jane's wall latency
        rec = h.calls[-1]
        self.assertEqual((rec["src"], rec["kind"], rec["choice"], rec["trigger"]), ("l2j", "decide", "REGRASP", "give_up"))
        self.assertTrue(rec["log"])  # frames logged for the night: what Jane saw
        self.assertEqual(h.q["decide:l2j"], 1)
        out, fl = self.finish(h, ctx, ex)
        self.assertEqual(out["llm_calls_jane"], 1)
        self.assertEqual(out["llm_calls"], out["llm_calls_jev"] + 1)
        self.assertEqual((fl["realtime_calls"], fl["realtime_ok"], fl["realtime_ms_p50"], fl["realtime_usd"]),
                         (1, 1, 6400.0, 0.042))
        self.assertEqual(out["floor"], fl)

    def test_the_request_is_veiled(self):
        h, ctx, ex, act, _ = self.decide(jev=FakeJev(decide=GIVE_UP),
                                         caption="heating: thermal model x60.0 (1 s = 1.0 min)")
        req = h.rt.gw.requests[0]
        t = req["text"]
        self.assertEqual(lint(t), [])
        self.assertEqual(lint(req["system"]), [])
        for leak in (str(SEED), SCENARIO, "stall_long", "dev-on", "lane3", "cell-0007", "withheld",
                     "T1.retry_after_pick_fail", "thermal model", "sim_t", '"split"', '"phase"'):
            self.assertNotIn(leak, t)
        self.assertRegex(t, r'"work_order": "WO-\d{4}"')
        wo = re.search(r'"work_order": "(WO-\d{4})"', t).group(1)
        self.assertIn(shift_slot(wo)[1] + ":0", t)  # shift clock: the order's slot + a few seconds of policy time
        self.assertIn("nothing between the fingers after the lift", t)
        if fakes.HAVE_NUMPY and fakes.HAVE_PIL:
            self.assertEqual([c for c, _ in req["images"]], ["top", "wrist_l", "wrist_r"])
            self.assertTrue(req["images"][0][1].startswith("data:image/jpeg;base64,"))

    def test_low_p_escalates(self):
        h, ctx, ex, act, _ = self.decide(jev=FakeJev(decide=LOW))
        self.assertEqual(act["src"], "l2j")
        self.assertEqual(h.calls[-1]["trigger"], "low")
        self.assertIn('"p": 0.45', h.rt.gw.requests[0]["text"])

    def test_jev_error_escalates(self):
        h, ctx, ex, act, _ = self.decide(jev=FakeJev(error="http_503: unavailable"))
        self.assertEqual((act["action"], act["src"]), ("REGRASP", "l2j"))
        self.assertIn("Jev did not answer", h.rt.gw.requests[0]["text"])
        self.assertNotIn("503", h.rt.gw.requests[0]["text"])

    def test_outage_escalates_without_calling_jev(self):
        h, ctx, ex, bench = build(self.tmp, jev=FakeJev(decide=SURE), faults=HARD)
        t_in = 0.0
        while h.faults.outage(t_in) is None:
            t_in += 0.05
        ex.t = ctx.t0 + t_in
        att = failed_attempt(h)
        t0 = ex.t
        act = h._decide(ex, {"success": False}, att)
        self.assertEqual(h.jev.inner.n["decide"], 0)
        self.assertEqual(act["src"], "l2j")
        self.assertEqual(h.calls[-1]["trigger"], "error")
        self.assertGreaterEqual(ex.t - t0, 4.0 + 6.4 - 0.1)  # the client's timeout, then Jane
        self.assertIn("Jev did not answer in time", h.rt.gw.requests[0]["text"])
        out, fl = self.finish(h, ctx, ex)
        self.assertGreaterEqual(fl["jev_injected"]["outage"], 1)  # the decide (+ any monitor submitted meanwhile)
        self.assertTrue(any(a <= t_in < b for a, b in fl["faults_applied"]["outage_windows"]))

    def test_jane_failure_fails_open_to_jev(self):
        h, ctx, ex, act, t0 = self.decide(jev=FakeJev(decide=GIVE_UP), gateway=FakeGateway(error="TimeoutError: x",
                                                                                         lat_ms=45000.0))
        self.assertEqual((act["action"], act["src"]), ("GIVE_UP", "l2"))
        self.assertGreaterEqual(ex.t - t0, 45.0)  # the robot waited for the call that timed out
        self.assertEqual(h.calls[-1]["error"], "TimeoutError: x")
        out, fl = self.finish(h, ctx, ex)
        self.assertEqual((fl["realtime_calls"], fl["realtime_ok"]), (1, 0))

    def test_unparseable_reply_fails_open(self):
        h, ctx, ex, act, _ = self.decide(jev=FakeJev(decide=GIVE_UP), gateway=FakeGateway(reply="Let me think."))
        self.assertEqual(act["action"], "GIVE_UP")
        self.assertIn("unparsed", h.calls[-1]["error"])

    def test_budget(self):
        h, ctx, ex, bench = build(self.tmp, jev=FakeJev(decide=GIVE_UP), settings={**fakes.SETTINGS,
                                                                                    "max_calls_per_shift": 1})
        acts = []
        for _ in range(3):
            att = failed_attempt(h)
            acts.append(h._decide(ex, {"success": False}, att)["src"])
        self.assertEqual(acts, ["l2j", "l2", "l2"])
        self.assertEqual(len(h.rt.gw.requests), 1)
        out, fl = self.finish(h, ctx, ex)
        self.assertEqual((fl["realtime_calls"], fl["realtime_skipped"]["budget"]), (1, 2))

    def test_veil_violation_fails_closed(self):
        h, ctx, ex, act, t0 = self.decide(jev=FakeJev(decide=GIVE_UP), caption="sim: carry ball to the boat")
        self.assertEqual(h.rt.gw.requests, [])
        self.assertEqual((act["action"], act["src"]), ("GIVE_UP", "l2"))
        rec = h.calls[-1]
        self.assertEqual((rec["src"], rec["skipped"], rec["sent"]), ("l2j", "filtered", False))
        self.assertNotIn("words", rec)  # the words stay out of the call log
        self.assertNotIn("prompt", rec)
        out, fl = self.finish(h, ctx, ex)
        self.assertEqual((fl["veil_violations"], fl["veil_violation_words"], fl["realtime_calls"]), (1, ["sim"], 0))
        self.assertEqual(out["llm_calls_jane"], 0)

    def test_realtime_off(self):
        h, ctx, ex, act, _ = self.decide(jev=FakeJev(decide=GIVE_UP), rt_on=False)
        self.assertIsNone(h.rt)
        self.assertEqual((act["action"], act["src"]), ("GIVE_UP", "l2"))


class TestAccept(Base):
    def test_band_escalates(self):
        h, ctx, ex, bench = build(self.tmp, jev=FakeJev(accept_p=0.48),
                                  gateway=FakeGateway(reply='{"action": "GO_ON", "why": "pads around the ball"}'))
        self.assertTrue(h._accept(ACCEPT_ID, ACCEPT_REASON))  # Jev said STOP (0.48), Jane says GO_ON
        rec = h.calls[-1]
        self.assertEqual((rec["src"], rec["kind"], rec["go_on"], rec["trigger"]), ("l2j", "accept", True, "band"))
        self.assertIn('"p_go_on": 0.48', h.rt.gw.requests[0]["text"])
        self.assertEqual(h.stats["accepted"], 1)

    def test_jane_stop_overrides(self):
        h, ctx, ex, bench = build(self.tmp, jev=FakeJev(accept_p=0.6),
                                  gateway=FakeGateway(reply='{"action": "STOP", "why": "a pad sits on the ball"}'))
        self.assertFalse(h._accept(ACCEPT_ID, ACCEPT_REASON))
        self.assertEqual(h.stats["accepted"], 0)

    def test_outside_band_is_final(self):
        for p in (0.2, 0.8):
            h, ctx, ex, bench = build(self.tmp, jev=FakeJev(accept_p=p))
            self.assertEqual(h._accept(ACCEPT_ID, ACCEPT_REASON), p >= 0.5)
            self.assertEqual(h.rt.gw.requests, [])


class TestPlumbing(Base):
    def test_reporter_registered_once(self):
        h, ctx, ex, bench = build(self.tmp)
        self.assertEqual([x for x in ctx.hooks if getattr(x, "name", "") == "floor"], [h.reporter])
        h.on_start(ctx, bench, fakes.Routine())
        self.assertEqual(sum(1 for x in ctx.hooks if x is h.reporter), 1)

    def test_reserved_seed_refused(self):
        old = H.RESERVED_SEEDS
        H.RESERVED_SEEDS = ((5, 9),)  # a stand-in block: tests never touch the real reserved seeds
        try:
            with self.assertRaises(ValueError):
                H.make_hook(fakes.spec(self.tmp, seed=7))
            H.make_hook(fakes.spec(self.tmp, seed=10))
        finally:
            H.RESERVED_SEEDS = old

    def test_paired_arms_same_jev_latency(self):
        """Arm A: L2 on + realtime, Jev's monitor runs for 5 s first; arm B: realtime off, no monitor history.
        A decide at the same policy time waits the same drawn Jev latency in both."""
        lat = {}
        for arm, rt_on, frames in (("A", True, True), ("B", False, False)):
            h, ctx, ex, bench = build(self.tmp, jev=FakeJev(decide=SURE), rt_on=rt_on, faults=REG)
            if frames:
                ex.settle(5.0)
            ex.t = ctx.t0 + 5.0
            n0 = len(h.calls)
            h._decide(ex, {"success": False}, failed_attempt(h))
            lat[arm] = [c["latency_ms"] for c in h.calls[n0:] if c["kind"] == "decide"][0]
        self.assertEqual(lat["A"], lat["B"])
        self.assertAlmostEqual(lat["A"], H.F.Faults(SCENARIO, SEED, REG).latency_ms("decide", 0), places=1)

    @unittest.skipUnless(fakes.HAVE_NUMPY and fakes.HAVE_PIL, "numpy + PIL")
    def test_frames_faulted_and_frozen(self):
        import numpy as np

        h, ctx, ex, bench = build(self.tmp, l2="off", faults=HARD)
        raw = {c: bench.cameras[c].read().rgb for c in ("top",)}
        fr = h._frames()
        self.assertEqual(fr["top"].shape, raw["top"].shape)
        self.assertFalse(np.array_equal(fr["top"], raw["top"]))
        t = 0.0
        while h.faults.freeze("top", t) is None:
            t += 1 / 30
        _, w0, w1 = h.faults.freeze("top", t)
        ex.t = ctx.t0 + w0 - 0.2
        while ex.t - ctx.t0 < w0 + 0.1:
            ex.frame()
        a = h._frames()
        for _ in range(6):
            ex.frame()
        b = h._frames()
        self.assertTrue(np.array_equal(a["top"], b["top"]), "a frozen camera repeats its frame")
        if h.faults.freeze("wrist_l", ex.t - ctx.t0) is None:
            self.assertFalse(np.array_equal(a["wrist_l"], b["wrist_l"]))
        self.assertGreater(h.faults.sense_stats["freeze"], 0)


@unittest.skipUnless(fakes.REAL, "physical-ai-lab not importable")
class TestRealEpisode(Base):
    """The real JevSupervisor loop (physical-ai-lab test fakes): a failed attempt, Jev gives up, Jane says REGRASP,
    back off, the second attempt succeeds."""

    def test_supervised_run_with_jane(self):
        from learning.vla.jev import test_supervisor as T

        h = H.make_hook(fakes.spec(self.tmp, faults=REG))
        ex_ref = [None]
        ctx = types.SimpleNamespace(t0=None, video=None, status="", hooks=[h])
        rt = T.Routine(ex_ref, fail_first=True)
        h.on_start(ctx, T.Bench(), rt)
        ex = T.Ex(h, ctx)
        ex_ref[0] = ex
        h.install_jev(FakeJev(decide=GIVE_UP))
        h.rt.gw = FakeGateway()
        h.before_policy(ctx, ex, rt)
        ctx.t0 = ex.t
        v = rt.run(ex)
        out = h.after_policy(ctx, ex, rt)
        self.assertTrue(v["success"])
        self.assertEqual(rt.n, 2)
        self.assertEqual(out["attempts"][0]["jev_next"]["action"], "REGRASP")
        self.assertEqual(out["attempts"][0]["jev_next"]["src"], "l2j")
        self.assertEqual((out["llm_calls_jane"], out["floor"]["realtime_calls"]), (1, 1))
        self.assertGreater(out["floor"]["jev_injected"]["latency"], 0)
        self.assertEqual(len(h.rt.gw.requests), 1)  # the monitor never escalates


if __name__ == "__main__":
    unittest.main()
