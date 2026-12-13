"""Shared tenancy (D18): co-tenancy gate, capacity-based lanes, throughput / starvation, guest pool, deferred stop."""
import contextlib
import io
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest

from fleet import aws, cli, config, guard, health, ops, share, state
from stage.safekill import safe_killpg
from fleet.tests.fakes import DCV_AGENT, FleetTest, inst, probe_out

TENANT_PTY = {"user": "teammate", "tty": "pts/0", "from": "1.2.3.4"}


def probe(**kw):
    return json.loads(probe_out(**kw).split("=", 1)[1])


class CapacityTest(unittest.TestCase):
    def test_empty_boxes_match_the_type_rules(self):
        c = share.capacity(probe(ncpu=32, mem_total=32607, mem_used=0), "g7.8xlarge")
        self.assertEqual((c["lanes_fit"], c["limit"]), (6, "gpu_mem"))       # Jane cap 6 too
        c = share.capacity(probe(ncpu=16, mem_total=97887, mem_used=0), "g7e.4xlarge")
        self.assertEqual((c["lanes_fit"], c["limit"]), (4, "vcpu"))          # <= 1 server per 4 vCPU

    def test_idle_dcv_desktop_costs_almost_nothing(self):
        c = share.capacity(probe(ncpu=32, mem_total=32607, mem_used=570, apps=[DCV_AGENT]), "g7.8xlarge")
        self.assertEqual(c["lanes_fit"], 6)
        self.assertEqual(c["gpu_mem_other_mb"], 570)

    def test_tenant_load_shrinks_lanes_with_margin(self):
        # the other tenant uses 8 vCPU and 20 GB: free vCPU 32 - (8 - 1) x 1.25 = 23.25 -> 5; GPU 32607 - 25000 - 1536 -> 1
        p = probe(ncpu=32, mem_total=32607, mem_used=20000, busy_vcpu=8,
                  apps=[{"pid": 7, "user": "reviewer", "name": "kit", "mem": 20000, "ours": False, "sm": 40}])
        c = share.capacity(p, "g7.8xlarge")
        self.assertEqual(c["vcpu_free"], 23.25)
        self.assertEqual((c["lanes_fit"], c["limit"], c["lanes_free"]), (1, "gpu_mem", 1))

    def test_our_running_lanes_count_as_ours_and_measured_memory_wins(self):
        lanes = [{"lane": f"l{i}", "alive": True} for i in range(3)]
        apps = [{"pid": 100 + i, "user": "ubuntu", "name": "kit", "mem": 6500, "ours": True, "sm": 20} for i in range(3)]
        p = probe(ncpu=32, mem_total=32607, mem_used=19500, busy_vcpu=12, ours_vcpu=12, lanes=lanes, apps=apps)
        c = share.capacity(p, "g7.8xlarge")
        self.assertEqual(c["lane_gpu_mb"], 6500)
        self.assertEqual(c["vcpu_free"], 32.0)                                 # our own CPU is ours to use
        self.assertEqual((c["lanes_fit"], c["lanes_ours"], c["lanes_free"]), (4, 3, 1))
        self.assertFalse(c["over_capacity"])

    def test_box_service_memory_is_not_a_lane_and_must_fit(self):
        """D76: the look server (one model copy for the box's VLM lanes) is ours but not a lane: its memory stays out of
        the per-lane mean, and the lanes at their measured size plus the service must fit."""
        lanes = [{"lane": f"l{i}", "alive": True} for i in range(6)]
        svc = {"pid": 99, "user": "ubuntu", "name": "python", "mem": 5742, "ours": True, "sm": 5, "service": True}
        apps = [{"pid": 100 + i, "user": "ubuntu", "name": "kit", "mem": 3800, "ours": True, "sm": 20} for i in range(6)]
        p = probe(ncpu=32, mem_total=32607, mem_used=6 * 3800 + 5742, busy_vcpu=24, ours_vcpu=24, lanes=lanes,
                  apps=[svc, *apps])
        c = share.capacity(p, "g7.8xlarge")
        self.assertEqual((c["lanes_fit"], c["lane_gpu_mb"], c["gpu_mem_service_mb"], c["gpu_mem_other_mb"]),
                         (6, 5000, 5742, 0))
        big = [{**a, "mem": 4600} for a in apps]     # lanes measured larger: 6 x 4.6 GB + 5.7 GB does not fit
        p = probe(ncpu=32, mem_total=32607, mem_used=6 * 4600 + 5742, busy_vcpu=24, ours_vcpu=24, lanes=lanes,
                  apps=[svc, *big])
        self.assertEqual(share.capacity(p, "g7.8xlarge")["lanes_fit"], 5)
        no_svc = share.capacity(probe(ncpu=32, mem_total=32607, mem_used=6 * 4600, busy_vcpu=24, ours_vcpu=24,
                                      lanes=lanes, apps=big), "g7.8xlarge")
        self.assertEqual(no_svc["lanes_fit"], 6)                              # without a service: as before
        self.assertNotIn("gpu_mem_service_mb", no_svc)

    def test_guest_max_lanes_caps(self):
        c = share.capacity(probe(ncpu=64, mem_total=97887, mem_used=0), "", max_lanes=2)
        self.assertEqual(c["lanes_fit"], 2)


