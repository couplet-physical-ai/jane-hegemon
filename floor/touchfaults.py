"""floor/touchfaults.py: the wrist force/torque sensor's faults on Era-2 cells (the hard profile; exam key `sense_touch`,
stage/variants/touch.toml; docs/concepts/touch.md "Faults").

The hard profile perturbs the cameras and the gripper sensors (floor/faults.py, frozen in lineage 8); from lineage 9
the wrist reading gets the same treatment. Every draw is floor/faults.py's: sha256(f"{scenario}|{cell_seed}") plus a
salt that starts with "touch", per arm, on policy time and its 30 Hz frame index, so both arms of a paired comparison
see the identical sensor whatever each arm does.

Faults (all in the sensor's own frame, the hand frame, on force and torque; all off = the reading passes untouched):
- bias: a per-arm offset per axis, uniform in +-bias_n (+-bias_nm), drawn per cell. A tare taken in a pose removes it
  there; turning the hand brings part of it back (the controls layer tares in the bench frame), as on a real sensor.
- drift: a per-arm linear drift from the policy start, a direction drawn per arm and a rate drawn in
  drift_n_per_min (N a minute; torque drift_nm_per_min): the sensor warming up. A new tare takes what has built up.
- noise: gaussian per axis per frame (noise_n, noise_nm).
- spike: single-frame spikes, a Poisson process per arm (spike_per_s) on policy time, a random direction, a magnitude
  uniform in spike_n (spike_nm).
- dropout: ~1 s windows per arm (Poisson, dropout_per_min, durations in dropout_s) in which no new packet arrives.
  Chosen behaviour: the reading HOLDS ITS LAST DELIVERED VALUE (force, torque, spread, the reading's own time stamp),
  as a streaming driver's client does when its packets stop (UDP or a serial stream); `ok` stays True. Only the hand's
  rotation (from the joint encoders, not the sensor) is current. The tell is a reading that stops moving.
- lag: the reading delivered at frame i is the one measured at frame i - N (N per arm per cell, drawn in lag_frames),
  with that frame's own noise and spike. The history is the reads actually taken: the force moves read every frame, so
  inside a move the lag is exact; a sparse read (a decision's sensors) with no stored reading exactly N frames back
  answers the stored one nearest that frame (ties: the older), usually the current one.

Before the policy clock starts (the shift-start tare at before_policy) only bias, noise and lag apply, on frames counted
from before_policy under their own salt; drift, spikes and dropouts run on policy time.

How the force moves see it: the controls layer (physical-ai-lab robots/lab_autonomy/force_moves.py) reads the wrist
only through `WristSensor.read`, and every move takes `sensor_for(ex)` (the one kept on the executor) unless given one.
:func:`install` puts a :class:`WristSensor` subclass whose `read` applies these faults on the executor before
floor/touch.py builds `sup.touch`, so the sensor keys, `wrist_force`, `zero_wrist` and every move's stopping decision
(guarded contact, the 60 N stop, the force hold, the spiral's press) read the same faulty sensor. Nothing is clamped
or limited: measurement only (hard rule). No lab change is needed.

Stdlib only at import time (the arithmetic is on plain lists; a numpy reading is rebuilt with numpy lazily).
"""
from __future__ import annotations

import copy
import dataclasses
import logging
import math
import tomllib
from pathlib import Path

from floor import faults as F

log = logging.getLogger("floor.touchfaults")

FPS = F.FPS
ARMS = ("left", "right")
TOML = Path(__file__).resolve().parents[1] / "stage" / "variants" / "touch.toml"
HISTORY = 90                  # frames of measured readings kept per arm (3 s; lag is a few frames)
DEFAULT = {"bias_n": 0.0, "bias_nm": 0.0, "drift_n_per_min": 0.0, "drift_nm_per_min": 0.0, "noise_n": 0.0,
           "noise_nm": 0.0, "spike_per_s": 0.0, "spike_n": [0.0, 0.0], "spike_nm": [0.0, 0.0],
           "dropout_per_min": 0.0, "dropout_s": [0.8, 1.2], "lag_frames": 0}
PROFILES = ("reg", "hard")


class TouchFaultError(ValueError):
    pass


