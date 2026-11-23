"""T914's KeyedFit keeps its own `fit.key` rib block out of the insertion kit's keyed-fit path (60a926b): fit_of and the
referee see the plain Fit, as when T914's records were made; kit-schema keys (T911-T913) pass unchanged."""
import json
import unittest
from pathlib import Path

try:
    import numpy  # noqa: F401
except ImportError:   # CI and the plain devbox python have no numpy (skipped, not an error)
    raise unittest.SkipTest("numpy not installed")

from tasks.kit import fits as F  # noqa: E402
from tasks.kit import insertion as I  # noqa: E402

TASKS = Path(__file__).resolve().parents[2]


class OwnKeyFree(unittest.TestCase):
    def test_t914_rib_block_left_out(self):
        t = json.loads((TASKS / "T914/task.json").read_text())
        fc = t["routine_cfg"]["fit"]
        self.assertIn("key", fc)
        f = I.fit_of(F.own_key_free(fc))
        self.assertIsNone(f.key)
        self.assertEqual(f.symmetry_deg, 360.0)
        m = F._own_keys_free(t)
        self.assertNotIn("key", m["routine_cfg"]["fit"])
        self.assertIn("key", t["routine_cfg"]["fit"])   # the task's own dict is not changed

    def test_kit_schema_keys_unchanged(self):
        for tid in ("T911", "T912", "T913", "T915", "T916"):
            p = TASKS / tid / "task.json"
            if not p.exists():
                continue
            t = json.loads(p.read_text())
            self.assertIs(F._own_keys_free(t), t, tid)
            fc = (t.get("routine_cfg") or {}).get("fit")
            if isinstance(fc, dict):
                self.assertIs(F.own_key_free(fc), fc, tid)


if __name__ == "__main__":
    unittest.main()
