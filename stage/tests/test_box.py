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
from ci import withheld as WH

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

    def bundle(self, content: str) -> dict:
        return json.loads((self.home / "jh" / "srcs" / content / "IMPORTS.json").read_text())

    def _real(self, argv, s):
        p = subprocess.run(argv, input=s, capture_output=True, text=True, timeout=30,
                           env={"HOME": str(self.home), "PATH": os.environ.get("PATH", "")})
        return p.returncode, p.stdout, p.stderr

    def ssh(self, box, remote, timeout, stdin):
        s = stdin or ""
        self.sent.append(s or remote)
        if s.startswith("mkdir -p ~/jh/srcs/") or (remote.startswith("bash -c '") and "IMPORTS.json" in remote):
            # a bundle dir / its import record: for real in the temp HOME
            return self._real(["bash", "-s"] if remote == "bash -s" else ["bash", "-c", remote[9:-1]], s)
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
        self.env = mock.patch.dict(os.environ, {"FLEET_DIR": str(self.tmp / "fleet")})   # ssh known_hosts.d, never /data
        self.env.start()

    def tearDown(self):
        self.env.stop()
        B.set_ssh_runner(None)
        B.set_rsync_runner(None)

    def _src(self, version: str):
        def build_src(ref="origin/main", src_dir=None, out=None):
            d = Path(tempfile.mkdtemp(dir=self.tmp))
            return d, version
        return build_src

    def _prepare(self, fake: FakeBox, version="cdeadbee:0123456789ab", rsyncs: list | None = None) -> dict:
        B.set_ssh_runner(fake.ssh)
        B.set_rsync_runner(lambda argv, timeout: (rsyncs.append(argv) if rsyncs is not None else None) or 0)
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
        self.assertEqual(rep["bundle"], "cdeadbee:0123456789ab")
        rec = fake.bundle("cdeadbee")                                   # the bundle's own record
        self.assertEqual((rec["version"], rec["lab_commit"]), ("cdeadbee:0123456789ab", "cb81121"))
        br = B.bundle_ready(rec)
        self.assertIsNone(B.job_import_problem(br, L2_JOB))
        self.assertIsNone(B.job_import_problem(br, {"id": "smoke", "lab_commit": "cb81121"}))
        self.assertEqual(B.job_import_problem(br, L3_JOB), "floor.escalation: " + FAIL)

    def test_good_import_passes_the_lineage3_job(self):
        fake = FakeBox({})
        rep = self._prepare(fake)
        self.assertTrue(rep["ready"])
        self.assertIsNone(B.job_import_problem(B.bundle_ready(fake.bundle("cdeadbee")), L3_JOB))

    def test_prepare_installs_the_runners_ref(self):
        """prepare builds the bundle at JH_SRC_REF (a lineage pinned to its checkout), like want_src / sync_src."""
        refs = []
        fake = FakeBox({})
        B.set_ssh_runner(fake.ssh)
        B.set_rsync_runner(lambda argv, timeout: 0)

        def build_src(ref="origin/main", src_dir=None, out=None):
            refs.append(ref)
            return Path(tempfile.mkdtemp(dir=self.tmp)), "cdeadbee:0123456789ab"
        with mock.patch.object(B, "build_lab", return_value=self.lab), \
                mock.patch.object(B, "build_src", side_effect=build_src), \
                mock.patch.object(B, "install_harness", return_value="h0"):
            with mock.patch.dict(os.environ, {"JH_SRC_REF": "0123456789abcdef"}):
                B.prepare(self.box, "cb81121")
            with mock.patch.dict(os.environ, {}, clear=False):
                os.environ.pop("JH_SRC_REF", None)
                B.prepare(self.box, "cb81121")
                B.prepare(self.box, "cb81121", "v1")
        self.assertEqual(refs, ["0123456789abcdef", "origin/main", "v1"])

    def test_prepare_never_writes_the_legacy_bundle(self):
        """prepare installs ~/jh/srcs/<content> and keeps READY.json's src (an older runner's ~/jh/src) as it was."""
        old = {"box": self.box.id, "ready": True, "lab_commit": "cb81121", "src": "c5baecb11:ba9cfaf5f62d",
               "imports_src": "c5baecb11:ba9cfaf5f62d", "imports": {}}
        fake, rsyncs = FakeBox({}, ready=old), []
        self._prepare(fake, rsyncs=rsyncs)
        r = fake.ready()
        self.assertEqual(r["src"], "c5baecb11:ba9cfaf5f62d")
        self.assertNotIn("imports_src", r)          # its imports are this bundle's: an older runner re-checks its own
        self.assertEqual(r["bundle"], "cdeadbee:0123456789ab")
        dests = [a[-1] for a in rsyncs]
        self.assertFalse([d for d in dests if d.endswith(":jh/src/")])
        self.assertTrue([d for d in dests if d.endswith(":jh/srcs/cdeadbee/")])
        check = next(s for s in fake.sent if "IMPORTS=" in s and "learning.eval.batch" in s)
        self.assertIn("$HOME/jh/srcs/cdeadbee:", check)

    def test_stale_or_unchecked_results_are_not_trusted(self):
        self.assertEqual(B.job_import_problem(B.bundle_ready(None), L3_JOB), "stale")
        self.assertEqual(B.job_import_problem(B.bundle_ready({"version": "c1:x", "imports": {}}), L3_JOB), "stale")
        rep = {"ready": True, "src": "cnew:1", "imports": {"floor.escalation": OK}}
        self.assertEqual(B.job_import_problem(rep, L3_JOB), "stale")              # READY.json from before the check
        self.assertEqual(B.job_import_problem({**rep, "imports_src": "cold:1"}, L3_JOB), "stale")   # an older bundle
        self.assertEqual(B.job_import_problem({**rep, "imports_src": None}, L3_JOB), "stale")       # check did not run
        self.assertIsNone(B.job_import_problem({**rep, "imports_src": "cnew:1"}, L3_JOB))
        self.assertEqual(B.job_import_problem({**rep, "imports_src": "cnew:1", "imports": {}}, L3_JOB),
                         "floor.escalation: not checked")
        self.assertIsNone(B.job_import_problem(rep, L2_JOB))                       # never asked for lineage 2

    def test_sync_installs_its_own_bundle_dir(self):
        """A bundle sync (the common path: boxes prepared earlier, then given the runner's bundle) installs it as
        ~/jh/srcs/<content>, imports floor/veil there and records the results in that dir; READY.json and the legacy
        ~/jh/src (an older runner's, e.g. lineage 2's) are never touched."""
        old = {"box": self.box.id, "ready": True, "lab_commit": "cb81121", "src": "cold0000:1", "imports_src": "cold0000:1",
               "imports": {**{m: OK for m in LAB_MODS}, "veil.core": OK, "floor.hook": OK}}
        fake, rsyncs = FakeBox({"floor.escalation": FAIL}, ready=old), []
        before = fake.ready()
        B.set_ssh_runner(fake.ssh)
        B.set_rsync_runner(lambda argv, timeout: rsyncs.append(argv) or 0)
        with mock.patch.object(B, "build_src", side_effect=self._src("cnew00000:fedcba987654")):
            self.assertEqual(B.sync_src(self.box), "cnew00000:fedcba987654")
        self.assertEqual(fake.ready(), before)
        self.assertTrue(rsyncs[-1][-1].endswith(":jh/srcs/cnew00000/"))
        self.assertIn("IMPORTS.json", rsyncs[-1])                                  # --delete keeps the record
        self.assertFalse([a for a in rsyncs if a[-1].endswith(":jh/src/")])
        rec = fake.bundle("cnew00000")
        self.assertEqual((rec["version"], rec["lab_commit"]), ("cnew00000:fedcba987654", "cb81121"))
        check = next(s for s in fake.sent if "IMPORTS=" in s)
        self.assertIn("jh/lab/cb81121", check)                                     # in the box's own lab env
        self.assertIn("$HOME/jh/srcs/cnew00000:", check)                           # at the bundle it installed
        self.assertNotIn("learning.eval.batch", check)                             # only the bundle's modules
        self.assertEqual(B.job_import_problem(B.bundle_ready(rec), L3_JOB), "floor.escalation: " + FAIL)
        self.assertIsNone(B.job_import_problem(B.bundle_ready(rec), L2_JOB))
        fake.imports = {}
        with mock.patch.object(B, "build_src", side_effect=self._src("cnew00001:fedcba987655")):
            B.sync_src(self.box)
        self.assertIsNone(B.job_import_problem(B.bundle_ready(fake.bundle("cnew00001")), L3_JOB))
        self.assertEqual(fake.bundle("cnew00000")["imports"]["floor.escalation"], FAIL)   # each bundle its own record


