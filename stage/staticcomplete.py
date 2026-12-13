"""Static completeness of the one sealed final of a static-only lineage (fallback B, R2-FA3-7-A2; motion R2-AS4-S1).

R2-AS4-A1 made every sealed DYNAMICS cell of the final count: a missing or invalid paired cell fails the criterion and
the final is NOT ADOPTED, "incomplete (n of 48 paired cells)". Fallback B dropped the dynamics block, and with it the
only strict part: the core's `valid()` then dropped an invalid sealed STATIC row silently and decided adoption on the
rest (Part B `b4s`, c3f5fd36: ADOPTED, no "incomplete"). This module is the static half of the same rule. It is the one
definition the stage report lines and the driver use; pack/pack.ts staticSealedParts mirrors it for the core
(hegemon core/loop.ts checkStrictHeldoutParts), and a test holds the two to the same answer.

Scope: only an exam with the exact fallback-B marker (`dynamics_dropped`) and no `dynamics` key. Every other exam is
untouched (None from `manifest`).

The expected sealed cells come from the pinned PUBLIC token manifests the exam names, never from the Vault and never
from a constant: the static known part is `heldout_tokens_file` (tokens x its `reps`), the first-time part is
`first_time.heldout_tokens_file` (tokens x its `reps`). The env overrides JH_HELDOUT_TOKENS / JH_FT_HELDOUT_TOKENS are
honoured exactly as the pack honours them. Production L14 (static_heldout_ref 13): 12 x 4 = 48 static known and 38 x 6 =
228 first-time; the rehearsal sandbox (Part B): 12 x 4 = 48 and 4 x 4 = 16 (T9901). Fail closed: a missing, empty,
duplicated or malformed manifest, reps that disagree with the exam, or a sibling digest whose n_cells disagrees raises
SealedManifestError (the lineage cannot score a final it cannot count).

Both parts and both arms are counted independently. A cell counts only when the champion's AND the seed's row for that
(token, rep) are present, unique, valid and lawful. Nothing here retries a cell: a retry happens only inside the frozen
lane job (stage/lanes.py run_job max_attempts); this module only reads the rows the arm returned.
"""
from __future__ import annotations

import json
import math
import os
from pathlib import Path

MARKER = "R2-FA3-7-A2 fallback B"   # = stage/l14static.py MARKER (B2) = scripts/lineages.py final_scope_label (B3)
PARTS = ("known", "first_time")
NOUN = {"known": "paired static cells", "first_time": "paired first-time cells"}
ARM_NOUN = {"known": "static cells", "first_time": "first-time cells"}
LEVEL = {"known": "K (static known)", "first_time": "F (first-time)"}
HELDOUT_PAIR = ("final-champ-heldout", "final-seed-heldout")   # hegemon core/loop.ts finalPass: the paired arms
ROW_PART = {"known": "known", "first_time": "first_time", "static_known": "known", "static_first_time": "first_time"}
REPO = Path(__file__).resolve().parents[1]


class SealedManifestError(ValueError):
    """The static-only exam's sealed static / first-time manifest cannot be counted exactly."""


def active(exam: dict | None) -> bool:
    """True for the static-only exam (exact marker, no `dynamics` key). Raises on a malformed marker or the marker
    beside a dynamics block (as stage/l14static.py state does): never a silent fall-back to the lenient path."""
    if not isinstance(exam, dict) or "dynamics_dropped" not in exam:
        return False
    if exam["dynamics_dropped"] != MARKER:
        raise SealedManifestError(f"malformed dynamics_dropped marker {exam['dynamics_dropped']!r} (want {MARKER!r})")
    if "dynamics" in exam:
        raise SealedManifestError("dynamics_dropped marker beside a `dynamics` key")
    return True


def _tokens(path_s: str | None, what: str, repo: Path) -> tuple[dict[str, int], Path]:
    if not isinstance(path_s, str) or not path_s.strip():
        raise SealedManifestError(f"{what}: no token manifest named (fail-closed)")
    p = Path(path_s)
    p = p if p.is_absolute() else repo / p
    try:
        raw = json.loads(p.read_text())
    except (OSError, ValueError) as e:
        raise SealedManifestError(f"{what}: unreadable token manifest {p}: {type(e).__name__}: {e}") from e
    if not isinstance(raw, dict):
        raise SealedManifestError(f"{what}: {p} must be a JSON object")
    toks, reps = raw.get("tokens"), raw.get("reps")
    if not isinstance(toks, list) or not toks or not all(isinstance(t, str) and t.strip() for t in toks):
        raise SealedManifestError(f"{what}: {p} has a missing, empty or malformed tokens list")
    if len(set(toks)) != len(toks):
        raise SealedManifestError(f"{what}: {p} has duplicate tokens")
    if isinstance(reps, bool) or not isinstance(reps, int) or reps <= 0:
        raise SealedManifestError(f"{what}: {p} has no positive integer reps ({reps!r})")
    return {t: reps for t in toks}, p


def _digest_n_cells(tokens_path: Path, what: str, n: int) -> None:
    """The Vault's public digest beside the token file (lineage-N.tokens.json -> lineage-N.json, lineage-N.ft-tokens.json
    -> lineage-N.ft.json) carries n_cells; when it is there it must agree (the historical 13-ft scalar: 228)."""
    name = tokens_path.name
    sib = (name[: -len(".ft-tokens.json")] + ".ft.json" if name.endswith(".ft-tokens.json")
           else name[: -len(".tokens.json")] + ".json" if name.endswith(".tokens.json") else None)
    if sib is None or not (tokens_path.parent / sib).is_file():
        return
    try:
        d = json.loads((tokens_path.parent / sib).read_text())
    except (OSError, ValueError) as e:
        raise SealedManifestError(f"{what}: unreadable digest {tokens_path.parent / sib}: {e}") from e
    if isinstance(d, dict) and "n_cells" in d and d["n_cells"] != n:
        raise SealedManifestError(f"{what}: digest {sib} n_cells={d['n_cells']!r} != tokens x reps = {n}")


