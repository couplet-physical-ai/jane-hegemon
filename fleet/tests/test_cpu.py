"""The CPU box class (`--class cpu`): MuJoCo lanes on plain Ubuntu c7i/c7a boxes."""
import contextlib
import io
import json
import os
import re
import tempfile
import time
import unittest

from fleet import aws, cli, config, cpu, guard, health, ops, share, state
from fleet.tests.fakes import FleetTest, inst, probe_out


def cpu_probe(mem_total=63000, mem_avail=60000, ours_mb=0, ncpu=32, **kw):
    """A probe from a CPU box: no nvidia-smi, /proc/meminfo read."""
    p = json.loads(probe_out(ncpu=ncpu, **kw)[len("FLEET_PROBE="):])
    p.update(gpus=[], nvidia_rc=127, pmon_rc=127,
             mem={"total_mb": mem_total, "avail_mb": mem_avail, "ours_mb": ours_mb})
    return "FLEET_PROBE=" + json.dumps(p) + "\n"


class CpuFleetTest(FleetTest):
    def setUp(self):
        super().setUp()
        cpu._AMI_CACHE.clear()
        q = self.aws.quotas
        for r in ("us-east-1", "us-east-2", "us-west-2"):
            q[(r, "L-1216C47A")] = 256.0
            q[(r, "L-34B43A08")] = 256.0
            self.aws.prices[r] += [(az, t, 0.30 + i * 0.05 + (0.1 if "16x" in t else 0))
                                   for i, (az, _) in enumerate(config.REGION_CFG[r]["subnets"])
                                   for t in config.CPU_LAUNCH_TYPES]
        self.ssh.probe["*"] = cpu_probe()

    def tearDown(self):
        cpu._AMI_CACHE.clear()
        super().tearDown()

    def up(self, **kw):
        a = dict(campaign="cpusmoke", lanes=8, hours=1, max_usd=3, approve=True, regions=["us-east-2"],
                 spot_type="one-time", cls="cpu")
        a.update(kw)
        return ops.cmd_up(**a)

    def own_cpu_box(self, **kw):
        d = self.own_box(campaign="cpusmoke", itype="c7i.8xlarge", **kw)
        with state.locked() as st:
            st["boxes"][d["InstanceId"]].update(lanes=16, cpu_per_lane=2, box_class="cpu")
        return d


class TypeLadderTest(CpuFleetTest):
    def test_type_ladder_per_class(self):
        self.assertEqual(ops.class_types("gpu"), ["g7.8xlarge", "g7e.4xlarge"])
        self.assertEqual(ops.class_types("cpu"), ["c7i.8xlarge", "c7a.8xlarge", "c7i.16xlarge", "c7a.16xlarge"])
        self.assertEqual(ops.class_types("cpu", ["c7a.16xlarge"]), ["c7a.16xlarge"])
        with self.assertRaises(ops.Refused):
            ops.class_types("cpu", ["g7.8xlarge"])
        with self.assertRaises(ops.Refused):
            ops.class_types("gpu", ["c7i.8xlarge"])
        with self.assertRaises(ops.Refused):
            ops.class_types("tpu")
        for t in config.CPU_LAUNCH_TYPES:
            vcpu, gpus, usd = config.type_info(t)
            self.assertEqual(gpus, 0)
            self.assertIn(vcpu, (32, 64))
            self.assertGreater(usd, 1.0)
            self.assertEqual(config.instance_class(t), "STD")
        self.assertEqual(config.instance_class("g7.8xlarge"), "G")      # GPU classes unchanged
        self.assertEqual(config.instance_class("p5.48xlarge"), "P")
        for t, c in [("m7i.large", "STD"), ("t3.micro", "STD"), ("r7g.2xlarge", "STD"), ("inf2.xlarge", "G"),
                     ("trn1.32xlarge", "G"), ("dl1.24xlarge", "G"), ("hpc7a.96xlarge", "G"), ("i4i.large", "STD")]:
            self.assertEqual(config.instance_class(t), c, t)

    def test_cpu_plan_walks_the_cpu_ladder_on_std_headroom(self):
        self.aws.cw[("us-east-1", "Standard/Spot")] = 240        # 256 - 240 - margin 32 → 0 in us-east-1
        p = ops.build_plan(40, 2, cls="cpu")
        launches = [i for i in p["items"] if i["action"] == "launch"]
        self.assertEqual([(i["region"], i["type"], i["market"]) for i in launches],
                         [("us-east-2", "c7i.8xlarge", "spot")] * 3)
        self.assertEqual([i["lanes"] for i in launches], [16, 16, 16])
        self.assertEqual(p["class"], "cpu")
        self.assertEqual(p["ebs_usd_h_per_box"], ops.CPU_EBS_USD_H)
        self.assertEqual({r["class"] for r in p["quota"]}, {"STD"})
        self.assertTrue(all(k.split("|")[1] == "STD" for k in p["headroom_before"]))
        self.assertEqual(p["headroom_after"]["us-east-2|STD|spot"], 256 - 96)

    def test_cpu_plan_refuses_gpu_types_and_cpu_per_lane_on_gpu(self):
        with self.assertRaises(ops.Refused):
            ops.build_plan(4, 1, types=["g7.8xlarge"], cls="cpu")
        with self.assertRaises(ops.Refused):
            ops.build_plan(4, 1, cpu_per_lane=4)


