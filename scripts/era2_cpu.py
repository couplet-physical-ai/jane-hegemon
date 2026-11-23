#!/usr/bin/env python3
"""The shared Era-2 CPU box (D102): run a worker's NEW sweeps and test suites there instead of on the devbox.

    python3 scripts/era2_cpu.py run --worker era2-multi [--cores 8] [--sync PATH ...] [--back PATH ...] -- <command>
    python3 scripts/era2_cpu.py list

`run` (from your own worktree; it is the cwd on the box too):
1. books `--cores` (default 8, max 16) of the box's vCPU in /data/jane-hegemon/era2/cpu-runs.json (flock, atomic write;
   a run whose local pid is gone is dropped) and refuses a run that would take the box over its vCPU count;
2. rsyncs the worktree's tracked and untracked-not-ignored files (minus pack/exams/, runs/, secrets, render dirs and
   files > 200 MB) and every `--sync PATH` to the SAME absolute path on the box (so hard-coded paths in sweep scripts,
   /data/jane-hegemon/lab/<commit>, the orb venv and the lab venv resolve as on the devbox). Never --delete: nothing
   on the box is ever removed, and a path another worker synced first is refused;
3. runs the command under `sudo systemd-run --scope` (unit era2cpu-<worker>-<id>, CPUQuota = cores x 100 %,
   MemoryMax = 2 GiB x cores) with OMP/OPENBLAS/MKL/NUMEXPR_NUM_THREADS = cores, streams its output, and on any exit
   stops the scope, rsyncs every `--back PATH` home and releases the cores.

What may leave the devbox (the GPU boxes' boundary): your worktree, task dirs and sweep scripts, worker scratch
(/data/jane-hegemon/sealed/ft-validate/_<x>/, /data/jane-hegemon/scratch/), lab trees, the orb tree and the asset cache.
Refused: the Vault (vault*), sealed validation runs (sealed/ft-validate/<TID>/, P4a-control*) and every other sealed/
tree, runs/, pack/exams/, /data/jane-film, the live checkout, another worker's worktree, credentials.

The box: the running `jh-era2-cpu*` campaign box in fleet status.json (or `--box i-...`). The command is argv (no shell
on the box unless you pass `bash -c '...'`).
"""
from __future__ import annotations

import argparse
import contextlib
import fcntl
import fnmatch
import json
import os
import shlex
import signal
import subprocess
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
DATA = "/data/jane-hegemon"
CAMPAIGN_PREFIX = "jh-era2-cpu"
MAX_CORES = 16
MEM_PER_CORE_GB = 2
HARD_S = 12 * 3600
BOX_USER = "ubuntu"

ALLOW_ROOTS = (f"{DATA}/wt/", f"{DATA}/sealed/ft-validate/_", f"{DATA}/scratch/", f"{DATA}/lab/",
               f"{DATA}/orbsrc/orb/", f"{DATA}/cache/ft-assets/")
REFUSE_PARTS = ("vault", "jane-film")
REL_REFUSED = ("pack/exams/", "runs/")
SECRET_GLOBS = ("*.pem", "*.key", "id_rsa*", "id_ed25519*", ".env", ".env.*", "*credentials*", "*.token", ".netrc",
                ".pgpass", "known_hosts*")
EXCLUDES = (".git", "__pycache__", "renders", "frames", "*.mp4", "*.webm", "node_modules", ".venv")
MAX_SIZE = "200M"
LIVE = str(Path.home() / "src" / "jane-hegemon")


class Refused(Exception):
    pass


def now() -> float:
    return time.time()


def era2_dir() -> Path:
    return Path(os.environ.get("ERA2_DIR", f"{DATA}/era2"))


def runs_path() -> Path:
    return era2_dir() / "cpu-runs.json"


def status_path() -> Path:
    return Path(os.environ.get("FLEET_DIR", f"{DATA}/fleet")) / "status.json"


