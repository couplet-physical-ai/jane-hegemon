"""The first-time compiler (lineage 3+, D44): first-time and graduated task cells -> learning.eval.batch episode specs.

    from stage import ftexam
    specs = ftexam.compile_ft_cells(cells=[{"scenario": "T301/nominal/reg", "rep": 0, "seed": 960000}], split="dev",
                                    phase="dev-off", l2_on=False, library_pkg=Path(".../lib"), harness_dir=..., candidate="c1")

New code next to the frozen P4a compiler (stage/exam.py, which refuses every task but P4a and is never edited): the base
episode comes from ft-tasks' kit (`tasks.kit.base_episode(task_dir, condition, profile, seed)`, contract "Interface: kit
<-> compile"); every spec then gets exactly stage/exam.py's additions (the floor hook, jev, crystal, floor with the
profile's faults and the realtime settings, cell_key, jh), plus `floor.ft_task` and `floor.work_order` (the task's
Veil-clean work order). The frozen compiler's seed ranges and refusals apply (stage/exam.py check_seed).

Refuses: a task id not T<nnn>; P4a / P1 (the frozen compiler's); a condition or profile the task does not list; a seed
outside the split's range; a dev seed at the validation offsets +16..+19 (D41) unless `validation=True`; held-out cells
without the Vault's first-time release (RUN/heldout/ft-cells.json, mode 600, next to RUN/vault-ft-release.json, inside a
started final); a work order the Veil lint refuses.
"""
from __future__ import annotations

import copy
import re
import json
from pathlib import Path

from stage import exam as X
from stage import firsttime as FT
from tasks import tid as TIDS

FT_RELEASE = "ft-cells.json"
FT_MARKER = "vault-ft-release.json"


class Refused(X.Refused):
    pass


def _kit_base():
    from tasks import kit  # noqa: PLC0415 - ft-tasks' kit, imported only when first-time cells compile
    return kit.base_episode


def check_ft_release(release: str | Path | None, cells: list[dict]) -> dict:
    """{token: real scenario} from the Vault's first-time release; the same rules as stage/exam.py check_release."""
    if not release:
        raise Refused("first-time held-out cells compile only with the Vault's release (RUN/heldout/ft-cells.json)")
    p = Path(release)
    if p.name != FT_RELEASE or p.parent.name != "heldout":
        raise Refused(f"{p}: not the Vault's first-time release (want RUN/heldout/{FT_RELEASE})")
    run = p.parent.parent
    if not p.exists() or not (run / FT_MARKER).exists():
        raise Refused(f"{p}: no first-time Vault release in {run} (vault ft-release --run)")
    if p.stat().st_mode & 0o077:
        raise Refused(f"{p}: a release is mode 600; this one is {oct(p.stat().st_mode & 0o777)}")
    try:
        st = json.loads((run / "state.json").read_text())
    except (FileNotFoundError, ValueError):
        st = {}
    if not st.get("finalStarted"):
        raise Refused(f"{run}: final has not started (state.json finalStarted); first-time held-out stays sealed")
    m = json.loads(p.read_text())
    m = m.get("tokens", m)
    out = {}
    for c in cells:
        ent = m.get(c["scenario"])
        if not ent:
            raise Refused(f"first-time held-out token {c['scenario']} is not in the release")
        if int(c["seed"]) not in {int(s) for s in ent["seeds"]}:
            raise Refused(f"first-time held-out seed {c['seed']} is not released for {c['scenario']}")
        real = c.get("real_scenario") or ent["scenario"]
        if real != ent["scenario"]:
            raise Refused(f"held-out {c['scenario']}: real_scenario {real} != released {ent['scenario']}")
        out[c["scenario"]] = real
    return out


def _task_json(task_dir: Path) -> dict:
    p = task_dir / "task.json"
    if not p.is_file():
        raise Refused(f"{task_dir}: no task.json (a first-time task package)")
    return json.loads(p.read_text())


def parse_ft(sid: str, task: dict | None = None) -> tuple[str, str, str]:
    parts = str(sid).split("/")
    if len(parts) != 3:
        raise Refused(f"scenario {sid!r}: want T<nnn>/<cond>/<profile>")
    tid, cond, prof = parts
    if tid in ("P4a", "P1"):
        raise Refused(f"scenario {sid!r}: {tid} compiles only through the frozen compiler (stage/exam.py)")
    if not FT.TID_RE.match(tid):
        raise Refused(f"scenario {sid!r}: task id {tid!r} is not T<nnn>")
    if task is not None:
        if task.get("id") not in (None, tid):
            raise Refused(f"scenario {sid!r}: the package's task.json id is {task.get('id')!r}")
        if cond not in (task.get("conditions") or []):
            raise Refused(f"scenario {sid!r}: condition {cond!r} is not one of the task's {task.get('conditions')}")
        if prof not in (task.get("profiles") or []) or prof not in X.PROFILES:
            raise Refused(f"scenario {sid!r}: profile {prof!r} is not one of the task's {task.get('profiles')}")
    return tid, cond, prof


