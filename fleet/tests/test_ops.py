import json
import os
import re
import unittest

from fleet import aws, cli, config, ops, plan, state
from fleet.tests.fakes import FleetTest, inst, probe_out


class QuotaPlanTest(FleetTest):
    def test_over_limit_reads_zero_and_margin_applies(self):
        # 160 vCPU of on-demand G running in us-east-1 against a 128 quota
        for n in range(5):
            self.aws.add("us-east-1", inst(f"vla-bench-{n}", "us-east-1", tags={"owner": "operator"}))
        # 232 of 256 spot G used in us-east-1 (CloudWatch), margin 32 → 0
        self.aws.cw[("us-east-1", "G/Spot")] = 232
        rows = {(r["region"], r["class"], r["market"]): r for r in ops.quota_rows()}
        od = rows[("us-east-1", "G", "on-demand")]
        self.assertTrue(od["over_limit"])
        self.assertEqual(od["used"], 160)
        self.assertEqual(od["headroom"], 0)
        self.assertEqual(rows[("us-east-1", "G", "spot")]["headroom"], 0)
        self.assertEqual(rows[("us-east-2", "G", "spot")]["headroom"], 256)
        self.assertEqual(rows[("us-west-2", "G", "on-demand")]["headroom"], 0)
        self.assertEqual(rows[("us-east-1", "G", "spot")]["margin"], 32)

    def test_plan_skips_full_us_east_1_and_walks_cheapest_az(self):
        self.aws.cw[("us-east-1", "G/Spot")] = 232
        self.aws.prices["us-east-2"] = [("us-east-2a", "g7.8xlarge", 1.9), ("us-east-2c", "g7.8xlarge", 1.8)]
        p = ops.build_plan(4, 1)
        launches = [i for i in p["items"] if i["action"] == "launch"]
        self.assertEqual(len(launches), 1)
        self.assertEqual((launches[0]["region"], launches[0]["type"], launches[0]["market"]),
                         ("us-east-2", "g7.8xlarge", "spot"))
        self.assertEqual(launches[0]["azs"][:2], ["us-east-2c", "us-east-2a"])
        self.assertEqual(launches[0]["lanes"], 6)          # Jane cap on g7.8xlarge
        self.assertEqual(p["shortfall"], 0)
        self.assertEqual(p["est_usd"], 1.8)

    def test_launch_types_file_restricts_a_campaigns_ladder(self):
        """D114: $FLEET_DIR/launch-types.json {campaign: [types]} limits the ladder of that campaign only (no --type)."""
        from unittest import mock
        seen = []
        real = plan.make_plan

        def spy(lanes, hours, own, head, spot, regions, types, *a, **k):
            seen.append(list(types))
            return real(lanes, hours, own, head, spot, regions, types, *a, **k)
        with mock.patch.object(ops.planner, "make_plan", spy):
            ops.build_plan(4, 1, campaign="jh-l1")
            self.assertEqual(seen[-1], config.LAUNCH_TYPES)                       # no file: the ladder as before
            with open(os.path.join(self.tmp, "launch-types.json"), "w") as f:
                json.dump({"jh-l1": ["g7.8xlarge", "c7i.8xlarge"]}, f)
            ops.build_plan(4, 1, campaign="jh-l1")
            self.assertEqual(seen[-1], ["g7.8xlarge"])                            # never a g7e (RTX PRO 6000) rung
            ops.build_plan(4, 1, campaign="jh-era2-x")
            self.assertEqual(seen[-1], config.LAUNCH_TYPES)                       # other campaigns unchanged
            ops.build_plan(4, 1, campaign="jh-l1", types=["g7e.4xlarge"])
            self.assertEqual(seen[-1], ["g7e.4xlarge"])                           # an explicit --type wins
            with open(os.path.join(self.tmp, "launch-types.json"), "w") as f:
                f.write("{not json")
            ops.build_plan(4, 1, campaign="jh-l1")
            self.assertEqual(seen[-1], config.LAUNCH_TYPES)                       # unreadable: as before

    def test_lanes_per_box(self):
        self.assertEqual(config.lanes_for("g7e.4xlarge"), 4)
        self.assertEqual(config.lanes_for("g7.8xlarge"), 6)
        self.assertEqual(config.lanes_for("g7e.12xlarge"), 12)

    def test_plan_restarts_own_stopped_first_and_respects_headroom(self):
        own = [{"id": "i-own", "state": "stopped", "region": "us-east-2", "type": "g7.8xlarge",
                "lifecycle": "spot", "az": "us-east-2a", "vcpu": 32, "name": "jh-x-1"}]
        head = {("us-east-2", "G", "spot"): 64, ("us-west-2", "G", "spot"): 32}
        p = plan.make_plan(14, 2, own, head, {}, ["us-east-2", "us-west-2"], ["g7.8xlarge"])
        acts = [(i["action"], i["region"]) for i in p["items"]]
        self.assertEqual(acts, [("start", "us-east-2"), ("launch", "us-east-2"), ("launch", "us-west-2")])
        self.assertEqual(p["shortfall"], 0)
        p = plan.make_plan(40, 2, own, head, {}, ["us-east-2", "us-west-2"], ["g7.8xlarge"])
        self.assertEqual(p["shortfall"], 40 - 18)          # refuses to plan beyond headroom

    def test_an_explicit_type_restores_that_type_only(self):
        """D122 addendum item 2 (the warm pool restoring a GPU kind: `fleet up --type g7e.4xlarge`): a stopped box of
        another type is not started and a guest box's spare lanes are not used for it; without only_types as before."""
        own = [{"id": "i-45", "state": "stopped", "region": "us-east-2", "type": "g7.8xlarge", "lifecycle": "spot",
                "az": "us-east-2a", "vcpu": 32, "name": "jh-x-1"},
               {"id": "i-60", "state": "running", "region": "us-east-2", "type": "g7e.4xlarge", "lifecycle": "spot",
                "az": "us-east-2b", "vcpu": 16, "name": "jh-x-2", "lanes": 4}]
        head = {("us-east-2", "G", "spot"): 64}
        guests = [{"name": "shared", "region": "us-east-2", "lanes_free": 6}]
        p = plan.make_plan(8, 2, own, head, {}, ["us-east-2"], ["g7e.4xlarge"], guests=guests, only_types=["g7e.4xlarge"])
        self.assertEqual([(i["action"], i["type"]) for i in p["items"]], [("launch", "g7e.4xlarge")])
        p = plan.make_plan(8, 2, own, head, {}, ["us-east-2"], ["g7e.4xlarge"], guests=guests)
        self.assertEqual([i["action"] for i in p["items"]], ["guest"])   # before: a guest's spare lanes took the need

    def test_plan_restarts_cheapest_per_lane_first_and_honours_region(self):
        own = [{"id": f"i-{r}", "state": "stopped", "region": r, "type": "g7.8xlarge", "lifecycle": "spot",
                "az": f"{r}c", "vcpu": 32, "name": f"jh-{r}"} for r in ("us-east-1", "us-east-2", "us-west-2")]
        head = {(r, "G", "spot"): 64 for r in ("us-east-1", "us-east-2", "us-west-2")}
        spot = {"us-east-2": {("us-east-2c", "g7.8xlarge"): 1.84}, "us-west-2": {("us-west-2c", "g7.8xlarge"): 0.69},
                "us-east-1": {("us-east-1c", "g7.8xlarge"): 0.72}}
        p = plan.make_plan(12, 2, own, head, spot, ["us-east-1", "us-east-2", "us-west-2"], ["g7.8xlarge"])
        self.assertEqual([i["id"] for i in p["items"] if i["action"] == "start"], ["i-us-west-2", "i-us-east-1"])
        p = plan.make_plan(18, 2, own, head, spot, ["us-west-2", "us-east-1"], ["g7.8xlarge"])
        self.assertNotIn("i-us-east-2", [i.get("id") for i in p["items"]])   # --region leaves the us-east-2 box stopped

    def test_on_demand_fill_capped_per_hour_cheapest_per_lane_in_its_regions(self):
        """D64: spot first; then on-demand only in us-east-1/us-east-2, cheapest per lane first, the campaign's on-demand
        boxes (running ones included) within the $/h cap; never past the quota headroom."""
        head = {("us-east-1", "G", "spot"): 32, ("us-east-1", "G", "on-demand"): 56,
                ("us-east-2", "G", "on-demand"): 64, ("us-west-2", "G", "on-demand"): 64}
        spot = {"us-east-1": {("us-east-1d", "g7.8xlarge"): 0.69}}
        regs = ["us-east-1", "us-east-2", "us-west-2"]
        p = plan.make_plan(36, 4, [], head, spot, regs, None, True, od_usd_h_cap=15.0, od_regions=["us-east-1", "us-east-2"])
        acts = [(i["region"], i["type"], i["market"]) for i in p["items"] if i["action"] == "launch"]
        self.assertEqual(acts[0], ("us-east-1", "g7.8xlarge", "spot"))
        od = [a for a in acts if a[2] == "on-demand"]
        self.assertEqual(od, [("us-east-1", "g7.8xlarge", "on-demand"), ("us-east-2", "g7.8xlarge", "on-demand"),
                              ("us-east-2", "g7.8xlarge", "on-demand")])     # 3 x [cost] = [cost] <= [cost]; a 4th would not fit
        self.assertEqual((p["lanes_on_demand_planned"], p["od_usd_h"]), (18, 12.258))
        self.assertNotIn("us-west-2", {a[0] for a in od})
        own = [{"id": "i-od", "state": "running", "region": "us-east-2", "type": "g7.8xlarge", "lifecycle": "on-demand",
                "lanes": 6, "vcpu": 32}]                                  # one already running counts against the cap
        p = plan.make_plan(36, 4, own, head, spot, regs, None, True, od_usd_h_cap=15.0, od_regions=["us-east-1", "us-east-2"])
        self.assertEqual(sum(1 for i in p["items"] if i.get("market") == "on-demand"), 2)
        p = plan.make_plan(36, 4, [], head, spot, regs, None, True)            # no cap: as before (region then type)
        self.assertNotIn("od_usd_h", p)
        self.assertEqual([(i["region"], i["type"]) for i in p["items"] if i.get("market") == "on-demand"][:2],
                         [("us-east-1", "g7.8xlarge"), ("us-east-1", "g7e.4xlarge")])
        stopped = [{"id": "i-sod", "state": "stopped", "region": "us-east-2", "type": "g7.8xlarge", "lifecycle": "on-demand",
                    "vcpu": 32, "az": "us-east-2a"}]
        p = plan.make_plan(6, 4, stopped, head, {}, regs, None, True, od_usd_h_cap=3.0)
        self.assertEqual([(i["action"], i["market"]) for i in p["items"]],
                         [("skip-start", "on-demand"), ("launch", "spot")])  # a restart over the cap is skipped too
        with self.assertRaises(ops.Refused):
            ops.build_plan(6, 1, od_usd_h_cap=15.0)                           # the cap needs --on-demand-ok

    def test_on_demand_fill_without_a_dollar_cap(self):
        """D101: the fill's regions and lane-price order without any $/h cap: on-demand up to the quota headroom."""
        head = {("us-east-1", "G", "spot"): 32, ("us-east-1", "G", "on-demand"): 56,
                ("us-east-2", "G", "on-demand"): 64, ("us-west-2", "G", "on-demand"): 64}
        spot = {"us-east-1": {("us-east-1d", "g7.8xlarge"): 0.69}}
        regs = ["us-east-1", "us-east-2", "us-west-2"]
        p = plan.make_plan(36, 4, [], head, spot, regs, None, True, od_regions=["us-east-1", "us-east-2"])
        od = [(i["region"], i["type"]) for i in p["items"] if i.get("market") == "on-demand"]
        self.assertEqual(len(od), 4)                    # the [cost] cap allowed 3; now only the quota headroom binds
        self.assertNotIn("us-west-2", {r for r, _ in od})
        self.assertNotIn("od_usd_h_cap", p)
        self.assertEqual((p["lanes_on_demand_planned"], p["shortfall"]), (22, 8))   # 8 short: quota, not dollars

    def test_plan_counts_existing_running_lanes(self):
        own = [{"id": "i-own", "state": "running", "region": "us-east-2", "type": "g7e.4xlarge",
                "lifecycle": "spot", "lanes": 4, "vcpu": 16}]
        p = plan.make_plan(4, 1, own, {("us-east-2", "G", "spot"): 64}, {}, ["us-east-2"])
        self.assertEqual(p["items"], [])


