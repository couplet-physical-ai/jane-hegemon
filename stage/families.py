"""Era 2 (D99): the ten task families, per-family scoring and reporting, direct-known tasks, the known cap and its
rotation, and the Vault's family-stratified first-time draw. Everything here is keyed on the exam's `era: 2`: without
it every helper returns "nothing Era 2" (an Era-1 exam such as lineage 8's is untouched).

The exam keys (D99 and its addendum 1; written by scripts/era2.py plan, read by the pack, the driver and the Vault):

    "era": 2,
    "families": [0, 1, 3, 7, 8],                      # the families present in this lineage (D99's list, 0-9)
    "task_family": 0,                                 # the base task's (P4a's) family; absent = 0 (pick-and-place)
    "era2_step": {"n": 1, "end_after_gen": 1},        # a ramp step lineage: the driver ends it at gen 1's verdict
    "era2": {"known_cap": 7,                          # known tasks per family (the base task counts in its family)
             "ft_split": {"dev": 2, "heldout": 1},    # first-time tasks per family (the Vault holds out `heldout`)
             "targets": {"0": {"known": 7, "first_time": 3}, ...},   # this step's sizes per family
             "reserve": {"T302": {"family": 0, "out_at": 9, "why": "..."}, ...}}   # rotated out (never re-enter)

A task's family is task.json `family` (an int 0-9; absent = 0) and its exam spec's `family` (first_time.tasks[TID],
graduated.tasks[TID]); P4a's scenarios are family `task_family` (0). A sealed first-time held-out token stays opaque:
its family is known only after the Vault's release at the final (RUN/heldout/ft-cells.json names the scenario, the
released package RUN/heldout/tasks/<TID>/task.json the family; `released_families`), never before.

Direct-known tasks (D99): `graduated.tasks[TID].origin == "era2-direct"` is a task authored straight into the known set
(train, dev and guard from fresh offsets) without first-time history. It is a graduated task like any other for the
seeds, the seed check, D90's train repair and the night's train-set check (stage/firsttime.py graduated_*).
"""
from __future__ import annotations

import json
import random
from pathlib import Path

FAMILIES = {
    0: "pick-and-place",
    1: "insertion and assembly",
    2: "pouring and scooping",
    3: "articulated objects",
    4: "soft and deformable",
    5: "tool use",
    6: "wiping and cleaning",
    7: "in-hand reorienting",
    8: "precise lab handling",
    9: "long multi-step jobs",
}
SHORT = {0: "pick-place", 1: "insertion", 2: "pouring", 3: "articulated", 4: "soft", 5: "tool use", 6: "wiping",
         7: "in-hand", 8: "lab handling", 9: "multi-step"}
ORIGIN_DIRECT = "era2-direct"
DEFAULT_KNOWN_CAP = 7                               # D99 addendum 1 (was 4 in D99)
DEFAULT_FT_SPLIT = {"dev": 2, "heldout": 1}         # D99 addendum 1 (was 1 + 1 in D99)
# D99 addendum 1's ramp (known, first-time) per family and step; an exam's era2.targets overrides it
STEP_TARGETS = {
    1: {0: (7, 3), 1: (3, 3), 3: (3, 3), 7: (3, 3), 8: (3, 3)},
    2: {0: (7, 3), 1: (5, 3), 3: (5, 3), 7: (5, 3), 8: (5, 3), 5: (3, 3), 6: (3, 3), 9: (3, 3)},
    3: {0: (7, 3), 1: (7, 3), 3: (7, 3), 7: (7, 3), 8: (7, 3), 5: (5, 3), 6: (5, 3), 9: (5, 3), 2: (3, 3), 4: (3, 3)},
}
# D99 note 5 ruling 3: a new family (not family 0, not in the previous exam's families) enters a step exam only with at
# least this many READY tasks (train, a dev first-time task and a sealed one); the step exam is ready when at least
# STEP_MIN_FAMILIES new families qualify. A family below the minimum is held to the next step.
ENTRY_MIN = {"known": 1, "first_time": 2}
STEP_MIN_FAMILIES = 2
STRATIFIED_METHOD = ("family-stratified (D99, era 2): rng = random.Random(split_seed); for each family in ascending "
                     "order, its tasks carried sealed are held out first and rng.sample(sorted(its other TIDs), k - "
                     "carried) the rest, k = min(n_family, max(ft_split.heldout, carried))")


