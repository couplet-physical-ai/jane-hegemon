"""Prepare one of OUR fleet boxes (or an opted-in guest) for lanes, and the small ssh/rsync layer the lane runner uses.

    python -m stage prepare --box i-...  [--lab-commit cb81121] [--src-dir DIR] [--wait-hydrate] [--jev-check]

Box layout (user ubuntu, everything under ~/jh; nothing else on the box is touched):

    ~/jh/lab/<commit>/      physical-ai-lab at the pinned commit (git archive: LFS assets smudged, the openyam-bench
                            submodule at its gitlink, ResNet-18 weights for learning.novel.judges, REVISION.json)
    ~/jh/srcs/<content>/    our bundle: floor/ veil/ jane/{AGENT.md, skills/realtime/SKILL.md, settings.json}, one
                            dir per content version (IMPORTS.json = its import check, written last = complete). The
                            old single ~/jh/src belongs to runners from before Nov 17 21:30Z (lineage 2): never touched
    ~/jh/libs/jhlib_<sha8>/ library packages (install_library), ~/jh/harness/<sha8>/ candidate harnesses
    ~/jh/pydeps/            pip deps the Isaac venv lacks (uv pip --target)
    ~/jh/runs/<job>/<lane>/ lane batch run dirs;   ~/jane-lanes/<lane>/{pid,progress}: the fleet's view of our lanes
    ~/jh/READY.json         what prepare verified (lab commit, src commit, imports, gpu, hydrated)

The lab tree is built on the devbox from ~/src/physical-ai-lab (read only: `git archive`, never a checkout or a
write there) into /data/jane-hegemon/lab/<commit>/ (the same tree stage/exam.py compiles plans with), then rsynced.

Secrets: the Jev key (Secrets Manager exo-ani/jev-gate, as learning/novel/box.sh key_to_box) and the gateway key
(`phi auth token`) are piped over ssh STDIN into /dev/shm/jh_env_<name> (umask 077) right before an L2-on lane
starts; the lane sources and deletes it. Never argv, disk, a log or git. L2-off lanes get no key at all.

Every ssh: fleet.health.ssh_argv (BatchMode, ConnectTimeout=10, ServerAliveInterval=15, pinned host key per instance
id, a remote `timeout N` and a local `timeout N+15`); every rsync/git/aws/phi call has a `timeout`.
"""
from __future__ import annotations

import contextlib
import fcntl
import hashlib
import json
import os
import shlex
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from fleet import config as fconfig
from fleet import health
from fleet import state as fstate

from . import exam

REPO = Path(__file__).resolve().parents[1]
LAB_SRC = Path(os.environ.get("JH_LAB_SRC", str(Path.home() / "src/physical-ai-lab")))
OYB_SRC = Path(os.environ.get("JH_OYB_SRC", str(Path.home() / "src/openyam-bench")))
R18 = Path(os.environ.get("JH_R18", str(Path.home() / ".cache/torch/hub/checkpoints/resnet18-f37072fd.pth")))
GATEWAY_URL = os.environ.get("JH_GATEWAY_URL", "https://llm.dev.exowatt.com")
CHAT_PATH = "/v1/chat/completions"


def chat_url(base: str) -> str:
    """floor's Gateway POSTs to JH_GATEWAY_URL verbatim, so lanes get the full chat-completions endpoint. (Nov 17: the
    bare tunnel base https://llm.dev.exowatt.com:18443 went out instead; every Jane realtime call got 405 and floor
    failed open to Jev for the first hour of lineage 1.)"""
    b = str(base).rstrip("/")
    return b if b.endswith(CHAT_PATH) else b + CHAT_PATH
LAB_EXCLUDE = ("renders", "orb", "droid", "demo/runs", "demo/videos", "demo/episodes", "demo/results/loop", "scan/raw",
               "learning/eval/runs", "learning/eval/_gen", "learning/data/_gen")
SRC_PATHS = ("floor", "veil", "jane/AGENT.md", "jane/skills/realtime", "jane/settings.json",
             # D61: floor/vlmnet.py's prompt / letters (stdlib only). Without it a lane's look skill never loads
             # ("'NoneType' object has no attribute 'LETTERS'", found by the D67 smoke, Nov 19)
             "vlm/__init__.py", "vlm/key.py")
# The first-time task kit's code (tasks/kit: registration, stage writer, routine, referee) is in every bundle; a task's
# package (tasks/<TID>) only when the runner's exam allows it (bundle_task_dirs: stage.firsttime.bundle_tids).
KIT_PATHS = ("tasks/__init__.py", "tasks/kit")
# Content-addressed bundles (Nov 17 dress rehearsal of lineage 3): every runner process dispatches the bundle of
# origin/main at its start (want_src). With one ~/jh/src per box, two runners started at different mains (lineage 2's
# rounds at c5baecb11, a newer smoke / lineage at another content; lineage 2's final next to lineage 3's start) re-synced
# it under each other's live lanes in turn (rsync --delete; an episode could import the other runner's floor/veil).
# Now each content version has its own dir ~/jh/srcs/<content>/, written once and import-checked there; a lane puts
# exactly its runner's bundle on PYTHONPATH. Runners from before this change keep using ~/jh/src, which this code
# never writes.
PYDEPS = ("av", "mcap", "mcap-ros2-support", "pyarrow", "lz4", "zstandard", "pytest")
HOME = "~/jh"
SRCS = f"{HOME}/srcs"
# Hook modules from our bundle that only some jobs load (D36): a lineage-3+ exam with "escalation_triggers":
# ["repeat_family"] swaps floor.hook for floor.escalation in every cell (stage/round.py exam_hooks). Every box imports
# them in its check (prepare, and again after each bundle sync); the box-wide `ready` ignores them, and a job whose
# cells load one gets a box only when it imported there at the box's current bundle (job_import_problem). So a broken
# floor.escalation fails a lineage-3 job's pre-flight, never mid-shift, and never marks a box unready for a job
# (lineage 2) that does not load it.
# floor.vla (D59): the hand skill hook, only under the exam key `vla` (stage/vlaspec.py); floor.vlm (D61): the look
# skill hook, only under the exam key `vlm` with a look skill (stage/vlmspec.py).
JOB_MODS = ("floor.escalation", "floor.liberrors", "floor.vla", "floor.vlm")
BUNDLE_MODS = ("veil.core", "floor.hook", *JOB_MODS)   # what a bundle sync re-imports (the lab tree did not change)


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%SZ', time.gmtime())}] {msg}", file=sys.stderr, flush=True)


def run(cmd: list[str], timeout: int, cwd=None, input=None, env=None, check=True) -> subprocess.CompletedProcess:
    """A bounded local command (argv list, `timeout` prepended, stdin closed unless input is given)."""
    p = subprocess.run(["timeout", str(timeout), *cmd], cwd=cwd, input=input, capture_output=True, text=input is None
                       or isinstance(input, str), env={**os.environ, "GIT_TERMINAL_PROMPT": "0", **(env or {})},
                       stdin=None if input is not None else subprocess.DEVNULL, timeout=timeout + 30)
    if check and p.returncode != 0:
        err = p.stderr if isinstance(p.stderr, str) else (p.stderr or b"").decode(errors="replace")
        raise RuntimeError(f"{cmd[0]} {' '.join(cmd[1:3])}… rc={p.returncode}: {err[-600:]}")
    return p