def manifest(exam: dict | None, repo: Path | None = None, env: dict | None = None) -> dict[str, dict[str, int]] | None:
    """{"known": {token: reps}, "first_time": {token: reps}} of the static-only exam's sealed final; None otherwise."""
    if not active(exam):
        return None
    repo = REPO if repo is None else Path(repo)
    env = os.environ if env is None else env
    known, kp = _tokens(env.get("JH_HELDOUT_TOKENS") or exam.get("heldout_tokens_file"), "static known", repo)
    if set(known.values()) != {int(exam.get("reps") or 0)}:
        raise SealedManifestError(f"static known: manifest reps {sorted(set(known.values()))} != exam reps {exam.get('reps')!r}")
    ftb = exam.get("first_time")
    if not isinstance(ftb, dict):
        raise SealedManifestError("first_time: the static-only exam has no first_time block (fail-closed)")
    ft, fp = _tokens(env.get("JH_FT_HELDOUT_TOKENS") or ftb.get("heldout_tokens_file"), "first-time", repo)
    want = ftb.get("heldout_reps")
    if want is not None and set(ft.values()) != {int(want)}:
        raise SealedManifestError(f"first-time: manifest reps {sorted(set(ft.values()))} != exam first_time.heldout_reps {want!r}")
    if set(known) & set(ft):
        raise SealedManifestError("static known and first-time manifests share a token")
    _digest_n_cells(kp, "static known", sum(known.values()))
    _digest_n_cells(fp, "first-time", sum(ft.values()))
    return {"known": known, "first_time": ft}


def _index(rows: list[dict] | None, part: str, exp: dict[str, int], who: str, reasons: list[str],
           classes: dict | None = None) -> dict[tuple, float]:
    """(token, rep) -> score of the arm's lawful valid rows of `part` (core checkStrictHeldoutParts' rule, row by row).
    v2: `classes` gets (token, rep) -> class of an invalid row (reason_class of its metrics.invalid_reason)."""
    classes = {} if classes is None else classes
    ok: dict[tuple, float] = {}
    seen: set[tuple] = set()
    dup: set[tuple] = set()
    for r in rows or []:
        if not isinstance(r, dict) or ROW_PART.get(str(r.get("part"))) != part:
            continue
        sid, rep = str(r.get("scenarioId")), r.get("rep")
        q = (r.get("metrics") or {}).get("quarantined") if not r.get("valid") else None
        if q == "unexpected":   # v3: a lane row of no released cell on some night (carried, never a cell)
            reasons.append(f"{who}: unexpected lane row ({(r.get('metrics') or {}).get('invalid_reason')})")
            continue
        if q == "malformed":   # v4 (Fable): an identity of the wrong JSON type on some night (carried, never a cell)
            reasons.append(f"{who}: malformed lane row {r.get('runId')}")
            continue
        if sid not in exp:
            reasons.append(f"{who}: unexpected scenarioId {sid}")
            continue
        if isinstance(rep, bool) or not isinstance(rep, int) or not 0 <= rep < exp[sid]:
            reasons.append(f"{who}: unexpected/out-of-range rep {rep!r} for {sid}")
            continue
        k = (sid, rep)
        if k in seen:   # v2 (Astra): a duplicated key is ambiguous, so neither copy is valid (47 of 48, never 48 of 48)
            if k not in dup:
                reasons.append(f"{who}: duplicate row {sid}#{rep}")
            dup.add(k)
            ok.pop(k, None)
            continue
        seen.add(k)
        s = r.get("score")
        if q in ("duplicate", "conflicting"):   # v3: quarantined from the raw per-night lane rows (night_check)
            reasons.append(f"{who}: {q} row {sid}#{rep} (lane rows)")
            classes[k] = "ambiguous"
        elif not r.get("valid"):
            reasons.append(f"{who}: invalid row {sid}#{rep}")
            classes[k] = carried_class(r)
        elif isinstance(s, bool) or not isinstance(s, (int, float)) or not math.isfinite(s) or not 0 <= s <= 1:
            reasons.append(f"{who}: non-finite or unlawful score {s!r} on {sid}#{rep}")
        else:
            ok[k] = float(s)
    for sid, n in exp.items():
        for rep in range(n):
            if (sid, rep) not in seen:
                reasons.append(f"{who}: missing row {sid}#{rep}")
    return ok


# v2 (overseer ruling Dec 7, binding): the class of an invalid row's invalid_reason, from the FROZEN code's own words
# (the table in REVIEW.v2.md / the motion v2, every code with its file:line). "apparatus" = the frozen code calls it
# apparatus (not the robot's, not the learner's) AND the lane job retries it; only those are re-run by R2-AS4-S2.
# "ambiguous" = anything the frozen code does not attribute, or attributes but never retries, or that the learner's
# motion can trigger (blow-ups, integrity, cap over-turn, unattributed time-outs, crashes without a result, harness
# exceptions, malformed actions); never re-run. "learner" = a learner-caused invalid row (none in the frozen code:
# learner-caused outcomes are SCORED failures there, e.g. a policy exception or "timed out (policy)", valid rows).
# Unknown, missing or future codes: "ambiguous" (never re-run).
APPARATUS_RERUN = (   # exact prefixes; see the table for the file:line of each
    "infra: ",                                   # lab learning/eval/episode.py:1071, batch.py:249/285 (not sim_blowup/malformed)
    "apparatus: lane boot",                      # stage/lanes.py:1216 BOOT_INVALID (D109 rule 2), stage/round.py:554
    "apparatus: blow-up check could not run",    # stage/lanes.py:1214 BLOWUP_CHECK_INVALID ("(retried)")
    "apparatus: look skill unavailable",         # stage/lanes.py:1215 LOOK_INVALID (D76)
    "jane unreachable: ",                        # stage/lanes.py:1373 (inference outage: "invalid, never a failure")
    "gpu kind: ran on ",                         # stage/lanes.py:2243 (D122 addendum item 8)
    "gpu kind unavailable: ",                    # stage/lanes.py:1731 (D122 addendum item 2)
    "timed out (apparatus): ",                   # tasks/kit/wallbatch.py:54/322, stage/wallcap.py:126
    "stage start not satisfied",                 # stage/lanes.py:1471 / tasks/kit/chainjudge.py:96 ("retried, never a loss")
    "deep_contact_jump",                         # stage/deepflag.py:44 (thrown / passed through: faster than the robot moves)
    "setup: failed ",                            # lab learning/eval/batch.py:272 (scene setup, before policy time)
    "server not on the authored GPU scene",      # lab learning/eval/episode.py:772
    "bridge has ",                               # lab learning/eval/episode.py:812 (checkpoint mismatch)
    "server /health has checkpoints",            # lab learning/eval/episode.py:821
)
_AMBIGUOUS_INSIDE = ("sim_blowup", "MalformedActions", "NonFiniteActions")   # lab episode.py:1052/1058: learner-possible
_LOST = __import__("re").compile(r"^lost \d+ times \(")                   # stage/lanes.py:2186 (box lost, re-queued)
LEARNER: tuple[str, ...] = ()   # the frozen code leaves no learner-caused row invalid (it scores them as failures)


