"""tasks/kit/insertion.py: the box-made chamfered hole is exactly the chamfered hole, the measures are right, and the
build hook touches only a task with an `insertion` block."""
import json
import math
import re
import unittest
from pathlib import Path
from ci import withheld as WH

try:
    import numpy as np
except ImportError:   # CI and the plain devbox python have no numpy: the geometry tests need it (skipped, not an error)
    raise unittest.SkipTest("numpy not installed")

from tasks.kit import insertion as I  # noqa: E402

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
        WH.require_withheld("tasks/T*/isaac/setting.usda", "generated Isaac USD of the task packages")
        for tj in sorted((REPO / "tasks").glob("T*/task.json")):
            t = json.loads(tj.read_text())
            setting = tj.parent / "isaac" / "setting.usda"
            if not setting.exists():
                continue
            # the insertion kit sets it on its fitted parts; the deformable kit (tasks/kit/deformable.py, D99 family 4)
            # sets it on cloth / cable / clip colliders; the lineage-12 contact-offset floor (tasks/kit/offsetfloor.py,
            # R21) authors exactly FLOOR_M on unauthored colliders in every rebuilt package; tasks/kit/roundhull.py authors
            # a converted Cylinder's own automatic value (or task.json round_hull_contact_offset_mm) on its hull and says so
            # in the hull's cook text (one per hull: jh-l12-m2scan); no other value anywhere else
            from tasks.kit.offsetfloor import FLOOR_M   # noqa: PLC0415
            text = setting.read_text()
            vals = re.findall(r"physxCollision:contactOffset = ([0-9.eE+-]+)", text)
            rh = len(re.findall(r"tasks/kit/roundhull\.py; contact offset (?:the cylinder automatic value|task\.json "
                                r"round_hull_contact_offset_mm) ", text))
            has = sum(abs(float(v) - FLOOR_M) > 1e-9 for v in vals) > rh
            self.assertEqual(has, bool(t.get("insertion") or t.get("deformables")), tj.parent.name)
            n += 1
        self.assertGreater(n, 10)


if __name__ == "__main__":
    unittest.main()


class TestKeyed(unittest.TestCase):
    """A keyed (polarised) fit: the keyway notch is void at its end and nowhere else; the rib fits it, turned 180
    degrees it stands on solid wall top."""
    F = I.fit_of({"part": [0.030, 0.012, 0.028], "clearance": 0.0004, "depth": 0.018, "chamfer": 0.0015, "wall": 0.010,
                  "key": {"end": 1, "y": 0.003, "w": 0.004, "t": 0.003, "z0": 0.005, "clear": 0.0012}})

    def test_keyway(self):
        f = self.F
        self.assertEqual(f.symmetry_deg, 360.0)
        rib = I.key_rib_box(f)
        X, _ = f.hole
        for z in np.linspace(-f.depth + 1e-4, -1e-4, 7):
            for dy in (-0.0019, 0.0, 0.0019):   # the rib's full width (4 mm) inside the 5.2 mm notch
                for dx in (0.0002, 0.0015, 0.0031):
                    self.assertFalse(I.solid_at(f, [X / 2 + dx, rib["at"][1] + dy, z]))
            # the other end, where a part turned 180 degrees would put its rib, is wall
            self.assertTrue(I.solid_at(f, [-(X / 2 + 0.0015), -rib["at"][1], z]))
            # beside the notch the end wall is intact
            self.assertTrue(I.solid_at(f, [X / 2 + 0.0015, rib["at"][1] - 0.0035, z]))
        # the notch is closed behind (t + clear deep)
        self.assertTrue(I.solid_at(f, [X / 2 + 0.003 + 0.0012 + 0.0005, rib["at"][1], -0.009]))
        # an unkeyed fit is unchanged by the key code
        self.assertEqual(I.socket_boxes(I.CONNECTOR), I.socket_boxes(I.CONNECTOR.with_clearance(I.CONNECTOR.clearance)))
