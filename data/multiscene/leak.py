"""The multi-scene set's leak checks (fail closed), run when the plan is made, when the set is built, and again by every
consumer when it reads the set (the look skill's data, the hand skill's archive, the night's extra frames).

    src = sources()                         # {"kit": {TID: dir}, "refused": {TID: why}}: pools re-read now
    check_plan(episodes, exam)              # every spec: an admitted source, a legal seed, no sealed path
    check_rows(rows, exam)                  # every set row (same rules) -> LeakError
    keep, gone = admitted_rows(rows)        # at use time: rows of tasks no longer "dropped" and P4a rows of a condition
                                            # this exam cut (D106, seed checks still run) are left out, never used
    veil_problems(texts)                    # Veil hits in the texts a model is shown (work orders, step captions)

Rules:
- a first-time task package is a source only while its task.json says "pool": "dropped" (a ready task, a pending one,
  a task without a pool field (lineage 3's, in its exam), or one that turns ready later is refused), and only if no
  lineage exam names it (first_time tasks / dev / graduated) and its package is not under a sealed root;
- a kit seed is in the block 880000-889999 and in none of stage/exam.py SPLITS / FORBIDDEN, the Vault's held-out
  block, the kit's validation offsets of any task (tasks.kit.seed_for base 960000, offsets 16..19) or first-time dev
  / held-out / graduated blocks (stage/firsttime.BASES);
- a P4a seed is a train cell of the exam (night.trainset.cell_problem) at a train-block offset in P4A_OFFSETS;
- nothing under /data/jane-hegemon/sealed or the Vault is ever opened (paths are checked before any read).
Stdlib only.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

from . import P4A_OFFSETS, REPO, SEED_HI, SEED_LO

SEALED_ROOTS = ("/data/jane-hegemon/sealed", "/data/jane-hegemon/vault")
TID = re.compile(r"^T\d{3,4}$")   # tasks/tid.py TID_RE (not imported: data/ stands alone)
EXAMS = REPO / "pack" / "exams"


class LeakError(ValueError):
    pass


def _under(path, roots=SEALED_ROOTS) -> bool:
    p = os.path.realpath(str(path))
    return any(p == os.path.realpath(r) or p.startswith(os.path.realpath(r) + "/") for r in roots)


def exam_tasks(exams_dir: Path = EXAMS) -> set[str]:
    """Every first-time task id any lineage exam names (first_time tasks, dev, graduated): never a source."""
    out = set()
    for p in sorted(Path(exams_dir).glob("*.json")):
        try:
            e = json.loads(p.read_text())
        except (OSError, ValueError):
            continue
        ft = e.get("first_time") or {}
        out |= set((ft.get("tasks") or {}).keys()) | set(ft.get("dev") or [])
        out |= set(((e.get("graduated") or {}).get("tasks") or {}).keys())
    return {t for t in out if TID.match(str(t))}


def sources(tasks_root: Path | None = None, exams_dir: Path = EXAMS) -> dict:
    """The first-time task packages the set may use now: {"kit": {TID: dir}, "refused": {TID: why}}."""
    root = Path(tasks_root or REPO / "tasks")
    if _under(root):
        raise LeakError(f"{root}: a sealed root")
    named = exam_tasks(exams_dir)
    kit, refused = {}, {}
    for d in sorted(p for p in root.iterdir() if p.is_dir() and TID.match(p.name)):
        tj = d / "task.json"
        if not tj.is_file():
            continue
        if _under(d):
            refused[d.name] = "under a sealed root"
            continue
        try:
            t = json.loads(tj.read_text())
        except ValueError:
            refused[d.name] = "task.json unreadable"
            continue
        pool = t.get("pool")
        if pool is None:
            refused[d.name] = "no pool field (a lineage's own first-time task or not yet decided)"
        elif pool != "dropped":
            refused[d.name] = f"pool {pool!r}"
        elif d.name in named:
            refused[d.name] = "named by a lineage exam"
        elif t.get("id") != d.name:
            refused[d.name] = f"task.json id {t.get('id')!r} is not its folder"
        else:
            kit[d.name] = str(d)
    return {"kit": kit, "refused": refused}


def _seed_blocks() -> list[tuple[int, int, str]]:
    from stage import exam as EX  # noqa: PLC0415
    from vault import core as VC  # noqa: PLC0415
    out = [(lo, hi, f"split {k}") for k, (lo, hi) in EX.SPLITS.items()]
    out += [(lo, hi, what) for lo, hi, what in EX.FORBIDDEN]
    out.append((VC.SEED_LO, VC.SEED_HI, "the Vault's held-out block"))
    return out


def kit_seed_problem(seed: int, tid: str | None = None) -> str | None:
    """None if `seed` may seed a multi-scene kit episode, else why not."""
    try:
        seed = int(seed)
    except (TypeError, ValueError):
        return f"seed {seed!r}: not an integer"
    if not SEED_LO <= seed <= SEED_HI:
        return f"seed {seed} outside the multi-scene block {SEED_LO}-{SEED_HI}"
    for lo, hi, what in _seed_blocks():
        if lo <= seed <= hi:
            return f"seed {seed} inside {what}"
    from stage import firsttime as FT  # noqa: PLC0415
    for split, base in FT.BASES.items():
        if base <= seed < base + 1000:
            return f"seed {seed} inside the first-time {split} range"
    return None


def p4a_seed_problem(scenario: str, seed: int, exam: dict) -> str | None:
    from night.trainset import cell_problem  # noqa: PLC0415
    why = cell_problem({"scenario": scenario, "seed": seed}, exam)
    if why:
        return why
    stride = int((exam.get("seed_scheme") or {}).get("stride", 20))
    base = int(exam["seeds"]["train_base"])
    base -= base % stride
    if (int(seed) - base) % stride not in P4A_OFFSETS:
        return f"{scenario} s{seed}: not at a multi-scene train offset {P4A_OFFSETS}"
    return None


def _strings(obj):
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for k, v in obj.items():
            yield str(k)
            yield from _strings(v)
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            yield from _strings(v)


def row_problem(task: str, scenario: str, seed: int, exam: dict, kit: dict) -> str | None:
    if task == "P4a":
        return p4a_seed_problem(scenario, seed, exam)
    if task not in kit:
        return f"{task}: not an admitted source now"
    if not str(scenario).startswith(task + "/"):
        return f"{scenario}: not {task}'s"
    return kit_seed_problem(seed, task)


def check_plan(episodes: list[dict], exam: dict, tasks_root: Path | None = None) -> None:
    kit = sources(tasks_root)["kit"]
    for s in episodes:
        ms = s.get("ms") or {}
        why = row_problem(str(s.get("task")), str(ms.get("scenario")), int(s.get("seed")), exam, kit)
        if why:
            raise LeakError(why)
        for text in _strings(s):
            if "/data/jane-hegemon/sealed" in text or "/data/jane-hegemon/vault" in text:
                raise LeakError(f"{ms.get('scenario')}: a sealed path in its spec")


def check_rows(rows: list[dict], exam: dict, tasks_root: Path | None = None) -> None:
    """Every row of a set ({task, scenario, seed, ...}) passes row_problem now (pools re-read): else LeakError."""
    kit = sources(tasks_root)["kit"]
    for r in rows:
        why = row_problem(str(r["task"]), str(r["scenario"]), int(r["seed"]), exam, kit)
        if why:
            raise LeakError(why)


CUT_CONDITION = "P4a condition not in this exam"


def cut_condition(scenario: str, exam: dict) -> bool:
    """True if `scenario` is a plain scenario of this exam's own task (task/condition/profile, no first-time or sealed
    token) whose condition or profile is not in the exam's own lists (`conditions`, `profiles`: the lists
    night.trainset.cell_problem and stage/round.py enumerate the exam's scenarios from). Structural: the scenario string
    against the exam's lists, never an error text (D106: Era 2's step-1 exam cut the P4a conditions to 6)."""
    from stage import firsttime as FT  # noqa: PLC0415
    scen = str(scenario)
    if FT.is_ft_token(scen) or "@" in scen or FT.tid_of(scen):
        return False
    parts = scen.split("/")
    if len(parts) != 3 or parts[0] != "P4a" or parts[0] != exam.get("task"):
        return False
    _, cond, prof = parts
    conds, profs = list(exam.get("conditions") or []), list(exam.get("profiles") or [])
    return bool(conds) and bool(profs) and (cond not in conds or prof not in profs)


def cut_seed_problem(scenario: str, seed: int, exam: dict) -> str | None:
    """The seed checks of a row whose condition (or profile) this exam cut, so it is left out only if it would be a
    clean train row were its condition in the exam. night/trainset.py is not edited (D106): cell_problem runs on the
    same seed with a scenario this exam knows (its first condition, the row's profile if known) against a copy of the
    exam without the per-cell block scheme, so every seed check runs (train split, not dev/guard/parity/held-out, no
    forbidden block, not the Vault's held-out block, no first-time or sealed token); only the per-cell block check is
    skipped, as the cut condition has no block in this exam. The multi-scene offset check (P4A_OFFSETS) runs as for
    every P4a row."""
    conds, profs = list(exam["conditions"]), list(exam["profiles"])
    prof = scenario.split("/")[2]
    known = f"{exam['task']}/{conds[0]}/{prof if prof in profs else profs[0]}"
    seeds = {k: v for k, v in (exam.get("seeds") or {}).items() if k != "train"}
    why = p4a_seed_problem(known, seed, {**exam, "seed_scheme": {**(exam.get("seed_scheme") or {}), "kind": "none"},
                                          "seeds": seeds})
    return f"{scenario} (seed checks as {known}): {why}" if why else None


def admitted_rows(rows: list[dict], exam: dict, tasks_root: Path | None = None) -> tuple[list[dict], dict]:
    """At use time: (rows still admitted, {reason: n} of the rows left out). A task that left the dropped pool since
    the set was built (re-validated into ready, or named by an exam) is never used again; nor is a P4a row whose
    condition (or profile) this exam cut (D106: counted under CUT_CONDITION, only after its seed passed every seed
    check); every other problem is a LeakError (the set itself is wrong)."""
    kit = sources(tasks_root)["kit"]
    keep, gone = [], {}
    for r in rows:
        task = str(r["task"])
        if task != "P4a" and task not in kit:
            gone[f"{task}: no longer a dropped task"] = gone.get(f"{task}: no longer a dropped task", 0) + 1
            continue
        why = row_problem(task, str(r["scenario"]), int(r["seed"]), exam, kit)
        if why and task == "P4a" and cut_condition(str(r["scenario"]), exam):
            seed_why = cut_seed_problem(str(r["scenario"]), int(r["seed"]), exam)
            if seed_why:
                raise LeakError(seed_why)
            gone[CUT_CONDITION] = gone.get(CUT_CONDITION, 0) + 1
            continue
        if why:
            raise LeakError(why)
        keep.append(r)
    return keep, gone


def veil_problems(texts) -> list[str]:
    """Veil hits (veil.core.lint) in the texts a model or Jane is shown."""
    from veil.core import lint  # noqa: PLC0415
    out = []
    for t in texts:
        for v in lint(str(t or "")):
            out.append(f"{str(t)[:60]!r}: {getattr(v, 'pattern', v)}")
    return out
