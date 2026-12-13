"""Jane realtime on the robot: Claude Opus 5.5 at effort `high` through the Exowatt LiteLLM gateway.

    POST https://llm.example.internal/v1/chat/completions  model "claude-opus-5-5", reasoning_effort "high"
    (the gateway validates reasoning_effort and maps it to Opus 5.5's effort; an HTTP 400 that names the parameter
    switches this client to the native form {"thinking": {"type": "adaptive"}, "output_config": {"effort": "high"}})

System prompt = jane/AGENT.md + jane/skills/realtime/SKILL.md (the candidate's own copy on the box). User message = the
VEILED decision state (veil.core scrubs, ensure_clean on the final text; a violation skips the call, fail closed)
plus up to `max_images` camera frames as base64 JPEG data URLs. Reply = typed JSON {"action": ..., "why": ...};
anything unparseable, an error or a timeout fails open to Jev's answer (the caller keeps it).

The key comes from the environment (JH_GATEWAY_KEY) and is never logged, written or echoed in an error.
Stdlib only at import time; images need PIL (lazy).

JANE_LLM_API set (openai | anthropic | scripted): Gateway delegates every call to floor.llm (jhllm), configured from
JANE_LLM_* (docs/reference/llm-config.md), with the same ask() return shape. Unset: the gateway path above, unchanged.
"""
from __future__ import annotations

import base64
import datetime as _dt
import hashlib
import io
import json
import os
import re
import time
import urllib.error
import urllib.request
from pathlib import Path

from veil.core import VeilError, ensure_clean, lint, scrub_obj, scrub_text, shift_slot

GATEWAY_URL = "https://llm.example.internal/v1/chat/completions"
MODEL = "claude-opus-5-5"   # Jane is Opus 5.5 at effort high (AGENTS.md): not a climbable setting
EFFORT = "high"
KEY_ENV = "JH_GATEWAY_KEY"
# Opus 5.5 list prices, USD per million tokens (phi models.json): used only when the gateway sends no cost header
PRICE = {"input": 4.0, "output": 20.0, "cache_read": 0.2, "cache_write": 5.0}

DEFAULTS = {"escalate_below": 0.55, "on_give_up": True, "on_error": True, "accept_band": [0.35, 0.65],
            "max_calls_per_shift": 6, "timeout_s": 45, "max_images": 3, "image_side": 512, "max_tokens": 8000}

DECIDE_ACTIONS = ("RETRY_STAGE", "REGRASP", "REPLAN_TO_OBSERVED", "WAIT_CLEAR", "GIVE_UP")
ACCEPT_ACTIONS = ("GO_ON", "STOP")
CAM_ORDER = ("top", "wrist_l", "wrist_r")
JANE_DIR = Path(__file__).resolve().parents[1] / "jane"


# ---------------------------------------------------------------------------------------------------- the notes
def system_prompt(jane_dir: str | Path | None = None) -> str:
    """AGENT.md + skills/realtime/SKILL.md. `jane_dir` may be a full jane/ or a candidate harness dir (skills +
    settings only). The skill must be in it (a missing candidate skill is an error, never a silent default); AGENT.md
    (Jane's identity, not climbed) is taken from it when present, else from the jane/ next to this package."""
    d = Path(jane_dir or os.environ.get("JH_JANE_DIR") or JANE_DIR)
    agent = (d / "AGENT.md") if (d / "AGENT.md").exists() else JANE_DIR / "AGENT.md"
    skill = (d / "skills" / "realtime" / "SKILL.md").read_text()
    return agent.read_text().strip() + "\n\n---\n\n" + skill.strip() + "\n"


def flatten_settings(s: dict | None) -> dict:
    """settings.json -> one flat dict over DEFAULTS: top-level scalars, then the `realtime` block, then `escalation`
    (the pack drafts `escalation`; both shapes are read)."""
    s = s or {}
    flat = {k: v for k, v in s.items() if not isinstance(v, dict)}
    return {**DEFAULTS, **flat, **(s.get("realtime") or {}), **(s.get("escalation") or {})}


def load_settings(path: str | Path | None = None) -> dict:
    return flatten_settings(json.loads(Path(path or JANE_DIR / "settings.json").read_text()))


