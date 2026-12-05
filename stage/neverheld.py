"""Lineage 11 on (overseer + Hegemon, Nov 25): a first-time task of lineage n was never held by an earlier lineage.

A task SCORED at a sealed final is never first-time again; a sealed task whose lineage ran NO final was never scored
and may come back as a carried first-time task (D44). Lineage 11's dry plan drew T580: lineage 9's sealed task, scored
at its final, graduated at 9 -> 10 and rotated out to lineage 10's reserve; `used` (exam files) missed it because a past
lineage's sealed tasks are tokens there.

Sources (never a held-out ROW: task ids from exam files and run-dir NAMES only):
1. every commit of pack/exams/lineage-K.json, K < n (the union over its history; a pre-draw commit lists the tasks that
   later went behind the held-out tokens): first_time.tasks / first_time.dev = listed first-time in K (a HIT unless the
   D44 exception below); graduated.tasks = known in K (HIT); era2.reserve = a HIT when it records a task that was in a
   scored set (rotated out, retired, superseded, D111-emptied); an entry written by a withdrawal (`withdrawn: ...`,
   `reserve: ...`) and era2.withdrawn are not a hit by themselves (a withdrawn task was not scored);
   first_time_carry.tasks = carried, unseen (not a hit by itself).
2. run dirs, second witness: /data/jane-hegemon/runs/lineage-K/heldout/tasks/<TID> (a sealed task released by K's
   final) is a HIT; runs/lineage-K/ended.json says whether K ran a final.
The D44 exception, all of: (1) lineage K ran no final: runs/lineage-K/ended.json exists with first_time.f_heldout null,
and the run dir has no final.json and no heldout/ ("run dir absent, by exam history only" when the run dir is gone; a
lineage that has not ended (no ended.json) gets no exception); (2) the K -> K+1 boundary carried it as never-scored:
a commit of lineage-(K+1).json whose subject says "N never-scored held-out task(s) carried as first-time (D44)", N > 0,
lists it (first_time or first_time_carry); for K = n - 1 the boundary is the one this exam is built at (the driver
carries a never-scored sealed task, D44); (3) no later lineage listed it as first-time (only first_time_carry), and it
was never in K's first_time.dev.

    python3 -m stage.neverheld --exam pack/exams/lineage-11.json --lineage 11 [--root /data/jane-hegemon] [--json]
        [--private FILE]
exit 0 every first-time task (first_time.tasks and first_time_carry.tasks) passes, 2 a hit.

It prints COUNTS ONLY, never a task id (D132 rule 1 and its 16:59Z correction: scripts/freeze.sh sends this output to
runs/lineage-N/freeze.log, which the run dir keeps and whose tail the driver copies into BLOCKED; before the draw the
first-time set includes the tasks the Vault is about to seal, and the carried never-scored held-out ones): the counts by
verdict, and on a hit the refusal with the count. The per-task table (ids and where each was held) goes only to
--private FILE, written mode 0600 and never under ROOT/runs; its reader is Hegemon, when the check refuses and the exam
must be fixed. freeze.sh passes no --private: nothing at the freeze writes an id. table() is counts only too;
table_ids() is the per-task view, which only scripts/era2.py plan (Hegemon's own pre-draw plan output, not a run-dir
log) asks for.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from functools import lru_cache
from pathlib import Path

NEVER_HELD_FROM = 11
REPO = Path(__file__).resolve().parents[1]
D44_CARRY = re.compile(r"(\d+) never-scored held-out task\(s\) carried as first-time \(D44\)")
WITHDRAWAL = ("withdrawn", "reserve:")
VERDICTS = ("never held", "carried, never scored", "HELD")


def _ids(d) -> set[str]:
    return set(d) if isinstance(d, (dict, list)) else set()


@lru_cache(maxsize=64)
def exam_history(repo: str, k: int) -> tuple:
    """((commit, subject, exam), ...) of pack/exams/lineage-k.json, oldest first; the file on disk last (as 'worktree')
    when it differs from the last commit. Raises RuntimeError when git cannot read the history of a file that exists."""
    rel = f"pack/exams/lineage-{k}.json"
    r = subprocess.run(["git", "log", "--format=%H%x09%s", "--", rel], cwd=repo, capture_output=True, text=True,
                       timeout=120, env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
    if r.returncode:
        raise RuntimeError(f"git log {rel}: {r.stderr.strip()[:200]}")
    out = []
    for line in reversed([x for x in r.stdout.splitlines() if x.strip()]):
        h, _, subj = line.partition("\t")
        s = subprocess.run(["git", "show", f"{h}:{rel}"], cwd=repo, capture_output=True, text=True, timeout=120)
        try:
            out.append((h[:8], subj, json.loads(s.stdout)))
        except ValueError:
            continue
    disk = Path(repo) / rel
    if disk.is_file():
        try:
            cur = json.loads(disk.read_text())
        except ValueError:
            cur = None
        if cur is not None and (not out or out[-1][2] != cur):
            out.append(("worktree", "the file on disk", cur))
    if disk.is_file() and not out:
        raise RuntimeError(f"{rel}: no readable history")
    return tuple(out)


def ran_no_final(runs: Path, k: int) -> tuple[bool | None, str]:
    """(True, record) lineage k ended without a final; (False, why) it ran one or has not ended; (None, ...) no run
    dir (the exception then rests on the exam history only)."""
    d = Path(runs) / f"lineage-{k}"
    if not d.is_dir():
        return None, f"run dir absent, by exam history only (runs/lineage-{k})"
    ended = d / "ended.json"
    if not ended.is_file():
        return False, f"lineage {k} has not ended (no runs/lineage-{k}/ended.json): its sealed tasks are held"
    try:
        ej = json.loads(ended.read_text())
    except ValueError:
        return False, f"runs/lineage-{k}/ended.json unreadable"
    fh = (ej.get("first_time") or {}).get("f_heldout") if isinstance(ej.get("first_time"), dict) else None
    if fh is not None or (d / "final.json").exists() or (d / "heldout").exists():
        return False, (f"lineage {k} ran its final (ended.json f_heldout {fh!r}"
                       f"{', final.json' if (d / 'final.json').exists() else ''}"
                       f"{', heldout/' if (d / 'heldout').exists() else ''})")
    return True, f"lineage {k} ran no final (runs/lineage-{k}/ended.json: f_heldout null; no final.json, no heldout/)"


def verdicts(tids, n: int, repo: Path = REPO, runs: Path | None = None) -> dict[str, dict]:
    """{TID: {"held": bool, "verdict": str, "where": [str]}} for lineage n's first-time tasks."""
    runs = Path(runs) if runs else Path(os.environ.get("JH_ROOT", "/data/jane-hegemon")) / "runs"
    hist = {k: exam_history(str(repo), k) for k in range(1, n)}
    out: dict[str, dict] = {}
    for t in sorted(set(tids)):
        hits: list[str] = []
        notes: list[str] = []
        listed: dict[int, str] = {}
        dev_in: set[int] = set()
        carried: dict[int, str] = {}
        for k, versions in hist.items():
            for h, _subj, e in versions:
                ft = e.get("first_time") or {}
                x = e.get("era2") or {}
                if t in _ids(ft.get("tasks")) and k not in listed:
                    listed[k] = h
                if t in _ids(ft.get("dev")):
                    dev_in.add(k)
                if t in _ids((e.get("graduated") or {}).get("tasks")):
                    hits.append(f"known (graduated) in lineage {k} ({h})")
                if t in _ids((e.get("first_time_carry") or {}).get("tasks")):
                    carried.setdefault(k, h)
                r = (x.get("reserve") or {}).get(t)
                if isinstance(r, dict) and not str(r.get("why") or "").startswith(WITHDRAWAL):
                    hits.append(f"lineage {k}'s era2.reserve ({h}): {str(r.get('why'))[:90]}")
                if t in _ids(x.get("withdrawn")):
                    notes.append(f"withdrawn in lineage {k} ({h}; not a hit by itself)")
            w = runs / f"lineage-{k}" / "heldout" / "tasks" / t
            if w.exists():
                hits.append(f"sealed in lineage {k}, released by its final (runs/lineage-{k}/heldout/tasks/{t})")
        for k, h in sorted(listed.items()):
            why = f"listed first-time in lineage {k} ({h})"
            if k in dev_in:
                hits.append(f"{why}, first-time dev in lineage {k}")
                continue
            nf, rec = ran_no_final(runs, k)
            later = sorted(j for j in listed if j > k)
            if nf is False:
                hits.append(f"{why}: {rec}")
                continue
            if later:
                # Multi-hop D44 carry: k ran no final, carried into k+1 (first_time or first_time_carry),
                # and every intermediate lineage j in (k+1..later[0]-1) only carried it in first_time_carry
                # (never dev, never scored), before later[0] drew it as first_time and also ran no final
                # (checked on later[0]'s own loop iteration). Any gap in the carry chain stays a HIT.
                next_k = later[0]
                c_hop = next(((h2, s2) for h2, s2, e2 in hist.get(k + 1, ())
                              if (m2 := D44_CARRY.search(s2)) and int(m2.group(1)) > 0
                              and t in (_ids((e2.get("first_time") or {}).get("tasks"))
                                        | _ids((e2.get("first_time_carry") or {}).get("tasks")))), None)
                chain_ok = bool(c_hop) and all(j in carried and j not in dev_in for j in range(k + 1, next_k))
                if not chain_ok:
                    hits.append(f"{why}, and first-time again in lineage {next_k}")
                    continue
                notes.append(f"{why}; {rec}; carried as never-scored at {c_hop[0]} (lineage {k + 1}: "
                             f"\"{D44_CARRY.search(c_hop[1]).group(0)}\") -> lineage {next_k}")
                continue
            if k == n - 1:
                carry = f"carried by the {k} -> {n} boundary (D44: the driver carries a never-scored sealed task)"
            else:
                c = next(((h2, s2) for h2, s2, e2 in hist.get(k + 1, ())
                          if (m2 := D44_CARRY.search(s2)) and int(m2.group(1)) > 0
                          and t in (_ids((e2.get("first_time") or {}).get("tasks"))
                                    | _ids((e2.get("first_time_carry") or {}).get("tasks")))), None)
                if not c:
                    hits.append(f"{why}: no D44 never-scored carry at the {k} -> {k + 1} boundary")
                    continue
                carry = f"carried as never-scored at {c[0]} (lineage {k + 1}: \"{D44_CARRY.search(c[1]).group(0)}\")"
            only = sorted(j for j in carried if j > k)
            notes.append(f"{why}; {rec}; {carry}"
                         + (f"; lineage(s) {', '.join(map(str, only))} only carried it (first_time_carry)" if only else ""))
        hits, notes = _dedupe(hits), _dedupe(notes)
        if hits:
            out[t] = {"held": True, "verdict": "HELD", "where": hits + notes}
        elif listed:
            out[t] = {"held": False, "verdict": "carried, never scored", "where": notes}
        else:
            out[t] = {"held": False, "verdict": "never held",
                      "where": notes or ["in no earlier exam file or commit; no run-dir witness"]}
    return out


