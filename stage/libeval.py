"""Paired library evaluation (jl C2): several L1 libraries scored on the same dev cells, interleaved in ONE lane job.

    python -m stage.libeval cells     --known-reps 2 -o CELLS.json [--validation]
    python -m stage.libeval verify    --cells CELLS.json --lib DIR --harness DIR --against SHIFTS_DIR [SHIFTS_DIR ...]
    python -m stage.libeval run       --run RUN --sealed SEALED --cells CELLS.json --arm NAME=DIR ... --harness DIR
                                      --campaign C [--validation] [--preflight-only] [--wait-s S]
    python -m stage.libeval score     --sealed SEALED --arms A,B,... [--contrast NAME=A-B ...] [--boot N] -o REPORT.json

The exam is JH_EXAM (a lineage exam file; required). Every arm is compiled exactly as stage/round.py `run_cells`
compiles a dev L2-off arm (the frozen P4a compiler + the first-time compiler, then `exam_hooks`; the job keys
`routing` and `blowup`), with the same harness dir, the same candidate id and the same phase for every arm, so the
only difference between two arms' specs is the library module. The arms' cells then run as one lane job: cell-major,
arm order rotated per cell, each spec's `cell_key` prefixed `<arm>.`, so every cell's arms run side by side on the
same boxes in the same session (the Isaac exposure of a box session is shared by all arms). The job's ops install
EVERY arm's library on a box before it gets a lane and check that each one imports and exposes `make` there (a module
without `make` would silently run as the empty library, learning/novel/crystal.py load_library).

- cells: K = every known dev scenario (P4a + graduated) x reps 0..R-1 at the exam's own dev seeds (round.cell_seed),
  F = every first-time-dev cell (stage.firsttime.dev_off_cells). `--validation`: the same scenarios at the D41
  smoke/test offsets +16..+19 instead (never scored), for a smoke of the path.
- verify: compile the cells with one library and compare each spec field by field with the episode specs a lineage
  round already ran (RUN/rounds/<cand>/shifts/dev-off*/<cell_key>/spec.json): what the episode does must be identical
  (only the run-time transport fields, the shift id and the candidate's bookkeeping may differ).
- run: preflight (every box ready, every library installed and importable, both backends), then the job. Rows land in
  SEALED/rows.json (per cell: arm, scenario, rep, seed, valid, success, llm_calls, l1_ms_p95, ...), shift dirs in
  SEALED/shifts, lane events in SEALED/events.jsonl. RUN gets only the job's identity and counts.
- score: per arm K and F (scenario-mean of valid cells, as stage/round.py ft_event and the core's scenario weighting),
  valid counts, LLM calls, L1 p95; paired contrasts over scenarios whose cells are valid in every arm (per scenario:
  the mean over the cells valid in all arms), with percentile bootstrap 95 % CIs over scenarios (one resample shared
  by all contrasts). Aggregates only in the report.

Hand-checker device (review finding M19): on every box the preflight records where each arm's hand checker runs (a
Python library: torch's CUDA device when torch sees one, else the CPU; a compiled library: what it logs at make) and,
with `--device-gate strict` (the default), gives a box no lane unless every arm's checker runs on the same device class.
Each row then carries `checker_device` (a compiled library's from the episode's own log), and the report gives the
devices and the L1 latency per arm and backend, and the cells whose arms ran on different device classes.

The MuJoCo part of a routed job never brings boxes up here (stage.mjlanes.MjFleetView.want reads the shared autoscale
file, whose campaign is a lineage's): the job uses only the boxes already running in `--campaign`.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import re
import statistics
import sys
import time
from pathlib import Path

from stage import exam as X
from stage import firsttime as FT

ARM_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,31}$")
CANDIDATE = "libeval"
PHASE = "dev-off"
SPLIT = "dev"
SRC_PATHS_EPISODE = ("task", "policy", "seed", "holdout_index", "params", "chaos", "video", "round", "dev", "suite",
                     "family", "hooks", "jev", "batch_module", "kit", "lab_dressing", "lab_lighting")
TRANSPORT = ("out", "target", "stage", "server_env", "server_script", "backend", "expect_scene_sha256")


def log(msg: str) -> None:
    print(f"{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())} libeval: {msg}", file=sys.stderr, flush=True)


def load_exam() -> dict:
    p = os.environ.get("JH_EXAM")
    if not p or not Path(p).is_file():
        raise SystemExit("libeval: set JH_EXAM to the lineage exam file the cells belong to")
    return json.loads(Path(p).read_text())


def jdump(p: Path, obj) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, indent=1, default=str))
    tmp.replace(p)


# ------------------------------------------------------------------------------------------------ cells
def known_cells(exam: dict, reps: int, validation: bool = False) -> list[dict]:
    """Every known dev scenario x reps 0..reps-1: the exam's own dev seeds, or (validation) offsets +16.. (D41)."""
    from stage import round as RD  # noqa: PLC0415

    out = []
    for s in RD.known_scenarios("dev", exam):
        if FT.tid_of(s):   # a graduated task: its own (task, seed) blocks
            out += FT.graduated_cells(exam, SPLIT, [s], lambda _s: reps) if not validation else [
                {"scenario": s, "rep": r, "seed": FT.seed_of(SPLIT, FT.task_spec(exam, FT.tid_of(s)), s,
                                                             FT.VALIDATION_OFFSETS[0] + r)} for r in range(reps)]
            continue
        for r in range(reps):
            if validation:
                out.append({"scenario": s, "rep": r, "seed": validation_seed(exam, s, r)})
            else:
                out.append({"scenario": s, "rep": r, "seed": RD.cell_seed(SPLIT, s, r, exam)})
    return out


