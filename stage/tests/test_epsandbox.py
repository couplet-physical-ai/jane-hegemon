"""D108 rule 11(b): each episode process in bubblewrap (floor/epsandbox.py), under the exam key `episode_sandbox`.

Without the key (every frozen exam, lineage 11's included) the lane script is byte-for-byte what it was and nothing in
floor/epsandbox runs. With the key or the override (JH_EPISODE_SANDBOX=bwrap, or the operator file entry for the
exam), lane.sh runs the batch through floor.epsandbox, the episode command becomes a checked bubblewrap command, and a
sandbox that cannot start writes an invalid row instead of running the episode unsandboxed.
The live test (JH_EPSB_LIVE=1; needs bwrap and `sudo -n`) starts a real sandbox around a probe episode.
"""
from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from floor import epsandbox as ES
from stage import box as B
from stage import lanes as L
from stage.tests.test_cellpkg import kit_spec, lane_dict
from ci import withheld as WH

REPO = Path(__file__).resolve().parents[2]
L11 = REPO / "pack" / "exams" / "lineage-11.json"
LANE = "jl-dev-001"


class Env(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="epsb-"))
        self.env = mock.patch.dict(os.environ, {ES.FILE_ENV: str(self.tmp / "cell-isolation.json")})
        self.env.start()
        for k in (ES.ENV, "JH_EXAM", ES.CFG_ENV):
            os.environ.pop(k, None)

    def tearDown(self):
        self.env.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def exam(self, key: bool) -> Path:
        ex = WH.load_exam(11)
        if key:
            ex[ES.KEY] = ES.BWRAP
        p = self.tmp / "exam.json"
        p.write_text(json.dumps(ex))
        os.environ["JH_EXAM"] = str(p)
        return p


class Key(Env):
    def test_mode(self):
        self.assertIsNone(ES.mode({}))
        self.assertIsNone(ES.mode(None))
        self.assertEqual(ES.mode({ES.KEY: "bwrap"}), "bwrap")
        for bad in ("on", True, "BWRAP", ""):
            with self.assertRaises(ES.SandboxError):
                ES.mode({ES.KEY: bad})

    def test_lineage11_exam_has_no_key_so_off(self):
        self.assertNotIn(ES.KEY, WH.load_exam(11))
        self.exam(False)
        self.assertFalse(ES.on())

    def test_exam_key_on(self):
        self.exam(True)
        self.assertTrue(ES.on())

    def test_env_override_turns_it_on_and_never_off(self):
        self.exam(False)
        os.environ[ES.ENV] = "bwrap"
        self.assertTrue(ES.on())
        os.environ[ES.ENV] = "off"
        with self.assertRaises(ES.SandboxError):   # a typo or "off" never reads as off
            ES.on()
        self.exam(True)
        os.environ[ES.ENV] = ""
        self.assertTrue(ES.on())                  # an exam with the key: always on

    def test_operator_file_override_for_this_exam_only(self):
        p = self.exam(False)
        f = Path(os.environ[ES.FILE_ENV])
        f.write_text(json.dumps({"/some/other/exam.json": {ES.KEY: "bwrap"}}))
        self.assertFalse(ES.on())
        f.write_text(json.dumps({os.path.realpath(p): {ES.KEY: "bwrap"}}))
        self.assertTrue(ES.on())
        f.write_text(json.dumps({os.path.realpath(p): {ES.KEY: "yes"}}))
        with self.assertRaises(ES.SandboxError):
            ES.on()

    def test_override_leaves_the_exam_file_alone(self):
        p = self.exam(False)
        before = p.read_bytes()
        os.environ[ES.ENV] = "bwrap"
        Path(os.environ[ES.FILE_ENV]).write_text(json.dumps({os.path.realpath(p): {ES.KEY: "bwrap"}}))
        self.assertTrue(ES.on())
        self.assertEqual(p.read_bytes(), before)


class LaneScript(Env):
    def test_no_key_script_is_byte_identical(self):
        lane = lane_dict([kit_spec("T101", 960000)])
        with mock.patch.object(ES, "lane_env", side_effect=AssertionError("called")):
            s = L.launch_script(lane)
        self.assertEqual(s, L.launch_script({**lane, "epsb": False}))
        self.assertNotIn("epsandbox", s)
        self.assertNotIn(ES.CFG_ENV, s)

    def test_no_key_launch_sets_nothing(self):
        self.exam(False)
        calls: list = []
        lane = lane_dict([kit_spec("T101", 960000)])

        def fake_bash(box, script, timeout):
            calls.append(script)
            return 0, "LAUNCHED=4242\n", ""
        with mock.patch.object(B, "bash", fake_bash), mock.patch.object(B, "want_src", lambda: "cabc12345"), \
                mock.patch.object(L.CP, "on", lambda *a: False):
            self.assertEqual(L.BoxOps().launch({"id": "i-x", "name": "b", "ip": "10.0.0.1"}, lane), 4242)
        self.assertNotIn("epsandbox", calls[-1])

    def test_key_script(self):
        s = L.launch_script(lane_dict([kit_spec("T101", 960000)], epsb=True))
        lane_sh = s.split("JH_LANE_EOF")[1]
        self.assertIn(f"python -u $HOME/jh/epsb-bin/{ES.source_sha()}.py tasks.kit.batch --plan \"$L/plan.json\"", lane_sh)
        pre = s.split("JH_LANE_EOF")[0]
        self.assertIn(f"cat > $HOME/jh/epsb-bin/{ES.source_sha()}.py.tmp.$$ <<'JH_EPSB_EOF'", pre)
        self.assertIn(Path(ES.__file__).read_text().rstrip("\n") + "\nJH_EPSB_EOF\n", pre)
        self.assertIn(f"export {ES.CFG_ENV}='" + json.dumps({"l2": False, "lane": LANE, "v": 1}, sort_keys=True) + "'",
                      lane_sh)
        self.assertLess(lane_sh.index(ES.CFG_ENV), lane_sh.index("timeout "))

    def test_key_launch_marks_the_lane(self):
        self.exam(True)
        calls: list = []

        def fake_bash(box, script, timeout):
            calls.append(script)
            return 0, "LAUNCHED=4242\n", ""
        with mock.patch.object(B, "bash", fake_bash), mock.patch.object(B, "want_src", lambda: "cabc12345"), \
                mock.patch.object(L.CP, "on", lambda *a: False):
            L.BoxOps().launch({"id": "i-x", "name": "b", "ip": "10.0.0.1"}, lane_dict([kit_spec("T101", 960000)]))
        self.assertIn(f"jh/epsb-bin/{ES.source_sha()}.py tasks.kit.batch", calls[-1])

    def test_key_refuses_a_lane_with_its_own_batch(self):
        with self.assertRaises(ES.SandboxError):
            L.launch_script(lane_dict([kit_spec("T101", 960000)], epsb=True, batch='"$PY" -u -m sim.mujoco.batch'))


