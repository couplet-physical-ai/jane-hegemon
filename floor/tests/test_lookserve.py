"""floor/lookserve.py (D76): one look server per lane box. The wire, the priority GPU lock, the client against a real
Unix socket served by the real accept loop over a fake server object (no torch): answers come back in Look's shape
with `ms` = the whole round trip; a frame / question the skill cannot answer is a ValueError (as the inline Look);
no server, a dropped connection or a server-side failure is LookUnavailable (stage/lanes.py fails those cells closed).
The client's frame preparation is pixel-exact with floor.vlmnet.prep (PIL / numpy cases skip without them)."""
from __future__ import annotations

import io
import socket
import tempfile
import threading
import time
import unittest
import unittest.mock
from pathlib import Path

from floor import lookserve as S

try:
    import numpy as np
    from PIL import Image
    HAVE_IMG = True
except Exception:  # noqa: BLE001
    HAVE_IMG = False


class FakeSrv:
    """The Server interface the accept loop uses: stats + handle(req)."""

    def __init__(self, fail: str | None = None):
        self.stats = {"clients": 0, "clients_total": 0, "last": time.time(), "errors": 0}
        self.fail = fail
        self.reqs: list = []

    def handle(self, req):
        self.reqs.append(req)
        if req["op"] == "adapter":
            return {"ok": True, "pid": 4242, "meta": {"questions": ["monitor", "where"], "cams": ["top", "wrist_l"]}}
        if req["op"] == "ask":
            if self.fail == "input":
                raise ValueError("look: the top camera is required")
            if self.fail == "cuda":
                raise RuntimeError("CUDA error: out of memory")
            return {"ok": True, "out": [{"choice": "CONTINUE", "p": 0.97, "probs": {"CONTINUE": 0.97}, "tuned": True,
                                         "ms": 30.0} for _ in req["qs"]]}
        return {"ok": False, "kind": "input", "error": "unknown op"}


class Loop(unittest.TestCase):
    def start(self, srv, idle=30.0):
        self._tmp = tempfile.TemporaryDirectory()
        self.path = str(Path(self._tmp.name) / "l.sock")
        ready = threading.Event()
        self.th = threading.Thread(target=S.serve, args=("/b", "f" * 64, idle), daemon=True,
                                   kwargs={"srv": srv, "path": self.path, "ready": ready})
        self.th.start()
        self.assertTrue(ready.wait(10))

    def tearDown(self):
        if hasattr(self, "_tmp"):
            self._tmp.cleanup()


@unittest.skipUnless(HAVE_IMG, "needs numpy + PIL")
class ClientAsk(Loop):
    def frames(self):
        rng = np.random.default_rng(0)
        return {c: rng.integers(0, 255, (480, 640, 3), dtype=np.uint8) for c in ("top", "wrist_l", "wrist_r")}

    def test_answers_in_look_shape_with_the_round_trip_time(self):
        srv = FakeSrv()
        self.start(srv)
        c = S.LookClient(self.path, "/a", "a" * 64, 256)
        self.assertEqual((c.server_pid, c.cams), (4242, ["top", "wrist_l"]))
        out = c.ask_many([("monitor", {"stage": "carry"}), ("where", {})], self.frames(), cams=["top", "wrist_l"], prio=1)
        self.assertEqual([o["choice"] for o in out], ["CONTINUE", "CONTINUE"])
        self.assertEqual(out[0]["ms_server"], 30.0)
        self.assertGreater(out[0]["ms"], 0.0)
        ask = srv.reqs[-1]
        self.assertEqual((ask["cams"], ask["prio"], ask["sha256"]), (["top", "wrist_l"], 1, "a" * 64))
        self.assertEqual(sorted(ask["frames"]), ["top", "wrist_l"])
        c.close()

    def test_input_problem_is_a_value_error_apparatus_is_unavailable(self):
        self.start(FakeSrv(fail="input"))
        c = S.LookClient(self.path, "/a", "a" * 64)
        with self.assertRaises(ValueError):
            c.ask_many([("monitor", {})], self.frames(), cams=["top"])
        self._tmp.cleanup()
        self.start(FakeSrv(fail="cuda"))
        c = S.LookClient(self.path, "/a", "a" * 64)
        with self.assertRaises(S.LookUnavailable) as e:
            c.ask_many([("monitor", {})], self.frames(), cams=["top"])
        self.assertIn("CUDA", str(e.exception))
        with self.assertRaises(ValueError):    # no top camera: refused before anything is sent, as the inline Look
            c.ask_many([("monitor", {})], {"wrist_l": self.frames()["wrist_l"]}, cams=["wrist_l"])

    def test_dropped_connection_is_unavailable(self):
        srv = FakeSrv()
        self.start(srv)
        c = S.LookClient(self.path, "/a", "a" * 64)
        c.sock.shutdown(socket.SHUT_RDWR)
        with self.assertRaises(S.LookUnavailable):
            c.ask_many([("monitor", {})], self.frames(), cams=["top"])
        with self.assertRaises(S.LookUnavailable):    # and stays so (no silent reconnect mid-shift)
            c.ask_many([("monitor", {})], self.frames(), cams=["top"])


