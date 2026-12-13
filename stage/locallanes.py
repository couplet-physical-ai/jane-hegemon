"""Local MuJoCo lanes (JH_LANES=local): every cell of a lane job as a bounded `python -m sim.mujoco.episode` on this
machine. The single-machine demo's executor (scripts/demo.py); production lineages never set JH_LANES and keep
stage/lanes.py (fleet boxes over ssh, Isaac and the MuJoCo CPU lanes of stage/mjlanes.py).

    rows = run_job(job)      # job = stage/round.py run_cells' lane job; one row per cell, in job["cells"] order

- **Where**: the library package is installed as $JH_BOX_HOME/jh/libs/jhlib_<sha8>/ (copy + __init__.py, atomic) and
  the candidate harness's lane files (stage/exam.py HARNESS_BOX_FILES) as $JH_BOX_HOME/jh/harness/<sha8>/, the paths
  the compiled specs already name (stage/exam.py compile_cells). JH_BOX_HOME is required: a local run never writes into
  the production box home.
- **Specs**: sim.parity.jane.lane_spec (the gate's derivation: the Isaac transport dropped, the scene pinned), with the
  cell's own out dir OUT/<cell_key>/. L2-on cells are allowed here, and only here: stage/mjlanes.py keeps refusing them
  on the fleet. On MuJoCo there is no RGB, so Jev and Jane realtime get text only (a demo deviation: no parity gate
  covers L2-on MuJoCo cells).
- **Scene**: every episode expects the scene sha256 of the job (`scene_sha256`), else the digest of the scene this
  checkout runs (JH_MJ_SCENE or orb/lab-p4a/build/mujoco/scene.xml); a different scene is an invalid row.
- **Slots**: at most JH_LOCAL_LANES episodes at once on the machine (default: the CPU count), across every round,
  arm, rehearsal and final of every process: a slot is an flock on $JH_STAGE_DIR/local-slots/slot-<i> (default
  ~/.cache/jane-hegemon/local-slots), held while the episode runs and freed by the kernel if the holder dies.
- **Episodes**: `timeout --kill-after=10 T python -u -m sim.mujoco.episode --spec spec.in.json` (T =
  JH_LOCAL_EPISODE_TIMEOUT_S, default 900) in its own session, single-threaded BLAS and software GL, and a
  Python-side wait bound that kills the session (never by name). Rendering: MUJOCO_GL as set, else osmesa when
  libOSMesa is installed, else egl.
- **Retries**: an invalid row is retried once (job max_attempts, 2), in a fresh dir; the earlier attempt moves to
  OUT/_attempts/<cell_key>.a<n>/. A physics blow-up under the exam's `blowup: "invalid"` is final (stage.lanes).
- **Resumable**: a cell whose result.json is already there is not run again (its earlier attempts are counted from
  OUT/_attempts/), so re-running the same job reads what finished and runs only what is missing.
- **Identical episodes** (opt-in, JH_LOCAL_REUSE=1, scripts/demo.py): a cell whose episode spec equals one that already
  ended valid on this machine (everything but the output dir and the arm labels: seed, params, chaos, hooks, the
  library's and the harness's content hashes, L2, the scene) is served from that episode's result instead of being run
  again: on one machine a MuJoCo episode is deterministic (single-threaded physics, an iteration-counted planner,
  per-cell seeded faults). L2-on cells only with the scripted model (JANE_LLM_API=scripted): a live model is not
  deterministic. The row and its events carry `reused_from`; the index lives in $JH_STAGE_DIR/local-reuse/.
- **Bounds**: job `timeout_s` (a night's hard-capped rehearsal) ends every unfinished cell invalid ("job timeout"),
  `tail_cutoff` {after_s} ends the last max(1, 10 %) of a rehearsal's cells after after_s, `exclude` (scoring plan) makes
  excluded rows without running them; cut cells are marked `cutoff` as on the fleet.
- **Events and rows**: shift-started / shift-scored with the fleet lanes' schema (box "local", lane local-<slot>) into
  job events_path; rows by stage.lanes.build_row (box "local", usd_h 0: a local CPU costs nothing per hour here),
  row["backend"] = "mujoco".

Job keys this executor does not implement are refused (never silently ignored): vla_skill, vlm_skill, blowup_check,
episode_wall, deep_contact_audit, sealed_feed. Scheduling-only keys of the fleet (gpu_kinds, lane_exam, lanes_first,
speculative, lanes_dir) change nothing here.
"""
from __future__ import annotations

