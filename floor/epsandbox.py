"""D108 rule 11(b): each episode process in bubblewrap, so a library in one lane cannot read the next lane's cell.

Jane's library is imported inside the episode process (`python -m tasks.kit.episode --spec S` or
`learning.eval.episode`, started by the lane's batch; floor.hook -> learning.novel.crystal.load_library). That is the
smallest process that runs her code, and this module puts exactly that process in a sandbox. The batch, the Isaac
server, lane.sh and its stall watchdog run as before.

    python -u -m floor.epsandbox <batch module> --plan P --out L --lanes 1 --port0 N ...      (lane.sh, under the key)

runs <batch module> (learning.eval.batch | tasks.kit.batch | veil.dressing.batch | veil.lighting.batch) unchanged
with `subprocess.run` patched for ONE argv shape, the batch's episode command
`[timeout, T, python, -m, <episode module>, --spec, S]`, which becomes
`[timeout, T, sudo, -n, --, bwrap ..., python, floor/epsandbox.py, inside, UID, GID, FWD, --, python, -m, <module>, --spec, S]`.
Every other call passes through. Inside, `inside` (as root, in the sandbox's own network namespace) binds the
forwarders' 127.0.0.1 ports, forks the forwarder (drops to UID), then execs setpriv (UID, no groups, no capabilities,
no new privileges) -> the episode.

The episode sees (host path = sandbox path, so every path the episode and its routine use is unchanged), read-only:
/usr and a few /etc files; the python runtime (the interpreter's prefix and base prefix, every PYTHONPATH /
LD_LIBRARY_PATH dir outside ~/jh); ~/jh/pydeps; the lab tree with learning/eval/_gen holding only its own lane's
stages; the bundle (~/jh/srcs/<content>); the ONE library the spec names (~/jh/libs/jhlib_<sha>); its own lane's cell
(~/jh/cells/<lane>); a harness or skill dir the spec names (~/jh/harness/..., ~/jh/skills/...); the look server's
sockets (~/jh/look/*.sock); the server's /tmp/labrobots_physx_<port>.json; GPU device nodes and /sys/{devices,bus,module}.
Read-write: its own episode dir only. Private tmpfs: /tmp, /dev/shm, /run, /var, $HOME (1777, for caches), /opt, /mnt,
/srv, /root. Nothing else exists in it: no other cell, no other lane's run dir or results, no other library, no other
lab tree, no ~/.ssh, no /data, no /dev/shm secrets of other lanes, no host /proc (own pid namespace).

Network (own namespace, loopback only, so 169.254.169.254 and every other address are unroutable): forwarders on
127.0.0.1 relay through unix sockets to relay threads in the (unsandboxed) batch process, which connect to exactly
127.0.0.1:<the lane's server port>; on a help-on (L2-on) lane also 127.0.0.1:18443 (the gateway tunnel; the sandbox's
/etc/hosts maps llm.example.internal to 127.0.0.1) and api.typesafe.ai:443 (Jev; mapped to 127.0.0.1, forwarder on
127.0.0.1:443). TLS stays end to end; the relays only move bytes.

The key: exam `"episode_sandbox": "bwrap"` (absent = off: every lane script is exactly as before). Override for a run
whose exam lacks the key, touching nothing in the exam digest: env JH_EPISODE_SANDBOX=bwrap in the runner's
environment, or the operator file /data/jane-hegemon/fleet/cell-isolation.json (JH_CELL_ISOLATION_FILE) mapping the
exam file's real path to {"episode_sandbox": "bwrap"}, read at every lane launch.

Fail closed: a sandbox that cannot start (no bwrap, sudo refused, a bind refused by check_argv, the launcher failing)
makes that episode's result.json invalid with `infra: episode sandbox: <reason>`; nothing runs unsandboxed.

L13 DYNAMICS lanes (tasks.kit.dynbatch, B3): Jane's compiled reflex is loaded INSIDE the lab server, which the runner
starts in its own process (`python -u -m tasks.kit.dyn.runner --spec EP/spec.json --out EP`, one per episode: the
PhysX world, the per-tick reflex hook, the kit judge), so the smallest process that runs her code is that whole runner,
and that is what goes in the sandbox:

    python -u -m floor.epsandbox tasks.kit.dynbatch --plan P --out L --lanes 1 --port0 N --episode-timeout T

runs the batch with subprocess.Popen patched for ONE argv shape, the runner command above (DynPopen; every other call
passes through), which becomes `[timeout, -k, 30, T', sudo, -n, --, bwrap ..., python, <launcher>, inside, UID, GID, "",
--, python, -u, -m, tasks.kit.dyn.runner, --spec, S, --out, EP]` (T' = T - 45 s, so the sandbox ends before the batch's
own kill). The same binds and the same check_argv as a static episode, with these differences only: no network at all
(no forwarder: the runner drives its server in-process, so loopback inside is all it has; L2 on is refused: dynamics
cells run L2 off), no physx file, the library is the one the spec's reflex names (`params.dyn.reflex.lib_prefix`, a
jhlib_<sha> dir that must exist; the frozen references and the hold reflex need none; an explicit `object` reflex is
refused), the lab tree is the runner's (JH_DYN_LAB, else the lane's cwd lab tree, else ~/jh/lab/<lab_commit>; always
under ~/jh/lab), and /etc/vulkan + /etc/glvnd are bound read-only when present (the GPU's Vulkan / EGL ICD files Isaac
Sim's renderer boots on; check_argv already admits any /etc/<name>). GPU device nodes as a static episode
(/dev/nvidia* only). Isaac's caches (~/.cache/ov, ~/.local/share/ov, ~/.nvidia-omniverse) land in the private $HOME
tmpfs, cold for every episode and gone after it: never a channel between episodes, at the cost of a cold shader cache
per episode (the boot wall is measured per row: `boot_s`). A runner that dies or times out without a result.json gets
an invalid one (the sandbox's reason, or tasks.kit.dynbatch's apparatus row): never a silent unsandboxed run.
"""
from __future__ import annotations

import glob
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

