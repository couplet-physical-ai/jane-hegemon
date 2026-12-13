"""night/touchdoc.py: the wrist force reading in what Jane reads at night, for an exam with `era` >= 2 (D99
implementation note 4).

An era-2 night's workspace gets `reference/touch.md` = the `<!-- jane -->` section of docs/concepts/touch.md (the
API of `sup.touch`, the sensor keys and, for the Rust library, jl-core's typed requests) and one README paragraph that
points to it. An exam without `era` (lineages 1-8): nothing, so their nights are byte-identical. night/run.py calls
`for_exam(exam)` once per night; the text passes the Veil (night/tests/test_touchdoc.py).
"""
from __future__ import annotations

from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
DOC = REPO / "docs" / "concepts" / "touch.md"
BEGIN, END = "<!-- jane -->", "<!-- /jane -->"
REC_BEGIN, REC_END = "<!-- jane: record -->", "<!-- /jane: record -->"   # exam key touch_record (lineage 12+)
REFERENCE = "reference/touch.md"

README = """
**The wrist force reading.** Each arm has a force/torque sensor between the wrist and the hand. Its reading arrives
with every sensor reading (`left_wrist_force_n`, `right_wrist_force_n`, `left_wrist_torque_nm`,
`right_wrist_torque_nm`), and the library's recovery code can read it now and make force moves with it: move until
contact, press and slide, spiral search. `reference/touch.md` is the API (`sup.touch`, and for the Rust library
jl-core's typed requests). Nothing in the library uses it yet.
"""


README_RECORD = """
**What the hand felt.** Every force move (the routine's own and the library's) reports a `physics` block worked out
from its own wrist record: where contact was made and lost, the push along and across the direction it pressed in,
`grip_ratio`, `stiffness_n_per_mm`, `gave_way`, `load_change_n`, each with its uncertainty. The shift logs carry it:
every order's `shift.log` has a `touch <move> {...}` line after every force move and a `wrist push {...}` line at the
end of every step (each wrist's push at the step's end and its peak during the step). `reference/touch.md`, "What
the hand felt", explains every field.
"""


def record(exam: dict | None) -> bool:
    """The exam has `touch_record: true` (lineage 12+; stage/touchspec.py turns the record on in the cells)."""
    return (exam or {}).get("touch_record") is True


def record_section(text: str) -> str:
    if text.count(REC_BEGIN) != 1 or text.count(REC_END) != 1 or text.index(REC_BEGIN) > text.index(REC_END):
        raise ValueError(f"{DOC.name}: no single {REC_BEGIN} ... {REC_END} section")
    return text.split(REC_BEGIN, 1)[1].split(REC_END, 1)[0].strip() + "\n"


def era2(exam: dict | None) -> bool:
    """The exam is Era 2 or later (`era` >= 2)."""
    try:
        return int((exam or {}).get("era") or 0) >= 2
    except (TypeError, ValueError):
        return False


def jane_section(text: str) -> str:
    """The text between the doc's `<!-- jane -->` markers (stripped), or ValueError."""
    if text.count(BEGIN) != 1 or text.count(END) != 1 or text.index(BEGIN) > text.index(END):
        raise ValueError(f"{DOC.name}: no single {BEGIN} ... {END} section")
    return text.split(BEGIN, 1)[1].split(END, 1)[0].strip() + "\n"


def for_exam(exam: dict | None, doc: Path | None = None) -> dict | None:
    """{readme: the paragraph to append, reference: {path: text}} for an era-2 exam, else None."""
    if not era2(exam):
        return None
    text = Path(doc or DOC).read_text()
    if not record(exam):
        return {"readme": README, "reference": {REFERENCE: jane_section(text)}}
    return {"readme": README + README_RECORD,
            "reference": {REFERENCE: jane_section(text) + "\n" + record_section(text)}}