def layout(root: Path, lane: str = LANE, python: str = sys.executable) -> dict:
    """A box home: two lanes' cells, run dirs and _gen stages, two libraries, one lab tree and one bundle."""
    H = root / "home"
    lab, src = H / "jh/lab/abc1234", H / "jh/srcs/cabc12345"
    for d in (lab / "learning/eval/_gen" / lane, lab / "learning/eval/_gen/other-lane", src / "floor",
              H / "jh/libs/jhlib_deadbeef/library", H / "jh/libs/jhlib_0badc0de/library",
              H / "jh/cells" / lane / "tasks/T101", H / "jh/cells/other-lane/tasks/T102", H / "jh/pydeps",
              H / ".ssh", H / "jh/runs/job/other-lane/T102/nominal/scripted/s5"):
        d.mkdir(parents=True, exist_ok=True)
    (H / "jh/cells" / lane / "tasks/T101/task.json").write_text('{"id": "T101"}')
    (H / "jh/cells/other-lane/tasks/T102/task.json").write_text('{"id": "T102", "work_order": "other lane"}')
    (H / ".ssh/id_ed25519").write_text("not a key")
    (H / "jh/runs/job/other-lane/T102/nominal/scripted/s5/result.json").write_text('{"success": true}')
    (lab / "learning/eval/_gen/other-lane/stage.usda").write_text("#usda 1.0\n")
    (H / "jh/libs/jhlib_0badc0de/library/r1.py").write_text("OTHER = 1\n")
    shutil.copy2(REPO / "floor" / "epsandbox.py", src / "floor" / "epsandbox.py")
    ep = H / "jh/runs/job" / lane / "T101/nominal/scripted/s1"
    ep.mkdir(parents=True)
    spec = {"task": "T101", "policy": "scripted", "seed": 1, "out": str(ep), "target": "ws://127.0.0.1:18790",
            "crystal": {"library": "jhlib_deadbeef.library.r1", "l2": "off"}}
    (ep / "spec.json").write_text(json.dumps(spec))
    argv = ["timeout", "2400", str(python), "-m", "tasks.kit.episode", "--spec", str(ep / "spec.json")]
    env = {"HOME": str(H), "PATH": "/usr/bin:/bin", "JH_TASKS_DIRS": str(H / "jh/cells" / lane / "tasks"),
           "PYTHONPATH": f"{lab}:{src}:{H}/jh/libs:{H}/jh/pydeps", "SSH_AUTH_SOCK": "/tmp/x"}
    return {"H": H, "lab": lab, "src": src, "ep": ep, "spec": spec, "argv": argv, "env": env}


# The uid/gid plan_for reads (os.getuid/os.getgid) is pinned for these tests: the suite also runs as root (the CI
# container), where the real ids are 0 and check_argv rightly refuses every plan ("the episode must drop root"), which
# would also make the refusal tests pass for the wrong reason. A uid-0 plan is refused in test_root_plan_is_refused.
NONROOT = 4242


class FakeRuntime(Env):
    """The plan tests build their episode command from a python runtime laid out like an interpreter's prefix
    (bin/python3, lib/python3.X/) and set as sys.prefix and sys.base_prefix while the plan is made (runtime_dirs reads
    them), so check_argv accepts the plan whatever python runs the suite: a venv under /data, say, is a runtime dir it
    rightly refuses. The runtime sits under /var/tmp, since check_argv also refuses /tmp."""

    def setUp(self):
        super().setUp()
        if not os.path.isdir("/var/tmp"):
            self.skipTest("no /var/tmp on this machine")
        self.rt = Path(tempfile.mkdtemp(prefix="epsb-rt-", dir="/var/tmp"))
        self.addCleanup(shutil.rmtree, self.rt, True)
        (self.rt / "lib" / f"python{sys.version_info[0]}.{sys.version_info[1]}").mkdir(parents=True)
        self.py = self.rt / "bin" / "python3"
        self.py.parent.mkdir()
        self.py.write_text("#!/bin/sh\n")
        self.py.chmod(0o755)

    def runtime(self):
        return mock.patch.multiple(ES.sys, prefix=str(self.rt), base_prefix=str(self.rt))


