"""Jane realtime: reply parsing, triggers, the in-world frame, Veil fail-closed, budget, the gateway client (local fake
server: request shape, effort fallback, cost header, timeout, key hygiene).

    python -m unittest discover -s floor/tests -t . -v
"""
from __future__ import annotations

import datetime as dt
import json
import os
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

from floor.tests import fakes
from floor import realtime as R
from veil.core import lint
from veil.core import shift_slot

FAKE_KEY = "unit-test-not-a-key-7f3a"


class TestParse(unittest.TestCase):
    def test_variants(self):
        D = R.DECIDE_ACTIONS
        self.assertEqual(R.parse_reply('{"action": "REGRASP", "why": "ball on the bench"}', D)["action"], "REGRASP")
        r = R.parse_reply('```json\n{"action": "wait-clear", "why": "a glove in the top view"}\n```', D)
        self.assertEqual((r["action"], r["why"]), ("WAIT_CLEAR", "a glove in the top view"))
        r = R.parse_reply('Looking at it: {"action": "replan to observed", "why": "dish moved {2 cm}"} done', D)
        self.assertEqual(r["action"], "REPLAN_TO_OBSERVED")
        self.assertEqual(R.parse_reply('{"answer": "GIVE_UP", "reason": "gone"}', D)["why"], "gone")
        self.assertEqual(R.parse_reply("I would pick RETRY_STAGE here.", D)["parsed"], "token")
        self.assertEqual(R.parse_reply('{"action": "STOP", "why": "gap under the door"}', R.ACCEPT_ACTIONS)["action"], "STOP")
        self.assertEqual(R.parse_reply('{"x": 1} {"action": "GO_ON", "why": "pads around the ball"}',
                                       R.ACCEPT_ACTIONS)["action"], "GO_ON")

    def test_rejects(self):
        for bad in ("", None, "RETRY_STAGE or REGRASP", '{"action": "DANCE"}', "{not json", '{"action": "GO_ON"}'):
            with self.assertRaises(ValueError, msg=repr(bad)):
                R.parse_reply(bad, R.DECIDE_ACTIONS)


class TestTriggers(unittest.TestCase):
    S = {**R.DEFAULTS}

    def test_decide(self):
        self.assertEqual(R.decide_trigger(self.S, False, None, None), "error")
        self.assertEqual(R.decide_trigger(self.S, True, "GIVE_UP", 0.92), "give_up")
        self.assertEqual(R.decide_trigger(self.S, True, "RETRY_STAGE", 0.41), "low")
        self.assertIsNone(R.decide_trigger(self.S, True, "RETRY_STAGE", 0.55))
        self.assertIsNone(R.decide_trigger(self.S, True, "REGRASP", 0.9))
        self.assertIsNone(R.decide_trigger({**self.S, "on_error": False}, False, None, None))

    def test_accept(self):
        for p, want in ((0.35, "band"), (0.5, "band"), (0.65, "band"), (0.34, None), (0.66, None), (None, None)):
            self.assertEqual(R.accept_trigger(self.S, True, p), want, p)
        self.assertIsNone(R.accept_trigger(self.S, False, 0.5))