class InstallRace(unittest.TestCase):
    """Two jobs readying one box at once (a rehearsal's new and old arms) install a package once, never two rsyncs
    into the same dir at the same time (Nov 17: rsync rc 23 on the temp-file rename, the box sat out 5 min)."""

    def tearDown(self):
        B.set_ssh_runner(None)
        B.set_rsync_runner(None)

    def test_concurrent_installs_run_one_rsync(self):
        import threading
        import time
        tmp = Path(tempfile.mkdtemp())
        complete, active, peak, n_rsync = set(), [0], [0], [0]
        lock = threading.Lock()

        def ssh(box, remote, timeout, stdin):
            s = stdin or remote
            if remote.startswith("test -f "):
                return (0, "have\n", "") if remote.split()[2].rsplit("/", 1)[0] in complete else (1, "", "")
            if ".jh-complete" in s:
                complete.add(s.split("cd ", 1)[1].split(";", 1)[0].strip() if "cd " in s else
                             s.split(" > ")[-1].rsplit("/", 1)[0].strip())
            return 0, "ok\n", ""

        def rsync(argv, timeout):
            with lock:
                active[0] += 1
                n_rsync[0] += 1
                peak[0] = max(peak[0], active[0])
            time.sleep(0.2)
            with lock:
                active[0] -= 1
            return 0
        B.set_ssh_runner(ssh)
        B.set_rsync_runner(rsync)
        box = B.Box(id="i-0race", ip="10.9.9.8", name="jh-race-1")
        lib = tmp / "lib"
        (lib / "library").mkdir(parents=True)
        (lib / "library" / "r1.py").write_text("# r1\n")
        real_path = B.Path

        class StagePath:   # _install_harness stages under the fixed /data/jane-hegemon/stage/harness: here, under tmp
            def __call__(self, *a):
                p = real_path(*a)
                return tmp / "stage" / p.relative_to("/data/jane-hegemon/stage") \
                    if p.is_relative_to("/data/jane-hegemon/stage") else p

            def __getattr__(self, k):
                return getattr(real_path, k)
        with mock.patch.dict(os.environ, {"JH_STAGE_DIR": str(tmp / "stage"), "FLEET_DIR": str(tmp / "fleet")}), \
                mock.patch.object(B, "Path", StagePath()):
            for fn, arg in ((B.install_harness, None), (B.install_library, lib)):
                n_rsync[0], peak[0] = 0, 0
                ts = [threading.Thread(target=fn, args=(box, arg)) for _ in range(3)]
                for t in ts:
                    t.start()
                for t in ts:
                    t.join(timeout=30)
                self.assertEqual((n_rsync[0], peak[0]), (1, 1), fn.__name__)