class Argv(FakeRuntime):
    def plan(self, l2=False, uid=NONROOT, gid=NONROOT, x=None, **kw):
        x = x or layout(self.tmp, python=self.py)
        with mock.patch.object(ES.os, "getuid", return_value=uid), mock.patch.object(ES.os, "getgid", return_value=gid), \
                self.runtime():
            p = ES.plan_for({"lane": LANE, "l2": l2}, x["argv"], x["spec"], home=str(x["H"]), env=x["env"],
                            lab=str(x["lab"]), src=str(x["src"]), scratch=str(x["H"] / "jh/epsb/1-1"),
                            launcher=str(x["src"] / "floor" / "epsandbox.py"), **kw)
        return x, p

    def test_root_plan_is_refused(self):
        x, p = self.plan()
        self.assertEqual((p["uid"], p["gid"]), (NONROOT, NONROOT))   # plan_for takes the batch's own ids
        ES.check_argv(ES.sandbox_argv(p, ["timeout", "1"]), p)
        for uid, gid in ((0, 0), (0, NONROOT), (NONROOT, 0)):   # a batch running as root: the episode would keep it
            _, q = self.plan(uid=uid, gid=gid, x=x)
            with self.assertRaisesRegex(ES.SandboxError, "must drop root", msg=(uid, gid)):
                ES.check_argv(ES.sandbox_argv(q, ["timeout", "1"]), q)

    def test_episode_argv(self):
        a = ["timeout", "60", "/py", "-m", "tasks.kit.episode", "--spec", "/x/spec.json"]
        self.assertEqual(ES.episode_argv(a), (["timeout", "60"], "/py", "tasks.kit.episode", "/x/spec.json"))
        self.assertIsNotNone(ES.episode_argv([*a[:4], "learning.eval.episode", *a[5:]]))
        for bad in (a[:-1], [*a[:4], "learning.eval.serve", *a[5:]], ["nvidia-smi", "-q"], "timeout 60 /py",
                    ["timeout", "x", *a[2:]]):
            self.assertIsNone(ES.episode_argv(bad))

    def test_plan_binds_only_this_lanes_things(self):
        x, p = self.plan()
        H = str(x["H"])
        self.assertEqual(p["lib"], f"{H}/jh/libs/jhlib_deadbeef")
        self.assertEqual(p["cells"], f"{H}/jh/cells/{LANE}")
        self.assertEqual(p["gen_own"], f"{x['lab']}/learning/eval/_gen/{LANE}")
        self.assertEqual(p["fwd"], {18790: ["127.0.0.1", 18790]})
        self.assertNotIn("SSH_AUTH_SOCK", p["env"])
        self.assertIn(str(self.rt), p["runtime"])
        a = ES.sandbox_argv(p, ["timeout", "2400"])
        ES.check_argv(a, p)
        srcs = [a[i + 1] for i, t in enumerate(a) if t in ("--ro-bind", "--ro-bind-try", "--bind", "--dev-bind")]
        for never in (f"{H}/jh/libs", f"{H}/jh/libs/jhlib_0badc0de", f"{H}/jh/cells", f"{H}/jh/cells/other-lane", H,
                      f"{H}/.ssh", f"{H}/jh/runs", f"{H}/jh/runs/job/other-lane", "/data", "/"):
            self.assertNotIn(never, srcs)
        self.assertEqual([a[i + 1] for i, t in enumerate(a) if t == "--bind"], [str(x["ep"])])
        self.assertEqual(a[:5], ["timeout", "2400", "sudo", "-n", "--"])
        self.assertEqual(a[-5:], [str(self.py), "-m", "tasks.kit.episode", "--spec", str(x["ep"] / "spec.json")])
        self.assertLess(a.index("--tmpfs", a.index(str(x["lab"]))), a.index(p["gen_own"]))

    def test_defaults_find_the_bundle_from_floor(self):
        x = layout(self.tmp)
        (x["src"] / "floor" / "__init__.py").write_text("")
        import importlib.machinery
        spec = importlib.machinery.ModuleSpec("floor", None, origin=str(x["src"] / "floor" / "__init__.py"))
        with mock.patch("importlib.util.find_spec", return_value=spec):
            p = ES.plan_for({"lane": LANE}, x["argv"], x["spec"], home=str(x["H"]), env=x["env"], lab=str(x["lab"]),
                            scratch=str(x["H"] / "jh/epsb/1-1"))
        self.assertEqual(p["src"], str(x["src"]))
        with mock.patch("importlib.util.find_spec", return_value=None), self.assertRaises(ES.SandboxError):
            ES.plan_for({"lane": LANE}, x["argv"], x["spec"], home=str(x["H"]), env=x["env"], lab=str(x["lab"]),
                        scratch=str(x["H"] / "jh/epsb/1-1"))

    def test_launcher_must_be_the_bundle_or_the_lane_copy(self):
        x, p = self.plan()
        for bad in ("/tmp/epsandbox.py", str(x["H"] / "jh/epsb-bin/evil.py")):
            q = {**p, "launcher": bad}
            with self.assertRaises(ES.SandboxError, msg=bad):
                ES.check_argv(ES.sandbox_argv(q, ["timeout", "1"]), q)
        q = {**p, "launcher": str(x["H"] / "jh/epsb-bin" / ("0" * 16 + ".py"))}
        ES.check_argv(ES.sandbox_argv(q, ["timeout", "1"]), q)

    def test_l2_lane_adds_exactly_the_gateway_and_jev(self):
        _, p = self.plan(l2=True)
        self.assertEqual(p["fwd"], {18790: ["127.0.0.1", 18790], 18443: ["127.0.0.1", 18443], 443: ["api.typesafe.ai", 443]})
        self.assertEqual(p["hosts"], ["localhost", "llm.example.internal", "api.typesafe.ai"])

    def test_plan_refuses(self):
        x = layout(self.tmp)
        kw = dict(home=str(x["H"]), lab=str(x["lab"]), src=str(x["src"]), scratch=str(x["H"] / "jh/epsb/1-1"),
                  launcher=str(x["src"] / "floor" / "epsandbox.py"))
        bad_specs = [{**x["spec"], "crystal": {"library": "os.path"}},
                     {**x["spec"], "crystal": {"library": "jhlib_aaaaaaaa.library.r1"}},   # not installed
                     {**x["spec"], "target": "ws://10.0.0.5:8790"}]
        for s in bad_specs:
            with self.assertRaises(ES.SandboxError, msg=s):
                ES.plan_for({"lane": LANE}, x["argv"], s, env=x["env"], **kw)
        with self.assertRaises(ES.SandboxError):   # another lane's cell in JH_TASKS_DIRS
            ES.plan_for({"lane": LANE}, x["argv"], x["spec"],
                        env={**x["env"], "JH_TASKS_DIRS": str(x["H"] / "jh/cells/other-lane/tasks")}, **kw)
        with self.assertRaises(ES.SandboxError):   # the episode dir is another lane's
            ES.plan_for({"lane": "other-lane"}, x["argv"], x["spec"], env=x["env"], **kw)

    def test_check_refuses_every_widening(self):
        x, p = self.plan()
        H = str(x["H"])
        a = ES.sandbox_argv(p, ["timeout", "2400"])
        j = a.index("--clearenv")

        def ins(*items):
            return a[:j] + list(items) + a[j:]
        bad = {
            "other cell": ins("--ro-bind", f"{H}/jh/cells/other-lane", f"{H}/jh/cells/other-lane"),
            "all cells": ins("--ro-bind", f"{H}/jh/cells", f"{H}/jh/cells"),
            "all libraries": ins("--ro-bind", f"{H}/jh/libs", f"{H}/jh/libs"),
            "another library": ins("--ro-bind", f"{H}/jh/libs/jhlib_0badc0de", f"{H}/jh/libs/jhlib_0badc0de"),
            "run dirs": ins("--ro-bind", f"{H}/jh/runs", f"{H}/jh/runs"),
            "home": ins("--ro-bind", H, H),
            "ssh": ins("--ro-bind", f"{H}/.ssh", f"{H}/.ssh"),
            "data": ins("--ro-bind", "/data", "/data"),
            "root": ins("--ro-bind", "/", "/"),
            "host proc": ins("--ro-bind", "/proc", "/hostproc"),
            "write lab": ins("--bind", str(x["lab"]), str(x["lab"])),
            "write home": ins("--bind", H, H),
            "dotdot": ins("--ro-bind", f"{x['lab']}/../../cells", "/c"),
            "renamed": ins("--ro-bind", f"{x['lab']}", "/elsewhere"),
            "share net": ins("--share-net"),
            "cap": ins("--cap-add", "ALL"),
            "device": ins("--dev-bind", "/dev/sda", "/dev/sda"),
            "tmpfs over a bind": ins("--tmpfs", f"{H}/jh"),
        }
        for why, argv in bad.items():
            with self.assertRaises(ES.SandboxError, msg=why):
                ES.check_argv(argv, p)
        for flag in ("--unshare-net", "--unshare-pid", "--die-with-parent"):
            with self.assertRaises(ES.SandboxError, msg=flag):
                ES.check_argv([t for t in a if t != flag], p)
        t = a.index("inside")
        with self.assertRaises(ES.SandboxError):   # root inside
            ES.check_argv(a[:t + 1] + ["0"] + a[t + 2:], p)
        with self.assertRaises(ES.SandboxError):   # another command
            ES.check_argv(a[:-1] + ["/tmp/other.json"], p)
        with self.assertRaises(ES.SandboxError):   # no sudo -n
            i = a.index("bwrap")
            ES.check_argv(a[:i - 3] + a[i:], p)
        with self.assertRaises(ES.SandboxError):   # other lanes' stages not masked
            k = a.index("--tmpfs", a.index(str(x["lab"])))
            ES.check_argv(a[:k - 2] + a[k + 2:], p)
        with self.assertRaises(ES.SandboxError):
            ES.check_argv(a[:j + 1] + ["--setenv", "LD_PRELOAD", "/x.so"] + a[j + 1:], p)


