"""Idle-sweep exemption with a hard cap (fleet/sweepcap.py, overseer ruling 8, Gate 5)."""
import io
import json
import time
import unittest
from contextlib import redirect_stdout

from fleet import config, ops, state, sweepcap
from fleet.tests.fakes import FleetTest, inst, probe_out

G5 = "jh-era2-rehearse-g5"
T0 = 1_800_000_000
H = 3600


def tags(cap=None, camp=G5, extra=None):
    t = {config.POOL_KEY: camp, config.CONTROLLER_KEY: config.CONTROLLER}
    if cap is not None:
        t[config.SWEEP_CAP_KEY] = str(cap)
    return t | (extra or {})


class DecideTest(unittest.TestCase):
    def test_constants(self):
        self.assertEqual(config.SWEEP_EXEMPT_CAMPAIGNS, (G5,))
        self.assertEqual(config.SWEEP_CAP_KEY, "exowatt:sweep-cap-at")
        self.assertEqual(config.SWEEP_CAP_MAX_AHEAD_H, 14)
        self.assertEqual(config.SWEEP_CAP_END_MARGIN_H, 2)

    def test_exempt_until_cap(self):
        d = sweepcap.decide(G5, G5, tags(T0 + 5 * H), T0)
        self.assertEqual((d["exempt"], d["action"], d["cap"]), (True, "exempt-until", T0 + 5 * H))
        self.assertIn("exempt until", d["why"])

    def test_stop_once_cap_passes(self):
        self.assertEqual(sweepcap.decide(G5, G5, tags(T0), T0)["action"], "stop")          # now == cap: stop
        self.assertEqual(sweepcap.decide(G5, G5, tags(T0 - 1), T0)["action"], "stop")
        self.assertEqual(sweepcap.decide(G5, G5, tags(T0 + 1), T0)["action"], "exempt-until")
        self.assertIn("passed", sweepcap.decide(G5, G5, tags(T0 - 1), T0)["why"])

    def test_missing_or_unparseable_fails_closed(self):
        d = sweepcap.decide(G5, G5, tags(None), T0)
        self.assertEqual(d["action"], "stop")
        self.assertIn("missing", d["why"])
        for bad in ("", "soon", "2026-12-07T20:00Z", "1.8e9", "-1800000000", " 1800003600", "1800003600.5",
                    "18000036000000", "0x6b49d200"):
            d = sweepcap.decide(G5, G5, tags(bad), T0)
            self.assertEqual(d["action"], "stop", bad)
            self.assertIn("unparseable", d["why"], bad)
        self.assertEqual(sweepcap.decide(G5, G5, None, T0)["action"], "stop")

    def test_refuses_cap_more_than_14h_ahead(self):
        self.assertEqual(sweepcap.decide(G5, G5, tags(T0 + 14 * H), T0)["action"], "exempt-until")
        d = sweepcap.decide(G5, G5, tags(T0 + 14 * H + 1), T0)
        self.assertEqual(d["action"], "stop")
        self.assertIn("more than 14 h ahead", d["why"])

    def test_campaign_from_tag_or_record_never_removes_the_rule(self):
        self.assertTrue(sweepcap.decide(G5, "jh-l1", {}, T0)["exempt"])
        self.assertTrue(sweepcap.decide(None, G5, {}, T0)["exempt"])
        for c in ("jh-era2-rehearse", "jh-era2-rehearse-g6", "jh-l1", "jh-era2-x", None):
            d = sweepcap.decide(c, c, tags(T0 + H, camp=c), T0)
            self.assertEqual((d["exempt"], d["action"]), (False, "keep"), c)

    def test_parse_when(self):
        self.assertEqual(sweepcap.parse_when("1800000000"), T0)
        self.assertEqual(sweepcap.parse_when("2027-01-15T08:00Z"), sweepcap.parse_when("2027-01-15T08:00:00Z"))
        self.assertEqual(sweepcap.iso(sweepcap.parse_when("2026-12-07T20:30:00Z")), "2026-12-07T20:30:00Z")
        for bad in ("2026-12-07 20:30", "tomorrow", "2026-12-07T20:30+00:00"):
            with self.assertRaises(ValueError):
                sweepcap.parse_when(bad)

    def test_rearm_cap_is_end_plus_2h_and_bounded(self):
        self.assertEqual(sweepcap.rearm_cap(T0, end=T0 + 6 * H), T0 + 8 * H)
        self.assertEqual(sweepcap.rearm_cap(T0, cap=T0 + 3 * H), T0 + 3 * H)
        self.assertEqual(sweepcap.rearm_cap(T0, end=T0 + 12 * H), T0 + 14 * H)            # exactly 14 h: allowed
        with self.assertRaisesRegex(ValueError, "more than 14 h"):
            sweepcap.rearm_cap(T0, end=T0 + 12 * H + 1)
        with self.assertRaisesRegex(ValueError, "not in the future"):
            sweepcap.rearm_cap(T0, end=T0 - 2 * H)
        with self.assertRaisesRegex(ValueError, "exactly one"):
            sweepcap.rearm_cap(T0)
        with self.assertRaisesRegex(ValueError, "exactly one"):
            sweepcap.rearm_cap(T0, end=T0, cap=T0 + H)