class LanesTest(CpuFleetTest):
    def test_cpu_lanes_calc(self):
        self.assertEqual(config.lanes_for("c7i.8xlarge"), 16)        # vCPU // 2
        self.assertEqual(config.lanes_for("c7a.16xlarge"), 32)
        self.assertEqual(config.lanes_for("c7i.8xlarge", cpu_per_lane=4), 8)
        self.assertEqual(config.lanes_for("g7.8xlarge"), 6)           # GPU rule untouched
        p = ops.build_plan(16, 1, regions=["us-east-2"], cls="cpu", cpu_per_lane=4)
        launches = [i for i in p["items"] if i["action"] == "launch"]
        self.assertEqual([i["lanes"] for i in launches], [8, 8])
        self.assertEqual(p["cpu_per_lane"], 4)

    def test_capacity_vcpu_and_memory_from_the_probe(self):
        p = json.loads(cpu_probe()[len("FLEET_PROBE="):])
        c = share.capacity(p, "c7i.8xlarge")
        self.assertEqual((c["lanes_fit"], c["limit"]), (16, "vcpu"))
        self.assertNotIn("gpu_mem_total_mb", c)
        # a box short on RAM: the memory check binds
        p = json.loads(cpu_probe(mem_total=16000, mem_avail=15000)[len("FLEET_PROBE="):])
        c = share.capacity(p, "c7i.8xlarge")
        self.assertEqual(c["limit"], "mem")
        self.assertEqual(c["lanes_fit"], int((16000 - 1000 * config.TENANT_MARGIN - config.CPU_MEM_HEADROOM_MB)
                                             // config.CPU_LANE_MB))
        # our running lanes use 3 GB each: the measured mean wins
        p = json.loads(cpu_probe(mem_total=63000, mem_avail=30000, ours_mb=30000,
                                 lanes=[{"lane": f"l{i}", "alive": True} for i in range(10)])[len("FLEET_PROBE="):])
        c = share.capacity(p, "c7i.8xlarge")
        self.assertEqual(c["lane_mem_mb"], 3000)
        self.assertEqual(c["lanes_ours"], 10)
        # --cpu-per-lane 4
        p = json.loads(cpu_probe()[len("FLEET_PROBE="):])
        self.assertEqual(share.capacity(p, "c7i.8xlarge", cpu_per_lane=4)["lanes_fit"], 8)


class StdQuotaTest(CpuFleetTest):
    def test_quota_rows_for_std(self):
        # someone's running c7i.8xlarge spot in us-east-2 and an m7i on-demand (Standard), plus a GPU box (not STD)
        self.aws.add("us-east-2", inst("someone-cpu", "us-east-2", "c7i.8xlarge", spot=True, tags={"owner": "x"}))
        self.aws.add("us-east-2", inst("someone-m", "us-east-2", "m7i.large", tags={"owner": "x"}))
        self.aws.add("us-east-2", inst("gpu-box", "us-east-2", "g7.8xlarge", tags={"owner": "x"}))
        self.aws.cw[("us-west-2", "Standard/OnDemand")] = 100
        rows = {(r["region"], r["class"], r["market"]): r for r in ops.quota_rows()}
        s = rows[("us-east-2", "STD", "spot")]
        self.assertEqual((s["quota"], s["used"], s["headroom"]), (256.0, 32, 224))
        self.assertEqual(rows[("us-east-2", "STD", "on-demand")]["used_described"],
                         config.type_info("m7i.large")[0] or 0)
        self.assertEqual(rows[("us-west-2", "STD", "on-demand")]["used_cloudwatch"], 100)
        self.assertEqual(rows[("us-west-2", "STD", "on-demand")]["headroom"], 156)
        self.assertEqual(rows[("us-east-1", "STD", "spot")]["margin"], 32)
        self.assertEqual(rows[("us-east-2", "G", "on-demand")]["used"], 32)          # GPU rows unchanged
        self.assertEqual({r["class"] for r in rows.values()}, {"G", "P", "STD"})
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.assertEqual(cli.main(["quota"]), cli.EXIT_OK)
        self.assertRegex(buf.getvalue(), r"us-east-2\s+STD\s+spot\s+256\s+32")
        # the CloudWatch query asks for Standard/OnDemand and Standard/Spot
        cw = [c for c in self.aws.ops("get-metric-data")][-1]
        q = cw[2][cw[2].index("--metric-data-queries") + 1]
        self.assertIn("Standard/Spot", q)
        self.assertIn("Standard/OnDemand", q)

    def test_never_requests_quota(self):
        self.assertNotIn(("service-quotas", "request-service-quota-increase"), aws.READ_OPS | aws.MUTATING_OPS)
        ops.quota_rows()
        self.assertEqual({c[0] + " " + c[1] for c in self.aws.calls if c[0] == "service-quotas"},
                         {"service-quotas get-service-quota"})

    def test_quota_cache_needs_std(self):
        ops.quota_rows(use_cache=True, classes=config.GPU_CLASSES)   # writes a G/P-only cache
        n = len(self.aws.ops("get-service-quota"))
        rows = ops.quota_rows(use_cache=True)                         # STD wanted: refetch, not None rows
        self.assertGreater(len(self.aws.ops("get-service-quota")), n)
        self.assertTrue(all(r["quota"] is not None for r in rows if r["class"] == "STD"))


class AmiTest(CpuFleetTest):
    def test_ami_resolution_mocked_and_cached(self):
        self.assertEqual(cpu.resolve_ami("us-east-2"), self.aws.ssm["us-east-2"])
        cpu.resolve_ami("us-east-2")
        calls = self.aws.ops("get-parameter")
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][0], "ssm")
        self.assertEqual(calls[0][2], ["--name", config.CPU_AMI_SSM])
        self.assertEqual(calls[0][4], 60)                             # timeout 60 aws … like every call
        self.assertEqual(cpu.resolved_ami("us-east-2"), self.aws.ssm["us-east-2"])
        self.assertIsNone(cpu.resolved_ami("us-west-2"))

    def test_bad_ssm_value_refused(self):
        self.aws.ssm["us-west-2"] = "not-an-ami"
        with self.assertRaises(aws.AwsError):
            cpu.resolve_ami("us-west-2")

    def test_launch_request_and_guard(self):
        now = int(time.time())
        req = ops.launch_request("us-east-2", "subnet-031494c20d1b3c3f4", "c7i.8xlarge", "spot", "one-time",
                                 "jh-cpusmoke-1", "cpusmoke", "tok-1", now + 3600)
        cfg = config.REGION_CFG["us-east-2"]
        self.assertEqual(req["ImageId"], self.aws.ssm["us-east-2"])
        self.assertEqual((req["KeyName"], req["SecurityGroupIds"], req["IamInstanceProfile"]),
                         (cfg["key"], cfg["sgs"], {"Name": "praxis-lab-box"}))
        self.assertEqual(req["BlockDeviceMappings"][0]["Ebs"],
                         {"VolumeSize": 200, "VolumeType": "gp3", "DeleteOnTermination": True})
        self.assertEqual(req["MetadataOptions"]["InstanceMetadataTags"], "enabled")
        self.assertIn(cpu.AUTOOFF_TIMER, req["UserData"])
        it = {t["Key"]: t["Value"] for t in req["TagSpecifications"][0]["Tags"]}
        self.assertEqual(it[config.CLASS_TAG], "cpu")
        guard.authorize_launch("us-east-2", req)                      # ok
        bad = dict(req, ImageId=cfg["ami"])
        with self.assertRaises(aws.GuardError):
            guard.authorize_launch("us-east-2", bad)
        bad = {k: v for k, v in req.items() if k != "UserData"}
        with self.assertRaises(aws.GuardError):
            guard.authorize_launch("us-east-2", bad)
        cpu._AMI_CACHE.clear()                                        # nothing resolved in this process
        with self.assertRaises(aws.GuardError):
            guard.authorize_launch("us-east-2", req)
        # a GPU launch request is exactly as before: lab AMI, 1000 GB root, no user-data, no class tag
        g = ops.launch_request("us-east-2", "subnet-031494c20d1b3c3f4", "g7.8xlarge", "spot", "one-time",
                               "jh-x-1", "x", "tok-2", now + 3600)
        self.assertEqual(g["ImageId"], cfg["ami"])
        self.assertEqual(g["BlockDeviceMappings"][0]["Ebs"]["VolumeSize"], 1000)
        self.assertNotIn("UserData", g)
        self.assertNotIn(config.CLASS_TAG, {t["Key"] for t in g["TagSpecifications"][0]["Tags"]})