# ------------------------------------------------------------------------------------------------ boxes
@dataclass
class Box:
    id: str
    ip: str
    name: str = ""
    region: str = ""
    type: str = ""
    role: str = "own"              # own | guest
    user: str = fconfig.BOX_USER
    key: str | None = None
    usd_h: float | None = None
    extra: dict = field(default_factory=dict)

    @property
    def kh_name(self) -> str:
        return self.id if self.role == "own" else "guest-" + self.name

    def argv(self, remote: str, timeout: int) -> list[str]:
        return health.ssh_argv(self.ip, self.kh_name, remote, timeout, self.user, self.key)

    def ssh_cmd(self) -> str:
        """`ssh …` for rsync -e (the same options and pinned host key as every other ssh to this box)."""
        a = self.argv("true", 10)
        return shlex.join(a[2:-2])

    def target(self) -> str:
        return f"{self.user}@{self.ip}"


_ssh_runner = None   # tests: set_ssh_runner(fn(box, remote, timeout, stdin) -> (rc, out, err))
_rsync_runner = None  # tests: set_rsync_runner(fn(argv, timeout) -> rc)


def set_ssh_runner(fn) -> None:
    global _ssh_runner
    _ssh_runner = fn


def set_rsync_runner(fn) -> None:
    global _rsync_runner
    _rsync_runner = fn


