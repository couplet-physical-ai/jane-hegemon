"""floor/vlm.py (D61): the look skill's box hook. Without `floor.vlm` it is floor.vla's supervisor exactly; with it, an
unsure library answer of a configured kind is asked of the look skill, and a confident answer settles it (the library's
answer shape, confident; its time added to l1_ms); an unsure look answer, a question not enabled or not inline, a
confident library answer, L2 off with l2_off "off": the library's answer unchanged; abstains (no frames, load error,
ask error) fail open; background questions are cached and read by libraries; the label is Veil-linted. Fakes only."""
from __future__ import annotations

import json
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from floor.tests import fakes  # first: installs the crystal stub when physical-ai-lab is not importable
from floor.tests.fakes import FakeGateway, FakeJev, FakeLib, failed_attempt
from floor import escalation as E
from floor import vla as V
from floor import vlm as M
from veil.core import lint_obj

FRAMES = {"top": "T", "wrist_l": "L", "wrist_r": "R"}


class FakeLook:
    """floor.vlmnet.Look stand-in: answers each question with a fixed choice and p."""

    def __init__(self, answers=None, fail=False, label="FLASK 3"):
        self.answers = answers or {}
        self.fail, self.label_text = fail, label
        self.calls: list = []

    def ask_many(self, qs, frames, cams=None):
        self.calls.append({"qs": [q for q, _ in qs], "ctx": [c for _, c in qs], "cams": list(cams or []),
                           "frames": sorted(frames)})
        if self.fail:
            raise RuntimeError("cuda: out of memory")
        out = []
        for q, _ in qs:
            ch, p, probs = self.answers.get(q, (None, 0.0, {}))
            out.append({"choice": ch, "p": p, "probs": probs, "ms": 7.5})
        return out

    def label(self, frames):
        return self.label_text


MON = ("CONTINUE", 0.95, {"CONTINUE": 0.95, "PAUSE": 0.03, "ABORT_STAGE": 0.02})
HAND = ("no", 0.9, {"yes": 0.1, "no": 0.9})
NEXT = ("REGRASP", 0.92, {"RETRY_STAGE": 0.03, "REGRASP": 0.92, "REPLAN_TO_OBSERVED": 0.03, "WAIT_CLEAR": 0.01, "GIVE_UP": 0.01})
GO = ("GO_ON", 0.97, {"GO_ON": 0.97, "STOP": 0.03})
WHERE = ("target", 0.88, {"gripper": 0.02, "source": 0.05, "target": 0.88, "bench": 0.04, "unseen": 0.01})


class UnsureLib(FakeLib):
    """Every answer unsure (what L2 on would hand to Jev)."""

    def __init__(self, **kw):
        super().__init__(confident=False, run=False, **kw)

    def monitor(self, frames, sensors, stage):
        return {"probs": {"CONTINUE": 0.6, "PAUSE": 0.3, "ABORT_STAGE": 0.1}, "hand": 0.3, "confident": False}

    def hold(self, frames, sensors, stage):
        return {"hand": 0.5, "confident": False}

    def accept(self, wid, reason, sensors, frames, stage):
        return {"go_on": False, "p": 0.5, "confident": False, "rule": "r9"}


