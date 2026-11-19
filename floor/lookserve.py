"""floor.lookserve: one look server per lane box (lineage 4+, exam key `vlm`; D61 lane capacity, D76;
docs/concepts/vlm-skill.md "One look server per box").

Each lane episode is its own process. Loading the look skill (Qwen3.5-2B + LoRA, about 5 GB of GPU memory) in every
episode put 6 copies on a 32 GB card next to 6 Isaac lanes: most episodes of a VLM arm ran out of GPU memory and ran
without the skill (D67's smoke). Here ONE process per box holds the base model once and every adapter in use (peft
multi-adapter: a LoRA adapter is about 35 MB), and the episodes ask it over a Unix socket. Its answers are the inline
Look's answers: the same floor.vlmnet.Look.ask_many on the same JPEG bytes (the client prepares a frame exactly like
vlmnet.prep: resize to the trained size, JPEG q88; the server decodes it as it is, which is what prep returns), the
same CUDA graphs (one set per active adapter), one question batch at a time under one GPU lock.

    python -m floor.lookserve ensure --base DIR --base-sha SHA --adapter DIR --adapter-sha SHA [--px 256] [--wait S]
        (a VLM lane's lane.sh runs this before its batch: starts the box's server for this base when none answers,
        under a flock, waits until it answers, then registers the adapter, which loads it and captures its graphs)
    python -m floor.lookserve serve --base DIR --base-sha SHA [--idle-exit S]      (what ensure starts, detached)
    python -m floor.lookserve stats --base-sha SHA                                  (the server's counters as JSON)

    look = connect({"base_sha256": sha}, adapter_dir, adapter_sha256, px)    # the episode side (floor/vlm.py)
    look.ask_many([(q, ctx)], frames, cams=cams) -> [{"choice", "p", "probs", "tuned", "ms"}]   (ms: the whole round
        trip, prep + socket + queue + GPU: what floor/vlm.py adds to l1_ms, the 50 ms gate)

Where things live on the box (one server per base model and lane bundle: a newer bundle never asks an older bundle's
code): the socket ~/jh/look/<base sha8>-<bundle>.sock, its log ~/jh/look/<base sha8>-<bundle>.log, the server's pid
(a setsid leader under `timeout 12h`) ~/.jane-hegemon/services/look-<base sha8>-<bundle>.pid: the fleet counts it as ours
(a box service, not a lane: fleet/health.py, fleet/share.py), `fleet lanes-stop` stops it, and it exits by itself
after `--idle-exit` seconds with no request and no client connected.

Failures are typed for floor/vlm.py: a frame or question the skill cannot answer raises ValueError (as the inline
Look does: an abstain); anything else (no server, a dropped connection, a server-side CUDA error) raises
LookUnavailable, which makes the cell invalid (apparatus) rather than scored without the skill (stage/lanes.py).
Import is cheap: stdlib only at import; PIL / numpy on first use (client), torch / transformers / peft only in the server.
"""
from __future__ import annotations

import argparse
import base64
import contextlib
import io
import json
import os
import socket
import struct
import subprocess
import sys
import threading
import time
from pathlib import Path

PROTO = "jh-look/1"
LOOK_DIR = "~/jh/look"
SERVICE_DIR = "~/.jane-hegemon/services"     # fleet/config.py BOX_SERVICE_DIR
IDLE_EXIT_S = 1200
SERVER_TIMEOUT_S = 43200                     # `timeout` around the server (fleet MAX_HOURS)
CONNECT_TIMEOUT_S = 5.0
REQUEST_TIMEOUT_S = 30.0
MAX_MSG = 64 << 20
WARM_BUDGET_S = 90.0


class LookUnavailable(RuntimeError):
    """The look skill is not there for this call (no server, a dropped connection, a server-side failure)."""


# ------------------------------------------------------------------------------------------------ paths
def _home(p: str) -> str:
    return os.path.expanduser(p)


def bundle_tag() -> str:
    """The lane bundle this code runs from (~/jh/srcs/<content>/floor/lookserve.py -> <content>): a server serves only
    episodes of its own bundle (the same floor.vlmnet), so a newer bundle starts its own; "dev" outside a bundle."""
    d = Path(__file__).resolve().parents[1].name
    return d if d[:1] == "c" and d[1:].isalnum() and len(d) <= 16 else "dev"