CLASSES = ("apparatus", "ambiguous", "learner")


def worst(classes) -> str:
    """learner > ambiguous > apparatus (an empty set: ambiguous)."""
    cs = set(classes)
    return "learner" if "learner" in cs else "ambiguous" if ("ambiguous" in cs or not cs) else "apparatus"


def atom_class(reason) -> str:
    """v3 (Astra point 3, Fable fault 1): the class of ONE atomic invalid_reason, exactly as its frozen producer wrote it
    (stage/lanes.py build_row / JobRun, tasks/kit/wallbatch.mark, the lab's batch / episode): the PREFIX of the whole
    string. The text after the prefix is the producer's diagnostic payload and is never split or searched: the frozen
    formatters put "; " inside one reason (wallbatch.classify's slow-sim and stall diagnoses, build_row's
    "blow-up check could not run: a; b", an "infra: <error text>"). One exception, scoped to its own family: an
    "infra: " reason is the lab's error text, and the lab itself (episode.py:1052-1066) re-classes it by the substrings
    sim_blowup / MalformedActions / NonFiniteActions; that is the lab's definition, applied to the infra family only."""
    r = str(reason or "").strip()
    if not r:
        return "ambiguous"
    if LEARNER and r.startswith(LEARNER):
        return "learner"
    if r.startswith("infra: ") and any(x in r for x in _AMBIGUOUS_INSIDE):
        return "ambiguous"
    if r.startswith(APPARATUS_RERUN) or _LOST.match(r):
        return "apparatus"
    return "ambiguous"


_TIMED_OUT_CAUSE = {"apparatus": "apparatus", "unattributed": "ambiguous"}   # wallbatch.CAUSE_PREFIX causes (invalid)


def row_class(row: dict) -> str:
    """v3: the class of one RAW per-night lane row (one lane job's row for one cell on one night), set from the fields
    its producer wrote: 'valid' for a valid row, else atom_class of its whole invalid_reason. A time-out row also
    carries its producer's STRUCTURAL cause (tasks/kit/wallbatch.mark -> result.json timed_out_cause -> build_row
    `timed_out_cause`, stage/wallcap.py cause_of): it must agree with the text's class, else ambiguous."""
    if row.get("valid"):
        return "valid"
    why = row.get("invalid_reason")
    c = atom_class(why)
    if str(why or "").startswith("timed out"):
        if _TIMED_OUT_CAUSE.get(row.get("timed_out_cause")) != c:
            return "ambiguous"
    return c


def reason_class(reason) -> str:
    """v2's view of a DISPLAY string that may be a D27 join ('a; b', stage/round.py to_runscores_nights): the worst
    atom_class over its '; '-pieces. v3: never used on the real path to decide or to label (the class is carried from
    the raw lane rows, carry_lane_facts); only the conservative fallback for a merged row that reached the strict
    check WITHOUT a carried class (it can only make a class worse, never better)."""
    r = str(reason or "").strip()
    parts = [x.strip() for x in r.split("; ") if x.strip()]
    if len(parts) > 1:
        return worst(atom_class(x) for x in parts)
    return atom_class(r)


def carried_class(r: dict) -> str:
    """The class of an invalid merged RunScore: the class carried from its raw lane rows (metrics.invalid_class, set by
    carry_lane_facts); without one, the conservative reason_class fallback."""
    m = r.get("metrics") or {}
    c = m.get("invalid_class")
    if c in CLASSES:
        return c
    return reason_class(m.get("invalid_reason") or r.get("invalid_reason"))


def family(reason) -> str:
    """The code family of an apparatus re-run (Fable's condition: the report counts re-runs per family): the matched
    APPARATUS_RERUN prefix (stripped of its trailing ': '), "lost N times" or "missing row"."""
    r = str(reason or "")
    if r == "missing row":
        return "missing row"
    if _LOST.match(r):
        return "lost N times"
    for p in APPARATUS_RERUN:
        if r.startswith(p):
            return p.rstrip(": ").rstrip()
    return "other"


# v4 (Astra, astra-g4-static-completeness-v3.md 3d4a19d1, points 1-3 and design asks 1-2): ONE strict typed validator
# of a lane row's identity. It is the only identity check of the raw per-night rows (S1: night_check, canonical,
# carry_lane_facts) and of the completion (S2: decide, and _check_rows on fresh, cached and resumed re-run rows). Exact
# JSON types and values BEFORE any index, comparison, cast or hash; nothing is coerced (no int(), no bool == 0).
INTEGRITY_RULE = "R2-AS4-S1 v4"