def look_spec(enabled=("monitor", "hand", "next", "go_on", "where", "placed"), **settle):
    return {"base": "/b", "base_sha256": "1" * 64, "adapter": "/a", "adapter_sha256": "2" * 64,
            "config": {"settle": {"kinds": ["monitor", "hand", "decide", "accept"], "min_p": 0.85,
                                  "l2_off": "replace_unsure", **settle},
                       "model": {"cams": ["top", "wrist_l", "wrist_r"]}},
            "serve": {"inline": ["monitor", "hand", "next", "go_on"], "background": ["where", "placed"],
                      "background_every": 2},
            "enabled": list(enabled)}


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        M._LOOKS.clear()
        M._LOAD_ERR.clear()

    def tearDown(self):
        M._LOOKS.clear()
        M._LOAD_ERR.clear()
        self._tmp.cleanup()

    def build(self, *, floor=None, l2="off", lib=None, make=M.make_hook, look=None):
        sp = fakes.spec(self.dir / "ep", l2=l2)
        sp["floor"].update(floor or {})
        h = make(sp)
        if lib is not None:
            h.lib = lib
        if look is not None:
            M._LOOKS[("/b", "/a")] = look
        ctx = types.SimpleNamespace(t0=None, video=None, status="", hooks=[h])
        bench = fakes.Bench()
        stask = fakes.Routine()
        h.on_start(ctx, bench, stask)
        ex = fakes.Ex(h, ctx)
        bench.ex = ex
        if h.jev is not None:
            h.install_jev(FakeJev())
        if h.rt is not None:
            h.rt.gw = FakeGateway()
        h.before_policy(ctx, ex, stask)
        ctx.t0 = ex.t
        h.active = True
        h.l1_ms = []
        return h, ctx, ex

    def give_up(self, h, ex, reason="nothing between the fingers after the lift"):
        att = failed_attempt(h, reason=reason)
        return h._decide(ex, {"success": False, "reason": reason}, att)


class NoKey(Base):
    def test_without_the_spec_key_it_is_the_vla_hook(self):
        out = {}
        for make in (V.make_hook, M.make_hook):
            h, ctx, ex = self.build(make=make, lib=FakeLib(action="RETRY_STAGE", run=False))
            act = self.give_up(h, ex)
            r = h._timed(h.lib.monitor, FRAMES, {}, "carry")
            res = h.after_policy(ctx, ex, None)
            self.assertNotIn("vlm", res)
            self.assertIsNone(getattr(h, "look", lambda q: None)("where"))
            out[make] = json.dumps((act, r, {k: v for k, v in res.items() if "ms" not in k}), sort_keys=True, default=str)
        self.assertEqual(out[V.make_hook], out[M.make_hook])

    def test_imports_without_numpy_or_torch(self):
        import sys
        self.assertNotIn("floor.vlmnet", sys.modules)


