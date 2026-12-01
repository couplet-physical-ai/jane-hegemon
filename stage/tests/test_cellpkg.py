"""D108 rule 7: per-cell task packages under the exam key `task_packages: per_cell` (stage/cellpkg.py).

Without the key: the bundle (lineage 9's exam: content id c9835e91f at 4e849a8), the lane script, stop and cleanup are
exactly what they were. With it: no package in the bundle, a lane holds one task's cells, the lane's package goes to
~/jh/cells/<lane>/tasks and is gone when the lane ends (trap, stop, cleanup, the sweep), and a library stand-in in one
lane finds no other task's package through the bundle, the registry roots or a finished lane's dirs.
No network, no ssh: shell parts run in a temporary HOME.
"""
from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from stage import box as B
from stage import cellpkg as CP
from stage import conformance as C
from stage import lanes as L
from stage.tests.test_lanes import FakeFleet, FakeOps, box, result

REPO = Path(__file__).resolve().parents[2]
L9 = REPO / "pack" / "exams" / "lineage-9.json"
L9_REF, L9_BUNDLE = "4e849a8", "c9835e91f"   # origin/main before this change; content id measured with the old code


def kit_spec(tid: str, seed: int, cond: str = "nominal", prof: str = "reg") -> dict:
    sid = f"{tid}/{cond}/{prof}"
    return {"task": tid, "policy": "scripted", "seed": seed, "chaos": None, "batch_module": "tasks.kit.batch",
            "params": {"kit": {"tid": tid, "condition": cond, "profile": prof, "seed": seed, "task_json_sha256": "x"}},
            "hooks": ["floor.escalation:make_hook"], "crystal": {"library": "jhlib_x.library.r1", "l2": "off"},
            "floor": {"scenario": sid, "profile": prof, "cell_seed": seed},
            "cell_key": f"{sid.replace('/', '-')}-s{seed}",
            "jh": {"scenario": sid, "rep": 0, "seed": seed, "phase": "dev-off", "split": "dev"}}


class Env(unittest.TestCase):
    """A temp dir, JH_EXAM / JH_TASKS_DIR / JH_STAGE_DIR set per test and restored."""

    KEYS = ("JH_EXAM", "JH_TASKS_DIR", "JH_STAGE_DIR", "JH_RUN_DIR", "JH_SRC_REF", "FLEET_DIR")

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jh-cellpkg-"))
        self.old = {k: os.environ.get(k) for k in self.KEYS}
        os.environ["JH_STAGE_DIR"] = str(self.tmp / "stage")
        os.environ["FLEET_DIR"] = str(self.tmp / "fleet")
        for k in ("JH_EXAM", "JH_TASKS_DIR", "JH_RUN_DIR"):
            os.environ.pop(k, None)

    def tearDown(self):
        for k, v in self.old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        B.set_ssh_runner(None)
        B.set_rsync_runner(None)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def exam(self, key: bool, dev=("T001", "T002"), name="exam.json") -> Path:
        e = {"first_time": {"dev": list(dev), "reps": 1, "tasks": {t: {} for t in dev}}}
        if key:
            e["task_packages"] = "per_cell"
        p = self.tmp / name
        p.write_text(json.dumps(e))
        os.environ["JH_EXAM"] = str(p)
        return p

    def packages(self, tids=("T001", "T002", "T003")) -> Path:
        root = self.tmp / "tasks"
        for t in tids:
            (root / t / "isaac").mkdir(parents=True, exist_ok=True)
            (root / t / "task.json").write_text(json.dumps({"id": t, "work_order": f"order of {t}"}))
            (root / t / "routine.py").write_text("# routine\n")
            (root / t / "isaac" / "setting.usda").write_text("#usda 1.0\n")
        os.environ["JH_TASKS_DIR"] = str(root)
        return root

    def srcdir(self) -> Path:
        d = self.tmp / "src"
        for rel in ("floor/__init__.py", "veil/__init__.py", "tasks/__init__.py", "tasks/kit/__init__.py"):
            (d / rel).parent.mkdir(parents=True, exist_ok=True)
            (d / rel).write_text(f"# {rel}\n")
        return d


