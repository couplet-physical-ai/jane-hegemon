"""The bounded completion step of the one sealed final of the static-only exam (R2-AS4-S2; overseer ruling Dec 7, option
(ii) of Fable's gate4-fable 44f62817 point 2). SWITCHABLE: a separate patch on top of R2-AS4-S1 (stage/staticcomplete.py).

What it does. A final held-out arm runs every sealed cell (48 static known + 228 first-time in production; 48 + 16 in the
rehearsal sandbox) on each kept night's library (14 nights per side in L14), and the D27 merge (stage/round.py
to_runscores_nights) makes a cell valid only if every night ran it validly. Inside the lane job each cell already has
its frozen second attempt (stage/lanes.py, max_attempts 2). After that, and BEFORE any row of the final is merged,
scored, written to RUN/evals or printed, this step:

1. decides, from the per-night lane rows' `valid` flag alone (never a score, a success, a strict flag or any other
   outcome field: `decide` projects each row to (scenario, rep, seed, valid, invalid_reason) first), which sealed
   cell-nights are invalid or missing;
2. gives EACH apparatus-class one (v2 allow-list) ONE more SCORED attempt (not "exactly one launch": a launch lost with its box or the process is re-queued by the lane job): the same cell (token, rep, released seed), the same night's library, the same
   lane-job code and apparatus (stage.round.arm -> run_cells -> stage/lanes.py run_job, the exam's job keys), in one
   lane job per night with max_attempts 1 and its own arm cache `<arm>-complete`. v2: the re-run is RESERVED in the
   record (cell, seed sha256, night, library sha256) and fsynced before it is launched; a resume never launches a
   reserved re-run twice, and it merges that cache only after checking every row against the reservation and the
   recorded rows sha256 (an unreserved cache, another seed, night or library, or a launch without rows: refused);
3. puts the re-run's row in the place of the invalid one (valid or not: a still-invalid cell stays invalid, and the
   final then says "NOT ADOPTED: final incomplete (n of 276 paired cells), apparatus", R2-AS4-S1);
4. logs every re-run: one `sealed-completion` event per cell-night (token, rep, night, reason, outcome, completion_id;
   idempotent across a resume), and the arm's record RUN/heldout/completion-<tag>.json (retries, recovered, still
   invalid, launches, the total wall time of the re-runs `rerun_wall_s`, each cell-night), which the driver's final
   report and ended.json count.

It is not a second final: no release, no new Vault call, the same held-out arm process, the same final.json written
once by the core (the seal-open count stays 1). Switch: pack/freeze-manifest.lineage-<N>.json `sealed_completion`
("on" | "off"), frozen in the exam digest; absent or malformed = the final refuses (fail closed). "off" = R2-AS4-S1's
strict check exactly (the rows are untouched). Never active for any exam without fallback B's marker.
"""
from __future__ import annotations

import hashlib
import json
import os
import time
from pathlib import Path

from stage import staticcomplete as SC

RULE = "R2-AS4-S2"
REPO = Path(__file__).resolve().parents[1]
DECISION_KEYS = ("scenario", "rep", "seed", "valid", "invalid_reason", "timed_out_cause")   # the only fields the
# decision may read (v3: + timed_out_cause, the structural cause tasks/kit/wallbatch.mark writes; never an outcome)
SWITCH_VALUES = ("on", "off")


class CompletionError(RuntimeError):
    """The completion switch cannot be read, or the completion would break its own once-only rule."""


def manifest_path(lineage: int | str, repo: Path | None = None) -> Path:
    return (REPO if repo is None else Path(repo)) / "pack" / f"freeze-manifest.lineage-{int(lineage)}.json"


