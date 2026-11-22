"""D94: the night agent's argv carries no brief. Lineage 7, g4-9bda2d8e497b910e.n1: Jane ran `pkill -f lab-check` to
restart her own background check; the system prompt and the task prompt were on her phi's argv (its /proc cmdline),
so the pattern matched her own session (rc 143 at 850 s, no completed rehearsal). Now the system prompt is a
read-only file in her sandbox (`--system-prompt <path>`) and the task prompt her phi's stdin. Offline: no sudo, no
network, no box."""
import base64
import getpass
import inspect
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from night import run as NR
from night import sandbox as SB
from night.tests.test_remote import FakeHost
from veil.core import lint
from veil.tests.fixtures import make_day, make_library

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
# words of the README / system prompt / task prompt that a `pkill -f <word>` from Jane's shell might use
BRIEF_WORDS = ("lab-check", "rehearse", "shiftlogs", "crystallizer", "night-report", "README", "checker",
               "library", "train", "refresh-look", "Good evening")
ARGV_MAX = 600


def assert_clean(tc, cmd):
    for a in cmd:
        for w in BRIEF_WORDS:
            tc.assertNotIn(w.lower(), a.lower(), f"{w!r} on the agent argv: {a[:120]!r}")
    tc.assertLess(sum(len(a) + 1 for a in cmd), ARGV_MAX, cmd)


class Recording(NR.LocalIsolation):
    """LocalIsolation that records Jane's real command and stdin, then runs the fake agent with that stdin."""

    def agent(self, cmd, *, timeout_s, stdout, stderr, env, stdin_file=None):
        self.cmd, self.stdin_file = list(cmd), stdin_file
        self.stdin = Path(stdin_file).read_bytes() if stdin_file is not None else None
        fake = [sys.executable, "-c", "import sys, runpy; open(sys.argv[1], 'wb').write(sys.stdin.buffer.read()); "
                "sys.argv = sys.argv[2:]; runpy.run_path(sys.argv[0], run_name='__main__')",
                str(self.dir / "got-stdin"), str(HERE / "fake_agent.py")]
        return super().agent(fake, timeout_s=timeout_s, stdout=stdout, stderr=stderr, env=env, stdin_file=stdin_file)


class WholeNight(unittest.TestCase):
    def test_a_night_keeps_the_brief_off_the_argv(self):
        tmp = Path(tempfile.mkdtemp())
        run = tmp / "runs" / "lineage-1"
        rd = run / "rounds" / "c3"
        day = rd / "shifts" / "day"
        make_day(day, n=4)
        lib_in = make_library(tmp / "libs" / "base-r1")
        harness = tmp / "cand"
        for rel in ("AGENT.md", "skills/crystallizer/SKILL.md", "skills/realtime/SKILL.md"):
            (harness / rel).parent.mkdir(parents=True, exist_ok=True)
            (harness / rel).write_text((REPO / "jane" / rel).read_text())

        def rehearse_fn(cells, library_pkg_dir, baseline_pkg_dir):
            return {"new": [{**c, "valid": True, "success": True, "strict": True, "usd": 0.07} for c in cells],
                    "old": [{**c, "valid": True, "success": i % 2 == 0, "strict": True, "usd": 0.07}
                            for i, c in enumerate(cells)]}

        recipe = {"night_max_min": 5, "max_rehearsals": 2, "max_cells": 84, "ship": {"wins_minus_losses_min": 0},
                  "checker": {"backbone": "resnet18-frozen", "band": [0.05, 0.5]}}
        iso = Recording(test_cmd=[sys.executable, "-m", "unittest", "discover", "-s", "library", "-p", "{test}",
                                  "-t", "."])
        drv = {"floor_root": str(tmp / "floor"), "day": "2026-11-17", "keep_night_dir": True}   # no agent_cmd: phi's
        with mock.patch.dict(os.environ, {"JH_GEN": "4", "JH_EXAM_DIGEST": "abc123", "FAKE_MODE": "ship"}):
            res = NR.run_night(rd, lib_in, [day], harness, recipe, rehearse_fn, library_out=tmp / "libs" / "out",
                               events_path=run / "events.jsonl", candidate="c3", driver=drv, isolation=iso)
        self.assertTrue(res["shipped"], res["ship_reason"])   # the fake agent ran as before
        cmd = iso.cmd
        self.assertEqual(cmd[0], f"{SB.S_PHI}/phi")
        assert_clean(self, cmd)
        sp = (rd / "night" / "system-prompt.md").read_text()
        sp_path = Path(cmd[cmd.index("--system-prompt") + 1])
        self.assertEqual(sp_path.read_bytes(), sp.encode())   # the same text phi had on its argv
        self.assertEqual(sp_path.parent.name, NR.PROMPT_DIR)
        self.assertEqual(cmd[-1], sp_path.as_posix())          # no message argument: the task prompt is stdin
        prompt = iso.stdin.decode()
        self.assertTrue(prompt.startswith("Good evening, Jane.") and "rehearse" in prompt, prompt)
        self.assertEqual(prompt, prompt.strip())                # phi trims piped stdin: nothing to trim
        self.assertEqual((iso.dir / "got-stdin").read_bytes(), iso.stdin)   # it reached the agent's stdin


