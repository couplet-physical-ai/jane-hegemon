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
    if not on(exam):
        return False
    from stage import dyncells as DC  # noqa: PLC0415
    if DC.is_dyn_token(scenario):
        return True
    t = FT.tid_of(scenario)
    return bool(t and t in (dynamics(exam).get("tasks") or {}))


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
        tid = FT.tid_of(scenario)
        if not tid:
            # Opaque Vault dynamics token (D<lineage>-<hex>, R2-AS4): resolve via dynamics.tasks when single-task
            # or released mapping when provided; never leak individual token/scenario ids.
            ts = dynamics(exam).get("tasks") or {}
            if len(ts) == 1:
                tid = next(iter(ts))
            elif released and scenario in released:
                tid = FT.tid_of(str(released[scenario]))
        if not tid or tid not in (dynamics(exam).get("tasks") or {}):
            return None
        t = (dynamics(exam).get("tasks") or {})[tid]
        return "DYNAMICS", str(t.get("category") or "uncategorized"), str(t.get("task_type") or "untyped")
    from stage import families as FAM  # noqa: PLC0415
    f = FAM.family_of(scenario, exam, released)
    if f is None:
        return None
    tid = FT.tid_of(scenario)
    spec = ((((exam or {}).get("graduated") or {}).get("tasks") or {}).get(tid)
            or (((exam or {}).get("first_time") or {}).get("tasks") or {}).get(tid) or {}) if tid else {}
    return "STATIC", FAM.name(f), str(spec.get("task_type") or FAM.name(f))


def sealed_dyn_completeness(rows: list[dict], expected_dyn: dict[str, int] | None,
                            paired_rows: list[dict] | None = None) -> dict | None:
    """R2-AS4-A1: assess completeness of sealed dynamics held-out cells against `expected_dyn`
    (e.g. 3 opaque strata x 16 reps = 48 cells). Never aggregates a reduced-denominator headline:
    when fewer than all expected paired cells are valid, returns `complete=False`,
    `label="incomplete (n of 48 paired cells)"`, and `partial_mean` separately (never called K_D)."""
    if not expected_dyn:
        return None
    expected_cells = sum(int(v) for v in expected_dyn.values())
    other = paired_rows if paired_rows is not None else rows

    def valid_map(rs: list[dict]) -> tuple[dict[tuple[str, int], float], list[str]]:
        import math  # noqa: PLC0415
        m: dict[tuple[str, int], float] = {}
        dups: list[str] = []
        for r in rs:
            if r.get("part") != DK:
                continue
            sid = str(r.get("scenarioId", ""))
            rep = r.get("rep", -1)
            if sid not in expected_dyn:
                dups.append(f"unexpected {sid}#{rep}")
                continue
            if isinstance(rep, bool) or not isinstance(rep, int) or rep < 0 or rep >= int(expected_dyn[sid]):
                dups.append(f"out-of-range rep {sid}#{rep}")
                continue
            if (sid, rep) in m:
                dups.append(f"duplicate {sid}#{rep}")
                continue
            if not r.get("valid"):
                dups.append(f"invalid {sid}#{rep}")
                continue
            sc = r.get("score")
            if isinstance(sc, bool) or not isinstance(sc, (int, float)) or not math.isfinite(float(sc)) or not (0.0 <= float(sc) <= 1.0):
                dups.append(f"non-finite/unlawful score {sc} on {sid}#{rep}")
                continue
            m[(sid, rep)] = float(sc)
        return m, dups

    cm, cdups = valid_map(rows)
    im, idups = valid_map(other)
    paired_scores = [
        cm[(sid, rep)]
        for sid, reps in expected_dyn.items()
        for rep in range(int(reps))
        if (sid, rep) in cm and (sid, rep) in im
    ]
    n_valid = len(paired_scores)
    complete = (n_valid == expected_cells) and not cdups and not idups
    partial = _r4(sum(paired_scores) / n_valid) if n_valid else None
    return {
        "expected_cells": expected_cells,
        "valid_paired_cells": n_valid,
        "complete": complete,
        "label": None if complete else f"incomplete ({n_valid} of {expected_cells} paired cells)",
        "partial_mean": partial,
    }


def summary(rows: list[dict], exam: dict | None, released: dict | None = None,
            expected_dyn: dict[str, int] | None = None, paired_rows: list[dict] | None = None) -> dict:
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
    tl = top_lines(rows)
    dc = sealed_dyn_completeness(rows, expected_dyn, paired_rows)
    if dc is not None and not dc["complete"]:
        tl = {**tl, "OVERALL": None, "DYNAMICS": None, "K_D": None}
    out = {"top_lines": tl, "nodes": nodes}
    if dc is not None:
        out["sealed_dyn_completeness"] = dc
    return out


def _x(v) -> str:
    return "N/A" if v is None else f"{v:.3f}"


def line(s: dict, head: str = "", exam: dict | None = None) -> str:
    """One lineage.log line: the three headlines and each category / task type value."""
    t = s["top_lines"]
    ft_lbl = " [repeated, not first-time]" if ((exam or {}).get("first_time") or {}).get("repeated_dev") else ""
    nodes = "; ".join(f"{n['line']} {n['category']} / {n['task_type']} {_x(n['value'])} ({n['scenarios']})" for n in s["nodes"])
    dc = s.get("sealed_dyn_completeness")
    if dc is not None and not dc.get("complete"):
        lbl = dc["label"]
        pm = f" ({dc['valid_paired_cells']}-cell value {dc['partial_mean']:.3f}; not K_D)" if dc.get("partial_mean") is not None else ""
        return (f"{head}OVERALL {lbl}{pm} | STATIC {_x(t['STATIC'])} (K_S {_x(t['K_S'])}, F_S {_x(t['F_S'])}{ft_lbl}) "
                f"| DYNAMICS {lbl}{pm} — final apparatus incomplete, NOT ADOPTED" + (f" | {nodes}" if nodes else ""))
    return (f"{head}OVERALL {_x(t['OVERALL'])} = 1/2 STATIC {_x(t['STATIC'])} (K_S {_x(t['K_S'])}, F_S {_x(t['F_S'])}{ft_lbl}) "
            f"+ 1/2 DYNAMICS {_x(t['DYNAMICS'])} (K_D {_x(t['K_D'])})" + (f" | {nodes}" if nodes else ""))
