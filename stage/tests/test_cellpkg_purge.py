"""D108 rule 7: `python -m stage purge-packages` (stage/cellpkg.py PURGE_SH) on a box layout in a temporary HOME.

It removes every bundle dir that holds task packages and no live lane names (a runner that needs one re-syncs it),
the legacy ~/jh/src's packages, dead lanes' cells and episode-stage dirs, and dead lanes' run dirs older than the age;
it never touches what a live lane uses; --dry-run only lists. And `scan-packages`' verdict (cellpkg.outside).
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

from stage import cellpkg as CP


class Purge(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="jh-purge-"))
        h = self.home
        self.procs = []

        def pkg(d):
            (h / d).mkdir(parents=True)
            (h / d / "task.json").write_text("{}")
        pkg("jh/srcs/cLive/tasks/T001")             # the bundle a live lane names in its lane.sh
        pkg("jh/srcs/cOld/tasks/T002")              # an old bundle (e.g. a final's, with a released held-out package)
        pkg("jh/srcs/cProc/tasks/T006")             # a bundle a running process (not a lane) works in
        pkg("jh/srcs/cKeep/tasks/T007")             # --keep
        pkg("jh/srcs/cNew/tasks/T008")              # being installed: no IMPORTS.json yet, young
        for c in ("cLive", "cOld", "cProc", "cKeep"):
            (h / f"jh/srcs/{c}/IMPORTS.json").write_text("{}")
        (h / "jh/srcs/cKit/tasks/kit").mkdir(parents=True)   # a per_cell bundle: no package, never touched
        pkg("jh/src/tasks/T003")                    # the legacy bundle, no live lane
        pkg("jh/cells/live-001/tasks/T001")
        pkg("jh/cells/dead-001/tasks/T004")
        pkg("jh/cells/resv-001/tasks/T005")         # reserved in the runner's ledger (launching: no pid yet)
        for n in ("live-001", "dead-001", "resv-001"):
            (h / f"jh/lab/b069f37/learning/eval/_gen/{n}/nominal").mkdir(parents=True)
        for n in ("live-001", "dead-001", "recent-001"):
            (h / f"jh/runs/job/{n}/T001/nominal/scripted/s1").mkdir(parents=True)
        (h / "jh/runs/jh-active/jh-active-003/T001").mkdir(parents=True)   # an active job's lane, finished
        (h / "jh/runs/job/live-001/lane.sh").write_text("export PYTHONPATH=$HOME/jh/lab/b069f37:$HOME/jh/srcs/cLive:$HOME/jh/libs\n")
        live = subprocess.Popen(["sleep", "60"])
        self.procs.append(live)
        self.procs.append(subprocess.Popen(["sleep", "60"], cwd=str(h / "jh/srcs/cProc")))
        (h / "jane-lanes/live-001").mkdir(parents=True)
        (h / "jane-lanes/live-001/pid").write_text(f"{live.pid}\n")
        (h / "jane-lanes/dead-001").mkdir(parents=True)
        (h / "jane-lanes/dead-001/pid").write_text("999999\n")
        old = time.time() - 10 * 3600
        for d in ("jh/runs/job/dead-001", "jh/runs/jh-active/jh-active-003", "jh/cells/dead-001",
                  "jh/lab/b069f37/learning/eval/_gen/dead-001", "jh/lab/b069f37/learning/eval/_gen/resv-001",
                  "jh/cells/resv-001"):
            os.utime(h / d, (old, old))

    def tearDown(self):
        for p in self.procs:
            p.kill()
            p.wait()
        shutil.rmtree(self.home, ignore_errors=True)

    def run_purge(self, dry: bool, **kw) -> dict:
        params = {"dry": dry, "runs_age_h": 6.0, "keep_lanes": ["resv-001"], "keep_slugs": ["jh-active"],
                  "keep_bundles": ["cKeep"], "prep_grace_min": 30, **kw}
        r = subprocess.run(["timeout", "120", "bash", "-c", CP.purge_script(params)], capture_output=True, text=True,
                           env={"HOME": str(self.home), "PATH": os.environ.get("PATH", "/usr/bin:/bin")})
        self.assertEqual(r.returncode, 0, r.stderr)
        line = [x for x in r.stdout.splitlines() if x.startswith("JHPURGE ")][0]
        return json.loads(line[len("JHPURGE "):])

    def tree(self) -> list[str]:
        return sorted(str(p.relative_to(self.home)) for p in self.home.rglob("task.json"))

    def gone(self, rep) -> set:
        return {x["path"] for x in rep["lines"] if x["do"] in ("WOULD", "REMOVED")}

    def test_dry_run_only_lists(self):
        before = self.tree()
        rep = self.run_purge(True)
        self.assertEqual(self.tree(), before)
        self.assertEqual({x["do"] for x in rep["lines"]} - {"KEPT"}, {"WOULD"})
        self.assertEqual(self.gone(rep), {"jh/srcs/cOld", "jh/src/tasks/T003", "jh/cells/dead-001",
                                          "jh/lab/b069f37/learning/eval/_gen/dead-001", "jh/runs/job/dead-001"})

    def test_purge(self):
        rep = self.run_purge(False)
        h = self.home
        self.assertEqual(self.tree(), ["jh/cells/live-001/tasks/T001/task.json", "jh/cells/resv-001/tasks/T005/task.json",
                                       "jh/srcs/cKeep/tasks/T007/task.json", "jh/srcs/cLive/tasks/T001/task.json",
                                       "jh/srcs/cNew/tasks/T008/task.json", "jh/srcs/cProc/tasks/T006/task.json"])
        why = {x["path"]: x.get("why") for x in rep["lines"] if x["do"] == "KEPT"}
        self.assertIn("live lane", why["jh/srcs/cLive"])
        self.assertIn("process", why["jh/srcs/cProc"])
        self.assertEqual(why["jh/srcs/cKeep"], "--keep")
        self.assertIn("being installed", why["jh/srcs/cNew"])
        self.assertFalse((h / "jh/srcs/cOld").exists())         # the whole dir (IMPORTS.json too): a runner re-syncs
        self.assertTrue((h / "jh/srcs/cKit/tasks/kit").is_dir())
        self.assertFalse((h / "jh/lab/b069f37/learning/eval/_gen/dead-001").exists())
        for d in ("jh/lab/b069f37/learning/eval/_gen/live-001", "jh/lab/b069f37/learning/eval/_gen/resv-001",
                  "jh/runs/job/recent-001", "jh/runs/job/live-001", "jh/runs/jh-active/jh-active-003"):
            self.assertTrue((h / d).exists(), d)
        self.assertFalse((h / "jh/runs/job/dead-001").exists())
        again = self.run_purge(False)                            # idempotent
        self.assertEqual(self.gone(again), set())

    def test_mid_prepare_box_is_left_alone(self):
        self.procs.append(subprocess.Popen(["bash", "-c", "exec -a 'rsync --server -logDtpre.iLsfxCIvu . jh/srcs/cX/' sleep 60"]))
        time.sleep(0.3)
        before = self.tree()
        rep = self.run_purge(False)
        self.assertTrue(rep["busy"])
        self.assertEqual(rep["lines"], [])
        self.assertEqual(self.tree(), before)

    def test_legacy_src_kept_when_a_live_lane_uses_it(self):
        (self.home / "jh/runs/job/live-001/lane.sh").write_text("export PYTHONPATH=$HOME/jh/lab/x:$HOME/jh/src:$HOME/jh/libs\n")
        rep = self.run_purge(False)
        self.assertTrue((self.home / "jh/src/tasks/T003/task.json").exists())
        self.assertFalse((self.home / "jh/srcs/cLive").exists())   # no live lane names it now
        self.assertIn("jh/src", {x["path"] for x in rep["lines"] if x["do"] == "KEPT"})

    def test_mask(self):
        self.assertEqual(CP.mask(["T001", "T002", "T003"], {"T001"}), "T001 +2 not public")
        self.assertEqual(CP.mask([], set()), "")


class Outside(unittest.TestCase):
    def test_outside(self):
        rep = {"live": {"l1": {"own": ["T001"]}},
               "packages": ["jh/cells/l1/tasks/T001", "jh/cells/l1/tasks/T002", "jh/cells/l2/tasks/T001",
                            "jh/srcs/c1/tasks/T001", "jh/src/tasks/T009", "f1ft-phys/tasks/kit/tests/fixture/T999"]}
        self.assertEqual(CP.outside(rep), ["jh/cells/l1/tasks/T002", "jh/cells/l2/tasks/T001", "jh/srcs/c1/tasks/T001",
                                           "jh/src/tasks/T009", "f1ft-phys/tasks/kit/tests/fixture/T999"])

    def test_scan_script_runs(self):
        home = Path(tempfile.mkdtemp(prefix="jh-scan-"))
        try:
            (home / "jh/srcs/c1/tasks/T001").mkdir(parents=True)
            (home / "jh/srcs/c1/tasks/T001/task.json").write_text("{}")
            (home / "jh/runs/j/old-001/T005").mkdir(parents=True)
            r = subprocess.run(["timeout", "60", "python3", "-c", CP.SCAN_PY], capture_output=True, text=True,
                               env={"HOME": str(home), "PATH": os.environ.get("PATH", "/usr/bin:/bin")})
            rep = json.loads(r.stdout.split("CELLSCAN ", 1)[1])
            self.assertEqual(rep["packages"], ["jh/srcs/c1/tasks/T001"])
            self.assertEqual(rep["runs"], {"j/old-001": {"live": False, "tids": ["T005"]}})
        finally:
            shutil.rmtree(home, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()


class Sealed(unittest.TestCase):
    """D108 rule 12: the sealed purge removes every dir / file a sealed task names (packages in any bundle, episode and
    lane run dirs, episode stages), never another task's, reports text mentions without removing them, refuses a lane
    box where a live process uses one, and --verify finds what is left."""

    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="jh-sealed-"))
        h = self.home
        self.procs = []
        for c, t in (("cA", "T901"), ("cA", "T902"), ("cB", "T901")):
            (h / f"jh/srcs/{c}/tasks/{t}/isaac").mkdir(parents=True)
            (h / f"jh/srcs/{c}/tasks/{t}/task.json").write_text("{}")
        (h / "jh/srcs/cA/tasks/kit").mkdir(parents=True)
        (h / "jh/srcs/cA/tasks/kit/notes.md").write_text("authored like T901\n")      # a mention: reported only
        (h / "jh/runs/job/lane-001/T901/nominal/scripted/s1").mkdir(parents=True)
        (h / "jh/runs/job/lane-001/plan.json").write_text('{"episodes": [{"task": "T901"}]}')
        (h / "jh/runs/job/lane-003/T902").mkdir(parents=True)
        (h / "jh/runs/job/lane-003/plan.json").write_text('{"episodes": [{"task": "T902"}]}')
        (h / "jh/lab/b069f37/learning/eval/_gen/lane-002/nominal").mkdir(parents=True)
        (h / "jh/lab/b069f37/learning/eval/_gen/lane-002/nominal/stage.usda").write_text("@/x/tasks/T901/isaac/setting.usda@")
        (h / "jh/lab/b069f37/robots").mkdir(parents=True)
        (h / "jh/lab/b069f37/robots/T901.txt").write_text("lab tree file")               # the lab tree is never walked
        (h / "jh/jane-smoke/x/out/T901-nominal-reg-s960000").mkdir(parents=True)
        (h / "jh/jane-smoke/x/out/T902-nominal-reg-s960000").mkdir(parents=True)

    def tearDown(self):
        for p in self.procs:
            p.kill()
            p.wait()
        shutil.rmtree(self.home, ignore_errors=True)

    def run_sealed(self, verify: bool, lane_box: bool = False) -> dict:
        params = {"tids": ["T901"], "verify": verify, "lane_box": lane_box, "extra_roots": []}
        r = subprocess.run(["timeout", "120", "bash", "-c", CP.sealed_script(params)], capture_output=True, text=True,
                           env={"HOME": str(self.home), "PATH": os.environ.get("PATH", "/usr/bin:/bin")})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("T901", " ".join(CP.sealed_script(params).split("PARAMS = ")[0:1]))   # never on a command line
        return json.loads([x for x in r.stdout.splitlines() if x.startswith("JHSEALED ")][0][len("JHSEALED "):])

    def test_verify_purge_verify(self):
        rep = self.run_sealed(True)
        found = {h["path"]: h["kind"] for h in rep["hits"]}
        self.assertEqual(found, {"jh/srcs/cA/tasks/T901": "package", "jh/srcs/cB/tasks/T901": "package",
                                 "jh/runs/job/lane-001": "dir", "jh/lab/b069f37/learning/eval/_gen/lane-002": "text",
                                 "jh/jane-smoke/x/out/T901-nominal-reg-s960000": "dir"})
        self.assertEqual(rep["mentions"], {"jh/srcs": 1})
        self.assertTrue((self.home / "jh/srcs/cA/tasks/T901").exists())     # verify removes nothing
        rep = self.run_sealed(False)
        self.assertEqual({h["do"] for h in rep["hits"]}, {"REMOVED"})
        h = self.home
        for gone in ("jh/srcs/cA/tasks/T901", "jh/srcs/cB/tasks/T901", "jh/runs/job/lane-001",
                     "jh/lab/b069f37/learning/eval/_gen/lane-002", "jh/jane-smoke/x/out/T901-nominal-reg-s960000"):
            self.assertFalse((h / gone).exists(), gone)
        for kept in ("jh/srcs/cA/tasks/T902/task.json", "jh/srcs/cA/tasks/kit/notes.md", "jh/runs/job/lane-003/plan.json",
                     "jh/jane-smoke/x/out/T902-nominal-reg-s960000", "jh/lab/b069f37/robots/T901.txt"):
            self.assertTrue((h / kept).exists(), kept)
        self.assertEqual(self.run_sealed(True)["hits"], [])

    def test_authoring_box_removes_even_in_use(self):
        self.procs.append(subprocess.Popen(["sleep", "60"], cwd=str(self.home / "jh/srcs/cA")))
        time.sleep(0.2)
        rep = self.run_sealed(False)
        row = [x for x in rep["hits"] if x["path"] == "jh/srcs/cA/tasks/T901"][0]
        self.assertEqual(row["do"], "REMOVED")
        self.assertTrue(row["in_use_by"])
        self.assertTrue((self.home / "jh/srcs/cA/tasks/T902/task.json").exists())

    def test_lane_box_in_use_is_refused(self):
        self.procs.append(subprocess.Popen(["sleep", "60"], cwd=str(self.home / "jh/srcs/cA")))
        time.sleep(0.2)
        rep = self.run_sealed(False, lane_box=True)
        self.assertTrue(rep["refused"])
        self.assertEqual({h["do"] for h in rep["hits"]}, {"FOUND"})
        self.assertTrue((self.home / "jh/srcs/cA/tasks/T901/task.json").exists())

    def test_sealed_tids_from_file_and_exam(self):
        f = self.home / "ids.json"
        f.write_text('["T901", "T902"]')
        os.chmod(f, 0o644)
        with self.assertRaises(CP.CellPkgError):
            CP.sealed_tids(tids_file=str(f))
        os.chmod(f, 0o600)
        self.assertEqual(CP.sealed_tids(tids_file=str(f)), ["T901", "T902"])
        ids = CP.sealed_tids(exam_path=str(Path(CP.REPO) / "pack/exams/lineage-9.json"))
        self.assertEqual(len(ids), 4)          # lineage 9's held-out (never printed)


class DryRunEveryPath(unittest.TestCase):
    """Nov 25 13:33Z: `stage purge-packages --box <pool box> --sealed-of <exam> --authoring --dry-run` removed 15 sealed
    items for real (cli() sent every sealed run to sealed_cli without the dry flag). Every path through the command
    (plain, --authoring, --sealed-of, --tids-file, --sealed-all, --verify, and their mixes) must honour --dry-run.
    The box is a fake: its scripts run in a temporary HOME on this machine (never a real box)."""

    def setUp(self):
        from unittest import mock
        from stage import box as B
        self.home = Path(tempfile.mkdtemp(prefix="jh-dry-"))
        h = self.home
        for c, t in (("cA", "T901"), ("cA", "T902"), ("cB", "T901")):
            (h / f"jh/srcs/{c}/tasks/{t}").mkdir(parents=True)
            (h / f"jh/srcs/{c}/tasks/{t}/task.json").write_text("{}")
            (h / f"jh/srcs/{c}/IMPORTS.json").write_text("{}")
        (h / "jh/src/tasks/T903").mkdir(parents=True)
        (h / "jh/src/tasks/T903/task.json").write_text("{}")
        (h / "jh/runs/job/lane-001/T901").mkdir(parents=True)
        (h / "jh/runs/job/lane-001/plan.json").write_text('{"episodes": [{"task": "T901"}]}')
        old = time.time() - 10 * 3600
        for d in ("jh/srcs/cA", "jh/srcs/cB", "jh/runs/job/lane-001"):
            os.utime(h / d, (old, old))
        self.ids = h / "ids.txt"
        self.ids.write_text("T901\n")
        os.chmod(self.ids, 0o600)
        self.scripts = []
        env = {"HOME": str(h), "PATH": os.environ.get("PATH", "/usr/bin:/bin")}

        def fake_bash(box, script, timeout=60):
            self.scripts.append(script)
            r = subprocess.run(["timeout", "120", "bash", "-s"], input=script, capture_output=True, text=True, env=env)
            return r.returncode, r.stdout, r.stderr

        fake = B.Box(id="i-0fake0000000000000", ip="127.0.0.1", name="jh-jh-era2-pool-9",
                     extra={"campaign": "jh-era2-pool"})
        d = Path(tempfile.mkdtemp(prefix="jh-dry-state-"))
        self.state = d
        self.patches = [mock.patch.object(B, "bash", fake_bash), mock.patch.object(B, "resolve", lambda ident: fake),
                        mock.patch.object(CP, "ledger_keep", lambda box_id: ([], [])),
                        mock.patch.object(CP, "sealed_all", lambda exam=None: ["T901"]),
                        mock.patch.dict(os.environ, {"JH_STAGE_DIR": str(d), "ERA2_DIR": str(d)})]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        shutil.rmtree(self.home, ignore_errors=True)
        shutil.rmtree(self.state, ignore_errors=True)

    def files(self) -> list[str]:
        return sorted(str(p.relative_to(self.home)) for p in self.home.rglob("*"))

    def cli(self, *argv) -> tuple[int, str]:
        import argparse
        import contextlib
        import io
        ap = argparse.ArgumentParser()
        CP.add_args(ap, True)
        a = ap.parse_args(["--box", "i-0fake0000000000000", *argv])
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            rc = CP.run_args("purge", a)
        return rc, out.getvalue()

    def assert_dry(self, *argv):
        before = self.files()
        rc, out = self.cli(*argv, "--dry-run")
        self.assertEqual(self.files(), before, f"{argv} --dry-run removed something: {out}")
        self.assertTrue(self.scripts, "no script reached the (fake) box")
        return rc, out

    def test_sealed_of_authoring_dry_run_removes_nothing(self):   # the 13:33Z command
        exam = self.home / "exam.json"
        exam.write_text(json.dumps({"first_time": {"tasks": {"T901": {}}}}))
        rc, out = self.assert_dry("--sealed-of", str(exam), "--authoring")
        self.assertEqual(rc, 0, out)
        self.assertIn("would remove", out)
        self.assertNotIn("T901", out)                                  # ids never printed

    def test_sealed_of_dry_run_removes_nothing(self):
        exam = self.home / "exam.json"
        exam.write_text(json.dumps({"first_time": {"tasks": {"T901": {}}}}))
        self.assert_dry("--sealed-of", str(exam))

    def test_tids_file_dry_run_removes_nothing(self):
        rc, out = self.assert_dry("--tids-file", str(self.ids))
        self.assertIn("would remove", out)
        self.assert_dry("--tids-file", str(self.ids), "--authoring")

    def test_sealed_all_dry_run_removes_nothing(self):
        self.assert_dry("--sealed-all", "pack/exams/lineage-11.json")
        self.assert_dry("--sealed-all", "pack/exams/lineage-11.json", "--authoring")

    def test_verify_dry_run_removes_nothing(self):
        rc, _ = self.assert_dry("--tids-file", str(self.ids), "--verify")
        self.assertEqual(rc, 1)                                        # verify still reports what is left

    def test_plain_and_authoring_dry_run_remove_nothing(self):
        rc, out = self.assert_dry()
        self.assertIn("would remove", out)
        rc, out = self.assert_dry("--authoring")
        self.assertIn("would remove", out)

    def test_dry_flag_reaches_the_box_script(self):
        rc, out = self.cli("--tids-file", str(self.ids), "--dry-run")
        self.assertIn('"dry": true', self.scripts[-1])
        rc, out = self.cli("--tids-file", str(self.ids))                 # a real run still removes (the sealed set only)
        self.assertEqual(rc, 0, out)
        self.assertFalse((self.home / "jh/srcs/cA/tasks/T901").exists())
        self.assertFalse((self.home / "jh/srcs/cB/tasks/T901").exists())
        self.assertTrue((self.home / "jh/srcs/cA/tasks/T902/task.json").exists())

    def test_sealed_script_dry_lists_only(self):
        params = {"tids": ["T901"], "verify": False, "lane_box": False, "dry": True, "extra_roots": []}
        before = self.files()
        r = subprocess.run(["timeout", "120", "bash", "-c", CP.sealed_script(params)], capture_output=True, text=True,
                           env={"HOME": str(self.home), "PATH": os.environ.get("PATH", "/usr/bin:/bin")})
        rep = json.loads([x for x in r.stdout.splitlines() if x.startswith("JHSEALED ")][0][len("JHSEALED "):])
        self.assertEqual(self.files(), before)
        self.assertEqual({h["do"] for h in rep["hits"]}, {"WOULD"})


class FreezeHook(unittest.TestCase):
    def test_sealed_purge_patch_applies(self):
        """lineages/lineage-10/sealed-purge.patch (D108 rule 12's freeze hook; scripts/lineages.py is applied by hand at
        the boundary) still applies to this tree."""
        patch = Path(CP.REPO) / "lineages" / "lineage-10" / "sealed-purge.patch"
        if not patch.exists():
            self.skipTest("no patch in this tree")
        r = subprocess.run(["git", "-C", str(CP.REPO), "apply", "--check", str(patch)], capture_output=True, text=True,
                           timeout=60)
        # applied on main by era2-freeze-l10's P1 (3d86769, with more driver changes around it): the hook is there
        applied = "def sealed_purge(self, n: int, log: Path) -> int:" in (Path(CP.REPO) / "scripts/lineages.py").read_text()
        self.assertTrue(r.returncode == 0 or applied, r.stderr)
