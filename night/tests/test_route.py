"""jh-tunnel-night (Nov 26): a remote night's route to the model, checked right before Jane starts (night/remote.py
night_route, called by RemoteIsolation.agent).

1. The tunnel: ensure_tunnel every night (a dead one is made again); a tunnel that reaches its 12-hour bound before the
   night's cap + 30 min is re-made when no other night is live on the box, kept (and logged) when one is.
2. One model call from the box through its own tunnel, the key on ssh's stdin only (never an argv, a file or a log):
   a failure -> one re-make and one more call -> NoModelRoute (the box is then skipped by pick_host for a while).
A stand-in tunnel process (a local sleeper started by stage/lanes.py's own ensure_tunnel through a stand-in ssh
command), stubbed box ssh (B.set_ssh_runner) and a Host runner that plays the box. No network, no box, no model."""
import fcntl
import http.server
import json
import os
import shutil
import subprocess
import sys
import threading
import tempfile
import time
import types
import unittest
from collections import Counter
from pathlib import Path
from unittest import mock

from night import remote as R
from night import sandbox as SB
from stage import box as B
from stage import lanes as LN

KEY = "jh-standin-key-" + "q7Zp" * 6   # made up; never a real key
SLEEPER = f"{sys.executable} -c 'import time; time.sleep(600)'"


class StandinBox(B.Box):
    def ssh_cmd(self) -> str:   # stage/lanes.py ensure_tunnel's Popen: timeout 43200 <this> -N ... -R ... target
        return SLEEPER


def sbox(iid="i-0route"):
    return StandinBox(id=iid, ip="10.9.9.7", name="jh-night-route", region="us-east-1", type="m8gd.4xlarge")


def reply(ok=True) -> bytes:
    if not ok:
        return b'{"error": "upstream refused"}\nJH_HTTP=503\n'
    return json.dumps({"content": [{"type": "text", "text": "ready"}],
                       "usage": {"input_tokens": 21, "output_tokens": 9}}).encode() + b"\nJH_HTTP=200\n"


class Box:
    """Plays the box for Host (runner) and for stage/box.py's ssh (ensure_tunnel's /etc/hosts line and its curl)."""

    def __init__(self):
        self.live = 0
        self.answers: list[bool] = []    # model check answers in order; empty: ok
        self.gateway = True              # ensure_tunnel's cheap curl
        self.calls: list = []

    def host_run(self, argv, data, timeout):
        self.calls.append((list(argv), data))
        remote = argv[-1]
        if remote.endswith("curl --config -"):
            return 0, reply(self.answers.pop(0) if self.answers else True), b""
        if remote.endswith("bash -s") and data and b"echo nights=" in data:
            return 0, f"nights={self.live}\n".encode(), b""
        return 0, b"", b""

    def b_ssh(self, box, remote, timeout, stdin):
        self.calls.append((["B.ssh", remote], stdin))
        if "curl" in remote:
            return (0, "404", "") if self.gateway else (0, "000", "")
        return 0, "", ""


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jh-route-"))
        self.fake = Box()
        self.logs: list[str] = []
        fast = types.SimpleNamespace(time=time.time, sleep=lambda s: None, strftime=time.strftime, gmtime=time.gmtime)
        self.patches = [mock.patch.dict(os.environ, {"JH_STAGE_DIR": str(self.tmp / "stage"),
                                                     "FLEET_DIR": str(self.tmp / "fleet")}),
                        mock.patch.object(SB, "FLOOR", self.tmp / "floor"), mock.patch.object(LN, "time", fast),
                        mock.patch.object(R, "log", self.logs.append), mock.patch.object(R, "ROUTE_RETRY_PAUSE_S", 0.0)]
        for p in self.patches:
            p.start()
        B.set_ssh_runner(self.fake.b_ssh)
        R._ROUTE_BAD.clear()
        self.box = sbox()
        self.host = R.Host(self.box, runner=self.fake.host_run)

    def tearDown(self):
        t = R.tunnel_record(self.box.id)
        if t.get("pid") and LN._tunnel_alive(t):
            LN._kill_tunnel(t)
        B.set_ssh_runner(None)
        for p in reversed(self.patches):
            p.stop()
        R._ROUTE_BAD.clear()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def age(self, left_min: float) -> dict:
        """The recorded tunnel as if it had left_min minutes to its bound (the record's own; 12 h without one)."""
        pf = LN.tunnel_dir() / f"{self.box.id}.json"
        t = json.loads(pf.read_text())
        t["ts"] = int(time.time() - R.tunnel_bound_s(t) + 60 * left_min)
        pf.write_text(json.dumps(t))
        return t

    def no_key_anywhere(self):
        for argv, _ in self.fake.calls:
            self.assertNotIn(KEY, " ".join(argv))
        for line in self.logs:
            self.assertNotIn(KEY, line)
        for p in self.tmp.rglob("*"):
            if p.is_file():
                self.assertNotIn(KEY.encode(), p.read_bytes(), str(p))