import collections
import contextlib
import ctypes.util
import fcntl
import hashlib
import json
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

from . import exam as X
from . import lanes as L

REPO = Path(__file__).resolve().parents[1]
EPISODE_MODULE = "sim.mujoco.episode"
EPISODE_TIMEOUT_S = 900.0
KILL_AFTER_S = 10
WAIT_EXTRA_S = 60.0          # the Python-side bound beyond `timeout`: kill the episode's session
SLOT_POLL_S = 0.5
POLL_S = 1.0
UNSUPPORTED = ("vla_skill", "vlm_skill", "blowup_check", "episode_wall", "deep_contact_audit", "sealed_feed")
THREAD_ENV = ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS", "LP_NUM_THREADS")


def log(msg: str) -> None:
    L.log(f"local: {msg}")


def on() -> bool:
    """JH_LANES=local (set by scripts/demo.py): stage/round.py run_cells sends its lane jobs here."""
    return os.environ.get("JH_LANES") == "local"


def lanes() -> int:
    """JH_LOCAL_LANES, else the CPU count (one MuJoCo episode per core)."""
    v = os.environ.get("JH_LOCAL_LANES")
    n = int(v) if v else (os.cpu_count() or 2)
    if n < 1:
        raise ValueError(f"JH_LOCAL_LANES={v!r}: want a positive integer")
    return n


def slot_dir() -> Path:
    base = os.environ.get("JH_STAGE_DIR")
    d = Path(base) / "local-slots" if base else Path.home() / ".cache" / "jane-hegemon" / "local-slots"
    d.mkdir(parents=True, exist_ok=True)
    return d


def box_home() -> Path:
    """$JH_BOX_HOME, the home the compiled specs name (stage/exam.py BOX_HOME). Required: a local run never installs into
    the production default (/home/ubuntu)."""
    if not os.environ.get("JH_BOX_HOME"):
        raise RuntimeError("JH_LANES=local needs JH_BOX_HOME (where local lanes install libraries and harnesses; "
                           "scripts/demo.py sets it under its output dir)")
    if Path(os.environ["JH_BOX_HOME"]).resolve() != Path(X.BOX_HOME).resolve():
        raise RuntimeError(f"JH_BOX_HOME changed since stage.exam was imported ({X.BOX_HOME} -> {os.environ['JH_BOX_HOME']})")
    return Path(os.environ["JH_BOX_HOME"])


def episode_timeout(job: dict) -> float:
    v = os.environ.get("JH_LOCAL_EPISODE_TIMEOUT_S")
    return float(v) if v else float(job.get("local_episode_timeout") or EPISODE_TIMEOUT_S)


def gl_backend() -> str:
    """MUJOCO_GL as set; else osmesa when libOSMesa is installed (the CPU-box choice), else egl (Mesa's surfaceless
    software renderer works without a display)."""
    if os.environ.get("MUJOCO_GL"):
        return os.environ["MUJOCO_GL"]
    return "osmesa" if ctypes.util.find_library("OSMesa") else "egl"


def scene_sha256() -> str:
    """The digest of the scene this checkout runs (sim.mujoco.model: JH_MJ_SCENE, else the committed Orb build), the
    same hash as sim.mujoco.model.scene_digest (stdlib: no mujoco import here)."""
    from . import mjlanes  # noqa: PLC0415 - stdlib only

    p = os.environ.get("JH_MJ_SCENE")
    scene = Path(p) if p else REPO / "orb" / "lab-p4a" / "build" / "mujoco" / "scene.xml"
    if not scene.is_file():
        raise FileNotFoundError(f"{scene}: no MuJoCo scene (the committed Orb build, or JH_MJ_SCENE)")
    return mjlanes.scene_digest(scene)


REUSE_LABELS = ("out", "cell_key", "suite")          # labels: never part of what the episode does
REUSE_NESTED = {"jh": ("phase", "isaac_cell", "rep"), "floor": ("phase", "shift_id")}


