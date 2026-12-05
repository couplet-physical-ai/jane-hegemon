"""Sealed known-dynamics held-out block (R2-AS4): draw ONCE inside the Vault authority, seal under its own
per-lineage blob & secret (never touching static held-out or first-time commitments/ACLs), emit opaque stratum
tokens (EXACTLY 3 conditions x 16 independent layout seeds = 48 cells), and release ONCE inside a started final
bound to the real finalist and seed ordered artifact sets `[(night, artifact_sha256)]` from `state.json` +
`round.json` minus D95-voided nights.

    python -m vault dyn-draw    --lineage N --exam pack/exams/lineage-N.json --avoid FILE [--reps 16]
    python -m vault dyn-release --lineage N --run RUN [--finalist-id ID] [--finalist-artifacts-json JSON]
                                [--seed-id ID] [--seed-artifacts-json JSON]
    python -m vault dyn-verify  --lineage N

Critical invariants (Gates 6 & 7 / Astra sealed-pair-contract + audit):
  1. Exact 3 opaque condition strata x 16 paired reps = 48 cells (NEVER 48x1, NEVER silent partial reps).
  2. Explicit non-empty exclusion inventory (`--avoid` required; never defaults to empty).
  3. Verifiable deterministic sampler: all salt/token/seed sampling is derived strictly from the committed
     `private_draw_seed` via a platform-independent SHA-256 counter-mode DRBG; `_open()` replays the sampler
     from `draw_seed` + `skipped_seeds` and verifies bit-identical reproduction of `salt`, `tokens`, and all 48 `seeds`.
  4. Real artifact-set binding: resolves ordered `[(night, full_sha256)]` for both `state.champion` and
     `state.seed` from `RUN/rounds/<cand_id>/round.json` (`library_outs` minus D95 `night-void.json`), never
     inventing nonexistent `state.json` fields.
  5. Crash-safe one-shot release: records the release commitment in Vault S3 + digest + marker BEFORE atomic
     publish of `RUN/heldout/dyn-cells.json`. If a crash occurs after marking release and before publishing
     `dyn-cells.json`, re-invoking `dyn-release` for the EXACT same run, rule, finalStarted, finalist artifact set,
     and seed artifact set completes the publish of the exact predetermined cells without redrawing or expanding
     access; any mismatch or post-publish re-release FAILS CLOSED.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path

from . import core
from .core import IntegrityError, Refused, canonical, iso, now, sha256
from .store import PREFIX, SECRET_PREFIX, Store

EXPECTED_STRATA = 3
EXPECTED_REPS = 16
VALIDATION_MOD20 = range(16, 20)
DYN_TOKEN_RE = re.compile(r"^D[A-Za-z0-9-]+-[0-9a-f]{8}$")
ATTEMPTS_K = 5


def secret_id(lineage: str) -> str:
    return f"{SECRET_PREFIX}/lineage-{lineage}-dyn"


def blob_key(lineage: str) -> str:
    return f"{PREFIX}/lineage-{lineage}/dynamics-heldout.enc"


def release_lock_key(lineage: str) -> str:
    """Vault-side release commitment record (separate from static Vault keys; survives local crash)."""
    return f"{PREFIX}/lineage-{lineage}/dynamics-release.json"


def digest_path(digests: core.Digests, lineage: str) -> Path:
    return digests.root / f"lineage-{lineage}.dyn.json"


def tokens_path(digests: core.Digests, lineage: str) -> Path:
    return digests.root / f"lineage-{lineage}.dyn-tokens.json"


def make_token(lineage: str, salt: str, scenario: str) -> str:
    return f"D{lineage}-{sha256(f'{salt}|dyn|{scenario}'.encode())[:8]}"


def _attempt_seeds(seed: int, k: int = ATTEMPTS_K) -> set[int]:
    return {int(seed) * 8 + i for i in range(k)}


# -------------------------------------------------------------------------------- deterministic verifiable sampler

class _DetRand:
    """Platform-independent SHA-256 counter-mode byte stream derived strictly from `private_draw_seed`."""

    def __init__(self, draw_seed_hex: str, domain: str = "hegemon-r2-as4-dyn-draw-v1"):
        self._key = hashlib.sha256(f"{domain}|{draw_seed_hex}".encode()).digest()
        self._counter = 0
        self._buf = b""

    def __call__(self, n: int) -> bytes:
        while len(self._buf) < n:
            blk = hashlib.sha256(self._key + self._counter.to_bytes(8, "big")).digest()
            self._counter += 1
            self._buf += blk
        out, self._buf = self._buf[:n], self._buf[n:]
        return out


def sample_dyn_cells(lineage: str, scenarios: list[str], reps: int, taken_initial: set[int],
                     avoid_all: set[int], draw_seed_hex: str) -> tuple[str, dict[str, dict], list[int]]:
    """Pure deterministic sampler driven solely by `draw_seed_hex`.
    Returns `(salt, cells, skipped_seeds)` where `skipped_seeds` is the ordered unique list of candidate
    in-range non-validation seeds proposed by the DRBG and rejected ONLY due to external exclusions
    (`taken_initial` / `avoid_all` or derived attempt-seed collision with `avoid_all`). Ordinary within-draw
    without-replacement repeats (`drawn_so_far`) are NEVER added to `skipped_seeds`, so replaying
    `sample_dyn_cells` with `taken_initial=set(skipped_seeds)` and `avoid_all=set(skipped_seeds)` reproduces
    `salt` and `cells` 100% bit-for-bit on any nonce."""
    det = _DetRand(draw_seed_hex)
    for _ in range(8):
        salt = det(16).hex()
        tokens = [make_token(lineage, salt, s) for s in scenarios]
        if len(set(tokens)) == len(tokens):
            break
    else:
        raise Refused("dynamics token collision persisted across salts")

    span = core.SEED_HI - core.SEED_LO + 1
    limit = (1 << 32) - ((1 << 32) % span)
    external_taken = set(taken_initial)
    drawn_so_far: set[int] = set()
    skipped: list[int] = []
    skipped_set: set[int] = set()
    cells: dict[str, dict] = {}

    for tok, sc in zip(tokens, scenarios):
        seeds: list[int] = []
        for _ in range(int(reps)):
            for _attempt in range(200000):
                x = int.from_bytes(det(4), "big")
                if x >= limit:
                    continue
                seed = core.SEED_LO + x % span
                if seed % 20 in VALIDATION_MOD20:
                    continue
                # Ordinary within-draw without-replacement repeat: purely internal, NEVER logged as external skip!
                if seed in drawn_so_far:
                    continue
                # External prior exclusion (Vault ledger, external avoid set, or derived attempt collision):
                # logged once as deterministic replay witness.
                if seed in external_taken or seed in avoid_all or (_attempt_seeds(seed) & avoid_all):
                    if seed not in skipped_set:
                        skipped_set.add(seed)
                        skipped.append(seed)
                    continue
                drawn_so_far.add(seed)
                seeds.append(seed)
                break
            else:
                raise Refused("could not draw an unused non-validation dynamics held-out seed")
        cells[tok] = {"scenario": sc, "seeds": seeds}
    return salt, cells, skipped


def _check_dyn_seeds(seeds: list[int], avoid: set[int] | None = None) -> None:
    core.check_seeds(seeds)
    if len(set(seeds)) != len(seeds):
        raise IntegrityError("duplicate seeds in sealed dynamics held-out mapping")
    for s in seeds:
        if int(s) % 20 in VALIDATION_MOD20:
            raise IntegrityError(f"dynamics held-out seed {s} lands on validation offset +16..+19 (D41)")
    if avoid:
        if set(seeds) & avoid:
            raise IntegrityError("dynamics held-out seed overlaps excluded/avoid set")
        for s in seeds:
            if _attempt_seeds(s) & avoid:
                raise IntegrityError("dynamics held-out derived attempt seed overlaps excluded/avoid set")


# -------------------------------------------------------------------------------- real artifact-set binding

def dir_sha256(d: Path) -> str:
    """Full SHA-256 over a library directory's files (matching stage/exam.py files_sha traversal, full 64 hex)."""
    d = Path(d)
    if not d.is_dir():
        raise Refused(f"library artifact dir does not exist: {d}")
    h = hashlib.sha256()
    files = sorted(x for x in d.rglob("*") if x.is_file() and "__pycache__" not in x.parts)
    if not files:
        raise Refused(f"library artifact dir is empty: {d}")
    for p in files:
        h.update(str(p.relative_to(d)).encode() + b"\0" + p.read_bytes() + b"\0")
    return h.hexdigest()


