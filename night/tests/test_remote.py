"""Remote nights (JH_NIGHT_REMOTE=1, night/remote.py, docs/operations/remote-nights.md) offline: the flag-off path is
the devbox's, byte for byte; with the flag the sandbox argv is the devbox's argv, and ssh / rsync / the spool mirror /
the gate's outputs move what they should, how they should. A fake box (a temp dir driven by the real box-side helper
scripts run locally); no network, no sudo, no box."""
import base64
import json
import os
import py_compile
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from night import run as NRUN
from night import sandbox as SB
from stage import box as B
from ci import withheld as WH

REPO = Path(__file__).resolve().parents[2]


class Stop(Exception):
    pass


def box():
    return B.Box(id="i-0night", ip="10.9.9.5", name="jh-jh-night-1", region="us-east-1", type="m8g.4xlarge",
                 usd_h=0.265)


class FlagOff(unittest.TestCase):
    """Unset (or anything but "1"): run_night builds the devbox's BwrapIsolation and never imports night.remote."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.env = mock.patch.dict(os.environ, {"FLEET_DIR": str(self.tmp / "fleet")})
        self.env.start()

    def tearDown(self):
        self.env.stop()

    def built(self, flag):
        from veil.tests.fixtures import make_day, make_library
        rd = self.tmp / "runs" / "lineage-1" / "rounds" / "c1"
        make_day(rd / "shifts" / "day", n=2)
        lib = make_library(self.tmp / "lib")
        seen = []

        def prep(iso, night_dir):
            seen.append(iso)
            raise Stop

        env = {k: v for k, v in os.environ.items() if k != "JH_NIGHT_REMOTE"}
        if flag is not None:
            env["JH_NIGHT_REMOTE"] = flag
        with mock.patch.dict(os.environ, env, clear=True), \
                mock.patch.object(SB, "stage_runtime", return_value=self.tmp / "rt"), \
                mock.patch.object(NRUN.BwrapIsolation, "prepare", autospec=True, side_effect=prep):
            if flag == "1":
                from night import remote as R
                ctx = mock.patch.object(R.RemoteIsolation, "prepare", autospec=True, side_effect=prep)
            else:
                ctx = mock.patch.object(NRUN, "log")
            with ctx, self.assertRaises(Stop):
                NRUN.run_night(rd, lib, [rd / "shifts" / "day"], None, {"night_max_min": 30}, lambda *a: {},
                               driver={"floor_root": str(self.tmp / "floor")})
        return seen[0]

    def test_unset_and_not_one_build_the_devbox_isolation(self):
        for flag in (None, "", "0", "true", "yes"):
            iso = self.built(flag)
            self.assertIs(type(iso), NRUN.BwrapIsolation, flag)
            self.assertFalse(getattr(iso, "remote", False))

    def test_one_builds_the_remote_isolation(self):
        from night import remote as R
        iso = self.built("1")
        self.assertIs(type(iso), R.RemoteIsolation)
        self.assertIsInstance(iso, NRUN.BwrapIsolation)   # every isinstance(BwrapIsolation) branch of run.py holds
        self.assertTrue(iso.remote)

    def test_flag_off_never_imports_the_module(self):
        code = ("import os, sys; os.environ.pop('JH_NIGHT_REMOTE', None); import night.run, night.jlbuild, stage.round; "
                "print('night.remote' in sys.modules)")
        r = subprocess.run([sys.executable, "-c", code], cwd=str(REPO), capture_output=True, text=True, timeout=120,
                           env={**os.environ, **WH.lineage1_env(), "JH_ROOT": os.environ.get("JH_ROOT", "/tmp/jh-ci-sim")})
        self.assertEqual(r.stdout.strip().splitlines()[-1], "False", r.stderr[-800:])

    def test_local_and_devbox_isolations_have_no_remote_mark(self):
        """run.py's remote branches are `getattr(isolation, "remote", False)`: False for both existing isolations."""
        self.assertFalse(hasattr(NRUN.BwrapIsolation(Path("/x")), "remote"))
        self.assertFalse(hasattr(NRUN.LocalIsolation(), "remote"))

    def test_run_py_branches_are_all_guarded(self):
        """run.py reaches night/remote.py in one place, behind the flag; every other remote line is behind the
        isolation's remote mark (absent on BwrapIsolation and LocalIsolation)."""
        src = (REPO / "night" / "run.py").read_text().splitlines()
        imp = [i for i, x in enumerate(src) if "night.remote" in x and "import" in x]
        self.assertEqual(len(imp), 1)
        self.assertEqual(src[imp[0] - 1].strip(), 'if os.environ.get("JH_NIGHT_REMOTE") == "1" and not '
                                                  'drv.get("force_local"):   # sandbox + code gate on a night box')
        calls = [x for x in src if any(m in x for m in ("isolation.night_slice(", "isolation.prepare_cache(",
                                                         "isolation.gate_box(", "isolation.summary(", ".remove()"))]
        self.assertEqual(len(calls), 6)
        for i, x in enumerate(src):
            if any(m in x for m in ("isolation.prepare_cache(", "isolation.gate_box(", "isolation.summary(",
                                    "isolation.remove()", "iso.remove()")):
                ctx = "\n".join(src[max(0, i - 3):i + 1])
                self.assertIn('getattr(', ctx, x)
                self.assertIn('"remote", False)', ctx, x)


