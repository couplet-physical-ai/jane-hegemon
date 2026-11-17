"""floor/escalation.py (D32): the repeat-failure-family trigger asks Jane even when Jev is confident; off by default;
max_calls_per_shift holds; with the setting off the subclass behaves exactly like floor.hook."""
from __future__ import annotations

import json
import tempfile
import unittest

from floor.tests import fakes  # first: installs the crystal stub when physical-ai-lab is not importable
from floor.tests.fakes import FakeJev, build, failed_attempt
from floor import escalation as E
from veil.core import lint

SURE = ("RETRY_STAGE", {"RETRY_STAGE": 0.87, "REGRASP": 0.1})
GEOM = "no collision-free grasp found for the ball (clearance 4.2 mm)"


class Repeat(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self._tmp.cleanup()

    def run_shift(self, after=None, reasons=(GEOM, GEOM.replace("4.2", "3.9")), make=E.make_hook, **kw):
        settings = dict(fakes.SETTINGS, **({} if after is None else {"repeat_family_after": after}), **kw)
        h, ctx, ex, bench = build(self._tmp.name, jev=FakeJev(decide=SURE), settings=settings, make=make)
        acts = []
        for r in reasons:
            att = failed_attempt(h, reason=r)
            acts.append(h._decide(ex, {"success": False, "reason": r}, att))
        return h, acts

    def test_repeat_family_at_attempt_2_escalates_with_jev_confident(self):
        h, acts = self.run_shift(after=2)
        self.assertEqual([(a["action"], a["src"]) for a in acts], [("RETRY_STAGE", "l2"), ("REGRASP", "l2j")])
        self.assertEqual(acts[1]["jev"], {"action": "RETRY_STAGE", "p": 0.87})
        rec = h.calls[-1]
        self.assertEqual((rec["src"], rec["trigger"], rec["choice"]), ("l2j", "repeat", "REGRASP"))
        req = h.rt.gw.requests
        self.assertEqual(len(req), 1)
        self.assertIn("the same failure came back on attempt 2", req[0]["text"])
        self.assertEqual(lint(req[0]["text"]), [])

    def test_off_by_default(self):
        for after in (None, 0):
            h, acts = self.run_shift(after=after)
            self.assertEqual([a["src"] for a in acts], ["l2", "l2"])
            self.assertEqual(h.rt.gw.requests, [])

    def test_different_family_or_too_early(self):
        h, acts = self.run_shift(after=2, reasons=(GEOM, "the ball slipped out of the grip during the lift"))
        self.assertEqual([a["src"] for a in acts], ["l2", "l2"])
        h, acts = self.run_shift(after=3)
        self.assertEqual([a["src"] for a in acts], ["l2", "l2"])
        h, acts = self.run_shift(after=3, reasons=(GEOM, GEOM, GEOM))
        self.assertEqual([a["src"] for a in acts], ["l2", "l2", "l2j"])

    def test_max_calls_cap_holds(self):
        h, acts = self.run_shift(after=2, reasons=(GEOM,) * 4, max_calls_per_shift=1)
        self.assertEqual([a["src"] for a in acts], ["l2", "l2j", "l2", "l2"])
        self.assertEqual(len(h.rt.gw.requests), 1)
        self.assertEqual(h.rt.skips["budget"], 2)

    def test_jev_trigger_first_no_double_ask(self):
        h, ctx, ex, bench = build(self._tmp.name, jev=FakeJev(decide=("GIVE_UP", {"GIVE_UP": 0.9, "RETRY_STAGE": 0.1})),
                                  settings=dict(fakes.SETTINGS, repeat_family_after=2), make=E.make_hook)
        for _ in range(2):
            att = failed_attempt(h, reason=GEOM)
            h._decide(ex, {"success": False}, att)
        self.assertEqual([r["trigger"] for r in h.jane_records], ["give_up", "give_up"])

    def test_l2_off_never_asks(self):
        h, ctx, ex, bench = build(self._tmp.name, l2="off", settings=dict(fakes.SETTINGS, repeat_family_after=2),
                                  make=E.make_hook)
        for _ in range(2):
            att = failed_attempt(h, reason=GEOM)
            self.assertEqual(h._decide(ex, {"success": False}, att)["src"], "l1")
        self.assertIsNone(h.rt)

    def test_off_is_floor_hook_exactly(self):
        """Lineage-2 settings (no key): the subclass's shift record equals floor.hook's (calls, attempts, Jane)."""
        from floor import hook as H
        outs = []
        for make in (H.make_hook, E.make_hook):
            for jev in (SURE, ("GIVE_UP", {"GIVE_UP": 0.9, "RETRY_STAGE": 0.1})):
                with tempfile.TemporaryDirectory() as d:
                    h, ctx, ex, bench = build(d, jev=FakeJev(decide=jev), make=make)
                    acts = []
                    for r in (GEOM, GEOM, GEOM):
                        att = failed_attempt(h, reason=r)
                        acts.append(h._decide(ex, {"success": False, "reason": r}, att))
                    out = h.after_policy(ctx, ex, None)
                    outs.append(json.dumps([acts, h.calls, h.rt.gw.requests, out, ex.t], default=str, sort_keys=True))
        self.assertEqual(outs[:2], outs[2:])

    def test_trigger_unit(self):
        a = lambda n, r, ok=False: {"n": n, "reason": r, "success": ok}  # noqa: E731
        s = {"repeat_family_after": 2}
        self.assertEqual(E.repeat_trigger(s, [a(1, "gap 4 mm"), a(2, "gap 7 mm")]), "repeat")
        self.assertIsNone(E.repeat_trigger(s, [a(1, "gap 4 mm")]))
        self.assertIsNone(E.repeat_trigger({}, [a(1, "x"), a(2, "x")]))
        self.assertIsNone(E.repeat_trigger({"repeat_family_after": "bad"}, [a(1, "x"), a(2, "x")]))


if __name__ == "__main__":
    unittest.main()
