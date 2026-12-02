"""L13 (prereg Amendment 8, scoring.md sections 4, 7, 9): the python side of pack/toplines.ts. Each run of an arm gets its
part from its suite (stage/round.py do_eval calls `tag_parts`): a run whose task id is in the exam's `dynamics.tasks` is
DYNAMICS (part `dyn_known`, metrics.suite "dynamics"); every other run is STATIC (`static_known`, or
`static_first_time` for a first-time-dev scenario / sealed first-time token, metrics.suite "static").

Keyed on the exam's `dynamics` block with at least one task. Without it nothing here is called (round.py takes its old
path, byte for byte): the parts stay `known` / `first_time` (stage/firsttime.py) and every row is what it was.

Report (Amendment 8): OVERALL = 1/2 STATIC + 1/2 DYNAMICS, STATIC = 1/2 K_S + 1/2 F_S, DYNAMICS = K_D (no first-time
dynamics part in L13), each by category and task type (DYNAMICS: dynamics.tasks[TID].category / task_type; STATIC: the
task family, D99, and the spec's `task_type` when it has one). Aggregates only: no task id, no scenario id.
"""
from __future__ import annotations

from stage import firsttime as FT

SK, SF, DK = "static_known", "static_first_time", "dyn_known"
STATIC_PARTS = (SK, SF)
DYN_PARTS = (DK,)
OLD = {SK: "known", SF: "first_time"}


def dynamics(exam: dict | None) -> dict:
    d = (exam or {}).get("dynamics")
    return d if isinstance(d, dict) else {}


def on(exam: dict | None) -> bool:
    """The exam has DYNAMICS cells (a `dynamics` block with at least one task)."""
    return bool(dynamics(exam).get("tasks"))


def dyn_tids(exam: dict | None) -> list[str]:
    return sorted(dynamics(exam).get("tasks") or {}) if on(exam) else []


def is_dyn(scenario: str, exam: dict | None) -> bool:
    t = FT.tid_of(scenario)
    return bool(t and on(exam) and t in (dynamics(exam).get("tasks") or {}))


def dyn_reps(exam: dict, scenario: str) -> int:
    """Dev reps of a dynamics scenario (pack/toplines.ts dynReps: the same rule)."""
    d = dynamics(exam)
    reg = d.get("regression") or {}
    if scenario in (reg.get("scenarios") or ()):
        return int(reg["reps"])
    if d.get("reps") is not None:
        return int(d["reps"])
    return int(((exam.get("dev_reps") or {}).get("default")) or exam["reps"])


def tag_parts(exam: dict | None, rows: list[dict]) -> list[dict]:
    """RunScore.part (and metrics.suite) of every row of a dynamics exam, from the row's suite. The static rows take
    stage/firsttime.py's known / first_time (when the block is frozen; else known) under their top-line names."""
    if not on(exam):
        raise ValueError("toplines.tag_parts on an exam without dynamics cells (round.py keeps its old path there)")
    dyn = [r for r in rows if is_dyn(r["scenarioId"], exam)]
    ids = {id(r) for r in dyn}
    static = [r for r in rows if id(r) not in ids]
    st = FT.tag_parts(exam, static) if FT.frozen(exam) else [{**r, "part": "known"} for r in static]
    out_static = iter([{**r, "part": SK if r.get("part") == "known" else SF,
                        "metrics": {**(r.get("metrics") or {}), "suite": "static"}} for r in st])
    out = []
    for r in rows:
        if id(r) in ids:
            out.append({**r, "part": DK, "metrics": {**(r.get("metrics") or {}), "suite": "dynamics"}})
        else:
            out.append(next(out_static))
    return out


def static_view(rows: list[dict]) -> list[dict]:
    """The static half in the old part names (known / first_time), for every pre-L13 reader (families summary, the
    first-time event). Rows without a top-line part come back as they are (the very list)."""
    if not any(r.get("part") in STATIC_PARTS + DYN_PARTS for r in rows):
        return rows
    return [{**r, "part": OLD[r["part"]]} if r.get("part") in OLD else r for r in rows if r.get("part") not in DYN_PARTS]