def released(cells: list[dict]) -> dict[tuple, object]:
    """(token, rep) -> released seed of the arm's released cells (stage/round.py heldout_cells). The released cells
    themselves must be exact (a str token, an int rep, an int seed or none): a malformed release raises."""
    want: dict[tuple, object] = {}
    for c in cells:
        tok, rep, seed = c.get("scenario"), c.get("rep"), c.get("seed")
        if type(tok) is not str or type(rep) is not int or rep < 0 or not (seed is None or type(seed) is int):
            raise SealedManifestError(f"a released cell is not exact: {tok!r}#{rep!r} seed {seed!r} (fail-closed)")
        want[(tok, rep)] = seed
    return want


def exact_key(r) -> tuple | None:
    """(token, rep) of a row whose identity has exact types (a str token, an int rep >= 0, never a bool), else None.
    Lane rows name the token `scenario`; a merged RunScore names it `scenarioId`."""
    if not isinstance(r, dict):
        return None
    tok = r["scenario"] if "scenario" in r else r.get("scenarioId")
    rep = r.get("rep")
    return (tok, rep) if type(tok) is str and type(rep) is int and rep >= 0 else None


def _same_seed(got, exp) -> bool:
    return exp is None or (type(exp) is int and got == exp)


def row_identity(r, want: dict[tuple, object], seed_match=_same_seed) -> tuple[str, tuple | None, str]:
    """THE identity check of one lane row against the released (or reserved) cells `want` = {(token, rep): seed}:
      ("cell", key, "")              exactly the released cell `key`, with its released seed;
      ("conflicting", key, why)      the identity is exact, the seed is absent, not an exact int, or another value;
      ("malformed", None, why)       an identity field of the wrong JSON type (Fable, v3 read): a token that is not
                                     a str, a rep that is not an exact int (0.75, true, false, 0.0, "0");
      ("unexpected", None, why)      a well-typed identity of no released cell: an unknown token, a rep out of range.
    `seed_match(seed, want[key])` compares an exact-int seed (S2 passes the reservation's seed sha256 comparison)."""
    if not isinstance(r, dict):
        return "malformed", None, "not a row object"
    tok, rep = r.get("scenario"), r.get("rep")
    if type(tok) is not str:
        return "malformed", None, f"token is {type(tok).__name__}, not a string"
    if type(rep) is not int:
        return "malformed", None, f"rep {rep!r} is {type(rep).__name__}, not an exact integer"
    k = (tok, rep)
    if k not in want:
        return "unexpected", None, ("rep out of range for a released token" if any(t == tok for t, _ in want)
                                    else "token of no released cell")
    seed = r.get("seed")
    if type(seed) is not int:
        return "conflicting", k, f"seed {seed!r} is {type(seed).__name__}, not an exact integer"
    if not seed_match(seed, want[k]):
        return "conflicting", k, "another seed than the released one"
    return "cell", k, ""


def _show(v):
    """A JSON-safe, bounded view of a raw identity field for the integrity record (never a payload)."""
    if v is None or type(v) in (bool, int, float):
        return v
    return v[:80] if isinstance(v, str) else repr(v)[:40]


def night_check(cells: list[dict], per_night: list[list[dict]]) -> dict:
    """v3 (Astra point 2, Fable fault 2), v4 (Astra v3 points 1-3): each night's RAW lane rows against the released
    cells, BEFORE any dictionary (the D27 merge, the completion's decision), every row through row_identity. Returns
      "quarantine": {(token, rep): {"kind": "duplicate" | "conflicting", "nights": [positions]}}: the same released
          cell more than once on a night (duplicate), or a copy with another / no / non-int seed (conflicting);
      "unexpected": [{"night_pos", "row_pos", "kind", "scenario", "rep", "why"}]: ONE entry per raw row that is no
          released cell, kind "unexpected" (an unknown token, a rep out of range) or "malformed" (a token or rep of
          the wrong JSON type): an integrity occurrence;
      "missing": {(token, rep): [positions]}: no row of the cell on that night;
      "displaced": {(token, rep): [positions]}: missing on a night that holds an unexpected or malformed row OF THE
          SAME released token (rep 0.75 / true / out of range): an invalid identity is never repaired into a retry-eligible gap.
    A quarantined or displaced cell is never valid and never re-run."""
    want = released(cells)
    toks = {t for t, _ in want}
    quar: dict[tuple, dict] = {}
    unexpected: list[dict] = []
    missing: dict[tuple, list[int]] = {}
    displaced: dict[tuple, list[int]] = {}
    for i, rows in enumerate(per_night):
        got: dict[tuple, list[str]] = {}
        near: set[str] = set()
        for j, r in enumerate(rows):
            st, k, why = row_identity(r, want)
            if st in ("unexpected", "malformed"):
                tok = r.get("scenario") if isinstance(r, dict) else None
                unexpected.append({"night_pos": i, "row_pos": j, "kind": st, "scenario": _show(tok),
                                   "rep": _show(r.get("rep") if isinstance(r, dict) else None), "why": why})
                if type(tok) is str and tok in toks:
                    near.add(tok)
                continue
            got.setdefault(k, []).append(st)
        for k in want:
            sts = got.get(k)
            if not sts:
                missing.setdefault(k, []).append(i)
                if k[0] in near:
                    displaced.setdefault(k, []).append(i)
                continue
            if len(sts) > 1 or "conflicting" in sts:
                q = quar.setdefault(k, {"kind": "duplicate", "nights": []})
                if "conflicting" in sts:
                    q["kind"] = "conflicting"
                q["nights"].append(i)
    return {"quarantine": quar, "unexpected": unexpected, "missing": missing, "displaced": displaced}


def canonical(cells: list[dict], per_night: list[list[dict]], chk: dict | None = None) -> list[list[dict]]:
    """v4 (Astra v3 point 1): the SCORE INPUTS of a sealed held-out arm, on every night, night 0 included, BEFORE the
    D27 merge: only rows that are exactly one released, unquarantined cell (row_identity "cell"). Every other raw row -
    an unexpected row (its one integrity disposition is the carrier of carry_lane_facts), a duplicate or conflicting
    copy (the cell's one quarantine row) - is left out, so no foreign or coerced row is ever merged or handed to the
    core. Rows are kept as they are, in their order: a clean night is returned unchanged (the same objects)."""
    chk = night_check(cells, per_night) if chk is None else chk
    want = released(cells)
    q = chk["quarantine"]
    out = []
    for rows in per_night:
        keep = []
        for r in rows:
            st, k, _why = row_identity(r, want)
            if st == "cell" and k not in q:
                keep.append(r)
        out.append(keep if len(keep) != len(rows) else rows)
    return out


