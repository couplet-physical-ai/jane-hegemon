"""Seeded world-side faults for one cell (scenario + seed): the L2 path to Jev and the supervisor's sensing channel.

Every draw comes from sha256(f"{scenario}|{cell_seed}") plus a per-stream salt, so both arms of a paired comparison
see the identical world, whatever each arm does:

- latency: keyed on (cell, question kind, call index within that kind). The i-th decide in arm A and the i-th decide
  in arm B wait the same drawn latency.
- outage / 429 windows: defined over policy time (sim seconds since the policy clock started), a Poisson process per
  stream. Whether a call falls inside a window depends only on when it is made, never on how many calls came before.
- sensing (hard profile): per camera / per arm, keyed on the 30 Hz frame index of policy time.

Compiled profile schema (stage/variants/reg.toml, hard.toml):

    {"l2": {"latency_ms": {"p50": 120, "p95": 210, "floor": 96, "tail_p": 0.0, "tail_ms": [400, 1500]},
            "outage": {"rate_per_min": 0.0, "dur_s": [0.8, 1.2]},
            "r429": {"rate_per_min": 0.0, "burst": [1, 3]}},
     "sense": {"jpeg_q": None, "blur_px": None, "freeze_p_per_s": 0.0, "freeze_s": [0.5, 1.5],
               "grip_noise_mm": 0.0, "grip_bias_mm": 0.0, "effort_noise": 0.0}}

Semantics (decisions recorded in floor/README.md):
- latency = floor + lognormal(mu, sigma) fitted so the median is p50 and the 95th percentile is p95; with
  probability tail_p it is uniform in tail_ms instead.
- outage window: the real call is skipped; the caller gets the client's own timeout result (ok False, a timeout
  error, latency = the client's timeout), exactly the fail-open path a hung connection takes.
- 429 burst: `burst` is the window length in seconds; the real call is skipped and a fast error comes back after
  `floor` ms (a gateway rejection, no model time).
- sensing: jpeg_q / blur_px are a number or a [lo, hi] range drawn per frame; frozen frames repeat the frame captured
  at the window's start; gripper opening gets a per-arm bias (sign drawn per cell) plus gaussian noise per frame;
  effort gets additive gaussian noise in the reading's own units.

World-side perturbations only: nothing here bounds, clamps or limits anything (no limits in robot or sim code).

Stdlib only at import time (CI has no numpy); the frame path imports numpy and PIL lazily.
"""
from __future__ import annotations

import hashlib
import json
import math
import struct
import threading
from statistics import NormalDist

FPS = 30.0
Z95 = NormalDist().inv_cdf(0.95)

DEFAULT_L2 = {"latency_ms": {"p50": 120.0, "p95": 210.0, "floor": 96.0, "tail_p": 0.0, "tail_ms": [400.0, 1500.0]},
              "outage": {"rate_per_min": 0.0, "dur_s": [0.8, 1.2]},
              "r429": {"rate_per_min": 0.0, "burst": [1.0, 3.0]}}
DEFAULT_SENSE = {"jpeg_q": None, "blur_px": None, "freeze_p_per_s": 0.0, "freeze_s": [0.5, 1.5],
                 "grip_noise_mm": 0.0, "grip_bias_mm": 0.0, "effort_noise": 0.0}


def _merge(base: dict, over: dict | None) -> dict:
    out = {k: (dict(v) if isinstance(v, dict) else v) for k, v in base.items()}
    for k, v in (over or {}).items():
        out[k] = _merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def _range(v) -> tuple[float, float] | None:
    """A number or [lo, hi] -> (lo, hi); None / [] -> None."""
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v), float(v)
    v = list(v)
    if not v:
        return None
    return float(v[0]), float(v[-1])


