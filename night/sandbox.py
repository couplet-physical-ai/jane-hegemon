"""Jane's sandbox for the night: unix user `jane` inside bubblewrap, seeing only a veiled workspace and a staged runtime.

What Jane can see (sandbox path <- host path):

    /work          <- /data/floor/n-<id>/work       the workspace (rw): shift logs, library, references, rehearse tool
    /home/jane     <- /data/floor/n-<id>/home       Jane's home: phi config (models.json + gateway key, mode 600)
    /opt/py        <- /data/floor/rt/<key>/py       a venv-shaped python (site-packages hardlinked from the lab venv)
    /opt/cpython   <- /data/floor/rt/<key>/cpython  the base interpreter the venv points at
    /opt/lab       <- /data/floor/rt/<key>/lab      importable runtime modules (comments/docstrings stripped)
    /opt/phi       <- /data/floor/rt/<key>/phi      the phi runtime
    /usr, /etc/{ssl,alternatives,ld.so.cache,...}   read-only system; /etc/{hosts,passwd,group,resolv.conf} staged
    /run/gw        <- /data/floor/n-<id>/gw         the gateway relay socket (only when the network is on)

Nothing else: no /data/jane-hegemon, /data/robo-novel, /data/vla-bakeoff, /home/operator, run dirs, held-out, dev or guard
material. Every bind source lives under /data/floor (a vocabulary-clean path; /proc/self/mountinfo shows sources).

Network: none (bwrap --unshare-net), except one route when asked: /etc/hosts maps the gateway host to 127.0.0.1, a
forwarder inside listens on 127.0.0.1:443 and relays to /run/gw/gw.sock; outside, the night driver's GatewayRelay
connects that socket to the gateway host on 443 and nowhere else. TLS is end to end (phi <-> gateway); the relay
only moves bytes.

bwrap runs as root through `sudo -n` (unprivileged user namespaces are AppArmor-restricted on this host) and drops to
jane's uid with `setpriv` (no capabilities, no new privileges) before anything of Jane's runs.
"""
from __future__ import annotations

import fcntl
import hashlib
import json
import os
import pwd
import re
import shutil
import socket
import subprocess
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from night import rtscrub
from stage.safekill import safe_kill
from veil.code import code_hits, strip_source
from veil.core import lint

JANE = "jane"
FLOOR = Path(os.environ.get("JH_FLOOR_ROOT", "/data/floor"))
GATEWAY_HOST = "llm.example.internal"
GATEWAY_PORT = 443

# sandbox-side paths (all vocabulary-clean)
S_WORK = "/work"
S_HOME = "/home/jane"
S_PY = "/opt/py"
S_CPY = "/opt/cpython"
S_LAB = "/opt/lab"
S_PHI = "/opt/phi"
S_NET = "/opt/net"
S_GW = "/run/gw"

# host paths Jane must never see (bind sources are refused if they start with one of these)
FORBIDDEN = ("/data/jane-hegemon", "/data/robo-novel", "/data/vla-bakeoff", "/home/operator", "/root",
             "/data/floor/rt-test")
FORBIDDEN_PARTS = ("heldout", "held-out", "holdout", "/dev-", "/guard", "learning/chaos", "referee", "PREREG_",
                   "learning/novel/results")

ETC_FILES = ("ld.so.cache", "nsswitch.conf", "localtime", "mime.types")
ETC_DIRS = ("ssl", "alternatives", "ca-certificates")


class SandboxError(RuntimeError):
    pass


def _run(argv: list[str], timeout: float = 60, check: bool = True, **kw) -> subprocess.CompletedProcess:
    return subprocess.run(argv, timeout=timeout, check=check, capture_output=True, text=True, stdin=subprocess.DEVNULL, **kw)


# ---------------------------------------------------------------------------------------------------- the user
def ensure_jane() -> tuple[int, int]:
    """uid/gid of user `jane`, created (no password, own group, home /home/jane) if missing."""
    try:
        p = pwd.getpwnam(JANE)
    except KeyError:
        _run(["sudo", "-n", "useradd", "-m", "-s", "/bin/bash", JANE], timeout=30)
        p = pwd.getpwnam(JANE)
    if p.pw_uid == 0:
        raise SandboxError("user jane must not be root")
    return p.pw_uid, p.pw_gid


