"""tools/overlapcheck.py (lineage-12 static-overlap check): layouts at the spread's extremes, pair folding and kinds, the
detail report, and the aggregate mode's redaction (no task id, prim path, name or text can reach its output). Stdlib
only; made-up task ids and prim names (never a real sealed one); no Isaac (the scanner itself runs on a box)."""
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
from contextlib import redirect_stdout
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
spec = importlib.util.spec_from_file_location("overlapcheck", REPO / "tools" / "overlapcheck.py")
O = importlib.util.module_from_spec(spec)
spec.loader.exec_module(O)

import tasks.kit as K   # noqa: E402

FAKE = "T0x9"   # not a task id shape a real package can have (T\d{3}), so nothing real is named


def _task(items, conds=None):
    return {"id": "T000", "conditions": ["nominal", *(conds or {}).keys()], "profiles": ["reg", "hard"],
            "layout": {"items": items, "conditions": conds or {}}}


def _pair(a, b, kind, worst, nominal=None, side_a="prop", side_b="static", pass_="A"):
    return {"a": a, "b": b, "side_a": side_a, "side_b": side_b, "kind": kind, "pass": pass_, "worst_mm": worst,
            "worst_at": "nominal|x+y+w+", "normal": [1.0, 0.0, 0.0], "point": [0.1, 0.2, 0.3],
            "nominal_mm": nominal or {}, "layouts_hit": 1}


def _result(tid, pairs, ok=True, **kw):
    return {"task": tid, "ok": ok, "pairs": pairs, "cell_internal": [], "not_covered": {}, "layouts_run": 3,
            "conditions_run": 1, **kw}


class Layouts(unittest.TestCase):
    def test_nominal_is_no_jitter(self):
        t = _task({"box": {"at": [0.5, 0.1, 0.8], "yaw_deg": 10, "jitter_xy": [0.01, 0.02], "jitter_yaw_deg": 5}})
        lays = O.extreme_layouts(t, "nominal")
        self.assertEqual(lays[0][0], "nominal")
        it = lays[0][1]["items"]["box"]
        self.assertEqual(it["at"], [0.5, 0.1, 0.8])
        self.assertEqual(it["yaw_deg"], 10.0)

    def test_one_item_eight_corners_at_the_range_ends(self):
        t = _task({"box": {"at": [0.5, 0.1, 0.8], "yaw_deg": 0, "jitter_xy": [0.01, 0.02], "jitter_yaw_deg": 5}})
        lays = O.extreme_layouts(t, "nominal")
        self.assertEqual(len(lays), 9)
        xs = sorted({round(l["items"]["box"]["at"][0], 5) for _, l in lays[1:]})
        ys = sorted({round(l["items"]["box"]["at"][1], 5) for _, l in lays[1:]})
        ws = sorted({l["items"]["box"]["yaw_deg"] for _, l in lays[1:]})
        self.assertEqual(xs, [0.49, 0.51])
        self.assertEqual(ys, [0.08, 0.12])
        self.assertEqual(ws, [-5.0, 5.0])

    def test_extremes_are_reachable_lane_draws(self):
        """Every extreme lies inside the lane's own draw range (tasks.kit.layout at many seeds spans it)."""
        t = _task({"box": {"at": [0.5, 0.1, 0.8], "jitter_xy": [0.01, 0.0]}})
        xs = [K.layout(t, "nominal", s)["items"]["box"]["at"][0] for s in range(400)]
        for _, l in O.extreme_layouts(t, "nominal"):
            x = l["items"]["box"]["at"][0]
            self.assertLessEqual(abs(x - 0.5), 0.01 + 1e-9)
        self.assertLess(min(xs), 0.4905)
        self.assertGreater(max(xs), 0.5095)

    def test_dedup_and_single_axis(self):
        t = _task({"drawer": {"at": [0.6, 0.0, 0.9], "jitter_xy": [0.004, 0.0]}, "fixed": {"at": [0.1, 0.1, 0.8]}})
        lays = O.extreme_layouts(t, "nominal")
        self.assertEqual(len(lays), 3)        # nominal, x+, x- (y and yaw ranges are zero: identical layouts once)

    def test_two_items_move_towards_each_other_somewhere(self):
        t = _task({"a": {"at": [0.0, 0.0, 0.8], "jitter_xy": [0.01, 0.0]}, "b": {"at": [0.1, 0.0, 0.8], "jitter_xy": [0.01, 0.0]}})
        gaps = {round(l["items"]["b"]["at"][0] - l["items"]["a"]["at"][0], 5) for _, l in O.extreme_layouts(t, "nominal")}
        self.assertIn(0.08, gaps)             # a +10 mm, b -10 mm
        self.assertIn(0.12, gaps)
        self.assertIn(0.1, gaps)

    def test_condition_items_and_absent(self):
        t = _task({"a": {"at": [0.0, 0.0, 0.8]}}, {"v:x": {"items": {"a": {"absent": True}, "c": {"at": [0.2, 0.0, 0.8], "jitter_xy": [0.0, 0.003]}}}})
        lays = O.extreme_layouts(t, "v:x")
        self.assertTrue(lays[0][1]["items"]["a"]["absent"])
        self.assertEqual(len(lays), 3)

    def test_rel_item_follows_its_base(self):
        t = _task({"tote": {"at": [0.5, 0.0, 0.8], "jitter_xy": [0.01, 0.0]}, "parcel": {"at": [0.0, 0.0, 0.85], "rel": "tote"}})
        for _, l in O.extreme_layouts(t, "nominal"):
            self.assertAlmostEqual(l["items"]["parcel"]["at"][0], l["items"]["tote"]["at"][0], places=6)

    def test_real_layout_restored(self):
        t = _task({"box": {"at": [0.5, 0.1, 0.8], "jitter_xy": [0.01, 0.02]}})
        O.extreme_layouts(t, "nominal")
        self.assertIs(K.random, __import__("random"))