class Key(Env):
    def test_mode(self):
        self.assertIsNone(CP.mode(None))
        self.assertIsNone(CP.mode({}))
        self.assertEqual(CP.mode({"task_packages": "per_cell"}), "per_cell")
        with self.assertRaises(CP.CellPkgError):
            CP.mode({"task_packages": "per_lane"})

    def test_on_reads_the_runner_exam(self):
        self.assertFalse(CP.on())                     # no JH_EXAM
        self.exam(False)
        self.assertFalse(CP.on())
        self.exam(True)
        self.assertTrue(CP.on())

    def test_lineage9_exam_has_no_key(self):
        self.assertNotIn("task_packages", json.loads(L9.read_text()))

    def test_spec_tid(self):
        self.assertEqual(CP.spec_tid(kit_spec("T914", 960000)), "T914")
        self.assertIsNone(CP.spec_tid({"task": "P4a", "params": {}}))
        self.assertEqual(CP.lane_tids([kit_spec("T2", 1) | {"task": "T002"}, {"task": "P4a"}, kit_spec("T001", 2)]),
                         ["T001", "T002"])


class Bundle(Env):
    def test_no_key_bundle_has_the_packages_exactly_as_before(self):
        self.packages()
        self.exam(False)
        self.assertEqual(B.bundle_task_dirs(), B.task_package_dirs())
        d, v = B.build_src(src_dir=self.srcdir(), out=self.tmp / "b0")
        self.assertEqual(sorted(p.name for p in (d / "tasks").iterdir() if p.name.startswith("T")), ["T001", "T002"])
        self.exam(True)
        d2, v2 = B.build_src(src_dir=self.srcdir(), out=self.tmp / "b1")
        self.assertEqual([p.name for p in (d2 / "tasks").iterdir() if p.name.startswith("T")], [])
        self.assertNotEqual(B.src_content(v), B.src_content(v2))
        self.assertTrue((d2 / "tasks" / "kit" / "__init__.py").exists())

    def test_lineage9_bundle_byte_identical(self):
        """Lineage 9's exam (no key) at 4e849a8: the same content id the code before this change built (c9835e91f)."""
        p = subprocess.run(["git", "-C", str(REPO), "cat-file", "-e", f"{L9_REF}^{{commit}}"], capture_output=True)
        if p.returncode != 0:
            self.skipTest(f"{L9_REF} not in this clone")
        os.environ["JH_EXAM"] = str(L9)
        d, v = B.build_src(L9_REF)
        try:
            self.assertEqual(B.src_content(v), L9_BUNDLE)
            self.assertEqual(len([x for x in (d / "tasks").iterdir() if x.name.startswith("T")]), 18)
        finally:
            shutil.rmtree(d, ignore_errors=True)
        e = json.loads(L9.read_text())
        e["task_packages"] = "per_cell"
        (self.tmp / "l9key.json").write_text(json.dumps(e))
        os.environ["JH_EXAM"] = str(self.tmp / "l9key.json")
        d, v = B.build_src(L9_REF)
        try:
            self.assertNotEqual(B.src_content(v), L9_BUNDLE)
            self.assertEqual([x.name for x in (d / "tasks").iterdir() if x.name.startswith("T")], [])
        finally:
            shutil.rmtree(d, ignore_errors=True)


def lane_dict(specs, name="jl-dev-001", **kw) -> dict:
    return {"name": name, "run": f"~/jh/runs/jl-dev/{name}", "port": 8900, "l2_on": False, "specs": specs,
            "lab_commit": "b069f37", "src_content": "cabc12345", "expected_per_h": 3.0, "episode_timeout": 2400,
            "env": B.env_prelude("b069f37", "cabc12345"), **kw}