class ArmNightBoxTest(CpuFleetTest):
    """The Graviton night box (night/remote.py): an explicit --type only, the arm64 Ubuntu AMI, the same guard."""

    def test_arm_types_off_the_ladder(self):
        for t in config.CPU_ARM_TYPES:
            self.assertTrue(config.is_cpu_type(t))
            self.assertEqual(config.cpu_arch(t), "arm64")
            self.assertEqual(config.instance_class(t), "STD")
            self.assertNotIn(t, config.CPU_LAUNCH_TYPES)
        self.assertEqual(config.CPU_LAUNCH_TYPES, ["c7i.8xlarge", "c7a.8xlarge", "c7i.16xlarge", "c7a.16xlarge"])
        for t in config.CPU_LAUNCH_TYPES:
            self.assertEqual(config.cpu_arch(t), "amd64")
        self.assertEqual(config.cpu_arch("g7.8xlarge"), "amd64")
        self.assertEqual(ops.class_types("cpu", ["m8gd.4xlarge"]), ["m8gd.4xlarge"])

    def test_arm_launch_request_and_guard(self):
        now = int(time.time())
        req = ops.launch_request("us-east-1", "subnet-x", "m8gd.4xlarge", "spot", "one-time", "jh-jh-night-1", "jh-night",
                                 "tok-a", now + 3600)
        self.assertEqual(req["ImageId"], self.aws.ssm_arm["us-east-1"])
        names = [c[2] for c in self.aws.ops("get-parameter")]
        self.assertEqual(names, [["--name", config.CPU_AMI_SSM_ARM]])
        self.assertIn(cpu.AUTOOFF_TIMER, req["UserData"])
        guard.authorize_launch("us-east-1", req)                      # ok: the resolved arm64 AMI
        with self.assertRaises(aws.GuardError):                       # the amd64 AMI is not this type's
            guard.authorize_launch("us-east-1", dict(req, ImageId=self.aws.ssm["us-east-1"]))
        x86 = ops.launch_request("us-east-1", "subnet-x", "c7i.8xlarge", "spot", "one-time", "jh-x-1", "x", "tok-b",
                                 now + 3600)
        self.assertEqual(x86["ImageId"], self.aws.ssm["us-east-1"])   # amd64 types: the amd64 AMI, as before
        guard.authorize_launch("us-east-1", x86)
        with self.assertRaises(aws.GuardError):
            guard.authorize_launch("us-east-1", dict(x86, ImageId=self.aws.ssm_arm["us-east-1"]))

