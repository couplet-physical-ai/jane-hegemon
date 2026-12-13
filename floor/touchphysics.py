"""floor/touchphysics.py: what the hand felt during one force move, as physical quantities (lineage 12 boundary, the
force bet's part 1, exam key `touch_record`; docs/concepts/touch.md "The physics block").

A FIXED, TASK-FREE estimator: the same constants for every move, cell, task and family, nothing tuned on outcomes and
no threshold that says whether a value is enough. Input = the move's own per-frame record (floor/touch.py's Recorder:
the force VECTOR on the hand every frame the move read the wrist, the move's progress, the hand's position), output =
the `physics` block of the move's answer and of its line in the shift log:

    contact             {made: [fractions of the move], lost: [...], unc}          where contact began and ended
    push_n              {mean, spread, unc}   N   the push along the direction the move pressed in, in contact
    side_n              {mean, spread, unc}   N   the push across that direction, in contact
    grip_ratio          {value, unc, sliding}     side over push (sliding frames when the hand slid, else all contact)
    stiffness_n_per_mm  {value, unc} | null       slope of the push against the hand's travel into the contact
    gave_way            [{at, from_n, drop_n, over_mm, unc_n}]   sudden drops of the push over a short travel
    load_change_n       {value, unc} | null   N   change of the weight the hand carries (+ heavier, - lighter)
    reading             {noise_n, repeats, spikes}  the reading's own quality over the move

Every number carries one standard uncertainty (`unc`; `spread` is the frame-to-frame spread, not an uncertainty).
The estimator only ever sees what the sensor delivered, so on a cell whose wrist sensor is faulty (floor/touchfaults.py,
hard profile) the faults show up as they would on a real sensor:
- noise and the in-contact jitter widen `spread` and `unc`, raise the contact level (3 x the free-air noise) and
  the size a drop needs to count as giving way (5 x the jitter);
- a single-frame spike is taken out by a 3-frame median before any event is looked for, and counted in
  `reading.spikes` (|raw - median| > max(2 N, 6 x jitter)); it is left out of the means;
- a dropout repeats the last reading (its own time stamp too): those frames count as `reading.repeats` and are left
  out of every statistic; a change inside one shows when the readings resume (late by up to the dropout's length),
  and a drop hidden in it counts as giving way only if the hand travelled under 3 mm meanwhile;
- bias is mostly removed by the move's own zero; drift since that zero shifts `push_n`, `side_n` and `load_change_n`
  (0.5-1 N a minute on the hard profile: ~0.1-0.2 N over a 10 s move);
- lag (1-2 frames) moves every event later by that many frames (`contact.unc` is one frame's progress, the lag adds
  one or two of those).
Stdlib only (the box passes numpy arrays: they are read as plain floats).
"""
from __future__ import annotations

import math

CONTACT_N = 0.5     # N: the lowest push counted as contact (the controls layer's own touch_frac level)
NOISE_K = 3.0       # contact needs the push over NOISE_K x the free-air noise when that is larger
OFF_FRAC = 0.6      # hysteresis: contact ends below OFF_FRAC x the contact level (three frames in a row)
LOST_FRAMES = 3
FREE_MAX = 15       # free-air frames at the start used for the noise floor
SPIKE_N, SPIKE_K = 2.0, 6.0        # a frame is a spike when |raw - 3-frame median| > max(SPIKE_N, SPIKE_K x jitter)
GAVE_MIN_N, GAVE_K, GAVE_FRAC = 1.0, 5.0, 0.3   # a drop counts: >= max(1 N, 5 x jitter) and >= 30 % of the push,
#                                                 and the next reading is that low too
GAVE_FRAMES, GAVE_MM = 5, 3.0      # ... within 5 frames and 3 mm of hand travel
LOADING_FRAC = 0.8  # stiffness: from contact until the push first reaches 80 % of its in-contact median
SLIDE_MM_S = 1.0    # mm/s: a contact frame is sliding when the hand moves across the press direction this fast
MIN_SLIDE_FRAMES = 5


