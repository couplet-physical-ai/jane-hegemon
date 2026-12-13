"""Signal hygiene: stage/safekill.py, the test kill guard (stage/testguard.py) and the inline guards in the box-side
STOP / PROBE scripts and the lane launcher (stage/lanes.py). Real `sleep` children only; every dangerous call is
intercepted before it is sent (os.kill mocked, or the guard prelude in the script's child python)."""
from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from stage import lanes, safekill, testguard


def sleeper(new_session: bool = True) -> subprocess.Popen:
    return subprocess.Popen(["sleep", "120"], start_new_session=new_session, stdin=subprocess.DEVNULL,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def gone(p: subprocess.Popen, wait: float = 10) -> bool:
    try:
        p.wait(timeout=wait)
        return True
    except subprocess.TimeoutExpired:
        return False


def reap_pid(pid: int) -> None:
    """Stop a stray sleep we started (by exact pid, through safe_kill)."""
    safekill.safe_kill(pid, signal.SIGKILL)


class SafeKill(unittest.TestCase):
    def setUp(self):
        self.procs = []

    def tearDown(self):
        for p in self.procs:
            if p.poll() is None:
                safekill.safe_kill(p.pid, signal.SIGKILL)
                p.wait(timeout=10)

    def test_refuses_pids_that_reach_more_than_one_process(self):
        with mock.patch.object(safekill.os, "kill") as k, mock.patch.object(safekill.os, "killpg") as kpg:
            for pid in (0, -1, 1, os.getpid(), "abc", None, True, 2.5j):
                self.assertFalse(safekill.safe_kill(pid, signal.SIGTERM), pid)
            for pgid in (0, -1, 1, os.getpgid(0), "x", None):
                self.assertFalse(safekill.safe_killpg(pgid, signal.SIGTERM), pgid)
            k.assert_not_called()
            kpg.assert_not_called()

    def test_refusal_is_logged_and_never_raises(self):
        with mock.patch.object(safekill, "_log") as log:
            self.assertFalse(safekill.safe_kill(-1, signal.SIGKILL))
            self.assertFalse(safekill.safe_killpg(os.getpgid(0), signal.SIGKILL))
        self.assertEqual(log.call_count, 2)
        self.assertIn("refused kill(-1", log.call_args_list[0].args[0])
        self.assertIn("own process group", log.call_args_list[1].args[0])

    def test_signals_a_real_child(self):
        a, b = sleeper(), sleeper()
        self.procs += [a, b]
        self.assertTrue(safekill.safe_killpg(a.pid, signal.SIGTERM))      # its own session = its own group
        self.assertTrue(gone(a))
        self.assertEqual(a.returncode, -signal.SIGTERM)
        self.assertTrue(safekill.safe_kill(str(b.pid), signal.SIGKILL))   # pid files hold strings
        self.assertTrue(gone(b))
        self.assertEqual(b.returncode, -signal.SIGKILL)
        self.assertFalse(safekill.safe_kill(b.pid, signal.SIGKILL))       # reaped: gone, False, no raise
        self.assertFalse(safekill.safe_killpg(a.pid, signal.SIGKILL))

    def test_alive(self):
        for pid in (0, -1, 1, "-1", "nope", None):
            self.assertFalse(safekill.alive(pid), pid)
        self.assertTrue(safekill.alive(os.getpid()))
        p = sleeper()
        self.procs.append(p)
        self.assertTrue(safekill.alive(p.pid))
        safekill.safe_kill(p.pid, signal.SIGKILL)
        p.wait(timeout=10)
        self.assertFalse(safekill.alive(p.pid))

    def test_lane_liveness_refuses_pid_le_1(self):
        host = lanes.socket.gethostname()
        for pid in (-1, 0, 1):
            self.assertFalse(lanes.runner_alive({"host": host, "pid": pid}), pid)
            self.assertFalse(lanes._tunnel_alive({"pid": pid}), pid)
        self.assertTrue(lanes.runner_alive({"host": host, "pid": os.getpid()}))
        with mock.patch.object(safekill.os, "killpg") as kpg:
            lanes._kill_tunnel({"pid": -1})
            lanes._kill_tunnel({"pid": os.getpgid(0)})
            lanes._kill_tunnel({})
        kpg.assert_not_called()


class Guard(unittest.TestCase):
    def test_guard_is_installed_and_fails_the_call(self):
        self.assertIs(os.kill, testguard._kill)
        n = len(testguard.VIOLATIONS)
        try:
            for call in (lambda: os.kill(0, 0), lambda: os.kill(-1, 0), lambda: os.killpg(os.getpgid(0), 0),
                         lambda: os.killpg(1, 0)):
                with self.assertRaises(AssertionError):
                    call()
        finally:
            del testguard.VIOLATIONS[n:]   # deliberate: do not turn the run red
        os.kill(os.getpid(), 0)            # a probe of ourselves is fine


class BoxScripts(unittest.TestCase):
    """stage/lanes.py STOP and PROBE against pid files that must never be signalled: '0', '-1', '1', the script's own
    pid (= its process group). A bystander `sleep` in the script's own process group must survive."""

    BAD = ("0", "-1", "1", "SELF")

    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="jh-safekill-")
        self.procs = []

    def tearDown(self):
        for p in self.procs:
            if p.poll() is None:
                safekill.safe_killpg(p.pid, signal.SIGKILL)
                p.wait(timeout=10)

    def _lanes(self, good: subprocess.Popen | None) -> tuple[dict, str]:
        q, selfpid = {}, os.path.join(self.home, "selfpid")
        for i, v in enumerate(self.BAD):
            name = f"jh-x-00{i}"
            d = Path(self.home, "jane-lanes", name)
            d.mkdir(parents=True)
            (d / "pid").write_text(v + "\n")
            q[name] = f"~/jh/runs/jh-x/{name}"
            srv = Path(self.home, "jh/runs/jh-x", name, "servers")
            srv.mkdir(parents=True)
            (srv / "isaac.pid").write_text(v + "\n")
        if good is not None:
            d = Path(self.home, "jane-lanes", "jh-x-good")
            d.mkdir(parents=True)
            (d / "pid").write_text(f"{good.pid}\n")
            q["jh-x-good"] = "~/jh/runs/jh-x/jh-x-good"
        return q, selfpid

    def _fill_self(self, selfpid: str) -> None:
        """'SELF' pid files get the script's own pid: written by the bash wrapper before it execs python, so the
        script reads them via a tiny shim: the files are symlinks to the selfpid file."""
        for root, _dirs, files in os.walk(self.home):
            for f in files:
                p = os.path.join(root, f)
                if f.endswith("pid") and Path(p).read_text().strip() == "SELF":
                    os.unlink(p)
                    os.symlink(selfpid, p)

    def test_stop_signals_nothing_dangerous(self):
        good = sleeper()
        self.procs.append(good)
        q, selfpid = self._lanes(good)
        self._fill_self(selfpid)
        by = os.path.join(self.home, "bystander")
        src = lanes.STOP.replace("QJSON", repr(json.dumps(q)))
        r = testguard.run_box_script(src, self.home, selfpid_file=selfpid, bystander_file=by)
        try:
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertNotIn("KILLGUARD", r.stderr)
            self.assertEqual(json.loads(r.stdout.split("JHSTOP=", 1)[1])["signalled"], [good.pid])
            self.assertTrue(gone(good))                              # a valid lane is still stopped
            bpid = int(Path(by).read_text())
            self.assertTrue(safekill.alive(bpid))                    # the script's own group was never signalled
        finally:
            reap_pid(int(Path(by).read_text()))

    def test_probe_reports_bad_pids_dead(self):
        q, selfpid = self._lanes(None)
        self._fill_self(selfpid)
        qp = {n: {"run": r, "cells": {}} for n, r in q.items()}
        r = testguard.run_box_script(lanes.PROBE.replace("QJSON", repr(json.dumps(qp))), self.home,
                                     selfpid_file=selfpid)
        self.assertEqual(r.returncode, 0, r.stderr)
        res = json.loads(r.stdout.split("JHPROBE=", 1)[1])["lanes"]
        for i, v in enumerate(self.BAD[:3]):
            self.assertFalse(res[f"jh-x-00{i}"]["alive"], v)

    def test_guard_prelude_catches_a_dangerous_script(self):
        """The prelude itself works (else the tests above would prove nothing)."""
        for bad in ("os.kill(-1, 0)", "os.killpg(os.getpgid(0), 15)", "os.kill(os.getpid(), 15)"):
            r = testguard.run_box_script(f"import os\n{bad}\nprint('SENT')\n", self.home)
            self.assertEqual(r.returncode, 3, bad)
            self.assertIn("KILLGUARD", r.stderr)
            self.assertNotIn("SENT", r.stdout)


