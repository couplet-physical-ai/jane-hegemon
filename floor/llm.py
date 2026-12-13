"""jhllm: Jane's provider-neutral LLM client. Stdlib only (it runs inside the episode's Python and the night's driver).

    from floor import llm                          # or `import jhllm` (the repo root's alias of this module)
    c = llm.Client()                               # configured from JANE_LLM_* (see docs/reference/llm-config.md)
    r = c.ask(system, "Reply with the single word: ready")
    r = c.chat(system, messages, tools=[{"name", "description", "parameters"}])
    -> {"ok", "text", "tool_calls": [{"id", "name", "arguments"}], "stop", "usage": {"input", "output", "cacheRead",
        "cacheWrite"}, "usd", "usd_source", "latency_ms", "model", "attempts", "effort_param", "error", "assistant"}

Providers (JANE_LLM_API):
  openai     OpenAI-compatible Chat Completions, POST {base}/chat/completions (OpenAI, vLLM, llama.cpp, Ollama /v1,
             LM Studio, LiteLLM, ...). Tools as OpenAI function tools.
  anthropic  Anthropic Messages API, POST {base}/v1/messages. Tools as tool_use / tool_result blocks; prompt caching
             (cache_control on the system prompt and the newest block) unless JANE_LLM_CACHE=0.
  scripted   deterministic, no network: a reply policy (default: the realtime policy below) answers every call.
             JANE_LLM_SCRIPT=<registered name | module:function> picks another policy; callers may register_policy().

Environment (each read once, when a Config is built): JANE_LLM_API, JANE_LLM_BASE_URL, JANE_LLM_API_KEY (falls back
to OPENAI_API_KEY / ANTHROPIC_API_KEY for the matching API), JANE_LLM_MODEL, JANE_LLM_EFFORT (none|low|medium|high|...;
unset or none = no reasoning parameter is sent), JANE_LLM_MAX_TOKENS, JANE_LLM_TIMEOUT_S, JANE_LLM_RETRIES,
JANE_LLM_PRICE ("in,out[,cache_read,cache_write]" USD per million tokens; without it usd is null, scripted is 0).

JANE_LLM_API unset: from_env() returns the legacy gateway config (JH_GATEWAY_URL / JH_GATEWAY_KEY, the production
model and effort) marked legacy=True. Callers keep their own production path in that case (floor.realtime.Gateway,
stage.round.night_preflight, veil.canary): active() is the switch.

Retries: HTTP 429, 5xx and network errors, at most JANE_LLM_RETRIES (default 4) times, exponential backoff with jitter
(or the server's Retry-After), never past a caller's deadline. A 400 that names an optional parameter the endpoint does
not take (reasoning_effort, max_tokens vs max_completion_tokens, cache_control, output_config) drops or renames it once
and resends; the choice sticks for the client. The key is never logged, written or echoed: errors are scrubbed and
Config's repr leaves it out.
"""
from __future__ import annotations

import dataclasses
import http.client
import importlib
import json
import os
import random
import re
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field

APIS = ("openai", "anthropic", "scripted")
DEFAULT_BASE = {"openai": "https://api.openai.com/v1", "anthropic": "https://api.anthropic.com"}
PROVIDER_KEY_ENV = {"openai": "OPENAI_API_KEY", "anthropic": "ANTHROPIC_API_KEY"}
ANTHROPIC_VERSION = "2023-06-01"
ANTHROPIC_MAX_TOKENS = 32000          # Anthropic requires max_tokens; used when neither the caller nor the env sets one
DEFAULT_TIMEOUT_S = 600.0             # per request, when neither the caller nor JANE_LLM_TIMEOUT_S sets one
DEFAULT_RETRIES = 4
BACKOFF_S = 2.0
MAX_BACKOFF_S = 60.0
EFFORT_OFF = frozenset({"", "none", "off", "0", "false", "no"})
USER_AGENT = "jane-hegemon-jhllm/1"
# the production gateway path (floor.realtime keeps its own copy of these for the legacy branch)
LEGACY_URL = "https://llm.example.internal/v1/chat/completions"
LEGACY_MODEL = "claude-opus-5-5"
LEGACY_EFFORT = "high"
LEGACY_KEY_ENV = "JH_GATEWAY_KEY"


