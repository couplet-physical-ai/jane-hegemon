"""tools/restcheck.py (lineage-12 no-robot rest check of a task's start state) and tools/restcheck_remote.py. Stdlib
part only: the pass rule (settle and creep <= 0.5 mm, inclusive), the bands, the main-support kind, the start
condition and nominal layout (the same as tools/overlapcheck.py's nominal), the aggregate's counts and its redaction
(no task id, prim path, prop name or free text in the counts-only output), the detail text, the --lift-mm guard and the
remote runner's code hash. The Isaac part runs on a box (positive controls in l12-world/restcheck.md: a 5 mm drop reads
5.000 mm; the pre-conversion cylinder package creeps)."""
from __future__ import annotations

import importlib.util
import io
import re
import sys
import unittest
from contextlib import redirect_stderr
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
for p in (str(REPO), str(REPO / "tools")):
    if p not in sys.path:
        sys.path.insert(0, p)


def _load(name):
    spec = importlib.util.spec_from_file_location(name, REPO / "tools" / f"{name}.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


R = _load("restcheck")


def _body(name="secret_prop", settle=0.0, creep=0.0, kind="prop", asleep=True, partners=None, deg=0.0, overlap=False):
    return {"path": f"/World/Props/{name}", "name": name, "kind": kind, "mass_kg": 0.1, "settle_mm": settle,
            "settle_at_mm": settle, "creep_mm": creep, "creep_end_mm": creep, "settle_dz_mm": 0.0, "creep_dz_mm": 0.0,
            "settle_deg": deg, "creep_deg": 0.0, "corner_settle_mm": settle, "corner_creep_mm": creep,
            "rate_last_mm_s": 0.0, "total_mm": settle + creep, "asleep_end": asleep, "asleep_frac": 1.0 if asleep else 0.0,
            "first_asleep_s": 0.5 if asleep else None, "wakes": 0, "start_overlap": overlap,
            "partners": partners if partners is not None else [
                {"other": "/World/Setting/secret_shelf/collision_1", "owner": "setting:secret_shelf", "side": "static",
                 "type": "Cube", "dims_mm": [6.0, 480.0, 920.0], "steps": 200, "min_mm": -0.01, "start_mm": 0.0,
                 "first_s": 0.0, "last_s": 0.4, "nz": 1.0}]}


def _res(task="T123", bodies=(), ok=True, **kw):
    r = {"task": task, "ok": ok, "condition": "nominal", "bodies": list(bodies), "not_covered": {},
         "scene": {"hz": 480, "min_pos_iters": 64, "max_pos_iters": 64}, "seconds": 1.0}
    r.update(kw)
    return r


class TestRule(unittest.TestCase):
    def test_pass_rule_inclusive(self):
        self.assertTrue(R.body_pass(_body(settle=0.5, creep=0.5)))
        self.assertFalse(R.body_pass(_body(settle=0.5001)))
        self.assertFalse(R.body_pass(_body(creep=0.5001)))

    def test_bands(self):
        self.assertEqual(R.band(0.4), "<= 0.5 mm")
        self.assertEqual(R.band(0.7), "0.5-1 mm")
        self.assertEqual(R.band(1.0), "0.5-1 mm")
        self.assertEqual(R.band(3.0), "1-5 mm")
        self.assertEqual(R.band(12.0), "> 5 mm")

    def test_support_kind(self):
        self.assertEqual(R.support_kind(_body()), "static")
        self.assertEqual(R.support_kind(_body(partners=[])), "none")
        b = _body(partners=[{"other": "a", "side": "prop", "steps": 10, "min_mm": 0.0},
                            {"other": "b", "side": "jointed", "steps": 400, "min_mm": 0.0}])
        self.assertEqual(R.support_kind(b), "jointed")

    def test_quat_angle(self):
        self.assertAlmostEqual(R.quat_angle_deg((0, 0, 0, 1), (0, 0, 0, 1)), 0.0)
        s = 2 ** -0.5
        self.assertAlmostEqual(R.quat_angle_deg((0, 0, 0, 1), (0, 0, s, s)), 90.0, places=4)

    def test_start_condition(self):
        self.assertEqual(R.start_condition({"conditions": ["v:a", "nominal"]}), "nominal")
        self.assertEqual(R.start_condition({"conditions": ["v:a", "v:b"]}), "v:a")


class TestLayout(unittest.TestCase):
    def test_nominal_is_overlapchecks_nominal(self):
        oc = _load("overlapcheck")
        t = {"id": "T000", "conditions": ["nominal", "v:x"], "profiles": ["reg"],
             "layout": {"items": {"a": {"at": [0.4, 0.1, 0.8], "jitter_xy": [0.02, 0.01], "jitter_yaw_deg": 10},
                                  "b": {"at": [0.5, -0.1, 0.8]}},
                        "conditions": {"v:x": {"items": {"b": {"absent": True}}}}}}
        for c in t["conditions"]:
            self.assertEqual(R.nominal_layout(t, c), oc.extreme_layouts(t, c)[0][1])
        self.assertEqual(R.nominal_layout(t, "nominal")["items"]["a"]["at"][:2], [0.4, 0.1])


class TestAggregate(unittest.TestCase):
    def setUp(self):
        self.results = [
            _res("T123", [_body("secret_prop"), _body("hidden_box", creep=2.0, asleep=False)]),
            _res("T456", [_body("drawer_x", settle=0.7, kind="jointed", partners=[])]),
            _res("T789", [_body("ok_one", deg=3.0)]),
            _res("T999", ok=False, error_type="RuntimeError", error="/World/Props/secret_prop T999 broke"),
            _res("T998", ok=False, error_type="bad type: T998 /x", error="x")]

    def test_counts(self):
        a = R.aggregate(self.results)
        self.assertEqual((a["packages_scanned"], a["packages_failed"], a["packages_pass"], a["packages_fail"]), (3, 2, 1, 2))
        self.assertEqual((a["conditions_run"], a["conditions_pass"], a["conditions_fail"], a["conditions_failed"]), (3, 1, 2, 2))
        self.assertEqual((a["bodies"], a["bodies_fail"], a["bodies_fail_creep_only"], a["bodies_fail_settle_only"]), (4, 2, 1, 1))
        self.assertEqual(a["fail_by_creep_band"]["1-5 mm"], 1)
        self.assertEqual(a["fail_by_settle_band"]["0.5-1 mm"], 1)
        self.assertEqual(a["fail_by_kind"]["jointed"], 1)
        self.assertEqual(a["fail_by_support"]["none"], 1)
        self.assertEqual(a["fail_by_support"]["static"], 1)
        self.assertEqual(a["fail_awake_at_end"], 1)
        self.assertEqual(a["pass_bodies_with_rotation_over_1deg"], 1)
        self.assertEqual(a["failures_by_type"], {"RuntimeError": 1, "other": 1})

    def test_conditions_group_by_package(self):
        rs = [_res("T100", [_body()], condition="nominal"), _res("T100", [_body(creep=0.9)], condition="v:stacked"),
              _res("T101", [_body()], condition="nominal"), _res("T101", ok=False, condition="v:x", error_type="KeyError")]
        a = R.aggregate(rs)
        self.assertEqual((a["packages_scanned"], a["packages_pass"], a["packages_fail"], a["packages_failed"]), (2, 1, 1, 1))
        self.assertEqual((a["conditions_run"], a["conditions_pass"], a["conditions_fail"], a["conditions_failed"]), (3, 2, 1, 1))
        self.assertEqual(a["bodies"], 3)
        self.assertEqual(a["failures_by_type"], {"KeyError": 1})

    def test_redaction(self):
        txt = R.aggregate_text(R.aggregate(self.results))
        for bad in ("T123", "T456", "T789", "T999", "T998", "secret", "hidden", "drawer_x", "ok_one", "/World", "shelf",
                    "nominal", "v:"):
            self.assertNotIn(bad, txt)
        # every line: a fixed label, then integers (and fixed band / kind labels)
        allowed = set(R.KINDS) | set(R.SUPPORT_KINDS) | {"other", "RuntimeError"}
        for word in re.findall(r"[A-Za-z_][A-Za-z_-]*", txt):
            self.assertTrue(word.islower() or word in allowed or word in ("AGGREGATE", "PASS", "FAIL", "Hz"), word)

    def test_detail_names(self):
        txt = R.detail_text(self.results)
        self.assertIn("T123 [nominal]: FAIL", txt)
        self.assertIn("hidden_box", txt)
        self.assertIn("T789 [nominal]: PASS", txt)
        self.assertIn("T999 [nominal]: FAILED RuntimeError", txt)


class TestCli(unittest.TestCase):
    def test_lift_is_detail_only(self):
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            R.main(["x", "--lab", "/nonexistent", "--work", "/tmp/rc-test-none", "--aggregate", "--lift-mm", "5"])

    def test_private_out_needs_aggregate(self):
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            R.main(["x", "--lab", "/nonexistent", "--work", "/tmp/rc-test-none", "--detail", "--private-out", "/tmp/x"])

    def test_remote_code_sha(self):
        rr = _load("restcheck_remote")
        self.assertRegex(rr.code_sha(), r"^[0-9a-f]{10}$")


if __name__ == "__main__":
    unittest.main()