class ThroughputTest(unittest.TestCase):
    def samples(self, per_15min, n=4, expected=4.0, lanes=2):
        out, t = [], 1_800_000_000
        for k in range(n):
            out.append({"ts": t + k * 300, "lanes": {f"l{i}": [k * per_15min / 3, expected] for i in range(lanes)}})
        return out

    def test_window_must_fill_before_judging(self):
        t = share.throughput(self.samples(1.0, n=3))           # 10 min of samples
        self.assertIsNone(t["starved"])
        self.assertEqual(t["window_s"], 600)

    def test_starved_below_half_of_expected_over_15_min(self):
        t = share.throughput(self.samples(0.9))                # 0.9 units per lane per 15 min = 3.6/h each
        self.assertEqual((t["units_per_h"], t["expected_per_h"]), (7.2, 8.0))
        self.assertFalse(t["starved"])
        t = share.throughput(self.samples(0.4))                # 1.6/h each = 40 % of expected
        self.assertEqual(t["ratio"], 0.4)
        self.assertTrue(t["starved"])

    def test_counter_reset_and_unknown_expected(self):
        s = self.samples(0.4, expected=None)
        self.assertIsNone(share.throughput(s)["starved"])      # nobody declared a rate: not judged
        s = self.samples(1.0)
        s[-1]["lanes"]["l0"][0] = 0                            # lane restarted: counts as no progress, not negative
        self.assertGreaterEqual(share.throughput(s)["units_per_h"], 0)

    def test_no_lanes_is_never_starved(self):
        self.assertFalse(share.throughput([{"ts": 1, "lanes": {}}])["starved"])

    def test_gpu_share(self):
        p = probe(apps=[{"pid": 1, "ours": True, "sm": 30, "user": "ubuntu"},
                        {"pid": 2, "ours": False, "sm": 10, "user": "x"}])
        t = share.throughput([], p)
        self.assertEqual((t["gpu_util_ours"], t["gpu_share"]), (30, 0.75))

    def test_rebalance_keeps_what_the_box_delivers_and_moves_the_rest(self):
        rows = [{"key": "i-a", "name": "a", "role": "own", "capacity": {"lanes_ours": 4, "lanes_free": 0},
                 "throughput": {"starved": True, "ratio": 0.3, "units_per_h": 2, "expected_per_h": 8, "window_s": 900}},
                {"key": "i-b", "name": "b", "role": "own", "capacity": {"lanes_ours": 2, "lanes_free": 1},
                 "throughput": {"starved": False}},
                {"key": "g", "name": "g", "role": "guest", "capacity": {"lanes_ours": 0, "lanes_free": 1},
                 "throughput": {"starved": False}}]
        (r,) = share.rebalance(rows)
        self.assertEqual((r["lanes"], r["keep"]), (3, 1))     # floor(4 x 0.3) = 1 kept
        self.assertEqual([(t["box"], t["lanes"]) for t in r["to"]], [("i-b", 1), ("g", 1)])
        self.assertEqual(r["add_lanes"], 1)
        self.assertIn("other tenant keeps the box", r["why"])