# ------------------------------------------------------------------------------------------------ paths
def refuse_reason(path: str, worktree: str, worker: str) -> str | None:
    """Why an absolute path may not leave the devbox (None = it may)."""
    p = os.path.normpath(path)
    low = p.lower()
    name = os.path.basename(p)
    if any(part in low for part in REFUSE_PARTS):
        return "the Vault / jane-film never leave the devbox"
    if any(fnmatch.fnmatch(name, g) for g in SECRET_GLOBS) or "/.aws" in p or "/.ssh" in p:
        return "credentials never leave the devbox"
    if p == LIVE or p.startswith(LIVE + "/"):
        return "the live checkout (sync your own worktree)"
    wt = os.path.normpath(worktree)
    if p == wt or p.startswith(wt + "/"):
        rel = os.path.relpath(p, wt)
        if any((rel + "/").startswith(r) for r in REL_REFUSED):
            return f"{rel}: lineage exams and runs stay on the devbox"
        return None
    if p.startswith(f"{DATA}/sealed/"):
        if not p.startswith(f"{DATA}/sealed/ft-validate/_"):
            return "sealed validation runs and sealed trees stay on the devbox (only worker scratch sealed/ft-validate/_<x>/)"
        return None
    if p.startswith(f"{DATA}/wt/"):
        return "another worktree (only your own: --worktree)"
    if p.startswith(f"{DATA}/runs") or p.startswith(f"{DATA}/pack"):
        return "lineage runs and exams stay on the devbox"
    if not any((p + "/").startswith(r) or p.startswith(r) for r in ALLOW_ROOTS):
        return f"not under an allowed root ({', '.join(ALLOW_ROOTS)} or your worktree)"
    return None


def resolve(path: str, worktree: str) -> str:
    return os.path.normpath(path if os.path.isabs(path) else os.path.join(worktree, path))


def owner_root(p: str, worktree: str) -> str | None:
    """The per-worker root a path belongs to (worktree, sealed/ft-validate/_x, scratch/x); shared trees -> None."""
    if p == worktree or p.startswith(worktree + "/"):
        return worktree
    for base in (f"{DATA}/sealed/ft-validate/", f"{DATA}/scratch/"):
        if p.startswith(base):
            return base + p[len(base):].split("/", 1)[0]
    return None


def tracked_files(worktree: str, git=None) -> list[str]:
    git = git or (lambda args: subprocess.run(["timeout", "60", "git", "-C", worktree, *args], capture_output=True,
                                              text=True, check=True, env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
                                              stdin=subprocess.DEVNULL).stdout)
    out = git(["ls-files", "-z", "--cached", "--others", "--exclude-standard"])
    keep = []
    for rel in sorted(set(f for f in out.split("\0") if f)):
        if refuse_reason(os.path.join(worktree, rel), worktree, "") is None:
            keep.append(rel)
    return keep


# ------------------------------------------------------------------------------------------------ state
def _pid_start(pid: int) -> str | None:
    try:
        return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[19]
    except (OSError, IndexError):
        return None


def alive(r: dict) -> bool:
    pid = r.get("pid")
    return bool(pid) and _pid_start(int(pid)) is not None and _pid_start(int(pid)) == r.get("pid_start")


@contextlib.contextmanager
def locked():
    d = era2_dir()
    d.mkdir(parents=True, exist_ok=True)
    p = runs_path()
    with open(str(p) + ".lock", "w") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        try:
            data = json.loads(p.read_text())
        except (FileNotFoundError, ValueError):
            data = {}
        t = now()
        data["runs"] = [r for r in data.get("runs", []) if alive(r) and t - r["start"] < HARD_S]
        data.setdefault("owners", {})
        yield data
        data["schema"] = "jane-hegemon.era2.cpu-runs/v1"
        data["ts"] = int(now())
        tmp = f"{p}.tmp.{os.getpid()}"
        with open(tmp, "w") as f:
            json.dump(data, f, indent=1, sort_keys=True)
            f.write("\n")
        os.replace(tmp, p)


def box_vcpu(box: dict) -> int:
    cap = (box.get("capacity") or {}).get("vcpu")
    if cap:
        return int(cap)
    with contextlib.suppress(Exception):
        sys.path.insert(0, str(REPO))
        from fleet import config
        return int(config.TYPES[box["type"]][0])
    return 0