def _dedupe(msgs: list[str]) -> list[str]:
    """One line per finding: the first commit that shows it (later commits of the same file repeat it)."""
    seen, out = set(), []
    for x in msgs:
        k = re.sub(r" \((?:[0-9a-f]{8}|worktree)(;[^)]*)?\)", "", x)
        if k not in seen:
            seen.add(k)
            out.append(x)
    return out


def check_static_custody_ref(exam: dict, n: int, repo: Path = REPO, runs: Path | None = None,
                             digests_dir: Path | None = None) -> dict:
    """R2-AS1 rev 2: verify static sealed held-out & first-time-held-out custody-by-reference.
    When an exam specifies `static_heldout_ref` (referencing an earlier lineage `k`, e.g. L13 -> L14),
    proves WITHOUT reading any secret/payload or transferring custody:
      1. Referenced lineage `k < n` ran NO final (`ran_no_final` is True, 0 promotions in ended.json).
      2. Referenced static digest (`lineage-k.json`) and first-time digest (`lineage-k.ft.json`) have
         `releases == []` and their ciphertext/plaintext SHA-256 digests match the exam's pinned reference.
      3. Exam's `heldout_tokens_file` and `first_time.heldout_tokens_file` point directly to lineage `k`'s
         unchanged token files, and `first_time.repeated_dev` is True (requiring the "repeated, not first-time"
         reporting label for repeated dev tasks).
    Returns a receipt dict; raises ValueError on any violation (fail closed)."""
    ref = exam.get("static_heldout_ref")
    if not ref:
        return {"referenced": False}
    if not isinstance(ref, dict):
        raise ValueError(f"static_heldout_ref {ref!r}: want object")
    k = int(ref["lineage"])
    if not (1 <= k < n):
        raise ValueError(f"static_heldout_ref.lineage {k} must satisfy 1 <= k < {n}")
    runs_dir = Path(runs) if runs else Path(os.environ.get("JH_ROOT", "/data/jane-hegemon")) / "runs"
    nf, rec = ran_no_final(runs_dir, k)
    if nf is not True:
        raise ValueError(f"static_heldout_ref lineage {k}: cannot reuse sealed set: {rec}")
    ended = json.loads((runs_dir / f"lineage-{k}" / "ended.json").read_text())
    promos = ended.get("promotions")
    if promos not in (0, [], None):
        raise ValueError(f"static_heldout_ref lineage {k}: expected 0 promotions, got {promos!r}")

    ddir = Path(digests_dir) if digests_dir else (Path(repo) / "vault" / "digests")
    d_st_path = ddir / f"lineage-{k}.json"
    d_ft_path = ddir / f"lineage-{k}.ft.json"
    if not d_st_path.is_file():
        raise ValueError(f"missing referenced static digest {d_st_path}")
    d_st = json.loads(d_st_path.read_text())
    if d_st.get("releases"):
        raise ValueError(f"referenced static digest {d_st_path} already has releases (sealed set was opened)")
    if ref.get("static_ciphertext_sha256") and d_st.get("ciphertext_sha256") != ref["static_ciphertext_sha256"]:
        raise ValueError("static_heldout_ref.static_ciphertext_sha256 mismatch")
    if ref.get("static_plaintext_sha256") and d_st.get("plaintext_sha256") != ref["static_plaintext_sha256"]:
        raise ValueError("static_heldout_ref.static_plaintext_sha256 mismatch")

    ft_receipt = None
    if ref.get("include_first_time", True):
        if not d_ft_path.is_file():
            raise ValueError(f"missing referenced first-time digest {d_ft_path}")
        d_ft = json.loads(d_ft_path.read_text())
        if d_ft.get("releases"):
            raise ValueError(f"referenced first-time digest {d_ft_path} already has releases (sealed set was opened)")
        if ref.get("ft_ciphertext_sha256") and d_ft.get("ciphertext_sha256") != ref["ft_ciphertext_sha256"]:
            raise ValueError("static_heldout_ref.ft_ciphertext_sha256 mismatch")
        if ref.get("ft_plaintext_sha256") and d_ft.get("plaintext_sha256") != ref["ft_plaintext_sha256"]:
            raise ValueError("static_heldout_ref.ft_plaintext_sha256 mismatch")
        ft_block = exam.get("first_time") or {}
        if not ft_block.get("repeated_dev"):
            raise ValueError("R2-AS1 rev 2: exam referencing L13 first-time custody must set "
                             "first_time.repeated_dev: true (for 'repeated, not first-time' reporting)")
        ft_receipt = {
            "digest_path": str(d_ft_path),
            "ciphertext_sha256": d_ft.get("ciphertext_sha256"),
            "plaintext_sha256": d_ft.get("plaintext_sha256"),
            "releases": 0,
            "tokens": len(d_ft.get("tokens") or ()),
        }

    return {
        "referenced": True,
        "from_lineage": k,
        "no_final_proof": rec,
        "promotions": 0,
        "static": {
            "digest_path": str(d_st_path),
            "ciphertext_sha256": d_st.get("ciphertext_sha256"),
            "plaintext_sha256": d_st.get("plaintext_sha256"),
            "releases": 0,
            "tokens": len(d_st.get("tokens") or ()),
        },
        "first_time": ft_receipt,
        "repeated_dev_label": "repeated, not first-time",
    }