class UserDataTest(unittest.TestCase):
    def test_user_data_contents(self):
        ud = cpu.user_data()
        self.assertTrue(ud.startswith("#cloud-config\n"))
        for want in ("path: /usr/local/sbin/jh-autooff", "path: /etc/systemd/system/jh-autooff.timer",
                     "path: /etc/systemd/system/jh-autooff.service", "[systemctl, enable, --now, jh-autooff.timer]",
                     "OnUnitActiveSec=60", "ln, -sf, /usr/local/sbin/jh-autooff, /usr/local/sbin/gpubox-autooff",
                     "python3-venv build-essential", "apt-get -y", "timeout 900 apt-get", "exowatt:shutoff-at",
                     "meta-data/tags/instance/"):
            self.assertIn(want, ud)
        # the timer is enabled before anything is installed
        self.assertLess(ud.index("enable, --now"), ud.index("apt-get"))
        # no limits on anything else; MuJoCo is the lane bootstrap's job
        for banned in ("ulimit", "CPUQuota", "MemoryMax", "MemoryHigh", "LimitNOFILE", "TasksMax", "nice ",
                       "cpulimit", "mujoco", "nvidia", "docker", "pkill", "killall"):
            self.assertNotIn(banned.lower(), ud.lower(), banned)
        self.assertNotIn("\t", ud)
        self.assertLess(len(ud.encode()), 16384)                      # EC2 user-data limit

    def test_user_data_carries_the_controller_key(self):
        """Any region's stock Ubuntu box takes the controller's ssh key (us-east-1's key pair is not ours, Nov 17)."""
        import tempfile
        from unittest import mock
        d = tempfile.mkdtemp(prefix="jh-key-")
        k = os.path.join(d, "k")
        with open(k + ".pub", "w") as f:
            f.write("ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIMy0Vs farce devbox\n")
        with mock.patch.dict(os.environ, {"FLEET_SSH_KEY": k}):
            ud = cpu.user_data()
            self.assertIn("ssh_authorized_keys:\n  - 'ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIMy0Vs farce devbox'\n", ud)
            self.assertLess(ud.index("ssh_authorized_keys"), ud.index("write_files"))
            with open(k + ".pub", "w") as f:
                f.write("ssh-ed25519 AAAA x'; rm -rf /\n")              # never splice a key that could break the YAML
            self.assertNotIn("ssh_authorized_keys", cpu.user_data())
        with mock.patch.dict(os.environ, {"FLEET_SSH_KEY": os.path.join(d, "missing")}):
            self.assertNotIn("ssh_authorized_keys", cpu.user_data())

    def test_embedded_script_is_the_autooff_source(self):
        ud = cpu.user_data()
        start = ud.index("    content: |\n") + len("    content: |\n")
        end = ud.index("  - path: /etc/systemd/system/jh-autooff.service")
        body = "".join(line[6:] if line.strip() else "\n" for line in ud[start:end].splitlines(keepends=True))
        self.assertEqual(body.strip(), cpu.AUTOOFF.strip())
        compile(body, "jh-autooff", "exec")