class Era2Error(ValueError):
    """An Era-2 key this code refuses (never guessed)."""


# ------------------------------------------------------------------------------------------------ the exam keys
def era2(exam: dict | None) -> bool:
    return isinstance(exam, dict) and exam.get("era") == 2


def check_family(v, where: str = "family") -> int:
    if isinstance(v, bool) or not isinstance(v, int) or not 0 <= v <= 9:
        raise Era2Error(f"{where} {v!r}: want an int 0-9 (D99's families)")
    return v


def families(exam: dict | None) -> list[int]:
    """The exam's family list (sorted), [] for an Era-1 exam."""
    if not era2(exam):
        return []
    fs = exam.get("families")
    if not isinstance(fs, list) or not fs:
        raise Era2Error("an era-2 exam needs `families`: a non-empty list of ints 0-9")
    out = sorted({check_family(f, "families[]") for f in fs})
    if len(out) != len(fs):
        raise Era2Error(f"families {fs}: duplicates")
    return out


def name(f: int) -> str:
    return FAMILIES[check_family(f)]


def params(exam: dict | None) -> dict:
    """{known_cap, ft_split {dev, heldout}} of an era-2 exam (the defaults of D99 addendum 1 when absent)."""
    e = (exam or {}).get("era2") or {}
    split = {**DEFAULT_FT_SPLIT, **(e.get("ft_split") or {})}
    cap = int(e.get("known_cap", DEFAULT_KNOWN_CAP))
    if cap < 1 or int(split["dev"]) < 0 or int(split["heldout"]) < 1:
        raise Era2Error(f"era2 known_cap {cap} / ft_split {split}: want cap >= 1, dev >= 0, heldout >= 1")
    return {"known_cap": cap, "ft_split": {"dev": int(split["dev"]), "heldout": int(split["heldout"])}}


def targets(exam: dict | None = None, step: int | None = None) -> dict[int, dict]:
    """{family: {"known": k, "first_time": f}}: the exam's era2.targets, else STEP_TARGETS[step]."""
    t = ((exam or {}).get("era2") or {}).get("targets")
    if t:
        return {check_family(int(f), "era2.targets key"): {"known": int(v["known"]), "first_time": int(v["first_time"])}
                for f, v in sorted(t.items(), key=lambda kv: int(kv[0]))}
    if step not in STEP_TARGETS:
        raise Era2Error(f"no era2.targets in the exam and no default for step {step} (steps {sorted(STEP_TARGETS)})")
    return {f: {"known": k, "first_time": ft} for f, (k, ft) in sorted(STEP_TARGETS[step].items())}


def step(exam: dict | None) -> dict | None:
    """The exam's `era2_step` ({"n": k, "end_after_gen": g}) or None."""
    s = (exam or {}).get("era2_step") if era2(exam) else None
    if s is None:
        return None
    if not isinstance(s, dict) or not isinstance(s.get("n"), int) or not isinstance(s.get("end_after_gen"), int) \
            or s["end_after_gen"] < 0:
        raise Era2Error(f"era2_step {s!r}: want {{\"n\": <step>, \"end_after_gen\": <gen >= 0>}}")
    return s


def task_family(tj: dict) -> int:
    """task.json `family` (absent = 0, pick-and-place)."""
    return check_family(tj.get("family", 0), f"{tj.get('id', 'task')} family")


def spec_family(spec: dict | None) -> int | None:
    if not isinstance(spec, dict) or "family" not in spec:
        return None
    return check_family(spec["family"], "spec family")


