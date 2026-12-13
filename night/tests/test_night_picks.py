"""Night placements (night/remote.py pick_host, jh-l11-nights, Hegemon 08:04Z Nov 25): a generation's nights start in
the same second and pick their night box minutes before their agents run. Counting live agents only, every night saw 0
on every box and went to the first one (14 of 14 with 3 boxes). With two or more boxes the pick also counts the nights
this devbox placed and has not cleaned up (a flock'd JSON file shared by every round process), ties to the lowest box
id; one box is exactly as before (no file); every failure of the file falls back to today's pick. A fake fleet state
and fake boxes in a temp floor; no network, no box, no sudo."""
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from collections import Counter
from pathlib import Path
from unittest import mock

from fleet import state as fstate
from night import remote as R
from night import sandbox as SB

REPO = Path(__file__).resolve().parents[2]


def fleet(n=3, prefix="i-b"):
    return {"boxes": {f"{prefix}{k}": {"campaign": "jh-night", "type": "m8gd.4xlarge", "state": "running",
                                       "ip": f"10.0.0.{k}"} for k in range(1, n + 1)}}


class FakeHost:
    live: Counter = Counter()

    def __init__(self, iid):
        self.id = iid

    def bash(self, script, timeout=60, check=True, what=""):
        return f"nights={FakeHost.live[self.id]}\n"


class Base(unittest.TestCase):
    def setUp(self):
        self.floor = Path(tempfile.mkdtemp(prefix="jh-picks-"))
        self.state = fleet(3)
        self.patches = [mock.patch.object(SB, "FLOOR", self.floor), mock.patch.object(R, "host_for", FakeHost),
                        mock.patch.object(fstate, "load", side_effect=lambda *a, **k: self.state),
                        mock.patch.dict(os.environ, {R.CAMPAIGN_ENV: "jh-night"})]
        for p in self.patches:
            p.start()
        os.environ.pop(R.BOX_ENV, None)
        FakeHost.live = Counter()
        self.logs = []
        self.patches.append(mock.patch.object(R, "log", self.logs.append))
        self.patches[-1].start()

    def tearDown(self):
        for p in reversed(self.patches):
            p.stop()

    def together(self, n, prefix="n-t"):
        """n nights picking in the same instant (threads of one round process, as stage/round.py runs them)."""
        got, lock, go = Counter(), threading.Lock(), threading.Barrier(n)

        def one(i):
            go.wait()
            h = R.pick_host(night=f"/data/floor/{prefix}{i:02d}", cap_min=120)
            with lock:
                got[h.id] += 1
        ts = [threading.Thread(target=one, args=(i,)) for i in range(n)]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
        return got

    def file(self):
        return json.loads((self.floor / R.PICKS_NAME).read_text())


class Spread(Base):
    def test_12_14_16_nights_over_3_boxes(self):
        for n, want in ((12, [4, 4, 4]), (14, [4, 5, 5]), (16, [5, 5, 6])):
            got = self.together(n, prefix=f"n-{n}-")
            self.assertEqual(sorted(got.values()), want, (n, got))
            for i in range(n):
                R.release_pick(f"/data/floor/n-{n}-{i:02d}")
            self.assertEqual(self.file(), {})

    def test_ties_go_to_the_lowest_box_id_and_each_pick_is_logged(self):
        info = {}
        self.assertEqual(R.pick_host(night="/data/floor/n-a", info=info).id, "i-b1")
        self.assertEqual(info["box"], "i-b1")
        self.assertEqual(info["by"], "placements")
        self.assertEqual(info["seen"], {i: {"live": 0, "placed": 0} for i in ("i-b1", "i-b2", "i-b3")})
        self.assertEqual(R.pick_host(night="/data/floor/n-b").id, "i-b2")
        self.assertEqual(R.pick_host(night="/data/floor/n-c").id, "i-b3")
        self.assertEqual(R.pick_host(night="/data/floor/n-d").id, "i-b1")
        line = [x for x in self.logs if "n-d:" in x][-1]
        self.assertIn("box i-b1 by placements; i-b1 live 0 placed 1, i-b2 live 0 placed 1, i-b3 live 0 placed 1", line)

    def test_live_agents_still_count(self):
        """A box's count is the larger of its live agents and our placements there (a placed night whose agent runs is
        in both), so a busy box gets nothing until the others catch up."""
        FakeHost.live.update({"i-b1": 6, "i-b2": 1})
        got = self.together(4)
        self.assertEqual(got["i-b1"], 0)
        self.assertEqual((got["i-b2"], got["i-b3"]), (2, 2))

    def test_entry_records_the_night_cap(self):
        t0 = time.time()
        R.pick_host(night="/data/floor/n-cap", cap_min=120)
        R.pick_host(night="/data/floor/n-nocap")
        d = self.file()
        self.assertAlmostEqual(d["/data/floor/n-cap"]["until"] - t0, 120 * 60 + R.PICK_SLACK_S, delta=5)
        self.assertAlmostEqual(d["/data/floor/n-nocap"]["until"] - t0, R.PICK_CAP_MIN_MAX * 60 + R.PICK_SLACK_S, delta=5)
        self.assertEqual(d["/data/floor/n-cap"]["pid"], os.getpid())