def night_voided_indices(rd: Path) -> set[int]:
    """D95-voided night indices from `rounds/<cand>/night-void.json` (same schema as stage/round.py night_void)."""
    p = rd / "night-void.json"
    if not p.is_file():
        return set()
    try:
        raw = json.loads(p.read_text())
    except (OSError, ValueError) as e:
        raise Refused(f"{p}: unreadable night-void.json ({e})") from e
    nights = raw.get("nights") if isinstance(raw, dict) else None
    if not isinstance(nights, dict):
        return set()
    return {int(k) for k in nights}


def resolve_artifact_set(run: Path, cand_id: str) -> list[list]:
    """Resolve the canonical ordered `[[night_index, library_dir_sha256], ...]` for `cand_id` in `run`
    from real `RUN/rounds/<cand_id>/round.json` (`library_outs` fallback `[library_out]`) minus D95-voided
    nights (`night-void.json`). Fails closed if round.json is missing, has no kept nights, or any kept
    library dir is missing/empty."""
    rd = Path(run) / "rounds" / cand_id
    rj = rd / "round.json"
    if not rj.is_file():
        raise Refused(f"{rj}: missing round.json for candidate {cand_id!r}")
    try:
        st = json.loads(rj.read_text())
    except (OSError, ValueError) as e:
        raise Refused(f"{rj}: unreadable round.json ({e})") from e
    raw_outs = st.get("library_outs")
    if not raw_outs:
        lo = st.get("library_out")
        raw_outs = [lo] if lo else []
    if not isinstance(raw_outs, list) or not raw_outs:
        raise Refused(f"{rj}: no library_outs / library_out for candidate {cand_id!r}")
    voided = night_voided_indices(rd)
    kept: list[list] = []
    for k, lib_path in enumerate(raw_outs):
        if k in voided:
            continue
        if not lib_path:
            raise Refused(f"{rj}: kept night {k} has empty library path for {cand_id!r}")
        p = Path(lib_path)
        if not p.is_absolute():
            p = Path(run) / p
        kept.append([k, dir_sha256(p)])
    if not kept:
        raise Refused(f"{rj}: all nights voided (D95) for candidate {cand_id!r}; no kept artifact set")
    return kept


def artifact_set_sha256(pairs: list[list]) -> str:
    return sha256(canonical(pairs))


def _normalize_artifact_pairs(raw) -> list[list]:
    if not isinstance(raw, list) or not raw:
        raise Refused("artifact set must be a non-empty list of [night, sha256] pairs")
    out: list[list] = []
    for item in raw:
        if (not isinstance(item, (list, tuple)) or len(item) != 2
                or isinstance(item[0], bool) or not isinstance(item[0], int)
                or not isinstance(item[1], str) or len(item[1]) != 64):
            raise Refused(f"malformed [night, sha256] artifact pair: {item!r}")
        out.append([int(item[0]), item[1]])
    return out


def resolve_run_bindings(run: Path) -> dict:
    """Resolve finalist & seed identities and ordered artifact sets from real core `state.json` + `round.json`."""
    state = core._state(run)
    champ = state.get("champion")
    seed = state.get("seed")
    if not isinstance(champ, dict) or not champ.get("id"):
        raise Refused(f"{run / 'state.json'}: missing champion.id")
    if not isinstance(seed, dict) or not seed.get("id"):
        raise Refused(f"{run / 'state.json'}: missing seed.id")
    f_id = str(champ["id"])
    s_id = str(seed["id"])
    f_arts = resolve_artifact_set(run, f_id)
    s_arts = resolve_artifact_set(run, s_id)
    return {
        "finalist_id": f_id,
        "finalist_artifacts": f_arts,
        "finalist_artifacts_sha256": artifact_set_sha256(f_arts),
        "seed_id": s_id,
        "seed_artifacts": s_arts,
        "seed_artifacts_sha256": artifact_set_sha256(s_arts),
    }


REQUIRED_MARKER_BINDING_FIELDS = (
    "run",
    "rule_sha256",
    "final_started",
    "finalist_id",
    "finalist_artifacts_sha256",
    "seed_id",
    "seed_artifacts_sha256",
    "cells_sha256",
)


def _require_nonempty_str(rec: dict, key: str, source: Path) -> str:
    val = rec.get(key)
    if not isinstance(val, str) or not val.strip():
        raise Refused(f"{source}: missing/null required binding field {key!r} (fail-closed)")
    return val


