"""floor/touch.py: the wrist force reading and the force moves for the library's code (Era 2, exam key `era: 2`;
D99 "force sensing"). Docs: docs/concepts/touch.md (the API the library sees).

An extra episode hook (`floor.touch:make_hook`, appended to the cell's hooks by stage/touchspec.py when the exam has
`era >= 2`). It does not replace or subclass the floor hook (floor/hook.py, escalation.py, liberrors.py, vla.py, vlm.py
are untouched): at `before_policy` it finds the supervisor among the episode's hooks and

- gives it `sup.touch` (:class:`Touch`), which the library's recovery code (`run(sup, ex)`) calls;
- adds the wrist reading to every sensor reading the supervisor takes (`sup._sensors()`, the same dict Jev, Jane and
  the library see): per arm `<arm>_wrist_force_n` [x, y, z] (N, bench frame: the external push on the hand, with the
  hand's own load taken off at the start of the shift) and `<arm>_wrist_torque_nm` [x, y, z] (N*m, hand frame).

The reading and the moves are the lab's: robots/lab_autonomy/wrist_sense.py (the server's measurement, `wrist.read`)
and robots/lab_autonomy/force_moves.py (the controls layer: every threshold lives there). A lab tree without them
(a lab_commit before the force work) or a server without the op: nothing is added, `sup.touch.ready` is False and
every move answers {"ok": false, "reason": "no wrist reading"}; the cell runs as before. Results in
hook_results["touch"]: calls per move, reads, errors, ready (+ the sensor's faults on hard cells).

Hard cells of an exam with `sense_touch` (stage/touchspec.py puts the profile's table on the spec as `touch.faults`):
floor/touchfaults.py installs the faulty sensor on the executor first, so the reading and every move read it.

With the exam key `touch_record` (lineage 12+, the force bet's part 1; stage/touchspec.py puts `touch.record` on the
spec; without it nothing below runs and the hook behaves exactly as before):
- every force move, the routine's own and the library's (the three moves of lab_autonomy.force_moves, wrapped at
  before_policy and restored at after_policy; measurement only, the move runs unchanged), is recorded frame by frame
  (the force VECTOR on the hand: the lab's trace carries only the component along the move) and gets a `physics` block
  (floor/touchphysics.py: contact made/lost, push along and across, grip ratio, stiffness, gave-way events, load
  change, each with its uncertainty) in its StepResult info, so the library's answer carries it; one line per move in
  episode.log (logger floor.touchlog), which the night's shift log shows as `touch <move> {...}`;
- the wrist is read once every frame (both arms in one request; every other read in the same frame is served the same
  frame's reading, so a reader that read every frame before sees the same values; a sparse reader, e.g. a decision's
  sensors, now gets the last frame's mean instead of the mean since its previous read), and each step of the routine
  (a span of the routine's caption) gets one line at its end (logger floor.wristlog; shift log `wrist push {...}`):
  each wrist's push at the step's end and its peak during the step (N, bench frame; a 3-reading median; a hand under
  1 N throughout is left out);
- `sup.touch.last[arm]` keeps the latest move per arm (move, finished, physics, end time) for Jane's realtime calls
  (floor/hook.py adds it to their sensors as `<arm>_last_touch`).
"""
from __future__ import annotations

import logging
import math
import time

from floor import touchphysics as TP

log = logging.getLogger("floor.touch")
movelog = logging.getLogger("floor.touchlog")     # one line per force move (veil/logs.py: shift log `touch`)
steplog = logging.getLogger("floor.wristlog")     # one line per routine step (veil/logs.py: shift log `wrist`)

ARMS = ("left", "right")
OPS = ("wrist_force", "move_until_contact", "press_and_slide", "spiral_search", "zero_wrist")
MOVES = {"guarded_move": "move_until_contact", "force_hold_move": "press_and_slide", "spiral_search": "spiral_search"}
_MISSING = object()


