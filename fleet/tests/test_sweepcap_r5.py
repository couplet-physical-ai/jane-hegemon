"""Council astra-g5-idlesweep-r5 (council-astra2) on idlesweep-cap.v5.patch (e76e83947e52...): HOLD on one live-
ownership mismatch. Repro: two recorded, attested, ready boxes A and B of jh-era2-rehearse-g5, both keeping the exact
campaign tag; B's exowatt:controller tag is removed in the mock. The live census returns both ids, one without the
controller tag, and guard.may_touch(B) is False, yet v5's census_discrepancies returned 0 (it skipped every id in the
local active roster before any ownership check): gate(A) stayed ready, the campaign ARMED, and with B already stopped
recover reported aggregate `stopped` with orphans [] although B's step was `FAILED: GuardError`.

v6: a census id that is an active record of the campaign matches only if its live instance passes guard.may_touch
(the same check every mutation uses). A recorded box that fails it is a discrepancy: the receipt and every box's
ready state are revoked (campaign failed, not dispatchable), recover never reports aggregate `stopped` while any box
failed the ownership check or any per-box step FAILED, and the box is never adopted or touched.

The two repro tests use only API that v5 and v6 share (cmd_rearm, cmd_gate, cmd_up, cmd_recover_stop,
campaign_census, census_discrepancies, recorded, dispatch_problem, main), so under v5 they fail on behaviour."""
import contextlib
import io
import json

from fleet import config, guard, ops, state, sweepcap
from fleet.tests.test_sweepcap_r1 import G5, H
from fleet.tests.test_sweepcap_r4 import Census


class _Pair(Census):
    def drop_controller_tag(self, iid):
        """Mock only: the live instance loses exowatt:controller; its exact G5 lane-pool tag and record stay."""
        d = self.aws.instances[iid][1]
        d["Tags"] = [t for t in d["Tags"] if t["Key"] != config.CONTROLLER_KEY]

    def armed_pair(self, b_stopped=False):
        """A and B: recorded, rearmed (ARMED receipt), attested and gated ready; then (optionally B stopped, as an
        owned box, through the controller) B loses its controller tag. -> (A id, B id)."""
        a = self.own_box(campaign=G5, sir_type="persistent")["InstanceId"]
        b = self.own_box(campaign=G5, sir_type="persistent")["InstanceId"]
        r = sweepcap.cmd_rearm(end=self.t0 + 3 * H)
        self.assertEqual((r["result"], r["discrepancies"]), ("armed", []))
        for i in (a, b):
            g = ops.cmd_gate(i)
            self.assertTrue(g["ready"], g["why"])
        self.assertIsNone(sweepcap.dispatch_problem(G5, self.t0))
        if b_stopped:
            self.aws.instances[b][1]["State"]["Name"] = "stopped"
            ops._sync()
            self.assertEqual(state.load()["boxes"][b]["state"], "stopped")
        self.drop_controller_tag(b)
        self.aws.calls.clear()
        return a, b

    def assert_census_sees_the_mismatch(self, a, b):
        census = sweepcap.campaign_census(G5)
        self.assertEqual({c["id"] for c in census}, {a, b})                        # 2 ids
        self.assertEqual([c["id"] for c in census if c.get("controller") != config.CONTROLLER], [b])   # 1 no ctl
        st = state.load()
        self.assertFalse(guard.may_touch(self.aws.instances[b][1], st)[0])          # the production guard
        self.assertTrue(guard.may_touch(self.aws.instances[a][1], st)[0])
        disc = sweepcap.census_discrepancies(G5, st, census)
        self.assertEqual([d["id"] for d in disc], [b])                              # v5: [] (ID membership only)
        self.assertIn("controller", disc[0]["why"])

    def assert_campaign_revoked(self):
        e = sweepcap.recorded(G5)
        self.assertEqual(e["status"], "failed")
        self.assertNotIn("receipt", e)
        self.assertIsNotNone(sweepcap.receipt_problem(G5, e))
        self.assertIsNotNone(sweepcap.dispatch_problem(G5, self.t0))
        self.assertTrue(all(not x.get("ready") for x in state.active_boxes(state.load(), G5)))


