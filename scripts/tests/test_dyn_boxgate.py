"""scripts/dyn-boxgate.sh (L13 B6 / B8 box commands) end to end with BOX=local: ship a clean `git archive` tree and a
lab tree, preflight, run one tasks.kit.dynbatch plan detached, status, pull, stop. The "lab" here is a stub whose
serve_lab import fails, so the episode comes back INVALID (apparatus) through dynbatch's own path: the plumbing is
what is tested, not Isaac."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "dyn-boxgate.sh"
VENV = Path("/data/jane-hegemon/scratch/jh-l13-dyn/demo/venv/bin")


def have_numpy_python() -> str | None:
    for p in (VENV / "python", Path(sys.executable)):
        if p.exists() and subprocess.run([str(p), "-c", "import numpy"], capture_output=True, timeout=60).returncode == 0:
            return str(p.parent)
    return None


@unittest.skipUnless(shutil.which("rsync") and (REPO / ".git").exists(), "rsync or git history is not on this machine")
class BoxGateLocal(unittest.TestCase):
    def test_ship_run_status_pull(self):
        pybin = have_numpy_python()
        if pybin is None:
            self.skipTest("no python with numpy on this machine")
        sha = subprocess.run(["git", "-C", str(REPO), "rev-parse", "HEAD"], capture_output=True, text=True, timeout=30).stdout.strip()
        with tempfile.TemporaryDirectory() as tmp:
            home, lab, scr = Path(tmp) / "home", Path(tmp) / "lab", Path(tmp) / "scr"
            (home / "isaaclab3").mkdir(parents=True)
            (home / "isaaclab3" / "env.sh").write_text(f"export PATH={pybin}:$PATH\n")
            (lab / "robots/tools").mkdir(parents=True)
            (lab / "scenes/stage").mkdir(parents=True)
            (lab / ".jh-snapshot.json").write_text("{}")
            (lab / "REVISION.json").write_text(json.dumps({"repo_commit": "9ddb6bf4319aee354da0c690ea3f01c32c8bfa92"}))
            (lab / "robots/tools/serve_lab.py").write_text("raise ImportError('stub lab: no Isaac here')\n")
            (lab / "scenes/stage/physical_ai_lab_stage.usda").write_text(
                '#usda 1.0\n(\n    customLayerData = {\n    }\n)\ndef Xform "World"\n{\n    def PhysicsScene "PhysicsScene" (\n'
                '    )\n    {\n        uint physxScene:timeStepsPerSecond = 480\n    }\n}\n')
            (lab / "robots/openyam_cell.usda").write_text("#usda 1.0\n")
            env = {**os.environ, "HOME": str(home), "DYN_LAB_TREE": str(lab), "DYN_SCRATCH": str(scr), "GIT_TERMINAL_PROMPT": "0"}

            def sh(*a, to=300):
                p = subprocess.run(["bash", str(SCRIPT), *a], capture_output=True, text=True, timeout=to, env=env)
                self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
                return p.stdout

            out = sh("ship", "local", sha)
            self.assertIn("9ddb6bf4319aee354da0c690ea3f01c32c8bfa92", out)
            self.assertTrue((home / "jh-l13-dynexam" / f"src-{sha[:8]}" / "tasks/T1350/task.json").is_file())
            self.assertIn("isaac_env=ok", sh("preflight", "local"))
            plan = Path(tmp) / "plan.json"
            subprocess.run([sys.executable, "-m", "tasks.kit.dyn.gates", "plan", "--task", "T1350", "--gate", "hold", "--conds", "nominal",
                            "--offsets", "0", "--out", str(plan)], check=True, cwd=REPO, timeout=60, capture_output=True)
            self.assertIn("started t1", sh("run", "local", sha, "t1", str(plan), "600"))
            done = False
            for _ in range(120):
                if "1/1 ended" in sh("status", "local"):
                    done = True
                    break
                time.sleep(1)
            self.assertTrue(done, sh("status", "local"))
            got = Path(sh("pull", "local", "t1").strip().splitlines()[-1])
            res = [json.loads(p.read_text()) for p in got.rglob("result.json")]
            self.assertEqual(len(res), 1)
            self.assertFalse(res[0]["valid"])
            self.assertIn("apparatus", res[0]["invalid_reason"])
            self.assertIn("stopped t1", sh("stop", "local", "t1"))


if __name__ == "__main__":
    unittest.main()
