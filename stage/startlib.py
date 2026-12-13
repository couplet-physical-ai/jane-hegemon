"""D78: a candidate's start library, chosen by its harness (lineage 4+, exam key `start_library`).

The exam key (pre-registered before the lineage's freeze; this file joins the exam digest with it, pack/pack.ts
frozenFiles):

    "start_library": {"choices": {"hybrid-rs": {"jane_lib": "<sha>", "library": "hybrid-rs", "library_sha": "<16 hex>"}},
                      "required": {"choice": "hybrid-rs", "gen": 1}}

A candidate selects one of the choices with its harness file `start-library.json` `{"start": "<choice>"}`; absent = the
lineage's seed library (the round exactly as before). The choice's package is LIBS/jl-seed-<jane_lib[:8]>-<library>
(scripts/jlseed.py build), identified by `library_sha` = the first 16 hex of its files sha (stage/round.py files_sha,
all 64 characters). An empty `library_sha` means "not yet built": a candidate selecting it is refused at lint
(pack/pack.ts) and a round never starts on it. `required` (D78): Hegemon puts one candidate with that choice into
generation `gen` (pack/pack.ts requiredDrafts); nothing here acts on it.

Fail closed: a candidate's start library that does not resolve (unknown choice, not built, package missing or its files
changed since the exam pinned them, no Rust night in the exam) is an error before any lane starts, never a silent
fallback to the seed library.

    python -m stage.startlib check-key [--exam FILE]                the key's schema (exit 2 + the reason)
    python -m stage.startlib resolve   --choice NAME [--exam FILE]  the package dir (exit 2 + the reason)
    python -m stage.startlib for-cand  --cand-dir DIR [--exam FILE] the candidate's package dir, or "seed"
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from pathlib import Path

FILE = "start-library.json"
KEY = "start_library"
SEED = "seed"   # what a candidate without the file starts from (never a choice name)
HEX16 = re.compile(r"^[0-9a-f]{16}$")
GIT_SHA = re.compile(r"^[0-9a-f]{8,40}$")
NAME = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")
CHOICE_FIELDS = {"jane_lib", "library", "library_sha"}


class StartLibraryError(ValueError):
    """A start library that cannot be used; the message says why."""


def check_key(key) -> dict:
    """The exam's `start_library` value, validated; raises StartLibraryError with the reason."""
    if not isinstance(key, dict) or not key:
        raise StartLibraryError(f"exam {KEY}: want an object with `choices` (and optionally `required`)")
    extra = set(key) - {"choices", "required", "_doc"}
    if extra:
        raise StartLibraryError(f"exam {KEY}: unknown field(s) {sorted(extra)}")
    choices = key.get("choices")
    if not isinstance(choices, dict) or not choices:
        raise StartLibraryError(f"exam {KEY}.choices: want a non-empty object")
    for name, rec in choices.items():
        where = f"exam {KEY}.choices.{name}"
        if not isinstance(name, str) or not NAME.match(name) or name == SEED:
            raise StartLibraryError(f"{where}: a choice is named [a-z0-9-] (and never {SEED!r})")
        if not isinstance(rec, dict) or set(rec) != CHOICE_FIELDS:
            raise StartLibraryError(f"{where}: want exactly {sorted(CHOICE_FIELDS)}")
        lib, sha, jl = rec["library"], rec["library_sha"], rec["jane_lib"]
        if not isinstance(lib, str) or not NAME.match(lib):
            raise StartLibraryError(f"{where}.library: want a library name ([a-z0-9-])")
        if not isinstance(sha, str) or (sha and not HEX16.match(sha)):
            raise StartLibraryError(f"{where}.library_sha: want 16 lowercase hex, or \"\" (not yet built)")
        if not isinstance(jl, str) or not (jl == "pending" or GIT_SHA.match(jl)):
            raise StartLibraryError(f"{where}.jane_lib: want a jane-lib commit sha (8-40 hex) or \"pending\"")
        if sha and jl == "pending":
            raise StartLibraryError(f"{where}: a pinned library_sha needs its jane_lib commit")
    req = key.get("required")
    if req is not None:
        if not isinstance(req, dict) or set(req) != {"choice", "gen"}:
            raise StartLibraryError(f"exam {KEY}.required: want exactly {{choice, gen}}")
        if req["choice"] not in choices:
            raise StartLibraryError(f"exam {KEY}.required.choice {req['choice']!r} is not a choice")
        if not isinstance(req["gen"], int) or isinstance(req["gen"], bool) or req["gen"] < 1:
            raise StartLibraryError(f"exam {KEY}.required.gen: want an integer >= 1")
    return key


def key_of(exam: dict) -> dict | None:
    """The exam's validated key, or None (every lineage without it: the round exactly as before)."""
    return check_key(exam[KEY]) if exam.get(KEY) is not None else None