# ---------------------------------------------------------------------------------------------------- the in-world frame
def work_order_id(shift_id) -> str:
    """The work order Jane sees. An id already of the form WO-<short> is kept; anything else (an opaque run id) maps to
    WO-<4 digits> by hash (the run id itself never reaches Jane)."""
    s = str(shift_id or "")
    if re.fullmatch(r"WO-[A-Za-z0-9]{1,6}", s) and not re.search(r"\d{5,}", s) and not lint(s):
        return s
    return f"WO-{1000 + int(hashlib.sha256(s.encode()).hexdigest()[:8], 16) % 9000}"


def shift_clock(elapsed_s: float, today: _dt.date | None = None, start: str = "07:00") -> str:
    """Local wall time of the shift: start (07:00) + elapsed time on the robot, on today's real date."""
    d = today or _dt.date.today()
    h, m = (int(x) for x in start.split(":"))
    t = _dt.datetime(d.year, d.month, d.day, h, m) + _dt.timedelta(seconds=max(0.0, float(elapsed_s or 0.0)))
    return t.strftime("%A %d %B %Y, %H:%M:%S")


def station_name(task: str, bench: int = 2) -> str:
    return f"Miami lab, bench {bench}, {task} station"


def _jev_note(err: str | None) -> str:
    e = str(err or "").lower()
    if "429" in e:
        return "Jev turned the request away (too many requests)"
    if "timeout" in e or "timed out" in e:
        return "Jev did not answer in time"
    return "Jev did not answer"


_CHOSEN_BY = {"l1": "the fast layer", "l2": "Jev", "l2j": "you"}


def history_rows(attempts: list) -> list:
    """The attempt history as Jane sees it: result, the routine's own reason (scrubbed), the step chosen and by whom."""
    out = []
    for x in attempts:
        nxt = x.get("jev_next") or {}
        out.append({"attempt": x.get("n"), "result": "ok" if x.get("success") else "failed",
                    "reason": scrub_text(str(x.get("reason") or ""))[:160],
                    **({"next_step": nxt.get("action"), "chosen_by": _CHOSEN_BY.get(nxt.get("src"), "Jev")}
                       if nxt.get("action") else {})})
    return out


def _reply_spec(allowed) -> str:
    return ('Reply with one JSON object and nothing else: {"action": "<' + " | ".join(allowed)
            + '>", "why": "<one plain sentence naming what you saw>"}')


def decide_message(*, work_order: str, task: str, task_text: str, elapsed_s: float, stage: str, failure: str,
                   history: list, sensors: dict, jev: dict, reason: str, cams: list, today=None) -> str:
    """The user message for 'the routine and Jev gave up / Jev not confident' after a failed attempt."""
    if jev.get("ok"):
        jv = {"answer": jev.get("action"), "p": jev.get("p"), "probabilities": jev.get("probs") or {},
              "confidence": jev.get("confidence"), "hand_in_work_area": jev.get("hand")}
    else:
        jv = {"answer": None, "note": _jev_note(jev.get("error"))}
    why = {"give_up": "Jev chose to give up on this order", "low": "Jev is not confident about the next step",
           "error": _jev_note(jev.get("error"))}.get(reason, "the robot asked for help")
    bench, start = shift_slot(work_order)
    state = {"work_order": work_order, "station": station_name(task, bench), "local_time": shift_clock(elapsed_s, today, start),
             "procedure": task_text, "stage": stage or "(starting)",
             "failure": failure or "the robot's own check failed", "history": history, "sensors": sensors, "jev": jv,
             "images": [f"cameras.{c}" for c in cams]}
    state = scrub_obj(state)
    return ("The robot stopped after a failed attempt and needs the next step: " + why + ".\n\n"
            + json.dumps(state, indent=1, ensure_ascii=False) + "\n\n"
            + "Images are attached in the order listed under `images`.\n" + _reply_spec(DECIDE_ACTIONS))


def accept_message(*, work_order: str, task: str, task_text: str, elapsed_s: float, stage: str, check: str,
                   question: tuple, sensors: dict, jev: dict, cams: list, today=None) -> str:
    """The user message for a 'good enough?' check where Jev's GO_ON probability sits in the uncertain band."""
    lead, go, stop = question
    bench, start = shift_slot(work_order)
    state = {"work_order": work_order, "station": station_name(task, bench), "local_time": shift_clock(elapsed_s, today, start),
             "procedure": task_text, "stage": stage or "(starting)", "question": "The robot: " + lead,
             "check": check, "GO_ON": go, "STOP": stop, "sensors": sensors,
             "jev": {"answer": jev.get("action"), "p_go_on": jev.get("p")},
             "images": [f"cameras.{c}" for c in cams]}
    state = scrub_obj(state)
    return ("Good enough? The robot's own check came up slightly short and Jev is not sure.\n\n"
            + json.dumps(state, indent=1, ensure_ascii=False) + "\n\n"
            + "Images are attached in the order listed under `images`.\n" + _reply_spec(ACCEPT_ACTIONS))


