"""Constants for the jane-hegemon GPU fleet controller.

Ids come from docs/infra/gpu-fleet.md (ingest snapshot 2026-11-16 21:13Z). Quota values, usage and
spot prices are always read live; only on-demand list prices are kept here.
"""
from __future__ import annotations

import os

ACCOUNT_ID = "000000000000"
DEFAULT_PROFILE = "example-sso"

CONTROLLER_KEY = "exowatt:controller"
CONTROLLER = "jane-hegemon"
POOL_KEY = "exowatt:lane-pool"
SHUTOFF_KEY = "exowatt:shutoff-at"
TOKEN_KEY = "exowatt:launch-token"
OWNER = "operator"
OWNER_EMAIL = "operator@example.com"

AWS_TIMEOUT = 60          # every AWS call
WAIT_TIMEOUT = 600        # `aws ec2 wait …` ceiling
SSH_CONNECT_TIMEOUT = 10
MAX_HOURS = 12            # gpubox-autooff caps every shutoff value at 12 h after it first sees it
IDLE_MINUTES = 15
# Per-campaign idle time (idle-sweep): the shared Era-2 CPU box (scripts/era2_cpu.py, D102) waits 30 min between
# workers' runs; every other campaign keeps IDLE_MINUTES.
IDLE_MINUTES_BY_CAMPAIGN = {"jh-era2-cpu": 30}


def idle_minutes(campaign: str | None) -> int:
    return IDLE_MINUTES_BY_CAMPAIGN.get(str(campaign or ""), IDLE_MINUTES)


# Idle-sweep exemption with a hard cap (overseer ruling 8, Gate 5 rehearsal, Dec 7 2026; fleet/sweepcap.py). A box of
# one of these campaigns is never stopped for being idle while now < its SWEEP_CAP_KEY tag (epoch seconds, set by
# `python3 -m fleet.sweepcap rearm --end <planned end>` to planned end + SWEEP_CAP_END_MARGIN_H). Once the cap passes,
# or the tag is missing, unparseable or more than SWEEP_CAP_MAX_AHEAD_H ahead, the sweep stops it (fail closed),
# busy or not, booked or not. Its exowatt:shutoff-at IS the cap (the on-box timer attested for it), so a box is armed
# only while the cap is within MAX_HOURS; a cap may be recorded up to SWEEP_CAP_MAX_AHEAD_H ahead. Exact names only.
SWEEP_EXEMPT_CAMPAIGNS = ("jh-era2-rehearse-g5",)
SWEEP_CAP_KEY = "exowatt:sweep-cap-at"
SWEEP_CAP_MAX_AHEAD_H = 14
SWEEP_CAP_END_MARGIN_H = 2

IDLE_GPU_UTIL = 10        # percent
VCPU_PER_LANE = 4         # <= 1 Isaac server per 4 free vCPU (evals are CPU-bound)
LANE_CAP = {"g7.8xlarge": 6}   # Jane: <= 6 lanes per g7.8xlarge

# Shared tenancy (decision D18, 2026-11-16): GPUs are shared; we need cycles, not exclusivity. Lanes per box are
# what fits right now next to whatever else runs there, measured on every probe.
LANE_GPU_MB = 5000        # planning GPU memory per Isaac lane (3-7 GB each); a measured larger mean wins
LANE_GPU_MB_MEASURED = 4000   # D76: what a lane really holds (prod 3.4-4.0 GB, speed-l4b D64): only with a box service
GPU_HEADROOM_MB = 1536    # per GPU, never planned for lanes
TENANT_MARGIN = 1.25      # the other tenant's measured vCPU and GPU memory are reserved x1.25 (room to burst)
TENANT_BUSY_VCPU = 2.0    # another tenant using >= this many vCPU is active work
CPU_NOISE_VCPU = 1.0      # system daemons + the probe itself: not counted against our lanes
DCV_PORT = 8443           # an established connection here = someone is viewing the desktop
STARVED_RATIO = 0.5       # our lanes below 50 % of their expected rate ...
STARVED_WINDOW_S = 15 * 60  # ... averaged over a 15 min window = starved
SAMPLE_KEEP_S = 40 * 60   # progress samples kept per box
CAPACITY_FRESH_S = 15 * 60  # a capacity measurement older than this is not used for planning
LANE_DIR = "~/jane-lanes"   # our lanes on any box: <lane>/pid (setsid leader), <lane>/progress, <lane>/log
EXPECT_DRIVER_MAJOR = "580"    # Isaac Sim 5.1 crashes on R595; the lab AMIs ship R580

