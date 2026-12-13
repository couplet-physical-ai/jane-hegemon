"""fleet keep-tags (Nov 28): a booked jh-era2-* box never reaches its exowatt:shutoff-at tag.

The 17:40Z incident: setsk-1 auto-offed at its 17:40Z tag while it held bookings running to 19:25Z.
"""
from __future__ import annotations

import calendar
import json
import os
import time

from fleet import cli, config, ops, state
from fleet.tests.fakes import FleetTest, probe_out


def at(hhmm: str) -> int:
    return calendar.timegm(time.strptime(f"2026-11-28 {hhmm}", "%Y-%m-%d %H:%M"))


def box(iid="i-a", st="running", shutoff=None, name="jh-jh-era2-setsk-1"):
    return {"id": iid, "name": name, "state": st, "shutoff_at": shutoff}


class PlanTest(FleetTest):
    def test_incident_1740_tag_under_booking_to_1925_extends(self):
        now = at("17:00")
        rows = ops.keep_tags_plan([box(shutoff=at("17:40"))], {"i-a": [("b1", at("19:25"))]}, now)
        self.assertEqual(len(rows), 1)
        r = rows[0]
        self.assertEqual(r["action"], "extend")
        self.assertEqual(r["needed"], at("20:25"))               # latest expiry + 60 min > now + 120 min
        # target max(19:25 + 180 min, now + 4 h, needed) = 22:25 -> 5.42 h
        self.assertAlmostEqual(now + r["hours"] * 3600, at("22:25"), delta=60)
        self.assertGreater(now + r["hours"] * 3600, r["needed"])

    def test_tag_already_far_enough_nothing(self):
        now = at("17:00")
        self.assertEqual(ops.keep_tags_plan([box(shutoff=at("21:00"))], {"i-a": [("b1", at("19:25"))]}, now), [])
        # exactly the needed value is enough
        self.assertEqual(ops.keep_tags_plan([box(shutoff=at("20:25"))], {"i-a": [("b1", at("19:25"))]}, now), [])

    def test_min_ahead_applies_to_short_bookings(self):
        now = at("17:00")
        rows = ops.keep_tags_plan([box(shutoff=at("18:30"))], {"i-a": [("b1", at("17:20"))]}, now)
        self.assertEqual(rows[0]["needed"], at("19:00"))          # now + 120 min > expiry + 60 min
        self.assertAlmostEqual(rows[0]["hours"], 4.0, places=2)   # now + 4 h

    def test_no_booking_nothing(self):
        now = at("17:00")
        self.assertEqual(ops.keep_tags_plan([box(shutoff=at("17:10"))], {}, now), [])
        self.assertEqual(ops.keep_tags_plan([box(shutoff=at("17:10"))], {"i-other": [("b1", at("19:00"))]}, now), [])

    def test_stopped_booked_box_is_an_alert(self):
        now = at("17:45")
        rows = ops.keep_tags_plan([box(st="stopped", shutoff=at("17:40"))], {"i-a": [("b1", at("19:25"))]}, now)
        self.assertEqual([(r["action"], r["why"]) for r in rows], [("alert", "booked but stopped")])

    def test_cap_alerts_never_shortens(self):
        now = at("06:00")
        # tag already 11.9 h ahead, booking to now + 12 h: needed now + 13 h is beyond the cap; the capped target
        # (now + 12 h) is within a minute of the tag -> alert, nothing shortened
        rows = ops.keep_tags_plan([box(shutoff=now + int(11.99 * 3600))], {"i-a": [("b1", now + 12 * 3600)]}, now)
        self.assertEqual(rows[0]["action"], "alert")
        self.assertIn("cap", rows[0]["why"])
        # tag 13 h ahead (written before), booking needing more: alert, the 12 h extend would shorten it
        rows = ops.keep_tags_plan([box(shutoff=now + 13 * 3600)], {"i-a": [("b1", now + 12.5 * 3600)]}, now)
        self.assertEqual(rows[0]["action"], "alert")
        # tag 6 h ahead, booking to now + 12 h: extended to the 12 h cap (a real gain), flagged capped
        rows = ops.keep_tags_plan([box(shutoff=now + 6 * 3600)], {"i-a": [("b1", now + 12 * 3600)]}, now)
        self.assertEqual((rows[0]["action"], rows[0]["hours"]), ("extend", float(config.MAX_HOURS)))
        self.assertIn("capped", rows[0]["why"])