def check_released_binding(run: Path, dyn_cells_path: Path, *, require_complete_receipt: bool = True) -> dict:
    """Verify an existing `RUN/heldout/dyn-cells.json` matches:
      1. The run's current bound finalist & seed ordered artifact sets from `state.json` + `round.json`
         (minus D95-voided nights), plus live `ADOPTION-RULE.md` sha256 and `state.finalStarted`.
      2. Its own embedded `cells_sha256` AND `RUN/vault-dyn-release.json`'s complete non-null receipt fields
         (`run`, `rule_sha256`, `final_started`, `finalist_id`, `finalist_artifacts_sha256`, `seed_id`,
         `seed_artifacts_sha256`, `cells_sha256`). Fails closed on missing receipt or any null/missing field.
    """
    run = Path(run).resolve()
    cur = resolve_run_bindings(run)
    state = core._state(run)
    live_final_started = state.get("finalStarted")
    rule_path = run / core.RULE_NAME
    live_rule_sha = sha256(rule_path.read_bytes()) if rule_path.is_file() else None

    payload = json.loads(Path(dyn_cells_path).read_text())
    for k in ("finalist_id", "finalist_artifacts", "finalist_artifacts_sha256",
              "seed_id", "seed_artifacts", "seed_artifacts_sha256"):
        if payload.get(k) != cur[k]:
            raise Refused(f"{dyn_cells_path}: bound {k} does not match current run state/round artifacts")
    tokens_map = payload.get("tokens")
    if not isinstance(tokens_map, dict) or not tokens_map:
        raise Refused(f"{dyn_cells_path}: missing or empty tokens map")
    actual_cells_sha = sha256(canonical(tokens_map))
    if payload.get("cells_sha256") != actual_cells_sha:
        raise IntegrityError(
            f"{dyn_cells_path}: cells_sha256 mismatch (recorded {payload.get('cells_sha256')!r} != actual {actual_cells_sha!r}); "
            "refusing potentially tampered local cell map"
        )
    marker = run / "vault-dyn-release.json"
    if not marker.is_file():
        raise Refused(f"{marker}: missing dynamics release marker for {dyn_cells_path} (fail-closed)")
    mrec = json.loads(marker.read_text())
    if require_complete_receipt:
        for k in REQUIRED_MARKER_BINDING_FIELDS:
            _require_nonempty_str(mrec, k, marker)
    if mrec.get("cells_sha256") != actual_cells_sha:
        raise IntegrityError(
            f"{dyn_cells_path}: cells_sha256 ({actual_cells_sha}) differs from {marker} ({mrec.get('cells_sha256')}); fail-closed"
        )
    if str(Path(str(mrec.get("run"))).resolve()) != str(run):
        raise Refused(f"{marker}: bound run {mrec.get('run')!r} != current run {str(run)!r}")
    if live_rule_sha is not None and mrec.get("rule_sha256") != live_rule_sha:
        raise Refused(f"{marker}: bound rule_sha256 {mrec.get('rule_sha256')!r} != live {live_rule_sha!r}")
    if live_final_started is not None and mrec.get("final_started") != live_final_started:
        raise Refused(f"{marker}: bound final_started {mrec.get('final_started')!r} != live {live_final_started!r}")
    for k in ("finalist_id", "finalist_artifacts_sha256", "seed_id", "seed_artifacts_sha256"):
        if mrec.get(k) != cur[k]:
            raise Refused(f"{marker}: bound {k} does not match current run state/round artifacts")
    return {**cur, "cells_sha256": actual_cells_sha, "rule_sha256": mrec.get("rule_sha256"),
            "final_started": mrec.get("final_started")}


def check_cached_payload_receipt(run: Path, payload_path: Path, marker_name: str,
                                 *, require_strict: bool = True) -> dict:
    """Verify a materialized cached held-out payload (`cells.json` or `ft-cells.json`) has a complete,
    matching local release receipt (`vault-release.json` or `vault-ft-release.json`).
    When `require_strict=True` (L14+ reference path):
      - Missing receipt for an existing materialized payload -> REFUSE (fail-closed).
      - Null/missing required binding fields (`run`, `rule_sha256`, `final_started`, `finalist_id`,
        `finalist_artifacts_sha256`, `seed_id`, `seed_artifacts_sha256`, `cells_sha256`) -> REFUSE.
      - Any mismatch against actual payload `cells_sha256`, live run bindings, live rule sha256, or
        `state.finalStarted` -> REFUSE.
    """
    run = Path(run).resolve()
    marker = run / marker_name
    if not marker.is_file():
        if require_strict:
            raise Refused(f"{marker}: missing local release receipt for materialized payload {payload_path} (fail-closed)")
        return {}
    try:
        mrec = json.loads(marker.read_text())
    except (OSError, ValueError) as e:
        raise Refused(f"{marker}: unreadable release receipt ({e}) (fail-closed)") from e
    if not isinstance(mrec, dict):
        raise Refused(f"{marker}: malformed release receipt (expected JSON object)")

    cur_cells_raw = json.loads(Path(payload_path).read_text())
    cur_cells = cur_cells_raw.get("tokens", cur_cells_raw) if isinstance(cur_cells_raw, dict) else cur_cells_raw
    actual_cells_sha = sha256(canonical(cur_cells))

    if require_strict:
        for k in REQUIRED_MARKER_BINDING_FIELDS:
            _require_nonempty_str(mrec, k, marker)
        if mrec["cells_sha256"] != actual_cells_sha:
            raise IntegrityError(
                f"{payload_path}: cells_sha256 ({actual_cells_sha}) differs from {marker} ({mrec['cells_sha256']}); fail-closed"
            )
        if str(Path(mrec["run"]).resolve()) != str(run):
            raise Refused(f"{marker}: bound run {mrec['run']!r} != current run {str(run)!r}")
        cur = resolve_run_bindings(run)
        for k in ("finalist_id", "finalist_artifacts_sha256", "seed_id", "seed_artifacts_sha256"):
            if mrec[k] != cur[k]:
                raise Refused(f"{marker}: bound {k}={mrec[k]!r} != live {cur[k]!r}")
        state = core._state(run)
        if state.get("finalStarted") is not None and mrec["final_started"] != state["finalStarted"]:
            raise Refused(f"{marker}: bound final_started={mrec['final_started']!r} != live {state['finalStarted']!r}")
        rule_path = run / core.RULE_NAME
        if not rule_path.is_file():
            raise Refused(f"{rule_path}: missing ADOPTION-RULE.md on resume (fail-closed)")
        live_rule_sha = sha256(rule_path.read_bytes())
        if mrec["rule_sha256"] != live_rule_sha:
            raise Refused(f"{marker}: bound rule_sha256={mrec['rule_sha256']!r} != live {live_rule_sha!r}")
        return {**cur, "cells_sha256": actual_cells_sha, "rule_sha256": live_rule_sha,
                "final_started": mrec["final_started"]}

    # Legacy L1-L13 path: check cells_sha256 if recorded
    if mrec.get("cells_sha256") and mrec["cells_sha256"] != actual_cells_sha:
        raise ValueError(f"{payload_path}: cells_sha256 differs from {marker_name} (fail-closed)")
    return mrec