# ------------------------------------------------------------------------------------------------ profiles
def compile_profile(raw: dict | None, where: str = "sense_touch") -> dict:
    """A profile table -> the full key set (absent keys off). Keys are fixed; a value is a number or a [lo, hi] pair."""
    out = copy.deepcopy(DEFAULT)
    for k, v in (raw or {}).items():
        if k not in DEFAULT:
            raise TouchFaultError(f"{where}: unknown key {k}")
        ok = (isinstance(v, (int, float)) and not isinstance(v, bool)) or (
            isinstance(v, list) and len(v) == 2 and all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in v))
        if not ok:
            raise TouchFaultError(f"{where}.{k} must be a number or a [lo, hi] pair, got {v!r}")
        if any(float(x) < 0 for x in (v if isinstance(v, list) else [v])):
            raise TouchFaultError(f"{where}.{k} must not be negative, got {v!r}")
        out[k] = v
    return out


def load_profiles(path: Path = TOML) -> dict:
    """stage/variants/touch.toml -> {"reg": {...}, "hard": {...}} (full key sets): what scripts/era2.py writes into a
    step exam as `sense_touch`."""
    raw = tomllib.loads(Path(path).read_text())
    extra = sorted(set(raw) - set(PROFILES))
    if extra:
        raise TouchFaultError(f"{path}: unknown profile(s) {extra} (want {list(PROFILES)})")
    return {p: compile_profile(raw.get(p), f"sense_touch.{p}") for p in PROFILES}


def is_on(spec: dict | None) -> bool:
    if not spec:
        return False
    s = compile_profile(spec)
    return any(float(x) > 0 for k, v in s.items() if k != "dropout_s" for x in (v if isinstance(v, list) else [v]))


def describe(spec: dict | None) -> str:
    """One line for the step plan's report."""
    if not is_on(spec):
        return "none"
    s = compile_profile(spec)

    def r(v, u=""):
        return f"{v[0]}-{v[1]}{u}" if isinstance(v, list) else f"{v}{u}"
    return (f"bias +-{s['bias_n']} N / +-{s['bias_nm']} N*m; drift {r(s['drift_n_per_min'], ' N')}/min "
            f"({r(s['drift_nm_per_min'], ' N*m')}/min); noise {s['noise_n']} N / {s['noise_nm']} N*m a frame; spikes "
            f"{s['spike_per_s']}/s of {r(s['spike_n'], ' N')} ({r(s['spike_nm'], ' N*m')}); dropouts "
            f"{s['dropout_per_min']}/min of {r(s['dropout_s'], ' s')} (last value held); lag {r(s['lag_frames'])} frames")


# ------------------------------------------------------------------------------------------------ the draws
def _vec_add(a, b):
    return [float(x) + float(y) for x, y in zip(a, b)]


