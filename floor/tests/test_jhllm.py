"""floor.llm (jhllm): config from the environment, the openai / anthropic / scripted providers against a local stub
server on 127.0.0.1, retries, the 400 fallbacks, key hygiene, and floor.realtime.Gateway delegating to it. No network."""
from __future__ import annotations

import json
import os
import socket
import unittest
from pathlib import Path
from unittest import mock

from floor import llm as L
from floor import realtime as R
from floor.tests.llmstub import Stub, anthropic_reply, openai_reply

KEY = "sk-test-not-a-real-key"
REPO = Path(__file__).resolve().parents[2]
CLEAN = {k: "" for k in ("JANE_LLM_API", "JANE_LLM_BASE_URL", "JANE_LLM_API_KEY", "JANE_LLM_MODEL", "JANE_LLM_EFFORT",
                         "JANE_LLM_MAX_TOKENS", "JANE_LLM_TIMEOUT_S", "JANE_LLM_PRICE", "JANE_LLM_RETRIES",
                         "JANE_LLM_SCRIPT", "JANE_LLM_CACHE", "OPENAI_API_KEY", "ANTHROPIC_API_KEY", "JH_GATEWAY_URL",
                         "JH_GATEWAY_KEY")}


def env(**kw) -> dict:
    return {**CLEAN, **kw}


def quiet_client(cfg, logs=None, sleeps=None):
    return L.Client(cfg, sleep=(sleeps.append if sleeps is not None else (lambda s: None)),
                    log=(logs.append if logs is not None else (lambda s: None)))


class ConfigFromEnv(unittest.TestCase):
    def test_unset_is_the_legacy_gateway(self):
        c = L.from_env(env())
        self.assertTrue(c.legacy)
        self.assertFalse(L.active(env()))
        self.assertEqual((c.api, c.model, c.effort), ("openai", L.LEGACY_MODEL, L.LEGACY_EFFORT))
        self.assertEqual(c.url, L.LEGACY_URL)
        self.assertEqual(c.problem, "not_configured")
        c = L.from_env(env(JH_GATEWAY_URL="https://gw.example.internal/v1/chat/completions", JH_GATEWAY_KEY=KEY))
        self.assertEqual(c.url, "https://gw.example.internal/v1/chat/completions")
        self.assertIsNone(c.problem)

    def test_openai_values_and_fallbacks(self):
        c = L.from_env(env(JANE_LLM_API="openai", JANE_LLM_BASE_URL="http://127.0.0.1:9/v1/", JANE_LLM_MODEL="m",
                           JANE_LLM_EFFORT="none", JANE_LLM_MAX_TOKENS="900", JANE_LLM_TIMEOUT_S="12",
                           JANE_LLM_PRICE="1,2"))
        self.assertTrue(L.active(env(JANE_LLM_API="openai")))
        self.assertEqual(c.url, "http://127.0.0.1:9/v1/chat/completions")
        self.assertIsNone(c.effort)                 # none: no reasoning parameter
        self.assertEqual((c.max_tokens, c.timeout_s, c.price), (900, 12.0, (1.0, 2.0, 1.0, 1.0)))
        self.assertIsNone(c.problem)                # a local server: no key needed
        self.assertIsNone(c.api_key)
        c = L.from_env(env(JANE_LLM_API="openai", JANE_LLM_MODEL="m", OPENAI_API_KEY=KEY))
        self.assertEqual((c.base_url, c.api_key, c.key_source), (L.DEFAULT_BASE["openai"], KEY, "OPENAI_API_KEY"))
        c = L.from_env(env(JANE_LLM_API="anthropic", JANE_LLM_MODEL="m", ANTHROPIC_API_KEY=KEY, OPENAI_API_KEY="other"))
        self.assertEqual((c.url, c.key_source), ("https://api.anthropic.com/v1/messages", "ANTHROPIC_API_KEY"))

    def test_problems_are_recorded_never_raised(self):
        self.assertIn("JANE_LLM_MODEL", L.from_env(env(JANE_LLM_API="openai", OPENAI_API_KEY=KEY)).problem)
        self.assertIn("no API key", L.from_env(env(JANE_LLM_API="openai", JANE_LLM_MODEL="m")).problem)
        self.assertIn("want one of", L.from_env(env(JANE_LLM_API="bedrock")).problem)
        self.assertIn("JANE_LLM_PRICE", L.from_env(env(JANE_LLM_API="scripted", JANE_LLM_PRICE="x")).problem)
        self.assertIn("JANE_LLM_TIMEOUT_S", L.from_env(env(JANE_LLM_API="scripted", JANE_LLM_TIMEOUT_S="-1")).problem)
        r = L.Client(L.from_env(env(JANE_LLM_API="openai", OPENAI_API_KEY=KEY))).ask("s", "hi")
        self.assertFalse(r["ok"])
        self.assertIn("JANE_LLM_MODEL", r["error"])

    def test_the_gateway_key_only_goes_to_the_gateway(self):
        c = L.from_env(env(JANE_LLM_API="openai", JANE_LLM_MODEL="m", JH_GATEWAY_KEY=KEY))
        self.assertIsNone(c.api_key)                # api.openai.com never gets the internal key
        c = L.from_env(env(JANE_LLM_API="anthropic", JH_GATEWAY_URL="https://gw.example.internal/v1/chat/completions",
                           JH_GATEWAY_KEY=KEY))
        self.assertEqual((c.api_key, c.url, c.model), (KEY, "https://gw.example.internal/v1/messages", L.LEGACY_MODEL))

    def test_the_key_is_never_in_repr_or_describe(self):
        c = L.from_env(env(JANE_LLM_API="openai", JANE_LLM_MODEL="m", JANE_LLM_API_KEY=KEY))
        self.assertNotIn(KEY, repr(c))
        self.assertNotIn(KEY, json.dumps(c.describe()))
        self.assertEqual(c.describe()["key"], "set (JANE_LLM_API_KEY)")