def ssh(box: Box, remote: str, timeout: int = 60, stdin: str | None = None) -> tuple[int, str, str]:
    if _ssh_runner is not None:
        return _ssh_runner(box, remote, timeout, stdin)
    argv = box.argv(remote, timeout)
    try:
        p = subprocess.run(argv, input=stdin, capture_output=True, text=True, timeout=timeout + 30,
                           stdin=None if stdin is not None else subprocess.DEVNULL,
                           env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
    except subprocess.TimeoutExpired:
        return 124, "", "local timeout"
    return p.returncode, p.stdout, p.stderr


def bash(box: Box, script: str, timeout: int = 60) -> tuple[int, str, str]:
    """Run a bash script on the box (the script travels on stdin; the remote command line is just `bash -s`)."""
    return ssh(box, "bash -s", timeout, stdin=script)


def rsync(box: Box, src: str, dest: str, timeout: int = 900, down: bool = False, extra: list[str] | None = None) -> int:
    """rsync to (or with down=True, from) the box; bounded; the fleet's ssh options."""
    remote = f"{box.target()}:{dest if not down else src}"
    argv = ["timeout", str(timeout), "rsync", "-a", "--partial", "--timeout=120", *(extra or []), "-e", box.ssh_cmd()]
    argv += [remote, dest] if down else [src, remote]
    if _rsync_runner is not None:
        return _rsync_runner(argv, timeout)
    try:
        p = subprocess.run(argv, capture_output=True, text=True, timeout=timeout + 30, stdin=subprocess.DEVNULL,
                           env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
    except subprocess.TimeoutExpired:
        return 124
    if p.returncode not in (0, 24):   # 24: some source files vanished (a live run dir): fine
        log(f"rsync {box.name or box.id} rc={p.returncode}: {(p.stderr or '')[-300:]}")
    return 0 if p.returncode == 24 else p.returncode


def own_box(box_id: str, st: dict | None = None) -> Box:
    """One of OUR boxes: recorded in the fleet state file, active and running with an ip. Anything else is refused."""
    st = st if st is not None else fstate.load()
    rec = (st.get("boxes") or {}).get(box_id)
    if not rec:
        raise SystemExit(f"refused: {box_id} is not in the fleet state file (only boxes the controller launched)")
    if not rec.get("active", True) or rec.get("state") != "running" or not rec.get("ip"):
        raise SystemExit(f"refused: {box_id} is not running (state {rec.get('state')}, ip {rec.get('ip')})")
    return Box(id=box_id, ip=rec["ip"], name=rec.get("name") or box_id, region=rec.get("region", ""),
               type=rec.get("type", ""), usd_h=rec.get("usd_h"), extra={"campaign": rec.get("campaign")})


def guest_box(name: str) -> Box:
    g = fconfig.guest(name)
    if not g:
        raise SystemExit(f"refused: {name} is not in the guest pool")
    return Box(id=g.get("id") or name, ip=g["host"], name=name, region=g.get("region", ""), role="guest",
               user=g.get("user") or fconfig.BOX_USER, key=g.get("key"), usd_h=0.0)


def resolve(ident: str) -> Box:
    return own_box(ident) if ident.startswith("i-") else guest_box(ident)


# ------------------------------------------------------------------------------------------------ the lab tree
def lab_full_sha(commit: str) -> str:
    return run(["git", "-C", str(LAB_SRC), "rev-parse", "--verify", f"{commit}^{{commit}}"], 30).stdout.strip()


def build_lab(commit: str | None = None, out: Path | None = None) -> Path:
    """/data/jane-hegemon/lab/<commit>/ = physical-ai-lab at <commit> (read-only `git archive` from LAB_SRC; LFS
    assets smudged), the openyam-bench submodule at its gitlink (from OYB_SRC), the ResNet-18 weights the r1 hand
    judge loads, and REVISION.json. Idempotent (a finished tree carries .jh-snapshot.json)."""
    commit = commit or exam.lab_commit()
    out = Path(out) if out else exam.lab_dir(commit)
    if (out / ".jh-snapshot.json").exists():
        return out
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out.parent / f".{out.name}.lock", "a") as lk:   # concurrent prepares build it once
        fcntl.flock(lk, fcntl.LOCK_EX)
        if (out / ".jh-snapshot.json").exists():
            return out
        return _build_lab(commit, out)


def _build_lab(commit: str, out: Path) -> Path:
    full = lab_full_sha(commit)
    tmp = out.with_name(out.name + f".tmp-{os.getpid()}")
    if tmp.exists():
        shutil.rmtree(tmp)
    tmp.mkdir(parents=True)
    tar = tmp.with_suffix(".tar")
    pathspec = ["--", "."] + [f":(exclude){x}" for x in LAB_EXCLUDE]
    log(f"lab {commit}: git archive {full[:12]} (LFS smudged) -> {out}")
    with open(tar, "wb") as f:
        p = subprocess.run(["timeout", "900", "git", "-C", str(LAB_SRC), "archive", "--format=tar", full, *pathspec],
                           stdout=f, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL, timeout=930,
                           env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
    if p.returncode != 0:
        raise RuntimeError(f"git archive failed: {p.stderr.decode(errors='replace')[-400:]}")
    with tarfile.open(tar) as t:
        t.extractall(tmp, filter="data")
    tar.unlink()
    pointers = [str(x.relative_to(tmp)) for x in tmp.rglob("*") if x.is_file() and x.stat().st_size < 400
                and x.read_bytes()[:40].startswith(b"version https://git-lfs")]
    if pointers:
        raise RuntimeError(f"lab {commit}: {len(pointers)} LFS pointer files (assets missing locally), e.g. {pointers[:3]}")
    sub = run(["git", "-C", str(LAB_SRC), "ls-tree", full, "robots/vendor/openyam-bench"], 30).stdout.split()
    oyb = sub[2] if len(sub) >= 3 and sub[1] == "commit" else None
    if oyb:
        dest = tmp / "robots" / "vendor" / "openyam-bench"
        dest.mkdir(parents=True, exist_ok=True)
        st = tmp.with_suffix(".oyb.tar")
        with open(st, "wb") as f:
            p = subprocess.run(["timeout", "300", "git", "-C", str(OYB_SRC), "archive", "--format=tar", oyb], stdout=f,
                               stderr=subprocess.PIPE, stdin=subprocess.DEVNULL, timeout=330)
        if p.returncode != 0:
            raise RuntimeError(f"openyam-bench {oyb[:12]} not in {OYB_SRC}: {p.stderr.decode(errors='replace')[-300:]}")
        with tarfile.open(st) as t:
            t.extractall(dest, filter="data")
        st.unlink()
    models = tmp / "learning" / "novel" / "models"
    if R18.exists():
        digest = hashlib.sha256(R18.read_bytes()).hexdigest()
        if not digest.startswith("f37072fd"):
            raise RuntimeError(f"{R18}: sha256 {digest[:8]} is not the torchvision IMAGENET1K_V1 resnet18 (f37072fd)")
        models.mkdir(parents=True, exist_ok=True)
        shutil.copy2(R18, models / R18.name)
    else:
        log(f"WARNING: {R18} missing: the r1 hand judge cannot load on the box")
    rev = {"repo_commit": full, "assets_dirty": False, "openyam_bench_commit": oyb, "source": "git archive (jane-hegemon stage)"}
    (tmp / "REVISION.json").write_text(json.dumps(rev) + "\n")
    (tmp / ".jh-snapshot.json").write_text(json.dumps({**rev, "commit": commit, "built": int(time.time()),
                                                        "excluded": list(LAB_EXCLUDE)}) + "\n")
    if out.exists():
        shutil.rmtree(out)
    tmp.rename(out)
    log(f"lab {commit}: ready at {out}")
    return out


def bundle_task_dirs() -> dict:
    """{TID: package dir} the runner's bundle carries: task_package_dirs(), or none under the exam key
    `task_packages: per_cell` (D108 rule 7, lineage 10+: each lane gets its own cells' package, stage/cellpkg.py)."""
    from . import cellpkg as CP   # noqa: PLC0415
    if CP.on():
        return {}
    return task_package_dirs()


def task_package_dirs() -> dict:
    """{TID: package dir} a box may receive: stage.firsttime.bundle_tids of the runner's exam (JH_EXAM; a
    Vault-released held-out package from JH_RUN_DIR/heldout/tasks). Never the whole tasks/ dir. {} without a first_time
    block (lineages 1-2, lineage 3 before Hegemon adds the block) or without stage.firsttime."""
    p = os.environ.get("JH_EXAM")
    if not p or not Path(p).exists():
        return {}
    try:
        from . import firsttime as FT
    except ImportError:
        return {}
    run_dir = os.environ.get("JH_RUN_DIR")
    return dict(FT.bundle_tids(json.loads(Path(p).read_text()), Path(run_dir) if run_dir else None))


def build_src(ref: str = "origin/main", src_dir: Path | None = None, out: Path | None = None) -> tuple[Path, str]:
    """Our bundle (floor/ veil/ jane/{AGENT.md, skills/realtime, settings.json}, the task kit tasks/kit and the task
    packages the exam allows, bundle_task_dirs) from this repo at REF (git archive, read-only), or from SRC_DIR as is (a
    worktree under test). Returns (dir, version)."""
    if out is None:   # a private dir per invocation (concurrent prepares never share it); the caller removes it
        base = Path(os.environ.get("JH_STAGE_DIR", "/data/jane-hegemon/stage")) / "src"
        base.mkdir(parents=True, exist_ok=True)
        out = Path(tempfile.mkdtemp(prefix=(ref.replace("/", "_") if not src_dir else "dir") + "-", dir=base))
    else:
        out = Path(out)
        if out.exists():
            shutil.rmtree(out)
        out.mkdir(parents=True)
    tdirs = bundle_task_dirs()
    in_repo = {t: f"tasks/{t}" for t, d in tdirs.items() if Path(d).resolve() == (REPO / "tasks" / t).resolve()}
    outside = {t: Path(d) for t, d in tdirs.items() if t not in in_repo}
    paths = (*SRC_PATHS, *KIT_PATHS, *sorted(in_repo.values()))
    from . import cellpkg as CP   # noqa: PLC0415
    # D108 rule 7 (exam task_packages): the kit's tests (a fixture task package, ids in test data) and authoring notes
    # (*.md) stay off the box; without the key the bundle is exactly as before
    kit_lean = CP.on()
    if src_dir:
        src_dir = Path(src_dir)
        for rel in paths:
            s = src_dir / rel
            if s.is_dir():
                shutil.copytree(s, out / rel, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "tests", "build",
                                                                           ".orb", "orb.state.json",
                                                                           *(("*.md",) if kit_lean and rel.startswith("tasks/") else ())))
            elif s.is_file():
                (out / rel).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(s, out / rel)
        version = "dir:" + exam.files_sha(out)
    else:
        full = run(["git", "-C", str(REPO), "rev-parse", "--verify", f"{ref}^{{commit}}"], 30).stdout.strip()
        have = run(["git", "-C", str(REPO), "ls-tree", "--name-only", full, "--", *paths], 30).stdout.split()
        if have:
            tar = out.parent / f"{out.name}.tar"
            lean = [":(exclude)tasks/kit/tests", ":(exclude,glob)tasks/kit/**/*.md"] if kit_lean else []
            with open(tar, "wb") as f:
                p = subprocess.run(["timeout", "120", "git", "-C", str(REPO), "archive", "--format=tar", full, "--", *have, *lean],
                                   stdout=f, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL, timeout=150)
            if p.returncode != 0:
                raise RuntimeError(f"git archive {ref}: {p.stderr.decode(errors='replace')[-300:]}")
            with tarfile.open(tar) as t:
                t.extractall(out, filter="data")
            tar.unlink()
        version = full[:12]
    for t, d in sorted(outside.items()):   # a Vault-released held-out package (outside the repo), as is
        shutil.copytree(d, out / "tasks" / t, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "build", ".orb", "orb.state.json"))
    # the bundle's identity is its content (what the lanes actually import), not the commit it came from: a box whose
    # ~/jh/src differs from the runner's bundle is re-synced before it gets lanes (stage.lanes.ensure_ready)
    version = "c" + exam.files_sha(out) + ":" + version
    (out / "VERSION").write_text(version + "\n")
    return out, version


def src_content(version: str | None) -> str | None:
    """'c<sha8>:<commit-or-dir>' -> 'c<sha8>' (None for bundles built before content versions)."""
    v = str(version or "")
    return v.split(":", 1)[0] if v.startswith("c") and ":" in v else None


_WANT_SRC: dict = {}


def want_src(ref: str | None = None) -> str:
    """The content version this runner process dispatches with: the bundle at JH_SRC_REF (default origin/main), computed
    once per process (a round never mixes bundles because main moved under it)."""
    ref = ref or os.environ.get("JH_SRC_REF", "origin/main")
    if ref not in _WANT_SRC:
        d, v = build_src(ref)
        shutil.rmtree(d, ignore_errors=True)
        _WANT_SRC[ref] = src_content(v)
    return _WANT_SRC[ref]