class LaunchScript(unittest.TestCase):
    def test_every_bash_kill_requires_a_pid_above_1(self):
        lane = {"name": "jh-abc-001", "run": "~/jh/runs/jh-abc/jh-abc-001", "port": 8901, "l2_on": False,
                "specs": [{"task": "P4a", "seed": 960000}], "lab_commit": "cb81121", "expected_per_h": 6.0,
                "episode_timeout": 3600}
        s = lanes.launch_script(lane)
        kills = re.findall(r'kill (?:-TERM )?"\$(\w+)"', s)
        self.assertEqual(sorted(kills), ["LOOP", "ep"])
        for v in kills:
            self.assertRegex(s, rf'\[\[ "\${v}" =~ \^\[0-9\]\+\$ \]\] && \[ "\${v}" -gt 1 \] && kill (-TERM )?"\${v}"')
        for v in ("0", "-1", "1", "", "x"):   # the guard itself, in bash
            r = subprocess.run(["bash", "-c", '[[ "$ep" =~ ^[0-9]+$ ]] && [ "$ep" -gt 1 ] && echo SIGNAL'],
                               env={**os.environ, "ep": v}, capture_output=True, text=True, timeout=10)
            self.assertNotIn("SIGNAL", r.stdout, v)

    def test_hydrate_probe_requires_a_pid_above_1(self):
        from stage import box
        self.assertIn('[[ "$P" =~ ^[0-9]+$ ]] && [ "$P" -gt 1 ] && kill -0 "$P"', box.HYDRATE)


if __name__ == "__main__":
    unittest.main()