def _name(base_sha256: str) -> str:
    return f"{base_sha256[:8]}-{bundle_tag()}"


def socket_path(base_sha256: str) -> str:
    return _home(f"{LOOK_DIR}/{_name(base_sha256)}.sock")


def log_path(base_sha256: str) -> str:
    return _home(f"{LOOK_DIR}/{_name(base_sha256)}.log")


def pid_path(base_sha256: str) -> str:
    return _home(f"{SERVICE_DIR}/look-{_name(base_sha256)}.pid")


def adapter_dir(path: str) -> str:
    """The adapter files: the extracted tarball's adapter/ subdir when there is one (as floor/vlm.py load_look)."""
    return os.path.join(path, "adapter") if os.path.isdir(os.path.join(path, "adapter")) else path


# ------------------------------------------------------------------------------------------------ the wire
def send_msg(sock: socket.socket, obj: dict) -> None:
    b = json.dumps(obj, separators=(",", ":")).encode()
    sock.sendall(struct.pack(">I", len(b)) + b)


def _recv_n(sock: socket.socket, n: int) -> bytes:
    buf = bytearray()
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise ConnectionError("look: connection closed")
        buf += chunk
    return bytes(buf)


def recv_msg(sock: socket.socket) -> dict:
    (n,) = struct.unpack(">I", _recv_n(sock, 4))
    if n > MAX_MSG:
        raise ConnectionError(f"look: message of {n} bytes")
    return json.loads(_recv_n(sock, n))


# ------------------------------------------------------------------------------------------------ frames (client side)
def prep_jpeg(frame, px: int) -> bytes:
    """The bytes floor.vlmnet.prep would decode: an array / PIL image (or encoded bytes larger than px) is resized to px
    max side (PIL's default resample, only if larger) and saved as JPEG q88; encoded bytes no larger than px are sent
    as they are (prep decodes those as they are). The server's prep(bytes) then returns exactly the inline image."""
    from PIL import Image  # noqa: PLC0415
    from floor import vlmnet as N  # noqa: PLC0415 - stdlib-only at import
    if isinstance(frame, (bytes, bytearray, memoryview)):
        b = bytes(frame)
        im = Image.open(io.BytesIO(b))
        im.load()
        im = im.convert("RGB")
        if max(im.size) <= px:
            return b
    elif hasattr(frame, "size") and hasattr(frame, "convert") and not hasattr(frame, "shape"):
        im = frame.convert("RGB")
    else:
        import numpy as np  # noqa: PLC0415
        im = Image.fromarray(np.asarray(frame)[..., :3].astype(np.uint8))
    s = float(px) / max(im.size)
    if s < 1:
        im = im.resize((max(1, int(im.size[0] * s)), max(1, int(im.size[1] * s))))
    buf = io.BytesIO()
    im.save(buf, format="JPEG", quality=N.JPEG_Q)
    return buf.getvalue()