def find_box(box_id: str | None) -> dict:
    try:
        st = json.loads(status_path().read_text())
    except (OSError, ValueError):
        st = {"boxes": []}
    cands = [b for b in st.get("boxes") or [] if str(b.get("campaign") or "").startswith(CAMPAIGN_PREFIX)
             and (box_id is None or box_id in (b.get("id"), b.get("name")))]
    if box_id and not cands:
        raise Refused(f"refused: {box_id} is not a {CAMPAIGN_PREFIX}* box in {status_path()}")
    run = [b for b in cands if b.get("state") == "running" and b.get("ip")]
    if not run:
        raise Refused(f"refused: no running {CAMPAIGN_PREFIX}* box in fleet status (stopped? the idle sweep stops it "
                      f"after 30 min unused: see era2/BOXES.md 'The shared CPU box')")
    return run[0]


def book(data: dict, box: dict, worker: str, cores: int, cmd: list[str], roots: list[str], pid: int) -> dict:
    if not 1 <= cores <= MAX_CORES:
        raise Refused(f"refused: --cores {cores}: 1..{MAX_CORES}")
    cap = box_vcpu(box)
    used = sum(r["cores"] for r in data["runs"] if r["box"] == box["id"])
    if used + cores > cap:
        raise Refused(f"refused: {box['id']} has {cap} vCPU, {used} booked; {cores} more would pass it (list shows who)")
    for root in roots:
        o = data["owners"].get(root)
        if o and o != worker:
            raise Refused(f"refused: {root} on the box belongs to {o}; never sync into another worker's directory")
    for root in roots:
        data["owners"][root] = worker
    rid = f"{int(now()) % 1000000:06d}{os.getpid() % 100:02d}"
    r = {"id": rid, "worker": worker, "box": box["id"], "cores": cores, "pid": pid, "pid_start": _pid_start(pid),
         "start": int(now()), "cmd": shlex.join(cmd)[:300], "unit": unit_name(worker, rid)}
    data["runs"].append(r)
    return r


def unit_name(worker: str, rid: str) -> str:
    w = "".join(c if c.isalnum() or c in "-_" else "_" for c in worker)
    return f"era2cpu-{w}-{rid}"


# ------------------------------------------------------------------------------------------------ remote
def remote_command(cmd: list[str], cwd: str, cores: int, unit: str, timeout_s: int) -> str:
    """The box-side command line: a systemd scope with the core and memory quota, thread pools sized to it."""
    envs = {"OMP_NUM_THREADS": cores, "OPENBLAS_NUM_THREADS": cores, "MKL_NUM_THREADS": cores,
            "NUMEXPR_NUM_THREADS": cores, "GIT_TERMINAL_PROMPT": 0, "HOME": f"/home/{BOX_USER}",
            "PATH": f"/home/{BOX_USER}/.local/bin:/usr/local/bin:/usr/bin:/bin", "ERA2_CPU_UNIT": unit}
    # The pid file makes the fleet's idle sweep count the run as our controller job (health.PROBE reads
    # ~/.jane-hegemon/jobs/*.pid): the box is never stopped under a running scope, whatever its CPU use.
    pidf = f"$HOME/.jane-hegemon/jobs/{unit}.pid"
    inner = (f'mkdir -p "$HOME/.jane-hegemon/jobs" && echo $$ > "{pidf}" && cd ' + shlex.quote(cwd) + " && exec "
             + shlex.join(cmd))
    return shlex.join(["sudo", "systemd-run", "--quiet", "--scope", f"--unit={unit}", f"--uid={BOX_USER}",
                       f"--gid={BOX_USER}", "-p", f"CPUQuota={cores * 100}%",
                       "-p", f"MemoryMax={cores * MEM_PER_CORE_GB}G", "-p", "MemorySwapMax=0", "--",
                       "env", *[f"{k}={v}" for k, v in envs.items()],
                       "timeout", str(timeout_s), "bash", "-c", inner])


def ssh_base(box: dict) -> list[str]:
    sys.path.insert(0, str(REPO))
    from fleet import health
    a = health.ssh_argv(box["ip"], box["id"], "true", 10)
    return a[2:-2]                         # ssh + options, without `timeout N` and the user@host / remote


