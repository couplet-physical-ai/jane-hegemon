"""Lineage 11's gate keys at conformance (era2-l11-gate-fix, review items 7b and 9; nothing here runs without the keys).

- `from_gen_problems`: the night gate (D122 items 3-4) judges a generation only from champion_repeat.from_gen on; the
  null candidate enters from null_candidate.from_gen; `night_gate.from_gen` (optional) names the generation the night
  gate starts. They must agree, else some generation would be judged by the old gate (no night term, no pooled
  baseline) by accident: the exam is refused (pack.ts nightGateFromGen throws at load; this is the same rule as a
  conformance row). Absent `night_gate`: [] (nothing to check).
- `value_problems` (jh-l11-keycheck, in the key-set row): the values, as the code reads them (night_counts names and
  counts, night_gate, the lean sigma_n floor, candidates_tested, champion_repeat.gate, night.resume_once).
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
    return out + value_problems(exam)


# jh-l11-keycheck (Nov 25): the VALUES of the lineage-11 keys, as the code reads them. Each check names the reader.
NIGHT_COUNT_KEYS = ("champion_g0", "candidate", "null")   # stage/round.py arm_nights: nc["null"|"champion_g0"|"candidate"]
# pack/nightgate.ts nightGateFor: the only night_gate keys it reads (any other key is never read)
NIGHT_GATE_KEYS = ("sigma_n", "z", "repeat_nights", "min_baseline_nights", "min_candidate_nights", "max_baseline_drift",
                   "drift_void", "from_gen")
SIGMA_N_RANGE = (0.015, 0.05)
SIGMA_N_FLOOR, SIGMA_N_FLOOR_LEAN, FULL_KNOWN_REPS = 0.020, 0.021, 6   # D122 item 3; lean = known dev reps below 6
CANDIDATE_NIGHTS = (10, 14)   # D122 item 6 / Hegemon 07:21Z: n searched again, only raised, at most 14
NULL_NIGHTS = 2               # D122 item 1: 2 fresh null nights every generation


def _posint(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool) and v >= 1


def _num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and v == v and abs(v) != float("inf")


def known_reps(exam: dict) -> int | None:
    """Dev help-off reps of a known (non-regression) scenario, as stage/round.py dev_reps_of reads them: exam
    dev_reps.default, else the exam's uniform reps (lineages 1-2). None when neither is an integer."""
    dr = exam.get("dev_reps")
    v = dr.get("default") if isinstance(dr, dict) and dr else exam.get("reps")
    return v if _posint(v) else None


