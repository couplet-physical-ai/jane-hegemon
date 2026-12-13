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
from ci import withheld as WH


def no_history() -> str | None:
    """Why this checkout cannot answer sealed_tids from history (it reads every committed revision of an exam on
    origin/main), or None. CI's ci-dagger container has no .git at all; the devbox checkouts do."""
    try:
        r = subprocess.run(["git", "-C", str(CP.REPO), "rev-parse", "-q", "--verify", "origin/main^{commit}"],
                           capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError) as e:
        return f"needs git history (origin/main): git unavailable here ({type(e).__name__}); runs on the devbox"
    if r.returncode:
        return "needs git history (origin/main): this checkout has none (CI: ci-dagger never mounts .git); runs on the devbox"
    return None


class Purge(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="jh-purge-"))
        h = self.home
        self.procs = []

        def pkg(d):
            (h / d).mkdir(parents=True)
            (h / d / "task.json").write_text("{}")
        pkg("jh/srcs/cLive/tasks/T101")             # the bundle a live lane names in its lane.sh
        pkg("jh/srcs/cOld/tasks/T102")              # an old bundle (e.g. a final's, with a released held-out package)
        pkg("jh/srcs/cProc/tasks/T106")             # a bundle a running process (not a lane) works in
        pkg("jh/srcs/cKeep/tasks/T107")             # --keep
        pkg("jh/srcs/cNew/tasks/T108")              # being installed: no IMPORTS.json yet, young
        for c in ("cLive", "cOld", "cProc", "cKeep"):
            (h / f"jh/srcs/{c}/IMPORTS.json").write_text("{}")
        (h / "jh/srcs/cKit/tasks/kit").mkdir(parents=True)   # a per_cell bundle: no package, never touched
        pkg("jh/src/tasks/T103")                    # the legacy bundle, no live lane
        pkg("jh/cells/live-001/tasks/T101")
        pkg("jh/cells/dead-001/tasks/T104")
        pkg("jh/cells/resv-001/tasks/T105")         # reserved in the runner's ledger (launching: no pid yet)
        for n in ("live-001", "dead-001", "resv-001"):
            (h / f"jh/lab/b069f37/learning/eval/_gen/{n}/nominal").mkdir(parents=True)
        for n in ("live-001", "dead-001", "recent-001"):
            (h / f"jh/runs/job/{n}/T101/nominal/scripted/s1").mkdir(parents=True)
        (h / "jh/runs/jh-active/jh-active-003/T101").mkdir(parents=True)   # an active job's lane, finished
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
        self.assertEqual(self.gone(rep), {"jh/srcs/cOld", "jh/src/tasks/T103", "jh/cells/dead-001",
                                          "jh/lab/b069f37/learning/eval/_gen/dead-001", "jh/runs/job/dead-001"})

    def test_purge(self):
        rep = self.run_purge(False)
        h = self.home
        self.assertEqual(self.tree(), ["jh/cells/live-001/tasks/T101/task.json", "jh/cells/resv-001/tasks/T105/task.json",
                                       "jh/srcs/cKeep/tasks/T107/task.json", "jh/srcs/cLive/tasks/T101/task.json",
                                       "jh/srcs/cNew/tasks/T108/task.json", "jh/srcs/cProc/tasks/T106/task.json"])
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
        self.assertTrue((self.home / "jh/src/tasks/T103/task.json").exists())
        self.assertFalse((self.home / "jh/srcs/cLive").exists())   # no live lane names it now
        self.assertIn("jh/src", {x["path"] for x in rep["lines"] if x["do"] == "KEPT"})

    def test_per_run_stage_dirs(self):
        """physical-ai-lab world-l12-gen (jh-genstage): the batch writes _gen/<lane>/<run tag>/<cond>; the purge still
        judges and removes the whole _gen/<lane> and the scan names it."""
        h = self.home
        gen = h / "jh/lab/b069f37/learning/eval/_gen"
        for n in ("live-001", "dead-001"):
            (gen / n / "0123456789/nominal").mkdir(parents=True)
            (gen / n / "0123456789/nominal/ep_s1.usda").write_text("#usda 1.0\n")
        old = time.time() - 10 * 3600
        os.utime(gen / "dead-001", (old, old))
        rep = self.run_purge(False)
        self.assertIn("jh/lab/b069f37/learning/eval/_gen/dead-001", self.gone(rep))
        self.assertFalse((gen / "dead-001").exists())
        self.assertTrue((gen / "live-001/0123456789/nominal/ep_s1.usda").is_file())
        self.assertFalse(any("/0123456789" in x["path"] for x in rep["lines"]))
        r = subprocess.run(["timeout", "60", "python3", "-c", CP.SCAN_PY], capture_output=True, text=True,
                           env={"HOME": str(h), "PATH": os.environ.get("PATH", "/usr/bin:/bin")})
        scan = json.loads(r.stdout.split("CELLSCAN ", 1)[1])
        self.assertIn("jh/lab/b069f37/learning/eval/_gen/live-001", scan["gen"])
        self.assertFalse(any("0123456789" in g for g in scan["gen"]))

    def test_mask(self):
        self.assertEqual(CP.mask(["T101", "T102", "T103"], {"T101"}), "T101 +2 not public")
        self.assertEqual(CP.mask([], set()), "")


