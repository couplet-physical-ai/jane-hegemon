"""D99 note 18 (era2-feed): lineages/lineage-10/agent-camera.patch, the camera sentences of jane/AGENT.md rewritten
from the real camera's measured properties (lineages/lineage-10/feed.md). The patch applies to main's frozen
jane/AGENT.md in a scratch tree (or, after the 9 -> 10 boundary, is already applied), touches only the camera
sentences of "## The bench cameras", and the patched file passes the Veil lint, the vocabulary and the overseer's
word condition (nothing that hints at a simulator, rendering or a model).

    timeout 300 python3 -m unittest discover -s scripts/tests -p test_agent_camera_patch10.py
"""
from __future__ import annotations

import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
PATCH = REPO / "lineages/lineage-10/agent-camera.patch"
OLD = "frames come out soft, a little\ngrainy and slightly tinted, and darker in the corners."
NEW = ("so frames come out fairly sharp with\nfaint compression blocks; there is little grain in good light and more in "
       "dim light, dark areas go fully\nblack, bright ones clip to white, and colours look neutral except under warm lamps.")


def _git(cwd: Path, *a: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *a], cwd=cwd, capture_output=True, text=True, timeout=60,
                          env={"GIT_TERMINAL_PROMPT": "0", "PATH": "/usr/bin:/bin:/usr/local/bin", "HOME": "/tmp"})


class AgentCameraPatch10(unittest.TestCase):
    def test_touches_only_agent_md(self):
        fs = re.findall(r"^diff --git a/(\S+) b/\S+$", PATCH.read_text(), flags=re.M)
        self.assertEqual(fs, ["jane/AGENT.md"])

    def test_only_the_camera_sentences_change(self):
        text = PATCH.read_text()
        self.assertEqual(text.count("\n@@ "), 1)
        minus = [ln[1:] for ln in text.splitlines() if ln.startswith("-") and not ln.startswith("---")]
        plus = [ln[1:] for ln in text.splitlines() if ln.startswith("+") and not ln.startswith("+++")]
        self.assertEqual(len(minus), 3)
        self.assertTrue(minus[0].startswith("The bench cameras are inexpensive USB cameras"))
        # everything after the camera sentences is carried over verbatim
        self.assertTrue(minus[-1].endswith("The lab is lit evenly by overhead LED panels and"))
        self.assertEqual(plus[-1], "The lab is lit evenly by overhead LED panels and")

    def test_applies_in_a_scratch_tree_and_lints_clean(self):
        cur = (REPO / "jane/AGENT.md").read_text()
        if NEW in cur:  # after the 9 -> 10 boundary the patch is already applied
            patched = cur
        else:
            self.assertIn(OLD, cur)
            with tempfile.TemporaryDirectory() as td:
                t = Path(td)
                (t / "jane").mkdir()
                shutil.copy(REPO / "jane/AGENT.md", t / "jane/AGENT.md")
                self.assertEqual(_git(t, "init", "-q").returncode, 0)
                r = _git(t, "apply", "--check", str(PATCH))
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertEqual(_git(t, "apply", str(PATCH)).returncode, 0)
                patched = (t / "jane/AGENT.md").read_text()
        self.assertIn(NEW, patched)
        self.assertNotIn("darker in the corners", patched)
        sys.path.insert(0, str(REPO))
        from veil import core
        self.assertEqual(core.lint(patched, "jane/AGENT.md"), [])
        section = patched.split("## The bench cameras", 1)[1].split("\n## ", 1)[0]
        self.assertEqual(re.findall(r"(?i)simulat|render|synthetic|\bmodel|emulat|artefact|artifact|twin|virtual", section), [])


if __name__ == "__main__":
    unittest.main()
