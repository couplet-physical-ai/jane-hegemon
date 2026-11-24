"""D99 notes 10-11 (era2-feed): lineage 10's pre-registered boundary patch (lineages/lineage-10/boundary.patch) applies
to main's frozen floor/escalation.py (or, after the 9 -> 10 boundary, is applied), touches only frozen floor code, and
with it the escalation hook runs veil/camera3.py under floor.camera.model "imx678-v1" while every other model is
unchanged (the patched floor test suite passes on a copy).

    timeout 600 python3 -m unittest discover -s scripts/tests -p test_boundary_patch10_feed.py
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
PATCH = REPO / "lineages/lineage-10/boundary.patch"

try:
    import numpy  # noqa: F401
    import PIL  # noqa: F401
    HAVE = True
except ImportError:
    HAVE = False


def files(text: str) -> list[str]:
    return re.findall(r"^diff --git a/(\S+) b/\S+$", text, flags=re.M)


class Patch10Feed(unittest.TestCase):
    def test_touches_only_frozen_floor_code(self):
        fs = files(PATCH.read_text())
        self.assertTrue(fs)
        self.assertTrue(all(f.startswith("floor/") for f in fs), fs)
        self.assertIn("floor/escalation.py", fs)

    def test_applies_or_is_applied(self):
        fwd = subprocess.run(["git", "apply", "--check", str(PATCH)], cwd=REPO, capture_output=True, text=True,
                             timeout=60)
        rev = subprocess.run(["git", "apply", "--check", "--reverse", str(PATCH)], cwd=REPO, capture_output=True,
                             text=True, timeout=60)
        self.assertTrue(fwd.returncode == 0 or rev.returncode == 0, fwd.stderr)

    @unittest.skipUnless(HAVE, "numpy + PIL")
    def test_patched_floor_suite_runs_camera3(self):
        with tempfile.TemporaryDirectory(prefix="jh-p10-") as tmp:
            t = Path(tmp)
            for d in ("floor", "veil", "jane"):
                shutil.copytree(REPO / d, t / d, ignore=shutil.ignore_patterns("__pycache__"))
            fwd = subprocess.run(["git", "apply", "--check", str(PATCH)], cwd=t, capture_output=True, text=True,
                                 timeout=60)
            if fwd.returncode == 0:
                subprocess.run(["git", "apply", str(PATCH)], cwd=t, check=True, capture_output=True, timeout=60)
            src = (t / "floor/escalation.py").read_text()
            self.assertIn("CAM3", src)
            env = {**os.environ, "PYTHONPATH": os.pathsep.join([str(t), *sys.path])}
            p = subprocess.run([sys.executable, "-m", "unittest", "floor.tests.test_escalation"], cwd=t, env=env,
                               capture_output=True, text=True, timeout=500)
            self.assertEqual(p.returncode, 0, p.stderr[-3000:])
            self.assertIn("OK", p.stderr)


if __name__ == "__main__":
    unittest.main()
