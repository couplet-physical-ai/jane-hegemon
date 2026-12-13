"""ssh: probe (read-only), the health gate's autostart cleanup, and stopping OUR lane processes.

Every ssh: BatchMode=yes, ConnectTimeout=10, a remote `timeout N` and a local `timeout N+15`; host keys pinned
per instance id (IPs get reused) or per guest name. Own boxes: callers must have passed the ownership gate.
Guest boxes (config.guest_pool): only PROBE and STOP_LANES ever run there; nothing else is mutated.
"""
from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import time

from . import config

PROBE = r'''
import glob, json, os, pwd, subprocess, time
def sh(cmd, t=20):
    try:
        p = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=t, stdin=subprocess.DEVNULL)
        return p.returncode, p.stdout
    except Exception:
        return 124, ""
def num(x):
    try:
        return int(float(x))
    except Exception:
        return None
def readpid(path):
    try:
        pid = int(open(path).read().split()[0])
        if pid <= 1:   # signal hygiene (stage/safekill.py, inline: no repo here): os.kill(-1|0, 0) "succeeds"
            return None
        os.kill(pid, 0)
        st = open("/proc/%d/stat" % pid).read()
        return None if st[st.rindex(")") + 2] == "Z" else pid
    except Exception:
        return None
def procs():
    """pid -> (ppid, pgrp, sid, utime+stime ticks, uid) for every process."""
    out = {}
    for d in os.listdir("/proc"):
        if not d.isdigit():
            continue
        try:
            s = open("/proc/" + d + "/stat").read()
            f = s[s.rindex(")") + 2:].split()
            out[int(d)] = (int(f[1]), int(f[2]), int(f[3]), int(f[11]) + int(f[12]), os.stat("/proc/" + d).st_uid)
        except Exception:
            pass
    return out
def cpu_line():
    f = [int(x) for x in open("/proc/stat").readline().split()[1:]]
    idle = f[3] + (f[4] if len(f) > 4 else 0)
    return sum(f), sum(f) - idle
out = {"gpus": [], "apps": [], "ptys": [], "jobs": 0, "lanes": [], "ncpu": os.cpu_count(), "user": pwd.getpwuid(os.getuid()).pw_name}
# our roots: lane leaders under LANEDIR/<lane>/pid and controller jobs under JOBDIR/*.pid
roots = set()
for pf in sorted(glob.glob(os.path.expanduser("LANEDIR") + "/*/pid")):
    lane_dir = os.path.dirname(pf)
    lane = {"lane": os.path.basename(lane_dir), "pid": readpid(pf)}
    lane["alive"] = lane["pid"] is not None
    if lane["alive"]:
        roots.add(lane["pid"])
    prog = os.path.join(lane_dir, "progress")
    try:
        raw = open(prog).read().strip()
        try:
            d = json.loads(raw)
        except ValueError:
            d = {"units": raw.split()[0]}
        if not isinstance(d, dict):
            d = {"units": d}
        lane["units"] = float(d.get("units"))
        lane["ts"] = int(d.get("ts") or os.stat(prog).st_mtime)
        lane["expected_per_h"] = float(d["expected_per_h"]) if d.get("expected_per_h") is not None else None
        lane["unit"] = d.get("unit")
    except Exception:
        pass
    out["lanes"].append(lane)
for pf in glob.glob(os.path.expanduser("JOBDIR") + "/*.pid"):
    pid = readpid(pf)
    if pid is not None:
        out["jobs"] += 1
        roots.add(pid)
svc_roots = set()   # D76: box services (the look server): ours, not lanes
for pf in glob.glob(os.path.expanduser("SVCDIR") + "/*.pid"):
    pid = readpid(pf)
    if pid is not None:
        svc_roots.add(pid)
        roots.add(pid)
if svc_roots:
    out["services"] = len(svc_roots)
t0, b0, p0 = time.time(), cpu_line(), procs()
time.sleep(SAMPLE)
t1, b1, p1 = time.time(), cpu_line(), procs()
ours = {p for p, v in p1.items() if p in roots or v[1] in roots or v[2] in roots}
changed = True
while changed:
    changed = False
    for p, v in p1.items():
        if p not in ours and v[0] in ours:
            ours.add(p)
            changed = True
svc = {p for p, v in p1.items() if p in svc_roots or v[1] in svc_roots or v[2] in svc_roots}
changed = bool(svc)
while changed:
    changed = False
    for p, v in p1.items():
        if p not in svc and v[0] in svc:
            svc.add(p)
            changed = True
hz = os.sysconf("SC_CLK_TCK")
dt = max(t1 - t0, 0.001)
ncpu = out["ncpu"] or 1
me = os.getuid()
out["cpu"] = {"busy_vcpu": round((b1[1] - b0[1]) / max(b1[0] - b0[0], 1) * ncpu, 2),
              "ours_vcpu": round(sum(max(0, v[3] - p0.get(p, (0, 0, 0, v[3]))[3]) for p, v in p1.items() if p in ours) / hz / dt, 2),
              # the probe user's other processes (an Era-2 worker's own jobs outside our lane trees): not a tenant
              "user_vcpu": round(sum(max(0, v[3] - p0.get(p, (0, 0, 0, v[3]))[3]) for p, v in p1.items()
                                     if p not in ours and v[4] == me) / hz / dt, 2)}
by_uid = {}
for p, v in p1.items():
    if p not in ours:
        by_uid[v[4]] = by_uid.get(v[4], 0) + max(0, v[3] - p0.get(p, (0, 0, 0, v[3]))[3])
def uname(u):
    try:
        return pwd.getpwuid(u).pw_name
    except Exception:
        return str(u)
out["cpu"]["by_user"] = {uname(u): round(t / hz / dt, 2) for u, t in sorted(by_uid.items(), key=lambda x: -x[1])[:6]
                         if t / hz / dt >= 0.05}
out["ours_pids"] = len(ours)
try:
    mi = {}
    for line in open("/proc/meminfo"):
        k, v = line.split(":", 1)
        mi[k] = int(v.split()[0])
    page, rss = os.sysconf("SC_PAGE_SIZE"), 0
    for p in ours:
        try:
            rss += int(open("/proc/%d/statm" % p).read().split()[1]) * page
        except Exception:
            pass
    out["mem"] = {"total_mb": mi["MemTotal"] // 1024, "avail_mb": mi["MemAvailable"] // 1024, "ours_mb": rss // 1048576}
except Exception:
    pass
rc, s = sh("nvidia-smi --query-gpu=name,driver_version,utilization.gpu,memory.used,memory.total --format=csv,noheader,nounits")
out["nvidia_rc"] = rc
for line in s.splitlines():
    f = [x.strip() for x in line.split(",")]
    if len(f) >= 5:
        out["gpus"].append({"name": f[0], "driver": f[1], "util": num(f[2]), "mem_used": num(f[3]), "mem_total": num(f[4])})
sm = {}
rc, s = sh("nvidia-smi pmon -c 1 -s u")
out["pmon_rc"] = rc
for line in s.splitlines():
    f = line.split()
    if len(f) >= 4 and not line.startswith("#") and f[1].isdigit():
        sm[int(f[1])] = sm.get(int(f[1]), 0) + (num(f[3]) or 0)
rc, s = sh("nvidia-smi --query-compute-apps=pid,used_memory,process_name --format=csv,noheader,nounits")
for line in s.splitlines():
    f = [x.strip() for x in line.split(",")]
    if not f or not f[0].isdigit():
        continue
    pid = int(f[0])
    try:
        user = pwd.getpwuid(os.stat("/proc/" + f[0]).st_uid).pw_name
    except Exception:
        user = "?"
    out["apps"].append({"pid": pid, "mem": num(f[1]) if len(f) > 1 else None, "name": f[2] if len(f) > 2 else "",
                        "user": user, "ours": pid in ours, "sm": sm.get(pid) if rc == 0 else None,
                        **({"service": True} if pid in svc else {})})
rc, s = sh("who")
for line in s.splitlines():
    parts = line.split()
    if len(parts) >= 2 and parts[1].startswith("pts/") and line.rstrip().endswith(")"):
        host = line.rstrip()[line.index("(") + 1:-1]
        if host and not host.startswith(":") and not host.startswith("tmux") and not host.startswith("screen"):
            out["ptys"].append({"user": parts[0], "tty": parts[1], "from": host})
rc, s = sh("ss -tnH state established '( sport = :DCVPORT )'")
out["dcv_clients"] = len([l for l in s.splitlines() if l.strip()]) if rc == 0 else None
rc, s = sh("sudo -n timeout 20 gpubox-autooff --dry-run 2>&1", 30)
lines = [l for l in s.splitlines() if "deadline=" in l or "source=" in l]
out["autooff"] = lines[-1].strip() if lines else s.strip()[-200:]
try:
    out["uptime_s"] = int(float(open("/proc/uptime").read().split()[0]))
    out["load1"] = float(open("/proc/loadavg").read().split()[0])
except Exception:
    pass
out["ts"] = int(time.time())
print("FLEET_PROBE=" + json.dumps(out))
'''.replace("JOBDIR", config.BOX_JOB_DIR).replace("LANEDIR", config.LANE_DIR).replace(
    "DCVPORT", str(config.DCV_PORT)).replace("SAMPLE", "2").replace("SVCDIR", config.BOX_SERVICE_DIR)

