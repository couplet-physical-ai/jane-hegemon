"""Exam key night.clock_lines (lineage 12+, overseer ruling 12:45Z Nov 29; night/clock.py): the time now and the minutes
left in the night tools Jane reads.

(a) key absent: the README, bin/rehearse and every client line byte for byte as before (the lineage 2 / 3 goldens in
    test_rule / test_gpu_train stay untouched; here a lineage-11-shaped night: bin/rehearse IS spool.CLIENT, the old end
    line, no clock anywhere); (b) key on: the README's end block (zone, start, the tools' clock, the sentence on commands
    sent together), the client's lines (sent / waiting, the answer's first line, no answer yet, --wait, --status) with
    "now HH:MM, NN min left" on a fake clock (exact minutes, both sides of a deadline, both sides of DST) and on the real
    clock in a subprocess whose TZ is not the night's; (c) whole fake nights through the real client: the deadline written
    into bin/rehearse is the hard cap's; (d) the remote night path (run_night's remote branches; the night box gets the
    same workspace file); (e) the Veil: every new Jane-facing string has 0 hits, and a hit fails closed. No network.
"""
from __future__ import annotations

import contextlib
import datetime as dt
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time as _time
import unittest
from pathlib import Path
from unittest import mock

from night import clock as CL
from night import run as NR
from night import sandbox as SB
from night.run import LocalIsolation, night_rule, readme, run_night
from night.spool import CLIENT
from veil.core import VeilError, lint
from veil.logs import hits
from veil.tests.fixtures import make_day, make_library

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
TZ = "America/New_York"
BASE = {"rerun_discordant": 0, "ship_floor": 0, "hard_cap": True, "tz": TZ, "local_end": True}
ON = {**BASE, "clock_lines": True}
OLD_END = "The night ends at {e} ({m} minutes from the start). Every command you run has a timeout."
# 17:21 EST on Nov 29 2026, and 17:21 EDT on Jul 1 2026
E_WINTER = dt.datetime(2026, 11, 29, 22, 21, tzinfo=dt.timezone.utc).timestamp()
E_SUMMER = dt.datetime(2026, 7, 1, 21, 21, tzinfo=dt.timezone.utc).timestamp()
CLAUSE = re.compile(r"now (\d\d):(\d\d), (\d+) min left")


def l11_night() -> dict:
    """Lineage 11's committed night key (tz, local_end, hard_cap, ... resume_once), without the keys whose night needs
    the lab (GPU, the look model, stations, Rust): the no-key path a lineage-11-shaped night takes."""
    r = dict(json.loads((REPO / "pack" / "exams" / "lineage-11.json").read_text())["night"])
    for k in ("gpu_train", "vlm_refresh", "frames_extra", "library", "rehearsal_backend"):
        r.pop(k, None)
    return r


def load_client(text: str, spool: Path) -> dict:
    """The client's module namespace (not run as __main__), its spool set."""
    ns = {"__name__": "rehearse_client"}
    with mock.patch.dict(os.environ, {"REHEARSE_SPOOL": str(spool)}):
        exec(compile(text, "rehearse", "exec"), ns)   # noqa: S102 - our own generated client
    return ns


class FakeTime:
    """`time` for the client: a fake clock that only moves when the client sleeps; `on_sleep` plays the rig."""

    def __init__(self, t0: float, on_sleep=None):
        self.t, self.on_sleep = float(t0), on_sleep

    def time(self) -> float:
        return self.t

    def sleep(self, s: float) -> None:
        self.t += float(s)
        if self.on_sleep:
            self.on_sleep(self.t)

    def __getattr__(self, name):   # strftime, localtime, ...
        return getattr(_time, name)


def run_main(ns: dict, argv: list[str], clock: FakeTime) -> tuple[int, str]:
    ns["time"] = clock
    out = io.StringIO()
    with mock.patch.object(sys, "argv", ["rehearse", *argv]), contextlib.redirect_stdout(out):
        rc = ns["main"]()
    return rc, out.getvalue()


