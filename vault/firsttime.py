"""The first-time split (D44): draw which validated first-time tasks are held out, seal their packages and their cells,
and release them once, at the final, under the registered ADOPTION-RULE.md.

    python -m vault ft-draw    --lineage N --exam pack/exams/lineage-N.json [--avoid FILE] [--tasks-dir tasks]
    python -m vault ft-release --lineage N --run RUN
    python -m vault ft-verify  --lineage N

ft-draw (scripts/freeze.sh, before the digest; once per lineage):
  - n validated tasks (the exam's first_time.tasks, each a tasks/<TID>/ package): refuses n < 4. A secret seed (Vault
    randomness) draws max(2, round(0.4 n)) held-out TIDs (`random.Random(seed).sample(sorted(tids), h)`); the seed is
    sealed and its sha256 published, so the draw is checkable after the release and unknowable before.
  - R, SE and the tolerances come from the drawn split (stage/firsttime.py plan_power), never from a score.
  - Held-out cells: every held-out scenario x R seeds from the held-out block 970000-979999 (unused in the Vault's
    seed ledger and outside `avoid`), burnt into the ledger, behind opaque tokens F<lineage>-<8 hex>.
  - The sealed blob (SSE-KMS, openssl-encrypted with a per-lineage secret like the held-out one) holds the split seed,
    the cells and every held-out package as a deterministic tar. The repo keeps the digest
    (vault/digests/lineage-N.ft.json: counts, sha256s, where the blob is) and the token list (lineage-N.ft-tokens.json).
  - The caller (freeze.sh) then writes the exam (dev TIDs, R, the plan, the tokens file; the held-out tasks leave
    first_time.tasks) and `git rm`s the held-out packages.
ft-release (inside the final only, like `release`): RUN/heldout/ft-cells.json (mode 600) and RUN/heldout/tasks/<TID>/
(dir 700), the RUN/vault-ft-release.json marker first; the split seed goes into the release record.

D72 (the exam's `first_time.sealed_carry` {"lineage": m, "tasks": k}, written by scripts/lineages.py): lineage m's k
never-scored held-out tasks never leave the Vault. ft-draw reads them from lineage m's sealed blob in memory (packages and
task specs), marks lineage m's first-time digest "carried sealed into lineage N" (counts only; lineage m's release and
carry are refused from then on), holds them out first and draws the rest of the held-out side as usual; their packages
are sealed again in lineage N's blob as they were (same tar bytes). No TID or package of theirs is ever written to the
repo, the exam, a log or stdout.
"""
from __future__ import annotations

import base64
import io
import json
import os
import random
import shutil
import tarfile
from pathlib import Path

from . import core
from .core import Refused, IntegrityError, sha256, canonical, iso, now
from .store import PREFIX, SECRET_PREFIX, Store

TID_PREFIX = "T"


def secret_id(lineage: str) -> str:
    return f"{SECRET_PREFIX}/lineage-{lineage}-ft"


def blob_key(lineage: str) -> str:
    return f"{PREFIX}/lineage-{lineage}/first-time.enc"


def spend_key(lineage: str) -> str:
    """Authority-level single-consumption S3 spend object for first-time held-out (Astra Custody + Fable #8).
    Tied to the source commitment lineage (`lineage-<source>/firsttime.spend.json`), claimed atomically via
    S3 create-only `--if-none-match "*"` by BOTH plain `ft-release --lineage N` AND by-reference
    `ft-release --lineage N --rule-lineage M` without ever modifying `first-time.enc`, secrets, or L13 digests."""
    return f"{PREFIX}/lineage-{lineage}/firsttime.spend.json"


def digest_path(digests: core.Digests, lineage: str) -> Path:
    return digests.root / f"lineage-{lineage}.ft.json"


def tokens_path(digests: core.Digests, lineage: str) -> Path:
    return digests.root / f"lineage-{lineage}.ft-tokens.json"