# ---------------------------------------------------------------------------------------------------- config
@dataclass(frozen=True)
class Config:
    api: str                                   # openai | anthropic | scripted
    base_url: str = ""
    model: str = ""
    api_key: str | None = field(default=None, repr=False)
    key_source: str | None = None              # the env var the key came from (never the key)
    effort: str | None = None                  # None = no reasoning parameter
    max_tokens: int | None = None              # operator override for every call (JANE_LLM_MAX_TOKENS)
    timeout_s: float | None = None             # operator override for every request (JANE_LLM_TIMEOUT_S)
    retries: int = DEFAULT_RETRIES
    price: tuple | None = None                 # (in, out, cache_read, cache_write) USD per million tokens
    cache: bool = True                         # anthropic prompt caching
    script: str | None = None                  # scripted: the policy name or module:function
    legacy: bool = False                       # JANE_LLM_API unset: the production gateway path
    problem: str | None = None                 # why this config cannot make a call (None = it can)

    @property
    def url(self) -> str:
        b = self.base_url.rstrip("/")
        if self.api == "openai":
            return b if b.endswith("/chat/completions") else b + "/chat/completions"
        if self.api == "anthropic":
            return (b + "/messages") if b.endswith("/v1") else (b + "/v1/messages")
        return "scripted:"

    def describe(self) -> dict:
        """What this config talks to, safe to print or log (no key)."""
        return {"api": self.api, "base_url": self.base_url if self.api != "scripted" else None, "model": self.model,
                "effort": self.effort, "key": f"set ({self.key_source})" if self.api_key else "none",
                "max_tokens": self.max_tokens, "timeout_s": self.timeout_s, "retries": self.retries,
                "price": list(self.price) if self.price else None, "legacy": self.legacy, "problem": self.problem}


def active(env=None) -> bool:
    """Is the env-driven client switched on (JANE_LLM_API set)? False: every caller keeps its production path."""
    e = os.environ if env is None else env
    return bool((e.get("JANE_LLM_API") or "").strip())


def _num(raw: str, name: str, kind=float, minimum=0.0):
    try:
        v = kind(raw)
    except (TypeError, ValueError):
        raise ValueError(f"{name}={raw!r}: want a number") from None
    if v < minimum or (kind is float and v != v):
        raise ValueError(f"{name}={raw!r}: want a number >= {minimum:g}")
    return v


def parse_price(raw: str) -> tuple:
    """"in,out[,cache_read,cache_write]" USD per million tokens -> a 4-tuple (missing cache prices = the input price)."""
    parts = [p.strip() for p in str(raw).split(",") if p.strip()]
    if len(parts) not in (2, 3, 4):
        raise ValueError(f"JANE_LLM_PRICE={raw!r}: want 'in,out' or 'in,out,cache_read,cache_write' (USD per Mtok)")
    v = [_num(p, "JANE_LLM_PRICE") for p in parts]
    while len(v) < 4:
        v.append(v[0])
    return tuple(v)


def effort_value(raw: str | None) -> str | None:
    s = (raw or "").strip().lower()
    return None if s in EFFORT_OFF else s


def _legacy_base(url: str, api: str) -> str:
    u = url.strip().rstrip("/")
    if api == "openai":
        return u[: -len("/chat/completions")] if u.endswith("/chat/completions") else u
    for tail in ("/v1/chat/completions", "/chat/completions", "/v1/messages", "/v1"):
        if u.endswith(tail):
            return u[: -len(tail)]
    return u


def legacy_config(env=None) -> Config:
    """The production gateway (JANE_LLM_API unset): JH_GATEWAY_URL or the built-in URL, JH_GATEWAY_KEY, Opus at high."""
    e = os.environ if env is None else env
    url = (e.get("JH_GATEWAY_URL") or "").strip() or LEGACY_URL
    key = (e.get(LEGACY_KEY_ENV) or "").strip() or None
    return Config(api="openai", base_url=_legacy_base(url, "openai"), model=LEGACY_MODEL, api_key=key,
                  key_source=LEGACY_KEY_ENV if key else None, effort=LEGACY_EFFORT, legacy=True,
                  problem=None if key else "not_configured")


