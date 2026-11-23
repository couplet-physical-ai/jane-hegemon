"""scripts/era2_cpu.py: accounting, refusal over capacity, command quoting, the path refusal (ssh/rsync faked)."""
import importlib.util
import json
import os
import shlex
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

HERE = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("era2_cpu", HERE / "era2_cpu.py")
C = importlib.util.module_from_spec(spec)
sys.modules["era2_cpu"] = C
spec.loader.exec_module(C)

WT = "/data/jane-hegemon/wt/era2-x"
BOX = {"id": "i-0cpu", "ip": "10.0.0.9", "campaign": "jh-era2-cpu", "state": "running", "type": "c7a.16xlarge",
       "region": "us-east-1", "capacity": {"vcpu": 64}}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = Path(self.tmp.name)
        (d / "fleet").mkdir()
        (d / "fleet" / "status.json").write_text(json.dumps({"ts": 1, "boxes": [BOX, {**BOX, "id": "i-g", "campaign":
                                                                                         "jh-l1", "type": "g7.8xlarge"}]}))
        self.env = mock.patch.dict(os.environ, {"ERA2_DIR": str(d / "era2"), "FLEET_DIR": str(d / "fleet")})
        self.env.start()
        self.ssh = mock.patch.object(C, "ssh_base", lambda box: ["ssh", "-o", "BatchMode=yes"])
        self.ssh.start()

    def tearDown(self):
        self.ssh.stop()
        self.env.stop()
        self.tmp.cleanup()


class Accounting(Base):
    def test_books_and_refuses_over_capacity(self):
        pid = os.getpid()
        with C.locked() as data:
            for i in range(4):
                C.book(data, BOX, f"w{i}", 16, ["true"], [], pid)
        with C.locked() as data:
            self.assertEqual(sum(r["cores"] for r in data["runs"]), 64)
            with self.assertRaises(C.Refused) as e:
                C.book(data, BOX, "w5", 1, ["true"], [], pid)
            self.assertIn("would pass it", str(e.exception))

    def test_dead_runs_are_dropped(self):
        with C.locked() as data:
            C.book(data, BOX, "w", 16, ["true"], [], 999999999)        # no such pid: dropped on the next call
        with C.locked() as data:
            self.assertEqual(data["runs"], [])

    def test_cores_bounds(self):
        with C.locked() as data:
            for n in (0, 17):
                with self.assertRaises(C.Refused):
                    C.book(data, BOX, "w", n, ["true"], [], os.getpid())

    def test_never_into_another_workers_dir(self):
        with C.locked() as data:
            C.book(data, BOX, "era2-a", 2, ["true"], ["/data/jane-hegemon/scratch/era2-a"], os.getpid())
        with C.locked() as data:
            with self.assertRaises(C.Refused) as e:
                C.book(data, BOX, "era2-b", 2, ["true"], ["/data/jane-hegemon/scratch/era2-a"], os.getpid())
            self.assertIn("belongs to era2-a", str(e.exception))

    def test_only_cpu_campaign_boxes(self):
        with self.assertRaises(C.Refused):
            C.find_box("i-g")
        self.assertEqual(C.find_box(None)["id"], "i-0cpu")


class Quoting(unittest.TestCase):
    def test_argv_survives_two_shells(self):
        cmd = ["python3", "sweep.py", "0.4,0.1,0;0.45,-0.05,30", "it's $HOME `x`", "a b"]
        line = C.remote_command(cmd, "/data/jane-hegemon/wt/era2-x", 8, "era2cpu-era2-x-1", 600)
        outer = shlex.split(line)                                # what the box's login shell hands systemd-run
        self.assertEqual(outer[:3], ["sudo", "systemd-run", "--quiet"])
        self.assertIn("CPUQuota=800%", outer)
        self.assertIn("MemoryMax=16G", outer)
        self.assertIn("OMP_NUM_THREADS=8", outer)
        inner = outer[-1]
        self.assertEqual(outer[-3:-1], ["bash", "-c"])
        self.assertEqual(shlex.split(inner)[-(5 + len(cmd)):], ["&&", "cd", "/data/jane-hegemon/wt/era2-x", "&&", "exec", *cmd])
        self.assertIn('echo $$ > "$HOME/.jane-hegemon/jobs/era2cpu-era2-x-1.pid"', inner)   # idle sweep: our job

    def test_unit_name_is_safe(self):
        self.assertEqual(C.unit_name("era2 f3/x", "1"), "era2cpu-era2_f3_x-1")