# Runs on OUR boxes only (after the ownership gate): the lab AMI autostarts its own Isaac units (owned by the image's
# user, not a colleague) on every boot; on a box the controller launched they are our image's services eating our GPU.
# Stop, disable and turn them off for good (a drop-in condition; `mask` refuses these unit paths), and turn off the image's GDM autologin, unless a real client is connected to the unit
# (an established TCP connection from a non-loopback peer: the units' own localhost self-connections do not count).
# Never touches DCV clients, docker or anyone's ssh session.
AUTOSTART = r'''
import json, os, re, subprocess
def sh(cmd, t=30):
    try:
        p = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=t, stdin=subprocess.DEVNULL)
        return p.returncode, p.stdout
    except Exception:
        return 124, ""
SYSUNITS, USER, USERUNITS = SYSUNITS_, USER_, USERUNITS_
res = []
rc, s = sh("sudo -n timeout 20 ss -tnpH state established")
conns = None
if rc == 0:
    conns = set()
    for line in s.splitlines():
        f = line.split()
        peer = f[3] if len(f) >= 4 else ""
        if peer.startswith(("127.", "[::1]", "::1", "[::ffff:127.")):
            continue  # the unit talking to itself
        conns |= {int(x) for x in re.findall(r"pid=(\d+)", line)}
rc, s = sh("nvidia-smi pmon -c 1 -s u")
gpu_busy = set()
for line in s.splitlines():
    f = line.split()
    if len(f) >= 4 and not line.startswith("#") and f[1].isdigit() and f[3].isdigit() and int(f[3]) > 0:
        gpu_busy.add(int(f[1]))
rc, s = sh("who")
logged_in = sorted({l.split()[0] for l in s.splitlines() if " pts/" in l and l.rstrip().endswith(")")
                    and not l[l.index("(") + 1:].startswith((":", "tmux", "screen"))})
def cg_pids(cg):
    pids = set()
    for root, _, files in os.walk("/sys/fs/cgroup" + cg):
        if "cgroup.procs" in files:
            try:
                pids |= {int(x) for x in open(os.path.join(root, "cgroup.procs")).read().split()}
            except Exception:
                pass
    return pids
def handle(kind, unit, ctl):
    rc, s = sh(ctl + " is-active " + unit, 20)
    state = s.strip() or "unknown"
    if state != "active":
        return {"unit": unit, "kind": kind, "result": "not running (" + state + ")"}
    why = []
    if conns is None:
        why.append("unsure: cannot read connections")
    rc, cg = sh(ctl + " show -p ControlGroup --value " + unit, 20)
    pids = cg_pids(cg.strip()) if rc == 0 and cg.strip() else set()
    if conns and pids & conns:
        why.append("external client connected")
    if why:
        return {"unit": unit, "kind": kind, "result": "left running (" + "; ".join(why) + ")"}
    rc, _ = sh(ctl + " disable --now " + unit, 90)
    rc2 = off(kind, unit, ctl)
    gpu = " (was using the GPU)" if pids & gpu_busy else ""
    return {"unit": unit, "kind": kind, "result": ("stopped+off" + gpu) if rc == 0 and rc2 == 0
            else "left running (stop rc=%d, off rc=%d)" % (rc, rc2)}
def off(kind, unit, ctl):
    """Never start again on this box: a drop-in ConditionPathExists=!/etc/jh-autostart-off (systemctl mask refuses
    units whose file lives in /etc/systemd/system or ~/.config/systemd/user). System units: /etc/systemd/system/<u>.d,
    user units: /etc/systemd/user/<u>.d (read by every user manager)."""
    d = ("/etc/systemd/system/" if kind == "system" else "/etc/systemd/user/") + unit + ".d"
    body = "[Unit]\\nConditionPathExists=!/etc/jh-autostart-off\\n"
    rc, _ = sh("sudo -n timeout 20 bash -c 'touch /etc/jh-autostart-off && mkdir -p %s && printf \"%s\" > %s/jh-off.conf'" % (d, body, d))
    sh(ctl + " daemon-reload", 30)
    return rc
def mask_inactive(kind, unit, ctl):
    rc, s = sh(ctl + " is-enabled " + unit, 20)
    if s.strip() in ("enabled", "disabled", "static", "indirect", "linked"):
        sh(ctl + " disable " + unit, 30)
        rc = off(kind, unit, ctl)
        return {"unit": unit, "kind": kind, "result": "turned off (was " + s.strip() + ")" if rc == 0 else "turn-off failed"}
    return None
for u in SYSUNITS:
    r = handle("system", u, "sudo -n timeout 60 systemctl")
    if r["result"].startswith("not running"):
        r = mask_inactive("system", u, "sudo -n timeout 60 systemctl") or r
    res.append(r)
rc, uid = sh("id -u " + USER)
if rc == 0 and uid.strip():
    env = "sudo -n -u %s XDG_RUNTIME_DIR=/run/user/%s DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/%s/bus timeout 60 systemctl --user" % (USER, uid.strip(), uid.strip())
    for u in USERUNITS:
        r = handle("user:" + USER, u, env)
        if r["result"].startswith("not running"):
            r = mask_inactive("user:" + USER, u, env) or r
        res.append(r)
# the image's console autologin (it starts the user session the units hang off): off for the next boots
rc, _ = sh("sudo -n timeout 20 sed -i 's/^\\s*AutomaticLoginEnable\\s*=.*/AutomaticLoginEnable=false/' /etc/gdm3/custom.conf")
res.append({"unit": "gdm3 autologin", "kind": "system", "result": "disabled" if rc == 0 else "unchanged (rc=%d)" % rc})
# the autologin console session itself (Xorg + the DCV console agent on the GPU): end it when no DCV client is connected
rc, s = sh("sudo -n timeout 20 dcv list-connections console")
if rc == 0 and "no clients connected" in s.lower():
    rc, s = sh("loginctl list-sessions --no-legend")
    ended = []
    for line in s.splitlines():
        f = line.split()
        if len(f) >= 3 and f[2] == USER and "seat0" in line:
            if sh("sudo -n timeout 20 loginctl terminate-session " + f[0])[0] == 0:
                ended.append(f[0])
    res.append({"unit": "autologin console session", "kind": "system", "result": ("ended " + ",".join(ended)) if ended else "none"})
else:
    res.append({"unit": "autologin console session", "kind": "system", "result": "left (a DCV client is connected or dcv unreadable)"})
# the display manager itself (gdm's greeter Xorg holds a GPU context; lanes are headless): stop it and keep it off
# for the next boots, unless a DCV client is connected (overseer, Nov 17)
rc, s = sh("sudo -n timeout 20 dcv list-connections console")
if rc == 0 and "no clients connected" not in s.lower():
    res.append({"unit": "gdm", "kind": "system", "result": "left running (a DCV client is connected)"})
else:
    rc, s = sh("systemctl list-unit-files --no-legend gdm.service gdm3.service display-manager.service")
    units = [l.split()[0] for l in s.splitlines() if l.strip()]
    if not units:
        res.append({"unit": "gdm", "kind": "system", "result": "not installed"})
    for u in units[:1]:
        rc1, _ = sh("sudo -n timeout 90 systemctl disable --now " + u, 100)
        rc2, act = sh("systemctl is-active " + u, 20)
        rc3, _ = sh("sudo -n timeout 20 systemctl set-default multi-user.target", 30)
        res.append({"unit": u, "kind": "system", "result": "stopped+disabled (default multi-user)" if rc1 == 0 and act.strip() != "active"
                    else "left (disable rc=%d, now %s, set-default rc=%d)" % (rc1, act.strip(), rc3)})
print("AUTOSTART=" + json.dumps(res))
'''.replace("SYSUNITS_", json.dumps(config.AUTOSTART_SYSTEM_UNITS)).replace(
    "USERUNITS_", json.dumps(config.AUTOSTART_USER_UNITS)).replace("USER_", json.dumps(config.AUTOSTART_USER))