class Settle(Base):
    def test_decide_unsure_settled_by_a_confident_look(self):
        look = FakeLook({"next": NEXT})
        h, ctx, ex = self.build(floor={"vlm": look_spec()}, lib=UnsureLib(action="RETRY_STAGE"), look=look)
        act = self.give_up(h, ex)
        self.assertEqual((act["action"], act["src"], act["reflex"]), ("REGRASP", "l1", "look"))
        self.assertEqual(look.calls[0]["qs"], ["next"])
        self.assertEqual(look.calls[0]["ctx"][0]["failure"], "nothing between the fingers after the lift")
        self.assertEqual(look.calls[0]["cams"], ["top", "wrist_l", "wrist_r"])
        res = h.after_policy(ctx, ex, None)["vlm"]
        self.assertEqual((res["asked"], res["settled"], res["by_kind"]["decide"]), (1, 1, [1, 1]))
        self.assertEqual(res["look_ms_p95"], res["look_ms_p50"])

    def test_l2_on_unsure_look_leaves_it_to_jev(self):
        look = FakeLook({"next": ("REGRASP", 0.6, {"REGRASP": 0.6, "RETRY_STAGE": 0.4})})
        h, ctx, ex = self.build(floor={"vlm": look_spec()}, l2="on", lib=UnsureLib(), look=look)
        act = self.give_up(h, ex)
        self.assertEqual(act["src"], "l2")                     # Jev was asked, as without the skill
        self.assertEqual(h.after_policy(ctx, ex, None)["vlm"]["unsure"], 1)

    def test_l2_on_confident_look_saves_the_jev_call(self):
        look = FakeLook({"next": NEXT})
        h, ctx, ex = self.build(floor={"vlm": look_spec()}, l2="on", lib=UnsureLib(), look=look)
        act = self.give_up(h, ex)
        self.assertEqual((act["action"], act["src"]), ("REGRASP", "l1"))
        self.assertEqual(h.q.get("decide:l2", 0), 0)

    def test_confident_library_never_asks(self):
        look = FakeLook({"next": NEXT})
        h, ctx, ex = self.build(floor={"vlm": look_spec()}, lib=FakeLib(action="RETRY_STAGE", run=False), look=look)
        act = self.give_up(h, ex)
        self.assertEqual((act["action"], look.calls), ("RETRY_STAGE", []))

    def test_not_enabled_not_inline_or_kind_off_leave_it(self):
        for spec in (look_spec(enabled=("monitor",)), {**look_spec(), "serve": {"inline": ["monitor"], "background": []}},
                     look_spec(kinds=["monitor"])):
            look = FakeLook({"next": NEXT})
            h, ctx, ex = self.build(floor={"vlm": spec}, lib=UnsureLib(action="RETRY_STAGE"), look=look)
            act = self.give_up(h, ex)
            self.assertEqual((act["action"], look.calls), ("RETRY_STAGE", []))

    def test_l2_off_with_l2_off_off_does_nothing(self):
        look = FakeLook({"next": NEXT})
        h, ctx, ex = self.build(floor={"vlm": look_spec(l2_off="off")}, lib=UnsureLib(action="RETRY_STAGE"), look=look)
        self.assertEqual(self.give_up(h, ex)["action"], "RETRY_STAGE")
        self.assertEqual(look.calls, [])

    def test_monitor_hold_accept_shapes_and_time(self):
        look = FakeLook({"monitor": MON, "hand": HAND, "go_on": GO})
        h, ctx, ex = self.build(floor={"vlm": look_spec()}, lib=UnsureLib(), look=look)
        h.l1_ms = [3.0]
        orig = h.__class__.__mro__[1]._timed

        def timed(self_, fn, *a, **k):   # the stub's _timed does not time: append like crystal does
            r = orig(self_, fn, *a, **k)
            self_.l1_ms.append(3.0)
            return r
        with mock.patch.object(h.__class__.__mro__[1], "_timed", timed):
            m = h._timed(h.lib.monitor, FRAMES, {}, "carry")
            hold = h._timed(h.lib.hold, FRAMES, {}, "wait")
            acc = h._timed(h.lib.accept, "door_topup", "open the door: top up", {}, FRAMES, "door")
        self.assertEqual(m, {"probs": MON[2], "hand": 0.3, "confident": True, "rule": "look"})   # the library's hand
        self.assertEqual(look.calls[0]["qs"], ["monitor"])                 # one question per inline ask (latency)
        self.assertEqual(hold, {"hand": 0.1, "confident": True, "rule": "look"})
        self.assertEqual(acc, {"go_on": True, "p": 0.97, "confident": True, "rule": "look"})
        self.assertEqual(look.calls[2]["ctx"][0]["check"], "open the door: top up")
        self.assertEqual(h.l1_ms[-3:], [10.5, 10.5, 10.5])     # the library's 3 ms + the look's 7.5 ms (the gate)
        self.assertTrue(E.l1_unsure("monitor", h.lib.monitor(FRAMES, {}, "")))
        self.assertFalse(E.l1_unsure("monitor", m))


class Abstain(Base):
    def test_no_frames_load_error_ask_error_fail_open(self):
        h, ctx, ex = self.build(floor={"vlm": look_spec()}, lib=UnsureLib(), look=FakeLook({"monitor": MON}))
        r = h._timed(h.lib.monitor, {}, {}, "carry")                       # MuJoCo: no images
        self.assertFalse(r["confident"])
        M._LOOKS.clear()
        with mock.patch.object(M, "load_look", side_effect=OSError("no base")):
            h2, ctx2, ex2 = self.build(floor={"vlm": look_spec()}, lib=UnsureLib(action="RETRY_STAGE"))
            self.assertEqual(self.give_up(h2, ex2)["action"], "RETRY_STAGE")
            self.assertIn("no base", h2.after_policy(ctx2, ex2, None)["vlm"]["load_error"])
        h3, ctx3, ex3 = self.build(floor={"vlm": look_spec()}, lib=UnsureLib(action="RETRY_STAGE"), look=FakeLook(fail=True))
        self.assertEqual(self.give_up(h3, ex3)["action"], "RETRY_STAGE")
        self.assertEqual(h3.after_policy(ctx3, ex3, None)["vlm"]["errors"], 1)
        self.assertGreaterEqual(h.after_policy(ctx, ex, None)["vlm"]["abstain"], 1)


