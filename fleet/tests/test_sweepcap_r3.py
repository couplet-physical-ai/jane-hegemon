"""Council astra-g5-idlesweep-r3 on idlesweep-cap.v3.patch (aee3d453): YES on the per-box deadline check, plus one
more gate. Repro: two running boxes armed at T+8h; a rearm to T+5h verifies box 1 and fails box 2 (its read-backs
stay T+8h), so the campaign is recorded `failed`. v3: a direct `cmd_gate` on box 1 still returned ready, because the
gate checked only that box against the recorded cap, never the campaign's status.

v4: anything that permits running work (fleet up, every launch / start call, the health gate, GPU and CPU) needs ONE
current campaign-level ARMED receipt, written only by a successful rearm of ALL the campaign's boxes, plus a matching
actual attestation of every running box of the campaign. A failed rearm records `failed`, drops the receipt and marks
every box of the campaign not ready; the only ways out are a full successful rearm or `sweepcap recover --stop`.

The repro tests use only API that v3 and v4 share (cmd_rearm, cmd_gate, cmd_up, recorded, record_cap), so under v3
they fail on behaviour; the recover tests call the new cmd_recover_stop."""
from fleet import config, ops, state, sweepcap
from fleet.tests.fakes import probe_out
from fleet.tests.test_sweepcap_r1 import G5, H, Base


class StaleFor:
    """create-tags is acknowledged for every box, but never becomes visible on the boxes in `stale` (so their tags and
    on-box timer stay at the old cap). `heal()` makes the next writes land everywhere."""

    def __init__(self, fake, stale):
        self.fake, self.stale = fake, set(stale)
        self.real = fake.h_create_tags
        fake.h_create_tags = self.create

    def create(self, args, region):
        ids = self.fake._vals(args, "--resources")
        if any(i in self.stale for i in ids):
            return {}
        return self.real(args, region)

    def heal(self):
        self.stale = set()


