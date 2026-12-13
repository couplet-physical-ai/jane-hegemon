"""stage/cellpkg.py staged(): one stager per (commit, task) (jh-l12-rehearse-written, Nov 29).

Gen 1's null and required candidates' day arms (two round processes) staged one task at the same moment on a fresh
commit; one's rmtree(dest) + rename ran while the other tarred dest, so that arm's lanes got a package without
isaac/setting.usda (cached in the process) and every cell of that task in the arm was invalid ('lane boot: asked
paused, result says None'; FileNotFoundError .../isaac/setting.usda). Concurrent stagers now wait on a per-task flock
and re-check the .complete marker under it: the package is built once and a completed dest is never removed again.
The package here is a stand-in (task.json and an isaac/setting.usda), committed to a throwaway repo.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from stage import cellpkg as CP

TID = "T948"


@unittest.skipUnless(shutil.which("git"), "needs git")
class StagedOnce(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jh-staged-race-"))
        self.old = os.environ.get("JH_STAGE_DIR")
        os.environ["JH_STAGE_DIR"] = str(self.tmp)
        # staged() reads tasks/<TID> at a commit (git rev-parse + git archive of CP.REPO), but a ci-dagger container
        # loads the source without .git ("fatal: not a git repository"): stage from a throwaway repo holding a stand-in
        # package, committed once, so the test runs the real git path anywhere (devbox and CI alike).
        repo = self.tmp / "repo"
        (repo / "tasks" / TID / "isaac").mkdir(parents=True)
        (repo / "tasks" / TID / "task.json").write_text('{"id": "%s", "conditions": ["nominal"]}\n' % TID)
        (repo / "tasks" / TID / "isaac" / "setting.usda").write_bytes(b"#usda 1.0\n" + b"#" * (1 << 20) + b"\n")
        env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_CONFIG_NOSYSTEM": "1"}
        git = ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false"]
        for cmd in (["git", "init", "-q"], git + ["add", "-A"], git + ["commit", "-qm", TID]):
            subprocess.run(cmd, cwd=repo, check=True, timeout=60, env=env, capture_output=True)
        self.repo = mock.patch.object(CP, "REPO", repo)
        self.repo.start()
        self.addCleanup(self.repo.stop)

    def tearDown(self):
        if self.old is None:
            os.environ.pop("JH_STAGE_DIR", None)
        else:
            os.environ["JH_STAGE_DIR"] = self.old
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_concurrent_stagers_build_once_and_never_remove_a_completed_package(self):
        real = CP._stage_locked
        calls, seen_missing = [], []

        def slow(tid, full, dest, tmp):
            calls.append(tmp.name)
            time.sleep(0.5)                      # every thread has passed the first .complete check by now
            return real(tid, full, dest, tmp)

        out, errs = [], []

        def stager():
            try:
                d = CP.staged(TID, CP.REPO / "tasks" / TID, "HEAD")
                out.append(d)
                for _ in range(20):              # a reader walking the package while the others return
                    if not (d / "isaac" / "setting.usda").is_file():
                        seen_missing.append(d)
                    time.sleep(0.01)
            except Exception as e:  # noqa: BLE001
                errs.append(e)

        with mock.patch.object(CP, "_stage_locked", side_effect=slow):
            ts = [threading.Thread(target=stager) for _ in range(6)]
            for t in ts:
                t.start()
            for t in ts:
                t.join(60)
        self.assertEqual(errs, [])
        self.assertEqual(len(calls), 1, calls)    # built once
        self.assertEqual(len(set(out)), 1)
        self.assertEqual(seen_missing, [])
        d = out[0]
        self.assertTrue((d / "task.json").is_file() and (d / "isaac" / "setting.usda").is_file())
        self.assertTrue((d.parent / f".{TID}.complete").is_file())
        self.assertEqual([p.name for p in d.parent.iterdir() if ".tmp-" in p.name], [])

    def test_a_completed_package_is_returned_without_a_rebuild(self):
        d = CP.staged(TID, CP.REPO / "tasks" / TID, "HEAD")
        with mock.patch.object(CP, "_stage_locked", side_effect=AssertionError("rebuilt")):
            self.assertEqual(CP.staged(TID, CP.REPO / "tasks" / TID, "HEAD"), d)


if __name__ == "__main__":
    unittest.main()