KEY = "episode_sandbox"
BWRAP = "bwrap"
ENV = "JH_EPISODE_SANDBOX"
FILE_ENV = "JH_CELL_ISOLATION_FILE"
FILE_DEFAULT = "/data/jane-hegemon/fleet/cell-isolation.json"
CFG_ENV = "JH_EPSB"                    # box side: the lane's sandbox settings (JSON), exported by lane.sh
EPISODE_MODULES = ("learning.eval.episode", "tasks.kit.episode")
GATEWAY_HOST = "llm.example.internal"
TUNNEL_PORT = 18443
JEV_HOST = "api.typesafe.ai"
JEV_PORT = 443
NET_DIR = "/run/jhnet"                 # sandbox side: the relay sockets
REASON = "infra: episode sandbox"
ETC_FILES = ("ld.so.cache", "nsswitch.conf", "localtime", "host.conf", "gai.conf", "mime.types")
ETC_DIRS = ("ssl", "alternatives", "ca-certificates")
SYS_RO = ("/sys/devices", "/sys/bus", "/sys/module")
LIB_RE = re.compile(r"^jhlib_[0-9a-f]{8,16}$")
NAME_RE = re.compile(r"^[A-Za-z0-9._-]+$")
DYN_BATCH = "tasks.kit.dynbatch"         # L13 dynamics lanes: the batch whose runner command is sandboxed
DYN_RUNNER = "tasks.kit.dyn.runner"
DYN_ETC_DIRS = ("vulkan", "glvnd")       # the GPU's Vulkan / EGL ICD files (Isaac Sim's renderer), when present
DYN_REFS = ("frdyn", "oracle", "trap04", "hold")   # reflex sources with no library to bind (tasks.kit.dyn.spec)
DYN_MARGIN_S = 45                        # the sandbox's own timeout ends before the batch's kill (tasks.kit.dynbatch)
DYN_KILL_AFTER_S = 30
DROP_ENV = ("SSH_AUTH_SOCK", "SSH_CLIENT", "SSH_CONNECTION", "SSH_TTY", CFG_ENV, "XDG_RUNTIME_DIR",
            "DBUS_SESSION_BUS_ADDRESS", "OLDPWD")


class SandboxError(RuntimeError):
    pass


# ------------------------------------------------------------------------------------------------ the key (devbox)
def mode(exam: dict | None) -> str | None:
    """The exam's `episode_sandbox`: "bwrap" or None (absent). Anything else is refused."""
    v = (exam or {}).get(KEY)
    if v is None:
        return None
    if v != BWRAP:
        raise SandboxError(f"exam {KEY} {v!r}: want {BWRAP!r} or no key")
    return v


def _exam_path() -> str | None:
    p = os.environ.get("JH_EXAM")
    return os.path.realpath(p) if p else None


def override(exam_path: str | None = None) -> str | None:
    """JH_EPISODE_SANDBOX=bwrap, else the operator file's entry for this exam (real path); None when neither. A value
    other than "bwrap" / "" is refused (a typo must not read as off)."""
    v = os.environ.get(ENV, "")
    if v:
        if v != BWRAP:
            raise SandboxError(f"{ENV}={v!r}: want {BWRAP!r} or unset")
        return BWRAP
    f = Path(os.environ.get(FILE_ENV) or FILE_DEFAULT)
    p = exam_path if exam_path is not None else _exam_path()
    if not p or not f.is_file():
        return None
    try:
        ent = (json.loads(f.read_text()) or {}).get(os.path.realpath(p)) or {}
    except ValueError as e:
        raise SandboxError(f"{f}: {e}") from e
    w = ent.get(KEY) if isinstance(ent, dict) else None
    if w in (None, ""):
        return None
    if w != BWRAP:
        raise SandboxError(f"{f}: {KEY} {w!r}: want {BWRAP!r}")
    return BWRAP


def runner_exam() -> dict | None:
    p = os.environ.get("JH_EXAM")
    if not p or not Path(p).exists():
        return None
    try:
        return json.loads(Path(p).read_text())
    except (OSError, ValueError):
        return None


def on(exam: dict | None = None, exam_path: str | None = None) -> bool:
    return (mode(exam if exam is not None else runner_exam()) or override(exam_path)) == BWRAP


# Once per box per runner under the key (stage.lanes BoxOps._epsb_ok, in the background; the box sits out meanwhile):
# bubblewrap installed as night/gpu.py:413 does (no recommends, needrestart only lists), then one real sandbox start
# that drops to the box user. A box where this fails runs no lane of the job.
BOX_CHECK = r'''
if ! command -v bwrap >/dev/null; then
  timeout 300 sudo -n env DEBIAN_FRONTEND=noninteractive NEEDRESTART_MODE=l apt-get -y -q install --no-install-recommends bubblewrap >/dev/null 2>&1 \
    || echo "EPSB_WHY=apt-get install bubblewrap failed"
fi
U=$(id -u); G=$(id -g)
if command -v bwrap >/dev/null && timeout 60 sudo -n -- bwrap --die-with-parent --new-session --unshare-net --unshare-pid \
    --unshare-ipc --unshare-uts --proc /proc --dev /dev --ro-bind /usr /usr --symlink usr/bin /bin --symlink usr/lib /lib \
    --symlink usr/lib64 /lib64 --symlink usr/sbin /sbin -- /usr/bin/setpriv --reuid=$U --regid=$G --clear-groups \
    --inh-caps=-all --bounding-set=-all --no-new-privs -- /bin/sh -c 'test "$(id -u)" != 0 && test ! -e /home && echo EPSB_IN' \
    | grep -q EPSB_IN; then
  echo "EPSB_OK $(bwrap --version 2>/dev/null | head -1)"
else
  echo "EPSB_WHY=a test sandbox did not start (bwrap $(command -v bwrap || echo missing))"
fi
'''


BIN_DIR = "jh/epsb-bin"   # under the box user's home: content-addressed copies of this file, written by the lane script


def source_sha() -> str:
    import hashlib   # noqa: PLC0415
    return hashlib.sha256(Path(__file__).read_bytes()).hexdigest()[:16]


def bin_lines() -> tuple[str, str]:
    """(launch-script lines that put THIS file at ~/jh/epsb-bin/<sha16>.py if it is not there, the box path). The lane
    runs the sandbox from that copy, so it never depends on the box bundle (a running lineage pins its bundle to its
    start commit: JH_SRC_REF), and the bundle, its content id and what the episode imports stay as they are."""
    src = Path(__file__).read_text()
    sha = source_sha()
    if "\nJH_EPSB_EOF\n" in "\n" + src + "\n":
        raise SandboxError("the module text holds its own heredoc delimiter")
    path = f"$HOME/{BIN_DIR}/{sha}.py"
    lines = (f"mkdir -p $HOME/{BIN_DIR} && chmod 755 $HOME/{BIN_DIR}\n"
             f"if [ ! -f {path} ]; then\ncat > {path}.tmp.$$ <<'JH_EPSB_EOF'\n{src.rstrip(chr(10))}\nJH_EPSB_EOF\n"
             f"chmod 644 {path}.tmp.$$ && mv -f {path}.tmp.$$ {path}\nfi\n")
    return lines, path