class MixedRearm(Base):
    def _two_boxes_failed_rearm(self, gate_first=False):
        a, b = self.own_box(campaign=G5), self.own_box(campaign=G5)
        ia, ib = a["InstanceId"], b["InstanceId"]
        old = sweepcap.cmd_rearm(end=self.t0 + 6 * H)                    # T+8h on both, armed
        self.assertEqual((old["result"], old["cap"] - self.t0), ("armed", 8 * H))
        if gate_first:
            self.assertTrue(ops.cmd_gate(ia)["ready"])
            self.assertTrue(ops.cmd_gate(ib)["ready"])
        stale = StaleFor(self.aws, [ib])
        with self.assertRaises(sweepcap.RearmFailed) as cm:
            sweepcap.cmd_rearm(end=self.t0 + 3 * H)                      # T+5h: box a ok, box b stays T+8h
        rows = {r["id"]: r for r in cm.exception.result["results"]}
        new = self.t0 + 5 * H
        self.assertEqual((rows[ia]["verified"], rows[ia]["autooff"]["deadline"]), (True, new))
        self.assertEqual((rows[ib]["verified"], rows[ib]["autooff"]["deadline"]), (False, old["cap"]))
        self.assertEqual(sweepcap.recorded(G5)["status"], "failed")
        return ia, ib, new, stale

    def test_astra_repro_gate_on_the_correct_box_is_not_ready(self):
        """The r3 repro: after the failed mixed rearm, cmd_gate on the CORRECT 5h box must not report ready."""
        ia, ib, new, _ = self._two_boxes_failed_rearm()
        g = ops.cmd_gate(ia)
        self.assertFalse(g["ready"], g["why"])
        self.assertIn("failed", g["why"])
        self.assertFalse(state.load()["boxes"][ia]["ready"])
        self.assertFalse(ops.cmd_gate(ib)["ready"])

    def test_failed_rearm_unreadies_every_box_of_the_campaign(self):
        """Boxes gated ready under the old receipt stop being dispatchable the moment the rearm fails."""
        ia, ib, _, _ = self._two_boxes_failed_rearm(gate_first=True)
        boxes = state.load()["boxes"]
        self.assertEqual((boxes[ia]["ready"], boxes[ib]["ready"]), (False, False))

    def test_up_refused_after_failed_rearm(self):
        self._two_boxes_failed_rearm()
        with self.assertRaises(ops.Refused):
            self.up()
        self.assertEqual(self.aws.ops("run-instances"), [])

    def test_box_rearm_cannot_clear_a_failed_campaign(self):
        """--box re-attests one box at an ARMED cap; it is never a way out of a failed campaign."""
        ia, ib, new, stale = self._two_boxes_failed_rearm()
        stale.heal()
        with self.assertRaises(sweepcap.CapRefused):
            sweepcap.cmd_rearm(end=self.t0 + 3 * H, box_id=ib)
        self.assertEqual(sweepcap.recorded(G5)["status"], "failed")
        self.assertFalse(ops.cmd_gate(ia)["ready"])

    def test_full_rearm_success_recovers_and_gate_is_ready(self):
        """The recover path 1: a full successful rearm of ALL boxes writes the receipt; then the gate is ready."""
        ia, ib, new, stale = self._two_boxes_failed_rearm()
        stale.heal()
        r = sweepcap.cmd_rearm(end=self.t0 + 3 * H)
        self.assertEqual((r["result"], r["cap"]), ("armed", new))
        self.assertTrue(all(x["verified"] for x in r["results"]))
        self.assertEqual(sweepcap.recorded(G5)["status"], "armed")
        ga, gb = ops.cmd_gate(ia), ops.cmd_gate(ib)
        self.assertTrue(ga["ready"], ga["why"])
        self.assertTrue(gb["ready"], gb["why"])

    def test_success_without_failure_is_ready(self):
        a, b = self.own_box(campaign=G5), self.own_box(campaign=G5)
        r = sweepcap.cmd_rearm(end=self.t0 + 3 * H)
        self.assertEqual(r["result"], "armed")
        for d in (a, b):
            g = ops.cmd_gate(d["InstanceId"])
            self.assertTrue(g["ready"], g["why"])


class ReceiptRequired(Base):
    def test_armed_record_without_a_full_rearm_receipt_is_not_dispatchable(self):
        """An `armed` status alone (no receipt of a successful rearm of all boxes) never makes a box ready."""
        d = self.own_box(campaign=G5)
        cap = self.t0 + 5 * H
        sweepcap.record_cap(G5, cap, None, self.t0)                       # status armed, but no rearm happened
        for k, v in ((config.SHUTOFF_KEY, str(cap)), (config.SWEEP_CAP_KEY, str(cap))):
            d["Tags"] = [t for t in d["Tags"] if t["Key"] != k] + [{"Key": k, "Value": v}]
        g = ops.cmd_gate(d["InstanceId"])
        self.assertFalse(g["ready"], g["why"])

    def test_other_running_box_with_a_wrong_timer_blocks_dispatch(self):
        """Matching ACTUAL per-box attestations: one running box of the campaign whose timer no longer matches the
        receipt's cap blocks the gate of every other box."""
        a, b = self.own_box(campaign=G5), self.own_box(campaign=G5)
        sweepcap.cmd_rearm(end=self.t0 + 3 * H)
        self.ssh.probe.wrong[b["InstanceId"]] = self.t0 + 7 * H           # box b's timer drifts
        self.assertFalse(ops.cmd_gate(b["InstanceId"])["ready"])
        g = ops.cmd_gate(a["InstanceId"])
        self.assertFalse(g["ready"], g["why"])
        self.ssh.probe.wrong.clear()
        sweepcap.cmd_rearm(end=self.t0 + 3 * H)                           # full rearm re-attests both
        self.assertTrue(ops.cmd_gate(a["InstanceId"])["ready"])

    def test_receipt_is_tamper_evident(self):
        self.own_box(campaign=G5)
        sweepcap.cmd_rearm(end=self.t0 + 3 * H)
        self.assertIsNone(sweepcap.dispatch_problem(G5, self.t0))
        import json
        d = sweepcap.read_caps()
        d[G5]["receipt"]["cap"] += 1
        with open(sweepcap.caps_path(), "w") as f:
            json.dump(d, f)
        self.assertIn("receipt", sweepcap.dispatch_problem(G5, self.t0))

    def test_launch_after_receipt_gates_ready(self):
        """A box launched by fleet up under the receipt's cap is attested by its own gate (it was not in the rearm)."""
        sweepcap.cmd_rearm(end=self.t0 + 4 * H)
        res = self.up()
        self.assertEqual(res["result"], "ok", res)