class Faults:
    """All seeded draws for one cell. `spec` = the compiled profile (keys above); missing keys take the defaults,
    `{}` or None = no faults at all (latency passes through untouched)."""

    def __init__(self, scenario: str, cell_seed, spec: dict | None):
        self.scenario, self.cell_seed = str(scenario or ""), cell_seed
        spec = spec or {}
        self.l2_on = bool(spec.get("l2"))
        self.sense_on = bool(spec.get("sense"))
        self.l2 = _merge(DEFAULT_L2, spec.get("l2"))
        self.sense = _merge(DEFAULT_SENSE, spec.get("sense"))
        self._root = hashlib.sha256(f"{self.scenario}|{self.cell_seed}".encode()).digest()
        self.digest = hashlib.sha256(json.dumps({"l2": self.l2 if self.l2_on else None,
                                                 "sense": self.sense if self.sense_on else None},
                                                sort_keys=True).encode()).hexdigest()[:16]
        lat = self.l2["latency_ms"]
        self.floor_ms = float(lat.get("floor") or 0.0)
        p50, p95 = float(lat["p50"]), float(lat["p95"])
        if p50 > self.floor_ms:
            self.mu = math.log(p50 - self.floor_ms)
            self.sigma = math.log((p95 - self.floor_ms) / (p50 - self.floor_ms)) / Z95 if p95 > p50 else 0.0
        else:
            self.mu, self.sigma = None, 0.0
        self._windows: dict[str, tuple[list, list]] = {}   # stream -> (windows [(t0, t1)], [next arrival, n])
        self._lock = threading.Lock()
        self.stats = {"latency": 0, "outage": 0, "r429": 0}          # injected on Jev calls
        self.real = {"errors": 0, "r429": 0}                         # real failures of the real call (reported)
        self.sense_stats = {"jpeg": 0, "blur": 0, "freeze": 0, "grip": 0, "effort": 0}

    # ---------------------------------------------------------------------------------------- the RNG
    def u(self, *salt) -> float:
        """A uniform in (0, 1), a pure function of (cell, salt): sha256(root | salt), 64 bits, never exactly 0 or 1."""
        h = hashlib.sha256(self._root + b"|" + "|".join(str(s) for s in salt).encode()).digest()
        return (struct.unpack(">Q", h[:8])[0] + 0.5) / 2.0 ** 64

    def z(self, *salt) -> float:
        return NormalDist().inv_cdf(self.u(*salt))

    # ---------------------------------------------------------------------------------------- L2 latency
    def latency_ms(self, kind: str, i: int) -> float:
        """The wall latency of the i-th `kind` call (monitor / decide / accept / hold) of this cell, in ms."""
        lat = self.l2["latency_ms"]
        tail_p = float(lat.get("tail_p") or 0.0)
        if tail_p > 0 and self.u("lat", kind, i, "tail") < tail_p:
            lo, hi = _range(lat.get("tail_ms")) or (self.floor_ms, self.floor_ms)
            return lo + (hi - lo) * self.u("lat", kind, i, "tail_ms")
        if self.mu is None:
            return float(lat["p50"])
        return self.floor_ms + math.exp(self.mu + self.sigma * self.z("lat", kind, i))

    # ---------------------------------------------------------------------------------------- windows over sim time
    def window(self, name: str, rate_per_s: float, dur, t: float):
        """-> (k, t0, t1) of the window containing policy time t, or None. Windows come from a Poisson process
        (rate_per_s) with uniform durations in `dur`, generated lazily and identically for every arm."""
        if rate_per_s <= 0 or t is None:
            return None
        lo, hi = _range(dur) or (0.0, 0.0)
        with self._lock:
            wins, st = self._windows.setdefault(name, ([], [0.0, 0]))
            while st[0] <= t:  # extend until the next arrival lies beyond t
                k = st[1]
                gap = -math.log(1.0 - self.u(name, k, "gap")) / rate_per_s
                t0 = st[0] + gap
                wins.append((t0, t0 + lo + (hi - lo) * self.u(name, k, "dur")))
                st[0], st[1] = t0, k + 1
            for k, (t0, t1) in enumerate(wins):
                if t0 <= t < t1:
                    return k, t0, t1
        return None

    def windows_until(self, name: str, rate_per_s: float, dur, t_end: float) -> list:
        self.window(name, rate_per_s, dur, t_end)
        with self._lock:
            return [(round(a, 3), round(b, 3)) for a, b in self._windows.get(name, ([], None))[0] if a < t_end]

    def outage(self, t: float):
        o = self.l2["outage"]
        return self.window("outage", float(o.get("rate_per_min") or 0.0) / 60.0, o.get("dur_s"), t) if self.l2_on else None

    def r429(self, t: float):
        r = self.l2["r429"]
        return self.window("r429", float(r.get("rate_per_min") or 0.0) / 60.0, r.get("burst"), t) if self.l2_on else None

    def freeze(self, cam: str, t: float):
        s = self.sense
        return self.window(f"freeze:{cam}", float(s.get("freeze_p_per_s") or 0.0), s.get("freeze_s"), t) \
            if self.sense_on else None

    # ---------------------------------------------------------------------------------------- one Jev call
    def plan(self, kind: str, i: int, t: float, timeout_ms: float) -> dict:
        """What happens to the i-th `kind` call made at policy time t: {"do": "call" | "outage" | "r429",
        "latency_ms": the wall latency the robot waits}."""
        if not self.l2_on:
            return {"do": "call", "latency_ms": None}
        if self.outage(t) is not None:
            return {"do": "outage", "latency_ms": float(timeout_ms)}
        if self.r429(t) is not None:
            return {"do": "r429", "latency_ms": self.floor_ms}
        return {"do": "call", "latency_ms": self.latency_ms(kind, i)}

    def run(self, kind: str, i: int, t: float, timeout_ms: float, call) -> dict:
        """Execute one Jev call under the plan. `call()` -> the real client result (never raises)."""
        p = self.plan(kind, i, t, timeout_ms)
        if p["do"] == "outage":
            with self._lock:
                self.stats["outage"] += 1
            return {"ok": False, "error": "TimeoutError: timed out", "latency_ms": p["latency_ms"], "injected": "outage"}
        if p["do"] == "r429":
            with self._lock:
                self.stats["r429"] += 1
            return {"ok": False, "error": "http_429: rate limited", "latency_ms": p["latency_ms"], "injected": "r429"}
        res = dict(call() or {})
        if p["latency_ms"] is not None and res.get("ok"):
            # latency-faithful to the drawn world: the robot waits the drawn latency, not this box's network
            res["latency_ms_wall"] = res.get("latency_ms")
            res["latency_ms"] = p["latency_ms"]
            with self._lock:
                self.stats["latency"] += 1
        elif not res.get("ok"):
            res["real_error"] = True  # a real failure (reported, latency kept as measured)
            with self._lock:
                self.real["errors"] += 1
                self.real["r429"] += "429" in str(res.get("error") or "")
        return res

    # ---------------------------------------------------------------------------------------- sensing
    def frame(self, cam: str, rgb, t: float):
        """Blur + JPEG re-encode one HxWxC uint8 frame (C >= 3; extra channels pass through). Freeze is the caller's
        (it needs the frame at the window's start)."""
        if not self.sense_on:
            return rgb
        blur, q = _range(self.sense.get("blur_px")), _range(self.sense.get("jpeg_q"))
        if blur is None and q is None:
            return rgb
        import io

        import numpy as np
        from PIL import Image, ImageFilter

        fi = int(math.floor(t * FPS + 1e-6))
        a = np.asarray(rgb)
        im = Image.fromarray(np.ascontiguousarray(a[..., :3]).astype(np.uint8))
        if blur is not None:
            r = blur[0] + (blur[1] - blur[0]) * self.u("blur", cam, fi)
            if r > 0:
                im = im.filter(ImageFilter.GaussianBlur(radius=r))
                self.sense_stats["blur"] += 1
        if q is not None:
            qq = int(round(q[0] + (q[1] - q[0]) * self.u("jpeg", cam, fi)))
            b = io.BytesIO()
            im.save(b, "JPEG", quality=qq)
            b.seek(0)
            im = Image.open(b)
            im.load()
            self.sense_stats["jpeg"] += 1
        out = np.asarray(im.convert("RGB"), dtype=np.uint8)
        if a.ndim == 3 and a.shape[-1] > 3:
            out = np.concatenate([out, a[..., 3:].astype(np.uint8)], axis=-1)
        return out

    def sensors(self, s: dict, t: float) -> dict:
        """Gripper opening: per-arm bias (sign drawn per cell) + noise per frame; effort: additive noise per frame."""
        if not self.sense_on:
            return s
        gn, gb = float(self.sense.get("grip_noise_mm") or 0.0), float(self.sense.get("grip_bias_mm") or 0.0)
        en = float(self.sense.get("effort_noise") or 0.0)
        if not (gn or gb or en):
            return s
        fi = int(math.floor(t * FPS + 1e-6))
        out = dict(s)
        for side in ("left", "right"):
            k = f"{side}_gripper_opening_mm"
            if (gn or gb) and isinstance(out.get(k), (int, float)) and not isinstance(out.get(k), bool):
                sign = 1.0 if self.u("grip_bias_sign", side) < 0.5 else -1.0
                out[k] = round(float(out[k]) + sign * gb + gn * self.z("grip", side, fi), 1)
                self.sense_stats["grip"] += 1
            k = f"{side}_gripper_effort"
            if en and isinstance(out.get(k), (int, float)) and not isinstance(out.get(k), bool):
                out[k] = round(float(out[k]) + en * self.z("effort", side, fi), 2)
                self.sense_stats["effort"] += 1
        return out


