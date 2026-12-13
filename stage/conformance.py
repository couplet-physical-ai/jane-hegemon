"""Exam conformance (overseer, Nov 19): what this lineage's processes and its boxes ACTUALLY run, key by key, against
the lineage exam file. Lineage 4 ran three generations' worth of lanes on lab cb81121 although its exam pins cce64b7:
the frozen stage/exam.py reads `lab_commit` from pack/exam.json (lineage 1's), and nothing compared the box with the
exam because the host side looked right. This module is that comparison.

Two halves:
- host: every reader of an exam key in this process, called as the round calls it (stage.exam.lab_commit, the round's
  EXAM, stage.box install keys, veil.logs reflex key, the night runtime's lab, night.run / night.jlbuild exam readers,
  the round's job keys), each against the value in the lineage exam file (JH_EXAM);
- boxes: one bounded ssh probe per ready box of the lineage's campaign. Effective values come from what the box ran:
  READY.json, the lab tree's REVISION.json, the cwd of running episodes, and the lane scripts and plans of THIS
  lineage's lanes since the baseline (lane.sh: lab dir and bundle on PYTHONPATH; plan.json: hooks, lab dressing and
  lighting, camera model, kit restore/dressing and task.json sha, VLA recording), plus the dressing layer id computed
  in the box's own bundle.

`gate()` (stage/round.py `do_round`, lineage 4+, JH_CONFORMANCE=0 turns it off) runs it once per generation:
runs/<lineage>/conformance/gen-<g>.json and one `exam-conformance` event. No holds (the operator): a mismatch of the LIVE
apparatus (host readers, the compile path, a box's lab / READY / running work / dressing layer) is repaired once (the
process env; each offending box re-staged: off-lab processes and orphan servers killed by exact pid, lab prepared,
bundle synced; a box that still fails is drained with `fleet down --box`) and re-probed. Conformant after that: the
round goes on, the repair goes to change-ledger.jsonl, and off-spec HISTORY (lanes and nights that already ran) or a
host env repair also to runs/<lineage>/CONFORMANCE-REVIEW for Hegemon's heartbeat check. Still failing: hold =
CONFORMANCE-FAILED + `exam-conformance` {held: true} + a RuntimeError (the round fails closed; scripts/lineages.py
holds instead of crash-restarting and puts it on LAST.md line 1); Hegemon's heartbeat check reads the file at once.
An unreachable box is a warning, never a pass for that box. Lanes before a recorded correction are excluded by
runs/<lineage>/conformance/baseline.json {"since": ISO, "why": ...}.

CLI: python3 -m stage.conformance --run /data/jane-hegemon/runs/lineage-4 [--tag manual] [--no-boxes] -> exit 2 on a
mismatch. Read-only everywhere except the run dir's conformance/ files (and CONFORMANCE-FAILED from gate()).
"""
from __future__ import annotations

import argparse
import calendar
import concurrent.futures as cf
import fcntl
import hashlib
import json
import os
import re
import sys
import time
from pathlib import Path

from stage import viewspec as VS

REPO = Path(__file__).resolve().parents[1]
FLEET_STATUS = Path(os.environ.get("JH_FLEET_STATUS", "/data/jane-hegemon/fleet/status.json"))
BOX_TIMEOUT_S = 120
WINDOW_S = 12 * 3600          # lanes considered when no baseline is newer
FAILED = "CONFORMANCE-FAILED"


def iso(t: float | None = None) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() if t is None else t))


def parse_iso(s: str) -> float:
    return float(calendar.timegm(time.strptime(s[:19], "%Y-%m-%dT%H:%M:%S")))


def lineage_of(run: Path) -> int | None:
    m = re.fullmatch(r"lineage-(\d+)", Path(run).name)
    return int(m.group(1)) if m else None


def load_exam(path: str | os.PathLike | None = None, run: Path | None = None) -> tuple[Path, dict]:
    """The exam the lineage is measured on: `path`, else pack/exams/lineage-<n>.json of the run dir (never JH_EXAM
    alone: a wrong JH_EXAM is one of the things checked), else JH_EXAM, else pack/exam.json."""
    n = lineage_of(run) if run is not None else None
    lin = REPO / "pack" / "exams" / f"lineage-{n}.json" if n is not None else None
    p = Path(path) if path else (lin if lin is not None and lin.exists() else
                                 Path(os.environ.get("JH_EXAM") or REPO / "pack" / "exam.json"))
    return p, json.loads(p.read_text())


# --------------------------------------------------------------------------------------------- expected values
def expected(exam: dict) -> dict:
    """The box-relevant exam keys, as values the probes report. Absent keys are expected absent (None)."""
    from stage import round as R  # noqa: PLC0415 - reads JH_EXAM at import; its helpers are pure functions of `exam`
    night = exam.get("night") or {}
    vla = exam.get("vla") or {}
    base = R.LIBERR_HOOK if R.exam_library_rust(exam) else (
        R.REPEAT_HOOK if "repeat_family" in (exam.get("escalation_triggers") or ()) or
        R.exam_camera_model(exam) in R.HOOK_CAMERAS else "floor.hook:make_hook")
    hooks = {base} | ({"floor.vla:make_hook"} if vla else set()) | ({"floor.vlm:make_hook"} if exam.get("vlm") else set())
    from stage import touchspec as TS  # noqa: PLC0415 - D99: an Era-2 exam adds floor.touch to every floor cell
    if TS.era(exam) >= 2:
        hooks |= {TS.TOUCH_HOOK}
    if VS.view(exam) == "narrow":   # D108 rule 3: a narrow exam adds floor.view to every library cell
        hooks |= {VS.VIEW_HOOK}
    from stage import wallcap as WC  # noqa: PLC0415 - L12 boundary: episode_wall adds the live policy clock hook
    if WC.key(exam):
        hooks |= {WC.CLOCK_HOOK}
    from stage import blowupcheck as BC  # noqa: PLC0415 - L12: blowup_check adds the prop watch of a non-kit floor cell
    if BC.key(exam):
        hooks |= {BC.PROPWATCH_HOOK}
    rec = vla.get("record") or {}
    return {
        "lab_commit": str(exam.get("lab_commit") or ""),
        "hooks_allowed": sorted(hooks),
        # D108 rule 3 (lineage 10+): only with the key, so a lineage without it reports exactly as before
        **({"library_view": "narrow"} if VS.view(exam) == "narrow" else {}),
        "lab_dressing": R.exam_lab_dressing(exam),
        "lab_lighting": R.exam_lab_lighting(exam),
        "camera_model": R.exam_camera_model(exam),
        "kit_restore_branch": bool(R.exam_kit_restore(exam)),
        "kit_dressing": R.exam_kit_dressing(exam),
        "vla_record": {"hz": rec.get("hz"), "px": rec.get("px")} if rec.get("train_cells") else None,
        "blowup": exam.get("blowup"),
        "backend": exam.get("backend", "isaac"),
        **__import__("stage.bootconf", fromlist=["expected"]).expected(exam),   # D109 rule 2: only with the key lane_boot
        "reflex_key": (exam.get("veil") or {}).get("reflex_key"),
        "night_library": night.get("library"),
        "night_gpu_train": night.get("gpu_train"),
        "world": world_values(exam),
        # D108 rule 7 (lineage 10+): only with the key, so a lineage without it reports exactly as before
        **({"task_packages": exam["task_packages"]} if exam.get("task_packages") else {}),
    }


# The lineage-10 world (D99 notes 8, 17, 20; D103; lineages/lineage-10/world.md): lab world-l10 0c2757a makes these the
# lab's defaults. An exam that names its world (`world_marker.values`) gets rows that catch a box or a lane running the
# old values (a lab tree with the old cell defaults, LAB_RESQUEEZE=0 in a lane or a running server, a task asking a
# world key with another value). Lineages 1-9 have no such key: no rows.
WORLD_KEYS = ("finger_pads", "actuators", "LAB_RESQUEEZE")
LAB_ROOT = Path(os.environ.get("JH_LAB_ROOT", "/data/jane-hegemon/lab"))
CELL_DEFAULT = re.compile(r'^\s*string (finger_pads|actuators) = "([^"]*)"', re.M)
RESQUEEZE_DEFAULT = re.compile(r'os\.environ\.get\("LAB_RESQUEEZE", "([^"]*)"\)')