def make_hook(spec: dict):
    return TouchHook(spec)


def _plain(v):
    try:
        import numpy as np  # noqa: PLC0415
        if isinstance(v, np.ndarray):
            return [_plain(x) for x in v.tolist()]
        if isinstance(v, np.generic):
            return v.item()
    except ImportError:
        pass
    if isinstance(v, float):
        return round(v, 5) if math.isfinite(v) else None
    if isinstance(v, (list, tuple)):
        return [_plain(x) for x in v]
    if isinstance(v, dict):
        return {str(k): _plain(x) for k, x in v.items()}
    return v


def _arm(a) -> str:
    a = str(a).lower()
    if a in ("l", "left"):
        return "left"
    if a in ("r", "right"):
        return "right"
    raise ValueError(f"no arm {a!r} (left or right)")


# ------------------------------------------------------------------------------------------------ recording (touch_record)
def _n1(x) -> float:
    x = round(float(x), 1)
    return 0.0 if x == 0 else x


def _v1(v) -> list[float]:
    return [_n1(x) for x in TP.vec(v)]


def _stamp(rd):
    t = getattr(rd, "t", None)
    try:
        return None if t is None else float(t)
    except (TypeError, ValueError):
        return None


def _world(rd) -> list[float]:
    fw = getattr(rd, "force_world", None)
    if fw is not None:
        return TP.vec(fw)
    R, f = getattr(rd, "R", None), TP.vec(rd.force)
    if R is None:
        return f
    rows = [TP.vec(r) for r in list(R)[:3]]
    return [sum(a * b for a, b in zip(row, f)) for row in rows]


class _Reads:
    """The wrist reads one call takes on its arm: shadows the sensor instance's `read` and `contact_of` for the call's
    duration (restored after; measurement only, values pass through unchanged). raw = (time, reading's own time stamp,
    carried weight N, tick spread N) per read; ctl = (time, stamp, push vector) per read a move decided on."""

    def __init__(self, touch: "Touch", ex, sensor, side: str):
        self.touch, self.ex, self.sensor, self.side = touch, ex, sensor, side
        self.raw: list[tuple] = []
        self.ctl: list[tuple] = []
        self._saved: dict = {}

    def _t(self) -> float:
        return float(getattr(self.ex, "t", 0.0) or 0.0)

    def __enter__(self):
        s = self.sensor
        self._saved = {k: s.__dict__.get(k, _MISSING) for k in ("read", "contact_of")}
        read0, contact0 = s.read, s.contact_of

        def read(side, *a, **kw):
            rd = read0(side, *a, **kw)
            if side == self.side:
                try:
                    sd = getattr(rd, "force_std", None)
                    sp = math.sqrt(sum(x * x for x in TP.vec(sd))) if sd is not None else 0.0
                    self.raw.append((self._t(), _stamp(rd), TP.carried(_world(rd)), sp))
                except Exception:  # noqa: BLE001 - recording never changes the move
                    pass
            return rd

        def contact_of(side, rd):
            c = contact0(side, rd)
            if side == self.side:
                try:
                    v, t = TP.vec(c), self._t()
                    if not self.ctl or self.ctl[-1][0] != t:   # one per frame: another reader's read in the same
                        self.ctl.append((t, _stamp(rd), v))      # frame (the monitor's sensors) is the same reading
                        self.touch.steps_feed(t, side, v)
                except Exception:  # noqa: BLE001
                    pass
            return c

        s.read, s.contact_of = read, contact_of
        return self

    def __exit__(self, *exc):
        s = self.sensor
        for k, v in self._saved.items():
            if v is _MISSING:
                s.__dict__.pop(k, None)
            else:
                setattr(s, k, v)
        return False