# Stops OUR lane processes only: the pid recorded in LANE_DIR/<lane>/pid (and controller jobs), by process group
# when the lane is a setsid leader, after checking the process belongs to the ssh user. Never by pattern.
STOP_LANES = r'''
import glob, json, os, signal, sys, time
want = set(json.loads(sys.argv[1])) if len(sys.argv) > 1 and sys.argv[1] != "all" else None
res = []
targets = [(os.path.basename(os.path.dirname(p)), p) for p in sorted(glob.glob(os.path.expanduser("LANEDIR") + "/*/pid"))]
targets += [("job:" + os.path.basename(p)[:-4], p) for p in sorted(glob.glob(os.path.expanduser("JOBDIR") + "/*.pid"))]
targets += [("svc:" + os.path.basename(p)[:-4], p) for p in sorted(glob.glob(os.path.expanduser("SVCDIR") + "/*.pid"))]
def alive(pid):
    if pid <= 1:   # signal hygiene (stage/safekill.py, inline: no repo here): os.kill(-1|0, 0) "succeeds"
        return False
    try:
        os.kill(pid, 0)
        st = open("/proc/%d/stat" % pid).read()
        return st[st.rindex(")") + 2] != "Z"
    except Exception:
        return False
ME, MYPG = os.getpid(), os.getpgid(0)
def ok(pid):   # never <= 1, never ourselves, never our own process group (killpg(pid) when pid leads its group)
    return pid > 1 and pid != ME and pid != MYPG
pending = []
for name, pf in targets:
    if want is not None and name not in want:
        continue
    try:
        pid = int(open(pf).read().split()[0])
    except Exception:
        res.append({"lane": name, "result": "no pid"})
        continue
    if not ok(pid):
        res.append({"lane": name, "pid": pid, "result": "refused: pid <= 1, ourselves or our own process group"})
        continue
    if not alive(pid):
        res.append({"lane": name, "pid": pid, "result": "not running"})
        continue
    if os.stat("/proc/%d" % pid).st_uid != os.getuid():
        res.append({"lane": name, "pid": pid, "result": "refused: not owned by us"})
        continue
    group = os.getpgid(pid) == pid
    try:
        os.killpg(pid, signal.SIGTERM) if group else os.kill(pid, signal.SIGTERM)
    except Exception as e:
        res.append({"lane": name, "pid": pid, "result": "TERM failed: %s" % e})
        continue
    pending.append((name, pid, group))
end = time.time() + 30
while pending and time.time() < end and any(alive(p) for _, p, _ in pending):
    time.sleep(1)
for name, pid, group in pending:
    if ok(pid) and alive(pid):
        try:
            os.killpg(pid, signal.SIGKILL) if group else os.kill(pid, signal.SIGKILL)
        except Exception:
            pass
        res.append({"lane": name, "pid": pid, "result": "killed (TERM timeout)"})
    else:
        res.append({"lane": name, "pid": pid, "result": "stopped"})
print("LANES_STOPPED=" + json.dumps(res))
'''.replace("LANEDIR", config.LANE_DIR).replace("JOBDIR", config.BOX_JOB_DIR).replace("SVCDIR", config.BOX_SERVICE_DIR)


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