def world_values(exam: dict) -> dict | None:
    """{finger_pads, actuators, LAB_RESQUEEZE} the exam's world asks for (`world_marker.values`), else None."""
    v = ((exam.get("world_marker") or {}).get("values")) or None
    return {k: (None if v.get(k) is None else str(v.get(k))) for k in WORLD_KEYS} if isinstance(v, dict) else None


def lab_world(lab_dir: Path) -> dict:
    """A lab tree's world defaults: the cell's default finger_pads / actuators variant selections
    (robots/openyam_cell.usda) and the executor's LAB_RESQUEEZE default (robots/lab_autonomy/executor.py)."""
    out: dict = {"finger_pads": None, "actuators": None, "LAB_RESQUEEZE": None}
    try:
        for k, v in CELL_DEFAULT.findall((Path(lab_dir) / "robots/openyam_cell.usda").read_text()):
            out[k] = out[k] or v      # the first selection in the file is the cell's default
    except OSError as e:
        out["error"] = f"cell: {e!r}"[:200]
    try:
        m = RESQUEEZE_DEFAULT.search((Path(lab_dir) / "robots/lab_autonomy/executor.py").read_text())
        out["LAB_RESQUEEZE"] = m.group(1) if m else "0 (no default: before the fix)"
    except OSError as e:
        out["error"] = f"executor: {e!r}"[:200]
    return out


def task_world_problems(exam: dict, want: dict) -> list[str]:
    """Exam tasks whose task.json asks a world key with another value than the exam's world (tasks/kit/stage.py writes
    finger_pads / actuators / resqueeze into the stage only when task.json has them)."""
    bad = []
    for blk in ("first_time", "graduated"):
        for tid in sorted((exam.get(blk) or {}).get("tasks") or {}):
            try:
                tj = json.loads((REPO / "tasks" / tid / "task.json").read_text())
            except (OSError, ValueError):
                continue
            for k, tk in (("finger_pads", "finger_pads"), ("actuators", "actuators")):
                if tj.get(tk) is not None and str(tj[tk]) != want.get(k):
                    bad.append(f"{tid} {tk}={tj[tk]}")
            if "resqueeze" in tj and bool(tj["resqueeze"]) != (want.get("LAB_RESQUEEZE") == "1"):
                bad.append(f"{tid} resqueeze={tj['resqueeze']}")
    return bad


PHYSICS_KEYS = ("physics_hz", "position_iterations")   # lineage 12+ world_marker.values (the lab-wide rate / count)
SCENE_ATTR = re.compile(r"physxScene:(timeStepsPerSecond|minPositionIterationCount|maxPositionIterationCount) = (\d+)")


def physics_wanted(exam: dict) -> dict | None:
    """{physics_hz, position_iterations} the exam's world names (world_marker.values, lineage 12+: 480 Hz, 64
    scene-wide), else None (lineages 1-11: no row)."""
    v = ((exam.get("world_marker") or {}).get("values")) or {}
    if not any(k in v for k in PHYSICS_KEYS):
        return None
    return {k: (None if v.get(k) is None else int(v[k])) for k in PHYSICS_KEYS}


def lab_physics(lab_dir: Path) -> dict:
    """A lab tree's scene physics as every episode stage copies it (tasks/kit/stage.py lab_parts: the lab stage's
    PhysicsScene): timeStepsPerSecond, and the scene-wide position count when min == max (the clamp every body's own
    count goes into; None when the stage leaves it to the bodies)."""
    try:
        a = dict(SCENE_ATTR.findall((Path(lab_dir) / "scenes/stage/physical_ai_lab_stage.usda").read_text()))
    except OSError as e:
        return {"error": f"lab stage: {e!r}"[:200]}
    lo, hi = a.get("minPositionIterationCount"), a.get("maxPositionIterationCount")
    return {"physics_hz": int(a["timeStepsPerSecond"]) if "timeStepsPerSecond" in a else None,
            "position_iterations": int(lo) if lo is not None and lo == hi else None}


def colour_problems(exam: dict) -> list[str]:
    """Lineage 12+ (exam `tasks_kit.colour` / `world_marker.values.kit_colour` "linear": the kit colour fix): public exam
    tasks whose setting layer is not decoded (tasks/kit/colour.py stamp; fix: python3 -m tasks.kit.colourfix TID).
    Sealed held-out tasks are not in this checkout: their packages are checked where they are built."""
    from tasks.kit.colour import text_is_linear  # noqa: PLC0415
    bad = []
    for blk in ("first_time", "graduated", "first_time_carry"):
        for tid in sorted((exam.get(blk) or {}).get("tasks") or {}):
            p = REPO / "tasks" / tid / "isaac" / "setting.usda"
            if p.exists() and not text_is_linear(p.read_text()):
                bad.append(tid)
    return bad


def kit_colour_wanted(exam: dict) -> bool:
    return "linear" in ((exam.get("tasks_kit") or {}).get("colour"),
                        ((exam.get("world_marker") or {}).get("values") or {}).get("kit_colour"))


def task_json_shas(exam: dict) -> dict:
    """{TID: sha256 of tasks/<TID>/task.json in this checkout} for every first-time and graduated task of the exam."""
    out = {}
    for blk in ("first_time", "graduated"):
        for tid in ((exam.get(blk) or {}).get("tasks") or {}):
            p = REPO / "tasks" / tid / "task.json"
            if p.exists():
                out[tid] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


# --------------------------------------------------------------------------------------------- host half
CORE_VOID_KEY = "hegemon core records a void generation (core/pack.ts VOID_GENERATION_HOOK; hegemon 78d374e5+, D113)"


def core_void_hook() -> bool:
    """D113 (lineage 10+): does the hegemon core the lineage runs (HEGEMON_CORE, as lineage.sh: ~/src/hegemon/core/cli.ts)
    record a void generation (PR #18 = 78d374e5: `export const VOID_GENERATION_HOOK = true` in core/pack.ts)? An older
    core records a void generation as "champion retained" and moves the streak."""
    from stage import workspace  # noqa: PLC0415 - HEGEMON_CORE, else the sibling ../hegemon, else ~/src/hegemon
    core = workspace.core_cli().parent
    return bool(re.search(r"export\s+const\s+VOID_GENERATION_HOOK\s*=\s*true", (core / "pack.ts").read_text()))