def make_token(lineage: str, salt: str, scenario: str) -> str:
    return f"F{lineage}-{sha256(f'{salt}|{scenario}'.encode())[:8]}"


def pack_task(task_dir: Path) -> bytes:
    """A deterministic tar of one task package (sorted, mtime 0, uid/gid 0, no build outputs or caches)."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w", format=tarfile.PAX_FORMAT) as tf:
        for p in sorted(task_dir.rglob("*")):
            rel = p.relative_to(task_dir)
            if any(part in ("__pycache__", "build", ".pytest_cache") for part in rel.parts) or p.suffix == ".pyc":
                continue
            if p.is_symlink():
                raise Refused(f"{p}: symlinks are not sealed")
            info = tarfile.TarInfo(f"{task_dir.name}/{rel.as_posix()}")
            info.mtime, info.uid, info.gid, info.uname, info.gname = 0, 0, 0, "", ""
            if p.is_dir():
                info.type, info.mode = tarfile.DIRTYPE, 0o700
                tf.addfile(info)
            else:
                data = p.read_bytes()
                info.size, info.mode = len(data), 0o600
                tf.addfile(info, io.BytesIO(data))
    return buf.getvalue()


def unpack_task(blob: bytes, dest: Path) -> None:
    dest.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tarfile.open(fileobj=io.BytesIO(blob)) as tf:
        tf.extractall(dest, filter="data")
    for root, dirs, files in os.walk(dest):
        os.chmod(root, 0o700)
        for f in files:
            os.chmod(os.path.join(root, f), 0o600)


def split_draw(tids: list[str], h: int, seed: int, forced: list[str] | None = None) -> list[str]:
    """The held-out TIDs: random.Random(seed).sample(sorted(tids), h), sorted. D72: `forced` (tasks carried sealed) are
    held out first and the seed draws the other h - len(forced) from the rest; without it the draw is exactly D44's."""
    forced = sorted(forced or [])
    if not forced:
        return sorted(random.Random(seed).sample(sorted(tids), h))
    rest = sorted(t for t in tids if t not in forced)
    return sorted(forced + random.Random(seed).sample(rest, h - len(forced)))


CARRIED_SEALED = "carried sealed (never scored)"


def _tar_task_json(tid: str, tar_b64: str) -> dict:
    with tarfile.open(fileobj=io.BytesIO(base64.b64decode(tar_b64))) as tf:
        f = tf.extractfile(f"{tid}/task.json")
        if f is None:
            raise IntegrityError("a sealed carried package has no task.json")
        return json.loads(f.read())


def sealed_carried(src: str, into: str, expect: int, *, store: Store, digests: core.Digests) -> dict[str, dict]:
    """D72: lineage `src`'s never-scored first-time held-out tasks, read from its sealed blob in memory, for lineage
    `into`'s draw: TID -> {"spec": {conditions, profiles, backend}, "sha256", "tar_b64"}. Refuses a split that was
    released (scored at its final), carried out of the Vault (ft-carry) or carried sealed into another lineage, and a
    count other than `expect` (the exam's sealed_carry.tasks). draw() records the carry on lineage src's digest once its
    own checks pass (mark_carried_sealed: counts only), so src's release and carry are refused from then on. Never
    prints or logs a TID."""
    core.check_lineage(src)
    core.check_lineage(into)
    if src == into:
        raise Refused("sealed_carry names the lineage being drawn")
    dp = digest_path(digests, src)
    if not dp.exists():
        raise Refused(f"no first-time digest for lineage {src} ({dp}): nothing sealed to carry")
    digest = json.loads(dp.read_text())
    other = [r for r in digest.get("releases") or []
             if not (r.get("kind") == CARRIED_SEALED and str(r.get("into_lineage")) == str(into))]
    if other:
        raise Refused(f"lineage {src}'s first-time held-out already left the Vault or was carried elsewhere "
                      f"({other[-1].get('kind', 'released at its final')}): it cannot be carried sealed into lineage {into}")
    m = _open(src, store, digest)
    held = sorted(m["heldout"])
    if len(held) != int(expect):
        raise Refused(f"lineage {src} sealed {len(held)} held-out task(s), the exam's sealed_carry says {expect}")
    out = {}
    for t in held:
        p = m["packages"][t]
        tj = _tar_task_json(t, p["tar_b64"])
        out[t] = {"spec": {"conditions": list(tj["conditions"]), "profiles": list(tj["profiles"]),
                           "backend": dict(tj.get("backend") or {}),
                           **({"family": tj["family"]} if "family" in tj else {})},   # D99: the stratum (in memory)
                  "sha256": p["sha256"], "tar_b64": p["tar_b64"]}
    return out


