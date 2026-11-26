"""Jane's night on a fleet box (JH_NIGHT_REMOTE=1): her sandbox and the code gate run on the night box, the rest stays.

Design, cost and operations: docs/operations/remote-nights.md. Off by default: with JH_NIGHT_REMOTE unset (or anything
but "1") night/run.py never imports this module and every night runs exactly as before (BwrapIsolation, the devbox).

What runs on the box (a Graviton4 m8g(d).4xlarge of campaign `jh-night`: the devbox's own CPU, vCPU count and memory):
  - Jane's sandbox: the argv night/sandbox.py Sandbox.argv() builds here, byte for byte (the same host paths
    /data/floor/n-<id>/..., /data/floor/rt/<key>, /data/floor/rt/rust-<key>; the same memory scope and slice names),
    started on the box in a private mount namespace whose /usr and /etc files are the devbox's (synced to /data/jhsys:
    every bind the sandbox makes sees the devbox's bytes, the box's own system is never touched);
  - the outside end of the gateway relay (<night>/gw/gw.sock -> the fleet's reverse tunnel -> the gateway);
  - every code gate step (night/jlbuild.py run_gate's sandboxes), in the same night slice.
What stays on the devbox: the workspace build and its Veil lint, the rehearsal / train / look services (their spool is
mirrored both ways once a second), the lanes, the ship rule, the night report's lint, events and the ledger.

Ownership and modes travel by number (rsync --numeric-ids, root on both ends; user `jane` has the devbox's uid/gid on
the box), so the files Jane sees are the files she would see on the devbox. A night that loses its box (no answer for
LOST_S seconds) fails (BoxLost); the night's deadline is kept twice: by the driver here and by the argv's own
`timeout` on the box.
"""
from __future__ import annotations

import argparse
import base64
import contextlib
import fcntl
import hashlib
import inspect
import json
import locale
import os
import pwd
import re
import select
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path

from night import jlbuild as JL
from night import sandbox as SB
from night.run import BwrapIsolation
from stage.safekill import safe_kill

ENV = "JH_NIGHT_REMOTE"
CAMPAIGN_ENV = "JH_NIGHT_CAMPAIGN"
BOX_ENV = "JH_NIGHT_BOX"              # an explicit instance id (smokes, pinning); else the least busy box of the campaign
DEFAULT_CAMPAIGN = "jh-night"
TUNNEL_PORT = 18443                   # stage/lanes.py TUNNEL_PORT: box 127.0.0.1:18443 -> devbox -> gateway:443
HELPERS = "/data/jhsys/helpers"      # box-side helper scripts (root-owned, world-readable; never a bind source)
SYSROOT = "/data/jhsys"               # box: the devbox's /usr and the /etc files the sandbox binds
# Nov 24 (brief era2-freeze-l10 A2): `night.remote check` failed once on the night box on a symlink clash under
# /usr/src/linux-headers-* (a path that is a directory on one side and a symlink on the other) and passed on re-run. No
# night needs kernel headers: they are not synced (an excluded path is never deleted on the box either), and --force
# lets a directory on the box be replaced by the devbox's symlink (or file) instead of failing the sync.
USR_SYNC_EXTRA = ("--force", "--exclude=/src/linux-headers-*", "--exclude=/src/linux-hwe-*")
MARKS = "/data/jhsys/.marks"          # box: what was synced (system stamp, runtime trees)
LOST_S = float(os.environ.get("JH_NIGHT_REMOTE_LOST_S") or 300)   # no answer from the box this long: the box is lost
TICK_S = 1.0
OUT_CHUNK = 4 << 20
REQ_MAX = 1 << 20


def enabled() -> bool:
    """JH_NIGHT_REMOTE=1: nights run on a night box. Anything else (unset, "", "0"): the devbox, exactly as before."""
    return os.environ.get(ENV) == "1"


def log(msg: str) -> None:
    print(f"{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())} night-remote: {msg}", file=sys.stderr, flush=True)


class RemoteError(RuntimeError):
    """The box could not be reached or a box-side step failed (the rig, never Jane's library)."""


class BoxLost(RemoteError):
    """The night's box stopped answering for LOST_S: the night fails (box loss is a night failure)."""


class NoModelRoute(RemoteError):
    """jh-tunnel-night: the box answers but the model does not answer through the box's own gateway tunnel (night_route).
    The night does not start on that box; stage/round.py waits and tries again (never the devbox, never without a
    model)."""


def _q(p) -> str:
    return shlex.quote(str(p))


def _text(b: bytes) -> str:
    """Bytes -> str exactly as subprocess.run(text=True) decodes a captured stream (locale encoding, universal
    newlines), so a gate step's output reads the same as it would here."""
    enc = locale.getpreferredencoding(False)
    return b.decode(enc).replace("\r\n", "\n").replace("\r", "\n")


def _guard_pid(var: str) -> str:
    return f'[[ "${var}" =~ ^[0-9]+$ ]] && [ "${var}" -gt 1 ]'


# ---------------------------------------------------------------------------------------------------- box-side helpers
NS_PY = r'''import base64, json, os, pwd, subprocess, sys
# Runs as root in a private mount namespace (unshare --mount): the devbox's /usr and /etc files over the box's, then
# the sandbox command as the box user, with the same argv as on the devbox. mode agent: detached, pid/out/err/rc files
# in a dir; mode call: argv on stdin, {rc, out, err} (base64) or {timeout} on stdout.
sysroot, user, mode = sys.argv[1], sys.argv[2], sys.argv[3]
pw = pwd.getpwnam(user)
groups = os.getgrouplist(user, pw.pw_gid)


def bind(src, dst):
    subprocess.run(["mount", "--bind", src, dst], check=True, stdin=subprocess.DEVNULL, timeout=60)


bind(os.path.join(sysroot, "usr"), "/usr")
etc = os.path.join(sysroot, "etc")
for n in sorted(os.listdir(etc)):
    if not os.path.islink(os.path.join(etc, n)):
        bind(os.path.join(etc, n), "/etc/" + n)
env = {"PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin", "HOME": pw.pw_dir, "USER": user,
       "LOGNAME": user, "LANG": "C.UTF-8", "XDG_RUNTIME_DIR": f"/run/user/{pw.pw_uid}",
       "DBUS_SESSION_BUS_ADDRESS": f"unix:path=/run/user/{pw.pw_uid}/bus"}


def drop():
    os.setgroups(groups)
    os.setgid(pw.pw_gid)
    os.setuid(pw.pw_uid)


def put(path, text):
    with open(path + ".tmp", "w") as f:
        f.write(text)
    os.replace(path + ".tmp", path)


if mode == "agent":
    d = sys.argv[4]
    with open(os.path.join(d, "argv.json")) as f:
        spec = json.load(f)
    argv = spec["argv"]
    # D94: the task prompt on the agent's stdin (a root-owned file in the dir), else /dev/null as before
    sin = open(spec["stdin"], "rb") if spec.get("stdin") else subprocess.DEVNULL
    with open(os.path.join(d, "out"), "wb") as so, open(os.path.join(d, "err"), "wb") as se:
        os.chmod(os.path.join(d, "out"), 0o644)
        os.chmod(os.path.join(d, "err"), 0o644)
        p = subprocess.Popen(argv, stdin=sin, stdout=so, stderr=se, preexec_fn=drop, env=env,
                             start_new_session=True)
        if sin is not subprocess.DEVNULL:
            sin.close()
        put(os.path.join(d, "pid"), str(p.pid))
        rc = p.wait()
    put(os.path.join(d, "rc"), str(rc))
else:
    spec = json.load(sys.stdin)
    try:
        r = subprocess.run(spec["argv"], stdin=subprocess.DEVNULL, capture_output=True, preexec_fn=drop, env=env,
                           timeout=float(spec["timeout"]))
        print(json.dumps({"rc": r.returncode, "out": base64.b64encode(r.stdout).decode(),
                          "err": base64.b64encode(r.stderr).decode()}))
    except subprocess.TimeoutExpired:
        print(json.dumps({"timeout": True}))
'''

SYNC_PY = r'''import base64, json, os, stat, sys
# The spool mirror (root on the box): the driver's files in (never into a req dir), Jane's requests out, the agent's
# output and state out. One JSON request per line on stdin, one JSON answer per line on stdout.
night = sys.argv[1]
spool = os.path.join(night, "spool")
agent = os.path.join(night, ".agent")
REQ_MAX = %(REQ_MAX)d


def path_of(rel):
    parts = rel.split("/")
    if parts[0] != "spool" or ".." in parts or "" in parts or "." in parts or "req" in parts:
        return None
    cur = night
    for part in parts[:-1]:
        cur = os.path.join(cur, part)
        if os.path.islink(cur) or (os.path.lexists(cur) and not os.path.isdir(cur)):
            return None
    return os.path.join(night, rel)


def apply(x):
    p = path_of(x["rel"])
    if p is None:
        return "refused"
    if x.get("delete"):
        if os.path.islink(p) or os.path.isfile(p):
            os.unlink(p)
        return "ok"
    mode, uid, gid = int(x["mode"]), int(x["uid"]), int(x["gid"])
    if x.get("dir"):
        if not os.path.isdir(p):
            os.mkdir(p)
        os.chmod(p, mode)
        os.chown(p, uid, gid)
        return "ok"
    tmp = p + ".jhn-tmp-" + str(os.getpid())
    with open(tmp, "wb") as f:
        f.write(base64.b64decode(x["b64"]))
    os.chown(tmp, uid, gid)
    os.chmod(tmp, mode)
    os.replace(tmp, p)
    return "ok"


def reqs():
    out = {}
    for dp, dn, fn in os.walk(spool):
        dn.sort()
        if os.path.basename(dp) != "req":
            continue
        for n in sorted(fn):
            if not n.endswith(".json"):
                continue
            p = os.path.join(dp, n)
            try:
                fd = os.open(p, os.O_RDONLY | os.O_NOFOLLOW)
            except OSError:
                continue
            try:
                st = os.fstat(fd)
                if not stat.S_ISREG(st.st_mode) or st.st_size > REQ_MAX:
                    continue
                with os.fdopen(fd, "rb") as f:
                    fd = None
                    data = f.read(REQ_MAX + 1)
            finally:
                if fd is not None:
                    os.close(fd)
            out[os.path.relpath(p, night)] = {"b64": base64.b64encode(data).decode(), "mode": stat.S_IMODE(st.st_mode),
                                              "uid": st.st_uid, "gid": st.st_gid}
    return out


def chunk(name, off, mx):
    p = os.path.join(agent, name)
    try:
        size = os.path.getsize(p)
        with open(p, "rb") as f:
            f.seek(off)
            b = f.read(min(mx, max(0, size - off)))
        return base64.b64encode(b).decode(), size
    except OSError:
        return "", 0


def handle(q):
    a = {"pushed": [apply(x) for x in q.get("push") or []]}
    if q.get("agent"):
        try:
            a["rc"] = int(open(os.path.join(agent, "rc")).read().strip())   # read first: every request before it is in
        except (OSError, ValueError):
            a["rc"] = None
        try:
            a["relay"] = json.load(open(os.path.join(agent, "relay.json")))
        except (OSError, ValueError):
            a["relay"] = None
    a["req"] = reqs()
    if q.get("agent"):
        mx = int(q.get("max") or (4 << 20))
        for k in ("out", "err"):
            a[k], a[k + "_size"] = chunk(k, int((q.get("off") or {}).get(k) or 0), mx)
    return a


for line in sys.stdin:
    if not line.strip():
        continue
    try:
        ans = handle(json.loads(line))
    except Exception as e:  # noqa: BLE001
        ans = {"error": repr(e)[:300]}
    sys.stdout.write(json.dumps(ans) + "\n")
    sys.stdout.flush()
''' % {"REQ_MAX": REQ_MAX}