class UpTest(FleetTest):
    def up(self, **kw):
        a = dict(campaign="smoke", lanes=4, hours=1, max_usd=5, approve=True, regions=["us-east-2"],
                 types=["g7e.4xlarge"], spot_type="one-time")
        a.update(kw)
        return ops.cmd_up(**a)

    def test_refusals(self):
        with self.assertRaises(ops.Refused):
            self.up(approve=False)
        with self.assertRaises(ops.Refused):
            self.up(max_usd=0)
        with self.assertRaises(ops.Refused):
            self.up(max_usd=0.5)                       # plan costs more than the cap
        with self.assertRaises(ops.Refused):
            self.up(campaign="Bad Name!")
        self.aws.account = "999999999999"
        with self.assertRaises(ops.Refused):
            self.up()
        self.assertEqual(self.aws.ops("run-instances"), [])

    def test_launch_tags_imds_token_and_gate(self):
        r = self.up()
        self.assertEqual(r["result"], "ok", r)
        (call,) = self.aws.ops("run-instances")
        req = json.loads(call[2][call[2].index("--cli-input-json") + 1])
        specs = {s["ResourceType"]: {t["Key"]: t["Value"] for t in s["Tags"]} for s in req["TagSpecifications"]}
        it = specs["instance"]
        self.assertEqual(it[config.CONTROLLER_KEY], "jane-hegemon")
        self.assertEqual(it[config.POOL_KEY], "smoke")
        self.assertEqual(it["owner"], "operator")
        self.assertEqual(it["exowatt:owner"], "operator@example.com")
        self.assertLessEqual(int(it[config.SHUTOFF_KEY]), ops._now() + 12 * 3600)
        self.assertIn("volume", specs)
        self.assertEqual(specs["spot-instances-request"][config.CONTROLLER_KEY], "jane-hegemon")
        self.assertEqual(req["MetadataOptions"]["InstanceMetadataTags"], "enabled")
        self.assertEqual(req["InstanceMarketOptions"]["SpotOptions"],
                         {"SpotInstanceType": "one-time", "InstanceInterruptionBehavior": "terminate"})
        self.assertEqual(req["InstanceInitiatedShutdownBehavior"], "terminate")
        self.assertTrue(req["ClientToken"].startswith("jh-smoke-1-"))
        self.assertLessEqual(len(req["ClientToken"]), 64)
        st = state.load()
        (box,) = st["boxes"].values()
        self.assertTrue(box["ready"])
        with open(os.path.join(self.tmp, "mutations.jsonl")) as f:
            journal = [json.loads(x) for x in f]
        self.assertEqual([(j["op"], j["ids"]) for j in journal], [("ec2 run-instances", [box["id"]])])
        self.assertEqual(box["spot_type"], "one-time")
        self.assertEqual(st["pending"], {})
        # gate ran: ssh true, autostart cleanup, probe
        cmds = [c[1] for c in self.ssh.calls]
        self.assertTrue(any("/proc/uptime" in c for c in cmds))             # waited for boot to settle
        scripts = [c[2] or "" for c in self.ssh.calls]
        script = [x for x in scripts if "AUTOSTART=" in x][0]
        for unit in ("isaac-real-page.service", "isaac-lab-stream.service"):
            self.assertIn(unit, script)
        self.assertTrue(any("FLEET_PROBE=" in x for x in scripts))

    def test_capacity_walks_azs_then_quota_skips_region(self):
        self.aws.fail[("run-instances", ("us-east-2a", "g7e.4xlarge"))] = ["InsufficientInstanceCapacity"]
        self.aws.fail[("run-instances", ("us-east-2b", "g7e.4xlarge"))] = ["InsufficientInstanceCapacity"]
        r = self.up()
        self.assertEqual(r["result"], "ok")
        azs = [json.loads(c[2][1])["SubnetId"] for c in self.aws.ops("run-instances")]
        self.assertEqual(len(azs), 3)

    def test_quota_error_stops_that_region_class(self):
        self.aws.fail[("run-instances", None)] = ["MaxSpotInstanceCountExceeded"]
        r = self.up(regions=["us-east-2", "us-west-2"])
        regions = [c[3] for c in self.aws.ops("run-instances")]
        self.assertEqual(regions, ["us-east-2", "us-west-2"])
        self.assertEqual(r["result"], "ok")

    def test_fallback_never_exceeds_max_usd(self):
        # cheap AZs full; the only AZ left is priced so the run would pass the cap
        self.aws.prices["us-east-2"] = [("us-east-2a", "g7e.4xlarge", 2.0), ("us-east-2b", "g7e.4xlarge", 2.1),
                                        ("us-east-2c", "g7e.4xlarge", 9.0)]
        self.aws.fail[("run-instances", ("us-east-2a", "g7e.4xlarge"))] = ["InsufficientInstanceCapacity"]
        self.aws.fail[("run-instances", ("us-east-2b", "g7e.4xlarge"))] = ["InsufficientInstanceCapacity"]
        r = self.up(max_usd=5)
        self.assertEqual(len(self.aws.ops("run-instances")), 2)
        self.assertEqual(r["launched"], [])
        self.assertEqual(r["result"], "partial")

    def test_no_max_usd_is_no_dollar_check(self):
        # D101 (no budget): `up` without --max-usd launches, and the fallback walks on to the pricey AZ
        self.aws.prices["us-east-2"] = [("us-east-2a", "g7e.4xlarge", 2.0), ("us-east-2b", "g7e.4xlarge", 2.1),
                                        ("us-east-2c", "g7e.4xlarge", 9.0)]
        self.aws.fail[("run-instances", ("us-east-2a", "g7e.4xlarge"))] = ["InsufficientInstanceCapacity"]
        self.aws.fail[("run-instances", ("us-east-2b", "g7e.4xlarge"))] = ["InsufficientInstanceCapacity"]
        r = self.up(max_usd=None)
        self.assertEqual(len(self.aws.ops("run-instances")), 3)
        self.assertEqual(len(r["launched"]), 1)

    def test_up_reads_launch_types_file(self):
        """D114: `up` without --type uses $FLEET_DIR/launch-types.json for the plan, the launch ladder and the spot
        price lookups (cmd_up resolved the class ladder before build_plan, so the file was never read; an ICE on
        g7.8xlarge then walked on to a g7e rung). An explicit --type still wins; no file: the full ladder."""
        from unittest import mock
        seen = {"plan": [], "ladder": [], "spot": []}
        real_plan, real_ladder, real_spot = plan.make_plan, plan.ladder, ops.quota.spot_prices

        def spy_plan(lanes, hours, own, head, spot, regions, types, *a, **k):
            seen["plan"].append(list(types))
            return real_plan(lanes, hours, own, head, spot, regions, types, *a, **k)

        def spy_ladder(regions=None, types=None, *a, **k):
            seen["ladder"].append(list(types))
            return real_ladder(regions, types, *a, **k)

        def spy_spot(region, types):
            seen["spot"].append(list(types))
            return real_spot(region, types)
        for az in ("us-east-2a", "us-east-2b", "us-east-2c"):       # g7.8xlarge full everywhere
            self.aws.fail[("run-instances", (az, "g7.8xlarge"))] = ["InsufficientInstanceCapacity"] * 4
        with mock.patch.object(ops.planner, "make_plan", spy_plan), \
                mock.patch.object(ops.planner, "ladder", spy_ladder), \
                mock.patch.object(ops.quota, "spot_prices", spy_spot):
            with open(os.path.join(self.tmp, "launch-types.json"), "w") as f:
                json.dump({"jh-l1": ["g7.8xlarge"], "plan": {"jh-l1": {"g7e.4xlarge": 2}}}, f)
            r = self.up(campaign="jh-l1", types=None, max_usd=None, gate=False)
            self.assertEqual(seen["plan"][-1], ["g7.8xlarge"])
            self.assertEqual(seen["ladder"][-1], ["g7.8xlarge"])
            self.assertTrue(seen["spot"] and all(t == ["g7.8xlarge"] for t in seen["spot"]), seen["spot"])
            launched = {json.loads(c[2][1])["InstanceType"] for c in self.aws.ops("run-instances")}
            self.assertEqual(launched, {"g7.8xlarge"})                    # never a g7e (RTX PRO 6000) box
            self.assertEqual(r["launched"], [])
            self.up(campaign="jh-l1", types=["g7e.4xlarge"], max_usd=None, gate=False)
            self.assertEqual((seen["plan"][-1], seen["ladder"][-1]), (["g7e.4xlarge"], ["g7e.4xlarge"]))  # --type wins
            os.remove(os.path.join(self.tmp, "launch-types.json"))
            self.up(campaign="jh-l1", lanes=16, types=None, max_usd=None, gate=False)
            self.assertEqual(seen["plan"][-1], config.LAUNCH_TYPES)        # no file: the full ladder as before
            self.assertEqual(seen["ladder"][-1], config.LAUNCH_TYPES)

    def test_gate_fails_when_autooff_not_tag(self):
        self.ssh.probe["*"] = probe_out(source="boot")
        r = self.up()
        self.assertEqual(r["result"], "partial")
        self.assertIn("source=boot", r["boxes"][0]["why"])

    def test_gate_fails_on_wrong_driver_not_on_cotenant(self):
        self.ssh.probe["*"] = probe_out(driver="595.10", apps=[{"pid": 9, "user": "teammate", "name": "kit"}])
        r = self.up()
        self.assertIn("driver", r["boxes"][0]["why"])
        self.assertNotIn("teammate", r["boxes"][0]["why"])

    def test_crash_between_launch_and_state_write_is_adopted(self):
        # simulate: pending recorded, instance exists with the token, state write lost
        with state.locked() as st:
            st["pending"]["tok-1"] = {"campaign": "smoke", "region": "us-east-2", "created": int(ops._now()),
                                      "spot_type": "one-time", "usd_h": 2.0}
        tags = {"owner": "operator", "exowatt:owner": "operator@example.com", config.CONTROLLER_KEY: config.CONTROLLER,
                config.POOL_KEY: "smoke", config.TOKEN_KEY: "tok-1"}
        d = self.aws.add("us-east-2", inst("jh-smoke-1", "us-east-2", tags=tags, spot=True))
        orphan = self.aws.add("us-east-2", inst("jh-smoke-9", "us-east-2", tags=tags | {config.TOKEN_KEY: "zzz"}))
        st, rec = ops._sync()
        self.assertIn(d["InstanceId"], st["boxes"])
        self.assertEqual(rec["adopted"], [d["InstanceId"]])
        self.assertEqual([o["id"] for o in rec["orphans"]], [orphan["InstanceId"]])
        self.assertNotIn(orphan["InstanceId"], st["boxes"])


