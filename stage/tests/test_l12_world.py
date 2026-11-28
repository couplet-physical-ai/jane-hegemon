"""Lineage-12 world keys in the boundary checklist (stage/conformance.py): the lab-wide physics rate / count the exam's
world names (world_marker.values physics_hz, position_iterations) read from the lab tree every episode stage copies,
and the kit colour fix (tasks_kit.colour / world_marker.values.kit_colour). Lineages 1-11's exams name neither: no row."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from stage import conformance as C

REPO = Path(__file__).resolve().parents[2]
SCENE_480 = """def PhysicsScene "PhysicsScene"
    {
        custom uint physxScene:maxPositionIterationCount = 64
        custom uint physxScene:maxVelocityIterationCount = 1
        custom uint physxScene:minPositionIterationCount = 64
        custom uint physxScene:minVelocityIterationCount = 1
        custom uint physxScene:timeStepsPerSecond = 480
    }
"""
SCENE_240 = 'def PhysicsScene "PhysicsScene"\n    {\n        custom uint physxScene:timeStepsPerSecond = 240\n    }\n'


class Physics(unittest.TestCase):
    def _lab(self, d: Path, text: str) -> Path:
        p = d / "scenes/stage"
        p.mkdir(parents=True)
        (p / "physical_ai_lab_stage.usda").write_text("#usda 1.0\n" + text)
        return d

    def test_lab_tree_physics(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(C.lab_physics(self._lab(Path(d) / "new", SCENE_480)),
                             {"physics_hz": 480, "position_iterations": 64})
            self.assertEqual(C.lab_physics(self._lab(Path(d) / "old", SCENE_240)),
                             {"physics_hz": 240, "position_iterations": None})
            self.assertIn("error", C.lab_physics(Path(d) / "none"))

    def test_wanted_only_with_the_key(self):
        self.assertIsNone(C.physics_wanted({}))
        w = {"world_marker": {"values": {"finger_pads": "compliant", "physics_hz": 480, "position_iterations": 64}}}
        self.assertEqual(C.physics_wanted(w), {"physics_hz": 480, "position_iterations": 64})

    def test_lineage_11_exam_has_no_lineage_12_rows(self):
        e = json.loads((REPO / "pack/exams/lineage-11.json").read_text())
        self.assertIsNone(C.physics_wanted(e))
        self.assertFalse(C.kit_colour_wanted(e))
        self.assertEqual(C.world_values(e), {"finger_pads": "compliant", "actuators": "recorded", "LAB_RESQUEEZE": "1"})


if __name__ == "__main__":
    unittest.main()
