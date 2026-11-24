"""veil/camera4.py ("imx678-v2", era2-floor, D99 note 21 decision 4): imx678-v1 with the exposure set before the
sensor clips. Checked: the inverse table is the measured one (monotone, 256 codes, 1.0 near code 233-236, 7.2 at 255);
inside the exposure band the model leaves the exposure alone; on a bright frame the exposure closes on the clipped
output and the highlights the render rolled off come back as distinct levels where imx678-v1 flattens them; it is
deterministic per (key, camera, index) and odd input passes."""
import unittest
from pathlib import Path

try:
    import numpy as np
except ImportError:  # CI image without numpy / PIL
    np = None

KEY = "P4a/nominal/reg|960016"


@unittest.skipIf(np is None, "numpy/PIL not installed")
class CameraIMX678v2(unittest.TestCase):
    def setUp(self):
        from veil import camera4 as C4
        from veil import camera3 as C3
        self.C4, self.C3 = C4, C3

    def test_inverse_table_is_the_measured_curve(self):
        inv = np.asarray(self.C4.INV)
        self.assertEqual(len(inv), 256)
        self.assertTrue(np.all(np.diff(inv) > 0))
        self.assertAlmostEqual(float(inv[255]), 7.195312, places=4)
        self.assertTrue(0.9 < float(inv[233]) < 1.1)
        here = Path(__file__).resolve().parents[2] / "lineages/lineage-10/render-tools/aces_to_linear_lut.json"
        if here.is_file():
            import json
            ref = np.asarray(json.loads(here.read_text())["inv"])
            self.assertLess(float(np.max(np.abs(ref - inv) / ref)), 1e-6)

    def test_exposure_inside_band_untouched(self):
        light = np.full((48, 64, 3), 0.2, np.float32)
        g, m = self.C4.exposure(light)
        self.assertEqual(g, 1.0)
        self.assertAlmostEqual(m, 0.2, places=5)

    def test_exposure_closes_on_clipped_output(self):
        light = np.full((48, 64, 3), 0.3, np.float32)
        light[:, :32] = 3.0   # half the frame three times over the clip
        g, m = self.C4.exposure(light)
        self.assertAlmostEqual(m, self.C3.AE_BAND[1], places=3)
        self.assertLess(g, 1.0)
        # metered after the clip: closes less than a meter on the unclipped light would (0.40 / 1.65)
        self.assertGreater(g, 0.40 / 1.65)

    def test_highlights_kept_where_v1_flattens(self):
        a = np.full((480, 640, 3), 245, np.uint8)        # a bright frame: codes 236-255 = 1.0-7.2 x the clip
        a[:, 320:] = np.linspace(236, 255, 320).astype(np.uint8)[None, :, None]
        o4 = self.C4.apply(a, "top", KEY, 1)
        o3 = self.C3.apply(a, "top", KEY, 1)
        r4 = np.unique(o4[100:380, 340:620, 1] // 8).size
        r3 = np.unique(o3[100:380, 340:620, 1] // 8).size
        self.assertGreater(r4, r3)

    def test_deterministic_and_odd_input(self):
        rng = np.random.default_rng(0)
        a = rng.integers(0, 256, (120, 160, 3), dtype=np.uint8)
        self.assertTrue(np.array_equal(self.C4.apply(a, "top", KEY, 3), self.C4.apply(a, "top", KEY, 3)))
        odd = np.zeros((4, 4, 3), np.uint8)
        self.assertIs(self.C4.apply(odd, "top", KEY, 0), odd)


if __name__ == "__main__":
    unittest.main()