class DownExtendIdleTest(FleetTest):
    def test_down_one_time_terminates_and_verifies(self):
        d = self.own_box()
        r = ops.cmd_down(campaign="smoke")
        self.assertEqual(r["results"][0]["result"], "terminated")
        self.assertEqual(r["controller_running"], [])
        self.assertEqual(self.aws.ops("cancel-spot-instance-requests"), [])
        self.assertFalse(state.load()["boxes"][d["InstanceId"]]["active"])

    def test_cost_accrues_until_terminate_is_sent(self):
        import time
        d = self.own_box()
        t = [1_800_000_000]
        with state.locked() as st:
            st["boxes"][d["InstanceId"]].update(started_at=t[0] - 3600, created=t[0] - 3600, usd_h=2.0)
        real_wait = self.aws.h_wait

        def slow_wait(args, region):      # the terminate waiter takes 6 minutes
            t[0] += 360
            return real_wait(args, region)
        self.aws.h_wait = slow_wait
        ops._now = lambda: t[0]
        try:
            ops.cmd_down(campaign="smoke")
        finally:
            ops._now = time.time
        rec = state.load()["boxes"][d["InstanceId"]]
        self.assertEqual(rec["run_s"], 3600)
        self.assertAlmostEqual(rec["usd"], 2.0 + (3600 + 360) / 3600 * ops.EBS_USD_H, places=2)

    def test_down_persistent_spot_terminate_cancels_request_first(self):
        d = self.own_box(sir_type="persistent")
        ops.cmd_down(box_id=d["InstanceId"], terminate=True)
        muts = [c[1] for c in self.aws.mutating()]
        self.assertEqual(muts, ["cancel-spot-instance-requests", "terminate-instances"])

    def test_down_persistent_default_is_stop(self):
        d = self.own_box(sir_type="persistent")
        r = ops.cmd_down(campaign="smoke")
        self.assertEqual(r["results"][0]["result"], "stopped")
        self.assertTrue(state.load()["boxes"][d["InstanceId"]]["active"])

    def test_down_defers_for_active_tenant_and_refuses_unreachable(self):
        d = self.own_box()
        self.ssh.probe["*"] = probe_out(ptys=[{"user": "teammate", "tty": "pts/0", "from": "1.2.3.4"}])
        self.assertTrue(ops.cmd_down(campaign="smoke")["results"][0]["result"].startswith("deferred"))
        self.ssh.probe["*"] = probe_out(util=60, apps=[{"pid": 1, "user": "reviewer", "name": "python", "sm": 60}])
        self.assertTrue(ops.cmd_down(campaign="smoke")["results"][0]["result"].startswith("deferred"))
        self.ssh.down.add(d["InstanceId"])
        self.assertTrue(ops.cmd_down(campaign="smoke")["results"][0]["result"].startswith("refused"))
        self.assertEqual(self.aws.mutating(), [])
        self.assertEqual(ops.cmd_down(campaign="smoke", unreachable_ok=True)["results"][0]["result"], "terminated")

    def test_settle_waits_for_uptime_and_boot(self):
        from fleet import health
        seq = [(0, "40\nstarting\n", ""), (0, "150\nrunning\n", ""), (1, "200\ndegraded\n", "")]
        health.set_ssh_runner(lambda argv, t, s: seq.pop(0))
        self.assertEqual(health.wait_settled("1.2.3.4", "i-x", min_uptime=180), 200)
        self.assertEqual(seq, [])

    def test_down_never_touches_foreign_boxes(self):
        foreign = self.aws.add("us-east-2", inst("vla-bench-u2-1", "us-east-2", tags={"owner": "operator"}))
        with state.locked() as st:   # even if someone wrote it into the state file
            state.record_box(st, foreign["InstanceId"], region="us-east-2", campaign="smoke")
        with self.assertRaises(aws.GuardError):
            ops.cmd_down(campaign="smoke")
        self.assertEqual(self.aws.mutating(), [])
        with self.assertRaises(ops.Refused):
            ops.cmd_down()

    def test_extend_writes_new_epoch_capped_and_verifies(self):
        d = self.own_box()
        now = 1_800_000_000
        ops._now = lambda: now
        try:
            self.ssh.probe["*"] = probe_out(deadline=now + 12 * 3600)
            r = ops.cmd_extend(30, campaign="smoke")
        finally:
            import time
            ops._now = time.time
        epoch = r["results"][0]["shutoff_at"]
        self.assertEqual(epoch, now + 12 * 3600)
        self.assertTrue(r["results"][0]["verified"])
        tags = {t["Key"]: t["Value"] for t in d["Tags"]}
        self.assertEqual(tags[config.SHUTOFF_KEY], str(epoch))

    def test_idle_sweep_needs_15_minutes(self):
        import time
        d = self.own_box(sir_type="persistent")
        t = [1_800_000_000]
        ops._now = lambda: t[0]
        try:
            self.ssh.probe["*"] = probe_out(util=2, uptime=7200)
            r = ops.cmd_idle_sweep()
            self.assertIn("idle 0 min", r["results"][0]["result"])
            t[0] += 16 * 60
            self.assertEqual(ops.cmd_idle_sweep(dry_run=True)["results"][0]["result"], "would stop (dry run)")
            self.ssh.probe["*"] = probe_out(util=55, uptime=7200)     # unattributed GPU work = someone's
            self.assertIn("another tenant", ops.cmd_idle_sweep()["results"][0]["result"])
            self.ssh.probe["*"] = probe_out(util=55, uptime=7200, lanes=[{"lane": "l1", "alive": True}])
            self.assertEqual(ops.cmd_idle_sweep()["results"][0]["result"], "busy")
            self.assertIsNone(state.load()["boxes"][d["InstanceId"]]["idle_since"])
            self.ssh.probe["*"] = probe_out(util=0, jobs=1, uptime=7200)
            self.assertEqual(ops.cmd_idle_sweep()["results"][0]["result"], "busy")
            self.ssh.probe["*"] = probe_out(util=0, ptys=[{"user": "x", "tty": "pts/1", "from": "1.1.1.1"}])
            self.assertIn("another tenant", ops.cmd_idle_sweep()["results"][0]["result"])
            self.ssh.probe["*"] = probe_out(util=0, uptime=7200)
            ops.cmd_idle_sweep()
            t[0] += 15 * 60
            self.assertEqual(ops.cmd_idle_sweep()["results"][0]["result"], "stopped")
        finally:
            ops._now = time.time


