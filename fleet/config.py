"""Constants for the jane-hegemon GPU fleet controller.

Ids come from docs/infra/gpu-fleet.md (ingest snapshot 2026-11-16 21:13Z). Quota values, usage and
spot prices are always read live; only on-demand list prices are kept here.
"""
from __future__ import annotations

import os

ACCOUNT_ID = "340752802981"
DEFAULT_PROFILE = "exowatt-sso"

CONTROLLER_KEY = "exowatt:controller"
CONTROLLER = "jane-hegemon"
POOL_KEY = "exowatt:lane-pool"
SHUTOFF_KEY = "exowatt:shutoff-at"
TOKEN_KEY = "exowatt:launch-token"
OWNER = "farce"
OWNER_EMAIL = "farce@exowatt.com"

AWS_TIMEOUT = 60          # every AWS call
WAIT_TIMEOUT = 600        # `aws ec2 wait …` ceiling
SSH_CONNECT_TIMEOUT = 10
MAX_HOURS = 12            # gpubox-autooff caps every shutoff value at 12 h after it first sees it
IDLE_MINUTES = 15
IDLE_GPU_UTIL = 10        # percent
VCPU_PER_LANE = 4         # <= 1 Isaac server per 4 vCPU (evals are CPU-bound)
LANE_CAP = {"g7.8xlarge": 6}   # Jane: <= 6 lanes per g7.8xlarge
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
        "ami": "ami-0059939897ef44b82",
        "key": "isaac-sim-farce",
        "sgs": ["sg-0627531ade50bd325"],
        "profile": "praxis-lab-box",
        "subnets": [
            ("us-east-1b", "subnet-0b245a0009c4cc235"),
            ("us-east-1a", "subnet-0a4334a6a026d23dd"),
            ("us-east-1d", "subnet-0b1825c0011e233b6"),
            ("us-east-1c", "subnet-0aa2ae8b6c11d936c"),
            ("us-east-1e", "subnet-0cca609667d9af593"),
            ("us-east-1f", "subnet-047bc94fdec9f0e54"),
        ],
        "margin": 32,
    },
    "us-east-2": {
        "ami": "ami-048a9ac8bf2c10d14",
        "key": "vla-bench-farce",
        "sgs": ["sg-0bd35be54b832e7a6"],
        "profile": "praxis-lab-box",
        "subnets": [
            ("us-east-2a", "subnet-031494c20d1b3c3f4"),
            ("us-east-2b", "subnet-07ad51beee3a9af6c"),
            ("us-east-2c", "subnet-0320529e3388ef1d6"),
        ],
        "margin": 0,
    },
    "us-west-2": {
        "ami": "ami-096c7ec178e5414ce",
        "key": "vla-data-orb",
        "sgs": ["sg-03a40d5ff83b2361f"],
        "profile": "praxis-lab-box",
        "subnets": [
            ("us-west-2c", "subnet-0e9cfcdb19b04d9a3"),
            ("us-west-2b", "subnet-054003fadd3e3c8a4"),
            ("us-west-2a", "subnet-0742a3928109535a2"),
            ("us-west-2d", "subnet-084b62dbb55983128"),
        ],
        "margin": 0,
    },
    "ap-northeast-1": {"margin": 0},
}
LAUNCH_REGIONS = ["us-east-1", "us-east-2", "us-west-2"]   # ladder order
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
# Tokyo on-demand differs (only types we have seen there).
OD_PRICE_OVERRIDE = {
    ("ap-northeast-1", "g6e.4xlarge"): 4.357,
    ("ap-northeast-1", "g6e.8xlarge"): 6.568,
}

# Service Quotas codes (vCPU) per (class, market).
QUOTA_CODES = {
    ("G", "on-demand"): "L-DB2E81BA",
    ("G", "spot"): "L-3819A6DF",
    ("P", "on-demand"): "L-417A185B",
    ("P", "spot"): "L-7212CCBC",
}
CW_CLASS = {("G", "on-demand"): "G/OnDemand", ("G", "spot"): "G/Spot",
            ("P", "on-demand"): "P/OnDemand", ("P", "spot"): "P/Spot"}

# Hard deny-list: checked before every mutating call, even when the controller tags match.
DENY_NAME_GLOBS = [
    "dodo-sim*", "eden-eval-1", "eden-eval*", "exowatt-omniverse-render", "exowatt-omniverse*",
    "arch-bench*", "athena-*", "emu-build-box", "ercot-analyst-vllm*", "ercot-analyst*",
    "dsv4-serve*", "nemotron-transcribe*",
]
DENY_TAG_KEYS = ["exowatt:gpubox-slot", "aws:autoscaling:groupName", "aws:ec2launchtemplate:id-asg"]
DENY_TAG_VALUES = {"exowatt:app": "gpuboxes"}

# The lab AMI autostarts another user's Isaac services (gotcha 7) and, ~2 min after boot, a GDM autologin
# desktop for that user with an Amazon DCV console session whose dcvagent holds GPU memory (a compute
# process owned by someone else, so `down` would refuse the box). Lanes are headless: on OUR boxes only,
# the gate stops all of them.
AUTOSTART_SYSTEM_UNITS = ["isaac-real-page.service", "dcvserver.service", "dcvsessionlauncher.service"]
SETTLE_UPTIME_S = 180     # the gate waits for boot to settle (desktop autologin lands ~2 min after boot)
AUTOSTART_USER = "puranjay"
AUTOSTART_USER_UNITS = ["isaac-lab-stream.service", "isaac-sim-live.service", "isaac-sim-page.service"]
BOX_USER = "ubuntu"
BOX_JOB_DIR = "~/.jane-hegemon/jobs"   # the lane runner writes <job>.pid here; idle-sweep reads it


def fleet_dir() -> str:
    return os.environ.get("FLEET_DIR", "/data/jane-hegemon/fleet")


def ssh_key() -> str:
    return os.path.expanduser(os.environ.get("FLEET_SSH_KEY", "~/.ssh/isaac-orb-devbox"))


def type_info(itype: str) -> tuple[int, int, float | None]:
    """(vCPU, GPUs, on-demand USD/h) — unknown types fall back to (0, 0, None)."""
    return TYPES.get(itype, (0, 0, None))


def od_price(region: str, itype: str) -> float | None:
    return OD_PRICE_OVERRIDE.get((region, itype), type_info(itype)[2])


def lanes_for(itype: str, vcpu: int | None = None) -> int:
    v = vcpu if vcpu else type_info(itype)[0]
    lanes = v // VCPU_PER_LANE
    cap = LANE_CAP.get(itype)
    return min(lanes, cap) if cap else lanes


def instance_class(itype: str) -> str:
    return "P" if itype.startswith("p") else "G"
