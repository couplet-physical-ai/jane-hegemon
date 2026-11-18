"""night.diversity (D60): the effective number (Hill q=1), the Vendi score, rebalance and measure, on known values.
Plain Python; the numpy path of vendi is checked against the plain path when numpy is installed."""
from __future__ import annotations

import math
import random
import unittest
from collections import Counter
from pathlib import Path

from night import diversity as D

try:
    import numpy as np
except ImportError:  # CI image without numpy: the plain-Python path is what runs
    np = None


def orthonormal(n: int, d: int) -> list[list[float]]:
    return [[1.0 if j == i else 0.0 for j in range(d)] for i in range(n)]


class EffectiveNumber(unittest.TestCase):
    def test_uniform_k_is_k(self):
        for k in (1, 2, 3, 7, 50):
            self.assertAlmostEqual(D.effective_number([5] * k), k, places=9)
            self.assertAlmostEqual(D.effective_number({f"g{i}": 2.5 for i in range(k)}), k, places=9)

    def test_one_class_is_one(self):
        self.assertEqual(D.effective_number({"put": 40}), 1.0)
        self.assertEqual(D.effective_number([0, 0, 12, 0]), 1.0)

    def test_empty_is_zero(self):
        self.assertEqual(D.effective_number({}), 0.0)
        self.assertEqual(D.effective_number([0, 0]), 0.0)

    def test_known_skewed_value(self):
        p = [0.5, 0.25, 0.25]
        want = math.exp(-sum(x * math.log(x) for x in p))       # 2^1.5 = 2.828...
        self.assertAlmostEqual(D.effective_number([2, 1, 1]), want, places=12)
        self.assertAlmostEqual(want, 2 ** 1.5, places=12)

    def test_dominance_pulls_down_and_is_bounded(self):
        e = D.effective_number([97, 1, 1, 1])
        self.assertGreater(e, 1.0)
        self.assertLess(e, 1.3)
        for _ in range(20):
            c = [random.randint(1, 30) for _ in range(random.randint(1, 9))]
            self.assertLessEqual(D.effective_number(c), len(c) + 1e-9)
            self.assertGreaterEqual(D.effective_number(c), 1.0 - 1e-12)

    def test_axis_counts_list_values_count_under_each(self):
        items = [{"verb": ["place", "open/close"]}, {"verb": "place"}, {"verb": None}, {"x": 1}]
        self.assertEqual(D.axis_counts(items, "verb"), Counter({"place": 2, "open/close": 1}))
        self.assertEqual(D.axis_counts(items, lambda it: it.get("x")), Counter({1: 1}))


class Vendi(unittest.TestCase):
    def test_identical_vectors_one(self):
        v = [[0.3, -1.2, 2.0, 0.5]] * 9
        self.assertAlmostEqual(D.vendi(v), 1.0, places=6)
        self.assertAlmostEqual(D._vendi_py(v, False), 1.0, places=6)

    def test_orthonormal_n(self):
        for n, d in ((1, 1), (3, 3), (5, 8), (12, 12)):
            self.assertAlmostEqual(D.vendi(orthonormal(n, d)), n, places=6)
            self.assertAlmostEqual(D._vendi_py(orthonormal(n, d), False), n, places=6)

    def test_scale_invariant_cosine_kernel(self):
        base = orthonormal(4, 6)
        scaled = [[x * (i + 1) * 3.0 for x in row] for i, row in enumerate(base)]
        self.assertAlmostEqual(D._vendi_py(scaled, False), 4.0, places=6)

    def test_two_clusters_about_two(self):
        rng = random.Random(1)
        a = [[1.0 + rng.gauss(0, 1e-4), rng.gauss(0, 1e-4), 0.0] for _ in range(10)]
        b = [[rng.gauss(0, 1e-4), 1.0 + rng.gauss(0, 1e-4), 0.0] for _ in range(10)]
        self.assertAlmostEqual(D._vendi_py(a + b, False), 2.0, places=3)

    def test_center_removes_common_direction(self):
        # all vectors share a big common offset: raw cosine says "all alike", centred they are 3 directions
        rows = [[100.0 + (1 if i % 3 == j else 0) for j in range(3)] + [100.0] for i in range(30)]
        self.assertLess(D._vendi_py(rows, False), 1.01)
        self.assertGreater(D._vendi_py(rows, True), 1.9)

    def test_gram_side_independent(self):
        rng = random.Random(2)
        tall = [[rng.gauss(0, 1) for _ in range(3)] for _ in range(11)]     # d < n: d x d path
        wide = [[rng.gauss(0, 1) for _ in range(11)] for _ in range(3)]     # d > n: n x n path
        for x in (tall, wide):
            v = D._vendi_py(x, False)
            self.assertGreaterEqual(v, 1.0)
            self.assertLessEqual(v, min(len(x), len(x[0])) + 1e-9)

    @unittest.skipIf(np is None, "numpy not installed")
    def test_numpy_matches_plain(self):
        rng = random.Random(3)
        for n, d in ((7, 4), (5, 9), (20, 20)):
            x = [[rng.gauss(0, 1) for _ in range(d)] for _ in range(n)]
            for c in (False, True):
                self.assertAlmostEqual(D.vendi(x, center=c), D._vendi_py(x, c), places=8)

    def test_empty(self):
        self.assertEqual(D._vendi_py([], False), 0.0)
        self.assertEqual(D._vendi_py([[0.0, 0.0]], False), 0.0)