class CoTenancyOpsTest(FleetTest):
    def test_gate_passes_with_cotenant_dcv_and_foreign_gpu(self):
        self.ssh.probe["*"] = probe_out(apps=[DCV_AGENT, {"pid": 9, "user": "teammate", "name": "kit", "mem": 4000,
                                                          "ours": False, "sm": 30}],
                                        ptys=[TENANT_PTY], mem_used=4570, util=30)
        r = ops.cmd_up(campaign="smoke", lanes=4, hours=1, max_usd=5, approve=True, regions=["us-east-2"],
                       types=["g7e.4xlarge"], spot_type="one-time")
        self.assertEqual(r["result"], "ok", r)
        (b,) = r["boxes"]
        self.assertTrue(b["ready"])
        self.assertEqual(b["steps"]["tenants"], ["teammate"])
        self.assertGreater(b["steps"]["capacity"]["lanes_fit"], 0)
        rec = state.load()["boxes"][b["id"]]
        self.assertEqual(rec["tenants"], ["teammate"])

    def test_autostart_cleanup_scope(self):
        """Our own boxes: the image's autostart units are stopped and turned off for good (overseer, Nov 16: they are the
        AMI's services, not a colleague); the autologin console session ends only when no DCV client is connected. It
        never stops the DCV server, docker, or anyone's process by kill."""
        src = health.AUTOSTART.lower()
        for word in ("docker", "kill", "dcvserver", "systemctl stop dcv", "terminate-user"):
            self.assertNotIn(word, src)
        self.assertIn("no clients connected", src)              # the console session only without a DCV client
        self.assertIn("external client connected", src)        # a real (non-loopback) client keeps a unit running
        self.assertIn("left running", src)
        self.assertIn("jh-autostart-off", src)                  # turned off for good via a drop-in condition
        self.assertEqual(config.AUTOSTART_SYSTEM_UNITS, ["isaac-real-page.service"])

    def test_status_reports_capacity_and_plan_uses_it(self):
        d = self.own_box(itype="g7e.4xlarge", region="us-east-2")
        self.ssh.probe["*"] = probe_out(ncpu=16, busy_vcpu=8.5,
                                        apps=[{"pid": 7, "user": "reviewer", "name": "kit", "mem": 3000,
                                               "ours": False, "sm": 50}], util=50, mem_used=3000)
        out = ops.cmd_status(with_quota=False)
        (b,) = out["boxes"]
        self.assertEqual(b["tenants"], ["reviewer"])
        self.assertEqual(b["capacity"]["lanes_fit"], 1)          # 16 - (8.5 - 1) x 1.25 = 6.6 free vCPU -> 1 lane
        st = state.load()
        self.assertEqual(st["boxes"][d["InstanceId"]]["lanes_fit"], 1)
        p = ops.build_plan(4, 1, campaign="smoke", regions=["us-east-2"], types=["g7e.4xlarge"])
        self.assertEqual(p["lanes_existing"], 1)                 # not the recorded 4: only 1 fits next to reviewer
        self.assertEqual(sum(i["lanes"] for i in p["items"] if i["action"] == "launch"), 4)

    def test_starved_box_gets_rebalanced_never_evicts(self):
        a = self.own_box(itype="g7e.4xlarge", region="us-east-2")
        t = [1_800_000_000]
        ops._now = lambda: t[0]
        try:
            for k in range(5):                                  # 20 min, our 2 lanes crawl at 1/h vs 4/h expected
                lanes = [{"lane": f"l{i}", "alive": True, "units": k / 12, "expected_per_h": 4} for i in range(2)]
                self.ssh.probe["*"] = probe_out(ncpu=16, lanes=lanes, util=95, busy_vcpu=14, ours_vcpu=4,
                                                apps=[{"pid": 7, "user": "reviewer", "name": "train", "mem": 60000,
                                                       "ours": False, "sm": 90}])
                out = ops.cmd_status(with_quota=False)
                t[0] += 300
        finally:
            ops._now = time.time
        thr = out["boxes"][0]["throughput"]
        self.assertTrue(thr["starved"])
        self.assertEqual(thr["ratio"], 0.25)
        self.assertIsNotNone(state.load()["boxes"][a["InstanceId"]]["starved_since"])
        (r,) = out["rebalance"]
        self.assertEqual((r["lanes"], r["keep"], r["to"], r["add_lanes"]), (2, 0, [], 2))
        self.assertEqual(self.aws.mutating(), [])                # advice only: nothing stopped, nobody evicted
        self.assertEqual(self.ssh.lanes_stopped, [])

    def test_down_deferred_when_another_tenant_is_active(self):
        d = self.own_box()
        self.ssh.probe["*"] = probe_out(ptys=[TENANT_PTY], lanes=[{"lane": "l1", "alive": True}])
        r = ops.cmd_down(campaign="smoke")["results"][0]
        self.assertTrue(r["result"].startswith("deferred"), r)
        self.assertIn("left the box running", r["result"])
        self.assertEqual(len(self.ssh.lanes_stopped), 1)           # our lanes stopped ...
        self.assertEqual(self.aws.mutating(), [])                   # ... the box is left for them
        rec = state.load()["boxes"][d["InstanceId"]]
        self.assertEqual(rec["deferred"]["tenants"], ["teammate"])
        self.assertEqual(rec["state"], "running")
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(["down", "--campaign", "smoke"]), cli.EXIT_REFUSED)

    def test_idle_cotenant_does_not_block_stop_or_idle_sweep(self):
        self.own_box(sir_type="persistent")
        self.ssh.probe["*"] = probe_out(apps=[DCV_AGENT], mem_used=570, uptime=7200)   # desktop, nobody working
        self.assertEqual(health.activity(probe(apps=[DCV_AGENT]))["tenant_active"], False)
        t = [1_800_000_000]
        ops._now = lambda: t[0]
        try:
            ops.cmd_idle_sweep()
            t[0] += 15 * 60
            self.assertEqual(ops.cmd_idle_sweep()["results"][0]["result"], "stopped")
        finally:
            ops._now = time.time

    def test_dcv_viewer_connected_is_active_work(self):
        self.assertTrue(health.activity(probe(apps=[DCV_AGENT], dcv_clients=1))["tenant_active"])