def _tasks_dir(tasks_dir: Path | None) -> Path:
    from stage import firsttime as FT  # noqa: PLC0415
    return Path(tasks_dir) if tasks_dir else FT.tasks_root()


def family_of(scenario: str, exam: dict | None, released: dict[str, int] | None = None,
              tasks_dir: Path | None = None) -> int | None:
    """The family of a scenario: the base task's (P4a: `task_family`, 0); a task's (T<nnn>/...) from its exam spec,
    else its package's task.json, else 0; a sealed held-out token (F...) only from `released` (released_families, at
    the final), else None: before the release a token has no family."""
    from stage import firsttime as FT  # noqa: PLC0415
    s = str(scenario)
    if FT.is_ft_token(s):
        return (released or {}).get(s)
    tid = FT.tid_of(s)
    if tid is None:
        return check_family((exam or {}).get("task_family", 0), "task_family")
    for spec in (((exam or {}).get("graduated") or {}).get("tasks") or {}).get(tid), \
            (((exam or {}).get("first_time") or {}).get("tasks") or {}).get(tid):
        f = spec_family(spec)
        if f is not None:
            return f
    tj = _tasks_dir(tasks_dir) / tid / "task.json"
    if tj.is_file():
        try:
            return task_family(json.loads(tj.read_text()))
        except (ValueError, OSError):
            return 0
    return 0


def released_families(run: Path | None) -> dict[str, int]:
    """token -> family of a lineage's first-time held-out cells, only after the Vault's release at the final
    (RUN/vault-ft-release.json, RUN/heldout/ft-cells.json, RUN/heldout/tasks/<TID>/task.json); {} before it."""
    if run is None:
        return {}
    run = Path(run)
    cells = run / "heldout" / "ft-cells.json"
    if not (run / "vault-ft-release.json").exists() or not cells.is_file():
        return {}
    try:
        m = json.loads(cells.read_text())
    except (ValueError, OSError):
        return {}
    out = {}
    for tok, c in m.items():
        tid = str((c or {}).get("scenario", "")).split("/", 1)[0]
        tj = run / "heldout" / "tasks" / tid / "task.json"
        try:
            out[tok] = task_family(json.loads(tj.read_text())) if tj.is_file() else 0
        except (ValueError, OSError, Era2Error):
            out[tok] = 0
    return out


# ------------------------------------------------------------------------------------------------ scoring, reporting
def _smean(rows: list[dict]) -> float | None:
    by: dict[str, list[float]] = {}
    for r in rows:
        if r.get("valid"):
            by.setdefault(r["scenarioId"], []).append(float(r["score"]))
    return sum(sum(v) / len(v) for v in by.values()) / len(by) if by else None


def _o(k: float | None, f: float | None) -> float | None:
    return 0.5 * k + 0.5 * f if k is not None and f is not None else None


def _r4(x):
    return None if x is None else round(float(x), 4)


def _part(r: dict, exam: dict | None) -> str:
    """RunScore.part, else (an untagged row) known for the base task and graduated tasks, first_time otherwise."""
    from stage import firsttime as FT  # noqa: PLC0415
    if r.get("part"):
        return r["part"]
    return "known" if FT.tid_of(r["scenarioId"]) in set(FT.graduated_tids(exam)) else FT.part_of(r["scenarioId"])


