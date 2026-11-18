"""First-time tasks (D44) in Jane's messages: floor.escalation shows a T<nnn> episode's Veil-checked work order
(spec floor.work_order, set by stage/ftexam.py) as the `procedure` and the task's station label (spec ft_station) as
the `station`; the task id never reaches Jane (a message naming it, or an episode without a clean work order, is never
sent); P4a messages are byte-identical."""
from __future__ import annotations

import json
import tempfile
import unittest
from unittest import mock

from floor.tests import fakes  # first: installs the crystal stub when physical-ai-lab is not importable
from floor.tests.fakes import FakeGateway, FakeJev, build, failed_attempt
from floor import escalation as E
from floor import hook as H
from floor import realtime as R
from veil.core import lint

TID = "T377"   # a made-up first-time id (no task package needed)
WORK_ORDER = ("Covering the warehouse today: take the boxed item (about 75 x 55 x 75 mm, blue lid) from the middle "
              "shelf and put it in the tote on the pick cart.")
STATION = "Exowatt Miami warehouse, aisle 3"
GIVE_UP = ("GIVE_UP", {"GIVE_UP": 0.9, "RETRY_STAGE": 0.1})
SURE = ("RETRY_STAGE", {"RETRY_STAGE": 0.87, "REGRASP": 0.1})
GEOM = "no collision-free grasp found for the item (clearance 4.2 mm)"
REPLY = '{"action": "REGRASP", "why": "the item sits behind the taller carton"}'


def ft_spec(work_order=WORK_ORDER, station=STATION):
    orig = fakes.spec

    def spec(out, **kw):
        s = orig(out, **{**kw, "scenario": f"{TID}/v:occluded/reg"})
        s["task"] = TID
        s["hooks"] = ["floor.escalation:make_hook"]
        s["floor"].update({"ft_task": TID, "work_order": work_order})
        s["ft_station"] = station
        return s
    return spec


