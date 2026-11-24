"""Era 2 family 1, the first-time fit classes (D99 note 5): fits a top-down placement into a lead-in cannot make.

Built on tasks/kit/insertion.py (the exact-box sockets, the contact offsets, the `inserted` referee); nothing there
changes. Two classes:

- **Keyed** (`keyed_socket_boxes`): a square part with a key rib along one face goes into a square bore with a keyway
  notch in one wall. It enters at ONE yaw only (symmetry 360). At any other yaw the key's end lands on the bore's
  top and the part stops about `key_lift` deep (fits_phys.py checks both). The rib is a second box collider of the
  part; the keyway is the bore wall split around the notch plus a box behind it, so the socket stays exact boxes.
- **Sideways** (`orb_boxes` with `rpy`, `measure_axis`): the same chamfered rectangular hole turned so its axis is
  horizontal (a receptacle on an upright panel). The part lies on its side and is pushed in along the axis, held, its
  weight on the hand. `measure_axis` reads depth, lateral offset, tilt and roll in any socket orientation, the part's
  long axis given (`part_axis`: "x" for a part modelled lying along its local x).

Ground truth `kind: "inserted"` with `mouth_rpy_deg` and/or `part_axis` goes through `measure_axis`; without them it
is insertion.measure, unchanged. `score()` = insertion.score plus that.
No limits anywhere: nothing here clamps a joint, a speed, a force or the workspace.
"""
from __future__ import annotations

import math

import numpy as np

from . import insertion as I


def own_key_free(fc: dict | None) -> dict | None:
    """A fit block for insertion.fit_of: a `key` that is not the kit's keyed-fit schema (no "y"; 60a926b) is a task
    routine's own block (fits_routine.KeyedFit's rib {w, d, lift, ...}) and is left out, so fit_of builds the plain Fit
    (no keyed geometry) it built before 60a926b. Kit-schema keys (the step-1 insertion tasks) pass through unchanged."""
    if not fc or not isinstance(fc.get("key"), dict) or "y" in fc["key"]:
        return fc
    return {k: v for k, v in fc.items() if k != "key"}


def _own_keys_free(meta: dict) -> dict:
    """meta with own_key_free applied to routine_cfg.fit and to every check's inline fit (the same dict when none)."""
    rc = meta.get("routine_cfg") or {}
    gc = meta.get("gt_cfg") or {}
    fc = rc.get("fit")
    chk = gc.get("checks") or []
    new_fc = own_key_free(fc) if isinstance(fc, dict) else fc
    new_chk = [({**c, "fit": own_key_free(c["fit"])} if isinstance(c.get("fit"), dict) else c) for c in chk]
    if new_fc is fc and all(a is b or a.get("fit") is b.get("fit") for a, b in zip(new_chk, chk)):
        return meta
    return {**meta, "routine_cfg": {**rc, "fit": new_fc}, "gt_cfg": {**gc, "checks": new_chk}}


# ------------------------------------------------------------------------------------------------ keyed socket
def keyed_socket_boxes(f: I.Fit, key_w: float, key_d: float) -> list[dict]:
    """insertion.socket_boxes(f) with a keyway in the +x wall: a notch `key_w` wide (across y, centred) and `key_d`
    deep (into the wall from the hole's +x face), from the mouth to the hole's floor. The +x side's boxes (wall,
    wall_top, chamfer: all span y across the side) are split around |y| < key_w / 2, and a box fills the wall behind
    the notch (x from the hole face + key_d to the wall's outer face, the hole's full depth)."""
    X, Y = f.hole
    if key_d >= f.wall or key_d <= f.chamfer:
        raise ValueError("keyway depth must be deeper than the chamfer and thinner than the wall")
    if key_w >= Y:
        raise ValueError("keyway wider than the hole")
    out = []
    for bx in I.socket_boxes(f):
        if bx["role"] == "base" or bx["at"][0] <= X / 2 - 1e-9 or abs(bx["at"][1]) > 1e-9 or bx["size"][1] <= Y:
            out.append(bx)
            continue
        L = bx["size"][1]
        part = (L / 2 - key_w / 2)
        for s in (1, -1):
            out.append({**bx, "size": [bx["size"][0], part, bx["size"][2]],
                        "at": [bx["at"][0], s * (key_w / 2 + part / 2), bx["at"][2]], "role": bx["role"] + "_split"})
    h = X / 2
    out.append({"size": [f.wall - key_d, key_w, f.depth], "at": [h + key_d + (f.wall - key_d) / 2, 0.0, -f.depth / 2],
                "rpy_deg": [0, 0, 0], "role": "keyway_back"})
    return out


def solid_at_boxes(boxes: list[dict], xyz) -> bool:
    p = np.asarray(xyz, float)
    for bx in boxes:
        R = I._rot(bx["rpy_deg"])
        loc = R.T @ (p - np.asarray(bx["at"], float))
        if np.all(np.abs(loc) <= np.asarray(bx["size"]) / 2 + 1e-12):
            return True
    return False