def host_checks(exam_path: Path, exam: dict, run: Path | None = None) -> list[dict]:
    """Each in-process reader of an exam key against the exam file. Never raises: a reader that fails is a mismatch."""
    exp = expected(exam)
    out: list[dict] = []

    def chk(key: str, want, fn) -> None:
        try:
            have = fn()
        except Exception as e:  # noqa: BLE001 - a reader that cannot answer is not conformant
            have = f"error: {e!r}"[:300]
        out.append({"where": "host", "key": key, "want": want, "have": have, "ok": have == want})

    n = lineage_of(run) if run else None
    if n is not None:   # JH_EXAM is this lineage's exam file (by content: the live checkout or a worktree)
        lin = REPO / "pack" / "exams" / f"lineage-{n}.json"
        lin = lin if lin.exists() else REPO / "pack" / "exam.json"
        sha = lambda p: hashlib.sha256(Path(p).read_bytes()).hexdigest()[:16]  # noqa: E731
        chk(f"JH_EXAM is {lin.name}", sha(lin),
            lambda: sha(os.environ["JH_EXAM"]) if os.environ.get("JH_EXAM") else "JH_EXAM unset")
    from stage import exam as X  # noqa: PLC0415
    chk("lab_commit (stage.exam.lab_commit, frozen)", exp["lab_commit"], X.lab_commit)
    from stage import round as R  # noqa: PLC0415
    chk("round EXAM is the exam file", True, lambda: R.EXAM == exam)
    chk("round job lab_commit", exp["lab_commit"], lambda: str(R.EXAM.get("lab_commit") or X.lab_commit()))
    chk("round job blowup", exp["blowup"], lambda: R.exam_job_keys(R.EXAM).get("blowup", R.EXAM.get("blowup")))
    if exam.get("blowup_check"):   # lineage 12+: the lane path's fail-loud blow-up check (stage/blowupcheck.py)
        chk("round job blowup_check", exam["blowup_check"], lambda: R.exam_job_keys(R.EXAM).get("blowup_check"))
    if exam.get("episode_wall"):   # L12 boundary: episode wall caps at 480 x 64 (stage/wallcap.py)
        chk("round job episode_wall", exam["episode_wall"], lambda: R.exam_job_keys(R.EXAM).get("episode_wall"))
    if exam.get("deep_contact_audit"):   # R21 lane audit, report-only (stage/deepcontact.py)
        chk("round job deep_contact_audit", exam["deep_contact_audit"], lambda: R.exam_job_keys(R.EXAM).get("deep_contact_audit"))
    if exam.get("invalid_task_gate"):   # L12 boundary: every RunScore carries its INVALID episode count (pack/invalidgate.ts)
        chk("round invalid_task_gate max_frac", exam["invalid_task_gate"].get("max_frac"), lambda: R.invalid_gate(R.EXAM))
    chk("round job backend", exp["backend"], lambda: R.EXAM.get("backend", "isaac"))
    from stage import bootconf as BC  # noqa: PLC0415 - D109 rule 2: rows only with the key `lane_boot`
    for name, want, fn in BC.host_checks(exp):
        chk(name, want, fn)
    if (exam.get("champion_repeat") or {}).get("gate"):   # D113: the gate fails closed only on a core with the hook
        chk(CORE_VOID_KEY, True, core_void_hook)   # (the boundary checklist: a mismatch = lineage n is not started)
    from stage import l11keys as LK  # noqa: PLC0415 - lineage 11+ only (era2-l11-gate-fix; review2: any of the keys)
    if LK.any_key(exam):
        for name, want, fn in LK.host_checks(exam):
            chk(name, want, fn)
    from stage import reqcand as RQ  # noqa: PLC0415 - D134 item 5: only with the key required_candidate
    for name, want, fn in RQ.host_checks(exam):
        chk(name, want, fn)
    from stage import box as B  # noqa: PLC0415
    from night import jlbuild as JL  # noqa: PLC0415
    want_lib = JL.check_key(exp["night_library"]) if exp["night_library"] else None
    chk("night.library (stage.box install)", want_lib, B.library_key)
    chk("night.gpu_train (stage.box install)", exp["night_gpu_train"], B.gpu_train_key)
    chk("night.library (night.jlbuild)", JL.check_key(exp["night_library"] or {}), lambda: JL._exam_key(None))
    from night import run as NR  # noqa: PLC0415
    chk("night exam (night.run.exam_file)", True, lambda: NR.exam_file() == exam)
    from night import sandbox as SB  # noqa: PLC0415
    chk("night runtime lab_commit (night.sandbox)", exp["lab_commit"] or "HEAD",
        lambda: SB.RuntimeSources.from_settings(None).lab_commit)
    chk("night runtime lab (night.sandbox.runtime_key: what the next night stages)", True,
        lambda: SB.runtime_key(SB.RuntimeSources.from_settings(None))[1]["lab_commit"].startswith(exp["lab_commit"] or "~"))
    from veil import logs as VL  # noqa: PLC0415
    chk("veil.reflex_key (veil.logs)", exp["reflex_key"], VL.exam_reflex_key)
    if exp["world"]:   # lineage 10+: the world the exam names (world_marker.values)
        lab = exp["lab_commit"]
        chk(f"lab tree world defaults (host {LAB_ROOT}/{lab})", exp["world"],
            lambda: {k: v for k, v in lab_world(LAB_ROOT / lab).items() if k in WORLD_KEYS or k == "error"})
        chk("LAB_RESQUEEZE in this process (absent = the lab's default)", True,
            lambda: os.environ.get("LAB_RESQUEEZE") in (None, exp["world"]["LAB_RESQUEEZE"]))
        chk("exam tasks' world keys (task.json finger_pads / actuators / resqueeze)", [],
            lambda: task_world_problems(exam, exp["world"]))
    pw = physics_wanted(exam)
    if pw:   # lineage 12+: the lab-wide rate and count the world names, in the lab tree every episode stage copies
        lab = exp["lab_commit"]
        chk(f"lab tree physics (host {LAB_ROOT}/{lab}/scenes/stage/physical_ai_lab_stage.usda)", pw,
            lambda: lab_physics(LAB_ROOT / lab))
    from stage import cookgate as CG  # noqa: PLC0415 - lineage 12+ (jh-l12-cookguard): no night on a cooking-short lab
    if CG.wanted(exam):   # the lab's tools/cookcheck.py on the lanes' lab tree; fails closed (boundary checklist, gate)
        lab = exp["lab_commit"]
        chk(f"{CG.KEY} (host {LAB_ROOT}/{lab})", "ok", lambda: CG.verdict(LAB_ROOT / lab))
    if kit_colour_wanted(exam):   # lineage 12+: the kit colour fix (lineages 1-11 have no such key: no rows)
        chk("exam tasks' setting layers decoded (tasks_kit.colour / world_marker.values.kit_colour)", [],
            lambda: colour_problems(exam))
        chk("exam tasks_kit.colour and world_marker.values.kit_colour agree", "linear",
            lambda: ((exam.get("tasks_kit") or {}).get("colour") if (exam.get("tasks_kit") or {}).get("colour") ==
                     ((exam.get("world_marker") or {}).get("values") or {}).get("kit_colour") else "disagree"))
    for name, want, fn in compiled_checks(exam, exp):
        chk(name, want, fn)
    return out