def check_identity_continuity(run: Path, *, require_strict: bool = True,
                              lineage: str | None = None, digests: core.Digests | None = None) -> dict:
    """Verify identity continuity across all three held-out releases (static, first-time, dynamics):
      1. Any materialized cached payload (`heldout/cells.json`, `heldout/ft-cells.json`,
         `heldout/dyn-cells.json`) MUST have its corresponding release marker present when
         `require_strict=True` (missing marker for an already-materialized payload FAILS CLOSED).
         An absent future marker (whose payload is also absent) is normal.
      2. Every existing release marker (`vault-release.json`, `vault-ft-release.json`,
         `vault-dyn-release.json`) MUST have non-null required binding fields (NEVER silently skipping
         None/null/missing fields when `require_strict=True`) and MUST carry the EXACT SAME
         `(run, rule_sha256, final_started, finalist_id, finalist_artifacts_sha256, seed_id,
         seed_artifacts_sha256)` as the live run AND as each other!
      3. When `lineage` + `digests` are provided (or on `dyn-release`), also verifies that every
         existing rule registration across `lineage-<lineage>.ref.json` and `lineage-<lineage>.dyn.json`
         for this run agrees on ONE `rule_sha256` (Fable #6).
    """
    run = Path(run).resolve()
    cur = resolve_run_bindings(run)
    state = core._state(run)
    live_final_started = state.get("finalStarted")
    rule_path = run / core.RULE_NAME
    live_rule_sha = sha256(rule_path.read_bytes()) if rule_path.is_file() else None

    # Pair each possible materialized payload with its required local release marker
    payload_marker_pairs = (
        (run / "heldout" / "cells.json", "vault-release.json"),
        (run / "heldout" / "ft-cells.json", "vault-ft-release.json"),
        (run / "heldout" / "dyn-cells.json", "vault-dyn-release.json"),
    )
    if require_strict:
        for pp, mname in payload_marker_pairs:
            if pp.is_file() and not (run / mname).is_file():
                raise Refused(
                    f"identity continuity violation: materialized payload {pp} exists without local release receipt {run / mname} (fail-closed)"
                )

    seen_rule_shas: dict[str, str] = {}
    seen_final_started: dict[str, str] = {}
    for _pp, name in payload_marker_pairs:
        mp = run / name
        if not mp.is_file():
            continue
        try:
            rec = json.loads(mp.read_text())
        except (OSError, ValueError) as e:
            raise Refused(f"identity continuity violation: unreadable marker {mp}: {e}") from e
        if not isinstance(rec, dict):
            raise Refused(f"identity continuity violation: malformed marker {mp}")

        if require_strict:
            for k in REQUIRED_MARKER_BINDING_FIELDS:
                _require_nonempty_str(rec, k, mp)
            if str(Path(rec["run"]).resolve()) != str(run):
                raise Refused(f"identity continuity violation: {mp} bound run={rec['run']!r} != live {str(run)!r}")
            for k in ("finalist_id", "finalist_artifacts_sha256", "seed_id", "seed_artifacts_sha256"):
                if rec[k] != cur[k]:
                    raise Refused(
                        f"identity continuity violation: {mp} bound {k}={rec[k]!r} != live {cur[k]!r}"
                    )
            if live_rule_sha is not None and rec["rule_sha256"] != live_rule_sha:
                raise Refused(
                    f"identity continuity violation: {mp} bound rule_sha256={rec['rule_sha256']!r} != live {live_rule_sha!r}"
                )
            if live_final_started is not None and rec["final_started"] != live_final_started:
                raise Refused(
                    f"identity continuity violation: {mp} bound final_started={rec['final_started']!r} != live {live_final_started!r}"
                )
            seen_rule_shas[name] = rec["rule_sha256"]
            seen_final_started[name] = rec["final_started"]
        else:
            for k in ("finalist_id", "finalist_artifacts_sha256", "seed_id", "seed_artifacts_sha256"):
                if rec.get(k) is not None and rec.get(k) != cur[k]:
                    raise Refused(
                        f"identity continuity violation: {mp} bound {k}={rec.get(k)!r} != live {cur[k]!r}"
                    )
            if rec.get("rule_sha256") is not None:
                if live_rule_sha is not None and rec["rule_sha256"] != live_rule_sha:
                    raise Refused(
                        f"identity continuity violation: {mp} bound rule_sha256={rec['rule_sha256']!r} != live {live_rule_sha!r}"
                    )
                seen_rule_shas[name] = rec["rule_sha256"]
            if rec.get("final_started") is not None:
                if live_final_started is not None and rec["final_started"] != live_final_started:
                    raise Refused(
                        f"identity continuity violation: {mp} bound final_started={rec['final_started']!r} != live {live_final_started!r}"
                    )
                seen_final_started[name] = rec["final_started"]

    if len(set(seen_rule_shas.values())) > 1:
        raise Refused(f"identity continuity violation: markers disagree on rule_sha256: {seen_rule_shas}")
    if len(set(seen_final_started.values())) > 1:
        raise Refused(f"identity continuity violation: markers disagree on final_started: {seen_final_started}")

    if lineage is not None and digests is not None:
        reg_shas: dict[str, str] = {}
        for label, p in (
            ("lineage.json", digests.path(lineage)),
            ("lineage.ref.json", digests.ref_path(lineage)),
            ("lineage.dyn.json", digest_path(digests, lineage)),
        ):
            if not p.exists():
                continue
            doc = json.loads(p.read_text())
            matching = [r for r in (doc.get("rule_registrations") or []) if r.get("run") == str(run)]
            if matching:
                reg_shas[label] = str(matching[-1].get("sha256") or "")
        if len(set(reg_shas.values())) > 1:
            raise Refused(
                f"identity continuity violation: rule_registrations across {sorted(reg_shas)} disagree on rule_sha256: {reg_shas}"
            )
        if reg_shas and seen_rule_shas:
            only_reg = next(iter(reg_shas.values()))
            only_mk = next(iter(seen_rule_shas.values()))
            if only_reg != only_mk:
                raise Refused(
                    f"identity continuity violation: marker rule_sha256 {only_mk!r} != registered rule_sha256 {only_reg!r}"
                )

    return {**cur, "rule_sha256": live_rule_sha, "final_started": live_final_started}


# -------------------------------------------------------------------------------- draw / open / release / verify

def dyn_scenarios_from_exam(exam: dict) -> list[str]:
    d = (exam or {}).get("dynamics") or {}
    tasks = d.get("tasks") or {}
    if not tasks:
        raise Refused("exam has no dynamics.tasks block")
    out = []
    for tid in sorted(tasks):
        spec = tasks[tid] or {}
        conds = list(spec.get("conditions") or [])
        profs = list(spec.get("profiles") or ["reg"])
        if not conds:
            raise Refused(f"dynamics.tasks.{tid} has no conditions")
        for c in conds:
            for p in profs:
                out.append(f"{tid}/{c}/{p}")
    return out