def src_home(content: str | None) -> str:
    """The bundle dir a lane / check puts on PYTHONPATH: $HOME/jh/srcs/<content>; None = the legacy $HOME/jh/src."""
    if content is None:
        return "$HOME/jh/src"
    if not content.isalnum():
        raise ValueError(f"bundle content {content!r}")
    return f"$HOME/jh/srcs/{content}"


def bundle_ready(rec: dict | None) -> dict:
    """A ~/jh/srcs/<c>/IMPORTS.json record as the READY-shaped dict job_import_problem reads (its imports are always
    for its own bundle: the dir is content-addressed)."""
    rec = rec or {}
    return {"src": rec.get("version"), "imports_src": rec.get("version") if rec.get("imports") else None,
            "imports": rec.get("imports") or {}}


def _put_bundle(box: Box, sdir: Path, content: str, timeout: int = 300, extra: list[str] | None = None) -> None:
    """rsync a built bundle into ~/jh/srcs/<content>/ (same content = same bytes: a concurrent runner of the same
    bundle changes nothing; IMPORTS.json and __pycache__ are excluded, so --delete keeps them)."""
    rc, _, err = bash(box, f"mkdir -p {SRCS}/{content}", 30)
    if rc != 0:
        raise RuntimeError(f"{box.name}: mkdir {SRCS}/{content} rc={rc} {err[-200:]}")
    rc = rsync(box, f"{sdir}/", f"jh/srcs/{content}/", timeout,
               extra=["--delete", "--exclude", "__pycache__", "--exclude", "IMPORTS.json", *(extra or [])])
    if rc != 0:
        raise RuntimeError(f"{box.name}: rsync bundle {content} rc={rc}")


def _put_imports(box: Box, content: str, rec: dict) -> None:
    """~/jh/srcs/<content>/IMPORTS.json, atomically (written last: a dir without it is never used)."""
    p = f"{SRCS}/{content}/IMPORTS.json"
    rc, _, err = ssh(box, f"bash -c 'cat > {p}.tmp && mv -f {p}.tmp {p}'", 30, stdin=json.dumps(rec, indent=1) + "\n")
    if rc != 0:
        raise RuntimeError(f"{box.name}: {p} rc={rc} {err[-200:]}")


def sync_src(box: Box, ref: str | None = None, lab_commit: str | None = None) -> str:
    """Install our bundle at `ref` as ~/jh/srcs/<content>/ and import-check its own modules there (in the box's lab
    env); the record IMPORTS.json {version, lab_commit, imports, ts} is what job_import_problem reads for it. Never
    touches ~/jh/src or READY.json (an older runner's). Returns the version."""
    ref = ref or os.environ.get("JH_SRC_REF", "origin/main")
    sdir, sver = build_src(ref)
    content = src_content(sver)
    try:
        _put_bundle(box, sdir, content)
    finally:
        shutil.rmtree(sdir, ignore_errors=True)
    # lab_commit: the reference arm on a booked box's additional lab tree (stage.lanes JH_REFERENCE_ARM_BOXES)
    commit = lab_commit or (ready_info(box) or {}).get("lab_commit") or exam.lab_commit()
    rc, out, err = bash(box, f"{env_prelude(commit, content)}\ntimeout 600 python - <<'PYEOF'\n{import_py(BUNDLE_MODS)}PYEOF\n", 660)
    imports = json.loads(_marked(out, "IMPORTS") or "{}")
    if not imports:
        raise RuntimeError(f"{box.name}: bundle {content}: the import check did not run (rc={rc} {(err or out)[-200:]})")
    _put_imports(box, content, {"version": sver, "lab_commit": commit, "imports": imports, "ts": int(time.time())})
    return sver


def job_mods(job: dict) -> list[str]:
    """The JOB_MODS a job's cells load as hooks ("floor.escalation:make_hook" -> floor.escalation)."""
    used = {str(h).split(":", 1)[0] for s in job.get("cells") or [] for h in (s.get("hooks") or [])}
    return [m for m in JOB_MODS if m in used]


def job_import_problem(ready: dict, job: dict) -> str | None:
    """None when every JOB_MODS module the job's cells load imported on this box at its current bundle. "stale" when
    the box's import results are not for the bundle it holds (READY.json from before the check, or a sync by an older
    runner): re-sync, which re-imports. Else what failed: the box sits out for this job (fail closed). A job that loads
    none of them (lineages 1-2) -> None whatever the box's results say."""
    need = job_mods(job)
    if not need:
        return None
    if not ready.get("imports_src") or ready.get("imports_src") != ready.get("src"):
        return "stale"
    imp = ready.get("imports") or {}
    bad = [f"{m}: {imp.get(m) or 'not checked'}" for m in need if not str(imp.get(m) or "").startswith("ok")]
    return "; ".join(bad) or None


# ------------------------------------------------------------------------------------------------ install
@contextlib.contextmanager
def _install_lock(box: Box, what: str):
    """One installer per (box, package) at a time, across threads and processes (flock). Nov 17 dress rehearsal: the
    two arms of a rehearsal (new / old library, same harness) readied the same fresh MuJoCo box at once; the two
    rsyncs into ~/jh/harness/<sha8> collided on rsync's temp-file rename (rc 23) and the box sat out for 5 min."""
    d = Path(os.environ.get("JH_STAGE_DIR", "/data/jane-hegemon/stage")) / "install-locks"
    d.mkdir(parents=True, exist_ok=True)
    with open(d / f"{box.id}-{what}.lock", "a") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(lk, fcntl.LOCK_UN)


def install_library(box: Box, lib_dir: Path) -> str:
    """Install a library package {library/rK.py, models/*} as ~/jh/libs/jhlib_<sha8>/ (idempotent). Returns the module
    prefix `jhlib_<sha8>` (so crystal.library = f"{prefix}.library.rK")."""
    lib_dir = Path(lib_dir)
    prefix = f"jhlib_{exam.files_sha(lib_dir)}"
    with _install_lock(box, prefix):
        return _install_library(box, lib_dir, prefix)


def _lineage_exam() -> dict:
    """The running lineage's exam (JH_EXAM, set by scripts/lineage.sh), else stage/exam.py's pack/exam.json. Nov 19:
    exam.exam_json() alone reads pack/exam.json (lineage 1's), so the lineage-4 keys below were never seen on install."""
    p = os.environ.get("JH_EXAM")
    if p:
        try:
            return json.loads(Path(p).read_text())
        except (OSError, ValueError):
            pass
    return exam.exam_json()


def library_key() -> dict | None:
    """D56 (lineage 4+): the exam's `night.library` (normalised), or None (no key: the manifest is checked alone)."""
    k = (_lineage_exam().get("night") or {}).get("library")
    if not k:
        return None
    from night import jlbuild as JL
    return JL.check_key(k)