def lane_env(name: str, l2_on: bool) -> str:
    """lane.sh's line under the key (single-quoted JSON: no shell expansion)."""
    if not NAME_RE.match(name or ""):
        raise SandboxError(f"lane name {name!r}")
    return f"export {CFG_ENV}='" + json.dumps({"v": 1, "lane": name, "l2": bool(l2_on)}, sort_keys=True) + "'\n"


# ------------------------------------------------------------------------------------------------ the argv (box side)
def episode_argv(argv) -> tuple[list[str], str, str, str] | None:
    """(timeout prefix, python, module, spec path) when argv is the batch's episode command, else None."""
    if not isinstance(argv, (list, tuple)) or len(argv) != 7:
        return None
    a = [str(x) for x in argv]
    if a[0] != "timeout" or not a[1].isdigit() or a[3] != "-m" or a[4] not in EPISODE_MODULES or a[5] != "--spec":
        return None
    return a[:2], a[2], a[4], a[6]


def dyn_argv(argv) -> tuple[str, str, str] | None:
    """(python, spec path, episode dir) when argv is tasks.kit.dynbatch's runner command
    `[python, -u, -m, tasks.kit.dyn.runner, --spec, EP/spec.json, --out, EP]`, else None."""
    if not isinstance(argv, (list, tuple)) or len(argv) != 8:
        return None
    a = [str(x) for x in argv]
    if a[1:4] != ["-u", "-m", DYN_RUNNER] or a[4] != "--spec" or a[6] != "--out":
        return None
    if os.path.basename(a[5]) != "spec.json" or os.path.dirname(a[5]) != a[7].rstrip("/"):
        return None
    return a[0], a[5], a[7]


def _real(p: str) -> str:
    return os.path.realpath(os.path.expanduser(p))


def _under(p: str, root: str) -> bool:
    return p == root or p.startswith(root.rstrip("/") + "/")


def runtime_dirs(python: str, env: dict, home: str) -> list[str]:
    """The python runtime the episode imports from: the interpreter's prefix + base prefix (as the running batch sees
    them; the episode is the same interpreter) and every PYTHONPATH / LD_LIBRARY_PATH dir outside ~/jh that exists.
    Real paths, de-duplicated, nested ones dropped."""
    out: list[str] = []
    cands = [sys.prefix, sys.base_prefix, os.path.dirname(_real(python)), os.path.dirname(python)]
    for var in ("PYTHONPATH", "LD_LIBRARY_PATH"):
        cands += [x for x in (env.get(var) or "").split(":") if x]
    try:   # a venv's interpreter home (uv: a symlinked dir beside the real install)
        for ln in Path(sys.prefix, "pyvenv.cfg").read_text().splitlines():
            if ln.split("=")[0].strip() == "home":
                cands.append(ln.split("=", 1)[1].strip())
    except OSError:
        pass
    p, seen = python, 0
    while os.path.islink(p) and seen < 20:   # every hop of the interpreter's symlink chain, as written
        p = os.path.join(os.path.dirname(p), os.readlink(p))
        cands.append(os.path.dirname(os.path.abspath(p)))
        seen += 1
    more = []
    for c in cands:   # a symlinked ancestor: bind its parent, so the link and its target both exist inside
        a = os.path.abspath(os.path.expanduser(c))
        while a not in ("/", home) and _under(a, home):
            if os.path.islink(a):
                more.append(os.path.dirname(a))
            a = os.path.dirname(a)
    cands += more
    jh = os.path.join(home, "jh")
    for c in cands:
        for p in {os.path.abspath(os.path.expanduser(c)), _real(c)}:
            if not os.path.isdir(p) or _under(p, jh) or p in ("/", home) or _under(p, "/usr"):
                continue
            out.append(p)
    out = sorted(set(out), key=len)
    keep: list[str] = []
    for p in out:
        if not any(_under(p, k) for k in keep):
            keep.append(p)
    return keep


def spec_extra(spec: dict, home: str) -> list[str]:
    """Harness / skill dirs (and files) the spec names under ~/jh/harness or ~/jh/skills, as real paths that exist."""
    roots = (os.path.join(home, "jh", "harness"), os.path.join(home, "jh", "skills"))
    found: set[str] = set()

    def walk(v):
        if isinstance(v, dict):
            for x in v.values():
                walk(x)
        elif isinstance(v, (list, tuple)):
            for x in v:
                walk(x)
        elif isinstance(v, str) and ("/jh/harness/" in v or "/jh/skills/" in v):
            p = _real(v.replace("$HOME", home))
            if any(_under(p, r) and p != r for r in roots) and os.path.exists(p):
                found.add(p)
    walk(spec)
    out: list[str] = []
    for p in sorted(found, key=len):
        if not any(_under(p, k) for k in out):
            out.append(p)
    return out


