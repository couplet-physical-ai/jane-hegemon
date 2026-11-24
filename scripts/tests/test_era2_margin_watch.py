"""scripts/era2_margin_watch.py: the D102 margin tripwire's decision function and log tailing."""
from __future__ import annotations

import importlib.util
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("era2_margin_watch", HERE.parent / "era2_margin_watch.py")
W = importlib.util.module_from_spec(spec)
spec.loader.exec_module(W)

NOW = 1_800_000_000.0


def status(lanes_per_box, ts=NOW - 60, extra=()):
    boxes = [{"id": f"i-l{i}", "campaign": "jh-l1", "state": "running", "ready": True, "lanes": n}
             for i, n in enumerate(lanes_per_box)]
    boxes += [{"id": "i-stopped", "campaign": "jh-l1", "state": "stopped", "ready": False, "lanes": 6},
              {"id": "i-notready", "campaign": "jh-l1", "state": "running", "ready": False, "lanes": 6},
              {"id": "i-final", "campaign": "jh-era2-final", "state": "running", "ready": True, "lanes": 6,
               "region": "us-east-1"},
              {"id": "i-pool", "campaign": "jh-era2-pool", "state": "running", "ready": True, "lanes": 8}, *extra]
    return {"ts": ts, "boxes": boxes}


CAP = {"od_floor": 70}


class Decide(unittest.TestCase):
    def test_ok_at_80_lanes(self):
        trip, why = W.decide(status([6] * 12 + [4, 4]), CAP, "", "", NOW)
        self.assertFalse(trip, why)

    def test_boundary_floor_plus_6(self):
        self.assertFalse(W.decide(status([6] * 11 + [4, 4, 2]), CAP, "", "", NOW)[0])   # 76: ok
        trip, why = W.decide(status([6] * 11 + [4, 4, 1]), CAP, "", "", NOW)               # 75: trip
        self.assertTrue(trip)
        self.assertIn("75 < floor 70 + 6", why)

    def test_only_running_ready_jh_l1_lanes_count(self):
        self.assertEqual(W.live_lanes(status([6, 6])), 12)

    def test_quota_refusal_in_new_log_trips(self):
        for line in ("[21:40:01Z]   us-east-2a g7.8xlarge: VcpuLimitExceeded (quota) You have requested more vCPU",
                     "[21:40:01Z]   us-east-1b g7.8xlarge: MaxSpotInstanceCountExceeded (quota) Max spot",
                     "  us-west-2c g7.8xlarge: Client.VcpuLimitExceeded (quota) x"):
            with self.subTest(line=line):
                trip, why = W.decide(status([6] * 14), CAP, "launch jh-jh-l1-17: ...\n" + line + "\n", "", NOW)
                self.assertTrue(trip)
                self.assertIn("refused for quota", why)
        self.assertTrue(W.decide(status([6] * 14), CAP, "", "- last action: x VcpuLimitExceeded y", NOW)[0])

    def test_capacity_errors_do_not_trip(self):
        log = "  us-east-1d g7.8xlarge: InsufficientInstanceCapacity (capacity) no capacity\nup: ok\n"
        self.assertFalse(W.decide(status([6] * 14), CAP, log, "", NOW)[0])

    def test_stale_status_does_nothing_missing_floor_trips(self):
        trip, why = W.decide(status([6] * 14, ts=NOW - 21 * 60), CAP, "", "", NOW)
        self.assertFalse(trip)
        self.assertIn("STALE", why)
        self.assertTrue(W.decide(status([6] * 14), {}, "", "", NOW)[0])

    def test_only_final_campaign_boxes_are_targets(self):
        self.assertEqual([b["id"] for b in W.final_boxes(status([6]))], ["i-final"])