def target(box: dict) -> str:
    return f"{BOX_USER}@{box['ip']}"


def _call(argv: list[str], timeout: int, **kw) -> int:
    return subprocess.run(["timeout", str(timeout), *argv], stdin=kw.pop("stdin", subprocess.DEVNULL),
                          env={**os.environ, "GIT_TERMINAL_PROMPT": "0"}, **kw).returncode


def rsync_up(box: dict, worktree: str, files: list[str], extra: list[str], call=_call) -> None:
    e = shlex.join(ssh_base(box))
    ex = [f"--exclude={x}" for x in EXCLUDES] + [f"--max-size={MAX_SIZE}"]
    call(["ssh", *ssh_base(box)[1:], target(box), "sudo mkdir -p " + shlex.quote(worktree) + " && sudo chown "
          + BOX_USER + " " + shlex.quote(worktree)], 60)
    rc = call(["rsync", "-a", "--from0", "--files-from=-", *ex, "-e", e, worktree + "/",
               f"{target(box)}:{worktree}/"], 1800, input=("\0".join(files)).encode(), stdin=None)
    if rc != 0:
        raise Refused(f"rsync of the worktree failed (rc {rc})")
    for p in extra:
        rc = call(["rsync", "-aR", *ex, "-e", e, p, f"{target(box)}:/"], 1800)
        if rc != 0:
            raise Refused(f"rsync of {p} failed (rc {rc})")


def rsync_back(box: dict, paths: list[str], call=_call) -> None:
    e = shlex.join(ssh_base(box))
    for p in paths:
        os.makedirs(os.path.dirname(p), exist_ok=True)
        src = f"{target(box)}:{p}" + ("/" if not p.endswith("/") else "")
        rc = call(["rsync", "-a", "-e", e, src, p.rstrip("/") + "/"], 1800)
        if rc != 0:                         # a file, not a dir
            rc = call(["rsync", "-a", "-e", e, f"{target(box)}:{p}", p], 1800)
        print(f"back: {p} rc={rc}", flush=True)


# ------------------------------------------------------------------------------------------------ commands
def check_paths(paths: list[str], worktree: str, worker: str, what: str) -> list[str]:
    out = []
    for raw in paths:
        p = resolve(raw, worktree)
        why = refuse_reason(p, worktree, worker)
        if why:
            raise Refused(f"refused: {what} {raw}: {why}")
        out.append(p)
    return out


def worktree_of(a) -> str:
    wt = os.path.normpath(os.path.abspath(a.worktree or os.getcwd()))
    with contextlib.suppress(Exception):
        wt = subprocess.run(["timeout", "30", "git", "-C", wt, "rev-parse", "--show-toplevel"], capture_output=True,
                            text=True, check=True, stdin=subprocess.DEVNULL).stdout.strip() or wt
    if wt == LIVE or wt.startswith(LIVE + "/"):
        raise Refused("refused: run from your own worktree (/data/jane-hegemon/wt/<you>), never the live checkout")
    if not wt.startswith(f"{DATA}/wt/"):
        raise Refused(f"refused: {wt} is not a worktree under {DATA}/wt/")
    return wt