def orb_boxes(boxes: list[dict], at, color: str, rpy_deg=(0.0, 0.0, 0.0), visual: bool = True, name: str = "fit",
              indent: str = "  ") -> str:
    """OrbLang lines (inside a static `part`) for socket boxes (socket frame) placed with the mouth's centre at `at`
    (part frame) and the socket frame turned by rpy_deg (XYZ, R = Rz Ry Rx). A sideways receptacle: rpy (0, -90, 0)
    turns the hole's axis (socket +z, out of the mouth) to world -x, so the mouth faces -x and the part goes in +x."""
    Rs = I._rot(rpy_deg)
    lines = []
    for bx in boxes:
        p = np.asarray(at, float) + Rs @ np.asarray(bx["at"], float)
        rpy = I.rpy_of(Rs @ I._rot(bx["rpy_deg"]))
        geo = (f'size = [{I._n(bx["size"][0])}, {I._n(bx["size"][1])}, {I._n(bx["size"][2])}] m '
               f'at = [{I._n(p[0])}, {I._n(p[1])}, {I._n(p[2])}] m')
        if any(abs(v) > 1e-9 for v in rpy):
            geo += f' rpy = [{I._n(rpy[0], 4)}, {I._n(rpy[1], 4)}, {I._n(rpy[2], 4)}] deg'
        tag = f"   # {name} socket {bx['role']}"
        if visual:
            lines.append(f'{indent}visual "box" {{ {geo} color = "{color}" }}{tag}')
        lines.append(f'{indent}collision "box" {{ {geo} }}')
    return "\n".join(lines)


# ------------------------------------------------------------------------------------------------ ground truth
_PERM = {"z": [0, 1, 2], "x": [1, 2, 0], "y": [2, 0, 1]}   # the part's local axes as (across a, across b, along)


def measure_axis(f: I.Fit, T_part: np.ndarray, mouth_xyz, mouth_rpy_deg=(0.0, 0.0, 0.0), part_axis: str = "z") -> dict:
    """insertion.measure for any socket orientation and part modelling: the socket frame is R(mouth_rpy_deg) at the
    mouth's centre (its +z out of the mouth, the hole along -z); the part's local `part_axis` is the fit's axis and
    f.part = (across a, across b, along) in the cyclic order of _PERM (x-axis part: (y, z, x))."""
    Rs = I._rot(mouth_rpy_deg)
    Rp = T_part[:3, :3][:, _PERM[part_axis]]
    loc_R = Rs.T @ Rp
    loc_p = Rs.T @ (T_part[:3, 3] - np.asarray(mouth_xyz, float))
    ax = loc_R[:, 2]
    if ax[2] < 0:
        ax = -ax
    tilt = math.degrees(math.acos(max(-1.0, min(1.0, float(ax[2])))))
    bottom_z = loc_p[2] - abs(float(loc_R[2, 2])) * f.part[2] / 2 - 0.5 * (
        abs(float(loc_R[2, 0])) * f.part[0] + abs(float(loc_R[2, 1])) * f.part[1])
    yaw = math.degrees(math.atan2(loc_R[1, 0], loc_R[0, 0]))
    sym = f.symmetry_deg
    yaw_err = abs((yaw + sym / 2) % sym - sym / 2)
    return {"depth": float(-bottom_z), "lateral": float(math.hypot(loc_p[0], loc_p[1])),
            "dx": float(loc_p[0]), "dy": float(loc_p[1]), "tilt_deg": float(tilt), "yaw_err_deg": float(yaw_err)}


def score(bench, meta: dict, kit: dict | None = None, track: dict | None = None) -> dict:
    """insertion.score, with `inserted` checks that carry `mouth_rpy_deg` or `part_axis` measured by measure_axis
    (others exactly as insertion.score measures them)."""
    from openyam_bench.geometry import Pose

    from . import gt as G

    meta = _own_keys_free(meta)
    checks_all = (meta.get("gt_cfg") or {}).get("checks") or []
    axis_checks = [c for c in checks_all if c.get("kind") == "inserted" and ("mouth_rpy_deg" in c or "part_axis" in c
                   or "mouth_rpy_deg" in (c["fit"] if isinstance(c.get("fit"), dict) else (meta.get("routine_cfg") or {}).get("fit", {}))
                   or "part_axis" in (c["fit"] if isinstance(c.get("fit"), dict) else (meta.get("routine_cfg") or {}).get("fit", {})))]
    if not axis_checks:
        return I.score(bench, meta, kit, track)
    names = {c["name"] for c in axis_checks}
    plain = {**meta, "gt_cfg": {**(meta.get("gt_cfg") or {}), "checks": [c for c in checks_all if c.get("name") not in names]}}
    out = I.score(bench, plain, kit, track)
    got = dict(out["checks"])
    S_W = Pose.from_list(bench.description.stage_from_world).matrix
    fits = dict(out["objects"].get("_fit") or {})
    for c in axis_checks:
        if c.get("conditions") and (kit or {}).get("condition") not in c["conditions"]:
            continue
        try:
            fc = c["fit"] if isinstance(c["fit"], dict) else (meta.get("routine_cfg") or {})["fit"]
            f = I.fit_of(fc)
            T, _ = G._stage_pose(bench, S_W, c["object"])
            m = measure_axis(f, T, c.get("mouth") or fc["mouth"], c.get("mouth_rpy_deg", fc.get("mouth_rpy_deg", (0, 0, 0))),
                             c.get("part_axis", fc.get("part_axis", "z")))
            ok = I.seated(f, m, {**fc, **c})
            fits[c["name"]] = {k: round(v, 5) for k, v in m.items()}
        except Exception as e:  # noqa: BLE001 - an unreadable check fails (recorded)
            ok = False
            out["objects"].setdefault("_errors", {})[c["name"]] = repr(e)
        got[c["name"]] = bool(ok)
    order = [c["name"] for c in checks_all if not (c.get("conditions") and (kit or {}).get("condition") not in c["conditions"])]
    checks = [[n, bool(got.get(n, False))] for n in order]
    if fits:
        out["objects"]["_fit"] = fits
    out["checks"] = checks
    out["success"] = bool(checks) and all(v for _, v in checks)
    return out


