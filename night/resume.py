"""Exam key `night.resume_once` (lineage 11+; overseer + Hegemon ruling, Nov 24 23:15Z): resume Jane's night ONCE when
she ends it early below the bar.

    "night": {..., "resume_once": {"min_last_wins": W, "min_left_min": M}}

The driver side of the night (night/run.py) decides; nothing in Jane's files changes. When her session ends by itself
(rc 0, not stopped at the cap), AND at least one of tonight's rehearsals is unused, AND at least M minutes of the cap are
left, AND the last completed rehearsal's wins - losses (the number the ship rule reads: majorities under
rerun_discordant) is below W, or no rehearsal completed at all, the same session is continued once (`phi -p --continue`:
the same session file, workspace, spool and night notes) with one fixed message (night/resume-note.txt: the time left,
the rehearsals left, the last rehearsal's own wins and losses, and "keep working on the failures ... rehearse again").
A rehearsal still running when she ends is waited for first (bounded by the cap), then the rule is read. The cap does
not move: the resumed part has what is left of it. After the resumed part the night ends by the usual rules and is never
resumed again. The ship rule is unchanged (the last completed rehearsal decides), with one exception: a resume never
turns a shipping night into a no-ship night. When the rehearsal that decided before the resume passes every ship check
and the decision after it does not (its rehearsal failed a check, came out worse, or none finished), the pre-resume
library ships (night.json `resume.fallback`).

W is set at lineage 11's freeze from data fixed before it: half the median last-rehearsal wins - losses of the previous
lineages' shipped Era-2 nights, rounded down, at least the ship floor (docs/operations/lineages.md has the one-liner).

Absent key: night_rule never returns it, so night/run.py never reaches any of this (the night byte for byte as before).
"""
from __future__ import annotations

from pathlib import Path

KEY = "resume_once"
NOTE = Path(__file__).with_name("resume-note.txt")   # the fixed text (a digest input of a lineage whose exam has the key)
PARTS = ("open", "last", "none", "close")


def check_key(v) -> dict:
    """The exam's night.resume_once, normalised: {"min_last_wins": 0-168, "min_left_min": 1-240}; ValueError else."""
    ok = isinstance(v, dict) and set(v) == {"min_last_wins", "min_left_min"} and all(
        isinstance(v[k], int) and not isinstance(v[k], bool) for k in v)
    if not ok or not 0 <= v["min_last_wins"] <= 168 or not 1 <= v["min_left_min"] <= 240:
        raise ValueError(f"night.resume_once {v!r}: want {{\"min_last_wins\": 0-168, \"min_left_min\": 1-240}} (integers)")
    return {"min_last_wins": int(v["min_last_wins"]), "min_left_min": int(v["min_left_min"])}


def net(score: dict | None) -> int | None:
    """A rehearsal score's wins - losses (None: no score)."""
    if not score:
        return None
    return int(score.get("wins") or 0) - int(score.get("losses") or 0)


def decide(cfg: dict, *, rc, killed: bool, left_s: float, used: int, max_reh: int, last: dict | None,
           running: int = 0) -> dict:
    """The rule at the moment Jane's session ended. `last` = the last COMPLETED rehearsal's score (None: none completed),
    `used` / `max_reh` = tonight's rehearsals used / allowed (night.spool used()), `left_s` = seconds to the cap.
    -> {"fire": bool, "why": str, "left_min", "unused", "last_net"}. Pure: also the replay on recorded nights."""
    unused, left_min, ln = max(0, int(max_reh) - int(used)), round(max(0.0, float(left_s)) / 60.0, 1), net(last)
    out = {"left_min": left_min, "unused": unused, "last_net": ln}
    if killed:
        why = "the session was stopped at the cap"
    elif rc != 0:
        why = f"the session did not end normally (rc {rc})"
    elif running:
        why = f"{running} rehearsal(s) still running"
    elif unused < 1:
        why = "no rehearsal left"
    elif left_min < cfg["min_left_min"]:
        why = f"{left_min:g} min left < {cfg['min_left_min']}"
    elif ln is not None and ln >= cfg["min_last_wins"]:
        why = f"last rehearsal wins - losses {ln} >= {cfg['min_last_wins']}"
    else:
        why = ("no rehearsal completed" if ln is None else f"last rehearsal wins - losses {ln} < {cfg['min_last_wins']}") + \
            f", {unused} rehearsal(s) and {left_min:g} min left"
        return {**out, "fire": True, "why": why}
    return {**out, "fire": False, "why": why}


def note_parts(path: Path = NOTE) -> dict:
    """The fixed text: one `<part>: <text>` line per part (open, last, none, close)."""
    parts = {}
    for line in Path(path).read_text().splitlines():
        if line.strip():
            k, _, v = line.partition(": ")
            parts[k.strip()] = v.strip()
    if set(parts) != set(PARTS):
        raise ValueError(f"{path}: want exactly the parts {', '.join(PARTS)}")
    return parts


def message(*, left_min: float, ends: str, unused: int, last: dict | None, path: Path = NOTE) -> str:
    """The one message Jane gets: the fixed text with numbers only (minutes left, the end time the README printed,
    rehearsals left, the last rehearsal's wins and losses). Fails closed (VeilError) on a vocabulary hit."""
    from veil.core import VeilError   # noqa: PLC0415
    from veil.logs import hits   # noqa: PLC0415
    p, n = note_parts(path), max(1, int(unused))
    lines = [p["open"].format(minutes=int(left_min), ends=ends, rehearsals=f"{n} rehearsal{'s' if n != 1 else ''}"),
             p["last"].format(wins=int(last.get("wins") or 0), losses=int(last.get("losses") or 0)) if last else p["none"],
             p["close"]]
    text = " ".join(lines[:2]) + "\n" + lines[2]
    if hits(text):
        raise VeilError("night: the resume message would carry forbidden words")
    return text


def argv(cmd: list[str], stdin_kw: dict, pdir: Path, text: str, prompt: str) -> tuple[list[str], dict, Path | None]:
    """The resumed part's command: Jane's own argv plus `--continue` (phi continues the newest session in her
    --session-dir: the same conversation), the message on stdin like the task prompt (D94: never on her argv) when the
    first part had it there; else in place of the task prompt at the end of the argv (an isolation from before D94).
    -> (argv, agent() keywords, the message file or None)."""
    if stdin_kw.get("stdin_file") is not None:
        f = Path(pdir) / "resume.md"
        f.write_bytes(text.encode())
        f.chmod(0o644)
        return [*cmd, "--continue"], {"stdin_file": f}, f
    base = list(cmd[:-1]) if cmd and cmd[-1] == prompt else list(cmd)
    return [*base, "--continue", text], {}, None
