#!/usr/bin/env python3
"""Structure checks of a finished demo run (lineage-map 5.5): what CI asserts after `scripts/demo.py`. Scores are not
checked (MuJoCo results can drift across CPUs); the shape of the lineage is.

    python scripts/demo_check.py RUN_DIR            # e.g. runs/demo-smoke/runs/demo-1; exit 0 = every check holds

Checks: ended.json + DEMO-SUMMARY.md; state.json at gen 1; gens/gen-1/record.json well formed; evals/g0-dev.json and
evals/g0-guard.json complete (>= 90 % valid); every night's night.json passed its code gate (tests.ok) when it shipped or the agent was the scripted
one (a live night that ships nothing carries its ship_reason); final.json with a boolean `adopt` (unless the run skipped the final); events.jsonl has
lineage-started, dream-finished and shift-scored; no lane row is invalid for an apparatus reason (a lost process, an
episode without a result, Jane unreachable); only a night's budget cut-offs and scoring-plan exclusions may be invalid.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ALLOWED_INVALID = ("excluded by the scoring plan", "job timeout", "tail cutoff")   # budget cuts, never the apparatus
MIN_VALID = 0.9


def load(p: Path):
    return json.loads(p.read_text())


def check(rd: Path) -> list[str]:
    bad: list[str] = []

    def need(cond: bool, msg: str) -> bool:
        if not cond:
            bad.append(msg)
        return cond

    if not need(rd.is_dir(), f"{rd}: no run dir"):
        return bad
    ended = load(rd / "ended.json") if (rd / "ended.json").is_file() else None
    need(ended is not None, "ended.json missing (the demo did not finish)")
    need((rd / "DEMO-SUMMARY.md").is_file() and (rd / "DEMO-SUMMARY.md").stat().st_size > 200, "DEMO-SUMMARY.md missing")
    ended = ended or {}
    st = load(rd / "state.json") if (rd / "state.json").is_file() else {}
    need(st.get("gen") == 1, f"state.json gen is {st.get('gen')!r}, want 1")
    need(bool((st.get("seed") or {}).get("id")) and bool((st.get("champion") or {}).get("id")),
         "state.json has no seed / champion id")
    rec_p = rd / "gens" / "gen-1" / "record.json"
    if need(rec_p.is_file(), "gens/gen-1/record.json missing"):
        rec = load(rec_p)
        need(rec.get("gen") == 1 and isinstance(rec.get("championBefore"), str), "record.json: gen / championBefore")
        cands = rec.get("candidates")
        if need(isinstance(cands, list) and len(cands) >= 1, "record.json: no candidates"):
            for c in cands:
                ok = (isinstance(c.get("id"), str) and isinstance(c.get("passed"), bool)
                      and isinstance(c.get("gate"), list) and isinstance(c.get("compare") or {}, dict))
                need(ok, f"record.json: malformed candidate {str(c)[:200]}")
        need("winner" in rec and isinstance(rec.get("at"), str), "record.json: winner / at")
    for name in ("g0-dev", "g0-guard"):
        p = rd / "evals" / f"{name}.json"
        if need(p.is_file(), f"evals/{name}.json missing"):
            runs = load(p)
            n = len(runs)
            v = sum(1 for r in runs if r.get("valid"))
            need(n > 0 and v / n >= MIN_VALID, f"evals/{name}.json: {v}/{n} valid (< {MIN_VALID:.0%})")
    nights = sorted(rd.glob("rounds/*/night/night.json")) + sorted(rd.glob("rounds/*/night-n*/night/night.json"))
    need(len(nights) >= 1, "no rounds/*/night/night.json")
    scripted = ended.get("night") == "scripted"
    for nj in nights:
        n = load(nj)
        gate_ok = isinstance(n.get("tests"), dict) and n["tests"].get("ok") is True
        need("shipped" in n and "library_out" in n, f"{nj.relative_to(rd)}: no shipped / library_out")
        if scripted or n.get("shipped"):
            # the scripted night always writes a library version, so its code gate must have run and passed; a shipped
            # night (any agent) passed it by the ship rule
            need(gate_ok, f"{nj.relative_to(rd)}: the night's code gate did not pass (tests.ok)")
        else:
            # a live agent may write nothing worth testing: the night then ends through the ship rule with its reason
            need(bool(n.get("ship_reason")), f"{nj.relative_to(rd)}: not shipped and no ship_reason")
    if not ended.get("skip_final"):
        fp = rd / "final.json"
        if need(fp.is_file(), "final.json missing"):
            need(isinstance(load(fp).get("adopt"), bool), "final.json: adopt is not a boolean")
    evs = []
    if need((rd / "events.jsonl").is_file(), "events.jsonl missing"):
        for line in (rd / "events.jsonl").read_text().splitlines():
            try:
                evs.append(json.loads(line))
            except ValueError:
                bad.append(f"events.jsonl: unparseable line {line[:80]}")
    kinds = {e.get("event") for e in evs}
    for k in ("lineage-started", "dream-finished", "shift-scored"):
        need(k in kinds, f"events.jsonl has no {k}")
    need(any(e.get("event") == "shift-scored" and e.get("backend") == "mujoco" and e.get("box") == "local" for e in evs),
         "no shift-scored event from a local MuJoCo lane")
    rows = []
    for f in sorted(rd.glob("rounds/*/arms/*.json")) + sorted(rd.glob("shared/*.json")):
        try:
            data = load(f)
        except ValueError:
            bad.append(f"{f.relative_to(rd)}: not JSON")
            continue
        if isinstance(data, list):
            rows += [(f, r) for r in data if isinstance(r, dict)]
    need(len(rows) > 0, "no lane rows (rounds/*/arms/*.json)")
    for f, r in rows:
        if r.get("valid"):
            continue
        why = str(r.get("invalid_reason") or "")
        if not (r.get("excluded") or r.get("cutoff") or why.startswith(ALLOWED_INVALID)):
            bad.append(f"{f.relative_to(rd)}: {r.get('cell_key') or r.get('scenario')} invalid: {why[:160]}")
    return bad


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print(__doc__, file=sys.stderr)
        return 2
    rd = Path(argv[0]).resolve()
    bad = check(rd)
    if bad:
        print(f"demo_check: {len(bad)} problem(s) in {rd}:")
        for b in bad:
            print(f"  - {b}")
        return 1
    print(f"demo_check: ok ({rd})")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