def import_check_script(prefix: str, module: str) -> str:
    """D56: import a Rust library's built module and every loader on the box, in the python the lanes use (the MuJoCo
    venv, else the Isaac venv, else the system python3). Prints IMPORT_OK and the python's version."""
    return (f"cd {HOME}/libs || exit 3\n"
            "if [ -x ~/jh/mjvenv/bin/python ]; then PY=~/jh/mjvenv/bin/python\n"
            "elif [ -f ~/isaaclab3/env.sh ]; then source ~/isaaclab3/env.sh >/dev/null 2>&1; PY=python\n"
            "else PY=python3; fi\n"
            # the Isaac env.sh changes directory (cd $IL3_ROOT/IsaacLab): return to the libraries before importing
            f"cd {HOME}/libs || exit 3\n"
            f"timeout 120 $PY - <<'PYEOF'\n"
            "import importlib, pathlib, platform, sys\n"
            f"m = importlib.import_module('{prefix}.library.{module}')\n"
            f"shims = sorted(p.stem for p in pathlib.Path('{prefix}/library').glob('r*.py') if p.stem[1:].isdigit())\n"
            f"for s in shims:\n    importlib.import_module('{prefix}.library.' + s)\n"
            "print('IMPORT_OK', platform.machine(), sys.version.split()[0], m.__file__.rsplit('/', 1)[-1], shims)\n"
            "PYEOF\n")


def gpu_train_key() -> dict | None:
    """D53 (lineage 4+): the exam's `night.gpu_train`, or None (lineages 1-3: libraries install exactly as before)."""
    return (_lineage_exam().get("night") or {}).get("gpu_train") or None


def check_library(lib_dir: Path) -> tuple:
    """The library package's own checks, the same on every box (no box needed): a Rust library's manifest (D56) and,
    under the exam's night.gpu_train (D53), the size cap and every checkpoint against models/checkpoints.json.
    -> (rust manifest or None, checkpoint refs); ValueError when the package cannot be installed anywhere."""
    rust, refs = None, {}
    if (Path(lib_dir) / "library" / "build.json").is_file():   # D56: a Rust library (lineage 4+); Python: as before
        from night import jlbuild as JL
        rust = JL.check_manifest(Path(lib_dir), library_key())
    key = gpu_train_key()
    if key:   # D53: the size cap and every checkpoint against its sha256 in models/checkpoints.json, here and there
        from night import gpu as GT
        refs = GT.check_checkpoints(Path(lib_dir), float(key.get("max_library_mb", 200)))
    return rust, refs


def _install_library(box: Box, lib_dir: Path, prefix: str) -> str:
    dest = f"{HOME}/libs/{prefix}"
    rc, out, _ = ssh(box, f"test -f {dest}/.jh-complete && echo have", 30)
    if rc == 0 and "have" in out:
        return prefix
    try:
        rust, refs = check_library(Path(lib_dir))
    except ValueError as e:
        raise RuntimeError(f"install_library {prefix}: {e}") from e
    bash(box, f"mkdir -p {dest}", 30)
    # D56: a Rust library's sources stay here (the box runs the built module only)
    rc = rsync(box, f"{lib_dir}/", f"{dest.replace('~/', '')}/", 600,
               extra=["--delete", "--exclude", "__pycache__", *(["--exclude", "/rust/"] if rust else [])])
    if rc != 0:
        raise RuntimeError(f"install_library {prefix} on {box.name}: rsync rc={rc}")
    if rust:   # D56: the module against its sha256 there too, then an import in the box's python
        rc, out, err = ssh(box, "sh -c " + shlex.quote(f"cd {dest} && sha256sum -c --quiet --strict - && echo SO_OK"),
                           120, stdin=f"{rust['sha256']}  {rust['artifact']}\n")
        if rc != 0 or "SO_OK" not in out:
            raise RuntimeError(f"install_library {prefix} on {box.name}: {rust['artifact']} does not match its sha256 "
                               f"({(out + err)[-200:]})")
        rc, out, err = bash(box, import_check_script(prefix, rust["module"]), 200)
        if rc != 0 or "IMPORT_OK" not in out:
            raise RuntimeError(f"install_library {prefix} on {box.name}: the built library does not import: "
                               f"{(out + err)[-400:]}")
    if refs:
        sums = "".join(f"{r['sha256']}  {rel}\n" for rel, r in sorted(refs.items()))
        # `sh -c`: the remote command runs under `timeout` (fleet.health.ssh_argv), where a bare `cd` is no command
        rc, out, err = ssh(box, "sh -c " + shlex.quote(f"cd {dest} && sha256sum -c --quiet --strict - && echo CKPT_OK"),
                           120, stdin=sums)
        if rc != 0 or "CKPT_OK" not in out:
            raise RuntimeError(f"install_library {prefix} on {box.name}: checkpoints do not match their sha256 "
                               f"({(out + err)[-200:]})")
    rc, out, err = bash(box, f"set -e; cd {dest}; touch __init__.py; echo {prefix} > .jh-complete; echo ok", 30)
    if rc != 0 or "ok" not in out:
        raise RuntimeError(f"install_library {prefix} on {box.name}: {err[-200:]}")
    return prefix


VLM_WHEELS = Path(os.environ.get("JH_VLM_WHEELS", "/data/jane-hegemon/vlm/wheels"))
VLM_DEPS = ("peft", "accelerate", "fla", "einops")   # floor/vlmnet.py's runtime; the Isaac venv has torch + transformers


def install_vlm_deps(box: Box) -> str:
    """D61/D67: the look skill's runtime (peft, accelerate, fla, einops: pure-Python wheels vendored in VLM_WHEELS) in
    ~/jh/pydeps, on every lane's PYTHONPATH (lane.sh). The Isaac venv has none of them, so without this floor/vlm.py
    load_look fails on a lane and the skill is off for the whole arm. Idempotent (a marker names the wheel set);
    --no-deps: never touches torch / transformers. Returns "have" | "installed" | "" (no wheels here: unchanged)."""
    wheels = sorted(p.name for p in VLM_WHEELS.glob("*.whl")) if VLM_WHEELS.is_dir() else []
    if not wheels:
        return ""
    tag = hashlib.sha256("\n".join(wheels).encode()).hexdigest()[:12]
    mark = f"{HOME}/pydeps/.jh-vlm-{tag}"
    with _install_lock(box, f"vlmdeps-{tag}"):
        rc, o, _ = ssh(box, f"test -f {mark} && echo have", 30)
        if rc == 0 and "have" in o:
            return "have"
        bash(box, f"mkdir -p {HOME}/vlmwheels {HOME}/pydeps", 30)
        rc = rsync(box, f"{VLM_WHEELS}/", "jh/vlmwheels/", 900)
        if rc != 0:
            raise RuntimeError(f"install_vlm_deps on {box.name}: rsync rc={rc}")
        # $HOME, never a quoted ~ (uv resolves a literal ~/... against the venv's cwd: the D67 smoke's first run)
        files = " ".join(f"$HOME/jh/vlmwheels/{shlex.quote(w)}" for w in wheels)
        rc, o, err = bash(box, "source ~/isaaclab3/env.sh >/dev/null 2>&1; timeout 600 uv pip install -q --python "
                               f"\"$(which python)\" --target {HOME}/pydeps --no-deps {files} && touch {mark} && echo VLMDEPS_OK",
                          700)
        if rc != 0 or "VLMDEPS_OK" not in o:
            raise RuntimeError(f"install_vlm_deps on {box.name}: {(o + err)[-300:]}")
        return "installed"