class TunnelAtNightStart(Base):
    def test_dead_tunnel_is_made_and_the_night_starts(self):
        rec = R.night_route(self.host, KEY, 240, night="/data/floor/n-a")
        t = R.tunnel_record(self.box.id)
        self.assertTrue(LN._tunnel_alive(t))
        self.assertGreater(rec["left_min"], 72 * 60 - 5)     # a night box's tunnel: the 72-hour bound (review F5)
        self.assertEqual(rec["remade"], [])
        self.assertEqual((rec["made"], rec["made_how"]), (True, "no tunnel: made"))
        self.assertEqual(len(rec["checks"]), 1)
        self.assertEqual(rec["ssh_calls"], 1)            # the model check only
        LN._kill_tunnel(t)
        os.waitpid(int(t["pid"]), 0)
        rec = R.night_route(self.host, KEY, 240)
        self.assertEqual(rec["made_how"], "no live tunnel: made again")
        self.assertNotEqual(R.tunnel_record(self.box.id)["pid"], t["pid"])
        self.no_key_anywhere()

    def test_alive_with_enough_life_is_kept(self):
        LN.ensure_tunnel(self.box)
        t0 = R.tunnel_record(self.box.id)
        self.age(240 + 31)
        rec = R.night_route(self.host, KEY, 240)
        self.assertEqual(R.tunnel_record(self.box.id)["pid"], t0["pid"])
        self.assertEqual(rec["remade"], [])
        self.assertEqual(rec["ssh_calls"], 1)

    def test_short_life_no_other_night_is_remade(self):
        LN.ensure_tunnel(self.box)
        old = self.age(20)
        rec = R.night_route(self.host, KEY, 240)
        new = R.tunnel_record(self.box.id)
        self.assertNotEqual(new["pid"], old["pid"])
        self.assertFalse(LN._tunnel_alive(old))           # the old tunnel process ended
        self.assertTrue(LN._tunnel_alive(new))
        self.assertNotIn("bound", old)                    # a 12-hour tunnel without enough life ...
        self.assertEqual(new["bound"], R.NIGHT_TUNNEL_BOUND_S)   # ... is re-made at 72 hours (box idle)
        self.assertGreater(rec["left_min"], 72 * 60 - 5)
        self.assertEqual(len(rec["remade"]), 1)
        self.assertEqual(rec["live"], 0)

    def test_short_life_with_another_night_live_is_kept_and_logged(self):
        LN.ensure_tunnel(self.box)
        old = self.age(20)
        self.fake.live = 1
        rec = R.night_route(self.host, KEY, 240)
        self.assertEqual(R.tunnel_record(self.box.id)["pid"], old["pid"])
        self.assertTrue(LN._tunnel_alive(old))
        self.assertTrue(rec.get("short_kept"))
        self.assertEqual(rec["bound_h"], 12)              # kept as it is: still the old 12-hour tunnel
        self.assertTrue(any("not re-made" in x for x in self.logs))

    def test_lanes_ensure_tunnel_is_unchanged(self):
        """A live tunnel close to its bound: stage/lanes.py ensure_tunnel itself still returns at once (lanes' path)."""
        LN.ensure_tunnel(self.box)
        old = self.age(5)
        n = len(self.fake.calls)
        LN.ensure_tunnel(self.box)
        self.assertEqual(R.tunnel_record(self.box.id)["pid"], old["pid"])
        self.assertEqual(len(self.fake.calls), n)


class ModelCheck(Base):
    def test_key_on_stdin_only_and_the_request_is_the_preflights(self):
        R.night_route(self.host, KEY, 120)
        argv, data = [c for c in self.fake.calls if c[0][-1].endswith("curl --config -")][0]
        self.assertNotIn(KEY, " ".join(argv))
        cfg = data.decode()
        self.assertIn(f'header = "x-api-key: {KEY}"', cfg)
        self.assertIn('url = "https://llm.dev.exowatt.com:18443/v1/messages"', cfg)
        body = json.loads(cfg.split('data-binary = "', 1)[1].split('"\n', 1)[0].replace('\\"', '"'))
        self.assertEqual((body["model"], body["max_tokens"], body["system"], body["output_config"]),
                         ("claude-opus-5-5", 2000, "You are a lab assistant answering a connectivity check.",
                          {"effort": "high"}))
        self.no_key_anywhere()

    def test_refused_twice_remakes_once_then_no_model_route(self):
        LN.ensure_tunnel(self.box)
        old = R.tunnel_record(self.box.id)
        self.fake.answers = [False, False]
        with self.assertRaises(R.NoModelRoute) as cm:
            R.night_route(self.host, KEY, 240)
        self.assertIsInstance(cm.exception, R.RemoteError)  # stage/round.py remote_failure sees it
        self.assertNotIn(KEY, str(cm.exception))
        self.assertIn("http 503", str(cm.exception))
        self.assertNotEqual(R.tunnel_record(self.box.id)["pid"], old["pid"])   # exactly one re-make
        self.assertEqual(sum(1 for c in self.fake.calls if c[0][-1].endswith("curl --config -")), 2)
        self.assertTrue(R.route_bad(self.box.id))
        self.no_key_anywhere()

    def test_refused_once_then_ok_after_the_remake(self):
        self.fake.answers = [False, True]
        rec = R.night_route(self.host, KEY, 240)
        self.assertEqual(rec["remade"], ["model check failed"])
        self.assertFalse(R.route_bad(self.box.id))

    def test_refused_with_another_night_live_no_remake(self):
        LN.ensure_tunnel(self.box)
        old = R.tunnel_record(self.box.id)
        self.fake.answers, self.fake.live = [False, False], 2
        with self.assertRaises(R.NoModelRoute):
            R.night_route(self.host, KEY, 240)
        self.assertEqual(R.tunnel_record(self.box.id)["pid"], old["pid"])
        self.assertTrue(LN._tunnel_alive(old))

    def test_text_and_billed_tokens_are_required(self):
        def run(argv, data, timeout):
            self.fake.calls.append((list(argv), data))
            if argv[-1].endswith("curl --config -"):
                return 0, b'{"content": [], "usage": {"input_tokens": 0, "output_tokens": 0}}\nJH_HTTP=200\n', b""
            return 0, b"nights=0\n", b""
        self.host.runner = run
        with self.assertRaises(R.NoModelRoute):
            R.night_route(self.host, KEY, 240)

    def test_remade_tunnel_that_does_not_answer_is_not_tried_twice(self):
        LN.ensure_tunnel(self.box)
        self.fake.gateway = False
        n = sum(1 for c in self.fake.calls if c[0][0] == "B.ssh" and "curl" in c[0][1])
        with self.assertRaises(RuntimeError):
            R.remake_tunnel(self.box)
        self.assertEqual(sum(1 for c in self.fake.calls if c[0][0] == "B.ssh" and "curl" in c[0][1]), n + 1)

    def test_dead_tunnel_that_cannot_be_made_is_no_model_route(self):
        self.fake.gateway = False   # ensure_tunnel's own curl: no answer through it
        with self.assertRaises(R.NoModelRoute):
            R.night_route(self.host, KEY, 240)
        self.assertTrue(R.route_bad(self.box.id))


