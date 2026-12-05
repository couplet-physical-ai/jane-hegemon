"""GPU training jobs for the crystallizer night (lineage 4+, exam `night.gpu_train`, D53).

From inside the night sandbox Jane runs `train --dir jobs/NAME` (the client below, in the workspace's bin/). The night
driver's TrainService (polled with the rehearsal service) then:

1. checks tonight's GPU budget (Budget: the exam's per-night dollars and minutes, the per-job minutes, the recipe's
   `gpu_train` knobs; fail closed: no price, no box or no budget left = refused, and the night goes on on the CPU);
2. copies the job's inputs OUT of the workspace into a bundle (shiftlogs/, lib/, jobs/NAME/: never a run dir) and
   checks every file against the morning's train-only snapshot (night.trainset: LeakError = refused, nothing sent);
3. runs `python3 train.py` on one of our own GPU lane boxes (BoxRunner) inside bubblewrap as the unprivileged user
   `jtrain`: no network, only the bundle (/work/shiftlogs and /work/lib read-only, /work/jobs/NAME read-write), a
   staged python (torch, torchvision, numpy, PIL, scikit-learn: hardlinks of the box venv's packages), the night's
   stripped robot modules and the GPU device nodes. Nothing else of the box (lane results of every split live there)
   is visible. The job's wall time is bounded on the box by `timeout` and by the budget's grant;
4. meters the box time from acquisition to clean-up at the box's $/h (the full box price: conservative) into the
   night's GPU spend, which night.json and the spend tracker report;
5. copies `jobs/NAME/out/` and the log back into the workspace (text through the Veil, as Jane's uid), and keeps
   every checkpoint file (by sha256) in the model store /data/jane-hegemon/models/<run>/<candidate>/<night>/<sha256>.

On ship, every checkpoint file in the shipped library is put in the store and listed by sha256 in
`models/checkpoints.json`; stage/box.py install_library verifies them on the box (exam key on only).
"""
from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
import threading
import time
import traceback
from dataclasses import dataclass, field
from pathlib import Path

from night import divjob as DJ
from night import embed as EMB
from night import trainset as TS
from veil.logs import hits

MODELS_ROOT = Path(os.environ.get("JH_MODELS_ROOT", "/data/jane-hegemon/models"))
CKPT_SUFFIXES = (".pt", ".pth", ".npz", ".npy", ".onnx", ".bin")   # what veil.reading.copy_library carries over
RESERVE_S = 1100         # worst-case box time around a job: the box-side steps' own timeouts (STEP_S) + ssh margins (D60: +200 for the diversity pre-step)
MIN_RUN_S = 60           # a grant shorter than this is no grant
OUT_MAX_MB = 200
LOG_MAX = 200_000
RECIPE_KNOBS = {"max_jobs": (0, 8), "job_max_min": (5, 120)}   # recipe.json gpu_train.* (pack.ts BOUNDS)
TRAIN_DISTS = ("torch", "torchvision", "numpy", "pillow", "scikit-learn", "pytest")
BOX_VENV = "/home/ubuntu/isaaclab3/IsaacLab/.venv"
BOX_ROOT = "/home/ubuntu/jh/train"
SANDBOX_HOST = "bench-gpu1"


def log(msg: str) -> None:
    import sys
    print(f"{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())} night-gpu: {msg}", file=sys.stderr, flush=True)


# ------------------------------------------------------------------------------------------------ the client
CLIENT = r'''#!/usr/bin/python3
"""train: run one of your training scripts on the lab's GPU machine.

    train --dir jobs/NAME [--minutes N] [--wait-min N]   run jobs/NAME/train.py there
    train --wait ID                                      pick up the answer of an earlier job
    train --status                                       GPU time used and left tonight

The job sees the same /work/shiftlogs and /work/lib you have here (read-only), its own folder /work/jobs/NAME
(writable; it starts there), the same python packages, a GPU (`torch.cuda`), and no network. When it ends, what it
wrote to /work/jobs/NAME/out/ comes back here (and its printout as jobs/NAME/train.log); everything else it wrote is
discarded. One job at a time; each one counts against tonight's GPU time from start to finish.
"""
import argparse, json, os, sys, time, uuid

SPOOL = os.environ.get("TRAIN_SPOOL") or os.path.join(os.environ.get("REHEARSE_SPOOL", "/work/.rehearse"), "train")
WORK = os.environ.get("REHEARSE_WORK", "/work")


def wait(rid, minutes):
    p = os.path.join(SPOOL, "resp", rid + ".json")
    t_end = time.time() + 60 * minutes
    while time.time() < t_end:
        if os.path.exists(p):
            try:
                with open(p) as f:
                    r = json.load(f)
            except ValueError:
                time.sleep(1)
                continue
            print(r.get("text", ""))
            return 0 if r.get("status") == "ok" else 2
        time.sleep(2)
    print(f"no answer yet for {rid}; run: train --wait {rid}")
    return 3


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dir", default="")
    ap.add_argument("--minutes", type=float, default=0)
    ap.add_argument("--wait-min", type=float, default=60)
    ap.add_argument("--wait", default="")
    ap.add_argument("--status", action="store_true")
    a = ap.parse_args()
    if a.status:
        p = os.path.join(SPOOL, "resp", "status.json")
        print(open(p).read() if os.path.exists(p) else "{}")
        return 0
    if a.wait:
        return wait(a.wait, a.wait_min)
    if not a.dir:
        ap.error("--dir jobs/NAME")
    d = os.path.abspath(a.dir if os.path.isabs(a.dir) else os.path.join(os.getcwd(), a.dir))
    if not os.path.isfile(os.path.join(d, "train.py")):
        print(f"{d}/train.py not found")
        return 2
    rid = time.strftime("%H%M%S") + "-" + uuid.uuid4().hex[:6]
    req = {"id": rid, "dir": d, "minutes": a.minutes, "ts": time.time()}
    os.makedirs(os.path.join(SPOOL, "req"), exist_ok=True)
    tmp = os.path.join(SPOOL, "req", rid + ".tmp")
    with open(tmp, "w") as f:
        json.dump(req, f)
    os.rename(tmp, os.path.join(SPOOL, "req", rid + ".json"))
    print(f"job {rid} sent ({os.path.relpath(d, WORK)}); waiting")
    sys.stdout.flush()
    return wait(rid, a.wait_min)


if __name__ == "__main__":
    sys.exit(main())
'''


def recipe_knobs(recipe: dict) -> dict:
    """The candidate's recipe `gpu_train` knobs, clamped to their bounds (the lint refuses values outside them)."""
    g = (recipe or {}).get("gpu_train") or {}
    out = {}
    for k, (lo, hi) in RECIPE_KNOBS.items():
        v = g.get(k) if isinstance(g, dict) else None
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            out[k] = int(min(hi, max(lo, v)))
    return out