def per_family(rows: list[dict], exam: dict | None, released: dict[str, int] | None = None,
               tasks_dir: Path | None = None) -> dict[str, dict]:
    """{"<f>": {name, K, F, O, k_scenarios, f_scenarios}} over the exam's families (and any other family a row
    names). K / F: scenario means of the family's valid known / first-time runs (RunScore.part), O = 1/2 K + 1/2 F
    (None when a part is missing). Rows of a still-sealed token have no family and count in no family."""
    groups: dict[int, list[dict]] = {f: [] for f in families(exam)}
    for r in rows:
        f = family_of(r["scenarioId"], exam, released, tasks_dir)
        if f is not None:
            groups.setdefault(f, []).append(r)
    out = {}
    for f in sorted(groups):
        kn = [r for r in groups[f] if _part(r, exam) == "known"]
        ft = [r for r in groups[f] if _part(r, exam) == "first_time"]
        k, fv = _smean(kn), _smean(ft)
        out[str(f)] = {"name": FAMILIES[f], "K": _r4(k), "F": _r4(fv), "O": _r4(_o(k, fv)),
                       "k_scenarios": len({r["scenarioId"] for r in kn}), "f_scenarios": len({r["scenarioId"] for r in ft})}
        pv = _pmean(groups[f])
        if pv is not None:   # D99 family 9: the scenario mean of the sub-goals reached in order (never in O, K or F)
            out[str(f)]["P"] = _r4(pv)
        cs = _mmean(groups[f], "chain_success")
        if cs is not None:   # L13 chain judge (report-only): full-chain success of the full-chain cells
            out[str(f)]["CS"] = _r4(cs)
    return out