def encode_images(frames: dict, side: int = 512, max_images: int = 3, quality: int = 85) -> list:
    """-> [(cam, "data:image/jpeg;base64,...")] in camera order (top, wrist_l, wrist_r), longest side <= `side`."""
    import numpy as np
    from PIL import Image

    out = []
    for cam in [c for c in CAM_ORDER if c in frames] + [c for c in frames if c not in CAM_ORDER]:
        if len(out) >= int(max_images):
            break
        im = Image.fromarray(np.ascontiguousarray(np.asarray(frames[cam])[..., :3]).astype(np.uint8))
        s = float(side) / max(im.size)
        if s < 1:
            im = im.resize((max(1, int(round(im.size[0] * s))), max(1, int(round(im.size[1] * s)))), Image.BILINEAR)
        b = io.BytesIO()
        im.convert("RGB").save(b, "JPEG", quality=quality)
        out.append((cam, "data:image/jpeg;base64," + base64.b64encode(b.getvalue()).decode("ascii")))
    return out


# ---------------------------------------------------------------------------------------------------- the reply
def _norm(a) -> str:
    return re.sub(r"[\s\-]+", "_", str(a or "").strip().upper())


def parse_reply(text, allowed) -> dict:
    """Typed JSON {"action", "why"} from the model's text: fenced or bare JSON, extra prose tolerated; else exactly one
    allowed token in the text. Raises ValueError when there is no typed answer."""
    s = text if isinstance(text, str) else ""
    allowed = tuple(allowed)
    dec = json.JSONDecoder()
    for i in [m.start() for m in re.finditer(r"\{", s)]:
        try:
            obj, _ = dec.raw_decode(s, i)
        except ValueError:
            continue
        if not isinstance(obj, dict):
            continue
        a = _norm(obj.get("action") or obj.get("answer") or obj.get("next") or obj.get("choice"))
        if a in allowed:
            return {"action": a, "why": str(obj.get("why") or obj.get("reason") or "").strip()[:400], "parsed": "json"}
    up = s.upper()
    hits = {a for a in allowed if re.search(r"(?<![A-Z_])" + a + r"(?![A-Z_])", up)}
    if len(hits) == 1:
        return {"action": hits.pop(), "why": "", "parsed": "token"}
    raise ValueError(f"no typed answer in reply ({len(s)} chars)")


def _content_text(msg: dict) -> str:
    c = (msg or {}).get("content")
    if isinstance(c, list):
        return "".join(p.get("text", "") for p in c if isinstance(p, dict))
    return c or ""


def estimate_usd(usage: dict) -> float:
    u = usage or {}
    pin = float(u.get("prompt_tokens") or 0)
    cached = float(u.get("cache_read_input_tokens") or (u.get("prompt_tokens_details") or {}).get("cached_tokens") or 0)
    cw = float(u.get("cache_creation_input_tokens") or 0)
    out = float(u.get("completion_tokens") or 0)
    fresh = max(0.0, pin - cached - cw)
    return (fresh * PRICE["input"] + cached * PRICE["cache_read"] + cw * PRICE["cache_write"]
            + out * PRICE["output"]) / 1e6