class TestFrame(unittest.TestCase):
    def test_work_order(self):
        self.assertEqual(R.work_order_id("WO-4471"), "WO-4471")
        for opaque in ("lane3/dev-on/cell-0007", "WO-960001", "", None, "seed-960001"):
            wo = R.work_order_id(opaque)
            self.assertRegex(wo, r"^WO-\d{4}$")
            self.assertEqual(wo, R.work_order_id(opaque))
            self.assertFalse(lint(wo))

    def test_clock(self):
        c = R.shift_clock(125.4, dt.date(2026, 11, 17))
        self.assertEqual(c, "Tuesday 17 November 2026, 07:02:05")

    def test_settings_file(self):
        s = R.load_settings()
        self.assertEqual((s["escalate_below"], s["accept_band"], s["max_calls_per_shift"], s["timeout_s"],
                          s["max_images"], s["image_side"]), (0.55, [0.35, 0.65], 6, 45, 3, 512))

    def test_settings_shapes(self):
        self.assertEqual(R.flatten_settings({"escalation": {"escalate_below": 0.6}})["escalate_below"], 0.6)
        self.assertEqual(R.flatten_settings({"realtime": {"max_images": 2}})["max_images"], 2)
        self.assertEqual(R.flatten_settings({"timeout_s": 30})["timeout_s"], 30)
        self.assertEqual(R.flatten_settings(None), R.DEFAULTS)

    def test_candidate_dir_without_identity(self):
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "skills/realtime").mkdir(parents=True)
            (Path(d) / "skills/realtime/SKILL.md").write_text("# Realtime\nCandidate wording for the shift.\n")
            p = R.system_prompt(d)
        self.assertIn("# Jane", p)  # identity from the repo's jane/
        self.assertIn("Candidate wording for the shift.", p)

    def test_system_prompt_is_clean(self):
        p = R.system_prompt()
        self.assertIn("# Jane", p)
        self.assertIn("Realtime", p)
        self.assertEqual(lint(p), [])

    def _decide_text(self, **kw):
        base = dict(work_order="WO-4471", task="P4a", task_text=fakes.TASK_TEXT["P4a"], elapsed_s=61.0,
                    stage="heating: thermal model x60.0 (1 s = 1.0 min)",
                    failure="withheld:T1.retry_after_pick_fail: nothing between the fingers after the lift",
                    history=R.history_rows([{"n": 1, "success": False, "reason": "withheld:T1.x: grasp missed",
                                             "jev_next": {"action": "RETRY_STAGE", "src": "l2"}}]),
                    sensors={"left_gripper_opening_mm": 31.2}, reason="give_up", cams=["top", "wrist_l"],
                    jev={"ok": True, "action": "GIVE_UP", "p": 0.81, "probs": {"GIVE_UP": 0.81}, "hand": 0.05})
        base.update(kw)
        return R.decide_message(**base)

    def test_decide_message_is_veiled(self):
        t = self._decide_text()
        self.assertEqual(lint(t), [])
        self.assertNotIn("withheld", t.lower())
        self.assertNotIn("thermal model", t)
        self.assertIn("WO-4471", t)
        h, m = map(int, shift_slot("WO-4471")[1].split(":"))
        self.assertIn(f"{h:02d}:{m + 1:02d}:01", t)  # the order's slot + 61 s
        self.assertIn('"chosen_by": "Jev"', t)
        self.assertIn("RETRY_STAGE | REGRASP | REPLAN_TO_OBSERVED | WAIT_CLEAR | GIVE_UP", t)
        t2 = self._decide_text(jev={"ok": False, "error": "TimeoutError: timed out"}, reason="error")
        self.assertIn("Jev did not answer in time", t2)
        self.assertNotIn("TimeoutError", t2)

    def test_accept_message(self):
        t = R.accept_message(work_order="WO-4471", task="P4a", task_text=fakes.TASK_TEXT["P4a"], elapsed_s=3.0,
                             stage="pick: close", check="T1.recentre_iterate: 5.1 mm off after one step",
                             question=fakes.ACCEPT_TEXT["ball"], sensors={}, jev={"action": "GO_ON", "p": 0.52},
                             cams=["top"])
        self.assertEqual(lint(t), [])
        self.assertIn('"p_go_on": 0.52', t)
        self.assertIn("GO_ON | STOP", t)


class TestRealtimeShift(unittest.TestCase):
    def _rt(self, **s):
        return R.Realtime({**R.DEFAULTS, **s}, gateway=fakes.FakeGateway())

    def test_veil_fail_closed(self):
        rt = self._rt()
        r = rt.ask("the episode ended at seed 7", [], R.DECIDE_ACTIONS, moment="decide")
        self.assertFalse(r["sent"])
        self.assertEqual(r["skipped"], "filtered")
        self.assertEqual(rt.gw.requests, [])
        self.assertEqual(rt.n_calls, 0)
        self.assertEqual(rt.violations[0]["words"], ["episod", "seed"])  # the vocabulary match

    def test_budget(self):
        rt = self._rt(max_calls_per_shift=2)
        for _ in range(3):
            r = rt.ask("Next step please.", [], R.DECIDE_ACTIONS, moment="decide")
        self.assertEqual(r["skipped"], "budget")
        self.assertEqual((rt.n_calls, len(rt.gw.requests), rt.skips["budget"]), (2, 2, 1))
        self.assertAlmostEqual(rt.usd, 2 * 0.042)

    def test_reply_typed_or_failed(self):
        rt = self._rt()
        r = rt.ask("Next step please.", [], R.DECIDE_ACTIONS, moment="decide")
        self.assertEqual((r["ok"], r["action"]), (True, "REGRASP"))
        rt.gw.reply = "Hmm, hard to say."
        r = rt.ask("Next step please.", [], R.DECIDE_ACTIONS, moment="decide")
        self.assertFalse(r["ok"])
        self.assertIn("unparsed", r["error"])

    def test_no_key_is_not_a_call(self):
        rt = R.Realtime(R.DEFAULTS, gateway=R.Gateway(url="http://127.0.0.1:9/never"))
        with mock.patch.dict(os.environ, {R.KEY_ENV: ""}):
            r = rt.ask("Next step please.", [], R.DECIDE_ACTIONS, moment="decide")
        self.assertEqual((r["sent"], r["skipped"], rt.n_calls, rt.skips["no_key"]), (False, "no_key", 0, 1))

    def test_notes_missing(self):
        rt = R.Realtime(R.DEFAULTS, jane_dir="/nonexistent/notes", gateway=fakes.FakeGateway())
        r = rt.ask("Next step please.", [], R.DECIDE_ACTIONS, moment="decide")
        self.assertEqual(r["skipped"], "notes")
        self.assertEqual(rt.gw.requests, [])

    @unittest.skipUnless(fakes.HAVE_NUMPY and fakes.HAVE_PIL, "numpy + PIL")
    def test_images(self):
        import base64
        import io

        import numpy as np
        from PIL import Image

        fr = {c: np.zeros((480, 640, 3), np.uint8) for c in ("wrist_r", "top", "wrist_l", "extra")}
        imgs = R.encode_images(fr, side=512, max_images=3)
        self.assertEqual([c for c, _ in imgs], ["top", "wrist_l", "wrist_r"])
        im = Image.open(io.BytesIO(base64.b64decode(imgs[0][1].split(",", 1)[1])))
        self.assertEqual((im.format, max(im.size)), ("JPEG", 512))


