"""The Jane round driver: one candidate's day -> night -> dev (L2 off + L2 on), and the per-arm evaluations the
hegemon core asks for (pack/pack.ts spawns this).

    python -m stage.round round --run RUN --cand-id ID --cand-dir DIR [--fake]
    python -m stage.round eval  --run RUN --cand-id ID --cand-dir DIR --split dev|guard|heldout --tag TAG
                                --scenarios FILE [--fake]          (last stdout line = RunScore[] JSON)

Every round starts from the lineage's BASE library (lineage 1: Jane's r1), so all candidates and the seed have had
exactly one night from the same library: what differs is the harness (how Jane escalated during the day and how it
dreamed), which is what Hegemon climbs. A champion re-score or a final arm re-runs the cells with the library that
candidate's own night produced (no second night). D78 (exam key `start_library`, lineage 4+): a candidate whose harness
carries start-library.json starts its day, nights and dev from the chosen package instead (stage/startlib.py, checked
against the exam's pin, fail closed); without the key or the file, the round above, byte for byte.

Rows (stage.lanes) are per cell: {scenario, seed, rep, valid, success, strict, llm_calls, l1_ms_p95, realtime_calls,
usd, ...}. RunScore per (scenario, rep): score = L2-off success; metrics carry strict, success_on, llm_calls_on,
realtime_calls_on, l1_ms_p95 and usd (cell cost + the round's day/night overhead spread over the dev cells).

--fake: deterministic stand-ins for the fleet, the night and the vault ($0), for the offline smoke.
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import contextlib
import fcntl
import hashlib
import json
import os
import random
import shutil
import sys
import threading
import time
from pathlib import Path

from stage import dyncells as DC
from stage import firsttime as FT
from stage import gpukind as GK
from stage import startlib as SL
from stage import sealedcomplete as SCOMP
from stage import staticcomplete as SC
from stage import toplines as TL
from stage import workspace as WS

REPO = Path(__file__).resolve().parents[1]
EXAM = json.loads(Path(os.environ.get("JH_EXAM", str(REPO / "pack" / "exam.json"))).read_text())
LIBS = Path(os.environ.get("JH_LIBS", "/data/jane-hegemon/libs"))
LAB = Path(os.environ.get("JH_LAB_DIR") or WS.sibling_lab() or f"/data/jane-hegemon/lab/{EXAM['lab_commit']}")
HARNESS_FILES = ["skills/realtime/SKILL.md", "skills/crystallizer/SKILL.md", "settings.json", "skills/crystallizer/recipe.json"]


def log(msg: str) -> None:
    print(f"{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())} {msg}", file=sys.stderr, flush=True)


def jdump(p: Path, obj) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, indent=1, default=str))
    tmp.replace(p)


def ctx() -> dict:
    """gen + examDigest for every event (set by pack.ts; the console needs both)."""
    out = {}
    if os.environ.get("JH_GEN"):
        out["gen"] = int(os.environ["JH_GEN"])
    if os.environ.get("JH_EXAM_DIGEST"):
        out["examDigest"] = os.environ["JH_EXAM_DIGEST"]
    return out


def event(run: Path, ev: dict) -> None:
    ev = {"ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), **ctx(), **ev}
    with open(run / "events.jsonl", "a") as f:
        f.write(json.dumps(ev, default=str) + "\n")


def timing_event(run: Path, kind: str, stage: str, cand_id: str, **fields) -> None:
    """stage-started / stage-finished (JH_TIMING_EVENTS=1, set by scripts/lineage.sh for lineage 4+;
    docs/concepts/observability.md "Generation timing"): the round's own phase boundaries, so the console's Timing view
    needs no log parsing. Unset (lineages 1-3): nothing is written."""
    if os.environ.get("JH_TIMING_EVENTS") != "1":
        return
    event(run, {"event": kind, "stage": stage, "candidate": cand_id, "pid": os.getpid(),
                **{k: v for k, v in fields.items() if v is not None}})


def sha8(*parts: str) -> str:
    return hashlib.sha256("|".join(parts).encode()).hexdigest()[:8]


def speed_on(name: str) -> bool:
    """A D63 speed lever's env flag (JH_DEV_PER_NIGHT, JH_GUARD_WITH_DEV, JH_NIGHT_SLOTS): "1" = on. scripts/lineage.sh
    sets them for lineage 4+ only; unset (lineages 1-3) = the round exactly as before."""
    return os.environ.get(name) == "1"


def files_sha(d: Path) -> str:
    h = hashlib.sha256()
    for p in sorted(x for x in d.rglob("*") if x.is_file() and "__pycache__" not in x.parts):
        h.update(str(p.relative_to(d)).encode() + b"\0" + p.read_bytes() + b"\0")
    return h.hexdigest()[:8]


def scenario_parts(sid: str) -> tuple[str, str, str]:
    task, cond, profile = sid.split("/")
    return task, cond, profile


# ---------------------------------------------------------------------------------------------------- libraries
def base_library() -> Path:
    """The lineage's base library package {library/rK.py, library/test_rK.py, models/*}.

    JH_BASE_LIBRARY (D35) names it: scripts/lineage.sh sets it only when RUN/seed-library exists, i.e. a lineage the
    lineage driver seeded from the previous one (the adopted champion's first shipped night library, else the previous
    seed library). Unset (lineages 1 and 2): r1 from the frozen lab tree, cached in LIBS/base-r1."""
    env = os.environ.get("JH_BASE_LIBRARY")
    if env:
        d = Path(env)
        if not [p for p in (d / "library").glob("r*.py") if not p.stem.startswith("test")]:
            raise SystemExit(f"JH_BASE_LIBRARY={d} has no library/rK.py")
        return d
    d = LIBS / "base-r1"
    if (d / "library" / "r1.py").exists():
        return d
    src = LAB / "learning" / "novel"
    if not (src / "library" / "r1.py").exists():
        src = Path(os.environ.get("JH_LAB_SRC", str(Path.home() / "src/physical-ai-lab"))) / "learning" / "novel"
    (d / "library").mkdir(parents=True, exist_ok=True)
    (d / "models").mkdir(parents=True, exist_ok=True)
    (d / "library" / "__init__.py").write_text("")
    for f in ("r1.py", "test_r1.py"):
        shutil.copy2(src / "library" / f, d / "library" / f)
    for f in ("hand_r1.json", "monitor_r1.json"):
        if (src / "models" / f).exists():
            shutil.copy2(src / "models" / f, d / "models" / f)
    log(f"base library r1 -> {d} ({files_sha(d)})")
    return d


def library_module(pkg: Path) -> str:
    rs = sorted((pkg / "library").glob("r*.py"), key=lambda p: int("".join(c for c in p.stem[1:] if c.isdigit()) or 0))
    rs = [p for p in rs if not p.stem.startswith("test")]
    return f"jhlib_{files_sha(pkg)}.library.{rs[-1].stem}"


# ---------------------------------------------------------------------------------------------------- cells
def cell_seed(split: str, scenario: str, rep: int, exam: dict | None = None) -> int:
    """The seed of one cell. The seed alone sets the episode's layout (ball, dish, densetone start), so the legacy
    scheme (lineage 1: seed = base + rep for every scenario) measured only `reps` layouts per split, each under all 21
    conditions (D26). `seed_scheme: {"kind": "per-cell", "stride": S}` gives every (condition, profile, rep) its own
    layout: seed = base + S * (condition index * n_profiles + profile index) + rep, and the seed stays inside its cell's
    block: (base mod S) + rep < S. A base off the block start (lineage 3, D40: dev_base 960004) takes fresh offsets
    inside every cell's block; `seed_scheme.owned: {split: [lo, hi]}` names the offsets the lineage owns and any seed
    outside them is refused (lineage 3: dev +4..+9, guard +4..+7; lineage 4 takes +10..+15)."""
    e = exam or EXAM
    seeds = e["seeds"]
    sch = e.get("seed_scheme") or {}
    if sch.get("kind") != "per-cell":
        if split == "train":
            return int(seeds["train"][rep])
        return int({"dev": seeds["dev_base"], "guard": seeds["guard_base"]}[split]) + int(rep)
    stride = int(sch.get("stride", 20))
    base = int({"train": seeds["train_base"], "dev": seeds["dev_base"], "guard": seeds["guard_base"]}[split])
    off = base % stride + int(rep)          # the seed's offset inside its cell's block (lineages 1-2: base % S = 0)
    if not (0 <= int(rep) and off < stride):
        raise ValueError(f"rep {rep} outside the per-cell stride {stride} (base offset {base % stride})")
    owned = (sch.get("owned") or {}).get(split)
    if owned is not None and not int(owned[0]) <= off <= int(owned[1]):
        raise ValueError(f"{split} rep {rep}: block offset +{off} is outside the offsets this lineage owns "
                         f"(+{owned[0]}..+{owned[1]}, exam seed_scheme.owned)")
    _task, cond, prof = scenario.split("@")[0].split("/", 2)
    idx = e["conditions"].index(cond) * len(e["profiles"]) + e["profiles"].index(prof)
    return base + stride * idx + int(rep)


def cells_for(split: str, scenarios: list[str], reps: list[int], exam: dict | None = None) -> list[dict]:
    if any(FT.tid_of(s) for s in scenarios):   # lineage 3+ (D44): first-time / graduated tasks have their own blocks
        return [c for s in scenarios for c in (ft_cells(split, [s], reps, exam) if FT.tid_of(s) else
                                               [{"scenario": s, "rep": r, "seed": cell_seed(split, s, r, exam)} for r in reps])]
    return [{"scenario": s, "rep": r, "seed": cell_seed(split, s, r, exam)} for s in scenarios for r in reps]


def ft_cells(split: str, scenarios: list[str], reps: list[int], exam: dict | None = None) -> list[dict]:
    """Cells of first-time (offsets +0..+R-1, rep r = offset r) or graduated task scenarios (their graduated offsets),
    D44. Only scenarios of tasks in the exam's first_time / graduated blocks; anything else is refused."""
    e = exam or EXAM
    out = []
    grad = set(FT.graduated_tids(e))
    for s in scenarios:
        tid = FT.tid_of(s)
        if tid in grad:
            out += FT.graduated_cells(e, split, [s], lambda _s: max(reps) + 1 if reps else 0)
            out = [c for c in out if c["scenario"] != s or c["rep"] in reps]
        elif split == "dev" and tid in FT.dev_tids(e):
            out += [{"scenario": s, "rep": r, "seed": FT.seed_of("dev", FT.task_spec(e, tid), s, r)} for r in reps]
        else:
            raise ValueError(f"{s}: not a first-time-dev or graduated scenario of this exam for split {split}")
    return out


def dev_reps_of(scenario: str, exam: dict | None = None) -> int:
    """Dev L2-off reps of one scenario. Exam `dev_reps` (lineage 3+, D40): `{"default": R, "regression": {"reps": r,
    "scenarios": [...]}}` (the saturated scenarios run r reps as a regression gate, the rest R). Absent (lineages 1-2):
    the exam's uniform `reps`. dev-on (dev_on_reps), guard and held-out never use it."""
    e = exam or EXAM
    if TL.is_dyn(scenario, e):   # L13: a dynamics scenario (exam `dynamics`, stage/toplines.py); never without the key
        return TL.dyn_reps(e, scenario)
    tid = FT.tid_of(scenario)
    if tid and tid not in FT.graduated_tids(e):   # a first-time-dev scenario (D44): the block's R
        return FT.reps(e)
    dr = e.get("dev_reps")
    if not dr:
        return int(e["reps"])
    reg = dr.get("regression") or {}
    return int(reg["reps"]) if scenario in (reg.get("scenarios") or ()) else int(dr["default"])


def regression_scenarios(exam: dict | None = None) -> set[str]:
    """The exam's regression (saturated) dev scenarios, D40; empty without `dev_reps`."""
    return set((((exam or EXAM).get("dev_reps") or {}).get("regression") or {}).get("scenarios") or ())


def dev_off_cells(scenarios: list[str], reps: int, exam: dict | None = None) -> list[dict]:
    """The dev L2-off cells of an arm. Without the exam's `dev_reps` (lineages 1-2): every scenario x range(reps), exactly
    `cells_for` as before. With it (lineage 3+): every scenario x range(dev_reps_of(scenario)), scenario-major."""
    e = exam or EXAM
    if TL.on(e) and any(TL.is_dyn(s, e) for s in scenarios):   # L13 (exam `dynamics`): the static scenarios as below,
        st = [s for s in scenarios if not TL.is_dyn(s, e)]     # then the dynamics ones (stage/dyncells.py seeds)
        return (dev_off_cells(st, reps, e) if st else []) + dyn_cells("dev", [s for s in scenarios if TL.is_dyn(s, e)], e)
    if any(FT.tid_of(s) for s in scenarios):   # lineage 3+ (D44): each scenario its own reps and blocks
        return [c for s in scenarios for c in cells_for("dev", [s], list(range(dev_reps_of(s, e) if e.get("dev_reps")
                                                                             or FT.tid_of(s) else reps)), e)]
    if not e.get("dev_reps"):
        return cells_for("dev", scenarios, list(range(reps)), exam)
    return [{"scenario": s, "rep": r, "seed": cell_seed("dev", s, r, e)} for s in scenarios for r in range(dev_reps_of(s, e))]


def dyn_cells(split: str, scenarios: list[str], exam: dict | None = None, reps: list[int] | None = None) -> list[dict]:
    """L13 (exam `dynamics`): the round cells of dynamics scenarios (stage/dyncells.py): dev at each scenario's dynamics
    reps (stage/toplines.py dyn_reps), guard at `reps`. Never called without the key."""
    e = exam or EXAM
    if split == "dev" and reps is None:
        return DC.split_cells(e, "dev", scenarios, lambda s: dev_reps_of(s, e))
    return DC.split_cells(e, split, scenarios, list(reps or []))


def static_only(scenarios: list[str], exam: dict | None = None) -> list[str]:
    """The scenarios that are not dynamics ones (L13: dynamics cells have no help-on arm); without the exam key the
    very list."""
    e = exam or EXAM
    if not TL.on(e):
        return scenarios
    return [s for s in scenarios if not TL.is_dyn(s, e)]


def dyn_dev_cells(exam: dict | None = None) -> list[dict]:
    """A round's dynamics dev L2-off cells (every dynamics scenario of the exam, stage/dyncells.py); [] without the key."""
    e = exam or EXAM
    return dyn_cells("dev", DC.scenarios(e), e) if TL.on(e) else []


def mark_regression(runs: list[dict], real: dict | None = None, exam: dict | None = None) -> list[dict]:
    """Lineage 3+ (exam `dev_reps`): metrics.regression = 1 on a RunScore whose real scenario is a regression scenario,
    so the pack's regression gate finds them on held-out too, where scenarioId is a Vault token (`real`: (token, rep) ->
    real scenario). Without `dev_reps` the runs are returned untouched (lineages 1-2)."""
    reg = regression_scenarios(exam)
    if not reg:
        return runs
    out = []
    for r in runs:
        sid = (real or {}).get((r["scenarioId"], r["rep"]), r["scenarioId"])
        out.append({**r, "metrics": {**(r.get("metrics") or {}), "regression": 1}} if sid in reg else r)
    return out


def train_cells() -> list[dict]:
    """The day shifts' cells: the known task's scenarios (+ graduated tasks', D44; + L14 R2-FA2-B separately authored
    dynamics practice orders under `exam["dynamics"]["train"]` when present). Never a first-time-dev or held-out task:
    first-time tasks are scored cold, so they never enter a day shift, a night or a rehearsal."""
    scen = [f"{EXAM['task']}/{c}/{p}" for c in EXAM["conditions"] for p in EXAM["profiles"]]
    n = int(EXAM["seeds"].get("train_reps") or len(EXAM["seeds"].get("train") or []))
    out = [{"scenario": s, "rep": i, "seed": cell_seed("train", s, i)} for s in scen for i in range(n)]
    grad = FT.graduated_scenarios(EXAM)
    if grad:
        out += FT.graduated_cells(EXAM, "train", grad, lambda _s: n)
    if DC.train_block(EXAM):
        out += DC.train_cells(EXAM)
    return out


def known_scenarios(split: str = "dev", exam: dict | None = None) -> list[str]:
    """The known task's scenarios of a split (+ graduated tasks', D44); guard uses guard_profiles."""
    e = exam or EXAM
    profs = e.get("guard_profiles", e["profiles"]) if split == "guard" else e["profiles"]
    return [f"{e['task']}/{c}/{p}" for c in e["conditions"] for p in profs] + FT.graduated_scenarios(e, split)


# ---------------------------------------------------------------------------------------------------- fake world
def _fake_rows(cells: list[dict], cand_sha: str, lib_sha: str, l2_on: bool, phase: str) -> list[dict]:
    rows = []
    for c in cells:
        rng = random.Random(f"{c['scenario']}|{c['seed']}")
        hard = c["scenario"].endswith("/hard")
        base = 0.55 + 0.35 * rng.random() - (0.12 if hard else 0.0)
        uplift = (int(hashlib.sha256(lib_sha.encode()).hexdigest()[:4], 16) / 0xFFFF - 0.4) * 0.25
        p = min(0.98, max(0.02, base + uplift + (0.12 if l2_on else 0.0)))
        u = random.Random(f"{c['scenario']}|{c['seed']}|draw").random()  # same draw for every arm: paired cells
        ok = u < p
        rows.append({**c, "phase": phase, "valid": True, "success": ok, "strict": ok and u < p - 0.03,
                     "llm_calls": (6 + 30 * rng.random()) if l2_on else 0, "realtime_calls": (1 if l2_on and not ok else 0),
                     "l1_ms_p95": 4 + 8 * rng.random(), "usd": 0.06 if not l2_on else 0.15})
    return rows


# ---------------------------------------------------------------------------------------------------- real world
def run_cells(run: Path, cand_id: str, phase: str, split: str, cells: list[dict], lib_pkg: Path, l2_on: bool,
              cand_dir: Path | None, fake: bool, out_dir: Path, timeout_s: float | None = None,
              tags: dict | None = None, skill: dict | None = None, look: dict | None = None,
              job_extra: dict | None = None) -> list[dict]:
    cold_exposure_guard(split, cells)
    if TL.on(EXAM) and any(is_dyn_cell(c) for c in cells):   # L13: dynamics cells in their own lane job (below)
        return run_cells_dyn(run, cand_id, phase, split, cells, lib_pkg, l2_on, cand_dir, fake, out_dir, timeout_s,
                             tags, skill, look, job_extra)
    if fake:
        lib_sha = lib_pkg.name if not lib_pkg.exists() else files_sha(lib_pkg)
        excl = set((job_extra or {}).get("exclude") or ())
        if excl:   # scoring plan (lanes.JobRun.exclude_cells): excluded cells never run
            ran = {lane_key(r): r for r in _fake_rows([c for c in cells if lane_key(c) not in excl], cand_id, lib_sha,
                                                      l2_on, phase)}
            return [ran.get(lane_key(c)) or excluded_row(c) for c in cells]
        return _fake_rows(cells, cand_id, lib_sha, l2_on, phase)
    if skill is None and EXAM.get("vla"):   # D59: a VLA candidate's trained skill on all its cells (day, rehearsals,
        from stage import vlaspec  # noqa: PLC0415     dev, guard, re-scores, final); None for every other candidate
        skill = vlaspec.skill_spec(run, cand_id, cand_dir, EXAM)
    if look is None and EXAM.get("vlm"):   # D61: a VLM candidate's trained look skill on all its cells, as the hand skill
        from stage import vlmspec  # noqa: PLC0415
        look = vlmspec.skill_spec(run, cand_id, cand_dir, EXAM)
        if look is not None and (EXAM.get("night") or {}).get("vlm_refresh"):   # D67: the look model the library names
            from vlm import night as VN  # noqa: PLC0415    (a night's kept refresh), verified; else the trained one
            look = VN.library_look(run, lib_pkg, look, EXAM)
    from stage import exam as stage_exam  # noqa: PLC0415 - real path only
    from stage import lanes  # noqa: PLC0415
    release = run / "heldout" / "cells.json" if split == "heldout" else None
    from stage import ftexam  # noqa: PLC0415
    ft = [c for c in cells if ftexam.is_ft_cell(c)]
    known = [c for c in cells if not ftexam.is_ft_cell(c)] if ft else cells
    specs = stage_exam.compile_cells(cells=known, split=split, phase=phase, l2_on=l2_on, library_pkg=lib_pkg,
                                     harness_dir=cand_dir, candidate=cand_id, release=release)
    if ft:   # lineage 3+ (D44): first-time / graduated tasks through the first-time compiler (new code)
        specs += ftexam.compile_ft_cells(cells=ft, split=split, phase=phase, l2_on=l2_on, library_pkg=lib_pkg,
                                         harness_dir=cand_dir, candidate=cand_id,
                                         release=run / "heldout" / ftexam.FT_RELEASE if split == "heldout" else None)
    specs = exam_hooks(EXAM, specs, skill=skill, look=look)
    # the id names THIS measurement: cells + library + where its shifts land. (Nov 17: without the library and out_dir,
    # two concurrent rehearsals of the same night got one id; the second adopted the first's lanes, so both arms read
    # each other's episodes and four cells were left "running" on no lane.)
    job = {"id": job_id(run, cand_id, phase, cells, lib_pkg, out_dir),
           "run_dir": str(run), "phase": phase, "l2_on": l2_on, "cells": specs, "out_dir": str(out_dir),
           "events_path": str(run / "events.jsonl"), "candidate": cand_id, "split": split, "max_attempts": 2,
           "library_pkg": str(lib_pkg), "harness_dir": str(cand_dir) if cand_dir else None,
           "backend": EXAM.get("backend", "isaac"), **ctx()}
    if EXAM.get("lab_commit"):   # the lineage exam's lab, never stage/exam.py's pack/exam.json default (Nov 19 fix)
        job["lab_commit"] = str(EXAM["lab_commit"])
        if os.environ.get("JH_REHEARSE_LAB_COMMIT"):   # scripts/rehearse.py only: refused on a lineage run (raises)
            from stage import rehearsecap as RC  # noqa: PLC0415
            job["lab_commit"] = RC.lab_commit(job["lab_commit"], run)
    from stage import rehearsalroute  # noqa: PLC0415
    routing = rehearsalroute.routing_for(EXAM, phase)
    if routing:   # lineage 3+ (D33): L2-off cells of gated conditions run on MuJoCo lanes (stage/routing.py); a rehearsal
        job["routing"] = routing   # under night.rehearsal_backend "isaac" (lineage 4+) has none: every cell on Isaac
    if phase == "rehearse":   # Jane's night feedback only; scored arms always run every cell (lanes.JobRun.tail_cutoff)
        from stage import wallcap as WC  # noqa: PLC0415 - L12 boundary: the tail cut-off scaled at 480 x 64 (episode_wall)
        job["tail_cutoff"] = {"after_s": WC.scaled(REHEARSAL_TAIL_S) if WC.key(EXAM) else REHEARSAL_TAIL_S}
    if timeout_s:   # a rehearsal repeat (lineage 3+): bounded by the night's deadline; unfinished cells end invalid
        job["timeout_s"] = float(timeout_s)
    if tags:   # the arm's name (+ night): lanes copy them onto every shift-started / shift-scored (arm_tags)
        job.update(tags)
    job.update(exam_job_keys(EXAM))
    if skill:   # D59: a VLA candidate's hand skill, installed on every box of the job (stage/box.py install_skill)
        from stage import vlaspec  # noqa: PLC0415
        job["vla_skill"] = vlaspec.job_skill(skill)
    if look:   # D61: a VLM candidate's look skill (base model + adapter), installed on every box of the job
        from stage import vlmspec  # noqa: PLC0415
        job["vlm_skill"] = vlmspec.job_look(look)
    if job_extra:   # D64 (JH_DEV_SPECULATE): `speculative` {promote_file, cancel_file}; lane scheduling only, never a spec
        job.update(job_extra)
    if SC.withhold_outcome(EXAM, split):   # R2-AS4-S1 v3 (council Q1, Neon's deciding vote): the live feed of a sealed
        job["sealed_feed"] = SC.sealed_feed(run)   # static-only final arm carries no success / strict until final.json
    if local_lanes():   # the single-machine demo (scripts/demo.py): every cell a local MuJoCo episode (stage/locallanes.py)
        from stage import locallanes  # noqa: PLC0415
        return boot_check(job, locallanes.run_job(job))
    return boot_check(job, lanes.run_job(job))


def local_lanes() -> bool:
    """JH_LANES=local (scripts/demo.py): lane jobs run on this machine (stage/locallanes.py); unset: the fleet, as before."""
    return os.environ.get("JH_LANES") == "local"


def is_dyn_cell(c: dict, exam: dict | None = None) -> bool:
    """A cell of an exam `dynamics` task or separately authored `dynamics.train` practice task; False without the key."""
    e = exam or EXAM
    scen = c.get("real_scenario") or c["scenario"]
    return TL.is_dyn(scen, e) or DC.is_train_task(scen, e)


def _fake_dyn_rows(cells: list[dict], lib_sha: str, phase: str) -> list[dict]:
    """--fake: a dynamics cell's lane row (stage/lanes.py dyn_row): K = 5 attempt credits, the run score (1/2 mean +
    1/2 worst 2), paired across arms by the cell's draw, shifted by the library."""
    from tasks.kit.dyn import spec as DS  # noqa: PLC0415
    rows = []
    u = (int(hashlib.sha256(lib_sha.encode()).hexdigest()[:4], 16) / 0xFFFF - 0.4) * 0.5
    for c in cells:
        cr = [float(random.Random(f"{c['scenario']}|{c['seed']}|{k}").random() < 0.45 + u) for k in range(5)]
        sc = round(DS.run_score(cr, 2), 4)
        rows.append({**c, "phase": phase, "valid": True, "success": sum(cr) >= 3, "strict": sum(cr) >= 3, "score": sc,
                     "llm_calls": 0, "realtime_calls": 0, "l1_ms_p95": None, "usd": 0.0, "backend": "isaac",
                     "dyn": {"run_score": sc, "credits": cr, "K": 5, "worst_k": 2, "successes": int(sum(cr)),
                             "source": "library"}})
    return rows


def dyn_job(run: Path, cand_id: str, phase: str, split: str, cells: list[dict], lib_pkg: Path, cand_dir: Path | None,
            out_dir: Path, timeout_s: float | None = None, tags: dict | None = None,
            job_extra: dict | None = None) -> dict:
    """The lane job of an arm's dynamics cells (L13 B3 / R2-AS4): tasks.kit.dynbatch lanes only (stage/lanes.py
    batch_module: never a static cell beside them), L2 off, the arm's library as the reflex source (the prefix the box
    installs it under), the package's lab pin (= the exam's), its own lane state dir inside the arm's out dir. None of
    the static job keys (lane boot, routing to MuJoCo, blow-up, wall cap, deep-contact audit, lane weights / GPU kinds,
    look / VLA skills, rehearsal tail cut-off): the dynamics runner has its own server, judge and per-episode timeout."""
    release = (run / "heldout" / DC.DYN_RELEASE) if split == "heldout" else None
    specs = DC.compile_cells(cells, split, phase, False, lib_pkg, candidate=cand_id, exam=EXAM, release=release)
    labs = {str(s["params"]["dyn"]["lab_commit"]) for s in specs}
    lab = str(EXAM.get("lab_commit") or "")
    if len(labs) != 1 or (lab and not any(x.startswith(lab) or lab.startswith(x) for x in labs)):
        raise ValueError(f"dynamics cells pin lab {sorted(labs)}, the exam {lab or '-'}: one lab pin for the exam")
    job = {"id": job_id(run, cand_id, phase, cells, lib_pkg, out_dir), "run_dir": str(run), "phase": phase,
           "l2_on": False, "cells": specs, "out_dir": str(out_dir), "events_path": str(run / "events.jsonl"),
           "candidate": cand_id, "split": split, "max_attempts": 2, "library_pkg": str(lib_pkg),
           "harness_dir": str(cand_dir) if cand_dir else None, "backend": "isaac", **ctx(),
           "lab_commit": lab or next(iter(labs)),
           "episode_timeout": max(int(s.get("episode_timeout_s") or 1800) for s in specs)}
    if timeout_s:
        job["timeout_s"] = float(timeout_s)
    if tags:
        job.update(tags)
    if job_extra:   # scheduling keys only (exclude, lanes_first, speculative, gpu_kind, lanes_dir)
        job.update(job_extra)
    job["lanes_dir"] = f"{job.get('lanes_dir') or '_lanes'}-dyn"   # the static part of the arm keeps its own
    return job