REGIONS = ["us-east-1", "us-east-2", "us-west-2", "ap-northeast-1"]

GPU_TYPE_PATTERNS = [
    "g4dn.*", "g5.*", "g6.*", "g6e.*", "gr6.*", "g7.*", "g7e.*",
    "p4d.*", "p5.*", "p5e.*", "p5en.*", "p6-b200.*", "p6-b300.*",
]
LIVE_STATES = ["pending", "running", "stopping", "stopped", "shutting-down"]
RUNNING_STATES = ("pending", "running")

# Launch configuration per region. ap-northeast-1 is audit/quota only (no owned AMI, spot quota 0).
# Subnets are listed in the order the launcher walks them on capacity errors.
REGION_CFG = {
    "us-east-1": {
        "ami": "ami-01663d22cee09b59a",
        "key": "example-key",
        "sgs": ["sg-0104c6d5447dc7fc9"],
        "profile": "example-instance-profile",
        "subnets": [
            ("us-east-1b", "subnet-7d17c1714c6b83e51"),
            ("us-east-1a", "subnet-82c6fdd28acf8c4ba"),
            ("us-east-1d", "subnet-e055b189fe064c1fb"),
            ("us-east-1c", "subnet-46e0c175dcbcc43c7"),
            ("us-east-1e", "subnet-0af3a0353201a7708"),
            ("us-east-1f", "subnet-2826cfd49ff8195e5"),
        ],
        "margin": 32,
    },
    "us-east-2": {
        "ami": "ami-7c5af763cb0cb942e",
        "key": "example-key",
        "sgs": ["sg-c16056a0c6f930735"],
        "profile": "example-instance-profile",
        "subnets": [
            ("us-east-2a", "subnet-1f69f3f2b81fa34f9"),
            ("us-east-2b", "subnet-51433f9493657dc52"),
            ("us-east-2c", "subnet-8493a6a47f4748a80"),
        ],
        "margin": 0,
    },
    "us-west-2": {
        "ami": "ami-e09d609b0cd76fae1",
        "key": "example-key",
        "sgs": ["sg-5c7f577a2846ae05b"],
        "profile": "example-instance-profile",
        "subnets": [
            ("us-west-2c", "subnet-1fc9208ca48ef06b7"),
            ("us-west-2b", "subnet-3eb9f0fc9a094cc23"),
            ("us-west-2a", "subnet-6cf4b67aa974d37c1"),
            ("us-west-2d", "subnet-14658e6045ca06ba9"),
        ],
        "margin": 0,
    },
    # Tokyo (overseer, Nov 23 2026): its unused G on-demand quota (64 vCPU, no spot quota) is for Era-2 authoring,
    # kit and prototype boxes ONLY (campaigns jh-era2-*; CAMPAIGN_REGIONS below). Never on the default ladder, never
    # for an exam's scoring lanes (jh-l1), the night box or parity: paired comparisons need one GPU class and region
    # set. No g7 is offered here: g7e (RTX PRO 6000 Blackwell, 96 GB) and g6e (L40S, 48 GB) are. AMI: a copy of the
    # us-east-1 lab AMI (`fleet copy-ami`); the region's key pair (the AMI carries the fleet's ssh key, as in the other
    # regions) and a security group that admits ssh from the controller only.
    "ap-northeast-1": {
        "ami": "ami-4067a3576c56a625d",   # a copy of the us-east-1 lab AMI (fleet copy-ami)
        "key": "example-key",
        "sgs": ["sg-de00ea8e849d575cf"],
        "profile": "example-instance-profile",
        "subnets": [
            ("ap-northeast-1a", "subnet-5d839d8c3a37c9b51"),
            ("ap-northeast-1c", "subnet-c904ccf1b718abb5a"),
        ],
        "types": ["g7e.8xlarge", "g7e.4xlarge", "g6e.8xlarge", "g6e.4xlarge"],
        "margin": 0,
    },
}
LAUNCH_REGIONS = ["us-east-1", "us-east-2", "us-west-2"]   # ladder order
# Regions a campaign may launch in only when its name starts with one of these prefixes (and is not a lane, night,
# MuJoCo or parity campaign). Such a region is never on the default ladder: `--region` must name it.
CAMPAIGN_REGIONS = {"ap-northeast-1": ("jh-era2-",)}
SCORING_CAMPAIGNS = ("jh-l1", "jh-night", "jh-mj", "jh-parity")   # plus $JH_*_CAMPAIGNS (scripts/fleet-tick.sh)
# D102 (never request quota; use all spare): the us-east-1 margin (REGION_CFG margin, held for lineage lane
# replacements) is released to exactly one campaign and one (region, class, market): `jh-era2-final`, one on-demand
# g7.8xlarge reserved for final admission runs, guarded by scripts/era2_margin_watch.py (terminates it when lineage 8's
# live lanes fall under floor + 6 or a lineage launch is refused for quota). No other campaign gets the margin.
MARGIN_RELEASE = {"jh-era2-final": (("us-east-1", "G", "on-demand"),)}
# D102: a jh-era2-* campaign may also use the sub-scoring-box fragment of a margin row: (quota - used) mod 32 vCPU,
# the leftover no g7.8xlarge (32 vCPU) replacement could use anyway (e.g. 8 vCPU of G spot -> one g7.2xlarge).
MARGIN_FRAGMENT_VCPU = 32
# `fleet copy-ami`: the one lab AMI copy the controller may make (source region -> destination regions).
AMI_COPY = {"us-east-1": ("ap-northeast-1",)}


