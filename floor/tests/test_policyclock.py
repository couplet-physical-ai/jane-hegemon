"""floor/policyclock.py (exam key episode_wall, L12 boundary): the live policy clock. A fake supervisor appends call
records the way learning/vla/jev/supervisor.py and learning/novel/crystal.py do (some complete, some completed right
after the append with `.update(src=...)`); every record must be on disk AT ONCE (or at the next frame for the latter),
the call list must stay the same list of the same objects, a heartbeat must come from its own thread, and the file
must split a cut in tasks/kit/wallbatch.py."""
from __future__ import annotations

import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from floor import policyclock as PC


class FakeEx:
    def __init__(self):
        self.t = 0.0


class FakeSup:
    """The call-list writers of the lab's supervisor, in their shapes."""
    name = "crystal"

    def __init__(self):
        self.calls: list[dict] = []
        self.ex = None

    def l1_decide(self, t):          # crystal.py: complete at the append
        self.calls.append({"kind": "decide", "src": "l1", "t_apply": t, "ok": True, "latency_ms": 2.5})

    def l2_decide(self, t, ms):      # supervisor.py _decide appends, crystal.py adds src right after
        self.calls.append({"kind": "decide", "t_obs": t - 0.03, "t_apply": t, "ok": True, "latency_ms": ms})
        self.calls[-1].update(src="l2", log=[])

    def monitor(self, t, src):       # supervisor.py _apply appends, crystal.py _apply adds src right after
        self.calls.append({"kind": "monitor", "t_obs": t, "t_apply": t, "ok": True, "latency_ms": 900.0})
        self.calls[-1].update(src=src)

    def jane(self, t, ms):           # floor/hook.py _jane_record: complete at the append, mutated after
        rec = {"kind": "decide", "src": "l2j", "t_apply": t, "ok": True, "latency_ms": ms}
        self.calls.append(rec)
        rec["choice"] = "RETRY_STAGE"


class Ctx:
    def __init__(self, hooks):
        self.hooks = hooks


def _lines(p: Path) -> list[dict]:
    return [json.loads(x) for x in p.read_text().splitlines()]


