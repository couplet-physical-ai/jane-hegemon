"""scripts/freeze.sh runs the rulings-due check (scripts/rulings_due.py) for lineage 12 on, before the Vault draws, and
refuses with exit 2 when it fails (D132 ruling 7, D131 ruling 9; jh-l12-rulingsdue, Nov 29 2026).

    timeout 120 python3 -m unittest scripts.tests.test_freeze_rulings_due

Read-only: the block is cut out of freeze.sh and run in a temporary directory against a stub check.
"""
from __future__ import annotations

import re
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]


class FreezeWiring(unittest.TestCase):
    """scripts/freeze.sh runs the check for lineage 12 on, before the Vault draws, and refuses (exit 2) on a failure."""
    SH = REPO / "scripts" / "freeze.sh"

    def block(self) -> str:
        s = self.SH.read_text()
        m = re.search(r"^# >>> rulings due.*?^# <<< rulings due$", s, re.M | re.S)
        self.assertIsNotNone(m, "freeze.sh has no rulings-due block")
        return m.group(0)

    def test_the_block_runs_before_the_vault_draws(self):
        s = self.SH.read_text()
        at = s.index("# >>> rulings due")
        for later in ("vault ft-draw", "vault draw", "stage.seedcheck --exam"):
            self.assertLess(at, s.index(later), later)
        self.assertIn('timeout 900 python3 scripts/rulings_due.py --lineage "$N" --at freeze', self.block())

    def run_block(self, n: int, stub_rc: int):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "scripts").mkdir()
            (Path(d) / "scripts" / "rulings_due.py").write_text(
                "import sys\nopen('called', 'w').write(' '.join(sys.argv[1:]))\nsys.exit(%d)\n" % stub_rc)
            r = subprocess.run(["bash", "-c", "set -euo pipefail\nN=%d\nJH_ROOT=%s\n%s\necho passed" % (n, d, self.block())],
                               cwd=d, capture_output=True, text=True, timeout=60)
            called = (Path(d) / "called").read_text() if (Path(d) / "called").exists() else None
        return r, called

    def test_refuses_on_a_failing_check_and_passes_on_a_clean_one(self):
        r, called = self.run_block(12, 1)
        self.assertEqual(r.returncode, 2)
        self.assertIn("refusing: a ruling due at lineage 12", r.stderr)
        self.assertEqual(called, "--lineage 12 --at freeze")
        r, _ = self.run_block(12, 0)
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "passed"))
        r, called = self.run_block(11, 1)                  # lineages before 12 are not gated
        self.assertEqual((r.returncode, called), (0, None))


if __name__ == "__main__":
    unittest.main()