def ensure_bwrap() -> str:
    b = shutil.which("bwrap")
    if not b:
        _run(["sudo", "-n", "apt-get", "-y", "-q", "install", "bubblewrap"], timeout=600)
        b = shutil.which("bwrap")
    if not b:
        raise SandboxError("bubblewrap is not installed")
    return b


def chown_tree(path: Path, owner: str = JANE, timeout: float = 120) -> None:
    _run(["sudo", "-n", "chown", "-R", f"{owner}:{owner}", str(path)], timeout=timeout)


def sudo_rm(path: Path, timeout: float = 300) -> None:
    """Remove a night dir that Jane's uid wrote into (only under the floor root)."""
    p = Path(path).resolve()
    if not str(p).startswith(str(FLOOR.resolve()) + "/") or p == FLOOR.resolve():
        raise SandboxError(f"refusing to remove {p}")
    _run(["sudo", "-n", "rm", "-rf", "--one-file-system", str(p)], timeout=timeout)


def sudo_copy_out(src: Path, dst: Path, timeout: float = 300) -> None:
    """Copy a tree Jane wrote to a operator-owned destination (Jane's files may be unreadable to operator)."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists():
        shutil.rmtree(dst)
    me = f"{os.getuid()}:{os.getgid()}"
    _run(["sudo", "-n", "cp", "-a", "--no-preserve=ownership", str(src), str(dst)], timeout=timeout)
    _run(["sudo", "-n", "chown", "-R", me, str(dst)], timeout=timeout)
    _run(["chmod", "-R", "u+rwX", str(dst)], timeout=timeout)


# ---------------------------------------------------------------------------------------------------- the runtime
LAB_FILES = [  # the import closure of crystal + judges + the routine's building blocks (P4a), and the offline fakes
    "learning/novel/__init__.py", "learning/novel/crystal.py", "learning/novel/judges.py",
    "learning/vla/__init__.py", "learning/vla/jev/__init__.py", "learning/vla/jev/client.py",
    "learning/vla/jev/supervisor.py", "learning/vla/jev/test_supervisor.py",
    "robots/lab_autonomy/__init__.py", "robots/lab_autonomy/capacity.py", "robots/lab_autonomy/collision.py",
    "robots/lab_autonomy/dualarm.py", "robots/lab_autonomy/executor.py", "robots/lab_autonomy/perception.py",
    "robots/lab_autonomy/planner.py", "robots/lab_autonomy/resume.py", "robots/lab_autonomy/robot_model.py",
    "robots/lab_autonomy/transfer.py",
]
OPENYAM_PREFIXES = ("openyam_bench/__init__.py", "openyam_bench/_version.py", "openyam_bench/client/",
                    "openyam_bench/control/", "openyam_bench/description.py", "openyam_bench/geometry.py",
                    "openyam_bench/protocol.py", "openyam_bench/specs.py", "openyam_bench/types.py",
                    "openyam_bench/models/")
R18 = "resnet18-f37072fd.pth"
RUNTIME_VERSION = "rt-5"  # bump when the staging layout or the strip changes (rt-5: D110 ruling 2, night/rtscrub.py)


@dataclass
class RuntimeSources:
    lab_repo: Path = Path.home() / "src/physical-ai-lab"
    lab_commit: str = "HEAD"
    openyam_repo: Path = Path.home() / "src/openyam-bench"
    venv: Path = Path("/data/robo-novel/venv")
    phi_dir: Path = Path.home() / ".local/share/phi"
    r18_weights: Path = Path.home() / ".cache/torch/hub/checkpoints" / R18

    @classmethod
    def from_settings(cls, s: dict | None) -> "RuntimeSources":
        """Defaults: the lab commit frozen in the exam (JH_EXAM or pack/exam.json `lab_commit`), the lab venv, phi."""
        s = dict(s or {})
        out = cls()
        try:
            exam = Path(os.environ.get("JH_EXAM") or Path(__file__).resolve().parents[1] / "pack" / "exam.json")
            out.lab_commit = str(json.loads(exam.read_text()).get("lab_commit") or "HEAD")
        except (OSError, ValueError):
            pass
        for k in ("lab_repo", "openyam_repo", "venv", "phi_dir", "r18_weights"):
            if s.get(k):
                setattr(out, k, Path(s[k]).expanduser())
        if s.get("lab_commit"):
            out.lab_commit = str(s["lab_commit"])
        return out


def _git(repo: Path, *args: str, timeout: float = 60) -> str:
    r = subprocess.run(["git", "-C", str(repo), *args], timeout=timeout, capture_output=True, text=True,
                       env={**os.environ, "GIT_TERMINAL_PROMPT": "0"}, stdin=subprocess.DEVNULL)
    if r.returncode:
        raise SandboxError(f"git {' '.join(args[:2])} in {repo}: {r.stderr.strip()[:200]}")
    return r.stdout


def _git_bytes(repo: Path, rev: str, path: str) -> bytes:
    r = subprocess.run(["git", "-C", str(repo), "show", f"{rev}:{path}"], timeout=60, capture_output=True,
                       env={**os.environ, "GIT_TERMINAL_PROMPT": "0"}, stdin=subprocess.DEVNULL)
    if r.returncode:
        raise SandboxError(f"git show {rev}:{path}: {r.stderr.decode()[:200]}")
    return r.stdout


def _base_python(venv: Path) -> tuple[Path, str]:
    cfg = (venv / "pyvenv.cfg").read_text()
    home = next(line.split("=", 1)[1].strip() for line in cfg.splitlines() if line.startswith("home"))
    exe = Path(os.path.realpath(venv / "bin" / "python"))
    base = Path(os.path.realpath(home)).parent
    return base, exe.name


def runtime_key(src: RuntimeSources) -> tuple[str, dict]:
    lab_sha = _git(src.lab_repo, "rev-parse", src.lab_commit).strip()
    oy_tree = _git(src.lab_repo, "ls-tree", lab_sha, "robots/vendor/openyam-bench").split()
    oy_sha = oy_tree[2] if len(oy_tree) >= 3 else "worktree"
    phi_v = (src.phi_dir / "phi-version.json").read_text() if (src.phi_dir / "phi-version.json").exists() else ""
    venv_m = str(int((src.venv / "lib").stat().st_mtime)) if (src.venv / "lib").exists() else "0"
    from veil import code as _vc  # the strip is part of the key
    from night import rtscrub as _rs  # D110 ruling 2: so is the mirror's text scrub
    strip_sha = hashlib.sha256(Path(_vc.__file__).read_bytes() + Path(_rs.__file__).read_bytes()).hexdigest()[:8]
    info = {"lab_commit": lab_sha, "openyam_commit": oy_sha, "phi": json.loads(phi_v or "{}").get("version"),
            "venv_mtime": venv_m, "strip": strip_sha, "layout": RUNTIME_VERSION}
    key = hashlib.sha256(json.dumps(info, sort_keys=True).encode()).hexdigest()[:12]
    return key, info


def stage_runtime(src: RuntimeSources, root: Path | None = None, log=print) -> Path:
    """Build (once, content-addressed, atomically) the read-only runtime Jane's sandbox binds. -> rt dir."""
    root = Path(root or FLOOR / "rt")
    root.mkdir(parents=True, exist_ok=True)
    os.chmod(root, 0o755)
    key, info = runtime_key(src)
    final = root / key
    if (final / "ok.json").exists():
        return final
    with open(root / ".lock", "a+") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        if (final / "ok.json").exists():
            return final
        tmp = root / f".tmp-{key}-{os.getpid()}"
        if tmp.exists():
            shutil.rmtree(tmp)
        tmp.mkdir()
        t0 = time.time()
        debt = _stage_lab(src, info, tmp / "lab")
        _stage_raw(src, info, tmp / "src-raw")
        _stage_python(src, tmp)
        _stage_phi(src, tmp / "phi")
        _stage_etc_and_net(tmp)
        (tmp / "debt.json").write_text(json.dumps(debt, indent=1))
        (tmp / "ok.json").write_text(json.dumps({**info, "key": key, "built_s": round(time.time() - t0, 1)}, indent=1))
        _run(["chmod", "-R", "a+rX,go-w", str(tmp)], timeout=600)
        if final.exists():
            shutil.rmtree(final)
        tmp.rename(final)
        log(f"night runtime staged: {final} ({time.time() - t0:.0f} s)")
    return final


