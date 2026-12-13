"""tasks.kit.articulated2: the lineage-11 family-3 rule (a check before any move, a plain stop that never latches,
restored by REGRASP only). Pure checks (no lab tree): the stop sentences of the packages that use it avoid every failure
keyword of the fast layer's text adapter, so their cause is unknown and no rung of its ladder restores them."""
import json
import unittest
from pathlib import Path

from tasks.kit import articulated2 as A

# the fast layer's failure keywords (library 12bf541a, jl-skills failures.rs HEADS + PLAIN)
KEYS = ("no collision-free path (", "no straight-line path (", "no collision-free ik (", "capacity check failed (",
        "turned off the line", "hangs on the", "is not seated in the", "stands in the", "not turned far enough",
        "bolted shut", "latched shut", "the hand that can pick it up cannot", "no room to set the tool",
        "tool is not on its rest", "on top from this side", "stands proud of the bore on its key", "stacked on the item",
        "is lying on its side", "only partly seen", "found at the pick", "not seen at the pick", "not found at the pick",
        "fixture walls", "no arm reaches", "pre-grasp unreachable", "grasp missed", "off the aim",
        "nothing between the fingers", "slipped out", "no free spot", "no free position", "first position is taken",
        "place is not empty", "taken by another part", "no collision-free release", "placement not verified",
        "cannot be slid aside", "push failed", "nowhere to set the front item down", "cannot be moved",
        "trajectory timeout", " trip", "raised")


def _says():
    out = []
    for p in sorted(Path(__file__).resolve().parents[2].glob("T*/task.json")):
        t = json.loads(p.read_text())
        rt = str(t.get("routine") or "")
        if not rt.startswith(f"tasks.{t.get('id')}.routine"):
            continue
        src = (p.parent / "routine.py").read_text() if (p.parent / "routine.py").exists() else ""
        if "articulated2" not in src:
            continue
        rc = t.get("routine_cfg") or {}
        if isinstance(rc.get("first"), dict):
            out.append((t["id"], rc["first"]["say"]))
        for st in rc.get("steps") or []:
            lt = st.get("latch") or {}
            if lt.get("branch") == "hold_back":
                out.append((t["id"], lt["why"]))
    return out


class TestArticulated2(unittest.TestCase):
    def test_lazy_names(self):
        with self.assertRaises(AttributeError):
            A.__getattr__("Nope")

    def test_stop_words_avoid_library_keywords(self):
        # A checkout may carry no such package (a per-cell bundle): checked when present, never counted.
        for tid, say in _says():
            self.assertFalse([k for k in KEYS if k in say.lower()], (tid, say))
            self.assertFalse(any(ch.isdigit() for ch in say), (tid, say))


if __name__ == "__main__":
    unittest.main()
