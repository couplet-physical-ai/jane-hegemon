"""tools/overlapfix.py (lineage-12: fix at-load overlaps from geometry, blind on the never-exposed group). Stdlib part:
the detail file formats, pair classes and the moving side, the REL mover rule, write-back styles, the 0.1 mm grid,
routine regions, the aggregate's redaction and the --detail guard. numpy + pxr part (skipped without them; the devbox
venv /data/jane-hegemon/scratch/jh-l12-overlapfix/venv has both): the separating-axis depth and move, and whole
synthetic packages (a hand-written setting layer, made-up ids T000 and T101-T105 that no exam names) with REST, WALL
and REL overlaps injected and the refusals (GEOM_MISMATCH, BELOW, ROBOT, NEW_OVERLAP) leaving task.json untouched."""
from __future__ import annotations

import importlib.util
import io
import json
import math
import os
import re
import stat
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))
spec = importlib.util.spec_from_file_location("overlapfix", REPO / "tools" / "overlapfix.py")
X = importlib.util.module_from_spec(spec)
spec.loader.exec_module(X)

try:
    import numpy as np   # noqa: F401
    from pxr import Usd   # noqa: F401
    HAVE_GEO = True
except Exception:   # noqa: BLE001
    HAVE_GEO = False


def _task(tid="T000", items=None, conds=None, **kw):
    return {"id": tid, "title": "made up", "conditions": ["nominal", *(conds or {}).keys()], "profiles": ["reg", "hard"],
            "layout": {"items": items or {}, "conditions": conds or {}}, **kw}


def _pair(a, b, worst, at="nominal|nominal", normal=(0.0, 0.0, 1.0), side_a="prop", side_b="static", kind="prop-static",
          nominal=None):
    return {"a": a, "b": b, "side_a": side_a, "side_b": side_b, "kind": kind, "pass": "A", "worst_mm": worst,
            "worst_at": at, "normal": list(normal), "point": [0.0, 0.0, 0.0], "nominal_mm": nominal or {},
            "layouts_hit": 1}