# ---------------------------------------------------------------------------------------------------- the key
class Key(unittest.TestCase):
    def test_on_with_its_companions(self):
        self.assertEqual(night_rule(ON)["clock_lines"], True)
        self.assertTrue(CL.on(night_rule(ON)))

    def test_refused(self):
        for bad in ({**ON, "clock_lines": False}, {**ON, "clock_lines": 1}, {**ON, "clock_lines": "yes"},
                    {**ON, "clock_lines": {}}, {k: v for k, v in ON.items() if k != "tz"},
                    {k: v for k, v in ON.items() if k != "local_end"},
                    {k: v for k, v in ON.items() if k != "hard_cap"}, {**ON, "hard_cap": False},
                    {**ON, "tz": "Nowhere/Atlantis"}):
            with self.assertRaises(ValueError, msg=bad):
                night_rule(bad)
        with self.assertRaisesRegex(ValueError, "clock_lines true with tz, local_end and hard_cap"):
            night_rule({**ON, "hard_cap": False})

    def test_lineage11_night_plus_the_key(self):
        """Lineage 11's whole committed night block (GPU, look refresh, stations, Rust, resume) takes the key unchanged."""
        full = json.loads((REPO / "pack" / "exams" / "lineage-11.json").read_text())["night"]
        self.assertEqual(night_rule({**full, "clock_lines": True}), {**night_rule(full), "clock_lines": True})

    def test_absent(self):
        for n in range(3, 12):
            e = json.loads((REPO / "pack" / "exams" / f"lineage-{n}.json").read_text())
            self.assertNotIn("clock_lines", e.get("night") or {}, f"lineage {n}")
        self.assertNotIn("clock_lines", night_rule(l11_night()))
        self.assertNotIn("clock_lines", night_rule(BASE))
        self.assertFalse(CL.on(None) or CL.on(night_rule(BASE)))


# ---------------------------------------------------------------------------------------------------- README
class Readme(unittest.TestCase):
    def test_absent_byte_for_byte(self):
        """Without the key the end line is the old one, `start` changes nothing, no new sentence."""
        for rule in (None, night_rule(BASE), night_rule(l11_night())):
            t = readme(3, 40, {}, "17:21", 120, rule)
            self.assertEqual(t, readme(3, 40, {}, "17:21", 120, rule, start="15:21"))
            self.assertIn("\n" + OLD_END.format(e="17:21", m=120), t)
            self.assertNotIn(CL.TOGETHER, t)
            self.assertNotIn("time now", t)

    def test_end_block(self):
        t = readme(3, 40, {}, "17:21", 120, night_rule(ON), start="15:21")
        want = ("\nThe night ends at 17:21 (America/New_York time, 120 minutes from the start at 15:21). `date` shows the "
                "same clock,\nand `rehearse` prints the time now and the minutes left with each request, answer and "
                "status. Every command you run\nhas a timeout.\nBash commands you send together in one message run at the same time, not one after "
                "another: three `sleep 295`\nsent together all end about 5 minutes later, not 15.\nStop a job you started "
                "in the background by its pid")
        self.assertIn(want, t)
        # only the end line differs from the README without the key
        off = readme(3, 40, {}, "17:21", 120, night_rule(BASE))
        self.assertEqual(t.replace(CL.readme_end("17:21", "15:21", TZ, 120), OLD_END.format(e="17:21", m=120)), off)
        self.assertEqual(lint(t.replace("learning.novel.judges", "")), [])
        self.assertEqual(hits(t.replace("learning.novel.judges", "")), [])

    def test_rust_readme_keeps_the_block(self):
        """A Rust night (night.library, D56): jlbuild.readme rewrites its three paragraphs, the end block stays."""
        from night import jlbuild as JL
        rule = night_rule({**ON, "rerun_discordant": 2, "ship_floor": 2, "library": {"lang": "rust"}})
        t = JL.readme(readme(3, 40, {}, "17:21", 120, rule, start="15:21"), 3, rule["library"], JL.tests_cap({}))
        self.assertIn("\n" + CL.readme_end("17:21", "15:21", TZ, 120) + "\n", t)
        self.assertEqual(hits(t.replace("learning.novel.judges", "")), [])

    def test_needs_the_start(self):
        with self.assertRaises(ValueError):
            readme(3, 40, {}, "17:21", 120, night_rule(ON))

    def test_veil_fails_closed(self):
        self.assertEqual(hits(CL.TOGETHER), [])
        self.assertEqual(hits(CL.readme_end("17:21", "15:21", TZ, 120)), [])
        with self.assertRaises(VeilError):
            CL.check_text("the night clock is simulated", "x")
        with mock.patch.object(CL, "TOGETHER", "Sent together they run in the twin."):
            with self.assertRaises(VeilError):
                CL.readme_end("17:21", "15:21", TZ, 120)
        with mock.patch.object(CL, "CLIENT_CLOCK", CL.CLIENT_CLOCK + "# the sim clock\n"), \
                mock.patch.object(CL, "ANCHORS", ((CL._SPOOL, CL._SPOOL + CL.CLIENT_CLOCK + "# the sim clock\n"),
                                                  *CL.ANCHORS[1:])):
            with self.assertRaises(VeilError):
                CL.client(CLIENT, E_WINTER, TZ)