def install_skill(box: Box, skill: dict) -> list[str]:
    """D59: a VLA candidate's hand skill (stage/vlaspec.py job_skill: the checkpoint and the frozen encoder) as
    ~/jh/vla/<sha8>/<file>, each checked against its sha256 on the box (idempotent: a dir with .jh-complete is kept).
    D61: the look skill's files (stage/vlmspec.py job_look) the same way under ~/jh/vlm/; an entry with `extract` (a
    tarball: the base model, the adapter) is also unpacked into <sha8>/x/ (no links, no absolute or .. members) before
    the dir counts as complete; a look skill also gets its runtime wheels (install_vlm_deps). Returns the box paths."""
    out = []
    if any("/jh/vlm/" in str(f.get("box") or "") for f in (skill or {}).get("files") or []):
        install_vlm_deps(box)
    for f in (skill or {}).get("files") or []:
        sha, local, dest = f["sha256"], Path(f["local"]), f["box"]
        rel = dest.split("/jh/", 1)[1] if "/jh/" in dest else None
        if rel is None or len(sha) != 64 or Path(rel).name != local.name or Path(rel).parent.name != sha[:8]:
            raise RuntimeError(f"install_skill: bad entry {f}")
        d = f"{HOME}/{Path(rel).parent.as_posix()}"
        with _install_lock(box, f"{Path(rel).parts[0]}-{sha[:8]}"):
            rc, o, _ = ssh(box, f"test -f {d}/.jh-complete && echo have", 30)
            if not (rc == 0 and "have" in o):
                bash(box, f"mkdir -p {d}", 30)
                rc = rsync(box, str(local), f"{d.replace('~/', '')}/{local.name}", 900)
                if rc != 0:
                    raise RuntimeError(f"install_skill {local.name} on {box.name}: rsync rc={rc}")
                # `sh -c`: the remote command runs under `timeout` (fleet.health.ssh_argv), where a bare `cd` is no command
                rc, o, err = ssh(box, "sh -c " + shlex.quote(f"cd {d} && sha256sum -c --quiet --strict - && echo SKILL_OK"),
                                 120, stdin=f"{sha}  {local.name}\n")
                if rc != 0 or "SKILL_OK" not in o:
                    raise RuntimeError(f"install_skill {local.name} on {box.name}: does not match its sha256 "
                                       f"({(o + err)[-200:]})")
                if f.get("extract"):   # D61: unpack a tarball next to itself; refuse links and escaping names
                    q = shlex.quote(local.name)
                    rc, o, err = bash(box, f"cd {d} && if tar -tvf {q} | grep -Eq '^[lh]|^.{{0,}} (/|\\.\\./)|/\\.\\./'; "
                                           f"then echo BADTAR; else rm -rf x && mkdir -p x && tar -xf {q} -C x "
                                           f"--no-same-owner --no-same-permissions && chmod -R a+rX x && echo XOK; fi", 900)
                    if rc != 0 or "XOK" not in o:
                        raise RuntimeError(f"install_skill {local.name} on {box.name}: extract failed ({(o + err)[-200:]})")
                rc, o, err = bash(box, f"echo {sha} > {d}/.jh-complete && echo ok", 30)
                if rc != 0 or "ok" not in o:
                    raise RuntimeError(f"install_skill {local.name} on {box.name}: {err[-200:]}")
        out.append(dest)
    return out


def install_harness(box: Box, harness_dir: Path | None) -> str:
    """The candidate harness subset a lane needs (settings.json, skills/realtime/SKILL.md, AGENT.md) as
    ~/jh/harness/<sha8>/ (idempotent). Returns the box path."""
    sha = exam.harness_sha8(harness_dir)
    with _install_lock(box, f"harness-{sha}"):
        return _install_harness(box, harness_dir, sha)


def _install_harness(box: Box, harness_dir: Path | None, sha: str) -> str:
    d, files = exam.harness_files(harness_dir)
    dest = f"{HOME}/harness/{sha}"
    rc, out, _ = ssh(box, f"test -f {dest}/.jh-complete && echo have", 30)
    if rc == 0 and "have" in out:
        return dest
    stage_dir = Path("/data/jane-hegemon/stage/harness") / sha
    if not stage_dir.exists():   # a private tmp per thread: two boxes' installs may stage the same harness at once
        tmp = stage_dir.with_name(f"{sha}.tmp-{os.getpid()}-{threading.get_ident()}")
        for f in files:
            (tmp / f).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(d / f, tmp / f)
        tmp.mkdir(parents=True, exist_ok=True)
        try:
            tmp.rename(stage_dir)
        except OSError:   # another prepare made it first (same sha = same content)
            shutil.rmtree(tmp, ignore_errors=True)
    bash(box, f"mkdir -p {dest}", 30)
    rc = rsync(box, f"{stage_dir}/", f"{dest.replace('~/', '')}/", 300, extra=["--delete"])
    if rc != 0:
        raise RuntimeError(f"install_harness {sha} on {box.name}: rsync rc={rc}")
    bash(box, f"echo {sha} > {dest}/.jh-complete", 30)
    return dest


# ------------------------------------------------------------------------------------------------ secrets
_secret_cache: dict = {}


def _secret_env(gateway_url: str = GATEWAY_URL) -> str:
    """The env file text for an L2-on lane (Jev key + gateway key). In memory only, cached 10 min; never logged."""
    c = _secret_cache.get(gateway_url)
    if c and time.time() - c[0] < 600:
        return c[1]
    env = {"AWS_PROFILE": os.environ.get("AWS_PROFILE", fconfig.DEFAULT_PROFILE), "AWS_PAGER": ""}
    p = run(["aws", "secretsmanager", "get-secret-value", "--region", "us-east-1", "--secret-id", "exo-ani/jev-gate",
             "--query", "SecretString", "--output", "text", "--no-cli-pager"], 30, env=env, check=False)
    if p.returncode != 0:
        raise RuntimeError("Jev key: Secrets Manager exo-ani/jev-gate unreadable (SSO expired?)")
    jev = json.loads(p.stdout)["JEV_API_KEY"]
    p = run(["bash", "-c", "timeout 20 phi auth token | tail -1"], 30, check=False)
    gw = (p.stdout or "").strip()
    if p.returncode != 0 or not gw or " " in gw:
        raise RuntimeError("gateway key: `phi auth token` failed")
    text = (f"export TYPESAFE_API_KEY={shlex.quote(jev)}\nexport JH_GATEWAY_KEY={shlex.quote(gw)}\n"
            f"export JH_GATEWAY_URL={shlex.quote(chat_url(gateway_url))}\n")
    _secret_cache[gateway_url] = (time.time(), text)
    return text


def push_secrets(box: Box, name: str, gateway_url: str = GATEWAY_URL) -> str:
    """Pipe the keys over ssh STDIN into /dev/shm/jh_env_<name> (umask 077) on the box; the lane sources + deletes it."""
    path = f"/dev/shm/jh_env_{name}"
    rc, _, err = ssh(box, f"bash -c 'umask 077; cat > {path}'", 30, stdin=_secret_env(gateway_url))
    if rc != 0:
        raise RuntimeError(f"push_secrets {box.name}: rc={rc} {err[-200:]}")
    return path


