"""R2-FA3-7-A2 fallback B: a static-only lineage 14 (no dynamics dev / guard / held-out, no sealed dynamics draw, no
dynamics practice orders). The L14 template guards (stage/nonsealed_draw.py validate_lineage_template_keys and
scripts/freeze.sh) refuse an L14 exam without `dynamics.heldout_draw: true` (R2-AS4). They accept one without a
`dynamics` block ONLY when the exam carries the explicit marker

    "dynamics_dropped": "R2-FA3-7-A2 fallback B"

(exact string). A marker with any other value, or the marker on an exam that still has a `dynamics` key (any content),
is refused: the marker never sits beside dynamics cells, and a typo never turns into a silent static-only freeze.
Stdlib only; no repo import (freeze.sh calls it with `python3 -c`).

    python3 -m stage.l14static EXAM.json      prints "dynamics", "static-only" or exits 2 with the refusal
    python3 -m stage.l14static --env-check [--manager-env F] [--unit-env F ...]
                                              K1 (Astra, R2-FA3-7-A2-B-DROPLIST): exit 0 "env-clean" only when no
                                              JH_DYN_HELDOUT_TOKENS (set, even empty) and no value naming a dynamics
                                              token file is in this process's environment (the shell / the freeze's
                                              own unit), the user manager's (`systemctl --user show-environment`
                                              output) or a unit's (`systemctl --user show -p Environment UNIT`
                                              output); else exit 3 with each hit (variable names and places only)
"""
from __future__ import annotations

import json
import os
import shlex
import sys

MARKER_KEY = "dynamics_dropped"
MARKER_VALUE = "R2-FA3-7-A2 fallback B"
FINAL_LABEL = "sealed static final, dynamics not run"
TOKEN_ENV = "JH_DYN_HELDOUT_TOKENS"
TOKEN_FILE_HINTS = ("dyn-heldout-tokens", "dyn-tokens.json")   # the synthetic file and lineage-N.dyn-tokens.json


def parse_env_text(text: str) -> dict:
    """KEY=VALUE lines (`systemctl --user show-environment`) or one `Environment=K=V K2="V 2"` line (`systemctl --user
    show -p Environment UNIT`); both shapes in one reader."""
    out: dict = {}
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        if line.startswith("Environment="):
            for item in shlex.split(line[len("Environment="):]):
                k, _, v = item.partition("=")
                out[k] = v
        else:
            k, _, v = line.partition("=")
            out[k] = v
    return out


def env_hits(env: dict, where: str) -> list[str]:
    hits = [f"{where}: {TOKEN_ENV} is set" for k in env if k == TOKEN_ENV]
    hits += [f"{where}: {k} names a dynamics token file" for k, v in env.items()
             if k != TOKEN_ENV and any(h in str(v) for h in TOKEN_FILE_HINTS)]
    return hits


def state(exam: dict) -> str:
    """'dynamics' (no marker: the R2-AS4 rules apply unchanged) or 'static-only' (valid marker, no dynamics key).
    Raises ValueError for a malformed marker or a marker beside a dynamics block."""
    if MARKER_KEY not in exam:
        return "dynamics"
    v = exam.get(MARKER_KEY)
    if v != MARKER_VALUE:
        raise ValueError(f"REFUSED: {MARKER_KEY}={v!r} is not the exact marker {MARKER_VALUE!r}")
    if "dynamics" in exam:
        raise ValueError(f"REFUSED: {MARKER_KEY} is set but the exam still has a 'dynamics' block "
                         "(a static-only L14 exam has no dynamics key at all)")
    return "static-only"


def static_only(exam: dict | None) -> bool:
    """True only for a valid marker on an exam without a dynamics key; never raises (reporting paths)."""
    try:
        return state(exam or {}) == "static-only"
    except ValueError:
        return False


def env_check(args: list[str]) -> int:
    hits = env_hits(dict(os.environ), "process")
    i = 0
    while i < len(args):
        if args[i] not in ("--manager-env", "--unit-env") or i + 1 >= len(args):
            print(f"usage: python3 -m stage.l14static --env-check [--manager-env F] [--unit-env F ...] (got {args[i]!r})",
                  file=sys.stderr)
            return 2
        try:
            with open(args[i + 1]) as f:
                hits += env_hits(parse_env_text(f.read()), f"{args[i][2:]} {args[i + 1]}")
        except OSError as err:
            print(f"REFUSED: cannot read {args[i + 1]}: {err}", file=sys.stderr)
            return 3
        i += 2
    if hits:
        print("REFUSED (K1, no dynamics token environment under fallback B): " + "; ".join(hits), file=sys.stderr)
        return 3
    print("env-clean")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if args[:1] == ["--env-check"]:
        return env_check(args[1:])
    if len(args) != 1:
        print("usage: python3 -m stage.l14static EXAM.json", file=sys.stderr)
        return 2
    try:
        with open(args[0]) as f:
            print(state(json.load(f)))
    except (OSError, ValueError) as err:
        print(str(err), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