class AutooffScriptTest(unittest.TestCase):
    """The on-box autooff logic, run locally with IMDS and poweroff stubbed (nothing is ever powered off)."""

    def run_script(self, tag, dry, seen=None):
        tmp = tempfile.mkdtemp()
        ns = {"__name__": "jh_autooff_test"}
        exec(compile(cpu.AUTOOFF, "jh-autooff", "exec"), ns)
        calls = []

        class FakeOs:
            path, makedirs, replace = os.path, os.makedirs, os.replace

            @staticmethod
            def execvp(*a):
                calls.append(a)
        ns["os"] = FakeOs
        ns["imds_tag"] = lambda: None if tag is None else str(tag)
        ns["SEEN"] = os.path.join(tmp, "seen.json")
        if seen:
            with open(ns["SEEN"], "w") as f:
                json.dump(seen, f)
        import sys
        argv, sys.argv = sys.argv, ["jh-autooff"] + (["--dry-run"] if dry else [])
        buf = io.StringIO()
        try:
            with contextlib.redirect_stdout(buf):
                ns["main"]()
        finally:
            sys.argv = argv
        line = buf.getvalue().strip()
        return health.parse_autooff(line), calls, ns["SEEN"]

    def test_tag_honoured_dry_run_changes_nothing(self):
        now = int(time.time())
        ao, calls, seen = self.run_script(now + 3600, dry=True)
        self.assertEqual((ao["source"], ao["deadline"], ao["action"]), ("tag", now + 3600, "none"))
        self.assertEqual(calls, [])
        self.assertFalse(os.path.exists(seen))

    def test_12h_cap_per_value_and_boot_fallback(self):
        now = int(time.time())
        ao, _, seen = self.run_script(now + 20 * 3600, dry=False)
        self.assertEqual(ao["source"], "tag")
        self.assertAlmostEqual(ao["deadline"], now + 12 * 3600, delta=5)
        self.assertTrue(os.path.exists(seen))
        ao, _, _ = self.run_script(None, dry=True)                   # IMDS tags off / no tag → boot + 12 h
        self.assertEqual(ao["source"], "boot")
        ao, _, _ = self.run_script(1000, dry=True)                   # older than this boot → boot + 12 h
        self.assertEqual(ao["source"], "boot")
        ao, _, _ = self.run_script("2026-11-17T10:00Z", dry=True)    # ISO strings are ignored
        self.assertEqual(ao["source"], "boot")

    def test_powers_off_past_the_deadline(self):
        now = int(time.time())
        tag = now - 5          # past, but newer than boot (the devbox has been up for a while)
        with open("/proc/uptime") as f:
            if float(f.read().split()[0]) < 60:
                self.skipTest("box just booted")
        ao, calls, _ = self.run_script(tag, dry=False, seen={str(tag): now - 100})
        self.assertEqual(ao["action"], "poweroff")
        self.assertEqual(calls, [("systemctl", ["systemctl", "poweroff"])])
        ao, calls, _ = self.run_script(tag, dry=True, seen={str(tag): now - 100})
        self.assertEqual((ao["action"], calls), ("poweroff", []))