def _stage_lab(src: RuntimeSources, info: dict, lab: Path) -> dict:
    """The importable runtime modules, comments and docstrings stripped. -> residual identifier debt per file."""
    debt = {}
    for rel in LAB_FILES:
        raw = _git_bytes(src.lab_repo, info["lab_commit"], rel).decode()
        out = strip_source(raw)
        dst = lab / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_text(out)
        hits = code_hits(out)
        if hits:
            debt[rel] = sorted({w.lower() for _, w, _ in hits})
    # openyam_bench at the submodule commit the lab pins (fallback: the checkout's working tree)
    oy = lab / "vendor"
    try:
        names = _git(src.openyam_repo, "ls-tree", "-r", "--name-only", info["openyam_commit"], "openyam_bench").split("\n")
        get = lambda p: _git_bytes(src.openyam_repo, info["openyam_commit"], p)  # noqa: E731
    except SandboxError:
        base = src.openyam_repo
        names = [str(p.relative_to(base)) for p in (base / "openyam_bench").rglob("*") if p.is_file()]
        get = lambda p: (base / p).read_bytes()  # noqa: E731
    for rel in names:
        if not rel or not rel.startswith(OPENYAM_PREFIXES) or "__pycache__" in rel:
            continue
        data = get(rel)
        dst = oy / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        if rel.endswith(".py"):
            out = strip_source(data.decode())
            out = rtscrub.scrub(rel, out) or out   # D110 ruling 2: description strings that say simulator
            dst.write_text(out)
            hits = code_hits(out)
        else:
            text = rtscrub.scrub(rel, data.decode(errors="replace"))   # D110 ruling 2: XML comments
            if text is None:
                dst.write_bytes(data)
            else:
                dst.write_text(text)
            hits = lint(text if text is not None else data.decode(errors="ignore"))
            hits = [(h.line, h.word, "") for h in hits]
        if hits:
            debt[f"vendor/{rel}"] = sorted({w.lower() for _, w, _ in hits})
    # the hand checker's frozen backbone, where judges.R18_WEIGHTS looks for it
    w = lab / "learning/novel/models" / R18
    w.parent.mkdir(parents=True, exist_ok=True)
    if Path(src.r18_weights).exists():
        shutil.copy2(src.r18_weights, w)
    return debt


