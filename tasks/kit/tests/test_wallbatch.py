"""tasks/kit/wallbatch.py (L12 boundary, exam key episode_wall): an episode run cut by its wall cap (the real
`timeout` binary, exit 124), by the run's own TimeoutExpired, or by the lane's stall watchdog is written as a TIMED-OUT
result in its own dir; an episode that wrote its own result, ended otherwise, or any other command is untouched."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tasks.kit import wallbatch as W


def _ep(root: Path) -> Path:
    d = root / "run" / "T965" / "nominal" / "scripted" / "s940100"
    d.mkdir(parents=True)
    (d / "spec.json").write_text(json.dumps({"task": "T965", "policy": "scripted", "seed": 940100}))
    return d / "spec.json"


def _argv(spec: Path, cap: int = 2, module: str = "learning.eval.episode") -> list[str]:
    return ["timeout", str(cap), sys.executable, "-m", module, "--spec", str(spec)]


class Parse(unittest.TestCase):
    def test_episode_spec(self):
        p = Path("/x/spec.json")
        self.assertEqual(W.episode_spec(_argv(p, 14520)), (p, 14520))
        self.assertEqual(W.episode_spec(_argv(p, 9720, "tasks.kit.episode")), (p, 9720))
        self.assertIsNone(W.episode_spec(["nvidia-smi", "--query-gpu=memory.free"]))
        self.assertIsNone(W.episode_spec(_argv(p, 5, "learning.eval.other")))
        self.assertIsNone(W.episode_spec("timeout 5 python -m learning.eval.episode --spec x"))

    def test_main_refuses_unknown_inner(self):
        with self.assertRaises(SystemExit):
            W.main(["--inner", "os", "--plan", "x"])
        with self.assertRaises(SystemExit):
            W.main(["--plan", "x"])


class Mark(unittest.TestCase):
    def test_fake_runs(self):
        with tempfile.TemporaryDirectory() as t:
            spec = _ep(Path(t))
            res = spec.parent / "result.json"
            ok = W.wrap(lambda argv, *a, **k: subprocess.CompletedProcess(argv, 0))
            ok(_argv(spec, 60))
            self.assertFalse(res.exists())                       # ended on its own, no result: the batch decides
            cut = W.wrap(lambda argv, *a, **k: subprocess.CompletedProcess(argv, 124))
            cut(_argv(spec, 60))
            r = json.loads(res.read_text())
            self.assertEqual((r["valid"], r["timed_out"], r["wall_cap_s"], r["exit"], r["task"]), (False, True, 60, 124, "T965"))
            self.assertTrue(r["invalid_reason"].startswith("timed out: the episode's wall cap 60 s cut it"))
            self.assertNotIn("infra", r["invalid_reason"])      # the lab batch returns it as final (no re-run in place)
            res.write_text('{"valid": true}')
            cut(_argv(spec, 60))
            self.assertEqual(json.loads(res.read_text()), {"valid": True})   # its own result is never touched
            calls = []
            other = W.wrap(lambda argv, *a, **k: calls.append(argv) or subprocess.CompletedProcess(argv, 124))
            other(["nvidia-smi"])
            self.assertEqual(calls, [["nvidia-smi"]])

    def test_timeout_expired_and_stall(self):
        with tempfile.TemporaryDirectory() as t:
            spec = _ep(Path(t))
            res = spec.parent / "result.json"

            def boom(argv, *a, **k):
                raise subprocess.TimeoutExpired(argv, 62)
            with self.assertRaises(subprocess.TimeoutExpired):
                W.wrap(boom)(_argv(spec, 60))
            self.assertTrue(json.loads(res.read_text())["timed_out"])
            res.unlink()
            # the stall watchdog: lane.sh TERMs the episode's `timeout` (exit -15) and writes $L/STALLS
            (Path(t) / "run" / "STALLS").write_text(f"2026-11-28T12:00:00Z stall 2460s: killing episode pid 4242 ({spec})\n")
            W.wrap(lambda argv, *a, **k: subprocess.CompletedProcess(argv, -15))(_argv(spec, 14520))
            r = json.loads(res.read_text())
            self.assertTrue(r["invalid_reason"].startswith("timed out: the lane's stall watchdog cut it"), r)
            res.unlink()
            # a crash (exit 1) without a watchdog line for THIS spec: untouched
            (Path(t) / "run" / "STALLS").write_text("2026-11-28T12:00:00Z stall 2460s: killing episode pid 1 (/other/spec.json)\n")
            W.wrap(lambda argv, *a, **k: subprocess.CompletedProcess(argv, -15))(_argv(spec, 14520))
            self.assertFalse(res.exists())

    def test_real_timeout_binary_cuts_and_is_marked(self):
        """The real coreutils `timeout` around a stand-in episode module that outlives its 1 s cap (exit 124)."""
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            pkg = root / "py" / "learning" / "eval"
            pkg.mkdir(parents=True)
            for d in (root / "py" / "learning", pkg):
                (d / "__init__.py").write_text("")
            (pkg / "episode.py").write_text("import time\ntime.sleep(30)\n")
            spec = _ep(root)
            run = W.wrap(subprocess.run)
            p = run(["timeout", "1", sys.executable, "-m", "learning.eval.episode", "--spec", str(spec)],
                    cwd=str(root / "py"), timeout=20, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            self.assertEqual(p.returncode, 124)
            r = json.loads((spec.parent / "result.json").read_text())
            self.assertEqual((r["valid"], r["timed_out"], r["wall_cap_s"]), (False, True, 1))
            self.assertGreaterEqual(r["wall_s"], 0.9)

    def test_install_is_idempotent(self):
        orig = subprocess.run
        try:
            W.install()
            first = subprocess.run
            W.install()
            self.assertIs(subprocess.run, first)
            self.assertTrue(getattr(subprocess.run, "_jh_wallcap", False))
        finally:
            subprocess.run = orig


if __name__ == "__main__":
    unittest.main()
