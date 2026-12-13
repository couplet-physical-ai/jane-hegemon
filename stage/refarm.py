"""D83 reporting arm: the frozen reference library on a lineage's first-time dev cells (F_ref). Measurement only.

    python -m stage.refarm run   --lineage N [--exam EXAM] [--max-lanes 8] [--ref DIR] [--fake]
    python -m stage.refarm spawn --lineage N [--exam EXAM] [--run RUN]     (detached `run`, idempotent)
    python -m stage.refarm verify --lineage N [--exam EXAM] --against DIR [DIR ...]   (specs vs a lineage's dev-off arm)

**What runs.** The reference (`/data/jane-hegemon/reference/ref-r1rs-2c7c6cb5`: r1-rs 2c7c6cb5 + lineage 4's seed harness,
verified against its manifest by tasks.reference) on the lineage's first-time-dev L2-off cells,
`stage.firsttime.dev_off_cells(EXAM)`: the same cells, seeds and R as F. Each spec is compiled exactly as
stage/round.py `run_cells` compiles a dev-off arm (stage/ftexam.py, then `exam_hooks`, the exam's job keys and lab
commit) with the reference's library and harness and candidate `reference`; arm `ref-ft-dev-off`. L2 off: no Jane
realtime, no LLM; no day, no night: the reference never learns. The box bundle is the runner's JH_SRC_REF, as for
every arm of the lineage (the lineage's unit sets it; `run` for an ended or running lineage takes it from `--src-ref`).

**Lowest lane priority.** A lane job with the D64 key `speculative` that is never promoted: one cell per lane, never
dispatched while any other job of its backend waits for a lane (a night's rehearsal or any non-speculative arm), never
an autoscale request, no tail duplicates, a started cell runs to its end. On top, at most `--max-lanes` lanes at once
(default 16 in a lineage, 8 for a one-off), so it can never hold more than that many lanes when a later job arrives.
`WORK/STOP` (the D64 cancel file) ends it; nothing is written then.

**Where it never goes.** Not into runs/lineage-N/events.jsonl, evals/, rounds/ or the core's records: the lane events go
to `/data/jane-hegemon/reference/runs/lineage-N/events.jsonl`, shifts under that dir, and the result to
`/data/jane-hegemon/reference/results/lineage-N.json` {lineage, arm, f_ref, cells, valid, per_scenario, R, tasks,
library_sha, harness_sha, manifest_sha256, lab_commit, src_ref, exam, at, ...}. The core, the gate, the dossier and the
drafter never read it; the lineage driver (scripts/lineages.py) reads it to show F_ref next to F (STATUS,
lineages/FIRST-TIME.md) and emits one `first-time-reference` event.

**When (lineage 6+).** scripts/lineage.sh sets `JH_REFERENCE_ARM` (the reference dir) for N >= 6. stage/round.py, right
after gen 0's round command finished (the seed's day, nights and dev arms all done), calls `maybe_spawn`: a detached
`run` (its own session, its own log), so the round returns at once and gen 0's verdict never waits for it; the arm
then fills idle lanes at the lowest priority (the drafting gap before gen 1, then whatever gen 1 leaves idle).

F_ref = the scenario mean of each scenario's mean L2-off success over its valid cells: scripts/lineages.py `ft_f` on
the arm's rows as RunScores (part first_time), the same statistic as F.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
ROOT = Path(os.environ.get("JH_ROOT", "/data/jane-hegemon"))
ARM = "ref-ft-dev-off"
CAND = "reference"
PHASE = "dev-off"
SPLIT = "dev"
ENV = "JH_REFERENCE_ARM"            # scripts/lineage.sh, lineage >= 6: the reference dir
ENV_LANES = "JH_REFERENCE_ARM_LANES"
# Operator key (Nov 24, lineage 9: the arm sat at 79/128 because generation 1 kept every jh-l1 lane busy): the arm runs
# ONLY on the lanes era2_box.py bookings hold on shared Era-2 boxes, "i-a:3,i-b:2" or "@FILE" (JSON {box: lanes}),
# as an ordinary (not speculative) job on the boxes' additional lab tree. Accepted only here, for a work dir under
# ROOT/reference/runs (stage.lanes refuses it anywhere else). The job id is unchanged, so the run resumes the state.
ENV_BOXES = "JH_REFERENCE_ARM_BOXES"
FROM_LINEAGE = 6
LANES_IN_LINEAGE = 16
LANES_ONE_OFF = 8


def log(msg: str) -> None:
    print(f"{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())} refarm: {msg}", file=sys.stderr, flush=True)


def iso(t: float | None = None) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() if t is None else t))


def results_dir() -> Path:
    return Path(os.environ.get("JH_REFERENCE_RESULTS", str(ROOT / "reference" / "results")))


def results_path(n: int) -> Path:
    return results_dir() / f"lineage-{int(n)}.json"


def work_dir(n: int) -> Path:
    return Path(os.environ.get("JH_REFERENCE_WORK", str(ROOT / "reference" / "runs"))) / f"lineage-{int(n)}"


def jdump(p: Path, obj) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + f".tmp.{os.getpid()}")
    tmp.write_text(json.dumps(obj, indent=1, default=str) + "\n")
    tmp.replace(p)


# ------------------------------------------------------------------------------------------------ cells and specs
def cells(exam: dict) -> list[dict]:
    """F's cells: every first-time-dev scenario x reps 0..R-1 at the frozen exam's own seeds (L2 off)."""
    from stage import firsttime as FT  # noqa: PLC0415
    if not FT.frozen(exam):
        raise ValueError("the exam has no drawn first_time block (no F to put a yardstick next to)")
    return [{k: c[k] for k in ("scenario", "rep", "seed")} for c in FT.dev_off_cells(exam)]


def compile_specs(exam: dict, cl: list[dict], lib: Path, harness: Path) -> list[dict]:
    """stage/round.py run_cells' compile of a dev-off arm, for first-time cells: ftexam + exam_hooks (no learned skill:
    the reference has none)."""
    from stage import ftexam  # noqa: PLC0415
    from stage import round as RD  # noqa: PLC0415
    bad = [c["scenario"] for c in cl if not ftexam.is_ft_cell(c)]
    if bad:
        raise ValueError(f"not first-time cells: {bad[:3]}")
    specs = ftexam.compile_ft_cells(cells=cl, split=SPLIT, phase=PHASE, l2_on=False, library_pkg=lib, harness_dir=harness,
                                    candidate=CAND)
    return RD.exam_hooks(exam, specs)


def job_for(n: int, exam: dict, specs: list[dict], lib: Path, harness: Path, work: Path) -> dict:
    from stage import rehearsalroute  # noqa: PLC0415
    from stage import round as RD  # noqa: PLC0415
    sig = hashlib.sha256("|".join(f"{s['jh']['scenario']}#{s['seed']}" for s in specs).encode()
                         + RD.files_sha(lib).encode() + str(work).encode()).hexdigest()[:8]
    job = {"id": f"ref-lineage-{n}-{ARM}-{sig}", "run_dir": str(work), "phase": PHASE, "l2_on": False, "cells": specs,
           "out_dir": str(work / "shifts" / ARM), "events_path": str(work / "events.jsonl"), "candidate": CAND,
           "split": SPLIT, "max_attempts": 2, "library_pkg": str(lib), "harness_dir": str(harness),
           "backend": exam.get("backend", "isaac"), "arm": ARM,
           # D64's lowest priority, never promoted; the cancel file stops it (nothing is written)
           "speculative": {"promote_file": None, "cancel_file": str(work / "STOP")}}
    if os.environ.get("JH_REHEARSE_BOXES"):   # scripts/rehearse.py: on its own booked lanes (never a lineage's box), so
        job.pop("speculative")              # it need not wait for every lineage's queue to empty (D64's fleet-wide yield)
    elif os.environ.get(ENV_BOXES):         # operator key: the arm on its own booked Era-2 lanes (stage.lanes)
        job["cancel_file"] = job.pop("speculative")["cancel_file"]
    if exam.get("lab_commit"):
        job["lab_commit"] = str(exam["lab_commit"])
        if os.environ.get("JH_REHEARSE_LAB_COMMIT"):   # scripts/rehearse.py only: refused on a lineage run (raises)
            from stage import rehearsecap as RC  # noqa: PLC0415
            job["lab_commit"] = RC.lab_commit(job["lab_commit"], work)
    routing = rehearsalroute.routing_for(exam, PHASE)
    if routing:
        job["routing"] = routing
    job.update(RD.exam_job_keys(exam))
    return job


def capped_job_class(base, max_lanes: int):
    """A lane job that holds at most `max_lanes` lanes at once (refused launches leave the cells queued)."""

    class Capped(base):
        def _launch(self, b: dict, keys: list[str], capacity: int) -> str:
            if len(self.lanes) >= max_lanes:
                return "cap"
            return super()._launch(b, keys, capacity)

    return Capped


def run_lanes(job: dict, max_lanes: int) -> list[dict]:
    from stage import lanes as L  # noqa: PLC0415
    if job.get("routing"):   # a routed job (MuJoCo part) goes through run_job uncapped; lineages 4+ have no routing
        return L.run_job(job)
    return capped_job_class(L.JobRun, max_lanes)(job).run()


# ------------------------------------------------------------------------------------------------ F_ref
def runscores(rows: list[dict], exam: dict | None = None) -> list[dict]:
    """The arm's rows as RunScores (stage/round.py to_runscores, part first_time): what scripts/lineages.py ft_f reads.
    L13 (exam `chain_run_score` "half"): a chain row's score is its run score, as stage/round.py cell_score; without
    the key exactly as before."""
    half = (exam or {}).get("chain_run_score") == "half"

    def sc(r: dict) -> float:
        st = (r.get("subgoals") or {}).get("stages") if half and isinstance(r.get("subgoals"), dict) else None
        if isinstance(st, dict) and st.get("run_score") is not None:
            return float(st["run_score"])
        return float(bool(r.get("success")))
    return [{"scenarioId": r["scenario"], "rep": int(r["rep"]), "part": "first_time", "valid": bool(r.get("valid")),
             "score": sc(r) if r.get("valid") else 0.0} for r in rows]


def f_of(runs: list[dict]) -> float | None:
    """scripts/lineages.py ft_f (the scenario mean of valid first-time runs), the same arithmetic (tested equal)."""
    by: dict[str, list[float]] = {}
    for r in runs or []:
        if r.get("part") == "first_time" and r.get("valid"):
            by.setdefault(r["scenarioId"], []).append(float(r["score"]))
    return sum(sum(v) / len(v) for v in by.values()) / len(by) if by else None


def per_scenario(runs: list[dict]) -> dict:
    out: dict[str, dict] = {}
    for r in runs:
        d = out.setdefault(r["scenarioId"], {"n": 0, "valid": 0, "success": 0})
        d["n"] += 1
        if r["valid"]:
            d["valid"] += 1
            d["success"] += int(r["score"] > 0)
    for d in out.values():
        d["mean"] = round(d["success"] / d["valid"], 4) if d["valid"] else None
    return dict(sorted(out.items()))


def per_task(ps: dict) -> dict:
    """The scenario mean per task (aggregate of per_scenario's means)."""
    by: dict[str, list[float]] = {}
    for s, d in ps.items():
        if d["mean"] is not None:
            by.setdefault(s.split("/")[0], []).append(d["mean"])
    return {t: round(sum(v) / len(v), 4) for t, v in sorted(by.items())}


def per_family(runs: list[dict], exam: dict) -> dict:
    """D99 (an era-2 exam): F_ref per family, {"<f>": {name, f_ref, scenarios, cells, valid}} (the same statistic as
    f_of on the family's cells). {} for an Era-1 exam."""
    from stage import families as FAM  # noqa: PLC0415
    if not FAM.era2(exam):
        return {}
    by: dict[int, list[dict]] = {f: [] for f in FAM.families(exam)}
    for r in runs:
        f = FAM.family_of(r["scenarioId"], exam)
        if f is not None:
            by.setdefault(f, []).append(r)
    out = {}
    for f in sorted(by):
        v = f_of(by[f])
        out[str(f)] = {"name": FAM.FAMILIES[f], "f_ref": None if v is None else round(v, 4),
                       "scenarios": len({r["scenarioId"] for r in by[f]}), "cells": len(by[f]),
                       "valid": sum(1 for r in by[f] if r["valid"])}
    return out


def summarize(n: int, exam: dict, rows: list[dict], vr: dict, extra: dict | None = None) -> dict:
    from stage import firsttime as FT  # noqa: PLC0415
    runs = runscores(rows, exam)
    f = f_of(runs)
    ps = per_scenario(runs)
    pf = per_family(runs, exam)   # D99: reported per family (only with `era: 2`)
    return {"lineage": int(n), "arm": ARM, "decision": "D83", "f_ref": None if f is None else round(f, 4),
            "cells": len(runs), "valid": sum(1 for r in runs if r["valid"]),
            "success": sum(1 for r in runs if r["valid"] and r["score"] > 0), "scenarios": len(ps),
            "R": (exam.get("first_time") or {}).get("reps"), "tasks": sorted((exam.get("first_time") or {}).get("dev") or []),
            "per_scenario": ps, "per_task": per_task(ps), "l2": "off",
            "reference": vr.get("id"), "library_sha": vr.get("library_sha"), "harness_sha": vr.get("harness_sha"),
            "manifest_sha256": vr.get("manifest_sha256"), "lab_commit": exam.get("lab_commit"),
            "src_ref": os.environ.get("JH_SRC_REF"), "exam_cells_sha": cells_sha(cells(exam)),
            "first_time_dev_scenarios": len(FT.dev_scenarios(exam)), "at": iso(), **({"per_family": pf} if pf else {}),
            **(extra or {})}


def cells_sha(cl: list[dict]) -> str:
    return hashlib.sha256(json.dumps(sorted((c["scenario"], c["rep"], c["seed"]) for c in cl)).encode()).hexdigest()[:16]


def fake_rows(specs: list[dict]) -> list[dict]:
    """--fake: a deterministic stand-in outcome per cell (no lanes, $0)."""
    rate = float(os.environ.get("JH_REFERENCE_FAKE_RATE", "0.5"))
    out = []
    for s in specs:
        h = int(hashlib.sha256(s["cell_key"].encode()).hexdigest()[:8], 16) / 0xFFFFFFFF
        out.append({"scenario": s["jh"]["scenario"], "rep": s["jh"]["rep"], "seed": s["seed"], "cell_key": s["cell_key"],
                    "valid": True, "success": h < rate})
    return out


# ------------------------------------------------------------------------------------------------ run / spawn
def load_exam(path: str | None) -> tuple[dict, Path]:
    p = Path(path or os.environ.get("JH_EXAM") or "")
    if not p.is_file():
        raise SystemExit("refarm: --exam (or JH_EXAM) must name the lineage's frozen exam file")
    return json.loads(p.read_text()), p


def run(n: int, exam_path: str | None = None, ref: str | None = None, max_lanes: int = LANES_ONE_OFF,
        fake: bool = False, runner=None) -> dict | None:
    """Score the reference on lineage n's first-time dev cells; write results/lineage-n.json. None when stopped."""
    from tasks import reference as TR  # noqa: PLC0415
    exam, ep = load_exam(exam_path)
    rp = Path(ref) if ref else TR.reference_dir()
    vr = TR.verify(rp, pinned=not fake)
    lib, har = TR.staged(rp)
    cl = cells(exam)
    work = work_dir(n)
    if os.environ.get("JH_REHEARSE_CAP"):   # scripts/rehearse.py only (D106): a coverage subset; refused on a lineage run
        from stage import rehearsecap as RC  # noqa: PLC0415
        if results_dir() == ROOT / "reference" / "results":
            raise RC.RehearsalRefused("JH_REHEARSE_CAP with the lineages' own F_ref results dir: set JH_REFERENCE_RESULTS")
        cl = RC.maybe_trim(cl, work, exam)
    specs = compile_specs(exam, cl, lib, har)
    work.mkdir(parents=True, exist_ok=True)
    if os.environ.get(ENV_BOXES) and not fake and runner is None:
        from stage import lanes as L  # noqa: PLC0415
        L.allow_reference_boxes(work)   # raises for a work dir outside ROOT/reference/runs
        log(f"lineage {n}: on booked lanes only ({ENV_BOXES}={os.environ[ENV_BOXES]})")
    job = job_for(n, exam, specs, lib, har, work)
    jdump(work / "job.json", {k: v for k, v in job.items() if k != "cells"} | {"n_cells": len(specs)})
    t0 = time.time()
    _ev(work, {"event": "reference-arm-started", "lineage": n, "arm": ARM, "cells": len(specs), "max_lanes": max_lanes,
               "job": job["id"], "fake": fake})
    log(f"lineage {n}: {len(specs)} cells, job {job['id']}, at most {max_lanes} lanes, lowest priority")
    if runner is not None:
        rows = runner(job, max_lanes)
    elif fake:
        rows = fake_rows(specs)
    else:
        rows = run_lanes(job, max_lanes)
    if (work / "STOP").exists():
        _ev(work, {"event": "reference-arm-stopped", "lineage": n, "arm": ARM})
        log(f"lineage {n}: stopped (STOP); nothing written")
        return None
    jdump(work / "rows.json", rows)
    res = summarize(n, exam, rows, vr, {"exam": str(ep), "wall_s": round(time.time() - t0, 1), "max_lanes": max_lanes,
                                        "usd": round(sum(float(r.get("usd") or 0) for r in rows), 4),
                                        "work_dir": str(work), "job": job["id"], **({"fake": True} if fake else {})})
    jdump(results_path(n), res)
    _ev(work, {"event": "reference-arm-finished", "lineage": n, "arm": ARM, "f_ref": res["f_ref"], "cells": res["cells"],
               "valid": res["valid"]})
    log(f"lineage {n}: F_ref {res['f_ref']} ({res['valid']}/{res['cells']} valid) -> {results_path(n)}")
    return res


def _ev(work: Path, ev: dict) -> None:
    with open(work / "events.jsonl", "a") as f:
        f.write(json.dumps({"ts": iso(), **ev}) + "\n")


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except (OSError, ValueError):
        return False
    try:   # a reused pid is not ours
        return "stage.refarm" in Path(f"/proc/{pid}/cmdline").read_bytes().decode(errors="replace")
    except OSError:
        return False


# Lineage 10+ (brief era2-freeze-l10 A2): the arm runs in its own transient user unit, so a pack restart (which stops
# the lineage unit's cgroup) does not kill it, and a round after a restart re-adopts it: a live unit is left alone, a
# dead arm without a result is started again (at most RESPAWN_MAX times; it re-runs its cells). Lineages 6-9 unchanged.
UNIT_FROM_LINEAGE = 10
RESPAWN_MAX = 3


def unit_name(n: int) -> str:
    return f"jh-refarm-lineage-{n}"


def boxes_file(n: int) -> Path:
    """Addendum 2 (lineage 10+: the arm may not starve): the operator file ROOT/driver/refarm-boxes-lineage-<n>.json
    ({box id: lanes} of era2_box.py bookings on Era-2 scoring-class boxes holding lineage n's lab tree beside their
    READY tree). When it exists at spawn, the arm's unit gets JH_REFERENCE_ARM_BOXES=@<file> (stage.lanes: the arm
    runs only on those booked lanes, not speculative). Absent: the arm runs on the lineage's lanes as before."""
    return ROOT / "driver" / f"refarm-boxes-lineage-{int(n)}.json"


def _unit_active(unit: str) -> bool:
    try:
        r = subprocess.run(["systemctl", "--user", "is-active", unit], capture_output=True, text=True, timeout=30,
                           stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return False
    return r.stdout.strip() in ("active", "activating", "reloading")


def _unit_argv(n: int, argv: list[str], env: dict, logf: Path) -> list[str]:
    sets = [f"--setenv={k}={v}" for k, v in sorted(env.items()) if "\n" not in v and k and "=" not in k]
    return ["systemd-run", "--user", f"--unit={unit_name(n)}", "--collect", "--quiet", f"--working-directory={REPO}",
            "-p", "CPUQuota=100%", "-p", "MemoryMax=4G", f"--property=StandardOutput=append:{logf}",
            f"--property=StandardError=append:{logf}", *sets, "--", *argv]


def spawn(n: int, exam_path: str, ref: str | None = None, max_lanes: int | None = None,
          popen=subprocess.Popen) -> int | None:
    """A detached `run` for lineage n (its own session and log; stdin/stdout never the caller's), unless the result
    exists or a live run holds the pid file. -> its pid, or None."""
    if results_path(n).exists():
        return None
    work = work_dir(n)
    work.mkdir(parents=True, exist_ok=True)
    pf = work / "pid"
    try:
        old = int(pf.read_text().split()[0])
    except (OSError, ValueError, IndexError):
        old = 0
    if old and _alive(old):
        return None
    use_unit = n >= UNIT_FROM_LINEAGE and popen is subprocess.Popen and os.environ.get("JH_REFARM_UNIT", "1") != "0" \
        and shutil.which("systemd-run") is not None
    if n >= UNIT_FROM_LINEAGE and _unit_active(unit_name(n)):   # re-adopt: the arm's unit outlived a pack restart
        return None
    lanes = int(max_lanes or os.environ.get(ENV_LANES) or LANES_IN_LINEAGE)
    argv = ["timeout", str(48 * 3600), sys.executable, "-m", "stage.refarm", "run", "--lineage", str(n), "--exam",
            str(exam_path), "--max-lanes", str(lanes)] + (["--ref", str(ref)] if ref else [])
    env = {k: v for k, v in os.environ.items() if k not in ("JH_GEN",)}
    env["PYTHONPATH"] = ":".join(filter(None, [str(REPO), env.get("PYTHONPATH")]))
    if n >= UNIT_FROM_LINEAGE and not env.get(ENV_BOXES) and boxes_file(n).is_file():
        env[ENV_BOXES] = f"@{boxes_file(n)}"   # Addendum 2: the arm on its own booked lanes
    if use_unit:
        r = subprocess.run(_unit_argv(n, argv, env, work / "refarm.log"), capture_output=True, text=True, timeout=60,
                           stdin=subprocess.DEVNULL)
        if r.returncode:
            raise OSError(f"systemd-run {unit_name(n)} rc {r.returncode}: {(r.stderr or r.stdout)[-200:]}")
        q = subprocess.run(["systemctl", "--user", "show", "-p", "MainPID", "--value", unit_name(n)], capture_output=True,
                           text=True, timeout=30, stdin=subprocess.DEVNULL)
        pid = int((q.stdout or "0").strip() or 0)
        pf.write_text(f"{pid} {iso()} {unit_name(n)}\n")
        _ev(work, {"event": "reference-arm-spawned", "lineage": n, "pid": pid, "unit": unit_name(n), "max_lanes": lanes})
        return pid
    with open(work / "refarm.log", "a") as lf:
        p = popen(argv, cwd=str(REPO), env=env, stdin=subprocess.DEVNULL, stdout=lf, stderr=lf, start_new_session=True,
                  close_fds=True)
    pf.write_text(f"{p.pid} {iso()}\n")
    _ev(work, {"event": "reference-arm-spawned", "lineage": n, "pid": p.pid, "max_lanes": lanes})
    return p.pid


def lineage_of(run: Path) -> int | None:
    name = Path(run).name
    return int(name.split("-", 1)[1]) if name.startswith("lineage-") and name.split("-", 1)[1].isdigit() else None


def maybe_spawn(run: Path, gen: str | None, fake: bool = False, popen=subprocess.Popen) -> int | None:
    """stage/round.py, after a round command: lineage >= 6 with JH_REFERENCE_ARM set, gen 0, not --fake -> spawn.
    Never raises (measurement only: a failure is logged, the round is untouched)."""
    try:
        ref = os.environ.get(ENV)
        n = lineage_of(run)
        if not ref or fake or n is None or n < FROM_LINEAGE:
            return None
        if str(gen) != "0":   # lineage 10+: a round after gen 0 re-adopts a dead arm (its unit gone, no result)
            if n < UNIT_FROM_LINEAGE or results_path(n).exists() or not (work_dir(n) / "pid").exists():
                return None
            ev = work_dir(n) / "events.jsonl"
            spawned = ev.read_text().count('"reference-arm-spawned"') if ev.exists() else 0
            if spawned >= RESPAWN_MAX:
                return None
        return spawn(n, os.environ.get("JH_EXAM", ""), ref, popen=popen)
    except Exception as e:  # noqa: BLE001 - the reporting arm never fails a round
        log(f"spawn skipped: {type(e).__name__}: {e}")
        return None


def verify_specs(exam: dict, ref: Path, against: list[Path]) -> dict:
    """Compile the reference arm and compare each spec with the lineage's own dev-off arm's spec of the same cell
    (RUN/rounds/<cand>/shifts/dev-off*/<cell_key>/spec.json): only the library, the harness and bookkeeping may differ."""
    from stage import libeval  # noqa: PLC0415
    from tasks import reference as TR  # noqa: PLC0415
    lib, har = TR.staged(ref)
    specs = compile_specs(exam, cells(exam), lib, har)
    same, diff, missing = 0, {}, []
    for s in specs:
        p = next((Path(d) / s["cell_key"] / "spec.json" for d in against if (Path(d) / s["cell_key"] / "spec.json").is_file()),
                 None)
        if p is None:
            missing.append(s["cell_key"])
            continue
        theirs = json.loads(p.read_text())
        bad = [k for k in libeval.spec_diff(s, theirs) if k not in ("crystal", "floor")]
        a = {k: v for k, v in s["crystal"].items() if k != "library"}
        b = {k: v for k, v in (theirs.get("crystal") or {}).items() if k != "library"}
        if a != b:
            bad.append("crystal")
        fa = {k: v for k, v in s["floor"].items() if k not in ("shift_id", "realtime")}
        fb = {k: v for k, v in (theirs.get("floor") or {}).items() if k not in ("shift_id", "realtime")}
        if fa != fb:
            bad.append("floor")
        ra = {k: v for k, v in (s["floor"].get("realtime") or {}).items() if k not in ("jane_dir", "harness_dir", "harness_sha8")}
        rb = {k: v for k, v in ((theirs.get("floor") or {}).get("realtime") or {}).items()
              if k not in ("jane_dir", "harness_dir", "harness_sha8")}
        if ra != rb:
            bad.append("floor.realtime")
        if bad:
            diff[s["cell_key"]] = bad
        else:
            same += 1
    return {"compiled": len(specs), "identical_but_library_harness": same, "differ": diff, "not_run_there": missing}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m stage.refarm", description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("run", "spawn", "verify"):
        p = sub.add_parser(name)
        p.add_argument("--lineage", type=int, required=True)
        p.add_argument("--exam")
        p.add_argument("--ref")
        if name != "verify":
            p.add_argument("--max-lanes", type=int)
        if name == "run":
            p.add_argument("--fake", action="store_true")
            p.add_argument("--src-ref", help="the box bundle's commit (JH_SRC_REF): the lineage's own")
        if name == "verify":
            p.add_argument("--against", nargs="+", required=True)
    a = ap.parse_args(argv)
    if a.cmd == "verify":
        from tasks import reference as TR  # noqa: PLC0415
        exam, _ = load_exam(a.exam)
        print(json.dumps(verify_specs(exam, Path(a.ref) if a.ref else TR.reference_dir(), [Path(x) for x in a.against]),
                         indent=1))
        return 0
    if a.cmd == "spawn":
        exam, ep = load_exam(a.exam)
        print(spawn(a.lineage, str(ep), a.ref, a.max_lanes))
        return 0
    if a.src_ref:
        os.environ["JH_SRC_REF"] = a.src_ref
    lanes = int(a.max_lanes or LANES_ONE_OFF)
    if not 1 <= lanes <= 64:
        raise SystemExit("--max-lanes: 1..64")
    res = run(a.lineage, a.exam, a.ref, lanes, fake=a.fake)
    print(json.dumps({k: res[k] for k in ("lineage", "f_ref", "cells", "valid", "per_task")} if res else None))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
