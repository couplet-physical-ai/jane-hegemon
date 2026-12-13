"""Lineage 14's pre-registered capacity plan, v3 (overseer ruling Dec 7 2026, astra fa6b220e: L14 follows L13's
precedent exactly). Target/fill 210 from L13's approved fleet plan as it ran (runs/lineage-13/capacity.json l. 17
lanes_target, l. 20 od_floor) through its plan_from chain (l. 37 plan_sha, l. 38 plan_from = lineages/lineage-13/
capacity-plan.json); margin floor 110 from that L13 plan's own on_demand.margin_floor (l. 33), the field the D102
watch reads. capacity.json l. 19 lanes_on_demand 110 is the on-demand fill count, not margin policy.
Checks: the schema is lineage 13's; the cited lines say what the plan claims; the watch and the driver read it for
lineage 14; the exact D102 boundaries at floor 110 (tripwire 115 trips / 116 does not; release shortness 109
below-floor / 110 near-floor / 115 near-floor / 116 nothing). Self-contained: no helper from other test files."""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from ci import withheld as WH

REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))
PLAN = REPO / "lineages/lineage-14/capacity-plan.json"
PLAN13 = REPO / "lineages/lineage-13/capacity-plan.json"
CITED = Path("/data/jane-hegemon/runs/lineage-13/capacity.json")   # read only, outside the repo
CITED_SHA16 = "10e844c31a52b45b"
PLAN13_SHA16 = "8999a1e46e70c8c8"                                  # c3f5fd36's lineages/lineage-13/capacity-plan.json
L14_TARGET = 210
L14_MARGIN_FLOOR = 110
NOW = 1_800_000_000.0


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


W = load("era2_margin_watch_l14", REPO / "scripts/era2_margin_watch.py")
CP = load("capacity_plan_l14", REPO / "scripts/capacity_plan.py")


def line(path_or_text, n):
    text = path_or_text if isinstance(path_or_text, str) else path_or_text.read_text()
    return text.splitlines()[n - 1].strip()