class Wiring(Base):
    def iso(self):
        iso = R.RemoteIsolation.__new__(R.RemoteIsolation)
        iso.network, iso.host, iso.cap_min, iso.dir = True, self.host, 240, self.tmp / "floor" / "n-w"
        iso.t, iso.route, iso._route_key = {}, None, KEY
        return iso

    def test_agent_checks_the_route_before_anything_starts(self):
        iso = self.iso()
        with mock.patch.object(R, "night_route", side_effect=R.NoModelRoute("no route")):
            with self.assertRaises(R.NoModelRoute):
                iso.agent(["phi"], timeout_s=60, stdout=None, stderr=None, env={})
        self.assertEqual(self.fake.calls, [])            # nothing sent to the box, Jane never started

        class Stop(Exception):
            pass

        iso.sandbox = mock.Mock(write_identity=mock.Mock(side_effect=Stop))
        seen = []
        with mock.patch.object(R, "night_route", side_effect=lambda h, k, c, night=None: seen.append((k == KEY, c))
                               or {"s": 1.0}):
            with self.assertRaises(Stop):
                iso.agent(["phi"], timeout_s=60, stdout=None, stderr=None, env={})
        self.assertEqual(seen, [(True, 240)])
        self.assertEqual(iso.t["route_s"], 1.0)

    def test_install_key_keeps_the_key_in_memory_only_and_cleanup_drops_it(self):
        iso = self.iso()
        iso._route_key = None
        with mock.patch.object(R.BwrapIsolation, "install_key", lambda *a: None):
            iso.home = self.tmp / "floor" / "n-w" / "home"
            iso.install_key(KEY + "\n", {})
        self.assertEqual(iso._route_key, KEY)
        iso._cleaned, iso.relay, iso.lost = False, None, True
        with mock.patch.object(R, "release_pick", lambda n: None), \
                mock.patch.object(R.BwrapIsolation, "cleanup", lambda self: None):
            iso.stop_mirror = lambda: None
            iso.cleanup()
        self.assertIsNone(iso._route_key)

    def test_prepare_tunnel_failure_is_no_model_route(self):
        h = self.host
        with mock.patch.object(R.Host, "master", lambda s: None), mock.patch.object(SB, "ensure_jane", lambda: (1, 1)), \
                mock.patch.object(R.Host, "bash", lambda s, *a, **k: "PREP_OK\nuser=ubuntu\nkernel=x\n"), \
                mock.patch.object(R.Host, "sync_system", lambda s, log=None: None), \
                mock.patch.object(R.Host, "ensure_tree", lambda s, p, log=None: None), \
                mock.patch.object(LN, "ensure_tunnel", side_effect=RuntimeError("tunnel exited rc=255")):
            with self.assertRaises(R.NoModelRoute):
                h.prepare(self.tmp / "floor" / "rt" / "k")
        self.assertNotIn("rt", h.ready)

    def test_pick_skips_a_box_without_a_route_while_another_is_up(self):
        from fleet import state as fstate
        st = {"boxes": {f"i-b{k}": {"campaign": "jh-night", "type": "m8gd.4xlarge", "state": "running",
                                    "ip": f"10.0.0.{k}"} for k in (1, 2)}}
        live = Counter()

        class FH:
            def __init__(self, iid):
                self.id = iid

            def bash(self, script, timeout=60, check=True, what=""):
                assert script == R.LIVE_NIGHTS_SH
                return f"nights={live[self.id]}\n"

        with mock.patch.object(R, "host_for", FH), mock.patch.object(fstate, "load", return_value=st), \
                mock.patch.dict(os.environ, {R.CAMPAIGN_ENV: "jh-night"}):
            os.environ.pop(R.BOX_ENV, None)
            self.assertEqual(R.pick_host().id, "i-b1")
            R._ROUTE_BAD["i-b1"] = time.time()
            self.assertEqual(R.pick_host().id, "i-b2")
            R._ROUTE_BAD["i-b2"] = time.time()            # every box failed lately: the pick is today's
            self.assertEqual(R.pick_host().id, "i-b1")
            R._ROUTE_BAD["i-b1"] = R._ROUTE_BAD["i-b2"] = time.time() - R.ROUTE_BAD_S - 1
            self.assertEqual(R.pick_host().id, "i-b1")

    def test_a_test_host_never_reaches_the_real_tunnel(self):
        """A Host with a runner (tests) and no stubbed stage.box ssh / JH_STAGE_DIR / temp floor: RemoteError before
        any ensure_tunnel, ssh or lock file (Nov 26: the suite once wrote a fake box's record to the live tunnels dir)."""
        boom = mock.Mock(side_effect=AssertionError("the real ensure_tunnel"))
        with mock.patch.object(LN, "ensure_tunnel", boom), mock.patch.object(R, "tree_lock", boom):
            B.set_ssh_runner(None)
            with self.assertRaises(R.RemoteError):
                R.night_route(self.host, KEY, 240)
            B.set_ssh_runner(self.fake.b_ssh)
            with mock.patch.dict(os.environ, {"JH_STAGE_DIR": ""}), self.assertRaises(R.RemoteError):
                R.night_route(self.host, KEY, 240)
            with mock.patch.object(SB, "FLOOR", Path("/data/floor")), self.assertRaises(R.RemoteError):
                R.night_route(self.host, KEY, 240)
        boom.assert_not_called()

    def test_live_count_line_is_pick_hosts_old_line(self):
        old = ("n=0; for f in /data/floor/n-*/.agent/pid; do [ -f \"$f\" ] || continue; P=$(cat \"$f\"); "
               f"{R._guard_pid('P')} && kill -0 \"$P\" 2>/dev/null && n=$((n+1)); done; echo nights=$n")
        self.assertEqual(R.LIVE_NIGHTS_SH, old)



