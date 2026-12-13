"""A local LLM endpoint for tests: http.server on 127.0.0.1 (a random port) that records every request and answers from
a queue of scripted responses (or a function). No network beyond the loopback."""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class Stub:
    """with Stub() as s: s.push(200, {...}); ... s.url ... s.requests -> [{"path", "headers", "body"}]."""

    def __init__(self, responder=None):
        self.queue: list = []
        self.requests: list[dict] = []
        self.responder = responder   # fn(request) -> (status, headers, body) when the queue is empty
        stub = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):   # quiet
                pass

            def do_POST(self):
                n = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(n)
                try:
                    body = json.loads(raw)
                except ValueError:
                    body = None
                req = {"path": self.path, "headers": {k.lower(): v for k, v in self.headers.items()}, "body": body}
                stub.requests.append(req)
                if stub.queue:
                    status, headers, out = stub.queue.pop(0)
                elif stub.responder is not None:
                    status, headers, out = stub.responder(req)
                else:
                    status, headers, out = 500, {}, {"error": "no response queued"}
                data = out if isinstance(out, bytes) else json.dumps(out).encode()
                self.send_response(status)
                for k, v in (headers or {}).items():
                    self.send_header(k, str(v))
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.server.daemon_threads = True
        self.port = self.server.server_address[1]
        self.url = f"http://127.0.0.1:{self.port}"
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)

    def push(self, status: int, body, headers: dict | None = None) -> "Stub":
        self.queue.append((status, headers or {}, body))
        return self

    def __enter__(self) -> "Stub":
        self.thread.start()
        return self

    def __exit__(self, *exc) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)


def openai_reply(text: str = "", tool_calls: list | None = None, usage: dict | None = None, finish: str | None = None,
                 model: str = "stub-model") -> dict:
    msg: dict = {"role": "assistant", "content": text or None}
    if tool_calls:
        msg["tool_calls"] = [{"id": c.get("id", f"call_{i}"), "type": "function",
                              "function": {"name": c["name"], "arguments": json.dumps(c.get("arguments") or {})}}
                             for i, c in enumerate(tool_calls)]
    return {"id": "cmpl-1", "object": "chat.completion", "model": model,
            "choices": [{"index": 0, "message": msg, "finish_reason": finish or ("tool_calls" if tool_calls else "stop")}],
            "usage": usage or {"prompt_tokens": 120, "completion_tokens": 30, "total_tokens": 150}}


def anthropic_reply(text: str = "", tool_calls: list | None = None, usage: dict | None = None, stop: str | None = None,
                    model: str = "stub-model") -> dict:
    content = ([{"type": "text", "text": text}] if text else []) + [
        {"type": "tool_use", "id": c.get("id", f"toolu_{i}"), "name": c["name"], "input": c.get("arguments") or {}}
        for i, c in enumerate(tool_calls or [])]
    return {"id": "msg_1", "type": "message", "role": "assistant", "model": model, "content": content,
            "stop_reason": stop or ("tool_use" if tool_calls else "end_turn"),
            "usage": usage or {"input_tokens": 100, "output_tokens": 20, "cache_read_input_tokens": 0,
                               "cache_creation_input_tokens": 0}}
