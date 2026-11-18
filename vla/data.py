"""The hand skill's training data (D59, docs/concepts/vla-skill.md "The data", "Diversity"): train-only sources.

    parse_instruction(text) -> {"verbs": [...], "objects": [...]}   rule-based diversity axes of a work order
    scan_run(run_dir, exam) -> [record]                             recorded train cells of a lineage run
    select(config, key, archive_index, lineage_records, seed)       the candidate's data block -> a selection
    diversity(selection, embed_fn=None) -> dict                     effective numbers per axis (+ Vendi over clips)

Stdlib only (the round driver runs it on the devbox); numpy only inside `diversity` when `embed_fn` is given.
"""
from __future__ import annotations

import re

# ------------------------------------------------------------------------------------------------ instructions
# Verb phrases -> the task diversity ledger's controlled verbs (tasks/diversity-ledger.json vocabulary.verbs), plus
# "touch" (a probe touched to an item: no ledger verb fits). Checked in order inside each clause; the first that
# matches gives the clause's verb.
_VERBS = (
    (r"\bhand (?:it |the \w+ )?(?:over|off)\b|\bpass\b.*\b(?:other|second) (?:arm|hand)\b", "hand-off"),
    (r"\bswitch\b|\bpress\b|\bpush the button\b|\bturn (?:on|off)\b|\bturn\b.*\b(?:on|off)\b$|"
     r"\bturn the (?:knob|valve|dial|tap|handle|switch)\b", "press/turn"),
    (r"\bturn\b|\bstand (?:\w+ )?up\b|\bset (?:\w+ )?upright\b|\breorient\b|\bflip\b|\brotate\b|\bupright\b",
     "reorient/stand-up"),
    (r"\bopen\b|\bclose\b|\bshut\b", "open/close"),
    (r"\bpush\b|\bslide\b|\bnudge\b", "push/slide"),
    (r"\bstack\b", "stack"),
    (r"\binsert\b|\bfit\b|\bslot\b|\bplug\b|\bclamp\b", "insert"),
    (r"\bhang\b", "hang"),
    (r"\bpour\b|\btip\b.*\binto\b", "pour"),
    (r"\bwipe\b|\bbrush\b", "wipe"),
    (r"\bsort\b", "sort"),
    (r"\bfold\b", "fold"),
    (r"\btouch\b|\bprobe\b.*\bto\b", "touch"),
    (r"\bpick\b|\bplace\b|\bput\b|\bset\b|\btake\b|\bmove\b|\bload\b|\bunload\b|\bcarry\b|\btransfer\b|\bbring\b|"
     r"\bdrop\b|\blift\b|\bgrasp\b|\bgrab\b|\breturn\b|\bfetch\b", "place"),
)
_VERB_RX = [(re.compile(p, re.IGNORECASE), v) for p, v in _VERBS]
# words that start a verb phrase (skipped when reading the object after it)
_VERB_WORDS = set("hand pass switch press push turn stand set reorient flip rotate open close shut slide nudge stack "
                  "insert fit slot plug clamp hang pour tip wipe brush sort fold touch pick place put take move load "
                  "unload carry transfer bring drop lift grasp grab return fetch up out back down over off on in "
                  "again then".split())
_STOP = set("the a an its it this that these those one some your next other each both to from into onto in on at of "
            "with by for out back up down off over again then and or".split())
_PREP = set("from into onto in on at to with by for out of off over under behind beside next near inside through "
            "along across back up down".split())
_PRONOUNS = {"it", "them", "this", "that"}


def _clauses(text: str) -> list[str]:
    parts = re.split(r"[,;:.]|\bthen\b|\band then\b|\band\b(?=\s+(?:open|close|put|place|pick|push|slide|switch|turn|"
                     r"take|touch|press|hang|insert|load|stack|move|set|return|lift)\b)", text, flags=re.IGNORECASE)
    return [p.strip() for p in parts if p and p.strip()]


def _object(clause: str, verb_end: int) -> str | None:
    """The head noun of the first noun phrase after the verb (the last word before a preposition), or a pronoun."""
    words = re.findall(r"[A-Za-z][A-Za-z\-']*", clause[verb_end:])
    np: list[str] = []
    for w in words:
        lw = w.lower()
        if not np and lw in _PRONOUNS:
            return "it"
        if not np and (lw in _VERB_WORDS or lw in _STOP):
            continue
        if np and (lw in _PREP or lw in _STOP or lw in _VERB_WORDS):
            break
        np.append(lw)
    return np[-1] if np else None


def parse_instruction(text: str) -> dict:
    """A work order -> {"verbs": [controlled verbs in order, unique], "objects": [head nouns acted on, unique]}.
    Rule based: each clause's first matching verb phrase, and the head noun after it ("it" -> the last object)."""
    verbs: list[str] = []
    objects: list[str] = []
    last = None
    for cl in _clauses(text or ""):
        hit = None
        for rx, v in _VERB_RX:
            m = rx.search(cl)
            if m and (hit is None or m.start() < hit[1].start()):
                hit = (v, m)
        if hit is None:
            continue
        v, m = hit
        if v not in verbs:
            verbs.append(v)
        obj = _object(cl, m.start())
        if obj == "it":
            obj = last
        if obj:
            last = obj
            if obj not in objects:
                objects.append(obj)
    return {"verbs": verbs, "objects": objects}