def scoring_campaigns() -> set[str]:
    out = set(SCORING_CAMPAIGNS)
    for var in ("JH_LANE_CAMPAIGNS", "JH_NIGHT_CAMPAIGNS", "JH_MJ_LANE_CAMPAIGNS"):
        out |= {c for c in os.environ.get(var, "").replace(",", " ").split() if c}
    return out


def region_refusal(region: str, campaign: str | None) -> str | None:
    """Why `campaign` may not launch or start boxes in `region` (None: it may)."""
    prefixes = CAMPAIGN_REGIONS.get(region)
    if not prefixes:
        return None
    c = campaign or ""
    if c in scoring_campaigns() or not c.startswith(prefixes):
        return (f"{region} is for {'/'.join(p + '*' for p in prefixes)} authoring and kit campaigns only, "
                f"never {c or 'a plan without --campaign'} (scoring lanes, night and parity keep their GPU class "
                "and regions)")
    return None
LAUNCH_TYPES = ["g7.8xlarge", "g7e.4xlarge"]               # ladder order within a region

ROOT_DEVICE = "/dev/sda1"
ROOT_EBS = {"VolumeSize": 1000, "VolumeType": "gp3", "Iops": 8000, "Throughput": 700,
            "DeleteOnTermination": True}

# vCPU, GPUs, on-demand USD/h (us-east-1 list; us-east-2/us-west-2 identical for these types).
TYPES = {
    "g7.2xlarge": (8, 1, 2.520),
    "g7.4xlarge": (16, 1, 3.042),
    "g7.8xlarge": (32, 1, 4.086),
    "g7.12xlarge": (48, 2, 7.128),
    "g7.24xlarge": (96, 4, 14.257),
    "g7.48xlarge": (192, 8, 28.513),
    "g7e.2xlarge": (8, 1, 3.363),
    "g7e.4xlarge": (16, 1, 3.998),
    "g7e.8xlarge": (32, 1, 5.268),
    "g7e.12xlarge": (48, 2, 8.286),
    "g7e.24xlarge": (96, 4, 16.572),
    "g7e.48xlarge": (192, 8, 33.144),
    "g6e.xlarge": (4, 1, 1.861),
    "g6e.2xlarge": (8, 1, 2.242),
    "g6e.4xlarge": (16, 1, 3.004),
    "g6e.8xlarge": (32, 1, 4.529),
    "g6e.12xlarge": (48, 4, 10.493),
    "g4dn.4xlarge": (16, 1, 1.204),
    "p5.4xlarge": (16, 1, 6.880),
    "p5.48xlarge": (192, 8, 55.040),
}
# CPU box class (`--class cpu`, MuJoCo lanes; docs/concepts/backends.md). x86_64 only, one AMI family (plain Ubuntu
# 24.04 from the public SSM parameter below). vCPU, GPUs (0), on-demand USD/h: AWS Price List API
# (`aws pricing get-products`, Linux, shared tenancy, 2026-11-16), identical in us-east-1/us-east-2/us-west-2.
# c7a has no SMT (1 vCPU = 1 core); c7i vCPU are hyperthreads.
CPU_TYPES = {
    "c7i.8xlarge": (32, 0, 1.428),
    "c7a.8xlarge": (32, 0, 1.64224),
    "c7i.16xlarge": (64, 0, 2.856),
    "c7a.16xlarge": (64, 0, 3.28448),
}
# Graviton (arm64) CPU types: the night box (night/remote.py, JH_NIGHT_REMOTE=1). Jane's night sandbox runs the devbox's
# aarch64 runtime byte for byte (python, torch, phi, the Rust toolchain), so its box has the devbox's CPU (Graviton4)
# and, as m8g(d).4xlarge, the devbox's own vCPU count and memory (devbox is an m8g.4xlarge). Never on the default
# ladder (CPU_LAUNCH_TYPES): only by an explicit --type; the AMI is Ubuntu 24.04 arm64 (CPU_AMI_SSM_ARM). On-demand
# USD/h: AWS Price List API, us-east-1, Linux, shared tenancy, 2026-11-20. The d types carry a local NVMe disk (the
# night box's /data).
CPU_ARM_TYPES = {
    "m8gd.4xlarge": (16, 0, 0.92256),
    "m8g.4xlarge": (16, 0, 0.71808),
    "c8gd.4xlarge": (16, 0, 0.78384),
    "c8g.4xlarge": (16, 0, 0.63808),
}
CPU_TYPES.update(CPU_ARM_TYPES)
TYPES.update(CPU_TYPES)
CPU_LAUNCH_TYPES = ["c7i.8xlarge", "c7a.8xlarge", "c7i.16xlarge", "c7a.16xlarge"]   # ladder order
CPU_PER_LANE = 2          # one MuJoCo lane per 2 vCPU (`--cpu-per-lane`)
CPU_LANE_MB = 2048        # planning RAM per MuJoCo lane; a measured larger mean of our lanes wins
CPU_MEM_HEADROOM_MB = 4096  # RAM never planned for lanes (OS, page cache, the probe)
CPU_AMI_SSM = "/aws/service/canonical/ubuntu/server/24.04/stable/current/amd64/hvm/ebs-gp3/ami-id"
CPU_AMI_SSM_ARM = "/aws/service/canonical/ubuntu/server/24.04/stable/current/arm64/hvm/ebs-gp3/ami-id"
CPU_ROOT_EBS = {"VolumeSize": 200, "VolumeType": "gp3", "DeleteOnTermination": True}   # gp3 baseline IOPS
CLASS_TAG = "exowatt:lane-class"   # "cpu" on CPU boxes (GPU boxes carry no such tag)