def described(*insts, region="us-east-2"):
    return [(region, {"Reservations": [{"Instances": list(insts)}]})]


class ListingTest(unittest.TestCase):
    def test_every_instance_listed_with_action(self):
        ours = {"owner": "operator", config.CONTROLLER_KEY: config.CONTROLLER}
        a = inst("g5-1", "us-east-2", tags=ours | tags(T0 + 4 * H), iid="i-a")
        b = inst("g5-2", "us-east-2", tags=ours | tags(T0 - 60), iid="i-b")
        c = inst("g5-3", "us-east-2", tags=ours | tags(None), iid="i-c")
        d = inst("l1-1", "us-east-2", tags=ours | {config.POOL_KEY: "jh-l1"}, iid="i-d")
        e = inst("other", "us-east-2", tags={"owner": "x"}, iid="i-e")
        f = inst("g5-4", "us-east-2", state="stopped", tags=ours | tags(T0 - 60), iid="i-f")
        g = inst("g5-5", "us-east-2", tags={"owner": "x"} | tags(None, extra={config.CONTROLLER_KEY: "x"}), iid="i-g")
        rows = sweepcap.listing_rows(described(a, b, c, d, e, f, g), T0)
        by = {r["id"]: r for r in rows}
        self.assertEqual(len(rows), 7)
        self.assertEqual(by["i-a"]["action"], "exempt-until")
        self.assertEqual(by["i-a"]["cap_iso"], sweepcap.iso(T0 + 4 * H))
        self.assertEqual(by["i-b"]["action"], "stop")
        self.assertEqual(by["i-c"]["action"], "stop")
        self.assertEqual(by["i-d"]["action"], "keep")
        self.assertEqual(by["i-e"]["action"], "keep")
        self.assertIn("not ours", by["i-e"]["why"])
        self.assertEqual(by["i-f"]["action"], "keep")                                     # stopped: nothing to do
        self.assertIn("stopped", by["i-f"]["why"])
        self.assertEqual(by["i-g"]["action"], "keep")                                     # not ours: never touched
        self.assertEqual([r["action"] for r in rows][:3], ["stop", "stop", "exempt-until"])   # stops first
        for r in rows:
            for k in ("id", "campaign", "cap", "action"):
                self.assertIn(k, r)
        txt = sweepcap.format_listing(rows, T0)
        self.assertIn("7 instances: keep 4, stop 2, exempt-until 1", txt)
        self.assertIn(f"exempt-until {sweepcap.iso(T0 + 4 * H)}", txt)

    def test_state_record_campaign_counts(self):
        ours = {config.CONTROLLER_KEY: config.CONTROLLER}
        a = inst("x", "us-east-2", tags=ours, iid="i-a")
        rows = sweepcap.listing_rows(described(a), T0, {"i-a": {"campaign": G5}})
        self.assertEqual((rows[0]["action"], rows[0]["campaign"]), ("stop", G5))

    def test_note_when_shutoff_is_not_the_cap(self):
        for so in (T0 + 12 * H, T0 + 5 * H):                     # later or earlier: both are not aligned
            ours = {config.CONTROLLER_KEY: config.CONTROLLER, config.SHUTOFF_KEY: str(so)}
            a = inst("x", "us-east-2", tags=ours | tags(T0 + 6 * H), iid="i-a")
            self.assertIn("is not the cap", sweepcap.listing_rows(described(a), T0)[0]["note"])
        ours = {config.CONTROLLER_KEY: config.CONTROLLER, config.SHUTOFF_KEY: str(T0 + 6 * H)}
        a = inst("x", "us-east-2", tags=ours | tags(T0 + 6 * H), iid="i-a")
        self.assertEqual(sweepcap.listing_rows(described(a), T0)[0]["note"], "")

    def test_attest_problem(self):
        t = {config.SWEEP_CAP_KEY: str(T0), config.SHUTOFF_KEY: str(T0)}
        self.assertIsNone(sweepcap.attest_problem(t, {"source": "tag", "deadline": T0}))
        self.assertIn("deadline", sweepcap.attest_problem(t, {"source": "tag", "deadline": T0 + 1}))
        self.assertIn("source", sweepcap.attest_problem(t, {"source": "default", "deadline": T0}))
        self.assertIn("is not the cap", sweepcap.attest_problem(t | {config.SHUTOFF_KEY: str(T0 + 1)},
                                                                {"source": "tag", "deadline": T0}))
        self.assertIn("missing", sweepcap.attest_problem({}, {"source": "tag", "deadline": T0}))

    def test_cli_offline_is_pure(self):
        import os
        import tempfile
        ours = {config.CONTROLLER_KEY: config.CONTROLLER}
        a = inst("x", "us-east-2", tags=ours | tags(T0 + H), iid="i-a")
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
            json.dump(described(a)[0][1], f)
        try:
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = sweepcap.main(["dry-run", "--describe-json", f"us-east-2={f.name}", "--now", str(T0), "--json"])
            self.assertEqual(rc, 0)
            out = json.loads(buf.getvalue())
            self.assertEqual(out["rows"][0]["action"], "exempt-until")
        finally:
            os.unlink(f.name)

    def test_live_dry_run_only_describes(self):
        from fleet import aws
        seen = []

        def runner(argv, timeout, stdin):
            seen.append(argv)
            return 0, json.dumps({"Reservations": []}), ""
        aws.set_runner(runner)
        try:
            out = sweepcap.describe_live(["us-east-1", "us-east-2"])
        finally:
            aws.reset_runner()
        self.assertEqual([r for r, _ in out], ["us-east-1", "us-east-2"])
        self.assertEqual(len(seen), 2)
        for a in seen:
            self.assertEqual(a[:5], ["timeout", "60", "aws", "ec2", "describe-instances"])
            self.assertIn("--no-cli-pager", a)
        self.assertIn(("ec2", "describe-instances"), aws.READ_OPS)