def draw(lineage: str, scenarios: list[str], reps: int = EXPECTED_REPS, *, store: Store, digests: core.Digests,
         rand: core.Rand = os.urandom, avoid: set[int] | None = None) -> dict:
    """Sample ONCE inside Vault: EXACTLY 3 opaque condition strata x 16 independent layout seeds = 48 cells.
    Requires explicit non-empty `avoid` exclusion inventory (fails closed if omitted/empty).
    Static Vault blobs/digests/secrets/ACLs are NEVER modified. All sampling derives deterministically from
    the committed `draw_seed` (verifiable via replay in `_open`)."""
    core.check_lineage(lineage)
    if int(reps) != EXPECTED_REPS:
        raise Refused(f"R2-AS4 requires exact reps={EXPECTED_REPS} per condition stratum (got {reps})")
    if len(scenarios) != EXPECTED_STRATA or len(set(scenarios)) != EXPECTED_STRATA:
        raise Refused(f"R2-AS4 requires exact {EXPECTED_STRATA} unique condition strata (got {len(scenarios)})")
    if avoid is None or len(avoid) == 0:
        raise Refused("dyn-draw requires an explicit non-empty exclusion inventory (--avoid); never defaults to empty")

    dp = digest_path(digests, lineage)
    if dp.exists():
        raise Refused(f"lineage {lineage} dynamics held-out already drawn ({dp}); a lineage draws once")
    key, sid = blob_key(lineage), secret_id(lineage)
    if store.head(key) is not None or store.secret_exists(sid):
        raise Refused(f"lineage {lineage} dynamics held-out already exists in S3/Secrets Manager")

    avoid_set = {int(s) for s in avoid}
    ledger = core.Ledger(store, rand).load()
    used = ledger.all_seeds()
    taken_initial = used | {s for s in avoid_set if core.SEED_LO <= s <= core.SEED_HI}

    # Commit a 256-bit private draw seed; derive ALL salt, tokens, and 48 layout seeds deterministically from it.
    draw_seed_hex = rand(32).hex()
    salt, cells, skipped_seeds = sample_dyn_cells(lineage, scenarios, EXPECTED_REPS, taken_initial, avoid_set,
                                                  draw_seed_hex)
    drawn_all = [s for tok in sorted(cells) for s in cells[tok]["seeds"]]
    if len(cells) != EXPECTED_STRATA or len(drawn_all) != EXPECTED_STRATA * EXPECTED_REPS:
        raise IntegrityError("dynamics draw failed exact 3x16 invariant")

    _check_dyn_seeds(drawn_all, avoid_set)
    if (set(drawn_all) & used) or (set(drawn_all) & avoid_set) or any(_attempt_seeds(s) & avoid_set for s in drawn_all):
        raise IntegrityError("overlap detected inside dyn-draw")

    # Verify deterministic replay right now before sealing
    r_salt, r_cells, _ = sample_dyn_cells(lineage, scenarios, EXPECTED_REPS, set(skipped_seeds), set(skipped_seeds),
                                          draw_seed_hex)
    if r_salt != salt or r_cells != cells:
        raise IntegrityError("deterministic replay verification failed before sealing")

    drawn_at = iso(now())
    mapping = {
        "v": 2,
        "lineage": lineage,
        "kind": "dynamics-known-heldout",
        "scenarios": list(scenarios),
        "salt": salt,
        "draw_seed": draw_seed_hex,
        "skipped_seeds": skipped_seeds,
        "reps": EXPECTED_REPS,
        "strata_count": EXPECTED_STRATA,
        "drawn_at": drawn_at,
        "cells": cells,
    }
    plaintext = canonical(mapping)

    # Burn seeds in ledger FIRST under dedicated key `{lineage}-dyn` (never touching static `{lineage}` entry)
    ledger.burn(f"{lineage}-dyn", drawn_all, drawn_at)
    key_hex = rand(32).hex()
    store.create_secret(sid, key_hex, f"jane-hegemon vault: dynamics held-out key, lineage {lineage}")
    ciphertext = store.encrypt(key_hex, plaintext)
    if store.decrypt(key_hex, ciphertext) != plaintext:
        raise IntegrityError("round-trip decrypt mismatch")
    store.put(key, ciphertext)
    head = store.head(key) or {}
    if head.get("ServerSideEncryption") != "aws:kms":
        raise IntegrityError(f"{store.uri(key)} is not SSE-KMS encrypted")

    toks = sorted(cells)
    digest = {
        "lineage": lineage,
        "kind": "dynamics-known-heldout",
        "tokens": toks,
        "strata_count": EXPECTED_STRATA,
        "reps": EXPECTED_REPS,
        "n_cells": EXPECTED_STRATA * EXPECTED_REPS,
        "draw_seed_sha256": sha256(draw_seed_hex.encode()),
        "sampler": "sha256-ctr-drbg-v1 (salt + 3x16 seeds deterministically derived from draw_seed)",
        "overlap_receipt": {
            "vault_ledger_checked": len(used),
            "vault_ledger_overlap": 0,
            "external_avoid_checked": len(avoid_set),
            "external_avoid_overlap": 0,
            "attempt_seed_overlap": 0,
            "validation_offset_hits": 0,
        },
        "plaintext_sha256": sha256(plaintext),
        "ciphertext_sha256": sha256(ciphertext),
        "s3_uri": store.uri(key),
        "secret_id": sid,
        "drawn_at": drawn_at,
        "cipher": "openssl enc -aes-256-cbc -pbkdf2 -iter 200000 -md sha256 -salt",
        "releases": [],
    }
    core._atomic_write(dp, (json.dumps(digest, indent=2) + "\n").encode())
    core._atomic_write(tokens_path(digests, lineage),
                       (json.dumps({"lineage": lineage, "kind": "dynamics-known-heldout",
                                    "reps": EXPECTED_REPS, "strata_count": EXPECTED_STRATA,
                                    "n_cells": EXPECTED_STRATA * EXPECTED_REPS, "tokens": toks}, indent=2) + "\n").encode())
    return {
        "tokens": len(toks),
        "reps": EXPECTED_REPS,
        "cells": EXPECTED_STRATA * EXPECTED_REPS,
        "draw_seed_sha256": digest["draw_seed_sha256"],
        "plaintext_sha256": digest["plaintext_sha256"],
        "ciphertext_sha256": digest["ciphertext_sha256"],
        "overlap_receipt": digest["overlap_receipt"],
    }


def _open(lineage: str, store: Store, digest: dict) -> dict:
    key = blob_key(lineage)
    if store.uri(key) != digest["s3_uri"]:
        raise IntegrityError("digest s3_uri does not match the lineage's dynamics blob location")
    ciphertext, _ = store.get(key)
    if sha256(ciphertext) != digest["ciphertext_sha256"]:
        raise IntegrityError("dynamics ciphertext sha256 differs from the digest")
    plaintext = store.decrypt(store.get_secret(digest["secret_id"]), ciphertext)
    if sha256(plaintext) != digest["plaintext_sha256"]:
        raise IntegrityError("dynamics plaintext sha256 differs from the digest")
    m = json.loads(plaintext)
    if m.get("lineage") != lineage or sorted(m["cells"]) != sorted(digest["tokens"]):
        raise IntegrityError("sealed dynamics mapping does not match the digest's lineage/tokens")
    if sha256(str(m["draw_seed"]).encode()) != digest["draw_seed_sha256"]:
        raise IntegrityError("sealed dynamics draw_seed does not match published sha256")
    # Replay the deterministic sampler from draw_seed + skipped_seeds and assert exact bit-for-bit match
    skipped = set(int(s) for s in (m.get("skipped_seeds") or ()))
    r_salt, r_cells, _ = sample_dyn_cells(lineage, list(m["scenarios"]), int(m["reps"]), skipped, skipped,
                                          str(m["draw_seed"]))
    if r_salt != m["salt"] or r_cells != m["cells"]:
        raise IntegrityError("sealed dynamics cells do not match deterministic replay of committed draw_seed")
    all_seeds = [s for c in m["cells"].values() for s in c["seeds"]]
    if len(m["cells"]) != EXPECTED_STRATA or len(all_seeds) != EXPECTED_STRATA * EXPECTED_REPS:
        raise IntegrityError("sealed dynamics cells violate exact 3x16 invariant")
    _check_dyn_seeds(all_seeds)
    return m


def _find_rule_registration(lineage: str, run: Path, digests: core.Digests) -> dict:
    """Resolve the pre-registered ADOPTION-RULE for this run from L14's own digest/ref/dyn records
    (never mutating or depending on an earlier referenced lineage's rule registration).
    Fable #6: if multiple files (`lineage.json`, `lineage.ref.json`, `lineage.dyn.json`) carry rule
    registrations for this run, they MUST agree on ONE `rule_sha256` (fails closed on mismatch)."""
    by_source: list[tuple[str, dict]] = []
    for p in (digests.path(lineage), digests.ref_path(lineage), digest_path(digests, lineage)):
        if p.exists():
            matching = [r for r in (json.loads(p.read_text()).get("rule_registrations") or [])
                        if r.get("run") == str(run)]
            if matching:
                by_source.append((p.name, matching[-1]))
    if not by_source:
        raise Refused(f"no {core.RULE_NAME} registered for run {run} (lineage {lineage})")
    unique_shas = {src: r.get("sha256") for src, r in by_source}
    if len(set(unique_shas.values())) > 1:
        raise Refused(
            f"rule registration conflict for run {run} (lineage {lineage}): {unique_shas} disagree on rule_sha256"
        )
    return by_source[-1][1]


