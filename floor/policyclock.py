"""floor.policyclock: the live policy clock of one hooked episode (exam key `episode_wall`, L12 boundary;
stage/wallcap.py "Live policy clock").

    "hooks": [..., "floor.policyclock:make_hook"]      (stage/wallcap.py spec_keys, only under episode_wall)

Why: the supervisor's call list (learning/vla/jev/supervisor.py `self.calls`: every Jev monitor / decide / accept /
hold, every L1 library answer, every Jane realtime record floor/hook.py adds) reaches disk only when the policy ends
(after_policy -> _save -> jev_calls.jsonl). An episode cut by its wall cap during the policy therefore left no record of
its policy time, and tasks/kit/wallbatch.py could not split the cut (UNATTRIBUTED, retried). This hook writes that time
AS IT HAPPENS to `policy_clock.jsonl` in the episode dir (spec["out"]), one JSON line per event, flushed per line:

- one line per record appended to the call list of every supervisor in the episode (any hook object holding a list
  `calls`; generic: the list is swapped for a list subclass whose append also writes the line, so every kind and every
  writer is covered, never per task): {t_wall, t_sim, kind, src, latency_ms} (+ ok, and `injected` /
  `latency_ms_wall` when the record has them: the accounting's classes). t_wall = monotonic s since this hook was made
  (the episode's start, within its imports), t_sim = the record's t_apply (else the last frame's sim time). A record
  the lab completes right after appending it (crystal.py `self.calls[-1].update(src=...)` on the Jev path) is written at
  the next clock event in the main thread (the next append, the next frame, the policy's end): the same frame, its
  src known; the heartbeat thread writes it only once it has a src or has waited 5 s;
- a heartbeat {t_wall, t_sim, kind "heartbeat"} every HEARTBEAT_S (30 s) of wall from a daemon thread, until the
  process ends, so a cut shows where the sim was and that the clock was alive;
- "start" (t_epoch: the wall clock at t_wall 0, so a reader can place a cut on this clock), "policy_start",
  "policy_end".
The planner's time is NOT written here: its `plan_ms` lines are in episode.log, which the lab writes live (the
accounting reads them there). Nothing is read back; nothing changes for the robot, the sim, the call list's contents or
jev_calls.jsonl. Fail open: a clock that cannot write stops writing (one warning) and the episode runs on. Stdlib only.
"""
from __future__ import annotations

import atexit
import json
import logging
import threading
import time
from pathlib import Path

CLOCK_FILE = "policy_clock.jsonl"   # = stage/wallcap.py CLOCK_FILE = tasks/kit/wallbatch.py CLOCK_FILE
HEARTBEAT_S = 30.0                  # = stage/wallcap.py HEARTBEAT_S
PENDING_MAX_S = 5.0                 # a record still without a src is written by the heartbeat after this long
log = logging.getLogger("jane.floor")


def make_hook(spec: dict):
    return PolicyClock(spec)


def _num(v, nd: int):
    try:
        return round(float(v), nd)
    except (TypeError, ValueError):
        return None


class ClockCalls(list):
    """The supervisor's call list, unchanged as a list (same records, same order, the same objects), whose append also
    puts the record on the clock."""

    def __init__(self, items, clock: "PolicyClock"):
        super().__init__(items)
        self._clock = clock

    def append(self, rec) -> None:
        super().append(rec)
        self._clock.on_call(rec)

    def extend(self, recs) -> None:
        for r in recs:
            self.append(r)