# ------------------------------------------------------------------------------------------------ small maths
def _f(x) -> float:
    return float(x)


def vec(v) -> list[float]:
    return [float(x) for x in list(v)[:3]]


def _dot(a, b) -> float:
    return sum(x * y for x, y in zip(a, b))


def _norm(a) -> float:
    return math.sqrt(_dot(a, a))


def unit(v) -> list[float] | None:
    v = vec(v)
    n = _norm(v)
    return None if n < 1e-12 else [x / n for x in v]


def _mean(v) -> float:
    return sum(v) / len(v)


def _sd(v) -> float:
    if len(v) < 2:
        return 0.0
    m = _mean(v)
    return math.sqrt(sum((x - m) ** 2 for x in v) / (len(v) - 1))


def _median(v) -> float:
    s = sorted(v)
    n = len(s)
    return s[n // 2] if n % 2 else 0.5 * (s[n // 2 - 1] + s[n // 2])


def _mad_sigma(v) -> float:
    if len(v) < 2:
        return 0.0
    m = _median(v)
    return 1.4826 * _median([abs(x - m) for x in v])


def _n_eff(v) -> float:
    """Effective sample count of an autocorrelated series (AR(1): n (1 - r1) / (1 + r1), r1 in [0, 0.95])."""
    n = len(v)
    if n < 3:
        return float(n)
    m = _mean(v)
    den = sum((x - m) ** 2 for x in v)
    r1 = sum((v[i] - m) * (v[i + 1] - m) for i in range(n - 1)) / den if den > 0 else 0.0
    r1 = min(0.95, max(0.0, r1))
    return max(1.0, n * (1 - r1) / (1 + r1))


def _sem(v) -> float:
    return _sd(v) / math.sqrt(_n_eff(v)) if len(v) > 1 else 0.0


def _med3(v) -> list[float]:
    if len(v) < 3:
        return list(v)
    return [v[0]] + [sorted(v[i - 1:i + 2])[1] for i in range(1, len(v) - 1)] + [v[-1]]


def _r(x, nd=2):
    if x is None:
        return None
    x = float(x)
    return round(x, nd) if math.isfinite(x) else None


def _stats(v, nd=2) -> dict | None:
    if not v:
        return None
    return {"mean": _r(_mean(v), nd), "spread": _r(_sd(v), nd), "unc": _r(_sem(v), nd)}


def _slope(x, y) -> tuple[float, float] | None:
    """Least-squares slope of y on x and its standard error (n >= 3)."""
    n = len(x)
    if n < 3:
        return None
    mx, my = _mean(x), _mean(y)
    sxx = sum((a - mx) ** 2 for a in x)
    if sxx <= 0:
        return None
    k = sum((a - mx) * (b - my) for a, b in zip(x, y)) / sxx
    res = sum((b - my - k * (a - mx)) ** 2 for a, b in zip(x, y))
    return k, math.sqrt(res / (n - 2) / sxx)


# ------------------------------------------------------------------------------------------------ the estimator
def estimate(frames: list[dict], press, *, load: dict | None = None) -> dict:
    """frames: one dict per wrist reading the move took, in order:
        f      [x, y, z]  the push on the hand (bench frame, N: the reading less its zero)
        s      0..1       the move's progress (fraction of the move: travel / max travel, stroke done, spiral radius)
        x      m | None   the hand's position along `press` (stiffness), None where unknown
        path   m          the hand's travelled path since the move began (monotone)
        p      [x,y,z] | None  the hand's position (sliding speed), None where unknown
        t      s          time of the reading
        stale  bool       the reading repeated the previous one (no new value arrived)
    press: the direction the hand moved into the contact (bench frame; any length).
    load: {"start": [carried weight, N, at free frames before contact], "end": carried weight after the move or None,
           "end_spread": N (the end reading's own spread), "end_push": N (its push: over the contact level = still
           touching, so no load change)}.
    -> the physics block (module docstring)."""
    out: dict = {"frames": len(frames)}
    u = unit(press) if press is not None else None
    if not frames or u is None:
        return out
    F = [vec(fr["f"]) for fr in frames]
    push_all = [-_dot(f, u) for f in F]
    side_all = [_norm([f[i] - _dot(f, u) * u[i] for i in range(3)]) for f in F]
    idx = [i for i, fr in enumerate(frames) if not fr.get("stale")]       # fresh readings only
    if not idx:
        out["reading"] = {"noise_n": None, "repeats": len(frames), "spikes": 0}
        return out
    push = [push_all[i] for i in idx]
    side = [side_all[i] for i in idx]
    s = [_f(frames[i].get("s") or 0.0) for i in idx]
    path = [_f(frames[i].get("path") or 0.0) for i in idx]
    m = len(idx)
    pm = _med3(push)
    # the reading's noise: free air at the start (if the move began off contact), else the frame-to-frame jitter
    head = push[:FREE_MAX]     # the move's first readings: free air when their median is under the contact level
    jitter = _mad_sigma([push[k + 1] - push[k] for k in range(m - 1)]) / math.sqrt(2) if m > 2 else 0.0
    sig_free = _mad_sigma(head) if len(head) >= 5 and abs(_median(head)) < CONTACT_N else None
    on = max(CONTACT_N, NOISE_K * sig_free) if sig_free is not None else CONTACT_N
    off = OFF_FRAC * on
    # contact made / lost: the 3-frame median over the level two frames in a row, under the lower level three in
    # a row (fewer at the record's end)
    inc = [False] * m
    made, lost = [], []
    state = False
    for k in range(m):
        last = k == m - 1
        if not state and pm[k] >= on and (last or pm[k + 1] >= on):
            state = True
            made.append(s[k])
        elif state and pm[k] < off and all(pm[q] < off for q in range(k, min(m, k + LOST_FRAMES))):
            state = False
            lost.append(s[k])
        inc[k] = state
    ds = [s[k + 1] - s[k] for k in range(m - 1) if s[k + 1] - s[k] > 1e-9]
    out["contact"] = {"made": [_r(x, 3) for x in made], "lost": [_r(x, 3) for x in lost],
                      "unc": _r(_median(ds), 3) if ds else 0.0}
    C = [k for k in range(m) if inc[k]]
    jit_c = _mad_sigma([push[C[j + 1]] - push[C[j]] for j in range(len(C) - 1) if C[j + 1] == C[j] + 1]) / math.sqrt(2) \
        if len(C) > 5 else jitter
    spike_lvl = max(SPIKE_N, SPIKE_K * max(jitter, jit_c))
    spikes = {k for k in range(m) if abs(push[k] - pm[k]) > spike_lvl}
    Cs = [k for k in C if k not in spikes]
    out["push_n"] = _stats([push[k] for k in Cs])
    out["side_n"] = _stats([side[k] for k in Cs])
    # grip ratio: the sliding contact frames when the hand slid across the press direction, else every contact frame
    slide = []
    for k in Cs:
        if k == 0:
            continue
        a, b = frames[idx[k - 1]], frames[idx[k]]
        if a.get("p") is None or b.get("p") is None:
            continue
        d = [x - y for x, y in zip(vec(b["p"]), vec(a["p"]))]
        lat = _norm([d[i] - _dot(d, u) * u[i] for i in range(3)])
        dt = _f(b.get("t") or 0.0) - _f(a.get("t") or 0.0)
        if dt > 0 and 1e3 * lat / dt >= SLIDE_MM_S:
            slide.append(k)
    use = slide if len(slide) >= MIN_SLIDE_FRAMES else Cs
    gr = None
    if use:
        P, S = [push[k] for k in use], [side[k] for k in use]
        mp, ms = _mean(P), _mean(S)
        if mp > off:
            r = ms / mp
            up, us = _sem(P), _sem(S)
            gr = {"value": _r(r, 3), "unc": _r(abs(r) * math.sqrt((up / mp) ** 2 + ((us / ms) ** 2 if ms > 1e-9 else 0.0)), 3),
                  "sliding": use is slide}
    out["grip_ratio"] = gr
    # stiffness: the loading segment of the first contact (push against the hand's position along the press, mm)
    st = None
    if made and Cs:
        k0 = next(k for k in range(m) if inc[k])
        lvl = LOADING_FRAC * _median([push[k] for k in Cs])
        k1 = next((k for k in range(k0, m) if not inc[k] or pm[k] >= lvl), m - 1)
        if not inc[k1]:
            k1 -= 1
        seg = [k for k in range(k0, k1 + 1) if k not in spikes and frames[idx[k]].get("x") is not None]
        if len(seg) >= 3:
            xs = [1e3 * _f(frames[idx[k]]["x"]) for k in seg]
            if max(xs) - min(xs) >= 0.05:
                fit = _slope(xs, [push[k] for k in seg])
                if fit is not None:
                    st = {"value": _r(fit[0], 2), "unc": _r(fit[1], 2)}
    out["stiffness_n_per_mm"] = st
    # gave way: the (median) push falling suddenly over a short travel while in contact
    lvl_drop = max(GAVE_MIN_N, GAVE_K * jit_c)
    gave = []
    k, start = 1, 0
    while k < m:
        js = [j for j in range(max(start, k - GAVE_FRAMES), k) if 1e3 * (path[k] - path[j]) <= GAVE_MM and inc[j]]
        if js:
            j = max(js, key=lambda q: pm[q])
            a = pm[j]
            d = a - pm[k]
            low = a - max(lvl_drop, GAVE_FRAC * a)
            if a >= on and pm[k] <= low and (k + 1 >= m or pm[k + 1] <= low):
                b = k
                while (b + 1 < m and pm[b + 1] < pm[b] and b + 1 - j <= 2 * GAVE_FRAMES
                       and 1e3 * (path[b + 1] - path[j]) <= 2 * GAVE_MM):
                    b += 1
                j0 = max(q for q in range(j, k) if pm[q] >= a - 0.5 * d)   # where the fall began
                gave.append({"at": _r(s[j0], 3), "from_n": _r(a), "drop_n": _r(a - pm[b]),
                             "over_mm": _r(1e3 * (path[b] - path[j0]), 1), "unc_n": _r(math.sqrt(2) * jit_c)})
                start, k = b, b + 1
                continue
        k += 1
    out["gave_way"] = gave
    # the weight the hand carries: free frames before the first contact against a free reading after the move
    lc = None
    sig = sig_free if sig_free is not None else jitter
    touching = bool(load and (load.get("end_touching") or float(load.get("end_push") or 0.0) >= on))
    if load and load.get("start") and load.get("end") is not None and not touching:
        w0 = [float(x) for x in load["start"]]
        u0 = _sd(w0) / math.sqrt(len(w0)) if len(w0) > 1 else sig
        u1 = math.sqrt(float(load.get("end_spread") or 0.0) ** 2 + sig ** 2)
        lc = {"value": _r(float(load["end"]) - _mean(w0)), "unc": _r(math.sqrt(u0 ** 2 + u1 ** 2))}
    out["load_change_n"] = lc
    out["reading"] = {"noise_n": _r(sig_free if sig_free is not None else jitter), "repeats": len(frames) - m,
                      "spikes": len(spikes)}
    return out


def carried(force_world) -> float:
    """The weight the hand carries from a raw (not zeroed) wrist load in the bench frame: the load's downward part."""
    return -float(list(force_world)[2])


def format_block(ph: dict) -> str:
    """The physics block as one compact text (the shift log's style: a Python dict, rounded)."""
    return repr(ph)