def cmdline(pid) -> list[str]:
    return Path(f"/proc/{int(pid)}/cmdline").read_bytes().decode().split("\0")[:-1]


class TunnelBound(Base):
    """Review F5: a night box's tunnel gets a bound long enough for a whole generation (72 h, in its record); lanes keep
    12 h with the same argv and record; an old record without the field reads as 12 h."""

    def test_lanes_ensure_tunnel_argv_and_record_are_unchanged(self):
        LN.ensure_tunnel(self.box)
        t = R.tunnel_record(self.box.id)
        self.assertEqual(sorted(t), ["ip", "pid", "start", "ts"])
        self.assertEqual(cmdline(t["pid"])[:2], ["timeout", "43200"])
        self.assertEqual(R.tunnel_bound_s(t), 43200)

    def test_night_tunnel_has_the_72_hour_bound_in_argv_and_record(self):
        R.ensure_night_tunnel(self.box)
        t = R.tunnel_record(self.box.id)
        self.assertEqual(R.NIGHT_TUNNEL_BOUND_S, 72 * 3600)
        self.assertEqual(sorted(t), ["bound", "ip", "pid", "start", "ts"])
        self.assertEqual(t["bound"], 72 * 3600)
        self.assertEqual(cmdline(t["pid"])[:2], ["timeout", "259200"])
        self.assertGreater(R.tunnel_left_s(t), 72 * 3600 - 60)

    def test_an_old_record_without_the_field_is_read_as_12_hours(self):
        now = time.time()
        for t in ({"ts": now}, {"ts": now, "bound": None}, {"ts": now, "bound": "x"}, {"ts": now, "bound": -5}):
            self.assertEqual(R.tunnel_bound_s(t), 43200, t)
        self.assertEqual(R.tunnel_bound_s({"ts": now, "bound": 259200}), 259200)
        self.assertAlmostEqual(R.tunnel_left_s({"ts": now - 3600}, now), 11 * 3600)
        self.assertAlmostEqual(R.tunnel_left_s({"ts": now - 3600, "bound": 259200}, now), 71 * 3600)

    def test_a_72_hour_record_is_honoured_at_the_night_start(self):
        """20 h old: past a 12-hour bound, but its record's 72 h leaves 52 h: kept, no re-make."""
        R.ensure_night_tunnel(self.box)
        pf = LN.tunnel_dir() / f"{self.box.id}.json"
        t = json.loads(pf.read_text())
        t["ts"] = int(time.time() - 20 * 3600)
        pf.write_text(json.dumps(t))
        rec = R.night_route(self.host, KEY, 240)
        self.assertEqual(R.tunnel_record(self.box.id)["pid"], t["pid"])
        self.assertEqual((rec["remade"], rec["made"], rec["bound_h"]), ([], False, 72))
        self.assertAlmostEqual(rec["left_min"], 52 * 60, delta=2)
        self.assertAlmostEqual(rec["age_min"], 20 * 60, delta=2)

    def test_an_old_12_hour_tunnel_with_enough_life_is_kept(self):
        LN.ensure_tunnel(self.box)
        t0 = self.age(240 + 31)
        rec = R.night_route(self.host, KEY, 240)
        self.assertEqual(R.tunnel_record(self.box.id)["pid"], t0["pid"])
        self.assertEqual((rec["remade"], rec["made"], rec["bound_h"]), ([], False, 12))

    def test_an_older_stage_lanes_in_the_process_gets_its_12_hour_call(self):
        seen = []
        with mock.patch.object(LN, "ensure_tunnel", lambda box: seen.append(box)):
            R.ensure_night_tunnel(self.box)
        self.assertEqual(seen, [self.box])

    def test_every_night_start_logs_and_records_the_tunnels_age_left_and_bound(self):
        """Hegemon's addition (Nov 26): at every night start one driver-log line with the tunnel's age and what is left
        of its bound, and night.json remote.route fields age_min, left_min, bound_h, made (true / false)."""
        LN.ensure_tunnel(self.box)
        self.age(9 * 60)                                  # an old 12-hour tunnel, 3 h old: 9 h left
        rec = R.night_route(self.host, KEY, 120, night=str(self.tmp / "floor" / "n-aaaa"))
        self.assertEqual((rec["made"], rec["bound_h"]), (False, 12))
        self.assertAlmostEqual(rec["age_min"], 180, delta=2)
        self.assertAlmostEqual(rec["left_min"], 540, delta=2)
        lines = [x for x in self.logs if x.startswith("night n-aaaa: tunnel to jh-night-route: age ")]
        self.assertEqual(len(lines), 1, self.logs)
        self.assertRegex(lines[0], r"age 1(79|80|81) min, 5(39|40|41) min left of its 12 h bound$")
        iso = R.RemoteIsolation.__new__(R.RemoteIsolation)
        iso.host, iso.box_slice, iso.mem_peak, iso.lost, iso.t, iso.gate, iso.pick = self.host, None, None, False, {}, \
            None, {}
        iso.route = rec
        night_json = json.loads(json.dumps({"remote": iso.summary()}))
        self.assertEqual({k: night_json["remote"]["route"][k] for k in ("made", "bound_h")}, {"made": False,
                                                                                             "bound_h": 12})
        self.assertIn("age_min", night_json["remote"]["route"])
        self.assertIn("left_min", night_json["remote"]["route"])
        LN._kill_tunnel(R.tunnel_record(self.box.id))
        os.waitpid(int(R.tunnel_record(self.box.id)["pid"]), 0)
        rec = R.night_route(self.host, KEY, 120, night=str(self.tmp / "floor" / "n-bbbb"))   # dead: made, 72 h
        self.assertEqual((rec["made"], rec["bound_h"]), (True, 72))
        self.assertLess(rec["age_min"], 1)
        lines = [x for x in self.logs if x.startswith("night n-bbbb: tunnel to jh-night-route: age ")]
        self.assertEqual(len(lines), 1)
        self.assertIn("left of its 72 h bound (no live tunnel: made again)", lines[0])
        self.no_key_anywhere()


