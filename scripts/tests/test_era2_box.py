"""scripts/era2_box.py: Era-2 lane bookings (capacity, particle cap, ports, expiry, finals, per-worker cap, lab pin, run)."""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("era2_box", HERE.parent / "era2_box.py")
E = importlib.util.module_from_spec(spec)
spec.loader.exec_module(E)

US1, US2, POOL, NOTREADY, L1 = "i-us1", "i-us2", "i-pool", "i-down", "i-l1"
FINAL, SMALL, PBOX = "i-final", "i-small", "i-p5"


def status(ts):
    def box(i, camp, typ, region, lanes, state="running", ready=True):
        return {"id": i, "name": "jh-" + camp + "-1", "campaign": camp, "type": typ, "region": region, "lanes": lanes,
                "state": state, "ready": ready, "ip": "10.0.0.1", "tenants": []}
    return {"ts": ts, "boxes": [box(US1, "jh-era2-f3-known", "g7.8xlarge", "us-east-2", 6),
                                box(US2, "jh-era2-f1-ft", "g7.8xlarge", "us-east-1", 6),
                                box(POOL, "jh-era2-pool", "g6e.8xlarge", "ap-northeast-1", 8),
                                box(NOTREADY, "jh-era2-f1-known", "g7.8xlarge", "us-east-2", 6, "stopping", False),
                                box(L1, "jh-l1", "g7.8xlarge", "us-east-2", 6),
                                box(FINAL, "jh-era2-final", "g7.8xlarge", "us-east-1", 6),
                                box(SMALL, "jh-era2-pool", "g7e.2xlarge", "us-east-1", 2),
                                box(PBOX, "jh-era2-pprobe", "p5.4xlarge", "us-east-1", 4)]}


