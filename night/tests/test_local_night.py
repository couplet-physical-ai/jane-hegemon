"""The single-machine night's switches in night/run.py and stage/round.py: JANE_NIGHT_AGENT / JH_NIGHT_ISOLATION
selection, the agent_cmd placeholders, the work_inside task prompt, JH_DEMO_NIGHT_MIN (refused on lineage-N), the pi
models.json writer (never the key), and round.night_local / night_preflight through floor.llm. Offline."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from floor.tests.llmstub import Stub, openai_reply
from night import run as NR
from night import sandbox as SB
from veil.logs import hits

REPO = Path(__file__).resolve().parents[2]
KEY = "sk-test-not-a-real-key"
CLEAR = ("JANE_LLM_API", "JANE_LLM_BASE_URL", "JANE_LLM_API_KEY", "JANE_LLM_MODEL", "JANE_LLM_EFFORT", "JANE_LLM_PRICE",
         "JANE_LLM_MAX_TOKENS", "JANE_LLM_TIMEOUT_S", "JANE_LLM_RETRIES", "JANE_LLM_SCRIPT", "OPENAI_API_KEY",
         "ANTHROPIC_API_KEY", "JANE_NIGHT_AGENT", "JH_NIGHT_ISOLATION", "JH_DEMO_NIGHT_MIN", "JANE_PI_AGENT_DIR",
         "JANE_PI_BIN", "JH_FLOOR_ROOT", "JH_GATEWAY_URL", "JH_GATEWAY_KEY")


def env(**kw) -> dict:
    return {**{k: v for k, v in os.environ.items() if k not in CLEAR}, **kw}


class Selection(unittest.TestCase):
    def test_defaults(self):
        self.assertEqual(NR.night_agent_kind({}), "phi")                                    # production
        self.assertEqual(NR.night_agent_kind({"JH_NIGHT_ISOLATION": "local"}), "builtin")
        self.assertEqual(NR.night_agent_kind({"JH_NIGHT_ISOLATION": "local", "JANE_LLM_API": "scripted"}), "scripted")
        self.assertEqual(NR.night_agent_kind({"JH_NIGHT_ISOLATION": "local", "JANE_NIGHT_AGENT": "PI"}), "pi")
        with self.assertRaises(ValueError):
            NR.night_agent_kind({"JANE_NIGHT_AGENT": "claude"})
        self.assertFalse(NR.local_isolation_on({"JH_NIGHT_ISOLATION": "bwrap"}))

    def test_agent_commands(self):
        b = NR.local_agent_cmd("builtin", {})
        self.assertEqual(b[1:], [str(REPO / "night" / "agent.py"), "--system-prompt", "{system_prompt}", "--work", "{work}"])
        self.assertEqual(NR.local_agent_cmd("scripted", {})[1], str(REPO / "night" / "scripted_agent.py"))
        p = NR.local_agent_cmd("pi", {"JANE_LLM_API": "openai", "JANE_LLM_MODEL": "qwen3-coder", "JANE_LLM_EFFORT": "low",
                                      "JANE_PI_BIN": "/opt/pi/bin/pi"})
        self.assertEqual(p[:6], ["/opt/pi/bin/pi", "-p", "--mode", "json", "--model", "jane/qwen3-coder"])
        self.assertEqual(p[p.index("--thinking") + 1], "low")
        self.assertEqual(p[p.index("--tools") + 1], "read,bash,edit,write")
        self.assertEqual(p[-2:], ["--system-prompt", "{system_prompt}"])
        self.assertNotIn("--thinking", NR.local_agent_cmd("pi", {"JANE_LLM_API": "openai", "JANE_LLM_MODEL": "m"}))
        with self.assertRaises(ValueError):
            NR.local_agent_cmd("phi", {})

    def test_placeholders_are_filled(self):
        iso = NR.LocalIsolation()
        tmp = Path(tempfile.mkdtemp())
        iso.prepare(tmp / "n-1")
        pdir = tmp / "n-1" / NR.PROMPT_DIR
        pdir.mkdir()
        (pdir / "task.md").write_text("Good evening, Jane.")
        drv = {"agent_cmd": ["python3", "agent.py", "--system-prompt", "{system_prompt}", "--work", "{work}", "{home}"]}
        cmd, kw = NR.agent_argv(drv, iso, pdir, "Good evening, Jane.")
        self.assertEqual(cmd[3], str(pdir / "system-prompt.md"))
        self.assertEqual(cmd[5], str(iso.work))
        self.assertEqual(cmd[6], str(iso.home))
        cmd, _ = NR.agent_argv({"agent_cmd": ["x", "--literal"]}, iso, pdir, "p")   # no placeholder: as before
        self.assertEqual(cmd[:2], ["x", "--literal"])

    def test_task_prompt(self):
        self.assertEqual(NR.task_prompt(1, "23:00"), NR.task_prompt(1, "23:00", SB.S_WORK))   # the sandbox: unchanged
        self.assertIn("/work/shiftlogs", NR.task_prompt(1, "23:00"))
        local = NR.task_prompt(1, "23:00", "/srv/someone/runs/demo-1/night-floor/n-abc/work")
        self.assertNotIn("/work", local)
        self.assertNotIn("/srv", local)
        self.assertIn("shiftlogs/", local)
        self.assertIn("library r2", local)
        self.assertEqual(hits(local), [])


class DemoNightMin(unittest.TestCase):
    def test_caps_on_a_demo_run(self):
        with mock.patch.dict(os.environ, env(JH_DEMO_NIGHT_MIN="4")):
            self.assertEqual(NR.demo_night_min(120, Path("/tmp/runs/demo-1/rounds/c1")), 4)
            self.assertEqual(NR.demo_night_min(3, Path("/tmp/runs/demo-1/rounds/c1")), 3)   # never longer
        with mock.patch.dict(os.environ, env(JH_DEMO_NIGHT_MIN="0")):
            self.assertEqual(NR.demo_night_min(120, Path("/tmp/runs/demo-1/rounds/c1")), 1)
        with mock.patch.dict(os.environ, env()):
            self.assertEqual(NR.demo_night_min(120, Path("/tmp/runs/lineage-3/rounds/c1")), 120)   # unset: as before

    def test_refused_on_a_lineage_run(self):
        with mock.patch.dict(os.environ, env(JH_DEMO_NIGHT_MIN="4")):
            with self.assertRaisesRegex(ValueError, "lineage run"):
                NR.demo_night_min(120, Path("/srv/x/runs/lineage-14/rounds/c1"))
            with self.assertRaisesRegex(ValueError, "lineage run"):
                NR.demo_night_min(120, Path("/tmp/runs/lineage-2/rounds/c1.n1"))
            self.assertEqual(NR.demo_night_min(120, Path("/tmp/runs/lineage-x/rounds/c1")), 4)   # not lineage-N
        with mock.patch.dict(os.environ, env(JH_DEMO_NIGHT_MIN="soon")):
            with self.assertRaises(ValueError):
                NR.demo_night_min(120, Path("/tmp/runs/demo/rounds/c1"))


class PiModels(unittest.TestCase):
    def test_models_json_names_the_key_variable_never_the_key(self):
        d = Path(tempfile.mkdtemp())
        e = {"JANE_LLM_API": "anthropic", "JANE_LLM_BASE_URL": "https://api.anthropic.com/v1", "JANE_LLM_MODEL": "claude-x",
             "ANTHROPIC_API_KEY": KEY, "JANE_LLM_PRICE": "3,15", "JANE_LLM_EFFORT": "high"}
        NR.pi_models(d, e)
        text = (d / "models.json").read_text()
        self.assertNotIn(KEY, text)
        m = json.loads(text)["providers"]["jane"]
        self.assertEqual((m["baseUrl"], m["api"], m["apiKey"]), ("https://api.anthropic.com", "anthropic-messages",
                                                                 "$ANTHROPIC_API_KEY"))
        self.assertEqual(m["models"][0]["cost"], {"input": 3.0, "output": 15.0, "cacheRead": 3.0, "cacheWrite": 3.0})
        self.assertTrue(m["models"][0]["reasoning"])
        self.assertEqual(oct((d / "models.json").stat().st_mode & 0o777), "0o600")
        NR.pi_models(d, {"JANE_LLM_API": "openai", "JANE_LLM_BASE_URL": "http://127.0.0.1:8080/v1", "JANE_LLM_MODEL": "q"})
        m = json.loads((d / "models.json").read_text())["providers"]["jane"]
        self.assertEqual((m["baseUrl"], m["api"], m["apiKey"]), ("http://127.0.0.1:8080/v1", "openai-completions", "none"))
        for bad in ({}, {"JANE_LLM_API": "scripted"}, {"JANE_LLM_API": "openai", "JANE_LLM_BASE_URL": "http://x"}):
            with self.assertRaises(ValueError):
                NR.pi_models(d, bad)

    def test_local_night_for_pi(self):
        tmp = Path(tempfile.mkdtemp())
        e = {"JH_NIGHT_ISOLATION": "local", "JANE_NIGHT_AGENT": "pi", "JANE_LLM_API": "openai",
             "JANE_LLM_BASE_URL": "http://127.0.0.1:8080/v1", "JANE_LLM_MODEL": "q"}
        iso, drv = NR.local_night(tmp / "floor", env=e)
        self.assertEqual(drv["night_agent"], "pi")
        self.assertEqual(dict(iso.extra_env), {"PI_CODING_AGENT_DIR": str(tmp / "floor" / "pi-agent")})
        self.assertTrue((tmp / "floor" / "pi-agent" / "models.json").exists())
        self.assertNotIn("raw_root", drv)            # no lab tree: no references


class RoundWiring(unittest.TestCase):
    """stage/round.py's night() helpers. round.py reads the exam at import; the tests point JH_EXAM at a stub."""

    @classmethod
    def setUpClass(cls):
        import importlib  # noqa: PLC0415
        import stage  # noqa: PLC0415
        tmp = Path(tempfile.mkdtemp())
        (tmp / "exam.json").write_text(json.dumps({"lab_commit": "0" * 12}))
        cls.saved = (sys.modules.pop("stage.round", None), stage.__dict__.pop("round", None))
        with mock.patch.dict(os.environ, {"JH_EXAM": str(tmp / "exam.json")}):
            cls.R = importlib.import_module("stage.round")

    @classmethod
    def tearDownClass(cls):   # the stub-exam module never leaks into another test's `from stage import round`
        import stage  # noqa: PLC0415
        mod, attr = cls.saved
        sys.modules.pop("stage.round", None)
        stage.__dict__.pop("round", None)
        if mod is not None:
            sys.modules["stage.round"] = mod
        if attr is not None:
            stage.round = attr

    def test_night_local(self):
        R = self.R
        run = Path(tempfile.mkdtemp()) / "demo-1"
        with mock.patch.dict(os.environ, env(), clear=True):
            self.assertIsNone(R.night_local(run))
        with mock.patch.dict(os.environ, env(JANE_NIGHT_AGENT="builtin"), clear=True):
            with self.assertRaisesRegex(RuntimeError, "JH_NIGHT_ISOLATION=local"):
                R.night_local(run)
        with mock.patch.dict(os.environ, env(JH_NIGHT_ISOLATION="local", JANE_LLM_API="scripted"), clear=True):
            iso, drv = R.night_local(run)
        self.assertIsInstance(iso, NR.LocalIsolation)
        self.assertEqual((drv["night_agent"], drv["floor_root"]), ("scripted", str(run / "night-floor")))
        lab = Path(tempfile.mkdtemp())
        with mock.patch.dict(os.environ, env(JH_NIGHT_ISOLATION="local", JH_FLOOR_ROOT="/tmp/fl"), clear=True), \
                mock.patch.object(R, "LAB", lab):
            iso, drv = R.night_local(run)
        self.assertEqual((drv["night_agent"], drv["floor_root"], iso.lab), ("builtin", "/tmp/fl", lab))

    def test_preflight_through_jhllm(self):
        R = self.R
        with mock.patch.dict(os.environ, env(JH_NIGHT_ISOLATION="local", JANE_LLM_API="scripted"), clear=True), \
                mock.patch("veil.canary.messages_call", side_effect=AssertionError("the gateway was called")):
            R.night_preflight()                      # scripted night: skipped
        with Stub() as s:
            s.push(200, openai_reply("ready"))       # a local server: no cost, still fine
            s.push(200, openai_reply(""))
            e = env(JANE_LLM_API="openai", JANE_LLM_BASE_URL=s.url + "/v1", JANE_LLM_MODEL="m", JANE_LLM_API_KEY=KEY)
            with mock.patch.dict(os.environ, e, clear=True), \
                    mock.patch("veil.canary.messages_call", side_effect=AssertionError("the gateway was called")):
                R.night_preflight()
                with self.assertRaisesRegex(RuntimeError, "night preflight failed") as cm:
                    R.night_preflight()      # no text: the night does not start
        self.assertNotIn(KEY, str(cm.exception))
        self.assertEqual(s.requests[0]["body"]["messages"][-1]["content"], "Reply with the single word: ready")

    def test_a_scripted_local_night_through_round_night(self):
        """stage.round.night() end to end with JH_NIGHT_ISOLATION=local and the scripted agent: the preflight is
        skipped, the night runs under LocalIsolation, ships r2 at 0 tokens, and is not taken for a dead model."""
        from stage import box as B  # noqa: PLC0415
        from veil.tests.fixtures import make_library, make_shift  # noqa: PLC0415
        R = self.R
        tmp = Path(tempfile.mkdtemp())
        run = tmp / "runs" / "demo-1"
        day = run / "rounds" / "c1" / "shifts" / "day"
        jane = [{"kind": "decide", "src": "l2j", "t_apply": 4.0, "ok": True, "choice": "REGRASP", "why": "slipped",
                 "failure": "grasp missed", "log": []}]
        for i, seed in enumerate((940111, 940112)):
            make_shift(day, "P4a/v2:stall_long/hard", seed, rep=i, calls=jane, floor_wo=f"WO-{8001 + i}")
        lib_in = make_library(tmp / "libs" / "base-r1")
        cand = tmp / "cand"
        for rel in ("AGENT.md", "skills/crystallizer/SKILL.md", "skills/crystallizer/recipe.json",
                    "skills/realtime/SKILL.md"):
            (cand / rel).parent.mkdir(parents=True, exist_ok=True)
            (cand / rel).write_text((REPO / "jane" / rel).read_text())

        def fake_arm(run_, cand_id, phase, split, cells, lib_pkg, *a, **k):
            return [{**c, "valid": True, "success": True, "strict": True, "usd": 0.0} for c in cells]

        def fake_old(run_, cand_id, cand_dir, cells, base, k, name, nk, dl):
            return [{**c, "valid": True, "success": i % 2 == 0, "strict": True, "usd": 0.0} for i, c in enumerate(cells)]

        e = env(JH_NIGHT_ISOLATION="local", JANE_LLM_API="scripted", JH_DEMO_NIGHT_MIN="3")
        with mock.patch.dict(os.environ, e, clear=True), mock.patch.object(R, "LIBS", tmp / "libs"), \
                mock.patch.object(R, "arm", fake_arm), mock.patch.object(R, "rehearse_old_leg", fake_old), \
                mock.patch.object(B, "check_library", lambda p: None), \
                mock.patch("veil.canary.messages_call", side_effect=AssertionError("the gateway was called")):
            res = R.night(run, "c1", cand, lib_in, day, fake=False)
        self.assertTrue(res["shipped"], res["ship_reason"])
        self.assertEqual((res["version_out"], res["usd"]), ("r2", 0.0))
        self.assertEqual(res["usage"]["output"], 0)
        self.assertTrue((run / "night-floor").is_dir())
        self.assertIn('"grasp missed"', (Path(res["library_out"]) / "library" / "r2.py").read_text())
        events = [json.loads(x) for x in (run / "events.jsonl").read_text().splitlines()]
        self.assertNotIn("night-failed", [ev.get("event") for ev in events])

    def test_preflight_unset_is_the_gateway(self):
        R = self.R
        seen = {}

        def fake_call(key, system, content, **kw):
            seen.update(key=key, kw=kw)
            return {"content": [{"type": "text", "text": "ready"}], "usage": {"input_tokens": 10, "output_tokens": 2}}
        with mock.patch.dict(os.environ, env(), clear=True), mock.patch("night.run.gateway_key", lambda: "k"), \
                mock.patch("veil.canary.messages_call", fake_call):
            R.night_preflight()
        self.assertEqual(seen["key"], "k")


if __name__ == "__main__":
    unittest.main()