def validation_seed(exam: dict, scenario: str, rep: int) -> int:
    """A P4a dev cell's seed at the D41 smoke/test offsets: block base + 16 + rep (never a lineage's)."""
    sch = exam.get("seed_scheme") or {}
    if sch.get("kind") != "per-cell":
        raise ValueError("validation seeds need the per-cell seed scheme")
    stride = int(sch.get("stride", 20))
    off = FT.VALIDATION_OFFSETS[0] + int(rep)
    if off > FT.VALIDATION_OFFSETS[1]:
        raise ValueError(f"validation rep {rep}: past +{FT.VALIDATION_OFFSETS[1]}")
    base = int(exam["seeds"]["dev_base"]) - int(exam["seeds"]["dev_base"]) % stride
    _t, cond, prof = scenario.split("/", 2)
    idx = exam["conditions"].index(cond) * len(exam["profiles"]) + exam["profiles"].index(prof)
    return base + stride * idx + off


def first_time_cells(exam: dict, validation: bool = False, reps: int | None = None) -> list[dict]:
    """Every first-time-dev cell (offsets +0..+R-1), or (validation) the same scenarios at +16.. (D41)."""
    if not validation:
        return FT.dev_off_cells(exam)
    b = FT.block(exam) or {}
    n = int(reps or 1)
    return [{"scenario": s, "rep": r, "seed": FT.seed_of(SPLIT, b["tasks"][FT.tid_of(s)], s, FT.VALIDATION_OFFSETS[0] + r)}
            for s in FT.dev_scenarios(exam) for r in range(n)]


def make_cells(exam: dict, known_reps: int, validation: bool = False, ft_reps: int | None = None) -> list[dict]:
    cells = known_cells(exam, known_reps, validation) + first_time_cells(exam, validation, ft_reps)
    keys = [X.cell_key(c["scenario"], c["seed"]) for c in cells]
    if len(set(keys)) != len(keys):
        raise ValueError("duplicate cells")
    for c in cells:
        c["part"] = "first_time" if FT.tid_of(c["scenario"]) and FT.tid_of(c["scenario"]) not in FT.graduated_tids(exam) \
            else "known"
    return cells


# ------------------------------------------------------------------------------------------------ compile
def compile_arm(exam: dict, cells: list[dict], lib: Path, harness: Path | None, validation: bool = False,
                lab: Path | None = None, plan=None, ft_base=None) -> list[dict]:
    """One arm's episode specs, exactly as stage/round.py run_cells compiles a dev L2-off arm (+ `validation` for the
    first-time compiler at the D41 offsets)."""
    from stage import ftexam  # noqa: PLC0415
    from stage import round as RD  # noqa: PLC0415

    lab = Path(lab) if lab else X.lab_dir(exam.get("lab_commit"))
    cl = [{k: c[k] for k in ("scenario", "rep", "seed")} for c in cells]
    ft = [c for c in cl if ftexam.is_ft_cell(c)]
    known = [c for c in cl if not ftexam.is_ft_cell(c)]
    kw = {"plan": plan} if plan is not None else {}
    specs = X.compile_cells(cells=known, split=SPLIT, phase=PHASE, l2_on=False, library_pkg=lib, harness_dir=harness,
                            candidate=CANDIDATE, lab=lab, **kw) if known else []
    if ft:
        fkw = {"base": ft_base} if ft_base is not None else {}
        specs += ftexam.compile_ft_cells(cells=ft, split=SPLIT, phase=PHASE, l2_on=False, library_pkg=lib,
                                         harness_dir=harness, candidate=CANDIDATE, validation=validation, **fkw)
    return RD.exam_hooks(exam, specs)


def arm_key(arm: str, key: str) -> str:
    return f"{arm}.{key}"


def split_key(k: str) -> tuple[str, str]:
    arm, _, key = k.partition(".")
    return arm, key


def interleave(arm_specs: dict[str, list[dict]]) -> list[dict]:
    """Cell-major, arms side by side, the arm order rotated by one per cell (no arm always first in a lane's queue);
    each spec's cell_key becomes <arm>.<cell_key>."""
    arms = list(arm_specs)
    n = len(arms)
    by = {a: {s["cell_key"]: s for s in arm_specs[a]} for a in arms}
    order = [s["cell_key"] for s in arm_specs[arms[0]]]
    for a in arms[1:]:
        if [s["cell_key"] for s in arm_specs[a]] != order:
            raise ValueError(f"arm {a}: its cells differ from arm {arms[0]}'s")
    out = []
    for i, k in enumerate(order):
        for j in range(n):
            a = arms[(i + j) % n]
            out.append({**by[a][k], "cell_key": arm_key(a, k)})
    return out


