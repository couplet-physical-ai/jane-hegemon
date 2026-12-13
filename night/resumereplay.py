"""night.resume_once on recorded nights (read-only): the moment Jane's session ended, rebuilt from a finished night's
own records, and what night/resume.py decide() would have said there.

    from night import resumereplay as RR
    RR.decision_point(Path(".../rounds/<id>/night"))   # -> decide()'s inputs, or None (no record)
    RR.replay(night_dir, {"min_last_wins": 8, "min_left_min": 30})   # -> decide()'s answer + the inputs

The records: night.json (agent_rc, agent_killed, agent_wall_s, rehearsals, the rehearsal events' `t` from the night's
start, hard_cap.deadline), phi.jsonl's first line (the session's start: when Jane's phi started) and the recipe values
in system-prompt.md (max_rehearsals, night_max_min). Jane's end = the session start + agent_wall_s. A rehearsal still
running then is waited for (as run.py does) and the rule read when it finished. Nothing is written.
"""
from __future__ import annotations

import datetime as dt
import json
import re
from pathlib import Path

from night import resume as RS


def _ts(s: str) -> float:
    return dt.datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()


def _recipe(sp: Path) -> dict:
    out = {}
    try:
        for line in sp.read_text(errors="replace").splitlines():
            m = re.match(r"- (night_max_min|max_rehearsals): (\d+)", line)
            if m:
                out[m.group(1)] = int(m.group(2))
    except OSError:
        pass
    return out


def decision_point(night_dir: Path) -> dict | None:
    """decide()'s inputs at the end of Jane's session (+ `exit_left_min`, `t_wait_min`), or None without a record."""
    night_dir = Path(night_dir)
    try:
        n = json.loads((night_dir / "night.json").read_text())
    except (OSError, ValueError):
        return None
    try:
        with open(night_dir / "phi.jsonl") as f:
            first = json.loads(f.readline())
    except (OSError, ValueError):
        first = {}
    rec = _recipe(night_dir / "system-prompt.md")
    hc = n.get("hard_cap") or {}
    cap = float(hc.get("cap_min") or rec.get("night_max_min") or 120)
    t_agent = _ts(first["timestamp"]) if first.get("type") == "session" and first.get("timestamp") else None
    if t_agent is None and not hc.get("deadline"):
        return None
    if t_agent is None:   # no session record (phi.jsonl gone): Jane's start taken as the night's (left: an upper bound)
        t_agent = _ts(hc["deadline"]) - 60 * cap
    if hc.get("deadline"):
        cap_end = _ts(hc["deadline"])
        t_start = cap_end - 60 * cap
    else:   # the soft cap (lineages 1-2): the cap runs from Jane's start
        cap_end, t_start = t_agent + 60 * cap, t_agent
    t_exit = t_agent + float(n.get("agent_wall_s") or 0)
    fin = {e.get("n"): t_start + float(e["t"]) for e in n.get("events") or []
           if e.get("what") in ("rehearsal-finished", "rehearsal-cutoff") and e.get("t") is not None}
    reh = [r for r in n.get("rehearsals") or [] if r.get("status") not in ("refused", "error")]
    t_dec = t_exit
    for r in reh:   # still running at her end: the driver waits for it (bounded by the cap)
        f = fin.get(r.get("n"))
        if f is not None and f > t_exit:
            t_dec = max(t_dec, min(f, cap_end))
    done = [r for r in reh if r.get("status") == "ok" and (fin.get(r.get("n")) is None or fin[r["n"]] <= t_dec)]
    last = max(done, key=lambda r: r["n"]) if done else None
    return {"rc": n.get("agent_rc"), "killed": bool(n.get("agent_killed")), "left_s": cap_end - t_dec,
            "used": len(reh), "max_reh": int(rec.get("max_rehearsals") or 3),
            "last": {"wins": last.get("wins"), "losses": last.get("losses")} if last else None, "running": 0,
            "exit_left_min": round((cap_end - t_exit) / 60.0, 1), "t_wait_min": round((t_dec - t_exit) / 60.0, 1)}


def replay(night_dir: Path, cfg: dict) -> dict | None:
    """decide() at the recorded end of the night (None without a record): {fire, why, left_min, ..., point}."""
    p = decision_point(night_dir)
    if p is None:
        return None
    kw = {k: p[k] for k in ("rc", "killed", "left_s", "used", "max_reh", "last", "running")}
    return {**RS.decide(RS.check_key(cfg), **kw), "point": p}