# Tokyo on-demand differs (only types we have seen there).
OD_PRICE_OVERRIDE = {
    ("ap-northeast-1", "g6e.4xlarge"): 4.357,
    ("ap-northeast-1", "g6e.8xlarge"): 6.568,
    ("ap-northeast-1", "g7e.4xlarge"): 5.799,   # AWS Price List API, Linux, shared, 2026-11-23
    ("ap-northeast-1", "g7e.8xlarge"): 7.641,
}

# Service Quotas codes (vCPU) per (class, market).
QUOTA_CODES = {
    ("G", "on-demand"): "L-DB2E81BA",
    ("G", "spot"): "L-3819A6DF",
    ("P", "on-demand"): "L-417A185B",
    ("P", "spot"): "L-7212CCBC",
    # Standard (A, C, D, H, I, M, R, T, Z): CPU boxes. "Running On-Demand Standard … instances" and
    # "All Standard … Spot Instance Requests".
    ("STD", "on-demand"): "L-1216C47A",
    ("STD", "spot"): "L-34B43A08",
}
CW_CLASS = {("G", "on-demand"): "G/OnDemand", ("G", "spot"): "G/Spot",
            ("P", "on-demand"): "P/OnDemand", ("P", "spot"): "P/Spot",
            ("STD", "on-demand"): "Standard/OnDemand", ("STD", "spot"): "Standard/Spot"}