def work_order(task: dict, tid: str) -> str:
    """The task's work order text, Veil-linted (Jane reads it; nothing may say simulation, seed, task id, ...)."""
    from veil import core as V  # noqa: PLC0415
    text = str(task.get("work_order") or "").strip()
    if not text:
        raise Refused(f"{tid}: task.json has no work_order")
    hits = V.lint(text, where=f"{tid} work_order")
    if hits or re.search(rf"\b{TIDS.TID}\b", text) or tid in text:
        raise Refused(f"{tid}: the work order fails the Veil lint ({len(hits)} hit(s)) or names the task id")
    return text


def compile_ft_cells(cells: list[dict], split: str, phase: str, l2_on: bool, library_pkg=None, harness_dir=None,
                     candidate: str | None = None, release=None, tasks_root: Path | None = None,
                     library: str | None = None, video: bool = False, realtime_on: bool | None = None,
                     validation: bool = False, base=None) -> list[dict]:
    """First-time / graduated cells -> episode specs (the contract's interface). Held-out packages come from
    RUN/heldout/tasks/<TID> (the Vault's release), everything else from `tasks_root` (default the repo's tasks/)."""
    if split not in X.SPLITS:
        raise Refused(f"split {split!r}: want one of {sorted(X.SPLITS)}")
    if not cells:
        return []
    real = check_ft_release(release, cells) if split == "heldout" else {}
    root = Path(tasks_root) if tasks_root else FT.tasks_root()
    if split == "heldout":
        root = Path(release).parent / "tasks"
    if library is None:
        if library_pkg is None:
            raise Refused("compile needs library_pkg (a library package dir) or library (a module path)")
        library = X.library_module(Path(library_pkg))
    base = base or _kit_base()
    tasks: dict[str, dict] = {}
    parsed = []
    for c in cells:
        sid = real.get(c["scenario"], c["scenario"]) if split == "heldout" else c["scenario"]
        tid = str(sid).split("/", 1)[0]
        if FT.TID_RE.match(tid) and tid not in tasks:
            tasks[tid] = _task_json(root / tid)
        tid, cond, prof = parse_ft(sid, tasks.get(tid))
        X.check_seed(c["seed"], split)
        if split == "dev" and FT.is_validation_offset(int(c["seed"])) and not validation:
            raise Refused(f"{sid}: seed {c['seed']} is at the validation offsets +16..+19 (D41): never scored")
        if validation and not FT.is_validation_offset(int(c["seed"])):
            raise Refused(f"{sid}: a validation run uses only the offsets +16..+19 (D41); seed {c['seed']}")
        parsed.append((c, sid, tid, cond, prof))
    keys = [X.cell_key(c["scenario"], c["seed"]) for c, *_ in parsed]
    if len(set(keys)) != len(keys):
        raise Refused("duplicate cells (scenario + seed) in one compile")
    h_dir, _ = X.harness_files(harness_dir)
    h_sha = X.harness_sha8(harness_dir)
    settings = X.harness_settings(harness_dir)
    rt_on = bool(l2_on) if realtime_on is None else bool(realtime_on) and bool(l2_on)
    profiles = {p: X.load_profile(p) for p in X.PROFILES}
    orders = {t: work_order(tj, t) for t, tj in tasks.items()}
    specs = []
    for (c, sid, tid, cond, prof), key in zip(parsed, keys):
        seed = int(c["seed"])
        s = copy.deepcopy(base(root / tid, cond, prof, seed))
        for k in ("hooks", "jev", "crystal", "floor", "cell_key", "jh"):
            if k in s:
                raise Refused(f"{tid}: base_episode set {k!r} (the compiler owns it)")
        if str(s.get("task")) != tid or int(s.get("seed", -1)) != seed:
            raise Refused(f"{tid}: base_episode returned task {s.get('task')!r} seed {s.get('seed')!r}")
        s["video"] = bool(video)
        s["hooks"] = [X.HOOK]
        s["jev"] = {"mode": "jev"}
        s["crystal"] = {"library": library, "l2": "on" if l2_on else "off", **X.CRYSTAL_DEFAULTS}
        s["floor"] = {
            "scenario": sid, "profile": prof, "cell_seed": seed,
            "realtime": {"on": rt_on, "settings": settings, "jane_dir": f"{X.BOX_HOME}/jh/harness/{h_sha}",
                         "harness_dir": f"~/jh/harness/{h_sha}", "harness_sha8": h_sha},
            "faults": profiles[prof], "split": split, "phase": phase,
            "shift_id": X.sha8(key, phase, candidate or ""),
            "ft_task": tid, "work_order": orders[tid],
        }
        s["cell_key"] = key
        s["jh"] = {"scenario": c["scenario"], "rep": int(c.get("rep", 0)), "seed": seed, "candidate": candidate,
                   "phase": phase, "split": split, "library_pkg": str(library_pkg) if library_pkg else None,
                   "library": library, "harness_dir": str(h_dir), "harness_sha8": h_sha, "task": tid}
        specs.append(s)
    return specs


def is_ft_cell(c: dict) -> bool:
    """A cell for this compiler: its (real) scenario is a T<nnn> task, or it is a first-time held-out token."""
    return bool(FT.tid_of(c.get("real_scenario") or c["scenario"]) or FT.is_ft_token(c["scenario"]))