def git(d, *a):
    return subprocess.run(["timeout", "20", "git", "-C", str(d), *a], capture_output=True, text=True, check=True,
                          env={**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
                               "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}).stdout.strip()


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = Path(self.tmp.name)
        (d / "status.json").write_text(json.dumps(status(int(time.time()))))
        self.env = {"ERA2_DIR": str(d / "era2"), "ERA2_STATUS": str(d / "status.json"), "ERA2_NO_REFRESH": "1",
                    "ERA2_TIE_SHUTOFF": "0"}
        self.old = {k: os.environ.get(k) for k in [*self.env, "JH_LAB_SRC"]}
        os.environ.update(self.env)
        self.t = time.time()
        E.now = lambda: self.t

    def tearDown(self):
        E.now = time.time
        E._ssh_runner = None
        for k, v in self.old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self.tmp.cleanup()

    def run_cli(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            rc = E.main(list(argv))
        return rc, out.getvalue()

    def book(self, worker, box, lanes, *extra):
        return self.run_cli("book", "--worker", worker, "--box", box, "--lanes", str(lanes), *extra)


class Capacity(Base):
    def test_over_capacity_refused(self):
        self.assertEqual(self.book("a", US1, 4)[0], 0)
        rc, out = self.book("b", US1, 3)
        self.assertEqual(rc, 2)
        self.assertIn("2 of 6 slots free", out)
        self.assertIn("next booking ends", out)
        self.assertEqual(self.book("b", US1, 2)[0], 0)

    def test_particle_cap(self):
        self.assertEqual(self.book("a", POOL, 2, "--weight", "2")[0], 0)      # 4 of 8 slots, 2 particle lanes
        rc, out = self.book("b", POOL, 2, "--weight", "2")                    # 8 slots would fit, 4 particle lanes not
        self.assertEqual(rc, 2)
        self.assertIn("particle", out)
        self.assertEqual(self.book("b", POOL, 1, "--weight", "2")[0], 0)
        rc, out = self.book("c", POOL, 1)                                     # 6 + 1 = 7 <= 8
        self.assertEqual(rc, 0)
        self.assertEqual(self.book("d", POOL, 2)[0], 2)                       # 9 > 8

    def test_port_overlap_refused_and_auto(self):
        self.assertEqual(self.book("a", US1, 2, "--port0", "8810")[0], 0)
        rc, out = self.book("b", US1, 2, "--port0", "8811")
        self.assertEqual(rc, 2)
        self.assertIn("overlap", out)
        rc, out = self.book("b", US1, 2)
        self.assertEqual(rc, 0)
        self.assertIn("--port0 9000", out)
        rc, out = self.book("c", US1, 2)
        self.assertIn("--port0 9010", out)
        self.assertEqual(self.book("d", US2, 2, "--port0", "8810")[0], 0)     # another box: no clash

    def test_expiry_frees(self):
        self.assertEqual(self.book("a", US1, 4, "--minutes", "10")[0], 0)
        self.assertEqual(self.book("b", US1, 4)[0], 2)
        self.t += 11 * 60
        self.assertEqual(self.book("b", US1, 4)[0], 0)
        data = json.loads((Path(self.env["ERA2_DIR"]) / "bookings.json").read_text())
        self.assertEqual([b["worker"] for b in data["bookings"]], ["b"])

    def test_minutes_capped_and_extend(self):
        rc, out = self.book("a", US1, 1, "--minutes", "500")
        bid = out.split()[1].rstrip(":")
        data = json.loads((Path(self.env["ERA2_DIR"]) / "bookings.json").read_text())["bookings"][0]
        self.assertEqual(data["expiry"] - data["start"], 120 * 60)
        self.assertEqual(self.run_cli("extend", "--id", bid, "--minutes", "60")[0], 0)
        data = json.loads((Path(self.env["ERA2_DIR"]) / "bookings.json").read_text())["bookings"][0]
        self.assertEqual(data["expiry"] - data["start"], 120 * 60)

    def test_release(self):
        rc, out = self.book("a", US1, 6)
        self.assertEqual(self.book("b", US1, 1)[0], 2)
        self.assertEqual(self.run_cli("release", "--worker", "a", "--box", US1)[0], 0)
        self.assertEqual(self.book("b", US1, 1)[0], 0)


class Rules(Base):
    def test_final_box_takes_final_bookings_only(self):
        rc, out = self.book("a", FINAL, 2)
        self.assertEqual(rc, 2)
        self.assertIn("--final bookings only", out)
        self.assertEqual(self.book("a", FINAL, 4, "--final")[0], 0)

    def test_class_labels(self):
        st = status(int(time.time()))
        lab = {b["id"]: E.box_class(b) for b in st["boxes"]}
        self.assertEqual(lab[FINAL], "final only")
        self.assertEqual(lab[US1], "scoring class")
        self.assertEqual(lab[SMALL], "iteration only (not scoring class)")
        self.assertEqual(lab[POOL], "iteration only (not scoring class)")
        self.assertEqual(lab[PBOX], "physics-only, never a record")
        self.assertEqual(self.book("a", SMALL, 2, "--final")[0], 2)      # a US g7e.2xlarge is not scoring class

    def test_final_refused_on_pool_allowed_on_us(self):
        rc, out = self.book("a", POOL, 2, "--final")
        self.assertEqual(rc, 2)
        self.assertIn("scoring class", out)
        self.assertEqual(self.book("a", US1, 4, "--final")[0], 0)

    def test_final_names_nonfinal_blockers(self):
        self.assertEqual(self.book("x", US1, 3, "--purpose", "smoke")[0], 0)
        self.assertEqual(self.book("y", US1, 2)[0], 0)
        rc, out = self.book("f", US1, 4, "--final")
        self.assertEqual(rc, 2)
        self.assertIn("non-final bookings yield", out)
        self.assertIn("x ", out)
        self.assertIn("y ", out)

    def test_per_worker_cap(self):
        self.assertEqual(self.book("a", US1, 6)[0], 0)                        # alone on the box: may take all 6
        self.run_cli("release", "--worker", "a", "--box", US1)
        self.assertEqual(self.book("b", US1, 1)[0], 0)
        self.assertEqual(self.book("a", US1, 4)[0], 0)
        rc, out = self.book("a", US1, 1)
        self.assertEqual(rc, 2)
        self.assertIn("at most 4", out)

    def test_non_era2_unknown_notready_refused(self):
        rc, out = self.book("a", L1, 1)
        self.assertEqual(rc, 2)
        self.assertIn("not an Era-2 box", out)
        self.assertIn("unknown", self.book("a", "i-nope", 1)[1])
        self.assertIn("running + ready", self.book("a", NOTREADY, 1)[1])

    def test_list(self):
        self.book("a", US1, 2, "--purpose", "T932 smoke")
        rc, out = self.run_cli("list")
        self.assertEqual(rc, 0)
        self.assertIn("scoring class", out)
        self.assertIn("[pool]", out)
        self.assertIn("UNAVAILABLE", out)
        self.assertNotIn(L1, out)
        self.assertIn("booked 2  free 4", out)


class Lab(Base):
    def setUp(self):
        super().setUp()
        repo = Path(self.tmp.name) / "lab"
        repo.mkdir()
        git(repo, "init", "-q")
        git(repo, "commit", "-q", "--allow-empty", "-m", "a")
        self.a = git(repo, "rev-parse", "HEAD")
        git(repo, "commit", "-q", "--allow-empty", "-m", "b")
        self.b = git(repo, "rev-parse", "HEAD")
        git(repo, "checkout", "-q", "--orphan", "other")
        git(repo, "commit", "-q", "--allow-empty", "-m", "c")
        self.c = git(repo, "rev-parse", "HEAD")
        os.environ["JH_LAB_SRC"] = str(repo)
        self.host = self.a
        E._ssh_runner = lambda box, remote, timeout: (
            0, f"READY={self.host[:7]}\nSNAP=" + json.dumps({"repo_commit": self.host}) + "\n", "")

    def test_pass_equal_and_ancestor(self):
        self.host = self.b
        rc, out = self.run_cli("labcheck", "--box", US1, "--lab-commit", self.b[:7])
        self.assertEqual(rc, 0, out)
        rc, out = self.run_cli("labcheck", "--box", US1, "--lab-commit", self.a[:7])
        self.assertEqual(rc, 0, out)
        self.assertIn("contains", out)

    def test_older_host_fails_and_book_refused(self):
        self.host = self.a
        rc, out = self.run_cli("labcheck", "--box", US1, "--lab-commit", self.b[:7])
        self.assertEqual(rc, 2)
        self.assertIn(f"host lab tree is at {self.a[:7]}, older than or unrelated to {self.b[:7]}", out)
        self.assertIn("stage prepare", out)
        rc, out = self.book("g", US1, 2, "--lab-commit", self.b[:7])
        self.assertEqual(rc, 2)
        self.assertFalse((Path(self.env["ERA2_DIR"]) / "bookings.json").exists()
                         and json.loads((Path(self.env["ERA2_DIR"]) / "bookings.json").read_text())["bookings"])

    def test_unrelated_fails(self):
        self.host = self.c
        rc, out = self.run_cli("labcheck", "--box", US1, "--lab-commit", self.a[:7])
        self.assertEqual(rc, 2)
        self.assertIn("older than or unrelated", out)

    def test_host_object_missing_fails(self):
        self.host = "f" * 40
        rc, out = self.run_cli("labcheck", "--box", US1, "--lab-commit", self.a[:7])
        self.assertEqual(rc, 2)
        self.assertIn("older than or unrelated", out)

    def test_task_need(self):
        root = Path(self.tmp.name) / "repo"
        for tid, tj in (("T931", {"family": 3}), ("T941", {"family": 4}), ("T921", {"family": 2}),
                        ("T999", {"family": 2, "lab_commit": "abc1234"}), ("T301", {})):
            (root / "tasks" / tid).mkdir(parents=True)
            (root / "tasks" / tid / "task.json").write_text(json.dumps(tj))
        old, E.REPO = E.REPO, root
        cwd = os.getcwd()
        os.chdir(self.tmp.name)   # task_lab_need looks in ./tasks first: a checkout now has real T931/T941/T921/T999/T301
        try:
            self.assertEqual(E.task_lab_need("T931")[0], "eb78b70")
            self.assertEqual(E.task_lab_need("T941")[0], "d8ce01a")
            self.assertEqual(E.task_lab_need("T921")[0], "0d53845")
            self.assertEqual(E.task_lab_need("T999")[0], "abc1234")
            with self.assertRaises(E.Refused):
                E.task_lab_need("T301")
            self.assertEqual(E.task_lab_need(str(root / "tasks" / "T941"))[0], "d8ce01a")   # a task dir path
        finally:
            E.REPO = old
            os.chdir(cwd)

    def test_ssh_failure_fails(self):
        E._ssh_runner = lambda box, remote, timeout: (255, "", "Connection timed out")
        rc, out = self.run_cli("labcheck", "--box", US1, "--lab-commit", self.a[:7])
        self.assertEqual(rc, 2)
        self.assertIn("must not start", out)


class Run(Base):
    def test_run_releases_on_failing_command(self):
        marker = Path(self.tmp.name) / "seen"
        rc, out = self.run_cli("run", "--worker", "r", "--box", US1, "--lanes", "4", "--", sys.executable, "-c",
                               f"import os,sys; open({str(marker)!r},'w').write(os.environ['ERA2_PORT0']+' '+sys.argv[1]);"
                               " sys.exit(3)", "{port0}")
        self.assertEqual(rc, 3)
        self.assertEqual(marker.read_text(), "9000 9000")
        data = json.loads((Path(self.env["ERA2_DIR"]) / "bookings.json").read_text())
        self.assertEqual(data["bookings"], [])
        self.assertIn("released", out)

    def test_run_dollar_placeholder(self):
        b = {"box": US1, "port0": 9040, "lanes": 4, "ports": 4}
        self.assertEqual(E.fill(["--port0", "$ERA2_PORT0", "--box", "{box}"], b), ["--port0", "9040", "--box", US1])

    def test_run_refused_starts_nothing(self):
        self.book("a", US1, 6)
        rc, out = self.run_cli("run", "--worker", "r", "--box", US1, "--lanes", "1", "--", "false")
        self.assertEqual(rc, 2)
        self.assertNotIn("run:", out)

    def test_live_pid_holds_booking_past_expiry(self):
        with E.locked() as bs:
            b = E.make_booking(bs, status(0)["boxes"][0], "r", 2, minutes=1, pid=os.getpid())
        self.t += 5 * 60
        with E.locked() as bs:
            self.assertEqual([x["id"] for x in bs], [b["id"]])



class ShutoffTie(Base):
    """Addendum 1 (Nov 24 10:36Z): a booking pushes its box's shutoff tag to >= its end + 30 min, never shortens it,
    never past now + 12 h; a failed push is a warning and the booking stands."""

    def test_wanted_never_shortens_and_caps_at_12h(self):
        t = 1_000_000.0
        self.assertEqual(E.shutoff_wanted({"deadline": t + 3 * 3600}, t + 3600, t), None)     # covers end + 30 min
        self.assertEqual(E.shutoff_wanted({"deadline": t + 3600}, t + 3600, t), 1.5)          # end + 30 min = 1.5 h
        self.assertEqual(E.shutoff_wanted({}, t + 3600, t), 1.5)
        self.assertEqual(E.shutoff_wanted({"deadline": t}, t + 20 * 3600, t), 12.0)           # the guard's cap

    def test_book_and_extend_call_fleet_extend(self):
        calls = []

        def runner(argv, **kw):
            calls.append(argv)
            return subprocess.CompletedProcess(argv, 0, "{}", "")
        box = {"id": "i-x", "deadline": self.t + 600}
        line = E.tie_shutoff(box, self.t + 3600, runner=runner)
        self.assertIn("pushed", line)
        self.assertEqual(calls[0][4:9], ["fleet", "extend", "--box", "i-x", "--hours"])
        self.assertEqual(float(calls[0][9]), 1.5)
        self.assertIn("already covers", E.tie_shutoff({"id": "i-x", "deadline": self.t + 9000}, self.t + 3600, runner=runner))
        self.assertEqual(len(calls), 1)
        fail = E.tie_shutoff(box, self.t + 3600, runner=lambda argv, **kw: subprocess.CompletedProcess(argv, 2, "", "no"))
        self.assertIn("NOT pushed", fail)
        seen = []
        os.environ["ERA2_TIE_SHUTOFF"] = "1"
        try:
            with mock.patch.object(E, "tie_shutoff", lambda box, expiry: seen.append((box["id"], expiry)) or "x"):
                rc, _ = self.book("w1", US1, 1)
        finally:
            os.environ["ERA2_TIE_SHUTOFF"] = "0"
        self.assertEqual(rc, 0)
        self.assertEqual(len(seen), 1)


if __name__ == "__main__":
    unittest.main()