GPU_CLASSES = ("G", "P")
CPU_CLASSES = ("STD",)

# Hard deny-list: checked before every mutating call, even when the controller tags match.
# Site-specific: other teams' instance names in the same account (generic examples here; list your own).
DENY_NAME_GLOBS = [
    "shared-sim-pool*", "eval-box-1", "eval-box*", "render-farm-1", "render-farm*",
    "bench-box*", "other-project-*", "build-box", "other-team-box*", "analytics-*",
    "model-serve*", "other-team-box*",
]
DENY_TAG_KEYS = ["exowatt:gpubox-slot", "aws:autoscaling:groupName", "aws:ec2launchtemplate:id-asg"]
DENY_TAG_VALUES = {"exowatt:app": "gpuboxes"}

# The lab AMI autostarts another user's Isaac services (gotcha 7) and, ~2 min after boot, a GDM autologin
# desktop for that user with an Amazon DCV console session (its dcvagent holds ~570 MiB of GPU). That is
# co-tenancy, not an error: the gate never touches DCV or anyone's session. On OUR boxes only, it stops the
# autostarted Isaac units below when they are idle (no client connection, no GPU use, nobody logged in);
# anything it cannot prove idle is left running and simply counted against capacity.
AUTOSTART_SYSTEM_UNITS = ["isaac-real-page.service"]
SETTLE_UPTIME_S = 180     # the gate waits for boot to settle (desktop autologin lands ~2 min after boot)
AUTOSTART_USER = "teammate"
AUTOSTART_USER_UNITS = ["isaac-lab-stream.service", "isaac-sim-live.service", "isaac-sim-page.service"]
BOX_USER = "ubuntu"
SYSTEM_GPU_USERS = ("gdm",)   # the image's display-manager greeter: never a tenant
BOX_JOB_DIR = "~/.jane-hegemon/jobs"   # the lane runner writes <job>.pid here; idle-sweep reads it
# D76: box services our lanes share (the look server, floor/lookserve.py: one model copy per box for a VLM arm's lanes)
# write <name>.pid here. Ours (probe, idle-sweep, lanes-stop), but not a lane: capacity keeps their GPU memory out of
# the per-lane mean and checks that it fits next to the lanes at their measured size (fleet/share.py).
BOX_SERVICE_DIR = "~/.jane-hegemon/services"


# Guest pool: shared boxes we do NOT own (e.g. a shared simulation pool, a teammate's box) where our lanes may run
# as a non-mutating guest when they have spare capacity. Opt-in, empty by default. The controller never
# starts, stops, terminates or re-tags a guest box; over ssh it only reads (probe) and stops OUR lane
# processes under LANE_DIR by their recorded pid. Entry: {"name": "shared-sim-pool-2", "host": "<ip or dns>",
# "user": "ubuntu", "key": "~/.ssh/..." (default FLEET_SSH_KEY), "max_lanes": 4 (optional),
# "id": "i-..." (optional)}. $FLEET_DIR/guests.json (a JSON list of entries) is appended when present.
GUEST_POOL: list[dict] = []


