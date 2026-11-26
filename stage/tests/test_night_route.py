"""jh-tunnel-night (Nov 26) on stage/'s side (stage/round.py night): a night box with no route to the model
(night/remote.py NoModelRoute) is not a lost box: the night waits and tries again (never the devbox, never without a
model), at most NIGHT_ROUTE_TRIES, then the round fails with that reason (never "the model never answered"). A remote
night whose model never answered gets a third try (after a wait); the devbox path keeps its two. A lost box (BoxLost)
still reruns on the devbox (test_hard_cap). No fleet, no ssh, no network, no model."""
from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from night.remote import BoxLost, NoModelRoute
from stage import round as R
from veil.tests.fixtures import make_library

REPO = Path(__file__).resolve().parents[2]
L3 = json.loads((REPO / "pack" / "exams" / "lineage-3.json").read_text())
OK = {"output": 5, "messages": 1}
NONE = {"output": 0, "messages": 0, "errors": 2}


class NightRoute(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jh-nroute-"))
        self.run_dir = self.tmp / "runs" / "lineage-t"
        self.run_dir.mkdir(parents=True)
        self.cand = self.tmp / "cand"
        (self.cand / "skills" / "crystallizer").mkdir(parents=True)
        (self.cand / "skills" / "crystallizer" / "recipe.json").write_text("{}")
        self.lib_in = make_library(self.tmp / "base-r1")
        self.calls, self.sleeps, self.preflights = [], [], 0

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def night(self, script, remote="1"):
        """script: one item per run_night call, an exception to raise or a usage dict to return."""
        def fake_run_night(**kw):
            self.calls.append(kw.get("driver"))
            x = script[len(self.calls) - 1]
            if isinstance(x, BaseException):
                raise x
            return {"library_out": str(self.lib_in), "shipped": False, "usage": dict(x)}

        def preflight():
            self.preflights += 1

        with mock.patch.object(R, "EXAM", L3), mock.patch.object(R, "LIBS", self.tmp / "libs"), \
                mock.patch.object(R, "night_preflight", preflight), mock.patch("night.run.run_night", fake_run_night), \
                mock.patch.object(R.time, "sleep", self.sleeps.append), \
                mock.patch.dict(os.environ, {"JH_NIGHT_REMOTE": remote}):
            return R.night(self.run_dir, "g1-x", self.cand, self.lib_in, self.tmp / "day", False, 0)

    def events(self, name):
        p = self.run_dir / "events.jsonl"
        ev = [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []
        return [e for e in ev if e["event"] == name]

    def test_no_route_waits_and_tries_again_never_the_devbox(self):
        res = self.night([NoModelRoute("night box b1: no model through its tunnel"),
                          NoModelRoute("night box b2: no model through its tunnel"), OK])
        self.assertEqual(res["usage"], OK)
        self.assertEqual(self.calls, [None, None, None])          # never force_local
        self.assertEqual(self.sleeps, [R.NIGHT_ROUTE_WAIT_S] * 2)
        self.assertEqual(R.NIGHT_ROUTE_WAIT_S, 600)
        self.assertEqual([e["try"] for e in self.events("night-route-wait")], [1, 2])
        self.assertEqual(self.events("night-fallback"), [])
        self.assertFalse((self.run_dir / "devbox-night-slots.json").exists())
        self.assertFalse((self.run_dir / "change-ledger.jsonl").exists())

    def test_no_route_three_times_fails_with_that_reason(self):
        with self.assertRaises(RuntimeError) as cm:
            self.night([NoModelRoute("no model through its tunnel")] * 3)
        self.assertIn("no night box had a route to the model in 3 tries", str(cm.exception))
        self.assertNotIn("never answered", str(cm.exception))
        self.assertEqual(len(self.calls), 3)
        self.assertEqual(len(self.sleeps), 2)

    def test_a_lost_box_still_reruns_on_the_devbox(self):
        self.night([BoxLost("night box i-x lost: no answer for 300 s"), OK])
        self.assertEqual(self.calls, [None, {"force_local": True}])
        self.assertEqual([e["to"] for e in self.events("night-fallback")], ["devbox"])
        self.assertEqual(self.sleeps, [])

    def test_remote_night_with_no_model_output_gets_a_third_try(self):
        res = self.night([NONE, NONE, OK])
        self.assertEqual(res["usage"], OK)
        self.assertEqual([e["attempt"] for e in self.events("night-failed")], [1, 2])
        self.assertEqual(self.sleeps, [R.NIGHT_ROUTE_WAIT_S] * 2)
        self.assertEqual(self.preflights, 3)                     # the first + one before each retry

    def test_remote_night_never_answering_three_times_fails_the_round(self):
        with self.assertRaises(RuntimeError) as cm:
            self.night([NONE, NONE, NONE])
        self.assertIn("the model never answered 3 times", str(cm.exception))

    def test_devbox_nights_keep_two_tries_and_no_wait(self):
        with self.assertRaises(RuntimeError) as cm:
            self.night([NONE, NONE, OK], remote="0")
        self.assertIn("the model never answered twice", str(cm.exception))
        self.assertEqual(len(self.calls), 2)
        self.assertEqual(self.sleeps, [])

    def test_flag_off_no_route_is_raised_as_before(self):
        with self.assertRaises(NoModelRoute):
            self.night([NoModelRoute("x")], remote="0")
        self.assertEqual(len(self.calls), 1)


if __name__ == "__main__":
    unittest.main()
