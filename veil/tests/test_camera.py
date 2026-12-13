import unittest

try:
    import numpy as np
except ImportError:  # CI image without numpy
    np = None


@unittest.skipIf(np is None, "numpy/PIL not installed")
class CameraModel(unittest.TestCase):
    def setUp(self):
        from veil.camera import apply
        self.apply = apply
        rng = np.random.default_rng(0)
        self.img = (rng.random((120, 160, 3)) * 255).astype(np.uint8)

    def test_deterministic_per_cell_camera_frame(self):
        a = self.apply(self.img, "top", "P4a/nominal/reg|960000", 7)
        b = self.apply(self.img, "top", "P4a/nominal/reg|960000", 7)
        self.assertTrue((a == b).all())
        c = self.apply(self.img, "top", "P4a/nominal/reg|960000", 8)
        self.assertFalse((a == c).all())
        self.assertEqual(a.shape, (120, 160, 3))
        self.assertEqual(a.dtype, np.uint8)

    def test_odd_input_passes_through(self):
        tiny = np.zeros((4, 4, 3), np.uint8)
        self.assertIs(self.apply(tiny, "top", "k", 0), tiny)


class Slot(unittest.TestCase):
    def test_shift_slot_stable_and_in_range(self):
        from veil.core import shift_slot
        seen = set()
        for i in range(200):
            b, t = shift_slot(f"WO-{1000 + i}")
            self.assertIn(b, (1, 2, 3, 4))
            h, m = map(int, t.split(":"))
            self.assertTrue(7 <= h <= 15 and m % 20 == 0)
            seen.add((b, t))
        self.assertEqual(shift_slot("WO-1234"), shift_slot("WO-1234"))
        self.assertGreater(len(seen), 50)


if __name__ == "__main__":
    unittest.main()