def compiled_checks(exam: dict, exp: dict) -> list[tuple]:
    """The round's own compile path (stage/round.py run_cells with the lanes stubbed: nothing launches) for one known
    dev cell, one known train cell and one first-time dev cell: the job and the specs the boxes would receive."""
    import tempfile  # noqa: PLC0415
    from unittest import mock  # noqa: PLC0415
    from stage import lanes as L  # noqa: PLC0415
    from stage import round as R  # noqa: PLC0415
    from stage import firsttime as FT  # noqa: PLC0415
    lib = Path(os.environ.get("JH_BASE_LIBRARY") or "/data/jane-hegemon/libs/jl-seed-f21cf688-hybrid-rs")
    task = exam.get("task", "P4a")
    seeds = exam.get("seeds") or {}
    known_dev = [{"scenario": f"{task}/nominal/reg", "rep": 0, "seed": int(seeds.get("dev_base", 960010))}]
    known_train = [{"scenario": f"{task}/nominal/hard", "rep": 0, "seed": int(seeds.get("train_base", 940100))}]
    ft = []
    for tid, spec in sorted(((exam.get("first_time") or {}).get("tasks") or {}).items())[:1]:
        sc = FT.task_scenarios(tid, spec)[0]
        ft = [{"scenario": sc, "rep": 0, "seed": FT.seed_of("dev", spec, sc, 0)}]
    jobs: dict = {}

    def compile_job(name, phase, split, cells, l2_on):
        def go():
            if name not in jobs:
                with tempfile.TemporaryDirectory() as td, \
                        mock.patch.object(L, "run_job", side_effect=lambda job: jobs.setdefault(name, job) and []):
                    R.run_cells(Path(td) / "run", "conformance", phase, split, cells, lib, l2_on, None, False,
                                Path(td) / "out")
            return jobs[name]
        return go

    dev = compile_job("dev", "dev-off", "dev", known_dev + ft, False)
    day = compile_job("day", "day", "train", known_train, True)
    allowed = set(exp["hooks_allowed"])
    rec = exp["vla_record"]
    rows = [
        ("compiled job lab_commit", exp["lab_commit"], lambda: dev().get("lab_commit")),
        ("compiled job blowup", exp["blowup"], lambda: dev().get("blowup")),
        *([("compiled job blowup_check", exam["blowup_check"], lambda: dev().get("blowup_check")),
           ("compiled kit cells watch every prop (params.kit.watch)", True,
            lambda: all(((c.get("params") or {}).get("kit") or {}).get("watch") == exam["blowup_check"]
                        for c in dev()["cells"] if isinstance((c.get("params") or {}).get("kit"), dict)))]
          if exam.get("blowup_check") else []),
        *([("compiled job episode_wall", exam["episode_wall"], lambda: dev().get("episode_wall"))]
          if exam.get("episode_wall") else []),
        *([("compiled job deep_contact_audit", exam["deep_contact_audit"], lambda: dev().get("deep_contact_audit"))]
          if exam.get("deep_contact_audit") else []),
        ("compiled job backend", exp["backend"], lambda: dev().get("backend")),
        *__import__("stage.bootconf", fromlist=["compiled_rows"]).compiled_rows(exp, dev),   # D109 rule 2, key only
        ("compiled hooks within the exam's", True,
         lambda: all(set(c.get("hooks") or []) <= allowed for c in dev()["cells"] + day()["cells"])),

        ("compiled P4a lab_dressing", exp["lab_dressing"],
         lambda: next((c.get("lab_dressing") for c in dev()["cells"] if c.get("task") == task), None)),
        ("compiled P4a lab_lighting", exp["lab_lighting"],
         lambda: next((c.get("lab_lighting") for c in dev()["cells"] if c.get("task") == task), None)),
        ("compiled train VLA recording", rec,
         lambda: (lambda r: {"hz": r.get("hz"), "px": r.get("px")} if r else None)(
             (day()["cells"][0].get("floor") or {}).get("vla_record"))),
    ]
    if exp.get("library_view"):   # D108 rule 3: every library cell carries the exam's view (crystal.view + floor.view first)
        rows += [("compiled library view", {exp["library_view"]},
                  lambda: {("narrow" if (c["crystal"].get("view") == "narrow" and
                                         (c.get("hooks") or [""])[0] == VS.VIEW_HOOK) else "wide")
                           for c in dev()["cells"] + day()["cells"] if isinstance(c.get("crystal"), dict)})]
    if ft:
        def kit():
            return next(((c.get("params") or {}).get("kit") or {} for c in dev()["cells"] if c.get("task") != task), {})
        rows += [("compiled kit restore_branch", exp["kit_restore_branch"], lambda: bool(kit().get("restore_branch"))),
                 ("compiled kit dressing", exp["kit_dressing"], lambda: kit().get("dressing"))]
    return rows


# --------------------------------------------------------------------------------------------- run artifacts
def run_checks(run: Path, exam: dict, since: float) -> list[dict]:
    """What this lineage's nights actually used (since the baseline): the station frames set (night.frames_extra), the
    staged night runtime's lab (lab_commit), the rehearsal repeats (night.rerun_discordant)."""
    exp_lab = str(exam.get("lab_commit") or "")
    night = exam.get("night") or {}
    sets, labs, repeats = {}, {}, {}
    for rd in sorted((run / "rounds").glob("*")) if (run / "rounds").is_dir() else []:
        if ".void" in rd.name:
            continue
        st = rd / "night" / "stations.json"
        if st.exists() and st.stat().st_mtime >= since:
            try:
                k = json.loads(st.read_text()).get("set")
            except ValueError:
                k = "unreadable"
            sets[k] = sets.get(k, 0) + 1
        lg = rd / "round.log"
        if not lg.exists() or lg.stat().st_mtime < since:
            continue
        for line in lg.read_text(errors="replace").splitlines():
            try:
                t = parse_iso(line[:20])
            except (ValueError, IndexError):
                continue
            if t < since:
                continue
            m = re.search(r"night runtime staged: (\S+)", line)
            if m:
                try:
                    lc = json.loads((Path(m.group(1)) / "ok.json").read_text()).get("lab_commit", "")[:len(exp_lab) or 7]
                except (OSError, ValueError):
                    lc = "unreadable"
                labs[lc] = labs.get(lc, 0) + 1
            m = re.search(r'"what": "rehearsal-repeats-started".*?"repeats": (\d+)', line)
            if m:
                repeats[m.group(1)] = repeats.get(m.group(1), 0) + 1
    out = []
    fx = (night.get("frames_extra") or {}).get("set")
    if sets:
        out.append({"where": "nights", "key": "night.frames_extra set", "want": fx, "have": sets,
                    "ok": set(sets) == {fx}})
    if labs:
        out.append({"where": "nights", "key": "night runtime lab", "want": exp_lab, "have": labs, "ok": set(labs) == {exp_lab}})
    if repeats and night.get("rerun_discordant") is not None:
        out.append({"where": "nights", "key": "night.rerun_discordant (rehearsal repeats)", "want": str(night["rerun_discordant"]),
                    "have": repeats, "ok": set(repeats) == {str(night["rerun_discordant"])}})
    return out


