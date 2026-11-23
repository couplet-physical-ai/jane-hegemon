"""D102: the us-east-1 margin is released to `jh-era2-final` only; jh-era2-* campaigns may use the sub-32-vCPU fragment
of a margin row; every other campaign (jh-l1 above all) plans exactly as before."""
from __future__ import annotations

import unittest

from fleet import config, ops, quota
from fleet.tests.fakes import FleetTest


def row(region, cls, mkt, q, used, margin):
    return {"region": region, "class": cls, "market": mkt, "quota": q, "used": used, "margin": margin,
            "headroom": 0 if q is None else max(0, int(q - used - margin))}


ROWS = [row("us-east-1", "G", "on-demand", 128.0, 96, 32), row("us-east-1", "G", "spot", 256.0, 248, 32),
        row("us-east-1", "P", "spot", 128.0, 0, 32), row("us-east-2", "G", "spot", 256.0, 256, 0),
        row("ap-northeast-1", "G", "on-demand", 64.0, 0, 0)]


class CampaignHeadroomTest(unittest.TestCase):
    def test_scoring_and_other_campaigns_unchanged(self):
        base = quota.headroom_map(ROWS)
        for c in ("jh-l1", "jh-night", "jh-mj", "jh-parity", "smoke", None, "jh-era2"):
            with self.subTest(campaign=c):
                self.assertEqual(quota.campaign_headroom(ROWS, c), base)

    def test_final_gets_the_margin_only_in_us_east_1_g_on_demand(self):
        h = quota.campaign_headroom(ROWS, "jh-era2-final")
        self.assertEqual(h[("us-east-1", "G", "on-demand")], 32)
        self.assertEqual(h[("us-east-1", "G", "spot")], 8)          # fragment, as every jh-era2-*
        self.assertEqual(h[("us-east-1", "P", "spot")], 96)         # margin kept on P
        self.assertEqual(h[("ap-northeast-1", "G", "on-demand")], 64)

    def test_pool_gets_the_fragment_never_the_margin(self):
        h = quota.campaign_headroom(ROWS, "jh-era2-pool")
        self.assertEqual(h[("us-east-1", "G", "on-demand")], 0)     # 32 free = a whole scoring box: held
        self.assertEqual(h[("us-east-1", "G", "spot")], 8)
        rows = [row("us-east-1", "G", "spot", 256.0, 216, 32)]      # 40 free: 8 headroom either way
        self.assertEqual(quota.campaign_headroom(rows, "jh-era2-pool")[("us-east-1", "G", "spot")], 8)

    def test_an_exam_campaign_named_jh_era2_keeps_the_margin(self):
        import os
        from unittest import mock
        with mock.patch.dict(os.environ, {"JH_LANE_CAMPAIGNS": "jh-era2-final"}):
            self.assertEqual(quota.campaign_headroom(ROWS, "jh-era2-final"), quota.headroom_map(ROWS))

    def test_only_one_campaign_releases_the_margin(self):
        self.assertEqual(list(config.MARGIN_RELEASE), ["jh-era2-final"])
        self.assertEqual(config.MARGIN_RELEASE["jh-era2-final"], (("us-east-1", "G", "on-demand"),))

    def test_lineage_hold_keeps_released_quota_from_era2_plans_only(self):
        import json, os, tempfile, time
        from unittest import mock
        rows = [row("us-east-2", "G", "on-demand", 64.0, 32, 0), row("us-east-2", "G", "spot", 256.0, 224, 0)]
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"FLEET_DIR": d}):
            with open(os.path.join(d, "lineage-hold.json"), "w") as f:
                json.dump({"holds": [{"region": "us-east-2", "class": "G", "market": "on-demand", "vcpu": 32,
                                      "until": time.time() + 600},
                                     {"region": "us-east-2", "class": "G", "market": "spot", "vcpu": 32,
                                      "until": time.time() - 1}]}, f)              # expired: nothing
            h = quota.campaign_headroom(rows, "jh-era2-f1-known")
            self.assertEqual(h[("us-east-2", "G", "on-demand")], 0)
            self.assertEqual(h[("us-east-2", "G", "spot")], 32)
            self.assertEqual(quota.campaign_headroom(rows, "jh-l1")[("us-east-2", "G", "on-demand")], 32)


class PlanTest(FleetTest):
    def test_final_plans_one_on_demand_g7_in_us_east_1_and_jh_l1_does_not(self):
        self.aws.quotas[("us-east-1", "L-DB2E81BA")] = 32.0            # only the margin is free
        self.aws.quotas[("us-east-1", "L-3819A6DF")] = 0.0
        p = ops.build_plan(6, 4, "jh-era2-final", ["us-east-1"], ["g7.8xlarge"], allow_od=True)
        launches = [(i["region"], i["type"], i["market"]) for i in p["items"] if i["action"] == "launch"]
        self.assertEqual(launches, [("us-east-1", "g7.8xlarge", "on-demand")])
        q = ops.build_plan(6, 4, "jh-l1", ["us-east-1"], ["g7.8xlarge"], allow_od=True)
        self.assertEqual([i for i in q["items"] if i["action"] == "launch"], [])
        self.assertEqual(q["headroom_before"]["us-east-1|G|on-demand"], 0)


if __name__ == "__main__":
    unittest.main()