def reuse_on(spec: dict) -> bool:
    """JH_LOCAL_REUSE=1; an L2-on cell only with the scripted model (a live model is not deterministic)."""
    if os.environ.get("JH_LOCAL_REUSE") != "1":
        return False
    l2 = (spec.get("crystal") or {}).get("l2") == "on" or bool(((spec.get("floor") or {}).get("realtime") or {}).get("on"))
    return not l2 or os.environ.get("JANE_LLM_API") == "scripted"


def reuse_key(lane: dict) -> str:
    """The identity of what an episode does: its lane spec without the output dir and the arm labels."""
    s = {k: v for k, v in lane.items() if k not in REUSE_LABELS}
    for k, drop in REUSE_NESTED.items():
        if isinstance(s.get(k), dict):
            s[k] = {x: v for x, v in s[k].items() if x not in drop}
    return hashlib.sha256(json.dumps(s, sort_keys=True, default=str).encode()).hexdigest()


def reuse_dir() -> Path:
    base = os.environ.get("JH_STAGE_DIR")
    d = Path(base) / "local-reuse" if base else Path.home() / ".cache" / "jane-hegemon" / "local-reuse"
    d.mkdir(parents=True, exist_ok=True)
    return d


def episode_env(lab: Path, libs: Path) -> dict:
    """The episode's environment (stage/mjlanes.py env_prelude, locally): this checkout first, then the lab tree, its
    openyam-bench and robots/, then the installed libraries; one thread per math library and per software renderer."""
    gl = gl_backend()
    env = {**os.environ, "PYTHONPATH": os.pathsep.join([str(REPO), str(lab), str(lab / "robots" / "vendor" / "openyam-bench"),
                                                         str(lab / "robots"), str(libs)]),
           "MUJOCO_GL": gl, "PYOPENGL_PLATFORM": os.environ.get("PYOPENGL_PLATFORM") or gl,
           "PYTHONDONTWRITEBYTECODE": "1", "GIT_TERMINAL_PROMPT": "0"}
    for k in THREAD_ENV:
        env.setdefault(k, "1")
    return env


# ------------------------------------------------------------------------------------------------ installs
@contextlib.contextmanager
def _flock(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)


def _install_tree(dest: Path, fill) -> None:
    """Write `dest` once (atomic rename of a private tmp dir, under a lock); an existing complete dest is kept."""
    if (dest / ".jh-complete").exists():
        return
    with _flock(dest.parent / f".{dest.name}.lock"):
        if (dest / ".jh-complete").exists():
            return
        tmp = dest.with_name(f".{dest.name}.tmp-{os.getpid()}-{threading.get_ident()}")
        shutil.rmtree(tmp, ignore_errors=True)
        tmp.mkdir(parents=True)
        fill(tmp)
        (tmp / ".jh-complete").write_text(dest.name + "\n")
        if dest.exists():   # an incomplete earlier install (a crash): replaced
            shutil.rmtree(dest)
        tmp.rename(dest)


def install_library(lib_pkg: Path, home: Path | None = None) -> str:
    """The library package {library/rK.py, models/*} as HOME/jh/libs/jhlib_<sha8>/ (the module prefix the compiled specs
    import). Python libraries only: a Rust build manifest (library/build.json) is refused here."""
    lib_pkg = Path(lib_pkg)
    if (lib_pkg / "library" / "build.json").is_file():
        raise RuntimeError(f"{lib_pkg}: a Rust library; local lanes run Python libraries only")
    prefix = f"jhlib_{X.files_sha(lib_pkg)}"

    def fill(tmp: Path) -> None:
        shutil.copytree(lib_pkg, tmp, dirs_exist_ok=True, ignore=shutil.ignore_patterns("__pycache__"))
        (tmp / "__init__.py").touch()
        (tmp / "library" / "__init__.py").touch()
    _install_tree((home or box_home()) / "jh" / "libs" / prefix, fill)
    return prefix


def install_harness(harness_dir: Path | None, home: Path | None = None) -> Path:
    """The harness files a lane reads (settings.json, skills/realtime/SKILL.md, AGENT.md) as HOME/jh/harness/<sha8>/."""
    d, files = X.harness_files(harness_dir)
    sha = X.harness_sha8(harness_dir)

    def fill(tmp: Path) -> None:
        for f in files:
            (tmp / f).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(d / f, tmp / f)
    dest = (home or box_home()) / "jh" / "harness" / sha
    _install_tree(dest, fill)
    return dest


