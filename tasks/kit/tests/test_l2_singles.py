"""L13 lot L2 tier-A single-stage packages T1310-T1316 (research/L13/tasks/l2-cards.md): package contract, referee config,
the referee-by-condition helper, and a start-pose overlap scan (no dynamic item starts inside a job fixture or another
item). Stdlib only (no lab tree, no GPU): python3 -m unittest tasks.kit.tests.test_l2_singles"""
from __future__ import annotations

import math
import re
import unittest
from pathlib import Path

import tasks.kit as K
from tasks.kit import matlab_gauge as G
from ci import withheld as WH

REPO = Path(__file__).resolve().parents[3]
SINGLES = ["T1310", "T1311", "T1312", "T1313", "T1314", "T1315", "T1316"]
OFFS = (16, 17, 18, 19)
CHECK_KINDS = {"in_region", "upright", "at_rest", "released", "left_start", "not_moved", "joint", "face_up", "in_slot",
               "pieces_in", "pieces_out", "tool_home", "wiped", "not_lifted"}
ROOM = {"bench", "stock_rack", "upholstery_store"}


def _parts(orb: str) -> dict:
    """{part name: [(size, at)]} of the scene's collision boxes (rotated ridges: their AABB is the wall's)."""
    out = {}
    for m in re.finditer(r'part "(\w+)" \{(.*?)\n\}', orb, re.S):
        bx = []
        for b in re.finditer(r'collision "box" \{ size = \[([^\]]+)\] m at = \[([^\]]+)\] m( rpy = \[[^\]]+\] deg)?', m.group(2)):
            s = [float(v) for v in b.group(1).split(",")]
            a = [float(v) for v in b.group(2).split(",")]
            if b.group(3):   # a 45-degree ridge: square bar, AABB side = diagonal
                d = max(s) if s.count(max(s)) == 1 else s[0]
                small = min(s)
                s = [v if v == d else small * math.sqrt(2.0) for v in s]
            bx.append((s, a))
        out[m.group(1)] = bx
    return out


def _instances(orb: str) -> dict:
    out = {}
    for m in re.finditer(r'instance\(part\.(\w+), id = "(\w+)", at = \[([^\]]+)\] m, body = "(\w+)"\)', orb):
        out[m.group(2)] = (m.group(1), [float(v) for v in m.group(3).split(",")], m.group(4))
    return out


def _aabbs(boxes, at, pad=0.0):
    return [([a[i] + at[i] - s[i] / 2 + pad for i in range(3)], [a[i] + at[i] + s[i] / 2 - pad for i in range(3)]) for s, a in boxes]


def _overlap(A, B, tol=0.0015) -> bool:
    return all(A[0][i] < B[1][i] - tol and B[0][i] < A[1][i] - tol for i in range(3))