def integrity_events(chk: dict, nights: list[int], arm: str | None = None) -> list[dict]:
    """The council's unknown-token rule (DECISIONS.md, Dec 7): ONE counted integrity event per unexpected raw row
    (token, night, arm, occurrence number, why). Never scored, never re-run, no second final, no halt."""
    return [{"type": "integrity", "kind": u["kind"], "rule": INTEGRITY_RULE, "arm": arm,
             "night": nights[u["night_pos"]], "night_pos": u["night_pos"], "token": u["scenario"], "rep": u["rep"],
             "why": u["why"], "occurrence": j + 1} for j, u in enumerate(chk["unexpected"])]


def carry_lane_facts(cells: list[dict], per_night: list[list[dict]], rows: list[dict], nights: list[int] | None = None,
                     tag: str | None = None) -> list[dict]:
    """v3: the facts of the RAW per-night lane rows carried onto the D27-merged RunScores of a sealed held-out arm of
    the static-only exam (stage/round.py _do_eval heldout branch). v4 (Astra v3 points 1-2): reconciled on the
    RELEASED cell set and the facts of ALL raw nights, never on the keys D27 happened to return from night 0:
      - exactly one row per released cell: the merged row, or, for a released cell D27 did not return (its night-0 row
        missing or left out), one invalid row built here;
      - metrics.invalid_class of every invalid row = the worst row_class over its nights (a night without a row:
        apparatus, "missing", R2-AS4-A1; a night where an unexpected row of the same token stands in its place:
        ambiguous, "displaced");
      - a quarantined cell (duplicate / conflicting on any night) is ONE invalid row, score 0, class ambiguous,
        metrics.quarantined = its kind, its reason naming the nights (its per-night scores are dropped);
      - every unexpected or malformed raw row is ONE carrier row (rep -1, metrics.quarantined "unexpected" /
        "malformed", metrics.integrity = its integrity event), so the stage and the core name it; a merged row of no released cell (only if the caller
        merged the raw rows) is dropped, never handed to the core, so the occurrence is counted once.
    The valid merged rows of clean cells are returned unchanged (the same objects, in their order)."""
    chk = night_check(cells, per_night)
    want = released(cells)
    nights = list(range(len(per_night))) if nights is None else list(nights)
    nm = lambda ix: ", ".join(str(nights[i]) for i in ix)  # noqa: E731
    cls: dict[tuple, str] = {}
    have: set[tuple] = set()
    for rs in per_night:
        for r in rs:
            st, k, _why = row_identity(r, want)
            if st in ("unexpected", "malformed"):
                continue
            have.add(k)
            c = row_class(r)
            if c != "valid":
                cls[k] = worst([cls[k], c]) if k in cls else c
    for k in chk["missing"]:
        cls[k] = worst([cls[k], "apparatus"]) if k in cls else "apparatus"
    for k in chk["displaced"]:
        cls[k] = "ambiguous" if cls.get(k) != "learner" else "learner"

    def quarantine_row(k, r=None):
        q = chk["quarantine"][k]
        m = {**((r or {}).get("metrics") or {}), "invalid_class": "ambiguous", "quarantined": q["kind"],
             "invalid_reason": f"{q['kind']} lane rows on night(s) {nm(q['nights'])} (R2-AS4-S1 v3: never a valid "
                               "pair, never re-run)"}
        if "night_scores" in m:
            m["night_scores"] = [None] * len(m["night_scores"])
        if k in chk["missing"]:
            m["lane_missing_nights"] = [nights[i] for i in chk["missing"][k]]
        base = r or {"scenarioId": k[0], "rep": k[1], "runId": f"{tag or 'lane'}:{k[0]}#{k[1]}"}
        return {**base, "valid": False, "score": 0.0, "metrics": m}

    def invalid_row(k, r=None):
        m = {**((r or {}).get("metrics") or {}), "invalid_class": cls.get(k, "ambiguous")}
        if k in chk["missing"]:
            m["lane_missing_nights"] = [nights[i] for i in chk["missing"][k]]
        if k in chk["displaced"]:
            m["lane_displaced_nights"] = [nights[i] for i in chk["displaced"][k]]
        if r is None:   # v4: a released cell D27 did not return (no row on night 0): built from the raw facts
            why = []
            if k in chk["missing"]:
                why.append(f"missing on night(s) {nm(chk['missing'][k])}")
            if k in chk["displaced"]:
                why.append(f"an unexpected row of the same token on night(s) {nm(chk['displaced'][k])}")
            m["invalid_reason"] = "; ".join(why) or "no merged row"
            m["nights"] = len(per_night)
            return {"scenarioId": k[0], "rep": k[1], "runId": f"{tag or 'lane'}:{k[0]}#{k[1]}", "score": 0.0,
                    "valid": False, "metrics": m}
        return {**r, "metrics": m}

    out, done = [], set()
    for r in rows:
        k = exact_key(r)
        if k is None or k not in want or k in done:   # v4: never a row of no released cell, never a second row
            continue
        done.add(k)
        if k in chk["quarantine"]:
            out.append(quarantine_row(k, r))
        elif not r.get("valid") or k in chk["displaced"]:
            out.append(invalid_row(k, {**r, "valid": False, "score": 0.0} if r.get("valid") else r))
        else:
            out.append(r)
    for k in want:   # v4 (Astra v3 point 2): the released cells D27 did not return, each once, with every night's facts
        if k in done or (k not in have and k not in chk["quarantine"] and k not in chk["displaced"]):
            continue   # a cell with no row on any night stays absent: the strict check counts it "missing" (apparatus)
        out.append(quarantine_row(k) if k in chk["quarantine"] else invalid_row(k))
        done.add(k)
    known = [c["scenario"] for c in cells]
    for e in integrity_events(chk, nights, tag):
        sid = e["token"] if e["token"] in known else (known[0] if known else str(e["token"]))
        what = "a lane row of no released cell" if e["kind"] == "unexpected" else "a malformed lane row"
        out.append({"scenarioId": sid, "rep": -1, "runId": f"lane-{e['kind']}:{e['occurrence'] - 1}", "score": 0.0,
                    "valid": False, "metrics": {"quarantined": e["kind"], "invalid_class": "ambiguous",
                                                "invalid_reason": f"night {e['night']}: {what} ({e['why']})",
                                                "integrity": e}})
    return out