class TouchFaults:
    """All the wrist draws of one cell. Pure functions of (cell, arm, frame / policy time)."""

    def __init__(self, scenario: str, cell_seed, spec: dict | None):
        self.spec = compile_profile(spec)
        self.on = is_on(spec)
        self.f = F.Faults(scenario, cell_seed, None)   # the RNG and the Poisson windows only (no L2, no sensing)
        self.stats = {"reads": 0, "lagged": 0, "spike_reads": 0, "dropout_reads": 0}

    def _rng(self, v, *salt) -> float:
        lo, hi = F._range(v) or (0.0, 0.0)
        return lo + (hi - lo) * self.f.u("touch", *salt)

    def _dir(self, *salt) -> list[float]:
        v = [self.f.z("touch", *salt, a) for a in range(3)]
        n = math.sqrt(sum(x * x for x in v)) or 1.0
        return [x / n for x in v]

    def lag(self, arm: str) -> int:
        return int(round(self._rng(self.spec["lag_frames"], "lag", arm)))

    def bias(self, arm: str) -> tuple[list[float], list[float]]:
        bf, bt = float(self.spec["bias_n"]), float(self.spec["bias_nm"])
        return ([bf * (2 * self.f.u("touch", "bias_f", arm, a) - 1) for a in range(3)],
                [bt * (2 * self.f.u("touch", "bias_t", arm, a) - 1) for a in range(3)])

    def drift(self, arm: str, t: float) -> tuple[list[float], list[float]]:
        m = max(0.0, float(t)) / 60.0
        rf, rt = self._rng(self.spec["drift_n_per_min"], "drift_f", arm), self._rng(self.spec["drift_nm_per_min"], "drift_t", arm)
        return ([rf * m * x for x in self._dir("drift_dir_f", arm)], [rt * m * x for x in self._dir("drift_dir_t", arm)])

    def noise(self, arm: str, phase: str, fi: int) -> tuple[list[float], list[float]]:
        nf, nt = float(self.spec["noise_n"]), float(self.spec["noise_nm"])
        if not (nf or nt):
            return [0.0] * 3, [0.0] * 3
        return ([nf * self.f.z("touch", "noise_f", arm, phase, fi, a) for a in range(3)],
                [nt * self.f.z("touch", "noise_t", arm, phase, fi, a) for a in range(3)])

    def spike(self, arm: str, fi: int):
        """The spike on policy frame fi: (force, torque) or None. One frame long: a window of 1/FPS s holds one frame
        time."""
        rate = float(self.spec["spike_per_s"])
        w = self.f.window(f"touch:spike:{arm}", rate, [1.0 / FPS, 1.0 / FPS], fi / FPS) if rate > 0 else None
        if w is None:
            return None
        k = w[0]
        mf, mt = self._rng(self.spec["spike_n"], "spike_f", arm, k), self._rng(self.spec["spike_nm"], "spike_t", arm, k)
        return [mf * x for x in self._dir("spike_dir_f", arm, k)], [mt * x for x in self._dir("spike_dir_t", arm, k)]

    def dropout(self, arm: str, t: float):
        rate = float(self.spec["dropout_per_min"]) / 60.0
        return self.f.window(f"touch:dropout:{arm}", rate, self.spec["dropout_s"], t) if rate > 0 and t >= 0 else None

    def offset(self, arm: str, phase: str, fi: int) -> tuple[list[float], list[float]]:
        """What the sensor adds to the true load measured at frame fi: bias + drift + noise (+ the frame's spike)."""
        t = fi / FPS if phase == "run" else 0.0
        bf, bt = self.bias(arm)
        df, dt = self.drift(arm, t)
        nf, nt = self.noise(arm, phase, fi)
        f, q = _vec_add(_vec_add(bf, df), nf), _vec_add(_vec_add(bt, dt), nt)
        sp = self.spike(arm, fi) if phase == "run" else None
        if sp is not None:
            f, q = _vec_add(f, sp[0]), _vec_add(q, sp[1])
        return f, q

    def schedule(self, t_end: float) -> dict:
        """The cell's drawn wrist faults up to policy time t_end (the hook's report; both arms of a pair: the same)."""
        out = {}
        for arm in ARMS:
            sr, dr = float(self.spec["spike_per_s"]), float(self.spec["dropout_per_min"]) / 60.0
            out[arm] = {"lag_frames": self.lag(arm), "bias_n": [round(x, 3) for x in self.bias(arm)[0]],
                        "drift_n_at_end": [round(x, 3) for x in self.drift(arm, t_end)[0]],
                        "spikes": [a for a, _ in self.f.windows_until(f"touch:spike:{arm}", sr, [1.0 / FPS] * 2, t_end)]
                        if sr > 0 else [],
                        "dropouts": self.f.windows_until(f"touch:dropout:{arm}", dr, self.spec["dropout_s"], t_end)
                        if dr > 0 else []}
        return out


# ------------------------------------------------------------------------------------------------ the sensor
class Clock:
    """(phase, policy seconds): "run" once the episode's policy clock started (ctx.t0, the floor's clock), else "pre"
    with seconds since before_policy (the shift-start tare)."""

    def __init__(self, ctx, ex):
        self.ctx, self.ex = ctx, ex
        self.t_bp = float(getattr(ex, "t", 0.0) or 0.0)

    def __call__(self) -> tuple[str, float]:
        t = float(getattr(self.ex, "t", 0.0) or 0.0)
        t0 = getattr(self.ctx, "t0", None)
        return ("run", t - float(t0)) if t0 is not None else ("pre", t - self.t_bp)


def _like(v, vals: list[float]):
    """vals in v's type (a numpy array stays one; a plain list stays a list)."""
    if type(v).__module__.split(".")[0] == "numpy":
        import numpy as np  # noqa: PLC0415
        return np.asarray(vals, dtype=float)
    try:
        return type(v)(vals)
    except Exception:  # noqa: BLE001
        return list(vals)


