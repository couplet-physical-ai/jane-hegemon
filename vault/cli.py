"""`python -m vault {draw,register-rule,release,verify,check-overlap}`. Prints counts only; logs every call."""
from __future__ import annotations

import argparse
import sys

from . import core
from .store import Store, VaultError


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python -m vault", description="Sealed held-out for the Hegemon<->Jane loop.")
    p.add_argument("--digests", default=None, help="digest dir (default: vault/digests in this checkout)")
    sub = p.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("draw", help="draw + seal a lineage's held-out set")
    d.add_argument("--lineage", required=True)
    d.add_argument("--scenarios", required=True, help="file: one P4a/<cond>/<profile> per line, or a JSON array")
    d.add_argument("--reps", type=int, default=3)
    d.add_argument("--avoid", default=None, help="JSON seed list used outside the Vault (stage/seedcheck.py): never drawn")
    r = sub.add_parser("register-rule", help="record RUN/ADOPTION-RULE.md sha256 + mtime before final")
    r.add_argument("--lineage", required=True)
    r.add_argument("--rule", required=True)
    rel = sub.add_parser("release", help="the one held-out touch, inside final")
    rel.add_argument("--lineage", required=True)
    rel.add_argument("--run", required=True)
    v = sub.add_parser("verify", help="S3 blob exists and matches the digest (no decryption)")
    v.add_argument("--lineage", required=True)
    o = sub.add_parser("check-overlap", help="sealed seeds vs a seed list, compared inside the Vault: a count and "
                                             "PASS/FAIL only, never a seed (scripts/freeze.sh, D40)")
    o.add_argument("--lineage", required=True)
    o.add_argument("--against", required=True, help="JSON seed list (or stage/seedcheck.py's used.json)")
    o.add_argument("--scope", choices=["lineage", "ledger"], default="lineage",
                   help="lineage: this lineage's drawn held-out seeds (default); ledger: every seed ever drawn")
    return p


def main(argv: list[str] | None = None, *, store: Store | None = None, rand=None) -> int:
    args = build_parser().parse_args(argv)
    digests = core.Digests(args.digests)
    store = store or Store()
    entry = {"cmd": args.cmd, "lineage": args.lineage}
    try:
        core.check_lineage(args.lineage)
    except VaultError as e:
        print(f"vault {args.cmd}: refused: {e}", file=sys.stderr)
        return e.exit_code
    try:
        if args.cmd == "draw":
            entry["scenarios_file"] = args.scenarios
            scen = core.read_scenarios(args.scenarios)
            kw = {"rand": rand} if rand else {}
            if args.avoid:
                entry["avoid_file"] = args.avoid
                kw["avoid"] = core.read_seed_list(args.avoid)
            res = core.draw(args.lineage, scen, args.reps, store=store, digests=digests, **kw)
            msg = (f"drew lineage {args.lineage}: {res['tokens']} scenarios x {res['reps']} reps = {res['cells']} cells, "
                   f"sealed; digest {digests.path(args.lineage)}, tokens {digests.tokens_path(args.lineage)}"
                   + (f"; {res['avoided']} used held-out-block seeds avoided" if args.avoid else ""))
            if not args.avoid:
                res.pop("avoided", None)
        elif args.cmd == "register-rule":
            entry["rule"] = args.rule
            res = core.register_rule(args.lineage, args.rule, digests=digests)
            res = {"sha256": res["sha256"], "mtime": res["mtime"], "ts": res["ts"]}
            msg = f"registered rule for lineage {args.lineage}: sha256 {res['sha256']}, mtime {res['mtime']}"
        elif args.cmd == "release":
            entry["run"] = args.run
            res = core.release(args.lineage, args.run, store=store, digests=digests)
            msg = f"released lineage {args.lineage}: {res['tokens']} tokens, {res['cells']} cells -> {res['path']}"
            res = {"tokens": res["tokens"], "cells": res["cells"]}
        elif args.cmd == "check-overlap":
            entry.update(against=args.against, scope=args.scope)
            res = core.check_overlap(args.lineage, core.read_seed_list(args.against), store=store, scope=args.scope)
            msg = (f"check-overlap lineage {args.lineage} ({args.scope}): {res['overlap']} of {res['sealed']} sealed seeds "
                   f"in the against set ({res['against']} seeds): PASS")
        else:
            res = core.verify(args.lineage, store=store, digests=digests)
            msg = (f"verified lineage {args.lineage}: blob present, SSE-KMS, ciphertext sha256 matches; "
                   f"{res['tokens']} tokens, {res['cells']} cells, released {res['released']}x")
    except VaultError as e:
        kind = type(e).__name__
        _log(digests, args.lineage, {**entry, "ok": False, "error": kind, "reason": str(e)[:400]})
        print(f"vault {args.cmd}: {kind}: {e}", file=sys.stderr)
        return e.exit_code
    _log(digests, args.lineage, {**entry, "ok": True, "result": res})
    print(msg)
    return 0


def _log(digests: core.Digests, lineage: str, entry: dict) -> None:
    try:
        digests.log(lineage, entry)
    except OSError as e:
        print(f"vault: could not write the call log: {e}", file=sys.stderr)