class CpuUpGateTest(CpuFleetTest):
    def test_up_cpu_launch_and_gate(self):
        r = self.up()
        self.assertEqual(r["result"], "ok", r)
        (call,) = self.aws.ops("run-instances")
        req = json.loads(call[2][call[2].index("--cli-input-json") + 1])
        self.assertEqual(req["InstanceType"], "c7i.8xlarge")
        self.assertEqual(req["ImageId"], self.aws.ssm["us-east-2"])
        self.assertEqual(req["BlockDeviceMappings"][0]["Ebs"]["VolumeSize"], 200)
        self.assertIn("jh-autooff.timer", req["UserData"])
        self.assertEqual(req["InstanceMarketOptions"]["SpotOptions"]["SpotInstanceType"], "one-time")
        (box,) = state.load()["boxes"].values()
        self.assertTrue(box["ready"], box)
        self.assertEqual((box["lanes"], box["cpu_per_lane"], box["box_class"]), (16, 2, "cpu"))
        self.assertEqual(box["deadline_source"], "tag")
        self.assertEqual(state.load()["campaigns"]["cpusmoke"]["box_class"], "cpu")
        scripts = [c[2] or "" for c in self.ssh.calls]
        cmds = [c[1] for c in self.ssh.calls]
        self.assertFalse(any("AUTOSTART=" in s for s in scripts))       # no DCV/Isaac autostart handling
        self.assertFalse(any("/proc/uptime" in c for c in cmds))        # no lab-AMI desktop settle wait
        self.assertTrue(any("cloud-init status" in c for c in cmds))
        self.assertEqual(r["boxes"][0]["steps"]["timer"], "active")
        self.assertEqual(r["plan"]["est_usd"], 0.3)
        muts = [c[1] for c in self.aws.mutating()]
        self.assertEqual(muts, ["run-instances"])

    def test_gate_needs_python_timer_and_tag(self):
        self.ssh.cpu_gate = "cloud_init=error\npython3=missing\nvenv=missing\ntimer=inactive\n"
        self.ssh.probe["*"] = cpu_probe(source="boot")
        r = self.up()
        self.assertEqual(r["result"], "partial")
        why = r["boxes"][0]["why"]
        for want in ("python3 missing", "jh-autooff.timer is inactive", "source=boot"):
            self.assertIn(want, why)
        self.assertNotIn("GPU", why)
        self.assertNotIn("driver", why)

    def test_gate_venv_missing(self):
        self.ssh.cpu_gate = "cloud_init=running\npython3=/usr/bin/python3\nvenv=missing\ntimer=active\n"
        r = self.up()
        self.assertIn("python3-venv missing", r["boxes"][0]["why"])

    def test_budget_and_approve(self):
        with self.assertRaises(ops.Refused):
            self.up(approve=False)
        with self.assertRaises(ops.Refused):
            self.up(max_usd=0.05)
        self.assertEqual(self.aws.ops("run-instances"), [])

    def test_cli_up_class_cpu(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = cli.main(["up", "--class", "cpu", "--campaign", "jh-cpu-smoke", "--lanes", "8", "--hours", "1",
                           "--max-usd", "3", "--region", "us-east-2", "--spot-type", "one-time", "--approve"])
        self.assertEqual(rc, cli.EXIT_OK, buf.getvalue())
        self.assertRegex(buf.getvalue(), r"launch\s+new\s+us-east-2\s+c7i\.8xlarge\s+spot/one-time")
        self.assertIn("ready=True", buf.getvalue())


class CpuLifecycleTest(CpuFleetTest):
    def test_status_shows_no_gpu(self):
        d = self.own_cpu_box()
        out = ops.cmd_status(with_quota=False)
        (b,) = out["boxes"]
        self.assertEqual(b["gpu"], [])
        self.assertEqual(b["capacity"]["lanes_fit"], 16)
        self.assertAlmostEqual(b["usd_h"], round(0.3 + ops.CPU_EBS_USD_H, 3), places=3)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            cli.show_status(out)
        row = [x for x in buf.getvalue().splitlines() if d["InstanceId"] in x][0]
        self.assertRegex(row, r"c7i\.8xlarge .*\s0/16 \(vcpu\)\s+-\s")      # gpu util/mem column: '-'

    def test_idle_sweep_one_campaign(self):
        """`idle-sweep --campaign jh-mj` (fleet-tick.sh, while a lineage runs) looks at that campaign's boxes only."""
        d = self.own_cpu_box(sir_type="persistent")
        self.ssh.probe["*"] = cpu_probe(uptime=7200)
        self.assertEqual(ops.cmd_idle_sweep(campaign="jh-l1")["results"], [])
        self.assertIsNone(state.load()["boxes"][d["InstanceId"]].get("idle_since"))
        r = ops.cmd_idle_sweep(campaign="cpusmoke")["results"]
        self.assertEqual([x["id"] for x in r], [d["InstanceId"]])
        self.assertIn("idle 0 min", r[0]["result"])
        self.assertEqual(cli.build_parser().parse_args(["idle-sweep", "--campaign", "jh-mj"]).campaign, "jh-mj")

    def test_idle_sweep_dated_run_line(self):
        """jh-trace-lines (Nov 25): each sweep ends with `[ISO] idle-sweep: evaluated N boxes, stopped M`, and its
        per-box lines carry the date, so a run is visible by its own line (not the log's mtime)."""
        d = self.own_cpu_box(sir_type="persistent")
        self.ssh.probe["*"] = cpu_probe(uptime=7200)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            ops.cmd_idle_sweep(campaign="cpusmoke")
        lines = buf.getvalue().splitlines()
        iso = r"^\[\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ\] "
        self.assertRegex([x for x in lines if d["InstanceId"] in x][-1], iso + "idle-sweep i-")
        self.assertRegex(lines[-1], iso + r"idle-sweep: evaluated 1 boxes, stopped 0 \[campaign cpusmoke\]$")

    def test_idle_sweep_and_down_like_gpu_boxes(self):
        d = self.own_cpu_box(sir_type="persistent")
        t = [1_800_000_000]
        ops._now = lambda: t[0]
        try:
            self.ssh.probe["*"] = cpu_probe(uptime=7200)
            self.assertIn("idle 0 min", ops.cmd_idle_sweep()["results"][0]["result"])
            self.ssh.probe["*"] = cpu_probe(uptime=7200, busy_vcpu=20)       # someone's process tree busy
            self.assertIn("another tenant", ops.cmd_idle_sweep()["results"][0]["result"])
            self.ssh.probe["*"] = cpu_probe(uptime=7200, lanes=[{"lane": "l1", "alive": True}])
            self.assertEqual(ops.cmd_idle_sweep()["results"][0]["result"], "busy")
            self.ssh.probe["*"] = cpu_probe(uptime=7200)
            ops.cmd_idle_sweep()
            t[0] += 16 * 60
            self.assertEqual(ops.cmd_idle_sweep()["results"][0]["result"], "stopped")   # persistent → stop
        finally:
            ops._now = time.time
        self.assertTrue(state.load()["boxes"][d["InstanceId"]]["active"])
        r = ops.cmd_down(campaign="cpusmoke", terminate=True)
        self.assertEqual(r["results"][0]["result"], "terminated")
        self.assertEqual([c[1] for c in self.aws.mutating()],
                         ["stop-instances", "cancel-spot-instance-requests", "terminate-instances"])
        rec = state.load()["boxes"][d["InstanceId"]]
        self.assertFalse(rec["active"])

    def test_era2_cpu_box_idle_30_minutes_and_busy_under_a_scope(self):
        """The shared Era-2 CPU box (jh-era2-cpu, scripts/era2_cpu.py): a worker's scope writes a controller job pid
        (~/.jane-hegemon/jobs/era2cpu-*.pid), so even a 1-core run keeps it busy; with none it stops after 30 min,
        not 15. Every other campaign keeps IDLE_MINUTES."""
        d = self.own_box(campaign="jh-era2-cpu", itype="c7a.16xlarge", sir_type="persistent")
        self.assertEqual(config.idle_minutes("jh-era2-cpu"), 30)
        self.assertEqual(config.idle_minutes("jh-l1"), config.IDLE_MINUTES)
        self.assertEqual(config.idle_minutes(None), config.IDLE_MINUTES)
        t = [1_800_000_000]
        ops._now = lambda: t[0]
        try:
            self.ssh.probe["*"] = cpu_probe(uptime=7200, jobs=1, busy_vcpu=1.0, ours_vcpu=1.0, ncpu=64)
            self.assertEqual(ops.cmd_idle_sweep(prefix="jh-era2-")["results"][0]["result"], "busy")
            self.ssh.probe["*"] = cpu_probe(uptime=7200, ncpu=64)
            ops.cmd_idle_sweep(prefix="jh-era2-")
            t[0] += 16 * 60
            self.assertIn("idle 16 min (< 30)", ops.cmd_idle_sweep(prefix="jh-era2-")["results"][0]["result"])
            t[0] += 15 * 60
            self.assertEqual(ops.cmd_idle_sweep(prefix="jh-era2-")["results"][0]["result"], "stopped")
        finally:
            ops._now = time.time
        self.assertEqual([c[1] for c in self.aws.mutating()], ["stop-instances"])
        self.assertTrue(state.load()["boxes"][d["InstanceId"]]["active"])

    def test_extend_verifies_through_the_autooff_symlink(self):
        self.own_cpu_box()
        now = 1_800_000_000
        ops._now = lambda: now
        try:
            self.ssh.probe["*"] = cpu_probe(deadline=now + 3 * 3600)
            r = ops.cmd_extend(3, campaign="cpusmoke")
        finally:
            ops._now = time.time
        self.assertTrue(r["results"][0]["verified"])

    def test_never_touches_foreign_cpu_boxes(self):
        foreign = self.aws.add("us-east-2", inst("vla-bench-cpu", "us-east-2", "c7i.8xlarge",
                                                 tags={"owner": "farce"}))
        with state.locked() as st:
            state.record_box(st, foreign["InstanceId"], region="us-east-2", campaign="cpusmoke", type="c7i.8xlarge")
        with self.assertRaises(aws.GuardError):
            ops.cmd_down(campaign="cpusmoke")
        self.assertEqual(self.aws.mutating(), [])
        ops.cmd_status(with_quota=False)
        self.assertEqual(self.ssh.calls, [])

    def test_down_one_time_cpu_terminates(self):
        d = self.own_cpu_box()
        self.assertEqual(ops.cmd_down(campaign="cpusmoke")["results"][0]["result"], "terminated")
        rec = state.load()["boxes"][d["InstanceId"]]
        self.assertFalse(rec["active"])
        self.assertGreaterEqual(rec["usd"], 0)


class ProbeMemTest(unittest.TestCase):
    def test_probe_reads_meminfo(self):
        self.assertIn("/proc/meminfo", health.PROBE)
        self.assertTrue(re.search(r'out\["mem"\] = \{"total_mb"', health.PROBE))


if __name__ == "__main__":
    unittest.main()
