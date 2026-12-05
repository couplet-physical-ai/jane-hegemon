"""Draw, seal, register the adoption rule, release once, verify.

What lands in the repo (`vault/digests/`): the digest (tokens, counts, hashes, where the blob is),
the token list for the pack, the rule registrations, the release log and a call log. Never a seed,
a salt, a key or which scenario a token stands for. Seeds exist in clear only in this process's
memory and, after a successful `release`, in `RUN/heldout/cells.json` (mode 600, dir 700).
"""
from __future__ import annotations

import datetime as dt
import getpass
import hashlib
import json
import os
import re
import socket
from pathlib import Path
from typing import Callable

from .store import (LEDGER_KEY, LEDGER_SECRET, PREFIX, SECRET_PREFIX, AwsError, IntegrityError, Refused,
                    Store, VaultError)

SEED_LO, SEED_HI = 970000, 979999                       # held-out block (pack/CONTRACT.md)
FORBIDDEN = [(900000, 929999), (930000, 930999), (950000, 959999),   # bake-off, Jane validation, proof
             (940000, 940999), (960000, 961999)]                        # our train, dev, guard
TASK = "P4a"
CONDS_V1 = {"nudge_ball", "nudge_boat", "pose_far", "distractors_near", "light_change", "camera_noise",
            "camera_dropout", "different_ball", "friction_low", "cart_offset", "obstacle_mid_reach"}
CONDS_V2 = {"camera_dropouts", "cart_parked_badly", "hand_block_path", "hand_steal_relocate", "light_flicker",
            "missing_object", "pose_far", "stall_long", "stall_short"}
PROFILES = {"reg", "hard"}
LINEAGE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]{0,31}$")
RULE_NAME = "ADOPTION-RULE.md"
DEFAULT_DIGESTS = Path(__file__).resolve().parent / "digests"

Rand = Callable[[int], bytes]


# ---------------------------------------------------------------- small helpers