# ---------------------------------------------------------------------------------------------------- the gateway
class Gateway:
    """One synchronous chat completion. Never raises; the key is read from the environment per call.

    JANE_LLM_API set: every call goes through floor.llm (self.llm) instead; the JANE_LLM_* values win and the
    constructor's model / effort fill in only what they leave unset."""

    def __init__(self, url: str | None = None, model: str | None = None, effort: str | None = None,
                 key_env: str = KEY_ENV):
        self.url = url or os.environ.get("JH_GATEWAY_URL") or GATEWAY_URL
        self.model, self.effort, self.key_env = model or MODEL, effort or EFFORT, key_env
        self.effort_param = "reasoning_effort"
        self.llm = None
        from floor import llm as L  # noqa: PLC0415 - stdlib only
        if L.active():
            cfg = L.from_env()
            if not cfg.model and model:
                cfg = L.dataclasses.replace(cfg, model=model, problem=None if cfg.problem == "JANE_LLM_MODEL is not set"
                                            else cfg.problem)
            if cfg.effort is None and effort and not os.environ.get("JANE_LLM_EFFORT"):
                cfg = L.dataclasses.replace(cfg, effort=L.effort_value(effort))
            self.llm = L.Client(cfg)
            self.url, self.model, self.effort = cfg.url, cfg.model, cfg.effort
            self.effort_param = self.llm.effort_param

    def configured(self) -> bool:
        if self.llm is not None:
            return self.llm.configured()
        return bool(os.environ.get(self.key_env))

    def _llm_ask(self, system: str, text: str, images: list, timeout_s: float, max_tokens: int) -> dict:
        """floor.llm's answer in ask()'s shape (usage as prompt / completion / total tokens, usd a float)."""
        r = self.llm.ask(system, text, images, max_tokens=max_tokens, timeout_s=timeout_s, deadline_s=timeout_s)
        self.effort_param = r.get("effort_param") or self.effort_param
        if not r.get("ok"):
            return {"ok": False, "error": r.get("error") or "error", "latency_ms": float(r.get("latency_ms") or 0.0),
                    "usd": 0.0, "effort_param": self.effort_param}
        u = r.get("usage") or {}
        pin = int(u.get("input") or 0) + int(u.get("cacheRead") or 0) + int(u.get("cacheWrite") or 0)
        out = int(u.get("output") or 0)
        return {"ok": True, "text": r.get("text") or "", "latency_ms": float(r.get("latency_ms") or 0.0),
                "usd": float(r.get("usd") or 0.0), "usd_source": r.get("usd_source") or "none",
                "usage": {"prompt_tokens": pin, "completion_tokens": out, "total_tokens": pin + out},
                "model": r.get("model") or self.model, "effort_param": self.effort_param}

    def _effort(self) -> dict:
        if self.effort_param == "reasoning_effort":
            return {"reasoning_effort": self.effort}
        return {"thinking": {"type": "adaptive"}, "output_config": {"effort": self.effort}}

    def _post(self, body: dict, key: str, timeout_s: float):
        req = urllib.request.Request(self.url, data=json.dumps(body).encode(), method="POST",
                                     headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json",
                                              "User-Agent": "example-jane-floor/0.1"})
        try:
            with urllib.request.urlopen(req, timeout=max(1.0, timeout_s)) as r:
                return r.status, dict(r.headers.items()), r.read()
        except urllib.error.HTTPError as e:
            try:
                raw = e.read()
            except Exception:  # noqa: BLE001
                raw = b""
            finally:
                e.close()
            return e.code, dict(e.headers.items()) if e.headers else {}, raw

    def ask(self, system: str, text: str, images: list, *, timeout_s: float = 45.0, max_tokens: int = 8000) -> dict:
        """-> {"ok", "text", "latency_ms", "usd", "usd_source", "usage", "effort_param", "error"}."""
        if self.llm is not None:
            return self._llm_ask(system, text, images, timeout_s, max_tokens)
        key = os.environ.get(self.key_env, "")
        t0 = time.perf_counter()
        if not key:
            return {"ok": False, "error": "not_configured", "latency_ms": 0.0, "usd": 0.0}

        def clean(s: str) -> str:
            s = re.sub(r"(?i)bearer\s+\S+", "Bearer ***", str(s))
            return s.replace(key, "***")[:300]

        content = [{"type": "text", "text": text}] + [{"type": "image_url", "image_url": {"url": u}} for _, u in images]
        body = {"model": self.model, "max_tokens": int(max_tokens),
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": content}]}
        status, hdr, raw = None, {}, b""
        for _ in range(2):
            left = float(timeout_s) - (time.perf_counter() - t0)
            if left <= 0:
                break
            try:
                status, hdr, raw = self._post({**body, **self._effort()}, key, left)
            except Exception as e:  # noqa: BLE001 - timeout, DNS, TLS, reset: fail open
                return {"ok": False, "error": clean(f"{type(e).__name__}: {e}"), "usd": 0.0,
                        "latency_ms": 1e3 * (time.perf_counter() - t0), "effort_param": self.effort_param}
            if status == 400 and self.effort_param == "reasoning_effort" and b"reasoning_effort" in raw:
                self.effort_param = "output_config"
                continue
            break
        lat = 1e3 * (time.perf_counter() - t0)
        if status != 200:
            return {"ok": False, "error": clean(f"http_{status}: {raw[:300].decode('utf-8', 'replace')}"),
                    "latency_ms": lat, "usd": 0.0, "effort_param": self.effort_param}
        try:
            d = json.loads(raw)
            msg = (d.get("choices") or [{}])[0].get("message") or {}
            usage = d.get("usage") or {}
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "error": clean(f"bad_json: {e}"), "latency_ms": lat, "usd": 0.0}
        hl = {k.lower(): v for k, v in hdr.items()}
        try:
            usd, src = float(hl["x-litellm-response-cost"]), "header"
        except (KeyError, TypeError, ValueError):
            usd, src = estimate_usd(usage), "estimate"
        return {"ok": True, "text": _content_text(msg), "latency_ms": lat, "usd": usd, "usd_source": src,
                "usage": {k: usage.get(k) for k in ("prompt_tokens", "completion_tokens", "total_tokens")},
                "model": hl.get("x-litellm-model-group") or d.get("model"), "effort_param": self.effort_param}


