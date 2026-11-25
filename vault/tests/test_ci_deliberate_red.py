"""DELIBERATELY RED (jh-ci-green proof, Nov 25 2026; removed by the next commit): one red test in one suite (vault)
must leave every other suite's CI step running and reporting its own result."""
import unittest


class DeliberateRed(unittest.TestCase):
    def test_deliberately_red(self):
        self.assertEqual(1, 2, "deliberately red: the jh-ci-green done-criterion proof")
