"""ssh to our own boxes: probe (read-only), the health gate, and the AMI autostart cleanup.

Every ssh: BatchMode=yes, ConnectTimeout=10, a remote `timeout N` and a local `timeout N+15`;
host keys pinned per instance id (IPs get reused). Callers must have passed the ownership gate.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import time

from . import config

PROBE = r'''
import glob, json, os, pwd, subprocess
def sh(cmd, t=20):
    try:
        p = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=t)
        return p.returncode, p.stdout
    except Exception:
        return 124, ""
def num(x):
    try:
        return int(float(x))
    except Exception:
        return None
out = {"gpus": [], "apps": [], "ptys": [], "jobs": 0}
rc, s = sh("nvidia-smi --query-gpu=name,driver_version,utilization.gpu,memory.used,memory.total --format=csv,noheader,nounits")
out["nvidia_rc"] = rc
for line in s.splitlines():
    f = [x.strip() for x in line.split(",")]
    if len(f) >= 5:
        out["gpus"].append({"name": f[0], "driver": f[1], "util": num(f[2]), "mem_used": num(f[3]), "mem_total": num(f[4])})
rc, s = sh("nvidia-smi --query-compute-apps=pid,used_memory,process_name --format=csv,noheader,nounits")
for line in s.splitlines():
    f = [x.strip() for x in line.split(",")]
    if not f or not f[0].isdigit():
        continue
    try:
        user = pwd.getpwuid(os.stat("/proc/" + f[0]).st_uid).pw_name
    except Exception:
        user = "?"
    out["apps"].append({"pid": int(f[0]), "mem": num(f[1]) if len(f) > 1 else None, "name": f[2] if len(f) > 2 else "", "user": user})
rc, s = sh("who")
for line in s.splitlines():
    parts = line.split()
    if len(parts) >= 2 and parts[1].startswith("pts/") and line.rstrip().endswith(")"):
        host = line.rstrip().rsplit("(", 1)[-1][:-1]
        if host and not host.startswith(":") and not host.startswith("tmux") and not host.startswith("screen"):
            out["ptys"].append({"user": parts[0], "tty": parts[1], "from": host})
rc, s = sh("sudo -n timeout 20 gpubox-autooff --dry-run 2>&1", 30)
lines = [l for l in s.splitlines() if "deadline=" in l or "source=" in l]
out["autooff"] = lines[-1].strip() if lines else s.strip()[-200:]
for pf in glob.glob(os.path.expanduser("JOBDIR") + "/*.pid"):
    try:
        os.kill(int(open(pf).read().strip()), 0)
        out["jobs"] += 1
    except Exception:
        pass
try:
    out["uptime_s"] = int(float(open("/proc/uptime").read().split()[0]))
    out["load1"] = float(open("/proc/loadavg").read().split()[0])
except Exception:
    pass
print("FLEET_PROBE=" + json.dumps(out))
'''.replace("JOBDIR", config.BOX_JOB_DIR)

AUTOSTART = """set -u
for u in {sysunits}; do sudo -n timeout 60 systemctl disable --now "$u" >/dev/null 2>&1; echo "system $u: $(systemctl is-active "$u" 2>/dev/null)"; done
if id {user} >/dev/null 2>&1; then
  U=$(id -u {user})
  for s in {userunits}; do
    sudo -n -u {user} XDG_RUNTIME_DIR=/run/user/$U DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/$U/bus timeout 60 systemctl --user disable --now "$s" >/dev/null 2>&1
    echo "user $s: $(sudo -n -u {user} XDG_RUNTIME_DIR=/run/user/$U DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/$U/bus timeout 20 systemctl --user is-active "$s" 2>/dev/null)"
  done
fi
for c in $(sudo -n timeout 30 docker ps -q 2>/dev/null); do
  sudo -n timeout 30 docker update --restart=no "$c" >/dev/null 2>&1; sudo -n timeout 90 docker stop "$c" >/dev/null 2>&1; echo "docker $c: stopped"