def run_cells_dyn(run: Path, cand_id: str, phase: str, split: str, cells: list[dict], lib_pkg: Path, l2_on: bool,
                  cand_dir: Path | None, fake: bool, out_dir: Path, timeout_s: float | None = None,
                  tags: dict | None = None, skill: dict | None = None, look: dict | None = None,
                  job_extra: dict | None = None) -> list[dict]:
    """L13/L14 (exam `dynamics`): an arm with dynamics cells. The static cells run exactly as before (run_cells on them
    alone); the dynamics cells run as their own lane job (dyn_job, ALWAYS L2 off) at the same time; rows come back in
    cell order. An L2-on scored arm (dev/guard/heldout) still refuses dynamics cells; a train day shift (`split == "train"`
    and `phase == "day"`) runs static cells L2-on and its separately authored `dynamics.train` cells L2-off on dynamics
    lanes (R2-FA2-B item 2)."""
    dyn = [c for c in cells if is_dyn_cell(c)]
    static = [c for c in cells if not is_dyn_cell(c)]
    if l2_on:
        if not (split == "train" and phase == "day" and all(DC.is_train_task(c.get("real_scenario") or c["scenario"], EXAM) for c in dyn)):
            raise ValueError("dynamics cells run L2 off only: an L2-on arm was given dynamics cells")
    if fake:
        lib_sha = lib_pkg.name if not lib_pkg.exists() else files_sha(lib_pkg)
        excl = set((job_extra or {}).get("exclude") or ())
        ran = {lane_key(r): r for r in _fake_dyn_rows([c for c in dyn if lane_key(c) not in excl], lib_sha, phase)}
        drows = [ran.get(lane_key(c)) or excluded_row(c) for c in dyn]
        srows = run_cells(run, cand_id, phase, split, static, lib_pkg, l2_on, cand_dir, True, out_dir, timeout_s, tags,
                          skill, look, job_extra) if static else []
    else:
        from stage import lanes  # noqa: PLC0415
        job = dyn_job(run, cand_id, phase, split, dyn, lib_pkg, cand_dir, out_dir, timeout_s, tags, job_extra)
        with cf.ThreadPoolExecutor(2) as ex:   # both parts run; a failure is raised after the other part finished
            fd = ex.submit(lanes.run_job, job)
            fs = ex.submit(run_cells, run, cand_id, phase, split, static, lib_pkg, l2_on, cand_dir, False, out_dir,
                           timeout_s, tags, skill, look, job_extra) if static else None
            errs = []
            for f in (fd, fs):
                if f is not None:
                    try:
                        f.result()
                    except BaseException as e:  # noqa: BLE001 - re-raised below
                        errs.append(e)
            if errs:
                raise errs[0]
            drows, srows = fd.result(), (fs.result() if fs else [])
    by = {lane_key(r): r for r in srows + drows}
    return [by[lane_key(c)] for c in cells]


def cold_exposure_guard(split: str, cells: list[dict], exam: dict | None = None) -> None:
    """D44: a first-time task's cell runs only as a scored dev cell (or a released held-out cell in the final): never in
    a day shift or a rehearsal (train), nor as guard. Graduated tasks are known and may. Refused, never run."""
    e = exam or EXAM
    grad = set(FT.graduated_tids(e))
    if split in ("train", "guard"):
        bad = [c["scenario"] for c in cells if FT.is_ft_token(c["scenario"])
               or ((t := FT.tid_of(c.get("real_scenario") or c["scenario"])) and t not in grad
                   and not TL.is_dyn(c.get("real_scenario") or c["scenario"], e)
                   and not (split == "train" and DC.is_train_task(c.get("real_scenario") or c["scenario"], e)))]
        if bad:
            raise ValueError(f"first-time cells never run as {split} (cold exposure, D44): {len(bad)} refused")


def exam_job_keys(exam: dict) -> dict:
    """Lineage-3 job keys from the exam file; {} when absent (lineages 1-2: the job is unchanged).
    `blowup: "invalid"`: a physics blow-up is apparatus (invalid, no retry), never the robot's failure (D30).
    `lane_boot: "paused"` (lineage 10+, D109 rule 2): every lane of the job exports LAB_BOOT=paused (stage/lanes.py
    launch_script), so the lab's lane server boots paused; absent: the job is unchanged."""
    out = {"blowup": exam["blowup"]} if exam.get("blowup") else {}
    boot = exam_lane_boot(exam)
    if boot:
        out["lane_boot"] = boot
    from stage import blowupcheck as BC  # noqa: PLC0415 - lineage 12+: the lane path's fail-loud blow-up check
    if BC.key(exam):
        out["blowup_check"] = BC.key(exam)
    # D122 addendum item 8 (exam gpu_kinds, lineage 11+; era2-l11-gate-fix): the scheduler routes by the map of THIS exam,
    # the one round.py labels rehearsals and names caches with (never stage/exam.py's pack/exam.json); absent: nothing
    out.update(GK.job_keys(exam))
    from stage import laneweight as LW  # noqa: PLC0415 - lane weights from the lineage's own exam, only with a key
    out.update(LW.job_keys(exam))
    from stage import wallcap as WC  # noqa: PLC0415 - L12 boundary: episode wall caps at 480 x 64 (episode_wall)
    out.update(WC.job_keys(exam))
    from stage import deepcontact as DCA  # noqa: PLC0415 - exam deep_contact_audit (report-only R21 lane audit)
    out.update(DCA.job_keys(exam))
    return out


LANE_BOOTS = ("paused",)   # D109 rule 2: the lab's learning/eval/batch.py boot_args accepts exactly these


def exam_lane_boot(exam: dict) -> str | None:
    """The exam's `lane_boot` (D109 rule 2), or None when absent (lineages 1-9: the server's own default boot, a
    wall-clock free run until the episode pauses it). Anything else fails closed."""
    v = exam.get("lane_boot")
    if v is None:
        return None
    if v not in LANE_BOOTS:
        raise ValueError(f"exam lane_boot {v!r}: want one of {list(LANE_BOOTS)} or absent")
    return str(v)


def boot_check(job: dict, rows: list[dict], events_path: str | os.PathLike | None = None) -> list[dict]:
    """D109 rule 2, at use time: under the key every valid cell of an arm must report the boot it asked for (result.json
    `lane_boot`, and `boot_steps` 0: no physics step before the episode paused the server). A valid row that does not is
    made invalid (apparatus, never the robot's outcome) and the arm's event says how many. Without the key: the rows
    as they are (the same list), no event."""
    want = job.get("lane_boot")
    if not want or not rows:
        return rows
    from stage import lanes  # noqa: PLC0415
    out, bad, seen = [], 0, {}
    for r in rows:
        got = lanes.boot_problem(want, r)
        seen[str(r.get("lane_boot"))] = seen.get(str(r.get("lane_boot")), 0) + 1
        if got and r.get("valid"):
            bad += 1
            r = {**r, "valid": False, "success": False, "strict": False, "invalid_reason": f"{lanes.BOOT_INVALID}: {got}"}
        out.append(r)
    lanes.append_event(events_path or job.get("events_path"),
                       {"event": "lane-boot", "job": job.get("id"), "asked": want, "cells": len(rows), "reported": seen,
                        "made_invalid": bad, "ts": time.time()})
    return out


REPEAT_HOOK = "floor.escalation:make_hook"
LIBERR_HOOK = "floor.liberrors:make_hook"   # D56: floor.escalation + the library's error counter (exam night.library)


def exam_library_rust(exam: dict) -> bool:
    """Exam `night.library` (lineage 4+, D56): Jane's library is compiled and counts its own errors (take_errors)."""
    return bool(((exam.get("night") or {}).get("library") or {}).get("lang") == "rust")


CAMERA_MODELS = ("usb-v1", "usb-v2", "imx678-v1")   # veil/camera.py (lineages 1-2, the hook's default), veil/camera2.py
# (D45), veil/camera3.py (the real cell's Anvil IMX678 camera and its MJPEG, D99 notes 10-11, lineage 10+: run by
# floor/escalation.py only after lineages/lineage-10/boundary.patch)
HOOK_CAMERAS = ("usb-v2", "imx678-v1")   # the models floor.escalation runs (the spec carries floor.camera.model)


def exam_camera_model(exam: dict) -> str | None:
    """The exam's `veil.camera_model` (lineage 3+, D45), or None when absent (lineages 1-2: the hook's default, v1).
    Anything but a known model fails closed."""
    m = (exam.get("veil") or {}).get("camera_model")
    if m is None:
        return None
    if m not in CAMERA_MODELS:
        raise ValueError(f"exam veil.camera_model {m!r}: want one of {CAMERA_MODELS}")
    return m


DRESSED_TASKS = ("P4a",)   # the tasks whose lab stage a dressing layer is built for (veil/dressing/build.py)


def exam_lab_dressing(exam: dict) -> str | None:
    """The exam's `veil.lab_dressing` (lineage 4+, D48): a dressing layer id `<name>-<sha8>` (veil/dressing), or None
    when absent (lineages 1-3: the lab stage as it is). An unknown layer or one whose files do not hash to the id fails
    closed."""
    lid = (exam.get("veil") or {}).get("lab_dressing")
    if lid is None:
        return None
    from veil import dressing as VD  # noqa: PLC0415

    VD.layer_dir(lid)
    return lid


def exam_lab_lighting(exam: dict) -> str | None:
    """The exam's `veil.lab_lighting` (lineage 5+, D54): a lighting layer id `<name>-<sha8>` (veil/lighting), applied over
    the lab dressing, or None when absent (lineages 1-4: the stage's own lights and the server's default renderer). It
    needs `veil.lab_dressing` (the layer was built and checked over the dressed lab). An unknown layer, one whose files
    do not hash to the id, or a lighting key without a dressing fails closed."""
    lid = (exam.get("veil") or {}).get("lab_lighting")
    if lid is None:
        return None
    if not exam_lab_dressing(exam):
        raise ValueError(f"exam veil.lab_lighting {lid!r} needs veil.lab_dressing (the lighting goes over the dressed lab)")
    from veil import lighting as VL  # noqa: PLC0415

    VL.layer_dir(lid)
    return lid


def exam_kit_restore(exam: dict) -> bool:
    """The exam's `tasks_kit.restore_branch` (lineage 4+, D58): a supervisor decision restores the first-time kit
    routine's withheld branch on the next attempt (tasks/kit/routine.py `_allowed`). Absent: lineages 1-3's behaviour,
    where the decision is consumed before the attempt and the branch stays withheld."""
    return bool((exam.get("tasks_kit") or {}).get("restore_branch"))


def kit_restore(specs: list[dict]) -> list[dict]:
    """Every first-time kit spec (params.kit) carries `params.kit.restore_branch: true`; other specs untouched."""
    out = []
    for s in specs:
        kit = (s.get("params") or {}).get("kit")
        out.append({**s, "params": {**s["params"], "kit": {**kit, "restore_branch": True}}} if isinstance(kit, dict) else s)
    return out


def exam_kit_dressing(exam: dict) -> str | None:
    """The exam's `tasks_kit.dressing` (D66): the first-time kit's dressing key, level 3's `kit3-<sha8>`
    (tasks/kit/realism/level3.py key()), level 4's `kit4-<sha8>` (level4.py key()) or level 5's `kit5-<sha8>` (D79,
    level5.py key()) or level 6's `kit6-<sha8>` (D87, level6.py key()), or None when absent (level-3 to -6 tasks then
    refuse to run). A value that is not the key of one of this checkout's generators fails closed."""
    k = (exam.get("tasks_kit") or {}).get("dressing")
    if k is None:
        return None
    from tasks.kit.realism import level3, level4, level5, level6, level7, level8  # noqa: PLC0415

    if k not in (level3.key(), level4.key(), level5.key(), level6.key()) and k not in (level7.key(), level8.key()):
        raise ValueError(f"exam tasks_kit.dressing {k!r} is not this checkout's level-3 key {level3.key()!r}, "
                         f"level-4 key {level4.key()!r}, level-5 key {level5.key()!r} or level-6 key {level6.key()!r}")
    return k


def kit_dressing(specs: list[dict], k: str) -> list[dict]:
    """Every first-time kit spec (params.kit) carries `params.kit.dressing: <key>`; other specs untouched. A level-1
    or level-2 task ignores it (tasks/kit/stage.py sublayers)."""
    out = []
    for s in specs:
        kit = (s.get("params") or {}).get("kit")
        out.append({**s, "params": {**s["params"], "kit": {**kit, "dressing": k}}} if isinstance(kit, dict) else s)
    return out


def exam_kit_colour(exam: dict) -> str | None:
    """The exam's `tasks_kit.colour` (lineage 12+, the kit colour fault, overseer 17:36Z Nov 27): "linear" = the world
    whose task setting layers hold decoded (linear) Orb colours (tasks/kit/colour.py). Every kit cell carries
    `params.kit.colour` and tasks/kit/stage.py refuses a setting layer without the stamp, so a task left in the old
    colour space can never run inside that world. Absent: None (lineages 1-11, specs untouched). Any other value fails
    closed."""
    k = (exam.get("tasks_kit") or {}).get("colour")
    if k is None:
        return None
    if k != "linear":
        raise ValueError(f"exam tasks_kit.colour {k!r}: the only value is 'linear' (tasks/kit/colour.py)")
    return k


def kit_colour(specs: list[dict], k: str) -> list[dict]:
    """Every kit spec (params.kit) carries `params.kit.colour: <k>`; other specs (P4a) untouched."""
    out = []
    for s in specs:
        kit = (s.get("params") or {}).get("kit")
        out.append({**s, "params": {**s["params"], "kit": {**kit, "colour": k}}} if isinstance(kit, dict) else s)
    return out


def exam_hooks(exam: dict, specs: list[dict], skill: dict | None = None, look: dict | None = None) -> list[dict]:
    """Exam `escalation_triggers: ["repeat_family"]` (lineage 3+, D32): the floor hook becomes floor.escalation's
    subclass, which honours the harness setting `escalation.repeat_family_after`. Exam `veil.camera_model: "usb-v2"`
    (lineage 3+, D45): every cell's floor.camera.model says so, and the hook is floor.escalation (the subclass that
    runs veil/camera2.py). Exam `veil.lab_dressing` (lineage 4+, D48): every P4a cell carries `lab_dressing` (its
    lane runs veil.dressing.batch, which starts the server on the dressed stage); hooks and floor are untouched. Exam
    `veil.lab_lighting` (lineage 5+, D54, needs the dressing): every P4a cell also carries `lab_lighting` (its lane runs
    veil.lighting.batch). Exam `tasks_kit.restore_branch` (lineage 4+, D58): every first-time kit cell carries
    `params.kit.restore_branch` (a decision restores the withheld branch). Exam `tasks_kit.dressing` (D66): every
    first-time kit cell carries `params.kit.dressing` (the level-3 or level-4 key; such tasks run only under their own). Exam `night.library` (lineage 4+, D56): the
    hook is floor.liberrors (floor.escalation + the library's error counter on the record). Exam `vla` (lineage 4+,
    D59): last, stage/vlaspec.py (train cells record, a VLA candidate's `skill` on every cell, hook floor.vla). All
    absent: the specs are untouched (lineages 1-3)."""
    from stage import vlaspec  # noqa: PLC0415
    if exam_kit_restore(exam):
        specs = kit_restore(specs)
    kd = exam_kit_dressing(exam)
    if kd:   # D66: the kit's dressing level-3 key on every first-time kit cell
        specs = kit_dressing(specs, kd)
    kc = exam_kit_colour(exam)
    if kc:   # lineage 12+: the kit colour fix; the box refuses an undecoded setting layer (tasks/kit/stage.py)
        specs = kit_colour(specs, kc)
    from stage import blowupcheck as BC  # noqa: PLC0415
    bw = BC.key(exam)
    if bw:   # lineage 12+ (exam blowup_check): every kit cell's GT monitor records every prop at 10 Hz (trace `w`)
        specs = [{**s, "params": {**s["params"], "kit": {**s["params"]["kit"], "watch": bw}}}
                 if isinstance((s.get("params") or {}).get("kit"), dict) else s for s in specs]
        # ... and every other floor cell (the lab's own tasks: P4a, a lab-stage phase) the same `w` / `wv` series through
        # the prop-watch hook (tasks/kit/propwatch.py; jh-l12-propwatch): its lab GT monitor writes only `p` / `st`
        specs = [{**s, "hooks": [*(s.get("hooks") or []), BC.PROPWATCH_HOOK]}
                 if BC.propwatch_cell(s) and BC.PROPWATCH_HOOK not in (s.get("hooks") or []) else s for s in specs]
    dress = exam_lab_dressing(exam)
    if dress:
        specs = [{**s, "lab_dressing": dress} if s.get("task") in DRESSED_TASKS else s for s in specs]
    light = exam_lab_lighting(exam)
    if light:   # D54: every dressed (P4a) cell is lit too; its lane runs veil.lighting.batch
        specs = [{**s, "lab_lighting": light} if s.get("task") in DRESSED_TASKS else s for s in specs]
    cam = exam_camera_model(exam)
    repeat = "repeat_family" in (exam.get("escalation_triggers") or ())
    liberr = exam_library_rust(exam)
    if not repeat and cam in (None, "usb-v1") and not liberr:
        return _look(exam, vlaspec.apply(exam, specs, skill), look)
    from stage.exam import HOOK  # noqa: PLC0415
    hook = LIBERR_HOOK if liberr else REPEAT_HOOK
    out = [{**s, "hooks": [hook if h in (HOOK, REPEAT_HOOK) else h for h in s.get("hooks") or []]} for s in specs]
    if cam in HOOK_CAMERAS:
        out = [{**s, "floor": {**(s.get("floor") or {}), "camera": {"model": cam}}} if "floor" in s else s for s in out]
    return _look(exam, vlaspec.apply(exam, out, skill), look)


def _look(exam: dict, specs: list[dict], look: dict | None) -> list[dict]:
    """D61: last, stage/vlmspec.py: a VLM candidate's look skill on every cell (hook floor.vlm). Without the exam key
    `vlm` or a look skill: the specs as they are (the same list). Then D99: exam `era >= 2` adds floor.touch (the
    wrist force reading and force moves, stage/touchspec.py); without the key, the same list. Last, D108: exam
    `library_view: "narrow"` gives every library cell the narrow view (stage/viewspec.py); without it, the same list.
    Then exam `episode_wall` (L12 boundary): every cell's `wall_rate` and every floor cell's live policy clock hook
    (stage/wallcap.py spec_keys); without it, the same list."""
    from stage import touchspec, viewspec  # noqa: PLC0415
    from stage import wallcap as WC  # noqa: PLC0415
    if look is None or not exam.get("vlm"):
        return WC.spec_keys(exam, viewspec.apply(exam, touchspec.apply(exam, specs)))
    from stage import vlmspec  # noqa: PLC0415
    return WC.spec_keys(exam, viewspec.apply(exam, touchspec.apply(exam, vlmspec.apply(exam, specs, look))))


REHEARSAL_TAIL_S = int(os.environ.get("JH_REHEARSAL_TAIL_S", "1200"))


def cell_key(c: dict) -> str:
    return f"{c['scenario']}#{c['rep']}#{c['seed']}"


def job_id(run: Path, cand_id: str, phase: str, cells: list[dict], lib_pkg: Path, out_dir: Path) -> str:
    """The lane-job id names ONE measurement: its cells, the library under test and where its shifts land. Two arms
    that differ in any of these must never share an id (the lane ledger adopts lanes by id)."""
    lib = files_sha(lib_pkg) if Path(lib_pkg).exists() else str(lib_pkg)
    return f"{run.name}-{cand_id}-{phase}-{sha8(*[str(c['seed']) + c['scenario'] for c in cells], lib, str(out_dir))}"


def cut_row(c: dict, why: str) -> dict:
    """A cell the night's deadline ended before it ran (D42): invalid, `cutoff` (never cached), no spend."""
    return {**c, "valid": False, "success": False, "strict": False, "cutoff": True, "invalid_reason": why, "usd": 0.0}