RELAY_PY = r'''import json, os, signal, socket, sys, threading
# The outside end of Jane's only route, on the night box (night/sandbox.py GatewayRelay's twin): <night>/gw/gw.sock ->
# 127.0.0.1:<tunnel port> (the fleet's reverse tunnel to the gateway). Bytes only (TLS is end to end).
sock_path, host, port, stats_path, pid_path = sys.argv[1], sys.argv[2], int(sys.argv[3]), sys.argv[4], sys.argv[5]
stats = {"connections": 0, "bytes_up": 0, "bytes_down": 0, "errors": 0}
lock = threading.Lock()


def save():
    with lock:
        s = dict(stats)
    with open(stats_path + ".tmp", "w") as f:
        json.dump(s, f)
    os.replace(stats_path + ".tmp", stats_path)


def pipe(a, b, key):
    try:
        while True:
            d = a.recv(65536)
            if not d:
                break
            with lock:
                stats[key] += len(d)
            b.sendall(d)
    except OSError:
        pass
    finally:
        for s in (a, b):
            try:
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass


def serve(c):
    try:
        u = socket.create_connection((host, port), timeout=20)
        u.settimeout(None)
    except OSError:
        with lock:
            stats["errors"] += 1
        c.close()
        return
    c.settimeout(None)
    t = threading.Thread(target=pipe, args=(c, u, "bytes_up"), daemon=True)
    t.start()
    pipe(u, c, "bytes_down")
    t.join(timeout=5)
    c.close()
    u.close()


def bye(*_):
    save()
    try:
        os.unlink(sock_path)
    except OSError:
        pass
    os._exit(0)


signal.signal(signal.SIGTERM, bye)
os.chmod(os.path.dirname(sock_path), 0o755)
if os.path.lexists(sock_path):
    os.unlink(sock_path)
srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
srv.bind(sock_path)
os.chmod(sock_path, 0o666)
srv.listen(64)
srv.settimeout(5)
with open(pid_path + ".tmp", "w") as f:
    f.write(str(os.getpid()))
os.replace(pid_path + ".tmp", pid_path)
save()
while True:
    try:
        c, _ = srv.accept()
    except socket.timeout:
        save()
        continue
    with lock:
        stats["connections"] += 1
    threading.Thread(target=serve, args=(c,), daemon=True).start()
'''

PUT_PY = r'''import base64, json, os, sys
# Files written as root with the given owner and mode, only under the floor (the gateway key never on an argv or a log)
q = json.load(sys.stdin)
for x in q.get("files") or []:
    p = os.path.normpath(x["path"])
    if not p.startswith("/data/floor/") or ".." in x["path"].split("/"):
        raise SystemExit("refused: " + p)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    tmp = p + ".jhn-tmp-" + str(os.getpid())
    with open(tmp, "wb") as f:
        f.write(base64.b64decode(x["b64"]))
    os.chown(tmp, int(x["uid"]), int(x["gid"]))
    os.chmod(tmp, int(x["mode"]))
    os.replace(tmp, p)
print("PUT_OK")
'''

STAT_PY = r'''import json, os, sys
# {path: [size, mtime_ns, mode, uid, gid]} for the given globs (the code gate's outputs the driver reads)
import glob
out = {}
for g in json.load(sys.stdin):
    for p in sorted(glob.glob(g)):
        try:
            st = os.lstat(p)
        except OSError:
            continue
        if os.path.isfile(p) and not os.path.islink(p):
            out[p] = [st.st_size, st.st_mtime_ns, st.st_mode & 0o7777, st.st_uid, st.st_gid]
print(json.dumps(out))
'''

HELPER_FILES = {"ns.py": NS_PY, "sync.py": SYNC_PY, "relay.py": RELAY_PY, "put.py": PUT_PY, "stat.py": STAT_PY}
HELPER_VERSION = hashlib.sha256(json.dumps(HELPER_FILES, sort_keys=True).encode()).hexdigest()[:10]


def helper(name: str) -> str:
    return f"{HELPERS}/{HELPER_VERSION}/{name}"


def helpers_script() -> str:
    d = f"{HELPERS}/{HELPER_VERSION}"
    out = [f"set -e; sudo -n mkdir -p {d}; sudo -n chmod 755 {SYSROOT} {HELPERS} {d}"]
    for name, src in HELPER_FILES.items():
        b = base64.b64encode(src.encode()).decode()
        out.append(f"echo {b} | base64 -d | sudo -n tee {d}/{name}.tmp.$$ >/dev/null && sudo -n chmod 644 {d}/{name}.tmp.$$ && "
                   f"sudo -n mv -f {d}/{name}.tmp.$$ {d}/{name}")
    out.append("echo HELPERS_OK")
    return "\n".join(out) + "\n"


def prep_script(uid: int, gid: int, me: tuple[int, int]) -> str:
    """The box's one-time setup (idempotent, flock'd): apt quiet (nothing changes the box under a night), /data on the
    instance disk when there is one, the floor (owned by the driver's ids), user jane with the devbox's ids, linger for
    the user manager the night slices live in, the mount points of the /etc files the sandbox binds."""
    pts = " ".join(f"/etc/{d}" for d in SB.ETC_DIRS)
    fls = " ".join(f"/etc/{f}" for f in SB.ETC_FILES)
    return f"""set -e
exec 9>/tmp/jhn-prep.lock
timeout 1800 flock 9
timeout 900 cloud-init status --wait >/dev/null 2>&1 || true
sudo -n systemctl disable --now apt-daily.timer apt-daily-upgrade.timer unattended-upgrades.service >/dev/null 2>&1 || true
for i in $(seq 1 120); do if pgrep -x dpkg >/dev/null || pgrep -x apt-get >/dev/null; then sleep 5; else break; fi; done
command -v rsync >/dev/null && command -v bwrap >/dev/null || \
  sudo -n env DEBIAN_FRONTEND=noninteractive timeout 900 apt-get -y -o DPkg::Lock::Timeout=300 install --no-install-recommends rsync bubblewrap >/dev/null
if ! mountpoint -q /data; then
  D=$(lsblk -dn -o NAME,MODEL | awk '/Instance Storage/{{print $1; exit}}')
  if [ -n "$D" ] && ! sudo -n blkid /dev/$D >/dev/null 2>&1; then
    sudo -n mkfs.ext4 -q -F /dev/$D && sudo -n mkdir -p /data && sudo -n mount -o noatime /dev/$D /data
  fi
fi
sudo -n mkdir -p /data/floor/rt {MARKS} {SYSROOT}/usr {SYSROOT}/etc
sudo -n chown {me[0]}:{me[1]} /data/floor /data/floor/rt
sudo -n chmod 775 /data/floor
sudo -n chmod 755 /data/floor/rt {SYSROOT}
getent group jane >/dev/null || sudo -n groupadd -g {gid} jane
id -u jane >/dev/null 2>&1 || sudo -n useradd -m -u {uid} -g {gid} -s /bin/bash jane
[ "$(id -u jane)" = "{uid}" ] && [ "$(id -g jane)" = "{gid}" ] || {{ echo "jane has other ids on this box"; exit 3; }}
sudo -n loginctl enable-linger "$(id -un)"
for d in {pts}; do [ -e "$d" ] || sudo -n mkdir -p "$d"; done
for f in {fls}; do [ -e "$f" ] || [ -L "$f" ] || sudo -n touch "$f"; done
mkdir -p ~/.jane-hegemon/jobs
echo kernel=$(uname -r)
echo user=$(id -un)
echo PREP_OK
"""


def system_stamp() -> str:
    """What the box's copy of /usr was synced from: the devbox's package set, the loader cache and /usr/local's top
    entries (a change re-syncs before the next night)."""
    h = hashlib.sha256()
    for p in ("/var/lib/dpkg/status", "/etc/ld.so.cache"):
        try:
            h.update(Path(p).read_bytes())
        except OSError:
            pass
    for d in ("/usr/local/bin", "/usr/local/lib", "/usr/local/sbin"):
        try:
            for n in sorted(os.listdir(d)):
                st = os.lstat(os.path.join(d, n))
                h.update(f"{d}/{n}:{st.st_size}:{int(st.st_mtime)}".encode())
        except OSError:
            pass
    for f in SB.ETC_FILES:
        p = Path("/etc", f)
        if p.is_symlink():
            h.update(f"{f}->{os.readlink(p)}".encode())
    return h.hexdigest()[:12]


def _kv(out: str, k: str) -> str | None:
    m = re.search(rf"^{k}=(.*)$", out, re.M)
    return m.group(1).strip() if m else None