# --------------------------------------------------------------------------------------------- box half
BOX_PY = r'''
import json, os, glob, hashlib, subprocess, sys
P = json.loads(sys.argv[1])
H = os.path.expanduser("~")
out = {"ready_lab": None, "lab_rev": None, "running_labs": [], "lanes": 0, "lane_labs": {}, "lane_srcs": {},
       "hooks": {}, "dressing": {}, "lighting": {}, "camera": {}, "kit_restore": {}, "kit_dressing": {}, "library_view": {},
       "task_sha_bad": [], "vla_record": {}, "dress_batch_missing": 0, "layer_id": None, "errors": []}
def bump(d, k):
    k = json.dumps(k, sort_keys=True) if not isinstance(k, str) else k
    d[k] = d.get(k, 0) + 1
try:
    out["ready_lab"] = json.load(open(H + "/jh/READY.json")).get("lab_commit")
except Exception as e:
    out["errors"].append("READY.json: %r" % e)
try:
    out["lab_rev"] = json.load(open(H + "/jh/lab/%s/REVISION.json" % P["lab"])).get("repo_commit")
except Exception as e:
    out["errors"].append("REVISION.json: %r" % e)
labs = set()
for d in glob.glob("/proc/[0-9]*/cmdline"):
    try:
        cmd = open(d, "rb").read().split(b"\0")
        if b"learning.eval.episode" not in cmd and not any(c.endswith(b"serve_eval.py") for c in cmd):
            continue
        cwd = os.readlink(d.replace("cmdline", "cwd"))
        if "/jh/lab/" in cwd:
            labs.add(cwd.split("/jh/lab/")[1].split("/")[0])
    except Exception:
        pass
out["running_labs"] = sorted(labs)
orph = []
for d in glob.glob("/proc/[0-9]*/cmdline"):   # a lane's Isaac server whose lane already exited: it holds a GPU and a port
    try:
        cmd = [c.decode(errors="replace") for c in open(d, "rb").read().split(b"\0")]
        if not any(c.endswith("serve_eval.py") for c in cmd) or "--stage" not in cmd or cmd[0] == "timeout":
            continue
        lane = cmd[cmd.index("--stage") + 1].split("/_gen/")[1].split("/")[0]
        hits = glob.glob(H + "/jh/runs/*/" + lane + "/EXIT")
        if hits:
            orph.append(lane + ":" + d.split("/")[2])
    except Exception:
        pass
out["orphan_servers"] = sorted(orph)
for plan in glob.glob(H + "/jh/runs/*/*/plan.json"):
    try:
        if os.path.getmtime(plan) < P["since"]:
            continue
        eps = json.load(open(plan)).get("episodes") or []
        if not eps or not any(P["marker"] in json.dumps(e.get("jh") or {}) for e in eps):
            continue
        out["lanes"] += 1
        sh = open(os.path.join(os.path.dirname(plan), "lane.sh")).read()
        for tok in sh.split():
            if "/jh/lab/" in tok and tok.startswith(("$HOME/jh/lab/", H + "/jh/lab/", "~/jh/lab/")):
                bump(out["lane_labs"], tok.split("/jh/lab/")[1].split("/")[0].split(":")[0].rstrip(";"))
                break
        m = [x for x in sh.split(":") if "/jh/srcs/" in x]
        bump(out["lane_srcs"], m[0].split("/jh/srcs/")[1].split("/")[0].split()[0] if m else None)
        dressed = False
        for e in eps:
            if P["marker"] not in json.dumps(e.get("jh") or {}):
                continue
            for h in e.get("hooks") or []:
                bump(out["hooks"], h)
            if isinstance(e.get("crystal"), dict):   # D108 rule 3: the library view each lineage episode runs with
                bump(out["library_view"], "narrow" if (e["crystal"].get("view") == "narrow" and
                                                       (e.get("hooks") or [""])[0] == "floor.view:make_hook") else "wide")
            if e.get("task") == "P4a":
                bump(out["dressing"], e.get("lab_dressing"))
                bump(out["lighting"], e.get("lab_lighting"))
                dressed = dressed or bool(e.get("lab_dressing"))
            bump(out["camera"], ((e.get("floor") or {}).get("camera") or {}).get("model"))
            kit = (e.get("params") or {}).get("kit")
            if kit:
                bump(out["kit_restore"], bool(kit.get("restore_branch")))
                bump(out["kit_dressing"], kit.get("dressing"))
                want = P["task_shas"].get(kit.get("tid"))
                if want and kit.get("task_json_sha256") != want:
                    out["task_sha_bad"].append(kit.get("tid"))
            if (e.get("jh") or {}).get("split") == "train" or e.get("split") == "train":
                r = e.get("vla_record") or (e.get("floor") or {}).get("vla_record")   # stage/vlaspec.py: floor.vla_record
                bump(out["vla_record"], {"hz": r.get("hz"), "px": r.get("px")} if r else None)
        if dressed and "veil.dressing.batch" not in sh and "veil.lighting.batch" not in sh:
            out["dress_batch_missing"] += 1
    except Exception as e:
        out["errors"].append("%s: %r" % (plan[-60:], e))
if P.get("dressing") and P.get("src"):
    try:
        r = subprocess.run(["timeout", "60", "python3", "-c",
                            "import sys; sys.path.insert(0, sys.argv[1]); from veil import dressing as VD; "
                            "print(VD.layer_id(sys.argv[2].rsplit('-', 1)[0]))",
                            H + "/jh/srcs/" + P["src"], P["dressing"]], capture_output=True, text=True, timeout=90)
        out["layer_id"] = (r.stdout.strip() or ("error: " + r.stderr.strip()[-200:]))
    except Exception as e:
        out["layer_id"] = "error: %r" % e
if P.get("world"):   # lineage 10+: the lab tree's world defaults, LAB_RESQUEEZE in running servers / episodes and lanes
    import re
    w = {"finger_pads": None, "actuators": None, "LAB_RESQUEEZE": None}
    try:
        for k, v in re.findall(r'^\s*string (finger_pads|actuators) = "([^"]*)"', open(H + "/jh/lab/%s/robots/openyam_cell.usda" % P["lab"]).read(), re.M):
            w[k] = w[k] or v
        m = re.search(r'os\.environ\.get\("LAB_RESQUEEZE", "([^"]*)"\)', open(H + "/jh/lab/%s/robots/lab_autonomy/executor.py" % P["lab"]).read())
        w["LAB_RESQUEEZE"] = m.group(1) if m else "0 (no default: before the fix)"
    except Exception as e:
        out["errors"].append("world: %r" % e)
    out["world_lab"] = w
    envs = {}
    for d in glob.glob("/proc/[0-9]*/cmdline"):
        try:
            cmd = open(d, "rb").read().split(b"\0")
            if b"learning.eval.episode" not in cmd and not any(c.endswith(b"serve_eval.py") for c in cmd):
                continue
            env = dict(x.split(b"=", 1) for x in open(d.replace("cmdline", "environ"), "rb").read().split(b"\0") if b"=" in x)
            bump(envs, (env.get(b"LAB_RESQUEEZE") or b"").decode() or "unset")
        except Exception:
            pass
    out["world_env"] = envs
    lane_env, kit_world = {}, {}
    for plan in glob.glob(H + "/jh/runs/*/*/plan.json"):
        try:
            if os.path.getmtime(plan) < P["since"]:
                continue
            eps = json.load(open(plan)).get("episodes") or []
            if not any(P["marker"] in json.dumps(e.get("jh") or {}) for e in eps):
                continue
            sh = open(os.path.join(os.path.dirname(plan), "lane.sh")).read()
            vals = re.findall(r"LAB_RESQUEEZE=(\S*)", sh)
            bump(lane_env, vals[-1].strip("'\";") if vals else "unset")
            for e in eps:
                kit = (e.get("params") or {}).get("kit") or {}
                for k in ("finger_pads", "actuators", "resqueeze"):
                    if k in kit:
                        bump(kit_world, "%s=%s" % (k, kit[k]))
        except Exception as e:
            out["errors"].append("world %s: %r" % (plan[-60:], e))
    out["world_lane_env"] = lane_env
    out["world_kit"] = kit_world
out["task_sha_bad"] = sorted(set(out["task_sha_bad"]))
print("CONFORMANCE " + json.dumps(out))
'''


def campaign_boxes(run: Path) -> list[dict]:
    camp = "jh-l1"
    try:
        camp = json.loads((run / "capacity.json").read_text()).get("campaign") or camp
    except (OSError, ValueError):
        pass
    try:
        st = json.loads(FLEET_STATUS.read_text())
    except (OSError, ValueError):
        return []
    # a runner on era2_box.py-booked lanes (scripts/rehearse.py JH_REHEARSE_BOXES, the reference arm's boxes) probes only
    # the boxes its lanes may use, as stage.lanes runs them: a shared campaign's other boxes are other workers' (Nov 29
    # jh-l12-rehearse: conformance-g0-boxes read set-2/4/6 of jh-era2-set beside the one booked box); None = unchanged
    from stage import lanes as LN  # noqa: PLC0415
    only = LN.booked_boxes()
    return [b for b in st.get("boxes") or [] if b.get("campaign") == camp and b.get("state") == "running"
            and b.get("ready") and (b.get("kind") or "isaac") != "mujoco" and (only is None or b.get("id") in only)]


def probe_box(b: dict, params: dict) -> dict:
    from stage import box as B  # noqa: PLC0415
    bx = B.Box(id=b["id"], ip=b.get("ip") or b.get("public_ip") or b.get("private_ip") or "", name=b.get("name") or "",
               region=b.get("region") or "")
    script = "timeout 100 python3 - " + json.dumps(json.dumps(params)) + " <<'PYEOF'\n" + BOX_PY + "\nPYEOF\n"
    try:
        rc, out, err = B.bash(bx, script, BOX_TIMEOUT_S)
    except Exception as e:  # noqa: BLE001
        return {"box": bx.name, "unreachable": f"{e!r}"[:200]}
    line = next((x for x in out.splitlines() if x.startswith("CONFORMANCE ")), None)
    if rc != 0 or line is None:
        return {"box": bx.name, "unreachable": f"rc {rc}: {(err or out)[-200:]}"}
    rep = {"box": bx.name, **json.loads(line[len("CONFORMANCE "):])}
    if params.get("task_packages"):   # D108 rule 7: every task package on the box against the live lanes' own cells
        from stage import cellpkg as CP  # noqa: PLC0415
        try:
            rep["cellscan"] = CP.scan(bx)
        except Exception as e:  # noqa: BLE001 - a box that cannot be scanned is not conformant
            rep["cellscan"] = {"error": f"{e!r}"[:200]}
    return rep