# ------------------------------------------------------------------------------------------------ hung on a peg
def hung_measure(T_part: np.ndarray, c: dict) -> dict:
    """A part with a through hole (its axis the part's local y, centre `hole_center` in the part frame, half extents
    `hole_half` = [x, z]) on a peg (a straight bar from `peg_root` along `peg_dir`, `peg_len` long, `peg_half` its
    half width): where the peg's axis crosses the part's mid-plane (local y = 0), in the hole's frame, and how far along
    the peg that is (0 = the root, peg_len = the tip)."""
    R, p = T_part[:3, :3], T_part[:3, 3]
    root = np.asarray(c["peg_root"], float)
    d = np.asarray(c["peg_dir"], float)
    d = d / np.linalg.norm(d)
    lr, ld = R.T @ (root - p), R.T @ d
    if abs(ld[1]) < 1e-6:
        return {"along": float("nan"), "hx": float("inf"), "hz": float("inf"), "cross_deg": 90.0}
    t = -lr[1] / ld[1]
    q = lr + t * ld - np.asarray(c.get("hole_center", [0, 0, 0]), float)
    cross = math.degrees(math.acos(min(1.0, abs(float(ld[1])))))
    return {"along": float(t), "hx": float(q[0]), "hz": float(q[2]), "cross_deg": float(cross)}


def hung_ok(m: dict, c: dict) -> bool:
    """The peg's axis inside the hole (so the peg passes through it), between the peg's root and tip."""
    hx, hz = (float(v) for v in c["hole_half"])
    return (0.0 <= m["along"] <= float(c["peg_len"]) and abs(m["hx"]) < hx and abs(m["hz"]) < hz
            and m["cross_deg"] <= float(c.get("max_cross_deg", 60.0)))


_score_axis = score


def score(bench, meta: dict, kit: dict | None = None, track: dict | None = None) -> dict:  # noqa: F811
    """The inserted kinds (above) plus kind "hung" ({"name", "kind": "hung", "object", "peg_root", "peg_dir",
    "peg_len", "peg_half", "hole_center", "hole_half"}): the peg passes through the part's hole, between its root and
    its tip. The numbers go to objects["_hung"]."""
    from openyam_bench.geometry import Pose

    from . import gt as G

    checks_all = (meta.get("gt_cfg") or {}).get("checks") or []
    hung = [c for c in checks_all if c.get("kind") == "hung"]
    if not hung:
        return _score_axis(bench, meta, kit, track)
    names = {c["name"] for c in hung}
    plain = {**meta, "gt_cfg": {**(meta.get("gt_cfg") or {}), "checks": [c for c in checks_all if c.get("name") not in names]}}
    out = _score_axis(bench, plain, kit, track)
    got = dict(out["checks"])
    S_W = Pose.from_list(bench.description.stage_from_world).matrix
    rec = {}
    for c in hung:
        if c.get("conditions") and (kit or {}).get("condition") not in c["conditions"]:
            continue
        try:
            T, _ = G._stage_pose(bench, S_W, c["object"])
            m = hung_measure(T, c)
            ok = hung_ok(m, c)
            if c.get("negate"):   # the part must NOT be on the peg (an old one taken off)
                ok = not ok
            rec[c["name"]] = {k: round(v, 5) for k, v in m.items()}
        except Exception as e:  # noqa: BLE001 - an unreadable check fails (recorded)
            ok = False
            out.setdefault("objects", {}).setdefault("_errors", {})[c["name"]] = repr(e)
        got[c["name"]] = bool(ok)
    order = [c["name"] for c in checks_all if not (c.get("conditions") and (kit or {}).get("condition") not in c["conditions"])]
    checks = [[n, bool(got.get(n, False))] for n in order]
    out.setdefault("objects", {})["_hung"] = rec
    out["checks"] = checks
    out["success"] = bool(checks) and all(v for _, v in checks)
    return out
