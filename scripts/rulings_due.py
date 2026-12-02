#!/usr/bin/env python3
"""Rulings due at this lineage (overseer's order, Nov 25 2026; worker jh-rulings-due).

D108 rule 11b made an episode sandbox "mandatory at lineage 11"; it was never built and nothing asked for it, so
lineage 11 froze and ran without it. This check makes a dated ruling a freeze gate:

  python3 scripts/rulings_due.py --lineage N [--at freeze|boundary|final] [--json] [--register R] [--log L]

1. loads the register `lineages/rulings-due.json` (one entry per dated obligation: source, quoted sentence, who ruled,
   when it is due, a proof a machine can run, its status);
2. selects what is due at N: an integer `due` <= N that is not superseded, plus the standing kinds ("every freeze"
   and "every boundary" at a freeze, "every boundary" at a boundary, "before every final" at a final);
3. runs each proof (`kind: cmd`: a bounded, read-only shell command run from the repo root with N, REPO, JH_ROOT in
   its environment, judged by `expect`: rc, stdout regex) and prints one line per obligation: OK / FAIL / MANUAL;
4. scans the decision log for sentences with a due phrase ("at lineage N", "mandatory at", "must not slip", ...)
   that no register entry and no reviewed ignore entry covers: each is UNCOVERED (a new ruling cannot be missed);
5. exits 1 on any FAIL, any MANUAL without a dated sign-off (`signed: {by, at, evidence}`), any UNCOVERED sentence,
   or a register error; 0 otherwise.

Every printed text passes through `redact()`: a task id (T plus 3-4 digits) is printed as T###, so no sealed task id is
ever printed. Proof commands must start with `timeout` and must not write (a lint refuses redirections to files,
rm/mv/cp/tee, sed -i, git writes, systemctl, kill, ssh, aws); the check itself writes nothing.
Read-only; never imported by the driver; not run by a timer.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
REGISTER = REPO / "lineages" / "rulings-due.json"
LOG = REPO / "docs" / "decisions" / "index.md"
JH_ROOT = os.environ.get("JH_ROOT", "/data/jane-hegemon")

# The due phrases (brief jh-rulings-due, item 1). A sentence of the decision log that matches one must be covered by a
# register entry or by a reviewed ignore entry.
DUE_PHRASES = [
    r"\bat lineage \d+",
    r"\bfrom lineage \d+",
    r"\bmandatory at\b",
    r"\bby (?:the )?lineage[- ]\d+(?:'s)? freeze",
    r"\bat the next boundary\b",
    r"\bmust not slip\b",
    r"\bdoes not slip\b",
    r"\breturns at lineage \d+",
    r"\bheld for lineage \d+",
    r"\bbefore any sealed final\b",
    r"\bevery freeze\b",
    r"\bevery boundary\b",
    r"\bbefore every final\b",
]
DUE_RE = re.compile("|".join(DUE_PHRASES), re.I)
STANDING = {"every freeze": {"freeze"}, "every boundary": {"freeze", "boundary"}, "before every final": {"final"}}
TID_RE = re.compile(r"\bT\d{3,4}\b")
# a proof command may not write: no file redirection, no file or process changes, nothing remote
WRITE_RE = re.compile(
    r"(?:^|[;&|(]\s*|\s)(?:rm|mv|cp|tee|dd|truncate|mkdir|touch|chmod|chown|kill|pkill|killall|systemctl|ssh|scp|aws|"
    r"curl|wget|sudo)\b|sed\s+-i|git\s+(?:push|commit|checkout|reset|clean|pull|fetch|stash|rebase|merge|worktree|"
    r"add|rm|tag|branch\s+-[dDmM])\b|(?<![0-9&])>(?!\s*/dev/null|&)|>>")


def redact(s: str) -> str:
    return TID_RE.sub("T###", str(s))


def norm(s: str) -> str:
    s = TID_RE.sub("t###", s)
    s = re.sub(r"[*`_]", "", s).replace("\u2019", "'").replace("\u2013", "-").replace("\u2014", "-")
    return re.sub(r"\s+", " ", s).strip().lower()


def fragments(quote: str) -> list[str]:
    return [f for f in (norm(x) for x in re.split(r"\.\.\.|\u2026", quote)) if len(f) >= 20]


# ---------- decision-log scan ----------
def segments(text: str):
    """Markdown blocks a sentence cannot cross: headings, list items, table rows, paragraphs. Yields
    [(line_no, text), ...] per block."""
    seg: list[tuple[int, str]] = []
    for i, raw in enumerate(text.splitlines(), 1):
        line = raw.rstrip()
        starts = (not line.strip() or line.lstrip().startswith(("#", "|", "- ", "* ", "<!--"))
                  or re.match(r"\s*\d+\.\s", line) or re.match(r"\s*\([a-z0-9]+\)\s", line))
        if starts and seg:
            yield seg
            seg = []
        if line.strip():
            seg.append((i, line.strip()))
            if line.lstrip().startswith(("#", "|")):
                yield seg
                seg = []
    if seg:
        yield seg


def sentences(text: str):
    """(line, sentence) for every sentence of the log."""
    out = []
    for seg in segments(text):
        joined, starts = "", []
        for ln, t in seg:
            starts.append((len(joined), ln))
            joined += t + " "
        pos = 0
        for m in re.finditer(r"(?<=[.!?])\s+(?=[*(`\"A-Z0-9])|$", joined):
            s = joined[pos:m.start()].strip()
            if s:
                ln = [l for off, l in starts if off <= pos][-1]
                out.append((ln, s))
            pos = m.end()
    return out


def due_sentences(text: str):
    return [(ln, s) for ln, s in sentences(text) if DUE_RE.search(s)]


def covers(quote: str, sent_norm: str) -> bool:
    for f in fragments(quote):
        if f in sent_norm or sent_norm in f:
            return True
    return False


def uncovered(text: str, reg: dict):
    quotes = [o.get("quote", "") for o in reg.get("obligations", [])]
    quotes += [q for o in reg.get("obligations", []) for q in o.get("also_quotes", [])]
    quotes += [i.get("quote", "") for i in reg.get("ignore", [])]
    frs = [q for q in quotes if q]
    out = []
    for ln, s in due_sentences(text):
        ns = norm(s)
        if not any(covers(q, ns) for q in frs):
            out.append((ln, s))
    return out


# ---------- register ----------
def signed_for(o: dict, sg: dict, n: int) -> bool:
    """A sign-off on a once-entry dated at a lineage holds for good; on a standing or `from` entry (shown again at every
    freeze) it holds only for the lineage it names: signed.lineage == n (jh-l12-rulingsdue: a lineage-12 signature must
    not pass lineage 13's freeze)."""
    if o.get("scope", "once") == "once" and isinstance(o.get("due"), int):
        return True
    return sg.get("lineage") == n


def valid_signoff(sg) -> bool:
    return bool(isinstance(sg, dict) and sg.get("by") and re.match(r"\d{4}-\d\d-\d\d", str(sg.get("at", "")))
                and sg.get("evidence"))


def load_register(path: Path) -> tuple[dict, list[str]]:
    reg = json.loads(path.read_text())
    errs = []
    ids = set()
    for o in reg.get("obligations", []):
        oid = o.get("id")
        if not oid or oid in ids:
            errs.append(f"register: missing or duplicate id {oid!r}")
        ids.add(oid)
        for k in ("source", "quote", "who", "due", "proof", "status"):
            if k not in o:
                errs.append(f"register: {oid}: no {k!r}")
        due = o.get("due")
        if not (isinstance(due, int) or due in STANDING):
            errs.append(f"register: {oid}: due {due!r} is not a lineage number or one of {sorted(STANDING)}")
        p = o.get("proof") or {}
        if p != "manual" and p.get("kind") == "cmd":
            cmd = p.get("cmd", "")
            if not re.match(r"\s*timeout\s+\d+", cmd):
                errs.append(f"register: {oid}: proof command is not bounded (must start with `timeout N`)")
            if WRITE_RE.search(cmd):
                errs.append(f"register: {oid}: proof command looks like it writes (refused by the read-only lint)")
        elif p != "manual" and p.get("kind") != "manual":
            errs.append(f"register: {oid}: proof kind {p.get('kind')!r} unknown (cmd or manual)")
        st = o.get("status") or {}
        if st.get("state") == "superseded" and not st.get("superseded_by"):
            errs.append(f"register: {oid}: superseded needs superseded_by (the ruling that replaces it)")
        if st.get("state") == "closed" and not (st.get("reason") and isinstance(due, int)
                                                 and o.get("scope", "once") == "once"):
            errs.append(f"register: {oid}: closed is only for a once-entry dated at a lineage, with a reason")
        sg = o.get("signed")
        if sg is not None and not valid_signoff(sg):
            errs.append(f"register: {oid}: signed needs by, at (a date) and evidence")
    for i in reg.get("ignore", []):
        if not (i.get("quote") and i.get("reason") and (i.get("reviewed") or {}).get("by")):
            errs.append(f"register: ignore entry without quote, reason or reviewed.by: {redact(str(i)[:80])}")
    return reg, errs


def selected(o: dict, n: int, at: str) -> bool:
    """Due at lineage n at this point. An entry with "phase": "after-draw" (its proof exists only once the Vault has
    drawn: a purge listing of the sealed set, the draw's size) is not asked at the freeze, which runs before the draw,
    but at `--at after-draw` (selected there as at a freeze)."""
    # superseded: a later ruling replaces it; closed: a once-entry of an ended lineage that was neither met nor
    # replaced (historical, lapsed), closed by a register commit with its reason. Neither is selected again.
    if (o.get("status") or {}).get("state") in ("superseded", "closed"):
        return False
    after = o.get("phase") == "after-draw"
    if at == "after-draw":
        if not after:
            return False
        at = "freeze"
    elif after and at == "freeze":
        return False
    due = o.get("due")
    if isinstance(due, int):
        return due <= n
    return at in STANDING.get(due, set())


def is_manual(o: dict) -> bool:
    p = o.get("proof")
    return p == "manual" or (isinstance(p, dict) and p.get("kind") == "manual")


def run_proof(o: dict, n: int, repo: Path = REPO) -> tuple[str, str]:
    p = o["proof"]
    env = dict(os.environ, N=str(n), REPO=str(repo), JH_ROOT=JH_ROOT, GIT_TERMINAL_PROMPT="0", PAGER="cat")
    try:
        r = subprocess.run(["bash", "-c", p["cmd"]], cwd=repo, env=env, capture_output=True, text=True,
                           timeout=int(p.get("timeout", 120)) + 10, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        return "FAIL", "proof timed out"
    out = (r.stdout or "").strip()
    exp = p.get("expect") or {"rc": 0}
    ok = True
    why = []
    if "rc" in exp and r.returncode != exp["rc"]:
        ok = False
        why.append(f"rc {r.returncode} (want {exp['rc']})")
    if "stdout_re" in exp and not re.search(exp["stdout_re"], out, re.M):
        ok = False
        why.append(f"stdout does not match /{exp['stdout_re']}/")
    lines = out.splitlines() or (r.stderr or "").strip().splitlines()
    tail = lines[-1] if lines else ""
    return ("OK" if ok else "FAIL"), ("; ".join(why) + (" | " if why else "") + tail)[:220]


def check(n: int, at: str, reg_path: Path, log_path: Path, run=True, repo: Path = REPO) -> dict:
    reg, errs = load_register(reg_path)
    rows = []
    for o in reg.get("obligations", []):
        if not selected(o, n, at):
            continue
        if is_manual(o):
            show = o["proof"].get("show", "") if isinstance(o["proof"], dict) else ""
            sg = o.get("signed")
            if valid_signoff(sg) and signed_for(o, sg, n):
                res = ("MANUAL-SIGNED", f"signed {sg['by']} {sg['at']}: {sg['evidence']}")
            elif valid_signoff(sg):
                res = ("MANUAL", f"signed for lineage {sg.get('lineage', '?')}, not {n} (a standing entry is shown again "
                                  f"at every lineage); show: {show}")
            else:
                res = ("MANUAL", "show: " + show)
        else:
            res = run_proof(o, n, repo) if run else ("SKIPPED", "")
        rows.append({"id": o["id"], "due": o["due"], "result": res[0], "detail": redact(res[1]),
                     "source": redact(o.get("source", {}).get("ref", "")), "what": redact(o.get("what", ""))})
    unc = uncovered(log_path.read_text(), reg)
    fail = [r for r in rows if r["result"] == "FAIL"]
    man = [r for r in rows if r["result"] == "MANUAL"]
    ok = not (fail or man or unc or errs)
    return {"lineage": n, "at": at, "ok": ok, "rows": rows, "errors": [redact(e) for e in errs],
            "uncovered": [{"line": ln, "sentence": redact(s[:300])} for ln, s in unc],
            "counts": {k: sum(1 for r in rows if r["result"] == k) for k in ("OK", "FAIL", "MANUAL", "MANUAL-SIGNED")}
            | {"uncovered": len(unc), "selected": len(rows), "register": len(reg.get("obligations", []))}}


def routine_has_own_code(path: Path) -> bool:
    """D99 note 7: a package's routine.py that is only a docstring, imports and `class Routine(<kit class>): pass`
    (the kit's generic routine, configured by the package) carries no routine code of its own. Anything else does."""
    import ast  # noqa: PLC0415
    try:
        body = ast.parse(path.read_text()).body
    except (OSError, SyntaxError, ValueError):
        return True
    for node in body:
        if isinstance(node, ast.Expr) and isinstance(getattr(node, "value", None), ast.Constant):
            continue                                       # the docstring
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            continue
        if isinstance(node, ast.ClassDef) and all(
                isinstance(b, ast.Pass) or (isinstance(b, ast.Expr) and isinstance(b.value, ast.Constant))
                for b in node.body) and not node.decorator_list:
            continue
        return True
    return False


def first_time_tids(exam: dict) -> list[str]:
    """Every first-time task an exam names before or after the draw: first_time.tasks, first_time.dev and
    first_time_carry.tasks (keys of a dict or items of a list)."""
    def ids(v):
        return list(v.keys()) if isinstance(v, dict) else [x for x in (v or []) if isinstance(x, str)]
    ft = exam.get("first_time") or {}
    carry = exam.get("first_time_carry") or {}
    out = ids(ft.get("tasks")) + ids(ft.get("dev")) + ids(carry.get("tasks") if isinstance(carry, dict) else carry)
    return sorted(set(out))


ISOLATION = {"episode_sandbox": "bwrap", "task_package_text": "stripped"}
ISOLATION_FILE = "/data/jane-hegemon/fleet/cell-isolation.json"


def probe(argv: list[str]) -> int:
    """Read-only helpers for proof commands (so a proof needs no `>` and no inline code):
      probe key FILE DOTTED.PATH (--exists | --absent | --eq JSON | --in JSON-LIST | --ge NUM | --len-ge NUM)
      probe ft-routines EXAM [FROM]   D99 note 7: no first-time task authored for lineage FROM (12) or later has
                                      routine code of its own (ramp tasks keep theirs: 'first-time on a task routine')
      probe isolation EXAM KEY        episode_sandbox bwrap / task_package_text stripped, by the exam key or by the
                                      operator file's entry for the exam's real path (JH_CELL_ISOLATION_FILE)
      probe wave-fit N                D131 r9: lineage N's capacity plan nights_max fits the night cap
                                      (scripts/capacity_plan.py fit_lines; the plan's optional `fit_measured` block
                                      replaces the lineage-11 measured night model)
    Exit 0 when it holds, 1 when not (or the file is missing). Prints the value found (redacted)."""
    if argv[:1] == ["ft-routines"] and len(argv) in (2, 3):
        frm = int(argv[2]) if len(argv) == 3 else 12
        try:
            exam = json.loads(Path(argv[1]).read_text())
        except (OSError, ValueError) as e:
            print(f"probe: cannot read {argv[1]}: {type(e).__name__}")
            return 1
        tids = first_time_tids(exam)
        seen = new = own_new = ramp_own = 0
        for t in tids:
            d = REPO / "tasks" / t
            if not (d / "task.json").is_file():
                continue                                   # sealed or not in this checkout: never opened
            seen += 1
            try:
                af = json.loads((d / "task.json").read_text()).get("authored_for")
            except (OSError, ValueError):
                af = None
            own = (d / "routine.py").is_file() and routine_has_own_code(d / "routine.py")
            if isinstance(af, int) and af >= frm:
                new += 1
                own_new += own
            else:
                ramp_own += own
        print(f"first-time tasks in the checkout: {seen} of {len(tids)}; authored for lineage {frm}+: {new}, with routine "
              f"code of their own: {own_new}; carried from the ramp with a task routine ('first-time on a task "
              f"routine'): {ramp_own}")
        return 0 if seen and own_new == 0 else 1
    if argv[:1] == ["isolation"] and len(argv) == 3 and argv[2] in ISOLATION:
        key, want = argv[2], ISOLATION[argv[2]]
        try:
            exam = json.loads(Path(argv[1]).read_text())
        except (OSError, ValueError) as e:
            print(f"probe: cannot read {argv[1]}: {type(e).__name__}")
            return 1
        f = Path(os.environ.get("JH_CELL_ISOLATION_FILE") or ISOLATION_FILE)
        try:
            ent = (json.loads(f.read_text()) or {}).get(os.path.realpath(argv[1])) or {} if f.is_file() else {}
        except ValueError:
            ent = {}
        v, how = (exam.get(key), "exam key") if exam.get(key) is not None else (ent.get(key), f"operator file {f}")
        print(f"{key} = {json.dumps(v)} ({how if v is not None else 'neither the exam key nor the operator file'})"
              f" -> {'holds' if v == want else 'does not hold'}")
        return 0 if v == want else 1
    if argv[:1] == ["wave-fit"] and len(argv) == 2 and argv[1].isdigit():
        n = int(argv[1])
        plan_p, exam_p = REPO / f"lineages/lineage-{n}/capacity-plan.json", REPO / f"pack/exams/lineage-{n}.json"
        try:
            plan, exam = json.loads(plan_p.read_text()), json.loads(exam_p.read_text())
            k = int((plan.get("override") or {})["nights_max"])
        except (OSError, ValueError, KeyError, TypeError) as e:
            print(f"probe: no nights_max in {plan_p.relative_to(REPO)} or no exam: {type(e).__name__}")
            return 1
        spec = importlib.util.spec_from_file_location("capacity_plan_rd", REPO / "scripts" / "capacity_plan.py")
        cp = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cp)
        lanes = int((((plan.get("gpu") or {}).get("kinds") or {}).get("4500") or {}).get("lanes") or 96)
        meas = plan.get("fit_measured") if isinstance(plan.get("fit_measured"), dict) else None
        mc = cp.max_cells_of(REPO / "jane" / "skills" / "crystallizer" / "recipe.json")
        ok, lines = cp.fit_lines(exam, k, lanes, mc, None, measured=meas)   # the exam's cap (120 without night.cap_min)
        print(redact(f"nights_max {k}, {lanes} lanes, night model: {'the plan fit_measured' if meas else 'lineage 11 measured (capacity_plan.MEASURED)'}"))
        print(redact("\n".join(lines[-2:])))
        return 0 if ok else 1
    if len(argv) < 4 or argv[0] != "key":
        print("usage: probe key FILE PATH (--exists|--absent|--eq JSON|--in JSON|--ge NUM)", file=sys.stderr)
        return 2
    _, f, path, op, *rest = argv
    try:
        v = json.loads(Path(f).read_text())
    except (OSError, ValueError) as e:
        print(f"probe: cannot read {f}: {type(e).__name__}")
        return 1
    found = True
    for part in path.split("."):
        if isinstance(v, dict) and part in v:
            v = v[part]
        elif isinstance(v, list) and part.isdigit() and int(part) < len(v):
            v = v[int(part)]
        else:
            found = False
            v = None
            break
    arg = rest[0] if rest else None
    ok = {"--exists": lambda: found, "--absent": lambda: not found,
          "--eq": lambda: found and v == json.loads(arg),
          "--in": lambda: found and v in json.loads(arg),
          "--ge": lambda: found and isinstance(v, (int, float)) and v >= float(arg),
          "--len-ge": lambda: found and hasattr(v, "__len__") and len(v) >= int(arg)}.get(op)
    if ok is None:
        print(f"probe: unknown op {op}", file=sys.stderr)
        return 2
    res = ok()
    shown = (f"{type(v).__name__} of {len(v)}" if isinstance(v, (dict, list)) else json.dumps(v)[:160]) if found else "(absent)"
    print(redact(f"{f}:{path} = {shown} -> {'holds' if res else 'does not hold'}"))
    return 0 if res else 1


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["probe"]:
        return probe(argv[1:])
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--lineage", type=int, required=True)
    ap.add_argument("--at", choices=["freeze", "after-draw", "boundary", "final"], default="freeze",
                    help="freeze (before the Vault draws; scripts/freeze.sh), after-draw (the entries marked phase "
                         "after-draw, once the draw and the driver's purge are done), boundary, final")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--register", default=str(REGISTER))
    ap.add_argument("--log", default=str(LOG), help="decision log scanned for uncovered due sentences")
    ap.add_argument("--repo", default=str(REPO), help="tree the proofs run in (default: this checkout)")
    ap.add_argument("--no-run", action="store_true", help="list what is due without running proofs (exit 1 as if each failed)")
    a = ap.parse_args(argv)
    # re-entry guard: a proof must never call this check again
    if os.environ.get("JH_RULINGS_DUE_ACTIVE"):
        print("rulings_due: refused: called from inside its own proof (re-entry)", file=sys.stderr)
        return 2
    os.environ["JH_RULINGS_DUE_ACTIVE"] = "1"
    res = check(a.lineage, a.at, Path(a.register), Path(a.log), run=not a.no_run, repo=Path(a.repo))
    if a.json:
        print(json.dumps(res, indent=1))
    else:
        for e in res["errors"]:
            print(f"ERROR     {e}")
        for r in res["rows"]:
            print(f"{r['result']:<9} {r['id']:<22} due {str(r['due']):<18} {r['what'][:90]} | {r['detail']}")
        for u in res["uncovered"]:
            print(f"UNCOVERED docs/decisions/index.md:{u['line']}: {u['sentence'][:200]}")
        c = res["counts"]
        print(f"== rulings due at lineage {a.lineage} ({a.at}): {c['selected']} selected of {c['register']}; OK {c['OK']}, "
              f"FAIL {c['FAIL']}, MANUAL unsigned {c['MANUAL']}, MANUAL signed {c['MANUAL-SIGNED']}; uncovered due "
              f"sentences {c['uncovered']}; register errors {len(res['errors'])} -> {'PASS' if res['ok'] else 'FAIL'}")
    return 0 if res["ok"] and not a.no_run else 1


if __name__ == "__main__":
    sys.exit(main())