class StatusTest(FleetTest):
    def test_status_schema_and_file(self):
        d = self.own_box()
        self.ssh.probe["*"] = probe_out(util=37, deadline=1_900_000_000)
        out = ops.cmd_status()
        with open(os.path.join(self.tmp, "status.json")) as f:
            disk = json.load(f)
        self.assertEqual(disk, out)
        self.assertTrue({"ts", "boxes", "guests", "rebalance", "quota", "usd_h_total"} <= set(out))
        (b,) = out["boxes"]
        self.assertEqual(set(b), {"id", "name", "region", "type", "lifecycle", "state", "ip", "campaign", "lanes",
                                  "gpu", "deadline", "deadline_source", "usd_h", "ready", "role", "tenants",
                                  "capacity", "throughput", "deferred"})
        self.assertEqual(out["guests"], [])
        self.assertEqual(out["rebalance"], [])
        self.assertEqual(b["id"], d["InstanceId"])
        self.assertEqual(b["gpu"], [{"util": 37, "mem_used": 500, "mem_total": 97887}])
        self.assertEqual((b["deadline"], b["deadline_source"]), (1_900_000_000, "tag"))
        self.assertGreater(b["usd_h"], 0)
        self.assertEqual(out["usd_h_total"], b["usd_h"])
        self.assertTrue(out["quota"])

    def test_status_never_ssh_to_foreign(self):
        self.aws.add("us-east-2", inst("vla-bench-u2-1", "us-east-2", tags={"owner": "operator"}))
        ops.cmd_status(with_quota=False)
        self.assertEqual(self.ssh.calls, [])

    def test_cli_exit_codes(self):
        import contextlib
        import io
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.aws.sso_expired = True
            self.assertEqual(cli.main(["audit"]), cli.EXIT_AUTH)
            self.aws.sso_expired = False
            self.assertEqual(cli.main(["up", "--campaign", "x", "--lanes", "1", "--hours", "1", "--max-usd", "5"]),
                             cli.EXIT_REFUSED)
            self.assertEqual(cli.main(["audit", "--json"]), cli.EXIT_OK)