class GuestPoolTest(FleetTest):
    def setUp(self):
        super().setUp()
        self.g = {"name": "shared-sim-pool-2", "host": "10.9.9.9", "user": "ubuntu", "max_lanes": 3, "id": "i-0guest"}
        with open(os.path.join(self.tmp, "guests.json"), "w") as f:
            json.dump([self.g], f)

    def test_default_pool_is_empty(self):
        self.assertEqual(config.GUEST_POOL, [])

    def test_guest_never_mutated_even_if_tagged_and_recorded(self):
        tags = {"owner": "operator", "exowatt:owner": "operator@example.com", config.CONTROLLER_KEY: config.CONTROLLER,
                config.POOL_KEY: "smoke"}
        d = self.aws.add("us-east-2", inst("shared-sim-pool-2", "us-east-2", tags=tags, iid="i-0guest"))
        with state.locked() as st:
            state.record_box(st, d["InstanceId"], region="us-east-2", campaign="smoke", state="running",
                             ip="10.9.9.9", name="shared-sim-pool-2")
        ok, why = guard.may_touch(d, state.load())
        self.assertFalse(ok)
        self.assertIn("guest box", why)
        for call in (lambda: ops.cmd_down(campaign="smoke"), lambda: ops.cmd_extend(1, campaign="smoke"),
                     lambda: ops.cmd_gate(d["InstanceId"])):
            with self.assertRaises(aws.GuardError):
                call()
        self.assertEqual(ops.cmd_idle_sweep()["results"][0]["result"], "skipped: not verifiably ours or no ip")
        self.assertEqual(self.aws.mutating(), [])
        self.assertFalse([c for c in self.ssh.calls if c[0] in ("i-0guest",)])  # never ssh'd as an own box
        req = ops.launch_request("us-east-2", "subnet-1f69f3f2b81fa34f9", "g7e.4xlarge", "spot", "one-time",
                                 "shared-sim-pool-2", "smoke", "tok", int(time.time()) + 3600)
        with self.assertRaises(aws.GuardError):
            guard.authorize_launch("us-east-2", req)

    def test_status_probes_guest_read_only_and_plan_uses_spare(self):
        self.ssh.probe["guest-shared-sim-pool-2"] = probe_out(ncpu=32, apps=[DCV_AGENT], mem_used=570)
        out = ops.cmd_status(with_quota=False)
        (g,) = out["guests"]
        self.assertTrue(g["reachable"])
        self.assertEqual((g["role"], g["tenants"], g["capacity"]["lanes_fit"]), ("guest", ["teammate"], 3))
        self.assertEqual({c[0] for c in self.ssh.calls}, {"guest-shared-sim-pool-2"})
        self.assertTrue(all("FLEET_PROBE=" in (c[2] or "") for c in self.ssh.calls))   # only the read-only probe
        self.assertEqual(self.aws.mutating(), [])
        p = ops.build_plan(4, 1, regions=["us-east-2"], types=["g7e.4xlarge"])
        guest = [i for i in p["items"] if i["action"] == "guest"]
        self.assertEqual([(i["name"], i["lanes"], i["usd_h"]) for i in guest], [("shared-sim-pool-2", 3, 0.0)])
        self.assertEqual(p["lanes_planned"], 3 + 4)

    def test_lanes_stop_on_guest_touches_only_our_lanes(self):
        r = ops.cmd_lanes_stop(guest="shared-sim-pool-2", lanes=["l1"])
        self.assertEqual(r["results"][0]["result"], "stopped")
        self.assertEqual(self.aws.calls, [])                         # no AWS at all
        ((target, cmd),) = self.ssh.lanes_stopped
        self.assertEqual(target, "guest-shared-sim-pool-2")
        self.assertIn('["l1"]', cmd)
        with self.assertRaises(ops.Refused):
            ops.cmd_lanes_stop(guest="not-a-guest")
        with self.assertRaises(ops.Refused):
            ops.cmd_lanes_stop(box_id="i-x", guest="shared-sim-pool-2")