class Background(Base):
    def test_background_cache_and_library_reads(self):
        look = FakeLook({"monitor": MON, "hand": HAND, "where": WHERE, "placed": ("yes", 0.9, {"yes": 0.9, "no": 0.1})})
        lib = FakeLib(action="RETRY_STAGE", run=False)
        lib.monitor = lambda frames, sensors, stage: {"probs": {"CONTINUE": 1.0, "PAUSE": 0.0, "ABORT_STAGE": 0.0},
                                                      "hand": 0.0, "confident": True}
        h, ctx, ex = self.build(floor={"vlm": look_spec()}, lib=lib, look=look)
        self.assertIsNone(h.look("where"))
        h._timed(h.lib.monitor, FRAMES, {}, "carry")
        self.assertEqual(look.calls, [])                                   # every 2nd monitor call
        h._timed(h.lib.monitor, FRAMES, {}, "carry")
        self.assertEqual(look.calls[0]["qs"], ["where", "placed"])
        w = h.look("where")
        self.assertEqual((w["choice"], w["p"]), ("target", 0.88))
        self.assertIn("age_s", w)
        self.assertIsNone(h.look("upright"))
        res = h.after_policy(ctx, ex, None)["vlm"]
        self.assertEqual((res["bg_asked"], res["lib_reads"], res["asked"]), (1, 3, 0))
        self.assertEqual(res["look_ms_p95"], None)                         # background time is not inline time

    def test_label_is_veil_linted(self):
        h, ctx, ex = self.build(floor={"vlm": look_spec()}, lib=UnsureLib(), look=FakeLook(label="FLASK 3"))
        h._frames_now = FRAMES
        self.assertEqual(h.look("label", fresh=True)["choice"], "FLASK 3")
        h2, ctx2, ex2 = self.build(floor={"vlm": look_spec()}, lib=UnsureLib(), look=FakeLook(label="sim twin seed 4"))
        h2._frames_now = FRAMES
        self.assertIsNone(h2.look("label", fresh=True))
        self.assertEqual(h2.after_policy(ctx2, ex2, None)["vlm"]["filtered"], 1)

    def test_veil_clean_records(self):
        look = FakeLook({"next": NEXT})
        h, ctx, ex = self.build(floor={"vlm": look_spec()}, lib=UnsureLib(action="RETRY_STAGE"), look=look)
        self.give_up(h, ex)
        self.assertEqual(lint_obj(h.calls), [])
        self.assertEqual(lint_obj(h.events), [])


if __name__ == "__main__":
    unittest.main()


class RemoteLook(FakeLook):
    """floor.lookserve.LookClient stand-in (remote = True: background asks carry prio 1)."""

    remote = True
    server_pid = 777

    def __init__(self, *a, raise_=None, **k):
        super().__init__(*a, **k)
        self.raise_ = raise_
        self.prios: list = []

    def ask_many(self, qs, frames, cams=None, prio=0):
        self.prios.append(prio)
        if self.raise_ is not None:
            raise self.raise_
        return super().ask_many(qs, frames, cams)


