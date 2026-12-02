"""L13 DYNAMICS cells of an exam (B3 / B12): the scenarios, cells, seeds and episode specs of the exam's `dynamics`
block. Stdlib only (the freeze copies stage/ alone; the specs come from tasks.kit.dyn.spec, also stdlib).

    exam["dynamics"] = {"tasks": {"T1350": {"category": "roll-stop", "task_type": "trap"}}, "reps": 10,
                        "regression": {"scenarios": [...], "reps": R}}     (stage/toplines.py reads the same block)

Scenarios: <TID>/<condition>/<profile> for each condition of the package (or the block's `conditions`) and each exam
profile (task.json `exam_profiles`, or the block's `profiles`). Dev reps per scenario: the regression override, the
block's `reps`, else the exam's dev reps (stage/toplines.py dyn_reps: the same rule). Cell r of a scenario has the
kit's seed at offset r (960000 + 20 x cell + r, keyed by (task, seed)); offsets +16..+19 are validation-only (D41).
"""
from __future__ import annotations

from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
VALIDATION = range(16, 20)


def block(exam: dict | None) -> dict:
    d = (exam or {}).get("dynamics")
    return d if isinstance(d, dict) else {}


def on(exam: dict | None) -> bool:
    return bool(block(exam).get("tasks"))


def tids(exam: dict | None) -> list[str]:
    return sorted(block(exam).get("tasks") or {})


def package(tid: str, tasks_root: Path | None = None) -> Path:
    return Path(tasks_root or REPO / "tasks") / tid


def scenarios(exam: dict, tasks_root: Path | None = None) -> list[str]:
    from tasks.kit.dyn import spec as DS  # noqa: PLC0415
    out = []
    for tid in tids(exam):
        t = DS.load(package(tid, tasks_root))
        b = (block(exam)["tasks"] or {}).get(tid) or {}
        conds = b.get("conditions") or t["conditions"]
        profs = b.get("profiles") or t.get("exam_profiles") or t["profiles"]
        out += [f"{tid}/{c}/{p}" for c in conds for p in profs]
    return out


def reps(exam: dict, scenario: str) -> int:
    d = block(exam)
    reg = d.get("regression") or {}
    if scenario in (reg.get("scenarios") or ()):
        return int(reg["reps"])
    if d.get("reps") is not None:
        return int(d["reps"])
    return int(((exam.get("dev_reps") or {}).get("default")) or exam["reps"])


def cells(exam: dict, tasks_root: Path | None = None) -> list[tuple[str, int, int]]:
    """[(scenario, rep, seed)] of the exam's dynamics dev cells. Raises ValueError when reps reach the validation
    offsets."""
    from tasks.kit.dyn import spec as DS  # noqa: PLC0415
    out = []
    for sc in scenarios(exam, tasks_root):
        tid, c, p = sc.split("/")
        t = DS.load(package(tid, tasks_root))
        n = reps(exam, sc)
        if n > VALIDATION.start:
            raise ValueError(f"{sc}: {n} reps reach the validation offsets +16..+19 (D41)")
        out += [(sc, r, DS.cell_seed(t, c, p, r)) for r in range(n)]
    return out


def keyed_seeds(exam: dict, tasks_root: Path | None = None) -> set[tuple[str, int]]:
    """(task, seed) of every dynamics dev cell (stage/seedcheck.py ft_new 'dynamics dev')."""
    return {(sc.split("/", 1)[0], s) for sc, _r, s in cells(exam, tasks_root)}


def specs(exam: dict, reflex: dict, tasks_root: Path | None = None) -> list[dict]:
    """The lane specs of every dynamics dev cell for one reflex source (tasks.kit.dyn.spec reflex_library /
    reflex_ref / reflex_hold)."""
    from tasks.kit.dyn import spec as DS  # noqa: PLC0415
    out = []
    for sc, r, s in cells(exam, tasks_root):
        tid, c, p = sc.split("/")
        e = DS.episode_spec(package(tid, tasks_root), c, p, s, reflex, rep=r)
        e["scenario"] = sc
        out.append(e)
    return out