def from_env(env=None) -> Config:
    """The client config from the environment (module doc). Never raises: a bad value is recorded in `problem`."""
    e = os.environ if env is None else env

    def g(k: str) -> str:
        return (e.get("JANE_LLM_" + k) or "").strip()

    api = g("API").lower()
    if not api:
        return legacy_config(e)
    problems = []
    if api not in APIS:
        return Config(api=api, problem=f"JANE_LLM_API={api!r}: want one of {', '.join(APIS)}")
    kw: dict = {}
    try:
        if g("MAX_TOKENS"):
            kw["max_tokens"] = int(_num(g("MAX_TOKENS"), "JANE_LLM_MAX_TOKENS", int, 1))
        if g("TIMEOUT_S"):
            kw["timeout_s"] = float(_num(g("TIMEOUT_S"), "JANE_LLM_TIMEOUT_S", float, 1.0))
        if g("RETRIES"):
            kw["retries"] = int(_num(g("RETRIES"), "JANE_LLM_RETRIES", int, 0))
        if g("PRICE"):
            kw["price"] = parse_price(g("PRICE"))
    except ValueError as x:
        problems.append(str(x))
    kw["effort"] = effort_value(g("EFFORT"))
    kw["cache"] = g("CACHE").lower() not in ("0", "false", "no", "off")
    if api == "scripted":
        return Config(api="scripted", model=g("MODEL") or "scripted", script=g("SCRIPT") or None,
                      problem="; ".join(problems) or None, **kw)
    base, base_src = g("BASE_URL"), "JANE_LLM_BASE_URL"
    if not base and (e.get("JH_GATEWAY_URL") or "").strip():
        base, base_src = _legacy_base(e["JH_GATEWAY_URL"], api), "JH_GATEWAY_URL"
    if not base:
        base, base_src = DEFAULT_BASE[api], "default"
    key, ksrc = g("API_KEY"), "JANE_LLM_API_KEY"
    if not key:
        key, ksrc = (e.get(PROVIDER_KEY_ENV[api]) or "").strip(), PROVIDER_KEY_ENV[api]
    if not key and base_src == "JH_GATEWAY_URL":   # the gateway's own key only ever goes to the gateway's URL
        key, ksrc = (e.get(LEGACY_KEY_ENV) or "").strip(), LEGACY_KEY_ENV
    model = g("MODEL") or (LEGACY_MODEL if base_src == "JH_GATEWAY_URL" else "")
    if not model:
        problems.append("JANE_LLM_MODEL is not set")
    if not key and base_src == "default":
        problems.append(f"no API key for {DEFAULT_BASE[api]}: set JANE_LLM_API_KEY (or {PROVIDER_KEY_ENV[api]}), "
                        "or point JANE_LLM_BASE_URL at a server that needs none")
    return Config(api=api, base_url=base.rstrip("/"), model=model, api_key=key or None, key_source=ksrc if key else None,
                  problem="; ".join(problems) or None, **kw)


# ---------------------------------------------------------------------------------------------------- scripted
_SPEC = re.compile(r'\{"action":\s*"<([^>]+)>"')
DECIDE_ORDER = ("REGRASP", "REPLAN_TO_OBSERVED", "GIVE_UP")   # lineage-map 5.5: first, second, then give up
WHY = {"REGRASP": "The grip did not hold; take the item again from a fresh approach.",
       "REPLAN_TO_OBSERVED": "The item is not where the plan expected; plan again from where the cameras see it.",
       "GIVE_UP": "Two recoveries did not work; stop this order rather than disturb the station.",
       "GO_ON": "The check came up only slightly short; the result is good enough to go on.",
       "STOP": "The check failed; stop here."}


def allowed_actions(text: str) -> list[str]:
    """The actions a floor.realtime reply spec offers ('{"action": "<A | B>", ...}'), in order; [] when none."""
    m = _SPEC.search(text or "")
    return [a.strip() for a in m.group(1).split("|") if a.strip()] if m else []


def realtime_policy(req: dict, state: dict):
    """The offline Jane (lineage-map 5.5): accept -> GO_ON; decide -> REGRASP on the first ask of this client (one
    client per shift), REPLAN_TO_OBSERVED on the second, then GIVE_UP. Always a reply floor.realtime.parse_reply takes.
    Anything without a reply spec (a connectivity check) -> "ready"."""
    allowed = allowed_actions(req.get("text") or "")
    if not allowed:
        return "ready"
    if "GO_ON" in allowed:
        pick = "GO_ON"
    else:
        n = state["decide"] = int(state.get("decide", 0)) + 1
        want = DECIDE_ORDER[min(n, len(DECIDE_ORDER)) - 1]
        pick = want if want in allowed else next((a for a in DECIDE_ORDER if a in allowed), allowed[-1])
    return json.dumps({"action": pick, "why": WHY.get(pick, "Going with the safest next step.")})