class DevboxCap(unittest.TestCase):
    def test_remote_lifts_the_devbox_night_cap(self):
        from stage import round as R
        run = Path(tempfile.mkdtemp())
        (run / "capacity.json").write_text(json.dumps({"nights_max": 6}))
        with mock.patch.dict(os.environ, {"JH_NIGHT_SLICE": "jh-lineage-6.slice"}):
            os.environ.pop("JH_NIGHT_REMOTE", None)
            self.assertTrue(R.devbox_nights())
            self.assertEqual(R.night_cap(run), 2)                     # flag off: the devbox cap, as before
            for v in ("0", ""):
                os.environ["JH_NIGHT_REMOTE"] = v
                self.assertEqual(R.night_cap(run), 2)
            os.environ["JH_NIGHT_REMOTE"] = "1"
            self.assertFalse(R.devbox_nights())
            self.assertEqual(R.night_cap(run), 6)                     # the plan's nights_max
            self.assertIsNone(R.night_cap(run / "nowhere"))           # no plan: no cap
            os.environ.pop("JH_NIGHT_REMOTE")

    def test_lineage_sh_passes_the_flag_only_when_set(self):
        sh = (REPO / "scripts" / "lineage.sh").read_text()
        self.assertIn('if [ "${JH_NIGHT_REMOTE:-}" = "1" ]; then', sh)
        self.assertIn("--setenv=JH_NIGHT_REMOTE=1", sh)
        self.assertEqual(sh.count("JH_NIGHT_REMOTE=1"), 2)


class Helpers(unittest.TestCase):
    def test_box_side_scripts_compile(self):
        from night import remote as R
        d = Path(tempfile.mkdtemp())
        for name, src in R.HELPER_FILES.items():
            p = d / name
            p.write_text(src)
            py_compile.compile(str(p), doraise=True)
        s = R.helpers_script()
        self.assertIn(R.HELPER_VERSION, s)
        self.assertTrue(s.rstrip().endswith("echo HELPERS_OK"))

    def test_prepare_script(self):
        from night import remote as R
        s = R.prep_script(1002, 1002, (1001, 1001))
        for want in ("useradd -m -u 1002 -g 1002", "groupadd -g 1002 jane", "chown 1001:1001 /data/floor",
                     "loginctl enable-linger", "apt-daily.timer", "timeout 1800 flock 9", "/etc/ld.so.cache",
                     "/etc/ssl", "PREP_OK"):
            self.assertIn(want, s)
        for banned in ("MemoryMax", "CPUQuota", "ulimit", "docker", "pkill", "killall"):
            self.assertNotIn(banned, s)

    def test_text_like_subprocess(self):
        from night import remote as R
        self.assertEqual(R._text(b"a\r\nb\rc\n"), "a\nb\nc\n")


class FakeHost:
    """A Host whose runner records argv and plays the box: the helpers run locally with box paths mapped under root."""

    def __init__(self, root: Path):
        from night import remote as R
        self.R = R
        self.root = root
        self.calls = []
        self.host = R.Host(box(), runner=self.run)
        self.host.ready.update(user="ubuntu", rt="x")
        self.canned = {}

    def map(self, p: str) -> str:
        return str(self.root) + p if p.startswith("/") else p

    def run(self, argv, data, timeout):
        self.calls.append((argv, data, timeout))
        remote = argv[-1] if "ssh" in argv else None
        if remote is None:   # rsync
            return 0, b"", b""
        for k, v in self.canned.items():
            if k in remote:
                return v(argv, data) if callable(v) else v
        if "sync.py" in remote:
            night = remote.split()[-1]
            src = self.R.SYNC_PY.replace("os.chown(", "(lambda *a: None)(")
            r = subprocess.run([sys.executable, "-c", src, self.map(night)], input=data, capture_output=True,
                               timeout=60)
            return r.returncode, r.stdout, r.stderr
        if "stat.py" in remote:
            globs = [self.map(g) for g in json.loads(data)]
            r = subprocess.run([sys.executable, "-c", self.R.STAT_PY], input=json.dumps(globs).encode(),
                               capture_output=True, timeout=60)
            out = {p[len(str(self.root)):]: v for p, v in json.loads(r.stdout).items()}
            return 0, json.dumps(out).encode(), b""
        if "sudo -n cat -- " in remote:
            p = remote.split("sudo -n cat -- ", 1)[1].strip().strip("'")
            return 0, Path(self.map(p)).read_bytes(), b""
        return 0, b"", b""