def plan_for(cfg: dict, argv: list[str], spec: dict, *, home: str | None = None, env: dict | None = None,
             lab: str | None = None, src: str | None = None, scratch: str, launcher: str | None = None) -> dict:
    """Everything the episode's sandbox binds, resolved on the box (raises SandboxError when a part is missing)."""
    ea = episode_argv(argv)
    if ea is None:
        raise SandboxError("not an episode command")
    _, python, module, spec_path = ea
    home = _real(home or "~")
    env = dict(os.environ if env is None else env)
    lane = str(cfg.get("lane") or "")
    if not NAME_RE.match(lane):
        raise SandboxError(f"lane {lane!r}")
    ep = _real(str(spec.get("out") or os.path.dirname(spec_path)))
    runs = os.path.join(home, "jh", "runs")
    rel = ep[len(runs) + 1:].split("/") if _under(ep, runs) else []
    if len(rel) < 3 or rel[1] != lane or _real(os.path.dirname(spec_path)) != ep:
        raise SandboxError(f"episode dir {ep} is not in this lane's run dir")
    if lab is None:   # the lab tree the batch runs in (learning/ is a namespace package: no learning.__file__)
        from learning.eval import batch as _lab_batch   # noqa: PLC0415
        lab = str(Path(_lab_batch.__file__).resolve().parents[2])
    if src is None:   # the box bundle the batch imports floor from (this file may be the lane's copy in ~/jh/epsb-bin)
        import importlib.util   # noqa: PLC0415
        fs = importlib.util.find_spec("floor")
        if fs is None or not fs.origin:
            raise SandboxError("no box bundle (floor) on the batch's path")
        src = str(Path(fs.origin).resolve().parents[1])
    lab, src = _real(lab), _real(src)
    if not (_under(lab, os.path.join(home, "jh", "lab")) and _under(src, os.path.join(home, "jh"))):
        raise SandboxError(f"lab {lab} / bundle {src} are not under ~/jh")
    gen = os.path.join(lab, "learning", "eval", "_gen")
    lib = None
    libmod = str(((spec.get("crystal") or {}).get("library")) or "")
    if libmod:
        top = libmod.split(".")[0]
        if not LIB_RE.match(top):
            raise SandboxError(f"library module {libmod!r} is not a jhlib package")
        lib = os.path.join(home, "jh", "libs", top)
        if not os.path.isdir(lib):
            raise SandboxError(f"library dir ~/jh/libs/{top} missing")
    cells = None
    td = env.get("JH_TASKS_DIRS") or ""
    if td:
        c = os.path.dirname(_real(td))
        if c != os.path.join(home, "jh", "cells", lane):
            raise SandboxError(f"JH_TASKS_DIRS {td} is not this lane's cell")
        if os.path.isdir(c):
            cells = c
    m = re.match(r"^ws://127\.0\.0\.1:(\d+)(/.*)?$", str(spec.get("target") or ""))
    if not m:
        raise SandboxError(f"server target {spec.get('target')!r}")
    port = int(m.group(1))
    fwd = {port: ["127.0.0.1", port]}
    hosts = ["localhost"]
    if cfg.get("l2"):
        fwd[TUNNEL_PORT] = ["127.0.0.1", TUNNEL_PORT]
        fwd[JEV_PORT] = [JEV_HOST, JEV_PORT]
        hosts += [GATEWAY_HOST, JEV_HOST]
    pydeps = os.path.join(home, "jh", "pydeps")
    launcher = _real(launcher or __file__)
    return {"home": home, "lane": lane, "launcher": launcher, "python": python, "module": module, "spec": spec_path, "ep": ep, "lab": lab,
            "gen": gen, "gen_own": os.path.join(gen, lane), "src": src, "lib": lib, "cells": cells,
            "pydeps": pydeps if os.path.isdir(pydeps) else None,
            "runtime": runtime_dirs(python, env, home), "extra": spec_extra(spec, home),
            "look": sorted(p for p in glob.glob(os.path.join(home, "jh", "look", "*.sock"))),
            "physx": f"/tmp/labrobots_physx_{port}.json", "port": port, "fwd": fwd, "hosts": hosts,
            "scratch": _real(scratch), "uid": os.getuid(), "gid": os.getgid(),
            "gpus": sorted(glob.glob("/dev/nvidia*")),
            "env": {k: v for k, v in env.items() if k not in DROP_ENV}}


def plan_dyn(cfg: dict, argv: list[str], spec: dict, *, home: str | None = None, env: dict | None = None,
             lab: str | None = None, src: str | None = None, scratch: str, launcher: str | None = None) -> dict:
    """A dynamics runner's sandbox plan (the module doc's L13 paragraph); the keys of plan_for, plus `kind` "dyn",
    `cmd` (the runner command inside) and `etc_extra`. Raises SandboxError when a part is missing or not allowed."""
    da = dyn_argv(argv)
    if da is None:
        raise SandboxError("not a dynamics runner command")
    python, spec_path, out = da
    home = _real(home or "~")
    env = dict(os.environ if env is None else env)
    lane = str(cfg.get("lane") or "")
    if not NAME_RE.match(lane):
        raise SandboxError(f"lane {lane!r}")
    if cfg.get("l2"):
        raise SandboxError("dynamics episodes run L2 off only: no help-on sandbox")
    dyn = (spec.get("params") or {}).get("dyn") if isinstance(spec.get("params"), dict) else None
    if spec.get("batch_module") != DYN_BATCH or not isinstance(dyn, dict):
        raise SandboxError("the spec is not a dynamics episode")
    ep = _real(out)
    runs = os.path.join(home, "jh", "runs")
    rel = ep[len(runs) + 1:].split("/") if _under(ep, runs) else []
    if len(rel) < 3 or rel[1] != lane or _real(os.path.dirname(spec_path)) != ep:
        raise SandboxError(f"episode dir {ep} is not in this lane's run dir")
    if lab is None:   # the runner's own choice (tasks.kit.dyn.runner lab_dir)
        if env.get("JH_DYN_LAB"):
            lab = env["JH_DYN_LAB"]
        elif os.path.isfile(os.path.join(os.getcwd(), "robots", "tools", "serve_lab.py")):
            lab = os.getcwd()
        else:
            lab = os.path.join(home, "jh", "lab", str(dyn.get("lab_commit") or ""))
    if src is None:
        import importlib.util   # noqa: PLC0415
        fs = importlib.util.find_spec("floor")
        if fs is None or not fs.origin:
            raise SandboxError("no box bundle (floor) on the batch's path")
        src = str(Path(fs.origin).resolve().parents[1])
    lab, src = _real(lab), _real(src)
    if not (_under(lab, os.path.join(home, "jh", "lab")) and lab != os.path.join(home, "jh", "lab")
            and _under(src, os.path.join(home, "jh")) and os.path.isdir(lab)):
        raise SandboxError(f"lab {lab} / bundle {src} are not under ~/jh")
    reflex = dyn.get("reflex") if isinstance(dyn.get("reflex"), dict) else {}
    source = str(reflex.get("source") or "")
    lib = None
    if source == "library":
        top = str(reflex.get("lib_prefix") or "")
        if not LIB_RE.match(top):
            raise SandboxError(f"reflex library {top!r} is not a jhlib package")
        lib = os.path.join(home, "jh", "libs", top)
        if not os.path.isdir(lib):
            raise SandboxError(f"library dir ~/jh/libs/{top} missing")
    elif source not in DYN_REFS:
        raise SandboxError(f"reflex source {source!r}: not run in a lane sandbox")
    cells = None
    td = env.get("JH_TASKS_DIRS") or ""
    if td:
        c = os.path.dirname(_real(td))
        if c != os.path.join(home, "jh", "cells", lane):
            raise SandboxError(f"JH_TASKS_DIRS {td} is not this lane's cell")
        if os.path.isdir(c):
            cells = c
    for k in ("JH_DYN_LIBS", "JH_DYN_LAB"):   # the runner reads these: only the paths bound here
        v = env.get(k)
        if v and _real(v) != (os.path.join(home, "jh", "libs") if k == "JH_DYN_LIBS" else lab):
            raise SandboxError(f"{k} {v} is not the sandbox's")
    gen = os.path.join(lab, "learning", "eval", "_gen")
    pydeps = os.path.join(home, "jh", "pydeps")
    launcher = _real(launcher or __file__)
    return {"kind": "dyn", "home": home, "lane": lane, "launcher": launcher, "python": python, "module": DYN_RUNNER,
            "spec": spec_path, "cmd": [python, "-u", "-m", DYN_RUNNER, "--spec", spec_path, "--out", out], "ep": ep,
            "lab": lab, "gen": gen, "gen_own": os.path.join(gen, lane), "src": src, "lib": lib, "cells": cells,
            "pydeps": pydeps if os.path.isdir(pydeps) else None,
            "runtime": runtime_dirs(python, env, home), "extra": spec_extra(spec, home), "look": [],
            "physx": None, "port": None, "fwd": {}, "hosts": ["localhost"], "etc_extra": list(DYN_ETC_DIRS),
            "scratch": _real(scratch), "uid": os.getuid(), "gid": os.getgid(),
            "gpus": sorted(glob.glob("/dev/nvidia*")),
            "env": {k: v for k, v in env.items() if k not in DROP_ENV}}