def ssh_argv(host: str, kh_name: str, remote: str, timeout: int, user: str | None = None,
             key: str | None = None) -> list[str]:
    kh = os.path.join(config.fleet_dir(), "known_hosts.d")
    os.makedirs(kh, exist_ok=True)
    return ["timeout", str(timeout + 15), "ssh",
            "-o", "BatchMode=yes", "-o", f"ConnectTimeout={config.SSH_CONNECT_TIMEOUT}",
            "-o", "ServerAliveInterval=15", "-o", "ServerAliveCountMax=3",
            "-o", "StrictHostKeyChecking=accept-new", "-o", f"UserKnownHostsFile={kh}/{kh_name}",
            "-o", "IdentitiesOnly=yes", "-o", "LogLevel=ERROR", "-i", os.path.expanduser(key or config.ssh_key()),
            f"{user or config.BOX_USER}@{host}", f"timeout {timeout} {remote}"]


def ssh(ip: str, inst_id: str, remote: str, timeout: int = 30, stdin: str | None = None):
    """ssh to one of OUR boxes (callers passed the ownership gate); host key pinned per instance id."""
    return _ssh_runner(ssh_argv(ip, inst_id, remote, timeout), timeout, stdin)


def guest_ssh(g: dict, remote: str, timeout: int = 30, stdin: str | None = None):
    """ssh to a guest-pool box (config.guest_pool): only the read-only probe and STOP_LANES ever run here."""
    return _ssh_runner(ssh_argv(g["host"], "guest-" + g["name"], remote, timeout, g.get("user"), g.get("key")),
                       timeout, stdin)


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