POLICIES: dict = {"default": realtime_policy, "realtime": realtime_policy}


def register_policy(name: str, fn) -> None:
    """A scripted reply policy: fn(request, state) -> str | {"text": str, "tool_calls": [{"name", "arguments"}]}.
    request = {"system", "messages", "tools", "text" (the newest user text), "n" (this client's call index)}."""
    POLICIES[name] = fn


def resolve_policy(spec: str | None):
    if not spec:
        return POLICIES["default"]
    if spec in POLICIES:
        return POLICIES[spec]
    if ":" in spec:
        mod, _, attr = spec.partition(":")
        return getattr(importlib.import_module(mod), attr)
    raise ValueError(f"JANE_LLM_SCRIPT={spec!r}: not a registered policy or module:function")


# ---------------------------------------------------------------------------------------------------- messages
def _text_of(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(p.get("text", "") for p in content if isinstance(p, dict) and p.get("type") in (None, "text"))
    return ""


def user_message(text: str, images=()) -> dict:
    """A neutral user message: text plus images (data: URLs or http(s) URLs, or (name, url) pairs)."""
    urls = [u[1] if isinstance(u, (tuple, list)) else u for u in images or ()]
    if not urls:
        return {"role": "user", "content": text}
    return {"role": "user", "content": [{"type": "text", "text": text}] + [{"type": "image", "url": u} for u in urls]}


def _openai_content(content):
    if isinstance(content, str):
        return content
    out = []
    for p in content:
        if p.get("type") == "image":
            out.append({"type": "image_url", "image_url": {"url": p["url"]}})
        else:
            out.append({"type": "text", "text": p.get("text", "")})
    return out


def _anthropic_image(url: str) -> dict:
    m = re.match(r"data:([^;,]+);base64,(.*)$", url, re.S)
    if m:
        return {"type": "image", "source": {"type": "base64", "media_type": m.group(1), "data": m.group(2)}}
    return {"type": "image", "source": {"type": "url", "url": url}}


def _anthropic_content(content) -> list:
    if isinstance(content, str):
        return [{"type": "text", "text": content}]
    out = []
    for p in content:
        out.append(_anthropic_image(p["url"]) if p.get("type") == "image" else {"type": "text", "text": p.get("text", "")})
    return out


def to_openai(system: str, messages: list) -> list:
    out = [{"role": "system", "content": system}] if system else []
    for m in messages:
        role = m.get("role")
        if role == "assistant":
            msg = {"role": "assistant", "content": m.get("content") or None}
            if m.get("tool_calls"):
                msg["tool_calls"] = [{"id": c["id"], "type": "function",
                                      "function": {"name": c["name"], "arguments": json.dumps(c.get("arguments") or {})}}
                                     for c in m["tool_calls"]]
            elif msg["content"] is None:
                msg["content"] = ""
            out.append(msg)
        elif role == "tool":
            out.append({"role": "tool", "tool_call_id": m["tool_call_id"], "content": str(m.get("content") or "")})
        else:
            out.append({"role": "user", "content": _openai_content(m.get("content") or "")})
    return out


def to_anthropic(messages: list, cache: bool = False) -> list:
    out: list = []
    for m in messages:
        role = m.get("role")
        if role == "assistant":
            raw = m.get("_anthropic")
            if raw:
                blocks = [dict(b) for b in raw]
            else:
                blocks = ([{"type": "text", "text": m["content"]}] if m.get("content") else []) + [
                    {"type": "tool_use", "id": c["id"], "name": c["name"], "input": c.get("arguments") or {}}
                    for c in m.get("tool_calls") or []]
            r, blocks = "assistant", blocks or [{"type": "text", "text": "(no reply)"}]
        elif role == "tool":
            r = "user"
            blocks = [{"type": "tool_result", "tool_use_id": m["tool_call_id"], "content": str(m.get("content") or ""),
                       **({"is_error": True} if m.get("is_error") else {})}]
        else:
            r, blocks = "user", _anthropic_content(m.get("content") or "")
        if out and out[-1]["role"] == r:
            out[-1]["content"].extend(blocks)
        else:
            out.append({"role": r, "content": blocks})
    if cache and out and out[-1]["content"]:
        last = out[-1]["content"][-1]
        if last.get("type") in ("text", "tool_result", "image"):
            out[-1]["content"][-1] = {**last, "cache_control": {"type": "ephemeral"}}
    return out


def tools_openai(tools) -> list:
    return [{"type": "function", "function": {"name": t["name"], "description": t.get("description", ""),
                                              "parameters": t.get("parameters") or {"type": "object", "properties": {}}}}
            for t in tools]


def tools_anthropic(tools) -> list:
    return [{"name": t["name"], "description": t.get("description", ""),
             "input_schema": t.get("parameters") or {"type": "object", "properties": {}}} for t in tools]


STOP = {"stop": "stop", "end_turn": "stop", "stop_sequence": "stop", "tool_calls": "tool_use", "tool_use": "tool_use",
        "function_call": "tool_use", "length": "length", "max_tokens": "length"}


def usd_of(usage: dict, price: tuple | None) -> float | None:
    if not price:
        return None
    pin, pout, pcr, pcw = price
    return round((usage.get("input", 0) * pin + usage.get("output", 0) * pout + usage.get("cacheRead", 0) * pcr
                  + usage.get("cacheWrite", 0) * pcw) / 1e6, 6)


def _args(raw) -> tuple[dict, str | None]:
    if isinstance(raw, dict):
        return raw, None
    if raw in (None, ""):
        return {}, None
    try:
        v = json.loads(raw)
    except (TypeError, ValueError):
        return {}, "the tool arguments are not valid JSON"
    return (v, None) if isinstance(v, dict) else ({}, "the tool arguments are not a JSON object")


def parse_openai(d: dict) -> dict:
    choice = (d.get("choices") or [{}])[0] or {}
    msg = choice.get("message") or {}
    calls = []
    for i, c in enumerate(msg.get("tool_calls") or []):
        fn = c.get("function") or {}
        args, bad = _args(fn.get("arguments"))
        calls.append({"id": c.get("id") or f"call_{i}", "name": fn.get("name") or "",
                      "arguments": args, **({"error": bad} if bad else {})})
    u = d.get("usage") or {}
    pin = int(u.get("prompt_tokens") or 0)
    cr = int(u.get("cache_read_input_tokens") or (u.get("prompt_tokens_details") or {}).get("cached_tokens") or 0)
    cw = int(u.get("cache_creation_input_tokens") or 0)
    usage = {"input": max(0, pin - cr - cw), "output": int(u.get("completion_tokens") or 0), "cacheRead": cr,
             "cacheWrite": cw}
    text = _text_of(msg.get("content"))
    stop = STOP.get(choice.get("finish_reason") or "", choice.get("finish_reason") or "stop")
    if calls and stop == "stop":
        stop = "tool_use"
    return {"text": text, "tool_calls": calls, "stop": stop, "usage": usage, "model": d.get("model"),
            "assistant": {"role": "assistant", "content": text,
                          "tool_calls": [{k: c[k] for k in ("id", "name", "arguments")} for c in calls]}}


def parse_anthropic(d: dict) -> dict:
    blocks = [b for b in d.get("content") or [] if isinstance(b, dict)]
    text = "".join(b.get("text", "") for b in blocks if b.get("type") == "text")
    calls = [{"id": b.get("id") or f"toolu_{i}", "name": b.get("name") or "", "arguments": b.get("input") or {}}
             for i, b in enumerate(blocks) if b.get("type") == "tool_use"]
    u = d.get("usage") or {}
    usage = {"input": int(u.get("input_tokens") or 0), "output": int(u.get("output_tokens") or 0),
             "cacheRead": int(u.get("cache_read_input_tokens") or 0),
             "cacheWrite": int(u.get("cache_creation_input_tokens") or 0)}
    stop = STOP.get(d.get("stop_reason") or "", d.get("stop_reason") or "stop")
    raw = [{k: v for k, v in b.items() if k != "cache_control"} for b in blocks]
    return {"text": text, "tool_calls": calls, "stop": stop, "usage": usage, "model": d.get("model"),
            "assistant": {"role": "assistant", "content": text, "tool_calls": calls, "_anthropic": raw}}


# ---------------------------------------------------------------------------------------------------- the client
class Client:
    """One endpoint, one conversation style. chat() never raises: failures come back as {"ok": False, "error"}."""

    def __init__(self, config: Config | None = None, *, policy=None, sleep=time.sleep, log=None):
        self.cfg = config if config is not None else from_env()
        self.sleep = sleep
        self.log = log if log is not None else (lambda line: print(line, file=sys.stderr, flush=True))
        self.state: dict = {}          # the scripted policy's memory (one client = one shift / one night)
        self.calls = 0
        self.no_effort = False         # 400 naming the effort parameter: sent without it from then on
        self.mct = False               # openai: max_completion_tokens instead of max_tokens
        self.no_cache = False          # anthropic: no cache_control
        self._policy = policy
        if self.cfg.api == "scripted" and policy is None and self.cfg.problem is None:
            try:
                self._policy = resolve_policy(self.cfg.script)
            except (ValueError, ImportError, AttributeError) as e:
                self.cfg = dataclasses.replace(self.cfg, problem=f"scripted policy: {e}")

    # ---- public
    def configured(self) -> bool:
        return self.cfg.problem is None

    @property
    def effort_param(self) -> str:
        if self.cfg.api == "scripted" or not self.cfg.effort or self.no_effort:
            return "none"
        return "reasoning_effort" if self.cfg.api == "openai" else "output_config"

    def ask(self, system: str, text: str, images=(), **kw) -> dict:
        """One user turn (text + images) -> chat()'s result."""
        return self.chat(system, [user_message(text, images)], **kw)

    def chat(self, system: str, messages: list, *, tools=None, max_tokens: int | None = None,
             timeout_s: float | None = None, deadline_s: float | None = None) -> dict:
        """system + neutral messages (+ neutral tools) -> one assistant turn. timeout_s: per HTTP request (the env's
        JANE_LLM_TIMEOUT_S wins when set); deadline_s: the whole call, retries included, from now."""
        t0 = time.perf_counter()
        self.calls += 1
        cfg = self.cfg
        if cfg.problem:
            return self._fail(cfg.problem if cfg.problem != "not_configured" else "not_configured", t0, 0)
        mt = cfg.max_tokens or max_tokens
        if cfg.api == "scripted":
            return self._scripted(system, messages, tools, t0)
        per = float(cfg.timeout_s or timeout_s or DEFAULT_TIMEOUT_S)
        deadline = None if deadline_s is None else time.monotonic() + max(0.0, float(deadline_s))
        if cfg.timeout_s and deadline_s is not None:   # the operator's timeout widens a caller's budget too
            deadline = time.monotonic() + max(float(deadline_s), cfg.timeout_s)
        if cfg.api == "openai":
            return self._openai(system, messages, tools, mt, per, deadline, t0)
        return self._anthropic(system, messages, tools, mt, per, deadline, t0)

    # ---- providers
    def _openai(self, system, messages, tools, mt, per, deadline, t0) -> dict:
        cfg = self.cfg
        headers = {"Authorization": f"Bearer {cfg.api_key}"} if cfg.api_key else {}
        for _ in range(4):   # at most one resend per optional parameter
            body = {"model": cfg.model, "messages": to_openai(system, messages)}
            if mt:
                body["max_completion_tokens" if self.mct else "max_tokens"] = int(mt)
            if cfg.effort and not self.no_effort:
                body["reasoning_effort"] = cfg.effort
            if tools:
                body["tools"] = tools_openai(tools)
            status, hdr, raw, attempts, err = self._post(cfg.url, headers, body, per, deadline)
            if err is None and status == 400:
                low = raw[:2000].decode("utf-8", "replace").lower()
                if "reasoning_effort" in low and "reasoning_effort" in body:
                    self.no_effort = True
                    continue
                if "max_completion_tokens" in low and "max_tokens" in body:
                    self.mct = True
                    continue
            break
        return self._finish(status, hdr, raw, attempts, err, t0, parse_openai)

    def _anthropic(self, system, messages, tools, mt, per, deadline, t0) -> dict:
        cfg = self.cfg
        headers = {"anthropic-version": ANTHROPIC_VERSION}
        if cfg.api_key:
            headers["x-api-key"] = cfg.api_key
        for _ in range(4):
            cache = cfg.cache and not self.no_cache
            body = {"model": cfg.model, "max_tokens": int(mt or ANTHROPIC_MAX_TOKENS),
                    "messages": to_anthropic(messages, cache)}
            if system:
                body["system"] = [{"type": "text", "text": system, **({"cache_control": {"type": "ephemeral"}} if cache else {})}]
            if cfg.effort and not self.no_effort:
                body["output_config"] = {"effort": cfg.effort}
            if tools:
                body["tools"] = tools_anthropic(tools)
            status, hdr, raw, attempts, err = self._post(cfg.url, headers, body, per, deadline)
            if err is None and status == 400:
                low = raw[:2000].decode("utf-8", "replace").lower()
                if "cache_control" in low and cache:
                    self.no_cache = True
                    continue
                if ("output_config" in low or "effort" in low) and "output_config" in body:
                    self.no_effort = True
                    continue
            break
        return self._finish(status, hdr, raw, attempts, err, t0, parse_anthropic)

    def _scripted(self, system, messages, tools, t0) -> dict:
        last_user = next((m for m in reversed(messages) if m.get("role") in ("user", "tool")), {})
        req = {"system": system, "messages": messages, "tools": tools or [], "text": _text_of(last_user.get("content")),
               "n": self.calls}
        try:
            got = self._policy(req, self.state)
        except Exception as e:  # noqa: BLE001 - a broken policy is a failed call, never a crash
            return self._fail(f"scripted policy failed: {type(e).__name__}: {e}"[:300], t0, 1)
        if isinstance(got, str):
            got = {"text": got}
        text = str(got.get("text") or "")
        calls = [{"id": c.get("id") or f"call_{self.calls}_{i}", "name": c["name"], "arguments": c.get("arguments") or {}}
                 for i, c in enumerate(got.get("tool_calls") or [])]
        chars = len(system or "") + sum(len(json.dumps(m.get("content"), default=str)) for m in messages)
        usage = {"input": max(1, chars // 4), "output": max(1, len(text) // 4 + 10 * len(calls)), "cacheRead": 0,
                 "cacheWrite": 0}
        return {"ok": True, "text": text, "tool_calls": calls, "stop": "tool_use" if calls else "stop", "usage": usage,
                "usd": 0.0, "usd_source": "scripted", "latency_ms": 1e3 * (time.perf_counter() - t0),
                "model": self.cfg.model, "attempts": 1, "effort_param": "none", "error": None,
                "assistant": {"role": "assistant", "content": text, "tool_calls": calls}}

    # ---- transport
    def _clean(self, s: str) -> str:
        s = re.sub(r"(?i)bearer\s+\S+", "Bearer ***", str(s))
        if self.cfg.api_key:
            s = s.replace(self.cfg.api_key, "***")
        return s[:400]

    def _post(self, url: str, headers: dict, body: dict, per: float, deadline: float | None):
        """-> (status, headers, raw, attempts, error). error is set when no HTTP answer worth parsing came back."""
        data = json.dumps(body).encode()
        hdr = {"Content-Type": "application/json", "User-Agent": USER_AGENT, **headers}
        attempts, last = 0, "no attempt"
        while True:
            attempts += 1
            t = per
            if deadline is not None:
                left = deadline - time.monotonic()
                if left <= 0.05:
                    return None, {}, b"", attempts - 1, f"timeout: the call's {per:g} s budget ran out ({last})"
                t = min(per, left)
            status, rh, raw, retry_after = None, {}, b"", None
            try:
                req = urllib.request.Request(url, data=data, method="POST", headers=hdr)
                with urllib.request.urlopen(req, timeout=max(0.5, t)) as r:
                    return r.status, dict(r.headers.items()), r.read(), attempts, None
            except urllib.error.HTTPError as e:
                status = e.code
                rh = dict(e.headers.items()) if e.headers else {}
                try:
                    raw = e.read()
                except Exception:  # noqa: BLE001
                    raw = b""
                finally:
                    e.close()
                if status != 429 and status < 500:
                    return status, rh, raw, attempts, None
                last = f"http_{status}"
                retry_after = rh.get("Retry-After") or rh.get("retry-after")
            except (urllib.error.URLError, http.client.HTTPException, OSError, ValueError) as e:
                last = self._clean(f"{type(e).__name__}: {getattr(e, 'reason', e)}")
            if attempts > self.cfg.retries:
                if status is not None:
                    return status, rh, raw, attempts, None
                return None, {}, b"", attempts, last
            wait = min(MAX_BACKOFF_S, BACKOFF_S * 2 ** (attempts - 1)) * (0.5 + random.random() / 2)
            try:
                if retry_after is not None:
                    wait = min(MAX_BACKOFF_S, max(0.0, float(retry_after)))
            except ValueError:
                pass
            if deadline is not None and time.monotonic() + wait >= deadline:
                if status is not None:
                    return status, rh, raw, attempts, None
                return None, {}, b"", attempts, last
            self.log(f"jhllm: {self.cfg.api} {self.cfg.model}: {last}; retry {attempts}/{self.cfg.retries} in {wait:.1f} s")
            self.sleep(wait)

    def _fail(self, error: str, t0: float, attempts: int, usage: dict | None = None) -> dict:
        return {"ok": False, "text": "", "tool_calls": [], "stop": "error", "error": self._clean(error),
                "usage": usage or {"input": 0, "output": 0, "cacheRead": 0, "cacheWrite": 0}, "usd": 0.0,
                "usd_source": None, "latency_ms": 1e3 * (time.perf_counter() - t0), "model": self.cfg.model,
                "attempts": attempts, "effort_param": self.effort_param, "assistant": None}

    def _finish(self, status, hdr, raw, attempts, err, t0, parse) -> dict:
        if err is not None:
            return self._fail(err, t0, attempts)
        if status != 200:
            return self._fail(f"http_{status}: {raw[:300].decode('utf-8', 'replace')}", t0, attempts)
        try:
            d = json.loads(raw)
            out = parse(d)
        except Exception as e:  # noqa: BLE001
            return self._fail(f"bad_json: {type(e).__name__}: {e}", t0, attempts)
        hl = {k.lower(): v for k, v in (hdr or {}).items()}
        try:   # an OpenAI-compatible proxy that prices the call itself (LiteLLM)
            usd, src = float(hl["x-litellm-response-cost"]), "header"
        except (KeyError, TypeError, ValueError):
            usd = usd_of(out["usage"], self.cfg.price)
            src = "price" if usd is not None else None
        return {"ok": True, **out, "usd": usd, "usd_source": src, "latency_ms": 1e3 * (time.perf_counter() - t0),
                "model": hl.get("x-litellm-model-group") or out.get("model") or self.cfg.model, "attempts": attempts,
                "effort_param": self.effort_param, "error": None}


def check(env=None, timeout_s: float = 120.0) -> dict:
    """One connectivity call ("Reply with the single word: ready") -> a record safe to print: no key, no prompt."""
    c = Client(from_env(env))
    r = c.ask("You are a lab assistant answering a connectivity check.", "Reply with the single word: ready",
              max_tokens=2000, timeout_s=timeout_s, deadline_s=timeout_s)
    u = r.get("usage") or {}
    return {**c.cfg.describe(), "ok": bool(r["ok"] and (r.get("text") or "").strip()),
            "text": bool((r.get("text") or "").strip()), "usage": u, "usd": r.get("usd"),
            "usd_source": r.get("usd_source"), "latency_ms": round(float(r.get("latency_ms") or 0)),
            "attempts": r.get("attempts"), "error": r.get("error")}


def ping(timeout_s: float = 120.0, env=None) -> dict:
    """check(), raising RuntimeError (no key in the message) unless the endpoint answered with text."""
    res = check(env, timeout_s)
    if not res["ok"]:
        raise RuntimeError(f"{res['api']} {res['model']}: no answer ({res['error'] or 'empty text'})")
    return res


def main(argv=None) -> int:
    import argparse
    ap = argparse.ArgumentParser(prog="python3 -m floor.llm", description="Jane's LLM client: show or check the config.")
    ap.add_argument("cmd", choices=["show", "check"], help="show: the resolved config (no key); check: one real call")
    ap.add_argument("--timeout-s", type=float, default=120.0)
    a = ap.parse_args(argv)
    if a.cmd == "show":
        print(json.dumps(from_env().describe(), indent=1))
        return 0
    res = check(timeout_s=a.timeout_s)
    print(json.dumps(res, indent=1))
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