class EnsureReady(unittest.TestCase):
    """stage.lanes BoxOps / stage.mjlanes MjBoxOps: the per-job check sits after the bundle check."""

    B0 = {"id": "i-1", "ip": "10.0.0.1", "name": "jh-1", "region": "us-east-2", "type": "g7e.4xlarge"}

    def probe(self, imports=None, srcs=None, **ready):
        rec = {"version": "cabcdef12:aaaa", "lab_commit": "cb81121",
               "imports": {"floor.escalation": FAIL} if imports is None else imports}
        return {"hydrated": True, "ready": {"ready": True, "lab_commit": "cb81121", "src": "cother000:bbbb", "gpu": "L40S",
                                           **ready}, "srcs": {"cabcdef12": rec} if srcs is None else srcs}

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
        self.assertEqual(self.run_ops(L3_JOB, self.probe(imports={})), (False, ["cabcdef12"]))   # unchecked: re-sync
        self.assertEqual(self.run_ops(L3_JOB, self.probe(imports={"floor.escalation": OK})), (True, []))
        self.assertEqual(self.run_ops(L2_JOB, self.probe(srcs={})), (False, ["cabcdef12"]))     # not installed yet

    def test_mujoco(self):
        from stage import mjlanes as M
        sha = "4ef1f048297e1a88fb822ae4eee624bf374ff874404518f6aa472d80989596dc"
        b = {**self.B0, "id": "i-c1", "type": "c7i.8xlarge"}

        def go(jb, srcs=None, **rec):
            ops = M.MjBoxOps(sha)
            prep = []
            r = {"version": "mabc:1:x", "lab_commit": "cb81121", "scene_sha256": sha, "render": "ok", "ready": True,
                 "imports": {"floor.escalation": FAIL}, **rec}
            # READY.json is the box's (another runner's last prepare: its bundle, never this runner's concern)
            pr = {"ready": {"kind": "mujoco", "ready": True, "lab_commit": "cb81121", "scene_sha256": sha, "bundle": "mzzz:2"},
                  "srcs": {"mabc": r} if srcs is None else srcs}
            with mock.patch.object(M, "want_src", return_value="mabc"), \
                    mock.patch.object(B, "install_harness", return_value="h"), \
                    mock.patch.object(ops, "_prepare_bg", side_effect=lambda box, commit: prep.append(commit)), \
                    mock.patch.object(L, "log"):
                return ops.ensure_ready(b, jb, pr), prep

        self.assertEqual(go(L2_JOB), (True, []))
        self.assertEqual(go(L3_JOB), (False, []))
        self.assertEqual(go(L3_JOB, imports={}), (False, ["cb81121"]))                 # unchecked: prepare again
        self.assertEqual(go(L3_JOB, imports={"floor.escalation": OK}), (True, []))
        self.assertEqual(go(L2_JOB, srcs={}), (False, ["cb81121"]))                    # its bundle not on the box
        self.assertEqual(go(L2_JOB, ready=False), (False, ["cb81121"]))                # its bundle failed its check
        self.assertEqual(go(L2_JOB, scene_sha256="0" * 64), (False, ["cb81121"]))      # another scene
        self.assertIn("floor.escalation", M.CHECK_MODS)

    def test_the_lineage3_exam_makes_the_job_need_it(self):
        """stage/round.py's exam_hooks is what puts floor.escalation in a job's cells (lineage-2 exam: never)."""
        from stage import round as R
        repo = Path(__file__).resolve().parents[2]
        specs = [{"seed": 960000, "hooks": ["floor.hook:make_hook"]}]
        l2 = WH.exam(2)
        self.assertEqual(B.job_mods({"cells": R.exam_hooks(l2, specs)}), [])
        l3 = {**l2, "escalation_triggers": ["repeat_family"]}
        self.assertEqual(B.job_mods({"cells": R.exam_hooks(l3, specs)}), ["floor.escalation"])


if __name__ == "__main__":
    unittest.main()