class Pairs(unittest.TestCase):
    def test_owner(self):
        self.assertEqual(O.owner("/World/Bench/left_arm/link3/c"), "cell")
        self.assertEqual(O.owner("/World/Setting/rack/collision_3"), "setting:rack")
        self.assertEqual(O.owner("/World/Props/dressing/d01_x/y"), "dressing:d01_x")
        self.assertEqual(O.owner("/World/Props/box/collision_0"), "prop:box")

    def test_kinds(self):
        self.assertEqual(O.kind_of("static", "static"), "static-static")
        self.assertEqual(O.kind_of("kinematic", "static"), "static-static")
        self.assertEqual(O.kind_of("prop", "static"), "prop-static")
        self.assertEqual(O.kind_of("prop", "prop"), "prop-prop")
        self.assertEqual(O.kind_of("jointed", "static"), "articulated-link")
        self.assertEqual(O.kind_of("robot", "prop"), "articulated-link")

    def test_bands(self):
        self.assertEqual(O.band(-0.06), "0.05-0.2 mm")
        self.assertEqual(O.band(-0.51), "0.5-1 mm")
        self.assertEqual(O.band(-7.0), ">= 5 mm")
        self.assertEqual(O.band(-0.01), "shallower")

    def test_merge_keeps_worst_and_nominal(self):
        st = {}
        rec = {"a": "/A", "b": "/B", "side_a": "prop", "side_b": "static", "kind": "prop-static", "pass": "A",
               "normal": [0, 0, 1], "point": [0, 0, 0]}
        O.merge_pair(st, ("/A", "/B"), {**rec, "depth_mm": -0.1}, "nominal|nominal", "nominal", True)
        O.merge_pair(st, ("/A", "/B"), {**rec, "depth_mm": -0.6, "normal": [1, 0, 0]}, "v:x|x-y+w+", "v:x", False)
        O.merge_pair(st, ("/A", "/B"), {**rec, "depth_mm": -0.2}, "v:x|nominal", "v:x", True)
        out = O.finish(st, 0.05)
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["worst_mm"], -0.6)
        self.assertEqual(out[0]["worst_at"], "v:x|x-y+w+")
        self.assertEqual(out[0]["normal"], [1, 0, 0])
        self.assertEqual(out[0]["nominal_mm"], {"nominal": -0.1, "v:x": -0.2})
        self.assertEqual(out[0]["layouts_hit"], 3)

    def test_finish_drops_shallow(self):
        st = {}
        rec = {"a": "/A", "b": "/B", "side_a": "prop", "side_b": "static", "kind": "prop-static", "pass": "A",
               "normal": [0, 0, 1], "point": [0, 0, 0], "depth_mm": -0.04}
        O.merge_pair(st, ("/A", "/B"), rec, "nominal|nominal", "nominal", True)
        self.assertEqual(O.finish(st, 0.05), [])