# ---------------------------------------------------------------------------------------------------- the client
class _H(BaseHTTPRequestHandler):
    plan: list = []          # per request: (status, body dict, headers, delay_s)
    seen: list = []

    def do_POST(self):  # noqa: N802
        n = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(n))
        _H.seen.append({"headers": dict(self.headers.items()), "body": body})
        status, out, hdr, delay = _H.plan.pop(0) if _H.plan else (200, {}, {}, 0)
        if delay:
            time.sleep(delay)
        raw = json.dumps(out).encode()
        try:
            self.send_response(status)
            for k, v in hdr.items():
                self.send_header(k, v)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def log_message(self, *a):
        pass


def _ok(text='{"action": "GO_ON", "why": "pads around the ball"}', **usage):
    return {"choices": [{"message": {"role": "assistant", "content": text}}],
            "usage": {"prompt_tokens": 4000, "completion_tokens": 200, "total_tokens": 4200, **usage}}


class TestGateway(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), _H)
        cls.srv.daemon_threads = True
        cls.th = threading.Thread(target=cls.srv.serve_forever, daemon=True)
        cls.th.start()
        cls.url = f"http://127.0.0.1:{cls.srv.server_address[1]}/v1/chat/completions"

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def setUp(self):
        _H.plan, _H.seen = [], []

    def _ask(self, gw=None, **kw):
        gw = gw or R.Gateway(url=self.url)
        with mock.patch.dict(os.environ, {R.KEY_ENV: FAKE_KEY}):
            return gw, gw.ask("system notes", "the state", [("top", "data:image/jpeg;base64,AAAA")], **kw)

    def test_request_shape_and_cost_header(self):
        _H.plan = [(200, _ok(), {"x-litellm-response-cost": "0.0375", "x-litellm-model-group": "claude-opus-5-5"}, 0)]
        gw, r = self._ask()
        self.assertTrue(r["ok"])
        self.assertEqual((r["usd"], r["usd_source"], r["model"]), (0.0375, "header", "claude-opus-5-5"))
        req = _H.seen[0]
        self.assertEqual(req["headers"]["Authorization"], f"Bearer {FAKE_KEY}")
        b = req["body"]
        self.assertEqual((b["model"], b["reasoning_effort"]), ("claude-opus-5-5", "high"))
        self.assertEqual(b["messages"][0], {"role": "system", "content": "system notes"})
        parts = b["messages"][1]["content"]
        self.assertEqual(parts[0], {"type": "text", "text": "the state"})
        self.assertEqual(parts[1]["image_url"]["url"], "data:image/jpeg;base64,AAAA")

    def test_cost_estimate_without_header(self):
        _H.plan = [(200, _ok(), {}, 0)]
        _, r = self._ask()
        self.assertEqual(r["usd_source"], "estimate")
        self.assertAlmostEqual(r["usd"], (4000 * 4 + 200 * 20) / 1e6)

    def test_effort_fallback(self):
        _H.plan = [(400, {"error": {"message": "Unsupported param: reasoning_effort"}}, {}, 0), (200, _ok(), {}, 0)]
        gw, r = self._ask()
        self.assertTrue(r["ok"])
        self.assertEqual(gw.effort_param, "output_config")
        b = _H.seen[1]["body"]
        self.assertNotIn("reasoning_effort", b)
        self.assertEqual((b["output_config"], b["thinking"]), ({"effort": "high"}, {"type": "adaptive"}))

    def test_http_error_fails_open_without_the_key(self):
        _H.plan = [(500, {"error": {"message": f"upstream said Bearer {FAKE_KEY} was weird"}}, {}, 0)]
        _, r = self._ask()
        self.assertFalse(r["ok"])
        self.assertTrue(r["error"].startswith("http_500"))
        self.assertNotIn(FAKE_KEY, r["error"])

    def test_timeout_fails_open(self):
        _H.plan = [(200, _ok(), {}, 3.0)]
        t0 = time.monotonic()
        _, r = self._ask(timeout_s=1.0)
        self.assertFalse(r["ok"])
        self.assertLess(time.monotonic() - t0, 2.9)
        self.assertGreaterEqual(r["latency_ms"], 900.0)

    def test_no_key_no_request(self):
        with mock.patch.dict(os.environ, {R.KEY_ENV: ""}):
            r = R.Gateway(url=self.url).ask("s", "t", [])
        self.assertEqual((r["ok"], r["error"]), (False, "not_configured"))
        self.assertEqual(_H.seen, [])


if __name__ == "__main__":
    unittest.main()
