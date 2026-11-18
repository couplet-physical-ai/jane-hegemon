"""veil/camera2.py (usb-v2, D45): deterministic and paired, geometry preserved (no warp: edges and centroids stay put),
exposure and colour never react to scene content (a condition's own light change keeps its size), odd input passes."""
import unittest

try:
    import numpy as np
    from PIL import Image  # noqa: F401
except ImportError:  # CI image without numpy / PIL
    np = None

CAMS = ("top", "wrist_l", "wrist_r")
KEY = "P4a/nominal/reg|960016"


def scene(h=480, w=640):
    """A synthetic bench: a lit grey board with a gradient, a grid of dark discs and bright squares, two step edges."""
    y, x = np.mgrid[0:h, 0:w].astype(np.float32)
    img = 150 + 30 * (x / w) - 20 * (y / h)
    img = np.repeat(img[..., None], 3, axis=2)
    discs = []
    for cy in (90, 240, 390):
        for cx in (110, 260, 410, 540):
            r = 14.0
            d = np.sqrt((x - cx - 0.3) ** 2 + (y - cy + 0.2) ** 2)
            cov = np.clip(r + 0.5 - d, 0, 1)[..., None]          # anti-aliased like a render
            img = img * (1 - cov) + cov * np.array([40, 45, 55], np.float32)
            discs.append((cx + 0.3, cy - 0.2))
    img[20:60, 300:340] = (235, 232, 228)
    return np.clip(img + 0.5, 0, 255).astype(np.uint8), discs


def centroid(lum, cx, cy, r=26):
    """Darkness-weighted centroid in a window, against the window's own bright level (the local background)."""
    y0, y1, x0, x1 = int(cy - r), int(cy + r + 1), int(cx - r), int(cx + r + 1)
    win = lum[y0:y1, x0:x1].astype(np.float64)
    bg = np.percentile(win, 90)
    wgt = np.clip(bg - win, 0, None)
    wgt[wgt < 0.25 * wgt.max()] = 0
    yy, xx = np.mgrid[y0:y1, x0:x1]
    return float((wgt * xx).sum() / wgt.sum()), float((wgt * yy).sum() / wgt.sum())


def luma(a):
    a = a.astype(np.float64)
    return 0.299 * a[..., 0] + 0.587 * a[..., 1] + 0.114 * a[..., 2]