# ------------------------------------------------------------------------------------------------ the client
class LookClient:
    """The episode's side: one persistent connection to the box's server; Look's interface (ask_many, ask, label).
    Not shared between threads without the lock (one is taken per call)."""

    remote = True

    def __init__(self, sock_path: str, adapter: str, adapter_sha256: str, px: int = 256,
                 timeout_s: float = REQUEST_TIMEOUT_S):
        self.path, self.adapter, self.sha, self.px, self.timeout_s = sock_path, adapter, adapter_sha256, int(px), timeout_s
        self._lock = threading.Lock()
        self.sock = None
        self.last: dict = {}
        try:
            s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            s.settimeout(CONNECT_TIMEOUT_S)
            s.connect(sock_path)
            s.settimeout(timeout_s)
            self.sock = s
        except OSError as e:
            raise LookUnavailable(f"no look server at {sock_path}: {e}") from None
        r = self._call({"op": "adapter", "adapter": adapter, "sha256": adapter_sha256, "px": self.px})
        self.meta = r.get("meta") or {}
        self.cams = list(self.meta.get("cams") or ["top", "wrist_l", "wrist_r"])
        self.questions = set(self.meta.get("questions") or [])
        self.server_pid = r.get("pid")

    def _call(self, req: dict) -> dict:
        with self._lock:
            if self.sock is None:
                raise LookUnavailable("look: not connected")
            try:
                send_msg(self.sock, {"proto": PROTO, **req})
                r = recv_msg(self.sock)
            except (OSError, ConnectionError, ValueError, struct.error) as e:
                with contextlib.suppress(OSError):
                    self.sock.close()
                self.sock = None
                raise LookUnavailable(f"look: {type(e).__name__}: {e}") from None
        if not r.get("ok"):
            msg = str(r.get("error") or "look: server error")
            raise ValueError(msg) if r.get("kind") == "input" else LookUnavailable(msg)
        return r

    def _frames(self, frames: dict, cams) -> tuple[list[str], dict]:
        from floor import vlmnet as N  # noqa: PLC0415
        cs = N.order_cams(cams or self.cams, frames)     # ValueError without the top camera, as the inline Look
        if len(cs) == 1:
            enc = [prep_jpeg(frames[cs[0]], self.px)]
        else:
            enc = list(N._pool().map(lambda c: prep_jpeg(frames[c], self.px), cs))
        return cs, {c: base64.b64encode(b).decode() for c, b in zip(cs, enc)}

    def ask_many(self, qs, frames: dict, cams=None, prio: int = 0) -> list[dict]:
        t0 = time.perf_counter()
        cs, enc = self._frames(frames, cams)
        t1 = time.perf_counter()
        r = self._call({"op": "ask", "sha256": self.sha, "qs": [[q, c or {}] for q, c in qs], "cams": cs,
                        "frames": enc, "prio": int(prio)})
        ms = round((time.perf_counter() - t0) * 1000, 2)
        self.last = {**(r.get("t") or {}), "prep_ms": round((t1 - t0) * 1000, 2), "ms": ms}
        out = r.get("out") or []
        if len(out) != len(qs):
            raise LookUnavailable(f"look: {len(out)} answers for {len(qs)} questions")
        for o in out:
            o["ms_server"] = o.get("ms")
            o["ms"] = ms             # the whole round trip is what the caller waited: l1_ms (floor/vlm.py _settle)
        return out

    def ask(self, q: str, frames: dict, ctx: dict | None = None, cams=None) -> dict:
        return self.ask_many([(q, ctx or {})], frames, cams)[0]

    def label(self, frames: dict, ctx: dict | None = None, cams=("top",)) -> str | None:
        cs, enc = self._frames(frames, cams)
        return self._call({"op": "label", "sha256": self.sha, "cams": cs, "frames": enc, "ctx": ctx or {}}).get("text")

    def close(self) -> None:
        with self._lock:
            if self.sock is not None:
                with contextlib.suppress(OSError):
                    self.sock.close()
                self.sock = None


def connect(server: dict, adapter: str, adapter_sha256: str, px: int = 256) -> LookClient:
    """floor/vlm.py: the look skill of this cell through the box's server for its base and this bundle (spec
    floor.vlm.server {"base_sha256"}; an explicit "socket" wins: tests)."""
    path = str(server.get("socket") or socket_path(str(server["base_sha256"])))
    return LookClient(path, adapter, adapter_sha256, px, float(server.get("timeout_s") or REQUEST_TIMEOUT_S))


# ------------------------------------------------------------------------------------------------ the server
class _Prio:
    """The GPU lock with priority: an inline question (prio 0) goes before a waiting background batch (1) and a label
    (2); FIFO within a priority. Used as Look's lock (its `with self._lock`), the priority read from a thread local."""

    def __init__(self):
        self.c = threading.Condition()
        self.busy = False
        self.waiting = [0, 0, 0]
        self.local = threading.local()

    def __enter__(self):
        p = min(2, max(0, int(getattr(self.local, "prio", 0))))
        with self.c:
            self.waiting[p] += 1
            while self.busy or any(self.waiting[q] for q in range(p)):
                self.c.wait()
            self.waiting[p] -= 1
            self.busy = True
        return self

    def __exit__(self, *a):
        with self.c:
            self.busy = False
            self.c.notify_all()
        return False