# ------------------------------------------------------------------------------------------------ slots
class Slots:
    """N machine-wide episode slots (flock files): acquire() -> (index, open file) or None once `stop()` says so."""

    def __init__(self, n: int, d: Path | None = None):
        self.n, self.d = int(n), d or slot_dir()

    def acquire(self, stop) -> tuple[int, object] | None:
        start = (os.getpid() + threading.get_ident()) % self.n
        while True:
            if stop():
                return None
            for j in range(self.n):
                i = (start + j) % self.n
                f = open(self.d / f"slot-{i}", "a")
                try:
                    fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    f.close()
                    continue
                return i, f
            time.sleep(SLOT_POLL_S)

    @staticmethod
    def release(held: tuple[int, object]) -> None:
        f = held[1]
        with contextlib.suppress(Exception):
            fcntl.flock(f, fcntl.LOCK_UN)
        f.close()


# ------------------------------------------------------------------------------------------------ the job
class LocalJob:
    def __init__(self, job: dict, *, n_lanes: int | None = None, episode_argv: list[str] | None = None,
                 python: str | None = None, slots: Slots | None = None, home: Path | None = None, now=time.time):
        bad = [k for k in UNSUPPORTED if job.get(k)]
        if bad:
            raise NotImplementedError(f"job {job.get('id')}: local lanes do not implement {bad}")
        backend = job.get("backend") or "isaac"
        if backend != "mujoco":
            raise NotImplementedError(f"job {job.get('id')}: backend {backend!r} (or a routed job); local lanes run "
                                      "MuJoCo only: the exam needs \"backend\": \"mujoco\" and no `routing`")
        self.job = dict(job)
        self.id = str(job["id"])
        self.now = now
        self.out = Path(job["out_dir"])
        self.max_attempts = int(job.get("max_attempts") or 2)
        self.n = int(n_lanes or lanes())
        self.slots = slots or Slots(self.n)
        self.home = home
        self.py = python or os.environ.get("JH_LOCAL_PYTHON") or sys.executable
        self.argv = episode_argv
        self.timeout = episode_timeout(job)
        self.specs: dict[str, dict] = {}
        self.order: list[str] = []
        for s in job["cells"]:
            s = dict(s)
            s.setdefault("cell_key", X.cell_key((s.get("jh") or {}).get("scenario") or s["floor"]["scenario"], s["seed"]))
            if s["cell_key"] in self.specs:
                raise ValueError(f"job {self.id}: duplicate cell {s['cell_key']}")
            self.specs[s["cell_key"]] = s
            self.order.append(s["cell_key"])
        self.rows: dict[str, dict] = {}
        self.attempts: dict[str, int] = {k: 0 for k in self.order}
        self.queue: collections.deque[str] = collections.deque()
        self.running: dict[str, dict] = {}     # cell -> {"proc", "slot", "t0", "killed"}
        self.lock = threading.Lock()
        self.stop_why: str | None = None
        self.cut: set[str] = set()             # cells the stop cut (their rows end invalid with stop_why)

    # -- helpers
    def _event(self, kind: str, k: str, extra: dict, attempt: int) -> None:
        """shift-started / shift-scored, field for field as stage.lanes.JobRun._event."""
        s = self.specs[k]
        jh = s.get("jh") or {}
        shift = hashlib.sha256(f"{self.id}|{k}|a{attempt}|l0".encode()).hexdigest()[:16]
        ev = {"ts": L.iso(), "event": kind}
        for f, env in (("gen", "JH_GEN"), ("examDigest", "JH_EXAM_DIGEST"), ("lineage", None)):
            v = self.job.get(f)
            if v is None and env and os.environ.get(env):
                v = int(os.environ[env]) if f == "gen" and os.environ[env].isdigit() else os.environ[env]
            if v is not None:
                ev[f] = v
        ev.update({"shift": shift, "backend": "mujoco", "candidate": self.job.get("candidate") or jh.get("candidate"),
                   "split": self.job.get("split") or jh.get("split"), "phase": self.job.get("phase") or jh.get("phase"),
                   "cell": f"{jh.get('scenario')}#{int(jh.get('rep', 0))}", "cell_key": k, "seed": s["seed"],
                   "attempt": attempt})
        ev.update({f: self.job[f] for f in ("arm", "night") if self.job.get(f) is not None})
        ev.update({x: v for x, v in extra.items() if not (x == "l1_ms_p95" and v is None)})
        ev["id"] = f"{shift}:{kind}"
        L.append_event(self.job.get("events_path"), ev)

    def _final_invalid(self, k: str, why: str, cutoff: bool = False) -> None:
        row = L.build_row(self.specs[k], None, {"invalid_reason": why, "attempts": self.attempts[k], "box": "local"},
                          self.job.get("blowup"))
        row.update(backend="mujoco", box_id="local")
        if cutoff:
            row["cutoff"] = True
        self.rows[k] = row

    def _row(self, k: str, res: dict, lane_s: float | None) -> dict:
        meta = {"box": "local", "attempts": self.attempts[k], "lane_s": lane_s, "usd_h": 0.0, "lanes_on_box": 1}
        row = L.build_row(self.specs[k], res, meta, self.job.get("blowup"), self.job.get("lane_boot"))
        row.update(backend="mujoco", box_id="local")
        if res.get("reused_from"):
            row["reused_from"] = res["reused_from"]
        return row

    def _final(self, row: dict) -> bool:
        return bool(row["valid"]) or self.attempts[row["cell_key"]] >= self.max_attempts \
            or L.final_invalid(self.job, row.get("invalid_reason"))

    def _aside(self, k: str) -> None:
        """An invalid attempt's dir moves to OUT/_attempts/<cell>.a<n>/ (the retry runs in a fresh dir)."""
        src = self.out / k
        dst = self.out / "_attempts" / f"{k}.a{self.attempts[k]}"
        dst.parent.mkdir(parents=True, exist_ok=True)
        if dst.exists():
            shutil.rmtree(dst)
        if src.exists():
            src.rename(dst)

    def _resume(self, k: str) -> bool:
        """True when the cell is settled from disk (its row made); else its stale dir is cleared for a fresh attempt."""
        prev = sorted((self.out / "_attempts").glob(f"{k}.a*")) if (self.out / "_attempts").is_dir() else []
        self.attempts[k] = len(prev)
        rp = self.out / k / "result.json"
        if not rp.is_file():
            shutil.rmtree(self.out / k, ignore_errors=True)
            return False
        try:
            res = json.loads(rp.read_text())
        except ValueError:
            shutil.rmtree(self.out / k, ignore_errors=True)
            return False
        self.attempts[k] += 1
        row = self._row(k, res, res.get("_lane_wall_s"))
        if self._final(row):
            self.rows[k] = row
            return True
        self._aside(k)
        return False

    def _spec_file(self, k: str, scene: str) -> tuple[Path, dict]:
        from sim.parity.jane import lane_spec  # noqa: PLC0415 - stdlib only

        d = self.out / k
        d.mkdir(parents=True, exist_ok=True)
        spec = {**lane_spec(self.specs[k], scene), "out": str(d.resolve())}
        p = d / "spec.in.json"
        p.write_text(json.dumps(spec, indent=1, default=float))
        return p, spec

    def _reused(self, k: str, sp: Path, spec: dict, lane: str, a: int) -> bool:
        """JH_LOCAL_REUSE: serve the cell from an identical episode that already ended valid (module doc)."""
        if not reuse_on(spec):
            return False
        idx = reuse_dir() / f"{reuse_key(spec)}.json"
        try:
            src = Path(json.loads(idx.read_text())["result"])
            res = json.loads(src.read_text())
        except (OSError, ValueError, KeyError):
            return False
        if not res.get("valid") or src.parent.resolve() == sp.parent.resolve():
            return False
        res = {**res, "reused_from": str(src.parent)}
        (sp.parent / "result.json").write_text(json.dumps(res, indent=1))
        (sp.parent / "episode.log").write_text(f"reused: an identical episode already ran valid in {src.parent} "
                                               "(JH_LOCAL_REUSE=1, stage/locallanes.py)\n")
        self._event("shift-started", k, {"box": "local", "box_name": "local", "lane": lane}, a)
        row = self._row(k, res, 0.0)
        row["reused_from"] = str(src.parent)
        self._event("shift-scored", k, {"box": "local", "box_name": "local", "lane": lane, "reused_from": str(src.parent)}
                    | {x: row[x] for x in ("valid", "success", "strict", "llm_calls", "l1_ms_p95", "usd", "wall_s")}
                    | {x: row[x] for x in ("realtime_calls", "jane_ok", "jane_err", "jev_err", "invalid_reason")}, a)
        self.rows[k] = row
        return True

    @staticmethod
    def _remember(spec: dict, rp: Path) -> None:
        """A valid episode joins the reuse index (first one wins; atomic)."""
        if not reuse_on(spec):
            return
        idx = reuse_dir() / f"{reuse_key(spec)}.json"
        if idx.exists():
            return
        tmp = idx.with_name(f".{idx.name}.{os.getpid()}.{threading.get_ident()}")
        tmp.write_text(json.dumps({"result": str(rp.resolve()), "ts": L.iso()}))
        os.replace(tmp, idx)

    # -- one attempt
    def _attempt(self, k: str, slot: int, scene: str, env: dict) -> None:
        self.attempts[k] += 1
        a = self.attempts[k]
        sp, spec = self._spec_file(k, scene)
        lane = f"local-{slot}"
        if self._reused(k, sp, spec, lane, a):
            return
        argv = (self.argv or [self.py, "-u", "-m", EPISODE_MODULE]) + ["--spec", str(sp)]
        if shutil.which("timeout"):
            argv = ["timeout", f"--kill-after={KILL_AFTER_S}", str(int(self.timeout))] + argv
        self._event("shift-started", k, {"box": "local", "box_name": "local", "lane": lane}, a)
        t0 = time.monotonic()
        with open(sp.parent / "episode.log", "ab") as logf:
            p = subprocess.Popen(argv, cwd=str(REPO), env=env, stdin=subprocess.DEVNULL, stdout=logf,
                                 stderr=subprocess.STDOUT, start_new_session=True)
            with self.lock:
                self.running[k] = {"proc": p, "slot": slot, "t0": time.monotonic(), "killed": None}
            bound = self.timeout + KILL_AFTER_S + WAIT_EXTRA_S
            while p.poll() is None:
                with self.lock:
                    killed = self.running[k]["killed"]
                if killed or time.monotonic() - t0 > bound:
                    _killpg(p)
                    with contextlib.suppress(subprocess.TimeoutExpired):
                        p.wait(timeout=30)
                    break
                time.sleep(POLL_S)
        lane_s = round(time.monotonic() - t0, 1)
        with self.lock:
            killed = self.running.pop(k, {}).get("killed")
        if killed:   # the job's stop (timeout / tail cut-off): invalid, no retry, the shift closed
            self._event("shift-scored", k, {"box": "local", "lane": lane, "valid": False, "success": False, "strict": False,
                                            "llm_calls": 0, "usd": 0.0, "wall_s": lane_s, "invalid_reason": killed}, a)
            self._final_invalid(k, killed, cutoff=True)
            return
        rp = sp.parent / "result.json"
        res = None
        with contextlib.suppress(OSError, ValueError):
            res = json.loads(rp.read_text())
        if not isinstance(res, dict):
            rc = p.returncode
            res = {"valid": False, "success": False, "backend": "mujoco",
                   "invalid_reason": f"no result (rc={rc}{', timeout' if rc in (124, 137, -9) else ''})"}
            rp.write_text(json.dumps(res, indent=1))
        row = self._row(k, res, lane_s)
        self._event("shift-scored", k, {"box": "local", "box_name": "local", "lane": lane}
                    | {x: row[x] for x in ("valid", "success", "strict", "llm_calls", "l1_ms_p95", "usd", "wall_s")}
                    | {x: row[x] for x in ("realtime_calls", "jane_ok", "jane_err", "jev_err", "invalid_reason")}
                    | {x: row[x] for x in ("l1_errors_total", "l1_errors") if x in row}, a)
        if row.get("valid"):
            self._remember(spec, rp)
        if self._final(row):
            self.rows[k] = row
            return
        log(f"{self.id}: {k} invalid ({row.get('invalid_reason')}); attempt {a + 1} of {self.max_attempts}")
        self._aside(k)
        with self.lock:
            self.queue.appendleft(k)

    def _worker(self, scene: str, env: dict) -> None:
        while True:
            with self.lock:
                if self.stop_why or not self.queue:
                    return
                k = self.queue.popleft()
            held = self.slots.acquire(lambda: self.stop_why is not None)
            if held is None:
                with self.lock:
                    self.queue.appendleft(k)
                return
            try:
                if self.stop_why:
                    with self.lock:
                        self.queue.appendleft(k)
                    return
                self._attempt(k, held[0], scene, env)
            except Exception as e:  # noqa: BLE001 - one cell's harness error is that cell's invalid row
                log(f"{self.id}: {k}: {e!r}")
                with self.lock:
                    self.running.pop(k, None)
                self._final_invalid(k, f"local lane: {e!r}"[:300])
            finally:
                Slots.release(held)

    def _stop(self, why: str) -> None:
        with self.lock:
            if self.stop_why:
                return
            self.stop_why = why
            for k, r in self.running.items():
                r["killed"] = why
                _killpg(r["proc"])
        log(f"{self.id}: {why}")

    # -- the job
    def run(self) -> list[dict]:
        excl = set(self.job.get("exclude") or ())
        for k in self.order:
            if k in excl:
                self.rows[k] = {**L.build_row(self.specs[k], None, {"invalid_reason": "excluded by the scoring plan",
                                                                  "attempts": 0}, self.job.get("blowup")),
                                "excluded": True, "usd": 0.0, "backend": "mujoco"}
            elif not self._resume(k):
                self.queue.append(k)
        if self.queue:
            scene = self.job.get("scene_sha256") or scene_sha256()
            libs = (self.home or box_home()) / "jh" / "libs"
            if self.job.get("library_pkg"):
                pref = install_library(Path(self.job["library_pkg"]), self.home)
                want = {str((s.get("crystal") or {}).get("library") or "").split(".")[0] for s in self.specs.values()}
                if want - {pref}:
                    raise RuntimeError(f"job {self.id}: cells import {sorted(want)}, the job's library is {pref}")
            install_harness(Path(self.job["harness_dir"]) if self.job.get("harness_dir") else None, self.home)
            env = episode_env(X.lab_dir(), libs)
            todo = len(self.queue)
            log(f"{self.id}: {todo} of {len(self.order)} cell(s) to run on {min(self.n, todo)} local lane(s) "
                f"(machine-wide {self.n}; GL {env['MUJOCO_GL']}; episode cap {int(self.timeout)} s)")
            t_start = self.now()
            deadline = t_start + float(self.job["timeout_s"]) if self.job.get("timeout_s") else None
            tc = self.job.get("tail_cutoff") or None
            tail_since = None
            th = [threading.Thread(target=self._worker, args=(scene, env), name=f"local-{self.id[:24]}-{i}", daemon=True)
                  for i in range(min(self.n, todo))]
            for t in th:
                t.start()
            while any(t.is_alive() for t in th):
                time.sleep(POLL_S)
                if deadline is not None and self.now() > deadline:
                    self._stop("job timeout")
                left = [k for k in self.order if k not in self.rows]
                if tc and left and len(left) <= max(1, len(self.order) // 10):
                    tail_since = tail_since or self.now()
                    if self.now() - tail_since >= float(tc.get("after_s") or 1200):
                        self._stop(f"tail cutoff: unfinished {int(self.now() - tail_since)} s after the rest of the "
                                   "job was done")
                # a worker that returned leaves queued retries to the others; restart one if none is left
                if self.queue and not self.stop_why and not any(t.is_alive() for t in th):
                    th.append(threading.Thread(target=self._worker, args=(scene, env), daemon=True))
                    th[-1].start()
            for t in th:
                t.join()
        for k in self.order:   # never started (stopped while queued): invalid, cut
            if k not in self.rows:
                self._final_invalid(k, self.stop_why or "local lane: not run", cutoff=bool(self.stop_why))
        rows = [self.rows[k] for k in self.order]
        bad = sum(1 for r in rows if not r.get("valid"))
        log(f"{self.id}: done, {len(rows) - bad} valid, {bad} invalid")
        return rows


def _killpg(p: subprocess.Popen) -> None:
    """The episode's own session only (it was started with start_new_session: its pid is its process group); never a
    group <= 1 or our own."""
    if p.poll() is not None or p.pid <= 1 or p.pid == os.getpgid(0):
        return
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(p.pid, signal.SIGKILL)


def run_job(job: dict, **kw) -> list[dict]:
    """stage/round.py run_cells (JH_LANES=local): one row per cell of the job, in job["cells"] order."""
    return LocalJob(job, **kw).run()