def cmd_run(a, call=_call, popen=subprocess.Popen) -> int:
    cmd = list(a.cmd)
    if cmd and cmd[0] == "--":
        cmd = cmd[1:]
    if not cmd:
        raise Refused("refused: run needs a command after --")
    wt = worktree_of(a)
    extra = check_paths(a.sync or [], wt, a.worker, "--sync")
    back = check_paths(a.back or [], wt, a.worker, "--back")
    for p in back:
        if owner_root(p, wt) is None:
            raise Refused(f"refused: --back {p}: only into your worktree or your own scratch")
    box = find_box(a.box)
    roots = sorted({r for r in (owner_root(p, wt) for p in [wt, *extra, *back]) if r})
    with locked() as data:
        r = book(data, box, a.worker, a.cores, cmd, roots, os.getpid())
    print(f"era2_cpu: {r['id']} {a.worker} {a.cores} cores on {box['id']} ({box.get('type')}), unit {r['unit']}",
          flush=True)
    rc = 1
    child = None

    def forward(sig, _frm):
        raise KeyboardInterrupt

    old = {s: signal.signal(s, forward) for s in (signal.SIGTERM, signal.SIGHUP)}
    try:
        files = tracked_files(wt) if not a.no_tree else []
        t0 = now()
        rsync_up(box, wt, files, extra, call=call)
        print(f"era2_cpu: synced {len(files)} files + {len(extra)} paths in {now() - t0:.0f} s", flush=True)
        remote = remote_command(cmd, os.path.normpath(os.path.abspath(a.cwd)) if a.cwd else os.getcwd(), a.cores,
                                r["unit"], a.timeout)
        child = popen(["timeout", str(a.timeout + 120), *ssh_base(box), target(box), remote],
                      stdin=subprocess.DEVNULL, env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
        rc = child.wait()
    except KeyboardInterrupt:
        rc = 130
    finally:
        for s, h in old.items():
            signal.signal(s, h)
        if child is not None and child.poll() is None:
            with contextlib.suppress(Exception):
                child.terminate()
                child.wait(timeout=30)
        call(["ssh", *ssh_base(box)[1:], target(box), f"sudo systemctl stop {r['unit']}.scope 2>/dev/null; rm -f ~/.jane-hegemon/jobs/{r['unit']}.pid; true"], 60)
        if back:
            rsync_back(box, back, call=call)
        with locked() as data:
            data["runs"] = [x for x in data["runs"] if x["id"] != r["id"]]
        print(f"era2_cpu: released {r['id']} (command exit {rc})", flush=True)
    return rc


def cmd_list(a, call=_call) -> int:
    with locked() as data:
        runs = list(data["runs"])
    try:
        box = find_box(a.box)
    except Refused as e:
        print(e)
        box = None
    if box:
        used = sum(r["cores"] for r in runs if r["box"] == box["id"])
        print(f"{box['id']} {box.get('type')} {box.get('region')} {box['ip']}: {box_vcpu(box)} vCPU, {used} booked, "
              f"{box_vcpu(box) - used} free")
        if not a.no_ssh:
            call(["ssh", *ssh_base(box)[1:], target(box),
                  "cat /proc/loadavg; free -g | sed -n 2p; df -h / | tail -1; "
                  "systemctl list-units --type=scope --no-legend 'era2cpu-*' | awk '{print $1}'"], 40)
    for r in runs:
        print(f"  {r['id']} {r['worker']:<18} {r['cores']:>2} cores  since {time.strftime('%H:%MZ', time.gmtime(r['start']))}"
              f"  {r['cmd'][:90]}")
    if not runs:
        print("  (no runs)")
    return 0


def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="era2_cpu.py", description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="op", required=True)
    r = sub.add_parser("run", help="sync your worktree, run a command in a capped scope on the CPU box, sync results back")
    r.add_argument("--worker", required=True)
    r.add_argument("--cores", type=int, default=8)
    r.add_argument("--sync", action="append", default=[], help="extra path to copy (relative to your worktree or absolute)")
    r.add_argument("--back", action="append", default=[], help="path to copy back when the command ends")
    r.add_argument("--box", default=None)
    r.add_argument("--worktree", default=None, help="default: the git toplevel of the cwd")
    r.add_argument("--cwd", default=None, help="the command's cwd on the box (default: the current directory)")
    r.add_argument("--timeout", type=int, default=3 * 3600)
    r.add_argument("--no-tree", action="store_true", help="do not sync the worktree (only --sync paths)")
    r.add_argument("cmd", nargs=argparse.REMAINDER)
    li = sub.add_parser("list", help="who runs what, cores booked, the box's load")
    li.add_argument("--box", default=None)
    li.add_argument("--no-ssh", action="store_true")
    return ap


def main(argv: list[str] | None = None) -> int:
    a = parser().parse_args(argv)
    try:
        return cmd_run(a) if a.op == "run" else cmd_list(a)
    except Refused as e:
        print(e, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
