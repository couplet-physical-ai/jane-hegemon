"""tasks/kit/insertion.py: the box-made chamfered hole is exactly the chamfered hole, the measures are right, and the
build hook touches only a task with an `insertion` block."""
import json
import math
import unittest
from pathlib import Path

import numpy as np

from tasks.kit import insertion as I

REPO = Path(__file__).resolve().parents[3]


class TestSocket(unittest.TestCase):
    def test_void_and_material(self):
        for f in (I.PEG, I.CONNECTOR, I.BUSBAR, I.PEG.with_clearance(-0.0005), I.PEG.with_clearance(0.0005, chamfer=0.0)):
            X, Y = f.hole
            ch = f.chamfer
            # the bore is empty all the way down, right up to its walls
            for z in np.linspace(-f.depth + 1e-5, -1e-5, 9):
                self.assertFalse(I.solid_at(f, [X / 2 - 2e-5, 0, z]), (f.name, z))
                self.assertFalse(I.solid_at(f, [0, -(Y / 2 - 2e-5), z]), (f.name, z))
            # below the chamfer the wall starts exactly at the hole's edge
            self.assertTrue(I.solid_at(f, [X / 2 + 2e-5, 0, -ch - 0.0005 if ch else -0.001]))
            # the chamfer plane: void just above, material just below, on all four sides
            for du in (0.2, 0.5, 0.8):
                d = du * ch
                if not ch:
                    continue
                z0 = d - ch
                for p in ([X / 2 + d, 0], [-(X / 2 + d), 0], [0, Y / 2 + d], [0, -(Y / 2 + d)]):
                    self.assertFalse(I.solid_at(f, [p[0], p[1], z0 + 3e-5]), (f.name, p, du))
                    self.assertTrue(I.solid_at(f, [p[0], p[1], z0 - 3e-5]), (f.name, p, du))
            # the floor
            self.assertTrue(I.solid_at(f, [0, 0, -f.depth - 1e-4]))

    def test_corner_mitres(self):
        f = I.PEG
        X, Y = f.hole
        h, ch = X / 2, f.chamfer
        # in the corner the void is above BOTH planes (the pyramid frustum), material below either
        self.assertFalse(I.solid_at(f, [h + 0.4 * ch, Y / 2 + 0.4 * ch, -0.5 * ch]))
        self.assertTrue(I.solid_at(f, [h + 0.4 * ch, Y / 2 + 0.9 * ch, -0.5 * ch]))

    def test_orb_lines(self):
        txt = I.orb_socket(I.PEG, [0.4, -0.3, 0.82], "#333333", 0.0)
        self.assertEqual(txt.count('collision "box"'), len(I.socket_boxes(I.PEG)))
        self.assertEqual(txt.count('visual "box"'), len(I.socket_boxes(I.PEG)))
        self.assertIn("rpy = [0, -45, 0] deg", txt)

    def test_rejects_bad_chamfer(self):
        with self.assertRaises(ValueError):
            I.socket_boxes(I.Fit("x", (0.02, 0.02, 0.05), 0.0005, 0.025, chamfer=0.01, wall=0.008))


class TestMeasure(unittest.TestCase):
    def T(self, xyz, yaw_deg=0.0, tilt_deg=0.0):
        a, b = math.radians(yaw_deg), math.radians(tilt_deg)
        Rz = np.array([[math.cos(a), -math.sin(a), 0], [math.sin(a), math.cos(a), 0], [0, 0, 1]])
        Rx = np.array([[1, 0, 0], [0, math.cos(b), -math.sin(b)], [0, math.sin(b), math.cos(b)]])
        T = np.eye(4)
        T[:3, :3] = Rz @ Rx
        T[:3, 3] = xyz
        return T

    def test_seated(self):
        f = I.PEG
        mouth = (0.42, -0.34, 0.821)
        m = I.measure(f, self.T([0.42, -0.34, 0.821 - 0.025 + 0.025]), mouth, 0.0)
        self.assertAlmostEqual(m["depth"], 0.025, places=6)
        self.assertTrue(I.seated(f, m, {}))
        self.assertTrue(I.entered(f, m))
        m = I.measure(f, self.T([0.42, -0.34, 0.821 - 0.0017 + 0.025]), mouth, 0.0)
        self.assertFalse(I.entered(f, m))
        self.assertFalse(I.seated(f, m, {}))
        m = I.measure(f, self.T([0.42, -0.34, 0.821], yaw_deg=89.0), mouth, 0.0)
        self.assertAlmostEqual(m["yaw_err_deg"], 1.0, places=4)
        m = I.measure(f, self.T([0.42, -0.34, 0.821], tilt_deg=3.0), mouth, 0.0)
        self.assertFalse(I.seated(f, m, {}))
        # upside down is the same pin
        m = I.measure(f, self.T([0.42, -0.34, 0.821], tilt_deg=180.0), mouth, 0.0)
        self.assertTrue(I.seated(f, m, {}))


class TestBuildHook(unittest.TestCase):
    def test_only_insertion_tasks(self):
        src = (REPO / "tasks" / "kit" / "build.py").read_text()
        self.assertIn('if tj.get("insertion"):', src)
        n = 0
        for tj in sorted((REPO / "tasks").glob("T*/task.json")):
            t = json.loads(tj.read_text())
            setting = tj.parent / "isaac" / "setting.usda"
            if not setting.exists():
                continue
            has = "physxCollision:contactOffset" in setting.read_text()
            self.assertEqual(has, bool(t.get("insertion")), tj.parent.name)
            n += 1
        self.assertGreater(n, 10)


if __name__ == "__main__":
    unittest.main()
