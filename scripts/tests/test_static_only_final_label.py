"""R2-FA3-7-A2 fallback B: the driver's end (scripts/lineages.py Driver.end) labels a static-only lineage's final
"sealed static final, dynamics not run" in ended.json (`final_scope`) and in its final line; an exam without the
exact marker (or with the marker beside a dynamics block) ends exactly as before. Uses test_lineages.py's fake world
(local bare origin, temp run dirs). The marker constants equal stage/l14static.py's.

    timeout 300 python3 -m unittest discover -s scripts/tests -p test_static_only_final_label.py
"""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_lineages as TLN  # noqa: E402 - the fake world (its own tests run from their own module)

L = TLN.L
REPO = TLN.REPO
from stage import l14static as L14S  # noqa: E402

LABEL = "sealed static final, dynamics not run"


class Helper(unittest.TestCase):
    def test_constants_match_stage_l14static(self):
        self.assertEqual((L.DYN_DROPPED_KEY, L.DYN_DROPPED_VALUE), (L14S.MARKER_KEY, L14S.MARKER_VALUE))
        self.assertEqual(L.STATIC_ONLY_FINAL_LABEL, L14S.FINAL_LABEL)
        self.assertEqual(L.STATIC_ONLY_FINAL_LABEL, LABEL)

    def test_final_scope_label(self):
        m = {L14S.MARKER_KEY: L14S.MARKER_VALUE}
        self.assertEqual(L.final_scope_label({"task": "P4a", **m}), LABEL)
        self.assertIsNone(L.final_scope_label({"task": "P4a"}))
        self.assertIsNone(L.final_scope_label({"task": "P4a", L14S.MARKER_KEY: "fallback B"}))
        self.assertIsNone(L.final_scope_label({"task": "P4a", "dynamics": {"tasks": {}}, **m}))
        self.assertIsNone(L.final_scope_label(None))


class EndLabel(TLN.World_):
    def push_exam(self, extra: dict) -> None:
        repo = self.tmp / "hand"
        TLN.git(self.tmp, "clone", "-q", str(self.origin), str(repo))
        (repo / "pack/exams/lineage-2.json").write_text(json.dumps({**TLN.EXAM2, **extra}, indent=1) + "\n")
        TLN.git(repo, "add", "-A")
        TLN.git(repo, "commit", "-q", "-m", "lineage-2 exam with the fallback-B marker")
        TLN.git(repo, "push", "-q", "origin", "HEAD:main")
        TLN.git(self.live, "fetch", "-q", "origin")   # Driver.show_main reads origin/main of the live/scratch clone

    def promoted_final(self, final: dict) -> dict:
        st = json.loads((self.r2 / "state.json").read_text())
        st["promotions"] = [{"gen": 1, "id": "g1-aaa", "label": "better"}]
        st["champion"] = {"id": "g1-aaa", "label": "better", "dir": "x", "files": TLN.HARNESS, "sinceGen": 1}
        (self.r2 / "state.json").write_text(json.dumps(st))
        rd = self.r2 / "rounds/g1-aaa"
        rd.mkdir(parents=True)
        (rd / "round.json").write_text(json.dumps({"library_in": str(self.base), "library_outs": [str(self.base)]}))
        with open(self.r2 / "lineage.log", "a") as f:
            f.write(TLN.stop_json("plateau: 3 generations without a promotion", 4))
        self.d.tick()
        self.w.active.discard("jane-lineage-2-final.service")
        (self.r2 / "final.json").write_text(json.dumps(final))
        self.d.tick()
        return json.loads((self.r2 / "ended.json").read_text())

    FINAL = {"adopt": False, "criteria": {"heldout_parts": {"pass": False, "detail": "-"}}}

    def test_marker_labels_the_final(self):
        self.push_exam({L14S.MARKER_KEY: L14S.MARKER_VALUE})
        ended = self.promoted_final(self.FINAL)
        self.assertEqual(ended["final_scope"], LABEL)
        self.assertTrue(ended["final"].startswith(f"{LABEL}: not adopted by the final"), ended["final"])
        self.assertFalse(ended["adopted"])

    def test_no_marker_unchanged(self):
        ended = self.promoted_final(self.FINAL)
        self.assertNotIn("final_scope", ended)
        self.assertTrue(ended["final"].startswith("not adopted by the final"), ended["final"])

    def test_marker_beside_dynamics_unchanged(self):
        self.push_exam({L14S.MARKER_KEY: L14S.MARKER_VALUE, "dynamics": {"tasks": {}}})
        ended = self.promoted_final(self.FINAL)
        self.assertNotIn("final_scope", ended)

    def test_no_final_no_label(self):
        self.push_exam({L14S.MARKER_KEY: L14S.MARKER_VALUE})
        with open(self.r2 / "lineage.log", "a") as f:
            f.write(TLN.stop_json("plateau: 3 generations without a promotion", 4))
        self.d.tick()
        ended = json.loads((self.r2 / "ended.json").read_text())
        self.assertNotIn("final_scope", ended)
        self.assertIn("the held-out stays sealed", ended["final"])


if __name__ == "__main__":
    unittest.main()
