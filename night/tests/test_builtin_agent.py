"""night/agent.py (JANE_NIGHT_AGENT=builtin): the workspace tools and their confinement, then whole tool-calling
sessions against a local fake model server (floor/tests/llmstub.py, 127.0.0.1) for both APIs, and a whole night through
night.run.run_night + local_night (LocalIsolation, the real rehearse spool client, a fake rehearsal rig). No network
beyond the loopback, no sudo, no GPU."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from floor.tests.llmstub import Stub, anthropic_reply, openai_reply
from night import agent as A
from night import run as NR
from veil.tests.fixtures import make_day, make_library

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
KEY = "sk-test-not-a-real-key"
LLM_ENV = ("JANE_LLM_API", "JANE_LLM_BASE_URL", "JANE_LLM_API_KEY", "JANE_LLM_MODEL", "JANE_LLM_EFFORT", "JANE_LLM_PRICE",
           "JANE_LLM_MAX_TOKENS", "JANE_LLM_TIMEOUT_S", "JANE_LLM_RETRIES", "JANE_LLM_SCRIPT", "JANE_LLM_CACHE",
           "OPENAI_API_KEY", "ANTHROPIC_API_KEY", "JANE_NIGHT_AGENT", "JH_NIGHT_ISOLATION", "JH_DEMO_NIGHT_MIN",
           "JANE_AGENT_DEADLINE", "JANE_PI_AGENT_DIR", "JANE_PI_BIN")


def base_env(**kw) -> dict:
    e = {k: v for k, v in os.environ.items() if k not in LLM_ENV}
    e["PYTHONPATH"] = str(REPO)
    e.update(kw)
    return e


class Tools(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.work = self.tmp / "work"
        (self.work / "lib").mkdir(parents=True)
        (self.tmp / "outside.txt").write_text("secret plans\n")
        self.ws = A.Workspace(self.work)

    def test_paths_stay_in_the_workspace(self):
        for bad in ("../outside.txt", str(self.tmp / "outside.txt"), "lib/../../outside.txt", "/etc/passwd"):
            out, err = self.ws.run("read", {"path": bad})
            self.assertTrue(err, bad)
            self.assertIn("outside the workspace", out)
        (self.work / "link").symlink_to(self.tmp / "outside.txt")
        out, err = self.ws.run("read", {"path": "link"})
        self.assertTrue(err)
        out, err = self.ws.run("write", {"path": "link", "content": "x"})
        self.assertTrue(err)
        self.assertEqual((self.tmp / "outside.txt").read_text(), "secret plans\n")
        out, err = self.ws.run("write", {"path": "/work/lib/a.py", "content": "A = 1\n"})   # /work = the workspace
        self.assertFalse(err, out)
        self.assertEqual((self.work / "lib" / "a.py").read_text(), "A = 1\n")

    def test_read_pages_and_lists(self):
        (self.work / "big.txt").write_text("".join(f"line {i}\n" for i in range(1, 2501)))
        out, err = self.ws.run("read", {"path": "big.txt"})
        self.assertFalse(err)
        self.assertTrue(out.startswith("line 1\n"))
        self.assertIn("500 more lines: read again with offset=2001", out)
        out, _ = self.ws.run("read", {"path": "big.txt", "offset": 2499, "limit": 5})
        self.assertEqual(out, "line 2499\nline 2500")
        out, _ = self.ws.run("read", {"path": "."})
        self.assertIn("lib/", out)
        (self.work / "f.jpg").write_bytes(b"\xff\xd8\x00\x00")
        self.assertIn("binary file", self.ws.run("read", {"path": "f.jpg"})[0])
        self.assertTrue(self.ws.run("read", {"path": "nope.txt"})[1])

    def test_edit_needs_one_exact_match(self):
        (self.work / "a.py").write_text("x = 1\ny = 1\n")
        self.assertIn("matches 2 times", self.ws.run("edit", {"path": "a.py", "oldText": " = 1", "newText": " = 2"})[0])
        self.assertIn("not found", self.ws.run("edit", {"path": "a.py", "oldText": "z", "newText": "q"})[0])
        out, err = self.ws.run("edit", {"path": "a.py", "oldText": "y = 1", "newText": "y = 2"})
        self.assertFalse(err, out)
        self.assertEqual((self.work / "a.py").read_text(), "x = 1\ny = 2\n")

    def test_bash_runs_in_the_workspace_without_credentials(self):
        with mock.patch.dict(os.environ, {"JANE_LLM_API_KEY": KEY, "OPENAI_API_KEY": KEY, "SOME_TOKEN": KEY}):
            ws = A.Workspace(self.work)
        (self.work / "bin").mkdir()
        (self.work / "bin" / "hello").write_text("#!/bin/sh\necho hi from bin\n")
        (self.work / "bin" / "hello").chmod(0o755)
        out, err = ws.run("bash", {"command": "pwd; env; hello; exit 3"})
        self.assertFalse(err)
        self.assertIn(str(self.work.resolve()), out)
        self.assertNotIn(KEY, out)
        self.assertIn("hi from bin", out)
        self.assertTrue(out.endswith("exit code: 3"))
        t0 = time.monotonic()
        out, _ = ws.run("bash", {"command": "sleep 30", "timeout": 1})
        self.assertLess(time.monotonic() - t0, 10)
        self.assertIn("exit code: 124", out)
        self.assertIn("unknown tool", ws.run("python", {})[0])
        self.assertIn("bad arguments", ws.run("bash", {"cmd": "ls"})[0])

    def test_trim_elides_old_results_only(self):
        msgs = [{"role": "user", "content": "go"}]
        for i in range(20):
            msgs += [{"role": "assistant", "content": "", "tool_calls": [{"id": f"c{i}", "name": "bash", "arguments": {}}]},
                     {"role": "tool", "tool_call_id": f"c{i}", "content": "x" * 1000}]
        n = A.trim(msgs, 5000)
        self.assertEqual(n, 20 - A.KEEP_RESULTS)
        self.assertTrue(all(m["content"] == "x" * 1000 for m in [m for m in msgs if m["role"] == "tool"][-A.KEEP_RESULTS:]))


def openai_session(req_n: int, req: dict) -> dict:
    """A scripted model: write a file, run it, fix it with edit, read it back, finish."""
    steps = [
        [{"id": "c1", "name": "write", "arguments": {"path": "lib/hello.py", "content": "print('helo')\n"}}],
        [{"id": "c2", "name": "bash", "arguments": {"command": "python3 lib/hello.py"}}],
        [{"id": "c3", "name": "edit", "arguments": {"path": "lib/hello.py", "oldText": "helo", "newText": "hello"}},
         {"id": "c4", "name": "read", "arguments": {"path": "lib/hello.py"}}],
        [{"id": "c5", "name": "read", "arguments": {"path": "../escape.txt"}}],
    ]
    if req_n < len(steps):
        return openai_reply("working on it" if req_n == 0 else "", tool_calls=steps[req_n],
                            usage={"prompt_tokens": 1000 + 100 * req_n, "completion_tokens": 50,
                                   "prompt_tokens_details": {"cached_tokens": 800}})
    return openai_reply("All done.", usage={"prompt_tokens": 2000, "completion_tokens": 20})


class Sessions(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.work = self.tmp / "work"
        self.work.mkdir()
        self.sp = self.tmp / "system-prompt.md"
        self.sp.write_text("You are Jane. Use the tools.")

    def agent(self, env: dict, prompt: str = "Do the task.", args=()) -> tuple[subprocess.CompletedProcess, list]:
        r = subprocess.run([sys.executable, str(REPO / "night" / "agent.py"), "--system-prompt", str(self.sp),
                            "--work", str(self.work), *args], input=prompt, capture_output=True, text=True, timeout=120,
                           env=env)
        events = [json.loads(x) for x in r.stdout.splitlines() if x.strip()]
        return r, events

    def test_openai_tool_session_end_to_end(self):
        with Stub(responder=None) as s:
            s.responder = lambda req: (200, {}, openai_session(len(s.requests) - 1, req))
            r, events = self.agent(base_env(JANE_LLM_API="openai", JANE_LLM_BASE_URL=s.url + "/v1",
                                            JANE_LLM_MODEL="stub-model", JANE_LLM_API_KEY=KEY,
                                            JANE_LLM_PRICE="2,10,0.2,2.5"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual((self.work / "lib" / "hello.py").read_text(), "print('hello')\n")
        types = [e["type"] for e in events]
        self.assertEqual(types[0], "agent_start")
        self.assertEqual(types[-1], "agent_end")
        self.assertEqual(events[-1]["stopped"], "stop")
        ends = [e for e in events if e["type"] == "tool_execution_end"]
        self.assertEqual([e["toolName"] for e in ends], ["write", "bash", "edit", "read", "read"])
        self.assertIn("helo", ends[1]["result"]["content"][0]["text"])
        self.assertTrue(ends[4]["isError"])
        # night.run's own parser prices the stream like phi's
        stream = self.tmp / "phi.jsonl"
        stream.write_text(r.stdout)
        u = NR.phi_usage(stream)
        self.assertEqual((u["messages"], u["tool_calls"], u["errors"]), (5, 5, 0))
        self.assertEqual(u["output"], 4 * 50 + 20)
        self.assertEqual(u["cacheRead"], 4 * 800)
        want = sum((p - 800) * 2 + 50 * 10 + 800 * 0.2 for p in (1000, 1100, 1200, 1300)) + 2000 * 2 + 20 * 10
        self.assertAlmostEqual(u["usd"], round(want / 1e6, 4))
        # what the model saw: the tools, its own calls and their results, in order
        b = s.requests[3]["body"]
        self.assertEqual([t["function"]["name"] for t in b["tools"]], ["read", "write", "edit", "bash"])
        self.assertEqual(b["messages"][0], {"role": "system", "content": "You are Jane. Use the tools."})
        self.assertEqual(b["messages"][1], {"role": "user", "content": "Do the task."})
        roles = [m["role"] for m in b["messages"]]
        self.assertEqual(roles, ["system", "user", "assistant", "tool", "assistant", "tool", "assistant", "tool", "tool"])
        self.assertEqual(b["messages"][-1]["content"], "print('hello')")
        self.assertNotIn(KEY, r.stdout + r.stderr)

    def test_anthropic_tool_session_end_to_end(self):
        def respond(n):
            if n == 0:
                return anthropic_reply("", tool_calls=[{"id": "t1", "name": "bash", "arguments": {"command": "echo hi > x.txt"}}])
            if n == 1:
                return anthropic_reply("", tool_calls=[{"id": "t2", "name": "read", "arguments": {"path": "x.txt"}}])
            return anthropic_reply("Finished.")
        with Stub() as s:
            s.responder = lambda req: (200, {}, respond(len(s.requests) - 1))
            r, events = self.agent(base_env(JANE_LLM_API="anthropic", JANE_LLM_BASE_URL=s.url,
                                            JANE_LLM_MODEL="stub-model", JANE_LLM_API_KEY=KEY, JANE_LLM_EFFORT="low"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual((self.work / "x.txt").read_text(), "hi\n")
        b = s.requests[2]["body"]
        self.assertEqual(b["output_config"], {"effort": "low"})
        self.assertEqual([m["role"] for m in b["messages"]], ["user", "assistant", "user", "assistant", "user"])
        self.assertEqual(b["messages"][4]["content"][0]["type"], "tool_result")
        self.assertEqual(b["messages"][4]["content"][0]["content"], "hi")
        self.assertEqual(b["tools"][3]["name"], "bash")
        self.assertEqual(sum(1 for e in events if e["type"] == "message_end" and e["message"]["role"] == "assistant"), 3)

    def test_turn_cap_and_a_dead_model(self):
        with Stub(responder=lambda req: (200, {}, openai_reply("", tool_calls=[
                {"name": "bash", "arguments": {"command": "true"}}]))) as s:
            r, events = self.agent(base_env(JANE_LLM_API="openai", JANE_LLM_BASE_URL=s.url + "/v1",
                                            JANE_LLM_MODEL="m"), args=["--max-turns", "3"])
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(events[-1]["stopped"], "turns")
        self.assertEqual(len(s.requests), 3)
        with Stub(responder=lambda req: (401, {}, {"error": "bad key"})) as s:
            r, events = self.agent(base_env(JANE_LLM_API="openai", JANE_LLM_BASE_URL=s.url + "/v1", JANE_LLM_MODEL="m",
                                            JANE_LLM_API_KEY=KEY))
        self.assertEqual(r.returncode, 1)
        self.assertEqual(events[-1]["stopped"], "error")
        last = [e for e in events if e["type"] == "message_end"][-1]["message"]
        self.assertEqual(last["stopReason"], "error")
        self.assertNotIn(KEY, r.stdout + r.stderr)

    def test_the_deadline_stops_the_loop(self):
        with Stub(responder=lambda req: (200, {}, openai_reply("", tool_calls=[
                {"name": "bash", "arguments": {"command": "sleep 3"}}]))) as s:
            t0 = time.monotonic()
            r, events = self.agent(base_env(JANE_LLM_API="openai", JANE_LLM_BASE_URL=s.url + "/v1", JANE_LLM_MODEL="m",
                                            JANE_AGENT_DEADLINE=str(time.time() + 8)))
        self.assertLess(time.monotonic() - t0, 30)
        self.assertEqual(events[-1]["stopped"], "time")


R2 = ("from .r1 import R1\n\n\nclass R2(R1):\n    version = 'r2'\n\n\ndef make(sup):\n    return R2(sup)\n")
TEST_R2 = ("import unittest\nfrom library import r2\n\n\nclass T(unittest.TestCase):\n    def test_version(self):\n"
           "        self.assertEqual(r2.make(None).version, 'r2')\n")


def night_model(n: int, req: dict) -> dict:
    """Jane on a good night: read the README, write r2 + its test, run the test, rehearse, write the report, stop."""
    steps = [
        [{"name": "read", "arguments": {"path": "README.md"}}],
        [{"name": "write", "arguments": {"path": "lib/library/r2.py", "content": R2}},
         {"name": "write", "arguments": {"path": "lib/library/test_r2.py", "content": TEST_R2}}],
        [{"name": "bash", "arguments": {"command": "cd lib && python3 -m unittest -q library.test_r2 2>&1 | tail -1"}}],
        [{"name": "bash", "arguments": {"command": "timeout 300 rehearse --all --wait-min 2", "timeout": 300}}],
        [{"name": "write", "arguments": {"path": "night-report.md", "content": "# Night report\n\nr2 rehearsed.\n"}}],
    ]
    if n < len(steps):
        return openai_reply("", tool_calls=[{**c, "id": f"c{n}_{i}"} for i, c in enumerate(steps[n])])
    return openai_reply("Night report written; r2 rehearsed.")


class WholeNight(unittest.TestCase):
    def test_a_builtin_night_ships_through_the_real_driver(self):
        tmp = Path(tempfile.mkdtemp())
        run = tmp / "runs" / "demo-1"
        rd = run / "rounds" / "c3"
        day = rd / "shifts" / "day"
        make_day(day, n=4)
        lib_in = make_library(tmp / "libs" / "base-r1")
        harness = tmp / "cand"
        for rel in ("AGENT.md", "skills/crystallizer/SKILL.md", "skills/realtime/SKILL.md"):
            (harness / rel).parent.mkdir(parents=True, exist_ok=True)
            (harness / rel).write_text((REPO / "jane" / rel).read_text())

        def rehearse_fn(cells, library_pkg_dir, baseline_pkg_dir):
            new = [{**c, "valid": True, "success": True, "strict": True, "usd": 0.0} for c in cells]
            old = [{**c, "valid": True, "success": i % 2 == 0, "strict": True, "usd": 0.0} for i, c in enumerate(cells)]
            return {"new": new, "old": old}

        recipe = {"night_max_min": 5, "max_rehearsals": 2, "max_cells": 84, "ship": {"wins_minus_losses_min": 0}}
        with Stub() as s:
            s.responder = lambda req: (200, {}, night_model(len(s.requests) - 1, req))
            env = {k: "" for k in LLM_ENV}
            env.update(JANE_LLM_API="openai", JANE_LLM_BASE_URL=s.url + "/v1", JANE_LLM_MODEL="stub-model",
                       JANE_LLM_API_KEY=KEY, JH_NIGHT_ISOLATION="local", PYTHONPATH=str(REPO))
            with mock.patch.dict(os.environ, env):
                for k in [k for k, v in env.items() if v == ""]:
                    os.environ.pop(k, None)
                iso, drv = NR.local_night(tmp / "floor")
                iso.test_cmd = [sys.executable, "-m", "unittest", "discover", "-s", "library", "-p", "{test}", "-t", "."]
                res = NR.run_night(rd, lib_in, [day], harness, recipe, rehearse_fn, library_out=tmp / "libs" / "out",
                                   events_path=run / "events.jsonl", candidate="c3",
                                   driver={**drv, "day": "2026-11-17", "keep_night_dir": True}, isolation=iso)
        self.assertEqual(drv["night_agent"], "builtin")
        self.assertTrue(res["shipped"], (res["ship_reason"], (rd / "night" / "agent.stderr.log").read_text()[-2000:]))
        self.assertEqual(res["version_out"], "r2")
        self.assertEqual((res["usage"]["messages"], res["usage"]["tool_calls"]), (6, 6))
        self.assertGreater(res["usage"]["output"], 0)
        self.assertEqual(res["usd"], 0.0)            # no JANE_LLM_PRICE and a free rig: nothing priced
        self.assertTrue((rd / "night" / "report.md").read_text().startswith("# Night report"))
        first = s.requests[0]["body"]["messages"]
        self.assertTrue(first[1]["content"].startswith("Good evening, Jane. Your working directory is tonight's workspace"))
        self.assertNotIn(str(tmp), first[1]["content"])   # the host path never reaches the prompt
        rehearse_out = s.requests[4]["body"]["messages"][-1]["content"]
        self.assertIn("wins 2, losses 0", rehearse_out)
        self.assertIn("OK", s.requests[3]["body"]["messages"][-1]["content"])
        rows = [json.loads(x) for x in (rd / "night" / "workspace" / "shiftlogs" / "calls.jsonl").read_text().splitlines()]
        self.assertTrue(rows and all(r["dir"].startswith("./shiftlogs/WO-") for r in rows), rows[:2])   # cwd-relative


if __name__ == "__main__":
    unittest.main()
