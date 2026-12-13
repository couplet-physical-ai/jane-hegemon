import json
import unittest

from fleet import aws, config, guard, state
from fleet.tests.fakes import FleetTest, inst

OURS = {"owner": "operator", "exowatt:owner": "operator@example.com", config.CONTROLLER_KEY: config.CONTROLLER,
        config.POOL_KEY: "smoke"}


class GuardTest(FleetTest):
    def st_with(self, d, campaign="smoke", region="us-east-2"):
        st = state.empty()
        state.record_box(st, d["InstanceId"], region=region, campaign=campaign)
        return st

    def test_deny_list_names_beat_matching_tags(self):
        for name in ["shared-sim-pool", "shared-sim-pool-4", "eval-box-1", "render-farm-1", "bench-box-hg",
                     "other-project-isaac-v3", "build-box", "other-team-box", "model-serve",
                     "other-team-box"]:
            d = inst(name, "us-east-2", tags=OURS)
            ok, why = guard.may_touch(d, self.st_with(d))
            self.assertFalse(ok, name)
            self.assertIn("deny-list", why)

    def test_deny_tags_and_owner(self):
        cases = [({"exowatt:app": "gpuboxes"}, "gpuboxes"), ({"exowatt:gpubox-slot": "4"}, "gpubox-slot"),
                 ({"aws:autoscaling:groupName": "rgs-gpu"}, "autoscaling"), ({"owner": "lablead"}, "owner"),
                 ({"owner": ""}, "owner"), ({"exowatt:owner": "teammate@example.com"}, "exowatt:owner")]
        for extra, frag in cases:
            d = inst("jh-smoke-1", "us-east-2", tags=OURS | extra)
            ok, why = guard.may_touch(d, self.st_with(d))
            self.assertFalse(ok, extra)
            self.assertIn(frag, why)

    def test_needs_tag_and_state_and_matching_pool(self):
        d = inst("jh-smoke-1", "us-east-2", tags=OURS)
        self.assertTrue(guard.may_touch(d, self.st_with(d))[0])
        self.assertFalse(guard.may_touch(d, state.empty())[0])                    # not in state
        self.assertFalse(guard.may_touch(d, self.st_with(d, campaign="other"))[0])  # pool mismatch
        self.assertFalse(guard.may_touch(d, self.st_with(d, region="us-west-2"))[0])
        untagged = inst("vla-bench-1", "us-east-2", tags={"owner": "operator"})
        self.assertFalse(guard.may_touch(untagged, self.st_with(untagged))[0])     # in state but no tag
        st = self.st_with(d)
        st["boxes"][d["InstanceId"]]["active"] = False
        self.assertFalse(guard.may_touch(d, st)[0])

    def test_authorize_uses_a_fresh_describe(self):
        d = self.own_box()
        permit, _ = guard.authorize("stop-instances", "us-east-2", d["InstanceId"], state.load())
        self.assertEqual(permit.ids, frozenset({d["InstanceId"]}))
        self.assertEqual(self.aws.ops("describe-instances")[-1][2][-1], d["InstanceId"])
        # someone re-tags the box between our calls: the next authorize refuses
        d["Tags"] = [t for t in d["Tags"] if t["Key"] != config.CONTROLLER_KEY]
        with self.assertRaises(aws.GuardError):
            guard.authorize("stop-instances", "us-east-2", d["InstanceId"], state.load())