class TestStdlib(unittest.TestCase):
    def test_load_detail_both_formats(self):
        rows = [{"task": "T000", "ok": True, "pairs": []}, {"task": "T101", "ok": False}]
        with tempfile.TemporaryDirectory() as d:
            p1, p2 = Path(d) / "a.json", Path(d) / "b.jsonl"
            p1.write_text(json.dumps({"tool": "overlapcheck", "results": rows}))
            p2.write_text("\n".join(json.dumps(r) for r in rows) + "\n")
            for p in (p1, p2):
                got = X.load_detail(p)
                self.assertEqual(sorted(got), ["T000", "T101"])
                self.assertFalse(got["T101"]["ok"])

    def test_hit_pairs_threshold(self):
        r = {"pairs": [{"worst_mm": -0.04}, {"worst_mm": -0.06}, {"worst_mm": -2.0}]}
        self.assertEqual([p["worst_mm"] for p in X.hit_pairs(r)], [-0.06, -2.0])

    def test_owner(self):
        self.assertEqual(X.owner("/World/Props/box/c"), ("props", "box"))
        self.assertEqual(X.owner("/World/Setting/rack/collision_5"), ("setting", "rack"))
        self.assertEqual(X.owner("/World/Era2/cloth/c"), ("era2", "cloth"))
        self.assertEqual(X.owner("/World/Bench/left_arm/link6/c")[0], "cell")
        self.assertEqual(X.owner("/World/Props/dressing/d01/c")[0], "dressing")

    def test_json_style_roundtrip(self):
        obj = {"id": "T000", "s": "caf\u00e9", "n": [0.8425, 1, -0.07]}
        for kw in (dict(indent=1), dict(indent=1, ensure_ascii=False), dict(indent=2)):
            text = json.dumps(obj, **kw) + "\n"
            st = X.json_style(text, obj)
            self.assertIsNotNone(st)
            self.assertEqual(X.dump_style(obj, st), text)
        self.assertIsNone(X.json_style('{"id":"T000","s":"caf\\u00e9","n":[0.8425,1,-0.07]}  \n', obj))

    def test_grid(self):
        self.assertEqual(X.ceil_grid(0.84246), 0.8425)
        self.assertEqual(X.ceil_grid(0.8425), 0.8425)              # exactly on the grid stays
        self.assertEqual(X.ceil_grid(0.8432 - 1e-12), 0.8432)       # float noise does not add a step
        self.assertEqual(X.ceil_grid(-0.05967), -0.0596)
        self.assertEqual(X.floor_grid(0.11013), 0.1101)
        self.assertEqual(X.floor_grid(-0.0349), -0.0349)

    def test_classify_normal(self):
        self.assertEqual(X.classify_normal(1.0, False), "REST")
        self.assertEqual(X.classify_normal(math.cos(math.radians(20)), False), "REST")   # a 20-degree peg face
        self.assertEqual(X.classify_normal(0.0, False), "WALL")
        self.assertEqual(X.classify_normal(0.0, True), "REL")
        self.assertEqual(X.classify_normal(1.0, True), "REST")      # stacked on a prop
        self.assertEqual(X.classify_normal(-1.0, False), "BELOW")
        self.assertEqual(X.classify_normal(0.6, False), "OBLIQUE")
        self.assertEqual(X.classify_normal(-0.6, True), "OBLIQUE")

    def _t2(self):
        return _task(items={"base": {"at": [0.5, 0, 0.8]}, "add": {"absent": True}, "fix": {"at": [0.3, 0, 0.8]}},
                     conds={"v:c": {"items": {"add": {"absent": False, "at": [0.61, 0, 0.8]}}},
                            "v:d": {"items": {"base": {"at": [0.5, 0.1, 0.8]}, "fix": {"at": [0.3, 0, 0.8]}}}})

    def test_mover_side_and_normal(self):
        t = self._t2()
        side, mover, other, n, ok = X.mover_of(t, "nominal", _pair("/World/Setting/s/c", "/World/Props/base/c", -1.0,
                                                                      normal=(0, 0, -1), side_a="static", side_b="prop"))
        self.assertEqual((side, mover, other, ok), ("b", "base", "", "static"))
        self.assertEqual(n, [0, 0, 1])                                # turned toward the moving side
        side, mover, *_ = X.mover_of(t, "nominal", _pair("/World/Props/base/c", "/World/Props/fix/d", -1.0,
                                                           normal=(1, 0, 0), side_b="jointed"))
        self.assertEqual((side, mover), ("a", "base"))                # a prop over a jointed part moves
        side, mover, *_ = X.mover_of(t, "nominal", _pair("/World/Props/fix/d", "/World/Setting/s/c", -1.0,
                                                           normal=(1, 0, 0), side_a="jointed"))
        self.assertEqual((side, mover), ("a", "fix"))                 # a jointed part over a static moves

    def test_mover_refusals(self):
        t = self._t2()
        cases = [(_pair("/World/Bench/l/c", "/World/Props/base/c", -1, side_a="robot"), "ROBOT"),
                 (_pair("/World/Setting/s/c", "/World/Setting/t/c", -1, side_a="static", kind="static-static"), "STATIC_STATIC"),
                 (_pair("/World/Era2/cl/c", "/World/Setting/s/c", -1, side_a="prop"), "ERA2"),
                 (_pair("/World/Props/fix/c", "/World/Props/base/c", -1, side_a="jointed", side_b="jointed"), "JOINTED_PAIR"),
                 (_pair("/World/Props/nolayout/c", "/World/Setting/s/c", -1), "NO_LAYOUT_ITEM"),
                 (_pair("/World/Props/base/c", "/World/Props/fix/c", -1, normal=(1, 0, 0), side_b="prop",
                        kind="prop-prop"), "REL_AMBIGUOUS")]
        for p, code in cases:
            with self.assertRaises(X.Refuse) as cm:
                X.mover_of(t, "nominal", p)
            self.assertEqual(cm.exception.code, code, p)

    def test_rel_mover_rule(self):
        t = self._t2()
        self.assertEqual(X.rel_mover(t, "v:c", "base", "add"), "b")      # the box the condition adds
        self.assertEqual(X.rel_mover(t, "v:c", "add", "base"), "a")
        self.assertIsNone(X.rel_mover(t, "v:d", "base", "fix"))           # both overridden: ambiguous
        t["layout"]["conditions"]["v:d"]["items"].pop("fix")
        self.assertEqual(X.rel_mover(t, "v:d", "base", "fix"), "a")       # only one overridden
        t["layout"]["conditions"]["v:c"]["items"]["add"]["rel"] = "base"
        self.assertEqual(X.rel_mover(t, "v:c", "base", "add"), "b")       # already relative
        side, mover, other, n, _ = X.mover_of(t, "v:c", _pair("/World/Props/base/c", "/World/Props/add/c", -1.0,
                                                                normal=(-1, 0, 0), side_b="prop", kind="prop-prop"))
        self.assertEqual((side, mover, other, n), ("b", "add", "base", [1, 0, 0]))

    def test_at_source_and_scope_fields(self):
        t = self._t2()
        self.assertEqual(X.at_source(t, "v:c", "add"), ("cond", "v:c"))
        self.assertEqual(X.at_source(t, "v:c", "base"), ("base",))
        self.assertEqual(X.spec_field(("cond", "v:c"), "add"), "layout.conditions.v:c.items.add")
        self.assertFalse(X.present(t, "nominal", "add"))
        self.assertTrue(X.present(t, "v:c", "add"))

    def test_regions(self):
        cfg = {"pick": {"center": [0.4, 0.1], "half": [0.1, 0.05]}, "chain": {"stages": [{"cfg": {"place": {
            "center": [0.2, 0.5], "half": [0.02, 0.02], "surface_z": 0.7}}}]}, "x": {"center": [1, 2]}}
        self.assertEqual(sorted(X.regions(cfg)), [(0.2, 0.5, 0.02, 0.02), (0.4, 0.1, 0.1, 0.05)])
        self.assertEqual(X.regions(repr(cfg)), X.regions(cfg))
        self.assertEqual(X.regions("not a literal ("), [])

    def _recs(self):
        return [
            {"task": "T000", "status": "fixed", "code": None, "written": True,
             "pairs": [{"a": "/World/Props/secretbox/c", "b": "/World/Setting/secretrack/c", "class": "REST", "kind": "prop-static"},
                       {"a": "/World/Props/secretbox/c", "b": "/World/Setting/secretrack/d", "class": "WALL", "kind": "prop-static"}],
             "edits": [{"class": "REST", "field": "layout.items.secretbox.at[2]", "move_mm": 1.3},
                       {"class": "REL", "rel_made": True, "shift_mm": 0.0}]},
            {"task": "T101", "status": "refused", "code": "ROBOT", "why": "a robot link T101 /World/Bench",
             "pairs": [{"a": "/World/Bench/x", "b": "/World/Props/secretbox/c", "class": "OTHER", "code": "ROBOT",
                        "kind": "articulated-link"}, {"a": "/World/Props/secretbox/c", "b": "/World/Setting/q", "class": "REST",
                                                      "kind": "prop-static"}]},
            {"task": "T102", "status": "clean"},
            {"task": "T103", "status": "refused", "code": "NO_DETAIL", "pairs": []}]

    def test_aggregate_counts(self):
        a = X.aggregate(self._recs())
        self.assertEqual((a["packages"], a["fixed"], a["refused"], a["clean"], a["with_hit"]), (4, 1, 2, 1, 2))
        self.assertEqual(a["pairs_by_class"], {"REST": 2, "WALL": 1, "REL": 0, "OTHER": 1})
        self.assertEqual(a["edits_by_class"], {"REST": 1, "WALL": 0, "REL": 1})
        self.assertEqual((a["pairs_left"], a["packages_refused_with_hit"]), (2, 1))
        self.assertEqual(a["pairs_left_by_kind"]["articulated-link"], 1)
        self.assertEqual(a["refused_by_code"], {"ROBOT": 1, "NO_DETAIL": 1})
        self.assertEqual(a["pairs_refused_by_code"], {"ROBOT": 1})
        self.assertEqual(a["move_bands"]["0.5-2 mm"], 1)

    def test_aggregate_redaction(self):
        text = X.aggregate_text(X.aggregate(self._recs()), dry=False)
        for bad in ("T000", "T101", "T00", "/World", "secret", "layout.", "Bench", "1.3"):
            self.assertNotIn(bad, text)
        for line in text.splitlines():
            self.assertNotRegex(line, r"T\d{3}|/World|\.usd|layout\.")

    def test_detail_guard_refuses_unexposed(self):
        with tempfile.TemporaryDirectory() as d:
            pk = Path(d) / "T000"
            pk.mkdir()
            (pk / "task.json").write_text(json.dumps(_task()))
            det = Path(d) / "det.json"
            det.write_text(json.dumps({"tool": "overlapcheck", "results": [{"task": "T000", "ok": True, "pairs": []}]}))
            buf = io.StringIO()
            old = X._OUT
            X._OUT = buf
            try:
                rc = X.main(["--pairs", str(det), "--detail", str(pk)])
            finally:
                X._OUT = old
            self.assertEqual(rc, 2)
            self.assertIn("exposed packages only", buf.getvalue())
            self.assertNotIn("T000", buf.getvalue())

    def test_aggregate_main_stdlib_paths(self):
        """--aggregate end to end on packages that never reach the geometry (no hit, no record, a robot pair): counts
        only on stdout, the private log 0600 holds the per-package detail, task.json untouched."""
        with tempfile.TemporaryDirectory() as d:
            ids = ["T000", "T101", "T102"]
            for tid in ids:
                pk = Path(d) / tid
                pk.mkdir()
                (pk / "task.json").write_text(json.dumps(_task(tid, items={"secretbox": {"at": [0.5, 0, 0.8]}}), indent=1) + "\n")
            rows = [{"task": "T000", "ok": True, "pairs": []},
                    {"task": "T101", "ok": True, "pairs": [_pair("/World/Bench/arm/c", "/World/Props/secretbox/c", -3.0,
                                                                 side_a="robot", kind="articulated-link")]}]
            det = Path(d) / "det.json"
            det.write_text(json.dumps({"tool": "overlapcheck", "results": rows}))
            log = Path(d) / "log.json"
            before = {t: (Path(d) / t / "task.json").read_bytes() for t in ids}
            buf, old, sil = io.StringIO(), X._OUT, X._silence
            X._OUT, X._silence = buf, (lambda: None)
            try:
                rc = X.main(["--pairs", str(det), "--aggregate", "--private-log", str(log), *(str(Path(d) / t) for t in ids)])
            finally:
                X._OUT, X._silence = old, sil
            out = buf.getvalue()
            self.assertEqual(rc, 0)
            for bad in ids + ["secretbox", "/World", str(d)]:
                self.assertNotIn(bad, out)
            self.assertIn("refused packages by reason: NO_DETAIL 1, ROBOT 1", out)
            self.assertIn("packages with a hit 1, hit pairs 1", out)
            self.assertEqual(stat.S_IMODE(os.stat(log).st_mode), 0o600)
            self.assertIn("T101", log.read_text())
            self.assertEqual(before, {t: (Path(d) / t / "task.json").read_bytes() for t in ids})