class Reports(unittest.TestCase):
    def _results(self):
        return [
            _result(FAKE + "a", [_pair(f"/World/Props/secret_widget_{FAKE}/c0", "/World/Setting/hidden_tray/collision_1",
                                       "prop-static", -0.51, {"nominal": -0.51})]),
            _result(FAKE + "b", [_pair("/World/Setting/key_block/collision_0", "/World/Setting/kit_tray/collision_4",
                                       "static-static", -1.3, {"nominal": -1.3}, "static", "static", "B"),
                                 _pair("/World/Bench/right_arm/link_6/c", "/World/Props/mug/c", "articulated-link", -0.07,
                                       {}, "robot", "prop")]),
            _result(FAKE + "c", []),
            _result(FAKE + "d", [], ok=False, error_type="ValueError", error=f"{FAKE}d: label 'Secret Station' at /World/x"),
            _result(FAKE + "e", [], ok=False, error_type="weird type with /World/path and T123", error="x"),
        ]

    def test_aggregate_counts(self):
        agg = O.aggregate(self._results())
        self.assertEqual(agg["packages_scanned"], 3)
        self.assertEqual(agg["packages_failed"], 2)
        self.assertEqual(agg["packages_with_hit"], 2)
        self.assertEqual(agg["packages_with_flag"], 2)
        self.assertEqual(agg["packages_with_static_static_hit"], 1)
        self.assertEqual(agg["packages_with_robot_pair"], 1)
        self.assertEqual(agg["hit_pairs"], 3)
        self.assertEqual(agg["flagged_pairs"], 2)
        self.assertEqual(agg["hits_by_kind"], {"static-static": 1, "prop-static": 1, "prop-prop": 0, "articulated-link": 1})
        self.assertEqual(agg["hits_by_band"]["0.5-1 mm"], 1)
        self.assertEqual(agg["hits_by_band"]["1-5 mm"], 1)
        self.assertEqual(agg["hits_by_band"]["0.05-0.2 mm"], 1)
        self.assertEqual(agg["hits_at_nominal"], 2)
        self.assertEqual(agg["hits_at_extremes_only"], 1)

    def _leaks(self, text):
        bad = [FAKE, "/World", "secret", "Secret", "hidden", "key_block", "kit_tray", "mug", "widget", "Station",
               "label", "path"]
        found = [b for b in bad if b in text]
        found += re.findall(r"T\d{3}", text)
        return found

    def test_aggregate_text_names_nothing(self):
        agg = O.aggregate(self._results())
        txt = O.aggregate_text(agg)
        self.assertEqual(self._leaks(txt), [])
        self.assertEqual(self._leaks(json.dumps(agg)), [])
        self.assertIn("packages scanned: 3", txt)
        self.assertIn("other 1", txt)            # an exception type that is not a plain identifier is never printed

    def test_aggregate_values_are_counts_only(self):
        agg = O.aggregate(self._results())

        def walk(v):
            if isinstance(v, dict):
                for k, x in v.items():
                    self.assertRegex(k, r"^[a-z0-9_ .>=-]+$|^[A-Za-z][A-Za-z0-9_]*$")
                    walk(x)
            else:
                self.assertIsInstance(v, int)
        walk(agg)

    def test_detail_names_pairs(self):
        txt = O.detail_text(self._results())
        self.assertIn("/World/Setting/kit_tray/collision_4", txt)
        self.assertIn("FLAG", txt)
        self.assertIn("FAILED", txt)

    def test_private_file_mode_and_content(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "detail.json"
            p.write_text("old")
            os.chmod(p, 0o644)
            O.write_private(p, self._results())
            self.assertEqual(stat.S_IMODE(p.stat().st_mode), 0o600)
            self.assertEqual(len(json.loads(p.read_text())["results"]), 5)

    def test_main_private_prints_counts_only(self):
        """--private-out end to end without Isaac: the scanner is replaced, stdout is the aggregate, the file holds
        the detail."""
        res = self._results()

        class FakeScanner:
            def __init__(self, *a, **k):
                self.i = 0

            def scan(self, d, thr, extra=()):
                r = res[self.i]
                self.i += 1
                return r

            def close(self):
                pass
        orig_scanner, orig_silence = O.Scanner, O._silence
        O.Scanner, O._silence = FakeScanner, lambda *a, **k: None
        try:
            with tempfile.TemporaryDirectory() as d:
                priv = Path(d) / "p.json"
                buf = io.StringIO()
                O._OUT = buf
                rc = O.main([*(f"{d}/{FAKE}{i}" for i in range(5)), "--lab", d, "--work", f"{d}/w", "--aggregate",
                             "--private-out", str(priv)])
                self.assertEqual(rc, 0)
                out = buf.getvalue()
                self.assertEqual(self._leaks(out), [])
                self.assertIn("written to the private file", out)
                self.assertEqual(stat.S_IMODE(priv.stat().st_mode), 0o600)
                self.assertIn("kit_tray", priv.read_text())
                self.assertFalse(any(Path(d, "w").iterdir()))   # the stages dir of a counts-only run is removed
        finally:
            O.Scanner, O._silence, O._OUT = orig_scanner, orig_silence, sys.stdout

    def test_private_with_detail_refused(self):
        with tempfile.TemporaryDirectory() as d, redirect_stdout(io.StringIO()):
            with self.assertRaises(SystemExit):
                with open(os.devnull, "w") as nul:
                    old = sys.stderr
                    sys.stderr = nul
                    try:
                        O.main([d, "--lab", d, "--work", d, "--detail", "--private-out", f"{d}/p.json"])
                    finally:
                        sys.stderr = old


class Declared(unittest.TestCase):
    """task.json declared_interference: a designed press fit (made-up seal / band paths) is not a scene error."""

    SEAL = [{"a": "/World/Props/lid/seal_*", "b": "/World/Props/jar/band_*", "depth_mm": 0.40,
             "source": "made-up: the seal lip's compression in a made-up drawing"}]

    def pair(self, a, b, worst, by=None):
        p = _pair(a, b, "prop-prop", worst, {"nominal": worst}, "prop", "prop")
        p["by_layout"] = by if by is not None else {"nominal|nominal": worst}
        return p

    def test_entries_validated(self):
        self.assertEqual(O.declared_entries({}), [])
        self.assertEqual(O.declared_entries({"declared_interference": self.SEAL})[0]["depth_mm"], 0.4)
        for bad in ([{"a": "/x", "b": "/y", "depth_mm": -0.1, "source": "s"}], [{"a": "/x", "b": "/y", "depth_mm": 0.4}],
                    [{"a": "/x", "depth_mm": 0.4, "source": "s"}], [{"a": "/x", "b": "/y", "depth_mm": True, "source": "s"}],
                    ["x"]):
            with self.assertRaises(ValueError):
                O.declared_entries({"declared_interference": bad})

    def test_globs_preferred_and_pair_count(self):
        e = {"a": "lid/seal", "b": "tub/band", "a_glob": "*/lid*/seal*", "b_glob": "*/tub*/band*", "depth_mm": 0.40,
             "source": "made-up"}
        ps = [self.pair(f"/World/Props/lid_1/seal_{i}", f"/World/Props/tub_1/band_{i}", -0.40) for i in range(16)]
        ps.append(self.pair("/World/Props/lid_1/rim", "/World/Props/tub_1/band_0", -0.30))   # not a seal: a scene error
        und, dec, bad = O.apply_declared(ps, O.declared_entries({"declared_interference": [{**e, "pairs": 16}]}))
        self.assertEqual((len(und), len(dec), bad), (1, 16, []))
        self.assertTrue(all(p["declared"]["ok"] for p in dec))
        _, _, bad = O.apply_declared(ps[:15], O.declared_entries({"declared_interference": [{**e, "pairs": 16}]}))
        self.assertEqual([(b["why"], b["matched"], b["pairs"]) for b in bad], [("pair count", 15, 16)])
        self.assertIn("PAIR COUNT 15 (declared 16): FAIL", O.detail_text([_result(FAKE + "p", [], declared=[],
                                                                                   declared_unmatched=bad)]))
        # a / b are the globs only when a_glob / b_glob are absent: "lid/seal" as a glob matches no full prim path
        und, dec, bad = O.apply_declared(ps, O.declared_entries({"declared_interference": [
            {k: v for k, v in e.items() if k not in ("a_glob", "b_glob")}]}))
        self.assertEqual((len(und), len(dec), [b["why"] for b in bad]), (17, 0, ["not measured"]))
        for badn in (0, -1, 1.5, True, "16"):
            with self.assertRaises(ValueError):
                O.declared_entries({"declared_interference": [{**e, "pairs": badn}]})

    def test_within_tolerance_passes_either_order(self):
        d = O.declared_entries({"declared_interference": self.SEAL})
        ps = [self.pair("/World/Props/lid/seal_3", "/World/Props/jar/band_3", -0.41),
              self.pair("/World/Props/jar/band_4", "/World/Props/lid/seal_4", -0.37, {"nominal|nominal": -0.37, "v:x|x+y+w+": -0.44})]
        und, dec, unm = O.apply_declared(ps, d)
        self.assertEqual(und, [])
        self.assertEqual(unm, [])
        self.assertTrue(all(p["declared"]["ok"] for p in dec))
        self.assertEqual(dec[1]["declared"]["measured_min_mm"], -0.44)
        self.assertAlmostEqual(dec[1]["declared"]["dev_mm"], 0.04, places=6)

    def test_off_by_more_than_tolerance_fails(self):
        d = O.declared_entries({"declared_interference": self.SEAL})
        _, dec, _ = O.apply_declared([self.pair("/World/Props/lid/seal_1", "/World/Props/jar/band_1", -0.52)], d)
        self.assertFalse(dec[0]["declared"]["ok"])
        _, dec, _ = O.apply_declared([self.pair("/World/Props/lid/seal_1", "/World/Props/jar/band_1", -0.40,
                                                {"nominal|nominal": -0.40, "v:x|x-y-w-": -0.30})], d)
        self.assertFalse(dec[0]["declared"]["ok"])          # one layout off by 0.10 mm fails the pair

    def test_undeclared_pairs_stay_scene_errors_and_missing_fails(self):
        d = O.declared_entries({"declared_interference": self.SEAL + [
            {"a": "/World/Props/lid/hinge", "b": "/World/Setting/*", "depth_mm": 0.1, "source": "made-up"}]})
        ps = [self.pair("/World/Props/lid/seal_1", "/World/Props/jar/band_1", -0.40),
              self.pair("/World/Props/lid/body", "/World/Setting/shelf/collision_3", -0.90)]
        und, dec, unm = O.apply_declared(ps, d)
        self.assertEqual([p["a"] for p in und], ["/World/Props/lid/body"])
        self.assertEqual(len(dec), 1)
        self.assertEqual([u["entry"] for u in unm], [1])
        r = _result(FAKE + "s", und, declared=dec, declared_unmatched=unm)
        agg = O.aggregate([r])
        self.assertEqual(agg["hit_pairs"], 1)                # the declared pair is not counted as a hit
        self.assertEqual((agg["declared_pairs"], agg["declared_pass"], agg["declared_fail"], agg["declared_unmatched"],
                          agg["packages_with_declared_fail"]), (1, 1, 0, 1, 1))
        txt = O.aggregate_text(agg)
        self.assertIn("declared interferences", txt)
        for leak in ("seal_", "band_", "lid", "jar", "hinge", "made-up", "drawing", "/World", FAKE):
            self.assertNotIn(leak, txt)
            self.assertNotIn(leak, json.dumps(agg))
        det = O.detail_text([r])
        self.assertIn("declared interference: measured -0.400 .. -0.400 mm (declared -0.40) PASS", det)
        self.assertIn("(in ", det)
        self.assertIn("NOT MEASURED: FAIL", det)


class Selection(unittest.TestCase):
    def test_exposed_and_others_split_the_packages(self):
        with tempfile.TemporaryDirectory() as d:
            repo = Path(d)
            (repo / "pack" / "exams").mkdir(parents=True)
            (repo / "scripts").mkdir()
            (repo / "scripts" / "lineages.py").write_text((REPO / "scripts" / "lineages.py").read_text())
            (repo / "pack" / "exams" / "lineage-9.json").write_text(json.dumps({"graduated": {"tasks": {"T001": {}}}}))
            tdir = repo / "tasks"
            for tid in ("T001", "T002"):
                (tdir / tid).mkdir(parents=True)
                (tdir / tid / "task.json").write_text("{}")
            sys.modules.pop("scripts.lineages", None)
            sys.modules.pop("scripts", None)
            try:
                ex = [p.name for p in O.select(tdir, "exposed", repo)]
                ot = [p.name for p in O.select(tdir, "others", repo)]
            finally:
                sys.modules.pop("scripts.lineages", None)
                sys.modules.pop("scripts", None)
                while str(repo) in sys.path:
                    sys.path.remove(str(repo))
            self.assertEqual(ex, ["T001"])
            self.assertEqual(ot, ["T002"])


if __name__ == "__main__":
    unittest.main()