def shared_cells(run: Path, key: str, cells: list[dict], runner, deadline: float | None = None) -> list[dict]:
    """Rows for `cells` from the lineage's shared cache run/shared/<key>.json (cell -> row); only missing cells run,
    under a flock so parallel candidate rounds never run the same shared cells twice. Used where two arms are the
    same measurement: the day of candidates whose day-time harness is identical, and the rehearsal baseline (the
    lineage's base library, L2 off) that every candidate's night compares against. Rows marked `cutoff` (a rehearsal's
    tail cutoff, a job stopped at its timeout) are this call's answer only, never the cache's.

    `deadline` (epoch s; a hard-capped night's rehearsal, D42): the lock is waited for only until then (another night
    may hold it running its own missing baseline cells); at the deadline the cells still missing end as cut rows
    without running. None: wait for the lock as long as it takes (lineages 1-2, as before).

    Exam key `shared_claims` (jh-night-repeat, lineage 11+): shared_cells_claimed instead, where the lock is never held
    while cells run. Without the key: exactly the code below."""
    sc = shared_claims()
    if sc is not None:
        return shared_cells_claimed(run, key, cells, runner, deadline=deadline, stale_s=sc["stale_s"])
    import fcntl  # noqa: PLC0415

    d = run / "shared"
    d.mkdir(parents=True, exist_ok=True)
    path = d / f"{key}.json"
    with open(d / f"{key}.lock", "w") as lk:
        if deadline is None:
            fcntl.flock(lk, fcntl.LOCK_EX)
        else:
            while True:
                try:
                    fcntl.flock(lk, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if time.time() >= deadline:   # the cache is written atomically: read it without the lock
                        have = json.loads(path.read_text()) if path.exists() else {}
                        why = "night deadline: the shared baseline was busy until the night ended"
                        return [have.get(cell_key(c)) or cut_row(c, why) for c in cells]
                    time.sleep(min(2.0, max(0.05, deadline - time.time())))
        have = json.loads(path.read_text()) if path.exists() else {}
        missing = [c for c in cells if cell_key(c) not in have]
        transient = {}
        if missing:
            for r in runner(missing):
                # a tail-cutoff row is this call's answer, never the cache's: the next rehearsal tries the cell again
                (transient if r.get("cutoff") else have)[cell_key(r)] = r
            jdump(path, have)
    return [have.get(cell_key(c)) or transient[cell_key(c)] for c in cells if cell_key(c) in have or cell_key(c) in transient]


SHARED_CLAIM_STALE_S = 180.0   # exam shared_claims: a claim whose owner stopped refreshing it this long ago is taken over
SHARED_CLAIM_BEAT_S = 30.0     # how often a running claimant refreshes its claims (at most stale_s / 3)
SHARED_POLL_S = 2.0            # how often a call waiting for another call's cells looks at the cache again
SHARED_BUSY_WHY = "night deadline: the shared baseline was busy until the night ended"


def shared_claims(exam: dict | None = None) -> dict | None:
    """jh-night-repeat (exam `shared_claims`, lineage 11+): true or {"stale_s": 30-3600} -> {"stale_s": s}; absent or
    false -> None (shared_cells exactly as before: one flock held while the missing cells run).

    Why: with the old lock every night from one start library queues its rehearsal's baseline leg behind the other
    nights' whole lane jobs, and a night late in that queue loses its rehearsal to the hard cap (D42). Lineage 8 g1:
    a 15-order rehearsal's baseline leg waited 82 min for the lock (its new leg took 17), and g1-e178 night 1 had 15
    baseline cells cut "the shared baseline was busy until the night ended"; both nights kept their start library and
    were weak (diag/night-repeat.md)."""
    v = (EXAM if exam is None else exam).get("shared_claims")
    if v is None or v is False:
        return None
    if v is True:
        return {"stale_s": SHARED_CLAIM_STALE_S}
    if isinstance(v, dict) and set(v) <= {"stale_s", "_doc"}:
        try:
            s = float(v.get("stale_s", SHARED_CLAIM_STALE_S))
        except (TypeError, ValueError):
            s = -1.0
        if 30.0 <= s <= 3600.0:
            return {"stale_s": s}
    raise SystemExit(f"exam shared_claims must be true or {{stale_s: 30-3600}}: {v!r}")


def shared_cells_claimed(run: Path, key: str, cells: list[dict], runner, deadline: float | None = None,
                         stale_s: float = SHARED_CLAIM_STALE_S, beat_s: float | None = None,
                         poll_s: float | None = None) -> list[dict]:
    """shared_cells under exam `shared_claims`: the same cache run/shared/<key>.json and the same answer, but the lock
    (run/shared/<key>.lock) is held only to read and write the cache and the claims file run/shared/<key>.claims.json,
    never while cells run.

    - A call claims the cells it needs that are neither cached nor claimed by another live call, runs only those
      (one runner call, outside the lock) and refreshes its claims every beat_s while they run.
    - A cell another live call has claimed is never run here: this call waits for that cell's row to land in the cache
      (it lands when the claimant's runner returns: the wait ends with the claimant's job, never a queue of jobs).
    - A claim released without a cached row (the claimant's row was a cut row, or its runner raised) or gone stale
      (not refreshed for stale_s, or its pid is gone on this host) is claimed again and the cell runs here.
    - A cut row (`cutoff`) is this call's answer only, never cached (as before). A cell the runner returns no row for
      is left out of the answer (as before).
    - `deadline` (epoch s): no claim is taken at or after it; waiting ends there, and the cells still missing end as cut
      rows ("the shared baseline was busy until the night ended", as before). None: wait as long as it takes."""
    import socket  # noqa: PLC0415
    import uuid  # noqa: PLC0415

    d = run / "shared"
    d.mkdir(parents=True, exist_ok=True)
    path, cpath, lpath = d / f"{key}.json", d / f"{key}.claims.json", d / f"{key}.lock"
    beat_s = float(beat_s) if beat_s else min(SHARED_CLAIM_BEAT_S, stale_s / 3.0)
    poll_s = float(poll_s) if poll_s else SHARED_POLL_S
    me = {"owner": uuid.uuid4().hex[:16], "pid": os.getpid(), "host": socket.gethostname()}
    want = {cell_key(c): c for c in cells}
    transient: dict = {}   # this call's cut rows
    dropped: set = set()   # cells this call's runner returned no row for
    have: dict = {}

    @contextlib.contextmanager
    def locked():
        with open(lpath, "a") as lk:
            fcntl.flock(lk, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(lk, fcntl.LOCK_UN)

    def read(p: Path) -> dict:
        try:
            v = json.loads(p.read_text())
        except (OSError, ValueError):
            return {}
        return v if isinstance(v, dict) else {}

    def live_other(cl: dict | None, now: float) -> bool:
        if not isinstance(cl, dict) or cl.get("owner") == me["owner"]:
            return False
        if now - float(cl.get("ts") or 0) > stale_s:
            return False
        if cl.get("host") == me["host"]:
            try:
                os.kill(int(cl["pid"]), 0)
            except ProcessLookupError:
                return False
            except (PermissionError, KeyError, TypeError, ValueError):
                pass
        return True

    def run_mine(mine: list[str]) -> None:
        stop = threading.Event()

        def beat():
            while not stop.wait(beat_s):
                with locked():
                    cl = read(cpath)
                    for k in mine:
                        if (cl.get(k) or {}).get("owner") == me["owner"]:
                            cl[k]["ts"] = time.time()
                    jdump(cpath, cl)

        t = threading.Thread(target=beat, daemon=True, name=f"claims-{key}")
        t.start()
        rows = None
        try:
            rows = list(runner([want[k] for k in mine]))
        finally:
            stop.set()
            t.join()
            with locked():
                cache, cl = read(path), read(cpath)
                got = set()
                for r in rows or []:
                    k = cell_key(r)
                    if k not in want:
                        continue
                    got.add(k)
                    if r.get("cutoff"):
                        transient[k] = r
                    elif k not in cache:
                        # the first cached row stays: a claimant taken over as stale that still returns never
                        # replaces the row the cache (and every call that read it) already answered with
                        cache[k] = r
                for k in mine:
                    if (cl.get(k) or {}).get("owner") == me["owner"]:
                        cl.pop(k)
                if rows is not None:
                    dropped.update(k for k in mine if k not in got)
                    jdump(path, cache)
                jdump(cpath, cl)

    while True:
        now = time.time()
        mine: list[str] = []
        with locked():
            have = read(path)
            claims = read(cpath)
            todo = [k for k in want if k not in have and k not in transient and k not in dropped]
            if not todo:
                break
            if deadline is not None and now >= deadline:
                for k in todo:
                    transient[k] = cut_row(want[k], SHARED_BUSY_WHY)
                break
            mine = [k for k in todo if not live_other(claims.get(k), now)]
            if mine:
                for k in mine:
                    claims[k] = {**me, "ts": now}
                jdump(cpath, claims)
        if mine:
            run_mine(mine)
            continue
        wait = poll_s if deadline is None else min(poll_s, max(0.05, deadline - time.time()))
        time.sleep(wait)
    # one row per element of `cells`, in its order (a cell listed twice answers twice), exactly as shared_cells
    return [have.get(cell_key(c)) or transient[cell_key(c)] for c in cells
            if cell_key(c) in have or cell_key(c) in transient]


def null_round(run: Path, cand_id: str) -> bool:
    """D120 addendum / D122 (exam `null_candidate`, lineage 11+): the pack marks the null candidate's round
    (rounds/<id>/null-candidate.json) before it starts. Such a round gets its own day (day_key salt) and its own nights,
    and is never screened as "no change" (D28): its files ARE the champion's by design. No marker: False (every round
    of lineages 1-10)."""
    return (run / "rounds" / cand_id / "null-candidate.json").exists()


def day_key(cand_dir: Path, lib_pkg: Path, skills: dict | None = None, start: str | None = None,
            salt: str | None = None) -> str:
    """What the day depends on: Jane's identity, her realtime skill, the escalation settings, the library (and, D59, the
    learned skills' trained artifacts when the candidate has any: {name: sha256}; None/{} = the key every round had;
    D78, the start library the candidate chose: its name too, so a chosen start library never shares a day with the
    seed library's; None = the key every round had)."""
    h = hashlib.sha256()
    for p in (REPO / "jane" / "AGENT.md", cand_dir / "skills/realtime/SKILL.md", cand_dir / "settings.json"):
        h.update(p.read_bytes() if p.exists() else b"(missing)")
    h.update(files_sha(lib_pkg).encode() if lib_pkg.exists() else lib_pkg.name.encode())
    for name, sha in sorted((skills or {}).items()):
        h.update(f"\0{name}:{sha}".encode())
    if start:
        h.update(f"\0start-library:{start}".encode())
    if salt:   # D122: the null candidate's own day (None = the key every round had)
        h.update(f"\0null-candidate:{salt}".encode())
    return h.hexdigest()[:12]


def round_start_library(run: Path, rd: Path, rj: Path, state: dict, cand_id: str, cand_dir: Path) -> tuple[str, Path] | None:
    """D78: the start library the candidate's start-library.json chose (stage/startlib.py), as (choice, package), or None
    (no file: the lineage's seed library; a lineage without the exam key never has one) and then nothing is written.
    Fail closed: a choice that does not resolve is recorded (round.json start_library_error, rounds/<cand>/
    start-library-error.json, a `round-failed` event) and the round errors before any lane or training job starts;
    it never falls back to the seed library."""
    try:
        start = SL.start_library(EXAM, cand_dir, LIBS)
    except SL.StartLibraryError as e:
        why = str(e)
        state["start_library_error"] = why
        jdump(rj, state)
        jdump(rd / "start-library-error.json", {"reason": why, "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())})
        event(run, {"event": "round-failed", "candidate": cand_id, "stage": "start-library", "reason": why})
        log(f"round {cand_id}: start library refused: {why}")
        raise SystemExit(f"round {cand_id}: start library refused (D78, fail closed): {why}") from None
    if start is None:
        return None
    choice, pkg = start
    pin = SL.key_of(EXAM)["choices"][choice]["library_sha"]
    state["start_library"] = {"choice": choice, "library": str(pkg), "library_sha": pin}
    state.pop("start_library_error", None)
    event(run, {"event": "start-library", "candidate": cand_id, "choice": choice, "library_sha": files_sha(pkg)})
    log(f"round {cand_id}: start library {choice} ({pkg.name}, {pin})")
    return start


# Learned skills a candidate may train before its day (D59 hand skill / VLA; D61 judge / VLM; D62 combinations carry
# several): name -> (the exam key that turns it on, the candidate artifact, the job module). A job module has
# `run_for_round(run, cand_id, cand_dir, exam, fake=False, event=None) -> None | rec` (None: key off or no artifact;
# rec {"ok", "usd", "gpu_min", "ckpt_sha256", "why", ...} written as rounds/<id>/<name>.json, or <name>-invalid.json).
SKILL_JOBS = {"vla": ("vla", "vla/config.json", "vla.job"), "vlm": ("vlm", "vlm/config.json", "vlm.job")}


def skill_phase(run: Path, cand_id: str, cand_dir: Path, fake: bool) -> dict:
    """The learned skills' training jobs of one candidate, before its day, in parallel (each within its own
    per-candidate cap). -> {name: rec}; {} for every round without a skill key or a skill artifact (exactly as before)."""
    todo = [(n, mod) for n, (k, art, mod) in SKILL_JOBS.items()
            if EXAM.get(k) and cand_dir and (Path(cand_dir) / art).is_file()]
    if not todo:
        return {}
    import importlib  # noqa: PLC0415

    def one(name: str, mod: str):
        return importlib.import_module(mod).run_for_round(run, cand_id, cand_dir, EXAM, fake=fake,
                                                          event=lambda e: event(run, {"skill": name, **e}))
    with cf.ThreadPoolExecutor(len(todo)) as ex:
        futs = {n: ex.submit(one, n, mod) for n, mod in todo}
        out = {}
        for n, f in futs.items():
            try:
                rec = f.result()
            except Exception as e:  # noqa: BLE001 - a job module that raised: the candidate is invalid, with the reason
                rec = {"ok": False, "why": f"{type(e).__name__}: {e}"[:300], "usd": 0.0}
            if rec is not None:
                out[n] = rec
    return out


def arm(run: Path, cand_id: str, phase: str, split: str, cells: list[dict], lib_pkg: Path, l2_on: bool,
        cand_dir: Path | None, fake: bool, cache_name: str | None = None, shared: str | None = None,
        timeout_s: float | None = None, night: int | None = None, deadline: float | None = None,
        job_extra: dict | None = None) -> list[dict]:
    """`deadline` (epoch s; a hard-capped night's rehearsal, D42): the arm's lane job gets timeout_s = max(60, deadline -
    now) at the moment it starts (for a shared arm: once it holds the cache lock, which it waits for only until the
    deadline). None: as before. `job_extra` (D64, a speculative dev arm): extra lane-job keys (scheduling only)."""
    rd = run / "rounds" / cand_id
    plan = scoring_plan(run) if split in ("dev", "guard") and not shared and plan_scores(phase) else None
    if plan is not None:   # stage/scoringplan.py (RUN/scoring-plan.json): R1 cache, kept cells; absent: below, as before
        return plan_arm(plan, run, cand_id, phase, split, cells, lib_pkg, l2_on, cand_dir, fake, cache_name, timeout_s,
                        night, deadline, job_extra)
    cache = rd / "arms" / f"{cache_name or phase}.json"
    if cache.exists():
        return json.loads(cache.read_text())
    if os.environ.get("JH_REHEARSE_CAP"):   # scripts/rehearse.py only (D106): a coverage subset; refused on a lineage run
        from stage import rehearsecap as RC  # noqa: PLC0415
        cells = RC.maybe_trim(cells, run, EXAM, phase)
    tags = arm_tags(phase, cache_name, night)
    groups = arm_backends(cells, l2_on, phase)
    for backend, cs in groups:
        event(run, {"event": "arm-started", "candidate": cand_id, "split": split, "phase": phase, "backend": backend, "n": len(cs),
                    "cells": [f"{c['scenario']}#{c['rep']}" for c in cs], **tags})
    t0 = time.time()
    until = (lambda: None) if deadline is None else (lambda: max(60.0, float(deadline) - time.time()))  # noqa: E731
    if shared:
        out = run / "shared" / shared

        def shared_extra(miss: list[dict]) -> dict | None:
            """exam shared_claims: claimed jobs run at once in one out dir, so each keeps its own lane state dir
            (lanes.JobRun `lanes_dir`, named by its cells); without the key: job_extra as before."""
            if shared_claims() is None:
                return job_extra
            return {**(job_extra or {}), "lanes_dir": "_lanes-" + sha8(*sorted(cell_key(c) for c in miss))}

        rows = shared_cells(run, shared, cells, lambda miss: run_cells(run, cand_id, phase, split, miss, lib_pkg, l2_on,
                                                                       cand_dir, fake, out, until(), tags=tags,
                                                                       **({"job_extra": jx} if (jx := shared_extra(miss))
                                                                          else {})),
                            deadline=deadline)
        (rd / "shifts").mkdir(parents=True, exist_ok=True)
        link = rd / "shifts" / (cache_name or phase)
        if not link.exists() and out.exists():
            link.symlink_to(out)
    else:
        rows = run_cells(run, cand_id, phase, split, cells, lib_pkg, l2_on, cand_dir, fake, rd / "shifts" / (cache_name or phase),
                         timeout_s if timeout_s is not None else until(), tags,
                         **({"job_extra": job_extra} if job_extra else {}))
    jdump(cache, rows)
    deep_flag_reports(run, cand_id, cache_name or phase, tags, rows)
    wrist_guard_reports(run, cand_id, cache_name or phase, tags, rows)
    withhold = SC.withhold_outcome(EXAM, split)   # R2-AS4-S1 v2: a sealed static-only arm: no success count before the merge
    for backend, rs in arm_rows_by_backend(groups, rows):
        event(run, {"event": "arm-complete", "candidate": cand_id, "split": split, "phase": phase, "backend": backend, "n": len(rs),
                    "valid": sum(1 for r in rs if r.get("valid")),
                    "success": None if withhold else sum(1 for r in rs if r.get("valid") and r.get("success")),
                    **({"success_withheld": "R2-AS4-S1 sealed final"} if withhold else {}),
                    "wall_s": round(time.time() - t0, 1), **tags, **look_counts(rs)})
    return rows


# ---------------------------------------------------------------------------------------------------- scoring plan
def scoring_plan(run: Path):
    """The run's scoring plan (stage/scoringplan.py, RUN/scoring-plan.json; SPEED ORDER R1-R4), or None: without the
    file (and without a plan the lineage process loaded, JH_SCORING_PLAN) every caller runs exactly as before."""
    if not (run / "scoring-plan.json").exists() and os.environ.get("JH_SCORING_PLAN") in (None, "", "none"):
        return None
    if os.environ.get("JH_REHEARSE_CAP"):
        raise SystemExit("scoring plan: refused in a rehearsal (JH_REHEARSE_CAP)")
    from stage import scoringplan as SP  # noqa: PLC0415
    return SP.load(run, EXAM)


def plan_scores(phase: str) -> bool:
    """A scoring arm the plan applies to: dev L2 off / on and guard of rounds, re-scores, repeats and the final's dev and
    guard arms (its held-out cells are split heldout: never touched); never a rehearsal, the day or basefill (their
    splits are never dev/guard either)."""
    return not phase.startswith(("rehearse", "basefill", "day"))


def arm_cache_path(rd: Path, name: str, plan) -> Path:
    """An arm's row cache: arms/<name>.json; under a scoring plan arms/<name>.plan.json (the arm's rows before the plan
    stay where they were, untouched: the audit trail and the rollback)."""
    return rd / "arms" / (f"{name}.plan.json" if plan is not None else f"{name}.json")


def lane_key(c: dict) -> str:
    """stage.exam.cell_key of a round cell (the lane runner's cell id)."""
    return f"{c['scenario'].replace('/', '-').replace(':', '_')}-s{int(c['seed'])}"


def excluded_row(c: dict) -> dict:
    return {**c, "cell_key": lane_key(c), "valid": False, "success": False, "strict": False, "excluded": True,
            "invalid_reason": "excluded by the scoring plan", "usd": 0.0}


def plan_kept_only(plan, rows: list[dict], split: str, cells: list[dict] | None = None) -> list[dict]:
    """Uniform exclusion in an arm's plan cache (jh-l12-plancheck, research/L12-speed/plancheck.md): the row of a cell
    the plan does not keep is always an `excluded` row, also when the cell's lane job pulled a result before the plan
    (lanes.JobRun.exclude_cells keeps a done cell's row; lineage 12 gen 0: 45 such rows per start-library arm). The
    result stays in the lane state (shifts/<arm>/_lanes*/state.json, the audit trail); the scores never read it
    (plan_rows) and now no reader of arms/<name>.plan.json sees it (`stage.scoringplan check`). Kept rows and rows
    already `excluded` are returned as they are; `cached_from` is kept. No plan, or R1 alone: the rows untouched."""
    if plan is None or plan.kept is None:
        return rows
    by = {lane_key(c): c for c in cells or ()}
    out = []
    for r in rows:
        if r.get("excluded") or plan.is_kept(split, r["scenario"], r["seed"]):
            out.append(r)
            continue
        c = by.get(r.get("cell_key") or lane_key(r)) or {k: r[k] for k in ("scenario", "rep", "seed") if k in r}
        x = {**excluded_row(c), "excluded_with_result": True}
        if r.get("cached_from"):
            x["cached_from"] = r["cached_from"]
        out.append(x)
    return out


def arm_base(name: str) -> str:
    """dev-off-n3 -> dev-off; g0-guard -> g0-guard (an arm's name without its night suffix)."""
    head, sep, tail = name.rpartition("-n")
    return head if sep and tail.isdigit() else name


def _lane_state_rows(d: Path) -> dict:
    """Finished rows (lane cell id -> row) of an arm's lane job(s) under shifts/<arm>/_lanes*/state.json and its
    arms/<arm>.json cache; rows cut off or excluded are no result."""
    out: dict = {}
    for sp in sorted(d.glob("_lanes*/state.json")) if d.is_dir() else []:
        try:
            rows = (json.loads(sp.read_text()).get("rows") or {})
        except (OSError, ValueError):
            continue
        for k, r in rows.items():
            if isinstance(r, dict) and not r.get("cutoff") and not r.get("excluded"):
                out.setdefault(k, r)
    return out


def plan_donors(plan, run: Path, cand_id: str, name: str, lib_pkg: Path, split: str, me_night: int | None) -> dict:
    """R1 in a round already part-scored before the plan (lineage 12 gen 0): rows other arms of THIS round with the same
    library bytes already finished, by lane cell id -> (row, donor arm). Donors in night order, the first row of a cell
    wins (outcome-blind); never a defining arm, a voided night or this arm. {} for an arm with no night siblings."""
    rd = run / "rounds" / cand_id
    try:
        st = json.loads((rd / "round.json").read_text())
    except (OSError, ValueError):
        return {}
    outs = st.get("library_outs") or []
    base, mine = arm_base(name), files_sha(Path(lib_pkg)) if Path(lib_pkg).exists() else None
    if not mine or len(outs) < 2:
        return {}
    voided = night_void(rd)
    got: dict = {}
    for k, o in enumerate(outs):
        dn = base if k == 0 else f"{base}-n{k}"
        if dn == name or (k in voided and not plan.voided_donors) or f"{cand_id}/{dn}" in plan.defining or k == me_night:
            continue
        if not o or not Path(o).exists() or files_sha(Path(o)) != mine:
            continue
        rows = _lane_state_rows(rd / "shifts" / dn)
        cache = rd / "arms" / f"{dn}.json"
        if cache.exists():
            with contextlib.suppress(OSError, ValueError):
                for r in json.loads(cache.read_text()):
                    if not r.get("cutoff") and not r.get("excluded"):
                        rows.setdefault(r.get("cell_key") or lane_key(r), r)
        for k2, r in rows.items():
            if plan.is_kept(split, r["scenario"], r["seed"]):
                got.setdefault(k2, (r, dn))
    return got


ROUND_ARMS = ("dev-off", "dev-on", "g0-guard")   # a round's own night arms (the speculative pair runs as dev-off/dev-on)


def plan_role(cand_id: str, name: str, phase: str) -> str | None:
    """R1's arm role (review M2 + m1): R1 shares rows only among the nights of ONE arm in one generation. A round's
    night arms (dev-off / dev-on / g0-guard, the speculative pair included) are the role `<cand>`; every other arm
    (champion repeat, its guard, a re-score, the final's dev / guard) is `<cand>/<arm name without night suffix>`, so it
    never takes a round's rows, the null's or another tag's. None for generation 0's seed round (the only round of its
    generation, so the key stays the one the live lineage-12 gen-0 claims were made with)."""
    base = arm_base(name)
    base = base[len("spec-"):] if base.startswith("spec-") else base
    if base in ROUND_ARMS and phase in ROUND_ARMS:
        return None if cand_id.startswith("g0-") else cand_id
    return f"{cand_id}/{base}"


def plan_key(plan, run: Path, cand_id: str, split: str, cells: list[dict], lib_pkg: Path, l2_on: bool,
             cand_dir: Path | None, name: str = "", phase: str = "") -> str:
    kind = "guard" if split == "guard" else ("dev-on" if l2_on else "dev-off")
    skills = {}
    with contextlib.suppress(OSError, ValueError):
        st = json.loads((run / "rounds" / cand_id / "round.json").read_text())
        skills = {n: (r or {}).get("ckpt_sha256") or f"(uncheckpointed {cand_id})" for n, r in (st.get("skills") or {}).items()}
    role = plan_role(cand_id, name or kind, phase or kind)
    salt = sha8(*sorted(cell_key(c) for c in cells))
    return plan.r1_key(lib_pkg, cand_dir, kind, skills, salt=salt if role is None else f"{salt} role {role}")


def plan_preclaim(run: Path, cand_id: str, entries: list[tuple]) -> None:
    """R1: claim the keys of arms about to start, in the given (night) order, in the caller's thread, so which arm of a
    key scores it never depends on thread timing. entries: (name, phase, split, cells, lib, l2_on, cand_dir, night).
    No plan: nothing."""
    plan = scoring_plan(run)
    if plan is None:
        return
    rd = run / "rounds" / cand_id
    voided = night_void(rd)
    for name, phase, split, cells, lib, l2_on, cand_dir, night in entries:
        me = f"{cand_id}/{name}"
        if not plan_scores(phase) or arm_cache_path(rd, name, plan).exists() or me in plan.defining:
            continue
        if phase in ("dev-off", "dev-on", "g0-guard") and night is not None and night in voided:
            continue
        kept, _ = plan.split_kept(cells, split)
        plan.claim(os.environ.get("JH_GEN", "x"), plan_key(plan, run, cand_id, split, kept, Path(lib), l2_on, cand_dir,
                                                           name, phase), me)


def plan_arm(plan, run: Path, cand_id: str, phase: str, split: str, cells: list[dict], lib_pkg: Path, l2_on: bool,
             cand_dir: Path | None, fake: bool, cache_name: str | None, timeout_s: float | None, night: int | None,
             deadline: float | None, job_extra: dict | None) -> list[dict]:
    """arm() under a scoring plan. The lane job keeps the arm's FULL cell list (same job id: a restarted round re-adopts
    the job's running lanes) with job key `exclude` = the cells this arm does not run: non-kept cells (R2/R3) and cells
    another arm of the same key already finished (R1, own rows first). An arm whose key another arm claimed first runs
    nothing new: it lets its own running lanes finish (all its cells excluded) and takes that arm's rows (R1). A round
    arm of a D95-voided night is not run under a plan (never scored). Rows of every cell are returned (excluded ones
    marked `excluded`); the scores drop non-kept rows (plan_rows). Record: rounds/<cand>/scoring-plan/<arm>.json."""
    rd = run / "rounds" / cand_id
    name = cache_name or phase
    cache = arm_cache_path(rd, name, plan)
    if cache.exists():
        return json.loads(cache.read_text())
    me, gen = f"{cand_id}/{name}", os.environ.get("JH_GEN", "x")
    kept, dropped = plan.split_kept(cells, split)
    rec: dict = {"arm": me, "phase": phase, "split": split, "night": night, "library": str(lib_pkg),
                 "library_sha8": files_sha(Path(lib_pkg)) if Path(lib_pkg).exists() else None,
                 "cells": len(cells), "kept": len(kept), "not_kept": len(dropped)}
    if phase in ("dev-off", "dev-on", "g0-guard") and night is not None and night in night_void(rd):
        plan.record(rd, name, {**rec, "outcome": "voided night (D95): not run, never scored"})
        event(run, {"event": "scoring-plan", "candidate": cand_id, "arm": name, "outcome": "voided-night"})
        jdump(cache, [])
        return []
    key = plan_key(plan, run, cand_id, split, kept, Path(lib_pkg), l2_on, cand_dir, name, phase)
    rec["r1_key"] = key[:16]
    defining = me in plan.defining
    out_name = f"{name}.fresh" if defining else name   # the list's own evidence is never a score: a fresh pass
    tags = arm_tags(phase, cache_name, night)
    own_state = rd / "shifts" / out_name

    def lanes_run(cs: list[dict], excl: set[str], nm: str) -> list[dict]:
        jx = {**(job_extra or {}), **({"exclude": sorted(excl)} if excl else {})}
        return run_cells(run, cand_id, phase, split, cs, lib_pkg, l2_on, cand_dir, fake, rd / "shifts" / nm,
                         timeout_s if timeout_s is not None else (None if deadline is None else max(60.0, float(deadline) - time.time())),
                         tags, **({"job_extra": jx} if jx else {}))

    c = plan.claim(gen, key, me)
    if c.get("owner") != me:   # R1: another arm scores this key; let my own running lanes finish, then take its rows
        if any(own_state.glob("_lanes*/state.json")):
            lanes_run(cells, {lane_key(x) for x in cells}, out_name)
        rows, owner = plan.wait_rows(gen, key, me)
        if rows is not None:
            rows = [{**r, "cached_from": owner} for r in plan_kept_only(plan, rows, split, cells)]
            jdump(cache, rows)
            plan.record(rd, name, {**rec, "outcome": "cached", "cached_from": owner, "rows": len(rows)})
            event(run, {"event": "scoring-plan", "candidate": cand_id, "arm": name, "outcome": "cached", "cached_from": owner})
            return rows
    # this arm scores the key (it claimed it, or the claim passed to it)
    ok = False
    try:
        donors = {} if defining else plan_donors(plan, run, cand_id, name, Path(lib_pkg), split, night)
        own = {} if defining else _lane_state_rows(own_state)
        take = {k: v for k, v in donors.items() if k not in own}
        excl = {lane_key(x) for x in dropped} | set(take)
        for backend, cs in arm_backends(kept, l2_on, phase):
            event(run, {"event": "arm-started", "candidate": cand_id, "split": split, "phase": phase, "backend": backend,
                        "n": len(cs), "cells": [f"{x['scenario']}#{x['rep']}" for x in cs], **tags})
        t0 = time.time()
        rows = lanes_run(cells, excl, out_name)
        by = {}
        for r in rows:
            k = r.get("cell_key") or lane_key(r)
            if k in take and r.get("excluded"):   # never chosen by outcome: only a cell this job did not run
                d, dn = take[k]
                r = {**d, "cached_from": f"{cand_id}/{dn}"}
            by[k] = r
        rows = plan_kept_only(plan, [by.get(lane_key(x)) or excluded_row(x) for x in cells], split, cells)
        jdump(cache, rows)
        deep_flag_reports(run, cand_id, name, tags, rows)
        wrist_guard_reports(run, cand_id, name, tags, rows)
        kk = {lane_key(x) for x in kept}
        kr = [r for r in rows if (r.get("cell_key") or lane_key(r)) in kk]
        for backend, rs in arm_rows_by_backend(arm_backends(kept, l2_on, phase), kr):
            event(run, {"event": "arm-complete", "candidate": cand_id, "split": split, "phase": phase, "backend": backend,
                        "n": len(rs), "valid": sum(1 for r in rs if r.get("valid")),
                        "success": sum(1 for r in rs if r.get("valid") and r.get("success")),
                        "wall_s": round(time.time() - t0, 1), **tags, **look_counts(rs)})
        from_donor: dict = {}
        for r in kr:
            if r.get("cached_from"):
                from_donor[r["cached_from"]] = from_donor.get(r["cached_from"], 0) + 1
        pre = sum(1 for r in rows if r.get("excluded_with_result"))   # a non-kept cell's result: never in the cache
        plan.record(rd, name, {**rec, "outcome": "scored" + (" (fresh pass: defining arm)" if defining else ""),
                               "scored_here": sum(1 for r in kr if not r.get("cached_from")), "from_donors": from_donor,
                               "excluded_never_run": sum(1 for r in rows if r.get("excluded")
                                                         and not r.get("excluded_with_result")
                                                         and (r.get("cell_key") or lane_key(r)) not in kk),
                               "excluded_with_result": pre, "out_dir": str(rd / "shifts" / out_name)})
        event(run, {"event": "scoring-plan", "candidate": cand_id, "arm": name, "outcome": "scored", "kept": len(kept),
                    "not_kept": len(dropped), "from_donors": sum(from_donor.values())})
        ok = not any(r.get("cutoff") for r in kr)
        return rows
    finally:
        plan.settle(gen, key, me, "done" if ok else "failed", cache if ok else None)


def plan_round_arms(run: Path, rd: Path, cand_id: str, cand_dir: Path, fake: bool, outs: list, keep: list[int]) -> None:
    """Under a scoring plan, a round's dev score reads only plan rows (arms/<name>.plan.json). A kept night whose arm
    has none yet (its round ended before the plan) gets it now through arm() (R1, kept cells; the lane job resumes from
    its pulled results, so only what the plan still needs runs). No plan: nothing."""
    if scoring_plan(run) is None:
        return
    plan = scoring_plan(run)
    nn = len(outs)
    scen = known_scenarios("dev")
    ft_off, ft_on = (FT.dev_off_cells(EXAM), FT.dev_on_cells(EXAM)) if FT.frozen(EXAM) else ([], [])
    cells_off = dev_off_cells(scen, EXAM["reps"]) + ft_off + dyn_dev_cells()   # L13: + dynamics, L2 off only
    cells_on = cells_for("dev", scen, EXAM.get("dev_on_reps", [0])) + ft_on
    lean = on_nights()
    todo = []
    for k in keep:
        sx = "" if k == 0 else f"-n{k}"
        todo.append((f"dev-off{sx}", "dev-off", cells_off, False, k))
        if lean is None or k in lean:
            todo.append((f"dev-on{sx}", "dev-on", cells_on, True, k))
    todo = [t for t in todo if not arm_cache_path(rd, t[0], plan).exists() and outs[t[4]]]
    if not todo:
        return
    plan_preclaim(run, cand_id, [(n, ph, "dev", cs, Path(outs[k]), l2, cand_dir, nightk(k, nn)) for n, ph, cs, l2, k in todo])
    with cf.ThreadPoolExecutor(len(todo)) as ex:
        for f in [ex.submit(arm, run, cand_id, ph, "dev", cs, Path(outs[k]), l2, cand_dir, fake, None if k == 0 else n,
                            night=nightk(k, nn)) for n, ph, cs, l2, k in todo]:
            f.result()


def plan_rows(run: Path, rows: list[dict], split: str) -> list[dict]:
    """Uniform exclusion: a scoring arm's rows without the cells the plan does not keep (and without excluded rows).
    No plan: the rows untouched."""
    plan = scoring_plan(run)
    if plan is None:
        return rows
    return [r for r in plan.filter_rows(rows, split) if not r.get("excluded")]


def deep_flag_reports(run: Path, cand_id: str, name: str, tags: dict, rows: list[dict]) -> None:
    """Exam `deep_contact_audit: "v2"` (the L12 lane rule, stage/deepflag.py): the arm's FLAGGED / INVALID /
    edge-straddle / deep-first-contact / commanded-gripper-torque report beside its rows, and the night's report over
    every experimental arm (run/deep-flags-night<k>.json). Reporting only: never fatal. Nothing without the key."""
    from stage import deepflag as DF  # noqa: PLC0415
    if not DF.on(EXAM):
        return
    try:
        DF.write_arm(run, cand_id, name, tags, rows)
    except Exception as e:  # noqa: BLE001 - reporting only
        print(f"deep-flag report of {name}: {type(e).__name__}: {e}", file=sys.stderr)


def wrist_guard_reports(run: Path, cand_id: str, name: str, tags: dict, rows: list[dict]) -> None:
    """The lab's live wrist guard (stage/wristguard.py): the arm's checked / unchecked / fired counts per robot arm beside
    its rows, and the night's report over every experimental arm (run/wrist-guard-night<k>.json). Reporting only: never
    fatal. Nothing when no row carries the field (a lab tree without the guard)."""
    from stage import wristguard as WGD  # noqa: PLC0415
    try:
        WGD.write_arm(run, cand_id, name, tags, rows)
    except Exception as e:  # noqa: BLE001 - reporting only
        print(f"wrist-guard report of {name}: {type(e).__name__}: {e}", file=sys.stderr)


def look_counts(rows: list[dict]) -> dict:
    """D76 (lineage 4+, exam key `vlm`): a VLM arm's look-skill accounting for its arm-complete event (the dossier and
    STATUS read it): cells with the skill, valid cells where it was loaded, cells that ended invalid because it was not
    there (apparatus: stage/lanes.py LOOK_INVALID), and every attempt that ran without it (retried or final). {} for an
    arm without the skill: its events are exactly as before."""
    look = [r for r in rows if isinstance(r.get("look"), dict)]
    if not look:
        return {}
    from stage import lanes  # noqa: PLC0415
    return {"look_cells": len(look), "look_loaded": sum(1 for r in look if r.get("valid") and r["look"].get("loaded")),
            "look_invalid": sum(1 for r in look if str(r.get("invalid_reason") or "").startswith(lanes.LOOK_INVALID)),
            "look_lost_attempts": sum(int(r.get("look_invalid_attempts") or 0) for r in look)}


def arm_tags(phase: str, cache_name: str | None, night: int | None) -> dict:
    """The optional `arm` / `night` fields of an arm's events (arm-started, arm-complete and every shift-started /
    shift-scored it runs; the console contract section 1). Additive: no other field changes. `arm` is the arm's unique name
    within the candidate (its cache name: dev-off-n1, rehearse-<tag>-old; = phase for a single arm), so the console can
    tell a round's two nights (D27) and a rehearsal's new/old pair apart; `night` (int) only when the round has several
    nights and the arm scores (or rehearses for) night k's library."""
    return {"arm": cache_name or phase, **({"night": int(night)} if night is not None else {})}


def arm_backends(cells: list[dict], l2_on: bool, phase: str | None = None) -> list[tuple[str, list[dict]]]:
    """[(backend, cells)] for an arm's events. Without the exam's `routing` key (lineages 1-2): one group, the exam's
    backend, every cell, so the arm events are exactly as before. With it (lineage 3+, D33) one group per backend its
    cells route to (stage/routing.py, by the real scenario and L2), in first-seen order: the console keys an arm by phase
    AND backend (the console contract 2.4), and the shifts of a routed cell carry backend mujoco, so one arm-started naming
    every cell "isaac" left half the isaac arm never run and the MuJoCo arm with no declared cells (dress-l3, Nov 17).
    `phase`: a rehearsal under night.rehearsal_backend "isaac" (stage/rehearsalroute.py) has no routing, as its job."""
    from stage import rehearsalroute  # noqa: PLC0415

    rt = rehearsalroute.routing_for(EXAM, phase or "")
    if not rt:
        return [(EXAM.get("backend", "isaac"), cells)]
    from stage import routing  # noqa: PLC0415

    groups: dict[str, list[dict]] = {}
    for c in cells:
        b = "isaac" if TL.on(EXAM) and is_dyn_cell(c) else routing.route_scenario(c.get("real_scenario") or c["scenario"],
                                                                                 l2_on, rt)   # L13: dynamics on Isaac
        groups.setdefault(b, []).append(c)
    return list(groups.items()) or [(EXAM.get("backend", "isaac"), [])]


def arm_rows_by_backend(groups: list[tuple[str, list[dict]]], rows: list[dict]) -> list[tuple[str, list[dict]]]:
    """The arm's rows split like its arm-started events: one group = every row (as before); several = each row under the
    group its cell was declared in (by scenario + rep)."""
    if len(groups) <= 1:
        return [(groups[0][0] if groups else EXAM.get("backend", "isaac"), rows)]
    where = {(c["scenario"], int(c["rep"])): b for b, cs in groups for c in cs}
    out: dict[str, list[dict]] = {b: [] for b, _ in groups}
    for r in rows:
        b = where.get((r.get("scenario"), int(r.get("rep") or 0))) or r.get("backend") or groups[0][0]
        out.setdefault(b, []).append(r)
    return list(out.items())


def night_dir(run: Path, cand_id: str, k: int) -> Path:
    """Night k's round dir: the candidate's own for k = 0, a sibling rounds/<cand>.n<k> for the extra independent
    nights (D27). A sibling, not a subdir: run_night finds the lineage's veil map two levels up."""
    return run / "rounds" / (cand_id if k == 0 else f"{cand_id}.n{k}")


def nightk(k: int, n: int) -> int | None:
    """An arm's `night` event field: k when the round has several nights (like dream-started's), else None (absent)."""
    return k if n > 1 else None


def n_nights() -> int:
    """Independent nights per candidate round (exam `nights`, D27; lineage 1: 1). Each night learns from the same day
    log; every dev / guard / held-out cell is scored as the mean over the nights' libraries."""
    n = max(1, int(EXAM.get("nights") or 1))
    if os.environ.get("JH_REHEARSE_NIGHTS"):   # scripts/rehearse.py only (D106: one night); refused outside a rehearsal
        from stage import rehearsecap as RC  # noqa: PLC0415
        n = RC.nights(n)
    return n


def arm_nights(run: Path, cand_id: str) -> int:
    """D122 item 1 (exam `night_counts` {candidate, champion_g0, null}, lineage 11+): independent nights of THIS round's
    arm: the null candidate's round (null_round) gets `null`, generation 0's champion (the run's first round, id g0-*)
    `champion_g0`, every other candidate `candidate`. Without the key: n_nights() for every round, as before."""
    nc = EXAM.get("night_counts")
    if not nc:
        return n_nights()
    which = "null" if null_round(run, cand_id) else ("champion_g0" if cand_id.startswith("g0-") else "candidate")
    try:
        n = int(nc[which])
    except (KeyError, TypeError, ValueError):
        raise SystemExit(f"exam night_counts has no integer {which!r}: {nc!r}") from None
    if n < 1:
        raise SystemExit(f"exam night_counts.{which} = {n}: want >= 1")
    if os.environ.get("JH_REHEARSE_NIGHTS"):   # scripts/rehearse.py only (D106), as n_nights()
        from stage import rehearsecap as RC  # noqa: PLC0415
        n = RC.nights(n)
    return n


def on_nights() -> set[int] | None:
    """D122 item 4 (exam `lean_nights` {on_nights: [0, 1]}, lineage 11+): the night libraries whose help-on (L2-on) dev
    cells run; the others run help-off only, and a row's help-on metrics are the means over the nights that have them.
    None without the key: every night's help-on arm, as before. (The lean profile's known dev repetitions 6 -> 3 is the
    exam's own dev_reps.default: no code.)"""
    ln = EXAM.get("lean_nights")
    if not ln:
        return None
    on = ln.get("on_nights") if isinstance(ln, dict) else None
    if not isinstance(on, list) or not on or any(not isinstance(k, int) or k < 0 for k in on):
        raise SystemExit(f"exam lean_nights.on_nights must be a non-empty list of night indexes: {ln!r}")
    return set(on)


SLOT_POLL_S = float(os.environ.get("JH_NIGHT_SLOT_POLL_S", "30"))


# The operator's devbox rule (overseer, Nov 20): a lineage uses at most ~4 cores / 8 GB of the devbox, so his interactive work
# never starves. Nights run on the devbox in their own 3 GB scopes (night/sandbox.py NIGHT_MEMORY_FLOOR) inside the
# lineage's 8 GB slice: at most 2 nights at once there (2 x 3 GB + the orchestrator); the rest queue (night_slot).
DEVBOX_NIGHTS_MAX = int(os.environ.get("JH_DEVBOX_NIGHTS_MAX") or 2)


def devbox_nights() -> bool:
    """Nights run in the lineage's devbox slice (scripts/lineage.sh sets JH_NIGHT_SLICE), unless they run on a night box
    (JH_NIGHT_REMOTE=1, night/remote.py, docs/operations/remote-nights.md): then the devbox cap does not apply and
    night_cap is the capacity plan's nights_max alone."""
    return bool(os.environ.get("JH_NIGHT_SLICE")) and os.environ.get("JH_NIGHT_REMOTE") != "1"


def night_cap(run: Path) -> int | None:
    """JH_NIGHT_SLOTS (D63, lineage 4+): the most nights that may run at once in this lineage, RUN/capacity.json
    `nights_max` (the capacity plan: planned lanes // the smallest lane pool a night's full rehearsal pass fits in;
    the driver writes it at the lineage's start, an operator may lower or raise it at any time), never above
    DEVBOX_NIGHTS_MAX while nights run on the devbox. None = no cap."""
    try:
        n = int((json.loads((run / "capacity.json").read_text()) or {}).get("nights_max") or 0)
    except (OSError, ValueError, TypeError, AttributeError):
        n = 0
    if devbox_nights():
        return min(n, DEVBOX_NIGHTS_MAX) if n >= 1 else DEVBOX_NIGHTS_MAX
    box = night_box_cap()   # D122 (exam night_slots.per_box): never more nights than the night boxes hold
    if box is not None:
        return min(n, box) if n >= 1 else box
    return n if n >= 1 else None


def night_boxes() -> int:
    """The running arm64 boxes of the night campaign(s) (night/remote.py pick_host's set, without asking them)."""
    from fleet import config as fconfig  # noqa: PLC0415
    from fleet import state as fstate  # noqa: PLC0415
    from night import remote as NR  # noqa: PLC0415
    return sum(1 for rec in ((fstate.load().get("boxes") or {}).values())
               if rec.get("campaign") in NR.campaigns() and rec.get("active", True) and rec.get("state") == "running"
               and rec.get("ip") and fconfig.cpu_arch(rec.get("type")) == "arm64")


def night_box_cap() -> int | None:
    """D122 item 1 (exam `night_slots` {per_box}, lineage 11+; D92: 8 GB per remote night, 6 on a 64 GB night box): with
    remote nights, at most per_box x the running night boxes (at least one box counted, so a lost box queues nights
    instead of stopping them; the devbox fallback keeps its own cap). None without the key or without remote nights."""
    per = (EXAM.get("night_slots") or {}).get("per_box") if isinstance(EXAM.get("night_slots"), dict) else None
    if not per or os.environ.get("JH_NIGHT_REMOTE") != "1":
        return None
    try:
        n = night_boxes()
    except Exception as e:  # noqa: BLE001 - the fleet state unreadable: one box (the cap errs low, never high)
        log(f"night slots: night boxes not countable ({e!r}); counting one")
        n = 1
    return int(per) * max(1, n)


@contextlib.contextmanager
def _slots(run: Path, name: str = "night-slots.json"):
    path = run / name
    with open(str(path) + ".lock", "a") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        try:
            s = json.loads(path.read_text())
        except (OSError, ValueError):
            s = {}
        s.setdefault("running", {})
        s.setdefault("queue", {})
        yield s
        tmp = path.with_name(f"{path.name}.tmp.{os.getpid()}")
        tmp.write_text(json.dumps(s, indent=1, sort_keys=True) + "\n")
        tmp.replace(path)


def _pid_alive(pid) -> bool:
    try:
        os.kill(int(pid), 0)
        return True
    except (OSError, ValueError, TypeError):
        return False


@contextlib.contextmanager
def night_slot(run: Path, cand_id: str, k: int):
    """JH_NIGHT_SLOTS (D63): at most night_cap(run) nights run at once; the rest queue, starved of nothing. The order
    is fixed before any night runs and never depends on a result: every candidate's night 0 before any night 1, then
    the order the nights asked. A queued night is the same night started later (its deadline counts from its own
    start, D42). Without the flag or a cap: nothing (exactly as before)."""
    if not (speed_on("JH_NIGHT_SLOTS") or devbox_nights()) or night_cap(run) is None:   # the devbox cap always applies
        yield
        return
    key, t0, waited = f"{cand_id}#{k}", time.time(), False
    me = {"k": int(k), "ts": t0, "pid": os.getpid(), "tid": threading.get_ident()}
    with _slots(run) as s:
        s["queue"][key] = dict(me)
    try:
        while True:
            try:
                with _slots(run) as s:
                    for part in ("running", "queue"):
                        for x in [x for x, v in s[part].items() if x != key and not _slot_holder_alive(v)]:
                            s[part].pop(x, None)
                    s["queue"].setdefault(key, dict(me))   # never lose our own place (a lost write, a wiped file)
                    cap = night_cap(run) or 10 ** 6
                    first = min(s["queue"].items(), key=lambda kv: (int(kv[1].get("k") or 0), float(kv[1].get("ts") or 0),
                                                                    kv[0]))[0]
                    go = first == key and len(s["running"]) < cap
                    if go:
                        s["queue"].pop(key, None)
                        s["running"][key] = {"k": int(k), "ts": time.time(), "pid": os.getpid(), "tid": me["tid"]}
                    running, cap_now = len(s["running"]), cap
            except OSError as e:   # L14 g1 (Dec 10): a transient ENOSPC killed 3 queued nights here; keep polling
                log(f"night {cand_id} #{k}: night slot file not readable/writable ({e!r}); retrying in {SLOT_POLL_S:.0f} s")
                time.sleep(SLOT_POLL_S)
                continue
            if go:
                break
            if not waited:
                waited = True
                event(run, {"event": "night-queued", "candidate": cand_id, "night": int(k), "nights_running": running,
                            "nights_max": cap_now})
                log(f"night {cand_id} #{k}: queued ({running} of {cap_now} night slots busy)")
            time.sleep(SLOT_POLL_S)
        if waited:
            event(run, {"event": "night-slot", "candidate": cand_id, "night": int(k),
                        "waited_s": round(time.time() - t0, 1)})
        yield
    finally:
        for attempt in range(1, SLOT_RELEASE_TRIES + 1):   # L14 g1: a failed release orphaned its entry and deadlocked
            try:
                with _slots(run) as s:
                    s["running"].pop(key, None)
                    s["queue"].pop(key, None)
                break
            except OSError as e:
                log(f"night {cand_id} #{k}: night slot release failed ({e!r}), try {attempt} of {SLOT_RELEASE_TRIES}")
                if attempt < SLOT_RELEASE_TRIES:
                    time.sleep(min(SLOT_POLL_S, 30.0))


SLOT_RELEASE_TRIES = int(os.environ.get("JH_NIGHT_SLOT_RELEASE_TRIES", "20"))


def _night_result(cand_id: str, k: int, f) -> dict:
    """A night future's result; a night that ended with an exception is logged (with its traceback) the moment it
    ends, before it is re-raised (L14 g1: three nights died with the reason held unread in their futures)."""
    e = f.exception()
    if e is not None:
        import traceback  # noqa: PLC0415
        tb = "".join(traceback.format_exception(type(e), e, e.__traceback__))[-3000:]
        log(f"night {cand_id} #{k}: ended with {type(e).__name__}: {e}\n{tb}")
    return f.result()


def _slot_holder_alive(v: dict) -> bool:
    """A night-slots entry's holder: its process alive and, when the entry is this process's own and names its thread
    (`tid`, L14 g1 fix), that thread still alive. A dead thread's entry in a live process (its release failed) is
    dropped, so it can never hold the head of the queue forever."""
    if not _pid_alive(v.get("pid")):
        return False
    tid = v.get("tid")
    if tid is None or int(v.get("pid") or -1) != os.getpid():
        return True
    return any(t.ident == tid for t in threading.enumerate())


@contextlib.contextmanager
def devbox_fallback_slot(run: Path, cand_id: str, k: int):
    """Remote nights' devbox fallback (overseer, Nov 21): a night rerun on the devbox after its night box was lost or
    unreachable holds one of DEVBOX_NIGHTS_MAX devbox slots (the operator's devbox rule), across this lineage's round
    processes (run/devbox-night-slots.json, its own file: the remote nights' slots are not touched)."""
    key = f"{cand_id}#{k}"
    waited = False
    try:
        while True:
            with _slots(run, "devbox-night-slots.json") as s:
                for part in ("running", "queue"):
                    for x in [x for x, v in s[part].items() if x != key and not _pid_alive(v.get("pid"))]:
                        s[part].pop(x, None)
                go = key in s["running"] or len(s["running"]) < DEVBOX_NIGHTS_MAX
                if go:
                    s["running"][key] = {"k": int(k), "ts": time.time(), "pid": os.getpid()}
            if go:
                break
            if not waited:
                waited = True
                log(f"night {cand_id} #{k}: devbox fallback queued ({DEVBOX_NIGHTS_MAX} devbox slots busy)")
            time.sleep(SLOT_POLL_S)
        yield
    finally:
        with _slots(run, "devbox-night-slots.json") as s:
            s["running"].pop(key, None)
            s["queue"].pop(key, None)


def night_fallback_record(run: Path, cand_id: str, k: int, exc: BaseException) -> None:
    """The event and the change-ledger row of a night rerun on the devbox (measurement-neutral: the lost night never
    finished, so nothing of it is read; the rerun is the same night from scratch with its own deadline, D42)."""
    why = f"{type(exc).__name__}: {exc}"[:300]
    event(run, {"event": "night-fallback", "candidate": cand_id, "night": int(k), "to": "devbox", "reason": why})
    row = {"schemaVersion": 1, "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "side": "teacher",
           "actor": "round", "kind": "operator-rerun", "subject": f"{cand_id} night {k}",
           "summary": f"remote night lost or unreachable; rerun from scratch on the devbox (<= {DEVBOX_NIGHTS_MAX} at once), "
                      f"its own deadline: {why}"}
    if ctx().get("gen") is not None:
        row["generation"] = ctx()["gen"]
    with open(run / "change-ledger.jsonl", "a") as f:
        f.write(json.dumps(row) + "\n")
    log(f"night {cand_id} #{k}: night box failed ({why}); rerun on the devbox")


# jh-tunnel-night (Nov 26): a night box with no route to the model (night/remote.py NoModelRoute: its per-box model check
# failed twice, one tunnel re-make between) is not a lost box: the night waits and tries again on a healthy box (the
# failed box is skipped while another is up), never on the devbox (D92: 3 GB there, <= 2 at once) and never without a
# model. A night whose model never answered is tried again the same way. Both only with JH_NIGHT_REMOTE=1.
NIGHT_ROUTE_TRIES = 3
NIGHT_ROUTE_WAIT_S = float(os.environ.get("JH_NIGHT_ROUTE_WAIT_S") or 600)


def route_failure(exc: BaseException) -> bool:
    """night/remote.py NoModelRoute (a night.remote loaded before it has none: False, the old path)."""
    if not remote_failure(exc):
        return False
    try:
        from night.remote import NoModelRoute  # noqa: PLC0415
    except Exception:  # noqa: BLE001
        return False
    return isinstance(exc, NoModelRoute)


def remote_failure(exc: BaseException) -> bool:
    """A failure of the night box itself (night/remote.py RemoteError, BoxLost included), never Jane's or the rig's."""
    if os.environ.get("JH_NIGHT_REMOTE") != "1":
        return False
    try:
        from night.remote import RemoteError  # noqa: PLC0415
    except Exception:  # noqa: BLE001
        return False
    return isinstance(exc, RemoteError)


def night(run: Path, cand_id: str, cand_dir: Path, lib_in: Path, day_dir: Path, fake: bool, k: int = 0) -> dict:
    rd = run / "rounds" / cand_id
    nd = night_dir(run, cand_id, k)
    done = nd / "night" / "night.json"
    if done.exists():
        return json.loads(done.read_text())
    out_pkg = LIBS / "rounds" / run.name / (cand_id if k == 0 else f"{cand_id}.n{k}")
    if k:
        (nd / "arms").mkdir(parents=True, exist_ok=True)
        if (rd / "arms" / "day.json").exists() and not (nd / "arms" / "day.json").exists():
            shutil.copy2(rd / "arms" / "day.json", nd / "arms" / "day.json")
    nk = {"night": k} if arm_nights(run, cand_id) > 1 else {}
    if fake:
        event(run, {"event": "dream-started", "candidate": cand_id, "round": 1, "library_sha": files_sha(lib_in), **nk})
        if out_pkg.exists():
            shutil.rmtree(out_pkg)
        shutil.copytree(lib_in, out_pkg)
        ships = fake_night_ships(k)
        if ships:   # the fake night "learns" a different amount per harness: a marker file changes the library sha
            (out_pkg / "models" / "night.txt").write_text(f"{cand_id} {files_sha(cand_dir)} night {k}\n")
        res = {"library_out": str(out_pkg), "shipped": ships, "usd": 0.0, "wall_s": 0, "rehearsal": {"wins": 1, "losses": 0}}
        event(run, {"event": "dream-finished", "candidate": cand_id, "round": 1, "library_sha": files_sha(out_pkg),
                    "rehearsal_wins": 1, "rehearsal_losses": 0, "shipped": ships, "usd": 0.0, "wall_s": 0, **nk})
    else:
        from night.run import run_night  # noqa: PLC0415
        tags: dict = {}   # a rehearsal's library snapshot -> its first pass's tag (its repeats' arm names follow it)

        def rehearse_fn(cells: list[dict], library_pkg_dir, baseline_pkg_dir, rerun: int = 0,
                        deadline: float | None = None) -> dict:
            uniq = {}
            for c in cells:   # one job, one cell (the spool dedupes too; a repeated day shift is the same job)
                uniq.setdefault((c["scenario"], int(c["seed"])), c)
            cells = list(uniq.values())
            if rerun:   # lineage 3+ (exam night.rerun_discordant): repeat `rerun` of the discordant cells
                tag = tags.get(str(library_pkg_dir)) or sha8(str(library_pkg_dir), str(time.time()))
                return rehearse_repeat(run, cand_id, cand_dir, cells, Path(library_pkg_dir), Path(baseline_pkg_dir), tag,
                                       rerun, deadline, nk.get("night"))
            from stage import box as B  # noqa: PLC0415
            try:   # the box-side install checks, here first: a library no box would install is refused at once
                B.check_library(Path(library_pkg_dir))
            except ValueError as e:
                from night.spool import SnapshotError  # noqa: PLC0415
                raise SnapshotError(f"the robot would not load this library: {e}") from e
            tag = sha8(str(library_pkg_dir), str(time.time()))
            tags[str(library_pkg_dir)] = tag
            # D42 (exam night.hard_cap): the night's deadline bounds the first pass too, both arms; absent: as before
            dl = {"deadline": deadline} if deadline is not None else {}
            # D122 addendum item 8 (exam gpu_kinds): night k's rehearsal, both legs and the shared baseline cache, on the
            # kind the exam names for night k (the cache key carries the kind); without the key: as before
            gk = GK.rehearsal_kind(EXAM, k)
            gx = {"job_extra": {"gpu_kind": gk}} if gk else {}
            with cf.ThreadPoolExecutor(2) as ex:
                a = ex.submit(arm, run, cand_id, "rehearse", "train", cells, Path(library_pkg_dir), False, cand_dir, False,
                              f"rehearse-{tag}-new", **nk, **dl, **gx)
                base = Path(baseline_pkg_dir)
                # the old leg through the shared baseline cache: the one call basefill makes too (rehearse_old_leg)
                b = ex.submit(rehearse_old_leg, run, cand_id, cand_dir, cells, base, k, f"rehearse-{tag}-old", nk, dl)
                return {"new": a.result(), "old": b.result()}

        recipe = json.loads((cand_dir / "skills/crystallizer/recipe.json").read_text())
        local = night_local(run)   # JH_NIGHT_ISOLATION=local (the single-machine demo); None: the production night

        def one_night(driver: dict | None = None) -> dict:
            if local is not None:   # a fresh LocalIsolation per try; the driver keys of JANE_NIGHT_AGENT
                iso, drv = night_local(run)
                return run_night(round_dir=nd, library_in=lib_in, shift_dirs=[day_dir], harness_dir=cand_dir,
                                 settings=recipe, rehearse_fn=rehearse_fn, library_out=out_pkg,
                                 events_path=run / "events.jsonl", candidate=cand_id,
                                 night=k if arm_nights(run, cand_id) > 1 else None, rule=exam_night_rule(EXAM),
                                 driver={**drv, **(driver or {})}, isolation=iso)
            return run_night(round_dir=nd, library_in=lib_in, shift_dirs=[day_dir], harness_dir=cand_dir, settings=recipe,
                             rehearse_fn=rehearse_fn, library_out=out_pkg, events_path=run / "events.jsonl",
                             candidate=cand_id, night=k if arm_nights(run, cand_id) > 1 else None, rule=exam_night_rule(EXAM),
                             **({"driver": driver} if driver else {}))   # no fallback: the call exactly as before

        def night_or_fallback() -> dict:
            """Remote nights: a lost or unreachable night box -> the same night from scratch on the devbox; a box with no
            route to the model (NoModelRoute) -> wait NIGHT_ROUTE_WAIT_S and try again, at most NIGHT_ROUTE_TRIES."""
            for route_try in range(1, NIGHT_ROUTE_TRIES + 1):
                try:
                    return one_night()
                except Exception as e:  # noqa: BLE001
                    if not remote_failure(e):
                        raise
                    if not route_failure(e):
                        night_fallback_record(run, cand_id, k, e)
                        with devbox_fallback_slot(run, cand_id, k):
                            return one_night({"force_local": True})
                    why = f"{type(e).__name__}: {e}"[:300]
                    event(run, {"event": "night-route-wait", "candidate": cand_id, "night": int(k), "try": route_try,
                                "of": NIGHT_ROUTE_TRIES, "wait_s": NIGHT_ROUTE_WAIT_S, "reason": why})
                    if route_try == NIGHT_ROUTE_TRIES:
                        raise RuntimeError(f"night {cand_id} #{k}: no night box had a route to the model in "
                                           f"{NIGHT_ROUTE_TRIES} tries ({why})") from e
                    log(f"night {cand_id} #{k}: no route to the model on its box ({why}); try {route_try + 1} of "
                        f"{NIGHT_ROUTE_TRIES} in {NIGHT_ROUTE_WAIT_S / 60:.0f} min")
                    time.sleep(NIGHT_ROUTE_WAIT_S)
            raise AssertionError("unreachable")

        remote = os.environ.get("JH_NIGHT_REMOTE") == "1"
        tries = NIGHT_ROUTE_TRIES if remote else 2   # jh-tunnel-night: remote nights get a third, 10 min apart
        with night_slot(run, cand_id, k):   # D63 (JH_NIGHT_SLOTS, lineage 4+); without it: a no-op
            night_preflight()
            for attempt in range(1, tries + 1):
                res = night_or_fallback()
                u = res.get("usage") or {}
                if int(u.get("output") or 0) > 0 and int(u.get("messages") or 0) > 0:
                    break
                if local is not None and local[1].get("night_agent") == "scripted" and int(u.get("messages") or 0) > 0:
                    break   # the scripted night has no model: it ran when its turn is in the stream (0 tokens)
                # the night's model never answered (relay, key or endpoint): an apparatus failure, never a "no change"
                event(run, {"event": "night-failed", "candidate": cand_id, "attempt": attempt,
                            "reason": f"no model output (messages {u.get('messages')}, output tokens {u.get('output')}, errors {u.get('errors')})"})
                if attempt == tries:
                    raise RuntimeError(f"night {cand_id}: the model never answered "
                                       f"{'twice' if tries == 2 else f'{tries} times'}: {u}")
                if remote:   # the next try's per-box model check (night/remote.py night_route) gates Jane's start
                    log(f"night {cand_id}: no model output; try {attempt + 1} of {tries} in "
                        f"{NIGHT_ROUTE_WAIT_S / 60:.0f} min (preflight + the box's own check first)")
                    time.sleep(NIGHT_ROUTE_WAIT_S)
                else:
                    log(f"night {cand_id}: no model output; preflight + one retry")
                night_preflight()
    jdump(done, res)
    return res


def rehearsal_base_key(base: Path, gk: str | None) -> str:
    """The shared baseline cache of a night's rehearsal old leg, run/shared/<key>.json: the start library's files_sha
    and (D122 addendum item 8, exam gpu_kinds) the night's rehearsal kind."""
    return f"rehearse-base-{files_sha(base)}{f'-gpu{gk}' if gk else ''}"


def rehearse_old_leg(run: Path, cand_id: str, cand_dir: Path, cells: list[dict], base: Path, k: int, cache_name: str,
                     nk: dict, dl: dict) -> list[dict]:
    """A rehearsal first pass's old leg: the start library `base` on `cells`, L2 off, split train, phase rehearse, on
    night k's rehearsal kind, through the shared baseline cache (only missing cells run, under its claim / lock).
    round.night's rehearse_fn and basefill both make exactly this call; only the arm's name and `dl` (its deadline)
    differ, and neither reaches a cell's spec."""
    gk = GK.rehearsal_kind(EXAM, k)
    gx = {"job_extra": {"gpu_kind": gk}} if gk else {}
    return arm(run, cand_id, "rehearse", "train", cells, base, False, cand_dir, False, cache_name,
               rehearsal_base_key(base, gk), **nk, **dl, **gx)


# jh-l12-basefill (Hegemon 17:50Z Nov 29; overseer 18:00Z: lanes + basefill, no cap). A lineage-12 night's first pass runs
# the old library from the shared baseline cache; every night after the lineage's first reads it full (the start library
# is pinned), but gen 0's night 0 would run all of it inside its 120-min clock (152 first-pass cells on 108 lanes: does not
# fit; l12-world/nightfit.md). basefill runs that old leg once, right after the day arm and before any night of the round
# starts its clock: the same cells, call and cache, only earlier. Keyed to lineage 12+ by the exam's existing
# era2_step.n (L9 1, L10 2, L11 3, L12 4): no exam key, nothing Jane sees.
BASEFILL_ERA2_STEP = 4


def basefill_on(exam: dict | None = None) -> bool:
    """Lineage 12+ only: the exam is era 2 with era2_step.n >= 4. Lineages 1-11: False (no call, no event, no file)."""
    e = EXAM if exam is None else exam
    s = e.get("era2_step")
    if e.get("era") != 2 or not isinstance(s, dict):
        return False
    try:
        return int(s.get("n")) >= BASEFILL_ERA2_STEP
    except (TypeError, ValueError):
        return False


def night_order_cells(day_dir: Path, round_dir: Path, train_min: int | None = None) -> list[dict]:
    """The night's orders as cells, exactly as night.run builds them: every valid train shift under the day dir
    (veil.logs.build_shiftlogs: load_shift, check_train, result valid), each as night.run._cell (scenario, seed, rep;
    rep from the shift's floor block, else the day arm's row), one per (scenario, seed) as the spool and rehearse_fn
    dedupe them. Reads only; writes no workspace and never touches the lineage's work-order map."""
    from night.run import _cell  # noqa: PLC0415
    from veil import logs as VL  # noqa: PLC0415
    shifts = [s for s in (VL.load_shift(d) for d in VL.shift_dirs([day_dir])) if s is not None]
    for s in shifts:   # the night's own refusal (SplitError), before anything runs
        VL.check_train(s, VL.TRAIN_MIN_DEFAULT if train_min is None else train_min)
    out, seen = [], set()
    for s in sorted((s for s in shifts if s.result.get("valid", True)), key=lambda s: (s.key, str(s.dir))):
        c = _cell({"cell": s.cell}, round_dir)
        k = (str(c["scenario"]), int(c["seed"]))
        if k not in seen:
            seen.add(k)
            out.append(c)
    return out


def basefill(run: Path, cand_id: str, cand_dir: Path, lib_in: Path, day_dir: Path, nn: int) -> list[dict]:
    """Lineage 12+ (basefill_on): before the round's nights start, fill the shared baseline cache of their rehearsal
    old leg (rehearsal_base_key: the round's start library, each night's rehearsal kind) with every one of the nights'
    orders it lacks, through rehearse_old_leg (the call rehearse_fn makes). A no-op when the cache already holds them
    all, and for nights already finished. Never fails the round: a failure is logged (event basefill-failed) and the
    night then runs the missing cells itself, as before. Its clock starts in run_night, after this returns.
    -> one record per rehearsal kind of the pending nights; [] without the key."""
    if not basefill_on():
        return []
    pending = [k for k in range(nn) if not (night_dir(run, cand_id, k) / "night" / "night.json").exists()]
    kinds: dict = {}
    for k in pending:   # one fill per kind (gpu_kinds.rehearsal may map nights to kinds): its first pending night
        kinds.setdefault(GK.rehearsal_kind(EXAM, k), k)
    return [_basefill_one(run, cand_id, cand_dir, lib_in, day_dir, nn, k, gk) for gk, k in kinds.items()]


def _basefill_one(run: Path, cand_id: str, cand_dir: Path, lib_in: Path, day_dir: Path, nn: int, k: int,
                  gk: str | None) -> dict:
    key = rehearsal_base_key(lib_in, gk)
    rec: dict = {"candidate": cand_id, "night": int(k), "cache": key}
    path = run / "shared" / f"{key}.json"

    def cached() -> dict:
        try:
            v = json.loads(path.read_text())
        except (OSError, ValueError):
            return {}
        return v if isinstance(v, dict) else {}
    t0 = time.time()
    try:
        cells = night_order_cells(day_dir, run / "rounds" / cand_id)
        have = cached()
        missing = [c for c in cells if cell_key(c) not in have]
        rec.update(cells=len(cells), missing=len(missing))
        if not missing:
            log(f"round {cand_id}: basefill: {key} already holds the nights' {len(cells)} orders")
            return {**rec, "filled": 0}
        from night.run import night_cap_min  # noqa: PLC0415
        recipe = json.loads((cand_dir / "skills/crystallizer/recipe.json").read_text())
        cap_min = night_cap_min(recipe, exam_night_rule(EXAM))   # run_night's own cap (exam night.cap_min, lineage 13+)
        event(run, {"event": "basefill-started", **rec, "cap_min": cap_min})
        log(f"round {cand_id}: basefill: {len(missing)} of {len(cells)} orders' old leg into {key} before the nights")
        # bounded like a night's old leg: at most one night cap; a cut or missing row stays out of the cache
        rehearse_old_leg(run, cand_id, cand_dir, cells, lib_in, k, "basefill" + (f"-gpu{gk}" if gk else ""),
                         {"night": int(k)} if nn > 1 else {}, {"deadline": time.time() + 60 * cap_min})
        left = [c for c in cells if cell_key(c) not in cached()]
        out = {**rec, "filled": len(missing) - len(left), "left": len(left), "wall_s": round(time.time() - t0, 1)}
        event(run, {"event": "basefill-finished", **out})
        log(f"round {cand_id}: basefill: {out['filled']} filled, {len(left)} left for the nights, {out['wall_s']:.0f} s")
        return out
    except Exception as e:  # noqa: BLE001 - never the round's failure: the night runs what is missing, as before
        why = f"{type(e).__name__}: {e}"[:300]
        event(run, {"event": "basefill-failed", **rec, "reason": why, "wall_s": round(time.time() - t0, 1)})
        log(f"round {cand_id}: basefill failed ({why}); the nights run the missing old-leg cells themselves")
        return {**rec, "failed": why}


def fake_night_ships(k: int) -> bool:
    """--fake only: does the stand-in night k ship? JH_FAKE_NIGHT_SHIP unset: every night ships (as before); else a
    comma list of the night indices that ship ("" = none, "1" = only night 1), so a smoke can exercise the rounds whose
    nights kept their library (D28, D64)."""
    v = os.environ.get("JH_FAKE_NIGHT_SHIP")
    if v is None:
        return True
    return int(k) in {int(x) for x in v.split(",") if x.strip()}


def exam_night_rule(exam: dict) -> dict | None:
    """The exam's `night` key (lineage 3+, D34), e.g. {"rerun_discordant": 2, "ship_floor": 2}: every rehearsal repeats
    its discordant orders on both libraries and the night ships only at majority wins - losses >= the floor. None
    (lineages 1-2, no key): the old rule, byte for byte. night.run.night_rule validates it."""
    return dict(exam["night"]) if exam.get("night") else None


def rehearse_repeat(run: Path, cand_id: str, cand_dir: Path, cells: list[dict], lib: Path, base: Path, tag: str, i: int,
                    deadline: float | None, night_k: int | None = None) -> dict:
    """Lineage 3+: repeat i of a rehearsal's discordant cells on BOTH libraries as fresh shifts (the same seeds; the
    baseline too, never from the shared cache run/shared/rehearse-base-*). Arm names rehearse-<tag>-{new,old}-r<i> give
    every repeat its own out dir and so its own lane-job id (and stay out of the diagnostics' rehearse-*-new.json
    glob). Each job is bounded by the night's deadline (lanes `timeout_s`: unfinished cells end invalid = missing)."""
    timeout_s = None if deadline is None else max(60.0, float(deadline) - time.time())
    gk = GK.rehearsal_kind(EXAM, night_k)   # D122 addendum item 8: the night's kind (None without the key)
    gx = {"job_extra": {"gpu_kind": gk}} if gk else {}
    with cf.ThreadPoolExecutor(2) as ex:
        a = ex.submit(arm, run, cand_id, "rehearse", "train", cells, lib, False, cand_dir, False,
                      f"rehearse-{tag}-new-r{i}", None, timeout_s, night_k, **gx)
        b = ex.submit(arm, run, cand_id, "rehearse", "train", cells, base, False, cand_dir, False,
                      f"rehearse-{tag}-old-r{i}", None, timeout_s, night_k, **gx)
        return {"new": a.result(), "old": b.result()}


def night_preflight() -> None:
    """One real call with the night's gateway key, endpoint and model (Anthropic messages, as Jane's phi uses it):
    text and billed tokens, or the night does not start.

    JANE_LLM_API set or JH_NIGHT_ISOLATION=local (the single-machine demo): the call goes through floor.llm to the
    JANE_LLM_* endpoint (docs/reference/llm-config.md) and needs text only (a local server bills nothing: usd 0 or
    unknown is fine); a scripted night (JANE_NIGHT_AGENT=scripted) makes no model call and skips it."""
    from floor import llm as L  # noqa: PLC0415
    from night import run as NR  # noqa: PLC0415

    if L.active() or NR.local_isolation_on():
        if NR.local_isolation_on() and NR.night_agent_kind() == "scripted":
            log("night preflight skipped (scripted night: no model)")
            return
        res = L.check()
        if not res["ok"]:
            raise RuntimeError(f"night preflight failed ({res['api']} {res['model']}): text={res['text']} "
                               f"error={res['error']}")
        log(f"night preflight ok ({res['api']} {res['model']}, usd {res['usd']})")
        return
    from night.run import gateway_key  # noqa: PLC0415
    from veil import canary as C  # noqa: PLC0415

    r = C.messages_call(gateway_key(), "You are a lab assistant answering a connectivity check.",
                        [{"type": "text", "text": "Reply with the single word: ready"}], max_tokens=2000, timeout=120)
    if not C.text_of(r) or C.usd(r.get("usage") or {}) <= 0:
        raise RuntimeError(f"night preflight failed: text={bool(C.text_of(r))} usage={r.get('usage')}")
    log(f"night preflight ok (${C.usd(r.get('usage') or {})})")


def night_local(run: Path):
    """JH_NIGHT_ISOLATION=local: (LocalIsolation, run_night driver keys) for the night agent JANE_NIGHT_AGENT names
    (night.run.local_night; the lab tree on the library's import path, the night dirs under JH_FLOOR_ROOT, else
    <run>/night-floor). Unset: None (the production night). JANE_NIGHT_AGENT=builtin|pi|scripted without local
    isolation is refused: those agents run only outside the sandbox."""
    from night import run as NR  # noqa: PLC0415

    kind = NR.night_agent_kind()
    if not NR.local_isolation_on():
        if kind != "phi":
            raise RuntimeError(f"JANE_NIGHT_AGENT={kind} needs JH_NIGHT_ISOLATION=local")
        return None
    floor = Path(os.environ.get("JH_FLOOR_ROOT") or (run / "night-floor"))
    return NR.local_night(floor, LAB if LAB.is_dir() else None)


# ---------------------------------------------------------------------------------------------------- no change (D28)
NIGHT_ONLY = ("skills/crystallizer/",)   # the crystallizer skill + recipe act only in Jane's night
CAND_META = ("candidate.json",)          # the core's own record of the candidate (id, label, rationale)


def scored_files(d: Path) -> dict[str, str]:
    """Every harness file a dev / guard / held-out shift can read (all but the night-only domains), path -> sha256."""
    out = {}
    for p in sorted(x for x in Path(d).rglob("*") if x.is_file() and "__pycache__" not in x.parts):
        rel = str(p.relative_to(d))
        if rel in CAND_META or rel.startswith(NIGHT_ONLY):
            continue
        out[rel] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


def no_change(run: Path, cand_id: str, cand_dir: Path, libs: list[Path]) -> dict | None:
    """A candidate whose nights all kept the champion's library and whose every scored file equals the champion's is the
    champion in every scored domain: its dev / guard can only measure noise, and a noise pass would adopt a night-side
    change that produced nothing. -> the D28 ruling, or None (measure it)."""
    sp = run / "state.json"
    if not sp.exists():
        return None
    ch = json.loads(sp.read_text()).get("champion") or {}
    if not ch.get("id") or ch["id"] == cand_id or not ch.get("dir"):
        return None
    crj = run / "rounds" / ch["id"] / "round.json"
    if not crj.exists():
        return None
    cr = json.loads(crj.read_text())
    ch_libs = sorted(files_sha(Path(x)) for x in (cr.get("library_outs") or [cr.get("library_out")]) if x and Path(x).exists())
    my_libs = sorted(files_sha(Path(x)) for x in libs if Path(x).exists())
    if not ch_libs or len(my_libs) != len(libs) or my_libs != ch_libs:
        return None
    if scored_files(cand_dir) != scored_files(Path(ch["dir"])):
        return None
    return {"reason": "no change: every night kept the champion's library and every scored file equals the champion's; "
                      "dev / guard would measure only noise (not measured, not falsified)",
            "champion": ch["id"], "libraries": my_libs, "rule": "D28"}


def no_change_marker(run: Path, rd: Path, cand_id: str, cand_dir: Path, libs: list[Path]) -> dict | None:
    """rounds/<cand>/no-change.json: written once, with an event and a change-ledger row; the pack's screen drops the
    candidate (the core records it as screened out) and the dossier lists it as not measured."""
    p = rd / "no-change.json"
    if p.exists():
        return json.loads(p.read_text())
    if null_round(run, cand_id):   # D122: the null candidate is the champion's files by design: always measured
        return None
    nc = no_change(run, cand_id, cand_dir, libs)
    if nc is None:
        return None
    nc["ts"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    jdump(p, nc)
    event(run, {"event": "candidate-no-change", "candidate": cand_id, "champion": nc["champion"], "reason": nc["reason"],
                "libraries": nc["libraries"]})
    row = {"schemaVersion": 1, "ts": nc["ts"], "side": "student", "actor": "hegemon", "kind": "candidate-screened-out",
           "subject": cand_id, "summary": f"{cand_id} not measured: {nc['reason']} (D28)"}
    if ctx().get("gen") is not None:
        row["generation"] = ctx()["gen"]
    with open(run / "change-ledger.jsonl", "a") as f:
        f.write(json.dumps(row) + "\n")
    log(f"round {cand_id}: {nc['reason']}")
    return nc


def no_change_rows(rows: list[dict], scenarios: list[str], reps: int, tag: str, nc: dict, overhead_usd: float) -> list[dict]:
    """Every dev run invalid with the D28 reason (spend kept), one per cell (the dev L2-off cells: per-scenario reps
    with the exam's `dev_reps`), so the core can never score it."""
    if not rows:
        pairs = [(s, r) for s in scenarios for r in range(dev_reps_of(s) if EXAM.get("dev_reps") or FT.tid_of(s) else reps)]
        n = max(1, len(pairs))
        rows = [{"scenarioId": s, "rep": r, "runId": f"{tag}:{s}#{r}", "score": 0.0, "valid": False,
                 "metrics": {"usd": round(overhead_usd / n, 4)}} for s, r in pairs]
    return [{**r, "valid": False, "score": 0.0, "metrics": {**(r.get("metrics") or {}), "invalid_reason": nc["reason"]}}
            for r in rows]


def do_round(run: Path, cand_id: str, cand_dir: Path, fake: bool) -> dict:
    if not fake:   # overseer, Nov 19: exam conformance, once per generation (stage/conformance.py; lineage 4+); a
        from stage import conformance as CF  # noqa: PLC0415 - mismatch raises: the round fails closed
        CF.gate(run, int(os.environ["JH_GEN"]) if os.environ.get("JH_GEN", "").isdigit() else None, log=log, event=event)
    stop_nights = stop_after_nights(run)   # R2-FA4-A2 (rehearsal only): refused here, before the day, outside a rehearsal
    rd = run / "rounds" / cand_id
    rd.mkdir(parents=True, exist_ok=True)
    rj = rd / "round.json"
    state = json.loads(rj.read_text()) if rj.exists() else {"cand": cand_id, "cand_dir": str(cand_dir), "phases": {}}
    lib_in = base_library() if not fake else _fake_base()
    start = round_start_library(run, rd, rj, state, cand_id, cand_dir)   # D78; None: the seed library, as before
    if start is not None:   # the day, the nights (library_in and their rehearsal baseline) and every dev arm start here
        lib_in = start[1]
    state["library_in"] = str(lib_in)
    jdump(rj, state)
    skills = skill_phase(run, cand_id, cand_dir, fake)   # D59/D61/D62: {} for every round without a learned skill
    skill_usd = round(sum(float(r.get("usd") or 0) for r in skills.values()), 4)
    if skills:
        state["skills"] = {n: {k: r.get(k) for k in ("ok", "cached", "ckpt_sha256", "usd", "gpu_min", "box", "why")}
                           for n, r in skills.items()}
        jdump(rj, state)
        bad = {n: r.get("why") for n, r in skills.items() if not r.get("ok")}
        if bad:   # invalid: no day, night or dev; pack.ts screens it out (<skill>-invalid.json)
            why = "; ".join(f"{n}: {w}" for n, w in sorted(bad.items()))
            state.update(skills_invalid=why, overhead_usd=skill_usd, done=True)
            jdump(rj, state)
            log(f"round {cand_id}: invalid (learned skill not trained: {why})")
            return state
    t_round = time.time()
    timing_event(run, "stage-started", "round", cand_id)
    log(f"round {cand_id}: day")
    t0 = time.time()
    timing_event(run, "stage-started", "day", cand_id)
    day = arm(run, cand_id, "day", "train", train_cells(), lib_in, True, cand_dir, fake,
              shared=f"day-{day_key(cand_dir, lib_in, {n: r['ckpt_sha256'] for n, r in skills.items() if r.get('ckpt_sha256')}, start[0] if start else None, cand_id if null_round(run, cand_id) else None)}")
    timing_event(run, "stage-finished", "day", cand_id, wall_s=round(time.time() - t0, 1))
    state["phases"]["day"] = {"n": len(day), "valid": sum(r["valid"] for r in day), "usd": round(sum(r.get("usd") or 0 for r in day), 2)}
    jdump(rj, state)
    nn = arm_nights(run, cand_id)   # D122: per arm with exam night_counts; else n_nights() as before
    if not fake:   # jh-l12-basefill (lineage 12+): the nights' old leg into the shared cache before any night clock
        basefill(run, cand_id, cand_dir, lib_in, rd / "shifts" / "day", nn)
    log(f"round {cand_id}: night" + (f" x{nn} (independent, same day log)" if nn > 1 else ""))
    if stop_nights:   # scripts/rehearse.py --stop-after-nights only (R2-FA4-A2): no dev / guard arm, no gen 1
        return _nights_then_stop(run, rd, rj, state, cand_id, cand_dir, lib_in, fake, nn, t_round)
    if speed_on("JH_DEV_PER_NIGHT") or speed_on("JH_DEV_SPECULATE") or guard_prefetch(rd, cand_id):   # D63/D64, L4+
        return _nights_and_dev(run, rd, rj, state, cand_id, cand_dir, lib_in, fake, nn, day, skill_usd, t_round)
    t0 = time.time()
    timing_event(run, "stage-started", "nights", cand_id, nights=nn)
    with cf.ThreadPoolExecutor(nn) as ex:
        futs = [ex.submit(night, run, cand_id, cand_dir, lib_in, rd / "shifts" / "day", fake, k) for k in range(nn)]
        nress = [_night_result(cand_id, k, f) for k, f in enumerate(futs)]
    timing_event(run, "stage-finished", "nights", cand_id, nights=nn, wall_s=round(time.time() - t0, 1))
    libs = [Path(n["library_out"]) for n in nress]
    state["library_out"] = str(libs[0])
    state["library_outs"] = [str(x) for x in libs]
    state["night"] = {k: nress[0].get(k) for k in ("shipped", "usd", "wall_s", "rehearsal")}
    state["nights"] = [{k: n.get(k) for k in ("shipped", "usd", "wall_s", "rehearsal")} for n in nress]
    jdump(rj, state)
    nc = no_change_marker(run, rd, cand_id, cand_dir, libs)
    if nc:   # D28: the champion in every scored domain; no dev
        state["no_change"] = nc
        state["overhead_usd"] = round(sum(r.get("usd") or 0 for r in day) + sum(float(n.get("usd") or 0) for n in nress) + skill_usd, 4)
        state["done"] = True
        jdump(rj, state)
        log(f"round {cand_id}: done (no change: dev not run)")
        timing_event(run, "stage-finished", "round", cand_id, wall_s=round(time.time() - t_round, 1), outcome="no-change")
        return state
    log(f"round {cand_id}: dev L2 off + L2 on" + (f" for each of {nn} libraries" if nn > 1 else ""))
    scen = known_scenarios("dev")
    # lineage 3+ (D44): the first-time-dev cells (cold: never in a day shift, a night or a rehearsal) join the dev arms
    ft_off, ft_on = (FT.dev_off_cells(EXAM), FT.dev_on_cells(EXAM)) if FT.frozen(EXAM) else ([], [])
    t0 = time.time()
    timing_event(run, "stage-started", "dev", cand_id, nights=nn)
    with cf.ThreadPoolExecutor(2 * nn) as ex:
        offs = [ex.submit(arm, run, cand_id, "dev-off", "dev", dev_off_cells(scen, EXAM["reps"]) + ft_off + dyn_dev_cells(),
                          lib, False, cand_dir, fake, None if k == 0 else f"dev-off-n{k}", night=nightk(k, nn)) for k, lib in enumerate(libs)]
        lean = on_nights()   # D122 item 4 (exam lean_nights): help-on only on these nights; None: every night
        ons = [ex.submit(arm, run, cand_id, "dev-on", "dev", cells_for("dev", scen, EXAM.get("dev_on_reps", [0])) + ft_on, lib,
                         True, cand_dir, fake, None if k == 0 else f"dev-on-n{k}", night=nightk(k, nn))
               for k, lib in enumerate(libs) if lean is None or k in lean]
        off_rows = [r for f in offs for r in f.result()]
        on_rows = [r for f in ons for r in f.result()]
    timing_event(run, "stage-finished", "dev", cand_id, nights=nn, wall_s=round(time.time() - t0, 1))
    state["phases"]["dev-off"] = {"n": len(off_rows), "valid": sum(r["valid"] for r in off_rows)}
    state["phases"]["dev-on"] = {"n": len(on_rows), "valid": sum(r["valid"] for r in on_rows)}
    state["overhead_usd"] = round(sum(r.get("usd") or 0 for r in day) + sum(float(n.get("usd") or 0) for n in nress) + skill_usd, 4)
    state["done"] = True
    jdump(rj, state)
    log(f"round {cand_id}: done")
    timing_event(run, "stage-finished", "round", cand_id, wall_s=round(time.time() - t_round, 1), outcome="ok")
    return state


def stop_after_nights(run: Path) -> bool:
    """JH_REHEARSE_STOP_AFTER_NIGHTS=1 (scripts/rehearse.py --stop-after-nights, R2-FA4-A2): refused outside a rehearsal
    (stage/rehearsecap.py guard); unset: False, the round exactly as before."""
    if not os.environ.get("JH_REHEARSE_STOP_AFTER_NIGHTS"):
        return False
    from stage import rehearsecap as RC  # noqa: PLC0415
    return RC.stop_after_nights(run)


def _nights_then_stop(run: Path, rd: Path, rj: Path, state: dict, cand_id: str, cand_dir: Path, lib_in: Path,
                      fake: bool, nn: int, t_round: float) -> None:
    """R2-FA4-A2 (Gate 5 rehearsal scope): the round's nights exactly as do_round's own nights call them (the same
    `night` call for k = 0..nn-1, in parallel, on the same day log and library_in; each night's in-night rehearsals run
    inside `night`), then stop BEFORE any dev / guard arm: no early dev (JH_DEV_PER_NIGHT), no speculative pair
    (JH_DEV_SPECULATE), no gen-0 guard (JH_GUARD_WITH_DEV), no D28 marker. rounds/<cand>/stopped-after-nights.json and
    a `rehearse-stopped-after-nights` event record it; the process exits with RC.STOP_AFTER_NIGHTS_RC, so the core's
    g0-dev evaluate fails, no state.json is written and gen 1 is never drafted."""
    from stage import rehearsecap as RC  # noqa: PLC0415
    t0 = time.time()
    timing_event(run, "stage-started", "nights", cand_id, nights=nn)
    with cf.ThreadPoolExecutor(nn) as ex:
        futs = [ex.submit(night, run, cand_id, cand_dir, lib_in, rd / "shifts" / "day", fake, k) for k in range(nn)]
        nress = [_night_result(cand_id, k, f) for k, f in enumerate(futs)]
    timing_event(run, "stage-finished", "nights", cand_id, nights=nn, wall_s=round(time.time() - t0, 1))
    libs = [Path(n["library_out"]) for n in nress]
    state["library_out"] = str(libs[0])
    state["library_outs"] = [str(x) for x in libs]
    state["night"] = {k: nress[0].get(k) for k in ("shipped", "usd", "wall_s", "rehearsal")}
    state["nights"] = [{k: n.get(k) for k in ("shipped", "usd", "wall_s", "rehearsal")} for n in nress]
    rec = {"ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "candidate": cand_id, "nights": nn,
           "night_dirs": [str(night_dir(run, cand_id, k) / "night") for k in range(nn)],
           "library_outs": [str(x) for x in libs], "exit": RC.STOP_AFTER_NIGHTS_RC,
           "rule": "R2-FA4-A2: day + nights only; no dev / guard arm, no gen-1 draft (JH_REHEARSE_STOP_AFTER_NIGHTS)"}
    state["stopped_after_nights"] = rec
    jdump(rj, state)
    jdump(rd / RC.STOP_MARKER, rec)
    event(run, {"event": "rehearse-stopped-after-nights", "candidate": cand_id, "nights": nn})
    timing_event(run, "stage-finished", "round", cand_id, wall_s=round(time.time() - t_round, 1),
                 outcome="stopped-after-nights")
    log(f"round {cand_id}: stopped after {nn} night(s) (--stop-after-nights): no dev / guard arm")
    raise SystemExit(RC.STOP_AFTER_NIGHTS_RC)


def d28_settled(run: Path, cand_id: str, cand_dir: Path, lib: Path) -> bool:
    """D63: True when no_change() can only answer None (measure the candidate) whatever its OTHER nights ship, given
    that one night produced `lib`: no champion to equal yet (gen 0), the candidate is the champion, a scored file
    differs from the champion's, or this night's library is none of the champion's. The champion, its round and the
    candidate's files cannot change during a round, so the D28 ruling at the end of the nights is already known."""
    if (run / "rounds" / cand_id / "no-change.json").exists():
        return False
    if null_round(run, cand_id):   # D122: never "no change"
        return True
    sp = run / "state.json"
    if not sp.exists():
        return True
    ch = json.loads(sp.read_text()).get("champion") or {}
    if not ch.get("id") or ch["id"] == cand_id or not ch.get("dir"):
        return True
    crj = run / "rounds" / ch["id"] / "round.json"
    if not crj.exists():
        return True
    cr = json.loads(crj.read_text())
    ch_libs = [files_sha(Path(x)) for x in (cr.get("library_outs") or [cr.get("library_out")]) if x and Path(x).exists()]
    if not ch_libs or not Path(lib).exists():
        return True
    if scored_files(cand_dir) != scored_files(Path(ch["dir"])):
        return True
    return files_sha(Path(lib)) not in ch_libs


def guard_prefetch(rd: Path, cand_id: str) -> dict | None:
    """JH_GUARD_WITH_DEV (D63, lineage 4+): gen 0's guard request, written by the pack (pack.ts) next to the seed's
    round as rounds/<seed>/g0-guard.scenarios.json = exactly the request the core makes after the dev arm (the exam's
    guard scenarios and reps). None without the flag, for any other candidate, or before the pack wrote it."""
    if not speed_on("JH_GUARD_WITH_DEV") or not cand_id.startswith("g0-"):
        return None
    p = rd / "g0-guard.scenarios.json"
    try:
        spec = json.loads(p.read_text())
        return {"scenarios": list(spec["scenarios"]), "reps": int(spec["reps"])}
    except (OSError, ValueError, KeyError, TypeError):
        return None


def guard_cells(scenarios: list[str], reps: int) -> list[dict]:
    """The guard arm's cells for a request (scenarios x reps; graduated tasks at the exam's guard reps; L13 dynamics
    scenarios on the kit's guard page, stage/dyncells.py)."""
    if TL.on(EXAM) and any(TL.is_dyn(s, EXAM) for s in scenarios):
        st = [s for s in scenarios if not TL.is_dyn(s, EXAM)]
        return (guard_cells(st, reps) if st else []) + dyn_cells("guard", [s for s in scenarios if TL.is_dyn(s, EXAM)],
                                                                 EXAM, list(range(reps)))
    cells = cells_for("guard", scenarios, list(range(reps)))
    if any(FT.tid_of(s) for s in scenarios):   # graduated tasks: the exam's guard reps
        cells = [c for s in scenarios for c in (FT.graduated_cells(EXAM, "guard", [s], lambda _s: reps) if FT.tid_of(s)
                                                else cells_for("guard", [s], list(range(reps))))]
    return cells


def cells_sig(cells: list[dict]) -> list[str]:
    return [f"{c['scenario']}#{int(c['rep'])}#{int(c['seed'])}" for c in cells]


# ---------------------------------------------------------------------------------------------------- D64 speculative dev
SPEC_OFF, SPEC_ON = "spec-dev-off", "spec-dev-on"
SPEC_STOP_WAIT_S = float(os.environ.get("JH_SPEC_STOP_WAIT_S", "900"))
SPEC_WATCH_S = float(os.environ.get("JH_SPEC_WATCH_S", "30"))   # Nov 20: how often the pair reads the nights' rehearsals


def _iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _now() -> float:   # the speculation's clock (tests move it across midnight)
    return time.time()


def _utc_day(t: float) -> str:
    return time.strftime("%Y-%m-%d", time.gmtime(t))


class Speculation:
    """JH_DEV_SPECULATE (D64, lineage 4+; scripts/lineage.sh sets it for N >= 4). A night that does not ship leaves
    library_out = library_in, so the dev pair (dev-off + dev-on) that scores it could have run while the nights ran: the
    same cells, seeds, reps, library files, harness, exam keys, routing and phase. One such pair per candidate starts
    with the nights, on library_in, as arms spec-dev-off / spec-dev-on, at the lowest lane priority (stage/lanes.py:
    one cell per lane, never while any other job of its backend waits for a lane, never an autoscale request; a
    started cell runs to its end).

    The first night to finish with library_out's files_sha = library_in's adopts the pair, once (rounds/<cand>/spec/
    spec.json); when that night's dev would start, the pair's promote file lifts it to an ordinary arm and its caches
    are MOVED to the night's names (dev-off[-nK].json, dev-on[-nK].json): read where that night's own pair would be
    read, and counted once in spend. Every other night runs its own pair, as before (each night's arm is its own
    realization; D27 averages them). When no night can use it (every night shipped, D28 screened the candidate: its
    nights all kept library_in and it equals the champion, or the round failed) its cancel file stops it (lanes
    stopped, nothing read), its caches are kept as
    `<arm>.discarded-<ts>.json` (their realtime spend still counts) and the wasted lane-minutes are recorded
    (dev-speculate event, spec.json).

    The one input that depends on wall time: an L2-on cell's Jane realtime prompt carries the box's real date
    (floor/realtime.py shift_clock; boxes run UTC). Until Nov 20 the dev-on pair was used only when its first start, its
    last row and the adopting night's end fell on one UTC date, else that night re-ran its own dev-on. That gate was
    stricter than any other arm's: the night's own dev-on (the arm it replaces), every other dev arm and the champion's
    paired arms cross midnight or run on other dates ungated. Lineage 4 gen 2 re-ran two speculative dev-on arms for it.
    Since Nov 20 (overseer: an apparatus fix, the D64 note) the pair is keyed on the round: a speculative arm of this
    round's candidate on library_in is used whatever UTC dates it spans; the dates are recorded (spec.json
    dev_on_days, the round log)."""

    def __init__(self, run: Path, rd: Path, cand_id: str, cand_dir: Path, lib_in: Path, fake: bool,
                 cells_off: list[dict], cells_on: list[dict], nn: int):
        self.run, self.rd, self.cand_id, self.cand_dir, self.fake, self.nn = run, rd, cand_id, cand_dir, fake, nn
        self.lib_in, self.cells_off, self.cells_on = lib_in, cells_off, cells_on
        self.lib_sha = files_sha(lib_in)
        self.d = rd / "spec"
        self.state_p = self.d / "spec.json"
        self.promote_p, self.cancel_p = self.d / "promote", self.d / "cancel"
        st = self.read()
        self.night: int | None = int(st["night"]) if st.get("state") == "assigned" else None
        self.night_end = float(st.get("night_end_ts") or 0) or None
        try:
            self.t0: float | None = float((self.d / "t0").read_text())
        except (OSError, ValueError):
            self.t0 = None
        self.closed = st.get("state") == "discarded" or (self.night is None and self.cancel_p.exists())
        self.off = self.on = None
        self._lock = threading.RLock()   # offer / discard / the margin watcher
        self._ev_off: int | None = None  # the watcher's read offset in events.jsonl (None: not started)
        self._margins: dict[int, dict] = {}

    def read(self) -> dict:
        try:
            return json.loads(self.state_p.read_text())
        except (OSError, ValueError):
            return {}

    @staticmethod
    def names(k: int) -> tuple[str, str]:
        return ("dev-off", "dev-on") if k == 0 else (f"dev-off-n{k}", f"dev-on-n{k}")

    def _ev(self, state: str, **kw) -> None:
        event(self.run, {"event": "dev-speculate", "candidate": self.cand_id, "state": state,
                         "library_sha": self.lib_sha, **kw})

    @classmethod
    def start(cls, run: Path, rd: Path, cand_id: str, cand_dir: Path, lib_in: Path, fake: bool, ex,
              cells_off: list[dict], cells_on: list[dict], nn: int) -> Speculation | None:
        if not speed_on("JH_DEV_SPECULATE"):
            return None
        sp = cls(run, rd, cand_id, cand_dir, lib_in, fake, cells_off, cells_on, nn)
        if sp.closed:   # discarded by an earlier process of this round: never started again
            sp._tidy()
            return None
        sp.d.mkdir(parents=True, exist_ok=True)
        if sp.t0 is None:   # the first start of this round's pair (kept across restarts): the date check's start
            sp.t0 = _now()
            (sp.d / "t0").write_text(f"{sp.t0:.3f}\n")
        extra = {"speculative": {"promote_file": str(sp.promote_p), "cancel_file": str(sp.cancel_p)}}
        moved = sp.names(sp.night) if sp.night is not None else (None, None)
        if not (moved[0] and sp._cache(moved[0]).exists()):   # a scoring plan: the night's plan cache (review M3)
            sp.off = ex.submit(arm, run, cand_id, "dev-off", "dev", cells_off, lib_in, False, cand_dir, fake, SPEC_OFF,
                               job_extra=extra)
        if not (moved[1] and sp._cache(moved[1]).exists()):
            sp.on = ex.submit(arm, run, cand_id, "dev-on", "dev", cells_on, lib_in, True, cand_dir, fake, SPEC_ON,
                              job_extra=extra)
        if sp.night is None:
            sp._ev("started", cells_off=len(cells_off), cells_on=len(cells_on),
                   d28_settled=d28_settled(run, cand_id, cand_dir, lib_in))
            log(f"round {cand_id}: speculative dev pair on library_in {sp.lib_sha} ({len(cells_off)} + {len(cells_on)} "
                "cells, lowest lane priority)")
        if sp.night is None and os.environ.get("JH_SPEC_MARGIN_STOP", "1") != "0":   # Nov 20: stop once every night
            sp.watch_from_now()                                                       # shows its ship margin
            threading.Thread(target=sp._watch, name=f"spec-watch-{cand_id}", daemon=True).start()
        return sp

    # ------------------------------------------------------------ Nov 20: stop early when every night will ship
    def watch_from_now(self) -> None:
        """Start reading the nights' rehearsal results from the current end of events.jsonl (earlier lines belong to
        an earlier process of this round, whose nights may be re-run)."""
        try:
            self._ev_off = (self.run / "events.jsonl").stat().st_size
        except OSError:
            self._ev_off = 0

    def check_margins(self) -> bool:
        """Overseer, Nov 20 (measurement-neutral, no exam key): the pair is useful only if some night ends with
        library_in unchanged. Once EVERY night's latest finished rehearsal already passes that night's own ship test
        (wins - losses >= its ship floor, D34, and the D43 defer gate not failed), each night is about to ship a new
        library, so the pair is stopped and discarded unread. A night that then keeps library_in after all runs its
        own dev pair, as without speculation. -> True when it stopped the pair."""
        if self.closed or self.night is not None or self._ev_off is None:
            return False
        p = self.run / "events.jsonl"
        try:
            with open(p, "rb") as f:
                f.seek(self._ev_off)
                chunk = f.read()
        except OSError:
            return False
        end = chunk.rfind(b"\n")
        if end < 0:
            return False
        self._ev_off += end + 1
        tag = f'"candidate": "{self.cand_id}"'.encode()
        for raw in chunk[:end].split(b"\n"):
            if b'"rehearsal-finished"' not in raw or tag not in raw:
                continue
            try:
                e = json.loads(raw)
            except ValueError:
                continue
            if e.get("event") != "rehearsal-finished" or e.get("candidate") != self.cand_id or e.get("night") is None:
                continue
            floor = int(e.get("ship_floor") or (EXAM.get("night") or {}).get("ship_floor") or 2)
            margin = int(e.get("wins") or 0) - int(e.get("losses") or 0)
            ok = margin >= floor and (e.get("defer") or {}).get("ok", True) is not False
            self._margins[int(e["night"])] = {"n": e.get("n"), "wins": e.get("wins"), "losses": e.get("losses"),
                                              "floor": floor, "ship": bool(ok)}
        if len(self._margins) < self.nn or not all(m["ship"] for m in self._margins.values()):
            return False
        if self.closed or self.night is not None:
            return False
        self._ev("early-stop", margins={str(k): v for k, v in sorted(self._margins.items())})
        self.discard("every night's latest rehearsal already passes its ship test (wins - losses >= floor): "
                     + ", ".join(f"night {k} {v['wins']}-{v['losses']}" for k, v in sorted(self._margins.items())))
        return self.closed and self.night is None

    def _watch(self) -> None:
        while not self.closed and self.night is None:
            time.sleep(SPEC_WATCH_S)
            try:
                self.check_margins()
            except Exception as e:  # noqa: BLE001 - an optimisation only; the pair then runs as before
                log(f"round {self.cand_id}: speculative margin watch: {e!r}")
                return

    def offer(self, k: int, lib_out: Path) -> bool:
        """Night k finished with lib_out: it adopts the pair when nothing has yet, its library is library_in's files and
        its own dev arms have not run. -> adopted now."""
        with self._lock:
            return self._offer(k, lib_out)

    def _cache(self, name: str) -> Path:
        """An arm's row cache: arms/<name>.json, or arms/<name>.plan.json under a scoring plan (review M3)."""
        return arm_cache_path(self.rd, name, scoring_plan(self.run))

    def _offer(self, k: int, lib_out: Path) -> bool:
        if self.closed or self.night is not None or not Path(lib_out).exists():
            return False
        if files_sha(Path(lib_out)) != self.lib_sha:
            return False
        if any(self._cache(n).exists() for n in self.names(k)):
            return False
        self.night = int(k)
        self.night_end = _now()
        jdump(self.state_p, {"state": "assigned", "night": self.night, "library_sha": self.lib_sha, "ts": _iso(),
                             "night_end_ts": self.night_end})
        self._ev("adopted", night=int(k), arms=list(self.names(k)))
        log(f"round {self.cand_id}: night {k} kept library_in {self.lib_sha}: the speculative dev pair is its dev pair")
        return True

    def adopt(self, ex, k: int, lib: Path) -> tuple:
        """Night k's dev pair (futures of rows): the speculative arms, promoted to an ordinary priority now."""
        self.d.mkdir(parents=True, exist_ok=True)
        self.promote_p.touch()
        n_off, n_on = self.names(k)
        return (ex.submit(self._take, self.off, SPEC_OFF, n_off, "dev-off", self.cells_off, False, k, lib),
                ex.submit(self._take, self.on, SPEC_ON, n_on, "dev-on", self.cells_on, True, k, lib))

    def _take(self, fut, spec_name: str, night_name: str, phase: str, cells: list[dict], l2_on: bool, k: int,
              lib: Path) -> list[dict]:
        dst = self._cache(night_name)
        err = None
        if fut is not None:
            try:
                fut.result()
            except Exception as e:  # noqa: BLE001 - the night's own arm runs instead (below)
                err = e
        if dst.exists():   # moved by an earlier process of this round
            return json.loads(dst.read_text())
        src = self._cache(spec_name)
        rows = json.loads(src.read_text()) if err is None and src.exists() else None
        why = None if err is None else repr(err)
        if rows is not None and l2_on:   # Nov 20 (overseer): keyed on the round, not the wall-clock date (see class doc)
            days = sorted({_utc_day(t) for t in (self.t0 or 0, _now(), self.night_end or _now())})
            if len(days) > 1:   # recorded, never a reason to discard: the arm it replaces has no date gate either
                st = self.read()
                jdump(self.state_p, {**st, "dev_on_days": days, "round": self.cand_id})
                log(f"round {self.cand_id}: speculative {spec_name} spans UTC dates {', '.join(days)}: used (same round; "
                    "the box date in Jane's prompt is not gated for any arm)")
        if rows is None or any(r.get("cutoff") for r in rows):   # never adopt a stopped arm: run the night's own
            log(f"round {self.cand_id}: speculative {spec_name} unusable ({why}); night {k}'s own {night_name} runs")
            return arm(self.run, self.cand_id, phase, "dev", cells, lib, l2_on, self.cand_dir, self.fake,
                       None if k == 0 else night_name, night=nightk(k, self.nn))
        if src.name.endswith(".plan.json"):   # scoring plan: the speculative arm owns library_in's R1 key; its file stays
            rows = plan_kept_only(scoring_plan(self.run), rows, "dev", cells)
            jdump(dst, rows)
            plan = scoring_plan(self.run)
            if plan is not None:
                plan.record(self.rd, night_name, {"arm": f"{self.cand_id}/{night_name}", "phase": phase, "split": "dev",
                                                  "night": k, "outcome": "speculative pair (D64): its rows",
                                                  "cached_from": f"{self.cand_id}/{spec_name}", "rows": len(rows)})
        else:
            os.replace(src, dst)
        link, tgt = self.rd / "shifts" / night_name, self.rd / "shifts" / spec_name
        if tgt.exists() and not link.exists() and not link.is_symlink():
            link.symlink_to(spec_name)
        return rows

    def discard(self, why: str, force: bool = False) -> None:
        """No night can use the pair: stop it (cancel file; the lane runner stops its lanes), keep its caches as
        discarded (never read), record the wasted lane-minutes. `force`: also a pair a night adopted (D28 then ruled
        the candidate unmeasured: no dev arm runs at all)."""
        with self._lock:   # the state flip only: the lanes' stop below may take minutes and never blocks an offer
            if self.closed or (self.night is not None and not force):
                return
            self.night = None
            self.closed = True
            self.d.mkdir(parents=True, exist_ok=True)
            self.cancel_p.touch()
        rows: list[dict] = []
        for f in (self.off, self.on):
            if f is None:
                continue
            try:
                rows += f.result(timeout=SPEC_STOP_WAIT_S)
            except Exception as e:  # noqa: BLE001 - recorded; nothing of it is ever read
                log(f"round {self.cand_id}: speculative arm stop: {e!r}")
        done = [r for r in rows if not r.get("cutoff")]
        rec = {"state": "discarded", "why": why, "ts": _iso(), "library_sha": self.lib_sha, "cells_done": len(done),
               "cells_stopped": len(rows) - len(done),
               "lane_min_done": round(sum(float(r.get("lane_s") or 0) for r in done) / 60, 1),
               "lane_min_stopped": round(self._stopped_lane_min(), 1),
               "usd": round(sum(float(r.get("usd") or 0) for r in rows), 4)}
        jdump(self.state_p, rec)
        self._tidy()
        self._ev("discarded", **{k: v for k, v in rec.items() if k not in ("state", "ts", "library_sha")})
        log(f"round {self.cand_id}: speculative dev pair discarded ({why}): {rec['cells_done']} cells done, "
            f"{rec['lane_min_done'] + rec['lane_min_stopped']:.0f} lane-min wasted")

    def _tidy(self) -> None:
        ts = int(time.time())
        for n in (SPEC_OFF, SPEC_ON):
            p = self._cache(n)
            if p.exists():
                os.replace(p, p.with_name(f"{n}.discarded-{ts}" + (".plan.json" if p.name.endswith(".plan.json") else ".json")))

    def _stopped_lane_min(self) -> float:
        """Lane time of the cells the cancel stopped mid-episode (their closing shift-scored events)."""
        tot = 0.0
        try:
            with open(self.run / "events.jsonl") as f:
                for line in f:
                    if '"spec-dev-' not in line or "speculative arm discarded" not in line:
                        continue
                    e = json.loads(line)
                    if e.get("candidate") == self.cand_id and e.get("event") == "shift-scored":
                        tot += float(e.get("wall_s") or 0) / 60
        except (OSError, ValueError):
            pass
        return tot


def _nights_and_dev(run: Path, rd: Path, rj: Path, state: dict, cand_id: str, cand_dir: Path, lib_in: Path, fake: bool,
                    nn: int, day: list[dict], skill_usd: float, t_round: float) -> dict:
    """D63 (lineage 4+): do_round's nights + dev with levers that only move WHEN arms start, never which cells, seeds,
    libraries or rules: JH_DEV_PER_NIGHT starts night k's dev arms (the same arm calls as below) when night k ends, if
    the D28 ruling is already known to be "measure" (d28_settled); otherwise they wait for every night, as before.
    JH_GUARD_WITH_DEV runs gen 0's guard arms (the core's own request, guard_prefetch) next to the dev arms; the core's
    later guard call reads them from the arm cache. D64 JH_DEV_SPECULATE (Speculation): one speculative dev pair on
    library_in during the nights, at the lowest lane priority; the first night that ends with library_in unchanged
    adopts it as its own dev pair, otherwise it is discarded unread."""
    scen = known_scenarios("dev")
    ft_off, ft_on = (FT.dev_off_cells(EXAM), FT.dev_on_cells(EXAM)) if FT.frozen(EXAM) else ([], [])
    cells_off = dev_off_cells(scen, EXAM["reps"]) + ft_off + dyn_dev_cells()   # L13: + dynamics, L2 off only
    cells_on = cells_for("dev", scen, EXAM.get("dev_on_reps", [0])) + ft_on
    early = speed_on("JH_DEV_PER_NIGHT")
    greq = guard_prefetch(rd, cand_id)
    if scoring_plan(run) is not None:   # R1: the nights already finished (a restarted round) claim in night order
        lean0, pre = on_nights(), []
        spec_night = None   # review M3: the night that adopted the speculative pair: its dev arms ARE the speculative arms
        with contextlib.suppress(OSError, ValueError, TypeError, AttributeError):
            sj = json.loads((rd / "spec" / "spec.json").read_text())
            spec_night = int(sj["night"]) if sj.get("state") == "assigned" else None
        gc0 = guard_cells(greq["scenarios"], greq["reps"]) if greq else []
        for k in range(nn):
            with contextlib.suppress(OSError, ValueError, KeyError):
                lib = Path(json.loads((night_dir(run, cand_id, k) / "night" / "night.json").read_text())["library_out"])
                sx = "" if k == 0 else f"-n{k}"
                if k != spec_night or not speed_on("JH_DEV_SPECULATE"):
                    pre.append((f"dev-off{sx}", "dev-off", "dev", cells_off, lib, False, cand_dir, nightk(k, nn)))
                if (lean0 is None or k in lean0) and (k != spec_night or not speed_on("JH_DEV_SPECULATE")):
                    pre.append((f"dev-on{sx}", "dev-on", "dev", cells_on, lib, True, cand_dir, nightk(k, nn)))
                if greq:
                    pre.append((f"g0-guard{sx}", "g0-guard", "guard", gc0, lib, False, cand_dir, nightk(k, nn)))
        plan_preclaim(run, cand_id, pre)
    t0 = t_dev = time.time()
    timing_event(run, "stage-started", "nights", cand_id, nights=nn)
    nress: list[dict | None] = [None] * nn
    devf: dict[int, tuple] = {}
    spec: Speculation | None = None

    def dev_arms(ex, k: int, lib: Path) -> tuple:
        nonlocal t_dev
        if not devf:
            t_dev = time.time()
            timing_event(run, "stage-started", "dev", cand_id, nights=nn)
        if spec is not None and spec.night == k:   # D64: the speculative pair is this night's dev pair
            return spec.adopt(ex, k, lib)
        off = ex.submit(arm, run, cand_id, "dev-off", "dev", cells_off, lib, False,
                        cand_dir, fake, None if k == 0 else f"dev-off-n{k}", night=nightk(k, nn))
        lean = on_nights()   # D122 item 4 (exam lean_nights): no help-on arm on the other nights
        on = ex.submit(arm, run, cand_id, "dev-on", "dev", cells_on, lib,
                       True, cand_dir, fake, None if k == 0 else f"dev-on-n{k}", night=nightk(k, nn)) \
            if lean is None or k in lean else None
        return off, on

    with cf.ThreadPoolExecutor(nn) as nex, cf.ThreadPoolExecutor(3 * nn + 4) as dex:
        spec = Speculation.start(run, rd, cand_id, cand_dir, lib_in, fake, dex, cells_off, cells_on, nn)
        try:
            futs = {nex.submit(night, run, cand_id, cand_dir, lib_in, rd / "shifts" / "day", fake, k): k for k in range(nn)}
            for f in cf.as_completed(futs):
                k = futs[f]
                nress[k] = _night_result(cand_id, k, f)
                if spec is not None:   # D64: the first finished night that kept library_in takes the speculative pair
                    spec.offer(k, Path(nress[k]["library_out"]))
                if early and nn > 1 and d28_settled(run, cand_id, cand_dir, Path(nress[k]["library_out"])):
                    devf[k] = dev_arms(dex, k, Path(nress[k]["library_out"]))
                    if any(x is None for x in nress):
                        event(run, {"event": "dev-early", "candidate": cand_id, "night": int(k),
                                    "nights_left": sum(1 for x in nress if x is None)})
                        log(f"round {cand_id}: night {k} done; its dev starts now (D28 already settled: measure)")
            timing_event(run, "stage-finished", "nights", cand_id, nights=nn, wall_s=round(time.time() - t0, 1))
            if spec is not None and spec.night is None:   # every night shipped: the pair measured a library nobody has
                spec.discard("every night shipped a new library")
            libs = [Path(n["library_out"]) for n in nress]
            state["library_out"] = str(libs[0])
            state["library_outs"] = [str(x) for x in libs]
            state["night"] = {k: nress[0].get(k) for k in ("shipped", "usd", "wall_s", "rehearsal")}
            state["nights"] = [{k: n.get(k) for k in ("shipped", "usd", "wall_s", "rehearsal")} for n in nress]
            jdump(rj, state)
            nc = no_change_marker(run, rd, cand_id, cand_dir, libs)
            overhead = round(sum(r.get("usd") or 0 for r in day) + sum(float(n.get("usd") or 0) for n in nress) + skill_usd, 4)
            if nc:   # D28: the champion in every scored domain; no dev (devf is empty: d28_settled said so)
                if spec is not None and not spec.closed:
                    spec.discard("D28: the candidate is not measured", force=True)
                state.update(no_change=nc, overhead_usd=overhead, done=True)
                jdump(rj, state)
                log(f"round {cand_id}: done (no change: dev not run)")
                timing_event(run, "stage-finished", "round", cand_id, wall_s=round(time.time() - t_round, 1),
                             outcome="no-change")
                return state
            log(f"round {cand_id}: dev L2 off + L2 on" + (f" for each of {nn} libraries" if nn > 1 else "")
                + (" + gen 0's guard" if greq else ""))
            for k, lib in enumerate(libs):
                if k not in devf:
                    devf[k] = dev_arms(dex, k, lib)
            gfuts = []
            if greq:   # gen 0's guard: the arm calls _do_eval makes for the core's g0-guard request, started now
                gcells = guard_cells(greq["scenarios"], greq["reps"])
                for k, lib in enumerate(libs):
                    name = "g0-guard" if k == 0 else f"g0-guard-n{k}"
                    jdump(rd / "arms" / f"{name}.cells.json", cells_sig(gcells))
                    gfuts.append(dex.submit(arm, run, cand_id, "g0-guard", "guard", gcells, lib, False, cand_dir, fake, name,
                                            night=nightk(k, nn)))
            off_rows = [r for k in range(nn) for r in devf[k][0].result()]
            on_rows = [r for k in range(nn) if devf[k][1] is not None for r in devf[k][1].result()]
            timing_event(run, "stage-finished", "dev", cand_id, nights=nn, wall_s=round(time.time() - t_dev, 1))
            for g in gfuts:
                try:
                    g.result()
                except Exception as e:  # noqa: BLE001 - the core's own guard call re-runs what is missing
                    log(f"round {cand_id}: gen 0's early guard arm failed ({e!r}); the core's guard call runs it")
        finally:
            if spec is not None and spec.night is None and not spec.closed:   # a failure: never leave its lanes running
                spec.discard("the round ended before a night could use it")
    state["phases"]["dev-off"] = {"n": len(off_rows), "valid": sum(r["valid"] for r in off_rows)}
    state["phases"]["dev-on"] = {"n": len(on_rows), "valid": sum(r["valid"] for r in on_rows)}
    state["overhead_usd"] = overhead
    state["done"] = True
    jdump(rj, state)
    log(f"round {cand_id}: done")
    timing_event(run, "stage-finished", "round", cand_id, wall_s=round(time.time() - t_round, 1), outcome="ok")
    return state


def _fake_base() -> Path:
    d = LIBS / "fake-base"
    (d / "library").mkdir(parents=True, exist_ok=True)
    (d / "models").mkdir(parents=True, exist_ok=True)
    (d / "library" / "__init__.py").write_text("")
    (d / "library" / "r1.py").write_text("# fake r1\n")
    return d


# ---------------------------------------------------------------------------------------------------- RunScore
def invalid_gate(exam: dict | None = None) -> float | None:
    """Exam `invalid_task_gate` (L12 boundary, overseer ruling Nov 28 05:39Z; pack/invalidgate.ts): {"max_frac": f},
    0 < f < 1 (the ruling: 0.05) -> f; absent -> None (lineages 1-11: every RunScore exactly as before). Anything else
    fails closed."""
    g = (EXAM if exam is None else exam).get("invalid_task_gate")
    if g is None:
        return None
    f = g.get("max_frac") if isinstance(g, dict) else None
    if isinstance(f, bool) or not isinstance(f, (int, float)) or not 0 < f < 1:
        raise ValueError(f"exam invalid_task_gate {g!r}: want {{\"max_frac\": 0.05}} (a fraction in (0, 1))")
    return float(f)


def episode_counts(rows: list[dict | None]) -> dict:
    """Exam `invalid_task_gate`: the INVALID count of a cell's scored episodes, keyed on each episode's own invalid flag
    and reason, never on a task id: {episodes: those that ran (a row that is not a cut-off), episodes_invalid: those
    that ran and came back invalid, and (when any) invalid_reason: their distinct reasons}. `rows`: the cell's lane rows
    (its L2-off row and, when it has one, its L2-on row: both are scored episodes)."""
    ran = [r for r in rows if r is not None and not r.get("cutoff")]
    bad = [r for r in ran if not r.get("valid")]
    out: dict = {"episodes": len(ran), "episodes_invalid": len(bad)}
    why = list(dict.fromkeys(str(r.get("invalid_reason") or "invalid")[:160] for r in bad))
    if why:
        out["invalid_reason"] = "; ".join(why)[:300]
    turns = [float(r["cap_turn_past_seat_deg"]) for r in ran if isinstance(r.get("cap_turn_past_seat_deg"), (int, float))
             and not isinstance(r.get("cap_turn_past_seat_deg"), bool)]
    if turns:   # a cap task's judge wrote the cap's turn past its seat (blowup_check v2 reads it): the cell's largest
        out["cap_turn_past_seat_deg_max"] = round(max(turns), 2)
    to = timed_out_counts(ran)
    if to:      # episode_wall (L12 boundary): the cell's TIMED-OUT attempts per cause (absent when none was cut)
        out["timed_out"] = to
    return out


def timed_out_counts(rows: list[dict]) -> dict:
    """episode_wall (stage/wallcap.py "TIMED-OUT split"): {cause: n} over the rows' TIMED-OUT attempts (lane rows carry
    `timed_out_attempts`, every attempt of the cell; a row without it counts its own cause once); {} when none."""
    out: dict = {}
    for r in rows:
        att = r.get("timed_out_attempts")
        if isinstance(att, dict) and att:
            for c, n in att.items():
                out[c] = out.get(c, 0) + int(n or 0)
        elif r.get("timed_out_cause"):
            out[r["timed_out_cause"]] = out.get(r["timed_out_cause"], 0) + 1
    return {c: n for c, n in sorted(out.items()) if n}


def to_runscores(off_rows: list[dict], on_rows: list[dict], tag: str, overhead_usd: float = 0.0) -> list[dict]:
    on = {(r["scenario"], r["rep"]): r for r in on_rows}
    n = max(1, len(off_rows))
    gate = invalid_gate() is not None   # L12 boundary: each cell's INVALID episode count for the gate filter
    out = []
    for r in off_rows:
        o = on.get((r["scenario"], r["rep"]))
        m = {"strict": float(bool(r.get("strict"))), "l1_ms_p95": r.get("l1_ms_p95"),
             "usd": round(float(r.get("usd") or 0) + float((o or {}).get("usd") or 0) + overhead_usd / n, 4)}
        if gate:
            m.update(episode_counts([r, o]))
        if o is not None and o.get("valid"):
            m.update(success_on=float(bool(o.get("success"))), llm_calls_on=o.get("llm_calls"),
                     realtime_calls_on=o.get("realtime_calls"))
        if r.get("valid") and isinstance(r.get("subgoals"), dict):   # D99 family 9: partial credit, never the score
            m["subgoal_frac"] = float(r["subgoals"].get("frac") or 0.0)
            m.update(stage_metrics(r["subgoals"]))   # L13 stage kit: report-only; {} without the referee's stage block
        out.append({"scenarioId": r["scenario"], "rep": int(r["rep"]), "runId": f"{tag}:{r['scenario']}#{r['rep']}",
                    "score": cell_score(r) if r.get("valid") else 0.0, "valid": bool(r.get("valid")),
                    "metrics": m})
    return out


def stage_metrics(sg: dict | None) -> dict:
    """L13 chain judge (tasks/kit/chainjudge.py; families.md section 3): a chain cell's RunScore metrics from its lane
    row's `subgoals.stages`: stage_credit (the weighted stage credit), chain_success (0/1, full-chain cells only),
    run_score (overseer ruling Dec 1: 1/2 stage credit + 1/2 success; the score itself only under the exam key
    `chain_run_score`), stage_pass (per stage credit, comma-separated), stage_style (one letter per stage), stage_start
    (1 = the full chain; j = a stage-start cell), stage_first_failed (1-based; null = none), stage_s (seconds per stage
    from the world trace; empty = not passed) and hot_contacts. {} without the block (every row before L13 and every
    family-9 task: the metrics are exactly as before)."""
    s = (sg or {}).get("stages") if isinstance(sg, dict) else None
    if not isinstance(s, dict) or not s.get("of"):
        return {}
    ck = s.get("credit_k") if isinstance(s.get("credit_k"), list) else s.get("passed") or []
    m: dict = {"stage_credit": round(float(s.get("credit") or 0.0), 4),
               "stage_pass": ",".join(f"{float(v):.4g}" for v in ck),
               "stage_style": str(s.get("style") or ""), "stage_start": int(s.get("start") or 1),
               "stage_first_failed": (int(s["first_failed"]) if s.get("first_failed") is not None else None),
               "stage_s": ",".join("" if d is None else f"{float(d):.2f}" for d in s.get("dt") or [])}
    if s.get("run_score") is not None:
        m["run_score"] = round(float(s["run_score"]), 4)
    if s.get("full_chain") and s.get("chain_success") is not None:
        m["chain_success"] = float(bool(s["chain_success"]))
    if s.get("hot_contacts") is not None:
        m["hot_contacts"] = int(s["hot_contacts"])
    return m


def chain_run_score_on() -> bool:
    """Exam key `chain_run_score` (L13; overseer ruling Dec 1): "half" = a chain cell's RunScore.score is its run score,
    1/2 stage credit + 1/2 success (stage_credit and chain_success stay separate metrics), so every gate reads it.
    Absent (every exam up to lineage 12): False, the score is the 0/1 success as before. Any other value fails closed."""
    v = EXAM.get("chain_run_score")
    if v is None:
        return False
    if v != "half":
        raise ValueError(f"exam chain_run_score {v!r}: the only value is 'half' (1/2 stage credit + 1/2 success)")
    return True


def cell_score(r: dict) -> float:
    """A valid lane row's RunScore.score: its 0/1 success; under the exam key `chain_run_score` a chain row's run score
    (its lane row's subgoals.stages.run_score)."""
    if isinstance(r.get("dyn"), dict) and r.get("score") is not None:   # L13: a dynamics row's run score (lanes dyn_row)
        return float(r["score"])
    if chain_run_score_on():
        st = (r.get("subgoals") or {}).get("stages") if isinstance(r.get("subgoals"), dict) else None
        if isinstance(st, dict) and st.get("run_score") is not None:
            return float(st["run_score"])
    return float(bool(r.get("success")))


def stage_metrics_nights(ms: list[dict]) -> dict:
    """stage_metrics over a cell's nights (D27): the means (stage_pass and stage_s per stage), when every night's row
    carries them; {} otherwise."""
    if not ms or not all("stage_credit" in m for m in ms):
        return {}
    avg = lambda xs: sum(xs) / len(xs)  # noqa: E731

    def per(key: str) -> str:
        cols = [str(m.get(key) or "").split(",") for m in ms]
        out = []
        for i in range(max(len(c) for c in cols)):
            v = [float(c[i]) for c in cols if i < len(c) and c[i] != ""]
            out.append("" if not v else f"{avg(v):.4g}")
        return ",".join(out)
    m: dict = {"stage_credit": round(avg([float(x["stage_credit"]) for x in ms]), 4), "stage_pass": per("stage_pass"),
               "stage_style": ms[0].get("stage_style", ""), "stage_start": ms[0].get("stage_start", 1),
               "stage_first_failed": min((x["stage_first_failed"] for x in ms if x.get("stage_first_failed") is not None),
                                         default=None), "stage_s": per("stage_s")}
    if all("chain_success" in x for x in ms):
        m["chain_success"] = avg([float(x["chain_success"]) for x in ms])
    if all("run_score" in x for x in ms):
        m["run_score"] = round(avg([float(x["run_score"]) for x in ms]), 4)
    if all("hot_contacts" in x for x in ms):
        m["hot_contacts"] = avg([float(x["hot_contacts"]) for x in ms])
    return m


def night_gate_on() -> bool:
    """Exam key `night_gate` (D122 items 3-4, lineage 11+): absent in lineages 1-10."""
    return EXAM.get("night_gate") is not None


def to_runscores_nights(offs: list[list[dict]], ons: list[list[dict]], tag: str, overhead_usd: float = 0.0,
                        night_ids: list[int] | None = None) -> list[dict]:
    """D27: one RunScore per cell over the candidate's independent nights. A cell is valid only when every night's
    library ran it validly (both arms of a comparison then see the same cells); its score, strict, L2-on success and
    LLM calls are the means over the nights; `night_scores` keeps each night's outcome for the night-variance check.
    `night_ids` (exam night_gate only; era2-l11-gate-fix, review item 2): the original night index of each entry of
    night_scores, written as `metrics.night_ids`, so a stored night is addressed by its library, never by its place in a
    kept list that a later D95 ruling can shift. None: the rows exactly as before."""
    if len(offs) == 1:
        rows = to_runscores(offs[0], ons[0] if ons else [], tag, overhead_usd)
        if night_ids is not None:
            for r in rows:
                r["metrics"] = {**(r.get("metrics") or {}), "night_ids": list(night_ids)}
        return rows
    per = [to_runscores(o, ons[i] if i < len(ons) else [], tag) for i, o in enumerate(offs)]
    idx = [{(r["scenarioId"], r["rep"]): r for r in p} for p in per]
    n = max(1, len(per[0]))
    avg = lambda xs: sum(xs) / len(xs)  # noqa: E731
    out = []
    for r0 in per[0]:
        key = (r0["scenarioId"], r0["rep"])
        rs = [d.get(key) for d in idx]
        valid = all(r is not None and r["valid"] for r in rs)
        m: dict = {"usd": round(sum(float(r["metrics"].get("usd") or 0) for r in rs if r) + overhead_usd / n, 4),
                   "nights": len(rs), "night_scores": [r["score"] if r and r["valid"] else None for r in rs]}
        if invalid_gate() is not None:   # L12 boundary: the cell's INVALID episodes over every night
            m["episodes"] = sum(int(r["metrics"].get("episodes") or 0) for r in rs if r)
            m["episodes_invalid"] = sum(int(r["metrics"].get("episodes_invalid") or 0) for r in rs if r)
            why = list(dict.fromkeys(w for r in rs if r and r["metrics"].get("invalid_reason")
                                     for w in str(r["metrics"]["invalid_reason"]).split("; ")))
            if why:
                m["invalid_reason"] = "; ".join(why)[:300]
            turns = [r["metrics"]["cap_turn_past_seat_deg_max"] for r in rs
                     if r and isinstance(r["metrics"].get("cap_turn_past_seat_deg_max"), (int, float))]
            if turns:
                m["cap_turn_past_seat_deg_max"] = max(turns)
            to: dict = {}
            for r in rs:   # episode_wall: the cell's TIMED-OUT attempts per cause, over every night
                for c, k in ((r or {}).get("metrics", {}).get("timed_out") or {}).items():
                    to[c] = to.get(c, 0) + int(k or 0)
            if to:
                m["timed_out"] = dict(sorted(to.items()))
        if night_ids is not None:
            m["night_ids"] = list(night_ids)
        if valid:
            m["strict"] = avg([float(r["metrics"].get("strict") or 0) for r in rs])
            lat = [r["metrics"].get("l1_ms_p95") for r in rs if r["metrics"].get("l1_ms_p95") is not None]
            m["l1_ms_p95"] = avg(lat) if lat else None
            # D122 item 4 (exam lean_nights): the help-on metrics are the means over the nights that ran help-on cells
            ors = [r for r in rs if "success_on" in r["metrics"]] if on_nights() is not None else rs
            if ors and all("success_on" in r["metrics"] for r in ors):
                m["success_on"] = avg([float(r["metrics"]["success_on"]) for r in ors])
                calls = [r["metrics"].get("llm_calls_on") for r in ors if r["metrics"].get("llm_calls_on") is not None]
                rt = [r["metrics"].get("realtime_calls_on") for r in ors if r["metrics"].get("realtime_calls_on") is not None]
                m["llm_calls_on"] = avg(calls) if calls else None
                m["realtime_calls_on"] = avg(rt) if rt else None
            m.update(stage_metrics_nights([r["metrics"] for r in rs]))   # L13 stage kit: {} without stage rows
        out.append({"scenarioId": key[0], "rep": int(key[1]), "runId": f"{tag}:{key[0]}#{key[1]}",
                    "score": avg([r["score"] for r in rs]) if valid else 0.0, "valid": valid, "metrics": m})
    return out


def _arm_rows(rd: Path, name: str, k: int) -> list[dict]:
    plan = scoring_plan(rd.parent.parent)   # a round's dev arm under a scoring plan: its plan rows, kept cells only
    p = arm_cache_path(rd, name if k == 0 else f"{name}-n{k}", plan)
    rows = json.loads(p.read_text()) if p.exists() else []
    return rows if plan is None else plan_rows(rd.parent.parent, rows, "dev")


def night_void(rd: Path) -> dict[int, dict]:
    """D95 (overseer, Nov 22): rounds/<cand>/night-void.json {"nights": {"<k>": {reason, by, ts}}} = an operator ruling
    that night k was decided by a rig fault (lineage 7 gen 4: g4-9bda night 1, Jane's kill-by-name matched her own agent,
    whose argv carried the brief; D94). A voided night is not one of the candidate's measurements: its library and its
    dev / guard / held-out arms are left out of every score (D27 averages the other nights). {} without a ruling."""
    p = rd / "night-void.json"
    if not p.exists():
        return {}
    try:
        v = json.loads(p.read_text())
    except (OSError, ValueError):
        return {}
    out: dict[int, dict] = {}
    for k, r in ((v.get("nights") if isinstance(v, dict) else None) or {}).items():
        try:
            out[int(k)] = r if isinstance(r, dict) else {"reason": str(r)}
        except (TypeError, ValueError):
            continue
    return out


def _kept_nights(run: Path, rd: Path, cand_id: str, tag: str, n: int) -> list[int]:
    """D95: the night indices a score uses (every night but the voided ones); logged with an event when any is voided."""
    voided = night_void(rd)
    keep = [k for k in range(n) if k not in voided]
    if voided:
        event(run, {"event": "night-void", "candidate": cand_id, "tag": tag, "nights": sorted(k for k in voided if k < n),
                    "kept": keep, "reason": "; ".join(str(voided[k].get("reason") or "") for k in sorted(voided))[:300]})
    return keep


def instrument_void(run: Path, rd: Path, cand_id: str, tag: str, rows: list[dict]) -> list[dict]:
    """rounds/<cand>/instrument-void.json {reason, by, ts} = an operator ruling, recorded in the change ledger, that
    this round did not measure the candidate (an instrument defect decided its outcome). Every run is then invalid
    with that reason, so the core rejects the candidate for validity, never on a score it did not earn."""
    p = rd / "instrument-void.json"
    if not p.exists():
        return rows
    v = json.loads(p.read_text())
    event(run, {"event": "instrument-void", "candidate": cand_id, "tag": tag, "reason": v.get("reason"), "n": len(rows)})
    return [{**r, "valid": False, "score": 0.0, "metrics": {**(r.get("metrics") or {}), "invalid_reason": f"instrument: {v.get('reason')}"}}
            for r in rows]


def do_eval(run: Path, cand_id: str, cand_dir: Path, split: str, tag: str, scen_file: Path, fake: bool,
            lanes_first: bool = False) -> list[dict]:
    """RunScores of one arm; with a frozen first-time block (D44) every run carries `part` (known | first_time).
    `lanes_first` (--lanes-first; the pack passes it only for the champion repeat under the exam key
    champion_repeat.lanes = "first", D105): a re-score's dev arms get the lane-job key `lanes_first` (stage/lanes.py:
    first among scored arms; scheduling only, never a spec). False: as before."""
    t0 = time.time()
    timing_event(run, "stage-started", "eval", cand_id, split=split, tag=tag)
    rows = _do_eval(run, cand_id, cand_dir, split, tag, scen_file, fake, **({"lanes_first": True} if lanes_first else {}))
    timing_event(run, "stage-finished", "eval", cand_id, split=split, tag=tag, wall_s=round(time.time() - t0, 1))
    if TL.on(EXAM):   # L13 (exam `dynamics`): the part from the run's suite; without the key the old path below, unchanged
        return tag_suite_parts(run, cand_id, split, tag, rows)
    if FT.frozen(EXAM):
        rows = FT.tag_parts(EXAM, rows)
        hs = static_heldout_status(run, split, tag, rows)   # fallback B final held-out arms only; None elsewhere
        if hs is not None:   # the class of each invalid sealed row for the core: v3, the class carried from the raw lane
            rows = [r if r.get("valid") else {**r, "metrics": {**(r.get("metrics") or {}),   # rows (SC.carried_class)
                                                               "invalid_class": SC.carried_class(r)}} for r in rows]
        if hs is not None or any(r.get("part") == "first_time" for r in rows):   # dev and held-out arms (guard: known)
            ft_event(run, cand_id, split, tag, rows, era2_report(run, cand_id, split, tag, rows, hs), hs)
    return rows


def _static_on() -> bool:
    try:
        return SC.active(EXAM)
    except SC.SealedManifestError:
        return True   # a malformed marker: fail closed


def static_score_inputs(cells: list[dict], per: list[list[dict]]) -> list[list[dict]]:
    """R2-AS4-S1 v4 (stage/staticcomplete.py canonical): on a final held-out arm of the static-only exam, the raw
    per-night lane rows the D27 merge may score: only exact, unquarantined released cells, on every night (night 0
    included). Every other exam: `per` unchanged (the same object)."""
    return SC.canonical(cells, per) if _static_on() else per


def static_lane_facts(cells: list[dict], per: list[list[dict]], rows: list[dict], nights: list[int],
                      run: Path | None = None, cand_id: str | None = None, tag: str | None = None) -> list[dict]:
    """R2-AS4-S1 v3 (stage/staticcomplete.py carry_lane_facts): on a final held-out arm of the static-only exam, the
    facts of the RAW per-night lane rows - each row's class from its own atomic reason, a duplicate / conflicting /
    unexpected / missing row on ANY night - carried onto the D27-merged rows, which the dictionary of
    to_runscores_nights would otherwise erase. Every other exam: `rows` unchanged. A malformed marker: fail closed.
    v4: one row per released cell, one carrier per unexpected raw row, and its counted integrity event (the council's
    unknown-token rule): RUN/heldout/integrity-<arm>.json and one `sealed-integrity` event per occurrence."""
    if not _static_on():
        return rows
    out = SC.carry_lane_facts(cells, per, rows, nights, tag)
    if run is not None and tag is not None:
        evs = [(r.get("metrics") or {})["integrity"] for r in out if isinstance((r.get("metrics") or {}).get("integrity"), dict)]
        if evs or SC.integrity_path(run, tag).is_file():
            SC.write_integrity(run, cand_id, tag, evs)
        seen = _integrity_seen(run)
        for e in evs:
            iid = hashlib.sha256(json.dumps([run.name, tag, e["night"], e["occurrence"], e["token"], e["rep"]],
                                            default=str).encode()).hexdigest()
            if iid in seen:
                continue
            event(run, {"event": "sealed-integrity", **e, "candidate": cand_id, "integrity_id": iid})
            log(f"{cand_id} {tag}: INTEGRITY event {e['occurrence']}: night {e['night']} {e['kind']} lane row "
                f"(token {e['token']!s}, rep {e['rep']!r}: {e['why']}); named, never scored, never re-run, the final "
                "is incomplete")
    return out


def _integrity_seen(run: Path) -> set[str]:
    p = run / "events.jsonl"
    seen: set[str] = set()
    if p.is_file():
        for ln in p.read_text().splitlines():
            if '"integrity_id"' in ln:
                try:
                    seen.add(json.loads(ln).get("integrity_id"))
                except ValueError:
                    continue
    return seen


def static_heldout_status(run: Path, split: str, tag: str, rows: list[dict]) -> dict | None:
    """Fallback B (R2-AS4-S1, stage/staticcomplete.py): the sealed static / first-time completeness of a final held-out
    arm of the static-only exam, computed on the arm's rows as _do_eval returned them (invalid rows kept, missing rows
    absent), before any report line or event reads them. None for every other arm and exam. A manifest that cannot be
    counted is an incomplete final (never a complete one)."""
    try:
        return SC.heldout_status(run, EXAM, split, tag, rows)
    except SC.SealedManifestError as e:
        return {"pending": False, "error": str(e)}


def tag_suite_parts(run: Path, cand_id: str, split: str, tag: str, rows: list[dict]) -> list[dict]:
    """L13 (Amendment 8; exam `dynamics` only): every run's part from its suite (stage/toplines.py tag_parts:
    static_known / static_first_time / dyn_known, metrics.suite). The first-time event and the Era-2 report read the
    static half in the old names (as before); the `top-lines` event and a lineage.log line carry OVERALL / STATIC /
    DYNAMICS by category and task type (aggregates only; reporting, never read by the promotion rule)."""
    rows = TL.tag_parts(EXAM, rows)
    sv = TL.static_view(rows)
    if any(r.get("part") == "first_time" for r in sv):
        ft_event(run, cand_id, split, tag, sv, era2_report(run, cand_id, split, tag, sv))
    try:
        from stage import families as FAM  # noqa: PLC0415
        s = TL.summary(rows, EXAM, FAM.released_families(run) if split == "heldout" else None)
        gen = ctx().get("gen")
        head = (f"{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())} " + (f"gen {gen} " if gen is not None else "")
                + f"{tag} ({split}, {cand_id}): ")
        with open(run / "lineage.log", "a") as f:
            f.write(TL.line(s, head, exam=EXAM) + "\n")
        event(run, {"event": "top-lines", "candidate": cand_id, "split": split, "arm": tag, **s["top_lines"],
                    "nodes": s["nodes"], "cells": {p: sum(1 for r in rows if r.get("part") == p)
                                                   for p in TL.STATIC_PARTS + TL.DYN_PARTS}})
    except Exception as e:  # noqa: BLE001 - reporting only
        print(f"top-lines report of {tag}: {type(e).__name__}: {e}", file=sys.stderr)
    return rows


def era2_report(run: Path, cand_id: str, split: str, tag: str, rows: list[dict], hs: dict | None = None) -> dict | None:
    """D99 (exam `era: 2` only): the arm's Era-2 report (stage/families.py summary: the headline O/K/F, per-family
    O/K/F, the Era-1 line; aggregates only), one line in the lineage's lineage.log next to the core's generation lines,
    and the fields the `first-time` event adds. A held-out arm's sealed tokens get their family only from the Vault's
    release at the final. Reporting only: never fatal, never read by the promotion rule. None for an Era-1 exam."""
    from stage import families as FAM  # noqa: PLC0415
    if not FAM.era2(EXAM):
        return None
    try:
        s = FAM.summary(rows, EXAM, FAM.released_families(run) if split == "heldout" else None)
        gen = ctx().get("gen")
        head = (f"{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())} " + (f"gen {gen} " if gen is not None else "")
                + f"{tag} ({split}, {cand_id}): ")
        sc_line = SC.report_line(head, hs) if hs is not None else None   # R2-AS4-S1: no level on fewer cells
        with open(run / "lineage.log", "a") as f:
            f.write((sc_line or FAM.line(s, head)) + "\n")
            if hs is not None and sc_line is None and tag == SC.HELDOUT_PAIR[1]:   # pairing complete: the champion's
                ch = json.loads((run / "evals" / f"{SC.HELDOUT_PAIR[0]}.json").read_text())   # line, now paired
                f.write(FAM.line(FAM.summary(FT.tag_parts(EXAM, ch), EXAM, FAM.released_families(run)),
                                 head.replace(f"{tag} ({split}, {cand_id}): ",
                                              f"{SC.HELDOUT_PAIR[0]} ({split}, paired complete with {cand_id}): ", 1)) + "\n")
        if sc_line is not None:
            return {"era": 2, "era2": None, "family_mean_O": None, "families": None, "era1": None}
        return {"era": 2, "era2": s["headline"], "family_mean_O": s["family_mean_O"], "families": s["families"],
                "era1": s["era1"], **({"chains": s["chains"]} if s.get("chains") else {})}
    except Exception as e:  # noqa: BLE001 - reporting only
        print(f"era-2 report of {tag}: {type(e).__name__}: {e}", file=sys.stderr)
        return None


def ft_event(run: Path, cand_id: str, split: str, tag: str, rows: list[dict], extra: dict | None = None,
             hs: dict | None = None) -> None:
    """The `first-time` event of an arm (docs/concepts/observability.md): F, K and O of the arm, counts only (no
    task id, no scenario id, no per-scenario number), for the console's F curve and the lineage headline."""
    def smean(rs):
        by: dict = {}
        for r in rs:
            if r.get("valid"):
                by.setdefault(r["scenarioId"], []).append(float(r["score"]))
        return (sum(sum(v) / len(v) for v in by.values()) / len(by)) if by else None
    ft = [r for r in rows if r.get("part") == "first_time"]
    kn = [r for r in rows if r.get("part") == "known"]
    f, k = smean(ft), smean(kn)
    o = 0.5 * f + 0.5 * k if f is not None and k is not None else None
    r4 = lambda x: None if x is None else round(x, 4)  # noqa: E731
    event(run, {"event": "first-time", "candidate": cand_id, "split": split, "arm": tag, "F": r4(f), "K": r4(k), "O": r4(o),
                "ft_scenarios": len({r["scenarioId"] for r in ft}), "ft_cells": len(ft),
                "ft_valid": sum(1 for r in ft if r.get("valid")), **(extra or {}), **SC.event_fields(hs)})


PAIR_POLL_S = float(os.environ.get("JH_PAIR_POLL_S", "60"))


def paired_started(run: Path, ids: list[str]) -> tuple[int, bool]:
    """champion_repeat.lanes "paired" (era2-l11-interleave): (night dev arms of this generation's rounds `ids` that have
    started, every one of those rounds has ended). A night's dev arm has started when its lane dir
    rounds/<id>/shifts/dev-off[-nK] exists (pack/pairing.ts devStarted's test), or when the night adopted the speculative
    pair (rounds/<id>/spec/spec.json state "assigned": that night's arm is the speculative job). A round has ended when
    its round.json says done or its start library failed (as devStarted)."""
    n = ended = 0
    for i in ids:
        rd = run / "rounds" / i
        with contextlib.suppress(OSError):
            n += sum(1 for d in (rd / "shifts").iterdir() if d.is_dir() and d.name.split("-n")[0] == "dev-off"
                     and (d.name == "dev-off" or d.name[len("dev-off-n"):].isdigit()))
        with contextlib.suppress(OSError, ValueError, AttributeError):
            n += json.loads((rd / "spec" / "spec.json").read_text()).get("state") == "assigned"
        done = (rd / "start-library-error.json").exists()
        with contextlib.suppress(OSError, ValueError, AttributeError):
            done = done or bool(json.loads((rd / "round.json").read_text()).get("done"))
        ended += done
    return n, bool(ids) and ended == len(ids)


class PairedRelease:
    """champion_repeat.lanes "paired" (era2-l11-interleave, lineage 11+): the champion repeat's i-th re-scored night (off
    and on arm) starts only once i + 1 night dev arms of the generation's tested rounds (the candidate's and the null's)
    have started, or once every one of those rounds has ended. Its arms then run as ordinary scored arms (no
    `lanes_first`), so the repeat's nights and the candidate's run over the same window on the same boxes instead of the
    repeat filling the lanes first (Part A: a scoring window offset of -0.0025 [-0.0058, +0.0008] would raise the
    identical-promotion rate under "all"). D113 rule 1 is then a verdict-time check (pack/repeatgate.ts settleRepeat: 90 %
    valid per arm, the one rerun, the 6 h bound). Order of running changes no cell's content."""

    def __init__(self, run: Path, cand_id: str, tag: str, ids: list[str], poll: float | None = None):
        self.run, self.cand_id, self.tag, self.ids = run, cand_id, tag, list(ids)
        self.poll = PAIR_POLL_S if poll is None else poll
        self.lock = threading.Lock()
        self.released: set[int] = set()

    def wait(self, i: int) -> None:
        while True:
            with self.lock:
                if i in self.released:
                    return
                n, ended = paired_started(self.run, self.ids)
                if n >= i + 1 or ended:
                    self.released.add(i)
                    event(self.run, {"event": "repeat-paired-release", "candidate": self.cand_id, "tag": self.tag,
                                     "night": i, "arms_started": n, "rounds_ended": ended, "pair_with": self.ids})
                    return
            time.sleep(self.poll)

    def arm(self, i: int, *a, **kw) -> list[dict]:
        self.wait(i)
        return arm(*a, **kw)


def _do_eval(run: Path, cand_id: str, cand_dir: Path, split: str, tag: str, scen_file: Path, fake: bool,
             lanes_first: bool = False) -> list[dict]:
    spec = json.loads(scen_file.read_text())
    scenarios, reps = spec["scenarios"], int(spec["reps"])
    rd = run / "rounds" / cand_id
    rj = rd / "round.json"
    state = json.loads(rj.read_text()) if rj.exists() else {}
    round_dev = split == "dev" and (tag == "g0-dev" or tag.endswith(f"-{cand_id}-dev"))
    if round_dev:
        if not state.get("done"):
            state = do_round(run, cand_id, cand_dir, fake)
        if state.get("skills_invalid"):   # D59: a learned skill's training job failed: invalid, never scored
            why = f"learned skill not trained: {state['skills_invalid']}"
            event(run, {"event": "candidate-not-measured", "candidate": cand_id, "tag": tag, "reason": why})
            return no_change_rows([], scenarios, reps, tag, {"reason": why}, float(state.get("overhead_usd") or 0))
        outs = state.get("library_outs") or [state.get("library_out")]
        nn = len(outs)
        keep = _kept_nights(run, rd, cand_id, tag, nn)   # D95: a rig-voided night is no measurement
        if not keep:
            why = f"every night rig-voided (D95): {'; '.join(str(v.get('reason') or '') for v in night_void(rd).values())}"
            event(run, {"event": "candidate-not-measured", "candidate": cand_id, "tag": tag, "reason": why[:300]})
            return no_change_rows([], scenarios, reps, tag, {"reason": why}, float(state.get("overhead_usd") or 0))
        libs = [Path(outs[k]) for k in keep if outs[k]]
        nc = no_change_marker(run, rd, cand_id, cand_dir, libs)
        plan_round_arms(run, rd, cand_id, cand_dir, fake, outs, keep)   # scoring plan: every kept night's arms planned
        want = set(scenarios)
        offs = [[r for r in _arm_rows(rd, "dev-off", k) if r["scenario"] in want] for k in keep]
        lean = on_nights()   # D122 item 4: only the on-nights' help-on rows count (a speculative pair's extra is ignored)
        ons = [[r for r in _arm_rows(rd, "dev-on", k) if r["scenario"] in want] if lean is None or k in lean else [] for k in keep]
        rows = mark_regression(to_runscores_nights(offs, ons, tag, float(state.get("overhead_usd") or 0),
                                                   night_ids=keep if night_gate_on() else None)) if all(offs) else []
        if nc:
            event(run, {"event": "candidate-not-measured", "candidate": cand_id, "tag": tag, "reason": nc["reason"]})
            return no_change_rows(rows, scenarios, reps, tag, nc, float(state.get("overhead_usd") or 0))
        return instrument_void(run, rd, cand_id, tag, rows)
    if not state.get("library_out"):
        raise SystemExit(f"{cand_id} has no round (library_out) to evaluate {tag} with")
    libs_all = [Path(x) for x in (state.get("library_outs") or [state["library_out"]])]
    keep = _kept_nights(run, rd, cand_id, tag, len(libs_all)) or list(range(len(libs_all)))   # D95
    sfx = lambda name, k: name if k == 0 else f"{name}-n{k}"  # noqa: E731
    nk = lambda k: nightk(k, len(libs_all))  # noqa: E731 - arms keep their night's own name and index
    libs = [(k, libs_all[k]) for k in keep]
    if split == "dev":  # champion re-score / final dev: same cells, the libraries its own nights produced
        xk = {"job_extra": {"lanes_first": True}} if lanes_first else {}   # D105: the champion repeat, first in line
        if spec.get("night_ids") is not None:   # D122 (exam night_gate; era2-l11-gate-fix, review item 2): the libraries the
            ids = [int(p) for p in spec["night_ids"]]   # stored rows hold, by night id (never a kept-list place)
            if not ids or any(p < 0 or p >= len(libs_all) or not libs_all[p] for p in ids) or len(set(ids)) != len(ids):
                raise SystemExit(f"{cand_id} {tag}: night_ids {ids} do not name distinct libraries of {len(libs_all)}")
            late = sorted(set(ids) - set(keep))
            if late:   # a D95 ruling written after the stored rows were scored: the stored rows still hold these nights
                event(run, {"event": "night-void-after-stored", "candidate": cand_id, "tag": tag, "nights": late,
                            "reason": "re-scored as the stored rows hold them (D122: a later ruling never shifts the pool)"})
            libs = [(k, libs_all[k]) for k in ids]
        elif spec.get("night_positions") is not None:   # D122 (exam night_gate; pack.ts writes it): only these kept libraries
            pos = [int(p) for p in spec["night_positions"]]
            if not pos or any(p < 0 or p >= len(libs) for p in pos) or len(set(pos)) != len(pos):
                raise SystemExit(f"{cand_id} {tag}: night_positions {pos} do not name distinct kept libraries of {len(libs)}")
            libs = [libs[p] for p in pos]
        off_cells = dev_off_cells(scenarios, reps)
        on_cells = cells_for("dev", static_only(scenarios), EXAM.get("dev_on_reps", [0]))   # L13: no dynamics help-on
        rerun = spec.get("cells") is not None   # D113 rule 3: the champion repeat's one rerun runs only its missing cells
        if rerun:
            only = {str(x) for x in spec["cells"]}
            off_cells = [c for c in off_cells if f"{c['scenario']}#{c['rep']}" in only]
            on_cells = [c for c in on_cells if f"{c['scenario']}#{c['rep']}" in only]
        pair = spec.get("pair_with")   # champion_repeat.lanes "paired" (era2-l11-interleave): PairedRelease
        if pair is not None and (not isinstance(pair, list) or not pair or not all(isinstance(x, str) and x for x in pair)
                                 or lanes_first):
            raise SystemExit(f"{cand_id} {tag}: pair_with {pair!r} must name the generation's rounds (and no --lanes-first)")
        go = PairedRelease(run, cand_id, tag, pair) if pair is not None else None
        sub = (lambda ex, i, *a, **kw: ex.submit(go.arm, i, *a, **kw)) if go else (lambda ex, i, *a, **kw: ex.submit(arm, *a, **kw))  # noqa: E731
        with cf.ThreadPoolExecutor(2 * len(libs)) as ex:
            offs = [sub(ex, i, run, cand_id, f"{tag}-off", "dev", off_cells, lib, False,
                        cand_dir, fake, sfx(f"{tag}-off", k), night=nk(k), **xk) for i, (k, lib) in enumerate(libs)]
            lean = on_nights()   # D122 item 4: help-on only for the libraries of the exam's on-nights (None: every one)
            ons = [sub(ex, i, run, cand_id, f"{tag}-on", "dev", on_cells, lib,
                       True, cand_dir, fake, sfx(f"{tag}-on", k), night=nk(k), **xk)
                   if (on_cells or not rerun) and (lean is None or k in lean) else None
                   for i, (k, lib) in enumerate(libs)]   # (a rerun with no on cell left: no empty lane job)
            return mark_regression(to_runscores_nights([plan_rows(run, f.result(), "dev") for f in offs],
                                                       [plan_rows(run, f.result(), "dev") if f else [] for f in ons], tag,
                                                       night_ids=[k for k, _ in libs] if night_gate_on() else None))
    if split in ("guard", "heldout"):
        cells = guard_cells(scenarios, reps) if split == "guard" else heldout_cells(run, scenarios, fake)
        if split == "guard":   # D63: an arm gen 0's round ran early is used only for exactly these cells
            for k, _lib in libs:
                sig = rd / "arms" / f"{sfx(tag, k)}.cells.json"
                if sig.exists() and json.loads(sig.read_text()) != cells_sig(cells):
                    stale = f".stale-{int(time.time())}"
                    for p in (rd / "arms" / f"{sfx(tag, k)}.json", sig):
                        if p.exists():
                            p.rename(p.with_name(p.name + stale))
                    log(f"{cand_id} {tag}: the early guard arm ran other cells; re-running it")
        real = {(c["scenario"], c["rep"]): c.get("real_scenario") or c["scenario"] for c in cells}
        with cf.ThreadPoolExecutor(len(libs)) as ex:
            futs = [ex.submit(arm, run, cand_id, tag, split, cells, lib, False, cand_dir, fake, sfx(tag, k),
                              night=nk(k)) for k, lib in libs]
            per = [plan_rows(run, f.result(), split) if split == "guard" else f.result() for f in futs]
        if split == "heldout":   # R2-AS4-S2: one more scored attempt of apparatus-invalid sealed cell-nights, before any merge or score
            per = sealed_completion(run, cand_id, tag, cells, libs, per, cand_dir, fake, sfx, nk)
        # R2-AS4-S1 v4: the score inputs of a sealed static-only held-out arm hold only exact released cells, on every
        # night (night 0 included), before the merge; every other arm: `per` itself
        rows = to_runscores_nights(static_score_inputs(cells, per) if split == "heldout" else per, [], tag)
        if split == "heldout":   # R2-AS4-S1 v3: the raw per-night lane facts (class, duplicates, gaps) on the merged rows
            rows = static_lane_facts(cells, per, rows, [k for k, _ in libs], run, cand_id, tag)
        return mark_regression(rows, real) if split == "heldout" else rows
    raise SystemExit(f"unknown split {split}")


def sealed_completion(run: Path, cand_id: str, tag: str, cells: list[dict], libs: list[tuple[int, Path]],
                      per: list[list[dict]], cand_dir: Path, fake: bool, sfx, nk) -> list[list[dict]]:
    """R2-AS4-S2 (stage/sealedcomplete.py; switch pack/freeze-manifest.lineage-<N>.json `sealed_completion`): on the
    static-only exam with the switch on, each missing sealed cell-night of this final held-out arm, and each invalid one
    whose reason is apparatus-class (v2 allow-list), gets one more scored attempt - the same released cell and seed, the same night's library, the same lane-job code, max_attempts 1,
    its own arm cache `<arm>-complete` - before the D27 merge scores any row. Off, or any other exam: `per` unchanged."""
    lin = run.name.split("-")[-1]
    on = SCOMP.switch(EXAM, int(lin) if lin.isdigit() else None)
    if not on:
        return per

    def rerun(i: int, todo: list[dict]) -> list[dict]:
        k, lib = libs[i]
        return arm(run, cand_id, tag, "heldout", todo, lib, False, cand_dir, fake, f"{sfx(tag, k)}-complete",
                   night=nk(k), job_extra={"max_attempts": 1})

    def cached(i: int) -> tuple[list[dict], float] | None:
        """(rows, mtime) of the re-run's own arm cache, or None. v2: never trusted by its name - stage/sealedcomplete.py
        checks every row against the durable reservation (cell, seed, night, library sha256) and the recorded sha256."""
        p = run / "rounds" / cand_id / "arms" / f"{sfx(tag, libs[i][0])}-complete.json"
        return (json.loads(p.read_text()), p.stat().st_mtime) if p.is_file() else None

    out, rec = SCOMP.complete(run, cand_id, tag, cells, [k for k, _ in libs], per, rerun, event, cached,
                              [SCOMP.lib_sha256(lib) for _, lib in libs])
    log(f"{cand_id} {tag}: sealed completion: {rec['retries']} cell-night re-run(s) in {rec['launches']} lane job(s), "
        f"{rec['rerun_wall_s']:.1f} s wall, {rec['recovered']} recovered, {rec['still_invalid']} still invalid"
        + (f"; by code family: {', '.join(f'{f} {k}' for f, k in rec['by_family'].items())}" if rec.get("by_family") else ""))
    return out


def _is_strict_heldout_resume(run: Path) -> bool:
    """True on L14+ or any exam using static_heldout_ref / first_time_heldout_ref / dynamics heldout_draw
    (Gate 6 #3: fail closed on missing/null cache-binding receipts on L14 reference path; unchanged on L1-L13)."""
    if EXAM.get("static_heldout_ref") or EXAM.get("first_time_heldout_ref"):
        return True
    if (DC.block(EXAM) or {}).get("heldout_draw") or (DC.block(EXAM) or {}).get("heldout_tokens_file"):
        return True
    try:
        lin = int(run.name.split("-")[-1])
        if lin >= 14:
            return True
    except ValueError:
        pass
    return False


def heldout_cells(run: Path, tokens: list[str], fake: bool) -> list[dict]:
    """Token -> {scenario, seeds} from the Vault's release (final only). Rows keep the TOKEN as scenario id. First-time
    held-out tokens (F..., D44) come from the Vault's first-time release (packages into RUN/heldout/tasks/). Known
    dynamics held-out tokens (D..., R2-AS4) come from the Vault's separate dynamics release (RUN/heldout/dyn-cells.json)."""
    if os.environ.get("JH_REHEARSE_OUT"):   # scripts/rehearse.py (D106): a rehearsal never releases a held-out cell
        from stage import rehearsecap as RC  # noqa: PLC0415
        raise RC.RehearsalRefused("a rehearsal never releases held-out cells (the Vault is never read)")
    dyn = [t for t in tokens if DC.is_dyn_token(t)]
    if dyn:
        other = [t for t in tokens if not DC.is_dyn_token(t)]
        return (heldout_cells(run, other, fake) if other else []) + dyn_heldout_cells(run, dyn, fake)
    ft = [t for t in tokens if FT.is_ft_token(t)]
    if ft:
        known = [t for t in tokens if not FT.is_ft_token(t)]
        return (heldout_cells(run, known, fake) if known else []) + ft_heldout_cells(run, ft, fake)
    path = run / "heldout" / "cells.json"
    if fake and not path.exists() and not fake_vault():
        return [{"scenario": t, "rep": r, "seed": 970000 + i * 10 + r, "real_scenario": f"{EXAM['task']}/nominal/reg"}
                for i, t in enumerate(tokens) for r in range(EXAM["reps"])]
    strict_l14 = _is_strict_heldout_resume(run)
    from vault import dynheld as dynv  # noqa: PLC0415
    if not path.exists():
        from vault.__main__ import main as vault_main  # noqa: PLC0415
        # Verify identity continuity across all three held-out releases before touching static held-out
        if strict_l14 or (run / "rounds").is_dir():
            dynv.check_identity_continuity(run, require_strict=strict_l14)
        cur_lin = run.name.split("-")[-1]
        ref = ((EXAM.get("static_heldout_ref") or {}).get("lineage"))
        argv = ["release", "--lineage", str(ref) if ref is not None else cur_lin, "--run", str(run)]
        if ref is not None and str(ref) != cur_lin:
            argv += ["--rule-lineage", cur_lin]
        rc = vault_main(argv)
        if rc != 0:
            raise RuntimeError(f"vault release failed with exit code {rc}")
    # Gate 6 #3: on L14 reference path, cached payload MUST have a complete matching local receipt AND
    # cross-release identity continuity BEFORE dispatching any jobs (never silently skip missing/null fields!).
    if strict_l14:
        dynv.check_cached_payload_receipt(run, path, "vault-release.json", require_strict=True)
        dynv.check_identity_continuity(run, require_strict=True)
    elif (run / "vault-release.json").is_file():
        dynv.check_cached_payload_receipt(run, path, "vault-release.json", require_strict=False)
    m = json.loads(path.read_text())
    m = m.get("tokens", m)
    missing = [t for t in tokens if t not in m]
    if missing:
        raise ValueError(f"static held-out token(s) missing from {path}: {missing}")
    return [{"scenario": t, "rep": r, "seed": int(s), "real_scenario": m[t]["scenario"]}
            for t in tokens for r, s in enumerate(m[t]["seeds"])]


def dyn_heldout_cells(run: Path, tokens: list[str], fake: bool) -> list[dict]:
    """Known-dynamics held-out cells (R2-AS4) from RUN/heldout/dyn-cells.json (`vault dyn-release`, inside final only).
    Resolves real ordered `[(night, artifact_sha256)]` sets for both finalist (`state.champion`) and seed
    (`state.seed`) from `RUN/rounds/<id>/round.json` minus D95-voided nights and passes them explicitly to
    `vault dyn-release`. Interrupt-safe: if `RUN/heldout/dyn-cells.json` already exists from an interrupted final
    of the same run, verifies its bound artifact sets still match and resumes the exact predetermined tokens/seeds
    without calling `dyn-release` again or expanding access."""
    if os.environ.get("JH_REHEARSE_OUT"):
        from stage import rehearsecap as RC  # noqa: PLC0415
        raise RC.RehearsalRefused("a rehearsal never releases held-out cells (the Vault is never read)")
    path = run / "heldout" / DC.DYN_RELEASE
    if fake and not path.exists() and not fake_vault():
        scens = DC.scenarios(EXAM) or ["T1350/nominal/reg", "T1350/v:lat0/reg", "T1350/v:lat20/reg"]
        reps = int((DC.block(EXAM) or {}).get("heldout_reps") or 16)
        return [{"scenario": t, "rep": r, "seed": 977000 + i * 20 + r, "real_scenario": scens[i % len(scens)]}
                for i, t in enumerate(tokens) for r in range(reps)]
    from vault import dynheld as dynv  # noqa: PLC0415
    if not path.exists():
        from vault.__main__ import main as vault_main  # noqa: PLC0415
        bindings = dynv.check_identity_continuity(run, require_strict=True)
        lin = run.name.split("-")[-1]
        rc = vault_main([
            "dyn-release", "--lineage", lin, "--run", str(run),
            "--finalist-id", bindings["finalist_id"],
            "--finalist-artifacts-json", json.dumps(bindings["finalist_artifacts"]),
            "--seed-id", bindings["seed_id"],
            "--seed-artifacts-json", json.dumps(bindings["seed_artifacts"]),
        ])
        if rc != 0:
            raise RuntimeError(f"vault dyn-release failed with exit code {rc}")
    # Always verify existing/released dyn-cells.json matches current finalist/seed bindings, cells_sha256,
    # complete non-null receipt, AND identity continuity across all three held-out release markers before dispatch
    dynv.check_released_binding(run, path, require_complete_receipt=True)
    dynv.check_identity_continuity(run, require_strict=True)
    raw = json.loads(path.read_text())
    m = raw.get("tokens", raw)
    missing = [t for t in tokens if t not in m]
    if missing:
        raise ValueError(f"dynamics held-out token(s) missing from {path}: {missing}")
    cells = [{"scenario": t, "rep": r, "seed": int(s), "real_scenario": m[t]["scenario"]}
             for t in tokens for r, s in enumerate(m[t]["seeds"])]
    DC.check_dyn_release(path, cells)
    return cells


def fake_vault() -> bool:
    """JH_FAKE_VAULT=1 (offline end-to-end tests only): with --fake lanes, the final still releases held-out through the
    Vault CLI (whatever `aws` is on PATH; the Vault's own rules apply: registered rule of this run, final started)."""
    return os.environ.get("JH_FAKE_VAULT") == "1"


def ft_heldout_cells(run: Path, tokens: list[str], fake: bool) -> list[dict]:
    """First-time held-out cells from RUN/heldout/ft-cells.json (`vault ft-release`, inside the final only)."""
    if os.environ.get("JH_REHEARSE_OUT"):   # scripts/rehearse.py (D106): a rehearsal never releases a held-out cell
        from stage import rehearsecap as RC  # noqa: PLC0415
        raise RC.RehearsalRefused("a rehearsal never releases held-out cells (the Vault is never read)")
    path = run / "heldout" / "ft-cells.json"
    if fake and not path.exists() and not fake_vault():
        tids = sorted((FT.block(EXAM) or {}).get("tasks") or {}) or ["T399"]
        return [{"scenario": t, "rep": r, "seed": 975000 + i * 10 + r, "real_scenario": f"{tids[i % len(tids)]}/nominal/reg"}
                for i, t in enumerate(tokens) for r in range(FT.reps(EXAM) or 2)]
    strict_l14 = _is_strict_heldout_resume(run)
    from vault import dynheld as dynv  # noqa: PLC0415
    if not path.exists():
        from vault.__main__ import main as vault_main  # noqa: PLC0415
        if strict_l14 or (run / "rounds").is_dir():
            dynv.check_identity_continuity(run, require_strict=strict_l14)
        cur_lin = run.name.split("-")[-1]
        ref = ((EXAM.get("first_time_heldout_ref") or {}).get("lineage")
               or (EXAM.get("static_heldout_ref") or {}).get("lineage"))
        argv = ["ft-release", "--lineage", str(ref) if ref is not None else cur_lin, "--run", str(run)]
        if ref is not None and str(ref) != cur_lin:
            argv += ["--rule-lineage", cur_lin]
        rc = vault_main(argv)
        if rc != 0:
            raise RuntimeError(f"vault ft-release failed with exit code {rc}")
    if strict_l14:
        dynv.check_cached_payload_receipt(run, path, "vault-ft-release.json", require_strict=True)
        dynv.check_identity_continuity(run, require_strict=True)
    elif (run / "vault-ft-release.json").is_file():
        dynv.check_cached_payload_receipt(run, path, "vault-ft-release.json", require_strict=False)
    m = json.loads(path.read_text())
    m = m.get("tokens", m)
    missing = [t for t in tokens if t not in m]
    if missing:
        raise ValueError(f"first-time held-out token(s) missing from {path}: {missing}")
    return [{"scenario": t, "rep": r, "seed": int(s), "real_scenario": m[t]["scenario"]}
            for t in tokens for r, s in enumerate(m[t]["seeds"])]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["round", "eval", "base"])
    ap.add_argument("--run")
    ap.add_argument("--cand-id")
    ap.add_argument("--cand-dir")
    ap.add_argument("--split")
    ap.add_argument("--tag")
    ap.add_argument("--scenarios")
    ap.add_argument("--fake", action="store_true")
    ap.add_argument("--lanes-first", action="store_true",
                    help="eval only: the dev arms' lane jobs go first among scored arms (the champion repeat, D105)")
    a = ap.parse_args(argv)
    if a.cmd == "base":
        print(base_library())
        return 0
    run = Path(a.run).resolve()
    # D97: the run dir for stage.box.bundle_task_dirs (a Vault-released first-time-held-out package rides in the lane
    # bundle only with JH_RUN_DIR set; nothing set it, so lineage 7's final ran its F tokens on lanes without the
    # packages: KeyError on every cell). Before the release (every round and non-final eval) it changes nothing.
    os.environ.setdefault("JH_RUN_DIR", str(run))
    if a.cmd == "round":
        st = do_round(run, a.cand_id, Path(a.cand_dir), a.fake)
        if st.get("done"):   # D83 (lineage 6+, JH_REFERENCE_ARM): F_ref's arm, detached, right after gen 0's round
            try:
                from stage import refarm  # noqa: PLC0415
                refarm.maybe_spawn(run, os.environ.get("JH_GEN"), a.fake)
            except Exception as e:  # noqa: BLE001 - measurement only: never fails a round
                log(f"reference arm not started: {type(e).__name__}: {e}")
        print(json.dumps({"done": st.get("done"), "library_out": st.get("library_out")}))
        return 0
    rows = do_eval(run, a.cand_id, Path(a.cand_dir), a.split, a.tag, Path(a.scenarios), a.fake,
                   **({"lanes_first": True} if a.lanes_first else {}))
    print(json.dumps(rows))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