class Server:
    """The base model once, the adapters registered by `adapter` requests, one GPU lock (_Prio)."""

    def __init__(self, base_dir: str, base_sha256: str, device: str = "cuda", graphs: bool | None = None):
        from floor import vlmnet as N  # noqa: PLC0415
        self.N = N
        self.base_dir, self.base_sha, self.device = base_dir, base_sha256, device
        self.graphs = (str(device).startswith("cuda") and os.environ.get("JH_VLM_GRAPHS", "1") != "0"
                       if graphs is None else graphs)
        self.lock = _Prio()
        self.reg = threading.Lock()
        self.looks: dict = {}          # adapter sha256 -> Look (sharing the model, the processor and the lock)
        self.model = None
        self.base = N.snapshot_dir(base_dir)
        t0 = time.time()
        self.base_model = N.load_model(self.base, device)
        self.proc = N.load_processor(self.base)
        self.load_s = round(time.time() - t0, 1)
        self.stats = {"start": time.time(), "requests": 0, "asks": 0, "errors": 0, "by_prio": [0, 0, 0],
                      "gpu_ms": [], "wait_ms": [], "clients": 0, "clients_total": 0, "last": time.time()}
        self._active = None

    # adapters ---------------------------------------------------------------------------------------------------
    def add_adapter(self, path: str, sha256: str, px: int) -> dict:
        have = self.looks.get(sha256)
        if have is not None:      # registered: no wait behind another adapter's load and warm-up
            return have.meta
        with self.reg:
            if sha256 in self.looks:
                return self.looks[sha256].meta
            N = self.N
            path = adapter_dir(path)
            mp = Path(path) / N.META_FILE
            meta = json.loads(mp.read_text()) if mp.exists() else {}
            name = f"a{sha256[:12]}"
            t0 = time.time()
            with self.lock:
                from peft import PeftModel  # noqa: PLC0415
                if self.model is None:
                    self.model = PeftModel.from_pretrained(self.base_model, str(path), adapter_name=name)
                    self.model.eval()
                    if self.graphs:
                        gd = N.GraphedDecoder(self.model, N.language_model(self.model))
                        if os.environ.get("JH_VLM_GRAPH_VISION", "1") != "0":
                            N.GraphedVision(N.vision_model(self.model), gd.pool, root=self.model)
                else:
                    self.model.load_adapter(str(path), adapter_name=name)
                    self.model.eval()
            look = _AdapterLook(self, name, meta, sha256, int(px))
            self.looks[sha256] = look
            look.load_s = round(time.time() - t0, 1)
            look.warm_s = self._warm(look)
            log(f"adapter {sha256[:12]} loaded in {look.load_s} s, warmed in {look.warm_s} s "
                f"({self._graph_count()} graphs)")
            return meta

    def set_active(self, name: str) -> None:
        """Under the GPU lock: make `name` the active adapter (only when it changes: set_adapter walks every layer)."""
        if self._active != name:
            self.model.set_adapter(name)
            self._active = name

    def _graph_count(self) -> int:
        gd = getattr(self.N.language_model(self.model).forward, "__self__", None)
        return len(getattr(gd, "graphs", {}) or {})

    def _warm(self, look) -> float:
        """Capture the adapter's CUDA graphs before any lane asks (a first capture takes ~0.5-1 s): the inline questions
        one at a time and the background pair, on three blank frames, at prompt lengths across the decoder's buckets."""
        from PIL import Image  # noqa: PLC0415
        t0 = time.time()
        buf = io.BytesIO()
        Image.new("RGB", (256, 192), (90, 90, 90)).save(buf, format="JPEG", quality=self.N.JPEG_Q)
        fr = {c: buf.getvalue() for c in ("top", "wrist_l", "wrist_r")}
        qs = [q for q in ("monitor", "hand", "next", "go_on", "where", "placed") if q in self.N.K.QUESTIONS]
        sets = [[q] for q in qs] + [["where", "placed"]]
        for n in (0, 12, 24, 36, 48, 64, 80):
            word = " ".join(["step"] * n)
            ctx = {"task": "move the item to the target", "stage": word, "failure": word, "check": word}
            for s in sets:
                if time.time() - t0 > WARM_BUDGET_S:
                    return round(time.time() - t0, 1)
                with contextlib.suppress(Exception):
                    look.ask_many([(q, ctx) for q in s], fr, cams=["top", "wrist_l", "wrist_r"])
        return round(time.time() - t0, 1)

    # requests ---------------------------------------------------------------------------------------------------
    def handle(self, req: dict) -> dict:
        t_req = time.perf_counter()
        op = req.get("op")
        self.stats["requests"] += 1
        self.stats["last"] = time.time()
        if op == "ping":
            return {"ok": True, "pid": os.getpid(), "base": self.base_sha, "adapters": sorted(self.looks)}
        if op == "stats":
            return {"ok": True, "pid": os.getpid(), "stats": self.summary()}
        if op == "adapter":
            meta = self.add_adapter(str(req["adapter"]), str(req["sha256"]), int(req.get("px") or 256))
            return {"ok": True, "pid": os.getpid(), "meta": meta}
        look = self.looks.get(str(req.get("sha256")))
        if look is None:
            return {"ok": False, "kind": "apparatus", "error": f"look: adapter {str(req.get('sha256'))[:12]} not here"}
        frames = {c: base64.b64decode(v) for c, v in (req.get("frames") or {}).items()}
        if op == "label":
            self.lock.local.prio = 2
            return {"ok": True, "text": look.label(frames, req.get("ctx") or {}, cams=req.get("cams") or ("top",))}
        if op == "ask":
            prio = min(2, max(0, int(req.get("prio") or 0)))
            self.lock.local.prio = prio
            self.lock.local.last = {}
            qs = [(q, c or {}) for q, c in req.get("qs") or []]
            out = look.ask_many(qs, frames, cams=req.get("cams"))
            self.stats["asks"] += 1
            self.stats["by_prio"][prio] += 1
            st = getattr(self.lock.local, "last", None) or {}
            self.stats["gpu_ms"].append(st.get("gpu_ms"))
            self.stats["wait_ms"].append(st.get("wait_ms"))
            del self.stats["gpu_ms"][:-5000], self.stats["wait_ms"][:-5000]
            return {"ok": True, "out": out, "t": {"wait_ms": st.get("wait_ms"), "hold_ms": st.get("gpu_ms"),
                                                  "srv_ms": round((time.perf_counter() - t_req) * 1000, 2)}}
        return {"ok": False, "kind": "input", "error": f"look: unknown op {op!r}"}

    def summary(self) -> dict:
        def pct(xs, q):
            xs = sorted(x for x in xs if x is not None)
            return None if not xs else round(xs[min(len(xs) - 1, int(round(q / 100 * (len(xs) - 1))))], 2)
        s = self.stats
        mem = {}
        with contextlib.suppress(Exception):
            import torch  # noqa: PLC0415
            mem = {"allocated_mb": round(torch.cuda.memory_allocated() / 2**20), "reserved_mb":
                   round(torch.cuda.memory_reserved() / 2**20), "max_reserved_mb": round(torch.cuda.max_memory_reserved() / 2**20)}
        return {"uptime_s": round(time.time() - s["start"], 1), "load_s": self.load_s, "requests": s["requests"],
                "asks": s["asks"], "errors": s["errors"], "by_prio": s["by_prio"], "clients": s["clients"],
                "clients_total": s["clients_total"], "gpu_ms_p50": pct(s["gpu_ms"], 50), "gpu_ms_p95": pct(s["gpu_ms"], 95),
                "wait_ms_p50": pct(s["wait_ms"], 50), "wait_ms_p95": pct(s["wait_ms"], 95), "graphs": self._graph_count(),
                "adapters": {k[:12]: {"load_s": v.load_s, "warm_s": v.warm_s} for k, v in self.looks.items()},
                "gpu_mem": mem, "idle_s": round(time.time() - s["last"], 1)}