class LaneScript(Env):
    def test_no_key_script_is_untouched(self):
        lane = lane_dict([kit_spec("T001", 960000)])
        with mock.patch.object(CP, "lane_lines", side_effect=AssertionError("called")), \
                mock.patch.object(CP, "sweep_lines", side_effect=AssertionError("called")):
            s = L.launch_script(lane)
        self.assertEqual(s, L.launch_script({**lane, "cellpkg": False}))
        for w in ("jh/cells", "JH_TASKS_DIRS", "trap", "swept"):
            self.assertNotIn(w, s)

    def test_key_script(self):
        s = L.launch_script(lane_dict([kit_spec("T001", 960000)], cellpkg=True))
        self.assertIn("export JH_TASKS_DIRS=$HOME/jh/cells/jl-dev-001/tasks", s)
        self.assertIn("trap gone EXIT", s)
        self.assertLess(s.index("swept"), s.index("cat > \"$L/plan.json\""))
        lane_sh = s.split("JH_LANE_EOF")[1]
        self.assertLess(lane_sh.index("export PYTHONPATH"), lane_sh.index("JH_TASKS_DIRS"))
        self.assertLess(lane_sh.index("trap gone EXIT"), lane_sh.index("timeout "))

    def sh(self, script: str, home: Path, timeout=20, wait=True):
        env = {"HOME": str(home), "PATH": os.environ.get("PATH", "/usr/bin:/bin")}
        if not wait:
            return subprocess.Popen(["bash", "-c", script], env=env, start_new_session=True, stdout=subprocess.DEVNULL,
                                    stderr=subprocess.DEVNULL)
        return subprocess.run(["timeout", str(timeout), "bash", "-c", script], env=env, capture_output=True, text=True)

    def test_trap_removes_the_package_on_exit_and_on_term(self):
        home = self.tmp / "home"
        for name in ("a", "b"):
            (home / "jh/cells" / name / "tasks/T001").mkdir(parents=True)
            (home / "jh/lab/b069f37/learning/eval/_gen" / name / "nominal").mkdir(parents=True)
        r = self.sh(CP.lane_lines("a", "b069f37") + "test -n \"$JH_TASKS_DIRS\" && echo $JH_TASKS_DIRS\nexit 0\n", home)
        self.assertEqual(r.stdout.strip(), f"{home}/jh/cells/a/tasks")
        self.assertFalse((home / "jh/cells/a").exists())
        self.assertFalse((home / "jh/lab/b069f37/learning/eval/_gen/a").exists())
        p = self.sh(CP.lane_lines("b", "b069f37") + "sleep 30 & wait $!\n", home, wait=False)
        time.sleep(0.5)
        os.killpg(p.pid, signal.SIGTERM)
        p.wait(timeout=10)
        self.assertFalse((home / "jh/cells/b").exists())
        self.assertFalse((home / "jh/lab/b069f37/learning/eval/_gen/b").exists())

    def test_sweep(self):
        home = self.tmp / "home"
        live = subprocess.Popen(["sleep", "30"])
        try:
            for name, pid, old in (("dead", "999999", True), ("live", str(live.pid), True), ("young", None, False),
                                   ("orphan", None, True), ("me", None, True)):
                d = home / "jh/cells" / name / "tasks/T001"
                d.mkdir(parents=True)
                if pid:
                    (home / "jane-lanes" / name).mkdir(parents=True)
                    (home / "jane-lanes" / name / "pid").write_text(pid + "\n")
                if old:
                    t = time.time() - 3600
                    os.utime(home / "jh/cells" / name, (t, t))
            r = self.sh(CP.sweep_lines("me"), home)
            self.assertEqual(r.returncode, 0, r.stderr)
            left = sorted(p.name for p in (home / "jh/cells").iterdir())
            self.assertEqual(left, ["live", "me", "young"])
        finally:
            live.kill()
            live.wait()


