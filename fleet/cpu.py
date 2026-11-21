"""The CPU box class (`--class cpu`): MuJoCo lanes on plain Ubuntu 24.04 x86_64 boxes (docs/concepts/backends.md).

- AMI: the public SSM parameter config.CPU_AMI_SSM, resolved per region (read-only `ssm get-parameter`), cached for
  the process; fleet.guard refuses a CPU launch whose AMI is not the value resolved here.
- user-data (cloud-init): installs python3-venv + build-essential only (MuJoCo itself is the lane bootstrap's job)
  and the autooff guard `jh-autooff`: a systemd timer that, every 60 s, reads `exowatt:shutoff-at` from IMDS
  (instance-metadata tags are enabled at launch) and powers off at the deadline. Same contract as the lab AMI's
  gpubox-autooff, so `gpubox-autooff` is a symlink to it and the probe, the gate and `extend` read it unchanged.
  Nothing else is limited: no ulimits, cgroup caps or rate limits.
"""
from __future__ import annotations

import re
import textwrap

from . import aws, config

AMI_RE = re.compile(r"^ami-[0-9a-f]{8,17}$")
_AMI_CACHE: dict[str, str] = {}

AUTOOFF_TIMER = "jh-autooff.timer"
AUTOOFF_PATH = "/usr/local/sbin/jh-autooff"
PACKAGES = ["python3-venv", "build-essential"]

AUTOOFF = r'''#!/usr/bin/env python3
"""jh-autooff: power off this box at its exowatt:shutoff-at EC2 tag (read via IMDS instance-metadata tags).

Installed by the jane-hegemon fleet controller on CPU boxes; the same contract as the lab AMI's gpubox-autooff:
deadline = min(tag, first time this tag value was seen + 12 h). With no usable tag (IMDS tags off, missing, not a
Unix epoch, or older than this boot) the deadline is boot + 12 h. At the deadline: `systemctl poweroff` (EC2 stop,
or terminate for a one-time spot box). `--dry-run` prints the same line and changes nothing:
    deadline=<epoch> source=tag|boot now=<epoch> action=none|poweroff
"""
import json, os, sys, time, urllib.request

CAP_S = 12 * 3600
KEY = "exowatt:shutoff-at"
SEEN = "/var/lib/jh-autooff/seen.json"
IMDS = "http://169.254.169.254/latest"


def imds_tag():
    try:
        tok = urllib.request.urlopen(urllib.request.Request(
            IMDS + "/api/token", method="PUT", headers={"X-aws-ec2-metadata-token-ttl-seconds": "300"}),
            timeout=5).read().decode()
        return urllib.request.urlopen(urllib.request.Request(
            IMDS + "/meta-data/tags/instance/" + KEY, headers={"X-aws-ec2-metadata-token": tok}),
            timeout=5).read().decode().strip()
    except Exception:
        return None


def main():
    dry = "--dry-run" in sys.argv[1:]
    now = int(time.time())
    with open("/proc/uptime") as f:
        boot = now - int(float(f.read().split()[0]))
    try:
        tag = int(imds_tag())
    except (TypeError, ValueError):
        tag = None
    deadline, source = boot + CAP_S, "boot"
    if tag is not None and tag > boot:
        try:
            with open(SEEN) as f:
                seen = json.load(f)
        except Exception:
            seen = {}
        first = seen.get(str(tag))
        if first is None:
            first = now
            if not dry:
                try:
                    os.makedirs(os.path.dirname(SEEN), exist_ok=True)
                    seen = {k: v for k, v in seen.items() if now - int(v) < 7 * 86400}
                    seen[str(tag)] = now
                    with open(SEEN + ".tmp", "w") as f:
                        json.dump(seen, f)
                    os.replace(SEEN + ".tmp", SEEN)
                except Exception:
                    pass
        deadline, source = min(tag, int(first) + CAP_S), "tag"
    action = "poweroff" if now >= deadline else "none"
    print("deadline=%d source=%s now=%d action=%s" % (deadline, source, now, action), flush=True)
    if action == "poweroff" and not dry:
        os.execvp("systemctl", ["systemctl", "poweroff"])


if __name__ == "__main__":
    main()
'''

SERVICE = """[Unit]
Description=jane-hegemon autooff: power off at the exowatt:shutoff-at tag (boot + 12 h without one)

[Service]
Type=oneshot
ExecStart=/usr/bin/python3 /usr/local/sbin/jh-autooff
TimeoutStartSec=60
"""

TIMER = """[Unit]
Description=jane-hegemon autooff check every 60 s

[Timer]
OnBootSec=60
OnUnitActiveSec=60
AccuracySec=5

[Install]
WantedBy=timers.target
"""


