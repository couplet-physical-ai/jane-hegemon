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


def started_with_fresh_warm(run, age_s=120, result=None, planned=80, extra=None):
    """A started lineage whose own driver.json records a warm-pool attempt `age_s` ago that started its unit
    (parts C/D: the last warm.log block is its own completed attempt when the log was written after it)."""
    import json, time as _t
    n = run.name.split("-")[-1]
    (run / "lineage.log").write_text("x\n")
    w = {"last_up": _t.strftime("%Y-%m-%dT%H:%M:%SZ", _t.gmtime(_t.time() - age_s)),
         "result": f"started jh-warm-lineage-{n}" if result is None else result, "planned": planned, "short": True}
    (run / "driver.json").write_text(json.dumps({"warm": {**w, **(extra or {})}}))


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
            started_with_fresh_warm(root / "runs" / "lineage-8")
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
            self.assertIn("RELEASE BLOCKED: would release i-f", out.getvalue())       # v4 part E: logged only
            self.assertNotIn("DRY RUN: would release", out.getvalue())
            self.assertFalse((root / "era2" / "box-share.txt").exists())
            self.assertFalse((root / "era2" / "spare").exists())
            self.assertFalse((root / "fleet" / "lineage-hold.json").exists())


class Release(unittest.TestCase):
    def test_live_run_logs_would_release_and_releases_nothing(self):
        """v4 part E (release block; replaces test_live_run_releases_after_tag_check_ends_bookings_and_holds): the live
        run that used to release i-f1 now only logs it; bookings, holds, box-share and the release gate are untouched;
        the D102 point 5 tripwire (74 < 76) still terminates jh-era2-final."""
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
            started_with_fresh_warm(root / "runs" / "lineage-8")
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
            self.assertEqual([c for c in calls if c[0] == "fleet-down"], [])
            self.assertEqual([c for c in calls if c[0] not in ("final",)], [])          # no describe, no terminate
            self.assertEqual(calls.count(("final", "i-final")), 3)                    # the tripwire, every run
            data = json.loads((root / "era2" / "bookings.json").read_text())
            self.assertEqual([x["box"] for x in data["bookings"]], ["i-f1", "i-f3"])   # nothing ended
            self.assertNotIn("ended", data)
            share = (root / "era2" / "box-share.txt").read_text()
            self.assertNotIn("RELEASED FOR THE LINEAGE", share)
            self.assertFalse((root / "fleet" / "lineage-hold.json").exists())
            wst = json.loads((root / "era2" / "spare" / "margin-watch.json").read_text())
            self.assertNotIn("last_release", wst)
            self.assertNotIn("pending_holds", wst)
            # not held by a release gate: logged again on the same attempt (runs 1, 2); run 3 has i-f1 gone
            self.assertEqual(out.getvalue().count("RELEASE BLOCKED: would release i-f1"), 2)
            self.assertIn("RELEASE BLOCKED: would release i-f1",
                          (root / "era2" / "spare" / "margin-watch.log").read_text())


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


class RehearsalNeverReleased(unittest.TestCase):
    """Gate 5 (overseer ruling 8): exactly jh-era2-rehearse-g5 is never a release candidate; near names and every other
    era2 box still are, and the old NEVER rule (name or name-*) is unchanged."""

    def test_is_era2_exact_only(self):
        self.assertFalse(W.is_era2("jh-era2-rehearse-g5"))
        for near in ("jh-era2-rehearse-g5x", "jh-era2-rehearse-g5-2", "jh-era2-rehearse-g", "jh-era2-rehearse",
                     "jh-era2-rehearse-g50", "jh-era2-rehearse-g5-"):
            self.assertTrue(W.is_era2(near), near)
        self.assertTrue(W.is_era2("jh-era2-pool"))

    def test_old_never_semantics_unchanged(self):
        self.assertEqual(W.NEVER, ("jh-l1", "jh-night", "jh-mj", "jh-parity"))
        for c in ("jh-l1", "jh-night", "jh-mj", "jh-parity", "jh-l1-x", "jh-night-2", None, "", "jh-era2"):
            self.assertFalse(W.is_era2(c), c)

    def test_no_candidate_in_any_market(self):
        st = fleet(60, extra=[era2("i-g5a", "jh-era2-rehearse-g5", lifecycle="spot"),
                              era2("i-g5b", "jh-era2-rehearse-g5", lifecycle="on-demand"),
                              era2("i-g5c", "jh-era2-rehearse-g5", region="us-west-2", lifecycle="spot")])
        for region in ("us-east-2", "us-west-2", "us-east-1"):
            for market in ("spot", "on-demand"):
                ids = [b["id"] for b in W.candidates(st, [], region, market, NOW, allow_final=True)]
                self.assertFalse([i for i in ids if i.startswith("i-g5")], (region, market, ids))
        self.assertIn("i-sp1", [b["id"] for b in W.candidates(st, [], "us-east-2", "spot", NOW)])

    def test_near_names_are_still_candidates(self):
        st = fleet(60, extra=[era2("i-nx", "jh-era2-rehearse-g5x", lifecycle="spot"),
                              era2("i-n2", "jh-era2-rehearse-g5-2", lifecycle="spot")])
        ids = [b["id"] for b in W.candidates(st, [], "us-east-2", "spot", NOW)]
        self.assertIn("i-nx", ids)
        self.assertIn("i-n2", ids)