class Packages(unittest.TestCase):
    def test_contract(self):
        for tid in SINGLES:
            t = K.load(REPO / "tasks" / tid)
            self.assertEqual(t["id"], tid)
            self.assertEqual(t.get("authored_for"), 13)
            self.assertEqual(t.get("domain"), "materials-lab")
            self.assertEqual(t["conditions"][0], "nominal")
            self.assertGreaterEqual(len(t["conditions"]), 2, tid)
            for ch in t["challenges"]:
                self.assertIn(ch["condition"], t["conditions"])
                self.assertIn("kit:", ch["what"], f"{tid}: a challenge names its withheld kit branch")
            self.assertTrue(t.get("l13_family") or "F" in t["sources"]["card"])
            self.assertEqual(set(t["backend"]), set(t["conditions"]))
            self.assertTrue((REPO / "tasks" / tid / "scene.orb").exists())

    def test_referee_config(self):
        from tasks.kit import chainjudge as CJ
        for tid in SINGLES:
            t = K.load(REPO / "tasks" / tid)
            gc = t["gt_cfg"]
            if gc.get("chain"):
                self.assertEqual(CJ.check(t), [], tid)
                for cond, gs in (gc.get("goals_by_condition") or {}).items():
                    self.assertIn(cond, t["conditions"])
                    m = G.goals_for(t, cond)
                    self.assertEqual(m["gt_cfg"]["goals"], gs)
                    errs = [e for e in CJ.check(m) if "no goal has stage" not in e]
                    self.assertEqual(errs, [], f"{tid} {cond}")
                continue
            for c in gc["checks"]:
                self.assertIn(c["kind"], CHECK_KINDS, f"{tid} {c['name']}")
                for cc in c.get("conditions") or []:
                    self.assertIn(cc, t["conditions"], f"{tid} {c['name']}")

    def test_judged_objects_present(self):
        for tid in SINGLES:
            t = K.load(REPO / "tasks" / tid)
            gc = t["gt_cfg"]
            for cond in t["conditions"]:
                L = K.layout(t, cond, K.seed_for(t, cond, "reg", 16))["items"]
                gs = (gc.get("goals_by_condition") or {}).get(cond) or gc.get("goals") or []
                objs = {c.get("object") for c in gc.get("checks") or [] if not c.get("conditions") or cond in c["conditions"]}
                for g in gs:
                    objs |= {(g.get("at") or {}).get("object")} | {c.get("object") for c in g.get("checks") or []
                                                                     if not c.get("conditions") or cond in c["conditions"]}
                for o in objs - {None}:
                    self.assertIn(o, L, f"{tid} {cond}")
                    self.assertFalse((L[o] or {}).get("absent"), f"{tid} {cond}: judged {o} is absent")

    def test_teacher_targets_exist(self):
        for tid in SINGLES:
            t = K.load(REPO / "tasks" / tid)
            rc = t["routine_cfg"]
            steps = ([s["cfg"] for s in rc["chain"]["stages"]] if rc.get("chain") else rc.get("steps") or [rc])
            items = t["layout"]["items"]
            for s in steps:
                self.assertIn(s["target"]["name"], items, tid)
                for key in ("pick", "place", "place_check"):
                    self.assertIn(key, s, f"{tid} {s['target']['name']}")
                cl = (s.get("place") or {}).get("clear")
                if cl:
                    self.assertIn(cl, rc, f"{tid}: place.clear names a region of routine_cfg")
            if rc.get("unstack") or any(s.get("unstack") for s in steps):
                self.assertIn("aside", rc)
                self.assertTrue(rc.get("item_sizes"))

    def test_validation_cells(self):
        for tid in SINGLES:
            td = REPO / "tasks" / tid
            if WH.subtest_skip(self, WH.isaac_reason(td), task=tid):
                continue
            t = K.load(td)
            for c in t["conditions"]:
                for p in t["profiles"]:
                    for o in OFFS:
                        sp = K.base_episode(td, c, p, K.seed_for(t, c, p, o))
                        self.assertEqual(sp["params"]["kit"]["condition"], c)

    def test_start_overlaps(self):
        """No dynamic item starts inside a job fixture or another dynamic item (every condition, seed +16, the nominal
        jitter ignored): the shelf-lip overlap found at authoring (cubes 2.5 mm into a 4 mm lip) is this test's case."""
        for tid in [*SINGLES, "T1302"]:
            td = REPO / "tasks" / tid
            t = K.load(td)
            orb = (td / "scene.orb").read_text()
            parts, inst = _parts(orb), _instances(orb)
            fixtures = [(n, bb) for n, (p, at, body) in inst.items() if body == "static" and n not in ROOM
                        for bb in _aabbs(parts.get(p, []), at)]
            for cond in t["conditions"]:
                L = K.layout(t, cond, K.seed_for(t, cond, "reg", 16))["items"]
                dyn = {}
                for n, (p, at, body) in inst.items():
                    if body != "dynamic" or (L.get(n) or {}).get("absent") or not (L.get(n) or {}).get("at"):
                        continue
                    if n.startswith("furnace_"):
                        continue
                    dyn[n] = _aabbs(parts.get(p, []), L[n]["at"])
                for n, bbs in dyn.items():
                    for fn, fb in fixtures:
                        for b in bbs:
                            self.assertFalse(_overlap(b, fb), f"{tid} {cond}: {n} starts inside {fn}")
                    for m, obs in dyn.items():
                        if m <= n:
                            continue
                        for a in bbs:
                            for b in obs:
                                self.assertFalse(_overlap(a, b), f"{tid} {cond}: {n} starts inside {m}")


class ByCondition(unittest.TestCase):
    def test_goals_for(self):
        meta = {"gt_cfg": {"goals": [{"name": "a"}], "goals_by_condition": {"v:x": [{"name": "b"}]}, "chain": {}}}
        self.assertEqual(G.goals_for(meta, "v:x")["gt_cfg"]["goals"], [{"name": "b"}])
        self.assertIs(G.goals_for(meta, "nominal"), meta)
        self.assertIs(G.goals_for(meta, None), meta)
        self.assertEqual(meta["gt_cfg"]["goals"], [{"name": "a"}], "the task meta is not changed")


if __name__ == "__main__":
    unittest.main()
