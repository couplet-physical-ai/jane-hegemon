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
                    "ERA2_TIE_SHUTOFF": "0", "ERA2_KEEP_TAGS": "0"}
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


class KeepTagsAfterBooking(Base):
    """Nov 28 (setsk-1 auto-offed at its tag under live bookings): a successful `book` runs the fleet keeper for its
    box (`python3 -m fleet keep-tags --box ID`, detached); a keeper that cannot start never fails the booking."""

    def setUp(self):
        super().setUp()
        os.environ.update({"ERA2_TIE_SHUTOFF": "1", "ERA2_KEEP_TAGS": "1"})
        self.spawned = []
        self._tie = mock.patch.object(E, "tie_shutoff", lambda box, expiry: "x")
        self._tie.start()

    def tearDown(self):
        self._tie.stop()
        super().tearDown()

    def test_book_triggers_the_keeper_for_its_box(self):
        with mock.patch.object(E, "_keeper_spawn", self.spawned.append):
            rc, out = self.book("w1", US1, 1)
        self.assertEqual(rc, 0)
        self.assertEqual(self.spawned, [US1])
        with mock.patch.object(E, "_keeper_spawn", self.spawned.append):
            self.assertNotEqual(self.book("w2", US1, 99)[0], 0)          # a refused booking: no keeper
        self.assertEqual(self.spawned, [US1])

    def test_keeper_failure_never_fails_the_booking(self):
        def boom(box_id):
            raise OSError("no fork")
        with mock.patch.object(E, "_keeper_spawn", boom):
            rc, out = self.book("w1", US1, 1)
        self.assertEqual(rc, 0)
        self.assertIn("booked", out)

    def test_spawn_command_is_detached_fleet_keep_tags(self):
        seen = []

        class P:
            def __init__(self, argv, **kw):
                seen.append((argv, kw))
        with mock.patch.dict(os.environ, {"FLEET_DIR": self.tmp.name}), mock.patch.object(E.subprocess, "Popen", P):
            E.keep_tags_spawn(US1)
        argv, kw = seen[0]
        self.assertEqual(argv[0:2], ["timeout", "300"])
        self.assertEqual(argv[3:], ["-m", "fleet", "keep-tags", "--box", US1])
        self.assertTrue(kw["start_new_session"])
        self.assertIs(kw["stdin"], subprocess.DEVNULL)

    def test_disabled_by_env(self):
        os.environ["ERA2_KEEP_TAGS"] = "0"
        with mock.patch.object(E, "_keeper_spawn", self.spawned.append):
            self.assertEqual(self.book("w1", US1, 1)[0], 0)
        self.assertEqual(self.spawned, [])