def _bind(fn, args: tuple, kw: dict) -> dict:
    """The call's arguments by name, defaults filled in (the lab's signature)."""
    import inspect  # noqa: PLC0415
    try:
        b = inspect.signature(fn).bind(*args, **kw)
        b.apply_defaults()
        return dict(b.arguments)
    except (TypeError, ValueError):
        return dict(kw)


def move_frames(name: str, a: dict, info: dict, ctl: list) -> tuple[list[dict], list | None]:
    """The estimator's frames of one move: the recorded push vectors joined (by time, else by order) with the lab's own
    trace rows (guarded: [t, travel, f]; hold / spiral: the approach's guarded rows, then [t, x, y, z, f] with the
    measured hand position), and the direction the hand pressed in."""
    if name == "guarded_move":
        press = a.get("direction")
        rows = [("a", r) for r in (info.get("trace") or [])]
    else:
        press = [-x for x in TP.vec(a.get("normal"))] if name == "force_hold_move" else a.get("axis")
        rows = ([("a", r) for r in ((info.get("approach") or {}).get("trace") or [])]
                + [("m", r) for r in (info.get("trace") or [])])
    if press is None:
        return [], None
    pu = TP.unit(press)
    if len(rows) == len(ctl):
        pairs = list(zip(ctl, rows))
    else:
        by_t = {round(float(r[0]), 4): (k, r) for k, r in rows}
        pairs = [(c, by_t[round(c[0], 4)]) for c in ctl if round(c[0], 4) in by_t]
    main = [r for _, (k, r) in pairs if k == "m"]
    P0 = TP.vec(main[0][1:4]) if main else None
    tdir, L = None, 0.0
    if name == "force_hold_move":
        n = TP.unit(a.get("normal")) or [0.0, 0.0, 1.0]
        v = TP.vec(a["stroke"] if a.get("stroke") is not None else [0, 0, 0])   # numpy arrays: never `or`
        vn = sum(x * y for x, y in zip(v, n))
        v = [x - vn * y for x, y in zip(v, n)]
        L = math.sqrt(sum(x * x for x in v))
        tdir = [x / L for x in v] if L > 1e-9 else None
    tm0, tm1 = (float(main[0][0]), float(main[-1][0])) if main else (0.0, 0.0)
    max_travel = float(a["max_travel"]) if a.get("max_travel") is not None else 0.0
    max_radius = float(a["max_radius"]) if a.get("max_radius") is not None else 0.0
    frames, prev_stamp, prev_t, a_end, path, lastP = [], None, None, 0.0, 0.0, None
    for (t, stamp, f), (k, r) in pairs:
        fr = {"t": t, "f": f, "stale": stamp is not None and stamp == prev_stamp and prev_t is not None and t > prev_t}
        prev_stamp, prev_t = stamp, t
        if k == "a":
            travel = float(r[1])
            a_end = path = travel
            fr.update(s=(travel / max_travel if name == "guarded_move" and max_travel > 0 else 0.0),
                      x=(travel if name == "guarded_move" else None), path=path, p=None)
        else:
            P = TP.vec(r[1:4])
            if lastP is not None:
                path += math.sqrt(sum((x - y) ** 2 for x, y in zip(P, lastP)))
            else:
                path = a_end
            lastP = P
            d = [x - y for x, y in zip(P, P0)]
            along = sum(x * y for x, y in zip(d, pu))
            if name == "force_hold_move":
                if tdir is not None:
                    s = sum(x * y for x, y in zip(d, tdir)) / L
                else:
                    s = (float(r[0]) - tm0) / (tm1 - tm0) if tm1 > tm0 else 0.0
            else:
                lat = math.sqrt(max(0.0, sum(x * x for x in d) - along * along))
                s = lat / max_radius if max_radius > 0 else 0.0
            fr.update(s=min(1.0, max(0.0, s)), x=along, path=path, p=P)
        frames.append(fr)
    return frames, press