def switch(exam: dict | None, lineage: int | str | None, repo: Path | None = None) -> bool | None:
    """True / False from the freeze manifest for the static-only exam; None for every other exam. Fail closed: an
    absent manifest, an absent or unknown `sealed_completion`, or a manifest of another lineage raises."""
    if not SC.active(exam):
        return None
    if lineage is None:
        raise CompletionError("sealed completion: the run's lineage number is unknown (fail-closed)")
    p = manifest_path(lineage, repo)
    try:
        m = json.loads(p.read_text())
    except (OSError, ValueError) as e:
        raise CompletionError(f"sealed completion: freeze manifest {p} unreadable: {type(e).__name__} (fail-closed)") from e
    if not isinstance(m, dict) or m.get("lineage") != int(lineage):
        raise CompletionError(f"sealed completion: {p} is not lineage {lineage}'s freeze manifest (fail-closed)")
    v = m.get("sealed_completion")
    if v not in SWITCH_VALUES:
        raise CompletionError(f"sealed completion: {p} sealed_completion={v!r}, want one of {SWITCH_VALUES} (fail-closed)")
    return v == "on"


NOT_A_ROW = None   # v5: the projection of a raw entry that is no JSON object (null, an array, a string, a number)


def _project(r) -> tuple | None:
    """The decision's whole view of a lane row: identity and validity. Nothing that measures the outcome.
    v5 (Astra v4, the blind projection): total on raw arm-cache entries. Only an object is projected (DECISION_KEYS);
    any other entry becomes the sentinel NOT_A_ROW by its type alone, its contents never read. The raw entry itself
    stays untouched in the per-night rows for S1's accounting, where the shared validator (SC.row_identity) calls it
    malformed ("not a row object"), as it calls the sentinel here: never planned, it displaces no cell."""
    if not isinstance(r, dict):
        return NOT_A_ROW
    return tuple(r.get(k) for k in DECISION_KEYS)   # v4: a row without an identity is projected, never a KeyError


def _view(r) -> dict | None:
    p = _project(r)
    return NOT_A_ROW if p is NOT_A_ROW else dict(zip(DECISION_KEYS, p))


def decide(cells: list[dict], per_night: list[list[dict]], done: set[tuple] | None = None) -> list[list[dict]]:
    """Per night position i: the released cells to re-run. Blind to scores: each lane row is projected to DECISION_KEYS
    before it is looked at. v2 (overseer ruling, Dec 7): ONLY a cell whose row is missing (an apparatus fact,
    R2-AS4-A1) or invalid with an APPARATUS-class reason (stage/staticcomplete.py APPARATUS_RERUN, an explicit
    allow-list from the frozen code; any other code - learner, ambiguous, unknown, missing, future - is never re-run and
    keeps its existing treatment). `done` = (night position, token, rep) already re-run: never planned again."""
    done = done or set()
    rel = SC.released(cells)   # v4: exact released identities (a malformed release raises)
    want = {(c["scenario"], c["rep"]): c for c in cells}
    proj = [[_view(r) for r in rows] for rows in per_night]   # v5: a non-object entry is the sentinel, never read
    # v3 (Astra point 2, Fable fault 2): the raw rows of every night are checked against the released cells BEFORE
    # any dictionary; a cell with a duplicate or conflicting row on any night is quarantined (S1) and never re-run.
    # v4 (Astra v3 points 1-3): every row through the ONE validator (SC.row_identity); an unexpected row (unknown
    # token, rep 0.75 / false / out of range) is never planned, and a cell it displaces on that night is never re-run
    chk = SC.night_check(cells, proj)
    quarantined = set(chk["quarantine"])
    displaced = {(i, k) for k, ix in chk["displaced"].items() for i in ix}
    plan = []
    for i, rows in enumerate(proj):
        seen = {}
        for r in rows:   # v3: the class of the row's ONE atomic reason (+ its structural time-out cause), per night
            st, k, _why = SC.row_identity(r, rel)
            if st == "cell":
                seen[k] = SC.row_class(r)
        plan.append([c for k, c in want.items() if k not in quarantined and (i, k) not in displaced
                     and (i, k[0], k[1]) not in done and (k not in seen or seen[k] == "apparatus")])
    return plan


def record_path(run: Path, tag: str) -> Path:
    return Path(run) / "heldout" / f"completion-{tag}.json"