def _isnum(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _mmean(rows: list[dict], key: str) -> float | None:
    """Scenario mean of a numeric RunScore metric over the valid rows that carry it, else None."""
    by: dict[str, list[float]] = {}
    for r in rows:
        v = (r.get("metrics") or {}).get(key)
        if r.get("valid") and isinstance(v, (int, float)) and not isinstance(v, bool):
            by.setdefault(r["scenarioId"], []).append(float(v))
    return sum(sum(v) / len(v) for v in by.values()) / len(by) if by else None


STYLE_NAMES = {"P": "prep and measure", "I": "instrument", "X": "fixture and run", "H": "hot handling",
               "M": "mechanical test and post", "R": "record and disposition", "-": "unstyled"}


def chains(rows: list[dict]) -> dict | None:
    """L13 chain judge (research/L13/tasks/stage-kit.md): the chain cells' aggregates over the valid rows that carry
    `stage_credit`, None when none does (every report before L13 is unchanged). Aggregates only (no task or scenario
    id): stage credit, chain success and the run score (full-chain cells, scenario means), stage-start cells' window
    credit, the mean position of the first failed stage (as a fraction of the stages run), hot contacts per cell, and per
    style of work the mean stage credit ("stage credit inside chains", research/L13/dynamics/scoring.md section 3)."""
    rs = [r for r in rows if r.get("valid") and isinstance((r.get("metrics") or {}).get("stage_credit"), (int, float))]
    if not rs:
        return None
    full = [r for r in rs if int(r["metrics"].get("stage_start") or 1) == 1]
    short = [r for r in rs if int(r["metrics"].get("stage_start") or 1) > 1]
    style: dict[str, list[float]] = {}
    ff = []
    for r in rs:
        m = r["metrics"]
        ps = [p for p in str(m.get("stage_pass") or "").split(",") if p != ""]
        sy = str(m.get("stage_style") or "")
        for i, p in enumerate(ps):
            style.setdefault(sy[i] if i < len(sy) else "-", []).append(float(p))
        if ps:
            k = m.get("stage_first_failed")
            ff.append((float(k) - 1.0) / len(ps) if isinstance(k, int) else 1.0)
    hc = [float(r["metrics"]["hot_contacts"]) for r in rs if _isnum(r["metrics"].get("hot_contacts"))]
    return {"cells": len(rs), "full_cells": len(full), "start_cells": len(short),
            "stage_credit": _r4(_mmean(full, "stage_credit")), "chain_success": _r4(_mmean(full, "chain_success")),
            "run_score": _r4(_mmean(full, "run_score")), "start_credit": _r4(_mmean(short, "stage_credit")),
            "hot_contacts_per_cell": _r4(sum(hc) / len(hc)) if hc else None,
            "first_failed_at": _r4(sum(ff) / len(ff)) if ff else None,
            "by_style": {STYLE_NAMES.get(s, s): {"stages": len(v), "passed": _r4(sum(v) / len(v))}
                         for s, v in sorted(style.items())}}


def _pmean(rows: list[dict]) -> float | None:
    """Scenario mean of metrics.subgoal_frac over the valid rows that carry it (multi-goal tasks only), else None. L13
    chain judge (families.md section 3): P = the weighted stage credit (metrics.stage_credit) on a row that has it."""
    by: dict[str, list[float]] = {}
    for r in rows:
        m = r.get("metrics") or {}
        v = m.get("stage_credit", m.get("subgoal_frac"))
        if r.get("valid") and v is not None:
            by.setdefault(r["scenarioId"], []).append(float(v))
    return sum(sum(v) / len(v) for v in by.values()) / len(by) if by else None


def era1_scenarios(exam: dict | None, tasks_dir: Path | None = None) -> list[str]:
    """The retained pick-and-place known dev scenarios of an exam: the base task's (when it is family 0) and every
    family-0 graduated task's (the Era-1 line's scenarios)."""
    from stage import firsttime as FT  # noqa: PLC0415
    e = exam or {}
    out = []
    if check_family(e.get("task_family", 0), "task_family") == 0 and e.get("task"):
        out += [f"{e['task']}/{c}/{p}" for c in e.get("conditions") or [] for p in e.get("profiles") or []]
    out += [s for s in FT.graduated_scenarios(e) if family_of(s, e, tasks_dir=tasks_dir) == 0]
    return out


def era1_line(rows: list[dict], scenarios: list[str]) -> dict:
    """The Era-1 line (D99): pick-and-place only, on the retained pick-and-place scenarios: the scenario mean of the
    valid runs of exactly those scenario ids (a lineage-8 arm on the same ids gives the exact comparison)."""
    want = set(scenarios)
    rs = [r for r in rows if r["scenarioId"] in want]
    return {"K": _r4(_smean(rs)), "scenarios": len({r["scenarioId"] for r in rs}), "of": len(want)}


def summary(rows: list[dict], exam: dict | None, released: dict[str, int] | None = None,
            tasks_dir: Path | None = None) -> dict | None:
    """The Era-2 report of one arm: the headline (O, K, F: the promotion statistic, scenario means), the family mean of
    O, per-family O/K/F and the Era-1 line. None for an Era-1 exam. Aggregates only (no task or scenario id)."""
    if not era2(exam):
        return None
    kn = [r for r in rows if _part(r, exam) == "known"]
    ft = [r for r in rows if _part(r, exam) == "first_time"]
    k, f = _smean(kn), _smean(ft)
    fam = per_family(rows, exam, released, tasks_dir)
    os_ = [v["O"] for v in fam.values() if v["O"] is not None]
    ch = chains(rows)   # L13 stage kit: report-only, present only when chain cells carry stage credit
    return {"era": 2, "headline": {"O": _r4(_o(k, f)), "K": _r4(k), "F": _r4(f)},
            "family_mean_O": _r4(sum(os_) / len(os_)) if os_ else None, "families": fam,
            "era1": era1_line(rows, era1_scenarios(exam, tasks_dir)), **({"chains": ch} if ch else {})}


def _x(v) -> str:
    return "-" if v is None else f"{float(v):.3f}"


def line(s: dict, head: str = "") -> str:
    """The lineage.log line of an Era-2 summary: `<head> Era 2 O .. (K .., F ..); family mean O ..; <family> O/K/F ..;
    Era-1 line (pick-and-place, retained scenarios) K ..`."""
    h = s["headline"]
    fams = "; ".join(f"{SHORT[int(f)]} O {_x(v['O'])} K {_x(v['K'])} F {_x(v['F'])}"
                     + (f" sub-goals {_x(v['P'])}" if v.get("P") is not None else "") for f, v in s["families"].items())
    e1 = s.get("era1") or {}
    return (f"{head}Era 2 O {_x(h['O'])} (K {_x(h['K'])}, F {_x(h['F'])}); family mean O {_x(s.get('family_mean_O'))}; "
            f"{fams}; Era-1 line (pick-and-place, {e1.get('scenarios', 0)} retained scenarios) K {_x(e1.get('K'))}"
            + (chains_line(s["chains"]) if s.get("chains") else ""))


def chains_line(c: dict) -> str:
    """The lineage.log tail of the L13 stage kit's chain aggregates (report-only)."""
    return (f"; chains: stage credit {_x(c.get('stage_credit'))}, chain success {_x(c.get('chain_success'))}, run score "
            f"{_x(c.get('run_score'))} ({c.get('full_cells', 0)} full-chain cells), stage-start credit "
            f"{_x(c.get('start_credit'))} ({c.get('start_cells', 0)} cells), first failed stage at "
            f"{_x(c.get('first_failed_at'))} of the way")


# ------------------------------------------------------------------------------------------------ direct-known tasks
def is_direct(spec: dict | None) -> bool:
    return isinstance(spec, dict) and spec.get("origin") == ORIGIN_DIRECT


def check_direct(tid: str, spec: dict, exam: dict) -> list[str]:
    """Problems of a direct-known task's exam spec (D99): only in an era-2 exam; a family the exam lists; fresh
    offsets for dev, guard and train inside the stride and off D41's +16..+19."""
    from stage import firsttime as FT  # noqa: PLC0415
    p = []
    if not era2(exam):
        p.append(f"{tid}: origin {ORIGIN_DIRECT} needs an era-2 exam (`era: 2`)")
    try:
        f = spec_family(spec)
        if f is None:
            p.append(f"{tid}: a direct-known task needs its `family`")
        elif era2(exam) and f not in families(exam):
            p.append(f"{tid}: family {f} is not in the exam's families {families(exam)}")
    except Era2Error as e:
        p.append(f"{tid}: {e}")
    for k in ("conditions", "profiles"):
        if not spec.get(k):
            p.append(f"{tid}: no {k}")
    offs = spec.get("offsets") or {}
    for split in ("dev", "guard", "train"):
        o = offs.get(split)
        if not (isinstance(o, list) and len(o) == 2 and all(isinstance(x, int) for x in o) and 0 <= o[0] <= o[1] < FT.STRIDE):
            p.append(f"{tid}: offsets.{split} {o!r}: want [lo, hi] within +0..+{FT.STRIDE - 1}")
        elif o[0] <= FT.VALIDATION_OFFSETS[1] and FT.VALIDATION_OFFSETS[0] <= o[1]:
            p.append(f"{tid}: offsets.{split} {o} overlaps D41's validation offsets +16..+19")
    return p


def check_exam(exam: dict) -> list[str]:
    """Problems of an era-2 exam's keys ([] for an Era-1 exam): families, the step, the parameters, every task's family
    in the list, direct-known specs, and the known cap per family (the base task counts in its family)."""
    if not era2(exam):
        return [f"{t}: origin {ORIGIN_DIRECT} in an Era-1 exam" for t, s in
                (((exam or {}).get("graduated") or {}).get("tasks") or {}).items() if is_direct(s)]
    p: list[str] = []
    try:
        fams = families(exam)
        step(exam)
        cap = params(exam)["known_cap"]
    except Era2Error as e:
        return [str(e)]
    count = {f: 0 for f in fams}
    base = int(exam.get("task_family", 0))
    if exam.get("task") and exam.get("conditions"):
        count[base] = count.get(base, 0) + 1
    for tid, spec in sorted(((exam.get("graduated") or {}).get("tasks") or {}).items()):
        try:
            f = spec_family(spec)
        except Era2Error as e:
            p.append(f"{tid}: {e}")
            continue
        f = 0 if f is None else f
        count[f] = count.get(f, 0) + 1
        if is_direct(spec):
            p += check_direct(tid, spec, exam)
    for tid, spec in sorted(((exam.get("first_time") or {}).get("tasks") or {}).items()):
        try:
            f = spec_family(spec)
        except Era2Error as e:
            p.append(f"{tid}: {e}")
            continue
        if (0 if f is None else f) not in fams:
            p.append(f"first-time {tid}: family {f} not in the exam's families {fams}")
    for f, c in sorted(count.items()):
        if f not in fams:
            p.append(f"family {f} has {c} known task(s) but is not in the exam's families {fams}")
        if c > cap:
            p.append(f"family {f} ({FAMILIES[f]}): {c} known tasks > the cap {cap}")
    return p


# ------------------------------------------------------------------------------------------------ rotation
def order_key(tid: str, spec: dict) -> tuple:
    """Newest first: the lineage a known task entered from (`from_lineage`; a direct task's `authored_for`), then the
    TID, both descending."""
    lin = spec.get("from_lineage", spec.get("authored_for", 0))
    return (-int(lin or 0), [-ord(c) for c in tid])


def rotate(tasks: dict[str, dict], cap: int, pinned: list[str] | None = None, base_family: int | None = 0,
           newest: list[str] | None = None) -> tuple[dict[str, dict], dict[str, int]]:
    """The known cap per family (D99: newest in, oldest out). tasks: TID -> graduated spec (with `family`, absent 0).
    Per family, the order of who stays: `pinned` (the exam's own choice, in its order), then `newest` (this boundary's
    graduating tasks), then the rest newest first (order_key). The base task (P4a, `base_family`) takes one place of
    its family. -> (kept specs, retired {TID: family})."""
    pinned, newest = list(pinned or []), list(newest or [])
    by: dict[int, list[str]] = {}
    for tid, spec in tasks.items():
        by.setdefault(spec_family(spec) or 0, []).append(tid)
    kept, out = {}, {}
    for f, tids in sorted(by.items()):
        room = cap - (1 if base_family is not None and f == base_family else 0)
        rest = sorted((t for t in tids if t not in pinned and t not in newest), key=lambda t: order_key(t, tasks[t]))
        order = [t for t in pinned if t in tids] + sorted((t for t in tids if t in newest and t not in pinned),
                                                          key=lambda t: order_key(t, tasks[t])) + rest
        for i, t in enumerate(order):
            if i < max(0, room):
                kept[t] = tasks[t]
            else:
                out[t] = f
    return dict(sorted(kept.items())), dict(sorted(out.items()))


# ------------------------------------------------------------------------------------------------ the Vault draw
def strata_draw(strata: dict[str, int], heldout: int, seed: int, forced: list[str] | None = None) -> list[str]:
    """The family-stratified held-out draw (D99, era 2): every family present holds out k = min(n_f, max(heldout,
    carried_f)) tasks: its tasks carried sealed first (D72), then rng.sample(sorted(the others), k - carried_f), with
    one rng = random.Random(seed) over the families in ascending order. Sorted TIDs."""
    rng = random.Random(seed)
    forced = set(forced or [])
    held: list[str] = []
    for f in sorted(set(strata.values())):
        ts = sorted(t for t, g in strata.items() if g == f)
        fixed = sorted(t for t in ts if t in forced)
        k = min(len(ts), max(int(heldout), len(fixed)))
        rest = [t for t in ts if t not in forced]
        held += fixed + rng.sample(rest, k - len(fixed))
    return sorted(held)


def strata_of(exam: dict, specs: dict[str, dict]) -> dict[str, int] | None:
    """TID -> family of the first-time tasks (specs: first_time.tasks + tasks carried sealed) for an era-2 exam; None
    for an Era-1 exam (the D44 draw). A spec without `family` is family 0."""
    if not era2(exam):
        return None
    return {t: (spec_family(s) or 0) for t, s in sorted(specs.items())}