def spec_diff(mine: dict, theirs: dict) -> list[str]:
    """Fields where two compiled specs of one cell would make the episode differ. Ignored: the run-time transport
    (out, target, stage, backend, scene pin, set by the lanes), floor.shift_id and jh (bookkeeping: candidate,
    library path, harness path)."""
    out = []
    for k in sorted(set(mine) | set(theirs)):
        if k in TRANSPORT or k in ("jh", "cell_key"):
            continue
        a, b = mine.get(k), theirs.get(k)
        if k == "floor":
            a = {x: v for x, v in (a or {}).items() if x != "shift_id"}
            b = {x: v for x, v in (b or {}).items() if x != "shift_id"}
        if json.dumps(a, sort_keys=True) != json.dumps(b, sort_keys=True):
            out.append(k)
    return out


def verify(exam: dict, cells: list[dict], lib: Path, harness: Path | None, against: list[Path]) -> dict:
    specs = compile_arm(exam, cells, lib, harness)
    seen, same, diff, missing = 0, 0, {}, []
    for s in specs:
        found = None
        for d in against:
            p = Path(d) / s["cell_key"] / "spec.json"
            if p.is_file():
                found = json.loads(p.read_text())
                break
        if found is None:
            missing.append(s["cell_key"])
            continue
        seen += 1
        bad = spec_diff(s, found)
        if bad:
            diff[s["cell_key"]] = bad
        else:
            same += 1
    return {"compiled": len(specs), "compared": seen, "identical": same, "differ": diff, "not_run_there": missing}


# ------------------------------------------------------------------------------------------------ lanes
LIBCHECK = r'''
import importlib, json, logging, sys, time, types
res = {}
recs = []
class _H(logging.Handler):
    def emit(self, rec):
        recs.append("%s %s %s" % (rec.name, rec.levelname, rec.getMessage()[:300]))
logging.getLogger().addHandler(_H())
logging.getLogger().setLevel(logging.INFO)
try:
    import torch
    tr = {"torch": torch.__version__, "cuda": bool(torch.cuda.is_available())}
    if tr["cuda"]:
        tr["name"] = torch.cuda.get_device_name(0)
except Exception as e:
    tr = {"error": repr(e)[:200]}
res["_torch"] = tr
for m in MODS:
    t = time.time()
    r = {}
    del recs[:]
    try:
        mod = importlib.import_module(m)
        r["import"] = "ok %.2fs" % (time.time() - t)
        r["make"] = hasattr(mod, "make")
        if r["make"]:
            try:
                lib = mod.make(types.SimpleNamespace(ccfg={}))
                r["object"] = type(lib).__name__
                r["hooks"] = sorted(h for h in ("monitor", "hold", "accept", "decide", "default_decide") if callable(getattr(lib, h, None)))
                for attr in ("build", "version"):
                    v = getattr(lib, attr, None)
                    if v is not None and not callable(v):
                        r[attr] = str(v)[:300]
                cs = getattr(lib, "checker_stats", None)
                if callable(cs):
                    try:
                        st = cs()
                        r["checker_stats"] = None if st is None else json.loads(json.dumps(st, default=str))
                    except Exception as e:
                        r["checker_stats"] = {"error": repr(e)[:200]}
            except Exception as e:
                r["construct"] = "note: " + repr(e)[:200]
        files = [getattr(mod, "__file__", None)]
        r["file"] = files[0]
    except Exception as e:
        r["import"] = "FAIL " + repr(e)[:400]
    r["log"] = list(recs[-20:])
    res[m] = r
res["_python"] = sys.version.split()[0]
print("LIBCHECK=" + json.dumps(res))
'''


def lib_ok(rec: dict | None) -> bool:
    rec = rec or {}
    return str(rec.get("import") or "").startswith("ok") and bool(rec.get("make"))


# ------------------------------------------------------------------------------------------------ hand-checker device
# Review finding M19 (overseer ruling): in every arm the hand checker runs on the same device class (gpu | cpu), and
# the device is recorded per arm. A Python library's checker runs on torch's CUDA device when torch sees one (r1:
# learning/novel/judges.py HandJudge; jl generic-py: jl_generic/checker.py), else the CPU. A compiled (Rust) library
# says where its checker runs, once, in the `jane_lib` log at make ("hand checker on gpu ..." / "on cpu ..."), and
# again in each episode's log.
CHECKER_RE = re.compile(r"hand checker on (gpu|cpu)\b")
CHECKER_FAIL_RE = re.compile(r"hand checker does not load")
CHECKER_FALLBACK_RE = re.compile(r"gpu failed at run time")
# The settings every arm's lanes (and the box preflight) run with: the compiled checker's reuse policy pinned to its
# exact default (C2, Hegemon); the device stays auto (the GPU when usable, as torch's CUDA for the Python arms).
LANE_ENV = {"JL_CHECKER_REUSE": "exact"}


def env_line(env: dict[str, str] | None = None) -> str:
    env = LANE_ENV if env is None else env
    return ("; export " + " ".join(f"{k}={v}" for k, v in sorted(env.items()))) if env else ""


