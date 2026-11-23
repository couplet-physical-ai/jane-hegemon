"""Tokyo (ap-northeast-1) for Era-2 authoring/kit campaigns only (jh-era2-*), never scoring lanes, night or parity;
the lab AMI copy op; the jh-era2-* idle sweep."""
from __future__ import annotations

import json
import os
import time
import unittest
from unittest import mock

from fleet import aws, config, guard, ops, plan, state
from fleet.tests.fakes import FleetTest, probe_out

TOKYO = "ap-northeast-1"


class TokyoRegionTest(FleetTest):
    def od_plan(self, campaign, lanes=12, types=("g7e.8xlarge",)):
        return ops.build_plan(lanes, 3, campaign, [TOKYO], list(types), allow_od=True)

    def test_era2_campaign_plans_two_on_demand_g7e_in_tokyo(self):
        p = self.od_plan("jh-era2-pool")
        launches = [i for i in p["items"] if i["action"] == "launch"]
        self.assertEqual([(i["region"], i["type"], i["market"]) for i in launches],
                         [(TOKYO, "g7e.8xlarge", "on-demand")] * 2)     # 64 vCPU of G on-demand quota
        self.assertEqual(p["shortfall"], 0)
        self.assertEqual(launches[0]["azs"], ["ap-northeast-1a", "ap-northeast-1c"])

    def test_scoring_night_mj_parity_and_unnamed_are_refused_in_tokyo(self):
        for c in ("jh-l1", "jh-night", "jh-mj", "jh-parity", "smoke", "l2", None):
            with self.subTest(campaign=c), self.assertRaises(ops.Refused):
                self.od_plan(c)
        with mock.patch.dict(os.environ, {"JH_LANE_CAMPAIGNS": "jh-era2-exam"}):   # an exam's lanes, whatever name
            with self.assertRaises(ops.Refused):
                self.od_plan("jh-era2-exam")
        with self.assertRaises(ops.Refused):
            ops.cmd_up("jh-l1", 6, 1, 100, True, [TOKYO], ["g7e.8xlarge"], allow_od=True)
        self.assertEqual(self.aws.ops("run-instances"), [])

    def test_guard_refuses_a_tokyo_launch_for_lane_campaigns(self):
        for camp, ok in (("jh-l1", False), ("jh-night", False), ("jh-parity", False), ("jh-era2-pool", True)):
            req = ops.launch_request(TOKYO, "subnet-0722ab0af6d2efde6", "g7e.8xlarge", "on-demand", None,
                                     f"jh-{camp}-1", camp, f"tok-{camp}", int(time.time()) + 3600)
            with self.subTest(campaign=camp):
                if ok:
                    self.assertEqual(guard.authorize_launch(TOKYO, req).op, "run-instances")
                else:
                    with self.assertRaises(aws.GuardError):
                        guard.authorize_launch(TOKYO, req)

    def test_default_ladder_and_lane_types_never_reach_tokyo(self):
        self.assertNotIn(TOKYO, {r for r, _, _ in plan.ladder(None, None, True)})
        # g7 is not offered in Tokyo: the lanes' g7.8xlarge never lands there, even when asked
        self.assertEqual(plan.ladder([TOKYO], ["g7.8xlarge"], True), [])
        # quota full in the US: a jh-l1 plan has a shortfall, it does not spill into Tokyo
        for k in list(self.aws.quotas):
            if k[0] != TOKYO:
                self.aws.quotas[k] = 0.0
        p = ops.build_plan(6, 1, "jh-l1", None, None, allow_od=True)
        self.assertEqual([i for i in p["items"] if i["action"] == "launch"], [])
        self.assertEqual(p["shortfall"], 6)

    def test_up_launches_era2_pool_on_demand_with_tags(self):
        r = ops.cmd_up("jh-era2-pool", 12, 3, 100, True, [TOKYO], ["g7e.8xlarge"], allow_od=True, gate=False)
        calls = self.aws.ops("run-instances")
        self.assertEqual(len(calls), 2, r)
        req = json.loads(calls[0][2][calls[0][2].index("--cli-input-json") + 1])
        self.assertEqual(req["ImageId"], config.REGION_CFG[TOKYO]["ami"])
        self.assertNotIn("InstanceMarketOptions", req)
        it = {t["Key"]: t["Value"] for t in req["TagSpecifications"][0]["Tags"]}
        self.assertEqual(it[config.POOL_KEY], "jh-era2-pool")
        self.assertIn(config.SHUTOFF_KEY, it)


    def test_cli_accepts_tokyo_and_refuses_lanes_with_exit_2(self):
        from fleet import cli
        self.assertEqual(cli.main(["plan", "--lanes", "6", "--hours", "1", "--campaign", "jh-l1", "--region", TOKYO,
                                   "--type", "g7e.8xlarge", "--on-demand-ok"]), 2)
        self.assertEqual(cli.main(["plan", "--lanes", "6", "--hours", "1", "--campaign", "jh-era2-x", "--region",
                                   TOKYO, "--type", "g7e.8xlarge", "--on-demand-ok", "--json"]), 0)


class CopyAmiTest(FleetTest):
    def test_copy_image_needs_a_permit_for_the_configured_ami_and_tags(self):
        src = config.REGION_CFG["us-east-1"]["ami"]
        self.aws.images = {src: {"ImageId": src, "OwnerId": config.ACCOUNT_ID, "State": "available"}}
        args = ["--source-region", "us-east-1", "--source-image-id", src]
        with self.assertRaises(aws.GuardError):        # no permit
            aws.run("ec2", "copy-image", args, region=TOKYO)
        with self.assertRaises(aws.GuardError):        # untagged
            guard.authorize_copy_image("us-east-1", src, TOKYO, args)
        with self.assertRaises(aws.GuardError):        # not the lab AMI
            guard.authorize_copy_image("us-east-1", "ami-0d641985b0baa6246", TOKYO, args)
        with self.assertRaises(aws.GuardError):        # not a configured destination
            guard.authorize_copy_image("us-east-1", src, "eu-west-1", args)
        r = ops.cmd_copy_ami("us-east-1", TOKYO)
        self.assertEqual(r["source"], src)
        (call,) = self.aws.ops("copy-image")
        self.assertIn(f"Key={config.CONTROLLER_KEY},Value={config.CONTROLLER}", " ".join(call[2]))
        self.assertNotIn(("service-quotas", "request-service-quota-increase"), aws.READ_OPS | aws.MUTATING_OPS)


class Era2IdleSweepTest(FleetTest):
    def test_prefix_sweeps_era2_boxes_only(self):
        era2 = self.own_box(campaign="jh-era2-pool", spot=False)
        lane = self.own_box(campaign="jh-l1", sir_type="persistent")
        t = [1_800_000_000]
        ops._now = lambda: t[0]
        try:
            self.ssh.probe["*"] = probe_out(util=2, uptime=7200)
            r = ops.cmd_idle_sweep(prefix="jh-era2-")
            self.assertEqual([x["id"] for x in r["results"]], [era2["InstanceId"]])
            t[0] += 16 * 60
            r = ops.cmd_idle_sweep(prefix="jh-era2-")
            self.assertEqual(r["results"][0]["result"], "stopped")
            self.assertEqual(state.load()["boxes"][lane["InstanceId"]].get("idle_since"), None)
            self.assertEqual(self.aws.ops("terminate-instances") + [c for c in self.aws.ops("stop-instances")
                                                                    if lane["InstanceId"] in c[2]], [])
        finally:
            ops._now = time.time


if __name__ == "__main__":
    unittest.main()