class AwsWrapperTest(FleetTest):
    def test_every_call_is_timeboxed_and_paged_off(self):
        seen = []
        aws.set_runner(lambda argv, t, s: (seen.append(argv), (0, "{}", ""))[1])
        aws.run("sts", "get-caller-identity", [])
        aws.run("ec2", "describe-instances", [], region="us-east-2", timeout=999)
        for argv in seen:
            self.assertEqual(argv[:3], ["timeout", "60", "aws"])
            self.assertIn("--no-cli-pager", argv)

    def test_wait_capped_at_600(self):
        d = self.own_box()
        aws.run("ec2", "wait", ["instance-running", "--instance-ids", d["InstanceId"]], region="us-east-2",
                timeout=5000)
        self.assertEqual(self.aws.ops("wait")[0][4], 600)

    def test_mutation_without_permit_refused_before_spawn(self):
        d = self.own_box()
        n = len(self.aws.calls)
        with self.assertRaises(aws.GuardError):
            aws.run("ec2", "stop-instances", ["--instance-ids", d["InstanceId"]], region="us-east-2")
        with self.assertRaises(aws.GuardError):
            aws.Permit(object(), "stop-instances", "us-east-2", frozenset({d["InstanceId"]}), "forged")
        self.assertEqual(len(self.aws.calls), n)

    def test_permit_bound_to_op_region_and_ids(self):
        a = self.own_box()
        b = self.own_box(campaign="other")
        permit, _ = guard.authorize("stop-instances", "us-east-2", a["InstanceId"], state.load())
        for op, region, iid in [("terminate-instances", "us-east-2", a["InstanceId"]),
                                ("stop-instances", "us-west-2", a["InstanceId"]),
                                ("stop-instances", "us-east-2", b["InstanceId"])]:
            with self.assertRaises(aws.GuardError):
                aws.run("ec2", op, ["--instance-ids", iid], region=region, permit=permit)
        aws.run("ec2", "stop-instances", ["--instance-ids", a["InstanceId"]], region="us-east-2", permit=permit)

    def test_quota_increase_is_never_possible(self):
        for op in ("request-service-quota-increase", "put-service-quota-increase-request-into-template"):
            with self.assertRaises(aws.GuardError):
                aws.run("service-quotas", op, ["--service-code", "ec2", "--quota-code", "L-3819A6DF",
                                               "--desired-value", "512"], region="us-east-1")
        self.assertEqual(self.aws.calls, [])

    def test_error_classification(self):
        self.assertEqual(aws.classify("InsufficientInstanceCapacity"), "capacity")
        self.assertEqual(aws.classify("Unsupported"), "capacity")
        self.assertEqual(aws.classify("MaxSpotInstanceCountExceeded"), "quota")
        self.assertEqual(aws.classify("VcpuLimitExceeded"), "quota")
        self.assertEqual(aws.classify("IncorrectSpotRequestState"), "retry")
        self.assertEqual(aws.classify("ExpiredToken"), "auth")
        self.assertEqual(aws.classify("rc255", "Error when retrieving token from sso: Token has expired"), "auth")
        self.assertEqual(aws.classify("InvalidParameterValue"), "fatal")
        self.assertEqual(aws.parse_error("", 124)[0], "timeout")

    def test_sso_expiry_raises_auth(self):
        self.aws.sso_expired = True
        with self.assertRaises(aws.AuthExpired):
            aws.run("sts", "get-caller-identity", [])

    def test_throttle_retried_then_ok(self):
        seq = [(255, "", "An error occurred (RequestLimitExceeded) when calling X: slow down"),
               (0, json.dumps({"Account": config.ACCOUNT_ID}), "")]
        aws.set_runner(lambda argv, t, s: seq.pop(0))
        self.assertEqual(aws.run("sts", "get-caller-identity", [])["Account"], config.ACCOUNT_ID)

    def test_launch_permit_checks_tags(self):
        from fleet import ops
        good = ops.launch_request("us-east-2", "subnet-1f69f3f2b81fa34f9", "g7e.4xlarge", "spot", "one-time",
                                  "jh-smoke-1", "smoke", "jh-smoke-1-x-00", int(ops._now()) + 3600)
        guard.authorize_launch("us-east-2", good)
        bad = json.loads(json.dumps(good))
        bad["MetadataOptions"]["InstanceMetadataTags"] = "disabled"
        with self.assertRaises(aws.GuardError):
            guard.authorize_launch("us-east-2", bad)
        bad = json.loads(json.dumps(good))
        for t in bad["TagSpecifications"][0]["Tags"]:
            if t["Key"] == config.SHUTOFF_KEY:
                t["Value"] = str(int(ops._now()) + 13 * 3600)
        with self.assertRaises(aws.GuardError):
            guard.authorize_launch("us-east-2", bad)
        bad = json.loads(json.dumps(good))
        bad["ImageId"] = "ami-eac1224d4e7bfed80"
        with self.assertRaises(aws.GuardError):
            guard.authorize_launch("us-east-2", bad)
        with self.assertRaises(aws.GuardError):
            guard.authorize_launch("ap-northeast-1", good)
        bad = ops.launch_request("us-east-2", "subnet-1f69f3f2b81fa34f9", "g7e.4xlarge", "spot", "one-time",
                                 "shared-sim-pool-9", "smoke", "t", int(ops._now()) + 3600)
        with self.assertRaises(aws.GuardError):
            guard.authorize_launch("us-east-2", bad)


if __name__ == "__main__":
    unittest.main()