def _stage_raw(src: RuntimeSources, info: dict, raw: Path) -> None:
    """The raw runtime sources, for building API references outside the sandbox (never bound into it)."""
    for rel in LAB_FILES:
        dst = raw / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(_git_bytes(src.lab_repo, info["lab_commit"], rel))


def _stage_python(src: RuntimeSources, rt: Path) -> None:
    base, exe = _base_python(src.venv)
    (rt / "cpython").mkdir()
    _run(["cp", "-a", str(base) + "/.", str(rt / "cpython")], timeout=600)
    site = next((src.venv / "lib").glob("python3*/site-packages"))
    pyver = site.parent.name
    dst = rt / "py" / "lib" / pyver / "site-packages"
    dst.parent.mkdir(parents=True)
    same_fs = os.stat(site).st_dev == os.stat(rt).st_dev
    _run(["cp", "-al" if same_fs else "-a", str(site), str(dst)], timeout=1800)
    (rt / "py" / "bin").mkdir()
    for name in ("python3", "python", pyver):
        os.symlink(f"{S_CPY}/bin/{exe}", rt / "py" / "bin" / name)
    (rt / "py" / "pyvenv.cfg").write_text(f"home = {S_CPY}/bin\ninclude-system-site-packages = false\n"
                                          f"version_info = {pyver.replace('python', '')}\n")


def _stage_phi(src: RuntimeSources, dst: Path) -> None:
    _run(["cp", "-a", str(src.phi_dir), str(dst)], timeout=600)
    for junk in ("CHANGELOG.md",):  # long, names its own history; not needed at run time
        if (dst / junk).exists():
            (dst / junk).unlink()


def _stage_etc_and_net(rt: Path) -> None:
    etc = rt / "etc"
    etc.mkdir()
    (etc / "hosts").write_text(f"127.0.0.1\tlocalhost\n127.0.0.1\t{GATEWAY_HOST}\n::1\tlocalhost\n")
    (etc / "hosts-offline").write_text("127.0.0.1\tlocalhost\n::1\tlocalhost\n")
    (etc / "resolv.conf").write_text("")
    net = rt / "net"
    net.mkdir()
    (net / "fwd.py").write_text(FWD_PY)
    (net / "launch.sh").write_text(LAUNCH_SH)