class Clock(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.out = Path(self.td.name) / "ep"
        self.clocks = []

    def tearDown(self):
        for c in self.clocks:
            c.close()
        self.td.cleanup()

    def _clock(self, **k) -> tuple[PC.PolicyClock, FakeSup, FakeEx]:
        c = PC.make_hook({"out": str(self.out), **k.pop("spec", {})}) if not k else PC.PolicyClock({"out": str(self.out)}, **k)
        self.clocks.append(c)
        sup, ex = FakeSup(), FakeEx()
        ctx = Ctx([sup, c])
        for h in list(ctx.hooks):
            if hasattr(h, "on_start"):
                h.on_start(ctx, None, None)
        c.before_policy(ctx, ex, None)
        return c, sup, ex

    def test_every_call_on_disk_at_once(self):
        c, sup, ex = self._clock(heartbeat_s=0)
        p = self.out / PC.CLOCK_FILE
        self.assertIsInstance(sup.calls, PC.ClockCalls)
        self.assertEqual(c.supervisors, 1)
        kinds = [x["kind"] for x in _lines(p)]
        self.assertEqual(kinds, ["start", "policy_start"])
        self.assertIsInstance(_lines(p)[0]["t_epoch"], float)
        sup.l1_decide(1.0)                      # complete: on disk before anything else happens
        last = _lines(p)[-1]
        self.assertEqual((last["kind"], last["src"], last["latency_ms"], last["t_sim"]), ("decide", "l1", 2.5, 1.0))
        sup.l2_decide(2.0, 1500.0)              # src added after the append: written at the next clock event
        self.assertEqual(len(_lines(p)), 3)
        c.on_frame(None, ex, 2.03)              # the next frame (same function returned, src known)
        last = _lines(p)[-1]
        self.assertEqual((last["kind"], last["src"], last["latency_ms"], last["t_sim"]), ("decide", "l2", 1500.0, 2.0))
        sup.monitor(3.0, "l1")
        sup.jane(4.0, 30000.0)                  # the next append writes the pending monitor first, then Jane at once
        got = [(x["kind"], x["src"]) for x in _lines(p)[-2:]]
        self.assertEqual(got, [("monitor", "l1"), ("decide", "l2j")])
        self.assertTrue(all(isinstance(x["t_wall"], float) for x in _lines(p)))
        out = c.after_policy(None, ex, None)
        self.assertEqual(_lines(p)[-1]["kind"], "policy_end")
        self.assertEqual((out["calls"], out["supervisors"], out["off"]), (4, 1, False))
        self.assertEqual(out["bytes"], p.stat().st_size)
        self.assertLess(out["call_line_us_p50"], 5000.0)     # negligible (measured in the report)

    def test_call_list_is_unchanged(self):
        c, sup, ex = self._clock(heartbeat_s=0)
        plain = FakeSup()
        for s in (sup, plain):
            s.l1_decide(1.0)
            s.l2_decide(2.0, 100.0)
            s.monitor(3.0, "l2")
            s.jane(4.0, 50.0)
        self.assertEqual(json.dumps(sup.calls), json.dumps(plain.calls))   # jev_calls.jsonl byte-identical
        self.assertEqual(sup.calls[-1]["choice"], "RETRY_STAGE")           # the same objects: later mutation kept
        self.assertEqual(len(sup.calls), 4)
        self.assertEqual(sup.calls[1:3], plain.calls[1:3])
        sup.calls.extend([{"kind": "hold", "src": "l1"}])
        self.assertEqual(c.n["call"], 5)          # a record with its src is written at its append
        self.assertEqual(_lines(self.out / PC.CLOCK_FILE)[-1]["kind"], "hold")

    def test_heartbeat_thread(self):
        c, sup, ex = self._clock(heartbeat_s=0.05)
        c.on_frame(None, ex, 7.5)
        time.sleep(0.3)
        hb = [x for x in _lines(self.out / PC.CLOCK_FILE) if x["kind"] == "heartbeat"]
        self.assertGreaterEqual(len(hb), 2)
        self.assertEqual(hb[-1]["t_sim"], 7.5)
        self.assertTrue(any(t.name == "policy-clock" and t.daemon for t in threading.enumerate()))
        c.close()
        n = len(_lines(self.out / PC.CLOCK_FILE))
        time.sleep(0.12)
        self.assertEqual(len(_lines(self.out / PC.CLOCK_FILE)), n)   # closed: nothing more

    def test_heartbeat_writes_a_pending_record_once_it_is_old(self):
        c, sup, ex = self._clock(heartbeat_s=0)
        sup.calls.append({"kind": "decide", "t_apply": 1.0, "latency_ms": 10.0})   # never given a src
        c.beat()
        self.assertEqual(_lines(self.out / PC.CLOCK_FILE)[-1]["kind"], "heartbeat")   # too young: still pending
        with mock.patch.object(PC, "PENDING_MAX_S", 0.0):
            c.beat()
        self.assertEqual([x["kind"] for x in _lines(self.out / PC.CLOCK_FILE)[-2:]], ["decide", "heartbeat"])

    def test_fail_open(self):
        bad = Path(self.td.name) / "file"
        bad.write_text("x")
        with self.assertLogs("jane.floor", "WARNING") as cm:
            c = PC.PolicyClock({"out": str(bad / "ep")}, heartbeat_s=0.05)
        self.assertIn("policy clock off", cm.output[0])
        self.clocks.append(c)
        sup = FakeSup()
        c.on_start(Ctx([sup, c]), None, None)
        sup.l1_decide(1.0)                       # the episode runs on
        self.assertEqual(len(sup.calls), 1)
        self.assertTrue(c.after_policy(None, FakeEx(), None)["off"])

    def test_the_file_splits_a_cut(self):
        """End to end with tasks/kit/wallbatch.py: a hooked episode cut during its policy (no jev_calls.jsonl) whose
        clock is fresh is complete; Jane's long calls make the overrun the policy's."""
        from tasks.kit import wallbatch as W
        c, sup, ex = self._clock(heartbeat_s=0)
        for i in range(3):
            sup.jane(10.0 + i, 3_000_000.0)      # 3 x 3000 s blocked on Jane
        sup.monitor(14.0, "l2")                  # async: not counted
        c.on_frame(None, ex, 20.0)
        c.beat()
        spec = {"task": "T965", "policy": "scripted", "hooks": ["floor.hook:make_hook", PC.__name__ + ":make_hook"]}
        (self.out / "spec.json").write_text(json.dumps(spec))
        (self.out / "episode.log").write_text("2026-11-28 12:00:00,000 x [t=19.0] linear {}\n")
        acc = W.accounting(self.out, spec, 9500.0, now=time.time())
        self.assertTrue(acc["complete"], acc["gaps"])
        self.assertEqual((acc["policy_s"], acc["sim_reached_s"]), (9000.0, 20.0))   # the clock's sim time is later
        self.assertIn("(used)", acc["sources"]["clock"])
        acc["wall_s"], acc["wall_cap_s"] = 9500.0, 9500
        self.assertEqual(W.classify(acc, None)[0], "policy")     # 500 s apparatus <= 85 + 20 x 30.37
        # the same file read 10 minutes later is stale: the end-of-policy log is missing -> unattributed
        acc = W.accounting(self.out, spec, 9500.0, now=time.time() + 600)
        self.assertFalse(acc["complete"])
        self.assertIn("stale", acc["gaps"][0])


class Cost(unittest.TestCase):
    def test_cost_per_call_is_negligible(self):
        with tempfile.TemporaryDirectory() as t:
            c = PC.PolicyClock({"out": t}, heartbeat_s=0)
            sup = FakeSup()
            c.on_start(Ctx([sup, c]), None, None)
            t0 = time.perf_counter()
            for i in range(2000):
                sup.l1_decide(float(i))
            per = (time.perf_counter() - t0) / 2000 * 1e6
            c.close()
            self.assertLess(per, 2000.0)          # us per call incl. the list append (measured ~10-30 us here)


if __name__ == "__main__":
    unittest.main()
