"""Fail-open Feads client for the jane-floor board (lab ops files work orders; Jane's summaries are comments).

Talks MCP-over-HTTP (JSON-RPC: initialize, tools/call) to https://feads.apps.example.internal/mcp with the operator's
Authorization header read at call time from ~/.pi/agent/mcp.json (never copied, logged or written). Every call is
bounded (15 s) and never raises: a Feads outage never pauses a lane (D13).

    from stage.feads import Feads
    f = Feads(); wo = f.create("Day 2026-11-17, bench 2: ...", "...")  -> "wo-xxx" or None
    f.comment(wo, "...")                                                -> bool
"""
from __future__ import annotations

import json
import os
import urllib.request
from pathlib import Path

URL = os.environ.get("JH_FEADS_URL", "https://feads.apps.example.internal/mcp")
BOARD = os.environ.get("JH_FEADS_BOARD", "jane-floor")


def _auth() -> str | None:
    try:
        d = json.loads((Path.home() / ".pi/agent/mcp.json").read_text())
        return (d.get("mcpServers", d).get("feads") or {}).get("headers", {}).get("Authorization")
    except Exception:  # noqa: BLE001
        return None


class Feads:
    def __init__(self, timeout: float = 15.0):
        self.timeout = timeout
        self.sid: str | None = None
        self.n = 0
        self.ok = os.environ.get("JH_FEADS", "1") != "0"

    def _post(self, payload: dict) -> dict | None:
        auth = _auth()
        if not auth:
            return None
        h = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream", "Authorization": auth}
        if self.sid:
            h["Mcp-Session-Id"] = self.sid
        req = urllib.request.Request(URL, data=json.dumps(payload).encode(), headers=h, method="POST")
        with urllib.request.urlopen(req, timeout=self.timeout) as r:  # noqa: S310 - fixed https URL
            self.sid = r.headers.get("Mcp-Session-Id") or self.sid
            body = r.read().decode()
        if body.startswith("event:") or "\ndata:" in body or body.startswith("data:"):
            datas = [ln[5:].strip() for ln in body.splitlines() if ln.startswith("data:")]
            body = datas[-1] if datas else "{}"
        return json.loads(body) if body.strip() else {}

    def _init(self) -> bool:
        if self.sid:
            return True
        self.n += 1
        r = self._post({"jsonrpc": "2.0", "id": self.n, "method": "initialize",
                        "params": {"protocolVersion": "2025-03-26", "capabilities": {},
                                   "clientInfo": {"name": "jane-hegemon-labops", "version": "1"}}})
        if r is None:
            return False
        try:
            self._post({"jsonrpc": "2.0", "method": "notifications/initialized"})
        except Exception:  # noqa: BLE001
            pass
        return True

    def call(self, tool: str, args: dict) -> dict | None:
        if not self.ok:
            return None
        try:
            if not self._init():
                return None
            self.n += 1
            r = self._post({"jsonrpc": "2.0", "id": self.n, "method": "tools/call", "params": {"name": tool, "arguments": args}})
            res = (r or {}).get("result") or {}
            text = "".join(c.get("text", "") for c in res.get("content") or [] if isinstance(c, dict))
            try:
                return json.loads(text.split("\n")[0]) if text else res
            except Exception:  # noqa: BLE001
                return {"text": text}
        except Exception:  # noqa: BLE001 - fail open
            return None

    def create(self, title: str, description: str, labels: list[str] | None = None) -> str | None:
        self.call("context", {"board": BOARD})
        r = self.call("create", {"title": title[:200], "description": description[:8000], "issue_type": "task",
                                 "priority": 3, "labels": labels or ["work-order"]})
        return (r or {}).get("id")

    def comment(self, issue_id: str | None, text: str) -> bool:
        if not issue_id:
            return False
        return self.call("comment", {"issue_id": issue_id, "text": text[:8000]}) is not None

    def close(self, issue_id: str | None, reason: str = "done") -> bool:
        if not issue_id:
            return False
        return self.call("close", {"issue_id": issue_id, "reason": reason[:500]}) is not None