def kind_of(questions: dict) -> str:
    """The Jev question kind from its question keys (supervisor.py: MONITOR_Q / DECIDE_Q / accept_q / hold)."""
    q = set(questions or ())
    if "next" in q:
        return "decide"
    if "go_on" in q:
        return "accept"
    if "action" in q:
        return "monitor"
    return "hold"


class FaultyJev:
    """Wraps a Jev client (`ask(state, questions, assets) -> result`, never raises) with the cell's L2 faults.
    `clock()` -> policy time in sim seconds at the call."""

    def __init__(self, inner, faults: Faults, clock):
        self.inner, self.faults, self.clock = inner, faults, clock
        self.n: dict[str, int] = {}
        self._lock = threading.Lock()

    def __getattr__(self, k):  # model, timeout_s, calls, errors, configured ... of the real client
        return getattr(self.inner, k)

    def timeout_ms(self) -> float:
        return 1000.0 * float(getattr(self.inner, "timeout_s", 4.0) or 4.0)

    def next_index(self, kind: str) -> int:
        with self._lock:
            i = self.n.get(kind, 0)
            self.n[kind] = i + 1
        return i

    def ask(self, state: dict, questions: dict, assets: dict | None = None) -> dict:
        kind = kind_of(questions)
        i = self.next_index(kind)
        return self.faults.run(kind, i, self.clock(), self.timeout_ms(),
                               lambda: self.inner.ask(state, questions, assets))