class RemoteScriptsTest(unittest.TestCase):
    """Run the real probe and lanes-stop scripts locally against a temp HOME (no nvidia-smi needed)."""

    def setUp(self):
        self.home = tempfile.mkdtemp()
        self.lanes = os.path.join(self.home, "jane-lanes")
        self.procs = []

    def tearDown(self):
        for p in self.procs:
            with contextlib.suppress(Exception):
                safe_killpg(p.pid, signal.SIGKILL)
            with contextlib.suppress(Exception):
                p.wait(timeout=5)

    def lane(self, name, progress=None, start=True):
        d = os.path.join(self.lanes, name)
        os.makedirs(d)
        if start:   # a setsid lane leader with a child, like a lane runner + its Isaac server
            p = subprocess.Popen(["bash", "-c", "sleep 120 & wait"], start_new_session=True,
                                 stdin=subprocess.DEVNULL)
            self.procs.append(p)
            pid = p.pid
        else:
            pid = 2 ** 22 + 7            # not running
        with open(os.path.join(d, "pid"), "w") as f:
            f.write(f"{pid}\n")
        if progress is not None:
            with open(os.path.join(d, "progress"), "w") as f:
                f.write(progress)
        return pid

    def run_script(self, src, *args):
        env = {**os.environ, "HOME": self.home, "PATH": os.environ.get("PATH", "/usr/bin:/bin")}
        p = subprocess.run([sys.executable, "-", *args], input=src, capture_output=True, text=True, timeout=60,
                           env=env)
        self.assertEqual(p.returncode, 0, p.stderr)
        return p.stdout

    def test_probe_reads_lanes_progress_and_our_process_tree(self):
        self.lane("a", json.dumps({"units": 7, "expected_per_h": 4, "unit": "episode"}))
        self.lane("b", "3\n", start=False)
        time.sleep(0.3)
        p = health._finish_probe(self.run_script(health.PROBE))
        lanes = {ln["lane"]: ln for ln in p["lanes"]}
        self.assertTrue(lanes["a"]["alive"])
        self.assertEqual((lanes["a"]["units"], lanes["a"]["expected_per_h"]), (7.0, 4.0))
        self.assertFalse(lanes["b"]["alive"])
        self.assertEqual(lanes["b"]["units"], 3.0)
        self.assertGreaterEqual(p["ours_pids"], 2)            # the leader and its child
        self.assertIn("busy_vcpu", p["cpu"])
        self.assertEqual(p["ncpu"], os.cpu_count())

    def test_lanes_stop_kills_only_recorded_lanes(self):
        self.lane("a")
        self.lane("b")
        bystander = subprocess.Popen(["sleep", "120"], start_new_session=True, stdin=subprocess.DEVNULL)
        self.procs.append(bystander)
        out = self.run_script(health.STOP_LANES, json.dumps(["a"]))
        res = health._marked(out, "LANES_STOPPED")
        self.assertEqual([(r["lane"], r["result"]) for r in res], [("a", "stopped")])
        time.sleep(0.2)
        self.assertIsNotNone(self.procs[0].poll())               # lane a's group is gone
        self.assertIsNone(self.procs[1].poll())                  # lane b untouched
        self.assertIsNone(bystander.poll())                      # an unrecorded process untouched