class Rebalance(unittest.TestCase):
    def items(self, sizes: dict) -> list[dict]:
        out = []
        for g, k in sizes.items():
            out += [{"scene": g, "i": i} for i in range(k)]
        random.Random(0).shuffle(out)
        return out

    def test_caps_the_dominant_group(self):
        it = self.items({"bench": 80, "kitchen": 10, "shop": 10})
        out = D.rebalance(it, "scene", 0.5)
        c = Counter(x["scene"] for x in out)
        self.assertEqual(c, Counter({"bench": 20, "kitchen": 10, "shop": 10}))
        self.assertLessEqual(max(c.values()) / len(out), 0.5 + 1e-12)
        self.assertGreater(D.effective_number(c), D.effective_number(Counter(x["scene"] for x in it)))

    def test_largest_feasible_and_order_kept(self):
        it = self.items({"a": 50, "b": 30, "c": 7, "d": 3})
        for s in (0.25, 0.4, 0.6, 1.0):
            out = D.rebalance(it, "scene", s)
            c = Counter(x["scene"] for x in out)
            self.assertLessEqual(max(c.values()), math.floor(s * len(out) + 1e-9))
            # nothing larger is feasible: one more item would break the cap or need an item that is not there
            n1 = len(out) + 1
            cap = math.floor(s * n1 + 1e-9)
            self.assertLess(sum(min(k, cap) for k in (50, 30, 7, 3)), n1)
            pos = [it.index(x) for x in out]
            self.assertEqual(pos, sorted(pos))

    def test_already_balanced_is_unchanged(self):
        it = self.items({"a": 5, "b": 5, "c": 5})
        self.assertEqual(D.rebalance(it, "scene", 0.34), it)

    def test_too_few_groups_are_evened_out(self):
        it = self.items({"a": 9, "b": 4})
        out = D.rebalance(it, "scene", 0.3)          # 2 groups cannot meet 30 %: even them out
        self.assertEqual(Counter(x["scene"] for x in out), Counter({"a": 4, "b": 4}))
        one = self.items({"a": 6})
        self.assertEqual(D.rebalance(one, "scene", 0.5), one)

    def test_deterministic_draw(self):
        it = self.items({"a": 40, "b": 5, "c": 5})
        self.assertEqual(D.rebalance(it, "scene", 0.4, rng=7), D.rebalance(it, "scene", 0.4, rng=7))

    def test_bad_share(self):
        with self.assertRaises(ValueError):
            D.rebalance([], "scene", 0)


class Measure(unittest.TestCase):
    def test_measure(self):
        items = [{"task": "a", "verb": ["place"]}, {"task": "b", "verb": ["stack", "place"]}]
        m = D.measure(items, ["task", "verb"], vectors=orthonormal(2, 2), center=False)
        self.assertEqual(m["n"], 2)
        self.assertAlmostEqual(m["axes"]["task"]["effective"], 2.0)
        self.assertEqual(m["axes"]["verb"]["largest"], ["place", round(2 / 3, 3)])
        self.assertAlmostEqual(m["vendi"]["score"], 2.0)

    def test_module_text_is_clean_for_the_workspace(self):
        # the module is copied verbatim into the night workspace (bin/diversity.py): no forbidden word in it
        from veil.logs import hits
        self.assertEqual(hits((Path(D.__file__)).read_text()), [])


if __name__ == "__main__":
    unittest.main()
