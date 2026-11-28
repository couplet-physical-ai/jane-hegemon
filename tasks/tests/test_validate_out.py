"""tasks.validate's box batch gives the lab batch a --out basename unique to the run (Nov 28 generated-stage clash:
the lab names an episode's generated stage dir after the --out basename, so a shared basename let two runs rewrite
each other's stage)."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tasks import validate as V


class OutBasename(unittest.TestCase):
    def test_unique_and_never_plain_out(self):
        a = V.out_basename("jh/ft/val/T1-x-r", now_ns=1)
        b = V.out_basename("jh/ft/val/T1-x-r", now_ns=2)
        c = V.out_basename("jh/ft/val/T2-x-r", now_ns=1)
        self.assertNotEqual(a, "out")
        self.assertEqual(len({a, b, c}), 3)
        self.assertTrue(a.startswith("out-") and len(a) == 16)
        self.assertEqual(a, V.out_basename("jh/ft/val/T1-x-r", now_ns=1))


class FakeB:
    def __init__(self):
        self.cmds: list[str] = []

    def env_prelude(self, commit, content):
        return "PRE"

    def bash(self, box, cmd, timeout):
        self.cmds.append(cmd)
        if "batch.pid); if" in cmd:
            return 0, "DONE\n0", ""
        return 0, "started", ""

    def rsync(self, *a, **k):
        return 0


class BatchCommand(unittest.TestCase):
    def test_batch_runs_with_a_per_run_out_symlink(self):
        with tempfile.TemporaryDirectory() as td:
            obj = V.Boxed.__new__(V.Boxed)
            obj.B, obj.box, obj.commit, obj.content = FakeB(), mock.Mock(name="box"), "c0ffee", None
            obj.run, obj.t = Path(td), {"id": "T999"}
            with mock.patch.object(V.time, "sleep", lambda s: None), mock.patch.object(V, "event", lambda *a: None):
                obj.batch("smoke", [{"task": "T999"}], lanes=1, port0=9000, budget_s=60)
            start = next(c for c in obj.B.cmds if "nohup setsid" in c)
            rdir = "jh/ft/val/T999-smoke-" + Path(td).name
            self.assertIn(f"mkdir -p ~/{rdir}/out", start)
            self.assertRegex(start, r"ln -sfn out ~/" + rdir + r"/out-[0-9a-f]{12}")
            self.assertRegex(start, r"--out ~/" + rdir + r"/out-[0-9a-f]{12} ")
            self.assertNotIn(f"--out ~/{rdir}/out ", start)


if __name__ == "__main__":
    unittest.main()