def stage_scratch(plan: dict) -> None:
    """The per-episode files bound into the sandbox: /etc/{passwd,group,hosts} and the relay socket dir."""
    s = Path(plan["scratch"])
    (s / "etc").mkdir(parents=True, exist_ok=True)
    (s / "net").mkdir(parents=True, exist_ok=True)
    os.chmod(s, 0o700)
    os.chmod(s / "net", 0o755)
    import pwd   # noqa: PLC0415
    try:
        name = pwd.getpwuid(plan["uid"]).pw_name
    except KeyError:
        name = "lane"
    (s / "etc" / "passwd").write_text(f"root:x:0:0:root:/root:/usr/sbin/nologin\n{name}:x:{plan['uid']}:{plan['gid']}::"
                                      f"{plan['home']}:/bin/bash\nnobody:x:65534:65534:nobody:/nonexistent:/usr/sbin/nologin\n")
    (s / "etc" / "group").write_text(f"root:x:0:\n{name}:x:{plan['gid']}:\nnogroup:x:65534:\n")
    (s / "etc" / "hosts").write_text("127.0.0.1 " + " ".join(plan["hosts"]) + "\n::1 localhost\n")


class _Mounts:
    """bwrap creates a missing parent of a bind destination as root 0700 (the episode could not walk through it): every
    such parent is made explicitly 0755 first, outside any earlier bind (those exist in the bound tree)."""

    def __init__(self, a: list[str], made: set[str]):
        self.a, self.made, self.bound = a, set(made), []

    def bind(self, op: str, src: str, dst: str) -> None:
        parts = dst.strip("/").split("/")[:-1]
        cur = ""
        for x in parts:
            cur += "/" + x
            if cur in self.made or any(_under(cur, b) for b in self.bound):
                continue
            self.a += ["--perms", "0755", "--dir", cur]
            self.made.add(cur)
        self.a += [op, src, dst]
        if op != "--ro-bind-try" or os.path.exists(src):
            self.bound.append(dst)


def sandbox_argv(plan: dict, prefix: list[str]) -> list[str]:
    """The episode command in bubblewrap (see the module doc). `prefix`: the batch's own `timeout T`."""
    H, s = plan["home"], plan["scratch"]
    a = [*prefix, "sudo", "-n", "--",
         "bwrap", "--die-with-parent", "--new-session", "--unshare-net", "--unshare-pid", "--unshare-ipc",
         "--unshare-uts", "--unshare-cgroup-try", "--hostname", "lane",
         "--proc", "/proc", "--dev", "/dev", "--perms", "1777", "--tmpfs", "/tmp", "--perms", "1777", "--tmpfs", "/dev/shm",
         "--perms", "0755", "--tmpfs", "/run", "--perms", "0755", "--tmpfs", "/var", "--perms", "0755", "--tmpfs", "/home",
         "--perms", "0755", "--tmpfs", "/opt", "--perms", "0755", "--tmpfs", "/mnt", "--perms", "0755", "--tmpfs", "/srv",
         "--perms", "0755", "--tmpfs", "/root", "--perms", "0755", "--dir", "/etc", "--perms", "0755", "--dir", "/sys",
         "--perms", "1777", "--dir", H,
         "--ro-bind", "/usr", "/usr", "--symlink", "usr/bin", "/bin", "--symlink", "usr/sbin", "/sbin",
         "--symlink", "usr/lib", "/lib"]
    if os.path.isdir("/usr/lib64"):
        a += ["--symlink", "usr/lib64", "/lib64"]
    m = _Mounts(a, {"/usr", "/tmp", "/dev", "/dev/shm", "/run", "/var", "/home", "/opt", "/mnt", "/srv", "/root",
                    "/etc", "/sys", "/proc", H})
    for d in SYS_RO:
        m.bind("--ro-bind-try", d, d)
    for f in (*ETC_FILES, *ETC_DIRS, *plan.get("etc_extra", ())):   # etc_extra: a dynamics plan only
        m.bind("--ro-bind-try", f"/etc/{f}", f"/etc/{f}")
    for n in ("passwd", "group", "hosts"):
        m.bind("--ro-bind", f"{s}/etc/{n}", f"/etc/{n}")
    for d in plan["runtime"]:
        m.bind("--ro-bind", d, d)
    for d in (plan["pydeps"], plan["src"], plan["lib"], plan["cells"], *plan["extra"]):
        if d:
            m.bind("--ro-bind", d, d)
    m.bind("--ro-bind", plan["lab"], plan["lab"])
    if os.path.isdir(plan["gen"]):
        a += ["--perms", "0755", "--tmpfs", plan["gen"]]
        if os.path.isdir(plan["gen_own"]):
            m.bind("--ro-bind", plan["gen_own"], plan["gen_own"])
    for p in plan["look"]:
        m.bind("--ro-bind", p, p)
    if not _under(plan["launcher"], plan["src"]):
        m.bind("--ro-bind", plan["launcher"], plan["launcher"])
    if plan["physx"]:   # None: a dynamics runner (its server is in-process)
        m.bind("--ro-bind-try", plan["physx"], plan["physx"])
    m.bind("--ro-bind", f"{s}/net", NET_DIR)
    for g in plan["gpus"]:
        m.bind("--dev-bind", g, g)
    m.bind("--bind", plan["ep"], plan["ep"])
    a += ["--clearenv"]
    for k, v in sorted(plan["env"].items()):
        a += ["--setenv", k, str(v)]
    fwd = ",".join(f"{p}" for p in sorted(plan["fwd"]))
    a += ["--chdir", plan["lab"], "--", plan["python"], plan["launcher"], "inside",
          str(plan["uid"]), str(plan["gid"]), fwd, "--", *_inner(plan)]
    return a


def _inner(plan: dict) -> list[str]:
    """The command the sandbox runs: a dynamics plan's runner command, else the batch's episode command."""
    return list(plan.get("cmd") or [plan["python"], "-m", plan["module"], "--spec", plan["spec"]])


