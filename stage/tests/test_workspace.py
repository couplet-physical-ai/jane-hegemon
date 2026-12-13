"""stage/workspace.py: the sibling workspace defaults (scripts/setup-workspace.sh); the environment always wins."""
from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from stage import workspace as W


class TestWorkspace(unittest.TestCase):
    def test_siblings_when_present_env_first_old_defaults_otherwise(self):
        with tempfile.TemporaryDirectory() as d:
            ws = Path(d)
            with mock.patch.object(W, "WS", ws), mock.patch.dict(os.environ, {"HEGEMON_CORE": "", "JH_LAB_DIR": ""}):
                self.assertEqual(W.core_cli(), Path.home() / "src" / "hegemon" / "core" / "cli.ts")
                self.assertIsNone(W.sibling_lab())
                (ws / "hegemon" / "core").mkdir(parents=True)
                (ws / "hegemon" / "core" / "cli.ts").write_text("")
                (ws / "jane-sim-lab" / "learning" / "eval").mkdir(parents=True)
                self.assertIsNone(W.sibling_lab(), "a dir without the episode runner is not a lab tree")
                (ws / "jane-sim-lab" / "learning" / "eval" / "episode.py").write_text("")
                self.assertEqual(W.core_cli(), ws / "hegemon" / "core" / "cli.ts")
                self.assertEqual(W.sibling_lab(), ws / "jane-sim-lab")
                with mock.patch.dict(os.environ, {"HEGEMON_CORE": "/x/cli.ts"}):
                    self.assertEqual(W.core_cli(), Path("/x/cli.ts"))
                from stage import exam as X
                with mock.patch.dict(os.environ, {"JH_LAB_DIR": "/lab"}):
                    self.assertEqual(X.lab_dir(), Path("/lab"))
                with mock.patch.dict(os.environ, {"JH_LAB_DIR": ""}):
                    os.environ.pop("JH_LAB_ROOT", None)
                    self.assertEqual(X.lab_dir(), ws / "jane-sim-lab")
                    self.assertEqual(X.lab_dir("abc"), Path("/data/jane-hegemon/lab/abc"), "a pinned commit: as before")


if __name__ == "__main__":
    unittest.main()
