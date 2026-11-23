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
REFERENCE = "reference/touch.md"

README = """
**The wrist force reading.** Each arm has a force/torque sensor between the wrist and the hand. Its reading arrives
with every sensor reading (`left_wrist_force_n`, `right_wrist_force_n`, `left_wrist_torque_nm`,
`right_wrist_torque_nm`), and the library's recovery code can read it now and make force moves with it: move until
contact, press and slide, spiral search. `reference/touch.md` is the API (`sup.touch`, and for the Rust library
jl-core's typed requests). Nothing in the library uses it yet.
"""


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
    return {"readme": README, "reference": {REFERENCE: jane_section(Path(doc or DOC).read_text())}}