class SourceRulesTest(unittest.TestCase):
    """Static checks over fleet/*.py: the hard rules hold in the code itself."""

    def sources(self):
        d = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        for n in sorted(os.listdir(d)):
            if n.endswith(".py"):
                with open(os.path.join(d, n)) as f:
                    yield n, f.read()

    def test_no_pattern_kills_and_no_quota_requests(self):
        for n, src in self.sources():
            self.assertIsNone(re.search(r"\b(pkill|killall)\b", src), n)
            self.assertNotIn("request-service-quota-increase", src.replace("never", ""), n)

    def test_subprocess_only_in_wrappers_and_always_timeboxed(self):
        for n, src in self.sources():
            if "subprocess.run(" in src and n not in ("aws.py", "health.py"):
                self.fail(f"{n} spawns processes outside the timeboxed wrappers")
        aws_src = dict(self.sources())["aws.py"]
        self.assertIn('"--no-cli-pager"', aws_src)
        self.assertIn('["timeout", str(timeout), "aws"', aws_src)
        ssh_src = dict(self.sources())["health.py"]
        self.assertIn('"BatchMode=yes"', ssh_src)
        self.assertIn("ConnectTimeout=", ssh_src)

    def test_mutating_aws_calls_carry_permits(self):
        seen = 0
        for n, src in self.sources():
            for m in re.finditer(r'aws\.run\("ec2", "([a-z-]+)"(.*?)\)\s*$', src, re.S | re.M):
                op = m.group(1)
                if ("ec2", op) in aws.MUTATING_OPS:
                    seen += 1
                    self.assertIn("permit=", src[m.start():m.start() + 400], f"{n}: {op}")
        self.assertGreaterEqual(seen, 7)


if __name__ == "__main__":
    unittest.main()