class RemoteBits(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.env = mock.patch.dict(os.environ, {"FLEET_DIR": str(self.tmp / "fleet")})
        self.env.start()
        from night import remote as R
        self.R = R
        # jh-tunnel-night: agent()'s route step (ensure_tunnel, a box-side model call) is night/tests/test_route.py's
        self.route = mock.patch.object(R, "night_route", lambda *a, **k: {"s": 0.0})
        self.route.start()

    def tearDown(self):
        self.route.stop()
        self.env.stop()

    def test_ssh_is_batch_bounded_and_multiplexed(self):
        h = self.R.Host(box())
        a = h.argv("true", 30)
        j = " ".join(a)
        for want in ("BatchMode=yes", "ConnectTimeout=", "ServerAliveInterval=15", "StrictHostKeyChecking=accept-new",
                     "IdentitiesOnly=yes", f"ControlPath={h.cpath}", "ControlMaster=no", "ubuntu@10.9.9.5"):
            self.assertIn(want, j)
        self.assertEqual(a[0], "timeout")
        self.assertEqual(a[-1], "timeout 30 true")
        self.assertNotIn("ControlPath", " ".join(h.argv("true", 30, control=False)))

    def test_rsync_keeps_owners_by_number_as_root(self):
        h = self.R.Host(box())
        a = h.rsync_argv(["/data/floor/n-1/./work/"], "/data/floor/n-1/", timeout=600, local_sudo=True,
                         extra=["--relative"])
        self.assertEqual(a[:4], ["timeout", "600", "sudo", "-n"])
        for want in ("-aH", "--numeric-ids", "--rsync-path=sudo -n rsync", "--delete", "--relative", "--timeout=120"):
            self.assertIn(want, a)
        e = a[a.index("-e") + 1]
        self.assertIn("BatchMode=yes", e)
        self.assertNotIn("ControlPath", e)        # root here must not ride our master
        self.assertEqual(a[-1], "ubuntu@10.9.9.5:/data/floor/n-1/")
        self.assertIn("ControlPath", h.rsync_argv(["x/"], "/y/", timeout=60)[-3])

    def test_tree_sync_is_one_at_a_time_across_processes(self):
        """Nov 21: two round processes rsynced one runtime tree to the box at once (rc 23). tree_lock is a local flock
        per (box, tree): a second holder waits, and a holder past timeout_s gets RemoteError (devbox fallback)."""
        import multiprocessing as mp
        floor = self.tmp / "floor"
        with mock.patch.object(self.R.SB, "FLOOR", floor):
            with self.R.tree_lock("i-x", "abc"):
                ctx = mp.get_context("fork")
                q = ctx.Queue()

                def other():
                    try:
                        with self.R.tree_lock("i-x", "abc", timeout_s=1.5):
                            q.put("got")
                    except self.R.RemoteError as e:
                        q.put(f"err {e}")

                p = ctx.Process(target=other)
                p.start()
                p.join(10)
                self.assertTrue(q.get(timeout=5).startswith("err "))
                with self.R.tree_lock("i-x", "other-tree", timeout_s=1):   # another tree: not blocked
                    pass
            p = ctx.Process(target=other)
            p.start()
            p.join(10)
            self.assertEqual(q.get(timeout=5), "got")
            self.assertTrue((floor / "rt" / ".remote-i-x-abc.lock").exists())

    def test_box_side_writers_use_their_own_tmp_names(self):
        """Nov 21: two nights put rt/passwd at once through put.py's fixed `.jhn-tmp` (FileNotFoundError on replace);
        every box-side writer of a shared path now uses a per-process tmp name, and the system sync holds tree_lock."""
        self.assertIn('".jhn-tmp-" + str(os.getpid())', self.R.PUT_PY)
        self.assertNotIn('p + ".jhn-tmp"\n', self.R.PUT_PY)
        self.assertIn(".tmp.$$", self.R.helpers_script())
        import inspect
        self.assertIn('tree_lock(self.id, "system")', inspect.getsource(self.R.Host.sync_system))

    def test_usr_sync_skips_kernel_headers_and_forces_type_changes(self):
        """Nov 24: a /usr/src/linux-headers-* symlink clash failed `night.remote check` once on the night box."""
        fh = FakeHost(self.tmp)
        fh.host.ready.pop("stamp", None)
        fh.host._sync_system("stamp-x", log=lambda *_a: None)
        usr = next(a for a, _d, _t in fh.calls if "rsync" in a and "/usr/" in a)
        self.assertIn("--force", usr)
        self.assertIn("--exclude=/src/linux-headers-*", usr)
        self.assertLess(usr.index("--exclude=/src/linux-headers-*"), usr.index("/usr/"))
        etc = next(a for a, _d, _t in fh.calls if "rsync" in a and "/usr/" not in a)
        self.assertNotIn("--exclude=/src/linux-headers-*", etc)

    def test_push_paths_relative_sources(self):
        fh = FakeHost(self.tmp)
        base = self.tmp / "floor" / "n-1"
        for p in ("work", "home", "spool"):
            (base / p).mkdir(parents=True)
        (base / "gw").mkdir()
        fh.host.push_paths([base / "work", base / "home"], base)
        argv = fh.calls[-1][0]
        self.assertIn(f"{base}/./work/", argv)
        self.assertIn(f"{base}/./home/", argv)
        self.assertEqual(argv[-1], f"ubuntu@10.9.9.5:{base}/")

    def test_put_files_never_on_an_argv(self):
        fh = FakeHost(self.tmp)
        fh.canned["put.py"] = (0, b"PUT_OK\n", b"")
        fh.host.put_files([{"path": "/data/floor/n-1/home/.phi/gateway.key", "data": b"sk-secret\n", "mode": 0o600,
                            "uid": 1002, "gid": 1002}])
        argv, data, _ = fh.calls[-1]
        self.assertNotIn("sk-secret", " ".join(argv))
        q = json.loads(data)
        self.assertEqual(base64.b64decode(q["files"][0]["b64"]), b"sk-secret\n")
        self.assertEqual(q["files"][0]["mode"], 0o600)

    def iso(self, fh, network=True):
        R = self.R
        rt = self.tmp / "floor" / "rt" / "abc"
        (rt / "py" / "lib" / "python3.12").mkdir(parents=True, exist_ok=True)
        nd = self.tmp / "floor" / "n-0123456789"
        iso = R.RemoteIsolation(rt, network=network, host=fh.host)
        iso.dir = nd
        iso.work, iso.home, iso.spool = nd / "work", nd / "home", nd / "spool"
        iso.uid, iso.gid = 1002, 1002
        for d in (iso.work, iso.home, iso.spool / "req", iso.spool / "resp", nd / "gw"):
            d.mkdir(parents=True, exist_ok=True)
        boxnd = Path(fh.map(str(nd)))
        for d in ("spool/req", "spool/resp", ".agent", "gw"):
            (boxnd / d).mkdir(parents=True, exist_ok=True)
        return iso, boxnd

    def test_handover_builds_the_devbox_sandbox_then_pushes_by_number(self):
        """The remote Sandbox IS BwrapIsolation.handover's (same binds, env, slice); then one rsync of the parts."""
        fh = FakeHost(self.tmp)
        fh.canned["put.py"] = (0, b"PUT_OK\n", b"")
        iso, _ = self.iso(fh)
        dev = NRUN.BwrapIsolation(iso.rt)
        for x in (iso, dev):
            x.dir, x.work, x.home, x.spool, x.uid, x.gid = iso.dir, iso.work, iso.home, iso.spool, 1002, 1002
            x.extra_ro = ((self.tmp / "floor" / "rt" / "rust-k", "/opt/rust"),)
            x.extra_rw = ((iso.dir / "cache", "/cache"),)
            x.extra_env = (("CARGO_BUILD_JOBS", "4"),)
            x.extra_slice = "jh-lineage-6-n0123456789.slice"
        (self.tmp / "floor" / "rt" / "rust-k").mkdir(parents=True)
        with mock.patch.object(SB, "chown_tree"), mock.patch.object(NRUN.subprocess, "run"), \
                mock.patch.object(SB.Sandbox, "write_identity"), \
                mock.patch.object(SB, "FLOOR", self.tmp / "floor"), \
                mock.patch.object(self.R.SB, "FLOOR", self.tmp / "floor"):
            dev.handover()
            fh.canned["test -f"] = (0, b"HAVE\n", b"")
            iso.handover()
        self.assertEqual(iso.sandbox, dev.sandbox)
        cmd = ["/opt/phi/phi", "-p", "hello"]
        self.assertEqual(iso.sandbox.argv(cmd, network=True, timeout_s=7230, env={"TZ": "x"}),
                         dev.sandbox.argv(cmd, network=True, timeout_s=7230, env={"TZ": "x"}))
        rs = [c[0] for c in fh.calls if "rsync" in c[0]]
        self.assertTrue(any(f"{iso.dir}/./work/" in a and f"{iso.dir}/./spool/" in a and "--numeric-ids" in a
                            and a[2:4] == ["sudo", "-n"] for a in rs), rs)

    def test_remote_sandbox_scope_gets_the_box_cap_d96(self):
        """D96 (D92 erratum): Jane's own scope on the box is MemoryMax=8G (the box's cap), not the devbox's 3G; the devbox
        sandbox keeps 3G; the code gate's sandboxes on the box get 8G too."""
        fh = FakeHost(self.tmp)
        fh.canned["put.py"] = (0, b"PUT_OK\n", b"")
        iso, _ = self.iso(fh)
        dev = NRUN.BwrapIsolation(iso.rt)
        for x in (iso, dev):
            x.dir, x.work, x.home, x.spool, x.uid, x.gid = iso.dir, iso.work, iso.home, iso.spool, 1002, 1002
            x.extra_slice = "jh-lineage-7-n0123456789.slice"
        env = {"JH_NIGHT_MEMORY_MAX": "3G", "JH_NIGHT_SLICE": "jh-lineage-7.slice"}
        with mock.patch.dict(os.environ, env), mock.patch.object(SB, "chown_tree"), \
                mock.patch.object(NRUN.subprocess, "run"), mock.patch.object(SB.Sandbox, "write_identity"), \
                mock.patch.object(SB, "FLOOR", self.tmp / "floor"), mock.patch.object(self.R.SB, "FLOOR", self.tmp / "floor"):
            dev.handover()
            fh.canned["test -f"] = (0, b"HAVE\n", b"")
            iso.handover()
            cmd = ["/opt/phi/phi", "-p", "hello"]
            self.assertIn("MemoryMax=8G", iso.sandbox.argv(cmd, network=True, timeout_s=60))
            self.assertIn("MemoryMax=3G", dev.sandbox.argv(cmd, network=True, timeout_s=60))
            self.assertNotIn("MemoryMax=3G", iso.sandbox.argv(cmd, network=True, timeout_s=60))
            self.assertEqual(SB.memory_scope("x.slice"), SB.memory_scope("x.slice", None))   # unchanged default
            self.assertIn("MemoryMax=3G", SB.memory_scope("x.slice"))

    def test_agent_ships_the_devbox_argv_byte_for_byte(self):
        fh = FakeHost(self.tmp)
        puts = []

        def put(argv, data):
            puts.append(json.loads(data))
            return 0, b"PUT_OK\n", b""
        fh.canned["put.py"] = put
        fh.canned["bash -s"] = (0, b"pid=4242\nrc=\n", b"")
        iso, _ = self.iso(fh)
        iso.sandbox = SB.Sandbox(rt=iso.rt, work=iso.work, home=iso.home, uid=1002, gid=1002, gw_dir=iso.dir / "gw",
                                 rw=[(iso.spool, iso.spool_inside)])
        cmd = ["/opt/phi/phi", "-p", "--system-prompt", "x" * 200000, "go"]   # longer than one ssh argv may be
        with mock.patch.object(SB.Sandbox, "write_identity"), mock.patch.object(iso, "start_mirror"):
            p = iso.agent(cmd, timeout_s=600, stdout=None, stderr=None, env={"TZ": "America/New_York"})
        want = iso.sandbox.argv(cmd, network=True, timeout_s=600, env={"TZ": "America/New_York"})
        got = json.loads(base64.b64decode(puts[0]["files"][0]["b64"]))["argv"]
        self.assertEqual(got, want)
        self.assertEqual(puts[0]["files"][0]["mode"], 0o600)
        self.assertEqual(p.pid, 4242)
        script = [c[1].decode() for c in fh.calls if c[0][-1].endswith("bash -s")][-1]
        self.assertIn("unshare --mount --propagation private", script)
        self.assertIn(f"relay.py {iso.dir}/gw/gw.sock 127.0.0.1 18443", script)
        self.assertIn("setsid -f", script)
        for c in fh.calls:
            self.assertLess(len(" ".join(c[0])), 8000)   # the big argv travels as a file, never on the ssh line

    def test_agent_drops_the_starting_mark_once_its_pid_is_up(self):
        """jh-tunnel-night review N1: a night past its route check counts as live (night_route's mark_starting) until its
        agent's pid is up on the box; from then pick_host's live line counts it and the mark goes."""
        R = self.R
        fh = FakeHost(self.tmp)
        fh.canned["put.py"] = (0, b"PUT_OK\n", b"")
        seen = []

        def bash(argv, data):
            seen.append(R.starting_nights(fh.host.id))
            return 0, b"pid=4242\nrc=\n", b""
        fh.canned["bash -s"] = bash
        iso, _ = self.iso(fh)
        iso.sandbox = SB.Sandbox(rt=iso.rt, work=iso.work, home=iso.home, uid=1002, gid=1002, gw_dir=iso.dir / "gw",
                                 rw=[(iso.spool, iso.spool_inside)])

        def route(host, key, cap, night=None):
            R.mark_starting(host.id, night)
            return {"s": 0.0}
        with mock.patch.object(SB, "FLOOR", self.tmp / "floor"), mock.patch.object(R, "night_route", route), \
                mock.patch.object(SB.Sandbox, "write_identity"), mock.patch.object(iso, "start_mirror"):
            p = iso.agent(["/opt/phi/phi", "-p", "go"], timeout_s=600, stdout=None, stderr=None, env={})
            self.assertEqual(p.pid, 4242)
            self.assertTrue(seen and all(n == 1 for n in seen), seen)   # counted while Jane was being started
            self.assertEqual(R.starting_nights(fh.host.id), 0)          # her pid is up: the mark is gone

    def test_mirror_both_ways(self):
        """Driver files in (not req, not .tmp; deletions too), Jane's requests out (owner and mode kept), the agent's
        output appended, the rc only once the output is drained."""
        fh = FakeHost(self.tmp)
        iso, boxnd = self.iso(fh)
        out, err = open(self.tmp / "phi.jsonl", "wb"), open(self.tmp / "err.log", "wb")
        iso.proc = self.R.RemoteProc(iso, 4242, out, err)
        iso.relay = self.R.RemoteRelay()
        (iso.spool / "resp" / "a1.json").write_text('{"id": "a1"}')
        (iso.spool / "resp" / "b2.tmp").write_text("partial")
        (iso.spool / "status.json").write_text('{"left": 3}')
        (iso.spool / "train" / "resp").mkdir(parents=True)
        (boxnd / "spool" / "req" / "r9.json").write_text('{"id": "r9"}')
        os.chmod(boxnd / "spool" / "req" / "r9.json", 0o640)
        (boxnd / "spool" / "req" / "r9.tmp").write_text("{")
        (boxnd / ".agent" / "out").write_bytes(b'{"type":"x"}\n' * 3)
        (boxnd / ".agent" / "relay.json").write_text(json.dumps({"connections": 2, "bytes_up": 10, "bytes_down": 99,
                                                                 "errors": 0}))
        landed = []
        with mock.patch.object(self.R, "land_file", side_effect=lambda d, data, mode, uid, gid, inbox:
                               landed.append((str(d), data, mode))):
            iso._tick()
            self.assertEqual((boxnd / "spool" / "resp" / "a1.json").read_text(), '{"id": "a1"}')
            self.assertFalse((boxnd / "spool" / "resp" / "b2.tmp").exists())
            self.assertTrue((boxnd / "spool" / "train" / "resp").is_dir())
            self.assertEqual((boxnd / "spool" / "status.json").read_text(), '{"left": 3}')
            self.assertEqual(landed, [(str(iso.spool / "req" / "r9.json"), b'{"id": "r9"}', 0o640)])
            self.assertEqual((self.tmp / "phi.jsonl").read_bytes(), b'{"type":"x"}\n' * 3)
            self.assertIsNone(iso.proc.poll())
            self.assertEqual(iso.relay.stats["bytes_down"], 99)
            # the driver's file goes away -> gone on the box; Jane's request is not landed twice; the rc arrives
            (iso.spool / "resp" / "a1.json").unlink()
            (boxnd / ".agent" / "out").write_bytes(b'{"type":"x"}\n' * 4)
            (boxnd / ".agent" / "rc").write_text("0")
            iso._tick()
            self.assertFalse((boxnd / "spool" / "resp" / "a1.json").exists())
            self.assertEqual(len(landed), 1)
            self.assertEqual(iso.proc.poll(), 0)
            self.assertEqual((self.tmp / "phi.jsonl").read_bytes(), b'{"type":"x"}\n' * 4)

    def test_sync_refuses_req_dirs_and_escapes(self):
        fh = FakeHost(self.tmp)
        iso, boxnd = self.iso(fh)
        for rel in ("spool/req/x.json", "spool/../etc/passwd", "work/lib/x", "spool/train/req/y.json", "/etc/x"):
            ans = iso._ask({"push": [{"rel": rel, "b64": "eA==", "mode": 420, "uid": os.getuid(), "gid": os.getgid()}]})
            self.assertEqual(ans["pushed"], ["refused"], rel)

    def test_box_loss_fails_the_night(self):
        fh = FakeHost(self.tmp)
        fh.canned["sync.py"] = (255, b"", b"ssh: connect to host 10.9.9.5 port 22: Connection timed out")
        iso, _ = self.iso(fh)
        iso.proc = self.R.RemoteProc(iso, 4242, None, None)
        iso._tick()
        self.assertIsNone(iso.proc.poll())                            # one failure: not yet lost
        iso._last_ok = time.time() - self.R.LOST_S - 1
        iso._tick()
        with self.assertRaises(self.R.BoxLost):
            iso.proc.poll()

    def test_ns_call(self):
        fh = FakeHost(self.tmp)
        iso, _ = self.iso(fh)
        fh.canned["ns.py"] = (0, json.dumps({"rc": 3, "out": base64.b64encode(b"o\r\n").decode(),
                                             "err": base64.b64encode(b"e").decode()}).encode() + b"\n", b"")
        self.assertEqual(iso.ns_call(["true"], 60), (3, b"o\r\n", b"e"))
        argv, data, timeout = fh.calls[-1]
        self.assertIn("sudo -n unshare --mount --propagation private -- python3", argv[-1])
        self.assertTrue(argv[-1].endswith(f"{self.R.SYSROOT} ubuntu call"))
        self.assertEqual(json.loads(data), {"argv": ["true"], "timeout": 60})
        fh.canned["ns.py"] = (0, b'{"timeout": true}\n', b"")
        with self.assertRaises(subprocess.TimeoutExpired):
            iso.ns_call(["true"], 60)
        fh.canned["ns.py"] = (255, b"", b"lost")
        with self.assertRaises(self.R.RemoteError):
            iso.ns_call(["true"], 60)

    def test_gate_step_on_the_box_and_its_outputs_back(self):
        """A gate step: the BwrapGate argv run on the box, its text decoded as subprocess would, the .so and
        replay.json back at the same paths (changed ones only, gone there = gone here)."""
        from night import jlbuild as JL
        fh = FakeHost(self.tmp)
        iso, _ = self.iso(fh)
        rust = self.tmp / "floor" / "rt" / "rust-k"
        rust.mkdir(parents=True)
        gate_root = iso.dir / "gate"
        gate_root.mkdir()
        with mock.patch.object(SB, "chown_tree"), mock.patch.object(SB, "ensure_jane", return_value=(1002, 1002)):
            g = self.R.RemoteGate.__new__(self.R.RemoteGate)
            JL.BwrapGate.__init__(g, iso.rt, rust, gate_root / "cache", gate_root / "work", iso.dir / "replay-logs",
                                  gate_root / "home")
        g.iso, g.calls, g._seen = iso, 0, {}
        so = Path(fh.map(str(gate_root / "cache" / "target" / "x86_64-unknown-linux-gnu" / "release" / "libjl.so")))
        so.parent.mkdir(parents=True)
        so.write_bytes(b"\x7fELF-robot")
        rj = Path(fh.map(str(gate_root / "work" / "replay.json")))
        rj.parent.mkdir(parents=True)
        rj.write_text('{"ok": true}')
        host_so = Path(fh.map(str(gate_root / "cache" / "target" / "release" / "libjl.so")))
        host_so.parent.mkdir(parents=True)
        host_so.write_bytes(b"host build")
        fh.canned["ns.py"] = (0, json.dumps({"rc": 0, "out": base64.b64encode(b"built\r\n").decode(),
                                             "err": base64.b64encode(b"").decode()}).encode(), b"")
        landed = []
        with mock.patch.object(self.R, "land_file", side_effect=lambda d, data, mode, uid, gid, inbox:
                               landed.append((str(d), data))), mock.patch.object(SB.Sandbox, "write_identity"), \
                mock.patch.object(SB, "_run") as rm:
            rc, out, err = g.call(["cargo", "zigbuild"], {"PATH": "/opt/rust/bin"}, 600, "/work/lib/rust")
            self.assertEqual((rc, out, err), (0, "built\n", ""))
            sent = json.loads([c[1] for c in fh.calls if "ns.py" in c[0][-1]][-1])
            self.assertEqual(sent["argv"], g.sb.argv(["cargo", "zigbuild"], network=False, timeout_s=600,
                                                     env={"PATH": "/opt/rust/bin"}, cwd="/work/lib/rust"))
            self.assertEqual(sent["timeout"], 660)
            self.assertEqual(sorted(landed), sorted([(str(gate_root / "cache" / "target" / "x86_64-unknown-linux-gnu"
                                                          / "release" / "libjl.so"), b"\x7fELF-robot"),
                                                     (str(gate_root / "work" / "replay.json"), b'{"ok": true}')]))
            for p, _ in landed:   # what land_file would have written
                Path(p).parent.mkdir(parents=True, exist_ok=True)
                Path(p).write_bytes(Path(fh.map(p)).read_bytes())
            landed.clear()
            rj.unlink()
            fh.canned["ns.py"] = (0, b'{"timeout": true}', b"")
            self.assertEqual(g.call(["cargo", "clippy"], {}, 600, "/work"), (124, "", "timed out"))
            self.assertEqual(landed, [])                               # unchanged: not fetched again
            self.assertIn(["sudo", "-n", "rm", "-f", "--", str(gate_root / "work" / "replay.json")],
                          [c.args[0] for c in rm.call_args_list])

    def test_box_slice_is_the_devbox_slice(self):
        fh = FakeHost(self.tmp)
        iso, _ = self.iso(fh)
        with mock.patch.dict(os.environ, {"JH_NIGHT_MEMORY_MAX": "3G", "JH_NIGHT_SLICE": "jh-lineage-6.slice"}):
            name = iso.night_slice("0123456789")
            self.assertEqual(name, "jh-lineage-6-n0123456789.slice")
            s = fh.calls[-1][1].decode()
            self.assertIn("systemctl --user start jh-lineage-6-n0123456789.slice", s)
            self.assertIn("MemoryMax=8G", s)                            # D92: the night box's own cap, not the devbox's 3G
        with mock.patch.dict(os.environ, {"JH_NIGHT_MEMORY_MAX": "3G", "JH_NIGHT_SLICE": "jh-lineage-6.slice",
                                          "JH_NIGHT_REMOTE_MEMORY_MAX": "6G"}):
            iso.night_slice("0123456789")
            self.assertIn("MemoryMax=6G", fh.calls[-1][1].decode())     # the override
        with mock.patch.dict(os.environ, {"JH_NIGHT_MEMORY_MAX": "12G", "JH_NIGHT_SLICE": "jh-lineage-6.slice"}):
            iso.night_slice("0123456789")
            self.assertIn("MemoryMax=12G", fh.calls[-1][1].decode())    # never below the lineage's own value
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("JH_NIGHT_SLICE", None)
            self.assertIsNone(iso.night_slice("0123456789"))

    def test_box_slice_with_a_pre_d92_sandbox_module(self):
        """A round process that imported night.sandbox before D92 keeps it; the fresh remote module still sets 8G."""
        from night import remote as RM
        old = lambda: os.environ.get("JH_NIGHT_MEMORY_MAX")   # noqa: E731 - the pre-D92 signature (no remote=)
        with mock.patch.object(RM.SB, "night_memory_max", old), \
                mock.patch.dict(os.environ, {"JH_NIGHT_MEMORY_MAX": "3G", "JH_NIGHT_SLICE": "jh-lineage-6.slice"}):
            self.assertEqual(RM._remote_memory_max(), "8G")
            fh = FakeHost(self.tmp)
            iso, _ = self.iso(fh)
            iso.night_slice("0123456789")
            self.assertIn("MemoryMax=8G", fh.calls[-1][1].decode())

    def test_remote_readme_tells_the_box_cap_d92(self):
        from night import run as NR
        from night import sandbox as SB
        with mock.patch.dict(os.environ, {"JH_NIGHT_MEMORY_MAX": "3G", "JH_NIGHT_SLICE": "jh-lineage-6.slice"}):
            self.assertEqual(SB.night_memory_max(), "3G")              # the devbox: unchanged
            self.assertEqual(SB.night_memory_max(remote=True), "8G")
            self.assertIn("shares 8 GB", NR.readme(1, 10, {}, "6:00 AM", 120, None, remote=True))
            self.assertIn("shares 3 GB", NR.readme(1, 10, {}, "6:00 AM", 120, None))

    def test_pick_host_only_arm64_boxes_of_the_campaign(self):
        st = {"boxes": {"i-a": {"campaign": "jh-l1", "type": "m8g.4xlarge", "state": "running", "ip": "1.1.1.1"},
                        "i-b": {"campaign": "jh-night", "type": "c7i.8xlarge", "state": "running", "ip": "1.1.1.2"},
                        "i-c": {"campaign": "jh-night", "type": "m8g.4xlarge", "state": "stopped", "ip": None},
                        "i-d": {"campaign": "jh-night", "type": "m8gd.4xlarge", "state": "running", "ip": "1.1.1.4"}}}
        asked = []

        def host_for(iid):
            asked.append(iid)
            h = FakeHost(self.tmp).host
            h.id = iid
            return h
        from fleet import state as fstate
        with mock.patch.object(fstate, "load", return_value=st), mock.patch.object(self.R, "host_for", host_for):
            os.environ.pop(self.R.BOX_ENV, None)
            self.assertEqual(self.R.pick_host().id, "i-d")
            self.assertEqual(asked, ["i-d"])
            st["boxes"]["i-d"]["state"] = "stopped"
            with self.assertRaises(self.R.RemoteError):
                self.R.pick_host()


if __name__ == "__main__":
    unittest.main()