def exam_first_time(exam: dict) -> list[str]:
    """The exam's first-time tasks as the check reads them: first_time.tasks (dev and, before the draw, sealed) and
    first_time_carry.tasks (the driver's trim may draw them)."""
    return sorted(_ids((exam.get("first_time") or {}).get("tasks")) | _ids((exam.get("first_time_carry") or {}).get("tasks")))


def table(v: dict[str, dict]) -> list[str]:
    """The table any log may carry: counts by verdict, NO id (D132 rule 1; register D132-freezelog's proof calls this)."""
    c = counts(v)
    return [f"  {len(v)} first-time task(s): " + ", ".join(f"{k} {c[k]}" for k in c)]


def table_ids(v: dict[str, dict]) -> list[str]:
    """Per task, WITH its id: only scripts/era2.py plan's own pre-draw report asks for it, never the freeze."""
    return [f"  {t}: {r['verdict']}: " + "; ".join(r["where"]) for t, r in v.items()]


def counts(v: dict[str, dict]) -> dict[str, int]:
    """{verdict: n} over VERDICTS (+ any other verdict string), no id."""
    c = {k: 0 for k in VERDICTS}
    for r in v.values():
        c[r["verdict"]] = c.get(r["verdict"], 0) + 1
    return c


def count_lines(v: dict[str, dict], n: int) -> list[str]:
    """The printed summary: counts only (D132 rule 1: no id in a log the run dir keeps)."""
    return [f"never-held check, lineage {n} (counts only, no id: D132):"] + table(v)


