"""D108 rule 7 (lineage 10+, exam key `"task_packages": "per_cell"`): a lane box carries only the task packages of the
cells it runs. The package travels with the cell and is gone when the cell ends.

Without the key nothing here runs and every bundle, lane script and cleanup is exactly as before (tests say so:
stage/tests/test_cellpkg.py). With it:

- the box bundle (stage.box.build_src) carries no task package: tasks/__init__.py and the kit code only;
- a lane holds cells of ONE task (stage.lanes dispatch), and right before it starts the runner rsyncs that task's
  package (allow-listed by stage.firsttime.bundle_tids, as the bundle used to be; in-repo packages from JH_SRC_REF by
  `git archive`, a Vault-released held-out package from RUN/heldout/tasks as is) to

      ~/jh/cells/<lane>/tasks/<TID>/          (dirs 0700)

  and lane.sh exports JH_TASKS_DIRS=~/jh/cells/<lane>/tasks (tasks/kit/register.py's existing extra root: the bundle's
  own tasks/ is empty of packages, so a lane process registers only its lane's task);
- gone when the cell ends: lane.sh removes ~/jh/cells/<lane> and the lane's episode stages (lab
  learning/eval/_gen/<lane>) on EXIT/TERM/HUP/INT; the runner's stop and cleanup remove them too (cleanup also removes
  the lane's run dir: its plan/spec.json carry the task's work order); every lane start sweeps ~/jh/cells/* of lanes that
  are gone (pid dead; no pid and older than SWEEP_MIN);
- `python3 -m stage.cellpkg purge --box ID` (the boundary, a box only this lineage uses): every bundle dir no live lane
  uses (a runner that needs one re-syncs it), the legacy ~/jh/src's packages, dead lanes' cells and _gen dirs, dead
  lanes' run dirs older than --runs-age-h;
- `python3 -m stage.cellpkg scan --box ID`: every task package on the box and every live lane's own tasks (the smoke and
  the conformance row read the same report).

Residue (lineage 10): lanes on one box run as one unix user, so code in lane A can read lane B's package and run dir
while B's cell runs. Lineage 11: each episode process in bubblewrap (floor/epsandbox.py, exam key episode_sandbox).

Package text (exam key `"task_package_text": "stripped"`, absent = the package exactly as before; override
JH_TASK_PACKAGE_TEXT=stripped or the operator file /data/jane-hegemon/fleet/cell-isolation.json entry
{"<exam real path>": {"task_package_text": "stripped"}}, neither touches the exam digest): Jane's library runs in the
same process as the cell's own task, so a sandbox cannot hide the cell's own package from it. What the episode does not
need as text leaves the box copy: every *.py of the package (routine.py, gt.py, __init__.py, ...) without comments
and docstrings (veil.code.strip_source: code and string literals unchanged), scene.orb without its full-line comments
(blank lines kept), task.json without the top-level record / note fields of TASK_JSON_DROP (no code on the box reads
them). Left as they are: the USD files and textures (sha-pinned in task.json scene_sha256, read by the server),
dressing.json, string literals in code, inline comments inside scene.orb lines, and task.json's own work order and
labels (the episode uses them). The devbox-side task.json sha (cellpkg-sent.jsonl, the compiled cells') is the
original's.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tarfile
import time
from pathlib import Path

from tasks import tid as TIDS

REPO = Path(__file__).resolve().parents[1]
KEY = "task_packages"
PER_CELL = "per_cell"
CELLS = "jh/cells"                  # under the box user's $HOME
TID_RE = TIDS.TID_RE
SWEEP_MIN = 15                      # a cells dir without a pid file younger than this belongs to a lane being launched
IGNORE = ("__pycache__", "*.pyc", "build", ".orb", "orb.state.json")   # as stage.box.build_src's outside packages
TEXT_KEY = "task_package_text"
STRIPPED = "stripped"
TEXT_ENV = "JH_TASK_PACKAGE_TEXT"
ISOLATION_FILE_ENV = "JH_CELL_ISOLATION_FILE"
ISOLATION_FILE = "/data/jane-hegemon/fleet/cell-isolation.json"
# task.json top-level fields that are records and notes of authoring, admission and validation (free text, other tasks'
# names, canaries, spares): no code on a box reads them (tasks/kit, floor, veil, learning/eval at lab ff45e74). Kept
# although it names another task: `variant_of` (a trial arm's base task: tasks.kit.layout draws the jitter from it)
TASK_JSON_DROP = ("validation", "validation_level1", "records", "records_lab", "authored_for", "origin", "jane_smoke",
                  "design_note", "notes", "note", "canary", "spare", "room_copied_from", "room_from", "derived_from",
                  "known_defects", "not_faithful", "authoring_note", "supersedes", "cut_before_admission",
                  "routine_history", "trial", "pool", "status", "challenges")


class CellPkgError(RuntimeError):
    pass


# ------------------------------------------------------------------------------------------------ the key
def mode(exam: dict | None) -> str | None:
    """The exam's `task_packages`: "per_cell" or None (absent). Anything else is refused."""
    v = (exam or {}).get(KEY)
    if v is None:
        return None
    if v != PER_CELL:
        raise CellPkgError(f"exam {KEY} {v!r}: want {PER_CELL!r} or no key")
    return v


def runner_exam() -> dict | None:
    """The runner's exam (JH_EXAM), as stage.box.bundle_task_dirs reads it; None without one."""
    p = os.environ.get("JH_EXAM")
    if not p or not Path(p).exists():
        return None
    try:
        return json.loads(Path(p).read_text())
    except (OSError, ValueError):
        return None


def on(exam: dict | None = None) -> bool:
    return mode(exam if exam is not None else runner_exam()) == PER_CELL


def text_mode(exam: dict | None) -> str | None:
    """The exam's `task_package_text`: "stripped" or None (absent). Anything else is refused."""
    v = (exam or {}).get(TEXT_KEY)
    if v is None:
        return None
    if v != STRIPPED:
        raise CellPkgError(f"exam {TEXT_KEY} {v!r}: want {STRIPPED!r} or no key")
    return v


def text_override(exam_path: str | None = None) -> str | None:
    """JH_TASK_PACKAGE_TEXT=stripped, else the operator file's entry for this exam (real path); a value other than
    "stripped" / "" is refused (a typo must not read as off)."""
    v = os.environ.get(TEXT_ENV, "")
    if v:
        if v != STRIPPED:
            raise CellPkgError(f"{TEXT_ENV}={v!r}: want {STRIPPED!r} or unset")
        return STRIPPED
    f = Path(os.environ.get(ISOLATION_FILE_ENV) or ISOLATION_FILE)
    p = exam_path if exam_path is not None else os.environ.get("JH_EXAM")
    if not p or not f.is_file():
        return None
    try:
        ent = (json.loads(f.read_text()) or {}).get(os.path.realpath(p)) or {}
    except ValueError as e:
        raise CellPkgError(f"{f}: {e}") from e
    w = ent.get(TEXT_KEY) if isinstance(ent, dict) else None
    if w in (None, ""):
        return None
    if w != STRIPPED:
        raise CellPkgError(f"{f}: {TEXT_KEY} {w!r}: want {STRIPPED!r}")
    return STRIPPED


def text_on(exam: dict | None = None, exam_path: str | None = None) -> bool:
    return (text_mode(exam if exam is not None else runner_exam()) or text_override(exam_path)) == STRIPPED


def strip_text(rel: str, data: bytes) -> bytes:
    """One package file as the box gets it under task_package_text (rel: its path inside the package)."""
    name = rel.rsplit("/", 1)[-1]
    if name.endswith(".py"):
        from veil.code import strip_source   # noqa: PLC0415
        return strip_source(data.decode("utf-8")).encode("utf-8")
    if name == "scene.orb":
        lines = data.decode("utf-8").split("\n")
        return "\n".join("" if ln.lstrip().startswith("#") else ln for ln in lines).encode("utf-8")
    if rel == "task.json":
        t = json.loads(data)
        for k in TASK_JSON_DROP:
            t.pop(k, None)
        return (json.dumps(t, indent=1) + "\n").encode("utf-8")
    return data