done
echo AUTOSTART_DONE
""".format(sysunits=" ".join(config.AUTOSTART_SYSTEM_UNITS), user=config.AUTOSTART_USER,
           userunits=" ".join(config.AUTOSTART_USER_UNITS))


def _default_ssh_runner(argv, timeout, stdin):
    try:
        p = subprocess.run(argv, input=stdin, capture_output=True, text=True, timeout=timeout + 20,
                           stdin=None if stdin is not None else subprocess.DEVNULL,
                           env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
    except subprocess.TimeoutExpired:
        return 124, "", "python-side timeout"
    return p.returncode, p.stdout, p.stderr


_ssh_runner = _default_ssh_runner
_sleep = time.sleep
_now = time.time


def set_ssh_runner(fn):
    global _ssh_runner
    _ssh_runner = fn


def ssh_argv(ip: str, inst_id: str, remote: str, timeout: int) -> list[str]:
    kh = os.path.join(config.fleet_dir(), "known_hosts.d")
    os.makedirs(kh, exist_ok=True)
    return ["timeout", str(timeout + 15), "ssh",
            "-o", "BatchMode=yes", "-o", f"ConnectTimeout={config.SSH_CONNECT_TIMEOUT}",
            "-o", "ServerAliveInterval=15", "-o", "ServerAliveCountMax=3",
            "-o", "StrictHostKeyChecking=accept-new", "-o", f"UserKnownHostsFile={kh}/{inst_id}",
            "-o", "IdentitiesOnly=yes", "-o", "LogLevel=ERROR", "-i", config.ssh_key(),
            f"{config.BOX_USER}@{ip}", f"timeout {timeout} {remote}"]


def ssh(ip: str, inst_id: str, remote: str, timeout: int = 30, stdin: str | None = None):
    return _ssh_runner(ssh_argv(ip, inst_id, remote, timeout), timeout, stdin)


def wait_ssh(ip: str, inst_id: str, budget: int = 600) -> bool:
    end = _now() + budget
    while _now() < end:
        rc, _, _ = ssh(ip, inst_id, "true", timeout=15)
        if rc == 0:
            return True
        _sleep(10)
    return False


def wait_settled(ip: str, inst_id: str, min_uptime: int = config.SETTLE_UPTIME_S, budget: int = 420) -> int | None:
    """Wait until the box has been up min_uptime seconds and systemd finished booting. Returns uptime."""
    end = _now() + budget
    up = None
    while _now() < end:
        rc, out, _ = ssh(ip, inst_id, "bash -c 'cut -d. -f1 /proc/uptime; systemctl is-system-running'",
                         timeout=20)
        lines = (out or "").split()
        if rc in (0, 1) and lines and lines[0].isdigit():
            up = int(lines[0])
            if up >= min_uptime and (lines[1:] or ["?"])[0] in ("running", "degraded"):
                return up
        _sleep(10)
    return up


def parse_autooff(line: str) -> dict:
    kv = dict(re.findall(r"(\w+)=(\S+)", line or ""))
    out = {"source": kv.get("source"), "action": kv.get("action")}
    for k in ("deadline", "now"):
        try:
            out[k] = int(kv[k])
        except (KeyError, ValueError):
            out[k] = None
    return out


def probe(ip: str, inst_id: str) -> dict | None:
    rc, out, _ = ssh(ip, inst_id, "python3 -", timeout=45, stdin=PROBE)
    for line in (out or "").splitlines():
        if line.startswith("FLEET_PROBE="):
            try:
                p = json.loads(line[len("FLEET_PROBE="):])
            except ValueError:
                return None
            p["autooff_parsed"] = parse_autooff(p.get("autooff", ""))
            return p
    return None


def activity(p: dict | None) -> dict:
    """Idle/busy verdict from one probe. Foreign = any SSH pty, any GPU process not run by ubuntu."""
    if p is None:
        return {"reachable": False, "idle": False, "foreign": None, "why": "probe failed (unreachable)"}
    foreign_ptys = p.get("ptys", [])
    foreign_gpu = [a for a in p.get("apps", []) if a.get("user") != config.BOX_USER]
    utils = [g["util"] for g in p.get("gpus", []) if g.get("util") is not None]
    util = max(utils) if utils else None
    why = []
    if foreign_ptys:
        why.append("ssh users " + ",".join(sorted({x["user"] for x in foreign_ptys})))
    if foreign_gpu:
        why.append("foreign GPU processes " + ",".join(sorted({a["user"] for a in foreign_gpu})))
    if p.get("jobs"):
        why.append(f"{p['jobs']} controller job(s)")
    if util is None:
        why.append("GPU util unknown")
    elif util >= config.IDLE_GPU_UTIL:
        why.append(f"GPU util {util}%")
    return {"reachable": True, "foreign": bool(foreign_ptys or foreign_gpu), "idle": not why,
            "gpu_util": util, "why": "; ".join(why) or "idle"}


def stop_autostart(ip: str, inst_id: str) -> str:
    rc, out, err = ssh(ip, inst_id, "bash -s", timeout=300, stdin=AUTOSTART)
    return (out or "") + (err or "")