def now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def iso(t: dt.datetime) -> str:
    return t.astimezone(dt.timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


def ns_to_iso(ns: int) -> str:
    return iso(dt.datetime.fromtimestamp(ns / 1e9, dt.timezone.utc))


def parse_iso(s: str) -> dt.datetime:
    t = dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
    return t if t.tzinfo else t.replace(tzinfo=dt.timezone.utc)


def canonical(obj) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()


def sha256(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def check_lineage(lineage: str) -> str:
    if not LINEAGE_RE.match(lineage or ""):
        raise Refused(f"bad lineage id {lineage!r} (letters, digits, '-', <= 32 chars)")
    return lineage


def secret_id(lineage: str) -> str:
    return f"{SECRET_PREFIX}/lineage-{lineage}"


def blob_key(lineage: str) -> str:
    return f"{PREFIX}/lineage-{lineage}/heldout.enc"


def spend_key(lineage: str) -> str:
    """Authority-level single-consumption S3 spend object for static held-out (Astra Custody + Fable #8).
    Tied to the source commitment lineage (`lineage-<source>/heldout.spend.json`), claimed atomically via
    S3 create-only `--if-none-match "*"` by BOTH plain `release --lineage N` AND by-reference
    `release --lineage N --rule-lineage M` without ever modifying `heldout.enc`, secrets, or L13 digests."""
    return f"{PREFIX}/lineage-{lineage}/heldout.spend.json"


def _resolve_optional_bindings(run: Path, require: bool = False) -> dict:
    """Resolve real finalist & seed ordered artifact sets from `state.json` + `round.json` minus D95 voids.
    When `require=True` (by-reference L14+ custody or when rounds/ exist), fails closed on missing bindings.
    When `require=False` (legacy minimal tests without champion/seed rounds), returns None fields cleanly."""
    from . import dynheld as dynv  # noqa: PLC0415
    state = _state(run)
    has_ids = isinstance(state.get("champion"), dict) and state["champion"].get("id") and isinstance(state.get("seed"), dict) and state["seed"].get("id")
    if not has_ids:
        if require:
            raise Refused(f"{run / 'state.json'}: missing champion.id / seed.id for artifact-set binding")
        return {
            "finalist_id": None, "finalist_artifacts": None, "finalist_artifacts_sha256": None,
            "seed_id": None, "seed_artifacts": None, "seed_artifacts_sha256": None,
        }
    return dynv.resolve_run_bindings(run)


def _spend_matches(existing: dict, candidate: dict) -> bool:
    """Exact byte-for-byte binding check for crash-resume after atomic spend-object creation."""
    keys = (
        "source_lineage", "consumer_lineage", "run", "rule_sha256", "final_started",
        "finalist_id", "finalist_artifacts", "finalist_artifacts_sha256",
        "seed_id", "seed_artifacts", "seed_artifacts_sha256",
        "cells_sha256", "ciphertext_sha256", "plaintext_sha256",
    )
    return all(existing.get(k) == candidate.get(k) for k in keys)


def claim_atomic_spend(
    store: Store,
    key: str,
    spend_record: dict,
    local_out: Path,
    what: str,
) -> tuple[bool, dict]:
    """Atomically claim `key` in S3 via `store.put(key, body, if_match=None)` (`--if-none-match "*"`).
    If `PreconditionFailed` is raised, fetches the authoritative existing spend object and allows in-flight
    crash-resume ONLY when `local_out` does NOT yet exist AND every bound field matches byte-for-byte.
    Otherwise FAILS CLOSED (Refused)."""
    body = (json.dumps(spend_record, sort_keys=True, indent=2) + "\n").encode()
    try:
        store.put(key, body, if_match=None)
        return False, spend_record
    except AwsError as e:
        if e.code != "PreconditionFailed":
            raise
    if local_out.exists():
        raise Refused(f"{what} was already spent and published ({local_out}); single-consumption enforced")
    raw, _ = store.get(key)
    try:
        existing = json.loads(raw.decode())
    except (UnicodeDecodeError, ValueError) as e:
        raise IntegrityError(f"unreadable authority spend record {key}: {e}") from e
    if not _spend_matches(existing, spend_record):
        raise Refused(
            f"{what} was already spent at Vault authority ({key}) under consumer lineage "
            f"{existing.get('consumer_lineage')!r} / run {existing.get('run')!r}; refusing second consumption"
        )
    return True, existing


def check_scenario(s: str) -> str:
    parts = s.split("/")
    if len(parts) != 3 or parts[0] != TASK:
        raise Refused(f"bad scenario {s!r}: expected {TASK}/<cond>/<profile>")
    cond, profile = parts[1], parts[2]
    if profile not in PROFILES:
        raise Refused(f"bad scenario {s!r}: profile must be one of {sorted(PROFILES)}")
    ok = cond == "nominal" or (cond.startswith("v1:") and cond[3:] in CONDS_V1) or \
        (cond.startswith("v2:") and cond[3:] in CONDS_V2)
    if not ok:
        raise Refused(f"bad scenario {s!r}: <cond> must be nominal, v1:<E1 v1 cond> or v2:<E1 v2 cond>")
    return s


def read_scenarios(path: str | Path) -> list[str]:
    text = Path(path).read_text()
    if text.lstrip().startswith("["):
        items = json.loads(text)
    else:
        items = [ln.split("#", 1)[0].strip() for ln in text.splitlines()]
    items = [str(i).strip() for i in items if str(i).strip()]
    if not items:
        raise Refused(f"{path}: no scenarios")
    if len(set(items)) != len(items):
        raise Refused(f"{path}: duplicate scenarios")
    return [check_scenario(i) for i in items]


def draw_seed(rand: Rand, taken: set[int]) -> int:
    span = SEED_HI - SEED_LO + 1
    limit = (1 << 32) - ((1 << 32) % span)            # rejection sampling: no modulo bias
    for _ in range(100000):
        x = int.from_bytes(rand(4), "big")
        if x >= limit:
            continue
        seed = SEED_LO + x % span
        if seed not in taken:
            return seed
    raise Refused("could not draw an unused seed")


def make_token(lineage: str, salt: str, scenario: str) -> str:
    return f"H{lineage}-{sha256(f'{salt}|{scenario}'.encode())[:8]}"


def plan(lineage: str, scenarios: list[str], reps: int, used: set[int], rand: Rand, drawn_at: str) -> dict:
    """The sealed mapping (pure). Tokens depend only on (salt, scenario); seeds only on `rand`."""
    span = SEED_HI - SEED_LO + 1
    need = len(scenarios) * reps
    if need > span - len(used):
        raise Refused(f"held-out block exhausted: need {need}, {span - len(used)} unused seeds left")
    for _ in range(8):
        salt = rand(16).hex()
        tokens = [make_token(lineage, salt, s) for s in scenarios]
        if len(set(tokens)) == len(tokens):
            break
    else:
        raise Refused("token collision persisted across salts")
    taken = set(used)
    cells = {}
    for tok, scen in zip(tokens, scenarios):
        seeds = []
        for _ in range(reps):
            s = draw_seed(rand, taken)
            taken.add(s)
            seeds.append(s)
        cells[tok] = {"scenario": scen, "seeds": seeds}
    return {"v": 1, "lineage": lineage, "salt": salt, "reps": reps, "drawn_at": drawn_at, "cells": cells}


def check_seeds(seeds) -> None:
    for s in seeds:
        if not (SEED_LO <= s <= SEED_HI) or any(lo <= s <= hi for lo, hi in FORBIDDEN):
            raise IntegrityError("a drawn seed is outside the held-out block")


# ---------------------------------------------------------------- digest files

class Digests:
    def __init__(self, root: str | Path | None = None):
        self.root = Path(root) if root else DEFAULT_DIGESTS

    def path(self, lineage: str) -> Path:
        return self.root / f"lineage-{lineage}.json"

    def ref_path(self, lineage: str) -> Path:
        return self.root / f"lineage-{lineage}.ref.json"

    def tokens_path(self, lineage: str) -> Path:
        return self.root / f"lineage-{lineage}.tokens.json"

    def log_path(self, lineage: str) -> Path:
        return self.root / f"lineage-{lineage}.log.jsonl"

    def load(self, lineage: str) -> dict:
        p = self.path(lineage)
        if not p.exists():
            raise Refused(f"no digest for lineage {lineage} ({p}); draw it first")
        return json.loads(p.read_text())

    def save(self, lineage: str, digest: dict) -> None:
        _atomic_write(self.path(lineage), (json.dumps(digest, indent=2, sort_keys=False) + "\n").encode())

    def log(self, lineage: str, entry: dict) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        try:
            user = getpass.getuser()
        except Exception:  # noqa: BLE001 - containers without a passwd entry
            user = str(os.getuid())
        line = json.dumps({"ts": iso(now()), "user": user, "host": socket.gethostname(), **entry},
                          sort_keys=True)
        with open(self.log_path(lineage), "a") as f:
            f.write(line + "\n")


def _atomic_write(path: Path, data: bytes, mode: int = 0o644) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp{os.getpid()}")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    try:
        os.write(fd, data)
        os.fsync(fd)
    finally:
        os.close(fd)
    os.replace(tmp, path)


# ---------------------------------------------------------------- the seed ledger (sealed)

class Ledger:
    """Every seed ever drawn, by lineage, encrypted in S3 under its own Secrets Manager key."""

    def __init__(self, store: Store, rand: Rand):
        self.store, self.rand = store, rand
        self.key: str | None = None
        self.etag: str | None = None
        self.used: dict[str, list[int]] = {}

    def load(self) -> "Ledger":
        if self.store.secret_exists(LEDGER_SECRET):
            self.key = self.store.get_secret(LEDGER_SECRET)
        if self.store.head(LEDGER_KEY) is not None:
            if not self.key:
                raise IntegrityError("seed ledger exists in S3 but its key is missing; refusing to draw")
            body, self.etag = self.store.get(LEDGER_KEY)
            self.used = json.loads(self.store.decrypt(self.key, body))["used"]
        return self

    def all_seeds(self) -> set[int]:
        return {s for seeds in self.used.values() for s in seeds}

    def burn(self, lineage: str, seeds: list[int], at: str) -> None:
        if lineage in self.used:
            raise Refused(f"lineage {lineage} already drew seeds (seed ledger)")
        if self.key is None:
            key = self.rand(32).hex()
            self.store.create_secret(LEDGER_SECRET, key, "jane-hegemon vault: key of the used held-out seed ledger")
            self.key = key
        self.used[lineage] = sorted(seeds)
        body = self.store.encrypt(self.key, canonical({"v": 1, "updated_at": at, "used": self.used}))
        try:
            self.store.put(LEDGER_KEY, body, if_match=self.etag)
        except AwsError as e:
            if e.code == "PreconditionFailed":
                raise Refused("seed ledger changed under us (a concurrent draw); retry") from e
            raise


# ---------------------------------------------------------------- commands

def read_seed_list(path: str | Path) -> set[int]:
    """A seed-list file: a JSON list of ints, or an object with `union` / `seeds` (stage/seedcheck.py's files)."""
    p = Path(path)
    try:
        obj = json.loads(p.read_text())
    except (OSError, ValueError) as e:
        raise Refused(f"{p}: not a readable JSON seed list ({e})") from e
    if isinstance(obj, dict):
        obj = obj.get("union", obj.get("seeds"))
    if not isinstance(obj, list) or not all(isinstance(x, int) and not isinstance(x, bool) for x in obj):
        raise Refused(f"{p}: want a JSON list of integer seeds (or an object with `union` / `seeds`)")
    return set(obj)


def draw(lineage: str, scenarios: list[str], reps: int, *, store: Store, digests: Digests,
         rand: Rand = os.urandom, avoid: set[int] | None = None) -> dict:
    """`avoid` (D40, lineage 3+ via scripts/freeze.sh): seeds used anywhere outside the Vault (stage/seedcheck.py's
    union + the lineage's own dev/guard); the draw treats those inside the held-out block as taken, so the held-out set
    can never collide with a seed a run dir already used. Only the count is logged."""
    check_lineage(lineage)
    if not 1 <= reps <= 20:
        raise Refused("reps must be 1..20")
    for s in scenarios:
        check_scenario(s)
    if len(set(scenarios)) != len(scenarios):
        raise Refused("duplicate scenarios")
    for p in (digests.path(lineage), digests.tokens_path(lineage)):
        if p.exists():
            raise Refused(f"lineage {lineage} is already drawn ({p}); a lineage is drawn once")
    sid, key = secret_id(lineage), blob_key(lineage)
    if store.secret_exists(sid):
        raise Refused(f"secret {sid} already exists; a lineage is drawn once")
    if store.head(key) is not None:
        raise Refused(f"{store.uri(key)} already exists; a lineage is drawn once")
    ledger = Ledger(store, rand).load()
    if lineage in ledger.used:
        raise Refused(f"lineage {lineage} already drew seeds (seed ledger)")

    drawn_at = iso(now())
    taken = ledger.all_seeds() | {s for s in (avoid or ()) if SEED_LO <= s <= SEED_HI}
    mapping = plan(lineage, scenarios, reps, taken, rand, drawn_at)
    seeds = [s for c in mapping["cells"].values() for s in c["seeds"]]
    check_seeds(seeds)
    plaintext = canonical(mapping)

    ledger.burn(lineage, seeds, drawn_at)                       # burn first: never reused, even on a crash
    blob_key_hex = rand(32).hex()
    store.create_secret(sid, blob_key_hex, f"jane-hegemon vault: held-out key, lineage {lineage}")
    ciphertext = store.encrypt(blob_key_hex, plaintext)
    if store.decrypt(blob_key_hex, ciphertext) != plaintext:
        raise IntegrityError("round-trip decrypt mismatch")
    store.put(key, ciphertext)
    head = store.head(key) or {}
    if head.get("ServerSideEncryption") != "aws:kms":
        raise IntegrityError(f"{store.uri(key)} is not SSE-KMS encrypted")

    tokens = sorted(mapping["cells"])
    digest = {
        "lineage": lineage,
        "tokens": tokens,
        "reps": reps,
        "n_cells": len(tokens) * reps,
        "scenario_count": len(tokens),
        "plaintext_sha256": sha256(plaintext),
        "ciphertext_sha256": sha256(ciphertext),
        "s3_uri": store.uri(key),
        "secret_id": sid,
        "drawn_at": drawn_at,
        "cipher": "openssl enc -aes-256-cbc -pbkdf2 -iter 200000 -md sha256 -salt",
        "rule_registrations": [],
        "releases": [],
    }
    digests.save(lineage, digest)
    _atomic_write(digests.tokens_path(lineage),
                  (json.dumps({"lineage": lineage, "reps": reps, "tokens": tokens}, indent=2) + "\n").encode())
    return {"tokens": len(tokens), "reps": reps, "cells": digest["n_cells"],
            "avoided": len({s for s in (avoid or ()) if SEED_LO <= s <= SEED_HI})}


def check_overlap(lineage: str, against: set[int], *, store: Store, scope: str = "lineage") -> dict:
    """Compare sealed seeds with `against` inside the Vault; return counts only, never a seed (D40, scripts/freeze.sh).
    scope "lineage": this lineage's drawn held-out seeds (its draw must exist). scope "ledger": every seed any lineage
    ever drew (e.g. against a new lineage's dev/guard seeds before its draw). Raises Refused on an overlap."""
    check_lineage(lineage)
    if scope not in ("lineage", "ledger"):
        raise Refused(f"scope {scope!r}: want lineage | ledger")
    ledger = Ledger(store, os.urandom).load()
    if scope == "lineage":
        if lineage not in ledger.used:
            raise Refused(f"lineage {lineage} has not drawn (no seeds in the ledger); draw first")
        sealed = set(ledger.used[lineage])
    else:
        sealed = ledger.all_seeds()
    hit = len(sealed & set(against))
    res = {"scope": scope, "sealed": len(sealed), "against": len(set(against)), "overlap": hit}
    if hit:
        raise Refused(f"overlap: {hit} of {len(sealed)} sealed seeds ({scope}) are in the against set "
                      f"({len(set(against))} seeds): FAIL")
    return res


def _state(run: Path) -> dict:
    p = run / "state.json"
    if not p.exists():
        raise Refused(f"{p} does not exist (not a hegemon run dir)")
    try:
        return json.loads(p.read_text())
    except json.JSONDecodeError as e:
        raise Refused(f"{p} is not valid JSON") from e


def register_rule(lineage: str, rule: str | Path, *, digests: Digests) -> dict:
    check_lineage(lineage)
    rule = Path(rule).resolve()
    if rule.name != RULE_NAME:
        raise Refused(f"the rule file must be RUN/{RULE_NAME}")
    run = rule.parent
    if not rule.is_file():
        raise Refused(f"{rule} does not exist")
    if (run / "final.json").exists():
        raise Refused(f"{run / 'final.json'} exists: the final already ran; a rule registered now is not pre-registered")
    state = _state(run) if (run / "state.json").exists() else {}
    if state.get("finalStarted"):
        raise Refused(f"final already started ({state['finalStarted']}); the rule must be registered before final")
    digest = digests.load(lineage)
    if digest.get("releases"):
        raise Refused(f"lineage {lineage} was already released")
    data = rule.read_bytes()
    if b"(TEMPLATE)" in data.split(b"\n", 1)[0]:
        raise Refused(f"{rule} is still the template; fill it in first")
    st = rule.stat()
    t = now()
    reg = {
        "sha256": sha256(data),
        "mtime": ns_to_iso(st.st_mtime_ns),
        "mtime_ns": st.st_mtime_ns,
        "ts": iso(t),
        "ts_ns": int(t.timestamp() * 1e9),
        "run": str(run),
    }
    if reg["mtime_ns"] > reg["ts_ns"]:
        raise Refused(f"{rule} mtime is in the future")
    digest.setdefault("rule_registrations", []).append(reg)
    digests.save(lineage, digest)
    return reg


def init_ref(lineage: str, from_lineage: str, *, digests: Digests, include_first_time: bool = True) -> dict:
    """R2-AS1 rev 2: create `lineage-<lineage>.ref.json` referencing `from_lineage`'s unopened static (& optional
    first-time) Vault commitments by opaque digest WITHOUT mutating `lineage-<from_lineage>.json`,
    `lineage-<from_lineage>.ft.json`, S3 blobs, secrets, or ACLs."""
    check_lineage(lineage)
    check_lineage(from_lineage)
    if lineage == from_lineage:
        raise Refused("ref-init requires lineage != from_lineage")
    rp = digests.ref_path(lineage)
    if rp.exists():
        raise Refused(f"{rp} already exists")
    src = digests.load(from_lineage)
    if src.get("releases"):
        raise Refused(f"referenced lineage {from_lineage} static held-out was already released")
    rec: dict = {
        "lineage": lineage,
        "kind": "static-custody-ref",
        "from_lineage": from_lineage,
        "created_at": iso(now()),
        "static": {
            "digest_file": f"lineage-{from_lineage}.json",
            "tokens_file": f"lineage-{from_lineage}.tokens.json",
            "ciphertext_sha256": src["ciphertext_sha256"],
            "plaintext_sha256": src["plaintext_sha256"],
            "s3_uri": src["s3_uri"],
            "secret_id": src["secret_id"],
            "tokens": len(src["tokens"]),
            "reps": src["reps"],
            "n_cells": src["n_cells"],
        },
        "rule_registrations": [],
        "static_releases": [],
        "ft_releases": [],
    }
    if include_first_time:
        ft_p = digests.root / f"lineage-{from_lineage}.ft.json"
        if not ft_p.is_file():
            raise Refused(f"missing referenced first-time digest {ft_p}")
        ft_d = json.loads(ft_p.read_text())
        if ft_d.get("releases"):
            raise Refused(f"referenced lineage {from_lineage} first-time held-out was already released")
        rec["first_time"] = {
            "digest_file": f"lineage-{from_lineage}.ft.json",
            "tokens_file": f"lineage-{from_lineage}.ft-tokens.json",
            "ciphertext_sha256": ft_d["ciphertext_sha256"],
            "plaintext_sha256": ft_d["plaintext_sha256"],
            "s3_uri": ft_d["s3_uri"],
            "secret_id": ft_d["secret_id"],
            "tokens": len(ft_d["tokens"]),
            "reps": ft_d["reps"],
            "n_cells": ft_d["n_cells"],
        }
    _atomic_write(rp, (json.dumps(rec, indent=2) + "\n").encode())
    return rec


def register_rule_ref(lineage: str, rule: str | Path, *, digests: Digests) -> dict:
    """R2-AS1 rev 2: register `RUN/ADOPTION-RULE.md` on `lineage-<lineage>.ref.json` so the referenced earlier
    lineage's digest (`lineage-13.json`) is NEVER mutated."""
    check_lineage(lineage)
    rule = Path(rule).resolve()
    if rule.name != RULE_NAME:
        raise Refused(f"the rule file must be RUN/{RULE_NAME}")
    run = rule.parent
    if not rule.is_file():
        raise Refused(f"{rule} does not exist")
    if (run / "final.json").exists():
        raise Refused(f"{run / 'final.json'} exists: the final already ran; a rule registered now is not pre-registered")
    state = _state(run) if (run / "state.json").exists() else {}
    if state.get("finalStarted"):
        raise Refused(f"final already started ({state['finalStarted']}); the rule must be registered before final")
    rp = digests.ref_path(lineage)
    if not rp.is_file():
        raise Refused(f"no custody reference {rp}; run ref-init first")
    ref = json.loads(rp.read_text())
    if ref.get("static_releases") or ref.get("ft_releases"):
        raise Refused(f"lineage {lineage} referenced held-out was already released")
    data = rule.read_bytes()
    if b"(TEMPLATE)" in data.split(b"\n", 1)[0]:
        raise Refused(f"{rule} is still the template; fill it in first")
    st = rule.stat()
    t = now()
    reg = {
        "sha256": sha256(data),
        "mtime": ns_to_iso(st.st_mtime_ns),
        "mtime_ns": st.st_mtime_ns,
        "ts": iso(t),
        "ts_ns": int(t.timestamp() * 1e9),
        "run": str(run),
    }
    if reg["mtime_ns"] > reg["ts_ns"]:
        raise Refused(f"{rule} mtime is in the future")
    ref.setdefault("rule_registrations", []).append(reg)
    _atomic_write(rp, (json.dumps(ref, indent=2) + "\n").encode())
    return reg


def _recorded_release_matches(existing: dict, run: Path, reg: dict, started: str,
                              bindings: dict, cells_sha: str, ciphertext_sha: str) -> bool:
    """Exact binding match for a previously recorded local release entry during late-crash resume (Fable #5)."""
    return (
        existing.get("run") == str(run)
        and existing.get("rule_sha256") == reg["sha256"]
        and existing.get("final_started") == started
        and existing.get("finalist_id") == bindings["finalist_id"]
        and existing.get("finalist_artifacts_sha256") == bindings["finalist_artifacts_sha256"]
        and existing.get("seed_id") == bindings["seed_id"]
        and existing.get("seed_artifacts_sha256") == bindings["seed_artifacts_sha256"]
        and existing.get("cells_sha256") == cells_sha
        and existing.get("ciphertext_sha256") == ciphertext_sha
    )


def release(lineage: str, run: str | Path, *, store: Store, digests: Digests,
            rule_lineage: str | None = None, _before_publish_hook=None,
            _after_ref_write_hook=None) -> dict:
    """Release sealed static held-out cells once inside a started final.
    BOTH plain `release --lineage N` AND by-reference `release --lineage N --rule-lineage M` atomically claim
    the EXACT SAME authority-level S3 spend object (`{PREFIX}/lineage-{lineage}/heldout.spend.json`) via
    create-only `--if-none-match "*"` BEFORE writing any local cells.
    When `rule_lineage` is provided (R2-AS1 rev 2 custody-by-reference, e.g. lineage='13', rule_lineage='14'),
    verifies the referenced lineage's unopened digest & S3 blob READ-ONLY, authenticates against
    `lineage-<rule_lineage>.ref.json`'s rule registration, and records the release on
    `lineage-<rule_lineage>.ref.json` + `RUN/vault-release.json` WITHOUT mutating `lineage-<lineage>.json`,
    `heldout.enc`, secrets, or ACLs.
    Late-crash resume (Fable #5): if a prior attempt crashed AFTER writing the spend record, marker, or
    `ref_doc["static_releases"]` / `digest["releases"]` and BEFORE atomically publishing `RUN/heldout/cells.json`,
    re-running `release` with the EXACT same spend binding completes the publish cleanly; any mismatch FAILS CLOSED."""
    check_lineage(lineage)
    run = Path(run).resolve()
    digest = digests.load(lineage)
    state = _state(run)
    started = state.get("finalStarted")
    if not started:
        raise Refused("state.json has no finalStarted: held-out is released only inside final")
    if (run / "final.json").exists():
        raise Refused(f"{run / 'final.json'} exists: this lineage's final already finished")
    held = run / "heldout"
    out = held / "cells.json"
    marker = run / "vault-release.json"
    if out.exists():
        raise Refused(f"lineage {lineage} was already released ({out} exists; held-out is touched once)")
    has_spend = store.head(spend_key(lineage)) is not None
    if digest.get("releases") and not has_spend:
        raise Refused(f"lineage {lineage} was already released (held-out is touched once)")
    if marker.exists() and not has_spend:
        raise Refused(f"lineage {lineage} was already released ({marker} exists without resumable spend record)")

    consumer_lineage = rule_lineage if (rule_lineage and rule_lineage != lineage) else lineage
    ref_doc = None
    ref_p = None
    if rule_lineage and rule_lineage != lineage:
        check_lineage(rule_lineage)
        ref_p = digests.ref_path(rule_lineage)
        if not ref_p.is_file():
            raise Refused(f"no custody reference {ref_p} for rule_lineage {rule_lineage}")
        ref_doc = json.loads(ref_p.read_text())
        if ref_doc.get("from_lineage") != lineage:
            raise Refused(f"{ref_p} references lineage {ref_doc.get('from_lineage')}, not {lineage}")
        if ref_doc.get("static_releases") and not has_spend:
            raise Refused(f"referenced static held-out for lineage {rule_lineage} (from {lineage}) was already released")
        st_pin = ref_doc.get("static") or {}
        if (st_pin.get("ciphertext_sha256") != digest["ciphertext_sha256"]
                or st_pin.get("plaintext_sha256") != digest["plaintext_sha256"]):
            raise IntegrityError(f"referenced lineage {lineage} static digest no longer matches pinned ref hashes")
        regs = ref_doc.get("rule_registrations") or []
    else:
        regs = digest.get("rule_registrations") or []
    if not regs:
        raise Refused(f"no {RULE_NAME} registered for lineage {rule_lineage or lineage}")
    reg = regs[-1]
    rule = run / RULE_NAME
    if not rule.is_file():
        raise Refused(f"{rule} does not exist")
    if reg.get("run") != str(run):
        raise Refused(f"the registered rule belongs to run {reg.get('run')}, not {run}")
    if sha256(rule.read_bytes()) != reg["sha256"]:
        raise Refused(f"{rule} changed since it was registered (sha256 differs)")
    if rule.stat().st_mtime_ns > reg["ts_ns"]:
        raise Refused(f"{rule} was modified after it was registered (mtime after the registration time)")
    if parse_iso(started) < parse_iso(reg["ts"]):
        raise Refused("final started before the rule was registered")

    bindings = _resolve_optional_bindings(run, require=(ref_doc is not None))

    # Fetch and open in memory; nothing is spent or recorded until the blob checks out.
    key = blob_key(lineage)
    if store.uri(key) != digest["s3_uri"]:
        raise IntegrityError("digest s3_uri does not match the lineage's blob location")
    ciphertext, _ = store.get(key)
    if sha256(ciphertext) != digest["ciphertext_sha256"]:
        raise IntegrityError("ciphertext sha256 differs from the digest")
    plaintext = store.decrypt(store.get_secret(digest["secret_id"]), ciphertext)
    if sha256(plaintext) != digest["plaintext_sha256"]:
        raise IntegrityError("plaintext sha256 differs from the digest")
    mapping = json.loads(plaintext)
    cells = mapping["cells"]
    if mapping.get("lineage") != lineage or sorted(cells) != sorted(digest["tokens"]):
        raise IntegrityError("sealed mapping does not match the digest's lineage/tokens")
    check_seeds([s for c in cells.values() for s in c["seeds"]])
    n_cells = sum(len(c["seeds"]) for c in cells.values())

    cells_obj = {t: {"scenario": c["scenario"], "seeds": c["seeds"]} for t, c in sorted(cells.items())}
    cells_sha = sha256(canonical(cells_obj))
    spend_rec = {
        "kind": "static-heldout-spend",
        "source_lineage": lineage,
        "consumer_lineage": consumer_lineage,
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
        "ciphertext_sha256": digest["ciphertext_sha256"],
        "plaintext_sha256": digest["plaintext_sha256"],
        "tokens": len(cells),
        "cells": n_cells,
        "ts": iso(now()),
    }
    # Atomic S3 create-only claim BEFORE writing any local cells!
    resumed, active_spend = claim_atomic_spend(
        store, spend_key(lineage), spend_rec, out, f"lineage {lineage} static held-out"
    )

    # Fable #5: verify any already-recorded local release entry matches the exact spend binding
    if ref_doc is not None and ref_doc.get("static_releases"):
        if not _recorded_release_matches(ref_doc["static_releases"][-1], run, reg, started,
                                         bindings, cells_sha, digest["ciphertext_sha256"]):
            raise Refused(f"referenced static held-out for lineage {rule_lineage} (from {lineage}) "
                          "already records a different release binding")
    if digest.get("releases"):
        if not _recorded_release_matches(digest["releases"][-1], run, reg, started,
                                         bindings, cells_sha, digest["ciphertext_sha256"]):
            raise Refused(f"lineage {lineage} static digest already records a different release binding")
    if marker.exists():
        mrec = json.loads(marker.read_text())
        if not _recorded_release_matches(mrec, run, reg, started, bindings, cells_sha, digest["ciphertext_sha256"]):
            raise Refused(f"{marker} already records a different release binding")

    if _before_publish_hook is not None:
        _before_publish_hook()

    held.mkdir(mode=0o700, exist_ok=True)
    os.chmod(held, 0o700)
    tmp = held / ".cells.json.tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.write(fd, (json.dumps(cells_obj, indent=2) + "\n").encode())
        os.fsync(fd)
    finally:
        os.close(fd)
    os.chmod(tmp, 0o600)

    rec = {"ts": active_spend.get("ts", iso(now())), "run": str(run), "rule_sha256": reg["sha256"],
           "final_started": started, "tokens": len(cells), "cells": n_cells,
           "ciphertext_sha256": digest["ciphertext_sha256"], "cells_sha256": cells_sha,
           "finalist_id": bindings["finalist_id"],
           "finalist_artifacts_sha256": bindings["finalist_artifacts_sha256"],
           "seed_id": bindings["seed_id"],
           "seed_artifacts_sha256": bindings["seed_artifacts_sha256"],
           **({"rule_lineage": rule_lineage, "referenced_lineage": lineage} if ref_doc is not None else {})}
    if not marker.exists():
        fdm = os.open(marker, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            os.write(fdm, (json.dumps({"lineage": lineage, **rec}, indent=2) + "\n").encode())
        finally:
            os.close(fdm)
    if ref_doc is not None and ref_p is not None:
        # R2-AS1 rev 2: record release on L14's ref file ONLY; L13's digest/Vault blob stay 100% untouched.
        if not ref_doc.get("static_releases"):
            ref_doc.setdefault("static_releases", []).append(rec)
            _atomic_write(ref_p, (json.dumps(ref_doc, indent=2) + "\n").encode())
    else:
        if not digest.get("releases"):
            digest.setdefault("releases", []).append(rec)
            digests.save(lineage, digest)
    if _after_ref_write_hook is not None:
        _after_ref_write_hook()
    os.replace(tmp, out)
    return {"tokens": len(cells), "cells": n_cells, "path": str(out), "cells_sha256": cells_sha, "resumed": resumed}


def verify(lineage: str, *, store: Store, digests: Digests) -> dict:
    check_lineage(lineage)
    digest = digests.load(lineage)
    key = blob_key(lineage)
    if store.uri(key) != digest["s3_uri"]:
        raise IntegrityError("digest s3_uri does not match the lineage's blob location")
    head = store.head(key)
    if head is None:
        raise IntegrityError(f"{digest['s3_uri']} is missing")
    if head.get("ServerSideEncryption") != "aws:kms":
        raise IntegrityError(f"{digest['s3_uri']} is not SSE-KMS encrypted")
    ciphertext, _ = store.get(key)
    if sha256(ciphertext) != digest["ciphertext_sha256"]:
        raise IntegrityError("ciphertext sha256 differs from the digest")
    if not store.secret_exists(digest["secret_id"]):
        raise IntegrityError(f"secret {digest['secret_id']} is missing")
    if len(digest["tokens"]) != digest["scenario_count"] or digest["n_cells"] != digest["scenario_count"] * digest["reps"]:
        raise IntegrityError("digest counts are inconsistent")
    return {"tokens": len(digest["tokens"]), "cells": digest["n_cells"], "bytes": len(ciphertext),
            "released": len(digest.get("releases") or [])}


__all__ = ["draw", "register_rule", "release", "verify", "check_overlap", "Digests", "Store", "VaultError", "plan",
           "make_token", "read_scenarios", "read_seed_list"]