INTEGRITY = "integrity-{tag}.json"


def integrity_path(run: Path, tag: str) -> Path:
    return Path(run) / "heldout" / INTEGRITY.format(tag=tag)


def write_integrity(run: Path, cand_id: str, tag: str, events: list[dict]) -> dict:
    """The arm's integrity record RUN/heldout/integrity-<arm>.json (rewritten whole, atomically, on every evaluation
    of the arm: it is a function of the arm's raw rows). Counts and opaque identities only, never a score."""
    by_night: dict[str, int] = {}
    for e in events:
        by_night[str(e["night"])] = by_night.get(str(e["night"]), 0) + 1
    rec = {"rule": INTEGRITY_RULE, "type": "integrity", "arm": tag, "candidate": cand_id, "occurrences": len(events),
           "by_night": by_night, "events": events,
           "disposition": "NOT ADOPTED, final incomplete, each row named; never scored, never re-run, no second final, "
                          "no halt"}
    p = integrity_path(run, tag)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps(rec, indent=1) + "\n")
    tmp.replace(p)
    return rec


def integrity_report(run: Path) -> dict | None:
    """The final report's integrity events over both final held-out arms (None when there is none): counts per arm
    and in all, and each event (token, night, arm, occurrence)."""
    arms, evs = {}, []
    for tag in HELDOUT_PAIR:
        p = integrity_path(run, tag)
        if not p.is_file():
            continue
        try:
            r = json.loads(p.read_text())
        except (OSError, ValueError):
            arms[tag] = {"error": "unreadable"}
            continue
        if int(r.get("occurrences") or 0):
            arms[tag] = {"occurrences": int(r["occurrences"]), "by_night": r.get("by_night") or {}}
            evs += [e for e in r.get("events") or [] if isinstance(e, dict)]
    if not arms:
        return None
    return {"rule": INTEGRITY_RULE, "type": "integrity", "occurrences": sum(int(v.get("occurrences") or 0) for v in arms.values()),
            "arms": arms, "events": evs}


def integrity_text(rep: dict | None) -> str:
    if not rep:
        return ""
    bits = ", ".join(f"{e.get('arm')} night {e.get('night')} token {e.get('token')!s} rep {e.get('rep')!r}"
                     for e in rep.get("events") or [])
    n = int(rep.get("occurrences") or 0)
    return (f"integrity events {n} (unexpected lane row{'s' if n != 1 else ''}: {bits}; never scored, never re-run)")


def withhold_outcome(exam: dict | None, split: str) -> bool:
    """v2: True for every held-out arm of the static-only exam (a malformed marker too: fail closed). Its lane-level
    `arm-complete` event then carries no `success` count (stage/round.py arm): nothing outcome-derived is emitted about
    a sealed arm before the D27 merge and this module's pairing."""
    if split != "heldout":
        return False
    try:
        return active(exam)
    except SealedManifestError:
        return True


# v3 (council question 1; Astra disposition 1, Neon's deciding vote, overseer Dec 7): the LIVE feed (RUN/events.jsonl,
# the console's contract/CONTRACT.md section 1 `shift-scored`) of a final held-out arm of the static-only exam carries no
# `success` / `strict` until final.json is written. The lane job is unchanged (rows, retries, arm cache, result files);
# stage/lanes.py JobRun._event writes the event EXACTLY as before to the private raw audit RUN/heldout/
# sealed-shift-audit.jsonl and the live copy without the two fields (omitted, never null or false; plus
# `outcome_withheld`). release_feed publishes the raw audit events to the live feed once RUN/final.json exists.
FEED_RULE = "R2-AS4-S1 v3"
WITHHELD = ("success", "strict")
AUDIT = Path("heldout") / "sealed-shift-audit.jsonl"
RELEASED = Path("heldout") / "sealed-shift-released.json"


def sealed_feed(run: Path) -> dict:
    """The lane-job key `sealed_feed` (stage/round.py run_cells, only where withhold_outcome is True)."""
    return {"audit_path": str(Path(run) / AUDIT), "withhold": list(WITHHELD),
            "rule": f"{FEED_RULE}: sealed static-only final; success/strict published after final.json"}


