"""tools/restfix.py (the blind start-pose fixer for the no-robot rest check). Stdlib only: synthetic task.json packages
(made-up ids T000 and T101-T109 that no exam names) and synthetic restcheck records: a 1.0 mm start gap lowered by 1.0 mm; a
0.5 mm gap over a compliant support (0.549 mm measured, 0.049 of it sink) lowered by 0.5 mm; a tipped box set to its
settled level pose with its rpy removed; a base item shared by conditions edited once; the refusals (overlap at start,
creep / awake, a 2 mm drop, a sideways move, a pose that does not end level, a moving support, a conflicting or missing
condition, a part that is not a layout item) leaving task.json byte-identical; the dry run; the file's own JSON style;
the aggregate's redaction. The real check: l12-world/restcheck.md (the blind run on public copies reproduces the hand
fixes of branch jh-l12-restcheck)."""
from __future__ import annotations

import importlib.util
import json
import math
import re
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("restfix", REPO / "tools" / "restfix.py")
F = importlib.util.module_from_spec(spec)
spec.loader.exec_module(F)


def q_yaw(deg, tilt_deg=0.0):
    """(w, x, y, z): yaw about z, then a tilt about the body's y."""
    h, t = math.radians(deg) / 2, math.radians(tilt_deg) / 2
    qz = (math.cos(h), 0.0, 0.0, math.sin(h))
    qy = (math.cos(t), 0.0, math.sin(t), 0.0)
    w1, x1, y1, z1 = qz
    w2, x2, y2, z2 = qy
    return (w1 * w2 - x1 * x2 - y1 * y2 - z1 * z2, w1 * x2 + x1 * w2 + y1 * z2 - z1 * y2,
            w1 * y2 - x1 * z2 + y1 * w2 + z1 * x2, w1 * z2 + x1 * y2 - y1 * x2 + z1 * w2)


def body(item, at0, at1, q0=(1, 0, 0, 0), q1=(1, 0, 0, 0), deg=0.0, creep=0.0, asleep=True, start=None, mn=0.0,
         side="static", nz=1.0, other="/World/Setting/rack/collision_1", kind="prop", path=None):
    s = math.dist(at0, at1) * 1e3
    return {"path": path or f"/World/Props/{item}", "name": item, "kind": kind, "settle_mm": round(s, 4),
            "creep_mm": creep, "settle_deg": deg, "settle_dz_mm": round((at1[2] - at0[2]) * 1e3, 4), "asleep_end": asleep,
            "pose0": {"at": list(at0), "wxyz": list(q0)}, "pose_settled": {"at": list(at1), "wxyz": list(q1)},
            "partners": [{"other": other, "side": side, "steps": 200, "min_mm": mn,
                          "start_mm": start if start is not None else round(s, 4), "nz": nz}]}


def still(item, at):
    b = body(item, at, at)
    b["partners"][0]["start_mm"] = 0.0
    return b


def rec(task, cond, bodies, ok=True):
    return {"task": task, "condition": cond, "ok": ok, "bodies": bodies}


TASK = {
    "id": "T000", "title": "synthetic", "conditions": ["nominal", "v:stacked", "v:jam", "v:moved"],
    "layout": {"items": {"box": {"at": [0.46, 0.0, 0.811], "yaw_deg": 0, "jitter_xy": [0.01, 0.01]},
                         "lid": {"absent": True}, "pad": {"at": [0.4, -0.3, 0.818], "yaw_deg": 0}},
               "conditions": {"v:stacked": {"items": {"lid": {"absent": False, "rel": "box", "at": [0.0, 0.0, 0.8545],
                                                               "yaw_deg": 0}}},
                              "v:jam": {"items": {"box": {"at": [0.42, -0.34, 0.8425], "yaw_deg": -30,
                                                          "rpy_deg": [0, 8, 0], "jitter_xy": [0.004, 0.004]}}},
                              "v:moved": {"items": {"pad": {"at": [0.37, 0.05, 0.818], "yaw_deg": 20}}}}},
    "challenges": [{"condition": "v:jam", "what": "it hangs tilted on the lip"}]}


