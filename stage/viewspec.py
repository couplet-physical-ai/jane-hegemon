"""The narrow view of the cell for the library (D108 rule 3), exam key `library_view`.

    "library_view": "narrow"      (lineage 10+; absent or "wide" = lineages 1-9: the library gets the supervisor and
                                   the task id, as before)

Applied last by stage/round.py exam_hooks (after the VLA, VLM and touch hooks are placed): every cell with a library
(`crystal` block) gets `crystal.view = "narrow"` and the hook `floor.view:make_hook` FIRST in its hooks, so it is
built before the floor supervisor loads the library. What the view is: floor/view.py. The episode process then
registers only the cell's own task (tasks/kit/episode.py, tasks/kit/register.py), and the night's shift logs name the
station by its label and the procedure by the kind token (veil/logs.py, lineage-10 boundary patch). Without the key
the specs are returned unchanged (the same list).
"""
from __future__ import annotations

VIEW_HOOK = "floor.view:make_hook"
VIEWS = ("wide", "narrow")


def view(exam: dict | None) -> str:
    v = (exam or {}).get("library_view")
    if v is None:
        return "wide"
    if v not in VIEWS:
        raise ValueError(f"exam library_view {v!r}: want one of {VIEWS}")
    return str(v)


def apply(exam: dict | None, specs: list[dict]) -> list[dict]:
    if view(exam) != "narrow":
        return specs
    out = []
    for s in specs:
        if not isinstance(s.get("crystal"), dict):
            out.append(s)
            continue
        hooks = [h for h in (s.get("hooks") or []) if h != VIEW_HOOK]
        out.append({**s, "crystal": {**s["crystal"], "view": "narrow"}, "hooks": [VIEW_HOOK, *hooks]})
    return out