# v2 (Astra S2-1 / S2-2): every re-run is reserved durably BEFORE its launch and its rows are checked against that
# reservation on every read. A batch (one night position of one arm) moves reserved -> launching -> ran -> logged; each
# step is one atomic, fsynced rewrite of the record. A resume continues from the last durable step:
#   reserved   nothing was launched: launch now (the one launch);
#   launching  the launch began: its arm cache must hold exactly the reserved cells with the reserved seeds, else the
#              final refuses (ambiguous: the one launch may have run; never a second);
#   ran        rows checked and their sha256 recorded: emit any event not yet in events.jsonl (by completion_id);
#   logged     nothing left but the merge.
# An arm cache `-complete` with no reservation, a row of a cell that was not reserved, another seed, another night or
# another library digest, or rows whose sha256 is not the recorded one: refused (CompletionError), never merged.
SCHEMA = 2
_POINT = None   # tests only (process-interruption points); None in production


def _point(name: str) -> None:
    if _POINT is not None:
        _POINT(name)


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _h(*parts) -> str:
    return hashlib.sha256(json.dumps(list(parts), sort_keys=True, default=str).encode()).hexdigest()


def lib_sha256(lib: Path) -> str:
    """The full sha256 of a night library tree (stage/round.py files_sha's walk, untruncated); a fake run's absent
    library: "absent:" + the sha256 of its path."""
    p = Path(lib)
    if not p.exists():
        return "absent:" + hashlib.sha256(str(p).encode()).hexdigest()
    h = hashlib.sha256()
    for f in sorted(x for x in p.rglob("*") if x.is_file() and "__pycache__" not in x.parts):
        h.update(str(f.relative_to(p)).encode() + b"\0" + f.read_bytes() + b"\0")
    return h.hexdigest()


def rows_sha256(rows: list[dict]) -> str:
    return hashlib.sha256(json.dumps(rows, sort_keys=True, default=str).encode()).hexdigest()


def completion_id(run: Path, tag: str, night_pos: int, token: str, rep: int, seed_sha: str) -> str:
    return _h(RULE, Path(run).name, tag, int(night_pos), token, int(rep), seed_sha)