def is_compiled(lib: Path) -> bool:
    d = Path(lib) / "library"
    return (d / "build.json").is_file() or any(d.glob("*.so"))


def torch_class(torch_rec: dict | None) -> str:
    t = torch_rec or {}
    return "unknown" if "error" in t or "cuda" not in t else ("gpu" if t["cuda"] else "cpu")


def log_class(lines) -> str:
    """The compiled library's checker device from its log lines: gpu | cpu | unloaded | unknown (nothing said)."""
    found, fell = None, False
    for ln in lines or ():
        m = CHECKER_RE.search(ln)
        if m:
            found = m.group(1)
        elif CHECKER_FAIL_RE.search(ln):
            found = found or "unloaded"
        if CHECKER_FALLBACK_RE.search(ln):
            fell = True
    if fell and found == "gpu":
        return "gpu>cpu"   # started on the GPU, moved to the CPU during the episode
    return found or "unknown"


def stats_class(stats) -> str | None:
    """The device class a library's own checker_stats() reports ({"device": "gpu ..." | "cuda" | "cpu, ..."}), or None."""
    d = str((stats or {}).get("device") or "").strip().lower() if isinstance(stats, dict) else ""
    if d.startswith(("gpu", "cuda")):
        return "gpu"
    return "cpu" if d.startswith("cpu") else None


def box_devices(res: dict, mods: dict[str, str], compiled: dict[str, bool]) -> dict[str, str]:
    """{arm: device class} on one box from its LIBCHECK result (mods: arm -> module): the compiled library's make-time
    log line, else the library's own checker_stats(); a Python library's checker_stats(), else torch's rule."""
    tc = torch_class(res.get("_torch"))
    out = {}
    for a, m in mods.items():
        rec = res.get(m) or {}
        sc = stats_class(rec.get("checker_stats"))
        if compiled[a]:
            lc = log_class(rec.get("log"))
            out[a] = lc if lc in ("gpu", "cpu") else (sc or lc)
        else:
            out[a] = sc or tc
    return out


def devices_agree(dev: dict[str, str]) -> bool:
    vals = set(dev.values())
    return len(vals) == 1 and vals <= {"gpu", "cpu"}


def multi_lib(base_cls):
    """An ops class (stage.lanes.BoxOps or stage.mjlanes.MjBoxOps) that installs every arm's library on a box before
    the box gets a lane, and refuses a box where any of them does not import with `make` (checked once per box, in
    the lane's own environment)."""

    class MultiLibOps(base_cls):
        def __init__(self, libs, *a, device_gate: str = "strict", **kw):
            super().__init__(*a, **kw)
            arms = libs if isinstance(libs, dict) else {f"lib{i}": p for i, p in enumerate(libs)}
            self.arms = {a: Path(p) for a, p in arms.items()}
            self.libs = list(self.arms.values())
            self.compiled = {a: is_compiled(p) for a, p in self.arms.items()}
            self.device_gate = device_gate
            self.checks: dict[str, dict] = {}

        def env_for(self, job: dict) -> str:
            from stage import box as B  # noqa: PLC0415
            from stage import mjlanes  # noqa: PLC0415
            if isinstance(self, mjlanes.MjBoxOps):
                src = job.get("mj_src_content") or mjlanes.want_src(self.scene_sha256)
                return mjlanes.env_prelude(job["lab_commit"], src) + env_line() + "\nPYBIN=\"$PY\""
            return B.env_prelude(job["lab_commit"], job.get("src_content") or B.want_src()) + env_line() + "\nPYBIN=python"

        def launch(self, b: dict, lane: dict) -> int:
            """The base launch with LANE_ENV exported after the lane's environment prelude."""
            from stage import box as B  # noqa: PLC0415
            from stage import lanes  # noqa: PLC0415
            from stage import mjlanes  # noqa: PLC0415
            if isinstance(self, mjlanes.MjBoxOps):   # mj_lane sets its own env: wrap it (mjlanes.MjBoxOps.launch)
                box = lanes.FleetView.box_obj(b)
                src = lane.get("mj_src_content") or mjlanes.want_src(self.scene_sha256)
                ml = mjlanes.mj_lane(lane, self.scene_sha256, src)
                ml["env"] = ml["env"] + env_line()
                rc, out, err = B.bash(box, lanes.launch_script(ml), 90)
                pid = B._marked(out, "LAUNCHED")
                if rc != 0 or not pid or not pid.isdigit():
                    raise RuntimeError(f"launch {lane['name']} on {b['name']}: rc={rc} {(err or out)[-300:]}")
                return int(pid)
            src = lane.get("src_content") or B.want_src()
            env = (lane.get("env") or B.env_prelude(lane["lab_commit"], src)) + env_line()
            return super().launch(b, {**lane, "src_content": src, "env": env})

        def ensure_ready(self, b: dict, job: dict, probe: dict | None = None) -> bool:
            if not super().ensure_ready(b, job, probe):
                return False
            if b["id"] in self.checks:
                return self.checks[b["id"]].get("ok", False)
            from stage import box as B  # noqa: PLC0415
            from stage import lanes  # noqa: PLC0415
            box = lanes.FleetView.box_obj(b)
            mods = []
            for lib in self.libs:
                prefix = B.install_library(box, lib)
                mod = X.library_module(lib)
                if mod.split(".")[0] != prefix:
                    raise RuntimeError(f"{lib}: installed as {prefix}, compiled as {mod}")
                mods.append(mod)
            py = LIBCHECK.replace("MODS", repr(mods))
            rc, out, err = B.bash(box, f"{self.env_for(job)}\ntimeout 900 \"$PYBIN\" - <<'PYEOF'\n{py}PYEOF\n", 960)
            res = json.loads(B._marked(out, "LIBCHECK") or "{}")
            ok = bool(res) and all(lib_ok(res.get(m)) for m in mods)
            dev = box_devices(res, dict(zip(self.arms, mods)), self.compiled) if res else {}
            agree = devices_agree(dev) if dev else False
            why = None if ok else (err or out)[-400:]
            if ok and not agree and self.device_gate == "strict":
                ok, why = False, f"hand-checker devices differ or unknown (M19): {dev}"
            self.checks[b["id"]] = {"ok": ok, "box": b.get("name"), "res": res, "rc": rc, "devices": dev,
                                    "devices_agree": agree, "err": why}
            log(f"{b.get('name')}: libraries {'ok' if ok else 'NOT OK'}: "
                + ", ".join(f"{m.split('.')[0]}={(res.get(m) or {}).get('import', '?')[:40]}/make={(res.get(m) or {}).get('make')}"
                            for m in mods) + f"; checker devices {dev}")
            return ok

    return MultiLibOps