class Argv(unittest.TestCase):
    def setUp(self):
        self.pdir = Path(tempfile.mkdtemp()) / NR.PROMPT_DIR
        self.pdir.mkdir()
        (self.pdir / "task.md").write_text("Good evening, Jane. Run lab-check, rehearse, shiftlogs.")

    def test_devbox_and_box_argv_name_the_file_inside_the_sandbox(self):
        for iso in (NR.BwrapIsolation(Path("/x")), FakeHost(Path(tempfile.mkdtemp())).R.RemoteIsolation(Path("/x"))):
            cmd, kw = NR.agent_argv({}, iso, self.pdir, "Good evening, Jane. lab-check rehearse shiftlogs")
            assert_clean(self, cmd)
            self.assertEqual(cmd[cmd.index("--system-prompt") + 1], f"{NR.PROMPT_INSIDE}/system-prompt.md")
            self.assertEqual(kw, {"stdin_file": self.pdir / "task.md"})

    def test_a_pre_d94_isolation_keeps_the_task_prompt_on_the_argv(self):
        class Old(NR.LocalIsolation):
            def agent(self, cmd, *, timeout_s, stdout, stderr, env):
                return None
        cmd, kw = NR.agent_argv({}, Old(), self.pdir, "Good evening.")
        self.assertEqual((cmd[-1], kw), ("Good evening.", {}))
        self.assertEqual(cmd[-2], str(self.pdir / "system-prompt.md"))   # the system prompt is a file all the same
        cmd, kw = NR.agent_argv({}, NR.LocalIsolation(), self.pdir, " edge \n")   # phi would trim it: argv
        self.assertEqual((cmd[-1], kw), (" edge \n", {}))

    def test_the_prompt_dir_is_bound_read_only_and_clean(self):
        sb = SB.Sandbox(rt=Path("/data/floor/rt/abc"), work=Path("/data/floor/n-1/work"), home=Path("/data/floor/n-1/home"),
                        uid=1002, gid=1002, gw_dir=Path("/data/floor/n-1/gw"),
                        ro=[(Path("/data/floor/n-1") / NR.PROMPT_DIR, NR.PROMPT_INSIDE)])
        a = sb.argv(["/opt/phi/phi"], network=True, timeout_s=600)
        i = a.index(NR.PROMPT_INSIDE)
        self.assertEqual(a[i - 2:i + 1], ["--ro-bind", f"/data/floor/n-1/{NR.PROMPT_DIR}", NR.PROMPT_INSIDE])
        self.assertEqual(lint(NR.PROMPT_INSIDE), [])

    def test_readme_says_stop_jobs_by_pid(self):
        rule = {"rerun_discordant": 2, "ship_floor": 2}
        t = NR.readme(1, 84, {}, "03:00", 120, rule)
        para = t[t.index("Stop a job"):t.index("end your night.") + len("end your night.")]
        self.assertIn("`kill %1`", para)
        self.assertIn("`pkill -f`", para)
        self.assertEqual(lint(para), [])
        self.assertNotIn("Stop a job", NR.readme(1, 84, {}, "03:00", 120))   # lineages 1-2: as it always was


class Devbox(unittest.TestCase):
    def iso(self):
        iso = NR.BwrapIsolation(Path("/data/floor/rt/abc"), network=False)
        iso.dir = Path(tempfile.mkdtemp())
        iso.sandbox = SB.Sandbox(rt=iso.rt, work=iso.dir / "work", home=iso.dir / "home", uid=1002, gid=1002)
        p = iso.dir / "task.md"
        p.write_text("the task")
        return iso, p

    def test_stdin_goes_through_sandbox_run(self):
        iso, p = self.iso()
        seen = {}

        def popen(argv, **kw):
            seen.update(kw, argv=argv, data=kw["stdin"].read() if hasattr(kw["stdin"], "read") else None)
            return "proc"
        with mock.patch.object(SB.Sandbox, "write_identity"), mock.patch.object(SB.subprocess, "Popen", popen):
            self.assertEqual(iso.agent(["/opt/phi/phi", "-p"], timeout_s=60, stdout=1, stderr=2, env={},
                                       stdin_file=p), "proc")
        self.assertEqual(seen["data"], b"the task")
        self.assertTrue(seen["start_new_session"])
        self.assertEqual(seen["argv"][-2:], ["/opt/phi/phi", "-p"])
        with mock.patch.object(SB.Sandbox, "write_identity"), mock.patch.object(SB.subprocess, "Popen", popen):
            iso.agent(["/opt/phi/phi"], timeout_s=60, stdout=1, stderr=2, env={})
        self.assertIs(seen["stdin"], subprocess.DEVNULL)   # no stdin_file: as before

    def test_stdin_with_a_pre_d94_sandbox_module(self):
        iso, p = self.iso()

        class OldSandbox(SB.Sandbox):
            def run(self, cmd, *, timeout_s, network=False, env=None, stdout=None, stderr=None, cwd=SB.S_WORK):
                raise AssertionError("the old run has no stdin")
        iso.sandbox = OldSandbox(rt=iso.rt, work=iso.dir / "work", home=iso.dir / "home", uid=1002, gid=1002)
        seen = {}

        def popen(argv, **kw):
            seen.update(kw, argv=argv, data=kw["stdin"].read())
            return "proc"
        with mock.patch.object(SB.Sandbox, "write_identity") as wi, mock.patch.object(NR.subprocess, "Popen", popen):
            iso.agent(["/opt/phi/phi"], timeout_s=60, stdout=1, stderr=2, env={}, stdin_file=p)
        wi.assert_called_once()
        self.assertEqual(seen["data"], b"the task")
        self.assertEqual(seen["argv"], iso.sandbox.argv(["/opt/phi/phi"], network=False, timeout_s=60, env={}))