# ---------------------------------------------------------------------------------------------------- triggers
def decide_trigger(s: dict, jev_ok: bool, action: str | None, p) -> str | None:
    """decide -> ask Jane when Jev errored / was out, chose GIVE_UP, or its p < escalate_below."""
    if not jev_ok:
        return "error" if s.get("on_error", True) else None
    if action == "GIVE_UP" and s.get("on_give_up", True):
        return "give_up"
    if p is not None and float(p) < float(s["escalate_below"]):
        return "low"
    return None


def accept_trigger(s: dict, jev_ok: bool, p) -> str | None:
    """accept -> ask Jane when Jev's p_go_on lies inside accept_band (inclusive)."""
    if not jev_ok or p is None:
        return None
    lo, hi = (float(x) for x in s["accept_band"])
    return "band" if lo <= float(p) <= hi else None


# ---------------------------------------------------------------------------------------------------- per shift
class Realtime:
    """Jane realtime for one shift: settings, budget, the Veil check, the call and its record."""

    def __init__(self, settings: dict | None = None, *, jane_dir=None, gateway: Gateway | None = None):
        self.s = flatten_settings(settings)
        self.gw = gateway or Gateway()
        self.system, self.system_error = None, None
        try:
            self.system = ensure_clean(system_prompt(jane_dir), where="jane notes")
        except VeilError as e:
            self.system_error = f"veil: {e}"[:300]
        except OSError as e:
            self.system_error = f"notes missing: {type(e).__name__}"
        self.n_calls = 0
        self.ms: list[float] = []
        self.usd = 0.0
        self.skips = {"budget": 0, "filtered": 0, "notes": 0, "no_key": 0}
        self.violations: list[dict] = []

    def budget_left(self) -> bool:
        return self.n_calls < int(self.s["max_calls_per_shift"])

    def ask(self, text: str, images: list, allowed, *, moment: str) -> dict:
        """-> {"sent": bool, "ok": bool, "action"?, "why"?, "latency_ms", "usd", "error"?, "skipped"?}. Nothing is sent
        when the notes failed to load, the budget is spent, or the text breaks the Veil (fail closed: skipped =
        "filtered", the words go to self.violations, never into the call log)."""
        if self.system is None:
            self.skips["notes"] += 1
            return {"sent": False, "ok": False, "skipped": "notes", "error": self.system_error, "latency_ms": 0.0, "usd": 0.0}
        if not self.budget_left():
            self.skips["budget"] += 1
            return {"sent": False, "ok": False, "skipped": "budget", "latency_ms": 0.0, "usd": 0.0}
        hits = lint(text, where=moment)
        if hits:
            self.skips["filtered"] += 1
            v = {"moment": moment, "words": sorted({h.word.lower() for h in hits})}
            self.violations.append(v)
            return {"sent": False, "ok": False, "skipped": "filtered", "latency_ms": 0.0, "usd": 0.0}
        ensure_clean(text, where=moment)  # belt and braces: the same check that guards every Jane-facing byte
        if not getattr(self.gw, "configured", lambda: True)():
            self.skips["no_key"] += 1
            return {"sent": False, "ok": False, "skipped": "no_key", "latency_ms": 0.0, "usd": 0.0}
        self.n_calls += 1
        res = self.gw.ask(self.system, text, images, timeout_s=float(self.s["timeout_s"]),
                          max_tokens=int(self.s["max_tokens"]))
        self.ms.append(float(res.get("latency_ms") or 0.0))
        self.usd += float(res.get("usd") or 0.0)
        out = {"sent": True, **res}
        if res.get("ok"):
            try:
                out.update(parse_reply(res.get("text"), allowed))
            except ValueError as e:
                out.update(ok=False, error=f"unparsed: {e}")
        return out