def mj_fleet(campaign: str):
    """A MuJoCo fleet view on `campaign` that never brings boxes up (no autoscale: the shared file is a lineage's)."""
    from stage import mjlanes  # noqa: PLC0415

    class NoUpMjFleet(mjlanes.MjFleetView):
        def want(self, n_todo: int, now: float | None = None) -> str:
            now = time.time() if now is None else now
            if now - self._said > 600:
                self._said = now
                log(f"{n_todo} MuJoCo cell(s) waiting and no ready CPU box in {self.campaigns} (this runner never "
                    "brings boxes up)")
            return "no-up"

    return NoUpMjFleet(campaigns=campaign)


def job_for(exam: dict, run: Path, sealed: Path, specs: list[dict], arms: dict[str, Path], harness: Path | None) -> dict:
    from stage import round as RD  # noqa: PLC0415

    ident = hashlib.sha256("|".join([s["cell_key"] + str(s["seed"]) for s in specs]
                                    + [f"{a}={X.files_sha(p)}" for a, p in arms.items()]).encode()).hexdigest()[:8]
    job = {"id": f"{run.name}-libeval-{ident}", "run_dir": str(run), "phase": PHASE, "l2_on": False, "cells": specs,
           "out_dir": str(sealed / "shifts"), "events_path": str(sealed / "events.jsonl"), "candidate": CANDIDATE,
           "split": SPLIT, "max_attempts": 2, "library_pkg": str(next(iter(arms.values()))),
           "harness_dir": str(harness) if harness else None, "backend": exam.get("backend", "isaac"),
           "lab_commit": exam.get("lab_commit") or X.lab_commit()}
    if exam.get("routing"):
        job["routing"] = exam["routing"]
    job.update(RD.exam_job_keys(exam))
    return job


def preflight(job: dict, fleet, ops, mj_fleet_=None, mj_ops=None, wait_s: float = 3600, poll_s: float = 30,
              sleep=time.sleep, now=time.time) -> dict:
    """Wait (bounded) until at least one box of each backend the job needs is ready with every library importable.
    -> {"ok", "isaac": {box: check}, "mujoco": {...}}."""
    from stage import routing as R  # noqa: PLC0415

    parts = R.split(job["cells"], R.check(job.get("routing"))) if job.get("routing") else {"isaac": job["cells"]}
    need = [("isaac", fleet, ops)] if parts.get("isaac") else []
    if parts.get("mujoco"):
        need.append(("mujoco", mj_fleet_, mj_ops))
    t_end = now() + wait_s
    out: dict = {"ok": False}
    while True:
        done = True
        for name, fl, op in need:
            sub = {**job, "cells": parts[name]}
            for b in fl.boxes():
                if b["id"] not in op.checks:
                    try:
                        op.ensure_ready(b, sub)
                    except Exception as e:  # noqa: BLE001 - reported, retried next poll
                        log(f"{b.get('name')}: not ready yet: {e!r}")
            out[name] = {c.get("box") or k: {"ok": c["ok"], **({"err": c["err"]} if c.get("err") else {})}
                         for k, c in op.checks.items()}
            if not any(c["ok"] for c in op.checks.values()):
                done = False
            if any(not c["ok"] for c in op.checks.values()):
                out["failed"] = True
        if out.get("failed"):
            return out
        if done:
            out["ok"] = True
            return out
        if now() > t_end:
            out["timeout"] = True
            return out
        sleep(poll_s)


