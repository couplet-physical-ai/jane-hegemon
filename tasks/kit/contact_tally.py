"""ONE tally of a physics step's full contact report (jh-l12-delivered2, overseer ruling Nov 29): the impulse sum and its
moment per contact header, every contact point and friction anchor counted ONCE.

    for hd, J, xJ, info in pair_tally(headers, data, anchors, want=lambda hd: <is this pair mine>):
        f = J / h on actor0 (+), on actor1 (-);  x x f = xJ / h (about the world origin)

``headers, data, anchors`` = omni.physx ``get_full_contact_report()`` (contact event headers, contact points, friction
anchors). Stdlib only, no Isaac import: tasks/kit/delivered.py ``contact_sums`` and the lab's wrist F/T
(robots/lab_autonomy/wrist_sense.py ``contact_sums``) both call it unchanged, the same file copied.

What it guards against (each case counted in ``info``):
- ``dup``: a contact point or anchor already counted this step: the same data index reached by two headers (overlapping
  ranges), or a point (position and impulse identical to the last bit) that another header of the same actor pair
  already gave. A report that lists one contact twice would otherwise be summed twice;
- ``miss``: the header announces friction anchors that the anchor buffer does not hold (not the step's first full read):
  its friction is NOT in the sum;
- ``anchorless``: loaded normal points and no friction anchor at all (that pair's friction is not in the sum).
Impulse sign: PhysX's normal points from shape 1 to shape 0, so the impulse acts on actor0 as +J and on actor1 as -J.
"""
from __future__ import annotations

from typing import Callable, Iterable


def _key(d) -> tuple:
    p, j = d.position, d.impulse
    return (float(p[0]), float(p[1]), float(p[2]), float(j[0]), float(j[1]), float(j[2]))


def pair_tally(headers: Iterable, data, anchors, want: Callable | None = None) -> list:
    """-> [(header, J (3-tuple, the impulse sum on actor0), xJ (3-tuple, sum x x J about the world origin), info)] for
    every header ``want(header)`` accepts (all when None). ``info``: {"pts", "anc" (counted), "dup" (skipped as already
    counted), "miss" (anchors announced but absent), "anchorless" (loaded points, no anchor)}. Each point / anchor of the
    step counts at most once."""
    out = []
    na = len(anchors) if anchors is not None else 0
    used_p, used_a, seen = set(), set(), {}
    for hd in headers or ():
        if want is not None and not want(hd):
            continue
        a0, a1 = hd.actor0, hd.actor1
        sk = seen.setdefault((a0, a1) if a0 <= a1 else (a1, a0), set())
        J = [0.0, 0.0, 0.0]
        T = [0.0, 0.0, 0.0]
        info = {"pts": 0, "anc": 0, "dup": 0, "miss": False, "anchorless": False}
        o, n = int(hd.contact_data_offset), int(hd.num_contact_data)
        fo = int(getattr(hd, "friction_anchors_offset", 0) or 0)
        fn = int(getattr(hd, "num_friction_anchors_data", 0) or 0)
        info["miss"] = bool(fn) and fo + fn > na
        loaded = False
        srcs = [(data, range(o, o + n), used_p, "p")]
        if fn and not info["miss"]:
            srcs.append((anchors, range(fo, fo + fn), used_a, "a"))
        mine = set()
        for src, rng, used, kind in srcs:
            for i in rng:
                d = src[i]
                k = (kind,) + _key(d)
                if i in used or k in sk:   # an index or a point another header of this actor pair already gave
                    info["dup"] += 1
                    continue
                used.add(i)
                mine.add(k)
                j0, j1, j2 = k[4], k[5], k[6]
                x0, x1, x2 = k[1], k[2], k[3]
                J[0] += j0
                J[1] += j1
                J[2] += j2
                T[0] += x1 * j2 - x2 * j1
                T[1] += x2 * j0 - x0 * j2
                T[2] += x0 * j1 - x1 * j0
                if kind == "p":
                    info["pts"] += 1
                    loaded = loaded or (j0 != 0.0 or j1 != 0.0 or j2 != 0.0)
                else:
                    info["anc"] += 1
        sk |= mine
        info["anchorless"] = loaded and fn == 0
        out.append((hd, (J[0], J[1], J[2]), (T[0], T[1], T[2]), info))
    return out