def register_rule(lineage: str, rule: str | Path, *, digests: core.Digests) -> dict:
    """Register RUN/ADOPTION-RULE.md on `lineage-N.dyn.json` without mutating referenced static digests."""
    core.check_lineage(lineage)
    rule = Path(rule).resolve()
    if rule.name != core.RULE_NAME:
        raise Refused(f"the rule file must be RUN/{core.RULE_NAME}")
    run = rule.parent
    if not rule.is_file():
        raise Refused(f"{rule} does not exist")
    if (run / "final.json").exists():
        raise Refused(f"{run / 'final.json'} exists: the final already ran")
    state = core._state(run) if (run / "state.json").exists() else {}
    if state.get("finalStarted"):
        raise Refused(f"final already started ({state['finalStarted']}); rule must be registered before final")
    dp = digest_path(digests, lineage)
    if not dp.exists():
        raise Refused(f"no dynamics digest for lineage {lineage} ({dp}); dyn-draw first")
    digest = json.loads(dp.read_text())
    if digest.get("releases"):
        raise Refused(f"lineage {lineage} dynamics held-out was already released")
    data = rule.read_bytes()
    if b"(TEMPLATE)" in data.split(b"\n", 1)[0]:
        raise Refused(f"{rule} is still the template; fill it in first")
    st = rule.stat()
    t = now()
    reg = {
        "sha256": sha256(data),
        "mtime": core.ns_to_iso(st.st_mtime_ns),
        "mtime_ns": st.st_mtime_ns,
        "ts": iso(t),
        "ts_ns": int(t.timestamp() * 1e9),
        "run": str(run),
    }
    if reg["mtime_ns"] > reg["ts_ns"]:
        raise Refused(f"{rule} mtime is in the future")
    digest.setdefault("rule_registrations", []).append(reg)
    core._atomic_write(dp, (json.dumps(digest, indent=2) + "\n").encode())
    return reg


def _load_vault_release_lock(store: Store, lineage: str) -> dict | None:
    lk = release_lock_key(lineage)
    if store.head(lk) is None:
        return None
    raw, _ = store.get(lk)
    return json.loads(raw.decode())


def _same_binding(prior: dict, run: Path, reg: dict, started: str, bindings: dict, cells_sha: str) -> bool:
    return (
        prior.get("run") == str(run)
        and prior.get("rule_sha256") == reg["sha256"]
        and prior.get("final_started") == started
        and prior.get("finalist_id") == bindings["finalist_id"]
        and prior.get("finalist_artifacts") == bindings["finalist_artifacts"]
        and prior.get("finalist_artifacts_sha256") == bindings["finalist_artifacts_sha256"]
        and prior.get("seed_id") == bindings["seed_id"]
        and prior.get("seed_artifacts") == bindings["seed_artifacts"]
        and prior.get("seed_artifacts_sha256") == bindings["seed_artifacts_sha256"]
        and prior.get("cells_sha256") == cells_sha
    )


