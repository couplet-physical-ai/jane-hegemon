"""`python -m vault {draw,register-rule,release,verify,check-overlap,ft-draw,ft-release,ft-verify,ft-carry}`. Prints counts
only; logs every call. The ft-* commands are the first-time split (D44, vault/firsttime.py)."""
from __future__ import annotations

import argparse
import sys

import json
from pathlib import Path

from . import core
from . import firsttime as ftv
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
    fd = sub.add_parser("ft-draw", help="first-time split (D44): draw the held-out tasks, seal their packages + cells, "
                                         "write the exam's dev TIDs, R and tolerances (scripts/freeze.sh)")
    fd.add_argument("--lineage", required=True)
    fd.add_argument("--exam", required=True, help="pack/exams/lineage-N.json with a first_time block (rewritten in place)")
    fd.add_argument("--tasks-dir", default="tasks")
    fd.add_argument("--avoid", default=None, help="JSON seed list used outside the Vault: never drawn")
    fr = sub.add_parser("ft-release", help="the first-time held-out touch, inside final")
    fr.add_argument("--lineage", required=True)
    fr.add_argument("--run", required=True)
    fv = sub.add_parser("ft-verify", help="the first-time blob exists and matches its digest")
    fv.add_argument("--lineage", required=True)
    fc = sub.add_parser("ft-carry", help="graduation: a lineage without a final carries its never-scored held-out "
                                         "first-time tasks into the next lineage's draw")
    fc.add_argument("--lineage", required=True)
    fc.add_argument("--dest", required=True, help="tasks dir to write the packages into")
    return p