if __name__ == "__main__":
    unittest.main()


class WarmUp(unittest.TestCase):
    def test_lane_without_a_first_unit_is_not_starved(self):
        t0 = 1_800_000_000
        s = [{"ts": t0 + k * 300, "lanes": {"one-cell": [0, 12.0]}} for k in range(5)]
        self.assertNotEqual(share.throughput(s)["starved"], True)   # one-cell lane mid-episode: warming up
        s = [{"ts": t0 + k * 300, "lanes": {"one-cell": [0, 12.0], "busy": [k * 0.1, 12.0]}} for k in range(5)]
        self.assertTrue(share.throughput(s)["starved"])             # a lane that does progress, too slowly: judged


class OwnUsers(unittest.TestCase):
    def test_box_user_and_gdm_are_not_tenants(self):
        from fleet import health
        p = {"apps": [{"pid": 1, "user": "ubuntu", "ours": False, "sm": 5}, {"pid": 2, "user": "gdm", "ours": False, "sm": 0},
                      {"pid": 3, "user": "teammate", "ours": False, "sm": 40}],
             "ptys": [{"user": "ubuntu"}], "gpus": [{"util": 45}], "lanes": [], "pmon_rc": 0, "cpu": {}}
        a = health.activity(p)
        self.assertEqual(a["tenants"], ["teammate"])
        self.assertTrue(a["ours_active"])        # the ssh user's own processes are ours: never idle-swept


class TenantRule(unittest.TestCase):
    """l10-tenant-rule (jh-driver-fix's handoff, Nov 24 01:12Z): the ssh user's own processes outside our lane trees
    (an Era-2 worker's jobs) are ours, not another tenant's CPU; they keep the box busy (never idle-swept)."""

    def p(self, **cpu):
        return {"apps": [], "ptys": [], "gpus": [{"util": 0}], "lanes": [], "pmon_rc": 0, "user": "ubuntu",
                "cpu": {"busy_vcpu": 6.5, "ours_vcpu": 0.0, **cpu}}

    def test_worker_cpu_is_ours_not_a_tenant(self):
        a = health.activity(self.p(user_vcpu=6.0))
        self.assertFalse(a["tenant_active"])
        self.assertTrue(a["ours_active"])
        self.assertFalse(a["idle"])
        self.assertIn("our user's own processes 6.0 vCPU", a["why"])

    def test_old_probe_and_real_tenants_unchanged(self):
        a = health.activity(self.p())                     # a probe from before user_vcpu: as before
        self.assertTrue(a["tenant_active"])
        self.assertIn("other tenant CPU 6.5 vCPU", a["tenant_why"])
        a = health.activity(self.p(user_vcpu=1.0))        # 5.5 vCPU left by others: still a tenant
        self.assertTrue(a["tenant_active"])
        self.assertIn("other tenant CPU 5.5 vCPU", a["tenant_why"])
        g = health.activity({**self.p(user_vcpu=6.0), "user": "guestuser"})   # a guest box's user: not BOX_USER
        self.assertTrue(g["tenant_active"])
        small = health.activity(self.p(busy_vcpu=1.0, user_vcpu=1.0))         # under the threshold: idle as before
        self.assertTrue(small["idle"])

    def test_probe_counts_the_users_own_cpu(self):
        """The real probe script on this host: a busy loop of ours outside any lane tree shows up in user_vcpu."""
        code = "import time\nt=time.time()\nwhile time.time()-t<6: pass\n"
        hog = subprocess.Popen([sys.executable, "-c", code])
        try:
            time.sleep(0.3)
            r = subprocess.run(["timeout", "60", sys.executable, "-"], input=health.PROBE, text=True,
                               capture_output=True, timeout=90)
        finally:
            hog.wait(timeout=30)
        p = health._finish_probe(r.stdout)
        self.assertIsNotNone(p, r.stderr[-300:])
        self.assertGreaterEqual(p["cpu"]["user_vcpu"], 0.5)
        self.assertLessEqual(p["cpu"]["user_vcpu"], p["cpu"]["busy_vcpu"] + 0.5)