class WhoseEvidence(unittest.TestCase):
    """Dec 7 2026 (L13 -> L14 freeze): lineage 13 had ended (ended.json Dec 5) with the driver stopped, and every run
    still read `lineage 13 at 0 of 210 (floor 110); top-up blocked (... shortfall 40)` from lineage 13's last warm-pool
    attempt (Dec 4 22:34Z) and `final tripwire TRIP`: any running Era-2 spot box would have been released."""

    def iso(self, t):
        import time as _t
        return _t.strftime("%Y-%m-%dT%H:%M:%SZ", _t.gmtime(t))

    def run_dir(self, root, n, files=(), last_up=None, kind_up=None):
        import json
        r = root / "runs" / f"lineage-{n}"
        r.mkdir(parents=True, exist_ok=True)
        for f in files:
            (r / f).write_text("{}" if f.endswith(".json") else "x")
        if last_up is not None or kind_up:
            (r / "driver.json").write_text(json.dumps({"warm": {**({"last_up": last_up} if last_up else {}),
                                                                 "kind_up": kind_up or {}}}))
        return r

    def test_phase(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            r = self.run_dir(root, 13, ("ADOPTION-RULE.md", "lineage.log"), last_up=self.iso(NOW - 60))
            self.assertEqual(W.lineage_phase(r, NOW)[0], "started")
            (r / "ended.json").write_text('{"ended_at": "2026-12-05T08:19:46Z"}')
            ph, why = W.lineage_phase(r, NOW)
            self.assertEqual(ph, "ended")
            self.assertIn("2026-12-05T08:19:46Z", why)
            f = self.run_dir(root, 14, ("ADOPTION-RULE.md", "freeze.log"))          # frozen, driver not started yet
            self.assertEqual(W.lineage_phase(f, NOW)[0], "not-started")
            (f / "lineage.log").write_text("x")                                      # started (evidence: part D)
            self.assertEqual(W.lineage_phase(f, NOW)[0], "started")

    def main_once(self, root, live=0, final_state=None):
        import io, json, contextlib, time as _t
        st = fleet(live, extra=[era2("i-g5", "jh-era2-rehearse", region="us-east-1", lifecycle="spot")] +
                   ([era2("i-fin2", "jh-era2-final", region="us-east-1", state=final_state)] if final_state else []))
        st["ts"] = _t.time() - 30
        (root / "fleet").mkdir(exist_ok=True)
        (root / "era2").mkdir(exist_ok=True)
        (root / "fleet" / "status.json").write_text(json.dumps(st))
        (root / "fleet" / "warm.log").write_text(block(shortfall=40, od=(), spot=("us-east-1",)))   # spot refused
        (root / "era2" / "bookings.json").write_text(json.dumps({"bookings": []}))
        old, orig = W.DATA, (W.fleet_terminate, W.aws, W.terminate_final)
        W.DATA, calls = root, []
        W.fleet_terminate = lambda box, log: calls.append(("fleet-down", box)) or "started"
        W.aws = lambda *a, **k: calls.append(a[:2]) or {"Reservations": [{"Instances": [{"Tags": [
            {"Key": "exowatt:controller", "Value": "jane-hegemon"}, {"Key": "exowatt:lane-pool", "Value": "jh-era2-x"}],
            "State": {"Name": "running"}}]}]}
        W.terminate_final = lambda box: calls.append(("final", box["id"])) or "final sent"
        try:
            with contextlib.redirect_stdout(io.StringIO()) as out:
                W.main([])
        finally:
            W.DATA = old
            W.fleet_terminate, W.aws, W.terminate_final = orig
        return calls, out.getvalue()

    def test_ended_lineage_no_release_no_trip(self):
        import json
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            r = self.run_dir(root, 13, ("ADOPTION-RULE.md", "lineage.log", "ended.json"),
                             last_up=self.iso(__import__("time").time() - 60))
            (r / "capacity.json").write_text(json.dumps({"od_floor": 210, "lanes_target": 210}))
            calls, out = self.main_once(root, final_state="stopped")
            self.assertEqual(calls, [])
            self.assertIn("lineage-first [wait]", out)
            self.assertIn("not lineage 13's evidence: lineage-13 ended", out)
            self.assertIn("final tripwire ok: no margin to keep", out)

    def test_frozen_successor_keeps_the_tripwire_but_releases_nothing(self):
        import json
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            r = self.run_dir(root, 13, ("ADOPTION-RULE.md", "lineage.log", "ended.json"))
            (r / "capacity.json").write_text(json.dumps({"od_floor": 210, "lanes_target": 210}))
            self.run_dir(root, 14, ("ADOPTION-RULE.md",))
            calls, out = self.main_once(root, final_state="running")
            self.assertNotIn(("fleet-down", "i-g5"), calls)
            self.assertEqual([c for c in calls if c[0] == "fleet-down"], [])
            self.assertIn(("final", "i-fin2"), calls)                               # D102 point 5 unchanged
            self.assertIn("lineage-14 has not started", out)

    def test_started_lineage_with_its_own_fresh_attempt_still_releases(self):
        import json
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            r = self.run_dir(root, 14, ("ADOPTION-RULE.md",))
            (r / "capacity.json").write_text(json.dumps({"od_floor": 110, "lanes_target": 132}))
            started_with_fresh_warm(r)
            calls, out = self.main_once(root)
            self.assertEqual([c for c in calls if c[0] == "fleet-down"], [])               # v4 part E: logged only
            self.assertIn("RELEASE BLOCKED: would release i-g5", out)
            # the same run with the attempt 2 h old: none
            started_with_fresh_warm(r, age_s=2 * 3600)
            shutil = __import__("shutil")
            shutil.rmtree(root / "era2" / "spare")
            calls, out = self.main_once(root)
            self.assertEqual([c for c in calls if c[0] == "fleet-down"], [])
            self.assertIn("last warm-pool attempt was 120 min ago", out)


class AttemptBoundEvidence(unittest.TestCase):
    """astra2 HOLD on 02 v2 (3bd5f153), part D: a mocked dry run emitted TWO would-releases from a 48 h old shared
    fleet/warm.log while lineage 14's own 60 s old driver result said its unit FAILED TO START. A release needs
    lineage N's own fresh, completed attempt (driver.json warm.last_up + warm.result), bound to the last block."""

    N = 14
    FAIL = "jh-warm-lineage-14 failed to start: Failed to start transient service unit: Unit jh-warm-lineage-14.service already exists."

    def iso(self, t):
        import time as _t
        return _t.strftime("%Y-%m-%dT%H:%M:%SZ", _t.gmtime(t))

    def dry(self, log_age_s=30, drv_age_s=60, result=None, planned=80, warm_text=None, extra=None, kind_only=False,
            log_future_s=0):
        """One `--dry-run` of the watch for lineage 14 at 0 live lanes (below any floor: up to two releases), a
        us-east-1 spot refusal in the last warm.log block and two releasable Era-2 spot boxes there."""
        import io, json, contextlib, os as _os, time as _t
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            run = root / "runs" / f"lineage-{self.N}"
            for sub in ("fleet", "era2"):
                (root / sub).mkdir()
            run.mkdir(parents=True)
            (run / "ADOPTION-RULE.md").write_text("x")
            (run / "lineage.log").write_text("x\n")
            (run / "capacity.json").write_text(json.dumps({"od_floor": 110, "lanes_target": 132}))
            now = _t.time()
            w = {} if kind_only else {"last_up": self.iso(now - drv_age_s),
                                      "result": f"started jh-warm-lineage-{self.N}" if result is None else result,
                                      "planned": planned, "short": True}
            if kind_only:
                w["kind_up"] = {"6000": self.iso(now - drv_age_s)}
            (run / "driver.json").write_text(json.dumps({"warm": {**w, **(extra or {})}}))
            st = fleet(0, extra=[era2("i-pa", "jh-era2-pool", region="us-east-1", lifecycle="spot"),
                                 era2("i-pb", "jh-era2-pool6k", region="us-east-1", lifecycle="spot")])
            st["ts"] = now - 30
            (root / "fleet" / "status.json").write_text(json.dumps(st))
            wl = root / "fleet" / "warm.log"
            wl.write_text(block(shortfall=40, od=(), spot=("us-east-1",)) if warm_text is None else warm_text)
            mt = now - log_age_s + log_future_s
            _os.utime(wl, (mt, mt))
            (root / "era2" / "bookings.json").write_text(json.dumps({"bookings": []}))
            old, orig = W.DATA, (W.fleet_terminate, W.aws, W.terminate_final)
            W.DATA, calls = root, []
            W.fleet_terminate = W.aws = W.terminate_final = lambda *a, **k: calls.append(a)
            try:
                with contextlib.redirect_stdout(io.StringIO()) as out:
                    W.main(["--dry-run"])
            finally:
                W.DATA = old
                W.fleet_terminate, W.aws, W.terminate_final = orig
            self.assertEqual(calls, [])
            self.assertFalse((root / "era2" / "spare").exists())
            text = out.getvalue()
            return text.count("DRY RUN: would release"), text

    def test_astra2_repro_failed_to_start_and_48h_old_log_no_release(self):
        n, out = self.dry(log_age_s=48 * 3600, drv_age_s=60, result=self.FAIL)
        self.assertEqual(n, 0, out)
        self.assertIn("did not start jh-warm-lineage-14", out)

    def test_48h_old_shared_log_with_a_started_attempt_no_release(self):
        n, out = self.dry(log_age_s=48 * 3600, drv_age_s=60)
        self.assertEqual(n, 0, out)
        self.assertIn("an older attempt's, not this one's", out)

    def test_failed_to_start_with_a_fresh_log_no_release(self):
        n, out = self.dry(log_age_s=10, drv_age_s=60, result=self.FAIL)
        self.assertEqual(n, 0, out)

    def test_another_lineages_unit_no_release(self):
        n, out = self.dry(result="started jh-warm-lineage-13")
        self.assertEqual(n, 0, out)
        self.assertIn("did not start jh-warm-lineage-14", out)

    def test_incomplete_attempt_no_release(self):
        txt = block(shortfall=40, od=(), spot=("us-east-1",)) + "action  box  region\n------  ---  ------\n"
        n, out = self.dry(warm_text=txt)
        self.assertEqual(n, 0, out)
        self.assertIn("does not end with a completed `up:` block", out)
        n, out = self.dry(warm_text="action  box  region\n")                  # no `up:` line at all
        self.assertEqual(n, 0, out)

    def test_future_timestamps_fail(self):
        n, out = self.dry(drv_age_s=-300)                                        # driver last_up 5 min ahead
        self.assertEqual(n, 0, out)
        self.assertIn("is in the future", out)
        n, out = self.dry(log_age_s=0, log_future_s=600)                         # warm.log mtime 10 min ahead
        self.assertEqual(n, 0, out)
        self.assertIn("written in the future", out)

    def test_stale_attempt_no_release(self):
        n, out = self.dry(log_age_s=30, drv_age_s=W.WARM_FRESH_S + 60)
        self.assertEqual(n, 0, out)
        self.assertIn("min ago (> 90)", out)

    def test_lanes_of_another_attempt_no_release(self):
        n, out = self.dry(planned=132)                                           # the block wanted 80
        self.assertEqual(n, 0, out)
        self.assertIn("asked 132", out)
        n, out = self.dry(planned=132, extra={"up_to": 80})                      # up_to is the lanes asked
        self.assertEqual(n, 0, out)                                               # v4 part E: logged only
        self.assertEqual(out.count("RELEASE BLOCKED: would release"), 2, out)

    def test_kind_restore_alone_is_never_release_evidence(self):
        n, out = self.dry(kind_only=True)
        self.assertEqual(n, 0, out)
        self.assertIn("records no warm-pool attempt", out)

    def test_own_fresh_completed_attempt_is_logged_not_released(self):
        """v3 released 2 here; v4 part E (release block): the same 2 are only logged as would-releases."""
        n, out = self.dry(log_age_s=20, drv_age_s=60)
        self.assertEqual(n, 0, out)
        self.assertEqual(out.count("RELEASE BLOCKED: would release"), 2, out)
        self.assertIn("lineage-first [below-floor]", out)

    def test_attempt_evidence_pure(self):
        import os as _os
        with tempfile.TemporaryDirectory() as d:
            wl = Path(d) / "warm.log"
            wl.write_text(block(shortfall=4, od=(), spot=("us-east-1",)))
            _os.utime(wl, (NOW - 30, NOW - 30))
            warm = W.parse_warm(wl.read_text())
            drv = {"warm": {"last_up": self.iso(NOW - 60), "result": "started jh-warm-lineage-14", "planned": 80}}
            self.assertTrue(W.attempt_evidence(14, drv, wl, warm, NOW)[0])
            self.assertFalse(W.attempt_evidence(13, drv, wl, warm, NOW)[0])       # bound to the lineage
            self.assertFalse(W.attempt_evidence(14, {}, wl, warm, NOW)[0])
            self.assertFalse(W.attempt_evidence(14, drv, Path(d) / "absent.log", warm, NOW)[0])
            self.assertFalse(W.attempt_evidence(14, drv, wl, {**warm, "complete": False}, NOW)[0])
            self.assertTrue(W.attempt_evidence(14, drv, wl, warm, NOW - 30)[0])    # mtime == now: ok
            self.assertFalse(W.attempt_evidence(14, drv, wl, warm, NOW - 31)[0])   # mtime after now: future


class PinnedBoundaries(unittest.TestCase):
    """The D102 point 5 tripwire is L13's legacy rule, unchanged (overseer correction citing astra fa6b220e;
    docs/decisions/index.md l. 6473-6477: "releases that box at once if lineage 8's live lanes fall under floor + 6
    or a replacement launch of the lineage is refused for quota"). These tests pin the observed boundaries in code."""

    CAP = {"od_floor": 110, "lanes_target": 210}

    def test_no_quota_tripwire_trips_at_115_and_not_at_116(self):
        for live, want in ((0, True), (109, True), (110, True), (115, True), (116, False), (117, False), (210, False)):
            with self.subTest(live=live):
                trip, why = W.decide(fleet(live), self.CAP, "", "", NOW, lineage=14)
                self.assertEqual(trip, want, why)
                self.assertEqual(W.live_lanes(fleet(live)), live)
        self.assertIn("115 < floor 110 + 6", W.decide(fleet(115), self.CAP, "", "", NOW, lineage=14)[1])
        self.assertIn("116 >= floor 110 + 6", W.decide(fleet(116), self.CAP, "", "", NOW, lineage=14)[1])

    def test_quota_code_trips_above_the_margin(self):
        q = "[21:40:01Z]   us-east-1b g7.8xlarge: VcpuLimitExceeded (quota) x\n"
        for live in (116, 210):
            with self.subTest(live=live):
                trip, why = W.decide(fleet(live), self.CAP, q, "", NOW, lineage=14)
                self.assertTrue(trip)
                self.assertIn("refused for quota", why)

    def test_release_shortness_boundaries(self):
        """plan(): with a blocked top-up, below-floor (two boxes) at live <= 109, near-floor (one box) at 110..115,
        nothing (a note only) from 116."""
        warm = {"found": True, "blocked": True, "result": "no headroom", "shortfall": 40, "od_refused": [],
                "spot_refused": ["us-east-1"], "quota": [], "sig": "s"}
        extra = [era2(f"i-p{k}", "jh-era2-pool", region="us-east-1", lifecycle="spot") for k in range(3)]
        for live, branch, n in ((109, "below-floor", 2), (110, "near-floor", 1), (115, "near-floor", 1),
                                (116, "note", 0)):
            with self.subTest(live=live):
                p = W.plan(fleet(live, extra=extra), self.CAP, warm, [], {}, NOW, lineage=14)
                self.assertEqual((p["branch"], len(p["releases"])), (branch, n), p["msg"])
        p = W.plan(fleet(115, extra=extra), self.CAP, {**warm, "blocked": False}, [], {}, NOW, lineage=14)
        self.assertEqual((p["branch"], p["releases"]), ("wait", []))

    def test_topup_shortfall_boundary(self):
        """parse_warm(): a no-headroom block is 'blocked' from shortfall 1; shortfall 0 is not (no quota code)."""
        self.assertFalse(W.parse_warm(block(shortfall=0, od=(), spot=("us-east-1",)))["blocked"])
        self.assertTrue(W.parse_warm(block(shortfall=1, od=(), spot=("us-east-1",)))["blocked"])
        self.assertTrue(W.parse_warm(block(shortfall=0, od=(), spot=(), result="ok",
                                           quota="  us-east-1b g7.8xlarge: VcpuLimitExceeded x\n"))["blocked"])


class ReleaseBlockAmbiguousSharedLog(unittest.TestCase):
    """astra r3 HOLD on 02 v3 (073086c3): fleet/warm.log is written by BOTH scripts/lineages.py warm_up (the ordinary
    top-up) and warm_up_types (a GPU-kind restore, total lanes_now + missing * per, which can equal the ordinary
    target). Astra's dry fixture at target 210: the lineage's own ordinary top-up ends `ok` (0 releases), then a
    DIFFERENT, newer GPU-kind restore's 210-lane refusal is appended with a newer warm.kind_up: v3 gave 2
    would-releases, attributed to the ordinary dispatch. Overseer ruling (Dec 7): for L14 the watch makes NO ordinary
    release unless a same-attempt completion record exists, and warm.log cannot carry one without a driver change
    (none allowed): the watch only LOGS "would release ..." and does nothing. decide() and parts C (ended) and the
    frozen/unstarted legacy rule are unchanged."""

    N = 14
    ORDINARY_OK = ("action  box  region\n\nlanes wanted 210, existing 0, planned 210, shortfall 0\nup: ok\n")
    KIND_REFUSED = ("action  box  region\n"
                    "skip-start  i-0aaa0  us-east-1  g7.8xlarge  spot   -  -  -  no G spot headroom in us-east-1\n"
                    "\nlanes wanted 210, existing 0, planned 0, shortfall 40\nup: no headroom\n")

    def iso(self, t):
        import time as _t
        return _t.strftime("%Y-%m-%dT%H:%M:%SZ", _t.gmtime(t))

    def run_watch(self, warm_text, kind_up_age_s=None, live_mode=False, final=False):
        import io, json, contextlib, os as _os, time as _t
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            run = root / "runs" / f"lineage-{self.N}"
            for sub in ("fleet", "era2"):
                (root / sub).mkdir()
            run.mkdir(parents=True)
            (run / "ADOPTION-RULE.md").write_text("x")
            (run / "lineage.log").write_text("x\n")
            (run / "capacity.json").write_text(json.dumps({"od_floor": 110, "lanes_target": 210}))
            now = _t.time()
            w = {"last_up": self.iso(now - 60), "result": f"started jh-warm-lineage-{self.N}", "planned": 210,
                 "short": True}
            if kind_up_age_s is not None:
                w["kind_up"] = {"6000": self.iso(now - kind_up_age_s)}
            (run / "driver.json").write_text(json.dumps({"warm": w}))
            st = fleet(0, extra=[era2("i-pa", "jh-era2-pool", region="us-east-1", lifecycle="spot"),
                                 era2("i-pb", "jh-era2-pool6k", region="us-east-1", lifecycle="spot")]
                       + ([era2("i-fin2", "jh-era2-final", region="us-east-1")] if final else []))
            st["ts"] = now - 30
            (root / "fleet" / "status.json").write_text(json.dumps(st))
            wl = root / "fleet" / "warm.log"
            wl.write_text(warm_text)
            _os.utime(wl, (now - 10, now - 10))
            bks = [{**bk("i-pa", False, 2, start=now - 60), "expiry": now + 600, "worker": "era2-pool"}]
            (root / "era2" / "bookings.json").write_text(json.dumps({"bookings": bks}))
            old, orig = W.DATA, (W.fleet_terminate, W.aws, W.terminate_final)
            W.DATA, calls = root, []
            W.fleet_terminate = lambda box, log: calls.append(("fleet-down", box)) or "started"
            W.aws = lambda *a, **k: calls.append(a[:2]) or {"Reservations": [{"Instances": [{"Tags": [
                {"Key": "exowatt:controller", "Value": "jane-hegemon"},
                {"Key": "exowatt:lane-pool", "Value": "jh-era2-pool"}], "State": {"Name": "running"}}]}]}
            W.terminate_final = lambda box: calls.append(("final", box["id"])) or "final sent"
            try:
                with contextlib.redirect_stdout(io.StringIO()) as out:
                    W.main([] if live_mode else ["--dry-run"])
            finally:
                W.DATA = old
                W.fleet_terminate, W.aws, W.terminate_final = orig
            share = (root / "era2" / "box-share.txt")
            files = {"share": share.read_text() if share.exists() else "",
                     "bookings": json.loads((root / "era2" / "bookings.json").read_text()),
                     "hold": (root / "fleet" / "lineage-hold.json").exists(),
                     "state": json.loads((root / "era2" / "spare" / "margin-watch.json").read_text())
                     if (root / "era2" / "spare" / "margin-watch.json").exists() else {},
                     "log": (root / "era2" / "spare" / "margin-watch.log").read_text()
                     if (root / "era2" / "spare" / "margin-watch.log").exists() else ""}
            text = out.getvalue()
            releases = text.count("DRY RUN: would release") + sum(1 for c in calls if c[0] == "fleet-down")
            return releases, text, calls, files

    def test_own_ordinary_topup_ok_gives_no_release(self):
        n, out, calls, _ = self.run_watch(self.ORDINARY_OK)
        self.assertEqual(n, 0, out)
        self.assertNotIn("would release", out)

    def test_astra_repro_newer_kind_restore_refusal_gives_no_release(self):
        """The r3 fixture: own ordinary 210 top-up `ok`, THEN a newer GPU-kind 210-lane refusal + newer kind_up."""
        n, out, calls, _ = self.run_watch(self.ORDINARY_OK + self.KIND_REFUSED, kind_up_age_s=20)
        self.assertEqual(n, 0, out)
        self.assertIn("would release i-p", out)                 # logged only
        self.assertIn("RELEASE BLOCKED", out)
        self.assertEqual([c for c in calls if c[0] == "fleet-down"], [])

    def test_astra_repro_live_mode_does_nothing_but_log(self):
        """Live (no --dry-run): no terminate, no booking ended, no hold, no RELEASED line, no release gate state; the
        would-release line goes to the watch's own log."""
        n, out, calls, f = self.run_watch(self.ORDINARY_OK + self.KIND_REFUSED, kind_up_age_s=20, live_mode=True)
        self.assertEqual(n, 0, out)
        self.assertEqual([c for c in calls if c[0] != "final"], [])
        self.assertEqual([b["box"] for b in f["bookings"]["bookings"]], ["i-pa"])
        self.assertNotIn("ended", f["bookings"])
        self.assertFalse(f["hold"])
        self.assertNotIn("RELEASED FOR THE LINEAGE", f["share"])
        self.assertNotIn("last_release", f["state"])
        self.assertNotIn("pending_holds", f["state"])
        self.assertIn("would release i-p", f["log"])

    def test_even_an_unambiguous_own_refusal_is_logged_not_released(self):
        """The block branch: no same-attempt completion record exists (warm.log cannot carry one without a driver
        change), so even the lineage's own fresh refusal with no later write is only logged."""
        n, out, calls, _ = self.run_watch(self.KIND_REFUSED.replace("planned 0", "planned 210"))
        self.assertEqual(n, 0, out)
        self.assertIn("would release i-p", out)

    def test_tripwire_unchanged_by_the_block(self):
        """decide() (D102 point 5) still terminates jh-era2-final below floor + 6 in a live run; only ordinary
        releases are blocked."""
        n, out, calls, _ = self.run_watch(self.ORDINARY_OK + self.KIND_REFUSED, kind_up_age_s=20, live_mode=True,
                                          final=True)
        self.assertEqual(n, 0, out)
        self.assertIn(("final", "i-fin2"), calls)
        self.assertIn("final tripwire TRIP: lineage 14 live lanes 0 < floor 110 + 6", out)