class HeldBookings(Base):
    """jh-booking-renew (Nov 24): a booking held for as long as its job runs (12 h total), and a lapsed booking whose
    lanes still run is kept as overrun instead of silently freeing its lanes."""

    def setUp(self):
        super().setUp()
        self.units = {}
        E._unit_probe = lambda u: self.units.get(u, False)
        self.fleet = Path(self.tmp.name) / "fleet"
        self.fleet.mkdir()
        self.old_fleet = os.environ.get("FLEET_DIR")
        os.environ["FLEET_DIR"] = str(self.fleet)

    def tearDown(self):
        E._unit_probe = None
        if self.old_fleet is None:
            os.environ.pop("FLEET_DIR", None)
        else:
            os.environ["FLEET_DIR"] = self.old_fleet
        super().tearDown()

    def data(self):
        return json.loads((Path(self.env["ERA2_DIR"]) / "bookings.json").read_text())["bookings"]

    def bid(self, out):
        import re
        return re.search(r"booked (b\d{4}-[0-9a-f]{4})", out).group(1)

    def ledger(self, lanes):
        (self.fleet / "stage-lanes.json").write_text(json.dumps({"lanes": lanes}))

    def mylane(self, box, **kw):
        import socket
        return {"box": box, "port": 8901, "runner": {"host": socket.gethostname(), "pid": os.getpid(),
                                                      "start": E._pid_start(os.getpid())}, **kw}

    def test_plain_book_unchanged(self):
        rc, out = self.book("a", US1, 6, "--minutes", "500")
        self.assertEqual(rc, 0)
        b = self.data()[0]
        self.assertEqual(b["expiry"] - b["start"], 120 * 60)
        self.assertNotIn("hold", b)
        self.t += 121 * 60
        self.assertEqual(self.book("b", US1, 6)[0], 0)      # lapsed, nothing runs: freed as before

    def test_hold_unit_waits_for_start_renews_and_ends_10_min_after(self):
        rc, out = self.book("hegemon", US1, 4, "--minutes", "120", "--hold-unit", "jh-refarm-lineage-10")
        self.assertEqual(rc, 0, out)
        self.assertIn("waiting for unit jh-refarm-lineage-10", out)
        self.t += 3 * 3600                                   # generation 0 runs long: the unit has not started
        self.assertEqual(self.book("x", US1, 4)[0], 2)
        self.assertIn("waiting for unit", self.run_cli("list", "--no-refresh")[1])
        self.units["jh-refarm-lineage-10"] = True            # the arm starts
        self.t += 2 * 3600
        rc, out = self.run_cli("list", "--no-refresh")
        self.assertIn("held by unit jh-refarm-lineage-10", out)
        b = self.data()[0]
        self.assertEqual(b["expiry"], int(self.t + 120 * 60))     # renewed: at most 120 min ahead
        self.units["jh-refarm-lineage-10"] = False           # the arm ends
        self.t += 60
        self.assertEqual(self.book("x", US1, 4)[0], 2)      # still held for 10 min
        self.assertIn("gone", self.run_cli("list", "--no-refresh")[1])
        self.t += 10 * 60
        self.assertEqual(self.book("x", US1, 4)[0], 0)
        self.assertEqual([b["worker"] for b in self.data()], ["x"])

    def test_hold_pid_and_hard_cap(self):
        rc, out = self.book("w", US1, 2, "--hold-pid", str(os.getpid()))
        self.assertEqual(rc, 0, out)
        self.t += 11 * 3600
        self.assertEqual(self.book("x", US1, 6)[0], 2)
        self.t += 2 * 3600                                   # past 12 h, holder alive: overrun, never silently freed
        rc, out = self.run_cli("list", "--no-refresh")
        self.assertIn("OVERRUN", out)
        self.assertEqual(self.book("x", US1, 6)[0], 2)
        self.assertTrue(self.data()[0]["overrun"])
        self.assertEqual(self.book("y", US1, 2, "--hold-pid", "999999999")[0], 2)   # no such pid: refused

    def test_renewal_writes_a_dated_line(self):
        """jh-trace-lines: every roll-forward of a held booking's stored expiry leaves `[ISO] renewed <id> to <ISO>`."""
        rc, out = self.book("w", US1, 2, "--hold-pid", str(os.getpid()))
        self.assertEqual(rc, 0, out)
        log = Path(self.env["ERA2_DIR"]) / "renew.log"
        self.assertFalse(log.exists())                        # booking is not renewing
        self.t += 30 * 60
        self.run_cli("list", "--no-refresh")
        b = self.data()[0]
        lines = log.read_text().splitlines()
        self.assertEqual(len(lines), 1)
        self.assertRegex(lines[0], r"^\[\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ\] renewed " + b["id"] + " to ")
        self.assertIn(E.utc_iso(b["expiry"]), lines[0])
        self.run_cli("list", "--no-refresh")                  # same clock: nothing rolled forward, no line
        self.assertEqual(len(log.read_text().splitlines()), 1)
        self.t += 60
        self.run_cli("list", "--no-refresh")
        self.assertEqual(len(log.read_text().splitlines()), 2)

    def test_plain_booking_writes_no_renewal_line(self):
        self.assertEqual(self.book("a", US1, 6, "--minutes", "60")[0], 0)
        self.t += 10 * 60
        self.run_cli("list", "--no-refresh")
        self.assertFalse((Path(self.env["ERA2_DIR"]) / "renew.log").exists())

    def test_dead_hold_pid_ends(self):
        p = subprocess.Popen(["sleep", "30"])
        try:
            self.assertEqual(self.book("w", US1, 6, "--hold-pid", str(p.pid))[0], 0)
            self.t += 3 * 3600
            self.assertEqual(self.book("x", US1, 1)[0], 2)
        finally:
            p.kill()
            p.wait()
        self.assertEqual(self.book("x", US1, 1)[0], 2)      # seen gone now: 10 min grace
        self.t += 11 * 60
        self.assertEqual(self.book("x", US1, 1)[0], 0)

    def test_overrun_kept_from_ledger_then_dropped(self):
        rc, out = self.book("r", US1, 6, "--minutes", "30", "--hold-ledger", "/x/rehearse-out")
        self.ledger({"jh-1": self.mylane(US1, rehearsal="/x/rehearse-out"),
                     "jh-2": self.mylane(US2, rehearsal="/x/rehearse-out")})
        self.t += 40 * 60
        self.assertEqual(self.book("x", US1, 1)[0], 2)      # lapsed but its lanes run: book refuses
        b = self.data()[0]
        self.assertTrue(b["overrun"])
        self.assertIn("jh-1", b["evidence"])
        out = self.run_cli("list", "--no-refresh")[1]
        self.assertIn("OVERRUN", out)
        self.assertTrue(E.expired({**b, "overrun": False, "expiry": self.t - 1, "hold_ledger": "other"}, self.t))
        self.assertFalse(E.expired(b, self.t + 3600))      # pure: the margin watch sees it live while lanes run
        self.ledger({"jh-2": self.mylane(US2, rehearsal="/x/rehearse-out")})   # its lane on US1 ended
        self.assertEqual(self.book("x", US1, 1)[0], 0)

    def test_refarm_tag_and_unit_cgroup_evidence(self):
        self.book("hegemon", US1, 4, "--minutes", "30", "--hold-ledger", "/data/jane-hegemon/reference/runs/l10")
        self.ledger({"jh-1": self.mylane(US1, refarm="refarm:/data/jane-hegemon/reference/runs/l10")})
        self.t += 31 * 60
        self.assertEqual(self.book("x", US1, 4)[0], 2)
        self.assertTrue(self.data()[0]["overrun"])
        other = self.mylane(US1)
        other["runner"] = {**other["runner"], "start": "1"}                   # a reused pid: not evidence
        self.ledger({"jh-1": other})
        self.assertEqual(self.book("x", US1, 4)[0], 0)

    def test_owner_lanes_on_other_ports_are_not_evidence(self):
        self.book("a", US1, 2, "--minutes", "30")
        self.ledger({"jh-1": self.mylane(US1)})              # an owner's unbooked lane on 8901, no tag
        self.t += 31 * 60
        self.assertEqual(self.book("x", US1, 6)[0], 0)

    def test_extend_by_holder_past_120(self):
        rc, out = self.book("a", US1, 2, "--minutes", "120")
        bid = self.bid(out)
        self.t += 110 * 60
        self.assertEqual(self.run_cli("extend", "--id", bid, "--minutes", "60")[0], 0)   # as before: capped
        self.assertEqual(self.data()[0]["expiry"] - self.data()[0]["start"], 120 * 60)
        self.assertEqual(self.run_cli("extend", "--id", bid, "--minutes", "500", "--worker", "b")[0], 2)
        rc, out = self.run_cli("extend", "--id", bid, "--minutes", "500", "--worker", "a")
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.data()[0]["expiry"], int(self.t + 120 * 60))    # at most 120 min ahead
        for _ in range(10):
            self.t += 100 * 60
            self.run_cli("extend", "--id", bid, "--minutes", "120", "--worker", "a")
        self.assertNotIn(bid, [b["id"] for b in self.data()])                   # never past start + 12 h

    def test_final_keeps_protection_and_old_records_readable(self):
        old = {"id": "b0000-aaaa", "worker": "f", "box": US1, "box_name": "n", "type": "g7.8xlarge",
               "region": "us-east-2", "lanes": 4, "weight": 1, "port0": 9000, "ports": 4, "final": True, "purpose": "",
               "start": int(self.t), "expiry": int(self.t + 3600), "pid": None, "pid_start": None}
        d = Path(self.env["ERA2_DIR"])
        d.mkdir(parents=True, exist_ok=True)
        (d / "bookings.json").write_text(json.dumps({"bookings": [old]}))
        rc, out = self.book("x", US1, 4, "--final")
        self.assertEqual(rc, 2)
        self.assertEqual(self.data()[0], old)               # untouched by a call that does not change it
        self.assertEqual(self.book("y", US1, 2, "--final", "--hold-unit", "u1")[0], 0)
        self.assertEqual(self.book("z", US1, 1)[0], 2)

    def test_run_booking_renewed_while_wrapper_lives(self):
        with E.locked() as bs:
            b = E.make_booking(bs, status(0)["boxes"][0], "r", 2, minutes=30, pid=os.getpid())
        self.t += 7 * 3600                                   # past the old 6 h cap: still held
        with E.locked() as bs:
            self.assertEqual(bs[0]["id"], b["id"])
            self.assertEqual(bs[0]["expiry"], int(self.t + 120 * 60))

    def test_unit_probe_failure_never_ends_a_booking(self):
        E._unit_probe = None
        def fake(out):
            return lambda argv, **kw: subprocess.CompletedProcess(argv, 1, out, "Failed to connect to bus")
        with mock.patch.object(E.subprocess, "run", fake("")):
            self.assertTrue(E.unit_active("jh-refarm-lineage-10"))
        with mock.patch.object(E.subprocess, "run", fake("inactive\n")):
            self.assertFalse(E.unit_active("jh-refarm-lineage-10"))


if __name__ == "__main__":
    unittest.main()
