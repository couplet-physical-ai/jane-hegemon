"""D108 rule 3: the exam key `library_view` (stage/viewspec.py, last step of stage/round.py exam_hooks). Without the key
(lineages 1-9) exam_hooks returns exactly what it returned before; with `"narrow"` every library cell gets
`crystal.view = "narrow"` and `floor.view:make_hook` first in its hooks, and nothing else changes."""
from __future__ import annotations

import copy
import json
import unittest
from pathlib import Path

from stage import round as R
from stage import viewspec as VS
from stage.exam import HOOK

REPO = Path(__file__).resolve().parents[2]


def specs() -> list[dict]:
    kit = {"tid": "T533", "condition": "v:stacked", "profile": "reg", "seed": 960036, "layout": {"items": {}}}
    ft = {"task": "T533", "seed": 960036, "batch_module": "tasks.kit.batch", "params": {"kit": kit}, "hooks": [HOOK],
          "floor": {"scenario": "T533/v:stacked/reg", "profile": "reg"}, "jev": {"mode": "jev"},
          "crystal": {"library": "jhlib_x.library.r2", "l2": "off"}}
    p4a = {"task": "P4a", "seed": 960000, "params": {"setup": "x"}, "hooks": [HOOK],
           "floor": {"scenario": "P4a/nominal/reg", "profile": "reg"}, "crystal": {"library": "jhlib_x.library.r2", "l2": "on"}}
    bare = {"task": "P4a", "seed": 940100, "hooks": []}   # no library: untouched
    return [ft, p4a, bare]


class ViewKey(unittest.TestCase):
    def test_no_key_is_the_same_list(self):
        s = specs()
        self.assertIs(VS.apply({}, s), s)
        self.assertIs(VS.apply({"library_view": "wide"}, s), s)

    def test_bad_value_refused(self):
        with self.assertRaises(ValueError):
            VS.apply({"library_view": "Narrow"}, specs())

    def test_narrow(self):
        out = VS.apply({"library_view": "narrow"}, specs())
        self.assertEqual([s.get("crystal", {}).get("view") for s in out], ["narrow", "narrow", None])
        self.assertEqual(out[0]["hooks"], [VS.VIEW_HOOK, HOOK])
        self.assertEqual(out[2], specs()[2])
        again = VS.apply({"library_view": "narrow"}, out)
        self.assertEqual(again, out)   # idempotent: one view hook, first
        strip = [{**s, "hooks": [h for h in s["hooks"] if h != VS.VIEW_HOOK]} for s in out]
        for s in strip:
            if "crystal" in s:
                s["crystal"] = {k: v for k, v in s["crystal"].items() if k != "view"}
        self.assertEqual(strip, specs())   # nothing else changed

    def test_lineage9_exam_hooks_unchanged(self):
        e9 = json.loads((REPO / "pack" / "exams" / "lineage-9.json").read_text())
        self.assertNotIn("library_view", e9)
        base = R.exam_hooks(e9, specs())
        self.assertTrue(all("view" not in (s.get("crystal") or {}) for s in base))
        self.assertTrue(all(VS.VIEW_HOOK not in (s.get("hooks") or []) for s in base))
        e10 = copy.deepcopy(e9)
        e10["library_view"] = "narrow"
        nar = R.exam_hooks(e10, specs())
        self.assertEqual([s["hooks"][0] for s in nar[:2]], [VS.VIEW_HOOK, VS.VIEW_HOOK])
        # with the hook and the key taken away again, the specs are lineage 9's byte for byte
        undo = []
        for s in nar:
            s = {**s, "hooks": [h for h in s.get("hooks") or [] if h != VS.VIEW_HOOK]}
            if "crystal" in s:
                s["crystal"] = {k: v for k, v in s["crystal"].items() if k != "view"}
            undo.append(s)
        self.assertEqual(json.dumps(undo, sort_keys=True), json.dumps(base, sort_keys=True))


if __name__ == "__main__":
    unittest.main()