class LiveOwnership(_Pair):

    def test_tracked_box_without_controller_tag_and_known_good_box_both_running(self):
        a, b = self.armed_pair()
        self.assert_census_sees_the_mismatch(a, b)
        # gate(A): not ready (v5: ready, campaign stayed ARMED); receipt and readiness revoked
        g = ops.cmd_gate(a)
        self.assertFalse(g["ready"], g["why"])
        self.assertIn(b, g["why"])
        self.assert_campaign_revoked()
        # up refuses; a full rearm and a --box rearm cannot restore ARMED while B fails ownership
        with self.assertRaises(ops.Refused):
            self.up()
        self.assertEqual(self.aws.ops("run-instances"), [])
        with self.assertRaises(sweepcap.CapRefused) as cm:
            sweepcap.cmd_rearm(end=self.t0 + 3 * H)
        self.assertIn(b, str(cm.exception))
        with self.assertRaises(sweepcap.CapRefused):
            sweepcap.cmd_rearm(end=self.t0 + 3 * H, box_id=a)
        self.assert_campaign_revoked()
        # recover: A (owned) is still stopped safely; B is listed with its observed state, untouched, no success
        r = sweepcap.cmd_recover_stop(G5)
        self.assertNotEqual(r["result"], "stopped")
        self.assertEqual(r["result"], "incomplete")
        rows = {x["id"]: x for x in r["results"]}
        self.assertEqual(rows[a]["receipt"]["ec2_state"], "stopped")
        self.assertTrue(rows[b]["result"].startswith("FAILED: GuardError"), rows[b]["result"])
        self.assertEqual([(o["id"], o["state"]) for o in r["orphans"]], [(b, "running")])
        self.assertIn(b, r["why"])
        self.assertEqual(self.ec2_state(b), "running")
        self.assertEqual(sweepcap.recorded(G5)["status"], "incomplete")
        self.assertIsNotNone(sweepcap.dispatch_problem(G5, self.t0))
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(sweepcap.main(["recover", "--stop"]), 2)
        self.assertNotEqual(json.loads(buf.getvalue())["result"], "stopped")
        # never adopted or touched after the loss of ownership: no mutating call names B, its tags are unchanged
        self.assertEqual(self.touched(b), [])
        self.assertNotIn(config.CONTROLLER_KEY, self.tags(self.aws.instances[b][1]))

    def test_tracked_box_without_controller_tag_already_stopped(self):
        a, b = self.armed_pair(b_stopped=True)
        self.assert_census_sees_the_mismatch(a, b)
        g = ops.cmd_gate(a)
        self.assertFalse(g["ready"], g["why"])
        self.assertIn(b, g["why"])
        self.assert_campaign_revoked()
        with self.assertRaises(ops.Refused):
            self.up()
        # recover with B already stopped: B's EC2 observation (stopped) is valid, its membership in the confirmed
        # controlled set is not; v5 said `stopped`, orphans [] despite B's FAILED: GuardError
        r = sweepcap.cmd_recover_stop(G5)
        self.assertNotEqual(r["result"], "stopped")
        self.assertEqual(r["result"], "incomplete")
        rows = {x["id"]: x for x in r["results"]}
        self.assertEqual(rows[a]["receipt"]["ec2_state"], "stopped")
        self.assertTrue(rows[b]["result"].startswith("FAILED: GuardError"), rows[b]["result"])
        self.assertEqual(rows[b]["receipt"]["ec2_state"], "stopped")
        self.assertEqual([(o["id"], o["state"]) for o in r["orphans"]], [(b, "stopped")])
        self.assertIn("GuardError", r["why"])
        e = sweepcap.recorded(G5)
        self.assertEqual(e["status"], "incomplete")
        self.assertNotIn("receipt", e)
        self.assertIsNotNone(sweepcap.dispatch_problem(G5, self.t0))
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(sweepcap.main(["recover", "--stop"]), 2)
        self.assertEqual(json.loads(buf.getvalue())["result"], "incomplete")
        self.assertEqual(self.touched(b), [])
        self.assertNotIn(config.CONTROLLER_KEY, self.tags(self.aws.instances[b][1]))


class LiveOwnershipControls(_Pair):
    """Green on v5 and v6: the known-good pair without the tag loss, and the restoration path."""

    def test_two_owned_boxes_stay_armed_and_recover_stopped(self):
        a = self.own_box(campaign=G5, sir_type="persistent")["InstanceId"]
        b = self.own_box(campaign=G5, sir_type="persistent")["InstanceId"]
        self.assertEqual(sweepcap.cmd_rearm(end=self.t0 + 3 * H)["result"], "armed")
        for i in (a, b):
            self.assertTrue(ops.cmd_gate(i)["ready"])
        self.assertEqual(sweepcap.census_discrepancies(G5, state.load(), sweepcap.campaign_census(G5)), [])
        self.assertEqual(sweepcap.recorded(G5)["status"], "armed")
        r = sweepcap.cmd_recover_stop(G5)
        self.assertEqual((r["result"], r["orphans"]), ("stopped", []))

    def test_ownership_restored_by_hand_then_full_rearm_rearms(self):
        a, b = self.armed_pair()
        self.assertFalse(ops.cmd_gate(a)["ready"])
        d = self.aws.instances[b][1]                                             # resolved outside the controller
        d["Tags"].append({"Key": config.CONTROLLER_KEY, "Value": config.CONTROLLER})
        self.assertEqual(sweepcap.cmd_rearm(end=self.t0 + 3 * H)["result"], "armed")
        self.assertTrue(ops.cmd_gate(a)["ready"])