class Steps:
    """The routine's steps (spans of its caption) and each wrist's push in them: at a step's end, one line with each
    wrist's push at the end and its peak (largest size) during the step (N, bench frame, the reading less its zero).
    Both are read through a 3-reading median of the wrist's stream (a single-reading spike is no push); an arm whose
    push stayed under QUIET_N (end and peak) is left out of the line (`{'step': ...}` alone: both hands quiet)."""

    QUIET_N = 1.0   # N: under the hard cells' reading floor (noise 0.2 N, drift up to 1 N/min since the zero)

    def __init__(self):
        self.name: str | None = None
        self.t: float | None = None
        self.end: dict = {}
        self.peak: dict = {}
        self.prev: dict = {}
        self.buf: dict = {a: [] for a in ARMS}     # the stream's last 3 readings per arm (across steps)
        self.frames = 0
        self.lines = 0

    def feed(self, t: float, arm: str, v) -> None:
        b = self.buf.setdefault(arm, [])
        b.append(TP.vec(v))
        del b[:-3]
        med = [sorted(c)[len(c) // 2] if len(c) != 2 else min(c, key=abs) for c in zip(*b)]   # 2 readings: the smaller
        self.end[arm] = med
        self.peak[arm] = max(self.peak.get(arm, 0.0), math.sqrt(sum(x * x for x in med)))
        self.t = t
        self.frames += 1

    def step(self, name: str) -> None:
        if name != self.name:
            self.flush()
            self.name = name

    def flush(self) -> None:
        if self.frames and self.name is not None:
            rec: dict = {"step": self.name[:80]}
            for arm in ARMS:
                end = self.end.get(arm, self.prev.get(arm))
                if end is None:
                    continue
                size = math.sqrt(sum(x * x for x in end))
                pk = max(self.peak.get(arm, size), size)
                if pk < self.QUIET_N:
                    continue
                rec[arm] = _v1(end)
                rec[f"{arm}_peak"] = _n1(pk)
            steplog.info("[t=%.2f] push %s", self.t or 0.0, rec)
            self.lines += 1
        self.prev.update(self.end)
        self.end, self.peak, self.frames = {}, {}, 0


class Recorder:
    """Wraps the lab's three force moves (module attributes, so the routine's calls and the library's alike) for one
    shift: each outermost call is recorded and gets its physics block; a move called from inside another (the slide's
    and the spiral's own approach) belongs to the outer one. Removed at after_policy."""

    def __init__(self, touch: "Touch"):
        self.touch = touch
        self.FM = touch.FM
        self.depth = 0
        self.saved: dict = {}
        self.n = 0
        self.errors = 0
        self.asked_by: str | None = None

    def install(self) -> None:
        for name in MOVES:
            orig = getattr(self.FM, name, None)
            if orig is None or getattr(orig, "_touch_rec", None) is self:
                continue
            self.saved[name] = orig
            setattr(self.FM, name, self._wrap(name, orig))

    def remove(self) -> None:
        for name, orig in self.saved.items():
            if getattr(getattr(self.FM, name, None), "_touch_rec", None) is self:
                setattr(self.FM, name, orig)
        self.saved = {}

    def _wrap(self, name: str, orig):
        def moved(ex, side, *a, **kw):
            if self.depth:
                return orig(ex, side, *a, **kw)
            by, self.asked_by = self.asked_by, None
            sensor = kw.get("sensor") or self.FM.sensor_for(ex)
            reads = _Reads(self.touch, ex, sensor, str(side))
            self.depth += 1
            self.touch.busy += 1
            try:
                with reads:
                    r = orig(ex, side, *a, **kw)
            finally:
                self.depth -= 1
                self.touch.busy -= 1
            try:
                self._done(name, orig, ex, side, a, kw, sensor, reads, r, by)
            except Exception as e:  # noqa: BLE001 - a record never costs the move its result
                self.errors += 1
                log.warning("touch record %s failed: %r", name, e)
            return r

        moved._touch_rec = self
        moved.__wrapped__ = orig
        return moved

    def _done(self, name, orig, ex, side, a, kw, sensor, reads: _Reads, r, by) -> None:
        side = str(side)
        args = _bind(orig, (ex, side, *a), kw)
        info = r.info if isinstance(getattr(r, "info", None), dict) else {}
        frames, press = move_frames(name, args, info, reads.ctl)
        # the carried weight: reads before the move's first push over the contact level, against one read now
        t_touch = next((t for t, _, f in reads.ctl if math.sqrt(sum(x * x for x in f)) >= TP.CONTACT_N), None)
        start = [w for t, _, w, _ in reads.raw if t_touch is None or t < t_touch][:6]
        load = None
        try:
            rd = sensor.read(side)
            c = TP.vec(sensor.contact_of(side, rd))
            self.touch.steps_feed(float(ex.t), side, c)
            sd = getattr(rd, "force_std", None)
            load = {"start": start, "end": TP.carried(_world(rd)),
                    "end_spread": math.sqrt(sum(x * x for x in TP.vec(sd))) if sd is not None else 0.0,
                    "end_push": math.sqrt(sum(x * x for x in c))}
        except Exception:  # noqa: BLE001 - no end reading: no load change
            pass
        ph = TP.estimate(frames, press, load=load)
        if isinstance(getattr(r, "info", None), dict):
            r.info["physics"] = ph
        op = MOVES[name]
        rec: dict = {"arm": side, "finished": bool(getattr(r, "ok", False))}
        if not rec["finished"] and getattr(r, "reason", ""):
            rec["reason"] = str(r.reason)[:120]
        if by:
            rec["by"] = by
        rec["physics"] = ph
        movelog.info("[t=%.2f] %s %s", float(getattr(ex, "t", 0.0) or 0.0), op, rec)
        self.touch.last[side] = {"move": op, "finished": rec["finished"], "t_end": float(getattr(ex, "t", 0.0) or 0.0),
                                 "physics": ph}
        self.n += 1


class Touch:
    """What the library's code calls. Every method answers a plain dict; nothing raises into the caller."""

    def __init__(self, ex):
        self.ex = ex
        self.ready = False
        self.why = ""
        self.counts: dict[str, int] = {}
        self.errors = 0
        self.FM = None
        self.sensor = None
        # exam key touch_record (record_on): the move recorder, the latest move per arm, the step stream's feed
        self.recording = False
        self.rec: Recorder | None = None
        self.busy = 0                       # > 0 while a recorded call reads the wrist itself (frame reads pause)
        self.last: dict[str, dict] = {}
        self.steps_feed = lambda t, arm, v: None
        self._cache = False
        try:
            from lab_autonomy import force_moves as FM  # noqa: PLC0415
            self.FM = FM
            self.sensor = FM.sensor_for(ex)
            self.sensor.read("left")
            self.ready = True
        except Exception as e:  # noqa: BLE001 - an older lab tree or server: no reading, the cell runs as before
            self.why = f"{type(e).__name__}: {e}"[:200]

    # ---- recording (exam key touch_record)
    def record_on(self) -> bool:
        """The frame cache, then the move recorder. False (and nothing changed) without a reading."""
        if not self.ready or self.recording:
            return self.recording
        try:
            self._frame_cache()
            self.rec = Recorder(self)
            self.rec.install()
            self.recording = True
        except Exception as e:  # noqa: BLE001 - no record: the cell runs as before
            self.errors += 1
            log.warning("touch record off: %r", e)
        return self.recording

    def record_off(self) -> None:
        if self.rec is not None:
            self.rec.remove()

    def _frame_cache(self) -> None:
        """Every wrist read in one frame gets that frame's reading: the server's `wrist.read` answers the mean over the
        ticks since the previous read of an arm, so the frame read (first in each frame) would otherwise leave a
        later reader in the same frame a single tick."""
        s, ex = self.sensor, self.ex
        orig = s._request
        box: dict = {"t": None, "r": {}}

        def _request(arms):
            t = float(getattr(ex, "t", 0.0) or 0.0)
            if box["t"] != t:
                box["t"], box["r"] = t, {}
            miss = [a for a in arms if a not in box["r"]]
            if miss:
                box["r"].update(orig(list(miss)))
            return {a: box["r"][a] for a in arms}

        s._request = _request
        self._cache = True

    def frame_read(self) -> dict:
        """Both wrists now (one request), as the push on the hand (bench frame, N): the step stream's reading."""
        s = self.sensor
        if self._cache:
            s._request(list(ARMS))
        return {arm: TP.vec(s.contact_of(arm, s.read(arm))) for arm in ARMS}

    def _count(self, k):
        self.counts[k] = self.counts.get(k, 0) + 1

    def _off(self):
        return {"ok": False, "reason": "no wrist reading"}

    # ---- reading
    def zero_wrist(self, arm) -> dict:
        """Take the hand's own load off the reading (the hand still and touching nothing)."""
        self._count("zero_wrist")
        if not self.ready:
            return self._off()
        try:
            arm = _arm(arm)
            if not self.recording:
                b = self.sensor.tare(self.ex, arm)
                return {"ok": True, "arm": arm, "hand_load_n": _plain(b)}
            prev = self.sensor.bias.get(arm)
            self.busy += 1
            try:
                with _Reads(self, self.ex, self.sensor, arm) as rd:
                    b = self.sensor.tare(self.ex, arm)
            finally:
                self.busy -= 1
            ws = [w for _, _, w, _ in rd.raw]
            ph: dict = {"frames": len(ws), "load_change_n": None}
            if prev is not None and ws:   # the carried weight against the previous zero's
                u = TP._sd(ws) / math.sqrt(len(ws)) if len(ws) > 1 else 0.0
                ph["load_change_n"] = {"value": round(TP.carried(TP.vec(b)) - TP.carried(TP.vec(prev)), 2),
                                       "unc": round(math.sqrt(2) * u, 2)}
            movelog.info("[t=%.2f] zero_wrist %s", float(getattr(self.ex, "t", 0.0) or 0.0),
                         {"arm": arm, "finished": True, "by": "library", "physics": ph})
            return {"ok": True, "arm": arm, "hand_load_n": _plain(b), "physics": ph}
        except Exception as e:  # noqa: BLE001
            self.errors += 1
            return {"ok": False, "reason": f"{type(e).__name__}: {e}"[:200]}

    def wrist_force(self, arm, _physics: bool = True) -> dict:
        """The wrist now: force_n = the external push on the hand (bench frame, N), torque_nm (hand frame, N*m, about
        the wrist), hand_force_n = the raw load in the hand frame (hand weight included), spread_n = its spread over
        the last frame's ticks."""
        self._count("wrist_force")
        if not self.ready:
            return self._off()
        try:
            arm = _arm(arm)
            rd = self.sensor.read(arm)
            f = self.sensor.contact_of(arm, rd)
            t = rd.torque - self.sensor.bias_torque.get(arm, 0.0 * rd.torque)
            out = {"ok": True, "arm": arm, "force_n": _plain(f), "torque_nm": _plain(t), "hand_force_n": _plain(rd.force),
                   "spread_n": _plain(rd.force_std), "zeroed": arm in self.sensor.bias}
            if self.recording and _physics:   # one reading: the carried weight against the last zero
                sd = TP.vec(rd.force_std) if getattr(rd, "force_std", None) is not None else [0.0] * 3
                out["physics"] = {"frames": 1, "load_change_n": {"value": round(-TP.vec(f)[2], 2),
                                                                  "unc": round(math.sqrt(sum(x * x for x in sd)), 2)}}
            return out
        except Exception as e:  # noqa: BLE001
            self.errors += 1
            return {"ok": False, "reason": f"{type(e).__name__}: {e}"[:200]}

    def sensors(self) -> dict:
        out = {}
        for arm in ARMS:
            r = self.wrist_force(arm, _physics=False)
            if r.get("ok"):
                out[f"{arm}_wrist_force_n"] = [round(x, 2) for x in r["force_n"]]
                out[f"{arm}_wrist_torque_nm"] = [round(x, 3) for x in r["torque_nm"]]
        self.counts["wrist_force"] = self.counts.get("wrist_force", 0) - len(ARMS)
        self.counts["sensor_reads"] = self.counts.get("sensor_reads", 0) + 1
        return out

    # ---- moves
    def _move(self, name, fn, keep=()):
        self._count(name)
        if not self.ready:
            return self._off()
        if self.rec is not None:
            self.rec.asked_by = "library"   # the move's line in the shift log says who asked
        try:
            r = fn()
        except Exception as e:  # noqa: BLE001
            self.errors += 1
            return {"ok": False, "reason": f"{type(e).__name__}: {e}"[:200]}
        finally:
            if self.rec is not None:
                self.rec.asked_by = None
        info = {k: v for k, v in (r.info or {}).items() if k not in ("trace", "approach") or k in keep}
        return {"ok": bool(r.ok), "reason": r.reason, "t_s": round(float(r.t_end - r.t_start), 3), **_plain(info)}

    def move_until_contact(self, arm, direction, force_n: float = 3.0, speed: float = 0.01, max_travel: float = 0.10) -> dict:
        """Move the hand along `direction` (bench frame) until it is pushed back with `force_n` N."""
        arm = _arm(arm)
        return self._move("move_until_contact", lambda: self.FM.guarded_move(
            self.ex, arm, direction, force=float(force_n), speed=float(speed), max_travel=float(max_travel)))

    def press_and_slide(self, arm, normal, stroke, force_n: float = 5.0, speed: float = 0.02, lift: float = 0.01,
                        with_trace: bool = False) -> dict:
        """Find the surface whose outward `normal` is given, press it with `force_n` N while the hand slides by
        `stroke` (m, bench frame), then lift off. with_trace: the [t, x, y, z, force] of every frame."""
        arm = _arm(arm)
        return self._move("press_and_slide", lambda: self.FM.force_hold_move(
            self.ex, arm, normal, stroke, force=float(force_n), speed=float(speed), lift=float(lift)),
            keep=("trace",) if with_trace else ())

    def spiral_search(self, arm, axis, force_n: float = 4.0, pitch: float = 0.001, max_radius: float = 0.006,
                      speed: float = 0.004, drop: float = 0.002, tilt: float = 0.0) -> dict:
        """Press along `axis` with `force_n` N and spiral sideways until the hand sinks `drop` m (found)."""
        arm = _arm(arm)
        return self._move("spiral_search", lambda: self.FM.spiral_search(
            self.ex, arm, axis, force=float(force_n), pitch=float(pitch), max_radius=float(max_radius),
            speed=float(speed), drop=float(drop), tilt=float(tilt)))

    # ---- the library's typed wire ({"op": ..., fields} -> {"kind": ..., fields}), as the routine bridge's
    def call(self, req: dict) -> dict:
        op = str(req.get("op", ""))
        if op not in OPS:
            return {"kind": "error", "reason": f"unknown request {op}"}
        args = {k: v for k, v in req.items() if k != "op"}
        try:
            r = getattr(self, op)(**args)
        except TypeError as e:
            return {"kind": "error", "reason": f"{op}: {e}"[:300]}
        return {"kind": op, **r}


def last_touch_keys(touch, now: float) -> dict:
    """Jane's realtime calls (floor/hook.py, touch_record): the latest touch move per arm as sensor keys
    `<arm>_last_touch` = {move, finished, ago_s (seconds since it ended), physics}."""
    out = {}
    for arm in ARMS:
        m = (getattr(touch, "last", None) or {}).get(arm)
        if m:
            out[f"{arm}_last_touch"] = {"move": m["move"], "finished": m["finished"],
                                        "ago_s": round(max(0.0, float(now) - float(m["t_end"])), 1),
                                        "physics": m["physics"]}
    return out


class TouchHook:
    """The episode hook: wires `sup.touch` and the sensor keys at the policy's start; reports at its end."""

    name = "touch"

    def __init__(self, spec: dict):
        self.spec = spec
        self.touch: Touch | None = None
        self.sup = None
        self.tf = None
        self.record = bool(((spec or {}).get("touch") or {}).get("record"))   # exam key touch_record
        self.steps = Steps()
        self.live = False
        self.frame_reads, self.frame_read_s = 0, 0.0   # the frame read's own cost (wall), reported

    def on_start(self, ctx, bench, stask) -> None:
        self.bench = bench

    def on_frame(self, ctx, ex, t):
        """touch_record: the step stream (the routine's caption) and the frame's wrist reading, unless a recorded call
        is reading the wrist itself this frame (its reads feed the stream)."""
        if not self.live:
            return None
        tc = self.touch
        try:
            cap = getattr(ex, "capture", None)
            name = str((getattr(cap, "overlay", None) or {}).get("caption") or "") if cap is not None else ""
            self.steps.step(name or "(starting)")
            if tc.busy == 0:
                tt = float(getattr(ex, "t", t) or 0.0)
                w0 = time.perf_counter()
                got = tc.frame_read()
                self.frame_read_s += time.perf_counter() - w0
                self.frame_reads += 1
                for arm, v in got.items():
                    self.steps.feed(tt, arm, v)
        except Exception as e:  # noqa: BLE001 - a failed frame read never stops the robot
            tc.errors += 1
            if tc.errors <= 3:
                log.warning("wrist frame read failed: %r", e)
        return None

    def before_policy(self, ctx, ex, stask) -> dict:
        from floor import touchfaults  # noqa: PLC0415
        self.tf = touchfaults.install(self.spec, ctx, ex)   # hard cells: the sensor's faults (None otherwise)
        self.touch = Touch(ex)
        sups = [h for h in getattr(ctx, "hooks", []) if h is not self and callable(getattr(h, "_sensors", None))]
        if sups:
            self.sup = sups[0]
            self.sup.touch = self.touch
            if self.touch.ready:
                for arm in ARMS:
                    self.touch.zero_wrist(arm)
                orig = self.sup._sensors

                def sensors():
                    out = orig()
                    try:
                        out.update(self.touch.sensors())
                    except Exception:  # noqa: BLE001 - a failed read never costs the decision its sensors
                        self.touch.errors += 1
                    return out

                self.sup._sensors = sensors
        if self.record and self.touch.ready and self.touch.record_on():   # after the shift-start zeros
            self.touch.steps_feed = self.steps.feed
            self.live = True
        return {}

    def after_policy(self, ctx, ex, stask) -> dict:
        t = self.touch
        if t is None:
            return {"ready": False}
        if self.live:
            self.live = False
            try:
                self.steps.flush()
            except Exception:  # noqa: BLE001
                t.errors += 1
            t.record_off()
        out = {"ready": t.ready, "why": t.why or None, "calls": dict(t.counts), "errors": t.errors,
               "wired": self.sup is not None}
        if t.recording:
            out["record"] = {"moves": t.rec.n if t.rec else 0, "move_errors": t.rec.errors if t.rec else 0,
                             "steps": self.steps.lines, "frame_reads": self.frame_reads,
                             "frame_read_ms": round(1e3 * self.frame_read_s / max(1, self.frame_reads), 3)}
        if self.tf is not None:
            from floor import touchfaults  # noqa: PLC0415
            out["faults"] = touchfaults.report(self.tf, ctx, ex)
        return out
