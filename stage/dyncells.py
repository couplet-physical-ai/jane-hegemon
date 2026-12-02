"""L13 DYNAMICS cells of an exam (B3 / B12): the scenarios, cells, seeds and episode specs of the exam's `dynamics`
block. Stdlib only (the freeze copies stage/ alone; the specs come from tasks.kit.dyn.spec, also stdlib).

    exam["dynamics"] = {"tasks": {"T1350": {"category": "roll-stop", "task_type": "trap"}}, "reps": 10,
                        "regression": {"scenarios": [...], "reps": R}}     (stage/toplines.py reads the same block)

Scenarios: <TID>/<condition>/<profile> for each condition of the package (or the block's `conditions`) and each exam
profile (task.json `exam_profiles`, or the block's `profiles`). Dev reps per scenario: the regression override, the
block's `reps`, else the exam's dev reps (stage/toplines.py dyn_reps: the same rule). Cell r of a scenario has the
kit's seed at offset r (960000 + 20 x cell + r, keyed by (task, seed)); offsets +16..+19 are validation-only (D41).

Guard (B3 wiring, stage/round.py): a task's guard scenarios are its block's `guard_profiles` (absent = no dynamics guard
cells, as pack/toplines.ts dynScenarios); guard cell r has the kit's seed at offset r on the guard page (961000 + 20 x
cell + r). Train and held-out have no dynamics cells in L13 (no day shift, no rehearsal order, no F_D): `compile_cells`
refuses them, and an L2-on dynamics cell (dynamics cells run L2 off only).
"""
from __future__ import annotations

from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
VALIDATION = range(16, 20)
SPLIT_BASES = {"dev": 960000, "guard": 961000}   # the kit's split bases (stage/firsttime.py BASES), per (task, seed)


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


def guard_scenarios(exam: dict) -> list[str]:
    """<TID>/<condition>/<guard profile> of every task whose block names `guard_profiles` (pack/toplines.ts
    dynScenarios "guard": the same list); [] for a task without them."""
    out = []
    for tid in tids(exam):
        b = (block(exam)["tasks"] or {}).get(tid) or {}
        gp = b.get("guard_profiles") or []
        if gp:
            from tasks.kit.dyn import spec as DS  # noqa: PLC0415
            conds = b.get("conditions") or DS.load(package(tid))["conditions"]
            out += [f"{tid}/{c}/{p}" for c in conds for p in gp]
    return out


def seed_of(split: str, scenario: str, rep: int, tasks_root: Path | None = None) -> int:
    """The seed of dynamics cell `rep` of a scenario on a split (dev: DS.cell_seed, the same as `cells`; guard: the
    kit's guard page). Raises ValueError for another split or a rep at the validation offsets."""
    if split not in SPLIT_BASES:
        raise ValueError(f"split {split!r}: dynamics cells exist for {sorted(SPLIT_BASES)} only (no train / held-out "
                         "dynamics cells in L13)")
    if not 0 <= int(rep) < VALIDATION.start:
        raise ValueError(f"{scenario}: rep {rep} outside +0..+{VALIDATION.start - 1} (+16..+19 are D41's)")
    from tasks import kit as KIT  # noqa: PLC0415
    from tasks.kit.dyn import spec as DS  # noqa: PLC0415
    tid, c, p = scenario.split("/")
    t = DS.load(package(tid, tasks_root))
    if c not in t["conditions"] or p not in t["profiles"]:
        raise ValueError(f"{scenario}: not a cell of {tid}")
    return KIT.seed_for(t, c, p, int(rep), base=SPLIT_BASES[split])


def split_cells(exam: dict, split: str, scenarios: list[str], reps, tasks_root: Path | None = None) -> list[dict]:
    """Round cells {scenario, rep, seed} of dynamics scenarios on a split, scenario-major; `reps` = a list of reps for
    every scenario, or a function scenario -> number of reps (dev: `reps`, the toplines rule)."""
    out = []
    for sc in scenarios:
        rs = list(range(int(reps(sc)))) if callable(reps) else [int(r) for r in reps]
        out += [{"scenario": sc, "rep": r, "seed": seed_of(split, sc, r, tasks_root)} for r in rs]
    return out


def lib_prefix(library_pkg: Path) -> str:
    """The module prefix stage/box.py install_library installs a library package as (~/jh/libs/jhlib_<sha8>): the
    name the box runner resolves the candidate's reflex under (tasks.kit.dyn.spec reflex_library)."""
    from stage import exam as X  # noqa: PLC0415
    return f"jhlib_{X.files_sha(Path(library_pkg))}"


def compile_cells(cells: list[dict], split: str, phase: str, l2_on: bool, library_pkg: Path,
                  candidate: str | None = None, tasks_root: Path | None = None) -> list[dict]:
    """Round cells of dynamics scenarios -> lane specs (tasks.kit.dyn.spec episode_spec, reflex = the arm's library as
    the box installs it), each with the compiler's `cell_key` / `jh` / `scenario`. Refused (ValueError): L2 on, a split
    without dynamics cells, a seed outside its split range or at the validation offsets, a duplicate cell."""
    from stage import exam as X  # noqa: PLC0415
    from tasks.kit.dyn import spec as DS  # noqa: PLC0415
    if l2_on:
        raise ValueError("dynamics cells run L2 off only (no help-on arm)")
    if split not in SPLIT_BASES:
        raise ValueError(f"split {split!r}: no dynamics cells there in L13")
    if not cells:
        return []
    prefix = lib_prefix(library_pkg)
    reflex = DS.reflex_library(prefix)
    keys = [X.cell_key(c["scenario"], c["seed"]) for c in cells]
    if len(set(keys)) != len(keys):
        raise ValueError("duplicate dynamics cells (scenario + seed) in one compile")
    out = []
    for c, key in zip(cells, keys):
        sc, seed, rep = str(c["scenario"]), int(c["seed"]), int(c.get("rep", 0))
        X.check_seed(seed, split)
        if seed != seed_of(split, sc, rep, tasks_root):
            raise ValueError(f"{sc} rep {rep}: seed {seed} is not the cell's {split} seed")
        tid, cond, prof = sc.split("/")
        e = DS.episode_spec(package(tid, tasks_root), cond, prof, seed, reflex, rep=rep)
        e["scenario"] = sc
        e["cell_key"] = key
        e["jh"] = {"scenario": sc, "rep": rep, "seed": seed, "candidate": candidate, "phase": phase, "split": split,
                   "library_pkg": str(library_pkg), "library": prefix, "task": tid}
        out.append(e)
    return out