class OpenAI(unittest.TestCase):
    def cfg(self, url, **kw):
        return L.from_env(env(JANE_LLM_API="openai", JANE_LLM_BASE_URL=url + "/v1", JANE_LLM_MODEL="stub-model",
                              JANE_LLM_API_KEY=KEY, **kw))

    def test_request_and_reply(self):
        with Stub() as s:
            s.push(200, openai_reply("ready", usage={"prompt_tokens": 1000, "completion_tokens": 10,
                                                     "prompt_tokens_details": {"cached_tokens": 400}}))
            r = quiet_client(self.cfg(s.url, JANE_LLM_PRICE="2,10,0.5,2")).ask("sys", "say ready",
                                                                             ["data:image/jpeg;base64,AAAA"], max_tokens=50)
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["text"], "ready")
        self.assertEqual(r["usage"], {"input": 600, "output": 10, "cacheRead": 400, "cacheWrite": 0})
        self.assertAlmostEqual(r["usd"], (600 * 2 + 10 * 10 + 400 * 0.5) / 1e6)
        self.assertEqual(r["usd_source"], "price")
        req = s.requests[0]
        self.assertEqual(req["path"], "/v1/chat/completions")
        self.assertEqual(req["headers"]["authorization"], f"Bearer {KEY}")
        b = req["body"]
        self.assertEqual(b["model"], "stub-model")
        self.assertEqual(b["max_tokens"], 50)
        self.assertNotIn("reasoning_effort", b)     # JANE_LLM_EFFORT unset: nothing sent
        self.assertEqual(b["messages"][0], {"role": "system", "content": "sys"})
        self.assertEqual(b["messages"][1]["content"][1], {"type": "image_url",
                                                          "image_url": {"url": "data:image/jpeg;base64,AAAA"}})

    def test_effort_and_no_price(self):
        with Stub() as s:
            s.push(200, openai_reply("ok"))
            r = quiet_client(self.cfg(s.url, JANE_LLM_EFFORT="low")).ask("s", "t")
        self.assertEqual(s.requests[0]["body"]["reasoning_effort"], "low")
        self.assertIsNone(r["usd"])                 # no JANE_LLM_PRICE: unknown, not a guess
        self.assertIsNone(r["usd_source"])
        self.assertEqual(r["effort_param"], "reasoning_effort")

    def test_a_400_on_optional_parameters_resends_without_them(self):
        with Stub() as s:
            s.push(400, {"error": {"message": "Unrecognized request argument supplied: reasoning_effort"}})
            s.push(400, {"error": {"message": "Unsupported parameter: 'max_tokens'. Use 'max_completion_tokens'."}})
            s.push(200, openai_reply("ok"))
            s.push(200, openai_reply("again"))
            c = quiet_client(self.cfg(s.url, JANE_LLM_EFFORT="high"))
            r = c.ask("s", "t", max_tokens=10)
            r2 = c.ask("s", "t", max_tokens=10)
        self.assertTrue(r["ok"] and r2["ok"], (r, r2))
        bodies = [q["body"] for q in s.requests]
        self.assertIn("reasoning_effort", bodies[0])
        self.assertNotIn("reasoning_effort", bodies[1])
        self.assertEqual(bodies[2]["max_completion_tokens"], 10)
        self.assertNotIn("max_tokens", bodies[3])    # sticky for the client
        self.assertEqual(c.effort_param, "none")

    def test_retries_429_and_5xx_with_backoff(self):
        sleeps, logs = [], []
        with Stub() as s:
            s.push(429, {"error": "slow down"}, {"Retry-After": "0"})
            s.push(503, {"error": "busy"})
            s.push(200, openai_reply("ok"))
            r = quiet_client(self.cfg(s.url), logs, sleeps).ask("s", "t")
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["attempts"], 3)
        self.assertEqual(len(sleeps), 2)
        self.assertEqual(sleeps[0], 0.0)             # Retry-After honoured
        self.assertTrue(0 < sleeps[1] <= L.MAX_BACKOFF_S)
        self.assertEqual(len(logs), 2)
        self.assertFalse(any(KEY in x for x in logs))

    def test_gives_up_after_the_retries_and_scrubs_the_key(self):
        with Stub(responder=lambda req: (500, {}, {"error": f"upstream said Bearer {KEY} is bad; key {KEY}"})) as s:
            r = quiet_client(self.cfg(s.url, JANE_LLM_RETRIES="2")).ask("s", "t")
        self.assertFalse(r["ok"])
        self.assertEqual(len(s.requests), 3)
        self.assertTrue(r["error"].startswith("http_500"), r["error"])
        self.assertNotIn(KEY, r["error"])
        self.assertNotIn(KEY, json.dumps(r))

    def test_a_4xx_is_not_retried(self):
        with Stub() as s:
            s.push(401, {"error": "bad key"})
            r = quiet_client(self.cfg(s.url)).ask("s", "t")
        self.assertFalse(r["ok"])
        self.assertEqual(len(s.requests), 1)

    def test_network_errors_are_retried_then_fail_open(self):
        with socket.socket() as so:   # a port nothing listens on
            so.bind(("127.0.0.1", 0))
            port = so.getsockname()[1]
        sleeps = []
        r = quiet_client(self.cfg(f"http://127.0.0.1:{port}", JANE_LLM_RETRIES="2"), None, sleeps).ask("s", "t")
        self.assertFalse(r["ok"])
        self.assertEqual(r["attempts"], 3)
        self.assertEqual(len(sleeps), 2)
        self.assertIn("refused", r["error"].lower())

    def test_the_deadline_bounds_the_retries(self):
        with Stub(responder=lambda req: (503, {}, {"error": "busy"})) as s:
            c = quiet_client(self.cfg(s.url, JANE_LLM_RETRIES="9"))
            c.sleep = lambda w: None
            with mock.patch.object(L, "BACKOFF_S", 5.0):
                r = c.ask("s", "t", deadline_s=1.0)
        self.assertFalse(r["ok"])
        self.assertEqual(len(s.requests), 1)          # the first backoff would pass the deadline

    def test_tool_calls_round_trip(self):
        with Stub() as s:
            s.push(200, openai_reply("", tool_calls=[{"id": "c1", "name": "read", "arguments": {"path": "a.txt"}}]))
            s.push(200, openai_reply("done"))
            c = quiet_client(self.cfg(s.url))
            tools = [{"name": "read", "description": "read a file", "parameters": {"type": "object"}}]
            msgs = [{"role": "user", "content": "go"}]
            r = c.chat("s", msgs, tools=tools)
            self.assertEqual(r["stop"], "tool_use")
            self.assertEqual(r["tool_calls"], [{"id": "c1", "name": "read", "arguments": {"path": "a.txt"}}])
            msgs += [r["assistant"], {"role": "tool", "tool_call_id": "c1", "name": "read", "content": "hello"}]
            r2 = c.chat("s", msgs, tools=tools)
        self.assertEqual(r2["text"], "done")
        b = s.requests[1]["body"]
        self.assertEqual(b["tools"][0]["function"]["name"], "read")
        self.assertEqual(b["messages"][2]["tool_calls"][0]["function"], {"name": "read",
                                                                          "arguments": '{"path": "a.txt"}'})
        self.assertEqual(b["messages"][3], {"role": "tool", "tool_call_id": "c1", "content": "hello"})

    def test_bad_tool_arguments_are_flagged(self):
        d = openai_reply("", tool_calls=[{"name": "bash"}])
        d["choices"][0]["message"]["tool_calls"][0]["function"]["arguments"] = "{not json"
        out = L.parse_openai(d)
        self.assertEqual(out["tool_calls"][0]["arguments"], {})
        self.assertIn("not valid JSON", out["tool_calls"][0]["error"])

    def test_litellm_cost_header(self):
        with Stub() as s:
            s.push(200, openai_reply("ok"), {"x-litellm-response-cost": "0.0123"})
            r = quiet_client(self.cfg(s.url)).ask("s", "t")
        self.assertEqual((r["usd"], r["usd_source"]), (0.0123, "header"))