def mark_carried_sealed(src: str, into: str, k: int, *, digests: core.Digests) -> None:
    """Lineage src's first-time digest: one release record "carried sealed (never scored)" into lineage `into` (counts
    only, no TID, no seed: the tasks stay held out). Idempotent for the same `into`."""
    dp = digest_path(digests, src)
    digest = json.loads(dp.read_text())
    if digest.get("releases"):
        return
    digest["releases"] = [{"ts": iso(now()), "kind": CARRIED_SEALED, "into_lineage": str(into), "tasks": int(k)}]
    core._atomic_write(dp, (json.dumps(digest, indent=2) + "\n").encode())


def draw(lineage: str, tasks: dict[str, dict], tasks_dir: Path, plan_fn, *, store: Store, digests: core.Digests,
         rand=os.urandom, avoid: set[int] | None = None, draw_cfg: dict | None = None,
         sealed: dict[str, dict] | None = None, sealed_from: str | None = None,
         strata: dict[str, int] | None = None, heldout_per_family: int = 1) -> dict:
    """tasks: TID -> {conditions, profiles, ...} (the exam's first_time.tasks). plan_fn(dev, heldout, specs) -> the power
    plan (stage/firsttime.py plan_power) with "R". Returns the public result (dev, heldout count, R, plan, tokens,
    digest). `sealed` (D72, `sealed_carried`): tasks carried sealed from lineage `sealed_from`, held out first, their
    packages taken from the Vault as they are (never from tasks_dir).

    D99 (an era-2 exam; vault/cli.py passes `strata`, TID -> family, for every task including the sealed carried ones):
    the draw is family-stratified, every family present holds out at least one task (stage/families.py strata_draw:
    `heldout_per_family` per family, the carried sealed ones first). The sealed mapping keeps the strata so the release
    and ft-verify re-check the draw from the seed; the repo's digest records counts only (no TID, no family per task)."""
    from stage import families as FAM  # noqa: PLC0415 - pure python, D99's stratified draw
    from stage import firsttime as FT  # noqa: PLC0415 - pure python, the split sizes and scenarios
    core.check_lineage(lineage)
    sealed = dict(sealed or {})
    if sealed and not sealed_from:
        raise Refused("tasks carried sealed without the lineage they come from")
    if set(sealed) & set(tasks):
        raise Refused("a task carried sealed is also named in the exam's first_time.tasks")
    specs = {**tasks, **{t: s["spec"] for t, s in sealed.items()}}
    tids = sorted(specs)
    for t in tids:
        FT.check_tid(t)
        if t not in sealed and not (tasks_dir / t / "task.json").is_file():
            raise Refused(f"{tasks_dir / t}: no task package (task.json)")
    if strata is not None:
        if sorted(strata) != tids:
            raise Refused("the family strata do not name exactly the tasks being drawn")
        h = len(FAM.strata_draw(strata, heldout_per_family, 0, sorted(sealed)))   # the size only: the seed draws below
        if len(tids) - h < 1:
            raise Refused(f"{len(tids)} first-time task(s) in {len(set(strata.values()))} famil(ies): a stratified draw "
                          f"holding out {h} leaves no first-time-dev task")
    else:
        try:
            h, _d = FT.split_sizes(len(tids), draw_cfg, sealed=len(sealed))
        except FT.FirstTimeError as e:
            raise Refused(str(e)) from e
    for p in (digest_path(digests, lineage), tokens_path(digests, lineage)):
        if p.exists():
            raise Refused(f"lineage {lineage}'s first-time split is already drawn ({p}); a lineage is drawn once")
    sid, key = secret_id(lineage), blob_key(lineage)
    if store.secret_exists(sid):
        raise Refused(f"secret {sid} already exists; a lineage is drawn once")
    if store.head(key) is not None:
        raise Refused(f"{store.uri(key)} already exists; a lineage is drawn once")
    ledger = core.Ledger(store, rand).load()
    led_key = f"{lineage}-ft"
    if led_key in ledger.used:
        raise Refused(f"lineage {lineage} already drew first-time seeds (seed ledger)")
    if sealed:
        mark_carried_sealed(str(sealed_from), lineage, len(sealed), digests=digests)   # before anything is burnt

    split_seed = int.from_bytes(rand(8), "big")
    if strata is not None:
        held = FAM.strata_draw(strata, heldout_per_family, split_seed, sorted(sealed))
    else:
        held = split_draw(tids, h, split_seed, sorted(sealed))
    dev = [t for t in tids if t not in held]
    if set(dev) & set(sealed):
        raise IntegrityError("a task carried sealed was drawn into dev")
    plan = plan_fn(dev, held, specs)
    R = int(plan["R"])
    drawn_at = iso(now())
    scen = [s for t in held for s in FT.task_scenarios(t, specs[t])]
    taken = ledger.all_seeds() | {s for s in (avoid or ()) if core.SEED_LO <= s <= core.SEED_HI}
    salt = rand(16).hex()
    tokens = [make_token(lineage, salt, s) for s in scen]
    if len(set(tokens)) != len(tokens):
        raise Refused("token collision; draw again")
    cells, burnt = {}, []
    for tok, s in zip(tokens, scen):
        seeds = []
        for _ in range(R):
            x = core.draw_seed(rand, taken)
            taken.add(x)
            seeds.append(x)
        burnt += seeds
        cells[tok] = {"scenario": s, "seeds": seeds}
    core.check_seeds(burnt)
    packages = {}
    for t in held:
        if t in sealed:
            if sha256(base64.b64decode(sealed[t]["tar_b64"])) != sealed[t]["sha256"]:
                raise IntegrityError("a sealed carried package does not match its sha256")
            packages[t] = {"sha256": sealed[t]["sha256"], "tar_b64": sealed[t]["tar_b64"]}
            continue
        blob = pack_task(tasks_dir / t)
        packages[t] = {"sha256": sha256(blob), "tar_b64": base64.b64encode(blob).decode()}
    mapping = {"v": 1, "lineage": lineage, "kind": "first-time", "salt": salt, "split_seed": split_seed,
               "tasks": tids, "heldout": held, "dev": dev, "reps": R, "drawn_at": drawn_at, "cells": cells,
               "packages": packages,
               **({"forced": sorted(sealed), "sealed_from": str(sealed_from)} if sealed else {}),
               **({"strata": dict(sorted(strata.items())), "heldout_per_family": int(heldout_per_family)}
                  if strata is not None else {})}
    plaintext = canonical(mapping)

    ledger.burn(led_key, burnt, drawn_at)                       # burn first: never reused, even on a crash
    key_hex = rand(32).hex()
    store.create_secret(sid, key_hex, f"jane-hegemon vault: first-time held-out key, lineage {lineage}")
    ciphertext = store.encrypt(key_hex, plaintext)
    if store.decrypt(key_hex, ciphertext) != plaintext:
        raise IntegrityError("round-trip decrypt mismatch")
    store.put(key, ciphertext)
    head = store.head(key) or {}
    if head.get("ServerSideEncryption") != "aws:kms":
        raise IntegrityError(f"{store.uri(key)} is not SSE-KMS encrypted")
    toks = sorted(cells)
    digest = {"lineage": lineage, "kind": "first-time", "tasks": len(tids), "heldout_tasks": len(held),
              "dev_tasks": len(dev), "tokens": toks, "reps": R, "n_cells": len(toks) * R, "scenario_count": len(toks),
              "split_seed_sha256": sha256(str(split_seed).encode()),
              "split_method": (FAM.STRATIFIED_METHOD if strata is not None else
                               "random.Random(split_seed).sample(sorted(validated TIDs), heldout_tasks)" if not sealed else
                               "the tasks carried sealed are held out first (D72); random.Random(split_seed).sample("
                               "sorted(other TIDs), heldout_tasks - sealed_carried)"),
              **({"families": len(set(strata.values())), "heldout_per_family": int(heldout_per_family)}
                 if strata is not None else {}),
              **({"sealed_carried": len(sealed), "sealed_from_lineage": str(sealed_from)} if sealed else {}),
              "plaintext_sha256": sha256(plaintext), "ciphertext_sha256": sha256(ciphertext),
              "s3_uri": store.uri(key), "secret_id": sid, "drawn_at": drawn_at,
              "cipher": "openssl enc -aes-256-cbc -pbkdf2 -iter 200000 -md sha256 -salt", "releases": []}
    core._atomic_write(digest_path(digests, lineage), (json.dumps(digest, indent=2) + "\n").encode())
    core._atomic_write(tokens_path(digests, lineage),
                       (json.dumps({"lineage": lineage, "reps": R, "tokens": toks}, indent=2) + "\n").encode())
    return {"dev": dev, "heldout_tasks": len(held), "heldout": held, "R": R, "plan": plan, "tokens": len(toks),
            "cells": len(toks) * R, "split_seed_sha256": digest["split_seed_sha256"],
            "vault": f"{digest['plaintext_sha256'][:16]}/{digest['ciphertext_sha256'][:16]}",
            **({"sealed_carried": len(sealed), "sealed_from": str(sealed_from)} if sealed else {}),
            **({"stratified": {"families": len(set(strata.values())), "heldout_per_family": int(heldout_per_family)}}
               if strata is not None else {})}