class Server(Base):
    """D76: the box's look server. The episode connects when the shift starts (loaded true/false in its record, before
    any decision); a failure for any reason other than its input is recorded as `unavailable` (stage/lanes.py makes
    that cell invalid); an input problem (no top camera) stays an ordinary abstain."""

    def spec(self, **kw):
        return {**look_spec(**kw), "server": {"base_sha256": "1" * 64}}

    def test_connects_at_shift_start_and_logs_it(self):
        look = RemoteLook({"next": NEXT, "where": WHERE})
        with mock.patch.object(M, "connect_look", return_value=look) as cl, \
                mock.patch.object(M, "load_look", side_effect=AssertionError("no per-process copy with a server")):
            h, ctx, ex = self.build(floor={"vlm": self.spec()}, lib=UnsureLib(action="RETRY_STAGE"))
            cl.assert_called_once_with({"base_sha256": "1" * 64}, "/a", "2" * 64, 256)
            act = self.give_up(h, ex)
        self.assertEqual(act["action"], "REGRASP")
        res = h.after_policy(ctx, ex, None)["vlm"]
        self.assertEqual((res["loaded"], res["via"], res["server_pid"], res["unavailable"], res["load_error"]),
                         (True, "server", 777, None, None))
        self.assertEqual(look.prios, [0])                                  # inline: first in the server's queue

    def test_no_server_is_a_load_error_before_any_decision(self):
        with mock.patch.object(M, "connect_look", side_effect=RuntimeError("no look server at /x: refused")):
            h, ctx, ex = self.build(floor={"vlm": self.spec()}, lib=UnsureLib(action="RETRY_STAGE"))
            res = h.after_policy(ctx, ex, None)["vlm"]
        self.assertEqual(res["loaded"], False)
        self.assertIn("no look server", res["load_error"])
        self.assertEqual(self.give_up(h, ex)["action"], "RETRY_STAGE")    # the robot goes on with the library

    def test_failed_call_is_unavailable_input_problem_is_not(self):
        look = RemoteLook({}, raise_=RuntimeError("look: ConnectionError: closed"))
        h, ctx, ex = self.build(floor={"vlm": self.spec()}, lib=UnsureLib(action="RETRY_STAGE"), look=look)
        self.assertEqual(self.give_up(h, ex)["action"], "RETRY_STAGE")
        res = h.after_policy(ctx, ex, None)["vlm"]
        self.assertIn("ConnectionError", res["unavailable"])
        self.assertEqual(res["errors"], 1)
        M._LOOKS.clear()
        look2 = RemoteLook({}, raise_=ValueError("look: the top camera is required"))
        h2, ctx2, ex2 = self.build(floor={"vlm": self.spec()}, lib=UnsureLib(action="RETRY_STAGE"), look=look2)
        self.give_up(h2, ex2)
        res2 = h2.after_policy(ctx2, ex2, None)["vlm"]
        self.assertEqual((res2["errors"], res2["unavailable"]), (1, None))

    def test_background_asks_go_after_inline(self):
        look = RemoteLook({"where": WHERE, "placed": ("yes", 0.9, {"yes": 0.9, "no": 0.1})})
        lib = FakeLib(action="RETRY_STAGE", run=False)
        lib.monitor = lambda frames, sensors, stage: {"probs": {"CONTINUE": 1.0, "PAUSE": 0.0, "ABORT_STAGE": 0.0},
                                                      "hand": 0.0, "confident": True}
        h, ctx, ex = self.build(floor={"vlm": self.spec()}, lib=lib, look=look)
        h._timed(h.lib.monitor, FRAMES, {}, "carry")
        h._timed(h.lib.monitor, FRAMES, {}, "carry")
        self.assertEqual(look.prios, [1])

    def test_in_process_without_a_server_loads_lazily_as_before(self):
        with mock.patch.object(M, "connect_look", side_effect=AssertionError("no server in the spec")):
            h, ctx, ex = self.build(floor={"vlm": look_spec()}, lib=UnsureLib(), look=FakeLook({"next": NEXT}))
            res = h.after_policy(ctx, ex, None)["vlm"]
        self.assertEqual((res["loaded"], res["via"]), (None, "process"))  # nothing asked yet: never loaded