class Anthropic(unittest.TestCase):
    def cfg(self, url, **kw):
        return L.from_env(env(JANE_LLM_API="anthropic", JANE_LLM_BASE_URL=url, JANE_LLM_MODEL="stub-model",
                              JANE_LLM_API_KEY=KEY, **kw))

    def test_request_and_reply(self):
        with Stub() as s:
            s.push(200, anthropic_reply("ready", usage={"input_tokens": 50, "output_tokens": 5,
                                                        "cache_read_input_tokens": 900,
                                                        "cache_creation_input_tokens": 100}))
            r = quiet_client(self.cfg(s.url, JANE_LLM_EFFORT="high", JANE_LLM_PRICE="3,15,0.3,3.75")).ask(
                "sys", "say ready", [("top", "data:image/png;base64,QUJD")])
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["usage"], {"input": 50, "output": 5, "cacheRead": 900, "cacheWrite": 100})
        self.assertAlmostEqual(r["usd"], (50 * 3 + 5 * 15 + 900 * 0.3 + 100 * 3.75) / 1e6)
        req = s.requests[0]
        self.assertEqual(req["path"], "/v1/messages")
        self.assertEqual(req["headers"]["x-api-key"], KEY)
        self.assertEqual(req["headers"]["anthropic-version"], L.ANTHROPIC_VERSION)
        self.assertNotIn("authorization", req["headers"])
        b = req["body"]
        self.assertEqual(b["max_tokens"], L.ANTHROPIC_MAX_TOKENS)
        self.assertEqual(b["output_config"], {"effort": "high"})
        self.assertEqual(b["system"][0]["cache_control"], {"type": "ephemeral"})
        img = b["messages"][0]["content"][1]
        self.assertEqual(img["source"], {"type": "base64", "media_type": "image/png", "data": "QUJD"})
        self.assertEqual(img["cache_control"], {"type": "ephemeral"})   # the newest block

    def test_tool_use_round_trip_merges_results_into_one_user_turn(self):
        with Stub() as s:
            s.push(200, anthropic_reply("let me look", tool_calls=[{"id": "t1", "name": "read", "arguments": {"path": "a"}},
                                                                   {"id": "t2", "name": "bash", "arguments": {"command": "ls"}}]))
            s.push(200, anthropic_reply("done"))
            c = quiet_client(self.cfg(s.url, JANE_LLM_CACHE="0"))
            tools = [{"name": "read", "description": "d", "parameters": {"type": "object"}}]
            msgs = [{"role": "user", "content": "go"}]
            r = c.chat("s", msgs, tools=tools)
            msgs += [r["assistant"], {"role": "tool", "tool_call_id": "t1", "content": "A"},
                     {"role": "tool", "tool_call_id": "t2", "content": "boom", "is_error": True}]
            r2 = c.chat("s", msgs, tools=tools)
        self.assertEqual([c_["name"] for c_ in r["tool_calls"]], ["read", "bash"])
        self.assertEqual(r2["text"], "done")
        b = s.requests[1]["body"]
        self.assertEqual(b["tools"][0]["input_schema"], {"type": "object"})
        self.assertEqual([m["role"] for m in b["messages"]], ["user", "assistant", "user"])
        self.assertEqual(b["messages"][1]["content"][0], {"type": "text", "text": "let me look"})
        self.assertEqual(b["messages"][2]["content"], [
            {"type": "tool_result", "tool_use_id": "t1", "content": "A"},
            {"type": "tool_result", "tool_use_id": "t2", "content": "boom", "is_error": True}])
        self.assertNotIn("cache_control", json.dumps(b))   # JANE_LLM_CACHE=0

    def test_a_400_on_cache_control_resends_without_it(self):
        with Stub() as s:
            s.push(400, {"error": {"message": "cache_control: Extra inputs are not permitted"}})
            s.push(200, anthropic_reply("ok"))
            r = quiet_client(self.cfg(s.url)).ask("s", "t")
        self.assertTrue(r["ok"])
        self.assertNotIn("cache_control", json.dumps(s.requests[1]["body"]))

    def test_base_url_with_v1(self):
        self.assertEqual(self.cfg("https://example.com/v1").url, "https://example.com/v1/messages")