def built(rec: dict) -> bool:
    """A choice whose package the exam has pinned (library_sha set)."""
    return bool(rec.get("library_sha"))


def rust_night(exam: dict) -> bool:
    """D78: the start libraries are compiled (Rust) packages; a lineage whose nights evolve a Python library (no exam
    `night.library` rust, D56) cannot start from one."""
    return ((exam.get("night") or {}).get("library") or {}).get("lang") == "rust"


def parse_file(text: str) -> str:
    """A start-library.json's choice name; raises StartLibraryError when it is not exactly {"start": "<name>"}."""
    try:
        v = json.loads(text)
    except ValueError as e:
        raise StartLibraryError(f"{FILE}: invalid JSON ({e})") from None
    if not isinstance(v, dict) or set(v) != {"start"} or not isinstance(v["start"], str):
        raise StartLibraryError(f'{FILE}: want exactly {{"start": "<choice>"}}')
    return v["start"]


def read_choice(cand_dir: Path | None) -> str | None:
    """The candidate's choice, or None when it has no start-library.json (the seed library)."""
    p = Path(cand_dir) / FILE if cand_dir else None
    if p is None or not p.is_file():
        return None
    return parse_file(p.read_text())


def files_sha_full(d: Path) -> str:
    """stage/round.py files_sha, all 64 characters (scripts/jlseed.py files_sha_full: the same bytes)."""
    h = hashlib.sha256()
    for p in sorted(x for x in Path(d).rglob("*") if x.is_file() and "__pycache__" not in x.parts):
        h.update(str(p.relative_to(d)).encode() + b"\0" + p.read_bytes() + b"\0")
    return h.hexdigest()


def package_dir(rec: dict, libs: Path) -> Path:
    """Where scripts/jlseed.py build writes the choice's package."""
    return Path(libs) / f"jl-seed-{rec['jane_lib'][:8]}-{rec['library']}"


def resolve_choice(exam: dict, choice: str, libs: Path) -> Path:
    """The package of `choice`, checked against the exam's pin; raises StartLibraryError with the reason."""
    key = key_of(exam)
    if key is None:
        raise StartLibraryError(f"{FILE} names {choice!r}, but this lineage's exam has no {KEY} (only the seed library)")
    rec = key["choices"].get(choice)
    if rec is None:
        raise StartLibraryError(f"{FILE} names {choice!r}: not one of the exam's choices {sorted(key['choices'])}")
    if not built(rec):
        raise StartLibraryError(f"{FILE} names {choice!r}: not yet built (the exam's library_sha is empty)")
    if not rust_night(exam):
        raise StartLibraryError(f"{FILE} names {choice!r}: this lineage's nights evolve no Rust library "
                                "(exam night.library), so it cannot start from one (D78)")
    pkg = package_dir(rec, libs)
    if not (pkg / "library").is_dir():
        raise StartLibraryError(f"{FILE} names {choice!r}: its package {pkg.name} is missing")
    got = files_sha_full(pkg)[:16]
    if got != rec["library_sha"]:
        raise StartLibraryError(f"{FILE} names {choice!r}: its package {pkg.name} has files sha {got}, the exam pinned "
                                f"{rec['library_sha']} (changed since the pin)")
    return pkg


def start_library(exam: dict, cand_dir: Path | None, libs: Path) -> tuple[str, Path] | None:
    """(choice, package) for a candidate that selects a start library; None for one that does not (the seed library,
    the round exactly as before). Raises StartLibraryError (fail closed)."""
    choice = read_choice(cand_dir)
    if choice is None:
        return None
    return choice, resolve_choice(exam, choice, libs)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m stage.startlib", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["check-key", "resolve", "for-cand"])
    ap.add_argument("--exam", default=os.environ.get("JH_EXAM", str(Path(__file__).resolve().parents[1] / "pack" / "exam.json")))
    ap.add_argument("--libs", default=os.environ.get("JH_LIBS", "/data/jane-hegemon/libs"))
    ap.add_argument("--choice")
    ap.add_argument("--cand-dir")
    a = ap.parse_args(argv)
    exam = json.loads(Path(a.exam).read_text())
    try:
        if a.cmd == "check-key":
            key = key_of(exam)
            print(json.dumps(key if key is not None else None))
        elif a.cmd == "resolve":
            if not a.choice:
                raise StartLibraryError("--choice is required")
            print(resolve_choice(exam, a.choice, Path(a.libs)))
        else:
            r = start_library(exam, Path(a.cand_dir) if a.cand_dir else None, Path(a.libs))
            print(SEED if r is None else r[1])
    except StartLibraryError as e:
        print(str(e), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