# ------------------------------------------------------------------------------------------------ numpy + pxr
SETTING = """#usda 1.0
(
    defaultPrim = "World"
    metersPerUnit = 1
    upAxis = "Z"
)

def Xform "World"
{
    def Xform "Setting"
    {
        def Xform "shelf"
        {
%(statics)s
        }
    }
    def Xform "Props"
    {
%(props)s
    }
}
"""


def _cube(name, at, scale, indent="            ", body=False):
    api = '"PhysicsCollisionAPI"' + (', "PhysicsRigidBodyAPI"' if body else "")
    return (f'{indent}def Cube "{name}" (\n{indent}    prepend apiSchemas = [{api}]\n{indent})\n{indent}{{\n'
            f'{indent}    double size = 1\n{indent}    double3 xformOp:translate = ({at[0]}, {at[1]}, {at[2]})\n'
            f'{indent}    float3 xformOp:scale = ({scale[0]}, {scale[1]}, {scale[2]})\n'
            f'{indent}    uniform token[] xformOpOrder = ["xformOp:translate", "xformOp:scale"]\n{indent}}}\n')


def _prop(name, size):
    """A box prop: item root with a rigid body, its collider's bottom at the item's z."""
    return (f'        def Xform "{name}" (\n            prepend apiSchemas = ["PhysicsRigidBodyAPI"]\n        )\n        {{\n'
            f'            double3 xformOp:translate = (0, 0, 0)\n            quatf xformOp:orient = (1, 0, 0, 0)\n'
            f'            uniform token[] xformOpOrder = ["xformOp:translate", "xformOp:orient"]\n'
            + _cube("c", (0, 0, size[2] / 2), size, indent="            ") + "        }\n")