class RecoverStop(Base):
    def test_recover_stop_after_failed_rearm(self):
        """The recover path 2: stop every box of the failed campaign, with EC2 receipts; still not dispatchable until
        a full rearm; the full rearm then arms (stopped boxes: tags) and a start + gate is ready."""
        a, b = self.own_box(campaign=G5, sir_type="persistent"), self.own_box(campaign=G5, sir_type="persistent")
        ia, ib = a["InstanceId"], b["InstanceId"]
        sweepcap.cmd_rearm(end=self.t0 + 6 * H)
        stale = StaleFor(self.aws, [ib])
        with self.assertRaises(sweepcap.RearmFailed):
            sweepcap.cmd_rearm(end=self.t0 + 3 * H)
        r = sweepcap.cmd_recover_stop(G5)
        self.assertEqual(r["result"], "stopped")
        self.assertEqual({x["id"]: x["receipt"]["ec2_state"] for x in r["results"]}, {ia: "stopped", ib: "stopped"})
        self.assertEqual(sweepcap.recorded(G5)["status"], "stopped")
        self.assertIsNotNone(sweepcap.dispatch_problem(G5, self.t0))
        with self.assertRaises(ops.Refused):
            self.up()
        stale.heal()
        r2 = sweepcap.cmd_rearm(end=self.t0 + 3 * H)
        self.assertEqual(r2["result"], "armed")
        self.assertIsNone(sweepcap.dispatch_problem(G5, self.t0))
        item = {"region": "us-east-2", "id": ia, "name": "x", "campaign": G5}
        self.assertEqual(ops._start_one(item, 1), ia)
        g = ops.cmd_gate(ia)
        self.assertTrue(g["ready"], g["why"])

    def test_recover_stop_with_a_tenant_stays_failed(self):
        """D18: a box with another tenant is never stopped; recover records the actual state and stays failed."""
        from fleet.tests.fakes import DCV_AGENT
        a = self.own_box(campaign=G5)
        sweepcap.cmd_rearm(end=self.t0 + 6 * H)
        StaleFor(self.aws, [a["InstanceId"]])
        with self.assertRaises(sweepcap.RearmFailed):
            sweepcap.cmd_rearm(end=self.t0 + 3 * H)
        busy = dict(user="puranjay", pid=7, name="python", mem=9000, ours=False, sm=80)
        self.ssh.probe = {"*": probe_out(util=90, apps=[busy, DCV_AGENT], deadline=self.t0 + 8 * H)}
        r = sweepcap.cmd_recover_stop(G5)
        self.assertEqual(r["result"], "failed")
        self.assertEqual(r["results"][0]["receipt"]["ec2_state"], "running")
        self.assertEqual(sweepcap.recorded(G5)["status"], "failed")

    def test_cli_recover_stop(self):
        import contextlib
        import io
        import json
        self.own_box(campaign=G5, sir_type="persistent")
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(sweepcap.main(["recover", "--stop"]), 0)
        self.assertEqual(json.loads(buf.getvalue())["result"], "stopped")
        self.assertEqual(sweepcap.recorded(G5)["status"], "stopped")
