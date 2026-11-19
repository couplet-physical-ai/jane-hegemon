"""Geometry of the kit's slide branch (push an item along its support without a grasp; routine_cfg `slide`).

Plain math (no numpy), so the unit tests run anywhere (tasks/kit/tests/test_slide.py). tasks/kit/routine.py uses it:

- the push line: from the item's centre toward the `to` region's centre (or a fixed `dir_deg`), a unit vector u in the
  support plane; v = u turned +90 degrees;
- the contact pose: the closed hand behind the item on that line, its leading finger face `gap` behind the item's rear
  face, so a push along u goes through the item's centre;
- the snag detector: the item's yaw past `yaw_tol_deg` from its reference (the `to` region's `yaw_deg`, else its yaw
  when the slide began), or under `min_progress_m` of travel along u in two pushes in a row;
- the turn back (the teacher's recovery, withheld in the mainline): the flat finger face meets the item at the
  rearmost point of the footprint within its span, on the side whose push turns the item back (the side of the yaw
  error's sign); for a wide item that is its rearmost corner, for a long item along the push its long side.

Yaws are radians of the item's major (longer) top-face axis, which a perceived cuboid gives modulo pi; a footprint
within 15 % of square gives it modulo pi/2.
"""
from __future__ import annotations

import math

# The closed gripper's footprint in the hand frame (x = the hand's forward axis, y = the closing axis): the collision
# hulls left/right_finger_c0 of the lab's OpenYAM model closed (finger_q = 0) form one flat vertical face at hand
# x = +0.0245 m, 67 mm wide (y +-0.0336 m), from the fingertips 7.8 cm up. That front face leads every push. The back
# of the fingers is slanted (at the tips it is at hand x = +0.006, higher up at -0.0245), so a push led by it meets the
# item high up, with the upper blade only (Isaac probe, Nov 19: 1 cm of travel per 4.5 cm of hand travel).
FINGER_HALF_X = 0.0245
FINGER_HALF_Y = 0.0336


def unit(dx: float, dy: float) -> tuple[float, float]:
    n = math.hypot(dx, dy)
    if n < 1e-9:
        raise ValueError("zero-length direction")
    return dx / n, dy / n


def perp(u) -> tuple[float, float]:
    """u turned +90 degrees."""
    return -u[1], u[0]


def dot(a, b) -> float:
    return a[0] * b[0] + a[1] * b[1]


def push_dir(c, to_c, dir_deg: float | None = None) -> tuple[float, float]:
    """The push direction: fixed (`dir_deg`, degrees in the frame of c and to_c) or from the item's centre c toward
    the target centre to_c."""
    if dir_deg is not None:
        a = math.radians(float(dir_deg))
        return math.cos(a), math.sin(a)
    return unit(to_c[0] - c[0], to_c[1] - c[1])


def half_extent(major: float, minor: float, yaw: float, u) -> float:
    """Half the extent along u of a rectangle major x minor whose major axis is at `yaw`."""
    th = math.atan2(u[1], u[0]) - yaw
    return 0.5 * (major * abs(math.cos(th)) + minor * abs(math.sin(th)))


def face_offset(rel_yaw: float) -> float:
    """How far ahead of the TCP (along the push) the closed fingers reach when the hand's x axis is at `rel_yaw` from
    the push direction: the support function of the closed-finger footprint."""
    return FINGER_HALF_X * abs(math.cos(rel_yaw)) + FINGER_HALF_Y * abs(math.sin(rel_yaw))


def contact_xy(c, u, major: float, minor: float, yaw: float, face: float, gap: float, lateral: float = 0.0):
    """The TCP's xy for a push along u through the item's centre (shifted `lateral` m along v): the leading finger
    face `gap` m behind the item's rear face."""
    e = half_extent(major, minor, yaw, u)
    v = perp(u)
    back = e + face + gap
    return c[0] - u[0] * back + v[0] * lateral, c[1] - u[1] * back + v[1] * lateral