def readme(key: dict, recipe: dict, k: int, *, rust: bool = False) -> str:
    """The workspace README's paragraph (only when the exam has night.gpu_train). In Jane's words: no lab internals."""
    kn = recipe_knobs(recipe)
    job_min = min(int(key["max_job_min"]), kn.get("job_max_min", 10 ** 6))
    jobs = kn.get("max_jobs")
    k1 = k + 1
    if rust:
        models_bullet = (
            f"- Models your library uses go in `lib/models/` as `.safetensors` files (with any accompanying notes or\n"
            f"  metadata); the whole `lib/` must stay under {int(key['max_library_mb'])} MB or it does not ship. What a job writes to\n"
            f"  `jobs/NAME/out/` comes back here; on the robot they are loaded in the library's own Rust code the way\n"
            f"  the hand checker does, keeping every answer of r{k1} well under 50 ms."
        )
    else:
        models_bullet = (
            f"- Models your library uses go in `lib/models/` as `.pt`, `.pth`, `.npz`, `.npy`, `.onnx` or `.bin` files; the whole\n"
            f"  `lib/` must stay under {int(key['max_library_mb'])} MB or it does not ship. On the robot the fast layer runs on its GPU:\n"
            f"  load a model the way the hand checker does (`dev = \"cuda\" if torch.cuda.is_available() else \"cpu\"`, load once,\n"
            f"  run under `torch.no_grad()`), and keep every answer of r{k1} well under 50 ms."
        )
    return f"""
## GPU machine

- `train` (in `bin/`): runs one of your training scripts on the lab's GPU machine. Put the script in
  `jobs/NAME/train.py` (any folder name) and run `timeout 5400 train --dir jobs/NAME --wait-min 80`. The job starts
  in `/work/jobs/NAME` with the same `/work/shiftlogs` and `/work/lib` you have (read-only), the same python packages,
  a GPU (`torch.cuda.is_available()`), and no network. What it writes to `jobs/NAME/out/` comes back here, with its
  printout in `jobs/NAME/train.log`; nothing else it writes comes back. Read pictures from `/work/shiftlogs` only:
  a job whose folders carry other pictures, or shift-log files that differ from this morning's, is not sent.
- Tonight's GPU time: {int(key['max_min'])} minutes in all, up to {job_min} minutes per job{f', {jobs} jobs' if jobs is not None else ''},
  one job at a time; `train --status` shows what is left. Each job counts from start to finish (copying included).
  When it is used up, `train` says so: train on the CPU here, or go without a new model.
{models_bullet}

## Variety of training data

- Every `train` job's printout starts with a `data variety` line, measured before the job runs: over the pictures it
  can read, the effective number of kinds of work, actions, rooms, light and situations (how many equally common
  groups they fall into: 1.0 means all one kind), and a picture-variety score from a fixed image model (a Vendi
  score: about how many truly different pictures; 1 means all alike). It is a measurement only and never stops a job;
  the same numbers are kept next to every model file the job writes.
- A model fit on pictures of one room learns the room, not the action. The hand checker in your library is the
  example: frozen ImageNet features with a head fit on 80 pictures of hands from one lab answer confidently, and
  wrongly, in other rooms. Name the action in what the model is given, and check a model on pictures from rooms it
  was not fit on.
- `bin/diversity.py` (plain Python; copy it into `jobs/NAME/` to use it in a job): `effective_number(counts)`,
  `vendi(vectors, center=True)` and `rebalance(items, key, max_share)`, which keeps a subsample where no group holds
  more than `max_share` of the examples. Prefer fewer, more varied examples over more of the same.
"""


# ------------------------------------------------------------------------------------------------ the budget
@dataclass
class Budget:
    """Tonight's GPU budget (fail closed): every job is granted a run time such that its worst-case metered box time
    (run + RESERVE_S) fits in what is left of the dollars and the minutes, and ends before the night does."""
    max_usd: float
    max_s: float
    job_s: float
    max_jobs: int | None = None
    spent_usd: float = 0.0
    spent_s: float = 0.0
    jobs: int = 0

    @classmethod
    def of(cls, key: dict, recipe: dict) -> "Budget":
        kn = recipe_knobs(recipe)
        job_min = min(float(key["max_job_min"]), float(kn.get("job_max_min", 10 ** 6)))
        return cls(max_usd=float(key["max_usd_per_night"]), max_s=60.0 * float(key["max_min"]), job_s=60.0 * job_min,
                   max_jobs=kn.get("max_jobs"))

    def left(self) -> dict:
        return {"usd": round(max(0.0, self.max_usd - self.spent_usd), 4),
                "min": round(max(0.0, self.max_s - self.spent_s) / 60, 1),
                "jobs": None if self.max_jobs is None else max(0, self.max_jobs - self.jobs)}

    def grant(self, usd_h: float | None, now: float, deadline: float | None, want_min: float = 0) -> tuple[int | None, str]:
        """-> (run seconds, "") or (None, why)."""
        if self.max_jobs is not None and self.jobs >= self.max_jobs:
            return None, f"tonight's {self.max_jobs} GPU jobs are used"
        if not usd_h or usd_h <= 0:
            return None, "the GPU machine's price is unknown"
        cands = [self.job_s, self.max_s - self.spent_s - RESERVE_S,
                 (self.max_usd - self.spent_usd) / usd_h * 3600.0 - RESERVE_S]
        if deadline is not None:
            cands.append(deadline - now - RESERVE_S - 60)
        if want_min and want_min > 0:
            cands.append(60.0 * float(want_min))
        run_s = int(min(cands))
        if run_s < MIN_RUN_S:
            return None, "tonight's GPU time is used up"
        return run_s, ""

    def charge(self, wall_s: float, usd_h: float) -> float:
        usd = max(0.0, wall_s) * usd_h / 3600.0
        self.spent_s += max(0.0, wall_s)
        self.spent_usd += usd
        self.jobs += 1
        return usd


# ------------------------------------------------------------------------------------------------ checkpoints
def is_checkpoint(p: Path) -> bool:
    return p.is_file() and not p.is_symlink() and p.suffix.lower() in CKPT_SUFFIXES


def checkpoint_files(lib: Path) -> list[Path]:
    """A library package's checkpoint files. A Rust library's rust/ sources (D56) never reach a box (install_library
    excludes them; the box runs the built module), so a file there is source, never a checkpoint (Nov 21: a test
    fixture rust/jl-skills/tests/fixtures/hand2-parity.bin refused the L6 gen-1 rehearsal on every lane for 93 min)."""
    lib = Path(lib)
    rust = (lib / "library" / "build.json").is_file()
    return sorted(x for x in lib.rglob("*") if is_checkpoint(x) and "__pycache__" not in x.parts
                  and not (rust and x.relative_to(lib).parts[:1] == ("rust",)))


def tree_bytes(d: Path) -> int:
    return sum(p.stat().st_size for p in Path(d).rglob("*") if p.is_file() and not p.is_symlink()
               and "__pycache__" not in p.parts)


