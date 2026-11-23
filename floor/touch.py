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
"""
from __future__ import annotations

import logging
import math

log = logging.getLogger("floor.touch")

ARMS = ("left", "right")
OPS = ("wrist_force", "move_until_contact", "press_and_slide", "spiral_search", "zero_wrist")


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
        try:
            from lab_autonomy import force_moves as FM  # noqa: PLC0415
            self.FM = FM
            self.sensor = FM.sensor_for(ex)
            self.sensor.read("left")
            self.ready = True
        except Exception as e:  # noqa: BLE001 - an older lab tree or server: no reading, the cell runs as before
            self.why = f"{type(e).__name__}: {e}"[:200]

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
            b = self.sensor.tare(self.ex, arm)
            return {"ok": True, "arm": arm, "hand_load_n": _plain(b)}
        except Exception as e:  # noqa: BLE001
            self.errors += 1
            return {"ok": False, "reason": f"{type(e).__name__}: {e}"[:200]}

    def wrist_force(self, arm) -> dict:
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
            return {"ok": True, "arm": arm, "force_n": _plain(f), "torque_nm": _plain(t), "hand_force_n": _plain(rd.force),
                    "spread_n": _plain(rd.force_std), "zeroed": arm in self.sensor.bias}
        except Exception as e:  # noqa: BLE001
            self.errors += 1
            return {"ok": False, "reason": f"{type(e).__name__}: {e}"[:200]}

    def sensors(self) -> dict:
        out = {}
        for arm in ARMS:
            r = self.wrist_force(arm)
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
        try:
            r = fn()
        except Exception as e:  # noqa: BLE001
            self.errors += 1
            return {"ok": False, "reason": f"{type(e).__name__}: {e}"[:200]}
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


class TouchHook:
    """The episode hook: wires `sup.touch` and the sensor keys at the policy's start; reports at its end."""

    name = "touch"

    def __init__(self, spec: dict):
        self.spec = spec
        self.touch: Touch | None = None
        self.sup = None
        self.tf = None

    def on_start(self, ctx, bench, stask) -> None:
        self.bench = bench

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
        return {}

    def after_policy(self, ctx, ex, stask) -> dict:
        t = self.touch
        if t is None:
            return {"ready": False}
        out = {"ready": t.ready, "why": t.why or None, "calls": dict(t.counts), "errors": t.errors,
               "wired": self.sup is not None}
        if self.tf is not None:
            from floor import touchfaults  # noqa: PLC0415
            out["faults"] = touchfaults.report(self.tf, ctx, ex)
        return out