class RouteLock(Base):
    """Review F2: the per-box lock only around making / re-making the tunnel, never across a model call; a lock not
    taken in time is NoModelRoute (the night waits and tries again), never a plain RemoteError (the devbox fallback)."""

    def lock_path(self) -> Path:
        return SB.FLOOR / "rt" / f".remote-{self.box.id}-tunnel.lock"

    def test_the_route_lock_is_free_during_the_model_checks(self):
        free, orig = [], self.fake.host_run

        def run(argv, data, timeout):
            if argv[-1].endswith("curl --config -"):
                with open(self.lock_path(), "a") as f:
                    try:
                        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        fcntl.flock(f, fcntl.LOCK_UN)
                        free.append(True)
                    except BlockingIOError:
                        free.append(False)
            return orig(argv, data, timeout)
        self.host.runner = run
        self.fake.answers = [False, True]                 # a failed check, one re-make, a second check
        rec = R.night_route(self.host, KEY, 240)
        self.assertEqual(rec["remade"], ["model check failed"])
        self.assertEqual(free, [True, True])

    def test_a_route_lock_timeout_is_no_model_route_never_a_plain_remote_error(self):
        self.lock_path().parent.mkdir(parents=True, exist_ok=True)
        with open(self.lock_path(), "a") as f, mock.patch.object(R, "ROUTE_LOCK_S", 0.0):
            fcntl.flock(f, fcntl.LOCK_EX)                 # another night (or the keeper) holds it
            with self.assertRaises(R.NoModelRoute) as cm:
                R.night_route(self.host, KEY, 240)
        self.assertIn("route lock was held", str(cm.exception))
        self.assertTrue(R.route_bad(self.box.id))
        self.assertEqual([c for c in self.fake.calls if c[0][-1].endswith("curl --config -")], [])

    def test_two_nights_on_one_box_check_at_once(self):
        """A slow model stand-in (2 s): two nights starting on one box together overlap their checks."""
        LN.ensure_tunnel(self.box)
        spans, errs, orig = [], [], self.fake.host_run

        def run(argv, data, timeout):
            if argv[-1].endswith("curl --config -"):
                t0 = time.time()
                time.sleep(2.0)
                spans.append((t0, time.time()))
            return orig(argv, data, timeout)
        self.host.runner = run

        def one(n):
            try:
                R.night_route(self.host, KEY, 240, night=str(self.tmp / "floor" / f"n-{n}"))
            except Exception as e:  # noqa: BLE001
                errs.append(e)
        ths = [threading.Thread(target=one, args=(n,)) for n in ("t1", "t2")]
        t0 = time.time()
        for t in ths:
            t.start()
        for t in ths:
            t.join(timeout=60)
        self.assertEqual(errs, [])
        self.assertEqual(len(spans), 2)
        self.assertLess(max(s for s, _ in spans), min(e for _, e in spans))   # the two model calls overlapped
        self.assertLess(time.time() - t0, 3.8)

    def test_a_check_cut_by_another_nights_remake_is_checked_again_without_a_second_remake(self):
        LN.ensure_tunnel(self.box)
        n, orig = [0], self.fake.host_run

        def run(argv, data, timeout):
            if argv[-1].endswith("curl --config -"):
                n[0] += 1
                if n[0] == 1:
                    R.remake_tunnel(self.box)             # another night re-makes the tunnel during this check
                    return 0, reply(False), b""
            return orig(argv, data, timeout)
        self.host.runner = run
        rec = R.night_route(self.host, KEY, 240)
        self.assertTrue(rec["remade_meanwhile"])
        self.assertEqual(rec["remade"], [])
        self.assertEqual(len(rec["checks"]), 2)


