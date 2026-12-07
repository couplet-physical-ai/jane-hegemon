"""Council astra-g5-idlesweep-r1 (537287d2) findings: one regression test per finding, each red under the v1 patch
(3c0d9287) and green under v2. Written against the API both versions share (cmd_rearm, cmd_up, _start_one,
cmd_idle_sweep, take_down, read_caps), so under v1 they fail on the behaviour, not on a missing name."""
import fcntl
import json
import time

from fleet import config, ops, state, sweepcap
from fleet.tests.fakes import FleetTest, probe_out

G5 = "jh-era2-rehearse-g5"
H = 3600


class TagProbe(dict):
    """gpubox-autooff --dry-run reports deadline = the box's current shutoff-at tag; wrong[iid] forces a mismatch."""

    def __init__(self, fake_aws, **kw):
        super().__init__()
        self.fake, self.kw, self.wrong = fake_aws, kw, {}

    def get(self, key, default=None):
        if key in self.fake.instances:
            t = {x["Key"]: x["Value"] for x in self.fake.instances[key][1]["Tags"]}
            return probe_out(deadline=self.wrong.get(key, int(t.get(config.SHUTOFF_KEY) or 0)), **self.kw)
        return default


class Base(FleetTest):
    def setUp(self):
        super().setUp()
        self.t0 = int(time.time())               # real-time based: guard.valid_shutoff reads the real clock
        self.clock = [self.t0]
        ops._now = lambda: self.clock[0]
        self.ssh.probe = TagProbe(self.aws)

    def tearDown(self):
        ops._now = time.time
        super().tearDown()

    def tags(self, d):
        return {t["Key"]: t["Value"] for t in d["Tags"]}

    def up(self, **kw):
        a = dict(campaign=G5, lanes=4, hours=1, max_usd=None, approve=True, regions=["us-east-2"],
                 types=["g7e.4xlarge"], spot_type="one-time")
        a.update(kw)
        return ops.cmd_up(**a)


class F1IdempotentAbsoluteDeadline(Base):
    """Finding 1: an independent same-plan rearm gave shutoff = cap + 1 with verified=False and no failure."""

    def test_same_plan_twice_gives_the_same_deadline(self):
        d = self.own_box(campaign=G5)
        end = self.t0 + 4 * H
        a = sweepcap.cmd_rearm(end=end)
        self.clock[0] += 37                                       # a later, independent run of the same plan
        b = sweepcap.cmd_rearm(end=end)
        cap = end + 2 * H
        self.assertEqual((a["cap"], b["cap"]), (cap, cap))
        self.assertEqual(self.tags(d)[config.SHUTOFF_KEY], str(cap))
        self.assertEqual(b["results"][0]["shutoff_aligned"], cap)
        self.assertIs(b["results"][0]["verified"], True)

    def test_verification_mismatch_is_a_hard_failure(self):
        d = self.own_box(campaign=G5)
        self.ssh.probe.wrong[d["InstanceId"]] = self.t0 + 3 * H     # the on-box timer reports another deadline
        with self.assertRaises(Exception):
            sweepcap.cmd_rearm(end=self.t0 + 4 * H)
        self.assertNotEqual((sweepcap.read_caps().get(G5) or {}).get("status"), "armed")


class F2ValidateTargetBeforeWrite(Base):
    """Finding 2: a wrong --box was refused only after the recorded G5 cap had changed."""

    def test_wrong_box_changes_nothing(self):
        self.own_box(campaign=G5)
        other = self.own_box(campaign="jh-l1")
        sweepcap.cmd_rearm(end=self.t0 + 3 * H)
        before = json.dumps(sweepcap.read_caps(), sort_keys=True)
        n = len(self.aws.mutating())
        with self.assertRaises(Exception):
            sweepcap.cmd_rearm(end=self.t0 + 5 * H, box_id=other["InstanceId"])
        self.assertEqual(json.dumps(sweepcap.read_caps(), sort_keys=True), before)
        self.assertEqual(len(self.aws.mutating()), n)


class F3TimerAttestation(Base):
    """Finding 3: the on-box autooff timer must be proven armed for the cap (launch gate included)."""

    def test_gate_refuses_a_box_whose_timer_is_not_the_cap(self):
        sweepcap.cmd_rearm(end=self.t0 + 4 * H)
        self.ssh.probe = {"*": probe_out(deadline=self.t0 + 3 * H)}
        res = self.up()
        self.assertNotEqual(res["result"], "ok")
        self.assertFalse(res["boxes"][0]["ready"])

    def test_launch_shutoff_is_the_cap(self):
        r = sweepcap.cmd_rearm(end=self.t0 + 4 * H)
        self.assertEqual(self.up(hours=3)["result"], "ok")
        (call,) = self.aws.ops("run-instances")
        req = json.loads(call[2][call[2].index("--cli-input-json") + 1])
        it = {t["Key"]: t["Value"] for t in req["TagSpecifications"][0]["Tags"]}
        self.assertEqual(it[config.SHUTOFF_KEY], str(r["cap"]))