def box_checks(rep: dict, exp: dict, want_src: str | None) -> list[dict]:
    """Mismatch rows for one box's report."""
    name = rep["box"]
    rows: list[dict] = []

    def row(key, want, have, ok) -> None:
        rows.append({"where": name, "key": key, "want": want, "have": have, "ok": bool(ok)})

    if rep.get("unreachable"):
        rows.append({"where": name, "key": "probe", "want": "reachable", "have": rep["unreachable"], "ok": None})
        return rows
    lab = exp["lab_commit"]
    if rep.get("orphan_servers"):   # not an exam key: a warning (a stopped lane's server holds its GPU and port)
        rows.append({"where": name, "key": "orphan Isaac servers (lane exited)", "want": [],
                     "have": rep["orphan_servers"], "ok": None})
    row("READY.json lab_commit", lab, rep.get("ready_lab"), rep.get("ready_lab") == lab)
    row("lab tree REVISION", lab, (rep.get("lab_rev") or "")[:9], (rep.get("lab_rev") or "").startswith(lab))
    row("running episodes' lab", [lab] if rep.get("running_labs") else [], rep.get("running_labs"),
        set(rep.get("running_labs") or []) <= {lab})
    w = exp.get("world")
    if w:   # lineage 10+: the world the exam names
        ok_env = {"unset", w["LAB_RESQUEEZE"]}
        have = rep.get("world_lab")
        row("lab tree world defaults (finger_pads, actuators, LAB_RESQUEEZE)", w, have,
            isinstance(have, dict) and all(have.get(k) == w[k] for k in WORLD_KEYS))
        row("running servers' LAB_RESQUEEZE", sorted(ok_env), rep.get("world_env"),
            set(rep.get("world_env") or {}) <= ok_env)
    if exp.get("task_packages"):   # D108 rule 7: no package on the box but a live lane's own task in its cells dir
        from stage import cellpkg as CP  # noqa: PLC0415
        cs = rep.get("cellscan") or {"error": "not scanned"}
        bad = [f"error: {cs['error']}"] if cs.get("error") else CP.outside(cs)
        row("task packages outside the running cells (task_packages per_cell)", [], bad[:40] + ([f"... {len(bad)} in all"]
            if len(bad) > 40 else []), not bad)
        dead = sorted(k for k, v in (cs.get("runs") or {}).items() if not v.get("live"))
        if dead:   # finished lanes' run dirs (their specs carry work orders): a warning; `stage.cellpkg purge` clears them
            rows.append({"where": name, "key": "finished lanes' run dirs on the box (task_packages per_cell)", "want": [],
                         "have": dead[:20] + ([f"... {len(dead)} in all"] if len(dead) > 20 else []), "ok": None})
    if not rep.get("lanes"):
        return rows
    if w:
        row("lineage lanes' LAB_RESQUEEZE (lane.sh)", sorted({"unset", w["LAB_RESQUEEZE"]}), rep.get("world_lane_env"),
            set(rep.get("world_lane_env") or {}) <= {"unset", w["LAB_RESQUEEZE"]})
        want_kit = {f"finger_pads={w['finger_pads']}", f"actuators={w['actuators']}",
                    f"resqueeze={w['LAB_RESQUEEZE'] == '1'}"}
        row("lineage lanes' task world keys (kit finger_pads / actuators / resqueeze)", sorted(want_kit),
            rep.get("world_kit") or {}, set(rep.get("world_kit") or {}) <= want_kit)
    row("lineage lanes' lab", {lab: rep["lanes"]}, rep.get("lane_labs"), set(rep.get("lane_labs") or {}) == {lab})
    if want_src:
        row("lineage lanes' bundle", {want_src: rep["lanes"]}, rep.get("lane_srcs"),
            set(rep.get("lane_srcs") or {}) == {want_src})
    row("hooks", exp["hooks_allowed"], rep.get("hooks"), set(rep.get("hooks") or {}) <= set(exp["hooks_allowed"]))
    lv = rep.get("library_view") or {}
    if exp.get("library_view") or "narrow" in lv:   # D108 rule 3: a lane whose view is not the exam's (only with the key)
        row("lineage lanes' library view", exp.get("library_view") or "wide", lv,
            set(lv) <= {exp.get("library_view") or "wide"})
    if rep.get("dressing"):
        want = exp["lab_dressing"] or "null"
        row("P4a lab_dressing", want, rep["dressing"], set(rep["dressing"]) == {want})
        want_l = exp["lab_lighting"] or "null"
        row("P4a lab_lighting", want_l, rep.get("lighting"), set(rep.get("lighting") or {}) == {want_l})
        row("dressed lanes run the dressing batch", 0, rep.get("dress_batch_missing"), not rep.get("dress_batch_missing"))
    if exp["lab_dressing"] and rep.get("layer_id") is not None:
        row("dressing layer id in the box bundle", exp["lab_dressing"], rep["layer_id"], rep["layer_id"] == exp["lab_dressing"])
    cams = set(rep.get("camera") or {})
    row("camera model", exp["camera_model"] or "null|usb-v1", rep.get("camera"),
        cams <= ({exp["camera_model"]} if exp["camera_model"] else {"null", "usb-v1"}))
    if rep.get("kit_restore"):
        row("kit restore_branch", {"true" if exp["kit_restore_branch"] else "false"}, rep["kit_restore"],
            set(rep["kit_restore"]) == {"true" if exp["kit_restore_branch"] else "false"})
        row("kit dressing", exp["kit_dressing"] or "null", rep.get("kit_dressing"),
            set(rep.get("kit_dressing") or {}) == {exp["kit_dressing"] or "null"})
        row("task.json sha (bundle = checkout)", [], rep.get("task_sha_bad"), not rep.get("task_sha_bad"))
    if rep.get("vla_record"):
        want = json.dumps(exp["vla_record"], sort_keys=True) if exp["vla_record"] else "null"
        row("train cells' VLA recording", want, rep["vla_record"], set(rep["vla_record"]) == {want})
    return rows


# --------------------------------------------------------------------------------------------- the check
def baseline_since(run: Path) -> tuple[float, str]:
    p = run / "conformance" / "baseline.json"
    t, why = time.time() - WINDOW_S, f"last {WINDOW_S // 3600} h"
    try:
        b = json.loads(p.read_text())
        bt = parse_iso(b["since"])
        if bt > t:
            t, why = bt, f"since {b['since']} ({b.get('why', '')[:120]})"
    except (OSError, ValueError, KeyError):
        pass
    return t, why


