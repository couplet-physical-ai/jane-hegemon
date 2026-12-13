"""Council astra-g5-idlesweep-r4 on idlesweep-cap.v4.patch (834e6090): HOLD on the all-boxes claim. Repro: a mock with
two running boxes on the same controller with the exact jh-era2-rehearse-g5 tags; one is recorded, the other is an
orphan (controller-tagged, no ownership record), which ops._sync's reconcile already reports. v4: a full rearm issued
a 1-row ARMED receipt and the known box gated ready; `recover --stop` returned the aggregate `stopped` with one EC2
row while the orphan was still running. Both discarded _sync's (tagged, orphans) result.

v5: before any all-boxes claim (the ARMED receipt, a ready gate, recover's aggregate) a live read-only census of every
nonterminal instance whose exowatt:lane-pool tag EQUALS the campaign is matched against the controlled roster. Any
unaccounted id is reported and leaves the campaign non-dispatchable (failed, no receipt, not ready); the orphan is
never adopted, tagged, stopped or otherwise touched; recover reports `incomplete` and lists it. Another campaign's
boxes, near-name tags and the genuine empty bootstrap are unaffected.

The repro tests use only API that v4 and v5 share (cmd_rearm, cmd_gate, cmd_up, cmd_recover_stop, recorded, main), so
under v4 they fail on behaviour."""
import contextlib
import io
import json

from fleet import config, ops, state, sweepcap
from fleet.tests.fakes import inst
from fleet.tests.test_sweepcap_r1 import G5, H, Base


class Census(Base):
    def orphan(self, campaign=G5, region="us-east-2", state_name="running", controller=True):
        """A box with the controller tag and the campaign tag but no record in the fleet state (never adopted)."""
        tags = {"owner": "operator", "exowatt:owner": "operator@example.com", config.POOL_KEY: campaign,
                config.SHUTOFF_KEY: "9999999999"}
        if controller:
            tags[config.CONTROLLER_KEY] = config.CONTROLLER
        return self.aws.add(region, inst(f"jh-{campaign}-orphan", region, "g7e.4xlarge", state_name, True, tags),
                            "persistent")

    def touched(self, iid):
        """Every mutating aws call that names the instance."""
        return [c for c in self.aws.mutating() if iid in c[2]]

    def ec2_state(self, iid):
        return self.aws.instances[iid][1]["State"]["Name"]

    def astra_fixture(self, **kw):
        known = self.own_box(campaign=G5, sir_type="persistent", **kw)
        orph = self.orphan()
        _, rec = ops._sync()
        self.assertEqual(len([i for i in rec["tagged"] if i["campaign"] == G5]), 2)     # as astra saw it
        self.assertEqual([o["id"] for o in rec["orphans"]], [orph["InstanceId"]])
        return known["InstanceId"], orph["InstanceId"]


class AstraRepro(Census):
    def test_astra_repro_full_rearm_issues_no_armed_receipt(self):
        ik, io_ = self.astra_fixture()
        with self.assertRaises(sweepcap.RearmFailed) as cm:
            sweepcap.cmd_rearm(end=self.t0 + 3 * H)
        self.assertEqual(cm.exception.result["result"], "failed")
        self.assertEqual([d["id"] for d in cm.exception.result["discrepancies"]], [io_])
        self.assertIn(io_, str(cm.exception))
        e = sweepcap.recorded(G5)
        self.assertEqual(e["status"], "failed")
        self.assertNotIn("receipt", e)
        self.assertIn(io_, e["why"])
        self.assertIsNotNone(sweepcap.dispatch_problem(G5, self.t0))
        self.assertEqual(self.touched(io_), [])                                  # never adopted or mutated
        self.assertNotIn(io_, state.load()["boxes"])

    def test_astra_repro_known_box_gate_is_not_ready(self):
        ik, io_ = self.astra_fixture()
        with contextlib.suppress(sweepcap.CapRefused):
            sweepcap.cmd_rearm(end=self.t0 + 3 * H)
        g = ops.cmd_gate(ik)
        self.assertFalse(g["ready"], g["why"])
        self.assertFalse(state.load()["boxes"][ik]["ready"])
        with self.assertRaises(ops.Refused):
            self.up()
        self.assertEqual(self.aws.ops("run-instances"), [])
        self.assertEqual(self.touched(io_), [])

    def test_astra_repro_recover_is_not_all_stopped(self):
        ik, io_ = self.astra_fixture()
        r = sweepcap.cmd_recover_stop(G5)
        self.assertNotEqual(r["result"], "stopped")
        self.assertEqual(r["result"], "incomplete")
        self.assertEqual({x["id"]: x["receipt"]["ec2_state"] for x in r["results"]}, {ik: "stopped"})  # owned: safe
        self.assertEqual([o["id"] for o in r["orphans"]], [io_])
        self.assertEqual(r["orphans"][0]["state"], "running")
        self.assertIn(io_, r["why"])
        self.assertEqual(self.ec2_state(io_), "running")                         # untouched
        self.assertEqual(self.touched(io_), [])
        self.assertEqual(sweepcap.recorded(G5)["status"], "incomplete")
        self.assertIsNotNone(sweepcap.dispatch_problem(G5, self.t0))

    def test_astra_repro_cli_recover_exits_2(self):
        ik, io_ = self.astra_fixture()
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(sweepcap.main(["recover", "--stop"]), 2)
        out = json.loads(buf.getvalue())
        self.assertEqual((out["result"], [o["id"] for o in out["orphans"]]), ("incomplete", [io_]))