class Paths(unittest.TestCase):
    def ok(self, p):
        return C.refuse_reason(p, WT, "era2-x") is None

    def test_allowed(self):
        for p in (WT + "/tasks/T985", "/data/jane-hegemon/sealed/ft-validate/_multi/reach_chain.py",
                  "/data/jane-hegemon/scratch/era2-x/out", "/data/jane-hegemon/lab/eb78b70",
                  "/data/jane-hegemon/cache/ft-assets/x"):
            self.assertTrue(self.ok(p), p)

    def test_refused(self):
        for p in ("/data/jane-hegemon/sealed/ft-validate/T981/20261123T2000Z",
                  "/data/jane-hegemon/sealed/ft-validate/P4a-control", "/data/jane-hegemon/sealed/agent-widen/harness",
                  "/data/jane-hegemon/vault-sealed/ft-validate", "/data/jane-hegemon/runs/lineage-8",
                  WT + "/pack/exams/lineage-8.json", WT + "/runs/x", "/data/jane-film/a",
                  "/data/jane-hegemon/wt/era2-other/tasks", os.path.expanduser("~/src/jane-hegemon/tasks"),
                  WT + "/.env", WT + "/keys/box.pem", os.path.expanduser("~/.aws/config"), "/etc/passwd"):
            self.assertFalse(self.ok(p), p)

    def test_tracked_files_drop_refused(self):
        listing = "\0".join(["tasks/T981/task.json", "pack/exams/lineage-8.json", "runs/a", "scripts/x.py",
                             "fleet/id_rsa", ""])
        self.assertEqual(C.tracked_files(WT, git=lambda args: listing), ["scripts/x.py", "tasks/T981/task.json"])

    def test_run_refuses_a_sealed_sync_before_any_ssh(self):
        calls = []
        a = SimpleNamespace(cmd=["--", "true"], worktree=WT, sync=["/data/jane-hegemon/sealed/ft-validate/T981"],
                            back=[], worker="era2-x", box=None, cores=8, no_tree=False, cwd=None, timeout=60)
        with mock.patch.object(C, "worktree_of", lambda a: WT):
            with self.assertRaises(C.Refused):
                C.cmd_run(a, call=lambda *x, **k: calls.append(x) or 0)
        self.assertEqual(calls, [])


class Run(Base):
    def test_run_syncs_runs_stops_scope_and_releases(self):
        calls = []
        popened = []

        class P:
            def __init__(self, argv, **kw):
                popened.append(argv)

            def wait(self, timeout=None):
                return 0

            def poll(self):
                return 0

        a = SimpleNamespace(cmd=["--", "python3", "-m", "unittest"], worktree=WT, sync=["tasks/T985"],
                            back=["tasks/T985/out"], worker="era2-x", box=None, cores=8, no_tree=False, cwd=WT,
                            timeout=60)
        with mock.patch.object(C, "worktree_of", lambda a: WT), \
                mock.patch.object(C, "tracked_files", lambda wt: ["scripts/a.py"]), \
                mock.patch("os.makedirs"):
            rc = C.cmd_run(a, call=lambda argv, timeout, **k: calls.append(argv) or 0, popen=P)
        self.assertEqual(rc, 0)
        flat = [" ".join(c) for c in calls]
        self.assertTrue(any(c.startswith("rsync -a --from0") for c in flat))
        self.assertFalse(any("--delete" in c for c in flat))
        self.assertTrue(any("systemctl stop era2cpu-era2-x-" in c for c in flat))
        self.assertTrue(any(c.startswith("rsync -a -e") and "tasks/T985/out" in c for c in flat))
        self.assertIn("CPUQuota=800%", popened[0][-1])
        with C.locked() as data:
            self.assertEqual(data["runs"], [])
            self.assertEqual(data["owners"], {WT: "era2-x"})


if __name__ == "__main__":
    unittest.main()
