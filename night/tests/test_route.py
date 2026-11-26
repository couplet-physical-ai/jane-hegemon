"""jh-tunnel-night (Nov 26): a remote night's route to the model, checked right before Jane starts (night/remote.py
night_route, called by RemoteIsolation.agent).

1. The tunnel: ensure_tunnel every night (a dead one is made again); a tunnel that reaches its 12-hour bound before the
   night's cap + 30 min is re-made when no other night is live on the box, kept (and logged) when one is.
2. One model call from the box through its own tunnel, the key on ssh's stdin only (never an argv, a file or a log):
   a failure -> one re-make and one more call -> NoModelRoute (the box is then skipped by pick_host for a while).
A stand-in tunnel process (a local sleeper started by stage/lanes.py's own ensure_tunnel through a stand-in ssh
command), stubbed box ssh (B.set_ssh_runner) and a Host runner that plays the box. No network, no box, no model."""
import json
import os
import shutil
import sys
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
        """The recorded tunnel as if it had left_min minutes to its 12-hour bound."""
        pf = LN.tunnel_dir() / f"{self.box.id}.json"
        t = json.loads(pf.read_text())
        t["ts"] = int(time.time() - R.TUNNEL_BOUND_S + 60 * left_min)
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
        self.assertGreater(rec["left_min"], 700)
        self.assertEqual(rec["remade"], [])
        self.assertEqual(rec["made"], "no tunnel: made")
        self.assertEqual(len(rec["checks"]), 1)
        self.assertEqual(rec["ssh_calls"], 1)            # the model check only
        LN._kill_tunnel(t)
        os.waitpid(int(t["pid"]), 0)
        rec = R.night_route(self.host, KEY, 240)
        self.assertEqual(rec["made"], "no live tunnel: made again")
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
        self.assertGreater(rec["left_min"], 700)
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


if __name__ == "__main__":
    unittest.main()