def check_argv(argv: list[str], plan: dict) -> None:
    """Fail closed if the episode's sandbox would see anything but the runtime, the lab tree (its own _gen only), the
    bundle, one library, its own cell, a harness/skill the spec names, the look sockets and its physx file; write
    anywhere but its own episode dir; share the host network or pids; or keep root."""
    H = plan["home"]
    jh = os.path.join(H, "jh")
    if "bwrap" not in argv or "--clearenv" not in argv:
        raise SandboxError("not a bwrap argv")
    i, j = argv.index("bwrap"), argv.index("--clearenv")
    if argv[i - 3:i] != ["sudo", "-n", "--"]:
        raise SandboxError("bwrap must run through sudo -n")
    head = argv[i:j]
    for need in ("--unshare-net", "--unshare-pid", "--unshare-ipc", "--unshare-uts", "--die-with-parent", "--new-session"):
        if need not in head:
            raise SandboxError(f"the episode sandbox needs {need}")
    for bad in ("--share-net", "--cap-add", "--unshare-user", "--userns", "--as-pid-1", "--bind-try", "--dev-bind-try"):
        if bad in head:
            raise SandboxError(f"the episode sandbox may not use {bad}")
    if "--proc" not in head or head[head.index("--proc") + 1] != "/proc":
        raise SandboxError("the episode sandbox needs its own /proc")
    lib, cells = plan.get("lib"), plan.get("cells")
    if lib and not (LIB_RE.match(os.path.basename(lib)) and os.path.dirname(lib) == os.path.join(jh, "libs")):
        raise SandboxError(f"library {lib}")
    if cells and cells != os.path.join(jh, "cells", plan["lane"]):
        raise SandboxError(f"cell {cells} is not this lane's")
    ok_ro = {"/usr", plan["lab"], plan["src"], plan["gen_own"], f"{plan['scratch']}/net", plan["physx"]}
    la = plan["launcher"]
    if not (la == os.path.join(plan["src"], "floor", "epsandbox.py")
            or re.fullmatch(re.escape(os.path.join(jh, "epsb-bin")) + r"/[0-9a-f]{16}\.py", la)):
        raise SandboxError(f"launcher {la}")
    ok_ro.add(la)
    ok_ro |= {x for x in (lib, cells, plan.get("pydeps")) if x}
    ok_ro |= {f"{plan['scratch']}/etc/{n}" for n in ("passwd", "group", "hosts")}
    for d in plan["runtime"]:
        if _under(d, jh) or _under(H, d) or _under(d, "/data") or _under(d, "/root") or _under(d, "/proc") \
                or _under(d, "/dev") or _under(d, "/tmp") or d in ("/", "/home", "/etc", "/sys", "/var", "/run"):
            raise SandboxError(f"runtime dir {d} is not a runtime dir")
        ok_ro.add(d)
    for d in plan["extra"]:
        if not (_under(d, os.path.join(jh, "harness")) or _under(d, os.path.join(jh, "skills"))) \
                or d in (os.path.join(jh, "harness"), os.path.join(jh, "skills")):
            raise SandboxError(f"spec path {d} is not a harness or skill")
        ok_ro.add(d)
    for p in plan["look"]:
        if not (os.path.dirname(p) == os.path.join(jh, "look") and p.endswith(".sock")):
            raise SandboxError(f"look socket {p}")
        ok_ro.add(p)
    if not (_under(plan["lab"], os.path.join(jh, "lab")) and plan["gen_own"] == os.path.join(plan["gen"], plan["lane"])):
        raise SandboxError("lab tree")
    if not (_under(plan["src"], os.path.join(jh, "srcs")) or plan["src"] == os.path.join(jh, "src")):
        raise SandboxError(f"bundle {plan['src']} is not a box bundle")
    ep = plan["ep"]
    if not _under(ep, os.path.join(jh, "runs")) or ".." in ep.split("/"):
        raise SandboxError(f"episode dir {ep}")
    tmpfs_ok = {"/tmp", "/dev/shm", "/run", "/var", "/home", "/opt", "/mnt", "/srv", "/root", plan["gen"]}
    lab_seen = gen_masked = False
    rw = []
    k = i + 1
    while k < j:
        op = argv[k]
        if op in ("--ro-bind", "--ro-bind-try", "--bind", "--dev-bind"):
            src, dst = argv[k + 1], argv[k + 2]
            n = os.path.normpath(src)
            if ".." in src.split("/") or n != src.rstrip("/"):
                raise SandboxError(f"bind source {src} is not normal")
            if op == "--dev-bind":
                if not re.fullmatch(r"/dev/nvidia[\w-]*", n) or dst != n:
                    raise SandboxError(f"device {src}")
            elif op == "--bind":
                rw.append(n)
                if n != ep or dst != ep:
                    raise SandboxError(f"the episode sandbox would write to {src}")
            else:
                if n in SYS_RO or re.fullmatch(r"/etc/[\w.-]+", n):
                    pass
                elif n not in ok_ro:
                    raise SandboxError(f"the episode sandbox would see {src}")
                if n == plan["lab"]:
                    lab_seen = True
                if n == plan["gen_own"] and not gen_masked:
                    raise SandboxError("own _gen bound before the _gen mask")
                if dst != n and not (n.startswith(plan["scratch"] + "/") and dst in
                                     ("/etc/passwd", "/etc/group", "/etc/hosts", NET_DIR)):
                    raise SandboxError(f"bind {src} -> {dst}: host path must equal sandbox path")
            k += 3
        elif op == "--tmpfs":
            t = argv[k + 1]
            if t not in tmpfs_ok:
                raise SandboxError(f"tmpfs {t}")
            if t == plan["gen"]:
                if not lab_seen:
                    raise SandboxError("_gen mask before the lab bind")
                gen_masked = True
            k += 2
        elif op in ("--symlink", "--hostname", "--perms", "--proc", "--dev", "--dir", "--chdir"):
            k += 3 if op == "--symlink" else 2
        elif op.startswith("--"):
            k += 1
        else:
            raise SandboxError(f"unexpected argv item {op!r}")
    if os.path.isdir(plan["gen"]) and lab_seen and not gen_masked:
        raise SandboxError("the lab tree's _gen (other lanes' stages) is not masked")
    if rw != [ep]:
        raise SandboxError(f"read-write binds {rw}: want exactly the episode dir")
    tail = argv[j:]
    try:
        t = tail.index("inside")
    except ValueError:
        raise SandboxError("the episode must start through the sandbox launcher") from None
    uid = tail[t + 1]
    if not uid.isdigit() or int(uid) == 0 or not tail[t + 2].isdigit() or int(tail[t + 2]) == 0:
        raise SandboxError("the episode must drop root")
    if tail[t - 1] != plan["launcher"] or tail[t + 4] != "--" or tail[t + 5:] != _inner(plan):
        raise SandboxError("the sandboxed command is not the batch's episode command")
    if plan.get("kind") == "dyn":   # a dynamics runner: no forwarder, no help-on host, exactly the runner command
        if tail[t + 3] != "" or plan["fwd"] or plan["hosts"] != ["localhost"]:
            raise SandboxError("a dynamics sandbox has no network forwarder")
        da = dyn_argv(_inner(plan))
        if da is None or da[0] != plan["python"] or _real(da[2]) != plan["ep"]:
            raise SandboxError("the sandboxed command is not the dynamics runner")
    names = [tail[q + 1] for q in range(1, t) if tail[q] == "--setenv"]
    for bad in ("LD_PRELOAD", "LD_AUDIT"):
        if bad in names:
            raise SandboxError(f"env {bad}")