class Scripted(unittest.TestCase):
    def test_realtime_policy_parses_and_follows_the_plan(self):
        c = L.Client(L.from_env(env(JANE_LLM_API="scripted")))
        text = "The robot stopped.\n\n{}\n\n" + R._reply_spec(R.DECIDE_ACTIONS)
        got = []
        for _ in range(4):
            r = c.ask("sys", text)
            self.assertTrue(r["ok"])
            self.assertEqual((r["usd"], r["usd_source"]), (0.0, "scripted"))
            self.assertGreater(r["usage"]["output"], 0)
            got.append(R.parse_reply(r["text"], R.DECIDE_ACTIONS)["action"])
        self.assertEqual(got, ["REGRASP", "REPLAN_TO_OBSERVED", "GIVE_UP", "GIVE_UP"])
        r = c.ask("sys", "Good enough?\n\n" + R._reply_spec(R.ACCEPT_ACTIONS))
        self.assertEqual(R.parse_reply(r["text"], R.ACCEPT_ACTIONS)["action"], "GO_ON")
        self.assertEqual(c.ask("s", "Reply with the single word: ready")["text"], "ready")
        # a new client is a new shift: the plan starts again
        c2 = L.Client(L.from_env(env(JANE_LLM_API="scripted")))
        self.assertEqual(R.parse_reply(c2.ask("s", text)["text"], R.DECIDE_ACTIONS)["action"], "REGRASP")

    def test_registered_and_imported_policies(self):
        L.register_policy("t-echo", lambda req, st: {"text": "n=%d" % req["n"],
                                                    "tool_calls": [{"name": "bash", "arguments": {"command": "ls"}}]})
        c = L.Client(L.from_env(env(JANE_LLM_API="scripted", JANE_LLM_SCRIPT="t-echo")))
        r = c.chat("s", [{"role": "user", "content": "x"}])
        self.assertEqual(r["text"], "n=1")
        self.assertEqual(r["stop"], "tool_use")
        self.assertEqual(r["tool_calls"][0]["name"], "bash")
        c = L.Client(L.from_env(env(JANE_LLM_API="scripted", JANE_LLM_SCRIPT="floor.llm:realtime_policy")))
        self.assertTrue(c.configured())
        c = L.Client(L.from_env(env(JANE_LLM_API="scripted", JANE_LLM_SCRIPT="nope")))
        self.assertFalse(c.configured())
        self.assertIn("scripted policy", c.ask("s", "t")["error"])

    def test_check_command(self):
        with mock.patch.dict(os.environ, env(JANE_LLM_API="scripted")):
            res = L.check()
        self.assertTrue(res["ok"])
        self.assertEqual(res["api"], "scripted")

    def test_ping_and_the_jhllm_name(self):
        import jhllm  # noqa: PLC0415 - the repo root's alias
        self.assertIs(jhllm, L)
        self.assertTrue(jhllm.ping(env=env(JANE_LLM_API="scripted"))["ok"])
        with Stub() as s:
            s.push(401, {"error": f"bad key {KEY}"})
            with self.assertRaises(RuntimeError) as cm:
                L.ping(env=env(JANE_LLM_API="openai", JANE_LLM_BASE_URL=s.url + "/v1", JANE_LLM_MODEL="m",
                               JANE_LLM_API_KEY=KEY))
        self.assertIn("http_401", str(cm.exception))
        self.assertNotIn(KEY, str(cm.exception))