def _marked(out: str, marker: str):
    for line in (out or "").splitlines():
        if line.startswith(marker + "="):
            try:
                return json.loads(line[len(marker) + 1:])
            except ValueError:
                return None
    return None


def _finish_probe(out: str) -> dict | None:
    p = _marked(out, "FLEET_PROBE")
    if p is not None:
        p["autooff_parsed"] = parse_autooff(p.get("autooff", ""))
    return p


def probe(ip: str, inst_id: str) -> dict | None:
    rc, out, _ = ssh(ip, inst_id, "python3 -", timeout=45, stdin=PROBE)
    return _finish_probe(out)


def probe_guest(g: dict) -> dict | None:
    rc, out, _ = guest_ssh(g, "python3 -", timeout=45, stdin=PROBE)
    return _finish_probe(out)


def activity(p: dict | None, gpu: bool = True) -> dict:
    """Who is using the box, from one probe. Shared tenancy: another tenant's presence is normal; only their
    *active work* matters (it defers a stop). Ours = processes in our lane/job process trees.

    tenant_active: someone logged in over ssh, a DCV viewer connected, another tenant's GPU util >= 10 % or
    >= 2 vCPU of their CPU. An idle desktop session (the lab AMI's DCV autologin) is presence, not work.
    idle (idle-sweep): no work from anyone: none of ours, no active tenant, total GPU util < 10 %.
    gpu=False (a CPU box): there is no GPU to read; idle = none of ours and no active tenant (ssh user or another
    process tree using >= 2 vCPU)."""
    if p is None:
        return {"reachable": False, "idle": False, "tenant_active": None, "tenants": [], "ours_active": None,
                "why": "probe failed (unreachable)"}
    apps = p.get("apps", [])
    # On our boxes the ssh user's processes (parity runs, smokes, our own ssh sessions) are ours, and the display
    # manager's greeter (gdm's Xorg, 0 % util) is part of the image, not a tenant (ansible-console, Nov 17).
    mine = [a for a in apps if not a.get("ours") and a.get("user") == config.BOX_USER]
    others = [a for a in apps if not a.get("ours") and a.get("user") not in (config.BOX_USER, *config.SYSTEM_GPU_USERS)]
    ptys = [x for x in p.get("ptys", []) if x.get("user") != config.BOX_USER]
    own_ptys = [x for x in p.get("ptys", []) if x.get("user") == config.BOX_USER]
    utils = [g["util"] for g in p.get("gpus", []) if g.get("util") is not None]
    util = max(utils) if utils else (None if gpu else 0)
    ours_lanes = sum(1 for ln in p.get("lanes", []) if ln.get("alive"))
    cpu = p.get("cpu") or {}
    # l10-tenant-rule: the ssh user's own processes outside our lane/job trees (an Era-2 worker's jobs, a parity run)
    # are ours, as their GPU apps and ptys already are: their CPU is never "another tenant" (it deferred the lineage-
    # first release at 01:12Z Nov 24), and it keeps the box from being idle. A probe from before the field: 0.
    user_vcpu = float(cpu.get("user_vcpu") or 0) if p.get("user", config.BOX_USER) == config.BOX_USER else 0.0
    mine_cpu = user_vcpu >= config.TENANT_BUSY_VCPU
    ours_active = bool(ours_lanes or p.get("jobs") or p.get("ours_pids") or mine or own_ptys or mine_cpu)
    if p.get("pmon_rc") == 0:
        other_sm = sum(a.get("sm") or 0 for a in others)
    else:   # no per-process GPU util: unattributable util belongs to the tenant unless we run something
        other_sm = 0 if ours_active else (util or 0)
    other_vcpu = max(0.0, (cpu.get("busy_vcpu") or 0) - (cpu.get("ours_vcpu") or 0) - user_vcpu)
    tenant = []
    if ptys:
        tenant.append("ssh users " + ",".join(sorted({x["user"] for x in ptys})))
    if p.get("dcv_clients"):
        tenant.append(f"{p['dcv_clients']} DCV viewer(s) connected")
    if other_sm >= config.IDLE_GPU_UTIL:
        tenant.append(f"other tenant GPU util {other_sm}%")
    if other_vcpu >= config.TENANT_BUSY_VCPU:
        tenant.append(f"other tenant CPU {other_vcpu:.1f} vCPU")
    tenants = sorted({a.get("user", "?") for a in others} | {x["user"] for x in ptys})
    why = list(tenant)
    if ours_lanes:
        why.append(f"{ours_lanes} of our lane(s)")
    if p.get("jobs"):
        why.append(f"{p['jobs']} controller job(s)")
    if mine_cpu:
        why.append(f"our user's own processes {user_vcpu:.1f} vCPU")
    if util is None:
        why.append("GPU util unknown")
    elif util >= config.IDLE_GPU_UTIL and not tenant and not ours_active:
        why.append(f"GPU util {util}%")
    if not why and tenants:
        why.append("idle (co-tenants present, not working: " + ",".join(tenants) + ")")
    return {"reachable": True, "tenant_active": bool(tenant), "tenant_why": "; ".join(tenant),
            "tenants": tenants, "ours_active": ours_active, "ours_lanes": ours_lanes,
            "idle": not (tenant or ours_active or util is None or util >= config.IDLE_GPU_UTIL),
            "gpu_util": util, "why": "; ".join(why) or "idle"}