class Starting(Base):
    """Review N1: a night that passed its route check counts as live for every re-make until its agent's pid is up."""

    def test_a_night_past_its_check_counts_as_live_until_its_agent_is_up(self):
        LN.ensure_tunnel(self.box)
        a, b = str(self.tmp / "floor" / "n-aaaa"), str(self.tmp / "floor" / "n-bbbb")
        R.night_route(self.host, KEY, 240, night=a)       # passed, no agent yet
        self.assertEqual(R.starting_nights(self.box.id), 1)
        self.assertEqual(R.starting_nights(self.box.id, a), 0)   # never itself
        old = self.age(20)
        rec = R.night_route(self.host, KEY, 240, night=b)
        self.assertTrue(rec.get("short_kept"))
        self.assertEqual((rec["live"], rec["starting"]), (0, 1))
        self.assertEqual(R.tunnel_record(self.box.id)["pid"], old["pid"])
        R.drop_starting(self.box.id, a)                   # their agents are up (or the nights ended)
        R.drop_starting(self.box.id, b)
        self.age(20)
        rec = R.night_route(self.host, KEY, 240, night=str(self.tmp / "floor" / "n-cccc"))
        self.assertEqual(len(rec["remade"]), 1)

    def test_a_stale_mark_does_not_count_an_unreadable_young_one_does(self):
        d = R._starting_dir(self.box.id)
        d.mkdir(parents=True)
        (d / "n-dead").write_text(json.dumps({"pid": 999999999, "ts": 0, "until": time.time() + 600}))
        (d / "n-old").write_text(json.dumps({"pid": os.getpid(), "ts": 0, "until": time.time() - 1}))
        self.assertEqual(R.starting_nights(self.box.id), 0)
        (d / "n-torn").write_text("{")
        self.assertEqual(R.starting_nights(self.box.id), 1)

    def test_a_failed_route_leaves_no_mark(self):
        self.fake.answers = [False, False]
        with self.assertRaises(R.NoModelRoute):
            R.night_route(self.host, KEY, 240, night=str(self.tmp / "floor" / "n-aaaa"))
        self.assertEqual(R.starting_nights(self.box.id), 0)

    def test_agent_again_checks_the_route_first(self):
        """Re-review B1: the resume's route check runs first; a failed one is recorded and NOT raised (raising reran
        the whole night and lost the first part's passing rehearsal); the resumed part's start goes on."""
        iso = R.RemoteIsolation.__new__(R.RemoteIsolation)
        iso.network, iso.host, iso.cap_min, iso.dir = True, self.host, 240, self.tmp / "floor" / "n-w"
        iso.t, iso.route, iso.route_resume, iso._route_key = {}, None, None, KEY
        R.mark_starting(self.host.id, str(iso.dir))
        order = []

        class Went(Exception):
            pass

        def bash(*a, **k):
            order.append("start")
            raise Went()
        iso.host = mock.Mock(wraps=self.host, id=self.host.id)
        iso.host.bash = bash
        with mock.patch.object(R, "night_route", side_effect=lambda *a, **k: order.append("route") or (_ for _ in ()).throw(
                R.NoModelRoute("night box x: no model through its tunnel (http 529; then timed out)"))):
            with self.assertRaises(Went):                 # past the check: the next step is the resumed part's start
                iso.agent_again(["phi"], timeout_s=60, stdout=None, stderr=None, env={})
        self.assertEqual(order, ["route", "start"])
        self.assertIn("http 529", iso.route_resume["failed"])
        self.assertNotIn(KEY, json.dumps(iso.route_resume))
        self.assertEqual(iso.t["resume_route_s"], iso.route_resume["s"])
        self.assertEqual(R.starting_nights(self.host.id), 0)   # no mark left behind by the failed check

    def test_cleanup_drops_the_mark(self):
        nd = self.tmp / "floor" / "n-w"
        R.mark_starting(self.host.id, str(nd))
        iso = R.RemoteIsolation.__new__(R.RemoteIsolation)
        iso.host, iso.dir, iso._route_key, iso._cleaned, iso.relay, iso.lost = self.host, nd, None, False, None, True
        with mock.patch.object(R, "release_pick", lambda n: None), \
                mock.patch.object(R.BwrapIsolation, "cleanup", lambda self: None):
            iso.stop_mirror = lambda: None
            iso.cleanup()
        self.assertEqual(R.starting_nights(self.host.id), 0)
        self.assertFalse((R._starting_dir(self.host.id) / "n-w").exists())