class SweepTest(FleetTest):
    def g5_box(self, cap=None, **kw):
        d = self.own_box(campaign=G5, sir_type="persistent", **kw)
        if cap is not None:
            d["Tags"].append({"Key": config.SWEEP_CAP_KEY, "Value": str(cap)})
        return d

    def run_at(self, t, fn):
        ops._now = lambda: t
        try:
            return fn()
        finally:
            ops._now = time.time

    def test_idle_exempt_box_is_kept_until_cap(self):
        d = self.g5_box(cap=T0 + 6 * H)
        self.ssh.probe["*"] = probe_out(util=0, uptime=7200)
        self.run_at(T0, ops.cmd_idle_sweep)
        r = self.run_at(T0 + 2 * H, lambda: ops.cmd_idle_sweep(prefix="jh-era2-"))["results"][0]
        self.assertIn("exempt until", r["result"])
        self.assertEqual(r["cap"], T0 + 6 * H)
        self.assertEqual(self.aws.mutating(), [])
        self.assertEqual(state.load()["boxes"][d["InstanceId"]]["idle_since"], T0)          # still recorded
        r = self.run_at(T0 + 6 * H - 1, ops.cmd_idle_sweep)["results"][0]
        self.assertIn("exempt until", r["result"])
        self.assertEqual(self.aws.mutating(), [])

    def test_cap_passed_stops_even_busy(self):
        d = self.g5_box(cap=T0 + H)
        self.ssh.probe["*"] = probe_out(util=55, uptime=7200, lanes=[{"lane": "l1", "alive": True}])
        r = self.run_at(T0 + H, ops.cmd_idle_sweep)["results"][0]
        self.assertTrue(r["cap_stop"])
        self.assertEqual(r["result"], "stopped")
        self.assertEqual([c[1] for c in self.aws.mutating()], ["stop-instances"])
        self.assertEqual(state.load()["boxes"][d["InstanceId"]]["state"], "stopped")

    def test_cap_passed_dry_run_would_stop(self):
        self.g5_box(cap=T0 - 1)
        self.ssh.probe["*"] = probe_out(util=55, uptime=7200, lanes=[{"lane": "l1", "alive": True}])
        r = self.run_at(T0, lambda: ops.cmd_idle_sweep(dry_run=True, prefix="jh-era2-"))["results"][0]
        self.assertEqual(r["result"], "would stop (dry run)")    # era2_sweep_booked.py acts on exactly this string
        self.assertTrue(r["cap_stop"])
        self.assertEqual(self.aws.mutating(), [])

    def test_missing_cap_stops_at_once(self):
        self.g5_box(cap=None)
        self.ssh.probe["*"] = probe_out(util=0, uptime=60)                 # fresh box, not idle 15 min yet
        r = self.run_at(T0, ops.cmd_idle_sweep)["results"][0]
        self.assertEqual(r["result"], "stopped")
        self.assertIn("missing", r["cap_why"])

    def test_unparseable_and_far_cap_stop(self):
        self.g5_box(cap="tomorrow")
        self.ssh.probe["*"] = probe_out(util=0, uptime=60)
        r = self.run_at(T0, ops.cmd_idle_sweep)["results"][0]
        self.assertEqual(r["result"], "stopped")
        self.assertIn("unparseable", r["cap_why"])

    def test_far_cap_stops(self):
        self.g5_box(cap=T0 + 15 * H)
        self.ssh.probe["*"] = probe_out(util=0, uptime=60)
        r = self.run_at(T0, ops.cmd_idle_sweep)["results"][0]
        self.assertEqual(r["result"], "stopped")
        self.assertIn("14 h", r["cap_why"])

    def test_cap_stop_does_not_need_ssh(self):
        d = self.g5_box(cap=T0 - 1)
        self.ssh.down.add(d["InstanceId"])
        r = self.run_at(T0, ops.cmd_idle_sweep)["results"][0]
        self.assertEqual(r["result"], "stopped")

    def test_other_campaigns_unchanged(self):
        d = self.own_box(campaign="jh-era2-x", sir_type="persistent")
        d["Tags"].append({"Key": config.SWEEP_CAP_KEY, "Value": str(T0 + 10 * H)})      # a cap on a non-exempt box
        self.ssh.probe["*"] = probe_out(util=0, uptime=7200)
        self.assertIn("idle 0 min", self.run_at(T0, ops.cmd_idle_sweep)["results"][0]["result"])
        self.assertEqual(self.run_at(T0 + 16 * 60, ops.cmd_idle_sweep)["results"][0]["result"], "stopped")

    def test_guard_refusal_is_loud_and_other_boxes_still_swept(self):
        a = self.g5_box(cap=T0 - 1)
        a["Tags"] = [t for t in a["Tags"] if t["Key"] != config.CONTROLLER_KEY] + [
            {"Key": config.CONTROLLER_KEY, "Value": "someone-else"}]
        from fleet.tests.fakes import inst as mk
        b = self.aws.add("us-east-2", mk("jh-other-1", "us-east-2", "g7e.4xlarge", tags={
            "owner": "operator", "exowatt:owner": "operator@example.com", config.CONTROLLER_KEY: config.CONTROLLER,
            config.POOL_KEY: "jh-era2-x", config.SHUTOFF_KEY: "9999999999"}))
        with state.locked() as st:
            state.record_box(st, b["InstanceId"], region="us-east-2", type="g7e.4xlarge", name="jh-other-1",
                             campaign="jh-era2-x", state="running", ip=b["PublicIpAddress"], lanes=4, started_at=1)
        self.ssh.probe["*"] = probe_out(util=0, uptime=7200)
        res = self.run_at(T0, ops.cmd_idle_sweep)["results"]
        by = {r["id"]: r for r in res}
        self.assertIn(b["InstanceId"], by)
        self.assertTrue(by[a["InstanceId"]]["cap_stop"])
        self.assertTrue(by[a["InstanceId"]]["result"].startswith("ALERT cap stop failed: GuardError"))
        self.assertIn("idle 0 min", by[b["InstanceId"]]["result"])
        self.assertNotIn(("ec2", "stop-instances"), [(c[0], c[1]) for c in self.aws.mutating()
                                                      if a["InstanceId"] in c[2]])