# ---------------------------------------------------------------------------------------------------- the box
class Host:
    """One night box: ssh (the fleet's options and pinned host key, plus a ControlMaster), prepare, push, pull."""

    def __init__(self, box, runner=None):
        self.box = box
        self.id = box.id
        self.cdir = Path(tempfile.gettempdir()) / f"jhn-{os.getuid()}"
        self.cpath = self.cdir / f"{box.id}.sock"
        self.runner = runner            # tests: fn(argv, input_bytes | None, timeout) -> (rc, out_bytes, err_bytes)
        self.lock = threading.RLock()
        self.ready: dict = {}           # what prepare verified in this process
        self.stats = {"ssh_calls": 0, "ssh_failures": 0, "rsync_calls": 0}

    # ---- ssh
    def argv(self, remote: str, timeout: int, control: bool = True) -> list[str]:
        a = self.box.argv(remote, timeout)
        if not control or self.runner is not None:
            return a
        i = a.index("ssh") + 1
        return a[:i] + ["-o", f"ControlPath={self.cpath}", "-o", "ControlMaster=no"] + a[i:]

    def master(self) -> None:
        """A ControlMaster for this box (stdio closed: a persisting master holds no pipe of ours; 15 min idle)."""
        if self.runner is not None:
            return
        self.cdir.mkdir(mode=0o700, exist_ok=True)
        if self.cpath.exists():
            return
        a = self.box.argv("true", 30)
        i = a.index("ssh") + 1
        a = a[:i] + ["-o", f"ControlPath={self.cpath}", "-o", "ControlMaster=yes", "-o", "ControlPersist=900",
                     "-f", "-N"] + a[i:-1]
        try:
            subprocess.run(a, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60)
        except subprocess.TimeoutExpired:
            pass

    def ssh(self, remote: str, timeout: int = 60, data: bytes | str | None = None) -> tuple[int, bytes, bytes]:
        if isinstance(data, str):
            data = data.encode()
        argv = self.argv(remote, timeout)
        self.stats["ssh_calls"] += 1
        if self.runner is not None:
            rc, out, err = self.runner(argv, data, timeout)
        else:
            try:
                p = subprocess.run(argv, input=data, capture_output=True, timeout=timeout + 30,
                                   stdin=None if data is not None else subprocess.DEVNULL,
                                   env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
                rc, out, err = p.returncode, p.stdout, p.stderr
            except subprocess.TimeoutExpired:
                rc, out, err = 124, b"", b"local timeout"
        if rc == 255:
            self.stats["ssh_failures"] += 1
        return rc, out, err

    def bash(self, script: str, timeout: int = 60, check: bool = True, what: str = "") -> str:
        """A bash script on the box (on stdin). -> stdout; RemoteError on a non-zero rc when check."""
        rc, out, err = self.ssh("bash -s", timeout, data=script)
        if check and rc != 0:
            raise RemoteError(f"{what or 'box step'} on {self.box.name or self.id}: rc {rc}: "
                              f"{(err or out).decode(errors='replace')[-400:]}")
        return out.decode(errors="replace")

    def put_files(self, files: list[dict], timeout: int = 60) -> None:
        """[{path, data(bytes), mode, uid, gid}] -> the box as root (stdin, never an argv), only under /data/floor."""
        q = {"files": [{"path": str(f["path"]), "b64": base64.b64encode(f["data"]).decode(), "mode": int(f["mode"]),
                        "uid": int(f["uid"]), "gid": int(f["gid"])} for f in files]}
        rc, out, err = self.ssh(f"sudo -n python3 {helper('put.py')}", timeout, data=json.dumps(q))
        if rc != 0 or b"PUT_OK" not in out:
            raise RemoteError(f"put on {self.id}: rc {rc}: {err.decode(errors='replace')[-300:]}")

    # ---- rsync (root on the box; owners and groups by number)
    def rsync_argv(self, srcs: list[str], dst: str, *, timeout: int, delete: bool = True, local_sudo: bool = False,
                   extra: list[str] | None = None) -> list[str]:
        ssh_cmd = self.box.ssh_cmd()
        if not local_sudo and self.runner is None:   # root here must not use our master (ssh refuses another uid)
            ssh_cmd += f" -o ControlPath={self.cpath} -o ControlMaster=no"
        return ["timeout", str(timeout), *(["sudo", "-n"] if local_sudo else []), "rsync", "-aH", "--numeric-ids",
                "--partial", "--timeout=120", "--rsync-path=sudo -n rsync", *(["--delete"] if delete else []),
                *(extra or []), "-e", ssh_cmd, *srcs, f"{self.box.target()}:{dst}"]

    def rsync(self, argv: list[str], timeout: int, what: str) -> None:
        self.stats["rsync_calls"] += 1
        if self.runner is not None:
            rc, _, err = self.runner(argv, None, timeout)
        else:
            try:
                p = subprocess.run(argv, capture_output=True, timeout=timeout + 60, stdin=subprocess.DEVNULL,
                                   env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
                rc, err = p.returncode, p.stderr
            except subprocess.TimeoutExpired:
                rc, err = 124, b"local timeout"
        if rc not in (0, 24):
            raise RemoteError(f"rsync {what} -> {self.id}: rc {rc}: {err.decode(errors='replace')[-400:]}")

    def push_paths(self, paths: list[Path], base: Path, *, timeout: int = 1800, local_sudo: bool = True,
                   delete: bool = True) -> None:
        """Local base/<rel> trees -> the same absolute paths on the box (rsync --relative), owners kept by number."""
        base = Path(base)
        srcs = []
        for p in paths:
            rel = Path(p).relative_to(base)
            srcs.append(f"{base}/./{rel}" + ("/" if Path(p).is_dir() and not Path(p).is_symlink() else ""))
        if not srcs:
            return
        self.rsync(self.rsync_argv(srcs, f"{base}/", timeout=timeout, delete=delete, local_sudo=local_sudo,
                                   extra=["--relative"]), timeout, f"{', '.join(str(p) for p in paths)[:200]}")

    def pull_tar(self, base: Path, rel: str, dst: Path, timeout: int = 900) -> None:
        """box base/rel -> local dst as night/sandbox.py sudo_copy_out leaves it (`cp -a --no-preserve=ownership`, then
        ours, u+rwX): a tar of base/rel read as root on the box, unpacked here (modes and mtimes kept, owners ours)."""
        dst = Path(dst)
        dst.parent.mkdir(parents=True, exist_ok=True)
        tmp = Path(tempfile.mkdtemp(prefix=".jhn-pull-", dir=str(dst.parent)))
        try:
            remote = f"sudo -n tar -C {_q(base)} -cf - -- {_q(rel)}"
            if self.runner is not None:
                rc, out, err = self.runner(self.argv(remote, timeout), None, timeout)
                if rc == 0:
                    subprocess.run(["tar", "-xpf", "-", "-C", str(tmp)], input=out, check=True, timeout=timeout,
                                   capture_output=True)
            else:
                rc, err = self._pipe_tar(remote, tmp, timeout)
            if rc != 0:
                if rc == 255:
                    self.stats["ssh_failures"] += 1
                raise OSError(f"copy from the night box failed (rc {rc}): {rel}: {err.decode(errors='replace')[-300:]}")
            got = tmp / rel
            if dst.is_symlink() or dst.is_file():
                dst.unlink()
            elif dst.exists():
                shutil.rmtree(dst)
            os.rename(got, dst)
            subprocess.run(["chmod", "-R", "u+rwX", str(dst)], timeout=300, check=False, capture_output=True,
                           stdin=subprocess.DEVNULL)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def _pipe_tar(self, remote: str, into: Path, timeout: int) -> tuple[int, bytes]:
        ssh = subprocess.Popen(self.argv(remote, timeout), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE)
        tar = subprocess.Popen(["timeout", str(timeout), "tar", "-xpf", "-", "-C", str(into)], stdin=ssh.stdout,
                               stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        ssh.stdout.close()
        try:
            terr = tar.communicate(timeout=timeout + 60)[1] or b""
            err = ssh.communicate(timeout=60)[1] or b""
        except subprocess.TimeoutExpired:
            for p in (tar, ssh):
                if p.poll() is None:
                    safe_kill(p.pid, 9)
            return 124, b"timed out"
        return (ssh.returncode or tar.returncode), err + terr

    # ---- prepare (once per box and process; the box side is idempotent and flock'd)
    def prepare(self, rt: Path, log=log) -> None:
        with self.lock:
            if self.ready.get("rt") == str(rt) and self.ready.get("stamp") == system_stamp():
                return
            t0 = time.time()
            self.master()
            uid, gid = SB.ensure_jane()
            if "user" not in self.ready:
                # prepare first: on a box with an instance disk (m8gd) it mounts /data, which would hide helpers written
                # before it (Nov 21, the first m8gd night box: ns.py "No such file" after the mount)
                out = self.bash(prep_script(uid, gid, (os.getuid(), os.getgid())), 1800, what="prepare")
                if "PREP_OK" not in out:
                    raise RemoteError(f"prepare {self.id}: {out[-300:]}")
                self.bash(helpers_script(), 120, what="helpers")
                self.ready.update(user=_kv(out, "user"), kernel=_kv(out, "kernel"))
            self.sync_system(log=log)
            self.ensure_tree(Path(rt), log=log)
            try:
                ensure_night_tunnel(self.box)   # the night boxes' bound (jh-tunnel-night, review F5)
            except RuntimeError as e:   # jh-tunnel-night: no tunnel = no route to the model (was: the round ended)
                _ROUTE_BAD[str(self.id)] = time.time()   # review F1: skipped by pick_host, as after a failed night_route
                raise NoModelRoute(f"gateway tunnel to {self.box.name or self.id}: {e}") from e
            self.ready.update(rt=str(rt), prepare_s=round(time.time() - t0, 1))
            log(f"night box {self.box.name or self.id} ready ({time.time() - t0:.0f} s)")

    def sync_system(self, log=log) -> None:
        """The devbox's /usr and the /etc files the sandbox binds -> SYSROOT on the box (root both ends, numeric ids).
        The box's own /usr and /etc stay as they are; only a night's mount namespace sees these (NS_PY)."""
        stamp = system_stamp()
        if self.ready.get("stamp") == stamp:
            return
        with tree_lock(self.id, "system"):   # one /usr + /etc sync per box across round processes (as tree syncs)
            self._sync_system(stamp, log)

    def _sync_system(self, stamp: str, log=log) -> None:
        have = self.bash(f"cat {MARKS}/system 2>/dev/null || true", 30).strip()
        if have != stamp:
            t0 = time.time()
            self.rsync(self.rsync_argv(["/usr/"], f"{SYSROOT}/usr/", timeout=3600, local_sudo=True,
                                       extra=["-AX", *USR_SYNC_EXTRA]), 3600, "/usr")
            srcs = [f"/etc/{d}" for d in SB.ETC_DIRS if os.path.isdir(f"/etc/{d}")]
            srcs += [f"/etc/{f}" for f in SB.ETC_FILES if os.path.lexists(f"/etc/{f}")]
            self.rsync(self.rsync_argv(srcs, f"{SYSROOT}/etc/", timeout=900, local_sudo=True, extra=["-AX"]), 900,
                       "/etc files")
            links = {f: os.readlink(f"/etc/{f}") for f in SB.ETC_FILES if os.path.islink(f"/etc/{f}")}
            fix = "".join(f"[ \"$(readlink /etc/{f})\" = {_q(t)} ] || sudo -n ln -sfn {_q(t)} /etc/{f}\n"
                          for f, t in links.items())   # a symlinked file (localtime): the box's link = the devbox's
            self.bash(f"set -e\n{fix}echo {stamp} | sudo -n tee {MARKS}/system.tmp.$$ >/dev/null\n"
                      f"sudo -n mv -f {MARKS}/system.tmp.$$ {MARKS}/system\n", 60, what="system mark")
            log(f"night box {self.id}: the devbox's /usr + /etc files in {SYSROOT} ({time.time() - t0:.0f} s)")
        self.ready["stamp"] = stamp

    def ensure_tree(self, path: Path, log=log) -> None:
        """A staged runtime dir (content-addressed under /data/floor/rt) at the same path on the box, once."""
        path = Path(path)
        if path.parent != SB.FLOOR / "rt" or not path.is_dir():
            raise RemoteError(f"not a staged runtime: {path}")
        with self.lock, tree_lock(self.id, path.name):   # across round processes too (Nov 21: two candidates' rounds
            if path.name in self.ready.get("trees", ()):  # rsynced one tree at once: rc 23 "File exists" on hard links,
                return                                    # and all four gen-2 nights fell back to the devbox)
            mark = f"{MARKS}/rt-{path.name}"
            if self.bash(f"test -f {mark} && echo HAVE || true", 30).strip() != "HAVE":
                t0 = time.time()
                self.push_paths([path], path.parent, timeout=3600, local_sudo=True)
                self.bash(f"sudo -n touch {mark}", 30)
                log(f"night box {self.id}: runtime {path.name} synced ({time.time() - t0:.0f} s)")
            self.ready.setdefault("trees", []).append(path.name)


@contextlib.contextmanager
def tree_lock(box_id: str, name: str, timeout_s: float = 3900.0):
    """One sync of a runtime tree to one night box at a time, across every round process of every lineage (a local
    flock on /data/floor/rt/.remote-<box>-<tree>.lock; the box-side mark is checked inside it). Waits at most
    timeout_s (a sync's own cap is 3600 s), then raises RemoteError (the night falls back to the devbox)."""
    path = SB.FLOOR / "rt" / f".remote-{box_id}-{name}.lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a") as f:
        end = time.time() + timeout_s
        while True:
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.time() > end:
                    raise RemoteError(f"runtime {name} on {box_id}: another sync held the lock for {timeout_s:.0f} s")
                time.sleep(1.0)
        try:
            yield
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)


# ---------------------------------------------------------------------------------------------------- box choice
_HOSTS: dict[str, Host] = {}
_HOSTS_LOCK = threading.Lock()


def campaigns() -> set[str]:
    return {c for c in (os.environ.get(CAMPAIGN_ENV) or DEFAULT_CAMPAIGN).split(",") if c}


def host_for(box_id: str) -> Host:
    from stage import box as B
    box = B.own_box(box_id)
    with _HOSTS_LOCK:
        h = _HOSTS.get(box_id)
        if h is None or h.box.ip != box.ip:
            h = _HOSTS[box_id] = Host(box)
        return h


# ---------------------------------------------------------------------------------------------------- placements
# jh-l11-nights (Hegemon 08:04Z Nov 25): a generation's nights start in the same second (stage/round.py runs them in one
# thread pool) and pick their box minutes before their agents run, so "the fewest live agents" saw 0 on every box and
# sent every night to the first one. With two or more night boxes, a pick also counts the nights this devbox has placed
# on each box and not yet cleaned up: one flock'd JSON file shared by every round process (candidate, null, champion
# re-score). Driver-side only: it lives at the floor's root, which no sandbox binds (night/sandbox.py binds the night's
# own dirs and the runtime trees), the Veil never reads, and no box sync copies (only rt/<key> trees and n-<id> paths).
# Fails open: unreadable, unparseable or not locked within PICK_LOCK_S -> the pick is today's (live agents only).
PICKS_NAME = ".night-picks.json"
PICK_LOCK_S = 10.0
PICK_CAP_MIN_MAX = 240   # night/run.py: a night's cap is at most 240 min; an entry without its own cap keeps this
PICK_SLACK_S = 30 * 60   # an entry is dropped this long after its night's cap, whatever its round process does


def _picks_path() -> Path:
    return SB.FLOOR / PICKS_NAME


def _pid_alive(pid) -> bool:
    try:
        p = int(pid)
        if p <= 1:
            return False
        os.kill(p, 0)
        return True
    except PermissionError:
        return True
    except (OSError, ValueError, TypeError):
        return False


@contextlib.contextmanager
def _placements(write: bool):
    """-> {night dir: {box, pid, ts, until}} without the entries whose round process is gone or whose `until` has
    passed, under the file's lock; written back (atomically) when `write`. Raises OSError / ValueError / TimeoutError for
    the caller to fail open."""
    path = _picks_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(str(path) + ".lock", "a") as lk:
        t_end = time.time() + PICK_LOCK_S
        while True:
            try:
                fcntl.flock(lk, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.time() >= t_end:
                    raise TimeoutError(f"{path}.lock not taken in {PICK_LOCK_S:g} s") from None
                time.sleep(0.05)
        try:
            raw = path.read_text()
        except FileNotFoundError:
            raw = "{}"
        d = json.loads(raw)
        if not isinstance(d, dict):
            raise ValueError(f"{path}: not an object")
        now = time.time()
        d = {k: v for k, v in d.items() if isinstance(v, dict) and _pid_alive(v.get("pid"))
             and float(v.get("until") or 0) > now}
        yield d
        if write:
            tmp = path.with_name(f"{path.name}.tmp.{os.getpid()}.{threading.get_ident()}")
            tmp.write_text(json.dumps(d, indent=1, sort_keys=True) + "\n")
            tmp.replace(path)


def release_pick(night: str | None) -> None:
    """The night's placement ends (its cleanup, or a failed prepare). Idempotent; never raises (an entry it cannot
    remove ends with its round process or its `until`)."""
    if not night or not _picks_path().exists():
        return
    try:
        with _placements(write=True) as d:
            d.pop(str(night), None)
    except (OSError, ValueError, TimeoutError) as e:
        log(f"night placement of {Path(str(night)).name} not released ({e}); it ends with its round process or its cap")


PICK_WAIT_POLL_S = 30.0   # review F4: a night waiting for room on a box with a model route asks again this often


def per_box_limit() -> int | None:
    """D122's per-box night limit: the exam's night_slots.per_box (stage/round.py night_box_cap reads the same key of
    the same exam: JH_EXAM, else pack/exam.json). None without the key or when the exam cannot be read."""
    try:
        exam = json.loads(Path(os.environ.get("JH_EXAM") or Path(__file__).resolve().parents[1] / "pack" / "exam.json")
                          .read_text())
        slots = exam.get("night_slots")
        per = slots.get("per_box") if isinstance(slots, dict) else None
        return int(per) if per and int(per) > 0 else None
    except (OSError, ValueError, TypeError, AttributeError):
        return None


def pick_host(night: str | None = None, cap_min: float | None = None, info: dict | None = None) -> Host:
    """JH_NIGHT_BOX, else the running arm64 box of the night campaign(s) with the fewest nights on it right now: its
    live agents, and, with two or more boxes, at least the nights this devbox placed there and has not cleaned up yet
    (`_placements`); ties go to the lowest box id. `night` (the night dir) records the placement (released by
    RemoteIsolation.cleanup); `info` gets what the pick saw. One box answering: that box, no file read or written.
    jh-tunnel-night: a box whose model route failed lately (route_bad) is skipped while another box is up, and then the
    per-box limit (exam night_slots.per_box) still holds (review F4): with every other box at the limit the night waits
    here (PICK_WAIT_POLL_S) until one has room or the failed box's mark ends (ROUTE_BAD_S); never the devbox."""
    from fleet import config as fconfig
    from fleet import state as fstate
    want = os.environ.get(BOX_ENV)
    if want:
        return host_for(want)
    t_wait, said = None, ""
    while True:
        cands = sorted(iid for iid, rec in ((fstate.load().get("boxes") or {}).items())
                       if rec.get("campaign") in campaigns() and rec.get("active", True)
                       and rec.get("state") == "running" and rec.get("ip")
                       and fconfig.cpu_arch(rec.get("type")) == "arm64")
        bad = [i for i in cands if route_bad(i)]
        skip = bool(bad) and len(bad) < len(cands)
        if skip:   # jh-tunnel-night: a box whose model check failed lately waits while another is up
            cands = [i for i in cands if i not in bad]
            note = (f"night box(es) {', '.join(bad)} skipped: no model route in the last {ROUTE_BAD_S / 60:.0f} min")
            if note != said:
                log(note)
                said = note
        live: dict[str, tuple[Host, int]] = {}
        for iid in cands:
            try:
                h = host_for(iid)
                out = h.bash(LIVE_NIGHTS_SH, 30)
                live[iid] = (h, int(_kv(out, "nights") or 0))
            except (RemoteError, SystemExit, ValueError) as e:
                log(f"night box {iid} skipped: {e}")
                continue
        if not live:
            raise RemoteError(f"no running night box (arm64) in campaign(s) {','.join(sorted(campaigns()))}: bring one "
                              "up with `python -m fleet up --class cpu --type m8gd.4xlarge --type m8g.4xlarge "
                              "--campaign jh-night`")
        if len(live) == 1 and not skip:   # one box: exactly as before (no placements file)
            return next(iter(live.values()))[0]
        per = per_box_limit() if skip else None   # review F4: only while a box is skipped (else: as before)
        counts = {i: n for i, (_, n) in live.items()}
        placed: dict[str, int] = {}
        try:
            with _placements(write=bool(night)) as d:
                for v in d.values():
                    placed[str(v.get("box"))] = placed.get(str(v.get("box")), 0) + 1
                iid = min(sorted(live), key=lambda i: (max(counts[i], placed.get(i, 0)), i))
                full = per is not None and max(counts[iid], placed.get(iid, 0)) >= per
                if night and not full:
                    now = time.time()
                    cap = float(cap_min) if cap_min else float(PICK_CAP_MIN_MAX)
                    d[str(night)] = {"box": iid, "pid": os.getpid(), "ts": round(now, 1),
                                     "until": round(now + 60 * cap + PICK_SLACK_S, 1)}
            how = "placements"
        except (OSError, ValueError, TimeoutError) as e:
            iid = min(sorted(live), key=lambda i: (counts[i], i))
            full = per is not None and counts[iid] >= per
            how = "live agents only"
            log(f"night placements not used ({type(e).__name__}: {e}); picking by live agents only")
        if full:
            if t_wait is None:
                t_wait = time.time()
                log(f"night {Path(str(night)).name if night else '-'}: every night box with a model route holds {per} "
                    f"night(s), the per-box limit; waiting for room ({', '.join(bad)} without a route)")
            time.sleep(PICK_WAIT_POLL_S)
            continue
        seen = {i: {"live": counts[i], "placed": placed.get(i, 0)} for i in sorted(live)}
        if info is not None:
            info.update(box=iid, by=how, seen=seen)
            if skip:
                info["skipped"] = list(bad)
            if t_wait is not None:
                info["waited_s"] = round(time.time() - t_wait, 1)
        log(f"night {Path(str(night)).name if night else '-'}: box {iid} by {how}; "
            + ", ".join(f"{i} live {s['live']} placed {s['placed']}" for i, s in seen.items())
            + (f"; waited {time.time() - t_wait:.0f} s for room" if t_wait is not None else ""))
        return live[iid][0]


# ---------------------------------------------------------------------------------------------------- the model route
# jh-tunnel-night (Hegemon, Nov 26 00:59:47Z): the gateway tunnels of two night boxes ended at their 12-hour bound
# (stage/lanes.py ensure_tunnel: `timeout 43200 ssh -N -R ...`). A box's tunnel was made only in Host.prepare (once per
# round process), so nothing re-made it: two nights started with no route to the model (zero output twice each, the
# round ended), while night_preflight said "ok" from the devbox. Now, right before Jane starts (RemoteIsolation.agent,
# and before a resumed part, agent_again):
#   1. the tunnel: ensure_tunnel with the night boxes' own bound, NIGHT_TUNNEL_BOUND_S (72 h: a whole generation runs
#      20-28 h with nights live nearly all the time; lanes keep 12 h); at once when alive, a dead one is made again. A
#      tunnel that reaches its bound (the record's `bound`; an old record: 12 h) before now + the night's cap + 30 min
#      is re-made (kill + make) when no other night is live on the box (live = an agent running there, pick_host's count,
#      or a night that passed its check and has not started its agent yet: mark_starting); with one live it is kept and
#      logged. Every night logs the tunnel's age and what is left of its bound (night.json remote.route too);
#   2. one real call FROM THE BOX through https://<gateway>:18443 with the night's key, endpoint and model (the request
#      night_preflight sends via veil/canary.py messages_call). The key travels on ssh's stdin into `curl --config -`
#      only: never on an argv, in a file or in a log. Pass = HTTP 200 with text and billed tokens. A failure: one
#      re-make (no other night live; none when another night re-made it meanwhile) and one more call; still failing ->
#      NoModelRoute (the night does not start there).
# The per-box lock (tree_lock "tunnel", across round processes and keeper2) is held only while the tunnel is made or
# re-made, never across a model call (review F2): nights on one box check at once. Not taken in ROUTE_LOCK_S ->
# NoModelRoute (the night waits and tries again), never a plain RemoteError (that would send it to the devbox).
TUNNEL_BOUND_S = 43200          # stage/lanes.py ensure_tunnel's `timeout 43200`: lanes' bound; a record without `bound`
NIGHT_TUNNEL_BOUND_S = int(os.environ.get("JH_NIGHT_TUNNEL_BOUND_S") or 72 * 3600)   # night boxes' tunnels (review F5)
TUNNEL_LIFE_SLACK_S = 30 * 60   # a night starts on a tunnel that outlives its cap by at least this much
ROUTE_LOCK_S = 900.0
ROUTE_CHECK_S = 150             # the box-side call's own bound (curl --max-time); ssh adds its own
ROUTE_RETRY_PAUSE_S = 10.0      # another night live: no re-make, this pause, then the second call
ROUTE_BAD_S = 15 * 60           # pick_host skips a box whose check failed this recently while another box is up
STARTING_S = 15 * 60            # review N1: a night past its check counts as live (at most this long) until its agent
CHECK_SYSTEM = "You are a lab assistant answering a connectivity check."   # stage/round.py night_preflight's request
CHECK_TEXT = "Reply with the single word: ready"
CHECK_MAX_TOKENS = 2000
LIVE_NIGHTS_SH = ("n=0; for f in /data/floor/n-*/.agent/pid; do [ -f \"$f\" ] || continue; P=$(cat \"$f\"); "
                  f"{_guard_pid('P')} && kill -0 \"$P\" 2>/dev/null && n=$((n+1)); done; echo nights=$n")
_ROUTE_BAD: dict[str, float] = {}


def route_bad(box_id: str) -> bool:
    return time.time() - _ROUTE_BAD.get(str(box_id), 0.0) < ROUTE_BAD_S


def live_nights(host: "Host") -> int:
    """Nights whose agent runs on the box right now (pick_host's count, the same box-side line)."""
    return int(_kv(host.bash(LIVE_NIGHTS_SH, 30, what="live nights"), "nights") or 0)


def placed_nights(box_id: str, night: str | None) -> int | None:
    """Other nights this devbox placed on the box and has not cleaned up (pick_host's placements; read only). None when
    the file cannot be read (fails open: the count is only logged)."""
    if not _picks_path().exists():
        return 0
    try:
        with _placements(write=False) as d:
            return sum(1 for k, v in d.items() if str(v.get("box")) == str(box_id) and k != str(night))
    except (OSError, ValueError, TimeoutError):
        return None


def _starting_dir(box_id: str) -> Path:
    return SB.FLOOR / "rt" / f".remote-{box_id}-starting"   # driver-side, next to the route lock; never synced


def mark_starting(box_id: str, night: str | None) -> None:
    """Review N1: this night passed its route check on the box; until its agent's pid is up there (drop_starting) it
    counts as live for every re-make (night_route, keeper2). Written under the route lock."""
    if not night:
        return
    d = _starting_dir(box_id)
    d.mkdir(parents=True, exist_ok=True)
    now = time.time()
    p = d / Path(str(night)).name
    tmp = d / f".{p.name}.tmp.{os.getpid()}.{threading.get_ident()}"
    tmp.write_text(json.dumps({"pid": os.getpid(), "ts": round(now, 1), "until": round(now + STARTING_S, 1)}) + "\n")
    tmp.replace(p)


def drop_starting(box_id: str | None, night: str | None) -> None:
    """The night's agent is up (pick_host's live line counts it now) or the night ended. Never raises."""
    if not box_id or not night:
        return
    try:
        (_starting_dir(box_id) / Path(str(night)).name).unlink(missing_ok=True)
    except OSError:
        pass


def starting_nights(box_id: str, night: str | None = None) -> int:
    """Other nights that passed their route check on the box and have no agent there yet (their round process alive,
    within STARTING_S). An unreadable marker younger than STARTING_S counts: a re-make waits rather than cut a start."""
    d = _starting_dir(box_id)
    if not d.is_dir():
        return 0
    me = Path(str(night)).name if night else None
    now, n = time.time(), 0
    for p in d.iterdir():
        if p.name.startswith(".") or p.name == me:
            continue
        try:
            v = json.loads(p.read_text())
            n += bool(_pid_alive(v.get("pid")) and float(v.get("until") or 0) > now)
        except (OSError, ValueError, TypeError, AttributeError):
            try:
                n += bool(now - p.stat().st_mtime < STARTING_S)
            except OSError:
                pass
    return n


def tunnel_record(box_id: str) -> dict:
    from stage import lanes as LN
    return LN.read_json(LN.tunnel_dir() / f"{box_id}.json", {})


def tunnel_bound_s(t: dict) -> int:
    """The recorded tunnel's bound: its `bound` (a night box's tunnel, ensure_night_tunnel), else 12 h (lanes' tunnels
    and every record written before the field existed)."""
    try:
        b = int(t.get("bound") or 0)
    except (TypeError, ValueError):
        b = 0
    return b if b > 0 else TUNNEL_BOUND_S


def tunnel_left_s(t: dict, now: float | None = None) -> float:
    """Seconds until the recorded tunnel reaches its bound (no record: 0)."""
    return float(t.get("ts") or 0) + tunnel_bound_s(t) - (time.time() if now is None else now)


def ensure_night_tunnel(box) -> None:
    """stage/lanes.py ensure_tunnel with the night boxes' bound (NIGHT_TUNNEL_BOUND_S, kept in the record). A round
    process that loaded an older stage.lanes (no `bound_s`) before the install: its 12-hour call, exactly as before."""
    from stage import lanes as LN
    if "bound_s" in inspect.signature(LN.ensure_tunnel).parameters:
        LN.ensure_tunnel(box, bound_s=NIGHT_TUNNEL_BOUND_S)
    else:
        LN.ensure_tunnel(box)


def _tunnel_gone(t: dict) -> bool:
    from stage import lanes as LN
    pid = t.get("pid")
    if not LN._tunnel_alive(t):
        return True
    try:   # our own child (a tunnel this process made): reap it, a zombie is gone
        if os.waitpid(int(pid), os.WNOHANG)[0] == int(pid):
            return True
    except (ChildProcessError, OSError, ValueError, TypeError):
        pass
    try:
        st = Path(f"/proc/{int(pid)}/stat").read_text()
        return st[st.rindex(")") + 2:].split()[0] == "Z"
    except (OSError, ValueError, IndexError):
        return True


def remake_tunnel(box) -> None:
    """Kill the box's recorded tunnel (its own pid / process group only, stage/safekill.py) under ensure_tunnel's lock,
    drop the record, then ensure_night_tunnel makes a new one (same lock, same record format, the night boxes' bound).
    RuntimeError as ensure_tunnel raises it."""
    from stage import lanes as LN
    d = LN.tunnel_dir()
    d.mkdir(parents=True, exist_ok=True)
    pf = d / f"{box.id}.json"
    with open(str(pf) + ".lock", "a") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        t = LN.read_json(pf, {})
        if t.get("pid") and LN._tunnel_alive(t):
            LN._kill_tunnel(t)
            end = time.time() + 15
            while time.time() < end and not _tunnel_gone(t):
                time.sleep(0.2)
        pf.unlink(missing_ok=True)
    try:
        ensure_night_tunnel(box)
    except RuntimeError as e:   # the old forward can hold the box's port a moment after its ssh ended (new ssh exits)
        if LN._tunnel_alive(LN.read_json(pf, {})):
            raise   # up but the gateway does not answer through it: a second try changes nothing
        log(f"night box {box.name or box.id}: new tunnel failed once ({e}); again in 5 s")
        time.sleep(5)
        ensure_night_tunnel(box)


def _cfg_str(s: str) -> str:
    """A double-quoted curl --config value: `\\` and `"` escaped (curl's own unescaping gives `s` back; review N4)."""
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def check_config(key: str, url: str) -> bytes:
    """curl's --config text for the box-side model call (read from stdin): night_preflight's request word for word
    (veil/canary.py messages_call: the same headers, model, thinking and effort). Holds the key: stdin only."""
    from veil import canary as C
    if not key or any(ord(c) < 32 or ord(c) == 127 for c in key):
        raise ValueError("gateway key not usable for the box check")   # never the key itself
    body = json.dumps({"model": C.MODEL, "max_tokens": CHECK_MAX_TOKENS, "system": CHECK_SYSTEM,
                       "thinking": {"type": "adaptive"}, "output_config": {"effort": "high"},
                       "messages": [{"role": "user", "content": [{"type": "text", "text": CHECK_TEXT}]}]})
    return (f'url = {_cfg_str(url)}\nrequest = "POST"\n'
            f'header = {_cfg_str("Authorization: Bearer " + key)}\nheader = {_cfg_str("x-api-key: " + key)}\n'
            'header = "anthropic-version: 2023-06-01"\nheader = "Content-Type: application/json"\n'
            f'data-binary = {_cfg_str(body)}\nwrite-out = "\\nJH_HTTP=%{{http_code}}\\n"\nsilent\nshow-error\n'
            f"max-time = {ROUTE_CHECK_S}\n").encode()


def box_model_check(host: "Host", key: str) -> tuple[bool, str]:
    """One real model call from the box through its tunnel (one ssh call; the key on stdin only). -> (ok, why); `why`
    never holds the key or the reply's text. Any reply that is not a usable one is a failed check, never an exception
    (review N3: a null token count, a JSON reply that is not an object)."""
    from night import sandbox as _SB
    from veil import canary as C
    url = f"https://{_SB.GATEWAY_HOST}:{TUNNEL_PORT}/v1/messages"
    try:
        cfg = check_config(key, url)
    except ValueError as e:
        return False, str(e)
    t0 = time.time()
    rc, out, err = host.ssh("curl --config -", ROUTE_CHECK_S + 30, data=cfg)
    dt = time.time() - t0
    text = out.decode(errors="replace")
    body, _, code = text.rpartition("\nJH_HTTP=")
    code = code.strip()
    if rc != 0 or code != "200":
        e1 = err.decode(errors="replace").strip().splitlines()
        return False, f"http {code or '-'} (rc {rc}{', ' + e1[-1][:160] if e1 else ''}; {dt:.1f} s)"
    try:
        r = json.loads(body)
    except ValueError:
        return False, f"http 200 but no JSON reply ({dt:.1f} s)"
    if not isinstance(r, dict):
        return False, f"http 200 but the reply is not a JSON object ({type(r).__name__}; {dt:.1f} s)"
    u = r.get("usage") if isinstance(r.get("usage"), dict) else {}
    try:
        has_text, billed = bool(C.text_of(r)), C.usd(u) > 0
    except (TypeError, ValueError, AttributeError):   # a null / non-numeric token count, content that is not a list
        has_text, billed = False, False
    if not has_text or not billed:
        return False, (f"http 200, text {has_text}, tokens in {u.get('input_tokens')} out {u.get('output_tokens')} "
                       f"({dt:.1f} s)")
    return True, f"http 200, text, tokens in {u.get('input_tokens')} out {u.get('output_tokens')} ({dt:.1f} s)"


@contextlib.contextmanager
def route_lock(box_id: str, name: str):
    """The per-box route lock (tree_lock "tunnel"), only around making / re-making the tunnel (review F2). Not taken in
    ROUTE_LOCK_S -> NoModelRoute: the night waits and tries again (stage/round.py), never the devbox fallback."""
    with contextlib.ExitStack() as st:
        try:
            st.enter_context(tree_lock(box_id, "tunnel", timeout_s=ROUTE_LOCK_S))
        except RemoteError as e:
            raise NoModelRoute(f"night box {name}: its route lock was held for {ROUTE_LOCK_S:.0f} s ({e})") from e
        yield


def night_route(host: "Host", key: str | None, cap_min: float | None, night: str | None = None) -> dict:
    """Steps 1-2 above for one night about to start on `host`. -> a record for night.json `remote.route` (the tunnel's
    age_min, left_min, bound_h and made, the re-makes, the checks); NoModelRoute when the box cannot run the night (the
    box is then skipped by pick_host for ROUTE_BAD_S while another is up). A pass leaves the night's starting mark
    (mark_starting); RemoteIsolation drops it once the agent's pid is up."""
    from stage import box as _B
    if host.runner is not None and (_B._ssh_runner is None or not os.environ.get("JH_STAGE_DIR")
                                    or SB.FLOOR == Path("/data/floor")):
        raise RemoteError("night_route from a test Host (runner) needs stage.box ssh stubbed (B.set_ssh_runner), "
                          "JH_STAGE_DIR and a temp floor: it would reach the real ensure_tunnel, ssh and lock dirs")
    name = host.box.name or host.id
    me = Path(str(night)).name if night else "-"
    t0 = time.time()
    ssh0 = host.stats["ssh_calls"]
    cap = float(cap_min) if cap_min else float(PICK_CAP_MIN_MAX)
    need = 60 * cap + TUNNEL_LIFE_SLACK_S
    rec: dict = {"remade": [], "checks": []}

    def others() -> int:
        n, s = live_nights(host), starting_nights(host.id, night)
        rec["live"], rec["starting"], rec["placed"] = n, s, placed_nights(host.id, night)
        return n + s

    def remake(why: str) -> None:
        try:
            remake_tunnel(host.box)
        except RuntimeError as e:
            raise NoModelRoute(f"gateway tunnel to {name}: re-made ({why}) but {e}") from e
        rec["remade"].append(why)
        log(f"night {me}: tunnel to {name} re-made ({why})")

    def tunnel_now() -> dict:
        t, now = tunnel_record(host.id), time.time()
        rec.update(age_min=round((now - float(t.get("ts") or now)) / 60, 1), left_min=round(tunnel_left_s(t, now) / 60, 1),
                   bound_h=round(tunnel_bound_s(t) / 3600, 1))
        return t

    try:
        with route_lock(host.id, name):   # 1. the tunnel
            pid0 = tunnel_record(host.id).get("pid")
            try:
                ensure_night_tunnel(host.box)   # alive: returns at once; dead: made again (the night boxes' bound)
            except RuntimeError as e:
                raise NoModelRoute(f"gateway tunnel to {name}: {e}") from e
            rec["made"] = tunnel_record(host.id).get("pid") != pid0
            if rec["made"]:
                rec["made_how"] = "no live tunnel: made again" if pid0 else "no tunnel: made"
            left = tunnel_left_s(tunnel_now())
            if left < need:
                n = others()
                if n:
                    rec["short_kept"] = True
                    log(f"night {me}: tunnel to {name} has {left / 60:.0f} min left (< cap {cap:.0f} + "
                        f"{TUNNEL_LIFE_SLACK_S // 60} min) but {n} other night(s) live on the box: not re-made")
                else:
                    remake(f"{left / 60:.0f} min left < cap {cap:.0f} + {TUNNEL_LIFE_SLACK_S // 60} min")
                    tunnel_now()
            checked = tunnel_record(host.id).get("pid")
            log(f"night {me}: tunnel to {name}: age {rec['age_min']:.0f} min, {rec['left_min']:.0f} min left of its "
                f"{rec['bound_h']:g} h bound" + (f" ({rec['made_how']})" if rec["made"] else "")
                + (", re-made" if rec["remade"] else ""))
        if key:
            ok, why = box_model_check(host, key)   # 2. outside the lock: nights on one box check at once
            rec["checks"].append(why)
            if not ok:
                log(f"night {me}: model check on {name} failed: {why}")
                pause = False
                with route_lock(host.id, name):
                    if tunnel_record(host.id).get("pid") != checked:
                        rec["remade_meanwhile"] = True
                        log(f"night {me}: the tunnel to {name} was made again meanwhile (another night or the keeper): "
                            "one more check through the new one")
                    elif others():
                        pause = True
                        log(f"night box {name}: {rec['live']} other night(s) live, {rec['starting']} starting: tunnel "
                            f"not re-made; one more check in {ROUTE_RETRY_PAUSE_S:.0f} s")
                    else:
                        remake("model check failed")
                        tunnel_now()
                if pause:
                    time.sleep(ROUTE_RETRY_PAUSE_S)
                ok, why = box_model_check(host, key)
                rec["checks"].append(why)
                if not ok:
                    raise NoModelRoute(f"night box {name}: no model through its tunnel ({rec['checks'][0]}; "
                                       f"then {why})")
        else:
            rec["checks"].append("no key: not checked")
        with route_lock(host.id, name):   # review N1: passed; it counts as live for re-makes until its agent is up
            mark_starting(host.id, night)
            tunnel_now()
    except NoModelRoute:
        _ROUTE_BAD[str(host.id)] = time.time()
        raise
    rec["s"] = round(time.time() - t0, 1)
    rec["ssh_calls"] = host.stats["ssh_calls"] - ssh0
    _ROUTE_BAD.pop(str(host.id), None)
    log(f"night {me}: route on {name} ok: tunnel age {rec['age_min']:.0f} min, {rec['left_min']:.0f} min left of its "
        f"{rec['bound_h']:g} h bound{', re-made' if rec['remade'] else ''}; {rec['checks'][-1]}; route {rec['s']:.1f} s")
    return rec


# ---------------------------------------------------------------------------------------------------- the night
class RemoteRelay:
    """The box-side relay's numbers (night/run.py reads isolation.relay.stats like GatewayRelay's)."""

    def __init__(self):
        self.stats = {"connections": 0, "bytes_up": 0, "bytes_down": 0, "errors": 0}

    def close(self) -> None:   # the box-side relay is stopped by RemoteIsolation.cleanup
        pass


class RemoteProc:
    """Jane's sandbox on the box, as night/run.py's loop sees a Popen: pid (the box's), poll(), wait(), returncode.
    The output reaches the driver's stdout/stderr files through the mirror (RemoteIsolation._tick)."""

    def __init__(self, iso: "RemoteIsolation", pid: int, stdout, stderr):
        self.iso, self.pid = iso, pid
        self.stdout_f, self.stderr_f = stdout, stderr
        self.off = {"out": 0, "err": 0}
        self.returncode: int | None = None
        self.rc_seen: int | None = None

    def poll(self) -> int | None:
        if self.iso.lost:
            raise BoxLost(f"night box {self.iso.host.id} lost: no answer for {LOST_S:.0f} s")
        return self.returncode

    def wait(self, timeout: float | None = None) -> int:
        end = None if timeout is None else time.time() + timeout
        while self.poll() is None:
            if end is not None and time.time() > end:
                raise subprocess.TimeoutExpired("night-box sandbox", timeout)
            time.sleep(0.2)
        return self.returncode


def _remote_memory_max() -> str | None:
    """D92: the night box's slice cap. Works with a night.sandbox loaded before D92 (a round process that imported it
    at its start keeps that module; this file is imported fresh at its first remote night): the same rule as
    sandbox.night_memory_max(remote=True)."""
    try:
        return SB.night_memory_max(remote=True)
    except TypeError:   # an older night.sandbox in this process
        mm = SB.night_memory_max()
        if not mm:
            return None
        rm = os.environ.get("JH_NIGHT_REMOTE_MEMORY_MAX") or "8G"
        rgb, gb = SB.memory_gb(rm), SB.memory_gb(mm)
        return rm if rgb is not None and (gb is None or rgb > gb) else mm


class RemoteIsolation(BwrapIsolation):
    """BwrapIsolation whose sandbox runs on a night box. Everything is first done here exactly as BwrapIsolation does
    it (the night dir, the chowns, the key files, the Sandbox and its argv), then mirrored to the box."""

    remote = True
    pushes_prompt = True   # D94: handover sends <night dir>/prompt (the system prompt Jane's sandbox binds read-only)

    def __init__(self, rt: Path, network: bool = True, test_cmd: list[str] | None = None, host: Host | None = None,
                 cap_min: float | None = None):
        super().__init__(rt, network=network, test_cmd=test_cmd)
        self.host = host
        self.cap_min = cap_min   # the night's cap: how long its box placement may stand (pick_host)
        self.pick: dict = {}
        self.proc: RemoteProc | None = None
        self.lost = False
        self.box_slice: str | None = None
        self.mem_peak: int | None = None
        self.gate: "RemoteGate | None" = None
        self._sync: subprocess.Popen | None = None
        self._sync_lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._pushed: dict[str, tuple] = {}
        self._landed: dict[str, str] = {}
        self._last_ok = time.time()
        self._cleaned = False
        self.t = {}
        self.route: dict | None = None
        self.route_resume: dict | None = None   # review N1: the resumed part's own route check (agent_again)
        self._route_key: str | None = None   # memory only (install_key -> night_route's stdin); cleanup drops it

    # ---- the night dir
    def prepare(self, night_dir: Path) -> None:
        super().prepare(night_dir)
        t0 = time.time()
        if self.host is None:
            self.host = pick_host(night=str(night_dir), cap_min=self.cap_min, info=self.pick)
        try:
            self.host.prepare(self.rt)
            me = f"{os.getuid()}:{os.getgid()}"
            self.host.bash(f"set -e\nsudo -n mkdir -p {_q(night_dir)}/.agent {_q(night_dir)}/.stage\n"
                           f"sudo -n chown {me} {_q(night_dir)}\nsudo -n chmod 755 {_q(night_dir)}\n"
                           f"sudo -n chmod 1777 {_q(night_dir)}/.agent\nsudo -n chmod 755 {_q(night_dir)}/.stage\n",
                           60, what="night dir")
        except BaseException:
            release_pick(str(night_dir))   # run_night's failure path has no isolation yet: free the placement here
            raise
        self.t["prepare_s"] = round(time.time() - t0, 1)
        log(f"night {night_dir.name} on {self.host.box.name or self.host.id} ({self.host.box.type}, {self.host.box.ip})")

    def night_slice(self, nid: str) -> str | None:
        """night/sandbox.py night_slice on the box: the same name and MemoryMax, in the box user's manager."""
        mm, sl = _remote_memory_max(), os.environ.get("JH_NIGHT_SLICE")   # D92: the box's own cap
        if not mm or not sl or not sl.endswith(".slice") or not re.fullmatch(r"[0-9a-f]{4,16}", nid):
            return None
        name = f"{sl[:-len('.slice')]}-n{nid}.slice"
        self.host.bash(f"set -e\nexport XDG_RUNTIME_DIR=/run/user/$(id -u)\nsystemctl --user start {_q(name)}\n"
                       f"systemctl --user set-property --runtime {_q(name)} {_q('MemoryMax=' + mm)}\n", 60,
                       what="night slice")
        self.box_slice = name
        return name

    def prepare_cache(self, dst: Path, warm: Path | None, owner: str | None = None) -> None:
        """night/jlbuild.py prepare_cache, made on the box from the box's copy of the warm target (never sent)."""
        dst = Path(dst)
        if not str(dst).startswith(str(self.dir) + "/"):
            raise RemoteError(f"cache outside the night dir: {dst}")
        if warm is not None and Path(warm).parent.parent == SB.FLOOR / "rt":   # the Rust runtime first
            self.host.ensure_tree(Path(warm).parent)
        cfg = base64.b64encode(JL.cargo_config().encode()).decode()
        cp = (f"sudo -n cp -a --no-preserve=ownership {_q(warm)} {_q(dst)}/target" if warm is not None and
              Path(warm).is_dir() else f"sudo -n mkdir {_q(dst)}/target")
        own = owner or f"{os.getuid()}:{os.getgid()}"
        self.host.bash(f"set -e\nsudo -n rm -rf --one-file-system {_q(dst)}\nsudo -n mkdir -p {_q(dst)}\n{cp}\n"
                       f"sudo -n mkdir -p {_q(dst)}/cargo-home {_q(dst)}/zig {_q(dst)}/xdg\n"
                       f"echo {cfg} | base64 -d | sudo -n tee {_q(dst)}/cargo-home/config.toml >/dev/null\n"
                       f"sudo -n chmod 644 {_q(dst)}/cargo-home/config.toml\n"
                       f"sudo -n chown -R {own} {_q(dst)}\n", 1200, what="build cache")

    def _runtimes(self) -> list[Path]:
        return [Path(h) for h, _ in self.extra_ro if Path(h).parent == SB.FLOOR / "rt"]

    def handover(self) -> None:
        """BwrapIsolation.handover here (the chowns, the Sandbox), then the night's parts -> the box, owners by number."""
        super().handover()
        self.sandbox.memory_max = _remote_memory_max()   # D96: Jane's own scope gets the box's cap, not the devbox's 3G
        t0 = time.time()
        for rt in self._runtimes():
            self.host.ensure_tree(rt)
        self.sandbox.write_identity()
        self.push_identity()
        parts = [self.dir / p for p in ("work", "home", "spool", "gw", "replay-logs", "prompt") if (self.dir / p).exists()]
        self.host.push_paths(parts, self.dir, timeout=1800, local_sudo=True)
        self.t["push_s"] = round(time.time() - t0, 1)
        log(f"night {self.dir.name}: workspace on the box ({self.t['push_s']:.0f} s)")

    def push_identity(self) -> None:
        files = [self.rt / n for n in ("passwd", "group") if (self.rt / n).is_file()]
        self.host.put_files([{"path": p, "data": p.read_bytes(), "mode": 0o644, "uid": os.getuid(), "gid": os.getgid()}
                             for p in files])

    def install_key(self, key: str, model_cost: dict) -> None:
        super().install_key(key, model_cost)
        self.host.push_paths([self.home], self.dir, timeout=300, local_sudo=True)
        self._route_key = key.strip()

    def own(self, path: Path) -> None:
        path = Path(path)
        if path.exists():
            super().own(path)
            self.host.push_paths([path], self.dir, timeout=600, local_sudo=True)
        else:   # made on the box only (the build cache)
            self.host.bash(f"sudo -n chown -R {SB.JANE}:{SB.JANE} {_q(path)}", 900, what="own")

    def put_back(self, src: Path, rel: str) -> None:
        """BwrapIsolation.put_back's three steps AS JANE, on the box, from a staged copy of src."""
        if rel.startswith("/") or ".." in Path(rel).parts:
            raise OSError(f"put_back: {rel} is outside the workspace")
        src = Path(src)
        stage = self.dir / ".stage" / uuid.uuid4().hex[:12]
        self.host.rsync(self.host.rsync_argv([str(src) + ("/" if src.is_dir() else "")], f"{stage}/{src.name}"
                                             + ("/" if src.is_dir() else ""), timeout=600, delete=False,
                                             extra=["--mkpath"]), 600, "put_back")
        dst = self.work / rel
        u = f"sudo -n -u {SB.JANE} --"
        self.host.bash(f"set -e\n{u} rm -rf -- {_q(dst)}\n{u} mkdir -p -- {_q(dst.parent)}\n"
                       f"{u} cp -r --no-preserve=mode,ownership -- {_q(stage / src.name)} {_q(dst)}\n"
                       f"sudo -n rm -rf --one-file-system {_q(stage)}\n", 600, what="put_back")

    # ---- Jane
    def agent(self, cmd, *, timeout_s, stdout, stderr, env, stdin_file=None):
        """Sandbox.run's argv on the box (write_identity, then the argv, byte for byte), detached; the relay first.
        D94: stdin_file's bytes -> <night>/.agent/stdin on the box (root, 0600), the agent's stdin there."""
        if self.network:   # jh-tunnel-night: the box's own route to the model, right before Jane (NoModelRoute: not here)
            self.route = night_route(self.host, self._route_key, self.cap_min, night=str(self.dir))
            self.t["route_s"] = self.route["s"]
        t0 = time.time()
        self.sandbox.write_identity()
        argv = self.sandbox.argv(cmd, network=self.network, timeout_s=timeout_s, env=env)
        self.argv_sha = hashlib.sha256(json.dumps(argv).encode()).hexdigest()[:16]
        a = self.dir / ".agent"
        spec, files = {"argv": argv}, []
        if stdin_file is not None:
            files.append({"path": a / "stdin", "data": Path(stdin_file).read_bytes(), "mode": 0o600, "uid": 0, "gid": 0})
            spec["stdin"] = str(a / "stdin")
        files.append({"path": a / "argv.json", "data": json.dumps(spec).encode(), "mode": 0o600, "uid": 0, "gid": 0})
        self.host.put_files(files)
        self.sync_spool()   # the services' first status files are there when Jane starts, as on the devbox
        me = (os.getuid(), os.getgid())
        relay = ""
        if self.network:
            self.relay = RemoteRelay()
            relay = (f"sudo -n setsid -f setpriv --reuid={me[0]} --regid={me[1]} --clear-groups timeout "
                     f"{int(timeout_s) + 900} python3 {helper('relay.py')} {_q(self.dir / 'gw' / 'gw.sock')} 127.0.0.1 "
                     f"{TUNNEL_PORT} {_q(a / 'relay.json')} {_q(a / 'relay.pid')} </dev/null >/dev/null 2>&1\n"
                     f"for i in $(seq 1 100); do [ -S {_q(self.dir / 'gw' / 'gw.sock')} ] && break; sleep 0.1; done\n"
                     f"[ -S {_q(self.dir / 'gw' / 'gw.sock')} ] || {{ echo 'relay did not start'; exit 4; }}\n")
        out = self.host.bash(
            f"set -e\n{relay}"
            f"sudo -n setsid -f unshare --mount --propagation private -- python3 {helper('ns.py')} {SYSROOT} "
            f"{_q(self.host.ready.get('user') or 'ubuntu')} agent {_q(a)} </dev/null >/dev/null 2>&1\n"
            f"for i in $(seq 1 300); do [ -s {_q(a / 'pid')} ] && break; [ -s {_q(a / 'rc')} ] && break; sleep 0.2; done\n"
            f"echo pid=$(cat {_q(a / 'pid')} 2>/dev/null)\necho rc=$(cat {_q(a / 'rc')} 2>/dev/null)\n", 120,
            what="start Jane")
        pid = _kv(out, "pid")
        if not pid or not pid.isdigit():
            raise RemoteError(f"Jane's sandbox did not start on {self.host.id}: {out[-300:]}")
        self.proc = RemoteProc(self, int(pid), stdout, stderr)
        drop_starting(self.host.id, str(self.dir))   # review N1: its agent's pid counts it from now on
        self.t["start_s"] = round(time.time() - t0, 1)
        self.start_mirror()
        return self.proc

    def agent_again(self, cmd, *, timeout_s, stdout, stderr, env, stdin_file=None):
        """night.resume_once only (lineage 11+): agent() for the resumed part, on the same box. The first part's pid, rc,
        out, err, stdin and argv.json are moved aside to <name>.1 first (the mirror reads the new part's output from 0,
        and its rc only when the new part ends); the first part's relay is still running (cleanup stops it), so no
        second one. Otherwise exactly agent()'s start, its route check included (review N1: the first part's agent has
        ended, so nothing counted this night as live). A failed check here is recorded (night.json remote.route_resume
        `failed`) and never raised (re-review B1): a resume must not cost the night its first part."""
        if self.network:
            t_r = time.time()
            try:
                self.route_resume = night_route(self.host, self._route_key, self.cap_min, night=str(self.dir))
            except NoModelRoute as e:
                # re-review B1 (overseer ruling, Nov 26 02:40Z): a failed route check before the RESUME never reruns the
                # night. The first part may hold a passing rehearsal (lineage 11: resume below 5, ship floor 2), and
                # raising here sent the whole night back to stage/round.py's wait-and-rerun, which threw that library
                # away. Recorded and logged; the resumed part starts as it did before this check existed, and
                # night/run.py _resume_ship keeps the first part's passing rehearsal when the resumed part gets nowhere.
                self.route_resume = {"failed": str(e)[:400], "s": round(time.time() - t_r, 1)}
                drop_starting(self.host.id, str(self.dir))
                log(f"night {self.dir.name}: resume: the route check failed ({str(e)[:200]}); the night is NOT rerun: "
                    f"the resumed part starts anyway and the first part's rehearsal decides if it gets nowhere")
            self.t["resume_route_s"] = self.route_resume["s"]
        t0 = time.time()
        a = self.dir / ".agent"
        self.host.bash("set -e\n" + "".join(f"if [ -e {_q(a / n)} ]; then sudo -n mv -f {_q(a / n)} {_q(a / (n + '.1'))}; fi\n"
                                            for n in ("rc", "pid", "out", "err", "stdin", "argv.json")), 60,
                       what="resume: the first part's files")
        self.sandbox.write_identity()
        argv = self.sandbox.argv(cmd, network=self.network, timeout_s=timeout_s, env=env)
        self.argv_sha_resume = hashlib.sha256(json.dumps(argv).encode()).hexdigest()[:16]
        spec, files = {"argv": argv}, []
        if stdin_file is not None:
            files.append({"path": a / "stdin", "data": Path(stdin_file).read_bytes(), "mode": 0o600, "uid": 0, "gid": 0})
            spec["stdin"] = str(a / "stdin")
        files.append({"path": a / "argv.json", "data": json.dumps(spec).encode(), "mode": 0o600, "uid": 0, "gid": 0})
        self.host.put_files(files)
        self.sync_spool()
        out = self.host.bash(
            f"set -e\nsudo -n setsid -f unshare --mount --propagation private -- python3 {helper('ns.py')} {SYSROOT} "
            f"{_q(self.host.ready.get('user') or 'ubuntu')} agent {_q(a)} </dev/null >/dev/null 2>&1\n"
            f"for i in $(seq 1 300); do [ -s {_q(a / 'pid')} ] && break; [ -s {_q(a / 'rc')} ] && break; sleep 0.2; done\n"
            f"echo pid=$(cat {_q(a / 'pid')} 2>/dev/null)\necho rc=$(cat {_q(a / 'rc')} 2>/dev/null)\n", 120,
            what="resume Jane")
        pid = _kv(out, "pid")
        if not pid or not pid.isdigit():
            raise RemoteError(f"Jane's sandbox did not start again on {self.host.id}: {out[-300:]}")
        self.proc = RemoteProc(self, int(pid), stdout, stderr)
        drop_starting(self.host.id, str(self.dir))
        self.t["resume_start_s"] = round(time.time() - t0, 1)
        self.start_mirror()
        return self.proc

    def stop(self, proc) -> None:
        """night/sandbox.py stop on the box: SIGTERM to the sandbox's sudo (it relays to timeout -> bwrap), 20 s, then
        SIGKILL."""
        if not isinstance(proc, RemoteProc):
            return super().stop(proc)
        if proc.poll() is not None:
            return
        for sig, grace in (("TERM", 20), ("KILL", 30)):
            self.host.bash(f"P={int(proc.pid)}; {_guard_pid('P')} && {{ kill -{sig} \"$P\" 2>/dev/null || "
                           f"sudo -n kill -{sig} \"$P\" 2>/dev/null || true; }}", 30, check=False)
            try:
                proc.wait(timeout=grace)
                return
            except subprocess.TimeoutExpired:
                if sig == "KILL":
                    raise

    def ns_call(self, argv: list[str], timeout: float) -> tuple[int, bytes, bytes]:
        """subprocess.run(argv, capture_output, timeout) on the box, in the night's mount namespace."""
        rc, out, err = self.host.ssh(f"sudo -n unshare --mount --propagation private -- python3 {helper('ns.py')} "
                                     f"{SYSROOT} {_q(self.host.ready.get('user') or 'ubuntu')} call",
                                     int(timeout) + 120, data=json.dumps({"argv": argv, "timeout": timeout}))
        if rc != 0:
            raise RemoteError(f"sandbox call on {self.host.id}: rc {rc}: {err.decode(errors='replace')[-300:]}")
        try:
            ans = json.loads(out.decode().strip().splitlines()[-1])
        except (ValueError, IndexError):
            raise RemoteError(f"sandbox call on {self.host.id}: no answer ({out[-200:]!r})") from None
        if ans.get("timeout"):
            raise subprocess.TimeoutExpired(argv[:3], timeout)
        return int(ans["rc"]), base64.b64decode(ans["out"]), base64.b64decode(ans["err"])

    def run_tests(self, pkg: Path, test: str, module: str, timeout_s: float) -> dict:
        """BwrapIsolation.run_tests on the box (Python libraries; lineages 1-3 never set the flag)."""
        tdir = self.dir / "unit"
        if tdir.exists():
            shutil.rmtree(tdir)
        shutil.copytree(pkg, tdir, ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache"))
        subprocess.run(["chmod", "-R", "a+rX", str(tdir)], check=True, timeout=60)
        self.host.push_paths([tdir], self.dir, timeout=600, local_sudo=False)
        sb = SB.Sandbox(rt=self.rt, work=self.work, home=self.home, uid=self.uid, gid=self.gid, ro=[(tdir, "/pkg")])
        sb.memory_max = _remote_memory_max()   # D96
        env = {"PYTHONPATH": f"/pkg:{SB.S_LAB}:{SB.S_LAB}/robots:{SB.S_LAB}/vendor"}
        smoke = (f"import importlib, types; m = importlib.import_module('library.{module}'); "
                 f"lib = m.make(types.SimpleNamespace(ccfg={{}}, stask=None, bench=None, task='P4a', cfg={{}})); "
                 f"assert getattr(lib, 'version', None) == '{module}', getattr(lib, 'version', None); print('make ok')")
        cmd = self.test_cmd or ["python3", "-m", "pytest", "-q", "-p", "no:cacheprovider", f"/pkg/library/{test}"]
        script = f"cd /tmp && python3 -c \"{smoke}\" && {' '.join(cmd)}"
        sb.write_identity()
        argv = sb.argv(["/bin/bash", "-c", script], network=False, timeout_s=timeout_s, env=env, cwd="/tmp")
        rc, out, err = self.ns_call(argv, timeout_s + 60)
        return {"ok": rc == 0, "rc": rc, "out": (_text(out) + _text(err))[-6000:]}

    # ---- what Jane wrote
    def copy_in(self, inside: str, dst: Path) -> None:
        rel = os.path.relpath(inside, self.work_inside)
        if rel.startswith(".."):
            raise OSError("outside the workspace")
        self.host.pull_tar(self.dir, os.path.normpath(f"work/{rel}"), dst)

    def copy_out(self, dst: Path) -> None:
        self.host.pull_tar(self.dir, "work", dst, timeout=1800)

    def session_files(self, dst: Path) -> None:
        try:
            self.host.pull_tar(self.dir, "home/.phi/sessions", dst)
        except (OSError, RemoteError, subprocess.SubprocessError):
            pass

    # ---- the code gate
    def gate_box(self, rust_rt: Path, gate_root: Path, logs: Path) -> "RemoteGate":
        if self.gate is None:
            self.gate = RemoteGate(self, rust_rt, gate_root / "cache", gate_root / "work", logs, gate_root / "home",
                                   slice=self.extra_slice)
        return self.gate

    # ---- the mirror (spool both ways, Jane's output and state back), once a second while she runs
    def start_mirror(self) -> None:
        if self._thread is None:
            self._last_ok = time.time()
            self._thread = threading.Thread(target=self._loop, daemon=True, name=f"night-mirror-{self.dir.name}")
            self._thread.start()

    def _loop(self) -> None:
        while not self._stop.is_set():
            self._tick()
            self._stop.wait(TICK_S)

    def _sync_proc(self) -> subprocess.Popen:
        if self._sync is None or self._sync.poll() is not None:
            argv = self.host.argv(f"sudo -n python3 {helper('sync.py')} {_q(self.dir)}", 6 * 3600)
            self._sync = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                          env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
        return self._sync

    def _ask(self, q: dict, timeout: float = 60) -> dict:
        with self._sync_lock:
            if self.host.runner is not None:   # tests: one request per call
                rc, out, _ = self.host.runner(self.host.argv(f"sudo -n python3 {helper('sync.py')} {_q(self.dir)}", 60),
                                              (json.dumps(q) + "\n").encode(), 60)
                if rc != 0:
                    raise RemoteError(f"mirror rc {rc}")
                return json.loads(out.decode().splitlines()[-1])
            p = self._sync_proc()
            try:
                p.stdin.write((json.dumps(q) + "\n").encode())
                p.stdin.flush()
                buf = b""
                end = time.time() + timeout
                while not buf.endswith(b"\n"):
                    r, _, _ = select.select([p.stdout], [], [], max(0.0, end - time.time()))
                    if not r:
                        raise RemoteError("mirror: no answer")
                    b = os.read(p.stdout.fileno(), 1 << 20)
                    if not b:
                        raise RemoteError("mirror: the box closed the connection")
                    buf += b
                return json.loads(buf)
            except (OSError, ValueError, RemoteError) as e:
                if p.poll() is None:
                    safe_kill(p.pid, 9)
                    try:
                        p.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        pass
                self._sync = None
                raise RemoteError(f"mirror: {e}") from None

    def _changes(self) -> tuple[list[dict], dict]:
        """The driver's spool files and dirs that changed since the last push (never a req dir, never a .tmp)."""
        push, seen = [], {}
        root = self.spool
        for dp, dn, fn in os.walk(root):
            dn[:] = sorted(d for d in dn if d != "req")
            rel_d = os.path.relpath(dp, self.dir)
            for d in dn:
                p = os.path.join(dp, d)
                st = os.lstat(p)
                key = f"{rel_d}/{d}"
                sig = ("d", st.st_mode, st.st_uid, st.st_gid)
                seen[key] = sig
                if self._pushed.get(key) != sig:
                    push.append({"rel": key, "dir": True, "mode": st.st_mode & 0o7777, "uid": st.st_uid,
                                 "gid": st.st_gid})
            for f in sorted(fn):
                if f.endswith(".tmp"):
                    continue
                p = os.path.join(dp, f)
                try:
                    st = os.lstat(p)
                    if not os.path.isfile(p) or os.path.islink(p):
                        continue
                    key = f"{rel_d}/{f}"
                    sig = ("f", st.st_mtime_ns, st.st_size, st.st_mode, st.st_uid, st.st_gid)
                    seen[key] = sig
                    if self._pushed.get(key) != sig:
                        push.append({"rel": key, "b64": base64.b64encode(Path(p).read_bytes()).decode(),
                                     "mode": st.st_mode & 0o7777, "uid": st.st_uid, "gid": st.st_gid})
                except OSError:
                    continue
        for key, sig in self._pushed.items():
            if key not in seen and sig[0] == "f":
                push.append({"rel": key, "delete": True})
        return push, seen

    def sync_spool(self) -> None:
        """One mirror push now (before Jane starts); RemoteError when any of it was refused."""
        push, seen = self._changes()
        ans = self._ask({"push": push})
        if ans.get("error") or any(r != "ok" for r in ans.get("pushed") or []):
            raise RemoteError(f"spool mirror on {self.host.id}: {ans.get('error') or ans.get('pushed')}")
        self._pushed = dict(seen)

    def _land(self, rel: str, meta: dict) -> None:
        """One of Jane's requests -> the same path here, with her owner and mode (sudo: her req dirs are hers)."""
        data = base64.b64decode(meta["b64"])
        h = hashlib.sha256(data).hexdigest()
        if self._landed.get(rel) == h:
            return
        parts = rel.split("/")
        if parts[0] != "spool" or ".." in parts or "" in parts or len(parts) < 3 or parts[-2] != "req" \
                or not parts[-1].endswith(".json"):
            return
        dst = self.dir / rel
        if not dst.parent.is_dir():
            return
        land_file(dst, data, int(meta["mode"]), int(meta["uid"]), int(meta["gid"]), self.dir / ".jhn-in")
        self._landed[rel] = h

    def _tick(self) -> None:
        try:
            push, seen = self._changes()
            proc = self.proc
            q = {"push": push, "agent": proc is not None, "off": proc.off if proc else {}, "max": OUT_CHUNK}
            ans = self._ask(q)
            if ans.get("error"):
                raise RemoteError(ans["error"])
        except (RemoteError, OSError) as e:
            if time.time() - self._last_ok > LOST_S and not self.lost:
                self.lost = True
                log(f"night {self.dir.name}: box {self.host.id} lost ({e})")
            return
        self._last_ok = time.time()
        self._pushed = {k: v for k, v in seen.items()}
        for x, r in zip(push, ans.get("pushed") or []):
            if r != "ok" and not x.get("delete"):
                self._pushed.pop(x["rel"], None)
        for rel, meta in sorted((ans.get("req") or {}).items()):
            try:
                self._land(rel, meta)
            except (OSError, subprocess.SubprocessError, ValueError) as e:
                log(f"night {self.dir.name}: request {rel} not landed ({e!r})")
        if proc is not None and proc.returncode is None:
            for k, f in (("out", proc.stdout_f), ("err", proc.stderr_f)):
                b = base64.b64decode(ans.get(k) or "")
                if b and f is not None and not f.closed:
                    f.write(b)
                    f.flush()
                proc.off[k] += len(b)
            if ans.get("relay") and self.relay is not None:
                self.relay.stats.update({k: v for k, v in ans["relay"].items() if k in self.relay.stats})
            rc = ans.get("rc")
            if rc is not None and proc.off["out"] >= int(ans.get("out_size") or 0) \
                    and proc.off["err"] >= int(ans.get("err_size") or 0):
                proc.returncode = int(rc)

    def stop_mirror(self) -> None:
        if self._thread is not None:
            self._stop.set()
            self._thread.join(timeout=90)
        p = self._sync
        if p is not None and p.poll() is None:
            try:
                p.stdin.close()
                p.wait(timeout=20)
            except (OSError, subprocess.TimeoutExpired):
                safe_kill(p.pid, 9)

    # ---- the night's end
    def cleanup(self) -> None:
        """Idempotent: the mirror, the box's relay (its last numbers), the gateway key here and there, the box's night
        slice (its memory peak, then stopped)."""
        if self._cleaned:
            return
        self._cleaned = True
        self._route_key = None
        release_pick(str(getattr(self, "dir", "") or ""))
        drop_starting(self.host.id if self.host else None, str(getattr(self, "dir", "") or ""))
        self.stop_mirror()
        relay = self.relay
        super().cleanup()
        self.relay = relay
        if self.host is None or self.lost:
            return
        a = self.dir / ".agent"
        script = (f"P=$(cat {_q(a / 'relay.pid')} 2>/dev/null); {_guard_pid('P')} && sudo -n kill -TERM \"$P\" "
                  f"2>/dev/null; sleep 1; cat {_q(a / 'relay.json')} 2>/dev/null; echo\n"
                  f"sudo -n rm -f {_q(self.dir / 'home' / '.phi' / 'gateway.key')}\n")
        if self.box_slice:
            script += (f"export XDG_RUNTIME_DIR=/run/user/$(id -u)\n"
                       f"echo peak=$(systemctl --user show {_q(self.box_slice)} -p MemoryPeak --value 2>/dev/null)\n"
                       f"systemctl --user stop {_q(self.box_slice)} 2>/dev/null || true\n")
        try:
            out = self.host.bash(script, 60, check=False)
            first = out.strip().splitlines()[0] if out.strip() else ""
            if self.relay is not None and first.startswith("{"):
                self.relay.stats.update({k: v for k, v in json.loads(first).items() if k in self.relay.stats})
            pk = _kv(out, "peak")
            self.mem_peak = int(pk) if pk and pk.isdigit() else None
        except (RemoteError, ValueError) as e:
            log(f"night {self.dir.name}: box cleanup: {e}")

    def remove(self) -> None:
        """The box's copy of the night dir (bounded; a lost box keeps nothing that matters)."""
        if self.host is None or self.lost or not str(getattr(self, "dir", "")).startswith(str(SB.FLOOR) + "/n-"):
            return
        try:
            self.host.bash(f"sudo -n rm -rf --one-file-system {_q(self.dir)}", 600, check=False)
        except RemoteError as e:
            log(f"night {self.dir.name}: box night dir not removed: {e}")

    def summary(self) -> dict:
        b = self.host.box if self.host else None
        return {"box": b.id if b else None, "name": b.name if b else None, "type": b.type if b else None,
                "region": b.region if b else None, "usd_h": b.usd_h if b else None, "slice": self.box_slice,
                "memory_peak_bytes": self.mem_peak, "argv_sha": getattr(self, "argv_sha", None), "lost": self.lost,
                "times": dict(self.t), "ssh": dict(self.host.stats) if self.host else None,
                "gate_calls": self.gate.calls if self.gate else 0, **({"pick": dict(self.pick)} if self.pick else {}),
                **({"route": dict(self.route)} if self.route else {}),
                **({"route_resume": dict(self.route_resume)} if getattr(self, "route_resume", None) else {})}


def land_file(dst: Path, data: bytes, mode: int, uid: int, gid: int, inbox: Path) -> None:
    """Write a file here with a given owner and mode, atomically (sudo: the dir may be Jane's)."""
    inbox.mkdir(parents=True, exist_ok=True)
    tmp = inbox / uuid.uuid4().hex
    tmp.write_bytes(data)
    try:
        part = dst.with_name(dst.name + ".jhn-tmp-" + uuid.uuid4().hex[:8])
        SB._run(["sudo", "-n", "install", "-D", "-o", str(uid), "-g", str(gid), "-m", f"{mode & 0o7777:o}", str(tmp),
                 str(part)], timeout=60)
        SB._run(["sudo", "-n", "mv", "-f", "--", str(part), str(dst)], timeout=60)
    finally:
        tmp.unlink(missing_ok=True)


class RemoteGate(JL.BwrapGate):
    """BwrapGate whose steps run on the night box (the same argv, the night's mount namespace and slice). The driver's
    copy of the library is handed over here and mirrored there; the outputs the gate reads (the robot build's .so, the
    replay's answer) come back to the same paths here after every step."""

    def __init__(self, iso: RemoteIsolation, host_rust: Path, host_cache: Path, host_work: Path, host_logs: Path,
                 home: Path, slice: str | None = None):
        super().__init__(iso.rt, host_rust, host_cache, host_work, host_logs, home, slice=slice)
        self.sb.memory_max = _remote_memory_max()   # D96: the gate's sandboxes on the box: the box's cap
        self.iso = iso
        self.calls = 0
        self.reset_cache()
        iso.host.push_paths([Path(home)], iso.dir, timeout=300, local_sudo=True)
        self.host_cache.mkdir(parents=True, exist_ok=True)
        self._seen: dict[str, list] = {}

    def reset_cache(self) -> None:
        """The gate's cache on the box from the box's copy of the lab's warm base (prepare_cache removes it first):
        made once per night, and again after an offer that was not accepted (G1, CodeGate.reset)."""
        warm = Path(self.host_rust) / "warm"
        self.iso.prepare_cache(self.host_cache, warm if warm.is_dir() else None, owner=f"{SB.JANE}:{SB.JANE}")

    def hand_over(self, path: Path) -> None:
        super().hand_over(path)
        self.iso.host.push_paths([Path(path)], self.iso.dir, timeout=600, local_sudo=True)

    def reset_work(self) -> None:
        super().reset_work()
        me = f"{os.getuid()}:{os.getgid()}"
        w = _q(self.host_work)
        self.iso.host.bash(f"set -e\nsudo -n rm -rf --one-file-system {w}\nsudo -n mkdir -p {w}\nsudo -n chown {me} {w}\n"
                           f"sudo -n chmod {self.host_work.stat().st_mode & 0o7777:o} {w}\n", 300, what="gate work")

    def call(self, cmd, env, timeout_s, cwd):
        self.calls += 1
        self.sb.write_identity()
        argv = self.sb.argv(cmd, network=False, timeout_s=timeout_s, env=env, cwd=cwd)
        try:
            rc, out, err = self.iso.ns_call(argv, timeout_s + 60)
            res = (rc, _text(out), _text(err))
        except subprocess.TimeoutExpired:
            res = (124, "", "timed out")
        self.mirror()
        return res

    def outputs(self) -> list[str]:
        return [f"{self.host_cache}/target/*/release/lib*.so", f"{self.host_work}/replay.json"]

    def mirror(self) -> None:
        """The box's gate outputs -> the same paths here (changed ones only; gone there = gone here)."""
        rc, out, err = self.iso.host.ssh(f"sudo -n python3 {helper('stat.py')}", 60, data=json.dumps(self.outputs()))
        if rc != 0:
            raise RemoteError(f"gate outputs on {self.iso.host.id}: rc {rc}: {err.decode(errors='replace')[-200:]}")
        now = {p: v for p, v in json.loads(out.decode()).items()
               if Path(p).parent.parent.name not in ("release", "debug")}
        for p in list(self._seen):
            if p not in now:
                SB._run(["sudo", "-n", "rm", "-f", "--", p], timeout=60, check=False)
                self._seen.pop(p)
        for p, v in sorted(now.items()):
            if self._seen.get(p) == v and Path(p).is_file():
                continue
            rc, data, err = self.iso.host.ssh(f"sudo -n cat -- {_q(p)}", 300)
            if rc != 0 or len(data) != int(v[0]):
                raise RemoteError(f"gate output {p} from {self.iso.host.id}: rc {rc}")
            land_file(Path(p), data, int(v[2]), int(v[3]), int(v[4]), self.iso.dir / ".jhn-in")
            self._seen[p] = v


# ---------------------------------------------------------------------------------------------------- operator CLI
# What the sandbox sees, as digests (night/remote.py check): the same command in a devbox sandbox and a box sandbox
VIEW_SH = r"""
uname -sm; grep -m1 'CPU part' /proc/cpuinfo; nproc --all; grep MemTotal /proc/meminfo; hostname; id
ls -la --time-style=+ / /opt /etc /run | grep -v ' \.$' | sha256sum | sed 's/^/root-listing /'
for f in /etc/hosts /etc/passwd /etc/group /etc/resolv.conf /etc/ld.so.cache /etc/nsswitch.conf /etc/mime.types; do
  printf '%s ' "$f"; sha256sum < "$f"; done
find /usr -printf '%p %s %m %U %G %Ts %l\n' 2>/dev/null | LC_ALL=C sort | sha256sum | sed 's/^/usr-manifest /'
find /usr -type f | wc -l | sed 's/^/usr-files /'
find /etc/ssl /etc/alternatives /etc/ca-certificates -printf '%p %s %m %U %G %Ts %l\n' 2>/dev/null | LC_ALL=C sort \
  | sha256sum | sed 's/^/etc-manifest /'
find /opt -printf '%p %s %m %U %G %Ts %l\n' 2>/dev/null | LC_ALL=C sort | sha256sum | sed 's/^/opt-manifest /'
find /work /home/jane -printf '%p %s %m %U %G %l\n' 2>/dev/null | LC_ALL=C sort | sha256sum | sed 's/^/work-manifest /'
cat /usr/bin/python3 /usr/bin/bash /usr/bin/cc /usr/lib/aarch64-linux-gnu/libc.so.6 /opt/py/bin/python3 | sha256sum \
  | sed 's/^/binaries /'
env | LC_ALL=C sort | sha256sum | sed 's/^/env /'
"""


def main(argv=None) -> int:
    """python -m night.remote prepare [--box i-...] [--rt KEY ...]   the box ready for nights (sync /usr, runtimes, tunnel)
       python -m night.remote check   [--box i-...]                    a sandbox's view here and there (digests), and the
                                                                       gateway through the tunnel"""
    ap = argparse.ArgumentParser(prog="python -m night.remote")
    ap.add_argument("cmd", choices=["prepare", "check"])
    ap.add_argument("--box")
    ap.add_argument("--rt", action="append", default=[], help="extra runtime dirs under /data/floor/rt to sync")
    a = ap.parse_args(argv)
    if a.box:
        os.environ[BOX_ENV] = a.box
    h = pick_host()
    rt = SB.stage_runtime(SB.RuntimeSources.from_settings(None), root=SB.FLOOR / "rt", log=log)
    h.prepare(rt)
    for x in a.rt:
        h.ensure_tree(SB.FLOOR / "rt" / x)
    if a.cmd == "check":
        uid, gid = SB.ensure_jane()
        d = Path(tempfile.mkdtemp(prefix="n-check-", dir=str(SB.FLOOR)))
        try:
            for p in ("work", "home"):
                (d / p).mkdir()
            sb = SB.Sandbox(rt=rt, work=d / "work", home=d / "home", uid=uid, gid=gid)
            sb.write_identity()
            iso = RemoteIsolation(rt, host=h)
            iso.dir = d
            (d / "work" / "probe.txt").write_text("same bytes here and there\n")
            SB.chown_tree(d / "work")
            SB.chown_tree(d / "home")
            h.push_paths([d / "work", d / "home"], d, local_sudo=True)
            argv = sb.argv(["/bin/bash", "-c", VIEW_SH], timeout_s=600)
            here = sb.call(["/bin/bash", "-c", VIEW_SH], timeout_s=600)
            rc, out, err = iso.ns_call(argv, 660)
            there = _text(out).splitlines()
            lines = here.stdout.splitlines()
            print(f"sandbox here rc {here.returncode}, on the box rc {rc}")
            for i in range(max(len(lines), len(there))):
                a_, b_ = (lines[i] if i < len(lines) else ""), (there[i] if i < len(there) else "")
                print(("same  " if a_ == b_ else "DIFF  ") + a_ + ("" if a_ == b_ else f"   | box: {b_}"))
            if err.strip() or here.stderr.strip():
                print("stderr here:", here.stderr[-300:], "| box:", _text(err)[-300:])
            rc2, o2, _ = h.ssh(f"curl -s -o /dev/null -w '%{{http_code}}' --max-time 10 https://{SB.GATEWAY_HOST}:{TUNNEL_PORT}/", 30)
            print(f"gateway through the tunnel: {o2.decode().strip()}")
        finally:
            h.bash(f"sudo -n rm -rf --one-file-system {_q(d)}", 60, check=False)
            SB.sudo_rm(d)
    print(json.dumps({"box": h.id, "ready": h.ready, "ssh": h.stats}, indent=1, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