def l14_fleet(live, ts=NOW - 60):
    """jh-l1 at exactly `live` running, ready lanes (6-lane boxes + one remainder box) and one spot Era-2 box."""
    boxes = [{"id": f"i-l1-{i}", "campaign": "jh-l1", "region": "us-east-2", "lifecycle": "spot", "type": "g7.8xlarge",
              "state": "running", "ready": True, "lanes": 6} for i in range(live // 6)]
    if live % 6:
        boxes.append({"id": "i-l1-r", "campaign": "jh-l1", "region": "us-east-2", "lifecycle": "spot",
                      "type": "g7e.4xlarge", "state": "running", "ready": True, "lanes": live % 6})
    boxes.append({"id": "i-era2", "campaign": "jh-era2-pool", "region": "us-east-2", "lifecycle": "spot",
                  "type": "g7.8xlarge", "state": "running", "ready": True, "lanes": 6})
    return {"ts": ts, "boxes": boxes}


BLOCKED = {"found": True, "blocked": True, "result": "no headroom", "shortfall": 40, "od_refused": [],
           "spot_refused": ["us-east-2"], "quota": [], "sig": "sig-1"}


def l14_cap():
    """What the watch's main() builds for lineage 14 before its first capacity.json: L13's capacity.json (target and
    fill 210) with this plan's margin_floor."""
    return W.margin_capacity({"od_floor": 210, "lanes_target": 210}, PLAN)


class Schema(unittest.TestCase):
    def test_same_schema_as_lineage_13(self):
        p, q = json.loads(PLAN.read_text()), json.loads(PLAN13.read_text())
        self.assertEqual(list(p), list(q))
        self.assertEqual(list(p["on_demand"]), list(q["on_demand"]))
        # the two operator amendments the plan's _doc records (override.nights_max, Dec 8; override.planned_lanes,
        # Dec 9) on top of L13's override; everything else in it is L13's
        amended = {"nights_max": 2, "planned_lanes": 200}
        self.assertEqual(set(p["override"]), set(q["override"]) | {"planned_lanes"})
        self.assertTrue(all(f"override.{k}" in p["_doc"] for k in amended))
        for k in ("lanes_target", "lanes_floor", "margin_floor"):
            self.assertIsInstance(p["on_demand"][k], int)
        self.assertEqual(p["gpu"], q["gpu"])
        self.assertEqual(p["override"], {**q["override"], **amended})
        self.assertEqual(p["fit_measured"], q["fit_measured"])

    def test_values_mirror_l13(self):
        od = json.loads(PLAN.read_text())["on_demand"]
        self.assertEqual((od["lanes_target"], od["lanes_floor"], od["margin_floor"]),
                         (L14_TARGET, L14_TARGET, L14_MARGIN_FLOOR))
        self.assertEqual(od["regions"], ["us-east-1", "us-east-2", "us-west-2"])
        od13 = json.loads(PLAN13.read_text())["on_demand"]
        self.assertEqual(od["margin_floor"], od13["margin_floor"])               # L13's margin floor, unchanged
        self.assertEqual(od13["lanes_floor"], od13["lanes_target"])              # D101a-1 in L13 too
        self.assertLess(od["margin_floor"], od["lanes_target"])

    def test_doc_cites_sources_and_both_boundaries(self):
        doc = json.loads(PLAN.read_text())["_doc"]
        what, mf = doc["what"], doc["on_demand.margin_floor"]
        for cite in ("runs/lineage-13/capacity.json", CITED_SHA16[:8], "l. 17 lanes_target 210", "l. 37 plan_sha",
                     "l. 38 plan_from", PLAN13_SHA16, "l. 33 on_demand.margin_floor 110"):
            self.assertIn(cite, what)
        self.assertIn("lineages/lineage-13/capacity-plan.json l. 33", mf)
        self.assertIn("Not capacity.json l. 19 lanes_on_demand 110", mf)
        self.assertIn("trips at 115", mf)
        self.assertIn("does not trip at 116", mf)
        self.assertIn("109 lanes = below-floor", mf)
        self.assertIn("110..115 = near-floor", mf)


class Citations(unittest.TestCase):
    def test_l13_plan_lines(self):
        self.assertEqual(hashlib.sha256(PLAN13.read_bytes()).hexdigest()[:16], PLAN13_SHA16)
        self.assertEqual(line(PLAN13, 27), '"lanes_target": 132,')
        self.assertEqual(line(PLAN13, 32), '"lanes_floor": 132,')
        self.assertEqual(line(PLAN13, 33), '"margin_floor": 110')

    def test_l14_plan_lines(self):
        # two lines below the first registration: the _doc gained override.planned_lanes and override.nights_max
        self.assertEqual(line(PLAN, 31), '"lanes_target": 210,')
        self.assertEqual(line(PLAN, 37), '"lanes_floor": 210,')
        self.assertEqual(line(PLAN, 38), '"margin_floor": 110')

    @unittest.skipUnless(CITED.is_file(), "the cited runs/lineage-13/capacity.json is not on this machine")
    def test_cited_capacity_json_and_plan_from_chain(self):
        raw = CITED.read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest()[:16], CITED_SHA16)
        text = raw.decode()
        self.assertEqual(line(text, 3), '"planned_lanes": 210,')
        self.assertEqual(line(text, 17), '"lanes_target": 210,')
        self.assertEqual(line(text, 19), '"lanes_on_demand": 110,')         # the fill count, NOT margin policy
        self.assertEqual(line(text, 20), '"od_floor": 210,')
        self.assertEqual(line(text, 37), f'"plan_sha": "{PLAN13_SHA16}",')
        self.assertEqual(line(text, 38), '"plan_from": "lineages/lineage-13/capacity-plan.json"')
        c = json.loads(raw)
        self.assertNotIn("margin_floor", c)                                 # the margin floor lives in the plan only
        od = json.loads(PLAN.read_text())["on_demand"]
        self.assertEqual(c["lanes_target"], od["lanes_target"])
        self.assertEqual(c["od_floor"], od["lanes_floor"])
        self.assertEqual(c["od_regions"], od["regions"])
        # the chain: L13 ran on this plan file, so its watch's floor was that file's margin_floor
        self.assertEqual(hashlib.sha256((REPO / c["plan_from"]).read_bytes()).hexdigest()[:16], c["plan_sha"])
        l13 = W.margin_capacity(c, REPO / c["plan_from"])
        self.assertEqual((l13["od_floor"], l13["od_floor_fill"], l13["lanes_target"]), (110, 210, 210))
        self.assertEqual(l13["od_floor"], od["margin_floor"])


class WatchReadsIt(unittest.TestCase):
    def test_margin_capacity_for_lineage_14(self):
        got = l14_cap()
        self.assertEqual((got["od_floor"], got["od_floor_fill"], got["lanes_target"]),
                         (L14_MARGIN_FLOOR, 210, L14_TARGET))

    def test_tripwire_boundary_115_trips_116_does_not(self):
        cap = l14_cap()
        trip, why = W.decide(l14_fleet(115), cap, "", "", NOW, lineage=14)
        self.assertTrue(trip)
        self.assertEqual(why, "lineage 14 live lanes 115 < floor 110 + 6")
        trip, why = W.decide(l14_fleet(116), cap, "", "", NOW, lineage=14)
        self.assertFalse(trip)
        self.assertEqual(why, "ok: lineage 14 live lanes 116 >= floor 110 + 6")
        self.assertFalse(W.decide(l14_fleet(210), cap, "", "", NOW, lineage=14)[0])

    def test_shortness_boundary_109_below_floor_110_not(self):
        """plan()'s branch with L14's own quota-blocked top-up: < 110 below-floor (2 a run), 110..115 near-floor (1),
        >= 116 nothing (a note under target)."""
        cap = l14_cap()

        def br(live):
            return W.plan(l14_fleet(live), cap, dict(BLOCKED), [], {}, NOW, lineage=14)["branch"]
        self.assertEqual(br(109), "below-floor")
        self.assertEqual(br(110), "near-floor")
        self.assertEqual(br(115), "near-floor")
        self.assertEqual(br(116), "note")
        self.assertEqual(br(210), "nothing")
        p = W.plan(l14_fleet(116), cap, dict(BLOCKED), [], {}, NOW, lineage=14)
        self.assertEqual(p["releases"], [])
        self.assertIn("lineage 14 at 116 of 210 lanes (floor 110 + 6)", p["msg"])

    def test_main_uses_the_l14_plan_floor(self):
        """A frozen L14 (no capacity.json of its own yet: L13's is the fallback) logs floor 110 from this plan."""
        import contextlib
        import io
        import time
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            r13 = root / "runs" / "lineage-13"
            r13.mkdir(parents=True)
            for f in ("ADOPTION-RULE.md", "lineage.log", "ended.json"):
                (r13 / f).write_text("{}" if f.endswith(".json") else "x")
            (r13 / "capacity.json").write_text(json.dumps({"od_floor": 210, "lanes_target": 210}))
            r14 = root / "runs" / "lineage-14"
            r14.mkdir(parents=True)
            (r14 / "ADOPTION-RULE.md").write_text("x")
            (root / "fleet").mkdir()
            (root / "era2").mkdir()
            (root / "fleet" / "status.json").write_text(json.dumps({"ts": time.time() - 30, "boxes": []}))
            (root / "fleet" / "warm.log").write_text("")
            (root / "era2" / "bookings.json").write_text(json.dumps({"bookings": []}))
            old = W.DATA
            W.DATA = root
            calls = []
            orig = (W.fleet_terminate, W.aws, W.terminate_final)
            W.fleet_terminate = lambda box, log: calls.append(("fleet-down", box)) or "started"
            W.aws = lambda *a, **k: calls.append(a[:2]) or {"Reservations": []}
            W.terminate_final = lambda box: calls.append(("final", box["id"])) or "sent"
            try:
                with contextlib.redirect_stdout(io.StringIO()) as out:
                    W.main(["--dry-run"])
            finally:
                W.DATA = old
                W.fleet_terminate, W.aws, W.terminate_final = orig
            self.assertIn("lineage 14 at 0 of 210 lanes (< floor 110 + 6)", out.getvalue())
            self.assertEqual([c for c in calls if c[0] == "fleet-down"], [])


class DriverReadsIt(unittest.TestCase):
    def test_pre_capacity_plan_14(self):
        from stage import testguard
        testguard.install()
        old = os.environ.get("JH_LIVE_CHECKOUT")
        os.environ["JH_LIVE_CHECKOUT"] = str(REPO)
        try:
            L = load("lineages_l14", REPO / "scripts/lineages.py")
        finally:
            if old is None:
                os.environ.pop("JH_LIVE_CHECKOUT", None)
            else:
                os.environ["JH_LIVE_CHECKOUT"] = old
        plan, rel, sha = L.pre_capacity_plan(14)
        self.assertEqual(rel, "lineages/lineage-14/capacity-plan.json")
        self.assertEqual(plan["on_demand"]["margin_floor"], L14_MARGIN_FLOOR)
        self.assertEqual(plan["on_demand"]["lanes_target"], L14_TARGET)
        self.assertEqual(sha, hashlib.sha256(PLAN.read_bytes()).hexdigest()[:16])
        self.assertEqual(L.pre_capacity_plan(13)[1:], ("lineages/lineage-13/capacity-plan.json", PLAN13_SHA16))

    def test_capacity_plan_build_targets_210(self):
        exam = WH.exam(13)   # L14's gpu_kinds/night shape
        od = json.loads(PLAN.read_text())["on_demand"]
        cap = CP.build(exam, 3, 100, od=od, od_reach={"lanes_on_demand": 110, "usd_h_on_demand": 24.5}, now=0)
        self.assertEqual(cap["lanes_target"], L14_TARGET)
        self.assertEqual(cap["lanes_spot"] + cap["lanes_on_demand"], L14_TARGET)
        self.assertEqual(cap["od_floor"], L14_TARGET)
        m = W.margin_capacity(cap, PLAN)                                      # the watch on L14's own capacity.json
        self.assertEqual((m["od_floor"], m["od_floor_fill"]), (L14_MARGIN_FLOOR, L14_TARGET))

    def test_era2_plan_lanes_14(self):
        E = load("era2_l14", REPO / "scripts/era2.py")
        self.assertEqual(E.plan_lanes(14, REPO), L14_TARGET)
        self.assertEqual(E.plan_lanes(13, REPO), 132)


if __name__ == "__main__":
    unittest.main()