FWD_PY = r'''import os, socket, sys, threading
# relay 127.0.0.1:<port> -> a unix socket (bound as root, then runs as the given uid/gid)
port, sock_path, uid, gid = int(sys.argv[1]), sys.argv[2], int(sys.argv[3]), int(sys.argv[4])
srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
srv.bind(("127.0.0.1", port))
srv.listen(64)
os.setgroups([]); os.setgid(gid); os.setuid(uid)
def pipe(a, b):
    try:
        while True:
            d = a.recv(65536)
            if not d:
                break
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
    u = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        u.connect(sock_path)
    except OSError:
        c.close(); return
    threading.Thread(target=pipe, args=(c, u), daemon=True).start()
    pipe(u, c)
    c.close(); u.close()
while True:
    c, _ = srv.accept()
    threading.Thread(target=serve, args=(c,), daemon=True).start()
'''

LAUNCH_SH = r'''#!/bin/sh
# runs as root inside the sandbox: start the gateway forwarder (if asked), then become jane and run the command
uid="$1"; gid="$2"; net="$3"; shift 3
if [ "$net" = "on" ]; then
  /usr/bin/python3 /opt/net/fwd.py 443 /run/gw/gw.sock "$uid" "$gid" &
  /usr/bin/python3 -c 'import socket,time
for _ in range(100):
    try:
        socket.create_connection(("127.0.0.1", 443), timeout=1).close(); break
    except OSError:
        time.sleep(0.05)'
fi
exec /usr/bin/setpriv --reuid="$uid" --regid="$gid" --clear-groups --inh-caps=-all --bounding-set=-all \
  --no-new-privs -- "$@"
'''


# ---------------------------------------------------------------------------------------------------- the command
# Nov 20 (lineage 6 gen 0, a night OOM-killed at 396 s inside its 1792M scope during Jane's own cargo build; lineage 4
# lost both nights of one candidate the same way): a Rust night's cold test build peaks ~1.3 GB anon at 2 jobs (jlbuild),
# plus Jane's agent and page cache: 1792M is too tight. The floor applies to lineages started with a smaller
# JH_NIGHT_MEMORY_MAX (their unit env is fixed at start), from their next round process on.
NIGHT_MEMORY_FLOOR = "3G"
# D92 (Nov 22, lineage 7 gen 3): the 3G night slice is a devbox rule (8G lineage slice, <= 2 nights). On a night box
# (m8gd.4xlarge, 64 GiB, <= 6 nights) it SIGKILLed both nights of g3-9bda at 8-10 min (agent rc -9, peak 3.0 GiB):
# a remote night's slice gets REMOTE_NIGHT_MEMORY (6 x 8G = 48 GiB of 64), JH_NIGHT_REMOTE_MEMORY_MAX overrides it.
REMOTE_NIGHT_MEMORY = "8G"


def night_memory_max(remote: bool = False) -> str | None:
    """JH_NIGHT_MEMORY_MAX, raised to NIGHT_MEMORY_FLOOR when smaller; None when unset (tests, smokes). remote (a night on
    a night box, night/remote.py): at least JH_NIGHT_REMOTE_MEMORY_MAX or REMOTE_NIGHT_MEMORY (D92)."""
    mm = os.environ.get("JH_NIGHT_MEMORY_MAX")
    if not mm:
        return None
    gb, floor = memory_gb(mm), memory_gb(NIGHT_MEMORY_FLOOR)
    mm = NIGHT_MEMORY_FLOOR if gb is not None and floor is not None and gb < floor else mm
    if remote:
        rm = os.environ.get("JH_NIGHT_REMOTE_MEMORY_MAX") or REMOTE_NIGHT_MEMORY
        rgb, gb = memory_gb(rm), memory_gb(mm)
        if rgb is not None and (gb is None or rgb > gb):
            mm = rm
    return mm


def memory_scope(slice_: str | None = None, mm: str | None = None) -> list[str]:
    """Each night's own memory slice (Nov 18, overseer, from lineage 3 gen 2): with JH_NIGHT_MEMORY_MAX and
    JH_NIGHT_SLICE set (scripts/lineage.sh), every sandbox launch runs in its own transient scope with that MemoryMax,
    inside the lineage's slice (whose MemoryMax / CPUQuota are the old unit caps). A night that outgrows its share is
    killed inside its own scope, never another candidate's night, and the lineage unit lives on. Unset (tests, smokes,
    lineages started before it): the argv is exactly as before."""
    base, sl = night_memory_max(), os.environ.get("JH_NIGHT_SLICE")
    if not base or not sl:
        return []
    mm = mm or base   # D92 erratum (D96): a night box's sandboxes pass the box's cap (Sandbox.memory_max)
    return ["systemd-run", "--user", "--scope", "--quiet", "--collect", f"--slice={slice_ or sl}", "-p", f"MemoryMax={mm}",
            "--"]


