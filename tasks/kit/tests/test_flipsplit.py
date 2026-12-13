"""FlipOver's label read on the lineage-12 (decoded) colours (jh-l12-flipsplit): tasks.kit.inhand label_split /
face_contrast, the public flip packages, and tools/fliplint.py's checks.

The read is self-referenced (the side toward the pole camera, its median pixel against its own 95th-percentile pixels,
decoded) and its split comes from the task's own label / plain colours: no per-task constant. The measured rows are the
L12 reads of jh-l12-flipsplit (FlipOver.label_dir's own frames on world-l12-final, every public flip task, every
condition, the layout spread's nominal / extremes / lane draws, label toward and away: l12-world/flipsplit.md)."""
from __future__ import annotations

import importlib.util
import json
import math
import re
import unittest
from pathlib import Path

from tasks.kit import inhand as I
from tasks import tid as TIDS  # noqa: E402

REPO = Path(__file__).resolve().parents[3]
try:
    import numpy as np
except ImportError:   # the system python: the pixel tests skip
    np = None


def _flip_packages():
    out = []
    for p in TIDS.task_dirs(REPO / "tasks", need=None):
        r = p / "routine.py"
        if not r.exists() or not (p / "task.json").exists():
            continue
        txt = r.read_text(errors="replace")
        if re.search(r"\b(make_flip_over|make_flip_over_l10)\b", txt) and not re.search(r"\bmake_turn_over\b", txt):
            out.append(p)
    return out


def _enc(lin):
    lin = np.clip(np.asarray(lin, float), 0.0, 1.0)
    return np.round(255 * np.where(lin <= 0.0031308, lin * 12.92, 1.055 * lin ** (1 / 2.4) - 0.055))


class TestSplit(unittest.TestCase):
    def test_split_from_colours(self):
        # a teal and a green label on the white board: sqrt of the largest per-channel fraction of the board's light
        teal = I.label_split([31, 111, 106], [236, 235, 229])
        green = I.label_split([46, 107, 58], [236, 235, 229])
        self.assertAlmostEqual(teal, math.sqrt(I.srgb_to_linear(111 / 255) / I.srgb_to_linear(235 / 255)), 6)
        self.assertAlmostEqual(teal, 0.4374, 3)
        self.assertAlmostEqual(green, 0.4207, 3)

    def test_refuses_a_label_as_light_as_the_board(self):
        self.assertIsNone(I.label_split([229, 238, 240], [246, 243, 239]))
        self.assertIsNone(I.label_split([230, 200, 40], [236, 235, 229]))   # yellow: red and green near the board's
        self.assertIsNone(I.label_split(None, [236, 235, 229]))
        self.assertIsNone(I.label_split([1, 2], [236, 235, 229]))
        self.assertIsNone(I.label_split([20, 20, 20], [0, 0, 0]))
        self.assertIsNotNone(I.label_split([20, 20, 20], [236, 235, 229]))   # a black label

    def test_every_public_flip_task_has_a_split_and_no_hand_constant(self):
        pk = _flip_packages()
        self.assertGreaterEqual(len(pk), 5)
        for p in pk:
            fl = json.loads((p / "task.json").read_text())["routine_cfg"]["flip"]
            self.assertNotIn("side_lum_split", fl, p.name)   # the old per-task constant is gone (the read ignores it)
            self.assertIsNotNone(I.label_split(fl["label_rgb"], fl["plain_rgb"]), p.name)

    def test_measured_l12_reads(self):
        """Aggregates of the measured L12 reads (every public flip task; label toward = the label face, away = the plain
        face): the largest label-face and the smallest plain-face median/p95, against each task's split."""
        rows = json.loads((Path(__file__).with_name("flipsplit_l12.json")).read_text())
        rows.pop("_about", None)
        self.assertEqual(sorted(rows), sorted(p.name for p in _flip_packages()))
        for tid, r in rows.items():
            fl = json.loads((REPO / "tasks" / tid / "task.json").read_text())["routine_cfg"]["flip"]
            split = I.label_split(fl["label_rgb"], fl["plain_rgb"])
            self.assertLess(r["toward_max"], split, tid)
            self.assertGreater(r["away_min"], split, tid)