class GatewayDelegation(unittest.TestCase):
    def test_unset_keeps_the_legacy_gateway(self):
        with mock.patch.dict(os.environ, env()):
            g = R.Gateway()
        self.assertIsNone(g.llm)
        self.assertEqual((g.url, g.model, g.effort), (R.GATEWAY_URL, R.MODEL, R.EFFORT))
        self.assertFalse(g.configured())

    def test_openai_through_the_gateway_keeps_the_ask_shape(self):
        with Stub() as s:
            s.push(200, openai_reply('{"action": "REGRASP", "why": "slipped"}',
                                     usage={"prompt_tokens": 70, "completion_tokens": 9}))
            with mock.patch.dict(os.environ, env(JANE_LLM_API="openai", JANE_LLM_BASE_URL=s.url + "/v1",
                                                 JANE_LLM_MODEL="stub-model", JANE_LLM_API_KEY=KEY)):
                g = R.Gateway()
                self.assertTrue(g.configured())
                r = g.ask("sys", "text", [], timeout_s=10, max_tokens=123)
        self.assertEqual(set(r), {"ok", "text", "latency_ms", "usd", "usd_source", "usage", "model", "effort_param"})
        self.assertEqual(r["usage"], {"prompt_tokens": 70, "completion_tokens": 9, "total_tokens": 79})
        self.assertEqual((r["usd"], r["usd_source"]), (0.0, "none"))
        self.assertEqual(g.url, s.url + "/v1/chat/completions")
        self.assertEqual(s.requests[0]["body"]["max_tokens"], 123)

    def test_failures_keep_the_error_shape(self):
        with Stub() as s:
            s.push(401, {"error": "no"})
            with mock.patch.dict(os.environ, env(JANE_LLM_API="openai", JANE_LLM_BASE_URL=s.url + "/v1",
                                                 JANE_LLM_MODEL="m", JANE_LLM_API_KEY=KEY)):
                r = R.Gateway().ask("s", "t", [], timeout_s=5)
        self.assertFalse(r["ok"])
        self.assertTrue(r["error"].startswith("http_401"))
        self.assertEqual(r["usd"], 0.0)

    def test_scripted_realtime_end_to_end(self):
        with mock.patch.dict(os.environ, env(JANE_LLM_API="scripted")):
            rt = R.Realtime(R.load_settings(), jane_dir=REPO / "jane")
            text = R.decide_message(work_order="WO-1234", task="P4a", task_text="Pick up the ball", elapsed_s=12.0,
                                    stage="grasp", failure="grasp missed", history=[], sensors={}, jev={"ok": False},
                                    reason="error", cams=[])
            a = rt.ask(text, [], R.DECIDE_ACTIONS, moment="decide")
            b = rt.ask(text, [], R.DECIDE_ACTIONS, moment="decide")
        self.assertTrue(a["sent"] and a["ok"], a)
        self.assertEqual((a["action"], b["action"]), ("REGRASP", "REPLAN_TO_OBSERVED"))
        self.assertEqual(rt.usd, 0.0)
        self.assertEqual(a["usd_source"], "scripted")

    def test_unconfigured_jhllm_skips_like_no_key(self):
        with mock.patch.dict(os.environ, env(JANE_LLM_API="openai")):
            rt = R.Realtime(R.load_settings(), jane_dir=REPO / "jane")
            r = rt.ask("A plain question.\n" + R._reply_spec(R.DECIDE_ACTIONS), [], R.DECIDE_ACTIONS, moment="decide")
        self.assertEqual(r["skipped"], "no_key")


if __name__ == "__main__":
    unittest.main()