class Inert(Base):
    def test_one_box_is_as_before_and_writes_nothing(self):
        self.state = fleet(1)
        for i in range(8):
            self.assertEqual(R.pick_host(night=f"/data/floor/n-{i}").id, "i-b1")
        self.assertFalse((self.floor / R.PICKS_NAME).exists())
        self.assertFalse(any("placements" in x for x in self.logs))

    def test_one_box_answering_of_two_is_as_before(self):
        self.state = fleet(2)

        class Half(FakeHost):
            def bash(self, script, timeout=60, check=True, what=""):
                if self.id == "i-b1":
                    raise R.RemoteError("no answer")
                return super().bash(script, timeout, check, what)
        with mock.patch.object(R, "host_for", Half):
            self.assertEqual(R.pick_host(night="/data/floor/n-x").id, "i-b2")
        self.assertFalse((self.floor / R.PICKS_NAME).exists())

    def test_pinned_box_and_no_night_write_nothing(self):
        with mock.patch.dict(os.environ, {R.BOX_ENV: "i-b2"}):
            self.assertEqual(R.pick_host(night="/data/floor/n-pin").id, "i-b2")
        self.assertEqual(R.pick_host().id, "i-b1")
        self.assertFalse((self.floor / R.PICKS_NAME).exists())

    def test_no_running_box_still_refuses(self):
        self.state = {"boxes": {}}
        with self.assertRaises(R.RemoteError):
            R.pick_host(night="/data/floor/n-none")


class Ends(Base):
    def test_release_on_cleanup(self):
        iso = R.RemoteIsolation(Path("/x"), cap_min=120)
        iso.host = None
        iso.dir = Path("/data/floor/n-clean")
        R.pick_host(night=str(iso.dir))
        self.assertIn(str(iso.dir), self.file())
        iso.cleanup()
        self.assertEqual(self.file(), {})
        iso.cleanup()   # idempotent

    def test_release_on_a_failed_prepare(self):
        class Boom(FakeHost):
            def prepare(self, rt, log=None):
                raise R.RemoteError("sync failed")
        nd = Path("/data/floor/n-boom")
        with mock.patch.object(R, "host_for", Boom), \
                mock.patch.object(R.BwrapIsolation, "prepare", lambda self, d: setattr(self, "dir", Path(d))):
            iso = R.RemoteIsolation(Path("/x"), cap_min=120)
            with self.assertRaises(R.RemoteError):
                iso.prepare(nd)
        self.assertEqual(self.file(), {})
        self.assertEqual(iso.pick["box"], "i-b1")

    def test_summary_carries_the_pick_only_when_one_was_made(self):
        iso = R.RemoteIsolation(Path("/x"))
        self.assertNotIn("pick", iso.summary())
        iso.pick.update(box="i-b2", by="placements", seen={})
        self.assertEqual(iso.summary()["pick"]["box"], "i-b2")

    def test_a_dead_round_process_holds_nothing(self):
        dead = subprocess.Popen([sys.executable, "-c", "pass"])
        dead.wait()
        (self.floor / R.PICKS_NAME).write_text(json.dumps({
            f"/data/floor/n-old{i}": {"box": "i-b1", "pid": dead.pid, "ts": 1, "until": time.time() + 3600}
            for i in range(5)}))
        self.assertEqual(R.pick_host(night="/data/floor/n-new").id, "i-b1")
        self.assertEqual(list(self.file()), ["/data/floor/n-new"])

    def test_an_entry_past_its_cap_holds_nothing(self):
        (self.floor / R.PICKS_NAME).write_text(json.dumps({
            "/data/floor/n-old": {"box": "i-b1", "pid": os.getpid(), "ts": 1, "until": time.time() - 1}}))
        self.assertEqual(R.pick_host(night="/data/floor/n-new").id, "i-b1")