def good_records(tid="T000"):
    box0, pad0 = [0.46, 0.0, 0.811], [0.4, -0.3, 0.818]
    pad1 = [0.4, -0.3, 0.818 - 0.000549]
    jam0, jam1 = [0.42, -0.34, 0.8425], [0.416948, -0.34011, 0.835]
    return [
        rec(tid, "nominal", [still("box", box0), body("pad", pad0, pad1, mn=-0.0495, start=0.5)]),
        rec(tid, "v:stacked", [still("box", box0), body("lid", [0.46, 0.0, 0.8545], [0.46, 0.0, 0.8535], start=1.0,
                                                         side="prop", other="/World/Props/box/collision_4"),
                               body("pad", pad0, pad1, mn=-0.0495, start=0.5)]),
        rec(tid, "v:jam", [body("box", jam0, jam1, q0=q_yaw(-30, 8), q1=q_yaw(-30.2748), deg=8.0048),
                           body("pad", pad0, pad1, mn=-0.0495, start=0.5)]),
        rec(tid, "v:moved", [still("box", box0), body("pad", [0.37, 0.05, 0.818], [0.37, 0.05, 0.818 - 0.000549],
                                                       mn=-0.0495, start=0.5)])]


class Base(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.root = Path(self.td.name)
        self.pk = self.root / "pkgs"

    def tearDown(self):
        self.td.cleanup()

    def put(self, task, tid="T000", indent=1):
        d = self.pk / tid
        d.mkdir(parents=True, exist_ok=True)
        t = dict(task, id=tid)
        (d / "task.json").write_text(json.dumps(t, indent=indent) + "\n")
        return d / "task.json"

    def detail(self, recs):
        p = self.root / "detail.json"
        p.write_text(json.dumps({"tool": "restcheck", "results": recs}))
        return p


class TestFixes(Base):
    def test_the_four_edits(self):
        tj = self.put(TASK)
        agg, log = F.run(self.pk, self.detail(good_records()), write=True)
        self.assertEqual((agg["packages_fixed"], agg["packages_refused"], agg["start_poses_edited"]), (1, 0, 4))
        self.assertEqual((agg["drop_by_1_0_mm"], agg["drop_by_0_5_mm"], agg["tip_set_to_settled_level_pose"]), (1, 2, 1))
        t = json.loads(tj.read_text())
        L = t["layout"]
        self.assertEqual(L["conditions"]["v:stacked"]["items"]["lid"]["at"], [0.0, 0.0, 0.8535])
        self.assertEqual(L["items"]["pad"]["at"], [0.4, -0.3, 0.8175])          # base: shared by 3 conditions, once
        self.assertEqual(L["conditions"]["v:moved"]["items"]["pad"]["at"], [0.37, 0.05, 0.8175])
        jam = L["conditions"]["v:jam"]["items"]["box"]
        self.assertEqual(jam["at"], [0.4169, -0.3401, 0.835])
        self.assertAlmostEqual(jam["yaw_deg"], -30.27, places=2)
        self.assertNotIn("rpy_deg", jam)
        self.assertEqual(jam["jitter_xy"], [0.004, 0.004])                       # the spread is never changed
        self.assertEqual(L["items"]["box"]["at"], [0.46, 0.0, 0.811])
        self.assertEqual(t["challenges"], [{"condition": "v:jam", "what": "it hangs tilted on the lip " + F.TIP_NOTE}])
        self.assertEqual((agg["tip_condition_texts_noted"], agg["tip_conditions_without_text"]), (1, 0))
        for w in ("authored", "start pose", "start_pose"):                       # neutral world text (overseer)
            self.assertNotIn(w, F.TIP_NOTE.lower())

    def test_style_kept_and_dry_run(self):
        tj = self.put(TASK, indent=2)
        before = tj.read_text()
        agg, _ = F.run(self.pk, self.detail(good_records()), write=False)
        self.assertEqual(agg["packages_fixed"], 1)
        self.assertEqual(tj.read_text(), before)
        F.run(self.pk, self.detail(good_records()), write=True)
        txt = tj.read_text()
        self.assertTrue(txt.startswith('{\n  "id"'))
        self.assertEqual(json.dumps(json.loads(txt), indent=2) + "\n", txt)

    def test_idempotent(self):
        self.put(TASK)
        F.run(self.pk, self.detail(good_records()), write=True)
        recs = [rec("T000", c, [still("box", [0.46, 0.0, 0.811])]) for c in TASK["conditions"]]
        agg, _ = F.run(self.pk, self.detail(recs), write=True)
        self.assertEqual((agg["packages_fixed"], agg["packages_unchanged"], agg["rows_needing_a_fix"]), (0, 1, 0))
        t = json.loads((self.pk / "T000" / "task.json").read_text())
        self.assertEqual(t["challenges"][0]["what"].count(F.TIP_NOTE), 1)                # noted once
        self.assertEqual(F.note_tip_conditions(t, ["v:jam"]), (0, 0))                     # idempotent

    def test_grid(self):
        self.assertEqual(F.grid(0.0004999), 0.0005)
        self.assertEqual(F.grid(0.416948), 0.4169)
        self.assertEqual(F.grid(-0.33905), -0.3391)
        self.assertEqual(F.grid(0.0009999), 0.001)


class TestRefusals(Base):
    def refused(self, recs, why, task=TASK):
        tj = self.put(task)
        before = tj.read_text()
        agg, log = F.run(self.pk, self.detail(recs), write=True)
        self.assertEqual(agg["packages_refused"], 1, log)
        self.assertGreaterEqual(agg["refusals"][why], 1, agg["refusals"])
        self.assertEqual(tj.read_text(), before)

    def test_overlap_at_start(self):
        r = good_records()
        r[1]["bodies"][1]["partners"][0]["start_mm"] = -0.3
        self.refused(r, "OVERLAP_AT_START")

    def test_creep_or_awake(self):
        r = good_records()
        r[0]["bodies"][0]["creep_mm"] = 0.9
        self.refused(r, "NOT_AT_REST")
        r = good_records()
        r[0]["bodies"][0]["asleep_end"] = False
        r[0]["bodies"][0]["settle_mm"] = 0.3
        self.refused(r, "NOT_AT_REST")

    def test_large_drop(self):
        r = good_records()
        r[1]["bodies"][1] = body("lid", [0.46, 0.0, 0.8545], [0.46, 0.0, 0.8525], start=2.0, side="prop",
                                 other="/World/Props/box/collision_4")
        self.refused(r, "DROP_TOO_LARGE")

    def test_sideways(self):
        r = good_records()
        r[1]["bodies"][1] = body("lid", [0.46, 0.0, 0.8545], [0.4602, 0.0, 0.8535], start=1.0, side="prop",
                                 other="/World/Props/box/collision_4")
        self.refused(r, "MOVES_SIDEWAYS")

    def test_not_level(self):
        r = good_records()
        r[2]["bodies"][0] = body("box", [0.42, -0.34, 0.8425], [0.4169, -0.3401, 0.8370], q0=q_yaw(-30, 8),
                                 q1=q_yaw(-30, 3), deg=5.0)
        self.refused(r, "NOT_LEVEL")

    def test_support_moves(self):
        r = good_records()
        r[1]["bodies"][0] = body("box", [0.46, 0.0, 0.811], [0.46, 0.0, 0.8105], start=0.5)
        self.refused(r, "SUPPORT_MOVES")

    def test_conflict_on_a_shared_entry(self):
        r = good_records()
        r[3]["bodies"][1] = still("pad", [0.37, 0.05, 0.818])
        r[0]["bodies"][1] = still("pad", [0.4, -0.3, 0.818])     # nominal says nothing, v:stacked / v:jam say -0.5
        self.refused(r, "CONFLICT")

    def test_missing_condition(self):
        self.refused(good_records()[:3], "NO_RECORD")

    def test_not_a_layout_item(self):
        r = good_records()
        r[0]["bodies"].append(body("drawer", [0.5, 0, 0.7], [0.5, 0, 0.699], kind="jointed",
                                   path="/World/Setting/cabinet/drawer"))
        self.refused(r, "NOT_A_LAYOUT_ITEM")

    def test_rel_tip(self):
        r = good_records()
        r[1]["bodies"][1] = body("lid", [0.46, 0.0, 0.8545], [0.462, 0.0, 0.85], q1=q_yaw(10), deg=4.0, side="prop",
                                 other="/World/Props/box/collision_4")
        self.refused(r, "REL_TIP")


class TestRedaction(Base):
    def test_aggregate_has_no_names(self):
        self.put(TASK, tid="T107")
        r = good_records("T107")
        agg, _ = F.run(self.pk, self.detail(r), write=False)
        txt = F.aggregate_text(agg)
        for bad in ("T107", "box", "lid", "pad", "nominal", "v:", "/World", str(self.pk)):
            self.assertNotIn(bad, txt)
        allowed = set(F.REASONS) | {"AGGREGATE", "NOT"}
        for w in re.findall(r"[A-Za-z_][A-Za-z_]*", txt):
            self.assertTrue(w.islower() or w in allowed, w)

    def test_cli_aggregate_prints_counts_only(self):
        import contextlib
        import io
        self.put(TASK, tid="T108")
        p = self.detail(good_records("T108"))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = F.main(["--packages", str(self.pk), "--detail", str(p), "--aggregate"])
        self.assertEqual(rc, 0)
        self.assertNotIn("T108", out.getvalue())
        self.assertIn("packages fixed: 1 (NOT written: dry run)", out.getvalue())


if __name__ == "__main__":
    unittest.main()