def release_feed(run: Path) -> dict | None:
    """After the final commits (RUN/final.json written by the core): append every raw audit event to RUN/events.jsonl,
    unchanged except `id` += ":released" and `released_after_final`, in audit order; its `ts` is the original one, so a
    newest-wins consumer (the console's store.rs apply_shift: ts >= the stored ts) replaces the withheld copy. Idempotent
    and resumable (an id already released is skipped); the receipt RUN/heldout/sealed-shift-released.json holds the
    count and the full sha256 of the audit file and of final.json. None without an audit file; refuses (ValueError)
    before final.json exists."""
    run = Path(run)
    audit = run / AUDIT
    if not audit.is_file():
        return None
    fin = run / "final.json"
    if not fin.is_file():
        raise ValueError(f"{FEED_RULE}: {audit} is released only after the final commits (no {fin})")
    import fcntl  # noqa: PLC0415
    import hashlib  # noqa: PLC0415
    ep = run / "events.jsonl"
    done: set[str] = set()
    if ep.is_file():
        for ln in ep.read_text().splitlines():
            if '"released_after_final"' in ln:
                try:
                    done.add(json.loads(ln).get("id"))
                except ValueError:
                    continue
    raw = audit.read_bytes()
    n = 0
    with open(ep, "a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        for ln in raw.decode().splitlines():
            if not ln.strip():
                continue
            ev = json.loads(ln)
            rid = f"{ev.get('id')}:released"
            n += 1
            if rid in done:
                continue
            f.write(json.dumps({**ev, "id": rid, "released_after_final": FEED_RULE}, default=str) + "\n")
        f.flush()
        fcntl.flock(f, fcntl.LOCK_UN)
    rec = {"rule": FEED_RULE, "released": n, "audit": str(AUDIT), "audit_sha256": hashlib.sha256(raw).hexdigest(),
           "final_sha256": hashlib.sha256(fin.read_bytes()).hexdigest()}
    (run / RELEASED).write_text(json.dumps(rec, indent=1) + "\n")
    return rec


def _mean(v: list[float]) -> float | None:
    return round(sum(v) / len(v), 4) if v else None


def arm_status(man: dict[str, dict[str, int]], rows: list[dict]) -> dict[str, dict]:
    """One arm alone (its counterpart not run yet): per part, n valid of the expected cells. Never a level."""
    out = {}
    for part in PARTS:
        exp = man[part]
        reasons: list[str] = []
        ok = _index(rows, part, exp, "arm", reasons)
        e = sum(exp.values())
        out[part] = {"arm_valid_cells": len(ok), "expected_cells": e, "complete": not reasons and len(ok) == e,
                     "reasons": reasons}
    return out


def pair(man: dict[str, dict[str, int]], champ_rows: list[dict], seed_rows: list[dict]) -> dict[str, dict]:
    """Both arms: per part {complete, valid_paired_cells, expected_cells, label, cand/seed partial means, reasons}."""
    out = {}
    for part in PARTS:
        exp = man[part]
        reasons: list[str] = []
        cc: dict = {}
        sc: dict = {}
        c = _index(champ_rows, part, exp, "candidate", reasons, cc)
        s = _index(seed_rows, part, exp, "seed", reasons, sc)
        keys = [(sid, rep) for sid, n in exp.items() for rep in range(n) if (sid, rep) in c and (sid, rep) in s]
        e = sum(exp.values())
        complete = not reasons and len(keys) == e
        # v2: the class of every lost cell (worst over the two arms; a missing row is apparatus, R2-AS4-A1), and the
        # rows that are not cells at all (duplicate / unexpected), so the label names its cause (Fable point 5)
        seen_c = {(str(r.get("scenarioId")), r.get("rep")) for r in champ_rows or [] if isinstance(r, dict)}
        seen_s = {(str(r.get("scenarioId")), r.get("rep")) for r in seed_rows or [] if isinstance(r, dict)}
        cls = {"apparatus": 0, "ambiguous": 0, "learner": 0}
        for k in ((sid, rep) for sid, n in exp.items() for rep in range(n)):
            if k in keys:
                continue
            got = [m[k] for m in (cc, sc) if k in m] + ["apparatus" for seen in (seen_c, seen_s) if k not in seen]
            w = "learner" if "learner" in got else "ambiguous" if ("ambiguous" in got or not got) else "apparatus"
            cls[w] += 1
        extra = {"duplicate": sum(1 for x in reasons if ": duplicate row " in x),
                 "unexpected": sum(1 for x in reasons if ": unexpected" in x),
                 "malformed": sum(1 for x in reasons if ": malformed lane row " in x),
                 "conflicting": sum(1 for x in reasons if ": conflicting row " in x)}
        out[part] = {"complete": complete, "valid_paired_cells": len(keys), "expected_cells": e,
                     "classes": cls, "extra": extra,
                     "label": None if complete else label(part, len(keys), e, extra),
                     # v3: no n-cell average of an incomplete final is computed at all (council question 4)
                     "cand_partial_mean": None,
                     "seed_partial_mean": None,
                     "reasons": reasons}
    return out


def _extra_text(extra: dict | None) -> str:
    bits = [f"{n} {w} row{'s' if n != 1 else ''}" for w, n in sorted((extra or {}).items()) if n]
    return "; " + ", ".join(bits) if bits else ""


def label(part: str, n: int, e: int, extra: dict | None = None) -> str:
    """The one wording (= the core's label with pack/pack.ts strictHeldoutLabels): never a level. v2: a duplicate or
    unexpected row is named ("incomplete (48 of 48 paired static cells; 1 unexpected row)")."""
    return f"incomplete ({n} of {e} {NOUN[part]}{_extra_text(extra)})"


def apparatus_label(st: dict[str, dict]) -> str:
    """Fable (gate4-fable 44f62817 point 2): the final's own label, told apart from a library that lost: an invalid or
    missing sealed row is an apparatus fact (a valid low score is never "incomplete"). = the core's finalIncomplete."""
    n = sum(v["valid_paired_cells"] for v in st.values())
    e = sum(v["expected_cells"] for v in st.values())
    cls = {w: sum(int((v.get("classes") or {}).get(w) or 0) for v in st.values()) for w in ("apparatus", "ambiguous", "learner")}
    extra = {w: sum(int((v.get("extra") or {}).get(w) or 0) for v in st.values())
             for w in ("conflicting", "duplicate", "malformed", "unexpected")}
    if not cls["ambiguous"] and not cls["learner"] and not any(extra.values()):
        return f"NOT ADOPTED: final incomplete ({n} of {e} paired cells), apparatus"   # as v1: every lost cell apparatus
    # v2 (overseer, Dec 7): every lost cell under its class from the frozen code; a duplicate / unexpected row named
    words = ", ".join(f"{name} {cls[w]}" for w, name in (("apparatus", "apparatus"), ("ambiguous", "ambiguous"),
                                                          ("learner", "learner-caused")) if cls[w])
    return f"NOT ADOPTED: final incomplete ({n} of {e} paired cells{_extra_text(extra)})" + (f", {words}" if words else "")


def summary_text(st: dict[str, dict]) -> str:
    """'known: incomplete (47 of 48 paired static cells), apparatus 1 (n-cell values withheld; NOT the K (static known) level);
    first_time: complete (228 of 228 paired first-time cells)'. v3 (council question 4, Astra / Fable fault 3b): counts
    and classes only, the same the committed final reports; never an n-cell value."""
    bits = []
    for part in PARTS:
        v = st[part]
        if v["complete"]:
            bits.append(f"{part}: complete ({v['expected_cells']} of {v['expected_cells']} {NOUN[part]})")
            continue
        cls = v.get("classes") or {}
        words = ", ".join(f"{name} {cls[w]}" for w, name in (("apparatus", "apparatus"), ("ambiguous", "ambiguous"),
                                                              ("learner", "learner-caused")) if cls.get(w))
        bits.append(f"{part}: {v['label']}{', ' + words if words else ''} (n-cell values withheld; NOT the {LEVEL[part]} level)")
    return "; ".join(bits)


def incomplete(st: dict[str, dict] | None) -> bool:
    return bool(st) and any(not v["complete"] for v in st.values())


def counterpart(tag: str) -> str | None:
    a, b = HELDOUT_PAIR
    return b if tag == a else a if tag == b else None


def heldout_status(run: Path, exam: dict | None, split: str, tag: str, rows: list[dict]) -> dict | None:
    """The report-line status of a final held-out arm of the static-only exam: {"pending": True, "arm": arm_status}
    while the counterpart arm's rows are not on disk (RUN/evals/<counterpart>.json, written by the core when that arm
    returned), else {"pending": False, "pair": pair(champion, seed)}. None for every other arm and exam. A manifest
    that cannot be counted is reported as incomplete (never as complete) and re-raised to the caller's log."""
    if split != "heldout" or not active(exam):
        return None
    man = manifest(exam)
    other = counterpart(tag)
    op = Path(run) / "evals" / f"{other}.json" if other else None
    if op is None or not op.is_file():
        return {"pending": True, "arm": arm_status(man, rows), "integrity": integrity_count(rows)}
    try:
        orows = json.loads(op.read_text())
    except (OSError, ValueError):
        orows = []
    from stage import firsttime as FT  # noqa: PLC0415
    orows = FT.tag_parts(exam, [r for r in orows if isinstance(r, dict) and "scenarioId" in r])
    champ, seed = (rows, orows) if tag == HELDOUT_PAIR[0] else (orows, rows)
    return {"pending": False, "pair": pair(man, champ, seed), "integrity": integrity_count(champ) + integrity_count(seed)}


def integrity_count(rows: list[dict] | None) -> int:
    """v4: the integrity events an arm's rows carry (one carrier per unexpected raw lane row, carry_lane_facts)."""
    return sum(1 for r in rows or [] if isinstance(r, dict)
               and isinstance((r.get("metrics") or {}).get("integrity"), dict))


def _integrity_tail(hs: dict) -> str:
    n = int(hs.get("integrity") or 0)
    return (f" | integrity events {n} (unexpected / malformed lane row{'s' if n != 1 else ''}: named, never scored, "
            "never re-run)"
            if n else "")


def report_line(head: str, hs: dict) -> str | None:
    """The lineage.log line that replaces the Era-2 headline of a final held-out arm, or None when the pairing is
    complete (the line as before). Pending + both parts valid on this arm: no number until the pair exists."""
    if "error" in hs:
        return f"{head}Era 2 O incomplete (sealed static manifest cannot be counted: {hs['error']}) — NOT ADOPTED"
    if hs["pending"]:
        a = hs["arm"]
        facts = "; ".join(f"{p} {a[p]['arm_valid_cells']} of {a[p]['expected_cells']} {ARM_NOUN[p]} valid on this arm"
                          for p in PARTS)
        if all(a[p]["complete"] for p in PARTS):
            return f"{head}Era 2 O pairing pending ({facts}); the paired values are reported with the seed arm"
        return (f"{head}Era 2 O incomplete ({facts}; pairing pending) — final apparatus incomplete, NOT ADOPTED"
                + _integrity_tail(hs))
    st = hs["pair"]
    if not incomplete(st):
        return None
    return f"{head}Era 2 O {apparatus_label(st)} | {summary_text(st)}" + _integrity_tail(hs)


def event_fields(hs: dict | None) -> dict:
    """The `first-time` event's override for a final held-out arm of the static-only exam: while the pairing is pending
    or incomplete, F / K / O are null (never a level on fewer cells) and `sealed_static` carries counts and labels only
    (no token, no rep). {} for every other arm, and for a complete pairing (the event as before)."""
    if hs is None:
        return {}
    if "error" in hs:
        return {"F": None, "K": None, "O": None, "sealed_static": {"error": "manifest cannot be counted"}}
    if hs["pending"]:
        a = hs["arm"]
        return {"F": None, "K": None, "O": None, "sealed_static": {"pending": True, **{
            p: {"arm_valid_cells": a[p]["arm_valid_cells"], "expected_cells": a[p]["expected_cells"]} for p in PARTS}}}
    st = hs["pair"]
    if not incomplete(st):
        return {"sealed_static": {"pending": False, "complete": True}}
    return {"F": None, "K": None, "O": None, "sealed_static": {"pending": False, "complete": False, **{
        p: {"valid_paired_cells": st[p]["valid_paired_cells"], "expected_cells": st[p]["expected_cells"],
            "label": st[p]["label"]} for p in PARTS}, **({"integrity_events": int(hs["integrity"])}
                                                          if hs.get("integrity") else {})}}


def final_incomplete(final: dict | None) -> dict[str, str]:
    """{part: label} of the core's final.json heldoutIncomplete (any part, dynamics included); {} when complete."""
    inc = (final or {}).get("heldoutIncomplete") if isinstance(final, dict) else None
    if not isinstance(inc, dict):
        return {}
    return {str(p): str((v or {}).get("label") or "incomplete") for p, v in inc.items()}
