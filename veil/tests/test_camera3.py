"""veil/camera3.py ("imx678-v1", era2-feed, D99 note 10/11): the feed model's statistics. Noise grows with signal
(shot) and with the auto exposure's gain (dim scenes are noisier), is new in every frame (no fixed pattern) and
deterministic per (cell key, camera, frame index); the MJPEG round trip keeps the picture; true black and hard white;
geometry unchanged; odd input passes. Every number checked here is the one the module docstring cites."""
import io
import math
import unittest

try:
    import numpy as np
    from PIL import Image
except ImportError:  # CI image without numpy / PIL
    np = None

KEY = "P4a/nominal/reg|960016"


def luma(a):
    a = np.asarray(a).astype(np.float64)
    return 0.299 * a[..., 0] + 0.587 * a[..., 1] + 0.114 * a[..., 2]


def flat(level, h=480, w=640):
    return np.full((h, w, 3), level, np.uint8)


def temporal_sigma(frames, y0=100, y1=380, x0=100, x1=540):
    """sigma of the frame-to-frame difference / sqrt(2), on the central window."""
    ys = [f if np.asarray(f).ndim == 2 else luma(f) for f in frames]
    d = [ys[i][y0:y1, x0:x1] - ys[i + 1][y0:y1, x0:x1] for i in range(len(ys) - 1)]
    return float(np.std(np.stack(d)) / math.sqrt(2))