def fleet_dir() -> str:
    return os.environ.get("FLEET_DIR", "/data/jane-hegemon/fleet")


# `fleet keep-tags` (Nov 28, after setsk-1 auto-offed at its 17:40Z shutoff tag under live bookings): a running
# jh-era2-* box with a live booking in ANY of these stores (scripts/era2_box.py's store, set/'s shadow and the walled
# jhsk store; they mirror each other) never reaches its exowatt:shutoff-at. $FLEET_BOOKING_STORES (os.pathsep-separated)
# overrides the list. A store that cannot be read is an alert, never skipped.
BOOKING_STORES = ["/data/jane-hegemon/era2/bookings.json", "/data/jane-hegemon/set/era2/bookings.json",
                  "/data/jane-hegemon-sk/era2/bookings.json"]
KEEP_TAGS_PREFIX = "jh-era2-"
KEEP_MARGIN_AFTER_EXPIRY_S = 60 * 60     # the tag must stay >= latest booking expiry + this ...
KEEP_MIN_AHEAD_S = 120 * 60              # ... and >= now + this; else it is extended to
KEEP_TARGET_AFTER_EXPIRY_S = 180 * 60    # max(latest expiry + this, now + KEEP_MIN_H, needed), capped at MAX_HOURS
KEEP_MIN_H = 4.0


def booking_stores() -> list[str]:
    env = os.environ.get("FLEET_BOOKING_STORES")
    if env:
        return [p for p in env.split(os.pathsep) if p]
    return list(BOOKING_STORES)


def guest_pool() -> list[dict]:
    import json
    out = [dict(g) for g in GUEST_POOL]
    try:
        with open(os.path.join(fleet_dir(), "guests.json")) as f:
            out += [dict(g) for g in json.load(f)]
    except FileNotFoundError:
        pass
    return [g for g in out if g.get("name") and g.get("host")]


def guest(name: str) -> dict | None:
    return next((g for g in guest_pool() if g["name"] == name), None)


def ssh_key() -> str:
    return os.path.expanduser(os.environ.get("FLEET_SSH_KEY", "~/.ssh/id_ed25519"))


def type_info(itype: str) -> tuple[int, int, float | None]:
    """(vCPU, GPUs, on-demand USD/h) — unknown types fall back to (0, 0, None)."""
    return TYPES.get(itype, (0, 0, None))


def od_price(region: str, itype: str) -> float | None:
    return OD_PRICE_OVERRIDE.get((region, itype), type_info(itype)[2])


def is_cpu_type(itype: str | None) -> bool:
    """A CPU box type of the controller's `--class cpu` (MuJoCo lanes, no GPU)."""
    return (itype or "") in CPU_TYPES


def cpu_arch(itype: str | None) -> str:
    """"arm64" for a Graviton CPU type (CPU_ARM_TYPES), else "amd64" (every other CPU type, as before)."""
    return "arm64" if (itype or "") in CPU_ARM_TYPES else "amd64"


def box_class(itype: str | None) -> str:
    return "cpu" if is_cpu_type(itype) else "gpu"


def lanes_for(itype: str, vcpu: int | None = None, cpu_per_lane: int | None = None) -> int:
    v = vcpu if vcpu else type_info(itype)[0]
    if is_cpu_type(itype):
        return v // max(1, cpu_per_lane or CPU_PER_LANE)
    lanes = v // VCPU_PER_LANE
    cap = LANE_CAP.get(itype)
    return min(lanes, cap) if cap else lanes


_NOT_STANDARD = ("inf", "dl", "trn", "mac", "hpc")   # own quota classes despite their first letter


def instance_class(itype: str) -> str:
    """Quota class: P, STD (Standard A/C/D/H/I/M/R/T/Z families) or G (every other type, as before)."""
    if itype.startswith("p"):
        return "P"
    if itype[:1] in "acdhimrtz" and itype[:1] and not itype.startswith(_NOT_STANDARD):
        return "STD"
    return "G"