class Variants(Census):
    def test_orphan_appearing_while_previously_armed_unarms_the_campaign(self):
        """The same-tag mismatch after a good receipt: the next gate / up re-census, drop the receipt, refuse."""
        a = self.own_box(campaign=G5)
        ia = a["InstanceId"]
        sweepcap.cmd_rearm(end=self.t0 + 3 * H)
        self.assertTrue(ops.cmd_gate(ia)["ready"])
        io_ = self.orphan()["InstanceId"]
        g = ops.cmd_gate(ia)
        self.assertFalse(g["ready"], g["why"])
        self.assertIn(io_, g["why"])
        e = sweepcap.recorded(G5)
        self.assertEqual(e["status"], "failed")
        self.assertNotIn("receipt", e)
        with self.assertRaises(ops.Refused):
            self.up()
        with self.assertRaises(sweepcap.CapRefused):                            # --box cannot clear it either
            sweepcap.cmd_rearm(end=self.t0 + 3 * H, box_id=ia)
        self.assertEqual(self.aws.ops("run-instances"), [])
        self.assertEqual(self.touched(io_), [])

    def test_up_refused_on_orphan_with_a_prior_receipt(self):
        self.own_box(campaign=G5)
        sweepcap.cmd_rearm(end=self.t0 + 3 * H)
        io_ = self.orphan()["InstanceId"]
        with self.assertRaises(ops.Refused) as cm:
            self.up()
        self.assertIn(io_, str(cm.exception))
        self.assertEqual(self.aws.ops("run-instances"), [])
        self.assertEqual(sweepcap.recorded(G5)["status"], "failed")

    def test_stopped_orphan_is_a_discrepancy(self):
        self.own_box(campaign=G5)
        io_ = self.orphan(state_name="stopped")["InstanceId"]
        with self.assertRaises(sweepcap.RearmFailed):
            sweepcap.cmd_rearm(end=self.t0 + 3 * H)
        self.assertEqual(self.touched(io_), [])

    def test_campaign_tagged_box_without_controller_tag_is_a_discrepancy(self):
        self.own_box(campaign=G5)
        io_ = self.orphan(controller=False)["InstanceId"]
        with self.assertRaises(sweepcap.RearmFailed) as cm:
            sweepcap.cmd_rearm(end=self.t0 + 3 * H)
        self.assertEqual([d["id"] for d in cm.exception.result["discrepancies"]], [io_])

    def test_terminated_orphan_is_not_counted(self):
        a = self.own_box(campaign=G5)
        self.orphan(state_name="terminated")
        self.assertEqual(sweepcap.cmd_rearm(end=self.t0 + 3 * H)["result"], "armed")
        self.assertTrue(ops.cmd_gate(a["InstanceId"])["ready"])

    def test_dry_run_reports_and_writes_nothing(self):
        self.own_box(campaign=G5)
        io_ = self.orphan()["InstanceId"]
        r = sweepcap.cmd_rearm(end=self.t0 + 3 * H, dry_run=True)
        self.assertEqual([d["id"] for d in r["discrepancies"]], [io_])
        self.assertIn("would fail", r["result"])
        self.assertIsNone(sweepcap.recorded(G5))
        self.assertEqual(self.aws.mutating(), [])

    def test_census_is_a_read_only_exact_tag_describe(self):
        self.own_box(campaign=G5)
        self.orphan()
        self.aws.calls.clear()
        got = sweepcap.campaign_census(G5)
        self.assertEqual(len(got), 2)
        self.assertEqual({c[1] for c in self.aws.calls}, {"describe-instances"})
        self.assertEqual(len(self.aws.calls), len(config.REGIONS))
        for c in self.aws.calls:
            self.assertIn(f"Name=tag:{config.POOL_KEY},Values={G5}", c[2])
        self.assertEqual(self.aws.mutating(), [])

    def test_full_rearm_after_orphan_resolved_rearms(self):
        """Once the orphan is gone (resolved by hand, e.g. terminated by its owner), a full rearm restores ARMED."""
        ik, io_ = self.astra_fixture()
        with contextlib.suppress(sweepcap.CapRefused):
            sweepcap.cmd_rearm(end=self.t0 + 3 * H)
        self.aws.instances[io_][1]["State"]["Name"] = "terminated"              # outside the controller
        self.assertEqual(sweepcap.cmd_rearm(end=self.t0 + 3 * H)["result"], "armed")
        g = ops.cmd_gate(ik)
        self.assertTrue(g["ready"], g["why"])