def local_user_procs(user: str) -> int:
    """How many processes `user` runs on this controller; -1 when unsure (callers treat unsure as busy)."""
    try:
        p = subprocess.run(["pgrep", "-u", user, "-c"], capture_output=True, text=True, timeout=10)
        return int(p.stdout.strip() or 0) if p.returncode in (0, 1) else -1
    except Exception:  # noqa: BLE001
        return -1


def stop_autostart(ip: str, inst_id: str) -> list[dict]:
    """OUR boxes only (after the ownership gate): stop the AMI's autostarted Isaac units that are provably idle."""
    rc, out, err = ssh(ip, inst_id, "python3 -", timeout=300, stdin=AUTOSTART)
    res = _marked(out, "AUTOSTART")
    return res if res is not None else [{"unit": "*", "result": f"script failed rc={rc}: {(err or out)[-200:]}"}]


def _stop_lanes_cmd(lanes) -> str:
    return "python3 - " + ("all" if lanes is None else shlex.quote(json.dumps(sorted(lanes))))


def stop_our_lanes(ip: str, inst_id: str, lanes=None) -> list[dict] | None:
    """Stop OUR lane processes on one of our boxes (by recorded pid / process group, never by pattern)."""
    rc, out, _ = ssh(ip, inst_id, _stop_lanes_cmd(lanes), timeout=90, stdin=STOP_LANES)
    return _marked(out, "LANES_STOPPED")


def stop_our_lanes_guest(g: dict, lanes=None) -> list[dict] | None:
    rc, out, _ = guest_ssh(g, _stop_lanes_cmd(lanes), timeout=90, stdin=STOP_LANES)
    return _marked(out, "LANES_STOPPED")