def _replace(rd, **kw):
    if dataclasses.is_dataclass(rd):
        return dataclasses.replace(rd, **kw)
    out = copy.copy(rd)
    for k, v in kw.items():
        setattr(out, k, v)
    return out


class _Faulty:
    """The read path shared by the WristSensor subclass (mixed in first): measured -> history -> lag -> offsets ->
    dropout hold."""

    def _tf_init(self, tf: TouchFaults, clock):
        self.tf, self.clock = tf, clock
        self._hist: dict[str, dict[int, object]] = {a: {} for a in ARMS}
        self._phase: dict[str, str] = {}
        self._held: dict[str, object] = {}

    def _tf_apply(self, side: str, rd):
        tf = self.tf
        phase, t = self.clock()
        fi = int(math.floor(t * FPS + 1e-6))
        if self._phase.get(side) != phase:
            self._phase[side] = phase
            self._hist[side] = {}
        h = self._hist[side]
        h[fi] = rd
        for k in [k for k in h if k < fi - HISTORY]:
            del h[k]
        tf.stats["reads"] += 1
        if phase == "run" and tf.dropout(side, t) is not None and side in self._held:
            tf.stats["dropout_reads"] += 1
            held = self._held[side]
            return _replace(held, R=rd.R) if hasattr(held, "R") and hasattr(rd, "R") else held
        n = tf.lag(side)
        src_fi = fi
        if n > 0:
            src_fi = min(h, key=lambda k: (abs(k - (fi - n)), k))   # exact when reads come every frame
            if src_fi != fi:
                tf.stats["lagged"] += 1
        src = h[src_fi]
        of, ot = tf.offset(side, phase, src_fi)
        if phase == "run" and tf.spike(side, src_fi) is not None:
            tf.stats["spike_reads"] += 1
        out = _replace(src, force=_like(src.force, _vec_add(list(src.force), of)),
                       torque=_like(src.torque, _vec_add(list(src.torque), ot)))
        if src is not rd and hasattr(rd, "R"):
            out = _replace(out, R=rd.R)   # the hand's rotation is the encoders', now
        self._held[side] = out
        return out


def sensor_class(FM):
    """A WristSensor subclass of the lab's controls layer whose `read` applies the cell's faults."""
    class FaultyWristSensor(_Faulty, FM.WristSensor):
        def __init__(self, bench, tf: TouchFaults, clock):
            FM.WristSensor.__init__(self, bench)
            self._tf_init(tf, clock)

        def read(self, side):
            rd = self._tf_apply(side, FM.WristSensor.read(self, side))
            self.last[side] = rd
            return rd

    return FaultyWristSensor


def from_spec(spec: dict) -> TouchFaults | None:
    """The episode spec's `touch.faults` (stage/touchspec.py puts it on hard cells of an era-2 exam) -> TouchFaults,
    or None when absent or all off."""
    tf = ((spec or {}).get("touch") or {}).get("faults")
    if not is_on(tf):
        return None
    f = (spec or {}).get("floor") or {}
    return TouchFaults(f.get("scenario") or "", f.get("cell_seed", (spec or {}).get("seed")), tf)


def install(spec: dict, ctx, ex) -> TouchFaults | None:
    """At before_policy, before floor/touch.py's Touch(ex): the faulty sensor becomes the executor's (FM.sensor_for),
    so the reading and every force move use it. Fails open (no lab tree: nothing installed, Touch fails open too)."""
    tf = from_spec(spec)
    if tf is None:
        return None
    try:
        from lab_autonomy import force_moves as FM  # noqa: PLC0415
        ex._wrist_sensor = sensor_class(FM)(ex.bench, tf, Clock(ctx, ex))
        tf.installed = True
    except Exception as e:  # noqa: BLE001 - an older lab tree: the reading is absent anyway
        tf.installed = False
        tf.why = f"{type(e).__name__}: {e}"[:200]
    return tf


def report(tf: TouchFaults | None, ctx, ex) -> dict | None:
    if tf is None:
        return None
    t_end = 0.0
    try:
        t0 = getattr(ctx, "t0", None)
        if t0 is not None:
            t_end = float(ex.t) - float(t0)
    except Exception:  # noqa: BLE001
        pass
    out = {"installed": getattr(tf, "installed", False), **dict(tf.stats), "schedule": tf.schedule(t_end)}
    if getattr(tf, "why", None):
        out["why"] = tf.why
    return out