class Outside(unittest.TestCase):
    def test_outside(self):
        rep = {"live": {"l1": {"own": ["T101"]}},
               "packages": ["jh/cells/l1/tasks/T101", "jh/cells/l1/tasks/T102", "jh/cells/l2/tasks/T101",
                            "jh/srcs/c1/tasks/T101", "jh/src/tasks/T109", "f1ft-phys/tasks/kit/tests/fixture/T999"]}
        self.assertEqual(CP.outside(rep), ["jh/cells/l1/tasks/T102", "jh/cells/l2/tasks/T101", "jh/srcs/c1/tasks/T101",
                                           "jh/src/tasks/T109", "f1ft-phys/tasks/kit/tests/fixture/T999"])

    def test_scan_script_runs(self):
        home = Path(tempfile.mkdtemp(prefix="jh-scan-"))
        try:
            (home / "jh/srcs/c1/tasks/T101").mkdir(parents=True)
            (home / "jh/srcs/c1/tasks/T101/task.json").write_text("{}")
            (home / "jh/runs/j/old-001/T105").mkdir(parents=True)
            r = subprocess.run(["timeout", "60", "python3", "-c", CP.SCAN_PY], capture_output=True, text=True,
                               env={"HOME": str(home), "PATH": os.environ.get("PATH", "/usr/bin:/bin")})
            rep = json.loads(r.stdout.split("CELLSCAN ", 1)[1])
            self.assertEqual(rep["packages"], ["jh/srcs/c1/tasks/T101"])
            self.assertEqual(rep["runs"], {"j/old-001": {"live": False, "tids": ["T105"]}})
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

    def test_per_run_stage_dir_goes_as_its_lane(self):
        """world-l12-gen's _gen/<lane>/<run tag>/<cond>/ stage naming a sealed task: the unit is still _gen/<lane>."""
        d = self.home / "jh/lab/b069f37/learning/eval/_gen/lane-004/abcdef0123/nominal"
        d.mkdir(parents=True)
        (d / "ep_s1.usda").write_text("@/x/tasks/T901/isaac/setting.usda@")
        found = {h["path"]: h["kind"] for h in self.run_sealed(True)["hits"]}
        self.assertEqual(found.get("jh/lab/b069f37/learning/eval/_gen/lane-004"), "text")
        self.assertFalse(any("abcdef0123" in p for p in found))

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
        why = no_history()      # the tids-file half above ran everywhere; the exam half reads git history
        if why:
            self.skipTest(why)
        WH.require_withheld("pack/exams/lineage-9.json", "the lineage-9 exam")
        ids = CP.sealed_tids(exam_path=str(Path(CP.REPO) / "pack/exams/lineage-9.json"))
        self.assertEqual(len(ids), 4)          # lineage 9's held-out (never printed)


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