class NightBox(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.env = mock.patch.dict(os.environ, {"FLEET_DIR": str(self.tmp / "fleet")})
        self.env.start()

    def tearDown(self):
        self.env.stop()

    def agent(self, stdin_file):
        fh = FakeHost(self.tmp)
        R = fh.R
        puts = []

        def put(argv, data):
            puts.append(json.loads(data))
            return 0, b"PUT_OK\n", b""
        fh.canned["put.py"] = put
        fh.canned["bash -s"] = (0, b"pid=4242\nrc=\n", b"")
        nd = self.tmp / "floor" / "n-0123456789"
        iso = R.RemoteIsolation(self.tmp / "floor" / "rt" / "abc", network=False, host=fh.host)
        iso.dir, iso.work, iso.home, iso.spool = nd, nd / "work", nd / "home", nd / "spool"
        iso.sandbox = SB.Sandbox(rt=iso.rt, work=iso.work, home=iso.home, uid=1002, gid=1002)
        cmd = ["/opt/phi/phi", "-p", "--system-prompt", f"{NR.PROMPT_INSIDE}/system-prompt.md"]
        with mock.patch.object(SB.Sandbox, "write_identity"), mock.patch.object(iso, "start_mirror"), \
                mock.patch.object(iso, "sync_spool"):
            iso.agent(cmd, timeout_s=600, stdout=None, stderr=None, env={}, stdin_file=stdin_file)
        files = {f["path"]: f for f in puts[0]["files"]}
        spec = json.loads(base64.b64decode(files[str(nd / ".agent" / "argv.json")]["b64"]))
        self.assertEqual(spec["argv"], iso.sandbox.argv(cmd, network=False, timeout_s=600, env={}))
        return R, nd, files, spec

    def test_the_task_prompt_reaches_the_box_by_ssh_stdin_never_an_argv(self):
        p = self.tmp / "task.md"
        p.write_text("Good evening, Jane. rehearse")
        R, nd, files, spec = self.agent(p)
        f = files[str(nd / ".agent" / "stdin")]
        self.assertEqual(base64.b64decode(f["b64"]), p.read_bytes())
        self.assertEqual((f["mode"], f["uid"], f["gid"]), (0o600, 0, 0))
        self.assertEqual(spec["stdin"], str(nd / ".agent" / "stdin"))
        self.assertTrue(R.RemoteIsolation.pushes_prompt)
        self.assertIn('"replay-logs", "prompt")', inspect.getsource(R.RemoteIsolation.handover))

    def test_pre_d94_call_has_no_stdin(self):
        R, nd, files, spec = self.agent(None)
        self.assertNotIn("stdin", spec)
        self.assertEqual(list(files), [str(nd / ".agent" / "argv.json")])

    def test_ns_py_feeds_the_file_to_the_agent(self):
        """The box-side ns.py agent mode, run here with its mounts and uid drop stubbed out."""
        from night import remote as R
        src = R.NS_PY
        for old, new in (('subprocess.run(["mount", "--bind", src, dst], check=True, stdin=subprocess.DEVNULL, '
                          'timeout=60)', "pass"), ("preexec_fn=drop, ", "")):
            self.assertIn(old, src)
            src = src.replace(old, new)
        root = self.tmp / "sysroot"
        (root / "etc").mkdir(parents=True)
        d = self.tmp / "agent"
        d.mkdir()
        got = d / "got"
        for stdin, want in ((d / "stdin", b"the task prompt"), (None, b"")):
            if stdin is not None:
                stdin.write_bytes(want)
            argv = [sys.executable, "-c", f"import sys; open({str(got)!r}, 'wb').write(sys.stdin.buffer.read())"]
            (d / "argv.json").write_text(json.dumps({"argv": argv, **({"stdin": str(stdin)} if stdin else {})}))
            r = subprocess.run([sys.executable, "-c", src, str(root), getpass.getuser(), "agent", str(d)],
                               capture_output=True, timeout=60, stdin=subprocess.DEVNULL)
            self.assertEqual(r.returncode, 0, r.stderr[-500:])
            self.assertEqual((d / "rc").read_text(), "0")
            self.assertEqual(got.read_bytes(), want)


if __name__ == "__main__":
    unittest.main()