@unittest.skipUnless(HAVE_GEO, "numpy / pxr not importable (the devbox venv has them)")
class TestGeometry(unittest.TestCase):
    def _box(self, centre, half, R=None):
        V, N, E = X.box_shape(1.0)
        R = np.eye(3) if R is None else R
        A = R @ np.diag(np.asarray(half, float) * 2)
        Vw = V @ A.T + np.asarray(centre, float)
        Nw = N @ np.linalg.inv(A)
        Nw /= np.linalg.norm(Nw, axis=1, keepdims=True)
        Ew = E @ A.T
        Ew /= np.linalg.norm(Ew, axis=1, keepdims=True)
        return Vw, Nw, Ew

    def test_sat_depth_and_gap(self):
        a = self._box((0, 0, 0), (0.05, 0.05, 0.05))
        b = self._box((0.0997, 0, 0), (0.05, 0.05, 0.05))
        s, ax = X.sat_sep(b, a)
        self.assertAlmostEqual(s, -0.0003, places=9)
        self.assertAlmostEqual(abs(ax[0]), 1.0)
        self.assertGreater(ax[0], 0)                                   # from a toward b
        c = self._box((0.102, 0, 0), (0.05, 0.05, 0.05))
        self.assertAlmostEqual(X.sat_sep(c, a)[0], 0.002, places=9)
        R = X._rz(45)
        d = self._box((0.05 + 0.05 * math.sqrt(2) - 0.001, 0, 0), (0.05, 0.05, 0.05), R)   # corner 1 mm in
        self.assertAlmostEqual(X.sat_sep(d, a)[0], -0.001, places=7)

    def test_t_along(self):
        slab = self._box((0, 0, -0.01), (0.2, 0.2, 0.01))
        box = self._box((0, 0, 0.025 - 0.001), (0.05, 0.04, 0.025))      # sunk 1 mm
        self.assertAlmostEqual(X.t_along(box, slab, [0, 0, 1], 0.00005), 0.00105, places=9)
        up = self._box((0, 0, 0.026), (0.05, 0.04, 0.025))
        self.assertEqual(X.t_along(up, slab, [0, 0, 1], 0.00005), -math.inf)
        R = X._rz(30) @ np.array([[math.cos(math.radians(8)), 0, math.sin(math.radians(8))], [0, 1, 0],
                                  [-math.sin(math.radians(8)), 0, math.cos(math.radians(8))]])
        tilt = self._box((0, 0, 0.03), (0.05, 0.04, 0.025), R)
        low = (tilt[0] @ [0, 0, 1]).min()
        self.assertAlmostEqual(X.t_along(tilt, slab, [0, 0, 1], 0.0), -low, places=9)

    def test_prism_contains_cylinder(self):
        V, N, E = X.prism_shape(0.03, 0.1, "Z")
        r = np.hypot(V[:, 0], V[:, 1])
        self.assertTrue(np.all(r >= 0.03 - 1e-12))
        self.assertLess(r.max(), 0.03 / math.cos(math.pi / X.PRISM_N) + 1e-12)
        Vx = X.prism_shape(0.03, 0.1, "X")[0]
        self.assertAlmostEqual(np.ptp(Vx[:, 0]), 0.1)