def _adapter_look_cls():
    from floor import vlmnet as N  # noqa: PLC0415

    class AdapterLook(N.Look):
        """vlmnet.Look on the shared model: makes its adapter the active one (under the shared GPU lock) and times the
        wait for the lock and the GPU work of each call. Everything else is Look's own code."""

        def __init__(self, srv: Server, name: str, meta: dict, sha256: str, px: int):
            super().__init__(srv.model, srv.proc, meta, srv.device, sha256, px)
            self.srv, self.name = srv, name
            self._lock = _Timed(srv.lock)
            self.load_s = self.warm_s = None

        def _run(self, items, tuned: bool, batch=None):
            self.srv.set_active(self.name)
            return super()._run(items, tuned, batch)

    return AdapterLook


class _Timed:
    """Look's `with self._lock`: the server's priority lock, timing the wait for it and the hold of each call (per
    thread: lock.local.last)."""

    def __init__(self, lock: _Prio):
        self.lock = lock

    def __enter__(self):
        t0 = time.perf_counter()
        self.lock.__enter__()
        loc = self.lock.local
        loc.t1 = time.perf_counter()
        loc.last = {"wait_ms": round((loc.t1 - t0) * 1000, 2)}
        return self

    def __exit__(self, *a):
        loc = self.lock.local
        loc.last["gpu_ms"] = round((time.perf_counter() - loc.t1) * 1000, 2)
        return self.lock.__exit__(*a)