class StoresTest(FleetTest):
    def store(self, name, bookings):
        p = os.path.join(self.tmp, name)
        with open(p, "w") as f:
            json.dump({"bookings": bookings}, f)
        return p

    def test_duplicate_ids_across_stores_count_once(self):
        now = at("17:00")
        a = self.store("a.json", [{"id": "b1", "box": "i-a", "expiry": at("19:00")}])
        b = self.store("b.json", [{"id": "b1", "box": "i-a", "expiry": at("19:25")},
                                  {"id": "b2", "box": "i-a", "expiry": at("16:00")},          # lapsed
                                  {"id": "b3", "box": "i-a", "expiry": at("20:00"), "released": True}])
        got, problems = ops.read_bookings([a, b], now)
        self.assertEqual(problems, [])
        self.assertEqual(got, {"i-a": [("b1", at("19:25"))]})     # once, at its latest expiry

    def test_unreadable_store_is_an_alert(self):
        now = at("17:00")
        a = self.store("a.json", [{"id": "b1", "box": "i-a", "expiry": at("19:00")}])
        bad = os.path.join(self.tmp, "bad.json")
        with open(bad, "w") as f:
            f.write("{not json")
        got, problems = ops.read_bookings([a, bad, os.path.join(self.tmp, "missing.json")], now)
        self.assertEqual(got, {"i-a": [("b1", at("19:00"))]})     # the readable store still counts
        self.assertEqual(len(problems), 2)
        self.assertTrue(all("unreadable" in p for p in problems))

    def test_stores_from_env(self):
        os.environ["FLEET_BOOKING_STORES"] = os.pathsep.join(["/x/a.json", "/x/b.json"])
        try:
            self.assertEqual(config.booking_stores(), ["/x/a.json", "/x/b.json"])
        finally:
            os.environ.pop("FLEET_BOOKING_STORES")
        self.assertEqual(config.booking_stores(), config.BOOKING_STORES)