def _block(text: str) -> str:
    return textwrap.indent(text, "      ")


def ssh_pubkey() -> str | None:
    """The controller's ssh public key (config.ssh_key() + ".pub"), or None if it is not on this machine."""
    try:
        with open(config.ssh_key() + ".pub") as f:
            k = f.read().strip().splitlines()[0].strip()
    except (OSError, IndexError):
        return None
    return k if re.fullmatch(r"(ssh-ed25519|ssh-rsa|ecdsa-sha2-nistp\d+) [A-Za-z0-9+/=]+( [^\n'\\]*)?", k) else None


def user_data() -> str:
    """cloud-init for a CPU box: the controller's ssh key (Nov 17: the region key pairs differ, us-east-1's
    `isaac-sim-farce` is not the key the controller holds, so a stock-Ubuntu CPU box there was unreachable; the GPU AMIs
    bake our key in), the autooff guard first (enabled before anything is installed), then python3-venv +
    build-essential. Every command is bounded and non-interactive."""
    key = ssh_pubkey()
    keys = (f"ssh_authorized_keys:\n  - '{key}'\n" if key else "")
    apt = ("export DEBIAN_FRONTEND=noninteractive; "
           "timeout 900 apt-get -y -o DPkg::Lock::Timeout=300 update && "
           "timeout 1200 apt-get -y -o DPkg::Lock::Timeout=300 install --no-install-recommends "
           + " ".join(PACKAGES))
    return (
        "#cloud-config\n"
        "# jane-hegemon fleet CPU box. The lane bootstrap installs the simulator; nothing here limits anything.\n"
        + keys +
        "write_files:\n"
        f"  - path: {AUTOOFF_PATH}\n"
        "    permissions: '0755'\n"
        "    content: |\n" + _block(AUTOOFF) +
        "  - path: /etc/systemd/system/jh-autooff.service\n"
        "    permissions: '0644'\n"
        "    content: |\n" + _block(SERVICE) +
        f"  - path: /etc/systemd/system/{AUTOOFF_TIMER}\n"
        "    permissions: '0644'\n"
        "    content: |\n" + _block(TIMER) +
        "runcmd:\n"
        f"  - [ln, -sf, {AUTOOFF_PATH}, /usr/local/sbin/gpubox-autooff]\n"
        "  - [systemctl, daemon-reload]\n"
        f"  - [systemctl, enable, --now, {AUTOOFF_TIMER}]\n"
        f"  - [sh, -c, '{apt}']\n"
    )


def _ami_key(region: str, arch: str) -> str:
    return region if arch == "amd64" else f"{region}/{arch}"


def resolve_ami(region: str, arch: str = "amd64") -> str:
    """The current Ubuntu 24.04 gp3 AMI of a region (public SSM parameter), cached per process. `arch` "arm64": the
    Graviton night box (config.CPU_ARM_TYPES, CPU_AMI_SSM_ARM); the default is the amd64 AMI, as before."""
    if arch not in ("amd64", "arm64"):
        raise aws.AwsError("BadAmi", f"no Ubuntu AMI parameter for arch {arch!r}", "fatal")
    k = _ami_key(region, arch)
    if k not in _AMI_CACHE:
        name = config.CPU_AMI_SSM if arch == "amd64" else config.CPU_AMI_SSM_ARM
        d = aws.run("ssm", "get-parameter", ["--name", name], region=region) or {}
        ami = (d.get("Parameter") or {}).get("Value", "")
        if not AMI_RE.match(ami):
            raise aws.AwsError("BadAmi", f"SSM {name} in {region} returned {ami!r}", "fatal")
        _AMI_CACHE[k] = ami
    return _AMI_CACHE[k]


def resolved_ami(region: str, arch: str = "amd64") -> str | None:
    """What resolve_ami returned in this process (the guard's reference value), or None."""
    return _AMI_CACHE.get(_ami_key(region, arch))


GATE_CMD = ("bash -c 'cloud-init status --wait >/dev/null 2>&1; "
            "echo cloud_init=$(cloud-init status 2>/dev/null | sed -n \"s/^status: //p\" | head -1); "
            "echo python3=$(command -v python3 || echo missing); "
            "python3 -c \"import ensurepip, venv\" >/dev/null 2>&1 && echo venv=ok || echo venv=missing; "
            f"echo timer=$(systemctl is-active {AUTOOFF_TIMER} 2>/dev/null || true)'")


def parse_gate(out: str) -> dict:
    kv = dict(re.findall(r"^(\w+)=(.*)$", out or "", re.M))
    return {"cloud_init": kv.get("cloud_init") or None, "python3": kv.get("python3") or "missing",
            "venv": kv.get("venv") == "ok", "timer": kv.get("timer") or None}