# ---------------------------------------------------------------------------------------------------- the client
class Client(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jh-clock-"))
        self.spool = self.tmp / "spool"
        (self.spool / "req").mkdir(parents=True)
        (self.spool / "resp").mkdir()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_shape(self):
        c = CL.client(CLIENT, E_WINTER, TZ)
        for _old, new in CL.ANCHORS[1:]:
            self.assertEqual(c.count(new), 1)
        self.assertIn(f"NIGHT_ENDS = {round(E_WINTER, 3)!r}   #", c)
        self.assertIn('NIGHT_TZ = "America/New_York"   #', c)
        compile(c, "rehearse", "exec")
        self.assertEqual(hits(CLIENT), [])
        self.assertEqual(hits(c), [])
        self.assertEqual(lint(c), [])
        # a changed client refuses (never a half-patched one)
        for broken in (CLIENT.replace('print(r.get("text", ""))', 'print(r["text"])'),
                       CLIENT.replace("; waiting\")", "; waiting for it\")"),
                       CLIENT + '\n            print(r.get("text", ""))\n'):
            with self.assertRaises(ValueError):
                CL.client(broken, E_WINTER, TZ)

    def test_clock_fake_times(self):
        for ends, tz_name in ((E_WINTER, TZ), (E_SUMMER, TZ)):
            ns = load_client(CL.client(CLIENT, ends, tz_name), self.spool)
            got = {d: ns["clock"](ends - d) for d in (7200, 7199, 3600.5, 61, 60, 59, 0.5, 0, -300)}
            self.assertEqual(got, {7200: "now 15:21, 120 min left", 7199: "now 15:21, 119 min left",
                                   3600.5: "now 16:20, 60 min left", 61: "now 17:19, 1 min left",
                                   60: "now 17:20, 1 min left", 59: "now 17:20, 0 min left",
                                   0.5: "now 17:20, 0 min left", 0: "now 17:21, 0 min left",
                                   -300: "now 17:26, 0 min left"})
            for d in range(-120, 7300, 37):   # the client's copy and the module agree
                self.assertEqual(ns["clock"](ends - d - 0.25), CL.clause(ends - d - 0.25, ends, tz_name))

    def test_lines_on_a_fake_clock(self):
        """Every line main() prints for Jane, on a fake clock that starts 110 min before the night's end."""
        ns = load_client(CL.client(CLIENT, E_WINTER, TZ), self.spool)
        t0 = E_WINTER - 6600   # 15:31 EST
        table = ("rehearsal 1: lib vs the robot's current library, fast layer alone, 3 orders\n\n"
                 "| work order | new | current | |\n|---|---|---|---|\n| WO-1001 | done | done | |\n\nrehearsals left tonight: 2\n")

        def rig(t):   # answers every request 90 s (fake) after it was sent
            if t >= t0 + 90:
                for p in (self.spool / "req").glob("*.json"):
                    (self.spool / "resp" / p.name).write_text(json.dumps({"status": "ok", "text": table}))
        rc, out = run_main(ns, ["--all", "--wait-min", "5"], FakeTime(t0, rig))
        lines = out.splitlines()
        self.assertEqual(rc, 0)
        self.assertRegex(lines[0], r"^rehearsal \d{6}-[0-9a-f]{6} sent \(all orders\); waiting \(now 15:31, 110 min left\)$")
        self.assertEqual(lines[1], "rehearsal 1: lib vs the robot's current library, fast layer alone, 3 orders "
                                   "(now 15:32, 108 min left)")
        self.assertEqual(out, lines[0] + "\n" + lines[1] + "\n" + table.split("\n", 1)[1] + "\n")   # the table as before
        # --orders: the count, then the answer
        rc, out = run_main(ns, ["--orders", "WO-1001,WO-1002", "--wait-min", "5"], FakeTime(t0, rig))
        self.assertIn("sent (2 orders); waiting (now 15:31, 110 min left)\n", out)
        # no answer within --wait-min, then --wait picks it up later
        rc, out = run_main(ns, ["--wait", "153100-abcdef", "--wait-min", "0.5"], FakeTime(t0))
        self.assertEqual((rc, out), (3, "no answer yet for 153100-abcdef (now 15:31, 109 min left); "
                                        "run: rehearse --wait 153100-abcdef\n"))
        (self.spool / "resp" / "153100-abcdef.json").write_text(json.dumps({"status": "cutoff", "text": (
            "rehearsal 2: the night ended before this rehearsal finished (1 of 3 orders done on both libraries). It was "
            "stopped there and does not count; lab ops goes by the last rehearsal that finished.\nrehearsals left "
            "tonight: 1\n")}))
        rc, out = run_main(ns, ["--wait", "153100-abcdef"], FakeTime(E_WINTER + 30))
        self.assertEqual(rc, 2)
        self.assertTrue(out.startswith("rehearsal 2: the night ended before this rehearsal finished (1 of 3 orders done "
                                       "on both libraries). It was stopped there and does not count; lab ops goes by the "
                                       "last rehearsal that finished. (now 17:21, 0 min left)\nrehearsals left tonight: 1"),
                        out)
        # --status: the raw status as before, then the clock on its own line
        (self.spool / "status.json").write_text(json.dumps({"rehearsals_used": 1, "rehearsals_left": 2}))
        rc, out = run_main(ns, ["--status"], FakeTime(t0 + 1800))
        self.assertEqual(out, '{"rehearsals_used": 1, "rehearsals_left": 2}\nnow 16:01, 80 min left\n')
        self.assertEqual(hits(out), [])

    def test_absent_client_prints_as_before(self):
        """The plain CLIENT (no key) prints no clock on the same calls."""
        ns = load_client(CLIENT, self.spool)
        rc, out = run_main(ns, ["--wait", "153100-abcdef", "--wait-min", "0.5"], FakeTime(E_WINTER - 6600))
        self.assertEqual(out, "no answer yet for 153100-abcdef; run: rehearse --wait 153100-abcdef\n")
        (self.spool / "status.json").write_text("{}")
        rc, out = run_main(ns, ["--status"], FakeTime(E_WINTER - 6600))
        self.assertEqual(out, "{}\n")

    def test_real_clock_subprocess_whatever_the_tz(self):
        """The written client in its own process, TZ=UTC in its env (the sandbox's base env before night.tz): the hour
        is still the night's zone, the minutes the real clock's."""
        ends = _time.time() + 7000.0
        p = self.tmp / "rehearse"
        p.write_text(CL.client(CLIENT, ends, TZ))
        (self.spool / "status.json").write_text("{}")
        py = "/usr/bin/python3" if Path("/usr/bin/python3").exists() else sys.executable
        for tz_env in ("UTC", TZ):
            t_a = _time.time()
            r = subprocess.run([py, str(p), "--status"], capture_output=True, text=True, timeout=60,
                               env={"PATH": "/usr/bin:/bin", "TZ": tz_env, "REHEARSE_SPOOL": str(self.spool)})
            t_b = _time.time()
            self.assertEqual(r.returncode, 0, r.stderr)
            last = r.stdout.splitlines()[-1]
            ok = {CL.clause(t, ends, TZ) for t in (t_a, t_b)}
            self.assertIn(last, ok, (last, ok))
            self.assertEqual(int(CLAUSE.fullmatch(last).group(3)), 116)


# ---------------------------------------------------------------------------------------------------- whole nights
class RemoteMarked(LocalIsolation):
    """LocalIsolation down run_night's remote branches (JH_NIGHT_REMOTE): README for the box, summary, remove."""

    remote = True
    pushes_prompt = True

    def summary(self) -> dict:
        return {"box": "fake"}

    def remove(self) -> None:
        pass


def fake_night(tmp: Path, rule: dict, isolation=None) -> dict:
    """A whole night: the fake agent rehearses through the workspace's real bin/rehearse (and --status) and pastes what
    it printed into its report. Real clock, 5-minute hard cap."""
    run = tmp / "runs" / "lineage-t"
    rd = run / "rounds" / "c3"
    day = rd / "shifts" / "day"
    make_day(day, n=4)
    (run / "veil").mkdir(parents=True, exist_ok=True)
    (run / "veil" / "work-orders.json").write_text(json.dumps({"salt": "00" * 16, "orders": {}}))
    lib_in = make_library(tmp / "libs" / "base-r1")
    harness = tmp / "cand"
    for rel in ("AGENT.md", "skills/crystallizer/SKILL.md", "skills/realtime/SKILL.md"):
        (harness / rel).parent.mkdir(parents=True, exist_ok=True)
        (harness / rel).write_text((REPO / "jane" / rel).read_text())

    def fn(cells, lib, base, **kw):
        return {"new": [{**c, "valid": True, "success": True, "strict": True, "usd": 0.0} for c in cells],
                "old": [{**c, "valid": True, "success": i % 2 == 0, "strict": True, "usd": 0.0} for i, c in enumerate(cells)]}

    recipe = {"night_max_min": 5, "max_rehearsals": 2, "max_cells": 84, "ship": {"wins_minus_losses_min": 0}}
    drv = {"floor_root": str(tmp / "floor"), "agent_cmd": [sys.executable, str(HERE / "fake_agent.py")],
           "day": "2026-11-29", "keep_night_dir": True}
    iso = isolation or LocalIsolation(test_cmd=[sys.executable, "-m", "unittest", "discover", "-s", "library", "-p",
                                                "{test}", "-t", "."])
    env = {"JH_GEN": "1", "JH_EXAM_DIGEST": "abc123", "FAKE_MODE": "ship"}
    with mock.patch.dict(os.environ, env):
        res = run_night(rd, lib_in, [day], harness, recipe, fn, library_out=tmp / "libs" / "out",
                        events_path=run / "events.jsonl", candidate="c3", driver=drv, isolation=iso, rule=rule)
    out = rd / "night"
    ws = out / "workspace"
    return {"res": res, "readme": (ws / "README.md").read_text(), "client": (ws / "bin" / "rehearse").read_text(),
            "report": (out / "report.md").read_text(), "system_prompt": (out / "system-prompt.md").read_text(),
            "nj": json.loads((out / "night.json").read_text())}


class Nights(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jh-clockn-"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def check_on(self, got: dict) -> None:
        nj = got["nj"]
        self.assertTrue(nj["shipped"], nj["ship_reason"])
        self.assertEqual(nj["rule"]["clock_lines"], True)
        d = dt.datetime.fromisoformat(nj["hard_cap"]["deadline"]).timestamp()   # the hard cap's D
        ends = re.search(r"NIGHT_ENDS = ([0-9.]+)   #", got["client"]).group(1)
        self.assertAlmostEqual(float(ends), d, delta=0.001)
        self.assertEqual(got["client"], CL.client(CLIENT, float(ends), TZ))
        end, start = CL.hhmm(d, TZ), CL.hhmm(d - 300, TZ)
        block = CL.readme_end(end, start, TZ, 5)
        self.assertIn("\n" + block + "\n", got["readme"])
        self.assertIn("The night ends at " + end + " (America/New_York time, 5 minutes from the start at " + start + ")",
                      got["readme"])
        self.assertIn(block, got["system_prompt"])
        # the lines Jane read (the fake agent pasted them into its report): each with the night's clock, 4 min left
        rep = got["report"]
        sent = re.search(r"rehearsal \d{6}-[0-9a-f]{6} sent \(all orders\); waiting \((now \d\d:\d\d, \d+ min left)\)\n",
                         rep)
        head = re.search(r"rehearsal 1: lib vs the robot's current library, fast layer alone, \d+ orders "
                         r"\((now \d\d:\d\d, \d+ min left)\)\n", rep)
        status = re.search(r"\n(now \d\d:\d\d, \d+ min left)\n?$", rep)
        self.assertTrue(sent and head and status, rep)
        t_end = d - 300 + nj["wall_s"] + 5
        for m in (sent, head, status):
            hh, mm, left = CLAUSE.fullmatch(m.group(1)).groups()
            self.assertIn(int(left), (3, 4) if nj["wall_s"] > 50 else (4,))
            self.assertIn(f"{hh}:{mm}", {CL.hhmm(t, TZ) for t in (d - 300, d - 240, t_end)})
        self.assertEqual(hits(rep), [])
        self.assertEqual(hits(got["readme"].replace("learning.novel.judges", "")), [])

    def test_key_on(self):
        self.check_on(fake_night(self.tmp, ON))

    def test_key_absent_lineage11_shape(self):
        """Lineage 11's own night key (no clock_lines): bin/rehearse is CLIENT byte for byte, the old end line, and
        nothing Jane reads carries the clock."""
        got = fake_night(self.tmp, l11_night())
        self.assertEqual(got["client"], CLIENT)
        d = dt.datetime.fromisoformat(got["nj"]["hard_cap"]["deadline"]).timestamp()
        self.assertIn("\n" + OLD_END.format(e=CL.hhmm(d, TZ), m=5) + "\n", got["readme"])
        self.assertNotIn(CL.TOGETHER, got["readme"])
        self.assertNotIn("clock_lines", got["nj"]["rule"])
        self.assertIsNone(re.search(r"min left", got["report"] + got["readme"] + got["system_prompt"]))
        self.assertRegex(got["report"], r"sent \(all orders\); waiting\n")

    def test_remote_branch(self):
        """run_night's JH_NIGHT_REMOTE branches (an isolation marked remote): the same README block and the same client
        file (the box runs the workspace it is pushed, bin/rehearse included)."""
        iso = RemoteMarked(test_cmd=[sys.executable, "-m", "unittest", "discover", "-s", "library", "-p", "{test}", "-t",
                                     "."])
        got = fake_night(self.tmp, ON, isolation=iso)
        self.assertEqual(got["nj"]["remote"], {"box": "fake"})
        self.check_on(got)


class NightBox(unittest.TestCase):
    """The night box (night/remote.py RemoteIsolation): handover pushes the workspace the driver wrote (bin/rehearse with
    the clock in it) and the agent's env carries the night's TZ, as on the devbox."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jh-clockr-"))
        self.env = mock.patch.dict(os.environ, {"FLEET_DIR": str(self.tmp / "fleet")})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_handover_pushes_the_client(self):
        from night.tests.test_remote import FakeHost, RemoteBits
        rb = RemoteBits()
        rb.tmp = self.tmp
        from night import remote as R
        rb.R = R
        fh = FakeHost(self.tmp)
        fh.canned["put.py"] = (0, b"PUT_OK\n", b"")
        iso, _ = rb.iso(fh)
        client = CL.client(CLIENT, E_WINTER, TZ)
        (iso.work / "bin").mkdir(parents=True)
        (iso.work / "bin" / "rehearse").write_text(client)
        with mock.patch.object(SB, "chown_tree"), mock.patch.object(NR.subprocess, "run"), \
                mock.patch.object(SB.Sandbox, "write_identity"), mock.patch.object(SB, "FLOOR", self.tmp / "floor"), \
                mock.patch.object(R.SB, "FLOOR", self.tmp / "floor"):
            fh.canned["test -f"] = (0, b"HAVE\n", b"")
            iso.handover()
        rs = [c[0] for c in fh.calls if "rsync" in c[0]]
        self.assertTrue(any(f"{iso.dir}/./work/" in a for a in rs), rs)
        argv = iso.sandbox.argv(["/opt/phi/phi", "-p"], network=False, timeout_s=60,
                                env={"REHEARSE_WAIT_MIN": "90", **NR.night_tz(night_rule(ON))})
        i = argv.index("--clearenv")
        self.assertIn(["--setenv", "TZ", TZ], [argv[j:j + 3] for j in range(i, len(argv) - 2)])
        self.assertEqual((iso.work / "bin" / "rehearse").read_text(), client)


if __name__ == "__main__":
    unittest.main()
