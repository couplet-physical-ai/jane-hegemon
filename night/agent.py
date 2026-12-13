#!/usr/bin/env python3
"""Jane's built-in night agent: a small tool-calling loop for the single-machine demo (JANE_NIGHT_AGENT=builtin).

    python3 night/agent.py --system-prompt FILE --work DIR [--max-turns N] [--max-minutes M] [PROMPT ...]

The task prompt is the arguments, else stdin (night.run feeds task.md there). The model is floor.llm's JANE_LLM_*
endpoint (OpenAI tools or Anthropic tool_use). Four tools, the same as the production night's (`--tools
read,bash,edit,write`):

  read(path, offset, limit)   a file's lines (a directory's entries), at most 2000 lines / 50 KB per call
  write(path, content)        create or replace a file (parent dirs made)
  edit(path, oldText, newText) replace exactly one occurrence of oldText
  bash(command, timeout)      `bash -c` in the workspace, at most 600 s and never past the night's end; output tail

read / write / edit are confined to the workspace (paths resolve inside --work, symlinks included; `/work/...` is the
workspace too, as the shift logs name it). bash runs as the calling user with cwd = the workspace and no credential
variables in its environment; it is not a sandbox (LocalIsolation has none). Caps: --max-turns (JANE_NIGHT_MAX_TURNS,
default 200), --max-minutes (JANE_NIGHT_MAX_MIN) and the night's own end (JANE_AGENT_DEADLINE, set by
night.run.LocalIsolation; the driver's `timeout` stops the process regardless). Old tool results are elided once the
conversation passes JANE_NIGHT_CONTEXT_CHARS (default 600000).

stdout: phi-format JSON events, one per line (agent_start, message_end for the prompt and every assistant turn with
usage {input, output, cacheRead, cacheWrite, cost.total} and stopReason, tool_execution_start / _end, agent_end), so
night.run.phi_usage prices the night as it prices phi's. Exit 0 when the model stopped (or a cap), 1 when the model
never answered.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import signal
import subprocess
import sys
import time
from pathlib import Path

if __package__ in (None, ""):   # run as a script (night.run.local_agent_cmd): the repo's packages importable
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from floor import llm as L  # noqa: E402

MAX_READ_LINES = 2000
MAX_READ_BYTES = 50_000
MAX_OUT_CHARS = 30_000
BASH_DEFAULT_S = 120
BASH_MAX_S = 600
DEFAULT_MAX_TURNS = 200
CONTEXT_CHARS = 600_000
KEEP_RESULTS = 12            # the newest tool results never elided
SECRET_ENV = re.compile(r"(API_KEY|_KEY$|TOKEN|SECRET|PASSWORD|CREDENTIAL)", re.I)
INSIDE = "/work"             # the workspace's name in the shift logs (veil.logs.WORKSPACE)

TOOLS = [
    {"name": "read", "description": "Read a text file in the workspace (or list a directory). Returns at most 2000 "
     "lines / 50 KB; use offset (1-based line) and limit to page through long files.",
     "parameters": {"type": "object", "properties": {
         "path": {"type": "string", "description": "File or directory, relative to the workspace"},
         "offset": {"type": "integer", "description": "First line to return (1-based)"},
         "limit": {"type": "integer", "description": "Number of lines to return"}}, "required": ["path"]}},
    {"name": "write", "description": "Create or overwrite a file in the workspace with the given content.",
     "parameters": {"type": "object", "properties": {
         "path": {"type": "string", "description": "File, relative to the workspace"},
         "content": {"type": "string", "description": "The whole new content of the file"}},
         "required": ["path", "content"]}},
    {"name": "edit", "description": "Replace exactly one occurrence of oldText with newText in a file. oldText must "
     "match the file exactly and only once; include enough surrounding lines to make it unique.",
     "parameters": {"type": "object", "properties": {
         "path": {"type": "string", "description": "File, relative to the workspace"},
         "oldText": {"type": "string", "description": "Exact text to replace"},
         "newText": {"type": "string", "description": "Replacement text"}}, "required": ["path", "oldText", "newText"]}},
    {"name": "bash", "description": "Run a shell command (bash -c) in the workspace. Returns the exit code and the "
     "last 30 KB of combined output. timeout in seconds (default 120, at most 600).",
     "parameters": {"type": "object", "properties": {
         "command": {"type": "string", "description": "The command line"},
         "timeout": {"type": "integer", "description": "Seconds before the command is stopped"}},
         "required": ["command"]}},
]


class ToolError(Exception):
    pass


def emit(event: dict) -> None:
    sys.stdout.write(json.dumps(event, default=str) + "\n")
    sys.stdout.flush()


def log(msg: str) -> None:
    print(f"agent: {msg}", file=sys.stderr, flush=True)


# ---------------------------------------------------------------------------------------------------- tools
class Workspace:
    def __init__(self, root: Path, deadline: float | None = None):
        self.root = Path(root).resolve()
        self.deadline = deadline
        env = {k: v for k, v in os.environ.items() if not SECRET_ENV.search(k)}
        env["PATH"] = os.pathsep.join([str(self.root / "bin"), env.get("PATH", "")])
        self.env = env

    def path(self, p) -> Path:
        s = str(p or "").strip()
        if not s:
            raise ToolError("path is empty")
        if s == INSIDE or s.startswith(INSIDE + "/"):
            s = s[len(INSIDE):].lstrip("/") or "."
        q = Path(s).expanduser()
        full = (q if q.is_absolute() else self.root / q).resolve()
        if full != self.root and self.root not in full.parents:
            raise ToolError(f"{p}: outside the workspace")
        return full

    def rel(self, full: Path) -> str:
        r = full.relative_to(self.root).as_posix()
        return r or "."

    # ---- the four tools
    def read(self, path, offset=None, limit=None) -> str:
        f = self.path(path)
        if f.is_dir():
            items = sorted(f.iterdir(), key=lambda x: x.name)
            lines = [x.name + ("/" if x.is_dir() else "") for x in items[:1000]]
            more = f"\n[... {len(items) - 1000} more entries]" if len(items) > 1000 else ""
            return "\n".join(lines) + more if lines else "(empty directory)"
        if not f.is_file():
            raise ToolError(f"{path}: no such file")
        data = f.read_bytes()
        if b"\x00" in data[:8192]:
            return f"(binary file, {len(data)} bytes)"
        lines = data.decode("utf-8", "replace").splitlines()
        start = max(1, int(offset or 1))
        n = max(1, min(MAX_READ_LINES, int(limit or MAX_READ_LINES)))
        chunk, size, out = lines[start - 1:start - 1 + n], 0, []
        for line in chunk:
            size += len(line) + 1
            if size > MAX_READ_BYTES:
                break
            out.append(line)
        end = start - 1 + len(out)
        text = "\n".join(out)
        if end < len(lines):
            text += f"\n[... {len(lines) - end} more lines: read again with offset={end + 1}]"
        return text if text else "(empty file)"

    def write(self, path, content) -> str:
        f = self.path(path)
        if f.is_dir():
            raise ToolError(f"{path}: is a directory")
        f.parent.mkdir(parents=True, exist_ok=True)
        data = str(content if content is not None else "")
        f.write_text(data)
        return f"wrote {len(data.encode())} bytes to {self.rel(f)}"

    def edit(self, path, oldText=None, newText=None, **kw) -> str:
        old = oldText if oldText is not None else kw.get("old_text")
        new = newText if newText is not None else kw.get("new_text")
        if not old:
            raise ToolError("oldText is empty")
        f = self.path(path)
        if not f.is_file():
            raise ToolError(f"{path}: no such file")
        text = f.read_text(errors="replace")
        n = text.count(old)
        if n == 0:
            raise ToolError(f"oldText not found in {self.rel(f)}")
        if n > 1:
            raise ToolError(f"oldText matches {n} times in {self.rel(f)}: include more context to make it unique")
        f.write_text(text.replace(old, str(new if new is not None else ""), 1))
        return f"edited {self.rel(f)}"

    def bash(self, command, timeout=None) -> str:
        if not str(command or "").strip():
            raise ToolError("command is empty")
        t = float(timeout or BASH_DEFAULT_S)
        t = max(1.0, min(t, BASH_MAX_S))
        if self.deadline is not None:
            t = max(1.0, min(t, self.deadline - time.time()))
        p = subprocess.Popen(["bash", "-c", str(command)], cwd=self.root, env=self.env, stdin=subprocess.DEVNULL,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True)
        try:
            out, _ = p.communicate(timeout=t)
            rc, note = p.returncode, ""
        except subprocess.TimeoutExpired:
            try:
                os.killpg(p.pid, signal.SIGKILL)
            except OSError:
                pass
            out, _ = p.communicate()
            rc, note = 124, f"\n[stopped after {t:.0f} s]"
        text = (out or b"").decode("utf-8", "replace")
        if len(text) > MAX_OUT_CHARS:
            text = f"[... {len(text) - MAX_OUT_CHARS} earlier characters]\n" + text[-MAX_OUT_CHARS:]
        return f"{text}{note}\nexit code: {rc}"

    def run(self, name: str, args: dict) -> tuple[str, bool]:
        fn = {"read": self.read, "write": self.write, "edit": self.edit, "bash": self.bash}.get(name)
        if fn is None:
            return f"unknown tool {name!r} (read, write, edit, bash)", True
        try:
            return fn(**(args or {})), False
        except ToolError as e:
            return str(e), True
        except TypeError as e:
            return f"bad arguments for {name}: {e}", True
        except OSError as e:
            return f"{type(e).__name__}: {e.strerror or e}", True


# ---------------------------------------------------------------------------------------------------- the loop
def trim(messages: list, budget: int) -> int:
    """Elide the oldest tool results (never the newest KEEP_RESULTS) until the conversation fits `budget` chars."""
    def size():
        return sum(len(json.dumps(m, default=str)) for m in messages)
    total, n = size(), 0
    if total <= budget:
        return 0
    tools = [i for i, m in enumerate(messages) if m.get("role") == "tool" and not m.get("_elided")]
    for i in tools[:-KEEP_RESULTS] if len(tools) > KEEP_RESULTS else []:
        m = messages[i]
        total -= len(str(m.get("content") or ""))
        m["content"], m["_elided"] = "[earlier output elided to save room]", True
        n += 1
        if total <= budget:
            break
    return n


def phi_usage(r: dict, cfg) -> dict:
    u = r.get("usage") or {}
    p = cfg.price or (0.0, 0.0, 0.0, 0.0)
    parts = {k: round(u.get(k, 0) * p[i] / 1e6, 6) for i, k in enumerate(("input", "output", "cacheRead", "cacheWrite"))}
    usd = r.get("usd")
    return {"input": int(u.get("input", 0)), "output": int(u.get("output", 0)), "cacheRead": int(u.get("cacheRead", 0)),
            "cacheWrite": int(u.get("cacheWrite", 0)),
            "totalTokens": sum(int(u.get(k, 0)) for k in ("input", "output", "cacheRead", "cacheWrite")),
            "cost": {**parts, "total": round(float(usd), 6) if usd is not None else 0.0}}


STOP_REASON = {"stop": "stop", "tool_use": "toolUse", "length": "length", "error": "error"}


def assistant_event(r: dict, cfg) -> dict:
    content = ([{"type": "text", "text": r["text"]}] if r.get("text") else []) + [
        {"type": "toolCall", "id": c["id"], "name": c["name"], "arguments": c.get("arguments") or {}}
        for c in r.get("tool_calls") or []]
    msg = {"role": "assistant", "content": content, "api": cfg.api, "provider": "jane", "model": r.get("model") or cfg.model,
           "usage": phi_usage(r, cfg), "stopReason": STOP_REASON.get(r.get("stop"), r.get("stop") or "stop"),
           "timestamp": int(time.time() * 1000)}
    if not r.get("ok"):
        msg["errorMessage"] = r.get("error")
    return {"type": "message_end", "message": msg}


def run(system: str, prompt: str, work: Path, *, client: L.Client | None = None, max_turns: int = DEFAULT_MAX_TURNS,
        deadline: float | None = None, context_chars: int = CONTEXT_CHARS) -> dict:
    """The loop. -> {"turns", "tool_calls", "answered", "stopped": stop | turns | time | error}."""
    client = client or L.Client()
    cfg = client.cfg
    ws = Workspace(work, deadline)
    secret = cfg.api_key

    def clean(s: str) -> str:
        return s.replace(secret, "***") if secret else s

    emit({"type": "agent_start"})
    emit({"type": "message_end", "message": {"role": "user", "content": [{"type": "text", "text": prompt}],
                                             "timestamp": int(time.time() * 1000)}})
    messages: list = [{"role": "user", "content": prompt}]
    turns = calls = answered = 0
    stopped = "turns"
    while turns < max_turns:
        left = None if deadline is None else deadline - time.time()
        if left is not None and left < 5:
            stopped = "time"
            break
        elided = trim(messages, context_chars)
        if elided:
            log(f"elided {elided} old tool results")
        turns += 1
        send = [{k: v for k, v in m.items() if k != "_elided"} for m in messages]
        r = client.chat(system, send, tools=TOOLS, deadline_s=left)
        emit(assistant_event(r, cfg))
        if not r.get("ok"):
            log(f"turn {turns}: the model call failed: {r.get('error')}")
            stopped = "error"
            break
        answered += 1
        messages.append(r["assistant"])
        if not r.get("tool_calls"):
            if r.get("stop") == "length":
                messages.append({"role": "user", "content": "Your reply was cut at the output limit. Continue."})
                continue
            stopped = "stop"
            break
        for c in r["tool_calls"]:
            calls += 1
            args = c.get("arguments") or {}
            emit({"type": "tool_execution_start", "toolCallId": c["id"], "toolName": c["name"], "args": args})
            t0 = time.monotonic()
            if c.get("error"):
                out, err = c["error"], True
            else:
                out, err = ws.run(c["name"], args)
            out = clean(out)
            emit({"type": "tool_execution_end", "toolCallId": c["id"], "toolName": c["name"],
                  "result": {"content": [{"type": "text", "text": out}]}, "isError": err,
                  "durationMs": round(1e3 * (time.monotonic() - t0))})
            messages.append({"role": "tool", "tool_call_id": c["id"], "name": c["name"], "content": out,
                             "is_error": err})
    emit({"type": "agent_end", "stopped": stopped, "turns": turns, "toolCalls": calls})
    return {"turns": turns, "tool_calls": calls, "answered": answered, "stopped": stopped}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--system-prompt", required=True, help="file with the system prompt")
    ap.add_argument("--work", default=os.environ.get("NIGHT_WORK") or ".", help="the workspace (cwd of every tool)")
    ap.add_argument("--max-turns", type=int, default=int(os.environ.get("JANE_NIGHT_MAX_TURNS") or DEFAULT_MAX_TURNS))
    ap.add_argument("--max-minutes", type=float, default=float(os.environ.get("JANE_NIGHT_MAX_MIN") or 0) or None)
    ap.add_argument("prompt", nargs="*")
    a = ap.parse_args(argv)
    system = Path(a.system_prompt).read_text()
    prompt = " ".join(a.prompt).strip() or sys.stdin.read().strip()
    if not prompt:
        log("no task prompt (arguments or stdin)")
        return 2
    deadline = None
    if os.environ.get("JANE_AGENT_DEADLINE"):
        deadline = float(os.environ["JANE_AGENT_DEADLINE"])
    if a.max_minutes:
        deadline = min(deadline or float("inf"), time.time() + 60 * a.max_minutes)
    client = L.Client()
    if not client.configured():
        log(f"the model endpoint is not usable: {client.cfg.problem}")
    log(f"model {client.cfg.api}/{client.cfg.model}, up to {a.max_turns} turns"
        + (f", {max(0, deadline - time.time()) / 60:.0f} min" if deadline else ""))
    res = run(system, prompt, Path(a.work), client=client, max_turns=a.max_turns, deadline=deadline,
              context_chars=int(os.environ.get("JANE_NIGHT_CONTEXT_CHARS") or CONTEXT_CHARS))
    log(f"done: {res}")
    return 0 if res["answered"] else 1


if __name__ == "__main__":
    sys.exit(main())
