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
                 half_w: float = FINGER_HALF_Y, inset: float = 0.01, res: float = 0.002):
    """The TCP's xy for a turn-back push along u. The flat finger face (half_w either side of the TCP) meets the item at
    the rearmost point of its footprint within the face's span. A push there acts at that point's lateral offset s, so
    it turns the item by -s (torque -s F): to turn back an item whose yaw error is err, the contact must be on the side
    s of the same sign as err. Of the TCP lateral offsets whose contact is on that side and at least `inset` inside the
    footprint's lateral extent, the one with the longest lever. For a wide item square-ish across the push this is its
    rearmost corner; for a long item along the push it is on its long side, not its rear end (pushing the rear end
    would turn it further). err = 0: the rearmost corner. -> (x, y) or None."""
    v = perp(u)
    ks = [(dot((k[0] - c[0], k[1] - c[1]), u), dot((k[0] - c[0], k[1] - c[1]), v)) for k in corners(c, major, minor, yaw)]
    smin, smax = min(k[1] for k in ks), max(k[1] for k in ks)
    n = max(2, int((smax - smin) / res) + 1)
    grid = [smin + (smax - smin) * i / (n - 1) for i in range(n)]
    prof = [(sg, rear_profile(c, u, major, minor, yaw, sg)) for sg in grid]
    prof = [(sg, t) for sg, t in prof if t is not None]
    if abs(err) < 1e-9:
        t, s = rearmost_corner(c, u, major, minor, yaw)
        lat = s - math.copysign(min(inset, abs(s)), s)
        back = -t + face + gap
        return c[0] - u[0] * back + v[0] * lat, c[1] - u[1] * back + v[1] * lat
    sign = 1.0 if err > 0 else -1.0
    best = None
    for i in range(n):
        lat = smin + (smax - smin) * i / (n - 1)
        win = [(sg, t) for sg, t in prof if lat - half_w <= sg <= lat + half_w]
        if not win:
            continue
        sc, tc = min(win, key=lambda q: q[1])
        if sign * sc <= 0 or sc < smin + inset or sc > smax - inset:
            continue
        if best is None or sign * sc > sign * best[1]:
            best = (lat, sc, tc)
    if best is None:
        return None
    lat, sc, tc = best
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