# ------------------------------------------------------------------------------------------------ prepare
# One real Jane call through floor's own Gateway (the exact URL, key and model a lane's floor hook uses) and one real
# Jev call, in the lane's env, before any L2-on lane starts on a box. Required: Jane 200 with non-empty text and a
# billed cost > 0; Jev ok with probabilities. Otherwise no L2-on lane starts there (stage.lanes.BoxOps.launch).
PREFLIGHT = r'''
import json
out = {}
try:
    from floor.realtime import Gateway
    g = Gateway()
    r = g.ask("You are a lab assistant answering a connectivity check.", "Reply with the single word: ready", [],
              timeout_s=60, max_tokens=2000)
    out["jane"] = {"ok": bool(r.get("ok")), "text": bool((r.get("text") or "").strip()), "usd": float(r.get("usd") or 0),
                   "usd_source": r.get("usd_source"), "latency_ms": round(float(r.get("latency_ms") or 0)),
                   "error": str(r.get("error") or "")[:200], "path": "/" + g.url.split("/", 3)[-1] if g.url.count("/") >= 3 else "/"}
except Exception as e:
    out["jane"] = {"ok": False, "error": repr(e)[:200]}
try:
    import numpy as np
    from learning.vla.jev import client as JC, supervisor as S
    j = JC.Jev()
    rgb = (np.random.default_rng(0).random((260, 416, 3)) * 255).astype(np.uint8)
    a, refs = {}, {}
    for c in ("top", "wrist_l", "wrist_r"):
        rr = JC.new_ref(c)
        a[rr], refs[c] = JC.jpeg_asset(rgb), rr
    res = j.ask({"task": "t", "stage": "s", "sensors": {}, "cameras": refs}, S.MONITOR_Q, a)
    out["jev"] = {"ok": bool(res.get("ok")), "probs": bool(res.get("answers")), "latency_ms": round(float(res.get("latency_ms") or 0)),
                  "error": str(res.get("error") or "")[:200]}
except Exception as e:
    out["jev"] = {"ok": False, "error": repr(e)[:200]}
print("PREFLIGHT=" + json.dumps(out))
'''


def preflight_ok(res: dict | None) -> tuple[bool, str]:
    if not res:
        return False, "no preflight output"
    j, v = res.get("jane") or {}, res.get("jev") or {}
    bad = []
    if not (j.get("ok") and j.get("text") and float(j.get("usd") or 0) > 0):
        bad.append(f"jane ok={j.get('ok')} text={j.get('text')} usd={j.get('usd')} path={j.get('path')} {j.get('error', '')}".strip())
    if not (v.get("ok") and v.get("probs")):
        bad.append(f"jev ok={v.get('ok')} probs={v.get('probs')} {v.get('error', '')}".strip())
    return not bad, "; ".join(bad)


def preflight_l2(box: Box, commit: str, name: str, src: str | None = None) -> dict:
    """Run PREFLIGHT on the box in lane `name`'s env (its /dev/shm secrets file, which the lane itself consumes later;
    its bundle ~/jh/srcs/<src>). -> {"jane": {...}, "jev": {...}} (None fields when the script did not run)."""
    script = (f"{env_prelude(commit, src)}; set -a; . /dev/shm/jh_env_{name}; set +a; timeout 150 python - <<'PYEOF'\n"
              f"{PREFLIGHT}\nPYEOF")
    rc, out, err = bash(box, script, 200)
    res = _marked(out, "PREFLIGHT")
    try:
        return json.loads(res) if res else {"error": f"rc={rc} {(err or out)[-300:]}"}
    except ValueError:
        return {"error": f"unreadable: {res[:200]}"}


def env_prelude(commit: str, src: str | None = None) -> str:
    """Shell lines that put a lane (or a check) in the Isaac venv, in the lab tree, with our PYTHONPATH (bundle
    ~/jh/srcs/<src>; src None = the legacy ~/jh/src)."""
    lab = f"$HOME/jh/lab/{commit}"
    pp = ":".join([lab, f"{lab}/robots/vendor/openyam-bench", f"{lab}/robots", src_home(src), "$HOME/jh/libs",
                   "$HOME/jh/pydeps"])
    return (f"source ~/isaaclab3/env.sh >/dev/null 2>&1; cd {lab} || exit 7; export PYTHONPATH={pp}; "
            "export GIT_TERMINAL_PROMPT=0 PYTHONDONTWRITEBYTECODE=1")


HYDRATE = r'''
mkdir -p ~/.jane-hegemon/jobs ~/jh
if [ -f ~/.jh-hydrated ]; then echo HYDRATE=done; exit 0; fi
P=$(cat ~/.jane-hegemon/jobs/hydrate.pid 2>/dev/null)
if [[ "$P" =~ ^[0-9]+$ ]] && [ "$P" -gt 1 ] && kill -0 "$P" 2>/dev/null; then echo HYDRATE=running; exit 0; fi
nohup setsid bash -c 'T0=$(date +%s); timeout 2400 bash -c "find ~/isaaclab3 ~/.cache/ov ~/IsaacSim -xdev -type f -print0 2>/dev/null | xargs -0 -P 16 -n 64 cat > /dev/null"; rc=$?; echo "hydrate rc=$rc s=$(( $(date +%s) - T0 ))" >> ~/jh/hydrate.log; { [ $rc = 0 ] || [ $rc = 123 ]; } && touch ~/.jh-hydrated; rm -f ~/.jane-hegemon/jobs/hydrate.pid' > /dev/null 2>&1 < /dev/null &
echo $! > ~/.jane-hegemon/jobs/hydrate.pid
echo HYDRATE=started
'''


def hydrate(box: Box) -> str:
    """EBS hydration (pre-read the Isaac venv + shader cache; cold snapshot blocks time the first server out). Runs
    detached as a controller job (~/.jane-hegemon/jobs/hydrate.pid: the idle sweep counts it as our work)."""
    rc, out, _ = bash(box, HYDRATE, 60)
    for line in out.splitlines():
        if line.startswith("HYDRATE="):
            return line.split("=", 1)[1]
    return f"unknown (rc={rc})"


def import_py(mods) -> str:
    """A python script that imports each module and prints IMPORTS={module: "ok 0.3s" | "FAIL ..."}."""
    return ("import importlib, json, time\nres = {}\nfor m in %r:\n    t = time.time()\n    try:\n        importlib.import_module(m)\n"
            "        res[m] = 'ok %%.1fs' %% (time.time() - t)\n    except Exception as e:\n        res[m] = 'FAIL ' + repr(e)[:300]\n"
            "print('IMPORTS=' + json.dumps(res))\n") % (list(mods),)


def check_script(commit: str, lib_prefix: str | None, src: str | None = None) -> str:
    mods = ["learning.eval.batch", "learning.eval.episode", "learning.novel.crystal", "learning.novel.judges",
            "learning.vla.jev.client", *BUNDLE_MODS]
    if lib_prefix:
        mods.append(f"{lib_prefix}.library.r1")
    py = import_py(mods)
    return (f"{env_prelude(commit, src)}\ntimeout 900 python - <<'PYEOF'\n{py}PYEOF\n"
            "nvidia-smi --query-gpu=name,driver_version,memory.total --format=csv,noheader | head -1 | sed 's/^/GPU=/'\n"
            f"echo GATEWAY=$(curl -s -o /dev/null -w '%{{http_code}}' --max-time 10 {GATEWAY_URL} || echo none)\n"
            "echo HYDRATED=$([ -f ~/.jh-hydrated ] && echo yes || echo no)\n")


