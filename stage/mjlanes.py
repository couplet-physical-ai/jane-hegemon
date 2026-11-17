"""MuJoCo lanes (D24, D33): a FleetView / BoxOps pair that runs a lineage's MuJoCo-routed cells on CPU boxes.

stage.lanes.run_job uses it for the MuJoCo part of a routed job (stage/routing.py); everything else (queue, retries,
watchdogs, ledger, events, rows) is stage.lanes' and backend-agnostic.

- **Boxes**: our CPU boxes (fleet `--class cpu`, campaign `jh-mj`; JH_MJ_LANE_CAMPAIGNS overrides), ready per the
  fleet's gate. Lanes per box = the fleet's `lanes_fit` (vCPU // 2 on an empty box: 16 on a c7i.8xlarge, the gate's
  2 x 8). They come up through the fleet controller with a budget (`MjFleetView.want`: only when the operator file
  FLEET_DIR/mj-autoscale.json says how much) and come down through the existing idle-sweep (scripts/fleet-tick.sh
  sweeps campaign jh-mj even while a lineage runs: a CPU box is back in ~2 min).
- **A box** (`prepare_mj`): ~/jh/mjvenv (uv, python 3.12, mujoco 4.0.1 and CPU torch 2.15.0, as the gate ran;
  libosmesa6), the lab tree ~/jh/lab/<commit> (the same tree the Isaac lanes get), our bundle ~/jh/srcs/<content> = floor/ veil/
  jane/ + sim/mujoco + the Orb build of the exam's scene (FLEET-side copy /data/jane-hegemon/mujoco/build/<sha12>,
  git-ignored), the job's library package and harness (the Isaac install functions). ~/jh/READY.json kind "mujoco".
- **A lane**: one `sim.mujoco.batch --lanes 1` process (a fresh in-process MuJoCo server per episode), detached with
  setsid like an Isaac lane, same progress file and stall watchdog. Its plan is the cells' compiled specs as
  sim/parity/jane.py derives them for the gate: minus the Isaac transport (target, stage, out, server_env,
  server_script), plus expect_scene_sha256 (another scene = an invalid row, never scored). Floor hook, library and
  harness as compiled; L2 off (a MuJoCo lane refuses an L2-on cell).
- **Rows**: result.json is learning.eval's row plus backend "mujoco"; stage.lanes.build_row makes the same row schema,
  row["backend"] = "mujoco".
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
import threading
import time
from pathlib import Path

from fleet import config as fconfig
from fleet import state as fstate

from . import box as B
from . import exam
from . import lanes as L

CAMPAIGNS = "jh-mj"
BUILD_ROOT = Path(os.environ.get("JH_MJ_BUILD_ROOT", "/data/jane-hegemon/mujoco/build"))
VENV = "$HOME/jh/mjvenv"
PY_VERSION = "3.12"
PKGS = ["numpy", "scipy", "mujoco==4.0.1", "usd-core", "msgpack", "websockets>=13", "pyyaml", "pillow",
        "opencv-python-headless", "trimesh", "PyOpenGL"]
TORCH = ["torch==2.15.0", "torchvision==0.29.2"]          # CPU wheels: the library's ResNet-18 hand checker loads
TORCH_INDEX = "https://download.pytorch.org/whl/cpu"
APT = ["libosmesa6", "libgl1", "libglx-mesa0", "rsync"]
SIM_PATHS = ("sim/__init__.py", "sim/mujoco")
BUILD_FILES = (("lab-p4a", "build/mujoco"), ("lab-p4a", "build/ir.json"), ("lab-props", "build/mujoco"))
EXPECTED_EPISODE_S = 150.0     # the gate: p50 117 s per MuJoCo cell (one lane = one core)
WANT_EVERY_S = 1200            # at most one autoscale `fleet up` per 20 min
PREP_RETRY_S = 600             # a failed prepare waits this long before the next try on that box


def log(msg: str) -> None:
    L.log(f"mujoco: {msg}")


# ------------------------------------------------------------------------------------------------ box environment
def env_prelude(commit: str, src: str | None = None) -> str:
    """Shell lines that put a MuJoCo lane (or a check) in its venv with the lab tree + our bundle on PYTHONPATH (our
    bundle first, as the gate ran), headless osmesa rendering (depth for the routine's own perception only). The bundle
    is ~/jh/srcs/<src> (content-addressed, stage/box.py SRCS); src None = the legacy single ~/jh/src."""
    lab = f"$HOME/jh/lab/{commit}"
    home = B.src_home(src)
    pp = ":".join([home, lab, f"{lab}/robots/vendor/openyam-bench", f"{lab}/robots", "$HOME/jh/libs"])
    return (f"cd {home} || exit 7; export PYTHONPATH={pp}; export MUJOCO_GL=osmesa PYOPENGL_PLATFORM=osmesa "
            f"GIT_TERMINAL_PROMPT=0 PYTHONDONTWRITEBYTECODE=1; PY={VENV}/bin/python")


def lane_spec(spec: dict, scene_sha256: str) -> dict:
    """A compiled cell -> its MuJoCo episode spec, exactly as sim/parity/jane.py derives the gate's specs."""
    from sim.parity.jane import lane_spec as derive  # noqa: PLC0415 - stdlib only

    if (spec.get("crystal") or {}).get("l2") != "off":
        raise ValueError(f"{spec.get('cell_key')}: L2-on cells never run on MuJoCo (Jev / Jane realtime read RGB)")
    return derive(spec, scene_sha256)


def mj_lane(lane: dict, scene_sha256: str, src: str | None = None) -> dict:
    """stage.lanes' lane dict -> the MuJoCo lane (specs, env on bundle ~/jh/srcs/<src>, batch command, the episode's
    spec file)."""
    if lane.get("l2_on"):
        raise ValueError(f"lane {lane.get('name')}: L2-on lanes never run on MuJoCo")
    return {**lane, "backend": "mujoco", "specs": [lane_spec(s, scene_sha256) for s in lane["specs"]],
            "env": env_prelude(lane["lab_commit"], src), "spec_file": "spec.in.json",
            "batch": (f'"$PY" -u -m sim.mujoco.batch --plan "$L/plan.json" --out "$L" --lanes 1 '
                      f'--episode-timeout {int(lane["episode_timeout"])}')}


# ------------------------------------------------------------------------------------------------ the bundle
def scene_digest(scene_xml: Path) -> str:
    """sim.mujoco.model.scene_digest (stdlib copy: the runner has no mujoco): scene.xml + every asset."""
    h = hashlib.sha256(Path(scene_xml).read_bytes())
    for f in sorted((Path(scene_xml).parent / "assets").glob("*")):
        h.update(f.name.encode())
        h.update(f.read_bytes())
    return h.hexdigest()


def build_dir(scene_sha256: str) -> Path:
    return BUILD_ROOT / scene_sha256[:12]


def build_mj_src(scene_sha256: str, ref: str | None = None) -> tuple[Path, str]:
    """Our MuJoCo bundle: B.build_src (floor/ veil/ jane/) + sim/mujoco at REF (git archive, read-only) + the Orb
    build of the scene (BUILD_ROOT/<sha12>, refused unless its digest is scene_sha256). -> (dir, version)."""
    ref = ref or os.environ.get("JH_SRC_REF", "origin/main")
    bdir = build_dir(scene_sha256)
    got = scene_digest(bdir / "lab-p4a" / "build" / "mujoco" / "scene.xml") if (bdir / "lab-p4a").exists() else None
    if got != scene_sha256:
        raise RuntimeError(f"MuJoCo build {bdir}: scene {str(got)[:12]} != the exam's {scene_sha256[:12]} "
                           "(build it with sim/mujoco/build.sh and copy orb/<proj>/build there)")
    out, _ = B.build_src(ref)
    full = B.run(["git", "-C", str(B.REPO), "rev-parse", "--verify", f"{ref}^{{commit}}"], 30).stdout.strip()
    tar = out.parent / f"{out.name}.sim.tar"
    with open(tar, "wb") as f:
        p = subprocess.run(["timeout", "120", "git", "-C", str(B.REPO), "archive", "--format=tar", full, "--", *SIM_PATHS],
                           stdout=f, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL, timeout=150)
    if p.returncode != 0:
        raise RuntimeError(f"git archive {ref} sim/: {p.stderr.decode(errors='replace')[-300:]}")
    with tarfile.open(tar) as t:
        t.extractall(out, filter="data")
    tar.unlink()
    for proj, rel in BUILD_FILES:
        s, d = bdir / proj / rel, out / "orb" / proj / rel
        d.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(s, d) if s.is_dir() else shutil.copy2(s, d)
    (out / "VERSION").unlink(missing_ok=True)
    version = "m" + exam.files_sha(out) + ":" + full[:12] + ":" + scene_sha256[:12]
    (out / "VERSION").write_text(version + "\n")
    return out, version


def content(version: str | None) -> str | None:
    v = str(version or "")
    return v.split(":", 1)[0] if v.startswith("m") and ":" in v else None


_WANT: dict = {}
_WANT_LOCK = threading.Lock()


def want_src(scene_sha256: str, ref: str | None = None) -> str:
    """The bundle content this runner dispatches MuJoCo lanes with (computed once per process, like B.want_src)."""
    ref = ref or os.environ.get("JH_SRC_REF", "origin/main")
    with _WANT_LOCK:
        if (ref, scene_sha256) not in _WANT:
            d, v = build_mj_src(scene_sha256, ref)
            shutil.rmtree(d, ignore_errors=True)
            _WANT[(ref, scene_sha256)] = content(v)
        return _WANT[(ref, scene_sha256)]


# ------------------------------------------------------------------------------------------------ prepare
SETUP = r'''set -e
export DEBIAN_FRONTEND=noninteractive PATH=$HOME/.local/bin:$PATH
mkdir -p ~/jh/lab ~/jh/srcs ~/jh/libs ~/jh/harness ~/jh/runs ~/jane-lanes ~/.jane-hegemon/jobs
if ! dpkg -s APT_PKGS >/dev/null 2>&1; then
  sudo -n env DEBIAN_FRONTEND=noninteractive timeout 600 apt-get -y -q -o DPkg::Lock::Timeout=300 update >/dev/null
  sudo -n env DEBIAN_FRONTEND=noninteractive timeout 900 apt-get -y -q -o DPkg::Lock::Timeout=300 install APT_PKGS >/dev/null
fi
command -v uv >/dev/null || { timeout 300 curl -LsSf https://astral.sh/uv/install.sh -o /tmp/uv-install.sh && timeout 300 sh /tmp/uv-install.sh >/dev/null 2>&1; }
V=VENV_DIR
if [ "$(cat $V/.jh-pins 2>/dev/null)" != "PINS_ID" ]; then
  [ -x $V/bin/python ] || timeout 300 uv venv -q --python PYVER $V
  timeout 900 uv pip install -q --python $V/bin/python PIP_PKGS
  timeout 900 uv pip install -q --python $V/bin/python --index-url TORCH_INDEX TORCH_PKGS
  echo "PINS_ID" > $V/.jh-pins
fi
echo "SETUP=$($V/bin/python -c 'import mujoco, torch; print(mujoco.__version__, torch.__version__)')"
'''


def setup_script() -> str:
    pins = hashlib.sha256(json.dumps([PY_VERSION, PKGS, TORCH, APT]).encode()).hexdigest()[:12]
    return (SETUP.replace("APT_PKGS", " ".join(APT)).replace("VENV_DIR", VENV).replace("PINS_ID", pins)
            .replace("PYVER", PY_VERSION).replace("PIP_PKGS", " ".join(shlex.quote(p) for p in PKGS))
            .replace("TORCH_INDEX", TORCH_INDEX).replace("TORCH_PKGS", " ".join(TORCH)))


CHECK = r'''
import importlib, json, time
res = {}
for m in MODS:
    t = time.time()
    try:
        importlib.import_module(m)
        res[m] = "ok %.1fs" % (time.time() - t)
    except Exception as e:
        res[m] = "FAIL " + repr(e)[:300]
out = {"imports": res}
try:
    from sim.mujoco import model as M
    out["scene_sha256"] = M.scene_digest(M.DEFAULT_SCENE)
except Exception as e:
    out["scene_error"] = repr(e)[:300]
try:
    import mujoco
    m = mujoco.MjModel.from_xml_string("<mujoco><worldbody><light pos='0 0 2'/><geom size='0.1'/></worldbody></mujoco>")
    r = mujoco.Renderer(m, 32, 32)
    r.enable_depth_rendering()
    r.update_scene(mujoco.MjData(m))
    out["render"] = "ok" if r.render().shape == (32, 32) else "FAIL shape"
except Exception as e:
    out["render"] = "FAIL " + repr(e)[:300]
print("MJCHECK=" + json.dumps(out))
'''
CHECK_MODS = ["mujoco", "sim.mujoco.episode", "sim.mujoco.batch", "learning.eval.episode", "learning.novel.crystal",
              "learning.novel.judges", *B.BUNDLE_MODS]


def prepare_mj(box: B.Box, commit: str, scene_sha256: str, ref: str | None = None) -> dict:
    """Make one of OUR CPU boxes ready for MuJoCo lanes (idempotent; every step bounded): venv, lab tree, and the
    runner's bundle as ~/jh/srcs/<content>/ with its check record IMPORTS.json {version, lab_commit, imports,
    scene_sha256, render, ready, why} (written last). Writes ~/jh/READY.json (the box: kind, lab, setup, last check).
    A bundle dir is written once per content: two runners with different bundles (a lineage pinned to its checkout and
    a smoke at main) share a box without re-syncing each other's lanes' code (as on the Isaac boxes, stage/box.py)."""
    t0 = time.time()
    rep = {"box": box.id, "name": box.name, "kind": "mujoco", "lab_commit": commit, "ready": False}
    rc, out, err = B.bash(box, setup_script(), 2400)
    rep["setup"] = B._marked(out, "SETUP")
    if rc != 0 or not rep["setup"]:
        raise RuntimeError(f"{box.name}: MuJoCo setup rc={rc}: {(err or out)[-400:]}")
    lab = B.build_lab(commit)
    have = B._marked(B.bash(box, f"cat ~/jh/lab/{commit}/.jh-snapshot.json 2>/dev/null | head -c 2000 | sed 's/^/SNAP=/'", 30)[1], "SNAP")
    if not have or json.loads(have).get("repo_commit") != json.loads((lab / ".jh-snapshot.json").read_text())["repo_commit"]:
        rc = B.rsync(box, f"{lab}/", f"jh/lab/{commit}/", 2400, extra=["--delete", "-z", "--exclude", "__pycache__",
                                                                      "--exclude", ".jh-snapshot.json"])
        if rc != 0:
            raise RuntimeError(f"{box.name}: rsync lab rc={rc}")
        B.rsync(box, str(lab / ".jh-snapshot.json"), f"jh/lab/{commit}/.jh-snapshot.json", 60)
    sdir, sver = build_mj_src(scene_sha256, ref)
    c = content(sver)
    try:
        B._put_bundle(box, sdir, c, 600, extra=["-z"])
    finally:
        shutil.rmtree(sdir, ignore_errors=True)
    rep["bundle"] = sver
    B.install_harness(box, None)
    py = CHECK.replace("MODS", repr(CHECK_MODS))
    rc, out, err = B.bash(box, f"{env_prelude(commit, c)}\ntimeout 600 \"$PY\" - <<'PYEOF'\n{py}PYEOF\n", 660)
    chk = json.loads(B._marked(out, "MJCHECK") or "{}")
    rep.update(imports=chk.get("imports") or {}, scene_sha256=chk.get("scene_sha256"), render=chk.get("render"))
    bad = [m for m, v in rep["imports"].items() if not str(v).startswith("ok") and m not in B.JOB_MODS]   # per job
    why = []
    if bad or not rep["imports"]:
        why.append(f"imports: {bad or 'none ran'} {(err or '')[-200:]}")
    if rep["scene_sha256"] != scene_sha256:
        why.append(f"scene {str(rep['scene_sha256'])[:12]} != {scene_sha256[:12]} {chk.get('scene_error') or ''}")
    if rep["render"] != "ok":
        why.append(f"render: {rep['render']}")
    rep["ready"] = not why
    rep["why"] = "; ".join(why) or None
    rep["wall_s"] = round(time.time() - t0, 1)
    rep["ts"] = int(time.time())
    B._put_imports(box, c, {"version": sver, "lab_commit": commit, "imports": rep["imports"], "ts": rep["ts"],
                            **{k: rep[k] for k in ("scene_sha256", "render", "ready", "why")}})
    B.ssh(box, "bash -c 'cat > ~/jh/READY.json'", 30, stdin=json.dumps(rep, indent=1) + "\n")
    return rep


# ------------------------------------------------------------------------------------------------ the pair
class MjFleetView(L.FleetView):
    """Our ready CPU boxes of the MuJoCo campaign(s); `want` brings boxes up through the fleet controller when the
    operator file FLEET_DIR/mj-autoscale.json allows it (Felipe's / Hegemon's go with a budget):

        {"campaign": "jh-mj", "lanes": 16, "hours": 4, "max_usd": 5, "max_usd_total": 40}

    lanes = the campaign's target lanes (`fleet up --lanes`, idempotent: own running boxes count, stopped ones are
    restarted first); max_usd = `fleet up --max-usd` per call; max_usd_total = the campaign's spend cap (no `up` once
    the boxes' accrued spend plus this call's cap would pass it). At most one `up` per 20 min. No file: no launch,
    only a log line saying how to bring a box up."""

    def __init__(self, refresh: bool = True, campaigns: str | None = None):
        super().__init__(refresh=refresh, campaigns=campaigns or os.environ.get("JH_MJ_LANE_CAMPAIGNS", CAMPAIGNS),
                         box_class="cpu")
        self._said = 0.0
        self._proc = None

    def autoscale_file(self) -> Path:
        return L.fleet_dir() / "mj-autoscale.json"

    def want(self, n_todo: int, now: float | None = None) -> str:
        now = time.time() if now is None else now
        cfg = L.read_json(self.autoscale_file(), None)
        camp = (cfg or {}).get("campaign") or self.campaigns.split(",")[0]
        if not cfg:
            if now - self._said > 600:
                self._said = now
                log(f"{n_todo} MuJoCo cell(s) waiting and no ready box in {self.campaigns}: bring one up with "
                    f"`python -m fleet up --class cpu --campaign {camp} --lanes 16 --hours 4 --max-usd 5 --approve` "
                    f"or write {self.autoscale_file()}")
            return "no-file"
        if self._proc is not None and self._proc.poll() is None:
            return "launching"
        spent = campaign_spend(camp, now)
        cap_total = float(cfg.get("max_usd_total") or 0)
        per = float(cfg.get("max_usd") or 0)
        if per <= 0 or cap_total <= 0 or spent + per > cap_total:
            if now - self._said > 600:
                self._said = now
                log(f"autoscale refused: campaign {camp} spent ~${spent:.2f}, cap ${cap_total} (this call ${per})")
            return "budget"
        lk = open(L.fleet_dir() / "mj-autoscale.lock", "a")
        try:
            fcntl.flock(lk, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            lk.close()
            return "launching"
        try:
            last = L.read_json(L.fleet_dir() / "mj-autoscale.last.json", {})
            if now - float(last.get("ts") or 0) < WANT_EVERY_S:
                return "recent"
            lanes = max(1, min(int(cfg.get("lanes") or 16), 256))
            argv = ["timeout", "2400", sys.executable, "-m", "fleet", "up", "--class", "cpu", "--campaign", camp,
                    "--lanes", str(lanes), "--hours", str(float(cfg.get("hours") or 4)), "--max-usd", str(per), "--approve"]
            if cfg.get("spot_type"):
                argv += ["--spot-type", str(cfg["spot_type"])]
            (L.fleet_dir() / "mj-autoscale.last.json").write_text(json.dumps({"ts": int(now), "argv": argv, "todo": n_todo,
                                                                              "spent": round(spent, 2)}))
            logf = open(L.fleet_dir() / "mj-autoscale.log", "a")
            logf.write(f"[{L.iso(now)}] {n_todo} MuJoCo cell(s) waiting; spent ~${spent:.2f}: {shlex.join(argv)}\n")
            logf.flush()
            self._proc = subprocess.Popen(argv, cwd=str(B.REPO), stdin=subprocess.DEVNULL, stdout=logf, stderr=logf,
                                          start_new_session=True, env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
            logf.close()
            log(f"{n_todo} cell(s) waiting: fleet up --class cpu --campaign {camp} --lanes {lanes} (pid {self._proc.pid})")

            def reap(p=self._proc):
                with contextlib.suppress(Exception):
                    p.wait(timeout=2500)
                    self._last_refresh = 0.0
                    self._refresh()   # a fresh status.json so the new box is dispatchable at once
            threading.Thread(target=reap, daemon=True).start()
            return "up"
        finally:
            lk.close()


def campaign_spend(campaign: str, now: float | None = None) -> float:
    """What the campaign's boxes have cost so far (state file): accrued usd + the running stretch at its $/h."""
    now = time.time() if now is None else now
    tot = 0.0
    for b in (fstate.load().get("boxes") or {}).values():
        if b.get("campaign") != campaign:
            continue
        tot += float(b.get("usd") or 0)          # accrued at each stop (fleet.ops._accrue)
        if b.get("started_at") and b.get("active", True):   # the stretch running now (started_at is cleared at a stop)
            tot += max(0.0, now - float(b["started_at"])) / 3600 * float(b.get("usd_h") or 0)
    return tot


class MjBoxOps(L.BoxOps):
    """stage.lanes.BoxOps for CPU boxes: MuJoCo prepare instead of the Isaac one (no hydration, no GPU, no keys), the
    MuJoCo lane script; probe / pull / stop / cleanup are the Isaac lanes' own (same ~/jane-lanes and run-dir layout)."""

    def __init__(self, scene_sha256: str):
        super().__init__()
        if not scene_sha256:
            raise ValueError("MjBoxOps needs the exam's routing.scene_sha256")
        self.scene_sha256 = scene_sha256
        self._prep_fail: dict = {}

    def gpu(self, box_id: str) -> str | None:
        return None

    def ensure_ready(self, b: dict, job: dict, probe: dict | None = None) -> bool:
        box = L.FleetView.box_obj(b)
        if probe is None:
            probe = self.probe(b, {})
        if probe is None:
            return False
        ready, commit = probe.get("ready") or {}, job["lab_commit"]
        want = job.get("mj_src_content") or want_src(self.scene_sha256)
        rec = (probe.get("srcs") or {}).get(want) or {}   # this runner's bundle dir and its check (prepare_mj)
        if not (ready.get("kind") == "mujoco" and ready.get("lab_commit") == commit and rec.get("lab_commit") == commit
                and rec.get("ready") and rec.get("scene_sha256") == self.scene_sha256):
            self._prepare_bg(box, commit)
            return False
        bad = B.job_import_problem(B.bundle_ready(rec), job)   # a bundle hook only this job loads (floor.escalation, D36)
        if bad == "stale":                                     # no import results: prepare again (it re-imports)
            self._prepare_bg(box, commit)
            return False
        if bad:
            self._import_bad(box, job, bad)
            return False
        with self._lock:
            for kind, src in (("lib", job.get("library_pkg")), ("harness", job.get("harness_dir") or "")):
                if kind == "lib" and not src:
                    continue
                key = (b["id"], kind, str(src))
                if key in self._installed:
                    continue
                if kind == "lib":
                    B.install_library(box, Path(src))
                else:
                    B.install_harness(box, Path(src) if src else None)
                self._installed.add(key)
        return True

    def _prepare_bg(self, box: B.Box, commit: str) -> None:
        with self._lock:
            t = self._preparing.get(box.id)
            if (t is not None and t.is_alive()) or time.time() - self._prep_fail.get(box.id, 0.0) < PREP_RETRY_S:
                return

            def go():
                d = Path(os.environ.get("JH_STAGE_DIR", "/data/jane-hegemon/stage"))
                d.mkdir(parents=True, exist_ok=True)
                lk = open(d / f"prepare-{box.id}.lock", "a")
                try:
                    fcntl.flock(lk, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    lk.close()
                    return
                try:
                    log(f"{box.name}: preparing for MuJoCo lanes (lab {commit}, scene {self.scene_sha256[:12]})")
                    rep = prepare_mj(box, commit, self.scene_sha256)
                    log(f"{box.name}: prepared ready={rep.get('ready')} ({rep.get('wall_s')} s) {rep.get('why') or ''}")
                    if not rep.get("ready"):
                        self._prep_fail[box.id] = time.time()
                except Exception as e:  # noqa: BLE001 - a failed prepare leaves the box unused for a while
                    log(f"{box.name}: MuJoCo prepare failed: {e!r}")
                    self._prep_fail[box.id] = time.time()
                finally:
                    lk.close()

            t = threading.Thread(target=go, daemon=True)
            self._preparing[box.id] = t
            t.start()

    def launch(self, b: dict, lane: dict) -> int:
        box = L.FleetView.box_obj(b)
        src = lane.get("mj_src_content") or want_src(self.scene_sha256)   # the bundle ensure_ready checked
        rc, out, err = B.bash(box, L.launch_script(mj_lane(lane, self.scene_sha256, src)), 90)
        pid = B._marked(out, "LAUNCHED")
        if rc != 0 or not pid or not pid.isdigit():
            raise RuntimeError(f"launch {lane['name']} on {b['name']}: rc={rc} {(err or out)[-300:]}")
        return int(pid)

    def pull(self, b: dict, run: str, rel: str, dest: Path) -> dict | None:
        """As the Isaac pull, without the episode's own stage files (_stage: the per-episode USD the routine reads)."""
        box = L.FleetView.box_obj(b)
        tmp = dest.with_name(f".pull-{dest.name}")
        if tmp.exists():
            shutil.rmtree(tmp)
        tmp.mkdir(parents=True)
        ex = [x for p in (*L.PULL_EXCLUDE, "_stage") for x in ("--exclude", p)]
        rc = B.rsync(box, f"{run.replace('~/', '')}/{rel}/", str(tmp) + "/", 600, down=True, extra=ex)
        if rc != 0 or not (tmp / "result.json").exists():
            shutil.rmtree(tmp, ignore_errors=True)
            return None
        if dest.exists():
            shutil.rmtree(dest)
        tmp.rename(dest)
        return L.read_json(dest / "result.json", None)