class Replies(Base):
    """Review N3 / N4: a reply that is not a usable one is a failed check (never an exception that ends the round); a
    key holding `"` or `\\` reaches the gateway intact through curl's config on stdin."""

    def runner_with(self, body: bytes):
        def run(argv, data, timeout):
            self.fake.calls.append((list(argv), data))
            if argv[-1].endswith("curl --config -"):
                return 0, body + b"\nJH_HTTP=200\n", b""
            return 0, b"nights=0\n", b""
        return run

    def test_odd_replies_are_failed_checks_not_exceptions(self):
        for body in (b'{"content": [{"type": "text", "text": "ready"}], "usage": {"input_tokens": null, '
                     b'"output_tokens": 4}}',
                     b'{"content": [{"type": "text", "text": "ready"}], "usage": null}',
                     b'{"content": [null], "usage": {"input_tokens": 3, "output_tokens": 4}}',
                     b'{"content": "ready", "usage": {"input_tokens": "x", "output_tokens": 4}}',
                     b'[1, 2]', b'"ready"', b'null', b'3'):
            self.host.runner = self.runner_with(body)
            ok, why = R.box_model_check(self.host, KEY)
            self.assertFalse(ok, body)
            self.assertNotIn(KEY, why)
        self.host.runner = self.runner_with(b'{"content": [{"type": "text", "text": "ready"}], '
                                            b'"usage": {"input_tokens": null, "output_tokens": 4}}')
        with self.assertRaises(R.NoModelRoute):            # after the one re-make: the round's NoModelRoute path
            R.night_route(self.host, KEY, 240)
        self.host.runner = self.runner_with(b"[1, 2]")
        with self.assertRaises(R.NoModelRoute):
            R.night_route(self.host, KEY, 240)

    @unittest.skipUnless(shutil.which("curl"), "curl not installed")
    def test_a_key_with_a_quote_and_a_backslash_reaches_the_gateway_intact(self):
        odd = 'jh-standin-"quo\\te\\\\back"-' + "z9" * 8   # made up: holds both " and \
        got: dict = {}

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                got["x-api-key"] = self.headers.get("x-api-key")
                got["auth"] = self.headers.get("Authorization")
                got["body"] = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)))
                out = b'{"content": [{"type": "text", "text": "ready"}], "usage": {"input_tokens": 3, "output_tokens": 1}}'
                self.send_response(200)
                self.send_header("Content-Length", str(len(out)))
                self.end_headers()
                self.wfile.write(out)
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        try:
            cfg = R.check_config(odd, f"http://127.0.0.1:{srv.server_address[1]}/v1/messages")
            r = subprocess.run(["curl", "--config", "-"], input=cfg, capture_output=True, timeout=60)
        finally:
            srv.shutdown()
            srv.server_close()
        self.assertEqual(r.returncode, 0)
        self.assertIn(b"JH_HTTP=200", r.stdout)
        self.assertEqual(got["x-api-key"], odd)           # curl's own unescaping gave the key back, byte for byte
        self.assertEqual(got["auth"], "Bearer " + odd)
        self.assertEqual((got["body"]["model"], got["body"]["system"]), ("claude-opus-5-5", R.CHECK_SYSTEM))
        self.assertNotIn(odd, " ".join(r.args))
        with self.assertRaises(ValueError):               # a control character still cannot go into a header
            R.check_config("jh-standin\nkey", "http://127.0.0.1:1/")