def night_slice(nid: str) -> str | None:
    """D56 (a Rust night): one memory slice for the whole night, a child of the lineage's slice with the night's
    MemoryMax, so Jane's sandbox and the code gate's sandboxes share ONE night's memory (4 nights x the cap + the
    orchestrator stays within the lineage slice). None when the memory env is unset (tests, smokes): nothing changes."""
    mm, sl = night_memory_max(), os.environ.get("JH_NIGHT_SLICE")
    if not mm or not sl or not sl.endswith(".slice") or not re.fullmatch(r"[0-9a-f]{4,16}", nid):
        return None
    name = f"{sl[:-len('.slice')]}-n{nid}.slice"
    _run(["systemctl", "--user", "start", name], timeout=30)
    _run(["systemctl", "--user", "set-property", "--runtime", name, f"MemoryMax={mm}"], timeout=30)
    return name


def stop_slice(name: str | None) -> None:
    if name:
        _run(["systemctl", "--user", "stop", name], timeout=60, check=False)


def memory_gb(spec: str) -> float | None:
    """'1792M' / '2G' / bytes -> GB (the README's figure); None when unparsable."""
    m = __import__("re").fullmatch(r"\s*(\d+(?:\.\d+)?)\s*([KMGT]?)\s*", spec or "")
    if not m:
        return None
    mult = {"": 1 / 2**30, "K": 1 / 2**20, "M": 1 / 2**10, "G": 1.0, "T": 1024.0}[m.group(2)]
    return float(m.group(1)) * mult



