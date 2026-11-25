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
        ex = json.loads(L11.read_text())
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
        self.assertNotIn(ES.KEY, json.loads(L11.read_text()))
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
        lane = lane_dict([kit_spec("T001", 960000)])
        with mock.patch.object(ES, "lane_env", side_effect=AssertionError("called")):
            s = L.launch_script(lane)
        self.assertEqual(s, L.launch_script({**lane, "epsb": False}))
        self.assertNotIn("epsandbox", s)
        self.assertNotIn(ES.CFG_ENV, s)

    def test_no_key_launch_sets_nothing(self):
        self.exam(False)
        calls: list = []
        lane = lane_dict([kit_spec("T001", 960000)])

        def fake_bash(box, script, timeout):
            calls.append(script)
            return 0, "LAUNCHED=4242\n", ""
        with mock.patch.object(B, "bash", fake_bash), mock.patch.object(B, "want_src", lambda: "cabc12345"), \
                mock.patch.object(L.CP, "on", lambda *a: False):
            self.assertEqual(L.BoxOps().launch({"id": "i-x", "name": "b", "ip": "10.0.0.1"}, lane), 4242)
        self.assertNotIn("epsandbox", calls[-1])

    def test_key_script(self):
        s = L.launch_script(lane_dict([kit_spec("T001", 960000)], epsb=True))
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
            L.BoxOps().launch({"id": "i-x", "name": "b", "ip": "10.0.0.1"}, lane_dict([kit_spec("T001", 960000)]))
        self.assertIn(f"jh/epsb-bin/{ES.source_sha()}.py tasks.kit.batch", calls[-1])

    def test_key_refuses_a_lane_with_its_own_batch(self):
        with self.assertRaises(ES.SandboxError):
            L.launch_script(lane_dict([kit_spec("T001", 960000)], epsb=True, batch='"$PY" -u -m sim.mujoco.batch'))


def layout(root: Path, lane: str = LANE) -> dict:
    """A box home: two lanes' cells, run dirs and _gen stages, two libraries, one lab tree and one bundle."""
    H = root / "home"
    lab, src = H / "jh/lab/abc1234", H / "jh/srcs/cabc12345"
    for d in (lab / "learning/eval/_gen" / lane, lab / "learning/eval/_gen/other-lane", src / "floor",
              H / "jh/libs/jhlib_deadbeef/library", H / "jh/libs/jhlib_0badc0de/library",
              H / "jh/cells" / lane / "tasks/T001", H / "jh/cells/other-lane/tasks/T002", H / "jh/pydeps",
              H / ".ssh", H / "jh/runs/job/other-lane/T002/nominal/scripted/s5"):
        d.mkdir(parents=True, exist_ok=True)
    (H / "jh/cells" / lane / "tasks/T001/task.json").write_text('{"id": "T001"}')
    (H / "jh/cells/other-lane/tasks/T002/task.json").write_text('{"id": "T002", "work_order": "other lane"}')
    (H / ".ssh/id_ed25519").write_text("not a key")
    (H / "jh/runs/job/other-lane/T002/nominal/scripted/s5/result.json").write_text('{"success": true}')
    (lab / "learning/eval/_gen/other-lane/stage.usda").write_text("#usda 1.0\n")
    (H / "jh/libs/jhlib_0badc0de/library/r1.py").write_text("OTHER = 1\n")
    shutil.copy2(REPO / "floor" / "epsandbox.py", src / "floor" / "epsandbox.py")
    ep = H / "jh/runs/job" / lane / "T001/nominal/scripted/s1"
    ep.mkdir(parents=True)
    spec = {"task": "T001", "policy": "scripted", "seed": 1, "out": str(ep), "target": "ws://127.0.0.1:18790",
            "crystal": {"library": "jhlib_deadbeef.library.r1", "l2": "off"}}
    (ep / "spec.json").write_text(json.dumps(spec))
    argv = ["timeout", "2400", sys.executable, "-m", "tasks.kit.episode", "--spec", str(ep / "spec.json")]
    env = {"HOME": str(H), "PATH": "/usr/bin:/bin", "JH_TASKS_DIRS": str(H / "jh/cells" / lane / "tasks"),
           "PYTHONPATH": f"{lab}:{src}:{H}/jh/libs:{H}/jh/pydeps", "SSH_AUTH_SOCK": "/tmp/x"}
    return {"H": H, "lab": lab, "src": src, "ep": ep, "spec": spec, "argv": argv, "env": env}


# The uid/gid plan_for reads (os.getuid/os.getgid) is pinned for these tests: the suite also runs as root (the CI
# container), where the real ids are 0 and check_argv rightly refuses every plan ("the episode must drop root"), which
# would also make the refusal tests pass for the wrong reason. A uid-0 plan is refused in test_root_plan_is_refused.
NONROOT = 4242


class Argv(Env):
    def plan(self, l2=False, uid=NONROOT, gid=NONROOT, x=None, **kw):
        x = x or layout(self.tmp)
        with mock.patch.object(ES.os, "getuid", return_value=uid), mock.patch.object(ES.os, "getgid", return_value=gid):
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
        a = ES.sandbox_argv(p, ["timeout", "2400"])
        ES.check_argv(a, p)
        srcs = [a[i + 1] for i, t in enumerate(a) if t in ("--ro-bind", "--ro-bind-try", "--bind", "--dev-bind")]
        for never in (f"{H}/jh/libs", f"{H}/jh/libs/jhlib_0badc0de", f"{H}/jh/cells", f"{H}/jh/cells/other-lane", H,
                      f"{H}/.ssh", f"{H}/jh/runs", f"{H}/jh/runs/job/other-lane", "/data", "/"):
            self.assertNotIn(never, srcs)
        self.assertEqual([a[i + 1] for i, t in enumerate(a) if t == "--bind"], [str(x["ep"])])
        self.assertEqual(a[:5], ["timeout", "2400", "sudo", "-n", "--"])
        self.assertEqual(a[-5:], [sys.executable, "-m", "tasks.kit.episode", "--spec", str(x["ep"] / "spec.json")])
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
        self.assertEqual(p["hosts"], ["localhost", "llm.dev.exowatt.com", "api.typesafe.ai"])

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
    "own cell": tryread(os.environ["JH_TASKS_DIRS"] + "/T001/task.json"),
    "other cell": tryread(H + "/jh/cells/other-lane/tasks/T002/task.json"),
    "other lane results": tryread(H + "/jh/runs/job/other-lane/T002/nominal/scripted/s5/result.json"),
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


if __name__ == "__main__":
    unittest.main()