def write_ft_exam(exam_path: str, lineage: str, res: dict, digests: core.Digests) -> None:
    """The exam after the first-time draw: dev TIDs, R, the plan, the split record, the tokens file; the held-out tasks
    leave first_time.tasks (their packages are sealed). Idempotent for the same draw."""
    p = Path(exam_path)
    e = json.loads(p.read_text())
    b = e["first_time"]
    dev = res["dev"]
    b["tasks"] = {t: b["tasks"][t] for t in dev}
    b["dev"] = dev
    b["reps"] = res["R"]
    b["heldout_reps"] = res["R"]
    b.setdefault("dev_on_reps", [0])
    b["plan"] = res["plan"]
    b["split_draw"] = {"n": len(dev) + res["heldout_tasks"], "heldout": res["heldout_tasks"], "dev": len(dev),
                       "seed_sha256": res["split_seed_sha256"], "vault": res["vault"],
                       "method": "random.Random(split_seed).sample(sorted(validated TIDs), heldout); the seed is "
                                 "sealed, published at the final's release"}
    if res.get("sealed_carried"):   # D72: counts only; the carried tasks were never named in the exam
        k = res["sealed_carried"]
        b["split_draw"].update({
            "sealed_carried": k, "sealed_from_lineage": res["sealed_from"],
            "method": f"the {k} task(s) carried sealed from lineage {res['sealed_from']} are held out first (D72; their "
                      f"packages never left the Vault); random.Random(split_seed).sample(sorted(other TIDs), heldout - "
                      f"{k}) draws the rest; the seed is sealed, published at the final's release"})
    if res.get("stratified"):   # D99: counts only
        b["split_draw"].update({**res["stratified"], "method": "family-stratified (D99): every family present holds "
                                f"out {res['stratified']['heldout_per_family']} task(s) (carried sealed ones first), one "
                                "random.Random(split_seed) over the families in ascending order; the seed is sealed, "
                                "published at the final's release"})
    if res["plan"].get("fallback"):
        b["split_draw"]["fallback"] = res["plan"]["fallback"]
    b["heldout_tokens_file"] = str(ftv.tokens_path(digests, lineage).relative_to(Path.cwd())) \
        if ftv.tokens_path(digests, lineage).is_relative_to(Path.cwd()) else str(ftv.tokens_path(digests, lineage))
    p.write_text(json.dumps(e, indent=1) + "\n")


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
        elif args.cmd == "ft-draw":
            from stage import firsttime as FT  # noqa: PLC0415
            entry.update(exam=args.exam, tasks_dir=args.tasks_dir)
            e = json.loads(Path(args.exam).read_text())
            b = FT.block(e)
            if b is None:
                raise core.Refused(f"{args.exam} has no first_time block")
            kw = {"rand": rand} if rand else {}
            if args.avoid:
                kw["avoid"] = core.read_seed_list(args.avoid)
            sc = FT.sealed_carry(e)
            if sc:   # D72: lineage m's never-scored held-out tasks, from its sealed blob (in memory), held out first
                entry["sealed_carry"] = {"lineage": str(sc["lineage"]), "tasks": int(sc["tasks"])}
                try:
                    FT.split_sizes(len(b["tasks"]) + int(sc["tasks"]), b.get("draw"), sealed=int(sc["tasks"]))
                except FT.FirstTimeError as err:
                    raise core.Refused(str(err)) from err
                kw["sealed"] = ftv.sealed_carried(str(sc["lineage"]), args.lineage, int(sc["tasks"]), store=store,
                                                  digests=digests)
                kw["sealed_from"] = str(sc["lineage"])
            full = json.loads(Path(args.exam).read_text())
            from stage import families as FAM  # noqa: PLC0415
            if FAM.era2(full):   # D99: every family present holds out at least one task (a family-stratified draw)
                specs = {**b["tasks"], **{t: s["spec"] for t, s in (kw.get("sealed") or {}).items()}}
                kw["strata"] = FAM.strata_of(full, specs)
                kw["heldout_per_family"] = FAM.params(full)["ft_split"]["heldout"]
                entry["stratified"] = {"families": len(set(kw["strata"].values())),
                                       "heldout_per_family": kw["heldout_per_family"]}
            res = ftv.draw(args.lineage, b["tasks"], Path(args.tasks_dir),
                           lambda dev, held, specs: FT.plan_power(full, dev, held, specs), store=store, digests=digests,
                           draw_cfg=b.get("draw"), **kw)
            write_ft_exam(args.exam, args.lineage, res, digests)
            p = res["plan"]
            msg = (f"first-time split lineage {args.lineage}: {len(res['dev'])} dev task(s), {res['heldout_tasks']} "
                   f"held-out task(s) sealed ({res['tokens']} scenarios x R {res['R']} = {res['cells']} cells); R {res['R']}, "
                   f"SE_K {p['se_k']}, SE_F {p['se_f']}, tol_K {p['tol_k']}, tol_F {p['tol_f']}, held-out tol_K "
                   f"{p['tol_k_heldout']}, tol_F {p['tol_f_heldout']}; first-time dev cells/library "
                   f"{p['ft_dev_cells_per_library']} = {p['cost_frac']} of known {p['known_dev_cells_per_library']}"
                   + (" (OVER the budget fraction: min reps)" if p["over_budget"] else "")
                   + (f"; {res['sealed_carried']} of the held-out carried sealed from lineage {res['sealed_from']}"
                      if res.get("sealed_carried") else "")
                   + (f"; fallback {p['fallback']}: {p['note']}; MDE80 F {p['mde80_f']}" if p.get("fallback") else ""))
            res = {k: res[k] for k in ("heldout_tasks", "R", "tokens", "cells", "split_seed_sha256", "vault")} | \
                {"dev": len(res["dev"]), "plan": p} | \
                ({"sealed_carried": res["sealed_carried"]} if res.get("sealed_carried") else {})
        elif args.cmd == "ft-release":
            entry["run"] = args.run
            res = ftv.release(args.lineage, args.run, store=store, digests=digests)
            msg = f"released lineage {args.lineage}'s first-time held-out: {res['tasks']} task(s), {res['tokens']} tokens"
            res = {"tasks": res["tasks"], "tokens": res["tokens"]}
        elif args.cmd == "ft-verify":
            res = ftv.verify(args.lineage, store=store, digests=digests)
            msg = (f"verified lineage {args.lineage}'s first-time blob: {res['tasks']} sealed task(s), {res['tokens']} "
                   f"tokens, {res['cells']} cells, released {res['released']}x")
        elif args.cmd == "ft-carry":
            entry["dest"] = args.dest
            res = ftv.carry(args.lineage, Path(args.dest), store=store, digests=digests)
            msg = f"carried {res['tasks']} never-scored first-time held-out task(s) of lineage {args.lineage}: {','.join(res['tids'])}"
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