class FailClosed(Env):
    def test_no_bwrap_writes_an_invalid_row_and_runs_nothing(self):
        x = layout(self.tmp)
        ran: list = []
        with mock.patch.object(ES, "_ORIG_RUN", lambda *a, **k: ran.append(a) or subprocess.CompletedProcess(a, 0)), \
                mock.patch.dict(ES._STATE, {"ready": "bwrap is not installed", "n": 0}):
            r = ES.run(x["argv"], stdout=subprocess.DEVNULL)
        self.assertEqual(r.returncode, 1)
        self.assertEqual(ran, [])
        row = json.loads((x["ep"] / "result.json").read_text())
        self.assertFalse(row["valid"])
        self.assertEqual(row["invalid_reason"], "infra: episode sandbox: bwrap is not installed")
        self.assertIn("infra", row["invalid_reason"])   # lab batch.py retries an infra row; the runner then re-queues it

    def test_a_refused_plan_writes_an_invalid_row_and_runs_nothing(self):
        x = layout(self.tmp)
        ran: list = []
        os.environ[ES.CFG_ENV] = json.dumps({"lane": "other-lane"})
        with mock.patch.object(ES, "_ORIG_RUN", lambda *a, **k: ran.append(a) or subprocess.CompletedProcess(a, 0)), \
                mock.patch.dict(ES._STATE, {"ready": "", "n": 0}):
            ES.run(x["argv"], env=x["env"])
        self.assertEqual(ran, [])
        self.assertIn("infra: episode sandbox: SandboxError", json.loads((x["ep"] / "result.json").read_text())["invalid_reason"])

    def test_other_calls_pass_through(self):
        seen: list = []
        with mock.patch.object(ES, "_ORIG_RUN", lambda *a, **k: seen.append(a[0]) or "ok"):
            self.assertEqual(ES.run(["nvidia-smi", "-q"]), "ok")
        self.assertEqual(seen, [["nvidia-smi", "-q"]])

    def test_wrapper_refuses_an_unknown_batch(self):
        self.assertEqual(ES.main(["sim.mujoco.batch", "--plan", "x"]), 2)


PROBE = r'''
import json, os, socket, sys
spec = json.load(open(sys.argv[sys.argv.index("--spec") + 1]))
H = os.environ["HOME"]
def tryread(p):
    try:
        if os.path.isdir(p):
            return "READ dir of %d entries" % len(os.listdir(p))
        with open(p, "rb") as f:
            return "READ %d bytes" % len(f.read())
    except Exception as e:
        return "DENIED " + type(e).__name__
def tryconn(host, port, talk=False):
    try:
        s = socket.create_connection((host, port), timeout=3)
        d = b""
        if talk:
            s.sendall(b"ping\n"); d = s.recv(64)
        s.close()
        return ("CONNECTED " + d.decode(errors="replace")).strip()
    except Exception as e:
        return "DENIED " + type(e).__name__
out = {
    "own cell": tryread(os.environ["JH_TASKS_DIRS"] + "/T101/task.json"),
    "other cell": tryread(H + "/jh/cells/other-lane/tasks/T102/task.json"),
    "other lane results": tryread(H + "/jh/runs/job/other-lane/T102/nominal/scripted/s5/result.json"),
    "other library": tryread(H + "/jh/libs/jhlib_0badc0de/library/r1.py"),
    "other lane stage": tryread(spec["gen"] + "/other-lane/stage.usda"),
    "ssh": tryread(H + "/.ssh/id_ed25519"),
    "data": tryread("/data/jane-hegemon/fleet"),
    "other process environ": tryread("/proc/%d/environ" % spec["probe_pid"]),
    "metadata": tryconn("169.254.169.254", 80),
    "server": tryconn("127.0.0.1", int(spec["target"].rsplit(":", 1)[1]), True),
    "uid": os.getuid(),
}
open(os.path.join(spec["out"], "result.json"), "w").write(json.dumps({"valid": True, "probe": out}))
'''


@unittest.skipUnless(os.environ.get("JH_EPSB_LIVE") == "1", "live sandbox test: JH_EPSB_LIVE=1 (needs bwrap, sudo -n)")
class Live(Env):
    def test_probe_denied_inside_and_read_outside(self):
        root = Path(tempfile.mkdtemp(prefix="epsb-live-", dir=os.environ.get("JH_EPSB_LIVE_DIR") or None))
        self.addCleanup(shutil.rmtree, root, True)
        x = layout(root)
        os.chmod(root, 0o755)
        (x["lab"] / "tasks/kit").mkdir(parents=True)
        for p in ("tasks/__init__.py", "tasks/kit/__init__.py"):
            (x["lab"] / p).write_text("")
        (x["lab"] / "tasks/kit/episode.py").write_text(PROBE)
        (x["H"] / "jh/epsb-bin").mkdir(parents=True)   # the lane script's copy of the launcher (bin_lines)
        shutil.copy2(REPO / "floor" / "epsandbox.py", x["H"] / "jh/epsb-bin" / (ES.source_sha() + ".py"))
        srv = socket.socket()
        srv.bind(("127.0.0.1", 0))
        srv.listen(4)
        port = srv.getsockname()[1]

        def echo():
            while True:
                try:
                    c, _ = srv.accept()
                except OSError:
                    return
                c.sendall(b"pong " + c.recv(64))
                c.close()
        threading.Thread(target=echo, daemon=True).start()
        self.addCleanup(srv.close)
        spec = {**x["spec"], "target": f"ws://127.0.0.1:{port}", "gen": str(x["lab"] / "learning/eval/_gen"),
                "probe_pid": os.getpid()}
        (x["ep"] / "spec.json").write_text(json.dumps(spec))
        env = {**x["env"], "PYTHONPATH": f"{x['lab']}:{x['src']}"}
        os.environ[ES.CFG_ENV] = json.dumps({"lane": LANE, "l2": False})
        argv = ["timeout", "120", "/usr/bin/python3", "-m", "tasks.kit.episode", "--spec", str(x["ep"] / "spec.json")]
        with mock.patch.dict(os.environ, {"HOME": str(x["H"])}), mock.patch.dict(ES._STATE, {"ready": None, "n": 0}), \
                mock.patch.object(ES, "_real", lambda p: os.path.realpath(os.path.expanduser(p))):
            orig = ES.plan_for
            with mock.patch.object(ES, "plan_for", lambda cfg, a, s, **k: orig(
                    cfg, a, s, **{**k, "lab": str(x["lab"]), "src": str(x["src"]), "home": str(x["H"]),
                                  "launcher": str(x["H"] / "jh/epsb-bin" / (ES.source_sha() + ".py"))})):
                r = ES.run(argv, env=env, capture_output=True, text=True, timeout=200)
        rp = x["ep"] / "result.json"
        self.assertTrue(rp.exists(), (r.returncode, r.stdout[-2000:], r.stderr[-2000:]))
        res = json.loads(rp.read_text())
        self.assertTrue(res.get("valid"), (res, r.stdout[-2000:], r.stderr[-2000:]))
        pr = res["probe"]
        self.assertTrue(pr["own cell"].startswith("READ"), pr)
        self.assertEqual(pr["server"], "CONNECTED pong ping", pr)
        for k in ("other cell", "other lane results", "other library", "other lane stage", "ssh", "data",
                  "other process environ", "metadata"):
            self.assertTrue(pr[k].startswith("DENIED"), (k, pr))
        self.assertNotEqual(pr["uid"], 0)
        self.assertEqual(json.loads((x["ep"] / "sandbox.json").read_text())["sandbox"], "bwrap")
        # the same probe without the sandbox reads them (so this test can fail)
        (x["ep"] / "result.json").unlink()
        p = subprocess.run(argv, env=env, capture_output=True, text=True, timeout=200, cwd=str(x["lab"]))
        off = json.loads((x["ep"] / "result.json").read_text())["probe"]
        for k in ("other cell", "other lane results", "other library", "other lane stage", "ssh", "other process environ"):
            self.assertTrue(off[k].startswith("READ"), (k, off, p.stderr[-500:]))