class NoServer(unittest.TestCase):
    def test_no_server_is_unavailable_at_connect(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(S.LookUnavailable):
                S.connect({"socket": str(Path(d) / "none.sock")}, "/a", "a" * 64)

    def test_idle_server_exits(self):
        with tempfile.TemporaryDirectory() as d:
            path = str(Path(d) / "i.sock")
            srv = FakeSrv()
            srv.stats["last"] = time.time() - 10
            t0 = time.time()
            self.assertEqual(S.serve("/b", "f" * 64, 0.5, srv=srv, path=path), 0)
            self.assertLess(time.time() - t0, 5)
            self.assertFalse(Path(path).exists())


class Wire(unittest.TestCase):
    def test_round_trip(self):
        a, b = socket.socketpair()
        S.send_msg(a, {"op": "ask", "x": [1, 2], "s": "é"})
        self.assertEqual(S.recv_msg(b), {"op": "ask", "x": [1, 2], "s": "é"})
        a.close()
        with self.assertRaises(ConnectionError):
            S.recv_msg(b)

    def test_paths_per_base_and_bundle(self):
        sha = "bff7c59a" + "0" * 56
        self.assertEqual(S.bundle_tag(), "dev")                  # a checkout, not a lane bundle
        self.assertTrue(S.socket_path(sha).endswith("/jh/look/bff7c59a-dev.sock"))
        self.assertTrue(S.pid_path(sha).endswith("/.jane-hegemon/services/look-bff7c59a-dev.pid"))
        with unittest.mock.patch.object(S, "__file__", "/home/ubuntu/jh/srcs/c16c28087/floor/lookserve.py"):
            self.assertTrue(S.socket_path(sha).endswith("/jh/look/bff7c59a-c16c28087.sock"))


class Priority(unittest.TestCase):
    def test_inline_goes_before_waiting_background(self):
        lock = S._Prio()
        order: list = []
        lock.local.prio = 1
        lock.__enter__()      # a background batch holds the GPU

        def go(prio, tag):
            lock.local.prio = prio
            with lock:
                order.append(tag)
        ts = [threading.Thread(target=go, args=(1, "bg")), threading.Thread(target=go, args=(2, "label"))]
        for t in ts:
            t.start()
        time.sleep(0.2)
        t0 = threading.Thread(target=go, args=(0, "inline"))
        t0.start()
        time.sleep(0.2)
        lock.__exit__(None, None, None)
        for t in (*ts, t0):
            t.join(5)
        self.assertEqual(order, ["inline", "bg", "label"])


@unittest.skipUnless(HAVE_IMG, "needs numpy + PIL")
class PrepExact(unittest.TestCase):
    def test_prep_jpeg_then_prep_is_vlmnet_prep(self):
        from floor import vlmnet as N
        rng = np.random.default_rng(1)
        arr = rng.integers(0, 255, (480, 640, 3), dtype=np.uint8)
        small = io.BytesIO()
        Image.fromarray(arr[:192, :256]).save(small, format="JPEG", quality=88)
        big = io.BytesIO()
        Image.fromarray(arr).save(big, format="PNG")
        for fr in (arr, Image.fromarray(arr), small.getvalue(), big.getvalue(), arr[:100, :120]):
            want = np.asarray(N.prep(fr, 256))
            got = np.asarray(N.prep(S.prep_jpeg(fr, 256), 256))
            self.assertEqual(want.shape, got.shape)
            self.assertTrue((want == got).all())
        self.assertEqual(S.prep_jpeg(small.getvalue(), 256), small.getvalue())   # a logged frame goes as it is


def tearDownModule():   # noqa: N802 - the hook's own test checks floor.vlm imports without floor.vlmnet (same process)
    import sys
    sys.modules.pop("floor.vlmnet", None)


if __name__ == "__main__":
    unittest.main()