@unittest.skipIf(np is None, "numpy/PIL not installed")
class CameraV2(unittest.TestCase):
    def setUp(self):
        from veil.camera2 import apply
        self.apply = apply
        self.img, self.discs = scene()

    def test_deterministic_and_paired(self):
        a = self.apply(self.img, "top", KEY, 7)
        b = self.apply(self.img, "top", KEY, 7)
        self.assertTrue((a == b).all())
        self.assertEqual((a.shape, a.dtype), ((480, 640, 3), np.uint8))
        for other in (("top", KEY, 8), ("top", "P4a/nominal/reg|960017", 7), ("wrist_l", KEY, 7)):
            self.assertFalse((a == self.apply(self.img, *other)).all(), other)

    def test_no_state_between_calls(self):
        """A pure function of (frame, camera, cell key, frame index): call order changes nothing."""
        x1 = self.apply(self.img, "wrist_l", KEY, 3)
        self.apply(np.zeros_like(self.img), "wrist_l", KEY, 4)
        self.apply(self.img[::-1].copy(), "top", "other|1", 9)
        self.assertTrue((self.apply(self.img, "wrist_l", KEY, 3) == x1).all())

    def test_geometry_preserved(self):
        """No warp: every disc centroid within 0.25 px, every camera, a few frames (noise, banding, drift included)."""
        ref = luma(self.img)
        for cam in CAMS:
            for idx in (0, 450, 1800):
                out = luma(self.apply(self.img, cam, KEY, idx))
                for cx, cy in self.discs:
                    a, b = centroid(ref, cx, cy), centroid(out, cx, cy)
                    self.assertLess(max(abs(a[0] - b[0]), abs(a[1] - b[1])), 0.25, (cam, idx, cx, cy, a, b))

    def test_edges_stay_put(self):
        """A vertical and a horizontal step edge (60 / 200): the half-way crossing in linear light moves by < 0.2 px
        on average. In sRGB it moves < 0.6 px toward the dark side: the lens blurs light, not code values, so a bright
        object reads up to ~half a pixel larger at full resolution, as through a real lens (positions do not move)."""
        h, w = 480, 640
        img = np.full((h, w, 3), 60, np.uint8)
        img[:, 320:] = 200
        img[240:, :160] = 200

        def lin(v):
            v = v / 255.0
            return np.where(v <= 0.04045, v / 12.92, ((v + 0.055) / 1.055) ** 2.4)

        def cross(v, x0):
            a, b = np.median(v[x0 - 30:x0 - 10]), np.median(v[x0 + 10:x0 + 30])
            mid = (a + b) / 2
            for i in range(x0 - 10, x0 + 10):
                if (v[i] - mid) * (v[i + 1] - mid) <= 0 and v[i] != v[i + 1]:
                    return i + (mid - v[i]) / (v[i + 1] - v[i])
            return None

        def shift(out, ref, tf):
            dx = np.mean([cross(tf(out[r]), 320) for r in range(20, 220)]) - np.mean([cross(tf(ref[r]), 320) for r in range(20, 220)])
            dy = np.mean([cross(tf(out[:, c]), 240) for c in range(20, 140)]) - np.mean([cross(tf(ref[:, c]), 240) for c in range(20, 140)])
            return dx, dy
        ref = luma(img)
        for cam in CAMS:
            for idx in (30, 900):
                out = luma(self.apply(img, cam, KEY, idx))
                for d in shift(out, ref, lin):
                    self.assertLess(abs(d), 0.2, (cam, idx, "linear"))
                for d in shift(out, ref, lambda v: v):
                    self.assertLess(abs(d), 0.6, (cam, idx, "sRGB"))

    def test_exposure_ignores_content(self):
        """A scene at half the light comes out darker by the camera's own curve, not compensated (conditions keep
        their size): the camera's exposure and white balance depend on time, camera and key only."""
        from veil import camera2 as C

        self.assertEqual(C.exposure("top", KEY, 12.3), C.exposure("top", KEY, 12.3))
        dim = (self.img.astype(np.float32) * 0.5).astype(np.uint8)
        a, b = luma(self.apply(self.img, "top", KEY, 5)).mean(), luma(self.apply(dim, "top", KEY, 5)).mean()
        self.assertLess(b, 0.8 * a)

    def test_odd_sizes_and_odd_input(self):
        self.assertEqual(self.apply(self.img[:121, :161], "top", KEY, 1).shape, (121, 161, 3))
        rgba = np.concatenate([self.img, np.full(self.img.shape[:2] + (1,), 255, np.uint8)], axis=2)
        self.assertEqual(self.apply(rgba, "top", KEY, 1).shape, (480, 640, 3))
        tiny = np.zeros((4, 4, 3), np.uint8)
        self.assertIs(self.apply(tiny, "top", "k", 0), tiny)

    def test_physical_ranges(self):
        """The constants stay inside the documented datasheet-class ranges for any camera name."""
        from veil.camera2 import camera_params

        for cam in (*CAMS, "side", "wrist_x"):
            p = camera_params(cam)
            wrist = "wrist" in cam
            self.assertTrue(1e4 <= p["fw"] <= 1e5)
            self.assertTrue(0.0005 <= p["read"] <= 0.011)
            self.assertTrue(p["band"] <= 0.08 * 0.16 + 1e-9)
            self.assertTrue((0.035 if wrist else 0.02) <= p["glare"] <= (0.06 if wrist else 0.035))
            self.assertTrue((62 if wrist else 72) <= p["jpeg"] <= (80 if wrist else 86))


if __name__ == "__main__":
    unittest.main()