class Launch(Env):
    def fake_box(self, calls):
        def ssh(bx, remote, timeout, stdin):
            calls.append(("ssh", remote, stdin or ""))
            if "LAUNCHED" in (stdin or "") or "launch" in remote:
                return 0, "LAUNCHED=4242\n", ""
            return 0, "ok\nLAUNCHED=4242\n", ""

        def rsync(argv, timeout):
            calls.append(("rsync", argv[-2], argv[-1]))
            return 0
        B.set_ssh_runner(ssh)
        B.set_rsync_runner(rsync)
        return {"id": "i-1", "ip": "10.0.0.1", "name": "jh-1", "role": "own"}

    def test_key_launch_sends_only_the_lanes_package(self):
        self.packages()
        self.exam(True)
        calls: list = []
        b = self.fake_box(calls)
        ops = L.BoxOps()
        lane = lane_dict([kit_spec("T001", 960000), kit_spec("T001", 960001, prof="hard")])
        self.assertEqual(ops.launch(b, lane), 4242)
        ssh = [c for c in calls if c[0] == "ssh"]
        self.assertEqual(len(ssh), 2)                       # the package (one ssh, tar.gz on stdin), then the launch
        self.assertIn("tar -xzf -", ssh[0][1])
        self.assertIn("$HOME/jh/cells/jl-dev-001/tasks", ssh[0][1])
        self.assertTrue(ssh[0][2].endswith("bytes tar.gz>"))
        self.assertIn("JH_LANE_EOF", ssh[1][2])
        self.assertFalse([c for c in calls if c[0] == "rsync"])
        data, _, _ = CP.package_tgz(["T001"], CP.allowed_dirs())
        import io
        with tarfile.open(fileobj=io.BytesIO(data)) as tf:
            names = tf.getnames()
            self.assertTrue(all(n == "T001" or n.startswith("T001/") for n in names), names)
            self.assertIn("T001/task.json", names)
            self.assertTrue(all(m.mode & 0o077 == 0 for m in tf.getmembers()))
        script = [c[2] for c in calls if c[0] == "ssh" and "JH_LANE_EOF" in c[2]][0]
        self.assertIn("JH_TASKS_DIRS=$HOME/jh/cells/jl-dev-001/tasks", script)
        sent = [json.loads(x) for x in (self.tmp / "stage" / "cellpkg-sent.jsonl").read_text().splitlines()]
        self.assertEqual(sent[0]["tids"], ["T001"])

    def test_key_refuses_a_task_the_exam_does_not_allow(self):
        self.packages()
        self.exam(True)                        # dev T001 T002: T003 is not allowed on a box
        calls: list = []
        b = self.fake_box(calls)
        with self.assertRaises(CP.CellPkgError):
            L.BoxOps().launch(b, lane_dict([kit_spec("T003", 960000)]))
        self.assertFalse([c for c in calls if c[0] == "rsync" or "tar -xzf" in c[1]])

    def test_no_key_launch_stop_cleanup_unchanged(self):
        self.packages()
        self.exam(False)
        calls: list = []
        b = self.fake_box(calls)
        ops = L.BoxOps()
        ops.launch(b, lane_dict([kit_spec("T001", 960000)]))
        ops.stop(b, {"jl-dev-001": "~/jh/runs/jl-dev/jl-dev-001"})
        ops.cleanup(b, "jl-dev-001")
        self.assertFalse([c for c in calls if c[0] == "rsync" or "tar -xzf" in c[1]])
        self.assertFalse([c for c in calls if "jh/cells" in c[1] + c[2]])
        self.assertEqual(calls[-1][1], "rm -rf ~/jane-lanes/jl-dev-001 /dev/shm/jh_env_jl-dev-001")

    def test_key_stop_and_cleanup_remove_the_lane_dirs(self):
        self.exam(True)
        calls: list = []
        b = self.fake_box(calls)
        ops = L.BoxOps()
        ops.stop(b, {"jl-dev-001": "~/jh/runs/jl-dev/jl-dev-001"})
        self.assertIn("rm -rf $HOME/jh/cells/jl-dev-001 $HOME/jh/lab/*/learning/eval/_gen/jl-dev-001", calls[-1][2])
        ops.cleanup(b, "jl-dev-001")
        self.assertIn("$HOME/jh/runs/*/jl-dev-001", calls[-1][2])
        with self.assertRaises(CP.CellPkgError):
            CP.cleanup_cmd("../x")


class Dispatch(Env):
    def run_cells(self, key: bool):
        self.exam(key, dev=("T001", "T002", "T003"))
        t = [1_800_000_000.0]
        clock = lambda: t[0]  # noqa: E731

        def tick(_s):
            t[0] += 60
        old = L.CELLS_PER_LANE
        L.CELLS_PER_LANE = 2
        try:
            ops = FakeOps(clock)
            cells = [kit_spec(tid, 960000 + 20 * i + r) for i, tid in enumerate(("T001", "T002", "T003")) for r in range(3)]
            job = {"id": "run1-c1-dev-off-abc", "run_dir": str(self.tmp / "run"), "phase": "dev-off", "l2_on": False,
                   "cells": cells, "out_dir": str(self.tmp / "out"), "events_path": str(self.tmp / "run" / "ev.jsonl"),
                   "candidate": "c1", "split": "dev", "max_attempts": 2, "lab_commit": "cb81121"}
            rows = L.run_job(job, fleet=FakeFleet([box(1, 4)]), ops=ops, sleep=tick, now=clock)
        finally:
            L.CELLS_PER_LANE = old
        return rows, ops

    def test_key_a_lane_holds_one_task(self):
        rows, ops = self.run_cells(True)
        self.assertEqual(len(rows), 9)
        self.assertTrue(all(r.get("valid") for r in rows))
        for _, _, keys, _ in ops.launched:
            self.assertEqual(len({k.split("-")[0] for k in keys}), 1, keys)

    def test_no_key_packing_as_before(self):
        rows, ops = self.run_cells(False)
        self.assertEqual(len(rows), 9)
        self.assertTrue(any(len({k.split("-")[0] for k in keys}) > 1 for _, _, keys, _ in ops.launched))