class Tail(unittest.TestCase):
    def test_read_new_only_returns_appended_text(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "warm.log"
            p.write_text("old VcpuLimitExceeded\n")
            off = {}
            self.assertEqual(W.read_new(p, off), "")          # first run: history is not news
            with open(p, "a") as f:
                f.write("new line\n")
            self.assertEqual(W.read_new(p, off), "new line\n")
            self.assertEqual(W.read_new(p, off), "")


class Source(unittest.TestCase):
    def test_terminates_only_by_id_after_tag_check(self):
        src = (HERE.parent / "era2_margin_watch.py").read_text()
        self.assertIn('ours(box, lambda pool: pool == CAMPAIGN)', src)
        self.assertIn('tags.get("exowatt:controller") != "jane-hegemon" or not lane_pool_ok(pool)', src)
        self.assertEqual(src.count('"terminate-instances"'), 2)       # the call and the journal line
        for word in ("pkill", "killall", "run-instances", "stop-instances", "service-quotas"):
            self.assertNotIn(word, src)


# ---------------------------------------------------------------------------------------------- lineage first
FIX = HERE / "fixtures" / "warm-2154Z.log"
CAP8 = {"od_floor": 70, "lanes_target": 80}


def era2(bid, campaign, region="us-east-2", lifecycle="on-demand", typ="g7.8xlarge", state="running", lanes=6):
    return {"id": bid, "campaign": campaign, "region": region, "lifecycle": lifecycle, "type": typ, "state": state,
            "ready": True, "lanes": lanes}


def fleet(live, extra=(), ts=NOW - 60):
    """jh-l1 at `live` lanes (spot in us-east-2 and us-west-2, two stopped on-demand in us-east-2) + Era-2 boxes."""
    boxes = []
    for i in range(live // 6):
        boxes.append({"id": f"i-l1-{i}", "campaign": "jh-l1", "region": "us-east-2" if i % 2 else "us-west-2",
                      "lifecycle": "spot", "type": "g7.8xlarge", "state": "running", "ready": True, "lanes": 6})
    if live % 6:
        boxes.append({"id": "i-l1-r", "campaign": "jh-l1", "region": "us-east-2", "lifecycle": "spot",
                      "type": "g7e.4xlarge", "state": "running", "ready": True, "lanes": live % 6})
    boxes += [{"id": "i-0ddf8b4fa7cc75260", "campaign": "jh-l1", "region": "us-east-2", "lifecycle": "on-demand",
               "type": "g7.8xlarge", "state": "stopped", "ready": False, "lanes": 6},
              {"id": "i-night", "campaign": "jh-night", "region": "us-east-2", "lifecycle": "on-demand",
               "type": "g7.8xlarge", "state": "running", "ready": True, "lanes": 6},
              {"id": "i-par", "campaign": "jh-parity", "region": "us-east-2", "lifecycle": "spot",
               "type": "g7.8xlarge", "state": "running", "ready": True, "lanes": 6},
              {"id": "i-other", "campaign": "someone-else", "region": "us-east-2", "lifecycle": "on-demand",
               "type": "g7.8xlarge", "state": "running", "ready": True, "lanes": 6},
              era2("i-f1", "jh-era2-f1-known"), era2("i-f3", "jh-era2-f3-known"),
              era2("i-final", "jh-era2-final", region="us-east-1"),
              era2("i-tok", "jh-era2-pool", region="ap-northeast-1", typ="g6e.8xlarge", lanes=8),
              era2("i-sp1", "jh-era2-contact", lifecycle="spot"),
              era2("i-sp-w", "jh-era2-multi", region="us-west-2", lifecycle="spot"),
              era2("i-small", "jh-era2-pool", region="us-east-1", lifecycle="spot", typ="g7e.2xlarge", lanes=2),
              *extra]
    return {"ts": ts, "boxes": boxes}


def bk(box, final, lanes, start=NOW - 600, bid=None):
    return {"id": bid or f"b-{box}-{lanes}", "box": box, "final": final, "lanes": lanes, "start": start}


def block(shortfall=4, od=("us-east-2",), spot=(), result="no headroom", quota=""):
    rows = [f"skip-start  i-0ddf8b4fa7cc7526{k}  {r}  g7.8xlarge  on-demand   -  -  -  no G on-demand headroom in {r}"
            for k, r in enumerate(od)]
    rows += [f"skip-start  i-0aaa{k}  {r}  g7.8xlarge  spot   -  -  -  no G spot headroom in {r}" for k, r in enumerate(spot)]
    return ("up: ok\n" + quota + "action  box  region\n" + "\n".join(rows) +
            f"\n\nlanes wanted 80, existing 74, planned 0, shortfall {shortfall}\nup: {result}\n")


class ParseWarm(unittest.TestCase):
    def test_todays_real_block(self):
        w = W.parse_warm(FIX.read_text())
        self.assertTrue(w["blocked"])
        self.assertEqual((w["wanted"], w["existing"], w["shortfall"], w["result"]), (80, 76, 4, "no headroom"))
        self.assertEqual(w["od_refused"], ["us-east-2"])
        self.assertEqual(w["spot_refused"], [])

    def test_ok_block_is_not_blocked_and_capacity_is_not_quota(self):
        self.assertFalse(W.parse_warm("x\nlanes wanted 80, existing 76, planned 6, shortfall 0\nup: ok\n")["blocked"])
        cap = "[t] launch jh-jh-l1-17: spot/persistent g7.8xlarge us-east-1d\n  us-east-1d g7.8xlarge: InsufficientInstanceCapacity (capacity) x\n"
        self.assertFalse(W.parse_warm(block(shortfall=0, od=(), result="ok", quota=cap))["blocked"])

    def test_quota_code_lines(self):
        q = ("[t] launch jh-jh-l1-17: spot/persistent g7.8xlarge us-east-2a (~$0.7/h)\n"
             "[t]   us-east-2a g7.8xlarge: MaxSpotInstanceCountExceeded (quota) Max spot\n")
        w = W.parse_warm(block(shortfall=6, od=(), result="ok", quota=q))
        self.assertTrue(w["blocked"])
        self.assertEqual(w["quota"], [{"region": "us-east-2", "market": "spot", "code": "MaxSpotInstanceCountExceeded"}])


class LineageFirst(unittest.TestCase):
    def plan(self, live, warm_text, bookings=(), st=None, extra=(), ts=NOW - 60):
        return W.plan(fleet(live, extra, ts), CAP8, W.parse_warm(warm_text), list(bookings), st or {}, NOW)

    def test_todays_block_at_76_or_80_does_nothing(self):
        for live in (76, 80):
            p = self.plan(live, FIX.read_text())
            self.assertEqual(p["releases"], [])
            self.assertIn("nothing to do", p["msg"])
        self.assertIn("top-up blocked by quota held by Era-2 boxes", self.plan(76, FIX.read_text())["note"])
        self.assertIsNone(self.plan(80, FIX.read_text())["note"])

    def test_todays_block_at_75_releases_one_us_east_2_on_demand_era2_box(self):
        p = self.plan(75, FIX.read_text(), [bk("i-f3", True, 3)])
        self.assertEqual(p["branch"], "near-floor")
        self.assertEqual([(r["box"], r["region"], r["market"]) for r in p["releases"]],
                         [("i-f1", "us-east-2", "on-demand")])          # f1 has no live booking: before f3

    def test_below_floor_releases_two(self):
        p = self.plan(64, FIX.read_text())
        self.assertEqual(p["branch"], "below-floor")
        self.assertEqual(sorted(r["box"] for r in p["releases"]), ["i-f1", "i-f3"])

    def test_not_blocked_no_release(self):
        p = self.plan(72, block(shortfall=0, od=(), result="ok"))
        self.assertEqual((p["branch"], p["releases"]), ("wait", []))

    def test_spot_shortfall_prefers_region_of_last_lost_box(self):
        p = self.plan(72, block(od=()), st={"last_lost": {"region": "us-west-2"}})
        self.assertEqual([(r["box"], r["market"]) for r in p["releases"]], [("i-sp-w", "spot")])
        p = self.plan(72, block(od=()), st={"last_lost": {"region": "us-east-2"}})
        self.assertEqual([r["box"] for r in p["releases"]], ["i-sp1"])

    def test_never_tokyo_final_small_or_non_era2(self):
        for live in (64, 72):
            for txt in (block(od=("us-east-2",)), block(od=()), block(od=(), spot=("us-east-1",))):
                for r in self.plan(live, txt)["releases"]:
                    self.assertTrue(r["campaign"].startswith("jh-era2-"))
                    self.assertNotIn(r["box"], ("i-tok", "i-final", "i-small", "i-night", "i-par", "i-other",
                                                "i-0ddf8b4fa7cc75260"))

    def test_final_box_only_for_us_east_1_on_demand_refusal(self):
        p = self.plan(72, block(od=("us-east-1",)))
        self.assertEqual([r["box"] for r in p["releases"]], ["i-final"])

    def test_candidate_ordering(self):
        st = fleet(72, extra=[era2("i-a", "jh-era2-a"), era2("i-b", "jh-era2-b"), era2("i-c", "jh-era2-c")])
        bks = [bk("i-f1", True, 4), bk("i-f3", True, 2, start=NOW - 3000), bk("i-a", True, 2, start=NOW - 100),
               bk("i-b", False, 4), bk("i-c", True, 4, start=NOW - 50)]
        got = [b["id"] for b in W.candidates(st, bks, "us-east-2", "on-demand", NOW)]
        # i-b: non-final only; then fewest final lanes (2: i-a newer than i-f3), then 4 lanes (i-c newer than i-f1)
        self.assertEqual(got, ["i-b", "i-a", "i-f3", "i-c", "i-f1"])
        bks.append(bk("i-none-yet", False, 1))
        st2 = fleet(72, extra=[era2("i-free", "jh-era2-free")])
        self.assertEqual(W.candidates(st2, bks, "us-east-2", "on-demand", NOW)[0]["id"], "i-free")

    def test_one_release_per_attempt_and_6_min(self):
        w = W.parse_warm(FIX.read_text())
        last = {"ts": NOW - 120, "at": "t", "sig": w["sig"], "boxes": ["i-f1"]}
        p = self.plan(75, FIX.read_text(), st={"last_release": last})
        self.assertTrue(p["branch"].endswith("-held"))
        self.assertEqual(p["releases"], [])
        # same attempt, 10 min later: still held (the warm pool has not retried)
        self.assertEqual(self.plan(75, FIX.read_text(), st={"last_release": {**last, "ts": NOW - 600}})["releases"], [])
        # a new attempt but < 6 min: held
        self.assertEqual(self.plan(75, FIX.read_text(), st={"last_release": {**last, "sig": "old"}})["releases"], [])
        # a new attempt and >= 6 min: one more
        p = self.plan(75, FIX.read_text(), st={"last_release": {**last, "sig": "old", "ts": NOW - 400}})
        self.assertEqual(len(p["releases"]), 1)
        # the released box is still up (deferred) 6 min later: the gate lifts and that box is skipped
        p = self.plan(75, FIX.read_text(), st={"last_release": {**last, "ts": NOW - 400, "lifted": True},
                                               "excluded": ["i-f1"]})
        self.assertEqual([r["box"] for r in p["releases"]], ["i-f3"])

    def test_stale_status_does_nothing(self):
        p = self.plan(60, FIX.read_text(), ts=NOW - 21 * 60)
        self.assertEqual((p["branch"], p["releases"]), ("stale", []))
        self.assertIn("STALE", p["msg"])

    def test_lost_box_tracking(self):
        prev = {"i-l1-0": "us-west-2", "i-gone": "us-east-1"}
        now_l1, lost = W.lost_update(prev, fleet(12))
        self.assertEqual(lost, {"id": "i-gone", "region": "us-east-1"})
        self.assertIn("i-l1-0", now_l1)


class Hold(unittest.TestCase):
    def test_hold_covers_the_warm_pool_retry_and_drops_expired(self):
        h = W.add_hold({"holds": [{"region": "x", "market": "spot", "vcpu": 32, "until": NOW - 1}]},
                       {"box": "i-f1", "region": "us-east-2", "market": "on-demand", "vcpu": 32}, NOW)
        self.assertEqual(len(h["holds"]), 1)
        self.assertEqual((h["holds"][0]["region"], h["holds"][0]["class"], h["holds"][0]["market"]),
                         ("us-east-2", "G", "on-demand"))
        self.assertGreaterEqual(h["holds"][0]["until"] - NOW, 30 * 60)


class DryRun(unittest.TestCase):
    def test_dry_run_writes_nothing_and_releases_nothing(self):
        import io, json, contextlib
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "fleet").mkdir()
            (root / "runs" / "lineage-8").mkdir(parents=True)
            (root / "era2").mkdir()
            st = fleet(64, ts=1e12)
            st["ts"] = __import__("time").time() - 30
            (root / "fleet" / "status.json").write_text(json.dumps(st))
            (root / "fleet" / "warm.log").write_text(FIX.read_text())
            (root / "runs" / "lineage-8" / "capacity.json").write_text(json.dumps(CAP8))
            (root / "era2" / "bookings.json").write_text(json.dumps({"bookings": []}))
            old = W.DATA
            W.DATA = root
            calls = []
            orig = (W.fleet_terminate, W.aws, W.terminate_final)
            W.fleet_terminate = W.aws = W.terminate_final = lambda *a, **k: calls.append(a)
            try:
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    W.main(["--dry-run"])
            finally:
                W.DATA = old
                W.fleet_terminate, W.aws, W.terminate_final = orig
            self.assertEqual(calls, [])
            self.assertIn("DRY RUN: would release i-f", out.getvalue())
            self.assertFalse((root / "era2" / "box-share.txt").exists())
            self.assertFalse((root / "era2" / "spare").exists())
            self.assertFalse((root / "fleet" / "lineage-hold.json").exists())


class Release(unittest.TestCase):
    def test_live_run_releases_after_tag_check_ends_bookings_and_holds(self):
        import io, json, contextlib, time as _t
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            for sub in ("fleet", "runs/lineage-8", "era2"):
                (root / sub).mkdir(parents=True)
            st = fleet(74)
            st["ts"] = _t.time() - 30
            (root / "fleet" / "status.json").write_text(json.dumps(st))
            (root / "fleet" / "warm.log").write_text(FIX.read_text())
            (root / "runs" / "lineage-8" / "capacity.json").write_text(json.dumps(CAP8))
            b = {**bk("i-f1", False, 2, start=_t.time() - 60), "expiry": _t.time() + 600, "worker": "era2-f1-known"}
            f3 = {**bk("i-f3", True, 3, start=_t.time() - 60), "expiry": _t.time() + 600, "worker": "era2-f3-known"}
            (root / "era2" / "bookings.json").write_text(json.dumps({"bookings": [b, f3]}))
            old, orig = W.DATA, (W.fleet_terminate, W.aws, W.terminate_final)
            W.DATA, calls = root, []
            W.fleet_terminate = lambda box, log: calls.append(("fleet-down", box)) or "started"
            tags = {"i-f1": [{"Key": "exowatt:controller", "Value": "jane-hegemon"},
                             {"Key": "exowatt:lane-pool", "Value": "jh-era2-f1-known"}],
                    "i-final": [{"Key": "exowatt:controller", "Value": "jane-hegemon"},
                                {"Key": "exowatt:lane-pool", "Value": "jh-era2-final"}]}

            def fake_aws(*a, **k):
                calls.append(a[:2])
                iid = a[a.index("--instance-ids") + 1]
                return {"Reservations": [{"Instances": [{"Tags": tags[iid], "State": {"Name": "running"}}]}]}
            W.aws = fake_aws
            W.terminate_final = lambda box: calls.append(("final", box["id"])) or "final sent"
            try:
                with contextlib.redirect_stdout(io.StringIO()) as out:
                    W.main([])
                    W.main([])                                   # same attempt: no second release
                    # Nov 24: the hold waits for the stop: none while i-f1 is still running in the fleet status
                    self.assertFalse((root / "fleet" / "lineage-hold.json").exists())
                    st2 = json.loads((root / "fleet" / "status.json").read_text())
                    st2["boxes"] = [x for x in st2["boxes"] if x["id"] != "i-f1"]   # terminated: gone from the status
                    (root / "fleet" / "status.json").write_text(json.dumps(st2))
                    W.main([])
            finally:
                W.DATA = old
                W.fleet_terminate, W.aws, W.terminate_final = orig
            self.assertEqual([c for c in calls if c[0] == "fleet-down"], [("fleet-down", "i-f1")])
            # the release comes before the final tripwire (74 < 76 trips it), in the same run
            self.assertLess(calls.index(("fleet-down", "i-f1")), calls.index(("final", "i-final")))
            data = json.loads((root / "era2" / "bookings.json").read_text())
            self.assertEqual([x["box"] for x in data["bookings"]], ["i-f3"])     # the final-booked box stays
            self.assertEqual(data["ended"][0]["ended_reason"], "released for the lineage")
            self.assertIn("RELEASED FOR THE LINEAGE: i-f1", (root / "era2" / "box-share.txt").read_text())
            hold = json.loads((root / "fleet" / "lineage-hold.json").read_text())["holds"]
            self.assertEqual((hold[0]["region"], hold[0]["market"]), ("us-east-2", "on-demand"))
            self.assertIn("near-floor-held", out.getvalue())
            self.assertIn("hold recorded for the lineage: i-f1", out.getvalue())


class Source2(unittest.TestCase):
    def test_release_path_is_fleet_down_terminate_never_launch(self):
        src = (HERE.parent / "era2_margin_watch.py").read_text()
        self.assertIn('"down", "--box", box_id, "--terminate"', src)
        self.assertIn("ours({\"id\": r[\"box\"], \"region\": r[\"region\"]}, is_era2)", src)
        for word in ('"up",', "run-instances", "start-instances", "pkill", "systemctl"):
            self.assertNotIn(word, src)


if __name__ == "__main__":
    unittest.main()


class ActiveLineage(unittest.TestCase):
    """Nov 24 06:30Z: the watch protected lineage 8's floor (70) with lineage 9 running (floor 80): it said
    "lineage 8 at 80 of 80 lanes (floor 70 + 6): nothing to do" while lineage 9 was at its floor."""

    def test_follows_the_active_lineage_and_its_floor(self):
        import json
        with tempfile.TemporaryDirectory() as d:
            runs = Path(d)
            (runs / "lineage-1").mkdir()
            for f in ("ADOPTION-RULE.md", "lineage.log"):            # superseded, never ended (as the real lineage 1)
                (runs / "lineage-1" / f).write_text("x")
            for n, ended in ((8, True), (9, False)):
                r = runs / f"lineage-{n}"
                r.mkdir()
                (r / "ADOPTION-RULE.md").write_text("x")
                (r / "lineage.log").write_text("x")
                (r / "capacity.json").write_text(json.dumps({"od_floor": 70 + 10 * (n - 8), "lanes_target": 80}))
                if ended:
                    (r / "ended.json").write_text("{}")
            old = W.DATA
            W.DATA = runs.parent
            try:
                self.assertEqual(W.active_lineage(runs), 9)
                cap = W.capacity_of(9, runs)
                trip, why = W.decide(fleet(80), cap, "", "", NOW, lineage=9)
                self.assertTrue(trip)
                self.assertEqual(why, "lineage 9 live lanes 80 < floor 80 + 6")
                self.assertIn("lineage 9 at 80 of 80", W.plan(fleet(80), cap, {}, [], {}, NOW, lineage=9)["msg"])
                # a re-freeze: lineage 9's ADOPTION-RULE.md and capacity.json moved aside, its seed stays
                for f in ("ADOPTION-RULE.md", "capacity.json", "lineage.log"):
                    (runs / "lineage-9" / f).unlink()
                (runs / "lineage-9" / "seed-library.json").write_text("{}")
                self.assertEqual(W.active_lineage(runs), 9)
                self.assertEqual(W.capacity_of(9, runs)["od_floor"], 70)   # lineage 8's floor until 9 plans its own
                (runs / "lineage-10").mkdir()                              # an empty dir is no run
                self.assertEqual(W.active_lineage(runs), 9)
            finally:
                W.DATA = old


class MarginFloor(unittest.TestCase):
    def test_the_plans_margin_floor_wins_over_the_fill_floor(self):
        import json
        with tempfile.TemporaryDirectory() as d:
            pf = Path(d) / "capacity-plan.json"
            cap = {"od_floor": 80, "lanes_target": 80}
            self.assertEqual(W.margin_capacity(cap, pf), cap)                       # no plan file: as before
            pf.write_text(json.dumps({"on_demand": {"lanes_target": 80, "lanes_floor": 80}}))
            self.assertEqual(W.margin_capacity(cap, pf), cap)                       # no margin_floor: as before
            pf.write_text(json.dumps({"on_demand": {"lanes_target": 80, "lanes_floor": 80, "margin_floor": 70}}))
            m = W.margin_capacity(cap, pf)
            self.assertEqual((m["od_floor"], m["od_floor_fill"]), (70, 80))
            self.assertEqual(W.decide(fleet(80), m, "", "", NOW, lineage=9), (False, "ok: lineage 9 live lanes 80 >= floor 70 + 6"))
            self.assertEqual(W.margin_capacity({}, pf), {})                         # no capacity.json: no floor invented

    def test_lineage_9s_plan_carries_it(self):
        import json
        plan = json.loads((Path(__file__).resolve().parents[2] / "lineages/lineage-9/capacity-plan.json").read_text())
        self.assertEqual(plan["on_demand"]["margin_floor"], 70)
        self.assertEqual(plan["on_demand"]["lanes_floor"], 80)


class PendingHolds(unittest.TestCase):
    """Nov 24 01:12Z: a release deferred by the fleet's tenant rule left a 35-min hold on a box that never stopped."""

    def test_hold_only_on_a_real_stop_deferral_logged_with_its_reason(self):
        rel = {"box": "i-a", "region": "us-east-2", "market": "on-demand", "vcpu": 32, "ts": NOW - 60}
        st = {"boxes": [{"id": "i-a", "state": "running"}]}
        log = ("[01:12:12Z] down i-a: deferred: another tenant is working (other tenant CPU 8.1 vCPU); stopped 0 of our "
               "lane process(es)\n")
        keep, conf, dfr = W.settle_pending([rel], st, NOW, log)
        self.assertEqual((len(keep), conf, dfr), (1, [], []))                      # within 6 min: wait
        keep, conf, dfr = W.settle_pending([rel], st, NOW + W.RELEASE_EVERY_S, log)
        self.assertEqual((keep, conf), ([], []))
        self.assertIn("another tenant is working (other tenant CPU 8.1 vCPU)", dfr[0]["reason"])
        for s_ in ("stopped", "shutting-down", "terminated"):
            keep, conf, dfr = W.settle_pending([rel], {"boxes": [{"id": "i-a", "state": s_}]}, NOW, "")
            self.assertEqual((keep, dfr, conf[0]["state"]), ([], [], s_))
        keep, conf, dfr = W.settle_pending([rel], {"boxes": []}, NOW, "")
        self.assertEqual(conf[0]["state"], "gone from the fleet status")