def wrap_axis(a: float, period: float) -> float:
    """a wrapped to (-period/2, period/2]."""
    r = math.fmod(a + period / 2, period)
    if r <= 0:
        r += period
    return r - period / 2


def axis_period(major: float, minor: float) -> float:
    """The period of a perceived footprint's yaw: pi for a clear long axis, pi/2 for a near-square one."""
    return math.pi / 2 if major < 1.15 * max(minor, 1e-9) else math.pi


def yaw_err(yaw: float, ref: float, major: float, minor: float) -> float:
    """The item's yaw minus its reference, wrapped to its footprint's symmetry (rad)."""
    return wrap_axis(yaw - ref, axis_period(major, minor))


def corners(c, major: float, minor: float, yaw: float) -> list[tuple[float, float]]:
    ea = (math.cos(yaw), math.sin(yaw))
    eb = perp(ea)
    out = []
    for sa in (-1, 1):
        for sb in (-1, 1):
            out.append((c[0] + sa * ea[0] * major / 2 + sb * eb[0] * minor / 2,
                        c[1] + sa * ea[1] * major / 2 + sb * eb[1] * minor / 2))
    return out


def rearmost_corner(c, u, major: float, minor: float, yaw: float):
    """The corner furthest back along u: (its offset along u (<= 0), its offset along v)."""
    v = perp(u)
    best = None
    for k in corners(c, major, minor, yaw):
        d = (k[0] - c[0], k[1] - c[1])
        t, s = dot(d, u), dot(d, v)
        if best is None or t < best[0] - 1e-9:
            best = (t, s)
    return best


def rear_profile(c, u, major: float, minor: float, yaw: float, s: float) -> float | None:
    """How far back along u (relative to the centre) the item's footprint reaches at lateral offset s (along v): the
    smallest t of the rectangle's points on the line {t u + s v}; None when the line misses it."""
    ea = (math.cos(yaw), math.sin(yaw))
    eb = perp(ea)
    v = perp(u)
    # the rectangle |p.ea| <= major/2, |p.eb| <= minor/2 with p = t u + s v: an interval in t (slab intersection)
    lo, hi = -math.inf, math.inf
    for e, h in ((ea, major / 2), (eb, minor / 2)):
        a, b = dot(u, e), s * dot(v, e)
        if abs(a) < 1e-12:
            if abs(b) > h:
                return None
            continue
        t1, t2 = (-h - b) / a, (h - b) / a
        lo, hi = max(lo, min(t1, t2)), min(hi, max(t1, t2))
    return lo if lo <= hi else None