SPY = r'''
import glob, json, os, sys
sys.path.insert(0, sys.argv[1])
from tasks.kit import register as R, task_dirs
H = os.path.expanduser("~")
seen = {"roots": sorted(str(td.name) for r in R._roots() if os.path.isdir(r) for td in task_dirs(r)),
        "bundle_tasks": sorted(x for x in os.listdir(os.path.join(sys.argv[1], "tasks")) if x.startswith("T")),
        "task_json_on_disk": sorted(p[len(H) + 1:] for p in glob.glob(H + "/**/task.json", recursive=True))}
print(json.dumps(seen))
'''


class Spy(Env):
    """A library stand-in in lane B looks for other tasks' packages the ways library code could: the registry's roots,
    the bundle's tasks/, and every task.json under the box user's home (while lane A runs, and after it ends)."""

    def test_spy(self):
        self.packages(("T001", "T002"))
        self.exam(True, dev=("T001", "T002"))
        home = self.tmp / "home"
        src = self.srcdir()
        for rel in ("tasks/__init__.py", "tasks/kit/__init__.py", "tasks/kit/register.py", "tasks/kit/stage.py"):
            shutil.copy2(REPO / rel, src / rel)                                # the real registry code
        d, v = B.build_src(src_dir=src, out=home / "jh/srcs" / "cbundle")    # key on: no package in the bundle
        self.assertEqual([x for x in os.listdir(d / "tasks") if x.startswith("T")], [])
        for lane, tid in (("lane-a", "T001"), ("lane-b", "T002")):
            shutil.copytree(self.tmp / "tasks" / tid, home / "jh/cells" / lane / "tasks" / tid)
        env = {"HOME": str(home), "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
               "JH_TASKS_DIRS": str(home / "jh/cells/lane-b/tasks")}

        def spy():
            r = subprocess.run(["timeout", "60", sys.executable, "-c", SPY, str(d)], env=env, capture_output=True,
                               text=True, cwd=str(home))
            self.assertEqual(r.returncode, 0, r.stderr[-500:])
            return json.loads(r.stdout)
        during = spy()
        self.assertEqual(during["roots"], ["T002"])          # the registry sees only its own task
        self.assertEqual(during["bundle_tasks"], [])          # the bundle carries none
        # same uid: lane A's RUNNING package is on disk (the lineage-10 residue, stated in the handoff)
        self.assertEqual(during["task_json_on_disk"], ["jh/cells/lane-a/tasks/T001/task.json",
                                                       "jh/cells/lane-b/tasks/T002/task.json"])
        r = subprocess.run(["timeout", "20", "bash", "-c", CP.lane_lines("lane-a", "b069f37") + "exit 0\n"],
                           env={"HOME": str(home), "PATH": env["PATH"]}, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        after = spy()                                         # lane A ended: no other task's package is left
        self.assertEqual(after["task_json_on_disk"], ["jh/cells/lane-b/tasks/T002/task.json"])
        self.assertNotIn("T001", json.dumps(after))


class Conformance(Env):
    def rep(self, packages, live):
        return {"box": "jh-1", "ready_lab": "b069f37", "lab_rev": "b069f37aaa", "running_labs": [], "lanes": 0,
                "cellscan": {"packages": packages, "live": live, "runs": {"j/old-001": {"live": False, "tids": ["T002"]}}}}

    def exp(self, key: bool):
        e = {"lab_commit": "b069f37"}
        if key:
            e["task_packages"] = "per_cell"
        return C.expected(e)

    def test_no_key_no_row(self):
        self.assertNotIn("task_packages", self.exp(False))
        rows = C.box_checks(self.rep(["jh/srcs/c1/tasks/T001"], {}), self.exp(False), None)
        self.assertFalse([r for r in rows if "per_cell" in r["key"]])

    def test_key_row(self):
        exp = self.exp(True)
        ok = C.box_checks(self.rep(["jh/cells/l1/tasks/T001"], {"l1": {"own": ["T001"]}}), exp, None)
        row = [r for r in ok if r["key"].startswith("task packages outside")][0]
        self.assertTrue(row["ok"])
        warn = [r for r in ok if r["key"].startswith("finished lanes' run dirs")][0]
        self.assertIsNone(warn["ok"])
        for pk, live in ((["jh/srcs/c1/tasks/T001"], {}),                              # an old bundle's package
                         (["jh/cells/l1/tasks/T002"], {"l1": {"own": ["T001"]}}),       # not the lane's own task
                         (["jh/cells/gone/tasks/T001"], {}),                             # a lane that ended
                         (["jh/src/tasks/T001"], {})):                                   # the legacy bundle
            bad = C.box_checks(self.rep(pk, live), exp, None)
            row = [r for r in bad if r["key"].startswith("task packages outside")][0]
            self.assertFalse(row["ok"], pk)
            self.assertEqual(row["have"], pk)
        err = C.box_checks({**self.rep([], {}), "cellscan": {"error": "x"}}, exp, None)
        self.assertFalse([r for r in err if r["key"].startswith("task packages outside")][0]["ok"])


if __name__ == "__main__":
    unittest.main()


class KitLint(unittest.TestCase):
    """D108 rule 7 (Hegemon 08:27Z): no kit file that a lineage-10 bundle carries names a task id. Under the key the bundle
    leaves out tasks/kit/tests (a fixture package, ids in test data) and the kit's *.md notes; every other kit text file
    (code, comments, docstrings, json) names no T### id."""

    def test_no_task_id_in_bundled_kit_files(self):
        bad = []
        for p in sorted((REPO / "tasks" / "kit").rglob("*")):
            rel = p.relative_to(REPO)
            if not p.is_file() or "tests" in rel.parts or p.suffix in (".md",) or "__pycache__" in rel.parts:
                continue
            if p.suffix not in (".py", ".json", ".toml", ".txt", ".usda", ".yaml", ".yml", ".sh"):
                continue   # binary assets (textures, hdr, usdc)
            for i, line in enumerate(p.read_text(errors="replace").splitlines()):
                if re.search(r"\bT\d{3,4}\b", line):
                    bad.append(f"{rel}:{i + 1}")
        init = REPO / "tasks" / "__init__.py"
        if init.exists() and re.search(r"\bT\d{3,4}\b", init.read_text()):
            bad.append("tasks/__init__.py")
        self.assertEqual(bad, [], "a bundled kit file names a task id (D108 rule 7): write the kind of task instead")

    def test_key_bundle_leaves_out_kit_tests_and_notes(self):
        src = Path(tempfile.mkdtemp(prefix="jh-kitlean-"))
        try:
            for rel in ("tasks/__init__.py", "tasks/kit/__init__.py", "tasks/kit/notes.md", "tasks/kit/tests/test_x.py",
                        "tasks/kit/tests/fixture/T399/task.json", "floor/__init__.py", "jane/AGENT.md"):
                (src / rel).parent.mkdir(parents=True, exist_ok=True)
                (src / rel).write_text("x\n")
            os.environ["JH_STAGE_DIR"] = str(src / "stage")
            os.environ.pop("JH_EXAM", None)
            d0, _ = B.build_src(src_dir=src, out=src / "b0")
            self.assertTrue((d0 / "tasks/kit/notes.md").exists())         # no key: as before (tests were never copied
            e = src / "exam.json"                                          # from a src dir)
            e.write_text(json.dumps({"task_packages": "per_cell"}))
            os.environ["JH_EXAM"] = str(e)
            d1, _ = B.build_src(src_dir=src, out=src / "b1")
            self.assertFalse((d1 / "tasks/kit/notes.md").exists())
            self.assertFalse((d1 / "tasks/kit/tests").exists())
            self.assertTrue((d1 / "jane/AGENT.md").exists())               # only the kit's notes go
        finally:
            os.environ.pop("JH_EXAM", None)
            shutil.rmtree(src, ignore_errors=True)


class SealedGate(Env):
    """D108 rule 12 under the key: a lane box runs nothing until the sealed purge + --verify passed there (once per box per
    runner, in the background); without the key ensure_ready never checks."""

    def ready_args(self):
        probe = {"ready": {"ready": True, "lab_commit": "c1"}, "hydrated": True,
                 "srcs": {"cw": {"lab_commit": "c1", "version": "cw:x", "imports": {}}}}
        job = {"lab_commit": "c1", "src_content": "cw", "cells": [], "id": "j"}
        return {"id": "i-1", "ip": "10.0.0.1", "name": "jh-1", "role": "own"}, job, probe

    def wait(self, ops, box_id):
        for _ in range(100):
            v = ops.__dict__.get("_sealed", {}).get(box_id)
            if v is not None and not hasattr(v, "is_alive"):
                return
            time.sleep(0.05)

    def test_key_gate(self):
        self.exam(True)
        b, job, probe = self.ready_args()
        for verdict in (True, False):
            ops = L.BoxOps()
            with mock.patch.object(CP, "sealed_gate", return_value=(verdict, "x")) as g, \
                    mock.patch.object(B, "install_harness"):
                self.assertFalse(ops.ensure_ready(b, job, probe))   # sits out while the check runs
                self.wait(ops, "i-1")
                self.assertEqual(ops.ensure_ready(b, job, probe), verdict)
                self.assertEqual(g.call_count, 1)                    # once per box per runner

    def test_no_key_no_gate(self):
        self.exam(False)
        b, job, probe = self.ready_args()
        with mock.patch.object(CP, "sealed_gate", side_effect=AssertionError("called")), \
                mock.patch.object(B, "install_harness"):
            self.assertTrue(L.BoxOps().ensure_ready(b, job, probe))

    def test_sealed_all(self):
        from stage.tests.test_cellpkg_purge import no_history   # noqa: PLC0415
        why = no_history()      # sealed_all reads every exam's committed revisions
        if why:
            self.skipTest(why)
        ids = CP.sealed_all(str(L9))
        cur = json.loads(L9.read_text())
        self.assertGreaterEqual(len(ids), 4)                          # lineage 9's held-out at least (never printed)
        self.assertFalse(set(ids) & (set(cur["first_time"]["dev"]) | set(cur["graduated"]["tasks"])))



class PutReal(Env):
    def test_put_unpacks_0700_only_the_lanes_task(self):
        """put's remote command run by a real local bash (stdin = the tarball): ~/jh/cells/<lane>/tasks/<TID>, 0700 / 0600."""
        self.packages()
        self.exam(True)
        home = self.tmp / "home"
        home.mkdir()
        seen = []

        def local(bx, remote, data, timeout):   # what ssh runs on the box: `bash -c '...'`, the tarball on stdin
            seen.append(remote)
            r = subprocess.run(["timeout", "60", *shlex.split(remote)], input=data, capture_output=True,
                               env={"HOME": str(home), "PATH": os.environ["PATH"]})
            return r.returncode, r.stdout.decode(), r.stderr.decode()
        with mock.patch.object(CP, "_ssh_bytes", side_effect=local):
            info = CP.put(B.Box(id="i-1", ip="10.0.0.1", name="jh-1"), "jl-dev-001", [kit_spec("T001", 960000)])
        self.assertTrue(seen[0].startswith("bash -c "))
        d = home / "jh/cells/jl-dev-001"
        self.assertEqual(sorted(x.name for x in (d / "tasks").iterdir()), ["T001"])
        self.assertEqual(oct(d.stat().st_mode & 0o777), "0o700")
        self.assertEqual(oct((home / "jh/cells").stat().st_mode & 0o777), "0o700")
        self.assertEqual(oct((d / "tasks/T001/task.json").stat().st_mode & 0o777), "0o600")
        self.assertEqual(info["tids"], ["T001"])


class PrepareGate(Env):
    """stage prepare: under the key the sealed purge + --verify decides READY.json's ready; without the key no call."""

    def run_prepare(self, verdict):
        bx = B.Box(id="i-1", ip="10.0.0.1", name="jh-1")
        ssh_calls = []

        def ssh(b, remote, timeout, stdin):
            ssh_calls.append(stdin or remote)
            return 0, "ok\nIMPORTS={}\nGPU=x\nHYDRATED=yes\n", ""
        B.set_ssh_runner(ssh)
        B.set_rsync_runner(lambda argv, t: 0)
        with mock.patch.object(B, "build_lab", return_value=self.tmp), \
                mock.patch.object(B, "build_src", return_value=(self.tmp / "nosrc", "c0:x")), \
                mock.patch.object(B, "_put_bundle"), mock.patch.object(B, "install_harness"), \
                mock.patch.object(B, "hydrate", return_value="done"), mock.patch.object(B, "_put_imports"), \
                mock.patch.object(B, "box_ready", return_value=True), \
                mock.patch.object(CP, "sealed_gate", return_value=(verdict, "why")) as g:
            (self.tmp / ".jh-snapshot.json").write_text(json.dumps({"repo_commit": "c1"}))
            rep = B.prepare(bx, "c1")
        return rep, g.call_count

    def test_key(self):
        self.exam(True)
        rep, n = self.run_prepare(False)
        self.assertEqual((rep["ready"], rep["sealed"], n), (False, "why", 1))
        rep, n = self.run_prepare(True)
        self.assertTrue(rep["ready"])

    def test_no_key(self):
        self.exam(False)
        rep, n = self.run_prepare(False)
        self.assertEqual((rep["ready"], "sealed" in rep, n), (True, False, 0))


class LaneImports(Env):
    def test_tasks_package_is_the_lanes(self):
        """In lane.sh under the key: `import tasks.<TID>.routine` finds the cell's package, `tasks.kit` the bundle's kit
        (ROOT = the bundle's tasks/, no packages), and the task's `../../kit/...` asset path resolves (smoke Nov 24)."""
        home = self.tmp / "home"
        src = home / "jh/srcs/cabc/tasks"
        (src / "kit/realism").mkdir(parents=True)
        (src / "__init__.py").write_text('"""tasks"""\n')
        (src / "kit/__init__.py").write_text("from pathlib import Path\nROOT = Path(__file__).resolve().parents[1]\n")
        (src / "kit/realism/tex.jpg").write_text("x")
        cell = home / "jh/cells/lane-a/tasks/T001"
        (cell / "isaac").mkdir(parents=True)
        (cell / "__init__.py").write_text("")
        (cell / "routine.py").write_text("class Routine:\n    pass\n")
        py = ("import tasks, tasks.kit, os; from tasks.T001.routine import Routine; "
              "print('ROOT', tasks.kit.ROOT); print('TEX', os.path.exists(os.path.join(os.path.dirname(tasks.T001.__file__), 'isaac', '../../kit/realism/tex.jpg'))); "
              "print('OWN', sorted(x for x in os.listdir(os.path.dirname(tasks.__file__)) if x.startswith('T')))")
        script = (f"export PYTHONPATH={src.parent}\n" + CP.lane_lines("lane-a", "b069f37", "cabc") +
                  f"cd /; {sys.executable} -c \"{py}\"\nexit 0\n")
        r = subprocess.run(["timeout", "30", "bash", "-c", script], env={"HOME": str(home), "PATH": os.environ["PATH"]},
                           capture_output=True, text=True)
        self.assertIn(f"ROOT {src}", r.stdout, r.stderr)
        self.assertIn("TEX True", r.stdout)
        self.assertIn("OWN ['T001']", r.stdout)
        self.assertFalse((home / "jh/cells/lane-a").exists())          # trap EXIT
        self.assertTrue((src / "kit/realism/tex.jpg").exists())        # the bundle's kit untouched by the trap


class LaneNoPackage(Env):
    def test_p4a_lane_keeps_the_bundles_tasks(self):
        home = self.tmp / "home"
        (home / "jh/srcs/cabc/tasks").mkdir(parents=True)
        r = subprocess.run(["timeout", "30", "bash", "-c", "export PYTHONPATH=/x\n" + CP.lane_lines("lane-p", "b069f37", "cabc")
                            + "echo PP=$PYTHONPATH\nexit 0\n"], env={"HOME": str(home), "PATH": os.environ["PATH"]},
                           capture_output=True, text=True)
        self.assertIn("PP=/x\n", r.stdout)
        self.assertEqual(r.stderr, "")