class PolicyClock:
    name = "policy_clock"

    def __init__(self, spec: dict, heartbeat_s: float = HEARTBEAT_S, clock=time.monotonic):
        self.path = Path(spec.get("out") or ".") / CLOCK_FILE
        self.heartbeat_s = float(heartbeat_s)
        self._now = clock
        self._t0 = clock()
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._f = None
        self._dead = False
        self.t_sim = None
        self._pending = None            # (record, t_wall at its append) of a record still without a src
        self.n = {"call": 0, "heartbeat": 0, "lines": 0}
        self.bytes = 0
        self.cost_us: list[float] = []  # main-thread cost of each call line (append -> line flushed)
        self.supervisors = 0
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self._f = open(self.path, "a", encoding="utf-8")   # noqa: SIM115 - one handle for the episode's life
        except OSError as e:
            self._fail(e)
        self._write({"t_wall": 0.0, "t_sim": None, "kind": "start", "t_epoch": round(time.time(), 3),
                     "heartbeat_s": self.heartbeat_s})
        self._thread = None
        if self._f is not None and self.heartbeat_s > 0:
            self._thread = threading.Thread(target=self._beat_loop, name="policy-clock", daemon=True)
            self._thread.start()
            atexit.register(self.close)

    # ------------------------------------------------------------------ writing
    def _fail(self, e) -> None:
        if not self._dead:
            self._dead = True
            log.warning("policy clock off (%s): %r", self.path, e)

    def t_wall(self) -> float:
        return round(self._now() - self._t0, 3)

    def _write(self, obj: dict) -> None:
        if self._dead or self._f is None:
            return
        line = json.dumps(obj, separators=(",", ":"), default=str) + "\n"
        try:
            with self._lock:
                self._f.write(line)
                self._f.flush()
                self.bytes += len(line)
                self.n["lines"] += 1
        except (OSError, ValueError) as e:   # ValueError: written after close
            self._fail(e)

    def _line(self, rec: dict, t_wall: float) -> dict:
        out = {"t_wall": t_wall, "t_sim": _num(rec.get("t_apply"), 3) if rec.get("t_apply") is not None else self.t_sim,
               "kind": rec.get("kind"), "src": rec.get("src"), "latency_ms": _num(rec.get("latency_ms"), 2)}
        if "ok" in rec:
            out["ok"] = rec.get("ok")
        for k in ("injected", "latency_ms_wall", "in_flight"):
            if rec.get(k) is not None:
                out[k] = rec[k]
        return out

    def _flush_pending(self, force: bool = True) -> None:
        p = self._pending
        if p is None or not isinstance(p[0], dict):
            self._pending = None
            return
        if not force and p[0].get("src") is None and self.t_wall() - p[1] < PENDING_MAX_S:
            return
        self._pending = None
        self._write(self._line(p[0], p[1]))
        self.n["call"] += 1

    # ------------------------------------------------------------------ the call list
    def on_call(self, rec) -> None:
        t = time.perf_counter()
        self._flush_pending()
        if isinstance(rec, dict):
            if rec.get("src") is None:
                self._pending = (rec, self.t_wall())
            else:
                self._write(self._line(rec, self.t_wall()))
                self.n["call"] += 1
        self.cost_us.append(1e6 * (time.perf_counter() - t))

    def attach(self, hooks) -> int:
        """Swap the call list of every supervisor among `hooks` (any object but this one holding a list `calls`)."""
        n = 0
        for h in hooks or ():
            if h is self:
                continue
            c = getattr(h, "calls", None)
            if isinstance(c, list) and not isinstance(c, ClockCalls):
                try:
                    h.calls = ClockCalls([], self)
                    for r in c:          # calls made before the swap (none in a lab episode): on the clock as well
                        h.calls.append(r)
                    n += 1
                except Exception as e:  # noqa: BLE001 - a supervisor that will not take it keeps its list
                    log.warning("policy clock: %s keeps its call list: %r", type(h).__name__, e)
        self.supervisors += n
        return n

    # ------------------------------------------------------------------ heartbeat
    def _beat_loop(self) -> None:
        while not self._stop.wait(self.heartbeat_s):
            self.beat()

    def beat(self) -> None:
        self._flush_pending(force=False)
        self._write({"t_wall": self.t_wall(), "t_sim": self.t_sim, "kind": "heartbeat"})
        self.n["heartbeat"] += 1

    def close(self) -> None:
        self._stop.set()
        t = self._thread
        if t is not None and t.is_alive() and t is not threading.current_thread():
            t.join(timeout=2.0)
        with self._lock:
            if self._f is not None:
                try:
                    self._f.close()
                except OSError:
                    pass
            self._dead = True

    # ------------------------------------------------------------------ hook interface (learning/eval/episode.py)
    def on_start(self, ctx, bench, stask) -> None:
        self.attach(getattr(ctx, "hooks", None))

    def before_policy(self, ctx, ex, stask) -> dict:
        self.t_sim = _num(getattr(ex, "t", None), 3)
        self._flush_pending()
        self._write({"t_wall": self.t_wall(), "t_sim": self.t_sim, "kind": "policy_start"})
        return {}

    def on_frame(self, ctx, ex, t):
        self.t_sim = _num(t, 3)
        if self._pending is not None:
            self._flush_pending()
        return None

    def after_policy(self, ctx, ex, stask) -> dict:
        self.t_sim = _num(getattr(ex, "t", None), 3)
        self._flush_pending()
        self._write({"t_wall": self.t_wall(), "t_sim": self.t_sim, "kind": "policy_end"})
        c = sorted(self.cost_us)
        return {"file": CLOCK_FILE, "supervisors": self.supervisors, "calls": self.n["call"],
                "heartbeats": self.n["heartbeat"], "lines": self.n["lines"], "bytes": self.bytes,
                "call_line_us_p50": round(c[len(c) // 2], 1) if c else None,
                "call_line_us_max": round(c[-1], 1) if c else None, "off": self._dead}