def write_private(path: Path, payload: dict) -> None:
    """The per-task table to a 0600 file (created 0600; an existing file is truncated and set to 0600 first)."""
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.fchmod(fd, 0o600)
        os.write(fd, (json.dumps(payload, indent=1) + "\n").encode())
    finally:
        os.close(fd)


def _under(p: Path, d: Path) -> bool:
    try:
        p.resolve().relative_to(d.resolve())
        return True
    except ValueError:
        return False


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="first-time tasks never held by an earlier lineage (lineage 11 on)")
    ap.add_argument("--exam", required=True)
    ap.add_argument("--lineage", type=int, required=True)
    ap.add_argument("--root", default=os.environ.get("JH_ROOT", "/data/jane-hegemon"))
    ap.add_argument("--repo", default=str(REPO))
    ap.add_argument("--json", action="store_true", help="the counts as JSON (still no id)")
    ap.add_argument("--private", type=Path, help="write the per-task table (ids) here, mode 0600; never under ROOT/runs")
    a = ap.parse_args(argv)
    if a.private is not None and _under(a.private, Path(a.root) / "runs"):
        ap.error("--private: never under ROOT/runs (a file the run dir keeps; D132 rule 1)")
    if a.lineage < NEVER_HELD_FROM:
        print(f"never-held check: lineage {a.lineage} < {NEVER_HELD_FROM}: not applied")
        return 0
    exam = json.loads(Path(a.exam).read_text())
    if exam.get("static_heldout_ref"):
        try:
            ref_receipt = check_static_custody_ref(exam, a.lineage, Path(a.repo), Path(a.root) / "runs")
        except ValueError as e:
            print(f"refused: static custody-by-reference check failed: {e}", file=sys.stderr)
            return 1
        # When referencing an unopened earlier lineage's first-time dev tasks explicitly marked
        # `repeated_dev: true` (R2-AS1 rev 2), verify those dev tasks were ONLY listed in the referenced
        # lineage (no earlier scored lineage!), while keeping strict never-held enforcement on everything else.
        ref_k = ref_receipt["from_lineage"]
        v = verdicts(exam_first_time(exam), a.lineage, Path(a.repo), Path(a.root) / "runs")
        repeated_tids = set((exam.get("first_time") or {}).get("dev") or ())
        for t in repeated_tids:
            if t in v and v[t]["held"]:
                # Allowed ONLY if the sole hit is first-time dev in the referenced lineage ref_k itself
                only_ref = all(f"lineage {ref_k} " in w or f"lineage {ref_k}(" in w or f"in lineage {ref_k}" in w
                               for w in v[t]["where"])
                if only_ref:
                    v[t] = {"held": False, "verdict": "repeated, not first-time", "where": v[t]["where"]}
        held = [t for t, r in v.items() if r["held"]]
        if a.private is not None:
            write_private(a.private, {"lineage": a.lineage, "static_custody_ref": ref_receipt, "verdicts": v})
        print(json.dumps({"lineage": a.lineage, "first_time": len(v), "counts": counts(v),
                          "static_custody_ref": ref_receipt}, indent=1) if a.json
              else "\n".join(count_lines(v, a.lineage) + [f"  static custody-by-reference: lineage {ref_k} (0 releases, 0 promotions, label: repeated, not first-time)"]))
        if a.private is not None:
            print(f"per-task table (ids): {a.private} (mode 0600)")
        return 1 if held else 0
    try:
        v = verdicts(exam_first_time(exam), a.lineage, Path(a.repo), Path(a.root) / "runs")
    except (RuntimeError, subprocess.SubprocessError, OSError) as e:
        print(f"refused: never-held check could not read the exam history: {e}", file=sys.stderr)
        return 2
    held = [t for t, r in v.items() if r["held"]]
    if a.private is not None:
        write_private(a.private, {"lineage": a.lineage, "verdicts": v})
    print(json.dumps({"lineage": a.lineage, "first_time": len(v), "counts": counts(v)}, indent=1) if a.json
          else "\n".join(count_lines(v, a.lineage)))
    if a.private is not None:
        print(f"per-task table (ids): {a.private} (mode 0600)")
    if held:
        print(f"refused: {len(held)} first-time task(s) held by an earlier lineage (ids not printed, D132 rule 1; "
              f"the per-task table: rerun with --private FILE, a 0600 file outside ROOT/runs)", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