def release(lineage: str, run: str | Path, *, store: Store, digests: core.Digests,
            finalist_id: str | None = None, finalist_artifacts: list[list] | None = None,
            seed_id: str | None = None, seed_artifacts: list[list] | None = None,
            _before_publish_hook=None) -> dict:
    """Single one-shot release of sealed known-dynamics cells inside a started final, bound to the real
    ordered `[(night, artifact_sha256)]` artifact sets of finalist and seed from `state.json` + `round.json`
    (minus D95-voided nights) AND the exact `cells_sha256` of the canonical released cell map.

    Atomicity & crash-safe resume (Astra Custody + Fable #8):
      - Atomically claims `{PREFIX}/lineage-{lineage}/dynamics-release.json` via S3 create-only
        `store.put(release_lock_key(lineage), body, if_match=None)` (`--if-none-match "*"`) BEFORE writing
        any local files (no read-then-put TOCTOU window!).
      - On `PreconditionFailed`, fetches the authoritative lock object via `store.get(...)` and allows
        crash-resume ONLY when `RUN/heldout/dyn-cells.json` does NOT yet exist AND every bound field
        `(run, rule_sha256, final_started, finalist_id, finalist_artifacts_sha256, seed_id,
        seed_artifacts_sha256, cells_sha256)` matches byte-for-byte. Any mismatch or post-publish call
        FAILS CLOSED."""
    core.check_lineage(lineage)
    run = Path(run).resolve()
    dp = digest_path(digests, lineage)
    if not dp.exists():
        raise Refused(f"no dynamics digest for lineage {lineage} ({dp})")
    digest = json.loads(dp.read_text())
    state = core._state(run)
    started = state.get("finalStarted")
    if not started:
        raise Refused("state.json has no finalStarted: dynamics held-out is released only inside final")
    if (run / "final.json").exists():
        raise Refused(f"{run / 'final.json'} exists: this lineage's final already finished")

    # Resolve real ordered artifact sets & check identity continuity across static/firsttime/dynamics markers
    # AND cross-file rule registrations (Fable #6)
    bindings = check_identity_continuity(run, require_strict=True, lineage=lineage, digests=digests)
    if finalist_id is not None and str(finalist_id) != bindings["finalist_id"]:
        raise Refused(f"finalist_id {finalist_id!r} != state.json champion.id {bindings['finalist_id']!r}")
    if seed_id is not None and str(seed_id) != bindings["seed_id"]:
        raise Refused(f"seed_id {seed_id!r} != state.json seed.id {bindings['seed_id']!r}")
    if finalist_artifacts is not None:
        norm_f = _normalize_artifact_pairs(finalist_artifacts)
        if norm_f != bindings["finalist_artifacts"]:
            raise Refused("caller finalist_artifacts do not match RUN/rounds/<champion>/round.json (minus D95-voided nights)")
    if seed_artifacts is not None:
        norm_s = _normalize_artifact_pairs(seed_artifacts)
        if norm_s != bindings["seed_artifacts"]:
            raise Refused("caller seed_artifacts do not match RUN/rounds/<seed>/round.json (minus D95-voided nights)")

    reg = _find_rule_registration(lineage, run, digests)
    rule = run / core.RULE_NAME
    if not rule.is_file() or sha256(rule.read_bytes()) != reg["sha256"]:
        raise Refused(f"{rule} is not the registered rule of this run")
    if rule.stat().st_mtime_ns > reg["ts_ns"] or core.parse_iso(started) < core.parse_iso(reg["ts"]):
        raise Refused("the rule changed after registration, or final started before it was registered")

    held = run / "heldout"
    out = held / "dyn-cells.json"
    marker = run / "vault-dyn-release.json"
    if out.exists():
        raise Refused(f"lineage {lineage}'s dynamics held-out was already released and published ({out})")

    m = _open(lineage, store, digest)
    n_cells = sum(len(c["seeds"]) for c in m["cells"].values())
    tokens_obj = {t: {"scenario": c["scenario"], "seeds": c["seeds"]} for t, c in sorted(m["cells"].items())}
    cells_sha = sha256(canonical(tokens_obj))

    rec = {
        "lineage": lineage,
        "kind": "dynamics-heldout-spend",
        "source_lineage": lineage,
        "consumer_lineage": lineage,
        "ts": iso(now()),
        "run": str(run),
        "rule_sha256": reg["sha256"],
        "final_started": started,
        "finalist_id": bindings["finalist_id"],
        "finalist_artifacts": bindings["finalist_artifacts"],
        "finalist_artifacts_sha256": bindings["finalist_artifacts_sha256"],
        "seed_id": bindings["seed_id"],
        "seed_artifacts": bindings["seed_artifacts"],
        "seed_artifacts_sha256": bindings["seed_artifacts_sha256"],
        "cells_sha256": cells_sha,
        "tokens": len(m["cells"]),
        "reps": int(m["reps"]),
        "cells": n_cells,
        "draw_seed_sha256": digest["draw_seed_sha256"],
        "ciphertext_sha256": digest["ciphertext_sha256"],
        "plaintext_sha256": digest["plaintext_sha256"],
    }

    # Atomic S3 create-only claim (`--if-none-match "*"`); no read-then-put TOCTOU race!
    resumed, active_rec = core.claim_atomic_spend(
        store, release_lock_key(lineage), rec, out, f"lineage {lineage} dynamics held-out"
    )
    if resumed and not _same_binding(active_rec, run, reg, started, bindings, cells_sha):
        raise Refused(f"lineage {lineage}'s dynamics held-out was already released under a different "
                      "run/rule/finalist/seed/cells binding (refusing re-bind or duplicate release)")

    digest_rels = digest.get("releases") or []
    if not digest_rels:
        digest.setdefault("releases", []).append(active_rec)
        core._atomic_write(dp, (json.dumps(digest, indent=2) + "\n").encode())
    elif not _same_binding(digest_rels[-1], run, reg, started, bindings, cells_sha):
        raise Refused(f"lineage {lineage}'s dynamics digest already records a different release binding")

    if not marker.exists():
        fdm = os.open(marker, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            os.write(fdm, (json.dumps(active_rec, indent=2) + "\n").encode())
        finally:
            os.close(fdm)

    # Test-only fault-injection seam for synthetic crash-before-publish verification (None in production)
    if _before_publish_hook is not None:
        _before_publish_hook()

    held.mkdir(mode=0o700, exist_ok=True)
    os.chmod(held, 0o700)
    tmp = held / ".dyn-cells.json.tmp"
    payload = {
        "lineage": lineage,
        "kind": "dynamics-known-heldout",
        "finalist_id": bindings["finalist_id"],
        "finalist_artifacts": bindings["finalist_artifacts"],
        "finalist_artifacts_sha256": bindings["finalist_artifacts_sha256"],
        "seed_id": bindings["seed_id"],
        "seed_artifacts": bindings["seed_artifacts"],
        "seed_artifacts_sha256": bindings["seed_artifacts_sha256"],
        "cells_sha256": cells_sha,
        "reps": int(m["reps"]),
        "tokens": tokens_obj,
    }
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.write(fd, (json.dumps(payload, indent=2) + "\n").encode())
        os.fsync(fd)
    finally:
        os.close(fd)
    os.chmod(tmp, 0o600)
    os.replace(tmp, out)
    return {
        "tokens": len(m["cells"]),
        "reps": int(m["reps"]),
        "cells": n_cells,
        "cells_sha256": cells_sha,
        "path": str(out),
        "resumed": resumed,
        **bindings,
    }


def verify(lineage: str, *, store: Store, digests: core.Digests) -> dict:
    core.check_lineage(lineage)
    dp = digest_path(digests, lineage)
    if not dp.exists():
        raise Refused(f"no dynamics digest for lineage {lineage} ({dp})")
    digest = json.loads(dp.read_text())
    key = blob_key(lineage)
    if store.uri(key) != digest["s3_uri"]:
        raise IntegrityError("digest s3_uri does not match the lineage's dynamics blob location")
    head = store.head(key)
    if head is None:
        raise IntegrityError(f"{digest['s3_uri']} is missing")
    if head.get("ServerSideEncryption") != "aws:kms":
        raise IntegrityError(f"{digest['s3_uri']} is not SSE-KMS encrypted")
    ciphertext, _ = store.get(key)
    if sha256(ciphertext) != digest["ciphertext_sha256"]:
        raise IntegrityError("dynamics ciphertext sha256 differs from the digest")
    if not store.secret_exists(digest["secret_id"]):
        raise IntegrityError(f"secret {digest['secret_id']} is missing")
    if (len(digest["tokens"]) != EXPECTED_STRATA or digest["strata_count"] != EXPECTED_STRATA
            or digest["reps"] != EXPECTED_REPS or digest["n_cells"] != EXPECTED_STRATA * EXPECTED_REPS):
        raise IntegrityError("dynamics digest counts violate exact 3x16 invariant")
    return {
        "tokens": len(digest["tokens"]),
        "reps": int(digest["reps"]),
        "cells": int(digest["n_cells"]),
        "released": len(digest.get("releases") or []),
    }


def recover_local_digest(lineage: str, *, store: Store, digests: core.Digests) -> dict:
    """Fable #7: recover local `lineage-<N>.dyn.json` and `lineage-<N>.dyn-tokens.json` after a mid-draw
    crash between `ledger.burn` / `create_secret` / `store.put` and writing the local digest files.
    Performs ZERO new sampling, ZERO ledger mutations, ZERO S3 writes: reopens the already-sealed blob
    from S3 + Secrets Manager, verifies SSE-KMS, exact 3x16 structure, non-validation offsets, and
    deterministic replay from committed `draw_seed` + `skipped_seeds`, then atomically writes the local
    digest + public tokens files (refusing if local digest already exists)."""
    core.check_lineage(lineage)
    dp = digest_path(digests, lineage)
    tp = tokens_path(digests, lineage)
    if dp.exists():
        raise Refused(f"local dynamics digest already exists ({dp}); nothing to recover")
    key, sid = blob_key(lineage), secret_id(lineage)
    head = store.head(key)
    if head is None:
        raise Refused(f"no sealed dynamics blob at {store.uri(key)} to recover")
    if head.get("ServerSideEncryption") != "aws:kms":
        raise IntegrityError(f"{store.uri(key)} is not SSE-KMS encrypted")
    if not store.secret_exists(sid):
        raise IntegrityError(f"secret {sid} is missing; cannot recover {store.uri(key)}")

    ciphertext, _ = store.get(key)
    plaintext = store.decrypt(store.get_secret(sid), ciphertext)
    m = json.loads(plaintext)
    if m.get("lineage") != lineage or m.get("kind") != "dynamics-known-heldout":
        raise IntegrityError("sealed dynamics blob lineage/kind mismatch")
    scenarios = list(m.get("scenarios") or [])
    reps = int(m.get("reps") or 0)
    if len(scenarios) != EXPECTED_STRATA or reps != EXPECTED_REPS:
        raise IntegrityError("sealed dynamics blob violates exact 3x16 invariant")
    cells = m.get("cells") or {}
    all_seeds = [s for c in cells.values() for s in c["seeds"]]
    if len(cells) != EXPECTED_STRATA or len(all_seeds) != EXPECTED_STRATA * EXPECTED_REPS:
        raise IntegrityError("sealed dynamics cells violate exact 3x16 invariant")
    _check_dyn_seeds(all_seeds)

    # Verify deterministic replay bit-for-bit before trusting recovered blob
    skipped = set(int(s) for s in (m.get("skipped_seeds") or ()))
    r_salt, r_cells, _ = sample_dyn_cells(lineage, scenarios, reps, skipped, skipped, str(m["draw_seed"]))
    if r_salt != m["salt"] or r_cells != cells:
        raise IntegrityError("recovered dynamics blob failed deterministic replay verification")

    # Verify seeds are actually burned in the Vault ledger under `{lineage}-dyn`
    ledger = core.Ledger(store, os.urandom).load()
    burned = ledger.used.get(f"{lineage}-dyn")
    if burned is None or sorted(burned) != sorted(all_seeds):
        raise IntegrityError(
            f"seed ledger entry {lineage}-dyn is missing or does not match recovered sealed seeds"
        )

    toks = sorted(cells)
    drawn_at = str(m["drawn_at"])
    # Preserve any already-recorded S3 release lock (fail-safe if recovered after a partial release)
    existing_lock = _load_vault_release_lock(store, lineage)
    digest = {
        "lineage": lineage,
        "kind": "dynamics-known-heldout",
        "tokens": toks,
        "strata_count": EXPECTED_STRATA,
        "reps": EXPECTED_REPS,
        "n_cells": EXPECTED_STRATA * EXPECTED_REPS,
        "draw_seed_sha256": sha256(str(m["draw_seed"]).encode()),
        "sampler": "sha256-ctr-drbg-v1 (salt + 3x16 seeds deterministically derived from draw_seed)",
        "recovered_from_sealed_blob": True,
        "plaintext_sha256": sha256(plaintext),
        "ciphertext_sha256": sha256(ciphertext),
        "s3_uri": store.uri(key),
        "secret_id": sid,
        "drawn_at": drawn_at,
        "cipher": "openssl enc -aes-256-cbc -pbkdf2 -iter 200000 -md sha256 -salt",
        "releases": [existing_lock] if existing_lock else [],
    }
    core._atomic_write(dp, (json.dumps(digest, indent=2) + "\n").encode())
    core._atomic_write(tp, (json.dumps({"lineage": lineage, "kind": "dynamics-known-heldout",
                                         "reps": EXPECTED_REPS, "strata_count": EXPECTED_STRATA,
                                         "n_cells": EXPECTED_STRATA * EXPECTED_REPS, "tokens": toks},
                                        indent=2) + "\n").encode())
    return {
        "recovered": True,
        "tokens": len(toks),
        "reps": EXPECTED_REPS,
        "cells": EXPECTED_STRATA * EXPECTED_REPS,
        "draw_seed_sha256": digest["draw_seed_sha256"],
        "plaintext_sha256": digest["plaintext_sha256"],
        "ciphertext_sha256": digest["ciphertext_sha256"],
    }


def required_vault_policy_targets(source_lineage: str, target_lineage: str, *,
                                  bucket: str | None = None,
                                  region: str | None = None,
                                  account_id: str = "*") -> list[dict]:
    """Fable #8: enumerate the exact 5 new Vault S3 keys & Secrets Manager names required for L14+
    (read-only policy inspection descriptor; performs ZERO AWS writes and reads ZERO secret values)."""
    from .store import BUCKET as STORE_BUCKET, REGION as STORE_REGION  # noqa: PLC0415
    bkt = bucket or STORE_BUCKET
    reg = region or STORE_REGION
    return [
        {
            "kind": "s3",
            "key": core.spend_key(source_lineage),
            "arn": f"arn:aws:s3:::{bkt}/{core.spend_key(source_lineage)}",
            "actions": ["s3:GetObject", "s3:PutObject"],
        },
        {
            "kind": "s3",
            "key": f"{PREFIX}/lineage-{source_lineage}/firsttime.spend.json",
            "arn": f"arn:aws:s3:::{bkt}/{PREFIX}/lineage-{source_lineage}/firsttime.spend.json",
            "actions": ["s3:GetObject", "s3:PutObject"],
        },
        {
            "kind": "s3",
            "key": release_lock_key(target_lineage),
            "arn": f"arn:aws:s3:::{bkt}/{release_lock_key(target_lineage)}",
            "actions": ["s3:GetObject", "s3:PutObject"],
        },
        {
            "kind": "s3",
            "key": blob_key(target_lineage),
            "arn": f"arn:aws:s3:::{bkt}/{blob_key(target_lineage)}",
            "actions": ["s3:GetObject", "s3:PutObject"],
        },
        {
            "kind": "secretsmanager",
            "secret_id": secret_id(target_lineage),
            "arn": f"arn:aws:secretsmanager:{reg}:{account_id}:secret:{secret_id(target_lineage)}-*",
            "actions": ["secretsmanager:CreateSecret", "secretsmanager:DescribeSecret", "secretsmanager:GetSecretValue"],
        },
    ]


def _iam_wildcard_match(pattern: str, value: str) -> bool:
    """Exact AWS IAM wildcard matching (`*` and `?`) for read-only local policy evaluation."""
    import fnmatch  # noqa: PLC0415
    return fnmatch.fnmatchcase(value, pattern)


def check_iam_policy_document_readonly(
    policy_doc: dict,
    source_lineage: str = "13",
    target_lineage: str = "14",
    *,
    bucket: str | None = None,
    region: str | None = None,
    account_id: str = "000000000000",
) -> dict:
    """Fable #8: purely read-only evaluation of an IAM policy JSON document against the 5 new L14 Vault
    object & secret names. ZERO AWS writes, ZERO new grants, NEVER reads any secret value.
    Evaluates Allow + explicit Deny statements per AWS IAM semantics (explicit Deny overrides Allow)."""
    stmts = policy_doc.get("Statement") if isinstance(policy_doc, dict) else None
    if isinstance(stmts, dict):
        stmts = [stmts]
    if not isinstance(stmts, list) or not stmts:
        raise Refused("IAM policy document has no Statement list")

    def _as_list(v) -> list[str]:
        if isinstance(v, str):
            return [v]
        if isinstance(v, list):
            return [str(x) for x in v]
        return []

    targets = required_vault_policy_targets(source_lineage, target_lineage, bucket=bucket,
                                            region=region, account_id=account_id)
    results: list[dict] = []
    all_ok = True
    for t in targets:
        action_status: dict[str, str] = {}
        for act in t["actions"]:
            allowed = False
            denied = False
            for st in stmts:
                eff = str(st.get("Effect") or "")
                acts = _as_list(st.get("Action"))
                res = _as_list(st.get("Resource"))
                if not any(_iam_wildcard_match(a, act) for a in acts):
                    continue
                if not any(_iam_wildcard_match(r, t["arn"]) for r in res):
                    continue
                if eff == "Deny":
                    denied = True
                elif eff == "Allow":
                    allowed = True
            decision = "denied" if denied else ("allowed" if allowed else "implicit_deny")
            action_status[act] = decision
            if decision != "allowed":
                all_ok = False
        results.append({
            "kind": t["kind"],
            "name": t.get("key") or t.get("secret_id"),
            "arn": t["arn"],
            "actions": action_status,
            "ok": all(v == "allowed" for v in action_status.values()),
        })
    return {
        "mode": "readonly-policy-document-inspection",
        "source_lineage": source_lineage,
        "target_lineage": target_lineage,
        "targets_checked": len(results),
        "all_allowed": all_ok,
        "results": results,
    }