class TagProbe(dict):
    """FakeSsh.probe stand-in: every box's gpubox-autooff --dry-run reports deadline = its CURRENT shutoff-at tag
    (source=tag), as the real timer does; `wrong[iid] = deadline` forces a mismatch."""

    def __init__(self, fake_aws, **kw):
        super().__init__()
        self.fake, self.kw, self.wrong = fake_aws, kw, {}

    def get(self, key, default=None):
        if key in self.fake.instances:
            t = {x["Key"]: x["Value"] for x in self.fake.instances[key][1]["Tags"]}
            dl = self.wrong.get(key, int(t.get(config.SHUTOFF_KEY) or 0))
            return probe_out(deadline=dl, **self.kw)
        return default


class RearmTest(FleetTest):
    def setUp(self):
        super().setUp()
        ops._now = lambda: T0
        self.ssh.probe = TagProbe(self.aws)

    def tearDown(self):
        ops._now = time.time
        super().tearDown()

    def tag(self, d, k=config.SWEEP_CAP_KEY):
        return {t["Key"]: t["Value"] for t in d["Tags"]}.get(k)

    def test_rearm_sets_end_plus_2h_shutoff_is_cap_and_attests(self):
        d = self.own_box(campaign=G5)
        other = self.own_box(campaign="jh-l1")
        r = sweepcap.cmd_rearm(end=T0 + 6 * H)
        self.assertEqual((r["cap"], r["result"]), (T0 + 8 * H, "armed"))
        self.assertEqual(self.tag(d), str(T0 + 8 * H))
        self.assertEqual(self.tag(d, config.SHUTOFF_KEY), str(T0 + 8 * H))                 # on-box autooff = cap
        self.assertIsNone(self.tag(other))
        row = r["results"][0]
        self.assertEqual((row["shutoff_aligned"], row["verified"], row["write"]), (T0 + 8 * H, True, "tagged"))
        self.assertEqual(sweepcap.recorded(G5)["status"], "armed")
        (ct,) = self.aws.ops("create-tags")
        self.assertIn(f"Key={config.SHUTOFF_KEY},Value={T0 + 8 * H}", ct[2])
        self.assertIn(f"Key={config.SWEEP_CAP_KEY},Value={T0 + 8 * H}", ct[2])
        self.assertTrue(all(other["InstanceId"] not in c[2] for c in self.aws.mutating()))

    def test_rearm_bump_per_night(self):
        d = self.own_box(campaign=G5)
        sweepcap.cmd_rearm(end=T0 + 4 * H)
        self.assertEqual(self.tag(d), str(T0 + 6 * H))
        r = sweepcap.cmd_rearm(end=T0 + 7 * H)
        self.assertEqual(r["results"][0]["old_cap"], str(T0 + 6 * H))
        self.assertEqual((self.tag(d), self.tag(d, config.SHUTOFF_KEY)), (str(T0 + 9 * H), str(T0 + 9 * H)))

    def test_rearm_refuses_far_past_and_other_campaign(self):
        self.own_box(campaign=G5)
        for kw in ({"end": T0 + 13 * H}, {"cap": T0 + 14 * H + 1}, {"end": T0 - 3 * H},
                   {"cap": T0 + 12 * H + 1}):                         # > 12 h with a box: timer cannot hold it
            with self.assertRaises(sweepcap.CapRefused):
                sweepcap.cmd_rearm(**kw)
        with self.assertRaises(sweepcap.CapRefused):
            sweepcap.cmd_rearm(end=T0 + H, campaign="jh-l1")
        self.assertEqual(self.aws.mutating(), [])
        self.assertEqual(sweepcap.read_caps(), {})

    def test_record_up_to_14h_without_boxes(self):
        r = sweepcap.cmd_rearm(cap=T0 + 13 * H)                                        # before the boot: recorded
        self.assertEqual((r["results"], sweepcap.recorded(G5)["status"]), ([], "armed"))
        with self.assertRaisesRegex(sweepcap.CapRefused, "more than 12 h"):
            sweepcap.box_cap(G5, T0)                                                    # but no box under it yet
        self.assertEqual(sweepcap.box_cap(G5, T0 + 2 * H), T0 + 13 * H)

    def test_rearm_dry_run_writes_nothing(self):
        d = self.own_box(campaign=G5)
        r = sweepcap.cmd_rearm(end=T0 + 5 * H, dry_run=True)
        self.assertIn("would set", r["results"][0]["result"])
        self.assertEqual(self.aws.mutating(), [])
        self.assertIsNone(self.tag(d))
        self.assertEqual(sweepcap.read_caps(), {})

    def test_rearm_then_sweep_keeps_then_stops(self):
        d = self.own_box(campaign=G5, sir_type="persistent")
        sweepcap.cmd_rearm(end=T0 + 3 * H)
        self.ssh.probe = {"*": probe_out(util=0, uptime=7200)}
        self.assertIn("exempt until", ops.cmd_idle_sweep()["results"][0]["result"])
        ops._now = lambda: T0 + 5 * H
        r = ops.cmd_idle_sweep()["results"][0]
        self.assertEqual(r["result"], "stopped")
        self.assertEqual(r["receipt"]["ec2_state"], "stopped")                           # EC2 receipt, not ssh
        self.assertEqual(state.load()["boxes"][d["InstanceId"]]["state"], "stopped")

    def test_rearm_stopped_box_tags_only(self):
        d = self.own_box(campaign=G5, state_name="stopped", sir_type="persistent")
        r = sweepcap.cmd_rearm(end=T0 + 3 * H)
        self.assertEqual((r["result"], r["results"][0]["verified"]), ("armed", None))
        self.assertEqual(self.tag(d, config.SHUTOFF_KEY), str(T0 + 5 * H))
        self.assertEqual(self.aws.ops("start-instances"), [])

    def test_rearm_refuses_pending_box(self):
        self.own_box(campaign=G5, state_name="pending")
        with self.assertRaisesRegex(sweepcap.CapRefused, "pending"):
            sweepcap.cmd_rearm(end=T0 + H)
        self.assertEqual((self.aws.mutating(), sweepcap.read_caps()), ([], {}))

    def test_box_rearm_only_at_the_armed_cap(self):
        d = self.own_box(campaign=G5)
        sweepcap.cmd_rearm(end=T0 + 3 * H)
        with self.assertRaisesRegex(sweepcap.CapRefused, "omit --box"):
            sweepcap.cmd_rearm(end=T0 + 4 * H, box_id=d["InstanceId"])
        r = sweepcap.cmd_rearm(end=T0 + 3 * H, box_id=d["InstanceId"])
        self.assertEqual(r["results"][0]["write"], "unchanged (already the cap)")

    def test_extend_skips_exempt_boxes(self):
        d = self.own_box(campaign=G5)
        sweepcap.cmd_rearm(end=T0 + 3 * H)
        n = len(self.aws.mutating())
        with self.assertRaisesRegex(ops.Refused, "sweepcap rearm"):
            ops.cmd_extend(2, box_id=d["InstanceId"])
        r = ops.cmd_extend(2, campaign=G5)["results"][0]
        self.assertIn("skipped", r)
        self.assertEqual(len(self.aws.mutating()), n)
        self.assertEqual(self.tag(d, config.SHUTOFF_KEY), str(T0 + 5 * H))

    def test_lock_busy_refuses_without_writes(self):
        import fcntl
        self.own_box(campaign=G5)
        sweepcap.LOCK_TRIES = 2
        try:
            with open(sweepcap.lock_path(), "a") as lk:
                fcntl.flock(lk, fcntl.LOCK_EX)
                with self.assertRaises(sweepcap.LockBusy):
                    sweepcap.cmd_rearm(end=T0 + H)
        finally:
            sweepcap.LOCK_TRIES = 120
        self.assertEqual((self.aws.mutating(), sweepcap.read_caps()), ([], {}))

    def test_cli_rearm_failure_exit_2(self):
        import contextlib
        d = self.own_box(campaign=G5)
        self.ssh.probe.wrong[d["InstanceId"]] = 1
        buf = io.StringIO()
        with redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(sweepcap.main(["rearm", "--cap", str(T0 + 2 * H)]), 2)
        self.assertEqual(json.loads(buf.getvalue())["result"], "failed")
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                sweepcap.main(["rearm", "--cap", str(T0 + 2 * H), "--no-align-shutoff"])   # option removed


