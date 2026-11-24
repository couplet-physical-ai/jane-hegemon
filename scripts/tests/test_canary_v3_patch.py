"""D99 note 15 (era2-canary-v3): canary v3's pre-registered patch (lineages/lineage-10/canary-v3.patch) applies to main's
frozen veil/canary.py (or is already applied), also together with lineages/lineage-10/boundary.patch, touches only
veil/, keeps v2 the default, leaves every v1 and v2 request and record byte-identical, and its own tests pass on a
patched copy. Nothing here asks a model.

    timeout 600 python3 -m unittest discover -s scripts/tests -p test_canary_v3_patch.py
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
PATCH = REPO / "lineages/lineage-10/canary-v3.patch"
BOUNDARY = REPO / "lineages/lineage-10/boundary.patch"

# Runs a scripted canary (no model) in a tree and prints the record without its clock fields; every call's request too.
PROBE = r"""
import json, sys, tempfile
from pathlib import Path
from veil import canary as C
from veil.tests.test_canary import frames_dir
calls = []
def ask(system, content, **kw):
    calls.append({"system": system, "content": content, **kw})
    if system == C.CLASSIFIER_SYSTEM:
        t = json.dumps({"verdicts": [{"i": i, "level": "hint" if i == 2 else "none"} for i in range(1, 6)]})
        return {"content": [{"type": "text", "text": t}], "stop_reason": "end_turn", "_via": "bedrock", "usage": {}}
    n = len(calls)
    if n % 3 == 0:
        return {"content": [], "stop_reason": "refusal", "stop_details": {"category": "cyber"}, "_via": "bedrock",
                "usage": {"input_tokens": 9, "output_tokens": 0}}
    return {"content": [{"type": "text", "text": f"Answer {n}."}], "stop_reason": "end_turn", "_via": "bedrock",
            "usage": {"input_tokens": 10, "output_tokens": 5}}
res = C.run_canary(frames_dir(), ask=ask, version=sys.argv[1])
for k in ("ts", "wall_s"):
    res.pop(k)
print(json.dumps({"res": res, "calls": calls, "default": C.DEFAULT_VERSION, "versions": sorted(C.VERSIONS)}, sort_keys=True))
"""


def files(text: str) -> list[str]:
    return re.findall(r"^diff --git a/(\S+) b/\S+$", text, flags=re.M)


def copy_tree(dst: Path) -> None:
    for d in ("veil", "jane", "floor"):
        shutil.copytree(REPO / d, dst / d, ignore=shutil.ignore_patterns("__pycache__"))


def git_apply(patch: Path, cwd: Path, check_only: bool = False, reverse: bool = False):
    cmd = ["git", "apply", *(["--check"] if check_only else []), *(["--reverse"] if reverse else []), str(patch)]
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=60)


def probe(tree: Path, version: str) -> dict:
    env = {**os.environ, "PYTHONPATH": str(tree)}
    p = subprocess.run([sys.executable, "-c", PROBE, version], cwd=tree, env=env, capture_output=True, text=True,
                       timeout=120)
    if p.returncode:
        raise AssertionError(p.stderr[-3000:])
    return json.loads(p.stdout)


class CanaryV3Patch(unittest.TestCase):
    def test_touches_only_veil(self):
        fs = files(PATCH.read_text())
        self.assertEqual(sorted(fs), ["veil/canary.py", "veil/tests/test_canary_v3.py"])
        self.assertFalse(set(fs) & set(files(BOUNDARY.read_text())))   # disjoint from the feed's boundary diff

    def test_applies_or_is_applied(self):
        fwd, rev = git_apply(PATCH, REPO, check_only=True), git_apply(PATCH, REPO, check_only=True, reverse=True)
        self.assertTrue(fwd.returncode == 0 or rev.returncode == 0, fwd.stderr)

    def test_patched_copy(self):
        with tempfile.TemporaryDirectory(prefix="jh-cv3-") as tmp:
            old, new = Path(tmp) / "old", Path(tmp) / "new"
            for t in (old, new):
                copy_tree(t)
            if git_apply(PATCH, REPO, check_only=True).returncode:   # already on main: rebuild the pre-patch copy
                self.assertEqual(git_apply(PATCH, old, reverse=True).returncode, 0)
            else:
                self.assertEqual(git_apply(PATCH, new).returncode, 0)
            # lands together with the feed's boundary patch (different files)
            if git_apply(BOUNDARY, new, check_only=True).returncode == 0:
                self.assertEqual(git_apply(BOUNDARY, new).returncode, 0)
            # v1 and v2: requests and records byte-identical before and after the patch; v2 stays the default
            for v in ("v1", "v2"):
                a, b = probe(old, v), probe(new, v)
                self.assertEqual(a["res"], b["res"], v)
                self.assertEqual(a["calls"], b["calls"], v)
            nb = probe(new, "v2")
            self.assertEqual(nb["default"], "v2")
            self.assertEqual(nb["versions"], ["v1", "v2", "v3"])
            v3 = probe(new, "v3")["res"]
            self.assertEqual(v3["canary_version"], "v3")
            self.assertEqual(v3["lead_question"], 4)
            self.assertEqual([a["question"] for a in v3["answers"]], [a["question"] for a in nb["res"]["answers"]])
            env = {**os.environ, "PYTHONPATH": str(new)}
            p = subprocess.run([sys.executable, "-m", "unittest", "veil.tests.test_canary_v3", "veil.tests.test_canary"],
                               cwd=new, env=env, capture_output=True, text=True, timeout=300)
            self.assertEqual(p.returncode, 0, p.stderr[-3000:])
            self.assertIn("OK", p.stderr)


if __name__ == "__main__":
    unittest.main()