def _open(lineage: str, store: Store, digest: dict) -> dict:
    key = blob_key(lineage)
    if store.uri(key) != digest["s3_uri"]:
        raise IntegrityError("digest s3_uri does not match the lineage's first-time blob location")
    ciphertext, _ = store.get(key)
    if sha256(ciphertext) != digest["ciphertext_sha256"]:
        raise IntegrityError("ciphertext sha256 differs from the digest")
    plaintext = store.decrypt(store.get_secret(digest["secret_id"]), ciphertext)
    if sha256(plaintext) != digest["plaintext_sha256"]:
        raise IntegrityError("plaintext sha256 differs from the digest")
    m = json.loads(plaintext)
    if m.get("lineage") != lineage or sorted(m["cells"]) != sorted(digest["tokens"]):
        raise IntegrityError("sealed first-time mapping does not match the digest's lineage/tokens")
    if sha256(str(m["split_seed"]).encode()) != digest["split_seed_sha256"]:
        raise IntegrityError("the sealed split seed does not match its published sha256")
    if m.get("strata") is not None:   # D99: the family-stratified draw
        from stage import families as FAM  # noqa: PLC0415
        redo = FAM.strata_draw(m["strata"], int(m.get("heldout_per_family", 1)), int(m["split_seed"]), m.get("forced"))
    else:
        redo = split_draw(m["tasks"], len(m["heldout"]), int(m["split_seed"]), m.get("forced"))
    if redo != sorted(m["heldout"]):
        raise IntegrityError("the sealed held-out tasks are not the seed's draw")
    core.check_seeds([s for c in m["cells"].values() for s in c["seeds"]])
    for t, p in m["packages"].items():
        if sha256(base64.b64decode(p["tar_b64"])) != p["sha256"]:
            raise IntegrityError(f"sealed package {t} does not match its sha256")
    return m