def _AdapterLook(srv, name, meta, sha256, px):   # noqa: N802 - built lazily (vlmnet's Look is imported on the box only)
    return _adapter_look_cls()(srv, name, meta, sha256, px)


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%SZ', time.gmtime())}] look: {msg}", flush=True)


def serve(base_dir: str, base_sha256: str, idle_exit_s: float = IDLE_EXIT_S, device: str = "cuda", srv=None,
          path: str | None = None, ready: threading.Event | None = None) -> int:
    """The accept loop (one thread per client connection); `srv`, `path`, `ready`: tests (a fake server object)."""
    path = path or socket_path(base_sha256)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if srv is None:
        srv = Server(base_dir, base_sha256, device)
        log(f"base {base_sha256[:12]} loaded in {srv.load_s} s on {device}")
    with contextlib.suppress(FileNotFoundError):
        os.unlink(path)
    ls = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    ls.bind(path)
    os.chmod(path, 0o600)
    ls.listen(64)
    ls.settimeout(min(5.0, max(0.2, idle_exit_s / 2)))

    def client(conn: socket.socket) -> None:
        srv.stats["clients"] += 1
        srv.stats["clients_total"] += 1
        try:
            conn.settimeout(None)
            while True:
                try:
                    req = recv_msg(conn)
                except (ConnectionError, OSError, ValueError, struct.error):
                    return
                try:
                    res = srv.handle(req)
                except ValueError as e:      # a frame or question the skill cannot answer: the inline Look raises too
                    res = {"ok": False, "kind": "input", "error": f"{type(e).__name__}: {e}"[:300]}
                except Exception as e:  # noqa: BLE001 - reported to the episode, which fails the cell closed
                    srv.stats["errors"] += 1
                    res = {"ok": False, "kind": "apparatus", "error": f"{type(e).__name__}: {e}"[:300]}
                    log(f"request failed: {res['error']}")
                try:
                    send_msg(conn, res)
                except OSError:
                    return
        finally:
            srv.stats["clients"] -= 1
            srv.stats["last"] = time.time()
            with contextlib.suppress(OSError):
                conn.close()

    log(f"serving on {path}")
    if ready is not None:
        ready.set()
    try:
        while True:
            try:
                conn, _ = ls.accept()
            except socket.timeout:
                if srv.stats["clients"] <= 0 and time.time() - srv.stats["last"] > idle_exit_s:
                    log(f"idle {int(time.time() - srv.stats['last'])} s with no client: exiting")
                    return 0
                continue
            threading.Thread(target=client, args=(conn,), daemon=True).start()
    finally:
        with contextlib.suppress(OSError):
            ls.close()
        with contextlib.suppress(FileNotFoundError):
            os.unlink(path)
        pf = pid_path(base_sha256)
        with contextlib.suppress(Exception):
            if Path(pf).read_text().split()[0] == str(os.environ.get("JH_LOOK_LEADER") or ""):
                os.unlink(pf)


# ------------------------------------------------------------------------------------------------ ensure (lane.sh)
def _alive(pid: int) -> bool:
    if pid <= 1:
        return False
    try:
        os.kill(pid, 0)
        st = open(f"/proc/{pid}/stat").read()
        return st[st.rindex(")") + 2] != "Z"
    except Exception:  # noqa: BLE001
        return False


def _request(path: str, req: dict, timeout_s: float) -> dict:
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(timeout_s)
    try:
        s.connect(path)
        send_msg(s, {"proto": PROTO, **req})
        return recv_msg(s)
    finally:
        with contextlib.suppress(OSError):
            s.close()


def ping(base_sha256: str, timeout_s: float = 5.0) -> dict | None:
    try:
        r = _request(socket_path(base_sha256), {"op": "ping"}, timeout_s)
        return r if r.get("ok") else None
    except (OSError, ConnectionError, ValueError, struct.error):
        return None


