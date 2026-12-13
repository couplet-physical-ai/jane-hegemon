"""Worked example for chain authors (research/L13/tasks/stage-kit.md): T994 (family 9, a public graduated task: clear
the drawer's path, open the drawer, carton in, close) turned into a chain-judged task IN MEMORY (its package is never
changed): stages with weights, a credit-only housekeeping flag, an authored stage start `start:K3` (cord box aside and
the drawer open: stage 2's end), the authoring checks, the CPU start-layout check, the cell plan, and the judge on a
synthetic trace of the job."""
import copy
import json
import unittest
from pathlib import Path

from tasks.kit import cellplan as P
from tasks.kit import chainjudge as C

ROOT = Path(__file__).resolve().parents[3]
ASIDE = {"center": [0.38, 0.15, 0.816], "half": [0.08, 0.08, 0.03]}


def t994_chain() -> dict:
    t = json.loads((ROOT / "tasks" / "T994" / "task.json").read_text())
    t = copy.deepcopy(t)
    gs = t["gt_cfg"]["goals"]
    for g, sid, w in zip(gs, ["S1", "S2", "S3", "S4"], [0.2, 0.2, 0.35, 0.25]):
        g["stage"], g["weight"] = sid, w
    t["gt_cfg"]["chain"] = {
        "stages": {"S1": {"style": "P"}, "S2": {"style": "X"}, "S3": {"style": "X"}, "S4": {"style": "X"}},
        "starts": {"start:K3": {"stage": "S3", "routine_from": "carton_into_drawer",
                                "joints_at": {"notions_drawer/slide": 0.12},
                                "harvested_from": ["worked-example/synthetic"]}}}
    t["conditions"] = [*t["conditions"], "start:K3"]
    t["layout"]["conditions"]["start:K3"] = {
        "items": {"cord_box": {"at": [0.38, 0.15, 0.816], "yaw_deg": 0, "jitter_xy": [0.004, 0.004]}},
        "joints": {"drawer/slide": {"target": 0.12}}}
    t["routine"] = "tasks.kit.chainjudge:Chain"
    return t


def trace(t_end=40.0, start=False) -> list[dict]:
    out = []
    for i in range(int(t_end / 0.2) + 1):
        t = round(i * 0.2, 2)
        if start:
            cord, slide, carton = [0.38, 0.15, 0.816], (0.12 if t < 14 else 0.0), ([0.36, -0.155, 0.806] if t < 8 else [0.68, -0.04, 0.84])
        else:
            cord = [0.405, -0.04, 0.816] if t < 8 else [0.38, 0.15, 0.816]
            slide = 0.0 if t < 14 else (0.12 if t < 30 else 0.0)
            carton = [0.36, -0.155, 0.806] if t < 22 else [0.68, -0.04, 0.84]
        out.append({"t": t, "obj": {"cord_box": [*cord, 0, 0, 0, 1], "clip_carton": [*carton, 0, 0, 0, 1],
                                    "drawer": [0.68, -0.04, 0.833, 0, 0, 0, 1]},
                    "joint": {"notions_drawer/slide": slide}})
    return out


END = {"cord_box_out_of_the_path": [["cord_box_aside", True], ["cord_box_released", True]],
       "drawer_closed_on_carton": [["closed", True], ["carton_inside", True], ["drawer_at_rest", True]]}


class WorkedExample(unittest.TestCase):
    def test_authoring(self):
        t = t994_chain()
        self.assertEqual(C.check(t), [])
        for seed in (960000, 960016, 960017):
            r = C.layout_check(t, "start:K3", seed)
            self.assertTrue(r["ok"], r)
            self.assertEqual(r["boot_only"], [])
        p = P.plan(t, full=2, per_start=4)
        self.assertEqual([c["condition"] for c in p["cells"]], ["nominal", "start:K3"])
        self.assertEqual(p["cells"][1]["stages"], [3, 4])

    def test_full_and_start_cells(self):
        t = t994_chain()
        full = C.judge(t, {"tid": "T994", "seed": 960000, "condition": "nominal"}, trace(), None, END)
        self.assertTrue(full["success"])
        self.assertEqual(full["subgoals"]["stages"]["credit"], 1.0)
        seg = C.judge(t, {"tid": "T994", "seed": 960000, "condition": "start:K3"}, trace(20.0, True), None,
                      {"drawer_closed_on_carton": END["drawer_closed_on_carton"]})
        self.assertTrue(seg["start_check"]["valid"], seg["start_check"])
        self.assertEqual(seg["subgoals"]["stages"]["ids"], ["S3", "S4"])
        self.assertEqual(seg["subgoals"]["stages"]["weights"], [0.5833, 0.4167])
        bad = trace(20.0, True)
        for s in bad:
            s["joint"]["notions_drawer/slide"] = 0.0   # the drive target did not open the drawer at boot
        seg2 = C.judge(t, {"tid": "T994", "seed": 960000, "condition": "start:K3"}, bad, None, {})
        self.assertFalse(seg2["start_check"]["valid"])
        self.assertEqual(seg2["start_check"]["failed"], ["drawer_opened"])

    def test_harvest_round_trip(self):
        t = t994_chain()
        full = C.judge(t, {"tid": "T994", "seed": 960000, "condition": "nominal"}, trace(), None, END)
        h = C.harvest(t, full, "S2", "worked-example/synthetic")
        self.assertEqual(h["items"]["cord_box"]["at"], [0.38, 0.15, 0.816])
        self.assertEqual(h["joints_at"]["notions_drawer/slide"], 0.12)


if __name__ == "__main__":
    unittest.main()
