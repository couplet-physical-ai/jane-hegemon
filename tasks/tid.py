"""Task ids: the one shape every Python tool accepts (stdlib only; safe to import from tasks/, stage/, scripts/, ...).

A task id is `T` + 3 or 4 digits. Lineages 1-12 use T + 3 digits; the L13 suite takes T1000-T1999 (Hegemon's block
T1301+). Every result for a 3-digit id is what the old `T\\d{3}` patterns gave (same match, same lineage digit, same
sort position relative to other 3-digit ids).

Sorting: callers keep plain string sorting, so the order of 3-digit ids is unchanged; a 4-digit id sorts lexically
among them (T1301 after T130x and before T131x, i.e. between T130 and T131 as strings). `sort_key` gives the
numeric order (all 3-digit ids first, in their old order, then the 4-digit ones) where a caller wants it.

    TID           the pattern body, to compose: rf"\\b({TID})\\b"
    TID_RE        ^T\\d{3,4}$
    is_tid(s)     TID_RE match
    lineage_of(t) the lineage an id's number names: T6xx -> 6 (hundreds digit, as before), T13xx -> 13
    GLOBS         the shell / pathlib globs of a task dir name
    task_dirs(root, need="task.json")  sorted package dirs whose name is an id (both widths)
    sort_key(t)   (len, t): numeric order
"""
from __future__ import annotations

import re
from pathlib import Path

TID = r"T\d{3,4}"
TID_RE = re.compile(rf"^{TID}$")
GLOBS = ("T[0-9][0-9][0-9]", "T[0-9][0-9][0-9][0-9]")
SHELL_CASE = "T[0-9][0-9][0-9]|T[0-9][0-9][0-9][0-9]"     # a `case` pattern of both widths


def is_tid(s) -> bool:
    return bool(TID_RE.match(str(s or "")))


def lineage_of(tid) -> int | None:
    """T6xx -> 6 (the hundreds digit: lineages 1-9 authored 3-digit ids); T13xx -> 13 (the first two digits of a
    4-digit id). None for anything that is not an id."""
    t = str(tid or "")
    if not TID_RE.match(t):
        return None
    return int(t[1]) if len(t) == 4 else int(t[1:3])


def sort_key(tid) -> tuple[int, str]:
    t = str(tid)
    return (len(t), t)


def task_dirs(root, need: str | None = "task.json") -> list[Path]:
    """Every dir under root named T + 3 or 4 digits (with `need` inside, unless need is None), sorted by name (plain
    string order: the 3-digit dirs keep their old order)."""
    out = [p for p in Path(root).iterdir() if p.is_dir() and TID_RE.match(p.name) and (need is None or (p / need).exists())]
    return sorted(out)