# ------------------------------------------------------------------------------------------------ relays (box side)
def _pipe(a: socket.socket, b: socket.socket) -> None:
    try:
        while True:
            d = a.recv(1 << 16)
            if not d:
                break
            b.sendall(d)
    except OSError:
        pass
    finally:
        for x in (a, b):
            try:
                x.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass


class Relay:
    """Outside the sandbox (the batch process): a unix socket per forwarded port -> exactly (host, port)."""

    def __init__(self, net_dir: str, fwd: dict):
        self.net_dir, self.fwd, self.socks, self.alive = net_dir, fwd, [], True

    def start(self) -> "Relay":
        for port, (host, tport) in sorted(self.fwd.items()):
            p = os.path.join(self.net_dir, f"{port}.sock")
            if os.path.exists(p):
                os.unlink(p)
            s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            s.bind(p)
            os.chmod(p, 0o666)
            s.listen(64)
            self.socks.append(s)
            threading.Thread(target=self._loop, args=(s, host, int(tport)), daemon=True).start()
        return self

    def _loop(self, s: socket.socket, host: str, port: int) -> None:
        while self.alive:
            try:
                c, _ = s.accept()
            except OSError:
                return
            threading.Thread(target=self._serve, args=(c, host, port), daemon=True).start()

    @staticmethod
    def _serve(c: socket.socket, host: str, port: int) -> None:
        try:
            u = socket.create_connection((host, port), timeout=30)
            u.settimeout(None)
            u.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except OSError:
            c.close()
            return
        threading.Thread(target=_pipe, args=(c, u), daemon=True).start()
        _pipe(u, c)
        c.close()
        u.close()

    def close(self) -> None:
        self.alive = False
        for s in self.socks:
            try:
                s.close()
            except OSError:
                pass


def inside(argv: list[str]) -> int:
    """In the sandbox, as root: listen on 127.0.0.1:<port> for each forwarded port, fork the forwarder (drops to UID),
    then exec setpriv -> the episode as UID without groups, capabilities or new privileges."""
    uid, gid, ports = int(argv[0]), int(argv[1]), [int(p) for p in argv[2].split(",") if p]
    if argv[3] != "--" or uid == 0 or gid == 0:
        print("epsandbox inside: bad arguments", file=sys.stderr)
        return 97
    cmd = argv[4:]
    lsn = []
    for p in ports:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind(("127.0.0.1", p))
        s.listen(64)
        lsn.append((p, s))
    if os.fork() == 0:
        try:
            os.setsid()
            os.setgroups([])
            os.setgid(gid)
            os.setuid(uid)

            def loop(p, s):
                while True:
                    c, _ = s.accept()
                    c.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                    threading.Thread(target=serve, args=(p, c), daemon=True).start()

            def serve(p, c):
                u = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                try:
                    u.connect(f"{NET_DIR}/{p}.sock")
                except OSError:
                    c.close()
                    return
                threading.Thread(target=_pipe, args=(c, u), daemon=True).start()
                _pipe(u, c)
                c.close()
                u.close()
            ts = [threading.Thread(target=loop, args=x, daemon=True) for x in lsn]
            for t in ts:
                t.start()
            for t in ts:
                t.join()
        finally:
            os._exit(0)
    for _, s in lsn:
        s.close()
    os.execv("/usr/bin/setpriv", ["setpriv", f"--reuid={uid}", f"--regid={gid}", "--clear-groups", "--inh-caps=-all",
                                  "--bounding-set=-all", "--no-new-privs", "--", *cmd])
    return 98


# ------------------------------------------------------------------------------------------------ the batch wrapper
_ORIG_RUN = subprocess.run
_STATE: dict = {"n": 0, "ready": None}


def preflight() -> str | None:
    """None when this box can start a sandbox (bwrap present, sudo -n works), else why not. Once per batch."""
    if _STATE["ready"] is None:
        why = None
        if not shutil.which("bwrap"):
            why = "bwrap is not installed"
        else:
            try:
                p = _ORIG_RUN(["sudo", "-n", "--", "true"], stdin=subprocess.DEVNULL, capture_output=True, timeout=30)
                if p.returncode != 0:
                    why = f"sudo -n refused (rc {p.returncode})"
            except (OSError, subprocess.TimeoutExpired) as e:
                why = f"sudo -n failed ({e!r})"
        _STATE["ready"] = why or ""
    return _STATE["ready"] or None


def _invalid(spec_path: str, spec: dict, why: str) -> None:
    row = {"task": spec.get("task"), "policy": spec.get("policy"), "seed": spec.get("seed"), "valid": False,
           "invalid_reason": f"{REASON}: {why}"[:500]}
    try:
        Path(os.path.dirname(spec_path), "result.json").write_text(json.dumps(row, indent=1, default=str))
    except OSError:
        pass


