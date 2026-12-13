#!/usr/bin/env python3
"""scripts/push.sh's exam-digest check of the ACTIVE lineage (no hard-coded digest).

    python3 scripts/push_digest.py [--repo DIR] [--runs DIR] [--expect DIGEST --exam NAME]

The active lineage: the highest runs/lineage-N with ADOPTION-RULE.md that has started (state.json or lineage.log) and
not ended (no ended.json). Its rule's `Exam digest` line is recomputed with this checkout's pack/exams/lineage-N.json
(`node <core>/cli.ts domains --pack pack`); one line says match or MISMATCH. An era-2 exam also gets
`scripts/era2.py check-ready --exam` (about 10 s). No active lineage: no digest check, said in one line.
--expect/--exam: an explicit digest (and exam name; default: the active lineage's) instead (the old push.sh arguments).
Exit 0 match / nothing to check, 3 mismatch or check-ready FAIL (the push is done: tell Hegemon now).
Environment: JH_RUNS (default /data/jane-hegemon/runs), HEGEMON_CORE (default ~/src/hegemon/core/cli.ts).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

RUNS = Path(os.environ.get("JH_RUNS", "/data/jane-hegemon/runs"))
_SIB = Path(__file__).resolve().parents[2] / "hegemon" / "core" / "cli.ts"   # the sibling workspace (setup-workspace.sh)
CORE = Path(os.environ.get("HEGEMON_CORE") or (_SIB if _SIB.is_file() else Path.home() / "src/hegemon/core/cli.ts"))


def active_lineage(runs: Path) -> tuple[int, str | None] | None:
    """(N, the rule's exam digest) of the active lineage, or None: walking down from the highest runs/lineage-N with
    ADOPTION-RULE.md, the first one that started (state.json or lineage.log) and has not ended; an ended one stops the
    walk (everything below it is over: lineage 1 never got an ended.json). A frozen, unstarted lineage is skipped."""
    ns = sorted((int(m.group(1)), p) for p in runs.glob("lineage-*")
                if (m := re.fullmatch(r"lineage-(\d+)", p.name)) and p.is_dir() and (p / "ADOPTION-RULE.md").exists())
    for n, p in reversed(ns):
        if (p / "ended.json").exists():
            return None
        if (p / "state.json").exists() or (p / "lineage.log").exists():
            d = re.search(r"Exam digest `([0-9a-f]{16})`", (p / "ADOPTION-RULE.md").read_text(errors="replace"))
            return n, d.group(1) if d else None
    return None


def core_line(repo: Path, exam: Path) -> str:
    r = subprocess.run(["timeout", "120", "node", str(CORE), "domains", "--pack", "pack"], cwd=repo,
                       capture_output=True, text=True, env={**os.environ, "JH_EXAM": str(exam)})
    return ((r.stdout or r.stderr).strip().splitlines() or [f"(no output, rc {r.returncode})"])[0]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--repo", default=".")
    ap.add_argument("--runs", default=str(RUNS))
    ap.add_argument("--expect")
    ap.add_argument("--exam")
    a = ap.parse_args(argv)
    repo = Path(a.repo).resolve()
    if a.expect:   # an explicit digest; its exam: --exam, else the active lineage's
        act = None if a.exam else active_lineage(Path(a.runs))
        if not a.exam and act is None:
            print(f"== a digest {a.expect} was given but no --exam and no active lineage under {a.runs}: MISMATCH: "
                  "tell Hegemon now")
            return 3
        name, want = a.exam or f"lineage-{act[0]}", a.expect
        who = f"{name} (given)"
    else:
        act = active_lineage(Path(a.runs))
        if act is None:
            print(f"== no active lineage under {a.runs} (started, not ended): no exam digest check")
            return 0
        n, want = act
        name, who = f"lineage-{n}", f"lineage {n} (active)"
        if want is None:
            print(f"== {who}: MISMATCH: its ADOPTION-RULE.md has no `Exam digest` line: tell Hegemon now")
            return 3
    exam = repo / "pack" / "exams" / f"{name}.json"
    line = core_line(repo, exam)
    if f"exam {want}" in line:
        print(f"== {who} exam digest {want}: match ({line})")
        rc = 0
    else:
        print(f"== {who} exam digest {want}: MISMATCH after your push ({line}): tell Hegemon now (the push is done)")
        rc = 3
    try:
        era = int((json.loads(exam.read_text()) or {}).get("era") or 1)
    except (OSError, ValueError, TypeError):
        era = 1
    if era >= 2 and (repo / "scripts/era2.py").exists():
        r = subprocess.run(["timeout", "120", sys.executable, "scripts/era2.py", "check-ready", "--exam", str(exam)],
                           cwd=repo, capture_output=True, text=True)
        last = ((r.stdout or "") + (r.stderr or "")).strip().splitlines()[-1:] or [f"rc {r.returncode}"]
        ok = r.returncode == 0 and "PASS" in last[0]
        print(f"== {name} era2.py check-ready: {'PASS' if ok else 'FAIL: tell Hegemon now (the push is done)'} ({last[0][:160]})")
        rc = rc or (0 if ok else 3)
    return rc


if __name__ == "__main__":
    sys.exit(main())
