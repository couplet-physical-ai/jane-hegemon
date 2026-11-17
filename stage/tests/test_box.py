"""stage/box.py pre-flight (D36): every box imports floor.escalation in its check (prepare, and again after a bundle
sync); the box-wide `ready` ignores it; a job whose cells load it gets a box only when it imported there at the box's
current bundle. Fake ssh / rsync (the B.set_ssh_runner / set_rsync_runner seams): no network, no box, no signals."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from stage import box as B
from stage import lanes as L

OK = "ok 0.4s"
FAIL = "FAIL ImportError(\"cannot import name 'repeat_trigger'\")"
LAB_MODS = ("learning.eval.batch", "learning.eval.episode", "learning.novel.crystal", "learning.novel.judges",
            "learning.vla.jev.client")


def job(hook: str, **kw) -> dict:
    """A lane job as stage/round.py builds it: the compiled cells carry the hooks."""
    return {"id": "j1", "lab_commit": "cb81121",
            "cells": [{"seed": 960000, "hooks": [hook, "learning.eval.hooks.rec:make"]}], **kw}


L2_JOB = job("floor.hook:make_hook")              # lineage 2: never loads floor.escalation
L3_JOB = job("floor.escalation:make_hook")        # lineage 3 (exam escalation_triggers ["repeat_family"])


class FakeBox:
    """Answers the scripts prepare / sync_src send, and keeps ~/jh/READY.json in a temp HOME (the READY.json update
    sync_src sends is run for real by `python3 -` there, so its generated code is exercised)."""

    def __init__(self, imports: dict, ready: dict | None = None):
        self.home = Path(tempfile.mkdtemp())
        (self.home / "jh").mkdir()
        self.imports = imports
        self.sent: list[str] = []
        if ready is not None:
            (self.home / "jh" / "READY.json").write_text(json.dumps(ready))

    def ready(self) -> dict:
        return json.loads((self.home / "jh" / "READY.json").read_text())

    def ssh(self, box, remote, timeout, stdin):
        s = stdin or ""
        self.sent.append(s or remote)
        if remote.startswith("cat ") and "READY.json" in remote:
            p = self.home / "jh" / "READY.json"
            return (0, p.read_text(), "") if p.exists() else (1, "", "no such file")
        if "READY.json" in remote and remote.startswith("bash -c 'cat >"):
            (self.home / "jh" / "READY.json").write_text(s)
            return 0, "", ""
        if remote == "python3 -":   # sync_src's READY.json update: run it for real in the temp HOME
            p = subprocess.run([sys.executable, "-"], input=s, capture_output=True, text=True, timeout=30,
                               env={"HOME": str(self.home), "PATH": os.environ.get("PATH", "")})
            return p.returncode, p.stdout, p.stderr
        if "IMPORTS=" in s:         # an import check: answer for the modules the script asks for
            asked = [m for m in (*LAB_MODS, *B.BUNDLE_MODS) if repr(m) in s]
            res = {m: self.imports.get(m, OK) for m in asked}
            return 0, "IMPORTS=" + json.dumps(res) + "\nGPU=NVIDIA L40S, 570, 46068 MiB\nGATEWAY=200\nHYDRATED=yes\n", ""
        if "HYDRATE=" in s:
            return 0, "HYDRATE=done\n", ""
        if "SNAP=" in s:
            return 0, "SNAP=" + json.dumps({"repo_commit": "abc"}) + "\n", ""
        if "uv pip install" in s:
            return 0, "have\n", ""
        return 0, "ok\n", ""


class Preflight(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.lab = self.tmp / "lab"
        self.lab.mkdir()
        (self.lab / ".jh-snapshot.json").write_text(json.dumps({"repo_commit": "abc"}))
        self.box = B.Box(id="i-0abc", ip="10.9.9.9", name="jh-test-1")

    def tearDown(self):
        B.set_ssh_runner(None)
        B.set_rsync_runner(None)

    def _src(self, version: str):
        def build_src(ref="origin/main", src_dir=None, out=None):
            d = Path(tempfile.mkdtemp(dir=self.tmp))
            return d, version
        return build_src

    def _prepare(self, fake: FakeBox, version="cdeadbee:0123456789ab") -> dict:
        B.set_ssh_runner(fake.ssh)
        B.set_rsync_runner(lambda argv, timeout: 0)
        with mock.patch.object(B, "build_lab", return_value=self.lab), \
                mock.patch.object(B, "build_src", side_effect=self._src(version)), \
                mock.patch.object(B, "install_harness", return_value="h0"):
            return B.prepare(self.box, "cb81121")

    def test_check_script_imports_floor_escalation(self):
        s = B.check_script("cb81121", None)
        for m in ("floor.hook", "floor.escalation", "veil.core", *LAB_MODS):
            self.assertIn(repr(m), s)

    def test_box_wide_rule(self):
        base = {m: OK for m in (*LAB_MODS, *B.BUNDLE_MODS)}
        self.assertTrue(B.box_ready(base, "have"))
        self.assertTrue(B.box_ready({**base, "floor.escalation": FAIL}, "have"))   # judged per job
        self.assertTrue(B.box_ready({**base, "floor.hook": FAIL}, "have"))         # tolerated since 366cb81
        self.assertFalse(B.box_ready({**base, "veil.core": FAIL}, "have"))
        self.assertFalse(B.box_ready({**base, "learning.novel.crystal": FAIL}, "have"))
        self.assertFalse(B.box_ready(base, "FAILED rc=1"))

    def test_broken_escalation_fails_only_the_jobs_that_load_it(self):
        fake = FakeBox({"floor.escalation": FAIL})
        rep = self._prepare(fake)
        self.assertTrue(rep["ready"])                                   # lineage 2's boxes stay ready
        self.assertEqual(rep["imports"]["floor.escalation"], FAIL)
        self.assertEqual(rep["imports_src"], rep["src"])
        self.assertEqual(fake.ready()["imports_src"], "cdeadbee:0123456789ab")
        self.assertIsNone(B.job_import_problem(rep, L2_JOB))
        self.assertIsNone(B.job_import_problem(rep, {"id": "smoke", "lab_commit": "cb81121"}))
        self.assertEqual(B.job_import_problem(rep, L3_JOB), "floor.escalation: " + FAIL)

    def test_good_import_passes_the_lineage3_job(self):
        rep = self._prepare(FakeBox({}))
        self.assertTrue(rep["ready"])
        self.assertIsNone(B.job_import_problem(rep, L3_JOB))

    def test_stale_or_unchecked_results_are_not_trusted(self):
        rep = {"ready": True, "src": "cnew:1", "imports": {"floor.escalation": OK}}
        self.assertEqual(B.job_import_problem(rep, L3_JOB), "stale")              # READY.json from before the check
        self.assertEqual(B.job_import_problem({**rep, "imports_src": "cold:1"}, L3_JOB), "stale")   # an older bundle
        self.assertEqual(B.job_import_problem({**rep, "imports_src": None}, L3_JOB), "stale")       # check did not run
        self.assertIsNone(B.job_import_problem({**rep, "imports_src": "cnew:1"}, L3_JOB))
        self.assertEqual(B.job_import_problem({**rep, "imports_src": "cnew:1", "imports": {}}, L3_JOB),
                         "floor.escalation: not checked")
        self.assertIsNone(B.job_import_problem(rep, L2_JOB))                       # never asked for lineage 2

    def test_sync_reimports_the_bundle(self):
        """A bundle sync (the common path: boxes prepared earlier, then re-synced to the runner's bundle) re-imports
        floor/veil at the new bundle and records which bundle the results are for."""
        old = {"box": self.box.id, "ready": True, "lab_commit": "cb81121", "src": "cold0000:1",
               "imports": {**{m: OK for m in LAB_MODS}, "veil.core": OK, "floor.hook": OK}}
        fake = FakeBox({"floor.escalation": FAIL}, ready=old)
        B.set_ssh_runner(fake.ssh)
        B.set_rsync_runner(lambda argv, timeout: 0)
        with mock.patch.object(B, "build_src", side_effect=self._src("cnew00000:fedcba987654")):
            self.assertEqual(B.sync_src(self.box), "cnew00000:fedcba987654")
        r = fake.ready()
        self.assertEqual((r["src"], r["imports_src"], r["ready"]), ("cnew00000:fedcba987654",) * 2 + (True,))
        self.assertEqual(r["imports"]["floor.escalation"], FAIL)
        self.assertEqual(r["imports"]["learning.eval.batch"], OK)                 # the lab's results are kept
        check = next(s for s in fake.sent if "IMPORTS=" in s)
        self.assertIn("jh/lab/cb81121", check)                                     # in the box's own lab env
        self.assertNotIn("learning.eval.batch", check)                             # only the bundle's modules
        self.assertEqual(B.job_import_problem(r, L3_JOB), "floor.escalation: " + FAIL)
        self.assertIsNone(B.job_import_problem(r, L2_JOB))
        fake.imports = {}
        with mock.patch.object(B, "build_src", side_effect=self._src("cnew00001:fedcba987655")):
            B.sync_src(self.box)
        self.assertIsNone(B.job_import_problem(fake.ready(), L3_JOB))


class EnsureReady(unittest.TestCase):
    """stage.lanes BoxOps / stage.mjlanes MjBoxOps: the per-job check sits after the bundle check."""

    B0 = {"id": "i-1", "ip": "10.0.0.1", "name": "jh-1", "region": "us-east-2", "type": "g7e.4xlarge"}

    def probe(self, **ready):
        return {"hydrated": True, "ready": {"ready": True, "lab_commit": "cb81121", "src": "cabcdef12:aaaa",
                                           "gpu": "L40S", "imports_src": "cabcdef12:aaaa",
                                           "imports": {"floor.escalation": FAIL}, **ready}}

    def run_ops(self, jb, probe):
        ops = L.BoxOps()
        syncs = []
        with mock.patch.object(B, "want_src", return_value="cabcdef12"), \
                mock.patch.object(B, "install_harness", return_value="h"), \
                mock.patch.object(ops, "_sync_bg", side_effect=lambda box, want, have: syncs.append(want)), \
                mock.patch.object(L, "log"):
            return ops.ensure_ready(self.B0, jb, probe), syncs

    def test_isaac(self):
        self.assertEqual(self.run_ops(L2_JOB, self.probe()), (True, []))                 # lineage 2: untouched
        self.assertEqual(self.run_ops(L3_JOB, self.probe()), (False, []))                # sits out, no churn
        self.assertEqual(self.run_ops(L3_JOB, self.probe(imports_src=None)), (False, ["cabcdef12"]))   # re-sync
        self.assertEqual(self.run_ops(L3_JOB, self.probe(imports={"floor.escalation": OK})), (True, []))

    def test_mujoco(self):
        from stage import mjlanes as M
        sha = "4ef1f048297e1a88fb822ae4eee624bf374ff874404518f6aa472d80989596dc"
        b = {**self.B0, "id": "i-c1", "type": "c7i.8xlarge"}

        def go(jb, **ready):
            ops = M.MjBoxOps(sha)
            prep = []
            pr = {"ready": {"kind": "mujoco", "ready": True, "lab_commit": "cb81121", "scene_sha256": sha,
                            "src": "mabc:1", "imports_src": "mabc:1", "imports": {"floor.escalation": FAIL}, **ready}}
            with mock.patch.object(M, "want_src", return_value="mabc"), \
                    mock.patch.object(B, "install_harness", return_value="h"), \
                    mock.patch.object(ops, "_prepare_bg", side_effect=lambda box, commit: prep.append(commit)), \
                    mock.patch.object(L, "log"):
                return ops.ensure_ready(b, jb, pr), prep

        self.assertEqual(go(L2_JOB), (True, []))
        self.assertEqual(go(L3_JOB), (False, []))
        self.assertEqual(go(L3_JOB, imports_src=None), (False, ["cb81121"]))
        self.assertEqual(go(L3_JOB, imports={"floor.escalation": OK}), (True, []))
        self.assertIn("floor.escalation", M.CHECK_MODS)

    def test_the_lineage3_exam_makes_the_job_need_it(self):
        """stage/round.py's exam_hooks is what puts floor.escalation in a job's cells (lineage-2 exam: never)."""
        from stage import round as R
        repo = Path(__file__).resolve().parents[2]
        specs = [{"seed": 960000, "hooks": ["floor.hook:make_hook"]}]
        l2 = json.loads((repo / "pack" / "exams" / "lineage-2.json").read_text())
        self.assertEqual(B.job_mods({"cells": R.exam_hooks(l2, specs)}), [])
        l3 = {**l2, "escalation_triggers": ["repeat_family"]}
        self.assertEqual(B.job_mods({"cells": R.exam_hooks(l3, specs)}), ["floor.escalation"])


if __name__ == "__main__":
    unittest.main()
