"""4-digit task ids (L13 suite) in floor.escalation's FT_TID_RE / ft_task: T1301 accepted, T994-style as before."""
from __future__ import annotations

import unittest

from floor.tests import fakes  # noqa: F401  first: installs the crystal stub when physical-ai-lab is not importable
from floor import escalation as E


class FtTask(unittest.TestCase):
    def test_ft_task(self):
        self.assertEqual(E.ft_task({"task": "T1301"}), "T1301")
        self.assertEqual(E.ft_task({"task": "T994"}), "T994")
        self.assertEqual(E.ft_task({"floor": {"ft_task": "T1301"}, "task": "P4a"}), "T1301")
        self.assertIsNone(E.ft_task({"task": "T12345"}))
        self.assertIsNone(E.ft_task({"task": "P4a"}))


if __name__ == "__main__":
    unittest.main()