def check(run: Path, tag: str, boxes: bool = True, exam_path: str | None = None) -> dict:
    run = Path(run)
    ep, exam = load_exam(exam_path, run)
    exp = expected(exam)
    rows = host_checks(ep, exam, run)
    want_src = None
    try:
        from stage import box as B  # noqa: PLC0415
        want_src = B.want_src()
    except Exception as e:  # noqa: BLE001
        rows.append({"where": "host", "key": "bundle (stage.box.want_src)", "want": "a bundle", "have": f"{e!r}"[:200],
                     "ok": False})
    reps: list[dict] = []
    since, why = baseline_since(run)
    rows += run_checks(run, exam, since)
    if boxes:
        n = lineage_of(run)
        params = {"lab": exp["lab_commit"], "since": since, "marker": f"/runs/lineage-{n}/" if n else str(run),
                  "src": want_src, "dressing": exp["lab_dressing"], "task_shas": task_json_shas(exam),
                  "world": exp["world"],
                  **({"task_packages": exp["task_packages"]} if exp.get("task_packages") else {})}
        bl = campaign_boxes(run)
        with cf.ThreadPoolExecutor(max(1, min(12, len(bl)))) as ex:
            reps = list(ex.map(lambda b: probe_box(b, params), bl))
        for r in reps:
            rows += box_checks(r, exp, want_src)
        if exp.get("lane_boot"):   # D109 rule 2 (stage/bootconf.py): one more bounded probe per box, only with the key
            from stage import bootconf as BC  # noqa: PLC0415
            rows += BC.box_rows(bl, exp, params)
        if exam.get("gpu_kinds") is not None:   # D122 addendum item 2 / D114 rule 4: a box's GPU model is its lanes' kind
            from stage import gpukind as GK  # noqa: PLC0415
            rows += GK.box_rows(bl, exam)
    bad = [r for r in rows if r["ok"] is False]
    warn = [r for r in rows if r["ok"] is None]
    out = {"ts": iso(), "tag": tag, "run": str(run), "exam": str(ep), "expected": exp, "bundle": want_src,
           "lanes_since": iso(since), "lanes_window": why, "boxes": len(reps),
           "lanes_seen": sum(int(r.get("lanes") or 0) for r in reps), "ok": not bad,
           "mismatches": bad, "warnings": warn, "rows": rows, "box_reports": reps}
    d = run / "conformance"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{tag}.json").write_text(json.dumps(out, indent=1, default=str) + "\n")
    return out


def summary(rep: dict) -> str:
    s = (f"exam conformance {rep['tag']}: {'OK' if rep['ok'] else 'MISMATCH'} ({len(rep['rows'])} checks, "
         f"{rep['boxes']} boxes, {rep['lanes_seen']} lineage lanes {rep['lanes_window']}; "
         f"{len(rep['warnings'])} warnings)")
    for m in rep["mismatches"][:12]:
        s += f"\n  MISMATCH {m['where']}: {m['key']}: exam {json.dumps(m['want'], default=str)[:120]} | " \
             f"effective {json.dumps(m['have'], default=str)[:160]}"
    for w in rep["warnings"][:6]:
        s += f"\n  warning {w['where']}: {w['key']}: {str(w['have'])[:160]}"
    return s


# rows that describe the apparatus NOW (repairable) vs lanes and nights that already ran (history)
STATE_KEYS = ("READY.json lab_commit", "lab tree REVISION", "running episodes' lab", "dressing layer id in the box bundle")
STATE_KEYS += ("lab tree boot flag (learning/eval/batch.py boot_args)", "running servers' boot (LAB_BOOT -> --mode)")   # D109


def live_rows(rep: dict) -> list[dict]:
    """Mismatches of the live apparatus: every host row (readers and the compile path) and the box state rows."""
    return [m for m in rep.get("mismatches") or [] if m["where"] == "host" or m["key"] in STATE_KEYS]


def history_rows(rep: dict) -> list[dict]:
    return [m for m in rep.get("mismatches") or [] if m not in live_rows(rep)]


KILL_PY = r"""
import glob, json, os, signal, sys, time
P = json.loads(sys.argv[1]); H = os.path.expanduser("~"); me = os.getpid(); kill = set()
for d in glob.glob("/proc/[0-9]*"):
    try:
        pid = int(d.rsplit("/", 1)[1])
        if pid <= 1 or pid == me:
            continue
        cwd = os.readlink(d + "/cwd"); cmd = open(d + "/cmdline", "rb").read().decode(errors="replace")
        lab = cwd.split("/jh/lab/")[1].split("/")[0] if "/jh/lab/" in cwd else None
        if lab and lab != P["lab"]:
            kill.add(pid)
        if "serve_eval.py" in cmd and "/_gen/" in cmd:
            lane = cmd.split("/_gen/")[1].split("/")[0]
            if glob.glob(H + "/jh/runs/*/" + lane + "/EXIT"):
                kill.add(pid)
    except Exception:
        pass
for pid in kill:
    try: os.kill(pid, signal.SIGTERM)
    except Exception: pass
time.sleep(8)
for pid in kill:
    try: os.kill(pid, signal.SIGKILL)
    except Exception: pass
print("KILLED " + json.dumps(sorted(kill)))
"""


def repair_host(run: Path, exam_path: Path, exam: dict) -> list[str]:
    """This process's environment back to the lineage exam (children inherit it): JH_EXAM, JH_LAB_COMMIT."""
    acts = []
    n = lineage_of(run)
    lin = REPO / "pack" / "exams" / f"lineage-{n}.json" if n else Path(exam_path)
    if Path(os.environ.get("JH_EXAM", "/nonexistent")).resolve() != lin.resolve() and lin.exists():
        os.environ["JH_EXAM"] = str(lin)
        acts.append(f"JH_EXAM={lin}")
    if exam.get("lab_commit") and os.environ.get("JH_LAB_COMMIT") != str(exam["lab_commit"]):
        os.environ["JH_LAB_COMMIT"] = str(exam["lab_commit"])
        acts.append(f"JH_LAB_COMMIT={exam['lab_commit']}")
    R = sys.modules.get("stage.round")
    if R is not None and getattr(R, "EXAM", None) != exam:   # read at import: the module's copy too
        R.EXAM = exam
        acts.append("stage.round.EXAM reloaded")
    return acts


def repair_box(b: dict, lab: str, log=print) -> dict:
    """Re-stage one box: kill (exact pids) every process running from another lab tree and every Isaac server whose
    lane already exited, re-prepare the exam's lab (READY.json) and re-sync the bundle (JH_SRC_REF)."""
    from stage import box as B  # noqa: PLC0415
    bx = B.Box(id=b["id"], ip=b.get("ip") or b.get("public_ip") or b.get("private_ip") or "", name=b.get("name") or "",
               region=b.get("region") or "")
    out = {"box": bx.name, "id": bx.id}
    try:
        rc, o, _ = B.bash(bx, "timeout 60 python3 - " + json.dumps(json.dumps({"lab": lab})) + " <<'PYEOF'\n" + KILL_PY +
                          "\nPYEOF\n", 90)
        out["killed"] = next((json.loads(x[7:]) for x in o.splitlines() if x.startswith("KILLED ")), None)
        rep = B.prepare(bx, lab)
        out["prepared"] = bool(rep.get("ready"))
        out["bundle"] = B.sync_src(bx)
    except Exception as e:  # noqa: BLE001
        out["error"] = f"{e!r}"[:300]
    log(f"conformance repair {bx.name}: {json.dumps(out, default=str)[:300]}")
    return out


def drain_box(b: dict, log=print) -> str:
    """The last resort for a box that will not re-stage: `fleet down --box` (the warm pool replaces the capacity)."""
    import subprocess  # noqa: PLC0415
    r = subprocess.run(["timeout", "900", "python3", "-m", "fleet", "down", "--box", b["id"]], cwd=str(REPO),
                       capture_output=True, text=True, timeout=960, stdin=subprocess.DEVNULL)
    msg = f"drained {b.get('name')} ({b['id']}): rc {r.returncode} {(r.stdout or r.stderr)[-200:]}"
    log("conformance " + msg)
    return msg


def ledger(run: Path, kind: str, summary_txt: str, gen: int | None) -> None:
    rec = {"schemaVersion": 1, "ts": iso(), "side": "system", "actor": "stage.conformance", "kind": kind,
           "subject": "exam-conformance", "generation": gen, "summary": summary_txt[:4000]}
    with open(run / "change-ledger.jsonl", "a") as f:
        f.write(json.dumps(rec) + "\n")


def enabled(run: Path) -> bool:
    """JH_CONFORMANCE=1 / =0 forces it; unset: on for lineage 4+ run dirs (smokes and fakes never)."""
    v = os.environ.get("JH_CONFORMANCE")
    if v is not None:
        return v == "1"
    n = lineage_of(run)
    return n is not None and n >= 4