class FailOpen(Base):
    def assert_todays_pick(self, night="/data/floor/n-f"):
        FakeHost.live.update({"i-b1": 2, "i-b2": 1, "i-b3": 1})
        info = {}
        self.assertEqual(R.pick_host(night=night, info=info).id, "i-b2")   # fewest live, ties to the lowest id
        self.assertEqual(info["by"], "live agents only")
        self.assertEqual(sum("night placements not used" in x for x in self.logs), 1)

    def test_unparseable_file(self):
        (self.floor / R.PICKS_NAME).write_text("{not json")
        self.assert_todays_pick()
        self.assertEqual((self.floor / R.PICKS_NAME).read_text(), "{not json")   # left for a person to read

    def test_not_an_object(self):
        (self.floor / R.PICKS_NAME).write_text("[1, 2]")
        self.assert_todays_pick()

    def test_unreadable_file(self):
        (self.floor / R.PICKS_NAME).mkdir()   # read_text -> IsADirectoryError (an OSError), as an unreadable file
        self.assert_todays_pick()

    def test_lock_not_taken_in_time(self):
        import fcntl
        with mock.patch.object(R, "PICK_LOCK_S", 0.3), open(str(self.floor / R.PICKS_NAME) + ".lock", "a") as lk:
            fcntl.flock(lk, fcntl.LOCK_EX)   # another holder (open file descriptions do not share flock)
            t0 = time.time()
            self.assert_todays_pick()
            self.assertLess(time.time() - t0, 5)
            R.release_pick("/data/floor/n-f")   # never raises, logs one line
        self.assertTrue(any("not released" in x for x in self.logs) or not (self.floor / R.PICKS_NAME).exists())


CHILD = r'''
import json, os, sys, threading, time
from collections import Counter
from pathlib import Path
from unittest import mock
from fleet import state as fstate
from night import remote as R
from night import sandbox as SB
floor, tag, n, go, release = Path(sys.argv[1]), sys.argv[2], int(sys.argv[3]), Path(sys.argv[4]), Path(sys.argv[5])
st = {"boxes": {f"i-b{k}": {"campaign": "jh-night", "type": "m8gd.4xlarge", "state": "running", "ip": f"10.0.0.{k}"}
                for k in (1, 2, 3)}}
class H:
    def __init__(self, iid): self.id = iid
    def bash(self, *a, **k): return "nights=0\n"
os.environ[R.CAMPAIGN_ENV] = "jh-night"
os.environ.pop(R.BOX_ENV, None)
got = Counter()
lock = threading.Lock()
with mock.patch.object(SB, "FLOOR", floor), mock.patch.object(R, "host_for", H), \
        mock.patch.object(fstate, "load", return_value=st), mock.patch.object(R, "log", lambda m: None):
    while not go.exists():
        time.sleep(0.005)
    def one(i):
        h = R.pick_host(night=f"/data/floor/n-{tag}{i:02d}", cap_min=120)
        with lock:
            got[h.id] += 1
    ts = [threading.Thread(target=one, args=(i,)) for i in range(n)]
    [t.start() for t in ts]
    [t.join() for t in ts]
print(json.dumps(dict(got)), flush=True)
t_end = time.time() + 60
while not release.exists() and time.time() < t_end:   # stay alive: the other process must see these placements
    time.sleep(0.01)
'''


class TwoProcesses(Base):
    def test_two_round_processes_picking_at_the_same_second(self):
        """The candidate round and the null round (separate processes) share the file: 7 + 7 nights -> 5/5/4."""
        go, release = self.floor / "go", self.floor / "release"
        env = {**os.environ, "PYTHONPATH": str(REPO), "PYTHONDONTWRITEBYTECODE": "1"}
        ps = [subprocess.Popen([sys.executable, "-c", CHILD, str(self.floor), tag, "7", str(go), str(release)],
                               stdout=subprocess.PIPE, text=True, env=env, cwd=str(REPO)) for tag in ("a", "b")]
        time.sleep(1.0)   # both imported and waiting
        go.touch()
        outs = []
        for p in ps:
            outs.append(json.loads(p.stdout.readline()))
        release.touch()
        for p in ps:
            p.wait(timeout=60)
            p.stdout.close()
        total = Counter()
        for o in outs:
            total.update(o)
        self.assertEqual(sorted(total.values()), [4, 5, 5], outs)
        self.assertEqual(sum(total.values()), 14)


class RunPassesTheCap(unittest.TestCase):
    def test_run_py_gives_the_remote_isolation_its_cap(self):
        src = (REPO / "night" / "run.py").read_text()
        i = src.index("isolation = RemoteIsolation(")
        self.assertIn("cap_min=cap_min", src[i:i + 200])
        self.assertLess(src.index("cap_min = night_cap_min(recipe, rule)"), i)   # the exam's night.cap_min, else the recipe's


if __name__ == "__main__":
    unittest.main()