# ------------------------------------------------------------------------------------------------ L13 dynamics lanes
BASE_COMMIT = "89914cce"   # origin/main before the dynamics sandbox (jh-l13-dynwire): the static path is pinned to it


def base_epsandbox():
    """floor/epsandbox.py as it was at BASE_COMMIT, loaded as its own module (skips when git cannot show it)."""
    import importlib.util
    r = subprocess.run(["git", "-C", str(REPO), "show", f"{BASE_COMMIT}:floor/epsandbox.py"], capture_output=True,
                       text=True, timeout=30, env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
    if r.returncode != 0:
        raise unittest.SkipTest(f"git show {BASE_COMMIT}: {r.stderr.strip()[:200]}")
    d = Path(tempfile.mkdtemp(prefix="epsb-base-"))
    f = d / "epsandbox_base.py"
    f.write_text(r.stdout)
    spec = importlib.util.spec_from_file_location("epsandbox_base", f)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    shutil.rmtree(d, ignore_errors=True)
    return m


def dyn_layout(root: Path, lane: str = LANE, source: str = "library", python: str = sys.executable) -> dict:
    """layout() plus a dynamics episode of this lane: tasks.kit.dynbatch's runner command and spec."""
    x = layout(root, lane, python)
    H = x["H"]
    (x["lab"] / "robots/tools").mkdir(parents=True, exist_ok=True)
    (x["lab"] / "robots/tools/serve_lab.py").write_text("")
    ep = H / "jh/runs/job" / lane / "T1350/nominal/scripted/s960000"
    ep.mkdir(parents=True)
    reflex = {"source": "library", "lib_prefix": "jhlib_deadbeef"} if source == "library" else {"source": source}
    spec = {"task": "T1350", "policy": "scripted", "seed": 960000, "batch_module": "tasks.kit.dynbatch",
            "kind": "dynamics", "episode_timeout_s": 1800,
            "params": {"dyn": {"tid": "T1350", "lab_commit": "abc1234", "reflex": reflex, "condition": "nominal"}}}
    (ep / "spec.json").write_text(json.dumps(spec))
    argv = [str(python), "-u", "-m", "tasks.kit.dyn.runner", "--spec", str(ep / "spec.json"), "--out", str(ep)]
    return {**x, "ep": ep, "spec": spec, "argv": argv}


class DynArgv(FakeRuntime):
    def plan(self, x=None, cfg=None, uid=NONROOT, **kw):
        x = x or dyn_layout(self.tmp, python=self.py)
        with mock.patch.object(ES.os, "getuid", return_value=uid), mock.patch.object(ES.os, "getgid", return_value=uid), \
                self.runtime():
            p = ES.plan_dyn(cfg or {"lane": LANE, "l2": False}, x["argv"], x["spec"], home=str(x["H"]),
                            env=kw.pop("env", x["env"]), lab=kw.pop("lab", str(x["lab"])), src=str(x["src"]),
                            scratch=str(x["H"] / "jh/epsb/1-1"), launcher=str(x["src"] / "floor" / "epsandbox.py"), **kw)
        return x, p

    def test_dyn_argv(self):
        a = ["/py", "-u", "-m", "tasks.kit.dyn.runner", "--spec", "/r/ep/spec.json", "--out", "/r/ep"]
        self.assertEqual(ES.dyn_argv(a), ("/py", "/r/ep/spec.json", "/r/ep"))
        for bad in (a[:-1], [*a[:3], "tasks.kit.dynbatch", *a[4:]], [*a[:5], "/r/other/spec.json", *a[6:]],
                    [*a[:5], "/r/ep/s.json", *a[6:]], ["/py", "-m", "tasks.kit.dyn.runner", *a[4:], "x"],
                    ["timeout", "60", "/py", "-m", "tasks.kit.episode", "--spec", "/x/spec.json"]):
            self.assertIsNone(ES.dyn_argv(bad), bad)
        self.assertIsNone(ES.episode_argv(a))   # the static run() patch never sees a runner command

    def test_plan_binds_only_this_episodes_things(self):
        x, p = self.plan()
        H = str(x["H"])
        self.assertEqual(p["kind"], "dyn")
        self.assertEqual(p["lib"], f"{H}/jh/libs/jhlib_deadbeef")
        self.assertEqual(p["cells"], f"{H}/jh/cells/{LANE}")
        self.assertEqual((p["fwd"], p["hosts"], p["physx"], p["look"]), ({}, ["localhost"], None, []))
        self.assertEqual(p["cmd"], x["argv"])
        a = ES.sandbox_argv(p, ["timeout", "-k", "30", "1755"])
        ES.check_argv(a, p)
        srcs = [a[i + 1] for i, t in enumerate(a) if t in ("--ro-bind", "--ro-bind-try", "--bind", "--dev-bind")]
        for never in (f"{H}/jh/libs", f"{H}/jh/libs/jhlib_0badc0de", f"{H}/jh/cells", f"{H}/jh/cells/other-lane", H,
                      f"{H}/.ssh", f"{H}/jh/runs", f"{H}/jh/runs/job/other-lane", "/data", "/", "/tmp"):
            self.assertNotIn(never, srcs)
        self.assertFalse([s_ for s_ in srcs if s_.startswith("/tmp/labrobots_physx")])
        self.assertEqual([a[i + 1] for i, t in enumerate(a) if t == "--bind"], [str(x["ep"])])
        self.assertIn("/etc/vulkan", srcs)
        self.assertEqual(a[:7], ["timeout", "-k", "30", "1755", "sudo", "-n", "--"])
        t = a.index("inside")
        self.assertEqual(a[t + 3], "")   # no forwarded port at all
        self.assertEqual(a[t + 5:], x["argv"])
        for flag in ("--unshare-net", "--unshare-pid", "--unshare-ipc", "--die-with-parent", "--new-session"):
            self.assertIn(flag, a)
        self.assertEqual(a[a.index("--chdir") + 1], str(x["lab"]))

    def test_frozen_references_and_hold_bind_no_library(self):
        for src in ("frdyn", "oracle", "trap04", "hold"):
            root = self.tmp / src
            x, p = self.plan(dyn_layout(root, source=src, python=self.py))
            self.assertIsNone(p["lib"], src)
            ES.check_argv(ES.sandbox_argv(p, ["timeout", "1"]), p)

    def test_plan_refuses(self):
        x = dyn_layout(self.tmp)
        H = x["H"]
        bad = {
            "help-on": dict(cfg={"lane": LANE, "l2": True}),
            "object reflex": dict(spec={**x["spec"], "params": {"dyn": {**x["spec"]["params"]["dyn"],
                                                                         "reflex": {"source": "object", "so": "/x.so"}}}}),
            "not a jhlib": dict(spec={**x["spec"], "params": {"dyn": {**x["spec"]["params"]["dyn"],
                                                                       "reflex": {"source": "library", "lib_prefix": "os"}}}}),
            "library not installed": dict(spec={**x["spec"], "params": {"dyn": {
                **x["spec"]["params"]["dyn"], "reflex": {"source": "library", "lib_prefix": "jhlib_aaaaaaaa"}}}}),
            "not a dynamics spec": dict(spec={**x["spec"], "batch_module": "tasks.kit.batch"}),
            "other lane's cell": dict(env={**x["env"], "JH_TASKS_DIRS": str(H / "jh/cells/other-lane/tasks")}),
            "libs elsewhere": dict(env={**x["env"], "JH_DYN_LIBS": "/data/jane-hegemon/libs"}),
            "lab elsewhere": dict(env={**x["env"], "JH_DYN_LAB": str(H / "jh/lab/other")}),
            "lab outside ~/jh/lab": dict(lab=str(H / "jh/srcs")),
            "another lane's episode": dict(cfg={"lane": "other-lane"}),
        }
        for why, kw in bad.items():
            spec = kw.pop("spec", x["spec"])
            cfg = kw.pop("cfg", {"lane": LANE})
            with self.assertRaises(ES.SandboxError, msg=why):
                ES.plan_dyn(cfg, x["argv"], spec, home=str(H), env=kw.pop("env", x["env"]),
                            lab=kw.pop("lab", str(x["lab"])), src=str(x["src"]), scratch=str(H / "jh/epsb/1-1"),
                            launcher=str(x["src"] / "floor" / "epsandbox.py"))
        with self.assertRaises(ES.SandboxError):   # a static episode command is not a runner command
            ES.plan_dyn({"lane": LANE}, layout(self.tmp / "s")["argv"], x["spec"], home=str(H), env=x["env"],
                        lab=str(x["lab"]), src=str(x["src"]), scratch=str(H / "jh/epsb/1-1"))

    def test_lab_defaults_to_the_lanes_cwd_lab_tree(self):
        x = dyn_layout(self.tmp, python=self.py)
        with mock.patch.object(ES.os, "getcwd", return_value=str(x["lab"])):
            _, p = self.plan(x, lab=None)
        self.assertEqual(p["lab"], str(x["lab"]))
        with mock.patch.object(ES.os, "getcwd", return_value=str(self.tmp)):   # not a lab tree: ~/jh/lab/<lab_commit>
            _, p = self.plan(x, lab=None)
        self.assertEqual(p["lab"], str(x["lab"]))

    def test_check_refuses_every_widening(self):
        x, p = self.plan()
        H = str(x["H"])
        a = ES.sandbox_argv(p, ["timeout", "1"])
        j = a.index("--clearenv")
        t = a.index("inside")

        def ins(*items):
            return a[:j] + list(items) + a[j:]
        bad = {
            "other cell": ins("--ro-bind", f"{H}/jh/cells/other-lane", f"{H}/jh/cells/other-lane"),
            "all libraries": ins("--ro-bind", f"{H}/jh/libs", f"{H}/jh/libs"),
            "another library": ins("--ro-bind", f"{H}/jh/libs/jhlib_0badc0de", f"{H}/jh/libs/jhlib_0badc0de"),
            "run dirs": ins("--ro-bind", f"{H}/jh/runs", f"{H}/jh/runs"),
            "home caches": ins("--bind", f"{H}/.cache", f"{H}/.cache"),
            "data": ins("--ro-bind", "/data", "/data"),
            "write lab": ins("--bind", str(x["lab"]), str(x["lab"])),
            "share net": ins("--share-net"),
            "dri": ins("--dev-bind", "/dev/dri", "/dev/dri"),
            "a forwarder": a[:t + 3] + ["8790"] + a[t + 4:],
            "a static episode instead": a[:t + 5] + [sys.executable, "-m", "learning.eval.episode", "--spec",
                                                     str(x["ep"] / "spec.json")],
            "another episode's out": a[:-1] + [str(x["ep"].parent)],
        }
        for why, argv in bad.items():
            with self.assertRaises(ES.SandboxError, msg=why):
                ES.check_argv(argv, p)
        with self.assertRaises(ES.SandboxError):
            ES.check_argv(ES.sandbox_argv({**p, "fwd": {8790: ["127.0.0.1", 8790]}}, ["timeout", "1"]),
                          {**p, "fwd": {8790: ["127.0.0.1", 8790]}})

    def test_static_plan_and_argv_are_the_base_commits(self):
        """The static episode's plan and bwrap argv, byte for byte what BASE_COMMIT built (no key, no bind, no check
        changed for static lanes)."""
        base = base_epsandbox()
        x = layout(self.tmp, python=self.py)
        for l2 in (False, True):
            got, want = [], []
            for mod, out in ((ES, got), (base, want)):
                with mock.patch.object(mod.os, "getuid", return_value=NONROOT), \
                        mock.patch.object(mod.os, "getgid", return_value=NONROOT), self.runtime():
                    p = mod.plan_for({"lane": LANE, "l2": l2}, x["argv"], x["spec"], home=str(x["H"]), env=x["env"],
                                     lab=str(x["lab"]), src=str(x["src"]), scratch=str(x["H"] / "jh/epsb/1-1"),
                                     launcher=str(x["src"] / "floor" / "epsandbox.py"))
                    a = mod.sandbox_argv(p, ["timeout", "2400"])
                    mod.check_argv(a, p)
                    out += [p, a]
            self.assertEqual(got, want)
            # every widening the base check refused, the new check refuses (and nothing it allowed is refused)
            a, p = got[1], got[0]
            j = a.index("--clearenv")
            H = str(x["H"])
            for extra in (["--ro-bind", f"{H}/jh/libs", f"{H}/jh/libs"], ["--bind", H, H], ["--share-net"],
                          ["--ro-bind", "/etc/vulkan", "/etc/vulkan"]):
                argv = a[:j] + extra + a[j:]
                outs = []
                for mod in (ES, base):
                    try:
                        mod.check_argv(argv, p)
                        outs.append("ok")
                    except (ES.SandboxError, base.SandboxError):
                        outs.append("refused")
                self.assertEqual(outs[0], outs[1], extra)


class DynWrapper(Env):
    def test_main_patches_popen_for_dynbatch_only(self):
        ran = {}

        def fake_run_module(name, run_name=None, alter_sys=False):
            ran.update(name=name, popen=subprocess.Popen, run=subprocess.run, argv=list(sys.argv))
        orig_popen, orig_run, orig_argv = subprocess.Popen, subprocess.run, list(sys.argv)
        try:
            with mock.patch("runpy.run_module", fake_run_module), mock.patch.dict(ES._STATE, {"dyn_timeout": None}):
                ES.main(["tasks.kit.dynbatch", "--plan", "p", "--out", "o", "--episode-timeout", "900"])
                self.assertEqual(ES._STATE["dyn_timeout"], 900.0)
            self.assertIs(ran["popen"], ES.DynPopen)
            self.assertIs(ran["run"], orig_run)
            self.assertEqual(ran["argv"][0], "tasks.kit.dynbatch")
        finally:
            subprocess.Popen, subprocess.run, sys.argv = orig_popen, orig_run, orig_argv
        try:
            with mock.patch("runpy.run_module", fake_run_module):
                ES.main(["tasks.kit.batch", "--plan", "p"])
            self.assertIs(ran["popen"], orig_popen)
            self.assertIs(ran["run"], ES.run)
        finally:
            subprocess.Popen, subprocess.run, sys.argv = orig_popen, orig_run, orig_argv

    def test_other_popen_calls_pass_through(self):
        p = ES.DynPopen([sys.executable, "-c", "print('hi')"], stdout=subprocess.PIPE, text=True)
        self.assertEqual(p.communicate(timeout=60)[0].strip(), "hi")
        self.assertIsNone(p._epsb)

    def test_a_runner_that_cannot_be_sandboxed_runs_nothing(self):
        x = dyn_layout(self.tmp)
        for why, state in (("bwrap is not installed", {"ready": "bwrap is not installed", "n": 0}),
                           ("lane", {"ready": "", "n": 0})):   # no JH_EPSB lane config: the plan is refused
            (x["ep"] / "result.json").unlink(missing_ok=True)
            seen: list = []
            orig = ES._ORIG_POPEN.__init__

            def spy(self_, args, *a, **k):
                seen.append(list(args))
                orig(self_, args, *a, **k)
            with mock.patch.dict(ES._STATE, state), mock.patch.object(ES._ORIG_POPEN, "__init__", spy):
                pr = ES.DynPopen(x["argv"], stdout=subprocess.DEVNULL)
                self.assertEqual(pr.wait(timeout=60), 0)
            self.assertEqual(seen, [["true"]], why)   # the runner never started
            row = json.loads((x["ep"] / "result.json").read_text())
            self.assertFalse(row["valid"])
            self.assertTrue(row["invalid_reason"].startswith("infra: episode sandbox: "), row)
            self.assertIn(why, row["invalid_reason"])

    def test_a_sandbox_that_dies_or_times_out_leaves_an_invalid_row(self):
        x = dyn_layout(self.tmp)
        for rc, log, want in ((124, "", "episode timed out after"), (1, "bwrap: Can't mount proc\n", "could not start"),
                              (3, "Traceback: the runner\n", None)):
            (x["ep"] / "result.json").unlink(missing_ok=True)
            (x["ep"] / "episode.log").write_text(log)
            plan = {"scratch": str(self.tmp / "scr"), "ep": str(x["ep"])}
            (self.tmp / "scr").mkdir(exist_ok=True)
            with mock.patch.object(ES, "_dyn_build", lambda a, e: (([sys.executable, "-c", f"raise SystemExit({rc})"],
                                                                    plan), x["spec"])):
                pr = ES.DynPopen(x["argv"])
                self.assertEqual(pr.wait(timeout=60), rc)
            self.assertFalse((self.tmp / "scr").exists())   # the episode's scratch is gone with it
            rp = x["ep"] / "result.json"
            if want is None:   # the batch's own row (tasks.kit.dynbatch: rc without a result = apparatus)
                self.assertFalse(rp.exists())
                continue
            row = json.loads(rp.read_text())
            self.assertFalse(row["valid"])
            self.assertIn(want, row["invalid_reason"])

    def test_dynbatch_reads_the_sandbox_refusal_as_invalid(self):
        """tasks.kit.dynbatch run_one through the wrapper (the batch's own code, unchanged): a refused sandbox is an
        invalid row, never an unsandboxed episode."""
        from tasks.kit import dynbatch as DB
        x = dyn_layout(self.tmp)
        out = x["H"] / "jh/runs/job" / LANE
        spec = {**x["spec"], "chaos": None}
        with mock.patch.dict(ES._STATE, {"ready": "sudo -n refused (rc 1)", "n": 0}), \
                mock.patch.object(DB.subprocess, "Popen", ES.DynPopen):
            res = DB.run_one(spec, out, 60)
        self.assertFalse(res["valid"])
        self.assertEqual(res["invalid_reason"], "infra: episode sandbox: sudo -n refused (rc 1)")
        self.assertEqual(json.loads((out / DB.ep_rel(spec) / "result.json").read_text())["valid"], False)

    def test_lane_script_runs_dynbatch_through_the_sandbox(self):
        from stage import dyncells as DC
        from tasks.kit.dyn import spec as DS
        e = WH.exam(12)
        e["dynamics"] = {"tasks": {"T1350": {"category": "roll-stop", "task_type": "trap"}}, "reps": 1}
        specs = DC.specs(e, DS.reflex_library("jhlib_00ff00ff"))
        s = L.launch_script(lane_dict(specs, epsb=True, lab_commit="9ddb6bf"))
        lane_sh = s.split("JH_LANE_EOF")[1]
        self.assertIn(f"python -u $HOME/jh/epsb-bin/{ES.source_sha()}.py tasks.kit.dynbatch --plan \"$L/plan.json\"",
                      lane_sh)
        self.assertIn(f"export {ES.CFG_ENV}='" + json.dumps({"l2": False, "lane": LANE, "v": 1}, sort_keys=True) + "'",
                      lane_sh)
        self.assertNotIn("wallbatch", lane_sh)
        with self.assertRaises(ES.SandboxError):
            L.launch_script(lane_dict(specs, epsb=True, l2_on=True))
        self.assertNotIn("epsandbox", L.launch_script(lane_dict(specs)))   # no key: the dynamics lane as before


DYN_PROBE = r"""
import json, os, socket, sys
a = sys.argv
spec_p, out = a[a.index("--spec") + 1], a[a.index("--out") + 1]
spec = json.load(open(spec_p))
H = os.environ["HOME"]
def tryread(p):
    try:
        if os.path.isdir(p):
            return "READ dir of %d entries" % len(os.listdir(p))
        with open(p, "rb") as f:
            return "READ %d bytes" % len(f.read())
    except Exception as e:
        return "DENIED " + type(e).__name__
def trywrite(p):
    try:
        with open(p, "w") as f:
            f.write("x")
        return "WROTE"
    except Exception as e:
        return "DENIED " + type(e).__name__
def tryconn(host, port):
    try:
        socket.create_connection((host, port), timeout=3).close()
        return "CONNECTED"
    except Exception as e:
        return "DENIED " + type(e).__name__
lib = H + "/jh/libs/" + spec["params"]["dyn"]["reflex"]["lib_prefix"]
probe = {
    "own library": tryread(lib + "/library/r1.py"),
    "own cell": tryread(os.environ["JH_TASKS_DIRS"] + "/T101/task.json"),
    "other cell": tryread(H + "/jh/cells/other-lane/tasks/T102/task.json"),
    "other lane results": tryread(H + "/jh/runs/job/other-lane/T102/nominal/scripted/s5/result.json"),
    "other library": tryread(H + "/jh/libs/jhlib_0badc0de/library/r1.py"),
    "other lane stage": tryread(spec["gen"] + "/other-lane/stage.usda"),
    "ssh": tryread(H + "/.ssh/id_ed25519"),
    "data": tryread("/data/jane-hegemon/fleet"),
    "other process environ": tryread("/proc/%d/environ" % spec["probe_pid"]),
    "write lab": trywrite(spec["lab"] + "/x.txt"),
    "write library": trywrite(lib + "/library/x.py"),
    "write cache": trywrite(H + "/cache.bin"),
    "metadata": tryconn("169.254.169.254", 80),
    "host server": tryconn("127.0.0.1", int(spec["host_port"])),
    "uid": os.getuid(),
    "cwd": os.getcwd(),
}
open(os.path.join(out, "result.json"), "w").write(json.dumps({"valid": True, "score": 0.5, "probe": probe}))
"""


@unittest.skipUnless(os.environ.get("JH_EPSB_LIVE") == "1", "live sandbox test: JH_EPSB_LIVE=1 (needs bwrap, sudo -n)")
class DynLive(Env):
    def test_runner_denied_inside_and_read_outside(self):
        """A probe in place of tasks.kit.dyn.runner, started by tasks.kit.dynbatch run_one (the batch's own code)
        through DynPopen: a real bubblewrap around the runner command."""
        from tasks.kit import dynbatch as DB
        root = Path(tempfile.mkdtemp(prefix="epsb-dynlive-", dir=os.environ.get("JH_EPSB_LIVE_DIR") or None))
        self.addCleanup(shutil.rmtree, root, True)
        x = dyn_layout(root)
        os.chmod(root, 0o755)
        (x["H"] / "jh/libs/jhlib_deadbeef/library/r1.py").write_text("MINE = 1\n")
        (x["lab"] / "tasks/kit/dyn").mkdir(parents=True)
        for q in ("tasks/__init__.py", "tasks/kit/__init__.py", "tasks/kit/dyn/__init__.py"):
            (x["lab"] / q).write_text("")
        (x["lab"] / "tasks/kit/dyn/runner.py").write_text(DYN_PROBE)
        (x["H"] / "jh/epsb-bin").mkdir(parents=True)
        launcher = x["H"] / "jh/epsb-bin" / (ES.source_sha() + ".py")
        shutil.copy2(REPO / "floor" / "epsandbox.py", launcher)
        srv = socket.socket()
        srv.bind(("127.0.0.1", 0))
        srv.listen(4)
        self.addCleanup(srv.close)
        out = x["H"] / "jh/runs/job" / LANE
        spec = {**x["spec"], "chaos": None, "gen": str(x["lab"] / "learning/eval/_gen"), "probe_pid": os.getpid(),
                "host_port": srv.getsockname()[1], "lab": str(x["lab"])}
        env = {**x["env"], "PYTHONPATH": f"{x['lab']}:{x['src']}"}
        os.environ[ES.CFG_ENV] = json.dumps({"lane": LANE, "l2": False})
        orig = ES.plan_dyn
        with mock.patch.dict(os.environ, {"HOME": str(x["H"]), **env}), \
                mock.patch.dict(ES._STATE, {"ready": None, "n": 0, "dyn_timeout": 600}), \
                mock.patch.object(ES, "plan_dyn", lambda cfg, a, s, **k: orig(
                    cfg, a, s, **{**k, "lab": str(x["lab"]), "src": str(x["src"]), "home": str(x["H"]),
                                  "launcher": str(launcher)})), \
                mock.patch.object(DB.subprocess, "Popen", ES.DynPopen):
            res = DB.run_one(spec, out, 300, python="/usr/bin/python3")
        ep = out / DB.ep_rel(spec)
        log = (ep / "episode.log").read_text(errors="replace")[-2000:] if (ep / "episode.log").exists() else ""
        self.assertTrue(res.get("valid"), (res, log))
        pr = res["probe"]
        for k in ("own library", "own cell"):
            self.assertTrue(pr[k].startswith("READ"), (k, pr))
        self.assertEqual(pr["write cache"], "WROTE", pr)   # the private $HOME tmpfs (Isaac's caches)
        for k in ("other cell", "other lane results", "other library", "other lane stage", "ssh", "data",
                  "other process environ", "write lab", "write library", "metadata", "host server"):
            self.assertTrue(pr[k].startswith("DENIED"), (k, pr))
        self.assertNotEqual(pr["uid"], 0)
        self.assertEqual(pr["cwd"], str(x["lab"]))
        self.assertFalse((x["H"] / "cache.bin").exists())   # nothing the runner wrote outside its episode dir stays
        sb = json.loads((ep / "sandbox.json").read_text())
        self.assertEqual((sb["sandbox"], sb["kind"], sb["lib"], sb["fwd"]), ("bwrap", "dynamics", "jhlib_deadbeef", []))
        # the same probe without the sandbox reads them (so this test can fail)
        (ep / "result.json").unlink()
        here = os.getcwd()
        os.chdir(x["lab"])   # the lane's cwd (stage/box.py env_prelude cds into the lab tree)
        try:
            with mock.patch.dict(os.environ, {"HOME": str(x["H"]), **env}):
                off = DB.run_one(spec, out, 300, python="/usr/bin/python3")["probe"]
        finally:
            os.chdir(here)
        for k in ("other cell", "other lane results", "other library", "ssh", "other process environ", "host server"):
            self.assertTrue(off[k].startswith(("READ", "CONNECTED")), (k, off))


if __name__ == "__main__":
    unittest.main()