class PickLimit(Base):
    """Review F1 / F4: a box whose tunnel could not be made in prepare is skipped like one whose check failed; skipping
    a box keeps the per-box limit (exam night_slots.per_box): with every other box at it, the night waits for room."""

    def setUp(self):
        super().setUp()
        exam = self.tmp / "exam.json"
        exam.write_text(json.dumps({"night_slots": {"per_box": 2}}))
        self.sleeps: list[float] = []
        self.on_sleep = lambda: None
        self.live = Counter()
        fake_time = types.SimpleNamespace(time=time.time, sleep=self.sleep, strftime=time.strftime, gmtime=time.gmtime)
        for p in (mock.patch.dict(os.environ, {"JH_EXAM": str(exam), R.CAMPAIGN_ENV: "jh-night"}),
                  mock.patch.object(R, "time", fake_time)):
            p.start()
            self.patches.append(p)
        os.environ.pop(R.BOX_ENV, None)

    def sleep(self, s):
        self.sleeps.append(s)
        if len(self.sleeps) > 20:
            raise AssertionError("waited too long")
        self.on_sleep()

    def pick(self, boxes, night=None, info=None):
        from fleet import state as fstate
        st = {"boxes": {iid: {"campaign": "jh-night", "type": "m8gd.4xlarge", "state": "running",
                              "ip": f"10.0.0.{k}"} for k, iid in enumerate(boxes, 1)}}
        live = self.live

        class FH:
            def __init__(self, iid):
                self.id = iid

            def bash(self, script, timeout=60, check=True, what=""):
                return f"nights={live[self.id]}\n"
        with mock.patch.object(R, "host_for", FH), mock.patch.object(fstate, "load", return_value=st):
            return R.pick_host(night=night, cap_min=120, info=info).id

    def placed(self) -> Counter:
        with R._placements(write=False) as d:
            return Counter(str(v["box"]) for v in d.values())

    def test_per_box_limit_reads_the_exam(self):
        self.assertEqual(R.per_box_limit(), 2)
        with mock.patch.dict(os.environ, {"JH_EXAM": str(Path(R.__file__).resolve().parents[1] / "pack" / "exams"
                                                         / "lineage-11.json")}):
            self.assertEqual(R.per_box_limit(), 6)
        (self.tmp / "e2.json").write_text("{}")
        with mock.patch.dict(os.environ, {"JH_EXAM": str(self.tmp / "e2.json")}):
            self.assertIsNone(R.per_box_limit())
        with mock.patch.dict(os.environ, {"JH_EXAM": str(self.tmp / "missing.json")}):
            self.assertIsNone(R.per_box_limit())

    def test_prepare_tunnel_failure_marks_the_box_so_the_retry_goes_elsewhere(self):
        h = self.host                                     # i-0route
        with mock.patch.object(R.Host, "master", lambda s: None), mock.patch.object(SB, "ensure_jane", lambda: (1, 1)), \
                mock.patch.object(R.Host, "bash", lambda s, *a, **k: "PREP_OK\nuser=ubuntu\nkernel=x\n"), \
                mock.patch.object(R.Host, "sync_system", lambda s, log=None: None), \
                mock.patch.object(R.Host, "ensure_tree", lambda s, p, log=None: None), \
                mock.patch.object(LN, "ensure_tunnel", side_effect=RuntimeError("tunnel exited rc=255")):
            with self.assertRaises(R.NoModelRoute):
                h.prepare(self.tmp / "floor" / "rt" / "k")
        self.assertTrue(R.route_bad(h.id))
        self.assertEqual(self.pick([h.id, "i-0zzz"], night=str(self.tmp / "floor" / "n-1")), "i-0zzz")

    def test_skipping_a_bad_box_keeps_the_per_box_limit_and_waits_for_room(self):
        R._ROUTE_BAD["i-b1"] = time.time()
        self.live.update({"i-b2": 2, "i-b3": 2})          # both boxes with a route at the limit (2)

        def a_night_ends():
            self.live["i-b3"] = 1
        self.on_sleep = a_night_ends
        info: dict = {}
        got = self.pick(["i-b1", "i-b2", "i-b3"], night=str(self.tmp / "floor" / "n-1"), info=info)
        self.assertEqual(got, "i-b3")
        self.assertEqual(self.sleeps, [R.PICK_WAIT_POLL_S])
        self.assertEqual(info["skipped"], ["i-b1"])
        self.assertIn("waited_s", info)
        self.assertTrue(any("waiting for room" in x for x in self.logs))

    def test_one_good_box_left_records_its_placements_and_the_limit_holds(self):
        R._ROUTE_BAD["i-b1"] = time.time()
        n1, n2, n3 = (str(self.tmp / "floor" / f"n-{k}") for k in (1, 2, 3))
        self.assertEqual(self.pick(["i-b1", "i-b2"], night=n1), "i-b2")
        self.assertEqual(self.pick(["i-b1", "i-b2"], night=n2), "i-b2")
        self.assertEqual(self.placed(), Counter({"i-b2": 2}))
        self.on_sleep = lambda: R.release_pick(n1)        # the first night ends while the third waits
        self.assertEqual(self.pick(["i-b1", "i-b2"], night=n3), "i-b2")
        self.assertEqual(self.sleeps, [R.PICK_WAIT_POLL_S])
        self.assertEqual(self.placed(), Counter({"i-b2": 2}))

    def test_without_a_skipped_box_the_pick_is_as_before(self):
        self.live.update({"i-b1": 2, "i-b2": 2})          # at the limit, nothing skipped: the round's slots decide
        self.assertEqual(self.pick(["i-b1", "i-b2"], night=str(self.tmp / "floor" / "n-1")), "i-b1")
        self.assertEqual(self.sleeps, [])
        self.assertEqual(self.pick(["i-b1"]), "i-b1")     # one box: no file, no limit
        R._ROUTE_BAD["i-b1"] = R._ROUTE_BAD["i-b2"] = time.time()   # every box failed lately: today's pick
        self.assertEqual(self.pick(["i-b1", "i-b2"]), "i-b1")
        self.assertEqual(self.sleeps, [])


if __name__ == "__main__":
    unittest.main()