def value_problems(exam: dict) -> list[str]:
    """[] when every present lineage-11 key holds a value the code reads as written (a missing key is key_set_problems'
    row). The night counts are checked for consistency, not for one count (Hegemon 07:21Z: 12 / 14 or 14 / 16)."""
    out: list[str] = []
    nc = exam.get("night_counts")
    counts: dict[str, int] = {}
    if nc is not None:
        if not isinstance(nc, dict):
            out.append(f"night_counts {nc!r}: want an object {{champion_g0, candidate, null}} (stage/round.py arm_nights)")
        else:
            for k in nc:
                if k not in NIGHT_COUNT_KEYS:
                    hint = "the code reads champion_g0" if k == "champion" else \
                        f"the code reads only {', '.join(NIGHT_COUNT_KEYS)} (stage/round.py arm_nights)"
                    out.append(f"night_counts.{k}: {hint}")
            for k in NIGHT_COUNT_KEYS:
                if k not in nc:
                    out.append(f"night_counts.{k} missing: stage/round.py arm_nights reads it (generation 0's champion: "
                               "champion_g0; every other candidate: candidate; the null: null)")
                elif not _posint(nc[k]):
                    out.append(f"night_counts.{k} {nc[k]!r}: want a positive integer")
                else:
                    counts[k] = nc[k]
            if len(counts) == 3:
                if counts["candidate"] != counts["champion_g0"]:
                    out.append(f"night_counts.candidate {counts['candidate']} != night_counts.champion_g0 "
                               f"{counts['champion_g0']}: want equal (the baseline is the champion's stored nights, the "
                               "same count before and after a promotion)")
                if not CANDIDATE_NIGHTS[0] <= counts["candidate"] <= CANDIDATE_NIGHTS[1]:
                    out.append(f"night_counts.candidate {counts['candidate']}: want {CANDIDATE_NIGHTS[0]} to "
                               f"{CANDIDATE_NIGHTS[1]} (D122 item 6: only raised from 10, at most 14)")
                if counts["null"] != NULL_NIGHTS:
                    out.append(f"night_counts.null {counts['null']}: want {NULL_NIGHTS} (D122 item 1)")
    ng = exam.get("night_gate")
    if ng is not None and not isinstance(ng, dict):
        out.append(f"night_gate {ng!r}: want an object (pack/nightgate.ts nightGateFor)")
    elif isinstance(ng, dict):
        out += [f"night_gate.{k}: not read by the code (pack/nightgate.ts nightGateFor reads "
                f"{', '.join(NIGHT_GATE_KEYS)})" for k in ng if k not in NIGHT_GATE_KEYS]
        sn = ng.get("sigma_n")
        if not _num(sn) or not SIGMA_N_RANGE[0] <= sn <= SIGMA_N_RANGE[1]:
            out.append(f"night_gate.sigma_n {sn!r}: want a number in [{SIGMA_N_RANGE[0]}, {SIGMA_N_RANGE[1]}]")
        else:
            reps = known_reps(exam)
            lean = reps is None or reps < FULL_KNOWN_REPS
            floor = SIGMA_N_FLOOR_LEAN if lean else SIGMA_N_FLOOR
            if sn < floor - 1e-12:
                out.append(f"night_gate.sigma_n {sn}: want >= {floor} (D122 item 3; known dev reps "
                           f"(dev_reps.default) {reps!r}: {'lean, below' if lean else 'not below'} {FULL_KNOWN_REPS})")
        rn = ng.get("repeat_nights")
        if rn != "all" and not _posint(rn):   # nightGateFor: "all" or an integer >= 1 (absent: 2, D126 ruling 4: state it)
            out.append(f"night_gate.repeat_nights {rn!r}: state it, \"all\" or an integer >= 1 (D126: \"all\")")
        for k in ("min_baseline_nights", "min_candidate_nights"):   # absent: nightGateFor's 10 / 8 (10 / 12 nights)
            if not _posint(ng.get(k)):
                out.append(f"night_gate.{k} {ng.get(k)!r}: state it, a positive integer (absent the code uses "
                           f"{10 if k == 'min_baseline_nights' else 8}, written for 10 / 12 nights)")
        if len(counts) == 3:
            mb, mc = ng.get("min_baseline_nights"), ng.get("min_candidate_nights")
            # the baseline m = the champion's stored nights + the null's (nightgate.ts pooledBaseline m: S + N); the
            # champion is generation 0's (champion_g0 nights) until a promotion, a candidate's (candidate) after it
            m = min(counts["champion_g0"], counts["candidate"]) + counts["null"]
            if _posint(mb) and mb > m:
                out.append(f"night_gate.min_baseline_nights {mb}: want <= champion_g0 + null = {m} (else every "
                           "baseline is void: pack/nightgate.ts baselineStatus)")
            if _posint(mc) and mc > counts["candidate"]:
                out.append(f"night_gate.min_candidate_nights {mc}: want <= candidate = {counts['candidate']} (else no "
                           "candidate is judged: pack/nightgate.ts nightVerdict)")
        fg = ng.get("from_gen")
        if fg is not None and not _posint(fg):
            out.append(f"night_gate.from_gen {fg!r}: want an integer >= 1")
        dv = ng.get("drift_void")
        if dv is not None and not isinstance(dv, bool):   # nightGateFor reads drift_void === true: "true" is false
            out.append(f"night_gate.drift_void {dv!r}: want true or false (the code reads only the boolean true)")
        elif dv is True and not _num(ng.get("max_baseline_drift")):
            out.append("night_gate.drift_void true needs night_gate.max_baseline_drift, a number (pack/nightgate.ts)")
        for k in ("z", "max_baseline_drift"):
            if ng.get(k) is not None and not _num(ng[k]):
                out.append(f"night_gate.{k} {ng[k]!r}: want a number (pack/nightgate.ts nightGateFor)")
    ct = exam.get("candidates_tested")
    if ct is not None and not (_posint(ct) and ct == 1):
        out.append(f"candidates_tested {ct!r}: want 1 (D122 item 2: one candidate per generation)")
    cr = exam.get("champion_repeat")
    if exam.get("night_gate") is not None and (not isinstance(cr, dict) or cr.get("gate") is not True):
        g = cr.get("gate") if isinstance(cr, dict) else None
        out.append(f"champion_repeat.gate {g!r}: want true (pack/nightgate.ts nightGateFromGenProblems reads gate === true)")
    ro = (exam.get("night") or {}).get("resume_once") if isinstance(exam.get("night"), dict) else None
    if isinstance(ro, dict):
        w = ro.get("min_last_wins")   # night/resume.py check_key takes 0-168; D125 item 4: at least the ship floor
        if isinstance(w, int) and not isinstance(w, bool) and w < 1:
            out.append(f"night.resume_once.min_last_wins {w}: want a positive integer (D125 item 4: at least the ship floor)")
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