def turn_contact(c, u, major: float, minor: float, yaw: float, face: float, gap: float, err: float = 0.0,
                 half_w: float = FINGER_HALF_Y, inset: float = 0.01, res: float = 0.002, mu: float = 0.4):
    """The TCP's xy for a turn-back push along u. The flat finger face (half_w either side of the TCP) meets the item at
    the rearmost point of its footprint within the face's span. Where that point is inside the span, an item corner
    (or a face square to the push) meets the flat finger face and the push force is along u; where it is at the
    span's end, the finger's edge meets a slanted item side and the force is along that side's inward normal (turned
    toward u by at most the friction angle, atan mu). Of the TCP lateral offsets whose contact is at least `inset`
    inside the footprint's lateral extent, the one with the largest turn-back torque (its torque against the yaw error
    err) per unit of push (force . u >= 0.3). When the rearmost corner itself is on the turn-back side (a wide item
    across the push) it is used directly, on the flat face; a long item along the push gets the front half of its long side (pushing its rear end would turn it further: Isaac probe,
    a 240 mm bar went 28 -> 58 deg). err = 0: the rearmost corner. -> (x, y) or None."""
    v = perp(u)
    ks = [(dot((k[0] - c[0], k[1] - c[1]), u), dot((k[0] - c[0], k[1] - c[1]), v)) for k in corners(c, major, minor, yaw)]
    smin, smax = min(k[1] for k in ks), max(k[1] for k in ks)
    t, s = rearmost_corner(c, u, major, minor, yaw)
    if abs(err) < 1e-9 or s * err > 0:
        # the rearmost corner is on the side whose push turns the item back: it goes on the flat finger face, `inset`
        # in from the face's end (what squared a 30-deg tote in Isaac: 34 -> 8 deg in 7 pushes)
        lat = s - math.copysign(min(inset, abs(s)), s)
        back = -t + face + gap
        return c[0] - u[0] * back + v[0] * lat, c[1] - u[1] * back + v[1] * lat
    n = max(3, int((smax - smin) / res) + 1)
    prof = []
    for i in range(n):
        sg = smin + (smax - smin) * i / (n - 1)
        t = rear_profile(c, u, major, minor, yaw, sg)
        if t is not None:
            prof.append((sg, t))
    if len(prof) < 3:
        return None
    sign = 1.0 if err > 0 else -1.0
    fa = math.atan(mu)
    best = None
    for i in range(n):
        lat = smin + (smax - smin) * i / (n - 1)
        idx = [j for j, (sg, _) in enumerate(prof) if lat - half_w <= sg <= lat + half_w]
        if not idx:
            continue
        j = min(idx, key=lambda q: prof[q][1])
        sc, tc = prof[j]
        if sc < smin + inset or sc > smax - inset:
            continue
        if idx[0] < j < idx[-1] or (j in (0, len(prof) - 1)):
            fu, fv = 1.0, 0.0                       # a corner (or a square face) on the flat finger face
        else:                                       # the finger's edge on a slanted side: along its inward normal
            j0, j1 = max(0, j - 1), min(len(prof) - 1, j + 1)
            slope = (prof[j1][1] - prof[j0][1]) / max(1e-9, prof[j1][0] - prof[j0][0])
            nu, nv = 1.0, -slope
            nn = math.hypot(nu, nv)
            nu, nv = nu / nn, nv / nn
            ang = math.acos(max(-1.0, min(1.0, nu)))
            rot = min(ang, fa)                      # friction turns the force toward u
            sgn = 1.0 if nv > 0 else -1.0
            th = math.atan2(nv, nu) - sgn * rot
            fu, fv = math.cos(th), math.sin(th)
        if fu < 0.3:
            continue
        tau = tc * fv - sc * fu                     # r x F, (u, v) frame
        score = -sign * tau * fu
        if score <= 0:
            continue
        if best is None or score > best[0]:
            best = (score, lat, tc)
    if best is None:
        return None
    _, lat, tc = best
    back = -tc + face + gap
    return c[0] - u[0] * back + v[0] * lat, c[1] - u[1] * back + v[1] * lat


def in_box(p, center, half, yaw: float = 0.0) -> bool:
    """p inside the rectangle centre +- half, turned by yaw (rad)."""
    d = (p[0] - center[0], p[1] - center[1])
    ex = (math.cos(yaw), math.sin(yaw))
    return abs(dot(d, ex)) <= half[0] and abs(dot(d, perp(ex))) <= half[1]


class SnagDetector:
    """The slide's snag check, fed after every look: `turned` when the item's yaw is past `tol` (rad) from its
    reference, `stuck` when two pushes in a row each moved it less than `min_progress` m along the push (a push that
    asked for less than `min_push` m does not count either way)."""

    def __init__(self, tol: float, min_progress: float = 0.005, min_push: float = 0.01, runs: int = 2):
        self.tol, self.min_progress, self.min_push, self.runs = float(tol), float(min_progress), float(min_push), int(runs)
        self.slow = 0

    def check(self, err: float, progress: float | None = None, pushed: float | None = None) -> str | None:
        if abs(err) > self.tol:
            return "turned"
        if progress is None or pushed is None or pushed < self.min_push:
            return None
        self.slow = self.slow + 1 if progress < self.min_progress else 0
        return "stuck" if self.slow >= self.runs else None

    def reset(self) -> None:
        self.slow = 0