# ------------------------------------------------------------------------------------------------ cells -> packages
def spec_tid(spec: dict) -> str | None:
    """The task package a cell needs: its kit task id (tasks.kit.base_episode sets params.kit.tid = task); None for a
    lab task (P4a, ...), which has no package."""
    t = str((spec or {}).get("task") or "")
    kit = ((spec or {}).get("params") or {}).get("kit") or {}
    dyn = ((spec or {}).get("params") or {}).get("dyn") or {}   # L13 dynamics cells (tasks.kit.dyn.spec episode_spec)
    return t if TID_RE.match(t) and (kit.get("tid") == t or dyn.get("tid") == t
                                    or spec.get("batch_module") in ("tasks.kit.batch", "tasks.kit.dynbatch")) else None


def lane_tids(specs: list[dict]) -> list[str]:
    return sorted({t for t in (spec_tid(s) for s in specs or []) if t})


def allowed_dirs() -> dict:
    """{TID: package dir} the runner may send to a box (what the bundle carried before the key)."""
    from stage import box as B   # noqa: PLC0415
    return B.task_package_dirs()


def _git(args: list[str], timeout: int = 60) -> str:
    p = subprocess.run(["timeout", str(timeout), "git", "-C", str(REPO), *args], capture_output=True, text=True,
                       stdin=subprocess.DEVNULL, timeout=timeout + 30, env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
    if p.returncode != 0:
        raise CellPkgError(f"git {' '.join(args[:2])}: {p.stderr[-300:]}")
    return p.stdout


def stage_dir() -> Path:
    return Path(os.environ.get("JH_STAGE_DIR", "/data/jane-hegemon/stage")) / "cellpkgs"


def staged(tid: str, src: Path, ref: str | None = None) -> Path:
    """A local dir named <TID> holding the package exactly as the bundle carried it: an in-repo package = `git archive`
    of REF (JH_SRC_REF, default origin/main) cached per commit; a package outside the repo (a Vault-released held-out
    one) is sent from where it is, never copied on the devbox."""
    src = Path(src)
    if src.resolve() != (REPO / "tasks" / tid).resolve():
        return src
    ref = ref or os.environ.get("JH_SRC_REF", "origin/main")
    full = _git(["rev-parse", "--verify", f"{ref}^{{commit}}"]).strip()
    dest = stage_dir() / full[:12] / tid
    if (dest.parent / f".{tid}.complete").exists():
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(dest.parent, 0o700)
    # One stager per (commit, task) at a time (jh-l12-rehearse-written, Nov 29): two round processes (gen 1's null and
    # required candidates' day arms) staged T535 at once; one's rmtree(dest) + rename ran while the other tarred dest,
    # so its lanes got a package without isaac/setting.usda (8.9 of 12.9 MB, cached for the process: every T535 cell of
    # that arm invalid). A per-task flock (it also orders threads: each open() is its own lock) and a re-check of the
    # .complete marker under it: a completed dest is never removed again. The tmp name is unique per thread too.
    import fcntl  # noqa: PLC0415
    import threading  # noqa: PLC0415
    with open(dest.parent / f".{tid}.lock", "a") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        if (dest.parent / f".{tid}.complete").exists():
            return dest
        return _stage_locked(tid, full, dest, dest.parent / f".{tid}.tmp-{os.getpid()}-{threading.get_ident()}")


def _stage_locked(tid: str, full: str, dest: Path, tmp: Path) -> Path:
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir()
    tar = tmp / "p.tar"
    with open(tar, "wb") as f:
        p = subprocess.run(["timeout", "120", "git", "-C", str(REPO), "archive", "--format=tar", full, "--", f"tasks/{tid}"],
                           stdout=f, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL, timeout=150)
    if p.returncode != 0:
        shutil.rmtree(tmp, ignore_errors=True)
        raise CellPkgError(f"git archive {full[:12]} tasks/{tid}: {p.stderr.decode(errors='replace')[-300:]}")
    with tarfile.open(tar) as t:
        t.extractall(tmp, filter="data")
    if not (tmp / "tasks" / tid / "task.json").is_file():
        shutil.rmtree(tmp, ignore_errors=True)
        raise CellPkgError(f"tasks/{tid} has no task.json at {full[:12]}")
    shutil.rmtree(dest, ignore_errors=True)
    (tmp / "tasks" / tid).rename(dest)
    shutil.rmtree(tmp, ignore_errors=True)
    (dest.parent / f".{tid}.complete").write_text(full + "\n")
    return dest


def task_sha(d: Path) -> str:
    return hashlib.sha256((Path(d) / "task.json").read_bytes()).hexdigest()


# ------------------------------------------------------------------------------------------------ the box side
def lane_dir(name: str) -> str:
    if not re.match(r"^[A-Za-z0-9._-]+$", name or ""):
        raise CellPkgError(f"lane name {name!r}")
    return f"$HOME/{CELLS}/{name}"


_TGZ: dict = {}


def package_tgz(tids: list[str], allowed: dict, ref: str | None = None, strip: bool = False) -> tuple[bytes, dict, int]:
    """One tar.gz of the lane's packages (members <TID>/..., dirs 0700, files 0600 or 0700, IGNORE left out), cached per
    staged dir (an in-repo package's staged copy is per commit, so never changes). -> (data, task.json sha256s, raw
    bytes). strip (task_package_text): each file through strip_text; the shas stay the original task.json's."""
    import fnmatch
    import io
    key = tuple((t, str(staged(t, allowed[t], ref))) for t in tids)
    if strip:
        return _package_tgz_stripped(key)
    if key in _TGZ:
        return _TGZ[key]
    buf, shas, raw = io.BytesIO(), {}, 0

    def keep(ti: tarfile.TarInfo):
        if any(fnmatch.fnmatch(part, pat) for part in Path(ti.name).parts for pat in IGNORE):
            return None
        ti.uid = ti.gid = 0
        ti.uname = ti.gname = ""
        ti.mode = 0o700 if ti.isdir() or ti.mode & 0o100 else 0o600
        return ti
    with tarfile.open(fileobj=buf, mode="w:gz", compresslevel=6) as tf:
        for t, src in key:
            shas[t] = task_sha(Path(src))
            raw += sum(p.stat().st_size for p in Path(src).rglob("*") if p.is_file())
            tf.add(src, arcname=t, filter=keep)
    out = (buf.getvalue(), shas, raw)
    if all(Path(src).resolve() != (REPO / "tasks" / t).resolve() for t, src in key):
        _TGZ[key] = out
    return out


SEALED_ID_RE = re.compile(rf"(?<![A-Za-z0-9]){TIDS.TID}(?!\d)")


def sealed_text_check(data: bytes, sealed: set[str]) -> list[str]:
    """Every text file of a package tar.gz (members <TID>/...) that names a sealed task other than its own package's:
    ['<member>:<line>: id A', ...] (labels in sorted order of the sealed ids; never an id). Binary files are skipped."""
    import io
    label = {t: chr(65 + i) if i < 26 else f"A{i}" for i, t in enumerate(sorted(sealed))}
    bad = []
    with tarfile.open(fileobj=io.BytesIO(data)) as tf:
        for m in tf.getmembers():
            if not m.isfile():
                continue
            b = tf.extractfile(m).read()
            if b"\0" in b[:8192]:
                continue
            host = m.name.split("/", 1)[0]
            for i, line in enumerate(b.decode("utf-8", errors="replace").splitlines(), 1):
                ids = sorted(set(SEALED_ID_RE.findall(line)) & sealed - {host})
                if ids:
                    bad.append(f"{m.name}:{i}: id {','.join(label[t] for t in ids)}")
    return bad


def _package_tgz_stripped(key: tuple) -> tuple[bytes, dict, int]:
    import fnmatch
    import io
    ck = ("strip", key)
    if ck in _TGZ:
        return _TGZ[ck]
    buf, shas, raw = io.BytesIO(), {}, 0
    with tarfile.open(fileobj=buf, mode="w:gz", compresslevel=6) as tf:
        for t, src in key:
            src = Path(src)
            shas[t] = task_sha(src)
            paths = [src, *sorted(src.rglob("*"))]
            for p in paths:
                rel = p.relative_to(src).as_posix()
                if rel != "." and any(fnmatch.fnmatch(part, pat) for part in Path(rel).parts for pat in IGNORE):
                    continue
                if p.is_symlink() or not (p.is_dir() or p.is_file()):
                    continue
                ti = tarfile.TarInfo(t if rel == "." else f"{t}/{rel}")
                st = p.stat()
                ti.mtime, ti.uid, ti.gid, ti.uname, ti.gname = int(st.st_mtime), 0, 0, "", ""
                if p.is_dir():
                    ti.type, ti.mode = tarfile.DIRTYPE, 0o700
                    tf.addfile(ti)
                    continue
                data = p.read_bytes()
                raw += len(data)
                data = strip_text(rel, data)
                ti.size, ti.mode = len(data), 0o700 if st.st_mode & 0o100 else 0o600
                tf.addfile(ti, io.BytesIO(data))
    out = (buf.getvalue(), shas, raw)
    if all(Path(src).resolve() != (REPO / "tasks" / t).resolve() for t, src in key):
        _TGZ[ck] = out
    return out


def _ssh_bytes(box, remote: str, data: bytes, timeout: int) -> tuple[int, str, str]:
    """B.ssh with binary stdin (the package tarball). Tests: B.set_ssh_runner sees stdin = "<N bytes tar.gz>"."""
    from stage import box as B   # noqa: PLC0415
    if B._ssh_runner is not None:
        return B._ssh_runner(box, remote, timeout, f"<{len(data)} bytes tar.gz>")
    try:
        p = subprocess.run(box.argv(remote, timeout), input=data, capture_output=True, timeout=timeout + 30,
                           env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
    except subprocess.TimeoutExpired:
        return 124, "", "local timeout"
    return p.returncode, p.stdout.decode(errors="replace"), p.stderr.decode(errors="replace")


def put(box, name: str, specs: list[dict], ref: str | None = None, allowed: dict | None = None) -> dict:
    """Send the lane's packages to ~/jh/cells/<lane>/tasks/ (0700) before the lane starts: ONE ssh with the tar.gz on
    stdin (mkdir + unpack). Measured to ap-northeast-1 (ssh round trip 2.0 s): mkdir ssh + rsync 6.4 s, this 3.5-4.0 s;
    the package inside the launch script's heredoc was slower (6.8 s: bash reads a piped script byte by byte).
    -> {tids, bytes (raw), gz, s, task_json_sha256}. Refuses a task the exam does not allow on a box."""
    t0 = time.time()
    tids = lane_tids(specs)
    allowed = allowed if allowed is not None else allowed_dirs()
    bad = [t for t in tids if t not in allowed]
    if bad:
        raise CellPkgError(f"lane {name}: task(s) {bad} not allowed on a box by the exam (stage.firsttime.bundle_tids)")
    d = lane_dir(name)
    strip = text_on()
    data, shas, raw = package_tgz(tids, allowed, ref, strip=True) if strip else package_tgz(tids, allowed, ref)
    if strip:   # the box copy is what Jane's library can read (its own cell): no sealed task's id may be in its text
        sealed = set(sealed_all())
        try:
            sealed |= set(sealed_tids(exam_path=os.environ["JH_EXAM"])) if os.environ.get("JH_EXAM") else set()
        except CellPkgError:
            pass
        if not sealed:
            raise CellPkgError(f"lane {name}: no sealed set to check the stripped package against (refusing to send)")
        bad = sealed_text_check(data, sealed)
        if bad:
            raise CellPkgError(f"lane {name}: the stripped package names a sealed task: {'; '.join(bad[:10])}"
                               f"{' ...' if len(bad) > 10 else ''}")
    remote = "bash -c " + shlex.quote(
        f"umask 077; mkdir -p $HOME/{CELLS} && chmod 700 $HOME/{CELLS} && rm -rf {d} && mkdir -p {d}/tasks && "
        f"timeout 300 tar -xzf - -C {d}/tasks --no-same-owner && echo ok || {{ rm -rf {d}; exit 1; }}")
    rc, out, err = _ssh_bytes(box, remote, data, 600)
    if rc != 0 or "ok" not in out:
        raise CellPkgError(f"{box.name}: package {tids} -> {d} rc={rc} {(err or out)[-200:]}")
    out = {"tids": tids, "bytes": raw, "gz": len(data), "s": round(time.time() - t0, 2), "task_json_sha256": shas}
    if strip:
        out["text"] = STRIPPED
    return out


def lane_lines(name: str, lab_commit: str | None, src_content: str | None = None) -> str:
    """lane.sh lines (after the env): the lane's tasks root, and the package (+ the lane's episode stages) removed
    however the lane ends (normal exit, TERM from the runner's stop, HUP, INT).

    The lane's `tasks` Python package is ~/jh/cells/<lane>/tasks (first on PYTHONPATH): the cell's package dir +
    symlinks to every non-task entry of the bundle's tasks/ (__init__.py, kit, ...). Task code is imported as
    `tasks.<TID>.routine` and a task's USD names the kit's textures as `../../kit/...`, so both must resolve beside
    the package (smoke Nov 24: without this, ModuleNotFoundError tasks.<TID> and missing dressing textures).
    `tasks.kit.ROOT` resolves the symlink to the bundle's tasks/ (no packages under the key)."""
    from stage import box as B   # noqa: PLC0415
    d = lane_dir(name)
    src = B.src_home(src_content) if src_content is not None else "$HOME/jh/src"
    gen = f" $HOME/jh/lab/{lab_commit}/learning/eval/_gen/{name}" if lab_commit and re.match(r"^[A-Za-z0-9._-]+$", lab_commit) else ""
    return (f"# D108 rule 7 (exam task_packages): this lane's task package only; removed when the lane ends\n"
            f"if [ -d {d}/tasks ]; then   # a lane with a package (P4a-only lanes have none)\n"
            f"  for x in {src}/tasks/* {src}/tasks/.[!.]*; do n=${{x##*/}}; case $n in T[0-9][0-9][0-9]|T[0-9][0-9][0-9][0-9]|'*'|'.[!.]*') ;; "
            f"*) [ -e \"$x\" ] && ln -sfn \"$x\" {d}/tasks/\"$n\";; esac; done\n"
            f"  export PYTHONPATH={d}${{PYTHONPATH:+:$PYTHONPATH}}\n"
            f"fi\n"
            f"export JH_TASKS_DIRS={d}/tasks\n"
            f"gone() {{ rm -rf {d}{gen}; }}\n"
            "trap gone EXIT\ntrap 'gone; exit 143' TERM\ntrap 'gone; exit 129' HUP\ntrap 'gone; exit 130' INT\n")


def sweep_lines(name: str) -> str:
    """Launch-script lines (before lane.sh starts): remove ~/jh/cells/<x> of every lane that is gone (its pid dead,
    or no pid file and the dir older than SWEEP_MIN min: a lane being launched has no pid yet)."""
    return (f"for c in $HOME/{CELLS}/*/; do [ -d \"$c\" ] || continue; n=$(basename \"$c\"); [ \"$n\" = \"{name}\" ] && continue\n"
            "  p=$(cat ~/jane-lanes/\"$n\"/pid 2>/dev/null | head -c 20)\n"
            "  if [[ \"$p\" =~ ^[0-9]+$ ]] && [ \"$p\" -gt 1 ] && kill -0 \"$p\" 2>/dev/null; then continue; fi\n"
            f"  if [ -z \"$p\" ] && [ -n \"$(find \"$c\" -maxdepth 0 -mmin -{SWEEP_MIN})\" ]; then continue; fi\n"
            "  rm -rf \"$c\"; echo \"$(date -u +%FT%TZ) swept $n\" >> $HOME/jh/cells.log\n"
            "done\n")


def cleanup_cmd(name: str, lab_commit: str | None = None, runs: bool = False) -> str:
    """What the runner removes at stop / cleanup of a lane under the key: its package, its episode stages (lab
    learning/eval/_gen/<lane>; every lab tree when lab_commit is None) and, with runs=True (cleanup: every result is
    pulled by then), its run dir (plan.json and spec.json carry the task's work order)."""
    lab = lab_commit if lab_commit and re.match(r"^[A-Za-z0-9._-]+$", lab_commit) else "*"
    parts = [lane_dir(name), f"$HOME/jh/lab/{lab}/learning/eval/_gen/{name}"]
    if runs:
        parts.append(f"$HOME/jh/runs/*/{name}")
    return "rm -rf " + " ".join(parts)


# ------------------------------------------------------------------------------------------------ scan / purge
SCAN_PY = r'''
import glob, json, os, re, sys, time
H = os.path.expanduser("~")
TID = re.compile(r"^T\d{3,4}$")
def alive(pid):
    if pid <= 1:
        return False
    try:
        os.kill(pid, 0)
        st = open("/proc/%d/stat" % pid).read()
        return st[st.rindex(")") + 2] != "Z"
    except Exception:
        return False
live = {}
for d in glob.glob(H + "/jane-lanes/*/pid"):
    try:
        p = int(open(d).read().split()[0])
    except Exception:
        continue
    if alive(p):
        live[d.split("/")[-2]] = p
lanes = {}
for name in live:
    plans = glob.glob(H + "/jh/runs/*/" + name + "/plan.json")
    own, src = [], None
    for pl in plans:
        try:
            eps = json.load(open(pl)).get("episodes") or []
            own += [e.get("task") for e in eps if TID.match(str(e.get("task") or ""))]
            sh = open(os.path.join(os.path.dirname(pl), "lane.sh")).read()
            m = re.search(r"/jh/srcs/([A-Za-z0-9]+)", sh)
            src = m.group(1) if m else ("legacy" if "/jh/src:" in sh or "/jh/src " in sh else None)
        except Exception:
            pass
    lanes[name] = {"own": sorted(set(own)), "src": src}
runs = {}
for d in glob.glob(H + "/jh/runs/*/*/"):
    name = d.rstrip("/").split("/")[-1]
    try:
        t = sorted(x for x in os.listdir(d) if TID.match(x))
    except Exception:
        t = []
    if t:
        runs["/".join(d.rstrip("/").split("/")[-2:])] = {"live": name in live, "tids": t}
gen = sorted(d.rstrip("/")[len(H) + 1:] for d in glob.glob(H + "/jh/lab/*/learning/eval/_gen/*/"))
pk = []
skip = (H + "/jh/lab/", H + "/isaaclab3", H + "/IsaacSim", H + "/.cache", H + "/jh/pydeps", H + "/renders",
        H + "/jh/runs/")
for root, dirs, files in os.walk(H):
    if root.startswith(skip) or root.count("/") - H.count("/") > 8:
        dirs[:] = []
        continue
    for d in list(dirs):
        if TID.match(d) and os.path.isfile(os.path.join(root, d, "task.json")):
            pk.append(os.path.join(root, d)[len(H) + 1:])
out = {"ts": time.time(), "live": lanes, "packages": sorted(pk), "runs": runs, "gen": gen}
print("CELLSCAN " + json.dumps(out))
'''


def scan(box) -> dict:
    """Every task package (a T### dir with a task.json) under the box user's home (outside the lab tree and the Isaac
    install) and every live lane's own tasks."""
    from stage import box as B   # noqa: PLC0415
    rc, out, err = B.bash(box, "timeout 100 python3 - <<'PYEOF'\n" + SCAN_PY + "\nPYEOF\n", 130)
    line = next((x for x in out.splitlines() if x.startswith("CELLSCAN ")), None)
    if rc != 0 or line is None:
        raise CellPkgError(f"{box.name}: scan rc={rc} {(err or out)[-300:]}")
    return json.loads(line[len("CELLSCAN "):])


def outside(rep: dict) -> list[str]:
    """Packages on the box that are not a live lane's own task in that lane's cells dir: what D108 rule 7 forbids
    under the key ('<path>' each)."""
    bad = []
    for p in rep.get("packages") or []:
        parts = p.split("/")
        if len(parts) == 5 and parts[0] == "jh" and parts[1] == "cells" and parts[3] == "tasks":
            ln = (rep.get("live") or {}).get(parts[2])
            if ln is not None and parts[4] in ln.get("own", []):
                continue
        bad.append(p)
    return bad


PURGE_PY = r"""
import glob, json, os, re, shutil, sys, time
P = json.loads(sys.argv[1])
H = os.path.expanduser("~")
NOW = time.time()
TID = re.compile(r"^T\d{3,4}$")
ME = os.getpid()
def alive(pid):
    if pid <= 1:
        return False
    try:
        os.kill(pid, 0)
        st = open("/proc/%d/stat" % pid).read()
        return st[st.rindex(")") + 2] != "Z"
    except Exception:
        return False
def read(p, n=1 << 20):
    try:
        with open(p, "rb") as f:
            return f.read(n).decode(errors="replace")
    except Exception:
        return ""
# 1. what is in use: live lanes (pid files), every live process's argv, cwd and environment (same user), the runner's
#    ledger (lanes reserved on this box, every active job's run-dir prefix), the caller's --keep bundles
live = set()
for f in glob.glob(H + "/jane-lanes/*/pid"):
    try:
        if alive(int(read(f, 64).split()[0])):
            live.add(f.split("/")[-2])
    except Exception:
        pass
refs = []
busy = []
for d in glob.glob("/proc/[0-9]*"):
    pid = int(d.rsplit("/", 1)[1])
    if pid == ME:
        continue
    try:
        if os.stat(d).st_uid != os.getuid():
            continue
    except Exception:
        continue
    argv = read(d + "/cmdline").split("\0")
    cmd = " ".join(argv)
    if "JHPURGE" in cmd:   # this purge's own shell / timeout (the script text is not a use)
        continue
    env = read(d + "/environ").replace("\0", " ")
    try:
        cwd = os.readlink(d + "/cwd")
    except Exception:
        cwd = ""
    text = " ".join((cmd, env, cwd)).replace("$HOME", H).replace("~/", H + "/")
    refs.append(text)
    a0 = (argv[0].split() or [""])[0]
    if (a0 == "rsync" or a0.endswith("/rsync")) and "--server" in cmd and any(x in cmd for x in ("jh/srcs", "jh/lab", "jh/cells")):
        busy.append("rsync pid %d" % pid)
used_lanes = live | set(P.get("keep_lanes") or [])
lane_text = ""
for n in used_lanes:
    for sh in glob.glob(H + "/jh/runs/*/" + n + "/lane.sh"):
        lane_text += read(sh) + "\n"
lane_text = lane_text.replace("$HOME", H).replace("~/", H + "/")
def in_use(path):
    path = path.rstrip("/")
    for t in refs + [lane_text]:
        i = t.find(path)
        while i >= 0:
            nxt = t[i + len(path): i + len(path) + 1]
            if nxt in ("", "/", ":", " ", ";", "'", '"', "\n"):
                if os.environ.get("JH_PURGE_DEBUG"):
                    sys.stderr.write("in_use %s: %r\n" % (path, t[max(0, i - 80): i + len(path) + 20]))
                return True
            i = t.find(path, i + 1)
    return False
out = []
def gone(kind, path, tids=()):
    line = {"do": "WOULD" if P.get("dry") else "REMOVED", "kind": kind, "path": path[len(H) + 1:], "tids": sorted(tids)}
    if not P.get("dry"):
        try:
            shutil.rmtree(path) if os.path.isdir(path) and not os.path.islink(path) else os.unlink(path)
        except FileNotFoundError:
            pass
        except Exception as e:
            line = {**line, "do": "FAILED", "why": repr(e)[:120]}
    out.append(line)
def kept(kind, path, why, tids=()):
    out.append({"do": "KEPT", "kind": kind, "path": path[len(H) + 1:], "why": why, "tids": sorted(tids)})
def tids_in(d):
    try:
        return [x for x in os.listdir(d) if TID.match(x) and os.path.isfile(os.path.join(d, x, "task.json"))]
    except Exception:
        return []
grace = float(P.get("prep_grace_min") or 30) * 60
KINDS = set(P.get("kinds") or ("bundle", "legacy", "cells", "gen", "run"))
def started(pid):   # a process's start (epoch s)
    try:
        st = read("/proc/%d/stat" % pid).rsplit(")", 1)[1].split()
        up = float(read("/proc/uptime").split()[0])
        return NOW - up + int(st[19]) / os.sysconf("SC_CLK_TCK")
    except Exception:
        return NOW
oldest = NOW
for d in glob.glob("/proc/[0-9]*"):
    pid = int(d.rsplit("/", 1)[1])
    try:
        if pid == ME or os.stat(d).st_uid != os.getuid():
            continue
    except Exception:
        continue
    t = (read(d + "/cmdline") + " " + read(d + "/environ")).replace("\0", " ")
    if "JHPURGE" not in t and ("/jh/" in t or "~/jh" in t):
        oldest = min(oldest, started(pid))
# authoring boxes: a bundle written or import-checked after (the oldest running job here, or booking) - 30 min is kept
cutoff = min(float(P.get("keep_newer_than") or NOW), oldest) - 1800 if P.get("authoring") else None
def touched(d):
    ts = [os.path.getmtime(d)]
    for f in ("IMPORTS.json", "VERSION"):
        try:
            ts.append(os.path.getmtime(os.path.join(d, f)))
        except Exception:
            pass
    return max(ts)
if busy:
    print("JHPURGE " + json.dumps({"busy": busy, "lines": [], "live": sorted(live)}))
    sys.exit(0)
# 2. bundles that carry task packages (a whole dir goes: a runner that wants it again re-syncs it, IMPORTS.json too)
for d in sorted(glob.glob(H + "/jh/srcs/*/")):
    d = d.rstrip("/")
    t = tids_in(d + "/tasks")
    if not t:
        continue
    c = os.path.basename(d)
    imp = os.path.exists(d + "/IMPORTS.json")
    if "bundle" not in KINDS:
        continue
    if c in (P.get("keep_bundles") or []):
        kept("bundle", d, "--keep", t)
    elif cutoff is not None and touched(d) > cutoff:
        kept("bundle", d, "written after the oldest running job / booking here - 30 min", t)
    elif in_use(d):
        kept("bundle", d, "a live lane or process names it", t)
    elif not imp and NOW - os.path.getmtime(d) < grace:
        kept("bundle", d, "being installed (no IMPORTS.json yet)", t)
    else:
        gone("bundle", d, t)
# 3. the legacy ~/jh/src (lineage 2's runners): its packages only
leg = H + "/jh/src"
t = tids_in(leg + "/tasks") if "legacy" in KINDS else []
if t:
    if in_use(leg):
        kept("legacy", leg, "a live lane or process names it", t)
    else:
        for x in t:
            gone("legacy-package", leg + "/tasks/" + x, [x])
# 4. per-cell package dirs, episode stages and run dirs of lanes that are gone
slugs = set(P.get("keep_slugs") or [])
for d in (sorted(glob.glob(H + "/jh/cells/*/")) if "cells" in KINDS else []):
    d = d.rstrip("/")
    n = os.path.basename(d)
    if n in used_lanes or in_use(d):
        kept("cells", d, "a live or reserved lane", tids_in(d + "/tasks"))
    elif NOW - os.path.getmtime(d) < 15 * 60:
        kept("cells", d, "a lane being launched (no pid yet)", tids_in(d + "/tasks"))
    else:
        gone("cells", d, tids_in(d + "/tasks"))
for d in (sorted(glob.glob(H + "/jh/lab/*/learning/eval/_gen/*/")) if "gen" in KINDS else []):
    d = d.rstrip("/")
    n = os.path.basename(d)
    if n in used_lanes or any(n.startswith(s + "-") for s in slugs) or in_use(d) or any("/" + n in r for r in refs):
        kept("gen", d, "a live or reserved lane, or a running process")
    elif NOW - os.path.getmtime(d) < P["runs_age_h"] * 3600:
        kept("gen", d, "younger than %s h" % P["runs_age_h"])
    else:
        gone("gen", d)
for d in (sorted(glob.glob(H + "/jh/runs/*/*/")) if "run" in KINDS else []):
    d = d.rstrip("/")
    n, slug = os.path.basename(d), os.path.basename(os.path.dirname(d))
    t = [x for x in os.listdir(d) if TID.match(x)] if os.path.isdir(d) else []
    if n in used_lanes or slug in slugs or in_use(d):
        kept("run", d, "a live lane or an active job", t)
    elif NOW - os.path.getmtime(d) < P["runs_age_h"] * 3600:
        kept("run", d, "younger than %s h" % P["runs_age_h"], t)
    else:
        gone("run", d, t)
for d in glob.glob(H + "/jh/runs/*/"):
    try:
        if not P.get("dry") and not os.listdir(d):
            os.rmdir(d)
    except Exception:
        pass
print("JHPURGE " + json.dumps({"busy": [], "lines": out, "live": sorted(live)}))
"""


SEALED_PY = r"""
import glob, json, os, re, shutil, sys, time
P = json.loads(PARAMS)
H = os.path.expanduser("~")
UID = os.getuid()
ME = os.getpid()
TIDS = sorted(P["tids"])
NAME = re.compile(r"(^|[^0-9A-Za-z])(" + "|".join(TIDS) + r")([^0-9]|$)")
TEXT = re.compile(r"\b(" + "|".join(TIDS) + r")\b")
SKIP = [H + x for x in ("/isaaclab3", "/IsaacSim", "/.cache", "/.local", "/.nv", "/jh/pydeps", "/jh/vlmwheels", "/snap",
                        "/.npm", "/.cargo", "/.rustup", "/jh/libs", "/jh/harness", "/jh/vla", "/jh/vlm")]
SUFFIX = (".json", ".jsonl", ".sh", ".log", ".txt", ".usda", ".py", ".toml", ".md", ".yaml", ".yml", ".csv", ".orb")
LAB = H + "/jh/lab/"
def read(p, n=1 << 20):
    try:
        with open(p, "rb") as f:
            return f.read(n).decode(errors="replace")
    except Exception:
        return ""
def owned(p):
    try:
        return os.lstat(p).st_uid == UID
    except Exception:
        return False
def rel(p):
    return p[len(H) + 1:] if p.startswith(H + "/") else p
def unit(path):
    # what goes with a hit: a lane run dir, an episode-stage lane dir, else the hit itself
    parts = rel(path).split("/")
    if parts[:2] == ["jh", "runs"] and len(parts) >= 4:
        return H + "/" + "/".join(parts[:4])
    if parts[:2] == ["jh", "lab"] and len(parts) >= 7 and parts[3:6] == ["learning", "eval", "_gen"]:
        return H + "/" + "/".join(parts[:7])
    return path
hits, mentions, mention_files = {}, {}, []
def add(kind, path, tid):
    u = unit(path)
    hits.setdefault(u, {"kind": kind, "tid": tid})
for root in [H] + [r for r in P.get("extra_roots", ["/tmp", "/dev/shm"]) if os.path.isdir(r)]:
    for dp, dirs, files in os.walk(root):
        if any(dp == x or dp.startswith(x + "/") for x in SKIP) or (root != H and not owned(dp)):
            dirs[:] = []
            continue
        if dp.startswith(LAB):   # the lab tree: only its episode stages (learning/eval/_gen)
            sub = dp[len(LAB):].split("/")
            want = {1: "learning", 2: "eval", 3: "_gen"}.get(len(sub))
            if want is not None:
                dirs[:] = [d for d in dirs if d == want]
                files = []
        for d in list(dirs):
            m = NAME.search(d)
            if m:
                full = os.path.join(dp, d)
                add("package" if os.path.isfile(os.path.join(full, "task.json")) else "dir", full, m.group(2))
                dirs.remove(d)
        for f in files:
            full = os.path.join(dp, f)
            m = NAME.search(f)
            if m:
                add("file", full, m.group(2))
                continue
            if not f.endswith(SUFFIX) or (dp.startswith(H + "/jh/runs/") and f not in ("plan.json", "lane.sh")):
                continue   # a lane run dir is named by its plan; its episode dirs are named by their task (above)
            try:
                if os.path.getsize(full) > (512 << 10):
                    continue
            except Exception:
                continue
            t = TEXT.search(read(full, 512 << 10))
            if not t:
                continue
            r = rel(full)
            if r.startswith("jh/runs/") or "/learning/eval/_gen/" in r:
                add("text", full, t.group(1))     # a lane's plan / spec / stage naming it: the lane's dir goes
            else:                                  # e.g. kit docs or tests in a bundle: reported, never removed
                k = "/".join(r.split("/")[:2])
                mentions[k] = mentions.get(k, 0) + 1
                if len(mention_files) < 300:
                    mention_files.append(r)
def alive(pid):
    try:
        os.kill(pid, 0)
        st = read("/proc/%d/stat" % pid)
        return st[st.rindex(")") + 2] != "Z"
    except Exception:
        return False
using = {}
for d in glob.glob("/proc/[0-9]*"):
    pid = int(d.rsplit("/", 1)[1])
    if pid == ME or not owned(d):
        continue
    text = read(d + "/cmdline").replace("\0", " ") + " " + read(d + "/environ").replace("\0", " ")
    if "JHSEALED" in text:
        continue
    try:
        text += " " + os.readlink(d + "/cwd")
    except Exception:
        pass
    text = text.replace("$HOME", H).replace("~/", H + "/")
    for u in hits:
        base = u.rsplit("/tasks/", 1)[0] if "/jh/srcs/" in u or "/jh/cells/" in u else u
        if base in text:
            using.setdefault(u, []).append(pid)
lanes_live = []
for f in glob.glob(H + "/jane-lanes/*/pid"):
    try:
        if alive(int(read(f, 64).split()[0])):
            lanes_live.append(f.split("/")[-2])
    except Exception:
        pass
out = {"hits": [], "mentions": mentions, "mention_files": mention_files, "refused": None, "lanes_live": lanes_live}
if P.get("lane_box") and using and not P.get("verify"):
    out["refused"] = "a live process on this lane box uses a sealed task's dir: nothing removed"
for u, h in sorted(hits.items()):
    row = {"path": rel(u), "kind": h["kind"], "tid": h["tid"], "in_use_by": using.get(u, [])}
    if P.get("verify") or out["refused"]:
        row["do"] = "FOUND"
    else:
        try:
            shutil.rmtree(u) if os.path.isdir(u) and not os.path.islink(u) else os.unlink(u)
            row["do"] = "REMOVED"
        except FileNotFoundError:
            row["do"] = "REMOVED"
        except Exception as e:
            row["do"] = "FAILED " + repr(e)[:100]
    out["hits"].append(row)
print("JHSEALED " + json.dumps(out))
"""


def sealed_script(params: dict) -> str:
    """The sealed purge / verify, its parameters (the ids) inside the script text that travels on ssh stdin: never on a
    command line (a box's /proc shows argv)."""
    return "timeout 900 nice python3 - <<'PYEOF'\nPARAMS = " + repr(json.dumps(params)) + "\n" + SEALED_PY + "\nPYEOF\n"


def sealed_tids(exam_path: str | None = None, tids_file: str | None = None) -> list[str]:
    """The sealed tasks: a tids file (owner-only, mode 0600: a JSON list or one id per line), or an exam's held-out =
    every task any committed revision (or the file) listed under first_time.tasks that is neither its dev nor graduated."""
    if tids_file:
        st = os.stat(tids_file)
        if st.st_mode & 0o077:
            raise CellPkgError(f"{tids_file}: mode {oct(st.st_mode & 0o777)}: want 0600 (owner only)")
        txt = Path(tids_file).read_text()
        ids = json.loads(txt) if txt.lstrip().startswith("[") else txt.split()
    else:
        p = Path(exam_path).resolve()
        rel = str(p.relative_to(REPO)) if str(p).startswith(str(REPO) + "/") else None
        revs = [json.loads(p.read_text())]
        if rel:
            for r in _git(["log", "--format=%H", "origin/main", "--", rel], 60).split():
                try:
                    revs.append(json.loads(_git(["show", f"{r}:{rel}"], 60)))
                except (CellPkgError, ValueError):
                    pass
        cur = revs[0]
        keys = set().union(*[set(((e.get("first_time") or {}).get("tasks")) or {}) for e in revs])
        ids = keys - set(((cur.get("first_time") or {}).get("dev")) or []) - set(((cur.get("graduated") or {}).get("tasks")) or {})
    ids = sorted(set(ids))
    bad = [t for t in ids if not TID_RE.match(str(t))]
    if bad or not ids:
        raise CellPkgError(f"sealed ids: {len(bad)} malformed, {len(ids)} in all")
    return ids


_SEALED_ALL: dict = {}


def sealed_all(exam_path: str | None = None) -> list[str]:
    """D108 rule 12 at a lane box (lineage 10+, under the key): every task any lineage exam held out (each exam's
    committed revisions, as sealed_tids) that no exam ever examined (first-time dev or graduated in any exam file).
    Cached per process."""
    exam_path = exam_path or os.environ.get("JH_EXAM") or ""
    if exam_path in _SEALED_ALL:
        return _SEALED_ALL[exam_path]
    out, examined = set(), set()
    exams = sorted((REPO / "pack" / "exams").glob("lineage-*.json"))
    if exam_path and Path(exam_path).exists():
        exams.append(Path(exam_path))
    for ex in exams:
        try:
            out |= set(sealed_tids(exam_path=str(ex)))
        except CellPkgError:
            pass
        try:   # a task some lineage examined (first-time dev, or graduated = known) is not sealed any more
            e = json.loads(ex.read_text())
            examined |= set(((e.get("first_time") or {}).get("dev")) or []) | set(((e.get("graduated") or {}).get("tasks")) or {})
        except (OSError, ValueError):
            pass
    out -= examined
    _SEALED_ALL[exam_path] = sorted(out)
    return _SEALED_ALL[exam_path]


def sealed_gate(box) -> tuple[bool, str]:
    """Before a lane box runs a cell under the key: remove every sealed task's dirs and files there (a live process on
    one refuses: nothing is removed and the box sits out), then a --verify listing must show none. -> (ok, why)."""
    ids = sealed_all()
    if not ids:
        return True, "no sealed task"
    rep = sealed(box, ids, False, True)
    if rep.get("refused"):
        return False, f"REFUSED: {rep['refused']}"
    left = sealed(box, ids, True, True).get("hits") or []
    if left:
        return False, f"{len(left)} sealed dir(s)/file(s) still on the box after the purge"
    n = sum(1 for h in rep.get("hits") or [] if h.get("do") == "REMOVED")
    return True, f"verified: none of {len(ids)} sealed task(s) on the box ({n} removed now)"


def sealed(box, tids: list[str], verify: bool, lane_box: bool) -> dict:
    """D108 rule 12: remove (or with verify, only find) every dir or file on the box named by a sealed task (its
    packages in any bundle or cells dir, episode / run dirs, lane run dirs whose plan or specs name it, episode stages
    that reference it) under the box user's home, /tmp and /dev/shm. On an authoring box the in-use guard does not
    apply (the job loses that task); on a lane box a live process using one refuses the whole box."""
    from stage import box as B   # noqa: PLC0415
    rc, out, err = B.bash(box, sealed_script({"tids": tids, "verify": bool(verify), "lane_box": bool(lane_box)}), 960)
    line = next((x for x in out.splitlines() if x.startswith("JHSEALED ")), None)
    if rc != 0 or line is None:
        raise CellPkgError(f"{box.name}: sealed {'verify' if verify else 'purge'} rc={rc} {(err or out)[-200:]}")
    return json.loads(line[len("JHSEALED "):])


def purge_script(params: dict) -> str:
    return "timeout 500 nice python3 - " + __import__("shlex").quote(json.dumps(params)) + " <<'PYEOF'\n" + PURGE_PY + "\nPYEOF\n"


def ledger_keep(box_id: str) -> tuple[list[str], list[str]]:
    """The runner's ledger (stage.lanes): lanes reserved on this box, and the run-dir prefix of every active job."""
    from stage import lanes as L   # noqa: PLC0415
    try:
        led = json.loads(L.ledger_path().read_text())
    except (OSError, ValueError):
        return [], []
    lanes = led.get("lanes") or {}
    return (sorted(n for n, e in lanes.items() if e.get("box") == box_id),
            sorted({L.lane_prefix(e["job"]) for e in lanes.values() if e.get("job")} | {n.rsplit("-", 1)[0] for n in lanes}))


def campaign_boxes(campaign: str) -> list:
    """Running boxes of one fleet campaign (the fleet state file), as stage.box Boxes."""
    from fleet import state as fstate   # noqa: PLC0415
    from stage import box as B   # noqa: PLC0415
    st = fstate.load()
    ids = sorted(i for i, r in (st.get("boxes") or {}).items() if r.get("campaign") == campaign
                 and r.get("active", True) and r.get("state") == "running" and r.get("ip"))
    return [B.own_box(i, st) for i in ids]


def public_tids() -> set:
    """Task ids a report may print: a package on main's tasks/, or a dev / graduated task of any exam file."""
    out = {p.name for p in (REPO / "tasks").iterdir() if TID_RE.match(p.name)} if (REPO / "tasks").is_dir() else set()
    for ex in (REPO / "pack" / "exams").glob("*.json"):
        try:
            e = json.loads(ex.read_text())
        except (OSError, ValueError):
            continue
        out |= set(((e.get("first_time") or {}).get("dev")) or []) | set(((e.get("graduated") or {}).get("tasks")) or {})
    return out


def mask(tids, public: set) -> str:
    shown = [t for t in tids if t in public]
    n = len(tids) - len(shown)
    return ",".join(shown) + (f" +{n} not public" if n else "")


def bookings_start(box_id: str) -> float | None:
    """The earliest start of a live era2 booking on this box (scripts/era2_box.py's bookings.json), or None."""
    try:
        d = json.loads((Path(os.environ.get("ERA2_DIR", "/data/jane-hegemon/era2")) / "bookings.json").read_text())
    except (OSError, ValueError):
        return None
    b = d.get("bookings") or []
    b = b if isinstance(b, list) else list(b.values())
    ts = [float(x["start"]) for x in b if x.get("box") == box_id and x.get("start") and float(x.get("expiry") or 0) > time.time()]
    return min(ts) if ts else None


def purge(box, runs_age_h: float = 6.0, dry: bool = False, keep_bundles: list[str] | None = None,
          authoring: bool = False) -> dict:
    """The purge on one box (D108 rules 7, 11): bundle dirs that hold task packages, the legacy bundle's packages,
    per-cell dirs, episode stages and run dirs, unless a live lane (pid), a live process (argv, cwd, environment), a
    lane the runner's ledger reserves on this box, an active job (its run-dir prefix) or --keep names them. Nothing on a
    box mid-prepare (an rsync into ~/jh is running there, or this devbox's prepare lock for the box is held).
    -> {"busy": [...], "lines": [{do, kind, path, tids, why}], "live": [...]}"""
    import fcntl   # noqa: PLC0415
    from stage import box as B   # noqa: PLC0415
    keep_lanes, slugs = ledger_keep(box.id)
    lk_path = Path(os.environ.get("JH_STAGE_DIR", "/data/jane-hegemon/stage")) / f"prepare-{box.id}.lock"
    lk_path.parent.mkdir(parents=True, exist_ok=True)
    params = {"dry": bool(dry), "runs_age_h": float(runs_age_h), "keep_lanes": keep_lanes, "keep_slugs": slugs,
              "keep_bundles": list(keep_bundles or []), "prep_grace_min": 30}
    if authoring:   # an authoring box: bundles only (no lab tree, no run dir), none written after its running jobs began
        params.update(authoring=True, kinds=["bundle", "legacy"], keep_newer_than=bookings_start(box.id) or time.time())
    with open(lk_path, "a") as lk:
        if not dry:   # a dry run changes nothing: it never holds up the runner's prepare
            try:
                fcntl.flock(lk, fcntl.LOCK_EX | fcntl.LOCK_NB)   # the runner's prepare / bundle sync of this box waits
            except BlockingIOError:
                return {"busy": ["a prepare or bundle sync of this box runs from this devbox"], "lines": [], "live": []}
        rc, out, err = B.bash(box, purge_script(params), 560)
    line = next((x for x in out.splitlines() if x.startswith("JHPURGE ")), None)
    if rc != 0 or line is None:
        raise CellPkgError(f"{box.name}: purge rc={rc} {(err or out)[-300:]}")
    return json.loads(line[len("JHPURGE "):])


def cli(cmd: str, box_id: str | None, campaign: str | None, runs_age_h: float = 6.0, dry: bool = False,
        keep: list[str] | None = None, keep_want: bool = False, verbose: bool = False, allow_authoring: bool = False,
        sealed_ids: list[str] | None = None, verify: bool = False) -> int:
    """`python -m stage purge-packages|scan-packages (--box ID | --campaign C)`: one box or every running box of a
    campaign. purge prints one summary line per box (+ every line with --verbose); task ids that are not public
    (main's tasks/ or an exam's dev / graduated) are counted, never printed. scan: exit 1 when a package is on a box
    outside a live lane's own cells dir (what D108 rule 7 forbids under the key)."""
    from stage import box as B   # noqa: PLC0415
    if campaign and campaign.startswith(("jh-night", "jh-mj", "jh-parity")):
        print(f"refused: {campaign} (never the night, MuJoCo or parity boxes)", file=sys.stderr)
        return 2
    if campaign == "*":   # --all: every running box of ours (lane and authoring), never night / MuJoCo / parity
        from fleet import state as fstate   # noqa: PLC0415
        st = fstate.load()
        boxes = [B.own_box(i, st) for i, r in sorted((st.get("boxes") or {}).items())
                 if r.get("active", True) and r.get("state") == "running" and r.get("ip")
                 and not str(r.get("campaign") or "").startswith(("jh-night", "jh-mj", "jh-parity"))]
    else:
        boxes = [B.resolve(box_id)] if box_id else campaign_boxes(campaign or "")
    authoring = [bx.name for bx in boxes if str((bx.extra or {}).get("campaign") or campaign or "").startswith("jh-era2-")]
    if cmd == "purge" and not dry and authoring and not allow_authoring and not sealed_ids:   # authors' validation bundles live there
        print(f"refused: {authoring} are authoring boxes (jh-era2-*): --dry-run, or --authoring (Hegemon's go, a "
              "box-share line first)", file=sys.stderr)
        return 2
    if not boxes:
        print("no running box", file=sys.stderr)
        return 1
    if sealed_ids:
        return sealed_cli(boxes, sealed_ids, verify or cmd == "scan", {bx.name for bx in boxes} - set(authoring))
    keep = list(keep or [])
    if keep_want:   # the bundle this environment's runner dispatches with (JH_EXAM, JH_SRC_REF): kept, no re-sync
        keep.append(B.want_src())
    pub = public_tids()
    rc = 0
    for bx in boxes:
        try:
            if cmd == "scan":
                rep = scan(bx)
                rep["outside_live_cells"] = outside(rep)
                print(json.dumps({"box": bx.name, **rep}))
                rc = rc or (1 if rep["outside_live_cells"] else 0)
                continue
            rep = purge(bx, runs_age_h, dry, keep, authoring=bx.name in authoring)
        except CellPkgError as e:
            print(f"{bx.name}: {e}", file=sys.stderr)
            rc = 1
            continue
        if rep.get("busy"):
            print(f"{bx.name} ({bx.id}): BUSY, nothing done: {'; '.join(rep['busy'])}")
            continue
        lines = rep.get("lines") or []
        go = [x for x in lines if x["do"] in ("WOULD", "REMOVED")]
        fail = [x for x in lines if x["do"] == "FAILED"]
        by = {}
        for x in go:
            by.setdefault(x["kind"], []).append(x)
        pk = sorted({t for x in go if x["kind"] in ("bundle", "legacy-package", "cells") for t in x["tids"]})
        npk = sum(len(x["tids"]) for x in go if x["kind"] in ("bundle", "legacy-package", "cells"))
        kept_b = [x for x in lines if x["do"] == "KEPT" and x["kind"] == "bundle"]
        verb = "would remove" if dry else "removed"
        print(f"{bx.name} ({bx.id}): {verb} {len(by.get('bundle', []))} bundle dir(s) + {len(by.get('legacy-package', []))} "
              f"legacy package(s) + {len(by.get('cells', []))} cells dir(s): {npk} package(s) of {len(pk)} task(s) "
              f"[{mask(pk, pub)}]; {len(by.get('run', []))} run dir(s), {len(by.get('gen', []))} stage dir(s); kept "
              f"{len(kept_b)} bundle(s) in use; live lanes {len(rep.get('live') or [])}" + (f"; FAILED {len(fail)}" if fail else ""))
        if verbose:
            for x in lines:
                print(f"  {x['do']} {x['kind']} ~/{x['path']} [{mask(x.get('tids') or [], pub)}] {x.get('why', '')}".rstrip())
        rc = rc or (1 if fail else 0)
    return rc


def sealed_cli(boxes: list, tids: list[str], verify: bool, lane_boxes: set) -> int:
    """D108 rule 12: remove (verify: only find) the sealed tasks' dirs and files on every box. Prints counts only, never
    an id. Exit 0 = none left anywhere; 1 = some found (verify) or a failure; 3 = a lane box had a sealed task in use
    (refused there: tell Hegemon at once)."""
    rc = 0
    for bx in boxes:
        lane = bx.name in lane_boxes
        try:
            rep = sealed(bx, tids, verify, lane)
        except CellPkgError as e:
            print(f"{bx.name}: {str(e)[:200]}")
            rc = rc or 1
            continue
        hits = rep.get("hits") or []
        kinds: dict = {}
        for h in hits:
            kinds[h["kind"]] = kinds.get(h["kind"], 0) + 1
        used = [h for h in hits if h.get("in_use_by")]
        left = [h for h in hits if h["do"] != "REMOVED"]
        n_t = len({h["tid"] for h in hits})
        verb = "found" if verify or rep.get("refused") else "removed"
        print(f"{bx.name} ({bx.id}) [{'lane box' if lane else 'authoring box'}]: {verb} {len(hits)} sealed dir(s)/file(s) "
              f"of {n_t} sealed task(s) {json.dumps(kinds, sort_keys=True)}; in use by a live process: {len(used)}; "
              f"left: {len(left)}; text mentions elsewhere (not removed): {sum((rep.get('mentions') or {}).values())} "
              f"{json.dumps(rep.get('mentions') or {}, sort_keys=True)}" + (f"; REFUSED: {rep['refused']}" if rep.get("refused") else ""))
        if rep.get("refused"):
            print(f"!!! {bx.name}: a LIVE process on a lineage lane box uses a sealed task: nothing removed. Tell Hegemon now.")
            rc = 3
        elif left:
            rc = rc or 1
    return rc


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("scan", "purge"):
        add_args(sub.add_parser(name), name == "purge")
    a = ap.parse_args(argv)
    return run_args(a.cmd, a)


def add_args(pp, purge_args: bool) -> None:
    g = pp.add_mutually_exclusive_group(required=True)
    g.add_argument("--box")
    g.add_argument("--campaign")
    g.add_argument("--all", dest="campaign", action="store_const", const="*",
                   help="every running box of ours, lane and authoring (never night / MuJoCo / parity)")
    if purge_args:
        pp.add_argument("--dry-run", action="store_true", help="only list what would go")
        pp.add_argument("--runs-age-h", type=float, default=6.0, help="run dirs / stages of gone lanes older than this")
        pp.add_argument("--keep", action="append", default=[], help="a bundle content id (c...) to keep")
        pp.add_argument("--keep-want", action="store_true", help="keep this environment's runner bundle (B.want_src)")
        pp.add_argument("-v", "--verbose", action="store_true")
        pp.add_argument("--sealed-of", help="D108 rule 12: an exam json: remove only its sealed (held-out) tasks' dirs "
                        "and files, everywhere on the box (ids never printed)")
        pp.add_argument("--tids-file", help="as --sealed-of, the ids from a 0600 file (JSON list or one per line)")
        pp.add_argument("--sealed-all", help="as --sealed-of, but every task ANY lineage exam holds sealed and none examined "
                        "(sealed_all: the set a lane box's sealed gate removes), with this exam json added (ids never printed)")
        pp.add_argument("--verify", action="store_true", help="with --sealed-of / --tids-file / --sealed-all: only list; exit 1 "
                        "if any is left")
        pp.add_argument("--authoring", action="store_true", help="allow a real run on jh-era2-* boxes: bundles only, none "
                        "written after the box's oldest running job / booking - 30 min")


def run_args(cmd: str, a) -> int:
    ids = None
    if getattr(a, "sealed_all", None):   # Hegemon 20:58Z: the boundary purge of every lineage's sealed set
        ids = sealed_all(a.sealed_all)
    elif getattr(a, "sealed_of", None) or getattr(a, "tids_file", None):
        ids = sealed_tids(getattr(a, "sealed_of", None), getattr(a, "tids_file", None))
    elif getattr(a, "verify", False):
        print("--verify needs --sealed-of, --tids-file or --sealed-all", file=sys.stderr)
        return 2
    return cli(cmd, a.box, a.campaign, getattr(a, "runs_age_h", 6.0), getattr(a, "dry_run", False),
               getattr(a, "keep", []), getattr(a, "keep_want", False), getattr(a, "verbose", False),
               getattr(a, "authoring", False), ids, getattr(a, "verify", False))


if __name__ == "__main__":
    sys.exit(main())