class Unaffected(Census):
    def test_orphan_in_another_campaign_is_ignored(self):
        a = self.own_box(campaign=G5, sir_type="persistent")
        other = self.orphan(campaign="jh-era2-other")["InstanceId"]
        r = sweepcap.cmd_rearm(end=self.t0 + 3 * H)
        self.assertEqual((r["result"], r["discrepancies"]), ("armed", []))
        g = ops.cmd_gate(a["InstanceId"])
        self.assertTrue(g["ready"], g["why"])
        s = sweepcap.cmd_recover_stop(G5)
        self.assertEqual((s["result"], s["orphans"]), ("stopped", []))
        self.assertEqual(self.ec2_state(other), "running")
        self.assertEqual(self.touched(other), [])

    def test_empty_bootstrap_records_a_cap_before_the_first_boot(self):
        r = sweepcap.cmd_rearm(end=self.t0 + 10 * H)                            # cap T+12h: recorded, no box yet
        self.assertEqual((r["result"], r["results"], r["discrepancies"]), ("armed", [], []))
        e = sweepcap.recorded(G5)
        self.assertEqual((e["status"], e["receipt"]["boxes"]), ("armed", {}))
        self.assertIsNone(sweepcap.receipt_problem(G5, e))

    def test_empty_bootstrap_then_first_launch_gates_ready(self):
        sweepcap.cmd_rearm(end=self.t0 + 4 * H)
        res = self.up()
        self.assertEqual(res["result"], "ok", res)

    def test_empty_recover_is_stopped(self):
        self.assertEqual(sweepcap.cmd_recover_stop(G5)["result"], "stopped")

    def test_near_name_tag_is_not_counted(self):
        """Exact equality: <campaign>-x, a prefix and a different case are other campaigns, even if a describe
        (e.g. a wildcard-tolerant filter) returned them."""
        a = self.own_box(campaign=G5)
        near = [self.orphan(campaign=c)["InstanceId"] for c in (G5 + "-x", G5[:-1], G5.upper(), "x" + G5)]
        real = self.aws.h_describe_instances

        def loose(args, region):                                                # ignores the tag filter
            args = [x for x in args if not x.startswith("Name=tag:")]
            return real(args, region)
        self.aws.h_describe_instances = loose
        self.assertEqual({c["id"] for c in sweepcap.campaign_census(G5)}, {a["InstanceId"]})
        self.aws.h_describe_instances = real
        r = sweepcap.cmd_rearm(end=self.t0 + 3 * H)
        self.assertEqual((r["result"], r["discrepancies"]), ("armed", []))
        self.assertTrue(ops.cmd_gate(a["InstanceId"])["ready"])
        for n in near:
            self.assertEqual(self.touched(n), [])

    def test_non_exempt_campaign_up_does_no_census(self):
        self.orphan(campaign="smoke")
        self.aws.calls.clear()
        with contextlib.suppress(Exception):
            ops.cmd_up(campaign="smoke", lanes=4, hours=1, max_usd=None, approve=True, regions=["us-east-2"],
                       types=["g7e.4xlarge"], spot_type="one-time")
        self.assertFalse(any(f"Name=tag:{config.POOL_KEY},Values=smoke" in c[2] for c in self.aws.calls))
        self.assertIsNone(sweepcap.recorded("smoke"))