class FirstTimeText(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self._tmp.cleanup()

    def build(self, *, work_order=WORK_ORDER, station=STATION, **kw):
        with mock.patch.object(fakes, "spec", ft_spec(work_order, station)):
            return build(self._tmp.name, make=E.make_hook, **kw)

    def assert_clean(self, text):
        self.assertFalse(E.ft_mentions(text, TID), "the task id reached Jane")
        self.assertEqual(lint(text), [])
        state = json.loads(text.split("\n\n")[1])
        self.assertEqual(state["procedure"], WORK_ORDER)
        self.assertRegex(state["station"], r"^Exowatt Miami warehouse, aisle 3, bench [1-4]$")
        return state

    def test_jev_trigger_decide(self):
        h, ctx, ex, bench = self.build(jev=FakeJev(decide=GIVE_UP), gateway=FakeGateway(reply=REPLY))
        att = failed_attempt(h, reason=GEOM)
        act = h._decide(ex, {"success": False, "reason": GEOM}, att)
        self.assertEqual((act["action"], act["src"]), ("REGRASP", "l2j"))
        (req,) = h.rt.gw.requests
        self.assert_clean(req["text"])

    def test_repeat_trigger_decide(self):
        settings = dict(fakes.SETTINGS, repeat_family_after=2)
        h, ctx, ex, bench = self.build(jev=FakeJev(decide=SURE), gateway=FakeGateway(reply=REPLY), settings=settings)
        acts = []
        for r in (GEOM, GEOM.replace("4.2", "3.9")):
            att = failed_attempt(h, reason=r)
            acts.append(h._decide(ex, {"success": False, "reason": r}, att))
        self.assertEqual([a["src"] for a in acts], ["l2", "l2j"])
        (req,) = h.rt.gw.requests
        self.assert_clean(req["text"])

    def test_accept(self):
        h, ctx, ex, bench = self.build(jev=FakeJev(accept_p=0.48),
                                       gateway=FakeGateway(reply='{"action": "GO_ON", "why": "the item is in the tote"}'))
        h._accept("T1.recentre_iterate", "the item sits 5.1 mm off the aim after one side-step")
        (req,) = h.rt.gw.requests
        self.assert_clean(req["text"])

    def test_station_fallback_when_the_label_is_dirty(self):
        h, ctx, ex, bench = self.build(station=f"{TID} station", jev=FakeJev(decide=GIVE_UP),
                                       gateway=FakeGateway(reply=REPLY))
        att = failed_attempt(h, reason=GEOM)
        h._decide(ex, {"success": False, "reason": GEOM}, att)
        state = json.loads(h.rt.gw.requests[0]["text"].split("\n\n")[1])
        self.assertRegex(state["station"], r"^the work cell, bench [1-4]$")

    def test_dirty_or_missing_work_order_is_never_sent(self):
        for wo in ("", "Run the simulation and pick the item.", f"Order {TID}: pick the item."):
            h, ctx, ex, bench = self.build(work_order=wo, jev=FakeJev(decide=GIVE_UP), gateway=FakeGateway(reply=REPLY))
            att = failed_attempt(h, reason=GEOM)
            act = h._decide(ex, {"success": False, "reason": GEOM}, att)
            self.assertEqual(h.rt.gw.requests, [], wo)
            self.assertEqual((act["action"], act["src"]), ("GIVE_UP", "l2"))   # fails open to Jev
            self.assertEqual(h.rt.skips["filtered"], 1)

    def test_a_message_naming_the_id_is_never_sent(self):
        h, ctx, ex, bench = self.build(jev=FakeJev(decide=GIVE_UP), gateway=FakeGateway(reply=REPLY),
                                       caption=f"carry: item to the tote ({TID.lower()})")
        att = failed_attempt(h, reason=GEOM)
        h._decide(ex, {"success": False, "reason": GEOM}, att)
        self.assertEqual(h.rt.gw.requests, [])
        self.assertEqual(h.rt.violations[-1]["words"], ["(task id)"])

    def test_p4a_messages_byte_identical(self):
        kw = dict(work_order="WO-4821", task="P4a", task_text=H.S.TASK_TEXT["P4a"], elapsed_s=12.5, stage="carry",
                  failure="nothing between the fingers", history=[], sensors={"gripper_mm": 3.1},
                  jev={"ok": True, "action": "GIVE_UP", "p": 0.9}, reason="give_up", cams=["top"], today=None)
        import datetime as dt
        kw["today"] = dt.date(2026, 11, 18)
        orig_station = R.station_name
        before = R.decide_message(**kw)
        self.assertEqual(R.station_name("P4a", 2), "Miami lab, bench 2, P4a station")
        E.install_ft_text("T388", WORK_ORDER, STATION)
        E.install_ft_text("T389", WORK_ORDER, None)
        try:
            self.assertEqual(R.decide_message(**kw), before)
            self.assertEqual(R.station_name("P4a", 2), "Miami lab, bench 2, P4a station")
            self.assertEqual(R.station_name("T388", 3), f"{STATION}, bench 3")
            self.assertEqual(R.station_name("T389", 1), "the work cell, bench 1")
        finally:
            R.station_name._ft.pop("T388", None)
            R.station_name._ft.pop("T389", None)
        self.assertIs(R.station_name, R.station_name)   # wrapped once, not per install
        del orig_station

    def test_ft_task_detection(self):
        self.assertEqual(E.ft_task({"task": "T301"}), "T301")
        self.assertEqual(E.ft_task({"task": "x", "floor": {"ft_task": "T302"}}), "T302")
        self.assertIsNone(E.ft_task({"task": "P4a"}))
        self.assertIsNone(E.ft_task({"task": "P4a", "floor": {"ft_task": "nope"}}))
        self.assertTrue(E.ft_mentions("bench T301.", "T301"))
        self.assertTrue(E.ft_mentions("t301 station", "T301"))
        self.assertFalse(E.ft_mentions("T3011 or XT301", "T301"))


if __name__ == "__main__":
    unittest.main()