def run(argv, *a, **k):
    """subprocess.run, with the batch's episode command sandboxed (every other call passes through)."""
    ea = episode_argv(argv)
    if ea is None:
        return _ORIG_RUN(argv, *a, **k)
    prefix, _, _, spec_path = ea
    try:
        spec = json.loads(Path(spec_path).read_text())
    except (OSError, ValueError) as e:
        spec = {}
        _invalid(spec_path, spec, f"spec unreadable ({e!r})")
        return subprocess.CompletedProcess(argv, 1)
    why = preflight()
    if why:
        _invalid(spec_path, spec, why)
        return subprocess.CompletedProcess(argv, 1)
    _STATE["n"] += 1
    home = _real("~")
    scratch = os.path.join(home, "jh", "epsb", f"{os.getpid()}-{_STATE['n']}")
    relay = None
    try:
        cfg = json.loads(os.environ.get(CFG_ENV) or "{}")
        plan = plan_for(cfg, list(map(str, argv)), spec, env=k.get("env"), scratch=scratch)
        stage_scratch(plan)
        sb = sandbox_argv(plan, prefix)
        check_argv(sb, plan)
        relay = Relay(os.path.join(plan["scratch"], "net"), plan["fwd"]).start()
        Path(plan["ep"], "sandbox.json").write_text(json.dumps(
            {"sandbox": BWRAP, "lib": plan["lib"] and os.path.basename(plan["lib"]), "fwd": sorted(plan["fwd"]),
             "runtime": plan["runtime"], "extra": plan["extra"], "look": len(plan["look"]),
             "gpus": len(plan["gpus"])}, sort_keys=True))
    except Exception as e:  # noqa: BLE001 - a sandbox that cannot be built runs nothing
        if relay:
            relay.close()
        shutil.rmtree(scratch, ignore_errors=True)
        _invalid(spec_path, spec, f"{type(e).__name__}: {e}")
        return subprocess.CompletedProcess(argv, 1)
    try:
        res = _ORIG_RUN(sb, *a, **k)
    finally:
        relay.close()
        shutil.rmtree(scratch, ignore_errors=True)
    rp = Path(os.path.dirname(spec_path), "result.json")
    if not rp.exists():
        tail = ""
        try:
            tail = Path(os.path.dirname(spec_path), "episode.log").read_text(errors="replace")[-4000:]
        except OSError:
            pass
        bad = [x for x in tail.splitlines() if x.startswith(("bwrap:", "sudo:", "setpriv:", "epsandbox inside"))]
        if bad:
            _invalid(spec_path, spec, f"could not start ({bad[-1][:200]})")
    return res


_ORIG_POPEN = subprocess.Popen


def _dyn_timeout(spec: dict) -> int:
    """The batch's per-episode timeout (its --episode-timeout, else the spec's, else 1800), less the margin."""
    t = float(_STATE.get("dyn_timeout") or spec.get("episode_timeout_s") or 1800)
    return max(60, int(t) - DYN_MARGIN_S)


def _dyn_build(argv: list[str], env: dict | None):
    """-> (sandboxed argv, plan) for a runner command, or the reason it cannot be sandboxed (a str)."""
    _, spec_path, _ = dyn_argv(argv)
    try:
        spec = json.loads(Path(spec_path).read_text())
    except (OSError, ValueError) as e:
        return f"spec unreadable ({e!r})", {}
    why = preflight()
    if why:
        return why, spec
    _STATE["n"] += 1
    scratch = os.path.join(_real("~"), "jh", "epsb", f"{os.getpid()}-{_STATE['n']}")
    try:
        cfg = json.loads(os.environ.get(CFG_ENV) or "{}")
        plan = plan_dyn(cfg, argv, spec, env=env, scratch=scratch)
        stage_scratch(plan)
        sb = sandbox_argv(plan, ["timeout", "-k", str(DYN_KILL_AFTER_S), str(_dyn_timeout(spec))])
        check_argv(sb, plan)
        Path(plan["ep"], "sandbox.json").write_text(json.dumps(
            {"sandbox": BWRAP, "kind": "dynamics", "lib": plan["lib"] and os.path.basename(plan["lib"]), "fwd": [],
             "runtime": plan["runtime"], "extra": plan["extra"], "gpus": len(plan["gpus"]),
             "timeout_s": _dyn_timeout(spec)}, sort_keys=True))
    except Exception as e:  # noqa: BLE001 - a sandbox that cannot be built runs nothing
        shutil.rmtree(scratch, ignore_errors=True)
        return f"{type(e).__name__}: {e}", spec
    return (sb, plan), spec


class DynPopen(_ORIG_POPEN):
    """subprocess.Popen inside tasks.kit.dynbatch (L13): its runner command runs in bubblewrap; a runner that cannot be
    sandboxed gets an invalid result.json and nothing runs (`true` stands in, so the batch's wait sees rc 0 and reads
    that row); every other command passes through unchanged."""

    def __init__(self, args, *a, **k):
        self._epsb = None
        if dyn_argv(args) is None:
            super().__init__(args, *a, **k)
            return
        argv = [str(x) for x in args]
        spec_path = dyn_argv(argv)[1]
        built, spec = _dyn_build(argv, k.get("env"))
        if isinstance(built, str):
            _invalid(spec_path, spec, built)
            super().__init__(["true"], *a, **k)
            return
        sb, plan = built
        self._epsb = {"plan": plan, "spec_path": spec_path, "spec": spec}
        super().__init__(sb, *a, **k)

    def wait(self, timeout=None):
        rc = super().wait(timeout)
        self._epsb_done()
        return rc

    def _epsb_done(self) -> None:
        st, self._epsb = self._epsb, None
        if not st:
            return
        shutil.rmtree(st["plan"]["scratch"], ignore_errors=True)
        sp = st["spec_path"]
        if Path(os.path.dirname(sp), "result.json").exists():
            return
        tail = ""
        try:
            tail = Path(os.path.dirname(sp), "episode.log").read_text(errors="replace")[-4000:]
        except OSError:
            pass
        bad = [x for x in tail.splitlines() if x.startswith(("bwrap:", "sudo:", "setpriv:", "epsandbox inside"))]
        if bad:
            _invalid(sp, st["spec"], f"could not start ({bad[-1][:200]})")
        elif self.returncode == 124:
            _invalid(sp, st["spec"], f"episode timed out after {_dyn_timeout(st['spec'])} s in the sandbox")


def _arg(args: list[str], flag: str) -> str | None:
    return args[args.index(flag) + 1] if flag in args and args.index(flag) + 1 < len(args) else None


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args and args[0] == "inside":
        return inside(args[1:])
    # tasks.kit.wallbatch (exam episode_wall, L12 boundary): one of the four, run inside it, its cut episodes TIMED-OUT
    if not args or args[0] not in ("learning.eval.batch", "tasks.kit.batch", "veil.dressing.batch", "veil.lighting.batch",
                                   "tasks.kit.wallbatch", DYN_BATCH):
        print(f"floor.epsandbox: unknown batch module {args[:1]}", file=sys.stderr)
        return 2
    import runpy   # noqa: PLC0415
    if sys.path and os.path.realpath(sys.path[0] or ".") == os.path.dirname(_real(__file__)):
        sys.path[0] = os.getcwd()   # run as a file (the lane's copy): the inner batch sees sys.path as under -m
    if args[0] == DYN_BATCH:   # L13: the batch's runner command (subprocess.Popen) in the sandbox (DynPopen)
        to = _arg(args, "--episode-timeout")
        _STATE["dyn_timeout"] = float(to) if to not in (None, "", "None") else None
        subprocess.Popen = DynPopen
    else:
        subprocess.run = run
    sys.argv = [args[0], *args[1:]]
    runpy.run_module(args[0], run_name="__main__", alter_sys=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
