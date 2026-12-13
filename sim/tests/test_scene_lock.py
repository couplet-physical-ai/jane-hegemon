"""The committed MuJoCo station (orb/lab-p4a/build, orb/lab-props/build) is the pinned build (sim/mujoco/scene.sha256),
carries no joint limits and no machine paths, and JH_MJ_SCENE points the model elsewhere. Stdlib only (no mujoco)."""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LOCK = ROOT / "sim" / "mujoco" / "scene.sha256"


def digest(scene: Path) -> str:
    """sim.mujoco.model.scene_digest (stage/mjlanes.py has the same stdlib copy)."""
    h = hashlib.sha256(scene.read_bytes())
    for f in sorted((scene.parent / "assets").glob("*")):
        h.update(f.name.encode())
        h.update(f.read_bytes())
    return h.hexdigest()


def pins() -> dict[str, str]:
    out = {}
    for line in LOCK.read_text().splitlines():
        if line.strip() and not line.startswith("#"):
            sha, path = line.split()
            out[path] = sha
    return out


class TestSceneLock(unittest.TestCase):
    def test_committed_builds_match_their_pins(self):
        p = pins()
        self.assertEqual(sorted(p), ["orb/lab-p4a/build/mujoco/scene.xml", "orb/lab-props/build/mujoco/scene.xml"])
        for path, sha in p.items():
            self.assertTrue((ROOT / path).is_file(), path)
            self.assertEqual(digest(ROOT / path), sha, path)
        from stage import mjlanes   # the runner's stdlib copy agrees
        self.assertEqual(mjlanes.scene_digest(ROOT / "orb/lab-p4a/build/mujoco/scene.xml"),
                         p["orb/lab-p4a/build/mujoco/scene.xml"])

    def test_ir_and_scenes_carry_no_machine_paths(self):
        files = [ROOT / "orb/lab-p4a/build/ir.json", *(ROOT / "orb").glob("lab-*/build/mujoco/scene.xml")]
        for f in files:
            t = f.read_text()
            for bad in ("/home/", "/data/", "/Users/", "/tmp/"):
                self.assertNotIn(bad, t, f"{f.relative_to(ROOT)}: {bad}")
        ir = json.loads((ROOT / "orb/lab-p4a/build/ir.json").read_text())
        self.assertEqual(ir["root"], "orb/lab-p4a")
        self.assertTrue(all(not Path(i).is_absolute() for i in ir.get("includes") or []))

    def test_no_limits_in_the_committed_scenes(self):
        for f in (ROOT / "orb").glob("lab-*/build/mujoco/scene.xml"):
            x = f.read_text()
            for attr in ("range=", "ctrlrange=", "forcerange=", "actuatorfrcrange=", 'limited="true"'):
                self.assertNotIn(attr, x, f"{f.relative_to(ROOT)}: {attr}")

    def test_jh_mj_scene_overrides_the_default(self):
        code = "import sim.mujoco.model as M; print(M.DEFAULT_SCENE); print(M.PROPS_SCENE)"
        env = {**os.environ, "JH_MJ_SCENE": "/x/scene.xml", "JH_MJ_PROPS_SCENE": "/y/scene.xml", "PYTHONPATH": str(ROOT)}
        try:
            import numpy  # noqa: F401 - sim.mujoco.model imports numpy
        except ImportError:
            self.skipTest("numpy missing")
        out = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=120,
                             cwd=str(ROOT))
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(out.stdout.split(), ["/x/scene.xml", "/y/scene.xml"])
        env.pop("JH_MJ_SCENE")
        env.pop("JH_MJ_PROPS_SCENE")
        out = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=120,
                             cwd=str(ROOT))
        self.assertEqual(out.stdout.split()[0], str(ROOT / "orb/lab-p4a/build/mujoco/scene.xml"))


if __name__ == "__main__":
    unittest.main()