@unittest.skipUnless(HAVE_GEO, "numpy / pxr not importable (the devbox venv has them)")
class TestSynthetic(unittest.TestCase):
    """Whole packages in a temp dir: a shelf slab (top z 0.80) with a back wall (inner face y 0.20), box props; overlaps
    injected by hand; the detail rows carry the analytic depths (not the tool's own numbers)."""

    def _pkg(self, d, tid, items, conds, statics_extra="", props=("box", "box2")):
        statics = _cube("slab", (0.5, 0, 0.79), (0.6, 0.6, 0.02)) + _cube("wall", (0.5, 0.21, 0.83), (0.6, 0.02, 0.06)) \
            + statics_extra
        pr = "".join(_prop(p, (0.1, 0.08, 0.05)) for p in props)
        pk = Path(d) / tid
        (pk / "isaac").mkdir(parents=True)
        (pk / "isaac" / "setting.usda").write_text(SETTING % {"statics": statics, "props": pr})
        t = _task(tid, items=items, conds=conds, routine_cfg={"pick": {"center": [0.5, 0.0], "half": [0.3, 0.3]}})
        (pk / "task.json").write_text(json.dumps(t, indent=1) + "\n")
        return pk

    def _run(self, pk, pairs, write=True):
        res = {"task": pk.name, "ok": True, "pairs": pairs}
        return X.Fixer(pk, res).run(write=write)

    def _labels(self, pk, cond):
        import tasks.kit as K
        from tools.overlapcheck import extreme_layouts
        return extreme_layouts(K.load(pk), cond)

    def test_rest(self):
        with tempfile.TemporaryDirectory() as d:
            pk = self._pkg(d, "T000", {"box": {"at": [0.5, 0.0, 0.80], "yaw_deg": 0, "jitter_xy": [0.004, 0.004],
                                               "jitter_yaw_deg": 5}},
                           {"v:sunk": {"items": {"box": {"at": [0.5, 0.0, 0.7985], "yaw_deg": 0, "jitter_xy": [0.004, 0.004],
                                                         "jitter_yaw_deg": 5}}}})
            before = json.loads((pk / "task.json").read_text())
            r = self._run(pk, [_pair("/World/Props/box/c", "/World/Setting/shelf/slab", -1.5, at="v:sunk|nominal",
                                     nominal={"v:sunk": -1.5})])
            self.assertEqual(r["status"], "fixed", r)
            ed = r["edits"][0]
            self.assertEqual((ed["class"], ed["field"], ed["before"], ed["after"]),
                             ("REST", "layout.conditions.v:sunk.items.box.at[2]", 0.7985, 0.8001))
            after = json.loads((pk / "task.json").read_text())
            before["layout"]["conditions"]["v:sunk"]["items"]["box"]["at"][2] = 0.8001
            self.assertEqual(after, before)                       # exactly one number changed
            self.assertGreaterEqual(r["verify"]["target_min_mm"], X.CLEAR_MM - X.ROUND_ALLOW_MM)

    def test_two_movers_one_package(self):
        with tempfile.TemporaryDirectory() as d:
            items = {"box": {"at": [0.4, 0.0, 0.799], "yaw_deg": 0}, "box2": {"at": [0.6, 0.0, 0.798], "yaw_deg": 0}}
            pk = self._pkg(d, "T101", items, {})
            r = self._run(pk, [_pair("/World/Props/box/c", "/World/Setting/shelf/slab", -1.0, nominal={"nominal": -1.0}),
                               _pair("/World/Props/box2/c", "/World/Setting/shelf/slab", -2.0, nominal={"nominal": -2.0})])
            self.assertEqual(r["status"], "fixed", r)
            self.assertEqual(sorted((e["mover"], e["after"]) for e in r["edits"]), [("box", 0.8001), ("box2", 0.8001)])
            self.assertEqual(r["verify"]["new_overlaps"], 0)

    def test_wall_with_jitter_and_yaw(self):
        with tempfile.TemporaryDirectory() as d:
            items = {"box": {"at": [0.5, 0.165, 0.80], "yaw_deg": 0, "jitter_xy": [0.0, 0.002], "jitter_yaw_deg": 0}}
            pk = self._pkg(d, "T101", items, {})
            lab = max(self._labels(pk, "nominal"), key=lambda kv: kv[1]["items"]["box"]["at"][1])[0]
            r = self._run(pk, [_pair("/World/Props/box/c", "/World/Setting/shelf/wall", -7.0, at=f"nominal|{lab}",
                                     normal=(0, -1, 0), nominal={"nominal": -5.0})])
            self.assertEqual(r["status"], "fixed", r)
            ed = r["edits"][0]
            # y + 0.04 (half) + 0.002 (jitter) <= 0.20 - 0.00005 -> y <= 0.15795 -> 0.1579
            self.assertEqual((ed["class"], ed["field"], ed["after"]), ("WALL", "layout.items.box.at[1]", 0.1579))

    def test_wall_jointed_part_moves_only_along_its_slide(self):
        with tempfile.TemporaryDirectory() as d:
            items = {"box": {"at": [0.5, 0.165, 0.80], "yaw_deg": 0}}
            pk = self._pkg(d, "T102", items, {})
            text = (pk / "task.json").read_text()
            pair = [_pair("/World/Props/box/c", "/World/Setting/shelf/wall", -5.0, normal=(0, -1, 0), side_a="jointed",
                          kind="articulated-link", nominal={"nominal": -5.0})]
            r = self._run(pk, pair)
            self.assertEqual((r["status"], r["code"]), ("refused", "JOINT_AXIS"), r)     # no articulated entry
            for dirv, want in (([1.0, 0.0, 0.0], "refused"), ([0.0, 1.0, 0.0], "fixed")):
                t = json.loads(text)
                t["articulated"] = [{"id": "slide_box", "body": "box", "joint": "slide", "type": "prismatic", "dir": dirv}]
                (pk / "task.json").write_text(json.dumps(t, indent=1) + "\n")
                r = self._run(pk, pair, write=False)
                self.assertEqual(r["status"], want, r)
            self.assertEqual(r["edits"][0]["after"], 0.1599)

    def test_wall_refused_new_overlap_and_mismatch(self):
        with tempfile.TemporaryDirectory() as d:
            # a second wall in front: moving the box clear of the back wall pushes it into the front one
            extra = _cube("front", (0.5, 0.111, 0.83), (0.6, 0.02, 0.06))
            items = {"box": {"at": [0.5, 0.165, 0.80], "yaw_deg": 0}}
            pk = self._pkg(d, "T102", items, {}, statics_extra=extra)
            text = (pk / "task.json").read_text()
            r = self._run(pk, [_pair("/World/Props/box/c", "/World/Setting/shelf/wall", -5.0, at="nominal|nominal",
                                     normal=(0, -1, 0), nominal={"nominal": -5.0})])
            self.assertEqual((r["status"], r["code"]), ("refused", "NEW_OVERLAP"), r)
            r = self._run(pk, [_pair("/World/Props/box/c", "/World/Setting/shelf/wall", -9.0, at="nominal|nominal",
                                     normal=(0, -1, 0))])
            self.assertEqual((r["status"], r["code"]), ("refused", "GEOM_MISMATCH"), r)
            r = self._run(pk, [_pair("/World/Props/box/c", "/World/Setting/shelf/wall", -5.0, normal=(0, 0, -1))])
            self.assertEqual((r["status"], r["code"]), ("refused", "BELOW"), r)
            self.assertEqual((pk / "task.json").read_text(), text)    # nothing written by a refusal

    def test_rel(self):
        with tempfile.TemporaryDirectory() as d:
            items = {"box": {"at": [0.5, 0.0, 0.80], "yaw_deg": 0, "jitter_xy": [0.006, 0.0], "jitter_yaw_deg": 0},
                     "box2": {"absent": True}}
            conds = {"v:behind": {"items": {"box2": {"absent": False, "at": [0.61, 0.0, 0.80], "yaw_deg": 0,
                                                     "jitter_xy": [0.006, 0.0], "jitter_yaw_deg": 0}}}}
            pk = self._pkg(d, "T103", items, conds)
            labs = self._labels(pk, "v:behind")
            lab, lay = min(labs, key=lambda kv: kv[1]["items"]["box2"]["at"][0] - kv[1]["items"]["box"]["at"][0])
            gap = lay["items"]["box2"]["at"][0] - lay["items"]["box"]["at"][0] - 0.1
            self.assertLess(gap, -0.001)
            r = self._run(pk, [_pair("/World/Props/box2/c", "/World/Props/box/c", round(gap * 1000, 4),
                                     at=f"v:behind|{lab}", normal=(1, 0, 0), side_b="prop", kind="prop-prop")])
            self.assertEqual(r["status"], "fixed", r)
            ed = r["edits"][0]
            self.assertEqual(ed["class"], "REL")
            self.assertEqual(ed["after"], {"absent": False, "at": [0.11, 0.0, 0.8], "yaw_deg": 0, "jitter_xy": [0.006, 0.0],
                                           "jitter_yaw_deg": 0, "rel": "box"})
            self.assertEqual(ed["shift_mm"], 0.0)
            t = json.loads((pk / "task.json").read_text())
            self.assertEqual(t["layout"]["conditions"]["v:behind"]["items"]["box2"]["rel"], "box")

    def test_rel_shifted_when_the_nominal_touches(self):
        with tempfile.TemporaryDirectory() as d:
            items = {"box": {"at": [0.5, 0.0, 0.80], "yaw_deg": 0, "jitter_xy": [0.003, 0.0], "jitter_yaw_deg": 0},
                     "box2": {"absent": True}}
            conds = {"v:behind": {"items": {"box2": {"absent": False, "at": [0.598, 0.0, 0.80], "yaw_deg": 0,
                                                     "jitter_xy": [0.002, 0.0], "jitter_yaw_deg": 0}}}}
            pk = self._pkg(d, "T104", items, conds)
            labs = self._labels(pk, "v:behind")
            lab, lay = min(labs, key=lambda kv: kv[1]["items"]["box2"]["at"][0] - kv[1]["items"]["box"]["at"][0])
            gap = lay["items"]["box2"]["at"][0] - lay["items"]["box"]["at"][0] - 0.1
            r = self._run(pk, [_pair("/World/Props/box2/c", "/World/Props/box/c", round(gap * 1000, 4),
                                     at=f"v:behind|{lab}", normal=(1, 0, 0), side_b="prop", kind="prop-prop",
                                     nominal={"v:behind": -2.0})])
            self.assertEqual(r["status"], "fixed", r)
            ed = r["edits"][0]
            # rel offset 0.098 - own jitter 0.002 must clear 0.1 + 0.00005 -> 0.10205 -> 0.1021
            self.assertEqual((ed["class"], ed["after"]["at"][0], ed["after"]["rel"]), ("REL", 0.1021, "box"))
            self.assertGreater(ed["shift_mm"], 0)

    def test_robot_pair_refused_before_geometry(self):
        with tempfile.TemporaryDirectory() as d:
            pk = self._pkg(d, "T105", {"box": {"at": [0.5, 0.0, 0.80], "yaw_deg": 0}}, {})
            r = self._run(pk, [_pair("/World/Bench/left_arm/link6/c", "/World/Props/box/c", -3.0, side_a="robot",
                                     kind="articulated-link")])
            self.assertEqual((r["status"], r["code"]), ("refused", "ROBOT"))


if __name__ == "__main__":
    unittest.main()