def run(exam: dict, run_dir: Path, sealed: Path, cells: list[dict], arms: dict[str, Path], harness: Path | None,
        campaign: str, validation: bool = False, preflight_only: bool = False, wait_s: float = 3600,
        device_gate: str = "strict") -> dict:
    from stage import lanes, mjlanes  # noqa: PLC0415

    run_dir.mkdir(parents=True, exist_ok=True)
    sealed.mkdir(parents=True, exist_ok=True)
    os.chmod(sealed, 0o700)
    arm_specs = {a: compile_arm(exam, cells, lib, harness, validation) for a, lib in arms.items()}
    specs = interleave(arm_specs)
    job = job_for(exam, run_dir, sealed, specs, arms, harness)
    fleet = lanes.FleetView(campaigns=campaign)
    ops = multi_lib(lanes.BoxOps)(arms, device_gate=device_gate)
    mjf = mj_fleet(campaign)
    mjo = multi_lib(mjlanes.MjBoxOps)(arms, device_gate=device_gate,
                                      scene_sha256=(exam.get("routing") or {}).get("scene_sha256") or "0" * 64)
    meta = {"job": job["id"], "arms": {a: {"dir": str(p), "sha": X.files_sha(p), "module": X.library_module(p),
                                           "compiled": is_compiled(p)} for a, p in arms.items()},
            "device_gate": device_gate,
            "cells_per_arm": len(cells), "cells": len(specs), "campaign": campaign, "validation": validation,
            "harness": str(harness) if harness else None, "harness_sha8": X.harness_sha8(harness),
            "exam": os.environ.get("JH_EXAM"), "src_ref": os.environ.get("JH_SRC_REF", "origin/main"),
            "started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    jdump(run_dir / "libeval.json", meta)
    pf = preflight(job, fleet, ops, mjf, mjo, wait_s=wait_s)
    jdump(sealed / "preflight.json", {"pf": pf, "isaac": ops.checks, "mujoco": mjo.checks})
    meta["preflight"] = {k: v for k, v in pf.items() if k in ("ok", "failed", "timeout")}
    jdump(run_dir / "libeval.json", meta)
    if not pf.get("ok"):
        raise SystemExit(f"libeval: preflight failed ({json.dumps(pf)[:600]}); nothing was run")
    if preflight_only:
        return meta
    log(f"job {job['id']}: {len(specs)} cells ({len(arms)} arms x {len(cells)})")
    try:
        rows = lanes.run_job(job, fleet=fleet, ops=ops, mujoco=(mjf, mjo))
    finally:
        jdump(sealed / "libchecks.json", {"isaac": ops.checks, "mujoco": mjo.checks})
    for r in rows:
        r["arm"], r["cell_key"] = split_key(r["cell_key"])
        r["part"] = "first_time" if FT.tid_of(r.get("scenario") or "") and FT.tid_of(r["scenario"]) not in \
            FT.graduated_tids(exam) else "known"
    annotate_devices(rows, sealed / "shifts", {a: is_compiled(p) for a, p in arms.items()},
                     box_devices_by_name({**ops.checks, **mjo.checks}))
    jdump(sealed / "rows.json", rows)
    meta["finished"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    meta["valid"] = {a: sum(1 for r in rows if r["arm"] == a and r.get("valid")) for a in arms}
    jdump(run_dir / "libeval.json", meta)
    return meta


def box_devices_by_name(checks: dict) -> dict[str, dict[str, str]]:
    """{box name: {arm: device class}} from the boxes' preflight checks."""
    return {c.get("box") or k: dict(c.get("devices") or {}) for k, c in checks.items()}


def annotate_devices(rows: list[dict], shifts: Path, compiled: dict[str, bool], box_dev: dict[str, dict[str, str]]) -> None:
    """row['checker_device'] per cell (M19) and where it was read (checker_device_src): a compiled library's from the
    episode's own log when the episode says (\"hand checker on ...\", a run-time GPU failure), else the box preflight's
    class for that arm (the same lane environment); a Python library's from the box preflight."""
    for r in rows:
        dev, src = None, "box-preflight"
        if compiled.get(r["arm"]):
            p = Path(shifts) / arm_key(r["arm"], r["cell_key"]) / "episode.log"
            try:
                lc = log_class(p.read_text(errors="replace").splitlines())
            except OSError:
                lc = "no-log"
            if lc in ("gpu", "cpu", "gpu>cpu"):
                dev, src = lc, "episode-log"
        r["checker_device"] = dev or (box_dev.get(r.get("box") or "") or {}).get(r["arm"], "unknown")
        r["checker_device_src"] = src


# ------------------------------------------------------------------------------------------------ score
def smean(rows: list[dict]) -> float | None:
    """Scenario-mean of valid cells (stage/round.py ft_event; the core's scenario weighting)."""
    by: dict = {}
    for r in rows:
        if r.get("valid"):
            by.setdefault(r["scenario"], []).append(float(bool(r.get("success"))))
    return (sum(sum(v) / len(v) for v in by.values()) / len(by)) if by else None


def pctl(xs: list[float], q: float) -> float | None:
    xs = sorted(x for x in xs if x is not None)
    if not xs:
        return None
    i = (len(xs) - 1) * q
    lo, hi = int(i), min(int(i) + 1, len(xs) - 1)
    return xs[lo] + (xs[hi] - xs[lo]) * (i - lo)


def arm_summary(rows: list[dict]) -> dict:
    lat = [float(r["l1_ms_p95"]) for r in rows if r.get("valid") and r.get("l1_ms_p95") is not None]
    out = {"cells": len(rows), "valid": sum(1 for r in rows if r.get("valid")), "llm_calls": sum(int(r.get("llm_calls") or 0)
           for r in rows), "realtime_calls": sum(int(r.get("realtime_calls") or 0) for r in rows),
           "l1_ms_p95": {"cells": len(lat), "median": pctl(lat, 0.5), "p95": pctl(lat, 0.95), "max": max(lat) if lat else None},
           "checker_device": {}, "by_backend": {}}
    for r in rows:
        d = r.get("checker_device") or "unrecorded"
        out["checker_device"][d] = out["checker_device"].get(d, 0) + 1
    for be in sorted({r.get("backend") or "?" for r in rows}):
        br = [r for r in rows if (r.get("backend") or "?") == be]
        bl = [float(r["l1_ms_p95"]) for r in br if r.get("valid") and r.get("l1_ms_p95") is not None]
        devs: dict = {}
        for r in br:
            devs[r.get("checker_device") or "unrecorded"] = devs.get(r.get("checker_device") or "unrecorded", 0) + 1
        out["by_backend"][be] = {"cells": len(br), "valid": sum(1 for r in br if r.get("valid")), "devices": devs,
                                 "l1_ms_p95_median": pctl(bl, 0.5), "l1_ms_p95_p95": pctl(bl, 0.95)}
    for part, key in (("known", "K"), ("first_time", "F")):
        pr = [r for r in rows if r.get("part") == part]
        out[key] = smean(pr)
        out[f"{key}_valid"] = sum(1 for r in pr if r.get("valid"))
        out[f"{key}_cells"] = len(pr)
        out[f"{key}_scenarios"] = len({r["scenario"] for r in pr if r.get("valid")})
    return out


def paired_table(rows: list[dict], arms: list[str], part: str) -> dict[str, dict[str, float]]:
    """scenario -> {arm: mean success over the scenario's cells valid in EVERY arm}; scenarios with none dropped."""
    cell: dict = {}
    for r in rows:
        if r.get("part") != part:
            continue
        cell.setdefault((r["scenario"], int(r["seed"])), {})[r["arm"]] = r
    by: dict = {}
    for (scen, _seed), d in cell.items():
        if all(a in d and d[a].get("valid") for a in arms):
            by.setdefault(scen, []).append({a: float(bool(d[a].get("success"))) for a in arms})
    return {s: {a: sum(c[a] for c in cs) / len(cs) for a in arms} for s, cs in by.items()}


def contrast_value(tab: dict, scen: list[str], weights: dict[str, float]) -> float:
    return sum(sum(w * tab[s][a] for a, w in weights.items()) for s in scen) / len(scen)


def bootstrap(tab: dict, contrasts: dict[str, dict[str, float]], n: int = 10000, seed: int = 20261118) -> dict:
    scen = sorted(tab)
    if not scen:
        return {k: {"est": None, "lo": None, "hi": None, "scenarios": 0} for k in contrasts}
    rng = random.Random(seed)
    draws = {k: [] for k in contrasts}
    for _ in range(n):
        smp = [scen[rng.randrange(len(scen))] for _ in scen]
        for k, w in contrasts.items():
            draws[k].append(contrast_value(tab, smp, w))
    out = {}
    for k, w in contrasts.items():
        d = draws[k]
        out[k] = {"est": contrast_value(tab, scen, w), "lo": pctl(d, 0.025), "hi": pctl(d, 0.975), "scenarios": len(scen),
                  "se": statistics.pstdev(d), "p_le_0": sum(1 for x in d if x <= 0) / len(d)}
    return out


def two_by_two(r1_py: str, r1_rs: str, gen_py: str, gen_rs: str) -> dict[str, dict[str, float]]:
    """The C2 contrasts: headline generic-rs - r1-py; design (generic - r1) within each language and averaged;
    language (rs - py) within each design and averaged; interaction (design effect in rs - in py)."""
    return {
        "headline: generic-rs - r1-py": {gen_rs: 1, r1_py: -1},
        "design within py: generic-py - r1-py": {gen_py: 1, r1_py: -1},
        "design within rs: generic-rs - r1-rs": {gen_rs: 1, r1_rs: -1},
        "design main (mean of both)": {gen_py: 0.5, gen_rs: 0.5, r1_py: -0.5, r1_rs: -0.5},
        "language within r1: r1-rs - r1-py": {r1_rs: 1, r1_py: -1},
        "language within generic: generic-rs - generic-py": {gen_rs: 1, gen_py: -1},
        "language main (mean of both)": {r1_rs: 0.5, gen_rs: 0.5, r1_py: -0.5, gen_py: -0.5},
        "interaction: (generic-rs - r1-rs) - (generic-py - r1-py)": {gen_rs: 1, r1_rs: -1, gen_py: -1, r1_py: 1},
    }


def score(rows: list[dict], arms: list[str], contrasts: dict[str, dict[str, float]], n_boot: int = 10000) -> dict:
    out = {"arms": {a: arm_summary([r for r in rows if r.get("arm") == a]) for a in arms}, "contrasts": {},
           "paired_cells": {}}
    valid: dict = {}
    for x in rows:
        valid.setdefault((x.get("part"), x["scenario"], int(x["seed"])), {})[x.get("arm")] = bool(x.get("valid"))
    for part, key in (("known", "K"), ("first_time", "F")):
        out["contrasts"][key] = bootstrap(paired_table(rows, arms, part), contrasts, n_boot)
        out["paired_cells"][key] = sum(1 for (p, *_), d in valid.items() if p == part and all(d.get(a) for a in arms))
    dev: dict = {}
    for x in rows:
        if x.get("arm") in arms:
            dev.setdefault((x["scenario"], int(x["seed"])), {})[x["arm"]] = x.get("checker_device") or "unrecorded"
    out["device_mismatch_cells"] = sum(1 for d in dev.values() if len(set(d.values())) > 1)   # M19
    return out


# ------------------------------------------------------------------------------------------------ cli
def parse_arms(items: list[str]) -> dict[str, Path]:
    out: dict[str, Path] = {}
    for it in items:
        name, _, d = it.partition("=")
        if not ARM_RE.match(name) or not d:
            raise SystemExit(f"--arm {it!r}: want NAME=DIR, NAME lowercase letters/digits/dashes")
        if name in out:
            raise SystemExit(f"--arm {name}: given twice")
        p = Path(d).resolve()
        X.library_module(p)   # refuses a dir without library/rK.py
        out[name] = p
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("cells")
    c.add_argument("--known-reps", type=int, default=2)
    c.add_argument("--ft-reps", type=int, default=None, help="--validation only: first-time reps (+16..)")
    c.add_argument("--validation", action="store_true")
    c.add_argument("--only", nargs="*", default=None, help="keep only these scenarios")
    c.add_argument("-o", "--out", required=True)
    v = sub.add_parser("verify")
    v.add_argument("--cells", required=True)
    v.add_argument("--lib", required=True)
    v.add_argument("--harness")
    v.add_argument("--against", nargs="+", required=True)
    v.add_argument("-o", "--out")
    r = sub.add_parser("run")
    r.add_argument("--run", required=True)
    r.add_argument("--sealed", required=True)
    r.add_argument("--cells", required=True)
    r.add_argument("--arm", action="append", required=True)
    r.add_argument("--harness")
    r.add_argument("--campaign", required=True)
    r.add_argument("--src-ref", required=True, help="the box bundle's commit (a lineage's JH_SRC_REF, to score as it does)")
    r.add_argument("--validation", action="store_true")
    r.add_argument("--preflight-only", action="store_true")
    r.add_argument("--wait-s", type=float, default=3600)
    r.add_argument("--device-gate", choices=("strict", "record"), default="strict",
                   help="strict (default): a box where the arms' hand checkers would run on different device classes "
                        "(or a compiled library does not say where) gets no lane (M19); record: run and record only")
    s = sub.add_parser("score")
    s.add_argument("--sealed", required=True)
    s.add_argument("--arms", required=True, help="r1-py,r1-rs,generic-py,generic-rs (the 2x2 order) or any list")
    s.add_argument("--boot", type=int, default=10000)
    s.add_argument("-o", "--out", required=True)
    a = ap.parse_args(argv)
    if a.cmd == "score":
        rows = json.loads((Path(a.sealed) / "rows.json").read_text())
        arms = a.arms.split(",")
        cons = two_by_two(*arms) if len(arms) == 4 else {f"{x} - {arms[0]}": {x: 1, arms[0]: -1} for x in arms[1:]}
        rep = score(rows, arms, cons, a.boot)
        jdump(Path(a.out), rep)
        print(json.dumps(rep, indent=1))
        return 0
    exam = load_exam()
    if a.cmd == "cells":
        cells = make_cells(exam, a.known_reps, a.validation, a.ft_reps)
        if a.only:
            cells = [x for x in cells if x["scenario"] in set(a.only)]
        jdump(Path(a.out), cells)
        print(f"{len(cells)} cells -> {a.out}")
        return 0
    cells = json.loads(Path(a.cells).read_text())
    if a.cmd == "verify":
        rep = verify(exam, cells, Path(a.lib), Path(a.harness) if a.harness else None, [Path(x) for x in a.against])
        if a.out:
            jdump(Path(a.out), rep)
        print(json.dumps({k: (v if not isinstance(v, (list, dict)) else len(v)) for k, v in rep.items()}))
        return 0 if not rep["differ"] else 1
    os.environ["JH_SRC_REF"] = a.src_ref   # stage.box.want_src / stage.mjlanes.want_src build the bundle at this commit
    meta = run(exam, Path(a.run), Path(a.sealed), cells, parse_arms(a.arm), Path(a.harness) if a.harness else None,
               a.campaign, a.validation, a.preflight_only, a.wait_s, a.device_gate)
    print(json.dumps({k: v for k, v in meta.items() if k != "arms"}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