class F4LapsedCapAtLaunchAndRestart(Base):
    """Finding 4: cmd_up validated the cap once; a cap lapsed by the actual launch / start call was dropped silently."""

    def test_launch_refused_when_cap_lapses_after_the_up_check(self):
        cap = sweepcap.cmd_rearm(end=self.t0 + 1)["cap"]               # cap = t0 + 2 h + 1
        real = ops.build_plan

        def plan_then_lapse(*a, **k):
            p = real(*a, **k)
            self.clock[0] = cap + 5                                      # the cap lapses before the launch call
            return p
        ops.build_plan = plan_then_lapse
        try:
            res = self.up()
        finally:
            ops.build_plan = real
        self.assertEqual(self.aws.ops("run-instances"), [])
        self.assertTrue(str(res["result"]).startswith("refused"), res["result"])

    def test_restart_refused_when_cap_lapsed(self):
        d = self.own_box(campaign=G5, state_name="stopped", sir_type="persistent")
        cap = sweepcap.cmd_rearm(end=self.t0 + 1)["cap"]
        self.clock[0] = cap + 5
        item = {"region": "us-east-2", "id": d["InstanceId"], "name": "x", "campaign": G5}
        try:
            ops._start_one(item, 1)
        except Exception:  # noqa: BLE001 - v2 raises Refused; the assertions below are the test
            pass
        self.assertEqual(self.aws.ops("start-instances"), [])


class F5RevalidateBeforeCapStop(Base):
    """Finding 5: the cap stop acted on an earlier (dry-run) snapshot; a re-arm in between must keep the box, and a
    re-arm must not interleave between the re-check and the stop."""

    def lapsed_box(self):
        d = self.own_box(campaign=G5, sir_type="persistent")
        d["Tags"].append({"Key": config.SWEEP_CAP_KEY, "Value": str(self.t0 - 60)})
        return d

    def test_rearm_after_the_dry_run_keeps_the_box(self):
        d = self.lapsed_box()
        rows = ops.cmd_idle_sweep(dry_run=True)["results"]
        self.assertEqual((rows[0]["result"], rows[0].get("cap_stop")), ("would stop (dry run)", True))
        sweepcap.cmd_rearm(end=self.t0 + 3 * H)                       # an operator re-arms meanwhile
        b = state.load()["boxes"][d["InstanceId"]]
        res = ops.take_down(b, unreachable_ok=True, why="idle-sweep-cap")
        self.assertNotEqual(res["result"], "stopped")
        self.assertEqual(self.aws.ops("stop-instances"), [])
        self.assertEqual(self.aws.instances[d["InstanceId"]][1]["State"]["Name"], "running")

    def test_a_held_cap_lock_blocks_the_stop(self):
        d = self.lapsed_box()
        b = state.load()["boxes"][d["InstanceId"]]
        old = getattr(sweepcap, "LOCK_TRIES", None)
        sweepcap.LOCK_TRIES = 2
        try:
            with open(f"{config.fleet_dir()}/sweep-caps.lock", "a") as lk:
                fcntl.flock(lk, fcntl.LOCK_EX)                         # a rearm in progress
                try:
                    ops.take_down(b, unreachable_ok=True, why="idle-sweep-cap")
                except Exception:  # noqa: BLE001
                    pass
        finally:
            sweepcap.LOCK_TRIES = old
        self.assertEqual(self.aws.ops("stop-instances"), [])


class F6TenantGuardPreserved(Base):
    """The D18 tenant rule and the ownership guard still hold for a cap stop (green under v1 and v2: preserved)."""

    def test_tenant_active_defers_cap_stop(self):
        d = self.own_box(campaign=G5, sir_type="persistent")
        d["Tags"].append({"Key": config.SWEEP_CAP_KEY, "Value": str(self.t0 - 60)})
        self.ssh.probe = {"*": probe_out(util=60, uptime=7200, lanes=[{"lane": "l1", "alive": True}],
                                         apps=[{"pid": 9, "user": "puranjay", "name": "isaac", "mem": 9000,
                                                "ours": False, "sm": 60}])}
        r = ops.cmd_idle_sweep()["results"][0]
        self.assertTrue(r["result"].startswith("deferred: another tenant"), r["result"])
        self.assertEqual(self.aws.ops("stop-instances"), [])

    def test_not_ours_is_refused(self):
        d = self.own_box(campaign=G5, sir_type="persistent")
        d["Tags"] = [t for t in d["Tags"] if t["Key"] != config.CONTROLLER_KEY] + [
            {"Key": config.CONTROLLER_KEY, "Value": "someone-else"},
            {"Key": config.SWEEP_CAP_KEY, "Value": str(self.t0 - 60)}]
        r = ops.cmd_idle_sweep()["results"][0]
        self.assertTrue(r["result"].startswith("ALERT cap stop failed: GuardError"), r["result"])
        self.assertEqual(self.aws.ops("stop-instances"), [])