def _marked(out: str, key: str) -> str | None:
    for line in (out or "").splitlines():
        if line.startswith(key + "="):
            return line.split("=", 1)[1].strip()
    return None


def prepare(box: Box, commit: str | None = None, src_ref: str | None = None, src_dir: Path | None = None,
            wait_hydrate: bool = False, jev_check: bool = False, libs: list[Path] | None = None) -> dict:
    t0 = time.time()
    commit = commit or exam.lab_commit()
    lab = build_lab(commit)
    rep = {"box": box.id, "name": box.name, "lab_commit": commit}
    rc, out, err = bash(box, f"mkdir -p {HOME}/lab {SRCS} {HOME}/libs {HOME}/harness {HOME}/runs {HOME}/pydeps "
                             f"~/jane-lanes ~/.jane-hegemon/jobs && echo ok", 30)
    if rc != 0:
        raise RuntimeError(f"{box.name}: ssh failed rc={rc} {err[-200:]}")
    rep["hydrate"] = hydrate(box)
    if box.role == "own":   # the gateway is on-prem: lanes reach it through the runner's reverse tunnel (stage.lanes)
        bash(box, "grep -q ' llm.dev.exowatt.com$' /etc/hosts || echo '127.0.0.1 llm.dev.exowatt.com' | "
                  "sudo -n tee -a /etc/hosts >/dev/null", 30)
    log(f"{box.name}: hydrate {rep['hydrate']}; rsync lab {commit}")
    have = _marked(bash(box, f"cat {HOME}/lab/{commit}/.jh-snapshot.json 2>/dev/null | head -c 2000 | sed 's/^/SNAP=/'", 30)[1], "SNAP")
    if not have or json.loads(have).get("repo_commit") != json.loads((lab / ".jh-snapshot.json").read_text())["repo_commit"]:
        rc = rsync(box, f"{lab}/", f"jh/lab/{commit}/", 2400, extra=["--delete", "-z", "--exclude", "__pycache__",
                                                                    "--exclude", ".jh-snapshot.json"])
        if rc != 0:
            raise RuntimeError(f"{box.name}: rsync lab rc={rc}")
        rsync(box, str(lab / ".jh-snapshot.json"), f"jh/lab/{commit}/.jh-snapshot.json", 60)
    log(f"{box.name}: our bundle")
    # the runner's own bundle (JH_SRC_REF, as want_src / sync_src): a lineage pinned to its checkout (scripts/lineage.sh)
    # never gets main's bundle import-checked in its place
    sdir, sver = build_src(src_ref or os.environ.get("JH_SRC_REF", "origin/main"), src_dir)
    content = src_content(sver)
    try:
        _put_bundle(box, sdir, content)
    finally:
        shutil.rmtree(sdir, ignore_errors=True)
    # READY.json's src describes the legacy ~/jh/src, which only older runners write: kept as it is (its imports_src is
    # not: `imports` below are this bundle's, so an older runner that checks imports re-syncs and re-imports its own)
    old = ready_info(box) or {}
    for k in ("src", "src_synced_ts"):
        if old.get(k) is not None:
            rep[k] = old[k]
    rep["bundle"] = sver
    log(f"{box.name}: pydeps")
    rc, out, err = bash(box, "source ~/isaaclab3/env.sh >/dev/null 2>&1; [ -d ~/jh/pydeps/mcap ] && echo have || "
                             f"{{ timeout 900 uv pip install -q --python \"$(which python)\" --target ~/jh/pydeps {' '.join(PYDEPS)} "
                             "&& echo installed; }", 960)
    rep["pydeps"] = (out.strip().splitlines() or ["?"])[-1] if rc == 0 else f"FAILED rc={rc}: {err[-200:]}"
    lib_prefix = None
    for lib in libs or []:
        lib_prefix = install_library(box, lib)
        rep.setdefault("libs", []).append(lib_prefix)
    install_harness(box, None)
    if wait_hydrate:
        end = time.time() + 2700
        while time.time() < end and hydrate(box) != "done":
            time.sleep(60)
    log(f"{box.name}: import check (cold EBS: up to 15 min)")
    rc, out, err = bash(box, check_script(commit, lib_prefix, content), 960)
    rep["imports"] = json.loads(_marked(out, "IMPORTS") or "{}")
    rep["gpu"] = _marked(out, "GPU")
    rep["gateway_http"] = _marked(out, "GATEWAY")
    rep["hydrated"] = _marked(out, "HYDRATED") == "yes"
    if jev_check:
        name = f"check{os.getpid()}"
        push_secrets(box, name)
        rc, out, err = bash(box, f"{env_prelude(commit, content)}; set -a; . /dev/shm/jh_env_{name}; set +a; rm -f /dev/shm/jh_env_{name}; "
                                 "timeout 120 python -m learning.vla.jev.box_check 2>&1 | tail -3", 200)
        bash(box, f"rm -f /dev/shm/jh_env_{name}", 20)
        rep["jev_check"] = out.strip()[-300:]
    rep["ready"] = box_ready(rep["imports"], rep["pydeps"])
    from . import cellpkg as CP   # noqa: PLC0415
    if CP.on():   # D108 rule 12 (exam task_packages): a prepared box holds no sealed task, else it is not ready
        ok, why = CP.sealed_gate(box)
        rep["sealed"] = why
        rep["ready"] = rep["ready"] and ok
    rep["wall_s"] = round(time.time() - t0, 1)
    rep["ts"] = int(time.time())
    if rep["imports"]:   # the bundle's own record (its imports were checked in it), then the box's
        _put_imports(box, content, {"version": sver, "lab_commit": commit, "imports": rep["imports"], "ts": rep["ts"]})
    ssh(box, f"bash -c 'cat > {HOME}/READY.json'", 30, stdin=json.dumps(rep, indent=1) + "\n")
    return rep


def box_ready(imports: dict, pydeps) -> bool:
    """The box-wide rule: every import ok and the pip deps installed, except
    - floor.hook, tolerated since the stage's first commit (366cb81, Nov 16): the stage landed while floor/ was still
      being written (`stage smoke --hook crystal` ran the plain crystal hook "before floor/ lands"), so a box had to be
      ready without it. Every exam cell has loaded floor.hook since; a broken one fails each lane's episodes (invalid,
      retried), not the pre-flight. Lineage 2's boxes are prepared under this rule, so it stays as it is;
    - JOB_MODS (floor.escalation, floor.liberrors): judged per job, by job_import_problem."""
    bad = [m for m, v in imports.items() if not str(v).startswith("ok") and m != "floor.hook" and m not in JOB_MODS]
    return not bad and pydeps != "?" and not str(pydeps).startswith("FAILED")


def ready_info(box: Box) -> dict | None:
    rc, out, _ = ssh(box, f"cat {HOME}/READY.json", 30)
    try:
        return json.loads(out) if rc == 0 else None
    except ValueError:
        return None