class FaultyAsyncJev:
    """The monitor's async client (learning.vla.jev.client.AsyncJev interface: submit / busy / poll / wait). The fault
    plan is fixed at submit time (sim clock, main thread); a skipped call never starts a request or a thread."""

    def __init__(self, fj: FaultyJev):
        self.fj = fj
        self._lock = threading.Lock()
        self._busy = False
        self._done: list = []

    def busy(self) -> bool:
        return self._busy

    def submit(self, tag: dict, state: dict, questions: dict, assets: dict | None = None) -> bool:
        with self._lock:
            if self._busy:
                return False
            self._busy = True
        kind = kind_of(questions)
        i = self.fj.next_index(kind)
        t = self.fj.clock()
        p = self.fj.faults.plan(kind, i, t, self.fj.timeout_ms())
        if p["do"] != "call":
            res = self.fj.faults.run(kind, i, t, self.fj.timeout_ms(), lambda: {})
            with self._lock:
                self._done.append((tag, res))
                self._busy = False
            return True

        def work():
            try:
                res = self.fj.faults.run(kind, i, t, self.fj.timeout_ms(),
                                         lambda: self.fj.inner.ask(state, questions, assets))
            except Exception as e:  # noqa: BLE001 - fail open like the client
                res = {"ok": False, "error": f"{type(e).__name__}: {str(e)[:200]}", "latency_ms": 0.0}
            with self._lock:
                self._done.append((tag, res))
                self._busy = False

        threading.Thread(target=work, daemon=True).start()
        return True

    def poll(self) -> list:
        with self._lock:
            out, self._done = self._done, []
        return out

    def wait(self, timeout_s: float) -> None:
        import time

        t_end = time.monotonic() + timeout_s
        while self._busy and time.monotonic() < t_end:
            time.sleep(0.01)
