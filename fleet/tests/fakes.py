"""A small fake EC2/Service Quotas/CloudWatch world behind fleet.aws's runner, and a fake ssh."""
from __future__ import annotations

import fnmatch
import itertools
import json
import os
import shutil
import tempfile
import unittest

from fleet import aws, config, health, ops

ACCOUNT = config.ACCOUNT_ID
_ids = itertools.count(1)


def inst(name, region="us-east-1", itype="g7.8xlarge", state="running", spot=False, tags=None, iid=None,
         az=None, sir=None, imds="enabled", ip="10.0.0.1"):
    t = {"Name": name, **(tags or {})}
    d = {"InstanceId": iid or f"i-{next(_ids):017x}", "InstanceType": itype,
         "State": {"Name": state}, "Placement": {"AvailabilityZone": az or region + "a"},
         "Tags": [{"Key": k, "Value": v} for k, v in t.items()], "LaunchTime": "2026-11-16T20:00:00+00:00",
         "MetadataOptions": {"InstanceMetadataTags": imds}, "PublicIpAddress": ip if state == "running" else None,
         "CpuOptions": {"CoreCount": config.type_info(itype)[0] // 2, "ThreadsPerCore": 2}}
    if spot:
        d["InstanceLifecycle"] = "spot"
        d["SpotInstanceRequestId"] = sir or f"sir-{next(_ids):08x}"
    return d


class FakeAws:
    def __init__(self):
        self.instances: dict[str, tuple[str, dict]] = {}   # id -> (region, inst)
        self.sirs: dict[str, dict] = {}
        self.quotas = {}          # (region, code) -> value
        self.prices = {}          # region -> [(az, type, price)]
        self.cw = {}              # (region, CW class) -> value
        self.calls = []
        self.fail = {}            # (op, az or None) -> [error code, ...] consumed in order
        self.account = ACCOUNT
        self.sso_expired = False
        self.ssm = {r: f"ami-0c{n:015x}" for n, r in enumerate(config.REGIONS)}   # CPU AMI per region
        self.ssm_arm = {r: f"ami-0a{n:015x}" for n, r in enumerate(config.REGIONS)}   # arm64 (night box) AMI

    # -- helpers
    def add(self, region, d, sir_type=None):
        self.instances[d["InstanceId"]] = (region, d)
        if d.get("SpotInstanceRequestId"):
            self.sirs[d["SpotInstanceRequestId"]] = {"SpotInstanceRequestId": d["SpotInstanceRequestId"],
                                                     "InstanceId": d["InstanceId"], "Type": sir_type or "one-time",
                                                     "State": "active"}
        return d

    def ops(self, op=None):
        return [c for c in self.calls if op is None or c[1] == op]

    def mutating(self):
        return [c for c in self.calls if (c[0], c[1]) in aws.MUTATING_OPS]

    @staticmethod
    def _err(code, msg="boom"):
        return 255, "", f"An error occurred ({code}) when calling the X operation: {msg}"

    # -- runner
    def __call__(self, argv, timeout, stdin):
        assert argv[0] == "timeout" and int(argv[1]) <= 600 and argv[2] == "aws", argv
        assert "--no-cli-pager" in argv
        service, op = argv[3], argv[4]
        rest = argv[5:]
        region = rest[rest.index("--region") + 1] if "--region" in rest else None
        args = rest[:rest.index("--no-cli-pager")]
        self.calls.append((service, op, args, region, int(argv[1])))
        if self.sso_expired:
            return 255, "", "Error when retrieving token from sso: Token has expired and refresh failed"
        h = getattr(self, "h_" + op.replace("-", "_"), None)
        if h is None:
            raise AssertionError(f"unexpected aws {service} {op}")
        res = h(args, region)
        if isinstance(res, tuple):
            return res
        return 0, json.dumps(res) if res is not None else "", ""

    @staticmethod
    def _vals(args, flag):
        out, take = [], False
        for a in args:
            if a == flag:
                take = True
                continue
            if take and a.startswith("--"):
                break
            if take:
                out.append(a)
        return out

    # -- handlers
    def h_describe_images(self, args, region):
        ids = self._vals(args, "--image-ids")
        return {"Images": [self.images[i] for i in ids if i in getattr(self, "images", {})]}

    def h_copy_image(self, args, region):
        return {"ImageId": "ami-0copy0000000000"}

    def h_get_caller_identity(self, args, region):
        return {"Account": self.account, "Arn": "arn:aws:sts::x:assumed-role/test"}

    def h_describe_instances(self, args, region):
        ids = self._vals(args, "--instance-ids")
        filters = self._vals(args, "--filters")
        if ids and not any(i in self.instances for i in ids):
            return self._err("InvalidInstanceID.NotFound")
        out = []
        for iid, (r, d) in self.instances.items():
            if r != region or (ids and iid not in ids):
                continue
            ok = True
            for f in filters:
                name, vals = f.split(",", 1)
                name = name.split("=", 1)[1]
                vals = vals.split("=", 1)[1].split(",")
                tags = {t["Key"]: t["Value"] for t in d["Tags"]}
                if name == "instance-state-name":
                    ok &= d["State"]["Name"] in vals
                elif name == "instance-type":
                    ok &= any(fnmatch.fnmatch(d["InstanceType"], v) for v in vals)
                elif name.startswith("tag:"):
                    ok &= tags.get(name[4:]) in vals
            if ok:
                out.append(d)
        return {"Reservations": [{"Instances": out}] if out else []}

    def h_get_parameter(self, args, region):
        name = self._vals(args, "--name")[0]
        assert name in (config.CPU_AMI_SSM, config.CPU_AMI_SSM_ARM), name
        val = self.ssm[region] if name == config.CPU_AMI_SSM else self.ssm_arm[region]
        return {"Parameter": {"Name": name, "Type": "String", "Value": val}}

    def h_describe_spot_instance_requests(self, args, region):
        ids = self._vals(args, "--spot-instance-request-ids")
        return {"SpotInstanceRequests": [self.sirs[i] for i in ids if i in self.sirs]}

    def h_describe_spot_price_history(self, args, region):
        types = self._vals(args, "--instance-types")
        return {"SpotPriceHistory": [{"AvailabilityZone": az, "InstanceType": t, "SpotPrice": str(p),
                                      "Timestamp": "2026-11-16T21:00:00+00:00"}
                                     for az, t, p in self.prices.get(region, []) if t in types]}

    def h_get_service_quota(self, args, region):
        code = self._vals(args, "--quota-code")[0]
        return {"Quota": {"QuotaCode": code, "Value": self.quotas.get((region, code), 0.0)}}

    def h_get_metric_data(self, args, region):
        q = json.loads(self._vals(args, "--metric-data-queries")[0])
        res = []
        for x in q:
            cls = [d["Value"] for d in x["MetricStat"]["Metric"]["Dimensions"] if d["Name"] == "Class"][0]
            if (region, cls) in self.cw:
                res.append({"Id": x["Id"], "Values": [self.cw[(region, cls)]]})
        return {"MetricDataResults": res}

    def h_wait(self, args, region):
        what = args[0]
        iid = self._vals(args, "--instance-ids")[0]
        d = self.instances[iid][1]
        d["State"]["Name"] = {"instance-running": "running", "instance-stopped": "stopped",
                              "instance-terminated": "terminated"}[what]
        if what == "instance-running":
            d["PublicIpAddress"] = d.get("PublicIpAddress") or "203.0.113.7"
        return None

    def _maybe_fail(self, op, key=None):
        q = self.fail.get((op, key)) or self.fail.get((op, None))
        if q:
            return self._err(q.pop(0))
        return None

    def h_run_instances(self, args, region):
        req = json.loads(self._vals(args, "--cli-input-json")[0])
        az = [a for a, s in config.REGION_CFG[region]["subnets"] if s == req["SubnetId"]][0]
        f = self._maybe_fail("run-instances", (az, req["InstanceType"]))
        if f:
            return f
        tags = {t["Key"]: t["Value"] for s in req["TagSpecifications"] if s["ResourceType"] == "instance"
                for t in s["Tags"]}
        spot = "InstanceMarketOptions" in req
        d = inst(tags.pop("Name"), region, req["InstanceType"], state="pending", spot=spot, tags=tags, az=az)
        d["MetadataOptions"] = dict(req["MetadataOptions"])
        d["ClientToken"] = req["ClientToken"]
        self.add(region, d, req.get("InstanceMarketOptions", {}).get("SpotOptions", {}).get("SpotInstanceType"))
        return {"Instances": [d]}

    def _set_state(self, args, new):
        for iid in self._vals(args, "--instance-ids"):
            self.instances[iid][1]["State"]["Name"] = new
        return {}

    def h_start_instances(self, args, region):
        return self._maybe_fail("start-instances") or self._set_state(args, "pending")

    def h_stop_instances(self, args, region):
        return self._set_state(args, "stopping")

    def h_terminate_instances(self, args, region):
        return self._set_state(args, "shutting-down")

    def h_cancel_spot_instance_requests(self, args, region):
        for s in self._vals(args, "--spot-instance-request-ids"):
            self.sirs[s]["State"] = "cancelled"
        return {}

    def h_create_tags(self, args, region):
        for iid in self._vals(args, "--resources"):
            d = self.instances[iid][1]
            for spec in self._vals(args, "--tags"):
                k, v = spec[len("Key="):].split(",Value=")
                d["Tags"] = [t for t in d["Tags"] if t["Key"] != k] + [{"Key": k, "Value": v}]
        return {}

    def h_modify_instance_metadata_options(self, args, region):
        iid = self._vals(args, "--instance-id")[0]
        self.instances[iid][1]["MetadataOptions"]["InstanceMetadataTags"] = "enabled"
        return {}


def probe_out(util=0, apps=(), ptys=(), jobs=0, source="tag", deadline=None, driver="580.95.05", uptime=3600,
              lanes=(), busy_vcpu=0.5, ours_vcpu=0.0, ncpu=32, mem_used=500, mem_total=97887, pmon=None,
              dcv_clients=0):
    """lanes: [{"lane", "alive", "units", "expected_per_h"}]; apps: [{"pid", "user", "name", "mem", "ours", "sm"}].
    pmon (per-process SM %) is on when any app carries "sm" unless given."""
    apps = list(apps)
    if pmon is None:
        pmon = any("sm" in a for a in apps)
    p = {"gpus": [{"name": "NVIDIA RTX PRO 6000", "driver": driver, "util": util, "mem_used": mem_used,
                   "mem_total": mem_total}], "apps": apps, "ptys": list(ptys), "jobs": jobs,
         "lanes": [{"pid": 100 + i, **ln} for i, ln in enumerate(lanes)], "ncpu": ncpu,
         "cpu": {"busy_vcpu": busy_vcpu, "ours_vcpu": ours_vcpu},
         "ours_pids": sum(1 for ln in lanes if ln.get("alive")) + jobs, "pmon_rc": 0 if pmon else 127,
         "dcv_clients": dcv_clients,
         "autooff": f"deadline={deadline or 0} source={source} now=1 action=none", "uptime_s": uptime,
         "load1": 0.1, "nvidia_rc": 0}
    return "FLEET_PROBE=" + json.dumps(p) + "\n"


DCV_AGENT = {"pid": 4242, "user": "teammate", "name": "/usr/lib/x86_64-linux-gnu/dcv/dcvagent", "mem": 570,
             "ours": False, "sm": 0}


class FakeSsh:
    """Answers `true`, uptime, the probe, the autostart cleanup and the lanes-stop script.
    probe[iid or 'guest-<name>' or '*'] = probe_out(...)."""

    def __init__(self):
        self.calls = []
        self.probe = {}
        self.down = set()
        self.lanes_stopped = []
        self.cpu_gate = "cloud_init=done\npython3=/usr/bin/python3\nvenv=ok\ntimer=active\n"

    def __call__(self, argv, timeout, stdin):
        assert argv[0] == "timeout" and argv[2] == "ssh"
        assert "BatchMode=yes" in argv and f"ConnectTimeout={config.SSH_CONNECT_TIMEOUT}" in argv
        assert argv[-1].startswith("timeout ")
        kh = [a for a in argv if a.startswith("UserKnownHostsFile=")][0]
        iid = os.path.basename(kh.split("=", 1)[1])
        self.calls.append((iid, argv[-1], stdin))
        if iid in self.down:
            return 255, "", "ssh: connect timed out"
        if argv[-1].endswith(" true"):
            return 0, "", ""
        if "/proc/uptime" in argv[-1]:
            return 0, "3600\nrunning\n", ""
        if "cloud-init status" in argv[-1]:
            return 0, self.cpu_gate, ""
        if stdin and "LANES_STOPPED=" in stdin:
            self.lanes_stopped.append((iid, argv[-1]))
            return 0, 'LANES_STOPPED=[{"lane": "l1", "pid": 100, "result": "stopped"}]\n', ""
        if stdin and "AUTOSTART=" in stdin:
            return 0, 'AUTOSTART=[{"unit": "isaac-real-page.service", "kind": "system", "result": "stopped (idle)"}]\n', ""
        if stdin and "FLEET_PROBE=" in stdin:
            return 0, self.probe.get(iid, self.probe.get("*", probe_out())), ""
        raise AssertionError(argv[-1])


class FleetTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self._env = os.environ.get("FLEET_DIR")
        os.environ["FLEET_DIR"] = self.tmp
        self.aws = FakeAws()
        self.ssh = FakeSsh()
        aws.set_runner(self.aws)
        aws._sleep = lambda s: None
        health.set_ssh_runner(self.ssh)
        health._sleep = lambda s: None
        ops._sleep = lambda s: None
        ops.log = lambda m: None
        for r in config.REGIONS:
            for (cls, mkt), code in config.QUOTA_CODES.items():
                self.aws.quotas[(r, code)] = 0.0
        q = self.aws.quotas
        q[("us-east-1", "L-DB2E81BA")] = 128.0
        q[("us-east-1", "L-3819A6DF")] = 256.0
        q[("us-east-2", "L-DB2E81BA")] = 64.0
        q[("us-east-2", "L-3819A6DF")] = 256.0
        q[("us-west-2", "L-3819A6DF")] = 128.0
        q[("ap-northeast-1", "L-DB2E81BA")] = 64.0
        for r in ("us-east-1", "us-east-2", "us-west-2"):
            self.aws.prices[r] = [(az, t, 1.0 + i * 0.1) for i, (az, _) in enumerate(config.REGION_CFG[r]["subnets"])
                                  for t in ("g7.8xlarge", "g7e.4xlarge")]

    def tearDown(self):
        aws.reset_runner()
        if self._env is None:
            os.environ.pop("FLEET_DIR", None)
        else:
            os.environ["FLEET_DIR"] = self._env
        shutil.rmtree(self.tmp, ignore_errors=True)

    def own_box(self, campaign="smoke", region="us-east-2", spot=True, sir_type="one-time", state_name="running",
                itype="g7e.4xlarge", **kw):
        """An instance that is fully ours: tags + state record."""
        from fleet import state
        tags = {"owner": "operator", "exowatt:owner": "operator@example.com", config.CONTROLLER_KEY: config.CONTROLLER,
                config.POOL_KEY: campaign, config.SHUTOFF_KEY: "9999999999"}
        d = self.aws.add(region, inst(f"jh-{campaign}-1", region, itype, state_name, spot, tags, **kw), sir_type)
        with state.locked() as st:
            state.record_box(st, d["InstanceId"], region=region, az=d["Placement"]["AvailabilityZone"], type=itype,
                             name=f"jh-{campaign}-1", campaign=campaign, lifecycle="spot" if spot else "on-demand",
                             spot_type=sir_type if spot else None, spot_request_id=d.get("SpotInstanceRequestId"),
                             state=state_name, ip=d.get("PublicIpAddress"), usd_h=2.0, lanes=4,
                             started_at=1, launched_at=1)
        return d