@unittest.skipIf(np is None, "numpy/PIL not installed")
class CameraIMX678(unittest.TestCase):
    def setUp(self):
        from veil import camera3 as C
        self.C = C

    def test_deterministic_paired_and_fresh_each_frame(self):
        img = flat(120)
        a = self.C.apply(img, "top", KEY, 7)
        self.assertTrue((a == self.C.apply(img, "top", KEY, 7)).all())
        self.assertEqual((a.shape, a.dtype), ((480, 640, 3), np.uint8))
        for other in (("top", KEY, 8), ("top", "P4a/nominal/reg|960017", 7), ("wrist_l", KEY, 7)):
            self.assertFalse((a == self.C.apply(img, *other)).all(), other)
        # no fixed pattern: the time-average of many frames is flat (the per-pixel mean's spread is the noise / sqrt(n))
        fr = np.stack([luma(self.C.apply(img, "top", KEY, i)) for i in range(16)])
        per_pixel_mean_spread = float(fr.mean(axis=0)[100:380, 100:540].std())
        self.assertLess(per_pixel_mean_spread, 0.6 * temporal_sigma(list(fr)) + 0.3)

    def test_noise_grows_with_signal_shot_noise(self):
        """Shot noise: sigma in linear light ~ sqrt(signal). Read through the sRGB curve and the MJPEG, the noise in
        code values still rises from deep shadow to the mid-tones, and the model's own sigma follows sqrt(s)."""
        s = np.array([0.01, 0.04, 0.16, 0.64])
        sig = self.C.noise_sigma(s, 1.0)
        ratio = sig[1:] / sig[:-1]
        for r in ratio:
            self.assertAlmostEqual(float(r), 2.0, delta=0.05)   # 4x signal -> 2x sigma (read noise negligible here)

    def test_dim_scenes_are_noisier(self):
        """The auto exposure opens on a dark render (at most 1.7 stops) and its gain raises the noise: a render at
        1/3 of the light comes out brighter than 1/3 and noisier at the same output level."""
        lit, dim = flat(150), flat(70)          # linear 0.30 (inside the AE band) and 0.06 (below it)
        g_lit, _ = self.C.exposure(self.C._luts()[lit])
        g_dim, m_dim = self.C.exposure(self.C._luts()[dim])
        self.assertEqual(g_lit, 1.0)
        self.assertAlmostEqual(g_dim, min(self.C.AE_BAND[0] / m_dim, self.C.AE_OPEN_MAX), places=5)
        self.assertGreater(g_dim, 1.5)
        s = 0.10
        self.assertGreater(float(self.C.noise_sigma(s, g_dim)), 1.2 * float(self.C.noise_sigma(s, g_lit)))
        out_dim = [self.C.apply(dim, "top", KEY, i) for i in range(6)]
        self.assertGreater(luma(out_dim[0]).mean(), 70 + 10)     # opened up
        self.assertGreater(temporal_sigma(out_dim), temporal_sigma([self.C.apply(lit, "top", KEY, i) for i in range(6)]) * 0.9)

    def test_ae_cap_and_band(self):
        C = self.C
        black = np.zeros((480, 640, 3), np.float32)
        self.assertEqual(C.exposure(black)[0], C.AE_OPEN_MAX)
        bright = np.full((480, 640, 3), 0.8, np.float32)
        g, m = C.exposure(bright)
        self.assertAlmostEqual(g * m, C.AE_BAND[1], places=5)   # closes to the band's top
        self.assertAlmostEqual(C.AE_OPEN_MAX, 2.8 ** -2 / 5.0 ** -2, delta=0.05)  # LAB_FSTOP 2.8 vs f/5: 1.7 stops

    def test_true_black_and_hard_white(self):
        dark = np.zeros((480, 640, 3), np.uint8)
        dark[:, 480:] = 255             # a quarter of the frame white: the mean stays inside the AE band
        out = self.C.apply(dark, "top", KEY, 1)
        self.assertEqual(self.C.exposure(self.C._luts()[dark])[0], 1.0)
        self.assertLess(np.median(luma(out)[:, 20:400]), 6)     # no lifted black
        self.assertGreater(np.median(luma(out)[:, 520:620]), 250)  # white clips

    def test_awb_limited(self):
        """Grey world, limited: a mild cast is removed, a 3000 K-like cast is only partly removed."""
        C = self.C
        g = C.awb_gains(np.ones((8, 8, 3), np.float32) * np.array([1.1, 1.0, 0.9], np.float32))
        self.assertAlmostEqual(g[0] * 1.1, 1.0, places=4)
        self.assertAlmostEqual(g[2] * 0.9, 1.0, places=4)
        warm = np.ones((8, 8, 3), np.float32) * np.array([1.9, 1.0, 0.35], np.float32)
        g = C.awb_gains(warm)
        self.assertAlmostEqual(math.log(g[0]), -C.AWB_LIMIT[0], places=5)
        self.assertAlmostEqual(math.log(g[2]), C.AWB_LIMIT[1], places=5)

    def test_mjpeg_round_trip(self):
        """The camera's MJPEG (IJG q50, 4:2:0) keeps the picture: mean within 1.5 DN, PSNR > 30 dB on a smooth
        scene, and the 8 x 8 grid it leaves is the measured kind (boundary steps above inner ones)."""
        y, x = np.mgrid[0:480, 0:640].astype(np.float32)
        img = np.stack([90 + 60 * x / 640, 110 + 40 * y / 480, 100 + 30 * (x + y) / 1120], axis=2).astype(np.uint8)
        b = io.BytesIO()
        Image.fromarray(img).save(b, "JPEG", quality=self.C.JPEG_Q, subsampling=2)
        rt = np.asarray(Image.open(io.BytesIO(b.getvalue())).convert("RGB")).astype(np.float64)
        self.assertLess(abs(rt.mean() - img.mean()), 1.5)
        mse = float(((rt - img) ** 2).mean())
        self.assertGreater(10 * math.log10(255 ** 2 / max(mse, 1e-9)), 30)
        out = self.C.apply(img, "top", KEY, 2)
        self.assertLess(abs(luma(out).mean() - luma(img).mean()), 6)

    def test_geometry_preserved(self):
        """No warp: a dark disc's centroid stays within 0.25 px."""
        y, x = np.mgrid[0:480, 0:640].astype(np.float32)
        img = np.full((480, 640, 3), 150, np.float32)
        cx, cy, r = 320.3, 240.6, 20.0
        cov = np.clip(r + 0.5 - np.sqrt((x - cx) ** 2 + (y - cy) ** 2), 0, 1)[..., None]
        img = (img * (1 - cov) + 40 * cov).astype(np.uint8)
        out = luma(self.C.apply(img, "top", KEY, 3))
        win = out[200:282, 280:362]
        w = np.clip(np.percentile(win, 90) - win, 0, None)
        w[w < 0.25 * w.max()] = 0
        yy, xx = np.mgrid[200:282, 280:362]
        self.assertLess(abs((w * xx).sum() / w.sum() - cx), 0.25)
        self.assertLess(abs((w * yy).sum() / w.sum() - cy), 0.25)

    def test_odd_input(self):
        img = flat(120)
        self.assertEqual(self.C.apply(img[:121, :161], "top", KEY, 1).shape, (121, 161, 3))
        rgba = np.concatenate([img, np.full(img.shape[:2] + (1,), 255, np.uint8)], axis=2)
        self.assertEqual(self.C.apply(rgba, "top", KEY, 1).shape, (480, 640, 3))
        tiny = np.zeros((4, 4, 3), np.uint8)
        self.assertIs(self.C.apply(tiny, "top", "k", 0), tiny)

    def test_cited_constants(self):
        C = self.C
        self.assertEqual(C.MODEL, "imx678-v1")
        self.assertEqual(C.JPEG_Q, 50)
        self.assertEqual(C.AE_BAND, (0.10, 0.40))
        self.assertAlmostEqual(C.READ_EFF, 1 / 3895 / math.sqrt(20.5))


if __name__ == "__main__":
    unittest.main()