class RecordedCapTest(FleetTest):
    """rearm records the campaign cap; `fleet up` refuses an exempt campaign without an armed one, launches / starts
    every box with shutoff-at = cap, and the gate attests the on-box timer for it."""

    def setUp(self):
        super().setUp()
        self.ssh.probe = TagProbe(self.aws)

    def up(self, **kw):
        a = dict(campaign=G5, lanes=4, hours=1, max_usd=None, approve=True, regions=["us-east-2"],
                 types=["g7e.4xlarge"], spot_type="one-time")
        a.update(kw)
        return ops.cmd_up(**a)

    def test_armed_cap_bounds(self):
        now = T0
        self.assertIsNone(sweepcap.armed_cap(G5, now))                                      # no file
        sweepcap.record_cap(G5, T0 + 5 * H, T0 + 3 * H, now)
        self.assertEqual(sweepcap.armed_cap(G5, now), T0 + 5 * H)
        self.assertEqual(sweepcap.box_cap(G5, now), T0 + 5 * H)
        self.assertIsNone(sweepcap.armed_cap(G5, T0 + 5 * H))                               # passed
        self.assertIsNone(sweepcap.armed_cap(G5, T0 - 9 * H - 1))                           # > 14 h ahead
        self.assertIsNone(sweepcap.armed_cap("jh-l1", now))
        self.assertIsNone(sweepcap.armed_cap(G5 + "x", now))                                # exact names only
        for st_ in ("pending", "failed"):
            sweepcap.record_cap(G5, T0 + 5 * H, None, now, status=st_)
            self.assertIsNone(sweepcap.armed_cap(G5, now), st_)
            with self.assertRaisesRegex(sweepcap.CapRefused, "no armed cap"):
                sweepcap.box_cap(G5, now)
        with open(sweepcap.caps_path(), "w") as f:
            json.dump({G5: {"cap": T0 + 5 * H}}, f)                                         # v1 record: not armed
        self.assertIsNone(sweepcap.armed_cap(G5, now))
        with open(sweepcap.caps_path(), "w") as f:
            json.dump({G5: {"cap": "1800018000", "status": "armed"}}, f)
        self.assertIsNone(sweepcap.armed_cap(G5, now))                                      # not an int
        with open(sweepcap.caps_path(), "w") as f:
            f.write("{broken")
        self.assertIsNone(sweepcap.armed_cap(G5, now))

    def test_up_refuses_without_armed_cap(self):
        with self.assertRaisesRegex(ops.Refused, "rearm --end"):
            self.up()
        self.assertEqual(self.aws.ops("run-instances"), [])

    def test_up_refuses_no_gate(self):
        sweepcap.record_cap(G5, int(time.time() + 3 * H), None, time.time())
        with self.assertRaisesRegex(ops.Refused, "no-gate"):
            self.up(gate=False)
        self.assertEqual(self.aws.ops("run-instances"), [])

    def test_up_launches_with_shutoff_equal_cap_and_gate_attests(self):
        now = time.time()
        r = sweepcap.cmd_rearm(end=int(now + 4 * H))
        self.assertEqual(r["results"], [])                                                 # no box yet
        cap = r["cap"]
        res = self.up()
        self.assertEqual(res["result"], "ok", res)
        (call,) = self.aws.ops("run-instances")
        req = json.loads(call[2][call[2].index("--cli-input-json") + 1])
        it = {t["Key"]: t["Value"] for t in req["TagSpecifications"][0]["Tags"]}
        self.assertEqual((it[config.SWEEP_CAP_KEY], it[config.SHUTOFF_KEY]), (str(cap), str(cap)))
        self.assertEqual(it[config.POOL_KEY], G5)

    def test_gate_fails_when_timer_not_armed_for_cap(self):
        now = time.time()
        sweepcap.cmd_rearm(end=int(now + 4 * H))
        self.ssh.probe = {"*": probe_out(deadline=int(now + 3 * H))}                       # timer != cap
        res = self.up()
        self.assertEqual(res["result"], "partial")
        self.assertIn("sweep cap not attested", res["boxes"][0]["why"])

    def test_guard_refuses_exempt_launch_without_cap(self):
        from fleet import aws, guard
        now = int(time.time())
        sub = config.REGION_CFG["us-east-2"]["subnets"][0][1]
        req = ops.launch_request("us-east-2", sub, "g7e.4xlarge", "spot", "one-time", "jh-x-1", G5, "tok", now + H)
        with self.assertRaisesRegex(aws.GuardError, "sweep-cap-at"):
            guard.authorize_launch("us-east-2", req)
        req = ops.launch_request("us-east-2", sub, "g7e.4xlarge", "spot", "one-time", "jh-x-1", G5, "tok", now + H,
                                 now + H)
        guard.authorize_launch("us-east-2", req)

    def test_other_campaign_launch_has_no_cap_tag(self):
        sweepcap.record_cap(G5, int(time.time() + 3 * H), None, time.time())
        self.assertEqual(self.up(campaign="smoke")["result"], "ok")
        (call,) = self.aws.ops("run-instances")
        req = json.loads(call[2][call[2].index("--cli-input-json") + 1])
        self.assertNotIn(config.SWEEP_CAP_KEY, {t["Key"] for t in req["TagSpecifications"][0]["Tags"]})

    def test_restart_tags_the_cap_as_shutoff(self):
        d = self.own_box(campaign=G5, state_name="stopped", sir_type="persistent")
        now = time.time()
        cap = int(now + 6 * H)
        sweepcap.cmd_rearm(cap=cap)          # v4: a start needs the ARMED receipt of a full rearm (stopped: tags)
        with state.locked() as s:
            state.record_box(s, d["InstanceId"], shutoff_at=cap)                            # same value: no +1
        item = {"region": "us-east-2", "id": d["InstanceId"], "name": "x", "campaign": G5}
        self.assertEqual(ops._start_one(item, 1), d["InstanceId"])
        t = {x["Key"]: x["Value"] for x in d["Tags"]}
        self.assertEqual((t[config.SWEEP_CAP_KEY], t[config.SHUTOFF_KEY]), (str(cap), str(cap)))
        tag_call = self.aws.ops("create-tags")[-1]                                          # the start's write
        self.assertIn(f"Key={config.SWEEP_CAP_KEY},Value={cap}", tag_call[2])


if __name__ == "__main__":
    unittest.main()