@unittest.skipIf(np is None, "numpy")
class TestFaceContrast(unittest.TestCase):
    def face(self, light, panel=None, print_frac=0.27, dark_frac=0.11, n=600, seed=0):
        """Synthetic side pixels under a light of colour `light` (linear rgb): the plain face (board + a dark barcode)
        or the label face (panel + light print), 8-bit sRGB, with a little noise."""
        rng = np.random.default_rng(seed)
        board = np.array([I.srgb_to_linear(c / 255) for c in (236, 235, 229)])
        if panel is None:
            alb = np.tile(board, (n, 1))
            alb[: int(dark_frac * n)] = I.srgb_to_linear(21 / 255)
        else:
            alb = np.tile(np.array([I.srgb_to_linear(c / 255) for c in panel]), (n, 1))
            alb[: int(print_frac * n)] = [I.srgb_to_linear(c / 255) for c in (242, 242, 238)]
        lin = alb * np.asarray(light, float) * rng.uniform(0.97, 1.03, (n, 1))
        return _enc(lin)

    def test_room_and_light_colour_cancel(self):
        split = I.label_split([31, 111, 106], [236, 235, 229])
        for light in ([0.05, 0.05, 0.05], [0.4, 0.4, 0.4], [0.06, 0.02, 0.004], [0.3, 0.12, 0.02], [0.01, 0.05, 0.03]):
            qp = I.face_contrast(self.face(light))[0]
            ql = I.face_contrast(self.face(light, panel=[31, 111, 106]))[0]
            self.assertGreater(qp, split, light)
            self.assertLess(ql, split, light)
            self.assertLess(ql, 0.2, light)   # at most the panel's largest per-channel fraction (+ noise)

    def test_fall_off_toward_the_deck(self):
        # the room's light on the side falls off toward the deck (1.8 x from the top of the window to its bottom): the
        # whole face's median sits well under its brightest pixels, each height band's does not
        n = 900
        z = np.linspace(0.0, 0.1, n)
        light = np.outer(0.4 + 0.32 * z / 0.1, [0.06, 0.02, 0.004]) / 0.72
        rng = np.random.default_rng(1)
        board = np.array([I.srgb_to_linear(c / 255) for c in (236, 235, 229)])
        plain = _enc(board * light * rng.uniform(0.98, 1.02, (n, 1)))
        split = I.label_split([31, 111, 106], [236, 235, 229])
        q_whole, q_bands = I.face_contrast(plain)[0], I.face_contrast(plain, z)[0]
        self.assertLess(q_whole, 0.8)
        self.assertGreater(q_bands, 0.85)
        self.assertGreater(q_bands, split)
        panel = np.tile([I.srgb_to_linear(c / 255) for c in (31, 111, 106)], (n, 1))
        panel[::4] = [I.srgb_to_linear(c / 255) for c in (242, 242, 238)]   # print in every band
        self.assertLess(I.face_contrast(_enc(panel * light), z)[0], 0.2)

class TestLint(unittest.TestCase):
    def setUp(self):
        spec = importlib.util.spec_from_file_location("fliplint", REPO / "tools" / "fliplint.py")
        self.L = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.L)

    def test_kinds(self):
        kinds = {p.name: self.L.kind(p) for p in TIDS.task_dirs(REPO / "tasks", need=None)}
        flips = sorted(k for k, v in kinds.items() if v == "flip")
        self.assertEqual(flips, sorted(p.name for p in _flip_packages()))
        self.assertTrue(any(v == "turnover" for v in kinds.values()))

    def test_window_cover(self):
        # a 160 x 75 x 65 mm carton: a label panel over the +Z face, one light strip 40 x 30 mm inside the window; a
        # dark 20 x 20 mm mark on -Z
        size = [0.16, 0.075, 0.065]
        vis = [{"lo": [-0.08, -0.0375, -0.0325], "hi": [0.08, 0.0375, 0.0325], "rgb": [236, 235, 229]},
               {"lo": [-0.074, -0.0325, 0.0325], "hi": [0.074, 0.0325, 0.0331], "rgb": [31, 111, 106]},
               {"lo": [-0.02, -0.015, 0.0331], "hi": [0.02, 0.015, 0.0335], "rgb": [242, 242, 238]},
               {"lo": [-0.01, -0.01, -0.0331], "hi": [0.01, 0.01, -0.0325], "rgb": [21, 21, 21]}]
        light = lambda c: sum(c) > 300   # noqa: E731
        up, down = self.L.face_cells(vis, size, 1), self.L.face_cells(vis, size, -1)
        win = (0.16 - 0.055) * (0.075 - 0.024)
        for f in self.L.cover(up, light):
            self.assertAlmostEqual(f, 0.04 * 0.03 / win, 3)   # inside the window (lateral +-25.5 mm), either end
        for f in self.L.cover(down, lambda c: sum(c) < 300):
            self.assertAlmostEqual(f, 0.02 * 0.02 / win, 3)
        panel = max(set(c for c in up[0] if c), key=up[0].count)
        self.assertEqual(panel, (31, 111, 106))
        th = self.L.thirds(up)
        self.assertEqual(len(th), 6)   # 3 height bands x 2 standing ends
        self.assertEqual(sum(len(t) for t in th), sum(len(c) for c in up))


if __name__ == "__main__":
    unittest.main()