def remediate(run: Path, rep: dict, gen: int | None, log=print, event=None) -> dict:
    """No holds (the operator): a live mismatch is repaired once (host env; re-stage, else drain, each offending box) and
    re-probed. Live apparatus conformant after it -> continue, with the repair and any off-spec HISTORY (lanes or nights
    that already ran) in the change-ledger and runs/<lineage>/CONFORMANCE-REVIEW for Hegemon. Still failing -> hold:
    CONFORMANCE-FAILED, an `exam-conformance` event with held=true (Hegemon's heartbeat check reads both)."""
    ep, exam = load_exam(None, run)
    acts: list = []
    live = live_rows(rep)
    if any(m["where"] == "host" for m in live):
        acts += repair_host(run, ep, exam)
    bad_boxes = sorted({m["where"] for m in live if m["where"] != "host"} |
                       {w["where"] for w in rep.get("warnings") or [] if w["key"].startswith("orphan")})
    boxes = {b.get("name"): b for b in campaign_boxes(run)}
    lab = str(exam.get("lab_commit") or "")
    fixed = []
    for name in bad_boxes:
        if name in boxes:
            r = repair_box(boxes[name], lab, log)
            acts.append(r)
            fixed.append(name)
    after = check(run, f"{rep['tag']}-after-repair") if acts else rep
    still = live_rows(after)
    drained = []
    for name in sorted({m["where"] for m in still if m["where"] not in ("host",)}):
        if name in boxes:
            drained.append(drain_box(boxes[name], log))
    if drained:
        acts += drained
        after = check(run, f"{rep['tag']}-after-drain")
        still = live_rows(after)
    hist = history_rows(rep)
    note = (f"gen {gen}: {len(rep.get('mismatches') or [])} mismatches; repair: "
            f"{json.dumps(acts, default=str)[:1500]}; live after: {len(still)} mismatches")
    if hist:
        note += "; HISTORY off-spec (already ran): " + "; ".join(
            f"{m['where']}: {m['key']} {json.dumps(m['have'], default=str)[:120]}" for m in hist[:12])
    if not still:
        ledger(run, "change-applied" if acts else "validity-note", "exam conformance auto-repair: " + note, gen)
        host_fix = any(isinstance(a, str) for a in acts)
        if hist or host_fix:   # off-spec lanes already ran, or the unit's env was wrong: Hegemon reviews and fixes
            with open(run / "CONFORMANCE-REVIEW", "a") as fr:
                fr.write(iso() + " " + note + "\n")
            b = run / "conformance" / "baseline.json"   # history recorded once: the next check starts after it
            b.write_text(json.dumps({"since": iso(), "why": f"conformance auto-repair gen {gen} (ledger)"}, indent=1))
        if event:
            event(run, {"event": "exam-conformance", "gen": gen, "ok": True, "repaired": True, "history": len(hist),
                        "actions": len(acts)})
        log(f"EXAM CONFORMANCE gen {gen}: repaired, live apparatus conformant; history mismatches {len(hist)}")
        return {**after, "ok": True, "repaired": True, "history": hist, "host_repair": [a for a in acts if isinstance(a, str)]}
    (run / FAILED).write_text(summary(after) + "\n" + note + "\n")
    ledger(run, "hold", "exam conformance HOLD (auto-repair failed): " + note, gen)
    if event:
        event(run, {"event": "exam-conformance", "gen": gen, "ok": False, "held": True,
                    "mismatches": [f"{m['where']}: {m['key']}" for m in still][:20]})
    log("EXAM CONFORMANCE HOLD gen %s: auto-repair failed:\n%s" % (gen, summary(after)))
    return {**after, "ok": False, "held": True}


def gate(run: Path, gen: int | None, log=print, event=None) -> dict | None:
    """Once per generation (lineage 4+): the check, its event; a mismatch -> remediate (repair, re-probe); fail closed
    only when the live apparatus still does not conform. A checker that cannot run (its own bug) is logged and evented
    loudly and does not stop the round."""
    if gen is None or not enabled(run):
        return None
    run = Path(run)
    d = run / "conformance"
    d.mkdir(parents=True, exist_ok=True)
    if (run / FAILED).exists():
        raise RuntimeError(f"exam conformance HOLD ({(run / FAILED).read_text()[:400]}); Hegemon fixes the apparatus, "
                           f"records it in change-ledger.jsonl and deletes {run / FAILED}")
    with open(d / f"gen-{gen}.lock", "a") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)              # the generation's other rounds wait for the first one's check
        f = d / f"gen-{gen}.json"
        rep = json.loads(f.read_text()) if f.exists() else None
        if rep is not None and (rep.get("ok") is False or rep.get("held")):
            # the un-hold (Nov 24, lineage 9): FAILED is gone (Hegemon fixed the cause), so a cached failing report is
            # stale: archived, never reused (it raised the same HOLD at every crash restart); the check runs again
            ts = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
            moved = []
            for src in (f, d / f"gen-{gen}-after-repair.json"):
                if src.exists():
                    dst = src.with_name(f"{src.stem}.held-{ts}.json")
                    src.rename(dst)
                    moved.append(dst.name)
            note = (f"exam conformance gen {gen}: the cached report was not ok ({'held' if rep.get('held') else 'mismatch'}) "
                    f"and {FAILED} is gone (un-held): archived as {', '.join(moved)}; the check runs again")
            log(note)
            ledger(run, "note", note, gen)
            rep = None
        if rep is None:
            try:
                rep = check(run, f"gen-{gen}")
            except Exception as e:  # noqa: BLE001 - the checker's own failure: loud, never a silent pass
                rep = {"ts": iso(), "tag": f"gen-{gen}", "ok": None, "error": f"{e!r}"[:500], "mismatches": []}
                f.write_text(json.dumps(rep, indent=1) + "\n")
                log(f"EXAM CONFORMANCE CHECK ERROR gen {gen}: {e!r} (the round goes on; fix stage/conformance.py)")
                if event:
                    event(run, {"event": "exam-conformance", "gen": gen, "ok": None, "error": f"{e!r}"[:300]})
                return rep
            log(summary(rep))
            if rep["ok"]:
                f.write_text(json.dumps(rep, indent=1, default=str) + "\n")
                if event:
                    event(run, {"event": "exam-conformance", "gen": gen, "ok": True, "checks": len(rep["rows"]),
                                "boxes": rep["boxes"], "lanes": rep["lanes_seen"]})
            else:
                try:
                    rep = remediate(run, rep, gen, log=log, event=event)
                except Exception as e:  # noqa: BLE001 - a repair that crashes is a hold, never a pass
                    (run / FAILED).write_text(summary(rep) + f"\nrepair crashed: {e!r}\n")
                    if event:
                        event(run, {"event": "exam-conformance", "gen": gen, "ok": False, "held": True,
                                    "error": f"repair: {e!r}"[:300]})
                    rep = {**rep, "ok": False, "held": True}
                f.write_text(json.dumps(rep, indent=1, default=str) + "\n")
    if rep.get("ok") and rep.get("host_repair"):   # the first round repaired its env: this process needs it too
        repair_host(run, *load_exam(None, run))
    if rep.get("ok") is None:
        return rep
    if not rep["ok"]:
        raise RuntimeError("exam conformance HOLD (" + "; ".join(f"{m['where']}: {m['key']}"
                                                                  for m in (rep.get("mismatches") or [])[:6]) + ")")
    return rep


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--run", required=True)
    ap.add_argument("--tag", default=f"manual-{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}")
    ap.add_argument("--exam", default=None)
    ap.add_argument("--no-boxes", action="store_true")
    a = ap.parse_args(argv)
    rep = check(Path(a.run), a.tag, boxes=not a.no_boxes, exam_path=a.exam)
    print(summary(rep))
    return 0 if rep["ok"] else 2


if __name__ == "__main__":
    sys.exit(main())