def _save(rp: Path, rec: dict) -> None:
    rp.parent.mkdir(parents=True, exist_ok=True)
    tmp = rp.with_name(rp.name + ".tmp")
    with open(tmp, "w") as f:
        f.write(json.dumps(rec, indent=1) + "\n")
        f.flush()
        os.fsync(f.fileno())
    tmp.replace(rp)
    fd = os.open(rp.parent, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _seed_sha(seed) -> str:
    """v4 (Astra v3 point 3): the sha256 of an EXACT int seed; any other type (800.75, true, "800") refuses, never
    truncated by int()."""
    if type(seed) is not int:
        raise CompletionError(f"sealed completion: seed {seed!r} is {type(seed).__name__}, not an exact integer (refused)")
    return hashlib.sha256(str(seed).encode()).hexdigest()


def _check_rows(rows, b: dict, where: str) -> dict[tuple, dict]:
    """The re-run's rows against the batch's reservation: only reserved cells, each once, each with its reserved seed."""
    if not isinstance(rows, list):
        raise CompletionError(f"sealed completion: {where} is not a row list (refused)")
    if any(type(c.get("token")) is not str or type(c.get("rep")) is not int for c in b["cells"]):
        raise CompletionError(f"sealed completion: the reservation behind {where} names a cell that is not exact (refused)")
    want = {(c["token"], c["rep"]): c["seed_sha256"] for c in b["cells"]}
    got: dict[tuple, dict] = {}
    for r in rows:
        # v4 (Astra v3 point 3, design ask 1): the SAME validator as the raw rows (SC.row_identity), on fresh, cached
        # and resumed re-run rows alike; exact types before any compare or hash (rep 0.5 / false, seed 800.75: refused)
        st, k, why = SC.row_identity(r, want, lambda seed, sha: _seed_sha(seed) == sha)
        if st in ("unexpected", "malformed"):
            raise CompletionError(f"sealed completion: {where} holds a row that is no reserved cell "
                                  f"({_ident(r)}: {why}; refused)")
        if k in got:
            raise CompletionError(f"sealed completion: {where} holds {k[0]}#{k[1]} twice (refused)")
        if st == "conflicting" and r.get("seed") is None:   # Fable point 6: no seed is never the reserved seed
            raise CompletionError(f"sealed completion: {where} has no seed on {k[0]}#{k[1]} (refused)")
        if st == "conflicting":
            raise CompletionError(f"sealed completion: {where} ran {k[0]}#{k[1]} on another seed than the reserved one "
                                  f"({why}; refused)")
        got[k] = r
    return got


def _ident(r) -> str:
    return f"{SC._show(r.get('scenario'))!s}#{SC._show(r.get('rep'))!r}" if isinstance(r, dict) else "not a row"


def _events_seen(run: Path) -> set[str]:
    p = Path(run) / "events.jsonl"
    seen = set()
    if p.is_file():
        for ln in p.read_text().splitlines():
            if '"completion_id"' in ln:
                try:
                    seen.add(json.loads(ln).get("completion_id"))
                except ValueError:
                    continue
    return seen


def complete(run: Path, cand_id: str, tag: str, cells: list[dict], nights: list[int], per_night: list[list[dict]],
             rerun, event=None, cached=None, libs_sha: list[str] | None = None) -> tuple[list[list[dict]], dict]:
    """The completion of one final held-out arm. `nights` = the kept night index of each per_night entry; `rerun(i,
    cells)` re-runs those released cells once on night position i's library (stage/round.py passes arm(...,
    "<arm>-complete", job_extra max_attempts 1)); `cached(i)` returns (rows, mtime) of that re-run's arm cache or None;
    `libs_sha[i]` = lib_sha256 of night position i's library. Returns (per_night with the re-run rows in place, the
    record). See the v2 note above for the reservation states and what refuses."""
    run = Path(run)
    libs_sha = list(libs_sha) if libs_sha is not None else ["unknown"] * len(per_night)
    if len(libs_sha) != len(per_night) or len(nights) != len(per_night):
        raise CompletionError("sealed completion: nights / libraries / per-night rows disagree in length (refused)")
    rp = record_path(run, tag)
    if rp.is_file():
        try:
            rec = json.loads(rp.read_text())
        except ValueError as e:
            raise CompletionError(f"sealed completion: {rp} unreadable: {e} (refused)") from e
        if rec.get("schema") != SCHEMA or rec.get("arm") != tag or rec.get("candidate") != cand_id:
            raise CompletionError(f"sealed completion: {rp} is not this arm's v{SCHEMA} record (refused)")
    else:
        rec = {"schema": SCHEMA, "rule": RULE, "arm": tag, "candidate": cand_id, "nights": list(nights), "batches": []}
    batches = {int(b["night_pos"]): b for b in rec["batches"]}
    cache = {i: (cached(i) if cached is not None else None) for i in range(len(per_night))}
    for i, c in cache.items():
        if c is not None and i not in batches:
            raise CompletionError(f"sealed completion: a re-run arm cache on night position {i} has no reservation in "
                                  f"{rp}; it is never merged (refused)")
    seen_events = _events_seen(run)
    out = [list(rows) for rows in per_night]
    plan = decide(cells, per_night)
    for i, todo in enumerate(plan):
        b = batches.get(i)
        planned = sorted((c["scenario"], c["rep"], _seed_sha(c["seed"])) for c in todo)
        if b is None:
            if not todo:
                continue
            before = {k: r for r in out[i] if (k := SC.exact_key(r)) is not None}   # v4: exact identities only
            b = {"night_pos": i, "night": nights[i], "lib_sha256": libs_sha[i], "status": "reserved", "reserved_at": _now(),
                 "cells": [{"token": t, "rep": rep, "seed_sha256": ss,
                            "completion_id": completion_id(run, tag, i, t, rep, ss),
                            "reason": (before.get((t, rep)) or {}).get("invalid_reason")
                            or ("missing row" if (t, rep) not in before else "invalid"),
                            "family": SC.family((before.get((t, rep)) or {}).get("invalid_reason")
                                                if (t, rep) in before else "missing row")} for t, rep, ss in planned]}
            rec["batches"].append(b)
            batches[i] = b
            _save(rp, rec)                                  # durable BEFORE the launch
            _point("after-reservation")
        else:
            if b["night"] != nights[i] or b["lib_sha256"] != libs_sha[i]:
                raise CompletionError(f"sealed completion: the reservation on night position {i} names another night "
                                      "or library digest (refused)")
            if sorted((c["token"], c["rep"], c["seed_sha256"]) for c in b["cells"]) != planned:
                raise CompletionError(f"sealed completion: the reservation on night position {i} is not this decision "
                                      "(refused)")
        if b["status"] == "reserved":
            b["status"], b["launched_at"], b["launched_epoch"] = "launching", _now(), time.time()
            _save(rp, rec)
            t0 = time.time()
            rerun(i, todo)
            wall = time.time() - t0
            _point("after-launch-returned")
            got = cached(i) if cached is not None else None
            if got is None:
                raise CompletionError(f"sealed completion: the re-run on night position {i} left no arm cache (refused)")
            _check_rows(got[0], b, "the re-run's arm cache")
            b.update(status="ran", rows_sha256=rows_sha256(got[0]), wall_s=round(wall, 3), wall_source="measured")
            _save(rp, rec)
            cache[i] = got
        elif b["status"] == "launching":
            got = cache.get(i)
            if got is None:
                # the process died inside the re-run's lane job (Fable point 2): the SAME lane job (same arm, same out
                # dir, max_attempts 1) is resumed, never a new one. stage/lanes.py JobRun resumes from its state: a scored
                # attempt it holds is pulled, a launch lost with the process is re-queued like a lost box (its
                # max_lost rule). The cell gets ONE more SCORED attempt in all; the record lists the resume.
                b["lane_job_resumes"] = int(b.get("lane_job_resumes") or 0) + 1
                _save(rp, rec)
                rerun(i, todo)
                got = cached(i) if cached is not None else None
                if got is None:
                    raise CompletionError(f"sealed completion: the resumed re-run on night position {i} left no arm cache "
                                          "(refused)")
                cache[i] = got
            _check_rows(got[0], b, "the re-run's arm cache")
            b.update(status="ran", rows_sha256=rows_sha256(got[0]),
                     wall_s=round(max(0.0, float(got[1]) - float(b["launched_epoch"])), 3),
                     wall_source="arm-cache mtime - launched_at (resumed after an interruption; includes the gap)")
            _save(rp, rec)
        got = cache.get(i)
        if got is None:
            raise CompletionError(f"sealed completion: {rp} records a re-run on night position {i} whose rows are gone; "
                                  "a cell-night is never re-run twice (refused)")
        rows = _check_rows(got[0], b, "the re-run's arm cache")
        if rows_sha256(got[0]) != b["rows_sha256"]:
            raise CompletionError(f"sealed completion: the re-run rows on night position {i} are not the recorded ones "
                                  "(sha256 differs; refused)")
        before = {k: r for r in out[i] if (k := SC.exact_key(r)) is not None}   # v4: exact identities only
        for c in b["cells"]:
            k = (c["token"], c["rep"])
            new, old = rows.get(k), before.get(k)
            c["outcome"] = "valid" if (new or {}).get("valid") else "invalid"
            c["outcome_reason"] = None if (new or {}).get("valid") else ((new or {}).get("invalid_reason") or "no row")
            if b["status"] == "ran" and event is not None and c["completion_id"] not in seen_events:
                event(run, {"event": "sealed-completion", "rule": RULE, "candidate": cand_id, "arm": tag,
                            "token": k[0], "rep": k[1], "night": b["night"], "night_pos": i, "reason": c["reason"],
                            "outcome": c["outcome"], "outcome_reason": c["outcome_reason"],
                            "completion_id": c["completion_id"]})
                seen_events.add(c["completion_id"])
            row = new if new is not None else old
            if row is None:
                continue
            out[i] = [row if SC.exact_key(r) == k else r for r in out[i]]   # v4: never a coerced match
            if old is None:
                out[i].append(row)
        if b["status"] == "ran":
            _point("after-event")
            b["status"] = "logged"
            _save(rp, rec)
    ent = [{"token": c["token"], "rep": c["rep"], "night": b["night"], "night_pos": b["night_pos"],
            "reason": c["reason"], "family": c.get("family") or SC.family(c["reason"]), "outcome": c.get("outcome"),
            "outcome_reason": c.get("outcome_reason")}
           for b in rec["batches"] for c in b["cells"]]
    fam: dict[str, int] = {}
    for e in ent:   # v3 (Fable's condition): re-runs per code family, so a reader sees what got a further attempt
        fam[e["family"]] = fam.get(e["family"], 0) + 1
    rec.update(expected_cell_nights=len(cells) * len(per_night), retries=len(ent),
               lane_job_resumes=sum(int(b.get("lane_job_resumes") or 0) for b in rec["batches"]),
               recovered=sum(1 for e in ent if e["outcome"] == "valid"),
               still_invalid=sum(1 for e in ent if e["outcome"] != "valid"), launches=len(rec["batches"]),
               rerun_wall_s=round(sum(float(b.get("wall_s") or 0.0) for b in rec["batches"]), 3),
               by_family=dict(sorted(fam.items())), cell_nights=ent, at=_now())
    _save(rp, rec)
    return out, rec


REPORT_KEYS = ("retries", "recovered", "still_invalid", "expected_cell_nights", "launches", "rerun_wall_s", "by_family")


def report(run: Path) -> dict | None:
    """The final report's completion counts over both final held-out arms (None when no record exists): re-runs,
    recovered, still invalid, lane launches and the total wall time of the re-runs (s), per arm and in all. Counts,
    seconds and cell-night identities (opaque tokens, rep, night), never a score."""
    out = {}
    for tag in SC.HELDOUT_PAIR:
        p = record_path(run, tag)
        if p.is_file():
            try:
                r = json.loads(p.read_text())
            except (OSError, ValueError):
                out[tag] = {"error": "unreadable"}
                continue
            out[tag] = {k: r.get(k) for k in REPORT_KEYS}
    if not out:
        return None
    fam: dict[str, int] = {}
    for v in out.values():
        for f, n in (v.get("by_family") or {}).items():
            fam[f] = fam.get(f, 0) + int(n or 0)
    return {"rule": RULE, "arms": out, "by_family": dict(sorted(fam.items())),
            "retries": sum(int(v.get("retries") or 0) for v in out.values()),
            "recovered": sum(int(v.get("recovered") or 0) for v in out.values()),
            "still_invalid": sum(int(v.get("still_invalid") or 0) for v in out.values()),
            "launches": sum(int(v.get("launches") or 0) for v in out.values()),
            "rerun_wall_s": round(sum(float(v.get("rerun_wall_s") or 0.0) for v in out.values()), 3)}


def main(argv: list[str] | None = None) -> int:
    """`python3 -m stage.sealedcomplete freeze-check N EXAM`: scripts/freeze.sh, before any Vault call. For the
    static-only exam: refuses (exit 2) unless pack/freeze-manifest.lineage-N.json names lineage N and a
    `sealed_completion` of "on" or "off"; prints the switch state. Every other exam: nothing to check (exit 0)."""
    import sys  # noqa: PLC0415
    a = list(sys.argv[1:] if argv is None else argv)
    if len(a) != 3 or a[0] != "freeze-check" or not a[1].isdigit():
        print("usage: python3 -m stage.sealedcomplete freeze-check N EXAM", file=sys.stderr)
        return 2
    try:
        exam = json.loads(Path(a[2]).read_text())
    except (OSError, ValueError) as e:
        print(f"refusing: exam {a[2]} unreadable: {e}", file=sys.stderr)
        return 2
    try:
        SC.active(exam)
    except SC.SealedManifestError:
        return 0   # a malformed marker is the template guard's refusal (stage/l14static.py, B2), with its own words
    try:
        on = switch(exam, int(a[1]))
    except (OSError, ValueError, CompletionError, SC.SealedManifestError) as e:
        print(f"refusing: {e}", file=sys.stderr)
        return 2
    if on is None:
        return 0
    print(f"sealed completion ({RULE}): switch {'ON' if on else 'OFF'} in {manifest_path(a[1])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