def release(lineage: str, run: str | Path, *, store: Store, digests: core.Digests,
            rule_lineage: str | None = None, _before_publish_hook=None,
            _after_ref_write_hook=None, _mid_unpack_hook=None) -> dict:
    """The first-time held-out touch, inside the final, under the registered rule (the held-out rules apply).
    BOTH plain `ft-release --lineage N` AND by-reference `ft-release --lineage N --rule-lineage M` atomically
    claim the EXACT SAME authority-level S3 spend object (`{PREFIX}/lineage-{lineage}/firsttime.spend.json`)
    via create-only `--if-none-match "*"` BEFORE writing any local cells or unpacking tasks.
    When `rule_lineage` is provided (R2-AS1 rev 2 custody-by-reference), authenticates against
    `lineage-<rule_lineage>.ref.json` and records the release there WITHOUT mutating `lineage-<lineage>.ft.json`.
    Late-crash resume (Fable #5): if a prior attempt crashed AFTER writing the spend record, marker,
    `ref_doc["ft_releases"]` / `digest["releases"]`, or midway through unpacking `heldout/tasks`,
    re-running `ft-release` with the EXACT same spend binding cleans up any partial unpack directory,
    unpacks into a staged temp dir, atomically swaps `heldout/tasks`, and atomically publishes `ft-cells.json`."""
    core.check_lineage(lineage)
    run = Path(run).resolve()
    dp = digest_path(digests, lineage)
    if not dp.exists():
        raise Refused(f"no first-time digest for lineage {lineage} ({dp})")
    digest = json.loads(dp.read_text())
    state = core._state(run)
    started = state.get("finalStarted")
    if not started:
        raise Refused("state.json has no finalStarted: first-time held-out is released only inside final")
    if (run / "final.json").exists():
        raise Refused(f"{run / 'final.json'} exists: this lineage's final already finished")
    held = run / "heldout"
    out, tdir = held / "ft-cells.json", held / "tasks"
    marker = run / "vault-ft-release.json"
    if out.exists():
        raise Refused(f"lineage {lineage}'s first-time held-out was already released ({out} exists)")
    has_spend = store.head(spend_key(lineage)) is not None
    if digest.get("releases") and not has_spend:
        raise Refused(f"lineage {lineage}'s first-time held-out was already released (touched once)")
    if marker.exists() and not has_spend:
        raise Refused(f"lineage {lineage}'s first-time held-out was already released ({marker} exists without resumable spend record)")

    consumer_lineage = rule_lineage if (rule_lineage and rule_lineage != lineage) else lineage
    ref_doc = None
    ref_p = None
    if rule_lineage and rule_lineage != lineage:
        core.check_lineage(rule_lineage)
        ref_p = digests.ref_path(rule_lineage)
        if not ref_p.is_file():
            raise Refused(f"no custody reference {ref_p} for rule_lineage {rule_lineage}")
        ref_doc = json.loads(ref_p.read_text())
        if ref_doc.get("from_lineage") != lineage:
            raise Refused(f"{ref_p} references lineage {ref_doc.get('from_lineage')}, not {lineage}")
        if ref_doc.get("ft_releases") and not has_spend:
            raise Refused(f"referenced first-time held-out for lineage {rule_lineage} (from {lineage}) was already released")
        ft_pin = ref_doc.get("first_time") or {}
        if (ft_pin.get("ciphertext_sha256") != digest["ciphertext_sha256"]
                or ft_pin.get("plaintext_sha256") != digest["plaintext_sha256"]):
            raise IntegrityError(f"referenced lineage {lineage} first-time digest no longer matches pinned ref hashes")
        regs = ref_doc.get("rule_registrations") or []
    else:
        regs = (digests.load(lineage).get("rule_registrations") or [])
    if not regs:
        raise Refused(f"no {core.RULE_NAME} registered for lineage {rule_lineage or lineage}")
    reg = regs[-1]
    rule = run / core.RULE_NAME
    if reg.get("run") != str(run) or not rule.is_file() or sha256(rule.read_bytes()) != reg["sha256"]:
        raise Refused(f"{rule} is not the registered rule of this run")
    if rule.stat().st_mtime_ns > reg["ts_ns"] or core.parse_iso(started) < core.parse_iso(reg["ts"]):
        raise Refused("the rule changed after registration, or final started before it was registered")

    bindings = core._resolve_optional_bindings(run, require=(ref_doc is not None))
    m = _open(lineage, store, digest)

    cells_obj = {t: {"scenario": c["scenario"], "seeds": c["seeds"]} for t, c in sorted(m["cells"].items())}
    cells_sha = sha256(canonical(cells_obj))
    spend_rec = {
        "kind": "firsttime-heldout-spend",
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
        "tokens": len(m["cells"]),
        "tasks": len(m["packages"]),
        "ts": iso(now()),
    }
    # Atomic S3 create-only claim BEFORE unpacking tasks or writing local cells!
    resumed, active_spend = core.claim_atomic_spend(
        store, spend_key(lineage), spend_rec, out, f"lineage {lineage} first-time held-out"
    )

    # Fable #5: verify any already-recorded local release entry matches the exact spend binding
    if ref_doc is not None and ref_doc.get("ft_releases"):
        if not core._recorded_release_matches(ref_doc["ft_releases"][-1], run, reg, started,
                                              bindings, cells_sha, digest["ciphertext_sha256"]):
            raise Refused(f"referenced first-time held-out for lineage {rule_lineage} (from {lineage}) "
                          "already records a different release binding")
    if digest.get("releases"):
        if not core._recorded_release_matches(digest["releases"][-1], run, reg, started,
                                              bindings, cells_sha, digest["ciphertext_sha256"]):
            raise Refused(f"lineage {lineage} first-time digest already records a different release binding")
    if marker.exists():
        mrec = json.loads(marker.read_text())
        if not core._recorded_release_matches(mrec, run, reg, started, bindings, cells_sha, digest["ciphertext_sha256"]):
            raise Refused(f"{marker} already records a different release binding")

    if _before_publish_hook is not None:
        _before_publish_hook()

    held.mkdir(mode=0o700, exist_ok=True)
    os.chmod(held, 0o700)
    rec = {"ts": active_spend.get("ts", iso(now())), "run": str(run), "rule_sha256": reg["sha256"],
           "final_started": started, "tokens": len(m["cells"]), "tasks": len(m["packages"]),
           "split_seed": int(m["split_seed"]), "heldout": sorted(m["heldout"]),
           "ciphertext_sha256": digest["ciphertext_sha256"], "cells_sha256": cells_sha,
           "finalist_id": bindings["finalist_id"],
           "finalist_artifacts_sha256": bindings["finalist_artifacts_sha256"],
           "seed_id": bindings["seed_id"],
           "seed_artifacts_sha256": bindings["seed_artifacts_sha256"],
           **({"rule_lineage": rule_lineage, "referenced_lineage": lineage} if ref_doc is not None else {})}
    if not marker.exists():
        fdm = os.open(marker, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)   # record the touch first: fails closed
        try:
            os.write(fdm, (json.dumps({"lineage": lineage, **rec}, indent=2) + "\n").encode())
        finally:
            os.close(fdm)
    if ref_doc is not None and ref_p is not None:
        # R2-AS1 rev 2: record release on L14's ref file ONLY; L13's ft digest/Vault blob stay 100% untouched.
        if not ref_doc.get("ft_releases"):
            ref_doc.setdefault("ft_releases", []).append(rec)
            core._atomic_write(ref_p, (json.dumps(ref_doc, indent=2) + "\n").encode())
    else:
        if not digest.get("releases"):
            digest.setdefault("releases", []).append(rec)
            core._atomic_write(dp, (json.dumps(digest, indent=2) + "\n").encode())
    if _after_ref_write_hook is not None:
        _after_ref_write_hook()

    # Fable #5: stage task package unpack cleanly into a fresh temp dir and atomically replace `heldout/tasks`
    # so any partial/half-written prior `heldout/tasks` directory from a mid-unpack crash is cleanly replaced.
    tdir_stage = held / f".tasks.stage.{os.getpid()}"
    if tdir_stage.exists():
        shutil.rmtree(tdir_stage)
    tdir_stage.mkdir(mode=0o700, exist_ok=True)
    pkg_items = sorted(m["packages"].items())
    for idx, (t, p) in enumerate(pkg_items):
        unpack_task(base64.b64decode(p["tar_b64"]), tdir_stage)
        if _mid_unpack_hook is not None and idx == 0:
            _mid_unpack_hook(tdir_stage, tdir)
    os.chmod(tdir_stage, 0o700)
    if tdir.exists():
        old_backup = held / f".tasks.old.{os.getpid()}"
        if old_backup.exists():
            shutil.rmtree(old_backup)
        os.replace(tdir, old_backup)
        os.replace(tdir_stage, tdir)
        shutil.rmtree(old_backup, ignore_errors=True)
    else:
        os.replace(tdir_stage, tdir)
    os.chmod(tdir, 0o700)

    tmp = held / ".ft-cells.json.tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.write(fd, (json.dumps(cells_obj, indent=2) + "\n").encode())
        os.fsync(fd)
    finally:
        os.close(fd)
    os.replace(tmp, out)
    return {"tokens": len(m["cells"]), "tasks": len(m["packages"]), "path": str(out),
            "cells_sha256": cells_sha, "resumed": resumed}