@dataclass
class Sandbox:
    rt: Path                      # staged runtime (stage_runtime)
    work: Path                    # host workspace -> /work (rw)
    home: Path                    # host home -> /home/jane (rw)
    uid: int
    gid: int
    gw_dir: Path | None = None    # host dir holding gw.sock -> /run/gw (network to the gateway only)
    ro: list[tuple[Path, str]] = field(default_factory=list)   # extra read-only binds (host, sandbox)
    rw: list[tuple[Path, str]] = field(default_factory=list)   # extra read-write binds (host, sandbox)
    hostname: str = "bench-ws2"
    env: dict = field(default_factory=dict)
    slice: str | None = None      # D56: the night's own memory slice (night_slice); None = the lineage slice, as before
    memory_max: str | None = None # D96: this sandbox's scope cap; None = night_memory_max() (the devbox's), as before

    def base_env(self) -> dict:
        pyver = next((self.rt / "py" / "lib").glob("python3*")).name if (self.rt / "py" / "lib").exists() else "python3"
        return {
            "HOME": S_HOME, "USER": JANE, "LOGNAME": JANE, "SHELL": "/bin/bash", "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8",
            "TERM": "dumb", "TZ": "UTC",
            "PATH": f"{S_WORK}/bin:{S_PY}/bin:{S_PHI}:/usr/local/bin:/usr/bin:/bin",
            "PYTHONPATH": f"{S_WORK}/lib:{S_LAB}:{S_LAB}/robots:{S_LAB}/vendor",
            "PYTHONDONTWRITEBYTECODE": "1", "PYTHONUNBUFFERED": "1", "VIRTUAL_ENV": S_PY,
            "TORCH_HOME": f"{S_HOME}/.cache/torch", "MPLCONFIGDIR": "/tmp/mpl", "OMP_NUM_THREADS": "8",
            "PHI_CODING_AGENT_DIR": f"{S_HOME}/.phi/agent", "PI_OFFLINE": "1", "PI_TELEMETRY": "0",
            "PI_PACKAGE_DIR": S_PHI, "PYVER": pyver,
        }

    def binds(self, network: bool) -> list[tuple[str, str, str]]:
        """(kind, host, sandbox) for every mount, in order."""
        b: list[tuple[str, str, str]] = [("ro", "/usr", "/usr")]
        for d in ETC_DIRS:
            if Path("/etc", d).exists():
                b.append(("ro", f"/etc/{d}", f"/etc/{d}"))
        for f in ETC_FILES:
            if Path("/etc", f).exists():
                b.append(("ro", f"/etc/{f}", f"/etc/{f}"))
        etc = self.rt / "etc"
        b += [("ro", str(etc / ("hosts" if network else "hosts-offline")), "/etc/hosts"),
              ("ro", str(etc / "resolv.conf"), "/etc/resolv.conf"),
              ("ro", str(self.rt / "passwd"), "/etc/passwd"), ("ro", str(self.rt / "group"), "/etc/group")]
        b += [("ro", str(self.rt / "py"), S_PY), ("ro", str(self.rt / "cpython"), S_CPY),
              ("ro", str(self.rt / "lab"), S_LAB), ("ro", str(self.rt / "phi"), S_PHI), ("ro", str(self.rt / "net"), S_NET),
              ("rw", str(self.work), S_WORK), ("rw", str(self.home), S_HOME)]
        if network:
            if self.gw_dir is None:
                raise SandboxError("network on needs a gateway relay dir")
            b.append(("ro", str(self.gw_dir), S_GW))
        for host, inside in self.rw:
            b.append(("rw", str(host), inside))
        for host, inside in self.ro:
            b.append(("ro", str(host), inside))
        return b

    def check(self, network: bool) -> None:
        """Refuse a bind whose source Jane must never see, or whose path would leak through mountinfo."""
        for kind, host, inside in self.binds(network):
            hp = os.path.realpath(host)
            for bad in FORBIDDEN:
                if hp == bad or hp.startswith(bad + "/") or host.startswith(bad + "/") or host == bad:
                    raise SandboxError(f"bind source {host} is not visible to Jane")
            for part in FORBIDDEN_PARTS:
                if part.lower() in hp.lower():
                    raise SandboxError(f"bind source {host} looks like {part!r} material")
            if lint(hp) or lint(inside):
                raise SandboxError(f"bind path {hp} -> {inside} carries forbidden vocabulary")

    def argv(self, cmd: list[str], *, network: bool = False, timeout_s: float | None = None, env: dict | None = None,
             cwd: str = S_WORK) -> list[str]:
        self.check(network)
        a = [*memory_scope(self.slice, self.memory_max), "sudo", "-n", "--"]
        if timeout_s:
            a += ["timeout", "--kill-after=30", f"{int(timeout_s)}"]
        a += ["bwrap", "--die-with-parent", "--new-session", "--unshare-net", "--unshare-pid", "--unshare-ipc",
              "--unshare-uts", "--unshare-cgroup-try", "--hostname", self.hostname,
              "--proc", "/proc", "--dev", "/dev", "--perms", "1777", "--tmpfs", "/dev/shm",
              "--perms", "1777", "--tmpfs", "/tmp", "--perms", "0755", "--tmpfs", "/run",
              "--perms", "0755", "--tmpfs", "/var", "--perms", "1777", "--dir", "/var/tmp",
              "--perms", "0755", "--tmpfs", "/home", "--perms", "0755", "--tmpfs", "/opt",
              "--perms", "0755", "--dir", "/etc", "--perms", "0755", "--dir", "/sys",
              "--symlink", "usr/bin", "/bin", "--symlink", "usr/sbin", "/sbin", "--symlink", "usr/lib", "/lib"]
        if Path("/sys/devices/system/cpu").exists():  # CPU feature probes (torch on this arch)
            a += ["--ro-bind", "/sys/devices/system/cpu", "/sys/devices/system/cpu"]
        if Path("/usr/lib64").exists():
            a += ["--symlink", "usr/lib64", "/lib64"]
        for kind, host, inside in self.binds(network):
            a += ["--ro-bind" if kind == "ro" else "--bind", host, inside]
        a += ["--clearenv"]
        for k, v in {**self.base_env(), **self.env, **(env or {})}.items():
            a += ["--setenv", k, str(v)]
        a += ["--chdir", cwd, "--", "/bin/sh", f"{S_NET}/launch.sh", str(self.uid), str(self.gid),
              "on" if network else "off", *cmd]
        return a

    def write_identity(self) -> None:
        """/etc/passwd and /etc/group for the sandbox (root, jane, nobody), staged next to the runtime."""
        # one copy per uid/gid pair; the runtime dir is shared and read-only to Jane
        for name, text in (("passwd", f"root:x:0:0:root:/root:/usr/sbin/nologin\n{JANE}:x:{self.uid}:{self.gid}:Jane:{S_HOME}:/bin/bash\n"
                                      "nobody:x:65534:65534:nobody:/nonexistent:/usr/sbin/nologin\n"),
                           ("group", f"root:x:0:\n{JANE}:x:{self.gid}:\nnogroup:x:65534:\n")):
            p = self.rt / name
            if not p.exists() or p.read_text() != text:
                # a per-writer temp name: two nights of a round stage the same fresh runtime at once (lineage 4 gen 0,
                # Nov 19: the shared `passwd.tmp` was renamed by one night under the other -> FileNotFoundError, a
                # night lost); every writer writes the same bytes, and the last atomic replace wins
                tmp = p.with_name(f"{name}.{os.getpid()}.{threading.get_ident()}.tmp")
                tmp.write_text(text)
                os.chmod(tmp, 0o644)
                tmp.replace(p)

    def run(self, cmd: list[str], *, timeout_s: float, network: bool = False, env: dict | None = None,
            stdout=None, stderr=None, cwd: str = S_WORK, stdin=None) -> subprocess.Popen:
        """stdin: a file for the command's stdin (D94: Jane's task prompt), else /dev/null as before."""
        self.write_identity()
        return subprocess.Popen(self.argv(cmd, network=network, timeout_s=timeout_s, env=env, cwd=cwd),
                                stdin=subprocess.DEVNULL if stdin is None else stdin, stdout=stdout or subprocess.PIPE,
                                stderr=stderr or subprocess.PIPE, start_new_session=True)

    def call(self, cmd: list[str], *, timeout_s: float, network: bool = False, env: dict | None = None,
             cwd: str = S_WORK) -> subprocess.CompletedProcess:
        self.write_identity()
        return subprocess.run(self.argv(cmd, network=network, timeout_s=timeout_s, env=env, cwd=cwd),
                              stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=timeout_s + 60)


