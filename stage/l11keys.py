"""Lineage 11's gate keys at conformance (era2-l11-gate-fix, review items 7b and 9; nothing here runs without the keys).

- `from_gen_problems`: the night gate (D122 items 3-4) judges a generation only from champion_repeat.from_gen on; the
  null candidate enters from null_candidate.from_gen; `night_gate.from_gen` (optional) names the generation the night
  gate starts. They must agree, else some generation would be judged by the old gate (no night term, no pooled
  baseline) by accident: the exam is refused (pack.ts nightGateFromGen throws at load; this is the same rule as a
  conformance row). Absent `night_gate`: [] (nothing to check).
- `host_checks`: the conformance rows (stage/conformance.py host_checks) for the two keys.
"""
from __future__ import annotations


def _gen(v, what: str) -> int:
    if isinstance(v, bool) or not isinstance(v, int) or v < 1:
        raise ValueError(f"{what} {v!r}: want an integer >= 1")
    return v


def from_gen_problems(exam: dict) -> list[str]:
    """[] when the night gate, the null candidate and the champion repeat start in the same generation; else why not."""
    ng = exam.get("night_gate")
    if ng is None:
        return []
    out: list[str] = []
    cr = exam.get("champion_repeat") or {}
    if not cr.get("gate"):
        out.append("night_gate needs champion_repeat.gate (the same-generation repeat is part of the pooled baseline)")
    try:
        rep = _gen(cr.get("from_gen", 1), "champion_repeat.from_gen")
    except ValueError as e:
        return out + [str(e)]
    gens = {"champion_repeat.from_gen": rep}
    nc = exam.get("null_candidate")
    try:
        if nc is not None:
            gens["null_candidate.from_gen"] = _gen((nc or {}).get("from_gen", 1), "null_candidate.from_gen")
        if isinstance(ng, dict) and ng.get("from_gen") is not None:
            gens["night_gate.from_gen"] = _gen(ng["from_gen"], "night_gate.from_gen")
    except ValueError as e:
        return out + [str(e)]
    if len(set(gens.values())) > 1:
        out.append("from_gen differs: " + ", ".join(f"{k} {v}" for k, v in gens.items()) +
                   " (a generation would be judged without the night gate or without the null: refused)")
    return out


D122_KEYS = ("night_gate", "null_candidate", "candidates_tested", "night_counts")
REPEAT_LANES = ("first", "paired")   # champion_repeat.lanes values pack/pack.ts repeatLaneArgs accepts


def any_key(exam: dict) -> bool:
    """Does the exam carry any lineage-11 gate key (D122 or the GPU map)? None of them in lineages 1-10."""
    return any(exam.get(k) is not None for k in (*D122_KEYS, "gpu_kinds"))


def key_set_problems(exam: dict) -> list[str]:
    """era2-l11-gate-review2 (item 6): D122's design is one unit. The pack loads an exam that carries only part of it and
    then runs, silently, an old or another gate: without night_gate the old gate (no night term) on 10-night arms;
    without null_candidate a 10-night baseline with no null; without candidates_tested every draft tested (D122: 'any of
    three' 13.8 / 6.0 / 20.5 %); without night_counts a 10-night null; regression allowance below 3 per 28 fails an
    identical harness 19 % of the time at 10 / 12 nights (D119); without night.resume_once (jh-night-resume, ruling Nov 24
    23:15Z) lineage 11's nights could end early below the bar again. [] when none of the keys is present (lineages 1-10)."""
    have = [k for k in D122_KEYS if exam.get(k) is not None]
    if not have:
        return []
    out = [f"{k} missing (the exam carries {', '.join(have)}: D122 is one design)" for k in D122_KEYS if k not in have]
    if exam.get("shared_claims") is None:   # jh-lockfix-land: lineage 11 states the baseline-lock rule, true or false
        out.append("shared_claims missing (state it: true, {stale_s: 30-3600} or false = the old lock; stage/round.py "
                   "shared_cells)")
    elif not isinstance(exam["shared_claims"], (bool, dict)):
        out.append(f"shared_claims {exam['shared_claims']!r}: want true, false or {{stale_s: 30-3600}}")
    lanes = (exam.get("champion_repeat") or {}).get("lanes")
    if lanes not in REPEAT_LANES:   # era2-l11-interleave: the repeat's order against the candidate is stated, never a default
        out.append(f"champion_repeat.lanes {lanes!r}: state it, one of {', '.join(REPEAT_LANES)} (\"first\": the repeat fills "
                   "the lanes before the candidate; \"paired\": each re-scored night starts beside a tested night as an "
                   "ordinary arm, stage/round.py PairedRelease)")
    ro = (exam.get("night") or {}).get("resume_once")
    if ro is None:   # jh-night-resume: lineage 11's night rule rides with the D122 set (ruling Nov 24 23:15Z)
        out.append("night.resume_once missing (lineage 11 resumes an early night below the bar once: night/resume.py)")
    else:
        from night import resume as RS  # noqa: PLC0415
        try:
            RS.check_key(ro)
        except ValueError as e:
            out.append(str(e))
    per28 = (exam.get("regression_gate") or {}).get("max_lost_per_28")
    if not isinstance(per28, (int, float)) or isinstance(per28, bool) or per28 < 3:
        out.append(f"regression_gate.max_lost_per_28 {per28!r}: want >= 3 with the night gate (D119; 1 per 28 fails an "
                   "identical harness about 19 % of the time at 10 / 12 nights)")
    return out


def host_checks(exam: dict) -> list[tuple]:
    """(name, want, fn) rows, only with the keys: the D122 key set, the from_gen agreement, the lane job's GPU kind map."""
    rows: list[tuple] = []
    if any(exam.get(k) is not None for k in D122_KEYS):
        rows.append(("D122 key set complete (night_gate, null_candidate, candidates_tested, night_counts; regression 3 per "
                     "28; night.resume_once; champion_repeat.lanes stated): no partial set runs an old gate", [], lambda: key_set_problems(exam)))
    if exam.get("night_gate") is not None:
        rows.append(("night_gate / null_candidate / champion_repeat from_gen agree (D122, D113: no generation on the old "
                     "gate)", [], lambda: from_gen_problems(exam)))
    if exam.get("gpu_kinds") is not None:
        def job_map():
            from stage import round as R  # noqa: PLC0415
            return R.exam_job_keys(R.EXAM).get("gpu_kinds")
        rows.append(("round lane job gpu_kinds (the map the scheduler routes by, D122 addendum item 8)",
                     exam.get("gpu_kinds"), job_map))
    return rows