def verify(lineage: str, *, store: Store, digests: core.Digests) -> dict:
    core.check_lineage(lineage)
    dp = digest_path(digests, lineage)
    if not dp.exists():
        raise Refused(f"no first-time digest for lineage {lineage}")
    digest = json.loads(dp.read_text())
    head = store.head(blob_key(lineage))
    if head is None or head.get("ServerSideEncryption") != "aws:kms":
        raise IntegrityError(f"{digest['s3_uri']} is missing or not SSE-KMS encrypted")
    ciphertext, _ = store.get(blob_key(lineage))
    if sha256(ciphertext) != digest["ciphertext_sha256"]:
        raise IntegrityError("ciphertext sha256 differs from the digest")
    if not store.secret_exists(digest["secret_id"]):
        raise IntegrityError(f"secret {digest['secret_id']} is missing")
    if digest["n_cells"] != digest["scenario_count"] * digest["reps"]:
        raise IntegrityError("digest counts are inconsistent")
    return {"tokens": len(digest["tokens"]), "tasks": digest["heldout_tasks"], "cells": digest["n_cells"],
            "released": len(digest.get("releases") or [])}


def carry(lineage: str, dest: Path, *, store: Store, digests: core.Digests) -> dict:
    """Graduation (D44): lineage m ended without a final (no promotion), so its first-time held-out tasks were never
    scored; they stay first-time and are carried into lineage m+1's draw. Writes their packages to dest/<TID>/ (for
    the next freeze, which re-seals or exposes them by its own draw) and records the carry; lineage m's first-time
    release is then refused forever."""
    core.check_lineage(lineage)
    dp = digest_path(digests, lineage)
    digest = json.loads(dp.read_text())
    if digest.get("releases"):
        raise Refused(f"lineage {lineage}'s first-time held-out was released (scored at its final: it graduates), "
                      "already carried, or carried sealed into the next lineage (D72): it is not carried again")
    m = _open(lineage, store, digest)
    want = sorted(m["heldout"])
    for t in want:
        unpack_task(base64.b64decode(m["packages"][t]["tar_b64"]), dest)
    rec = {"ts": iso(now()), "carried": want, "to": str(dest), "split_seed": int(m["split_seed"])}
    digest.setdefault("releases", []).append({**rec, "kind": "carried (never scored)"})
    core._atomic_write(dp, (json.dumps(digest, indent=2) + "\n").encode())
    return {"tasks": len(want), "tids": want}