def stop(proc: subprocess.Popen, grace: float = 20) -> None:
    """Stop a sandbox we started (its recorded sudo pid; sudo relays the signal to timeout -> bwrap)."""
    if proc.poll() is not None:
        return
    if not safe_kill(proc.pid, 15):   # gone, or a pid that would signal more than this sandbox (refused, logged)
        return
    try:
        proc.wait(timeout=grace)
    except subprocess.TimeoutExpired:
        safe_kill(proc.pid, 9)
        proc.wait(timeout=30)


# ---------------------------------------------------------------------------------------------------- gateway relay
class GatewayRelay:
    """Outside end of Jane's only network route: a unix socket whose every connection goes to host:port, nowhere
    else. Bytes only (TLS is end to end); counts connections and bytes."""

    def __init__(self, sock_dir: Path, host: str = GATEWAY_HOST, port: int = GATEWAY_PORT):
        self.dir = Path(sock_dir)
        self.path = self.dir / "gw.sock"
        self.host, self.port = host, port
        self.stats = {"connections": 0, "bytes_up": 0, "bytes_down": 0, "errors": 0}
        self._srv: socket.socket | None = None
        self._stop = threading.Event()

    def start(self) -> "GatewayRelay":
        self.dir.mkdir(parents=True, exist_ok=True)
        os.chmod(self.dir, 0o755)
        if self.path.exists():
            self.path.unlink()
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.bind(str(self.path))
        os.chmod(self.path, 0o666)
        s.listen(64)
        s.settimeout(0.5)
        self._srv = s
        threading.Thread(target=self._loop, daemon=True, name="gw-relay").start()
        return self

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                c, _ = self._srv.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            self.stats["connections"] += 1
            threading.Thread(target=self._serve, args=(c,), daemon=True).start()

    def _serve(self, c: socket.socket) -> None:
        try:
            u = socket.create_connection((self.host, self.port), timeout=20)
            u.settimeout(None)
        except OSError:
            self.stats["errors"] += 1
            c.close()
            return
        c.settimeout(None)

        def pipe(a, b, key):
            try:
                while True:
                    d = a.recv(65536)
                    if not d:
                        break
                    self.stats[key] += len(d)
                    b.sendall(d)
            except OSError:
                pass
            finally:
                for s in (a, b):
                    try:
                        s.shutdown(socket.SHUT_RDWR)
                    except OSError:
                        pass

        t = threading.Thread(target=pipe, args=(c, u, "bytes_up"), daemon=True)
        t.start()
        pipe(u, c, "bytes_down")
        t.join(timeout=5)
        c.close()
        u.close()

    def close(self) -> None:
        self._stop.set()
        if self._srv is not None:
            self._srv.close()
        if self.path.exists():
            self.path.unlink()
