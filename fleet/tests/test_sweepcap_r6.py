"""Council gate5-fable 626422a8 (fable) on idlesweep-cap.v6.patch (1f5d53cea73e...): NOT CONFIRMED on one case. A
RECORDED box B of jh-era2-rehearse-g5 whose exowatt:lane-pool tag is changed to another campaign, or removed. The census
asks EC2 only for boxes carrying the campaign tag, so B is not in the answer and the v6 ownership check never runs on
it: 0 discrepancies, the record stays ARMED with its receipt, gate(A) says ready, dispatch_problem is None; a full
rearm is refused ("nothing changed") but the record still says armed; past the cap the sweep cannot stop B (the guard
refuses, one ALERT line) and B keeps running.

v7: every ACTIVE recorded box of the campaign that the tag census did not return is read by its instance id (one
read-only describe-instances by id in its recorded region). Nonterminal and failing guard.may_touch -> a discrepancy
like the others: campaign failed, no receipt, every box not ready, and B is never adopted or touched. Terminated,
shutting-down or NotFound -> gone, as the census already treats gone boxes (no discrepancy, the record is not changed
by the census).

The tests use only API that v6 and v7 share (cmd_rearm, cmd_gate, cmd_up, cmd_recover_stop, cmd_idle_sweep,
campaign_census, census_discrepancies, recorded, dispatch_problem, main), so under v6 they fail on behaviour."""
import contextlib
import io
import json

from fleet import aws, config, guard, ops, state, sweepcap
from fleet.tests.test_sweepcap_r1 import G5, H
from fleet.tests.test_sweepcap_r4 import Census

OTHER = "jh-era2-pool"          # Fable's "another campaign"


class _PoolTag(Census):
    def set_pool(self, iid, value):
        """Mock only: the live instance's exowatt:lane-pool tag is changed (value) or removed (None)."""
        d = self.aws.instances[iid][1]
        d["Tags"] = [t for t in d["Tags"] if t["Key"] != config.POOL_KEY] + (
            [{"Key": config.POOL_KEY, "Value": value}] if value is not None else [])

    def armed_pair(self):
        a = self.own_box(campaign=G5, sir_type="persistent")["InstanceId"]
        b = self.own_box(campaign=G5, sir_type="persistent")["InstanceId"]
        r = sweepcap.cmd_rearm(end=self.t0 + 3 * H)
        self.assertEqual((r["result"], r["discrepancies"]), ("armed", []))
        for i in (a, b):
            g = ops.cmd_gate(i)
            self.assertTrue(g["ready"], g["why"])
        self.assertIsNone(sweepcap.dispatch_problem(G5, self.t0))
        return a, b

    def assert_campaign_revoked(self):
        e = sweepcap.recorded(G5)
        self.assertEqual(e["status"], "failed")
        self.assertNotIn("receipt", e)
        self.assertIsNotNone(sweepcap.receipt_problem(G5, e))
        self.assertIsNotNone(sweepcap.dispatch_problem(G5, self.t0))
        self.assertTrue(all(not x.get("ready") for x in state.active_boxes(state.load(), G5)))

    def run_case(self, newpool):
        a, b = self.armed_pair()
        self.set_pool(b, newpool)
        tags_b = json.dumps(self.tags(self.aws.instances[b][1]), sort_keys=True)
        self.aws.calls.clear()
        st = state.load()
        self.assertFalse(guard.may_touch(self.aws.instances[b][1], st)[0])          # the production guard
        census = sweepcap.campaign_census(G5)
        self.assertIn(b, {c["id"] for c in census})                                 # v6: only A (tag read only)
        self.assertEqual(self.aws.mutating(), [])                                   # the census is read-only
        by_id = [c for c in self.aws.calls if c[1] == "describe-instances" and "--instance-ids" in c[2]]
        self.assertEqual([(c[2][c[2].index("--instance-ids") + 1], c[3]) for c in by_id],
                         [(b, "us-east-2")])                                        # one by-id read, B, its region
        disc = sweepcap.census_discrepancies(G5, st, census)
        self.assertEqual([d["id"] for d in disc], [b])                              # v6: []
        self.assertIn("lane-pool", disc[0]["why"])
        # gate(A): not ready, why names B; receipt and readiness revoked (v6: ready, ARMED, receipt kept)
        g = ops.cmd_gate(a)
        self.assertFalse(g["ready"], g["why"])
        self.assertIn(b, g["why"])
        self.assert_campaign_revoked()
        # up refused before any launch; a full and a --box rearm cannot restore ARMED (v6: refused, record armed)
        with self.assertRaises(ops.Refused):
            self.up()
        self.assertEqual(self.aws.ops("run-instances"), [])
        with self.assertRaises(sweepcap.CapRefused) as cm:
            sweepcap.cmd_rearm(end=self.t0 + 3 * H)
        self.assertIsInstance(cm.exception, sweepcap.RearmFailed)
        self.assertIn(b, str(cm.exception))
        with self.assertRaises(sweepcap.CapRefused):
            sweepcap.cmd_rearm(end=self.t0 + 3 * H, box_id=a)
        self.assert_campaign_revoked()
        # recover: A stopped through the controller; B listed with its observed state, untouched, no success
        r = sweepcap.cmd_recover_stop(G5)
        self.assertEqual(r["result"], "incomplete")
        rows = {x["id"]: x for x in r["results"]}
        self.assertEqual(rows[a]["receipt"]["ec2_state"], "stopped")
        self.assertTrue(rows[b]["result"].startswith("FAILED: GuardError"), rows[b]["result"])
        self.assertEqual([(o["id"], o["state"]) for o in r["orphans"]], [(b, "running")])
        self.assertIsNotNone(sweepcap.dispatch_problem(G5, self.t0))
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(sweepcap.main(["recover", "--stop"]), 2)
        self.assertNotEqual(json.loads(buf.getvalue())["result"], "stopped")
        # never adopted or touched: no mutating call names B, its tags and EC2 state are unchanged, record not adopted
        self.assertEqual(self.touched(b), [])
        self.assertEqual(json.dumps(self.tags(self.aws.instances[b][1]), sort_keys=True), tags_b)
        self.assertEqual(self.ec2_state(b), "running")