@dataclass
class CheckpointStore:
    """/data/jane-hegemon/models/<run>/<candidate>/<night>/<sha256> (read-only files, an index.jsonl next to them).
    The S3 archive (scripts/archive.sh, prefix `models`) carries the whole tree."""
    run: str
    candidate: str
    night: str
    root: Path = MODELS_ROOT

    @property
    def dir(self) -> Path:
        return Path(self.root) / self.run / self.candidate / self.night

    def put(self, src: Path, name: str, origin: str) -> dict:
        sha = TS.sha256_file(src)
        d = self.dir
        d.mkdir(parents=True, exist_ok=True)
        dst = d / sha
        if not dst.exists():
            tmp = d / f".{sha}.tmp-{os.getpid()}"
            shutil.copyfile(src, tmp)
            if TS.sha256_file(tmp) != sha:
                tmp.unlink()
                raise OSError(f"checkpoint {name}: copy does not match its sha256")
            os.chmod(tmp, 0o444)
            tmp.replace(dst)
        rec = {"sha256": sha, "bytes": src.stat().st_size, "name": name, "origin": origin,
               "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "path": str(dst)}
        with open(d / "index.jsonl", "a") as f:
            f.write(json.dumps(rec) + "\n")
        return rec


def ref_checkpoints(lib: Path, store: CheckpointStore | None, diversity: dict | None = None) -> dict:
    """Every checkpoint file of a shipped library -> the store, and `models/checkpoints.json` = {"files": {rel:
    {"sha256", "bytes"}}} (rel to the package). -> {rel: record}. The file names no host path (Jane reads it).
    D60: `diversity` = {sha256: numbers} (TrainService.diversity_by_sha): a file a GPU job wrote carries its job's
    training-data diversity as "data_diversity" (numbers only)."""
    lib = Path(lib)
    refs, out = {}, {}
    for p in checkpoint_files(lib):
        rel = str(p.relative_to(lib))
        rec = store.put(p, rel, "ship") if store is not None else {"sha256": TS.sha256_file(p), "bytes": p.stat().st_size}
        refs[rel] = {"sha256": rec["sha256"], "bytes": rec["bytes"]}
        if diversity and diversity.get(rec["sha256"]):
            refs[rel]["data_diversity"] = diversity[rec["sha256"]]
        out[rel] = rec
    if refs:
        (lib / "models").mkdir(exist_ok=True)
        (lib / "models" / "checkpoints.json").write_text(json.dumps({"files": refs}, indent=1, sort_keys=True) + "\n")
    return out


def check_checkpoints(lib: Path, max_mb: float | None = None) -> dict:
    """A library package's `models/checkpoints.json` against its files (sha256) and the size cap. -> the refs, or
    ValueError (fail closed: the package is not installed)."""
    lib = Path(lib)
    if max_mb is not None and tree_bytes(lib) > max_mb * 1e6:
        raise ValueError(f"library {lib.name}: {tree_bytes(lib) / 1e6:.0f} MB over the {max_mb:g} MB cap")
    p = lib / "models" / "checkpoints.json"
    if not p.exists():
        if checkpoint_files(lib):
            raise ValueError(f"library {lib.name}: checkpoint files without models/checkpoints.json")
        return {}
    refs = json.loads(p.read_text()).get("files") or {}
    for rel, r in refs.items():
        f = lib / rel
        if not f.is_file() or f.is_symlink() or TS.sha256_file(f) != r.get("sha256"):
            raise ValueError(f"library {lib.name}: {rel} does not match its sha256 in models/checkpoints.json")
    extra = [str(x.relative_to(lib)) for x in checkpoint_files(lib) if str(x.relative_to(lib)) not in refs]
    if extra:
        raise ValueError(f"library {lib.name}: checkpoint files not in models/checkpoints.json: {extra[:3]}")
    return refs


# ------------------------------------------------------------------------------------------------ the box side
# Builds (once per box and key, idempotent, atomically) the job runtime under ~/jh/train/rt/<key>: py/ (venv-shaped,
# site-packages = hardlinks of the box venv's TRAIN_DISTS closure), cpython/ (hardlinks of the base interpreter),
# passwd/group for the sandbox; lab/ arrives by rsync (the night's stripped robot modules + the backbone weights).
STAGE_PY = r'''
import importlib.metadata as md, json, os, re, shutil, sys
dst, want = sys.argv[1], sys.argv[2].split(",")
def norm(n): return re.sub(r"[-_.]+", "-", n).lower()
try:
    from packaging.requirements import Requirement
except ImportError:
    Requirement = None
seen, stack, done = {}, [(n, frozenset()) for n in want], set()
while stack:   # the dependency closure, extras included (torch asks for cuda-toolkit[cudart,cublas,...])
    n, extras = stack.pop()
    n = norm(n)
    if (n, extras) in done:
        continue
    done.add((n, extras))
    try:
        d = seen.get(n) or md.distribution(n)
    except md.PackageNotFoundError:
        seen.setdefault(n, None)
        continue
    seen[n] = d
    for r in d.requires or []:
        if Requirement is None:
            if "extra ==" not in r:
                stack.append((re.match(r"[A-Za-z0-9_.-]+", r).group(0), frozenset()))
            continue
        try:
            q = Requirement(r)
        except Exception:
            continue
        if q.marker and not any(q.marker.evaluate({"extra": e}) for e in (set(extras) | {""})):
            continue
        stack.append((q.name, frozenset(q.extras)))
site = next(p for p in sys.path if p.endswith("site-packages"))
pyver = os.path.basename(os.path.dirname(site))
out = os.path.join(dst, "py", "lib", pyver, "site-packages")
os.makedirs(out, exist_ok=True)
n_files = 0
for name, d in sorted(seen.items()):
    if d is None:
        continue
    for f in d.files or []:
        rel = str(f)
        if rel.startswith("..") or "__pycache__" in rel:
            continue
        src = os.path.join(site, rel)
        if not os.path.isfile(src):
            continue
        t = os.path.join(out, rel)
        os.makedirs(os.path.dirname(t), exist_ok=True)
        if not os.path.exists(t):
            try:
                os.link(src, t)
            except OSError:
                shutil.copy2(src, t)
        n_files += 1
base = os.path.realpath(sys.base_prefix)
exe = os.path.basename(os.path.realpath(sys.executable))
cp = os.path.join(dst, "cpython")
if not os.path.exists(cp):
    rc = os.system(f"cp -al {base} {cp} 2>/dev/null || cp -a {base} {cp}")
    if rc:
        raise SystemExit("cpython copy failed")
os.makedirs(os.path.join(dst, "py", "bin"), exist_ok=True)
for b in ("python3", "python", pyver):
    p = os.path.join(dst, "py", "bin", b)
    if not os.path.lexists(p):
        os.symlink(f"/opt/cpython/bin/{exe}", p)
open(os.path.join(dst, "py", "pyvenv.cfg"), "w").write(
    f"home = /opt/cpython/bin\ninclude-system-site-packages = false\nversion_info = {pyver.replace('python', '')}\n")
print(json.dumps({"dists": {k: (v.version if v else None) for k, v in sorted(seen.items())}, "files": n_files,
                  "pyver": pyver}))
'''


def ensure_script(key: str, venv: str = BOX_VENV, root: str = BOX_ROOT) -> str:
    rt = f"{root}/rt/{key}"
    return f"""set -e
id -u jtrain >/dev/null 2>&1 || sudo -n useradd -r -M -d /nonexistent -s /usr/sbin/nologin jtrain
command -v bwrap >/dev/null || timeout 300 sudo -n apt-get -y -q install bubblewrap >/dev/null
mkdir -p {root}/rt {root}/jobs ~/.jane-hegemon/jobs
if [ ! -f {rt}/ok.json ]; then
  rm -rf {rt}.tmp; mkdir -p {rt}.tmp
  cat > {rt}.tmp/stage.py <<'PYEOF'
{STAGE_PY}
PYEOF
  timeout 120 {venv}/bin/python {rt}.tmp/stage.py {rt}.tmp {",".join(TRAIN_DISTS)} > {rt}.tmp/dists.json
  U=$(id -u jtrain); G=$(id -g jtrain)
  printf 'root:x:0:0:root:/root:/usr/sbin/nologin\\njtrain:x:%s:%s:job:/tmp:/usr/sbin/nologin\\nnobody:x:65534:65534:nobody:/nonexistent:/usr/sbin/nologin\\n' $U $G > {rt}.tmp/passwd
  printf 'root:x:0:\\njtrain:x:%s:\\nnogroup:x:65534:\\n' $G > {rt}.tmp/group
  rm -f {rt}.tmp/stage.py
  [ -d {rt}/lab ] && mv {rt}/lab {rt}.tmp/lab
  rm -rf {rt}; mv {rt}.tmp {rt}
  echo '{{"ok": true}}' > {rt}/ok.json
fi
mkdir -p {rt}/lab
chmod -R a+rX {rt} 2>/dev/null || true
echo RT_OK
"""


def sandbox_argv(rt: str, job_dir: str, name: str, run_s: int, devices: list[str], env: dict,
                 stations: bool = False) -> list[str]:
    """The job's command on the box (run as ubuntu; sudo -> timeout -> bwrap -> setpriv jtrain -> python3 train.py).
    Binds: /usr (system), the runtime (py, cpython, lab), the bundle's shiftlogs + lib (read-only) and the job dir
    (read-write), the GPU device nodes. No network, no pid/ipc/uts sharing, nothing else of the box."""
    w = f"{job_dir}/work"
    a = ["sudo", "-n", "--", "timeout", "--kill-after=20", str(int(run_s)),
         "bwrap", "--die-with-parent", "--new-session", "--unshare-net", "--unshare-pid", "--unshare-ipc",
         "--unshare-uts", "--unshare-cgroup-try", "--hostname", SANDBOX_HOST,
         "--proc", "/proc", "--dev", "/dev", "--perms", "1777", "--tmpfs", "/tmp", "--perms", "1777", "--tmpfs", "/dev/shm",
         "--perms", "0755", "--tmpfs", "/run", "--perms", "0755", "--tmpfs", "/var", "--perms", "0755", "--tmpfs", "/home",
         "--perms", "0755", "--tmpfs", "/opt", "--perms", "0755", "--tmpfs", "/mnt", "--perms", "0755", "--tmpfs", "/srv",
         "--perms", "0755", "--tmpfs", "/root", "--perms", "0755", "--dir", "/etc", "--perms", "0755", "--dir", "/sys",
         "--ro-bind", "/usr", "/usr", "--symlink", "usr/bin", "/bin", "--symlink", "usr/sbin", "/sbin",
         "--symlink", "usr/lib", "/lib", "--symlink", "usr/lib64", "/lib64"]
    for d in SYS_RO:   # CUDA reads the device tree, the PCI bus and the driver module's parameters (Error 304 without)
        a += ["--ro-bind", d, d]
    for f in ("ld.so.cache", "nsswitch.conf", "localtime", "ssl", "alternatives", "ca-certificates"):
        a += ["--ro-bind-try", f"/etc/{f}", f"/etc/{f}"]
    a += ["--perms", "0755", "--dir", "/work", "--perms", "0755", "--dir", "/work/jobs",
          "--ro-bind", f"{rt}/passwd", "/etc/passwd", "--ro-bind", f"{rt}/group", "/etc/group",
          "--ro-bind", f"{rt}/py", "/opt/py", "--ro-bind", f"{rt}/cpython", "/opt/cpython",
          "--ro-bind", f"{rt}/lab", "/opt/lab",
          "--ro-bind", f"{w}/shiftlogs", "/work/shiftlogs", "--ro-bind", f"{w}/lib", "/work/lib",
          "--bind", f"{w}/jobs/{name}", f"/work/jobs/{name}"]
    if stations:   # D68 (exam night.frames_extra): frames from other lab stations, read-only like the shift logs
        a += ["--ro-bind", f"{w}/stations", "/work/stations"]
    for d in devices:
        a += ["--dev-bind", d, d]
    a += ["--clearenv"]
    for k, v in env.items():
        a += ["--setenv", k, str(v)]
    a += ["--chdir", f"/work/jobs/{name}", "--", "/usr/bin/setpriv", "--reuid=jtrain", "--regid=jtrain",
          "--clear-groups", "--inh-caps=-all", "--bounding-set=-all", "--no-new-privs", "--",
          "/opt/py/bin/python3", "train.py"]
    return a


SYS_RO = ("/sys/devices", "/sys/bus", "/sys/module")   # read-only kernel device info; never /sys/fs (cgroups name units)


def job_env(tz: str | None = None) -> dict:
    return {"HOME": "/tmp", "USER": "jtrain", "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8", "TERM": "dumb", "TZ": tz or "UTC",
            "PATH": "/opt/py/bin:/usr/local/bin:/usr/bin:/bin", "VIRTUAL_ENV": "/opt/py",
            "PYTHONPATH": "/work/lib:/opt/lab:/opt/lab/robots:/opt/lab/vendor", "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHONUNBUFFERED": "1", "TORCH_HOME": "/tmp/torch", "MPLCONFIGDIR": "/tmp/mpl", "OMP_NUM_THREADS": "4",
            "MKL_NUM_THREADS": "4", "CUDA_VISIBLE_DEVICES": "0", "OUT": "out"}


def check_sandbox_argv(argv: list[str], job_dir: str, rt: str) -> None:
    """Fail closed if the job's sandbox would see anything but /usr, a few /etc files, the CPU topology, the GPU device
    nodes, its runtime and its own bundle; write anywhere but its job folder; have a network; or keep privileges.
    (Lane results of every split, the library store, the lab tree and the Isaac venv live elsewhere on the box.)"""
    if not (rt.startswith(BOX_ROOT + "/rt/") and job_dir.startswith(BOX_ROOT + "/jobs/")):
        raise ValueError("the job runtime and bundle must live under the job root")
    if "--unshare-net" not in argv or "--share-net" in argv or "--unshare-pid" not in argv:
        raise ValueError("the job sandbox must have no network and its own pids")
    i, j = argv.index("bwrap"), argv.index("--clearenv")
    k = i + 1
    while k < j:
        op = argv[k]
        if op in ("--ro-bind", "--bind", "--ro-bind-try", "--dev-bind", "--bind-try", "--dev-bind-try"):
            src = os.path.normpath(argv[k + 1])
            ok = (src == "/usr" or re.fullmatch(r"/etc/[\w.-]+", src) or src in SYS_RO
                  or (op == "--dev-bind" and re.fullmatch(r"/dev/nvidia[\w-]*", src))
                  or src.startswith(rt + "/") or src.startswith(job_dir + "/work/"))
            if not ok or ".." in argv[k + 1]:
                raise ValueError(f"the job sandbox would bind {argv[k + 1]}")
            if op in ("--bind", "--bind-try") and not src.startswith(job_dir + "/work/jobs/"):
                raise ValueError(f"the job sandbox would write to {src}")
            k += 3
        else:
            k += 1
    tail = argv[j:]
    if "--reuid=jtrain" not in tail or "--no-new-privs" not in tail or "--bounding-set=-all" not in tail:
        raise ValueError("the job must drop to jtrain without privileges")

@dataclass
class Slot:
    """A GPU box acquired for one job."""
    box: object
    usd_h: float
    gpu_free_gb: float
    devices: list
    name: str


class BoxRunner:
    """Runs jobs on OUR running, ready GPU lane boxes (fleet state + status, the lane campaigns: JH_TRAIN_CAMPAIGNS,
    else JH_LANE_CAMPAIGNS, else jh-l1). Never a guest box, never a box of another class, never launches or stops one.
    `rt_lab` = the night runtime's stripped robot modules (night.sandbox stage_runtime()/lab)."""

    def __init__(self, rt_lab: Path, rt_key: str, campaigns: str | None = None, tz: str | None = None,
                 encoder_dir: Path | None = None):
        self.rt_lab = Path(rt_lab)
        self.key = f"{rt_key}-{RUNTIME_VERSION}"
        self.campaigns = campaigns or os.environ.get("JH_TRAIN_CAMPAIGNS") or os.environ.get("JH_LANE_CAMPAIGNS") or "jh-l1"
        self.tz = tz
        self.ready: set = set()
        # D60: the pinned image encoder for the diversity pre-step (measurement only; absent = not measured)
        enc = Path(encoder_dir) if encoder_dir else EMB.ASSET_DIR
        self.encoder_dir = enc if (enc / "weights.npz").is_file() else None
        self.enc_ready: set = set()

    def acquire(self, min_gpu_gb: float) -> Slot | None:
        from stage import box as B
        from stage import lanes as LN
        fv = LN.FleetView(campaigns=self.campaigns, box_class="gpu")
        best = None
        for b in fv.boxes():
            if b.get("role") != "own" or not b.get("ip"):
                continue
            box = fv.box_obj(b)
            rc, out, _ = B.ssh(box, "timeout 20 nvidia-smi --query-gpu=memory.free --format=csv,noheader,nounits; "
                                    "ls -1 /dev/nvidia* 2>/dev/null", 40)
            if rc != 0:
                continue
            lines = [x.strip() for x in out.splitlines() if x.strip()]
            try:
                free = float(lines[0]) / 1024.0
            except (IndexError, ValueError):
                continue
            devs = [x for x in lines[1:] if re.fullmatch(r"/dev/nvidia(\d+|ctl|-uvm|-uvm-tools|-modeset)", x)]
            if free < min_gpu_gb or not any(re.fullmatch(r"/dev/nvidia\d+", d) for d in devs):
                continue
            if best is None or free > best.gpu_free_gb:
                best = Slot(box=box, usd_h=float(b.get("usd_h") or 0.0), gpu_free_gb=round(free, 1), devices=devs,
                            name=b.get("name") or b["id"])
        return best

    def _ensure(self, box) -> None:
        from stage import box as B
        if box.id in self.ready:
            rc, out, _ = B.ssh(box, f"test -f {BOX_ROOT}/rt/{self.key}/ok.json && echo have", 30)
            if rc == 0 and "have" in out:
                return
        rc, out, err = B.bash(box, ensure_script(self.key), STEP_S["ensure"])
        if rc != 0 or "RT_OK" not in out:
            raise RuntimeError(f"job runtime on {box.name}: rc {rc} {err[-300:]}")
        rc = B.rsync(box, f"{self.rt_lab}/", f"{BOX_ROOT}/rt/{self.key}/lab/".replace(BOX_HOME + "/", ""),
                     STEP_S["lab"], extra=["--delete"])
        if rc != 0:
            raise RuntimeError(f"job runtime lab on {box.name}: rsync rc {rc}")
        self.ready.add(box.id)

    def run(self, slot: Slot, bundle: Path, job: str, jid: str, sums: str, run_s: int, back: Path) -> dict:
        """Upload, verify, run (bounded by run_s on the box), pull back out/ and the log, clean up. -> {rc, timed_out,
        log, out_bytes, pulled, error}. Worst case box time = run_s + the steps' own timeouts (STEP_S, <= RESERVE_S)."""
        from stage import box as B
        box = slot.box
        jd = f"{BOX_ROOT}/jobs/{jid}"
        rt = f"{BOX_ROOT}/rt/{self.key}"
        pidf = f"~/.jane-hegemon/jobs/train-{jid}.pid"
        res = {"rc": None, "timed_out": False, "log": "", "out_bytes": 0, "pulled": False, "error": None}
        launched = False
        try:
            self._ensure(box)
            if B.bash(box, f"rm -rf {jd}; mkdir -p {jd}", STEP_S["prep"])[0] != 0:
                raise RuntimeError("job dir")
            if B.rsync(box, f"{bundle}/work/", f"{jd}/work/".replace(BOX_HOME + "/", ""), STEP_S["upload"]) != 0:
                raise RuntimeError("upload failed")
            if "\nSUMS_EOF" in "\n" + sums:
                raise RuntimeError("manifest sums")
            rc, out, err = B.bash(box, f"set -e; cd {jd}/work; cat > ../sums <<'SUMS_EOF'\n{sums}SUMS_EOF\n"
                                       f"sha256sum -c --quiet --strict ../sums; echo SUMS_OK", STEP_S["verify"])
            if rc != 0 or "SUMS_OK" not in out:
                raise RuntimeError(f"the bundle on the box does not match its manifest: {(out + err)[-300:]}")
            if self.encoder_dir is not None:   # D60: before the job runs; measurement only, fails open
                res["diversity"] = self.diversity(slot, jd, rt, job)
            st = (Path(bundle) / "work" / "stations").is_dir()
            argv = sandbox_argv(rt, jd, job, run_s, slot.devices, job_env(self.tz), stations=st)
            check_sandbox_argv(argv, jd, rt)
            inner = f"{shlex.join(argv)} > {jd}/log.txt 2>&1; echo $? > {jd}/rc; rm -f {pidf}"
            launch = (f"set -e; cd {jd}; sudo -n chown -R jtrain:jtrain work/jobs/{job}; "
                      f"chmod -R a+rX work/shiftlogs work/lib{' work/stations' if st else ''}; "
                      f"mkdir -p ~/.jane-hegemon/jobs; "
                      f"nohup setsid bash -c {shlex.quote(inner)} > /dev/null 2>&1 < /dev/null & echo $! > {pidf}; "
                      f"echo LAUNCHED")
            rc, out, err = B.bash(box, launch, STEP_S["launch"])
            if rc != 0 or "LAUNCHED" not in out:
                raise RuntimeError(f"launch failed: {err[-300:]}")
            launched = True
            t_end = time.time() + run_s + 30     # the box's own timeout ends the job at run_s (+20 s kill grace)
            while time.time() < t_end:
                time.sleep(min(10.0, max(0.0, t_end - time.time())))
                rc, out, _ = B.ssh(box, f"cat {jd}/rc 2>/dev/null || echo RUNNING", 20)
                s = out.strip().splitlines()[-1] if out.strip() else "RUNNING"
                if rc == 0 and s != "RUNNING":
                    res["rc"] = int(s) if s.lstrip("-").isdigit() else None
                    break
            else:
                res["timed_out"] = True
            if res["rc"] == 124:
                res["timed_out"] = True
            rc, out, _ = B.bash(box, f"du -sb {jd}/work/jobs/{job}/out 2>/dev/null | cut -f1 || true; echo ---; "
                                     f"tail -c {LOG_MAX} {jd}/log.txt 2>/dev/null || true", STEP_S["inspect"])
            head, _, tail = out.partition("---\n")
            nb = int(head.strip()) if head.strip().isdigit() else 0
            res["out_bytes"], res["log"] = nb, tail
            if 0 < nb <= OUT_MAX_MB * 1e6:
                back.mkdir(parents=True, exist_ok=True)
                src = f"{jd}/work/jobs/{job}/out/".replace(BOX_HOME + "/", "")
                res["pulled"] = B.rsync(box, src, f"{back}/", STEP_S["pull"], down=True,
                                        extra=["--no-links", "--chmod=Du+rwx,Fu+rw"]) == 0
            elif nb > OUT_MAX_MB * 1e6:
                res["error"] = f"output over {OUT_MAX_MB} MB, not copied back"
        except Exception as e:  # noqa: BLE001 - reported to Jane as a failed job; the night goes on
            res["error"] = f"{type(e).__name__}: {e}"[:300]
        finally:
            # a job still alive here (the box's timeout normally ended it): stop it by its recorded pid, which leads
            # its own process group (setsid), then remove the job dir and the pid file
            stop = (f"P=$(cat {pidf} 2>/dev/null); if [ -n \"$P\" ] && [ \"$(ps -o pgid= -p $P | tr -d ' ')\" = \"$P\" ]; "
                    f"then sudo -n kill -TERM -- -$P; sleep 5; sudo -n kill -KILL -- -$P 2>/dev/null; fi; " if launched else "")
            try:
                B.bash(box, f"{stop}sudo -n rm -rf --one-file-system {jd}; rm -f {pidf}", STEP_S["cleanup"])
            except Exception as e:  # noqa: BLE001
                log(f"clean-up of {jid} on {box.name}: {e!r}")
        return res


    def diversity(self, slot: Slot, jd: str, rt: str, job: str) -> dict:
        """D60: the pinned encoder over the bundle's shift-log pictures, in the job's own sandbox (no network, the
        encoder bound read-only at /opt/enc, PYTHONPATH only /opt/enc so nothing of the bundle is imported), before
        the job. -> night.embed's result, or {"error"} (never raises: measurement only)."""
        from stage import box as B
        box = slot.box
        try:
            enc = f"{rt}/enc"
            if box.id not in self.enc_ready:   # once per box: code (base64 on stdin), weights only when missing
                rc, out, _ = B.bash(box, enc_code_script(enc), 30)
                if rc != 0 or "ENC_CODE_OK" not in out:
                    raise RuntimeError("encoder code upload failed")
                if out.split("ENC_CODE_OK")[-1].strip()[:64] != EMB.WEIGHTS_SHA256:
                    if B.rsync(box, str(self.encoder_dir / "weights.npz"), f"{enc}/weights.npz".replace(BOX_HOME + "/", ""),
                               60) != 0:
                        raise RuntimeError("encoder upload failed")
                rc, out, _ = B.ssh(box, f"chmod -R a+rX {enc} && sha256sum {enc}/weights.npz | cut -c1-64", 30)
                if out.strip() != EMB.WEIGHTS_SHA256:
                    raise RuntimeError("the encoder on the box does not match its pin")
                self.enc_ready.add(box.id)
            env = {**job_env(self.tz), "PYTHONPATH": "/opt/enc"}
            argv = sandbox_argv(rt, jd, job, DIV_RUN_S, slot.devices, env)
            i = argv.index("--clearenv")
            argv[i:i] = ["--ro-bind", enc, "/opt/enc"]
            argv[-1:] = ["/opt/enc/embed.py", "--enc", "/opt/enc", "--root", "/work/shiftlogs", "--max",
                         str(DIV_MAX_FRAMES), "--pin", EMB.WEIGHTS_SHA256]
            check_sandbox_argv(argv, jd, rt)
            rc, out, err = B.bash(box, f"cd {jd} && chmod -R a+rX work/shiftlogs work/lib && "
                                       f"{shlex.join(argv)} 2>&1 | tail -n 20", STEP_S["diversity"])
            line = next((x for x in reversed(out.splitlines()) if x.startswith("DIVERSITY ")), None)
            if line is None:
                return {"error": f"no result (rc {rc}): {(out + err)[-300:]}"}
            return json.loads(line[len("DIVERSITY "):])
        except Exception as e:  # noqa: BLE001 - measurement only: the job runs anyway
            return {"error": f"{type(e).__name__}: {e}"[:300]}


# every box-side step's own timeout (s); with the job's last poll (<= 60 s past its end) and each ssh/rsync's local
# margin (15 s) they stay within RESERVE_S, so a job's metered box time is never above run_s + RESERVE_S
# (D60 added the diversity pre-step: "enc" uploads the pinned encoder once per box, "diversity" runs it)
STEP_S = {"ensure": 120, "lab": 60, "prep": 15, "upload": 90, "verify": 30, "launch": 30, "poll_over": 60,
          "inspect": 30, "pull": 90, "cleanup": 45, "enc": 120, "diversity": 170}
DIV_RUN_S = 150          # the pre-step's own timeout inside the sandbox (< STEP_S["diversity"]); a cold box's first
                         # torch import + CUDA init can take a minute (and warms the job's own)
DIV_MAX_FRAMES = 512


def enc_code_script(enc: str) -> str:
    """Box script: night/embed.py and night/diversity.py into the runtime's enc/ (base64 on stdin, atomic), then the
    sha256 of the weights already there (empty when missing)."""
    import base64
    lines = ["set -e", f"mkdir -p {enc}"]
    for name, src in (("embed.py", EMB.__file__), ("diversity.py", str(Path(DJ.__file__).with_name("diversity.py")))):
        b64 = base64.b64encode(Path(src).read_bytes()).decode()
        lines.append(f"base64 -d > {enc}/.{name}.tmp <<'B64EOF'\n{b64}\nB64EOF\nmv {enc}/.{name}.tmp {enc}/{name}")
    lines.append(f"echo ENC_CODE_OK; sha256sum {enc}/weights.npz 2>/dev/null | cut -c1-64 || true")
    return "\n".join(lines) + "\n"
assert sum(STEP_S.values()) + 15 * (len(STEP_S) + 1) <= RESERVE_S
BOX_HOME = "/home/ubuntu"
RUNTIME_VERSION = "jrt-2"   # bump when the box runtime layout (ensure_script / STAGE_PY) changes


# ------------------------------------------------------------------------------------------------ the service
REFUSED_LEAK = ("not sent: the job's folders carry something that is not this morning's shift logs, your library or "
                "your own code (pictures belong in shiftlogs/, unchanged)")


@dataclass
class Job:
    n: int
    id: str
    name: str
    status: str = "queued"       # queued | refused | running | ok | failed
    why: str = ""
    box: str | None = None
    usd_h: float | None = None
    run_s: int | None = None
    wall_s: float = 0.0
    usd: float = 0.0
    rc: int | None = None
    timed_out: bool = False
    manifest: dict | None = None
    out_files: list = field(default_factory=list)
    checkpoints: list = field(default_factory=list)
    diversity: dict | None = None      # D60: night.divjob measure (+ "visual": the box pre-step's encoder result)
    want_min: float = 0.0
    t0: float = field(default_factory=time.time)
    t1: float | None = None

    def record(self) -> dict:
        m = self.manifest or {}
        return {"n": self.n, "id": self.id, "job": self.name, "status": self.status, "why": self.why, "box": self.box,
                "usd_h": self.usd_h, "granted_s": self.run_s, "wall_s": round(self.wall_s, 3),
                "min": round(self.wall_s / 60, 2), "usd": round(self.usd, 4), "rc": self.rc, "timed_out": self.timed_out,
                "manifest": {"files": len(m.get("files") or []), "counts": m.get("counts"), "bytes": m.get("bytes"),
                             "cells": len(m.get("cells") or []), "train_only": m.get("train_only")} if m else None,
                "out_files": self.out_files[:50], "checkpoints": self.checkpoints,
                "diversity": DJ.public(self.diversity)}


@dataclass
class TrainService:
    """Driver side of the `train` spool (<night>/spool/train: req/ from Jane, resp/ ours). One job at a time."""
    spool: Path
    key: dict                    # night.trainset.check_key(exam night.gpu_train)
    recipe: dict
    snap: dict                   # night.trainset.snapshot() of the morning's shift logs
    exam: dict
    isolation: object            # night.run Isolation: copy_in(inside, dst), put_back(src, rel)
    stage_root: Path             # host scratch for bundles and returned outputs (inside the night dir)
    out_dir: Path                # round_dir/night/train: manifests, logs, the job records (never in the workspace)
    runner: object               # BoxRunner (or a test double): acquire(min_gpu_gb) -> Slot | None, run(...) -> dict
    store: CheckpointStore | None = None
    deadline: float | None = None
    on_event: object = None
    work_inside: str = "/work"
    jobs: list = field(default_factory=list)
    seen: set = field(default_factory=set)
    queue: list = field(default_factory=list)
    closed: bool = False
    lock: threading.Lock = field(default_factory=threading.Lock)
    thread: threading.Thread | None = None

    def __post_init__(self):
        self.budget = Budget.of(self.key, self.recipe)
        for d in (self.spool / "req", self.spool / "resp", self.stage_root, self.out_dir):
            d.mkdir(parents=True, exist_ok=True)
        os.chmod(self.spool / "resp", 0o755)
        self._status()

    # -- spool
    def _status(self) -> None:
        left = self.budget.left()
        st = {"gpu_minutes_left": left["min"], "jobs_left": left["jobs"], "jobs_run": self.budget.jobs,
              "minutes_per_job": round(self.budget.job_s / 60, 1),
              "running": [j.id for j in self.jobs if j.status == "running"],
              "queued": [j.id for j in self.jobs if j.status == "queued"]}
        p = self.spool / "resp" / "status.json"
        # the main loop and the gpu-train worker both write it: a per-writer temp name, so one writer's replace never
        # takes the other's file away (Roadrunner #226: FileNotFoundError on a shared status.tmp)
        tmp = p.with_name(f".status.{os.getpid()}.{threading.get_ident()}.tmp")
        tmp.write_text(json.dumps(st))
        os.chmod(tmp, 0o644)
        tmp.replace(p)

    def _respond(self, rid: str, status: str, text: str) -> None:
        if hits(text):   # built from fixed words, work-order-free paths and numbers; fail closed anyway
            text = "the GPU machine could not report this job\n"
        p = self.spool / "resp" / f"{rid}.json"
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps({"id": rid, "status": status, "text": text}))
        os.chmod(tmp, 0o644)
        tmp.replace(p)

    def _event(self, what: str, **kw) -> None:
        if self.on_event:
            self.on_event({"what": what, **kw})

    def poll(self) -> None:
        rq = self.spool / "req"
        if not rq.is_dir():
            return
        for p in sorted(rq.glob("*.json")):
            rid = p.stem
            if rid in self.seen or not re.fullmatch(r"[\w\-]{1,40}", rid):
                continue
            self.seen.add(rid)
            try:
                req = json.loads(p.read_text())
            except PermissionError:
                r = subprocess.run(["sudo", "-n", "cat", str(p)], capture_output=True, text=True, timeout=30,
                                   stdin=subprocess.DEVNULL)
                req = json.loads(r.stdout) if r.returncode == 0 else None
            except (OSError, ValueError):
                req = None
            if not isinstance(req, dict):
                continue
            self._accept(rid, req)

    def _accept(self, rid: str, req: dict) -> None:
        d = os.path.normpath(str(req.get("dir") or ""))
        rel = os.path.relpath(d, self.work_inside) if d.startswith(self.work_inside + "/") else ""
        parts = rel.split("/")
        with self.lock:
            job = Job(len(self.jobs) + 1, rid, parts[1] if len(parts) == 2 else "")
            self.jobs.append(job)
        if self.closed:
            return self._refuse(job, "the night is over")
        if len(parts) != 2 or parts[0] != "jobs" or not TS.JOB_NAME.match(parts[1]):
            return self._refuse(job, "put the job in jobs/NAME (letters, digits, - _ .) and run train --dir jobs/NAME")
        try:
            job.want_min = float(req.get("minutes") or 0)
        except (TypeError, ValueError):
            job.want_min = 0.0
        with self.lock:
            self.queue.append(job)
            if self.thread is None or not self.thread.is_alive():
                self.thread = threading.Thread(target=self._worker, daemon=True, name="gpu-train")
                self.thread.start()
        self._status()
        self._event("gpu-train-queued", id=rid, job=job.name)

    def _refuse(self, job: Job, why: str, internal: str | None = None) -> None:
        job.status, job.why, job.t1 = "refused", internal or why, time.time()
        self._respond(job.id, "refused", f"job {job.id}: not run: {why}\n{self._left_line()}")
        self._status()
        self._event("gpu-train-refused", id=job.id, job=job.name, why=(internal or why)[:300])

    def _left_line(self) -> str:
        left = self.budget.left()
        jl = f", {left['jobs']} jobs" if left["jobs"] is not None else ""
        return f"GPU time left tonight: {left['min']:g} min{jl}\n"

    def _worker(self) -> None:
        while True:
            with self.lock:
                if not self.queue:
                    self.thread = None
                    return
                job = self.queue.pop(0)
            try:
                self._run(job)
            except Exception as e:  # noqa: BLE001 - a broken job is an answer, never a crash of the night
                job.status, job.why, job.t1 = "failed", f"{type(e).__name__}: {e}"[:300], time.time()
                self._event("gpu-train-error", id=job.id, error=repr(e)[:300], trace=traceback.format_exc()[-1500:])
                self._respond(job.id, "error", f"job {job.id}: the GPU machine failed on this job\n{self._left_line()}")
            self._status()

    # -- one job
    def _run(self, job: Job) -> None:
        if self.closed:
            return self._refuse(job, "the night is over")
        slot = self.runner.acquire(float(self.key["min_gpu_gb"]))
        if slot is None:
            return self._refuse(job, "no GPU machine is free right now; train on the CPU here or try again later")
        run_s, why = self.budget.grant(slot.usd_h, time.time(), self.deadline, getattr(job, "want_min", 0))
        if run_s is None:
            return self._refuse(job, why + "; train on the CPU here, or go without a new model")
        jd = self.stage_root / job.id
        if jd.exists():
            shutil.rmtree(jd)
        bundle = jd / "bundle"
        # inputs: copies out of the workspace (never a run dir), then the train-only manifest
        try:
            areas = ("shiftlogs", "lib", f"jobs/{job.name}") + (("stations",) if (self.snap or {}).get("stations") else ())
            for rel in areas:
                dst = bundle / "work" / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                self.isolation.copy_in(f"{self.work_inside}/{rel}", dst)
            for old in ("out", "train.log"):   # earlier outputs never go back up
                q = bundle / "work" / "jobs" / job.name / old
                if q.is_symlink() or q.is_file():
                    q.unlink()
                elif q.is_dir():
                    shutil.rmtree(q)
            if not (bundle / "work" / "jobs" / job.name / "train.py").is_file():
                return self._refuse(job, f"jobs/{job.name}/train.py not found")
            src_why = TS.source_problem(bundle)
            if src_why:
                raise TS.LeakError(src_why)
            man = TS.build_manifest(bundle, self.snap, self.exam, job.name,
                                    max_lib_mb=float(self.key["max_library_mb"]))
            TS.verify(bundle, man)
        except TS.LeakError as e:
            self._write(job.id, "refused.json", {"why": str(e)})
            jane = getattr(e, "jane", None)
            return self._refuse(job, jane if jane and not hits(jane) else REFUSED_LEAK, str(e))
        except (OSError, subprocess.SubprocessError) as e:
            return self._refuse(job, "its folders could not be copied", f"{type(e).__name__}: {e}"[:300])
        job.manifest = man
        self._write(job.id, "manifest.json", man)
        try:   # D60: before the job runs; measurement only, never a gate
            job.diversity = DJ.measure_manifest(man)
        except Exception as e:  # noqa: BLE001
            job.diversity = {"error": f"{type(e).__name__}: {e}"[:300]}
        job.status, job.box, job.usd_h, job.run_s = "running", slot.name, slot.usd_h, run_s
        self._status()
        self._event("gpu-train-started", id=job.id, job=job.name, box=slot.name, usd_h=slot.usd_h, granted_s=run_s,
                    files=len(man["files"]), cells=len(man["cells"]))
        back = jd / "back"
        jid = re.sub(r"[^\w-]", "", f"{self.stage_root.parent.name}-{job.id}")[:60]
        t0 = time.time()
        try:
            res = self.runner.run(slot, bundle, job.name, jid, TS.sha256sums(man), run_s, back)
        finally:
            job.wall_s = time.time() - t0
            with self.lock:
                job.usd = self.budget.charge(job.wall_s, slot.usd_h)
        job.rc, job.timed_out, job.t1 = res.get("rc"), bool(res.get("timed_out")), time.time()
        self._write(job.id, "run.json", {k: v for k, v in res.items() if k != "log"})
        if job.diversity is not None and "error" not in job.diversity:
            job.diversity["visual"] = res.get("diversity") or {"error": "not measured on this box"}
        div_line = DJ.log_line(job.diversity if job.diversity and "error" not in job.diversity else None)
        self._write(job.id, "diversity.json", job.diversity)
        self._event("gpu-train-diversity", id=job.id, job=job.name, **(DJ.public(job.diversity) or {}))
        log_text = div_line + (res.get("log") or "")
        (self.out_dir / job.id / "train.log").write_text(log_text)
        n_files = self._bring_back(job, back if res.get("pulled") else None, log_text)
        ok = res.get("error") is None and job.rc == 0
        job.status = "ok" if ok else "failed"
        job.why = res.get("error") or ("" if ok else ("ran out of time" if job.timed_out else f"exit {job.rc}"))
        mins = job.wall_s / 60
        if res.get("error") and job.rc is None:
            head = f"job {job.id}: the GPU machine failed on this job after {mins:.1f} min"
        elif job.timed_out:
            head = f"job {job.id}: stopped at its time limit ({run_s / 60:.0f} min of run time) after {mins:.1f} min in all"
        else:
            head = f"job {job.id}: finished in {mins:.1f} min (exit {job.rc})"
        text = (f"{head}\noutput: jobs/{job.name}/out/ ({n_files} files"
                f"{', not copied back: over ' + str(OUT_MAX_MB) + ' MB' if res.get('out_bytes', 0) > OUT_MAX_MB * 1e6 else ''})"
                f"; printout: jobs/{job.name}/train.log\n{self._left_line()}")
        self._respond(job.id, "ok" if ok else "error", text)
        self._event("gpu-train-finished", id=job.id, job=job.name, box=slot.name, ok=ok, rc=job.rc,
                    timed_out=job.timed_out, wall_s=round(job.wall_s, 1), usd=round(job.usd, 4),
                    checkpoints=len(job.checkpoints), error=res.get("error"), diversity=DJ.public(job.diversity))

    def _write(self, rid: str, name: str, obj) -> None:
        d = self.out_dir / rid
        d.mkdir(parents=True, exist_ok=True)
        (d / name).write_text(json.dumps(obj, indent=1, default=str))

    def _bring_back(self, job: Job, back: Path | None, log_text: str) -> int:
        """The job's out/ and printout -> the workspace (text through the Veil; checkpoints into the store too)."""
        from veil.logs import VeilWriter
        staged = self.stage_root / job.id / "veiled"
        if staged.exists():
            shutil.rmtree(staged)
        w = VeilWriter(staged)
        w.text("train.log", log_text[-LOG_MAX:] or "(no printout)\n")
        n = 0
        if back is not None and back.is_dir():
            for p in sorted(x for x in back.rglob("*") if x.is_file() and not x.is_symlink()):
                rel = str(p.relative_to(back))
                if lint_name(rel):
                    continue
                if is_checkpoint(p) or p.suffix.lower() in (".jpg", ".jpeg", ".png") or _binary(p):
                    dst = w._path(f"out/{rel}")
                    if dst is None:
                        continue
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(p, dst)
                    if is_checkpoint(p) and self.store is not None:
                        rec = self.store.put(p, f"jobs/{job.name}/out/{rel}", f"job {job.id}")
                        job.checkpoints.append({"name": rel, "sha256": rec["sha256"], "bytes": rec["bytes"]})
                else:
                    w.text(f"out/{rel}", p.read_text(errors="replace"))
                job.out_files.append(rel)
                n += 1
        summ = w.summary()
        if summ.get("n_violations"):
            self._event("gpu-train-veil", id=job.id, n=summ["n_violations"],
                        where=[v["where"] for v in summ["violations"][:10]])
        subprocess.run(["chmod", "-R", "a+rX", str(staged)], timeout=60, check=False, stdin=subprocess.DEVNULL)
        self.isolation.put_back(staged / "train.log", f"jobs/{job.name}/train.log")
        if (staged / "out").is_dir():
            self.isolation.put_back(staged / "out", f"jobs/{job.name}/out")
        return n

    # -- the night's end
    def close(self) -> None:
        self.closed = True

    def wait_until(self, t: float) -> None:
        while time.time() < t:
            th = self.thread
            if th is None or not th.is_alive():
                return
            th.join(timeout=min(5.0, max(0.1, t - time.time())))

    def running(self) -> int:
        return sum(1 for j in self.jobs if j.status in ("queued", "running"))

    def diversity_by_sha(self) -> dict:
        """{checkpoint sha256: the numbers-only diversity of the job that wrote it} (D60, for models/checkpoints.json)."""
        return {c["sha256"]: DJ.public(j.diversity) for j in self.jobs for c in j.checkpoints
                if j.diversity and "error" not in j.diversity}

    def summary(self) -> dict:
        left = self.budget.left()
        return {"key": self.key, "jobs": [j.record() for j in self.jobs], "usd": round(self.budget.spent_usd, 4),
                "min": round(self.budget.spent_s / 60, 2), "jobs_run": self.budget.jobs, "left": left,
                "refused": sum(1 for j in self.jobs if j.status == "refused"),
                "checkpoints": [c for j in self.jobs for c in j.checkpoints],
                "over_cap": self.budget.spent_usd > self.budget.max_usd + 1e-9 or self.budget.spent_s > self.budget.max_s + 1e-6}


def lint_name(rel: str) -> bool:
    """A returned file whose name carries forbidden vocabulary is dropped (the Veil)."""
    return bool(hits(rel))


def _binary(p: Path) -> bool:
    try:
        with open(p, "rb") as f:
            chunk = f.read(8192)
        if b"\0" in chunk:
            return True
        chunk.decode("utf-8")
        return False
    except UnicodeDecodeError:
        return True
    except OSError:
        return True