def ensure(base_dir: str, base_sha256: str, adapter: str, adapter_sha256: str, px: int = 256, wait_s: float = 300.0,
           idle_exit_s: float = IDLE_EXIT_S) -> dict:
    """Start the box's server for this base unless one answers (one starter at a time: a flock), wait for it, register
    the adapter (loads it and captures its graphs). -> {"ok", "started", "pid", "wall_s", ...}."""
    import fcntl  # noqa: PLC0415
    t0 = time.time()
    os.makedirs(_home(LOOK_DIR), exist_ok=True)
    os.makedirs(_home(SERVICE_DIR), exist_ok=True)
    started = False
    with open(_home(f"{LOOK_DIR}/{_name(base_sha256)}.lock"), "a") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        r = ping(base_sha256)
        if r is None:
            pf = Path(pid_path(base_sha256))
            old = None
            with contextlib.suppress(Exception):
                old = int(pf.read_text().split()[0])
            if old and _alive(old):    # still loading (or wedged): wait for it below, never start a second copy
                pid = old
            else:
                logf = open(log_path(base_sha256), "a")
                p = subprocess.Popen(["timeout", str(SERVER_TIMEOUT_S), sys.executable, "-u", "-m", "floor.lookserve",
                                      "serve", "--base", base_dir, "--base-sha", base_sha256,
                                      "--idle-exit", str(int(idle_exit_s))],
                                     stdin=subprocess.DEVNULL, stdout=logf, stderr=subprocess.STDOUT,
                                     start_new_session=True)
                logf.close()
                pid = p.pid
                pf.write_text(f"{pid}\n")
                started = True
            while time.time() - t0 < wait_s:
                r = ping(base_sha256)
                if r is not None or not _alive(pid):
                    break
                time.sleep(1.0)
        if r is None:
            return {"ok": False, "started": started, "why": "the look server did not answer", "wall_s": round(time.time() - t0, 1)}
    try:   # outside the start lock: registering an adapter loads it and captures its graphs (the server serialises)
        a = _request(socket_path(base_sha256), {"op": "adapter", "adapter": adapter, "sha256": adapter_sha256, "px": int(px)},
                     max(30.0, wait_s - (time.time() - t0)))
    except (OSError, ConnectionError, ValueError, struct.error) as e:
        return {"ok": False, "started": started, "why": f"adapter: {type(e).__name__}: {e}", "wall_s": round(time.time() - t0, 1)}
    return {"ok": bool(a.get("ok")), "started": started, "pid": r.get("pid"), "adapters": r.get("adapters"),
            "why": a.get("error"), "wall_s": round(time.time() - t0, 1)}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m floor.lookserve")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("serve")
    s.add_argument("--base", required=True)
    s.add_argument("--base-sha", required=True)
    s.add_argument("--idle-exit", type=float, default=IDLE_EXIT_S)
    s.add_argument("--device", default="cuda")
    e = sub.add_parser("ensure")
    e.add_argument("--base", required=True)
    e.add_argument("--base-sha", required=True)
    e.add_argument("--adapter", required=True)
    e.add_argument("--adapter-sha", required=True)
    e.add_argument("--px", type=int, default=256)
    e.add_argument("--wait", type=float, default=300.0)
    e.add_argument("--idle-exit", type=float, default=IDLE_EXIT_S)
    t = sub.add_parser("stats")
    t.add_argument("--base-sha", required=True)
    a = ap.parse_args(argv)
    if a.cmd == "serve":
        import signal  # noqa: PLC0415
        os.environ["JH_LOOK_LEADER"] = str(os.getppid())   # the `timeout` that ensure started: the recorded pid
        signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))   # a stop (lanes-stop, `timeout`) still cleans up
        return serve(a.base, a.base_sha, a.idle_exit, a.device)
    if a.cmd == "ensure":
        r = ensure(a.base, a.base_sha, a.adapter, a.adapter_sha, a.px, a.wait, a.idle_exit)
        print("LOOKSERVE=" + json.dumps(r), flush=True)
        return 0 if r.get("ok") else 1
    try:
        r = _request(socket_path(a.base_sha), {"op": "stats"}, 10.0)
    except (OSError, ConnectionError, ValueError, struct.error) as e:
        r = {"ok": False, "error": str(e)}
    print(json.dumps(r))
    return 0 if r.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