class CmdTest(FleetTest):
    def setUp(self):
        super().setUp()
        self.lines = []
        ops.log = self.lines.append
        self.now = at("17:00")
        ops._now = lambda: self.now

    def tearDown(self):
        ops._now = time.time
        super().tearDown()

    def era2_box(self, shutoff, state_name="running"):
        d = self.own_box(campaign="jh-era2-setsk", state_name=state_name)
        for t in d["Tags"]:
            if t["Key"] == config.SHUTOFF_KEY:
                t["Value"] = str(shutoff)
        return d

    def store(self, bookings, name="s.json"):
        p = os.path.join(self.tmp, name)
        with open(p, "w") as f:
            json.dump({"bookings": bookings}, f)
        return p

    def test_incident_extends_through_cmd_extend_and_logs(self):
        d = self.era2_box(at("17:40"))
        iid = d["InstanceId"]
        s = self.store([{"id": "b1", "box": iid, "expiry": at("19:25")}])
        target = int(self.now + ops.keep_tags_plan(
            [box(iid, shutoff=at("17:40"))], {iid: [("b1", at("19:25"))]}, self.now)[0]["hours"] * 3600)
        self.ssh.probe["*"] = probe_out(deadline=target)
        r = ops.cmd_keep_tags(stores=[s])
        self.assertEqual(r["alerts"], [])
        self.assertEqual(len(r["extended"]), 1)
        self.assertTrue(r["extended"][0]["verified"])
        tags = {t["Key"]: t["Value"] for t in d["Tags"]}
        self.assertEqual(int(tags[config.SHUTOFF_KEY]), target)
        self.assertGreaterEqual(target, at("20:25"))
        self.assertEqual(state.load()["boxes"][iid]["shutoff_at"], target)
        ext = [x for x in self.lines if "keep-tags: extended" in x]
        self.assertEqual(len(ext), 1)
        self.assertIn("2026-11-28T17:00:00Z", ext[0])
        self.assertFalse(os.path.exists(ops.keep_tags_alert_path()))

    def test_dry_run_mutates_nothing(self):
        d = self.era2_box(at("17:40"))
        s = self.store([{"id": "b1", "box": d["InstanceId"], "expiry": at("19:25")}])
        r = ops.cmd_keep_tags(dry_run=True, stores=[s])
        self.assertEqual([x["action"] for x in r["rows"]], ["extend"])
        self.assertEqual(self.aws.mutating(), [])
        self.assertTrue(any("would extend" in x for x in self.lines))

    def test_fine_tag_and_no_booking_do_nothing(self):
        d = self.era2_box(at("23:00"))
        self.era2_box(at("17:10"))   # no booking
        s = self.store([{"id": "b1", "box": d["InstanceId"], "expiry": at("19:25")}])
        r = ops.cmd_keep_tags(stores=[s])
        self.assertEqual((r["rows"], r["alerts"]), ([], []))
        self.assertEqual(self.aws.mutating(), [])

    def test_stopped_booked_box_alerts_file_and_exit_1(self):
        d = self.era2_box(at("17:40"), state_name="stopped")
        s = self.store([{"id": "b1", "box": d["InstanceId"], "expiry": at("19:25")}])
        os.environ["FLEET_BOOKING_STORES"] = s
        try:
            rc = cli.main(["keep-tags"])
        finally:
            os.environ.pop("FLEET_BOOKING_STORES")
        self.assertEqual(rc, 1)
        self.assertEqual(self.aws.mutating(), [])                 # never started here
        with open(ops.keep_tags_alert_path()) as f:
            self.assertIn("booked but stopped", f.read())

    def test_unreadable_store_alerts_but_others_still_kept(self):
        d = self.era2_box(at("17:40"))
        s = self.store([{"id": "b1", "box": d["InstanceId"], "expiry": at("19:25")}])
        self.ssh.probe["*"] = probe_out(deadline=0)
        r = ops.cmd_keep_tags(stores=[s, os.path.join(self.tmp, "missing.json")])
        self.assertEqual(len(r["extended"]), 1)
        self.assertEqual(len(r["alerts"]) >= 1, True)
        self.assertTrue(any("unreadable" in a for a in r["alerts"]))
        with open(ops.keep_tags_alert_path()) as f:
            self.assertIn("unreadable", f.read())

    def test_failed_extend_is_an_alert(self):
        d = self.era2_box(at("17:40"))
        s = self.store([{"id": "b1", "box": d["InstanceId"], "expiry": at("19:25")}])

        def boom(*a, **k):
            raise ops.Refused("refused: guard said no")
        real = ops.cmd_extend
        ops.cmd_extend = boom
        try:
            r = ops.cmd_keep_tags(stores=[s])
        finally:
            ops.cmd_extend = real
        self.assertEqual(r["extended"], [])
        self.assertTrue(any("FAILED to extend" in a for a in r["alerts"]))

    def test_box_filter_and_non_era2_ignored(self):
        d = self.era2_box(at("17:40"))
        other = self.own_box(campaign="jh-l1")
        s = self.store([{"id": "b1", "box": d["InstanceId"], "expiry": at("19:25")},
                        {"id": "b2", "box": other["InstanceId"], "expiry": at("19:25")}])
        r = ops.cmd_keep_tags(dry_run=True, stores=[s])
        self.assertEqual([x["id"] for x in r["rows"]], [d["InstanceId"]])
        r = ops.cmd_keep_tags(dry_run=True, box_id=other["InstanceId"], stores=[s])
        self.assertEqual(r["rows"], [])