class PoolTagLost(_PoolTag):
    def test_recorded_box_pool_tag_changed_to_another_campaign(self):
        self.run_case(OTHER)

    def test_recorded_box_pool_tag_removed(self):
        self.run_case(None)


class FableCase6b(_PoolTag):
    """Fable's case file fprobe/test_fable_cap6b.py (sha256 9b42f73c284e4c772cdf065af6f308aaf7dd3853ec89a484666250e0e1e610bb)
    with its printed observations turned into assertions, on this module's fixture: both pool-tag values in sequence,
    then a full rearm, then the idle sweep past the cap."""

    def test_fable_cap6b_sequence(self):
        a, b = self.armed_pair()
        for newpool in (OTHER, None):
            with self.subTest(pool=newpool):
                self.set_pool(b, newpool)
                st = state.load()
                self.assertFalse(guard.may_touch(self.aws.instances[b][1], st)[0])
                disc = sweepcap.census_discrepancies(G5, st, sweepcap.campaign_census(G5))
                self.assertEqual(len(disc), 1)                                       # v6: 0
                self.assertFalse(ops.cmd_gate(a).get("ready"))                       # v6: True
                e = sweepcap.recorded(G5)
                self.assertNotEqual(e.get("status"), "armed")                        # v6: armed
                self.assertNotIn("receipt", e)                                       # v6: receipt kept
                self.assertIsNotNone(sweepcap.dispatch_problem(G5, self.clock[0]))  # v6: None
        n0 = len(self.aws.calls)
        with self.assertRaises(sweepcap.CapRefused) as cm:                           # v6: CapRefused, still armed
            sweepcap.cmd_rearm(end=self.t0 + 3 * H)
        self.assertIsInstance(cm.exception, sweepcap.RearmFailed)
        e = sweepcap.recorded(G5)
        self.assertEqual(e.get("status"), "failed")
        self.assertNotIn("receipt", e)
        # past the cap: the sweep still never touches B (it is not ours to touch), and the campaign is not dispatchable
        self.set_pool(b, OTHER)
        self.clock[0] = self.t0 + 6 * H + 5
        ops.cmd_idle_sweep(dry_run=False, prefix="jh-era2-")
        self.assertEqual([c for c in self.aws.calls[n0:] if (c[0], c[1]) in aws.MUTATING_OPS and b in c[2]], [])
        self.assertEqual(self.ec2_state(b), "running")
        self.assertIsNotNone(sweepcap.dispatch_problem(G5, self.clock[0]))


class GoneAndControls(_PoolTag):
    """Gone boxes keep the existing census semantics (terminated, shutting-down, NotFound: not a discrepancy, the record
    is not changed by the census); an owned pair stays armed and does no by-id read; a restored tag + full rearm arms."""

    def _gone(self, how):
        a, b = self.armed_pair()
        self.set_pool(b, OTHER)
        if how == "not found":
            del self.aws.instances[b]
        else:
            self.aws.instances[b][1]["State"]["Name"] = how
        self.aws.calls.clear()
        st = state.load()
        census = sweepcap.campaign_census(G5)
        self.assertEqual({c["id"] for c in census}, {a})
        self.assertEqual(sweepcap.census_discrepancies(G5, st, census), [])
        self.assertEqual(self.aws.mutating(), [])
        self.assertEqual(state.load()["boxes"][b].get("active", True), st["boxes"][b].get("active", True))
        e = sweepcap.recorded(G5)
        self.assertEqual(e["status"], "armed")
        self.assertIn("receipt", e)

    def test_recorded_box_terminated_is_gone(self):
        self._gone("terminated")

    def test_recorded_box_shutting_down_is_gone(self):
        self._gone("shutting-down")

    def test_recorded_box_not_found_is_gone(self):
        self._gone("not found")

    def test_owned_pair_needs_no_by_id_read(self):
        a, b = self.armed_pair()
        self.aws.calls.clear()
        self.assertEqual({c["id"] for c in sweepcap.campaign_census(G5)}, {a, b})
        self.assertEqual(len(self.aws.calls), len(config.REGIONS))
        self.assertFalse(any("--instance-ids" in c[2] for c in self.aws.calls))

    def test_pool_tag_restored_by_hand_then_full_rearm_rearms(self):
        a, b = self.armed_pair()
        self.set_pool(b, None)
        self.assertFalse(ops.cmd_gate(a)["ready"])
        self.assert_campaign_revoked()
        self.set_pool(b, G5)
        self.assertEqual(sweepcap.cmd_rearm(end=self.t0 + 3 * H)["result"], "armed")
        g = ops.cmd_gate(a)
        self.assertTrue(g["ready"], g["why"])