def _smean(rows: list[dict]) -> float | None:
    by: dict[str, list[float]] = {}
    for r in rows:
        if r.get("valid"):
            by.setdefault(r["scenarioId"], []).append(float(r["score"]))
    return (sum(sum(v) / len(v) for v in by.values()) / len(by)) if by else None


def _r4(x):
    return None if x is None else round(x, 4)


def top_lines(rows: list[dict]) -> dict:
    """OVERALL / STATIC / DYNAMICS of a tagged arm (scenario means inside each part, P-14 phase A)."""
    ks = _smean([r for r in rows if r.get("part") == SK])
    fs = _smean([r for r in rows if r.get("part") == SF])
    kd = _smean([r for r in rows if r.get("part") == DK])
    has_f = any(r.get("part") == SF for r in rows)
    st = (0.5 * ks + 0.5 * fs) if ks is not None and fs is not None else (ks if not has_f else None)
    ov = (0.5 * st + 0.5 * kd) if st is not None and kd is not None else None
    return {"OVERALL": _r4(ov), "STATIC": _r4(st), "DYNAMICS": _r4(kd), "K_S": _r4(ks), "F_S": _r4(fs), "K_D": _r4(kd)}


def node_of(scenario: str, exam: dict | None, released: dict | None = None) -> tuple[str, str, str] | None:
    """(top-line, category, task type) of a scenario; None for a sealed token before the Vault's release."""
    if is_dyn(scenario, exam):
        t = (dynamics(exam).get("tasks") or {})[FT.tid_of(scenario)]
        return "DYNAMICS", str(t.get("category") or "uncategorized"), str(t.get("task_type") or "untyped")
    from stage import families as FAM  # noqa: PLC0415
    f = FAM.family_of(scenario, exam, released)
    if f is None:
        return None
    tid = FT.tid_of(scenario)
    spec = ((((exam or {}).get("graduated") or {}).get("tasks") or {}).get(tid)
            or (((exam or {}).get("first_time") or {}).get("tasks") or {}).get(tid) or {}) if tid else {}
    return "STATIC", FAM.name(f), str(spec.get("task_type") or FAM.name(f))


def summary(rows: list[dict], exam: dict | None, released: dict | None = None) -> dict:
    """The arm's top-lines and one row per (top-line, category, task type): K, F, value, scenarios, valid %."""
    groups: dict[tuple, list[dict]] = {}
    for r in rows:
        n = node_of(r["scenarioId"], exam, released)
        if n is not None:
            groups.setdefault(n, []).append(r)
    nodes = []
    for (line, cat, typ), rs in sorted(groups.items()):
        k = _smean([r for r in rs if r.get("part") != SF])
        f = _smean([r for r in rs if r.get("part") == SF])
        v = (0.5 * k + 0.5 * f) if k is not None and f is not None else (k if f is None else f)
        nodes.append({"line": line, "category": cat, "task_type": typ, "K": _r4(k), "F": _r4(f), "value": _r4(v),
                      "scenarios": len({r["scenarioId"] for r in rs}),
                      "valid_pct": round(100.0 * sum(1 for r in rs if r.get("valid")) / len(rs), 1)})
    return {"top_lines": top_lines(rows), "nodes": nodes}


def _x(v) -> str:
    return "-" if v is None else f"{v:.3f}"


def line(s: dict, head: str = "") -> str:
    """One lineage.log line: the three headlines and each category / task type value."""
    t = s["top_lines"]
    nodes = "; ".join(f"{n['line']} {n['category']} / {n['task_type']} {_x(n['value'])} ({n['scenarios']})" for n in s["nodes"])
    return (f"{head}OVERALL {_x(t['OVERALL'])} = 1/2 STATIC {_x(t['STATIC'])} (K_S {_x(t['K_S'])}, F_S {_x(t['F_S'])}) "
            f"+ 1/2 DYNAMICS {_x(t['DYNAMICS'])} (K_D {_x(t['K_D'])})" + (f" | {nodes}" if nodes else ""))
