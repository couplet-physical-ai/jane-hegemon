#!/usr/bin/env python3
"""overlapfix: fix a task package's at-load overlaps (tools/overlapcheck.py hits) in its SOURCE, from geometry only.

    python tools/overlapfix.py --pairs <detail file> (--detail | --aggregate) [--private-log FILE] [--dry-run]
                               (<package dir>... | --tasks-dir <tasks> --select exposed|others|all)

Input: the package(s) and overlapcheck's per-pair detail: the `--private-out` file ({"tool": "overlapcheck", "results":
[...]}) or `--json-out` lines (one result per line), each result {"task", "ok", "pairs": [{"a", "b", "side_a",
"side_b", "kind", "pass", "worst_mm", "worst_at": "<condition>|<layout label>", "normal", "point", "nominal_mm":
{condition: mm}, "layouts_hit", ["by_layout"]}]}. A result is matched to a package by its id (the dir name).

What it does, per package (deterministic; the edits go to task.json `layout`, the file the hand fixes of jh-l12-overlap
9616776a edited, written back in the file's own JSON style):
1. Geometry: the package's own layers as a lane composes them (tasks.kit.stage.sublayers: the setting layer and its
   realism layers under the task's dressing key), every collider (Cube exactly; Cylinder as a circumscribed 64-sided
   prism) in its item's frame; each condition's layouts are tasks.kit.layout's own (overlapcheck's nominal + spread
   extremes, the same labels), the moving item's yaw also sampled inside its jitter range. Depths and clearances are
   separating-axis computations on the convex colliders (the PhysX narrow phase's box-box rule).
2. Cross-check: every reported pair is recomputed at its reported worst layout (and at nominal per condition); when the
   geometry does not reproduce PhysX's depth (|geo - measured| > 0.05 mm + 3 %, + the prism allowance for a cylinder)
   the package is refused (GEOM_MISMATCH): a model that does not see what PhysX saw never edits anything.
3. Class per pair, from geometry: which side moves (the side the layout places: a prop over a static / kinematic /
   jointed part; a jointed part over a static; for two props, see REL), and the contact normal turned toward it:
   - REST  (normal within 45 degrees of +z: the part is sunk into its support from above): raise its z.
   - WALL  (normal within 30 degrees of horizontal, the other side static / kinematic / jointed): move it along the
            axis of its own layout frame (x or y; a `rel` item's frame is its base's) nearest the normal (within 25
            degrees, else OBLIQUE), away from the wall.
   - REL   (normal horizontal, two props drawn independently): the second box is placed relative to the first
            (tasks.kit.layout `rel`) at the authored nominal offset, its own jitter kept; which one is "second" comes
            from the task's own layout: the one the condition adds (absent in the base layout), else the only one the
            condition overrides, else refused (REL_AMBIGUOUS). If the pair still touches, its offset is moved along
            the normal like a WALL (counted as REL shifted).
   - OTHER (refused): static-static, robot link, era-2 object, part under its neighbour (BELOW), oblique normal,
            no layout entry on the moving side, two jointed parts, unsupported shape.
   Pairs of one moving item in one layout spec form a group; its class is its deepest pair's; the move must clear
   every pair of the group.
4. Fix: the smallest move along the class direction that leaves every pair of the group at >= +0.05 mm over every
   draw of every condition the edited spec places (closed form per separating axis), rounded outward to 0.1 mm (the
   task.json grid). The spread (jitter_xy, jitter_yaw_deg) is never changed; the item's nominal stays inside every
   routine_cfg region (center / half) that held it before (RANGE); a move above max(1.25 x the measured depth along
   the move + 1 mm, ...) or 60 mm is refused (BIG_MOVE).
5. Verify (own geometry, every condition, every draw): each target pair >= +0.05 mm (less the 0.005 mm layout
   rounding), no pair of a moved item newly or further below -0.05 mm (NEW_OVERLAP), a moved item that rested on
   something still does (LOST_SUPPORT). Any refusal refuses the whole package: no edit at all.

Modes: --detail (EXPOSED packages only; refused for any package no lineage exam names): per package the classes,
edits, measured vs geometric depths and the re-checked clearances. --aggregate: counts only (packages, pairs per
class, applied, refused with reason codes, the counts the re-check must show); USD output silenced; never an id, a
path, a part name or a per-task number. --private-log FILE (0600): the per-package detail for the operator.
--dry-run: compute and report, write nothing.
Needs pxr (usd-core) and numpy (e.g. /data/jane-hegemon/scratch/jh-l12-overlapfix/venv/bin/python).
"""
from __future__ import annotations

import argparse
import ast
import copy
import json
import math
import os
import re
import sys
from collections import Counter
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

THRESH_MM = 0.05          # overlapcheck's report threshold: below -this is a hit
CLEAR_MM = 0.05           # the fix leaves each pair resting at >= +this
ROUND_ALLOW_MM = 0.006    # tasks.kit.layout rounds poses to 1e-5 m
GRID = 1e-4               # task.json layout grid (0.1 mm)
XCHK_ABS_MM, XCHK_REL = 0.05, 0.03
PRISM_N = 64
YAW_SAMPLES = 17
SUPPORT_MM = 0.2
MAX_MOVE_MM = 60.0
COS_REST = math.cos(math.radians(45))
SIN_WALL = math.sin(math.radians(30))
COS_AXIS = math.cos(math.radians(25))
CLASSES = ("REST", "WALL", "REL", "OTHER")
KINDS = ("static-static", "prop-static", "prop-prop", "articulated-link")
STATICISH = ("static", "kinematic")
# refusal codes, most fundamental first (a package's code is its first)
CODES = ("NO_DETAIL", "SCAN_FAILED", "LOAD", "FORMAT", "ROBOT", "STATIC_STATIC", "ERA2", "NO_LAYOUT_ITEM",
         "JOINTED_PAIR", "BELOW", "OBLIQUE", "REL_AMBIGUOUS", "REL_CHAIN", "REL_SCOPE", "GEOM_SHAPE", "GEOM_MISSING",
         "GEOM_MISMATCH", "JOINT_AXIS", "NOT_CLEARED", "BIG_MOVE", "RANGE", "NEW_OVERLAP", "LOST_SUPPORT", "ERROR")
COS_JOINT = math.cos(math.radians(5))


class Refuse(Exception):
    def __init__(self, code: str, why: str = ""):
        super().__init__(f"{code}: {why}")
        self.code, self.why = code, why


# ------------------------------------------------------------------------------------------------ input (stdlib)
def load_detail(path: Path) -> dict:
    """{task id: result} from an overlapcheck --private-out file or --json-out lines."""
    text = Path(path).read_text()
    out = {}
    try:
        doc = json.loads(text)
        rows = doc["results"] if isinstance(doc, dict) else doc
    except ValueError:
        rows = [json.loads(x) for x in text.splitlines() if x.strip()]
    for r in rows:
        if isinstance(r, dict) and r.get("task"):
            out[str(r["task"])] = r
    return out


def hit_pairs(result: dict, threshold_mm: float = THRESH_MM) -> list[dict]:
    return [p for p in result.get("pairs") or [] if float(p.get("worst_mm", 0.0)) < -threshold_mm]


def owner(path: str) -> tuple[str, str]:
    """(root kind, item name) of a collider path: ('props', item) / ('era2', item) / ('setting', item) / ('cell', '')."""
    p = path.split("/")
    if len(p) > 3 and p[1] == "World":
        if p[2] == "Props":
            return ("props", p[3]) if p[3] != "dressing" else ("dressing", p[4] if len(p) > 4 else "")
        if p[2] == "Era2":
            return "era2", p[3]
        if p[2] == "Setting":
            return "setting", p[3]
        if p[2] == "Bench":
            return "cell", ""
    return "other", ""


def json_style(text: str, obj) -> dict | None:
    """The json.dumps keyword set that reproduces `text` byte for byte (+ trailing newline), or None."""
    for kw in (dict(indent=1), dict(indent=1, ensure_ascii=False), dict(indent=2), dict(indent=2, ensure_ascii=False),
               dict(indent=4), dict(indent=4, ensure_ascii=False)):
        s = json.dumps(obj, **kw)
        if s + "\n" == text:
            return {**kw, "nl": True}
        if s == text:
            return {**kw, "nl": False}
    return None


def dump_style(obj, style: dict) -> str:
    kw = {k: v for k, v in style.items() if k != "nl"}
    return json.dumps(obj, **kw) + ("\n" if style["nl"] else "")


def ceil_grid(v: float) -> float:
    return round(math.ceil(round(v / GRID, 6)) * GRID, 4)


def floor_grid(v: float) -> float:
    return round(math.floor(round(v / GRID, 6)) * GRID, 4)


def item_spec(task: dict, cond: str, name: str) -> dict:
    import tasks.kit as K   # noqa: PLC0415
    lay = task.get("layout") or {}
    return K._merge((lay.get("items") or {}).get(name) or {}, (((lay.get("conditions") or {}).get(cond) or {}).get("items") or {}).get(name) or {})


def at_source(task: dict, cond: str, name: str) -> tuple:
    """Which spec dict gives `name` its "at" in `cond`: ("cond", cond) when the condition's override carries "at", else
    ("base",)."""
    over = ((((task.get("layout") or {}).get("conditions") or {}).get(cond) or {}).get("items") or {}).get(name) or {}
    return ("cond", cond) if "at" in over else ("base",)


def spec_dict(task: dict, src: tuple, name: str) -> dict:
    lay = task["layout"]
    if src[0] == "cond":
        return lay["conditions"][src[1]]["items"][name]
    return lay["items"][name]


def spec_field(src: tuple, name: str) -> str:
    return (f"layout.conditions.{src[1]}.items.{name}" if src[0] == "cond" else f"layout.items.{name}")


def present(task: dict, cond: str, name: str) -> bool:
    it = item_spec(task, cond, name)
    return bool(it) and not it.get("absent") and "at" in it


def regions(cfg) -> list[tuple[float, float, float, float]]:
    """Every {center: [x, y], half: [hx, hy]} region anywhere in routine_cfg (a dict or its repr string)."""
    if isinstance(cfg, str):
        try:
            cfg = ast.literal_eval(cfg)
        except (ValueError, SyntaxError):
            return []
    out = []

    def walk(o):
        if isinstance(o, dict):
            c, h = o.get("center"), o.get("half")
            if isinstance(c, (list, tuple)) and isinstance(h, (list, tuple)) and len(c) >= 2 and len(h) >= 2 and \
                    all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in (*c[:2], *h[:2])):
                out.append((float(c[0]), float(c[1]), float(h[0]), float(h[1])))
            for v in o.values():
                walk(v)
        elif isinstance(o, (list, tuple)):
            for v in o:
                walk(v)
    walk(cfg)
    return out


def classify_normal(nz: float, other_is_prop: bool) -> str:
    """Class of a pair from its normal's z (turned toward the moving side) and the other side's kind."""
    if nz >= COS_REST:
        return "REST"
    if abs(nz) <= SIN_WALL:
        return "REL" if other_is_prop else "WALL"
    if nz <= -COS_REST:
        return "BELOW"
    return "OBLIQUE"


def mover_of(task: dict, cond: str, p: dict) -> tuple[str, str, str, list, str] | None:
    """-> (mover side 'a'|'b', mover item, other item or '', normal toward the mover, other side kind) or raises Refuse."""
    sa, sb = p.get("side_a"), p.get("side_b")
    if "robot" in (sa, sb):
        raise Refuse("ROBOT", "a robot link")
    if sa in STATICISH and sb in STATICISH:
        raise Refuse("STATIC_STATIC", "two static colliders")
    oa, ob = owner(p["a"]), owner(p["b"])
    if "era2" in (oa[0], ob[0]):
        raise Refuse("ERA2", "an era-2 object")
    if sa == "jointed" and sb == "jointed":
        raise Refuse("JOINTED_PAIR", "two jointed parts")
    if sa == "prop" and sb in ("jointed", *STATICISH):      # a prop over a static / kinematic / jointed part
        side = "a"
    elif sb == "prop" and sa in ("jointed", *STATICISH):
        side = "b"
    elif sa == "prop" and sb == "prop":
        side = None   # REL / REST on a prop: decided below
    elif sa == "jointed" and sb in STATICISH:
        side = "a"
    elif sb == "jointed" and sa in STATICISH:
        side = "b"
    else:
        raise Refuse("NO_LAYOUT_ITEM", f"sides {sa}/{sb}")
    n = [float(v) for v in p["normal"]]   # PhysX: points from b toward a
    if side is None:
        if oa[0] != "props" or ob[0] != "props":
            raise Refuse("NO_LAYOUT_ITEM", "a prop outside /World/Props")
        if abs(n[2]) >= COS_REST:          # stacked: the upper one rests on the lower
            side = "a" if n[2] > 0 else "b"
        else:
            side = rel_mover(task, cond, oa[1], ob[1])
            if side is None:
                raise Refuse("REL_AMBIGUOUS", "no condition-added or condition-overridden side")
    mo, oo = (oa, ob) if side == "a" else (ob, oa)
    if mo[0] != "props" or not present(task, cond, mo[1]):
        raise Refuse("NO_LAYOUT_ITEM", "the moving side has no layout entry")
    nm = n if side == "a" else [-v for v in n]
    other_kind = sb if side == "a" else sa
    return side, mo[1], oo[1] if oo[0] == "props" else "", nm, other_kind


def rel_mover(task: dict, cond: str, ia: str, ib: str) -> str | None:
    """Which of two props drawn independently is placed relative to the other (the task's own relations): one already
    `rel` to the other; else the one the condition adds (absent in the base layout); else the only one the condition
    overrides. -> 'a' | 'b' | None."""
    lay = task.get("layout") or {}
    ma, mb = item_spec(task, cond, ia), item_spec(task, cond, ib)
    if ma.get("rel") == ib:
        return "a"
    if mb.get("rel") == ia:
        return "b"
    base = lay.get("items") or {}
    add_a = (base.get(ia) or {}).get("absent", ia not in base)
    add_b = (base.get(ib) or {}).get("absent", ib not in base)
    if bool(add_a) != bool(add_b):
        return "a" if add_a else "b"
    over = (((lay.get("conditions") or {}).get(cond) or {}).get("items") or {})
    if (ia in over) != (ib in over):
        return "a" if ia in over else "b"
    return None


# ------------------------------------------------------------------------------------------------ geometry (numpy)
def _np():
    import numpy as np   # noqa: PLC0415
    return np


def quat_R(q):
    np = _np()
    w, x, y, z = (float(v) for v in q)
    n = math.sqrt(w * w + x * x + y * y + z * z) or 1.0
    w, x, y, z = w / n, x / n, y / n, z / n
    return np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - w * z), 2 * (x * z + w * y)],
                     [2 * (x * y + w * z), 1 - 2 * (x * x + z * z), 2 * (y * z - w * x)],
                     [2 * (x * z - w * y), 2 * (y * z + w * x), 1 - 2 * (x * x + y * y)]])


def box_shape(size: float):
    np = _np()
    h = size / 2.0
    v = np.array([[i, j, k] for i in (-h, h) for j in (-h, h) for k in (-h, h)], float)
    e = np.eye(3)
    return v, e, e   # vertices, face normals, edge directions


def prism_shape(radius: float, height: float, axis: str, n: int = PRISM_N):
    """A cylinder as the circumscribed n-gon prism (contains the cylinder; its vertices lie <= r (1/cos(pi/n) - 1)
    outside)."""
    np = _np()
    rc = radius / math.cos(math.pi / n)
    ph = np.arange(n) * 2 * math.pi / n
    ring = np.stack([rc * np.cos(ph), rc * np.sin(ph)], 1)
    v = np.concatenate([np.c_[ring, np.full(n, -height / 2)], np.c_[ring, np.full(n, height / 2)]])
    mid = ph + math.pi / n
    fn = np.c_[np.cos(mid), np.sin(mid), np.zeros(n)]
    fn = np.vstack([fn, [0, 0, 1]])
    ed = np.c_[-np.sin(mid[: n // 2]), np.cos(mid[: n // 2]), np.zeros(n // 2)]
    ed = np.vstack([ed, [0, 0, 1]])
    perm = {"Z": [0, 1, 2], "X": [2, 0, 1], "Y": [1, 2, 0]}[axis.upper() if axis else "Z"]
    # local (u, v, w=axis) -> stage axes: the cylinder's axis coordinate goes to `axis`
    P = np.zeros((3, 3))
    for dst, src in enumerate(perm):   # stage[dst] = local[src]
        P[dst, src] = 1.0
    return v @ P.T, fn @ P.T, ed @ P.T


def range_shape(lo, hi):
    """The box of an axis-aligned range (a stand-in bound for a shape this tool does not model exactly)."""
    np = _np()
    v = np.array([[x, y, z] for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])], float)
    e = np.eye(3)
    return v, e, e


class Collider:
    __slots__ = ("path", "item", "root", "kind", "shape", "L", "allow_mm", "exact")

    def __init__(self, path, item, root, kind, shape, L, allow_mm, exact=True):
        self.path, self.item, self.root, self.kind, self.shape, self.L, self.allow_mm = path, item, root, kind, shape, L, allow_mm
        self.exact = exact


class Geometry:
    """The package's colliders: props / era-2 items in their item frame (posed by a layout), the rest in the stage frame."""

    def __init__(self, task: dict, task_dir: Path):
        np = _np()
        from pxr import Usd, UsdGeom, UsdPhysics   # noqa: PLC0415
        self.task = task
        root_text = self._root_text(task, Path(task_dir))
        from pxr import Sdf   # noqa: PLC0415
        layer = Sdf.Layer.CreateAnonymous(".usda")
        if not layer.ImportFromString(root_text):
            raise Refuse("LOAD", "root layer")
        stage = Usd.Stage.Open(layer)
        xc = UsdGeom.XformCache(Usd.TimeCode.Default())
        self.parent = {}
        for r in ("/World/Props", "/World/Era2"):
            q = stage.GetPrimAtPath(r)
            self.parent[r] = np.array(xc.GetLocalToWorldTransform(q), float).T if q and q.IsValid() else np.eye(4)
        self.cols: dict[str, Collider] = {}
        self.unsupported: dict[str, str] = {}
        pred = Usd.TraverseInstanceProxies(Usd.PrimDefaultPredicate)
        bbc = UsdGeom.BBoxCache(Usd.TimeCode.Default(), [UsdGeom.Tokens.default_, UsdGeom.Tokens.proxy,
                                                         UsdGeom.Tokens.guide, UsdGeom.Tokens.render])
        for p in Usd.PrimRange.Stage(stage, pred):
            if not p.HasAPI(UsdPhysics.CollisionAPI):
                continue
            ce = p.GetAttribute("physics:collisionEnabled")
            if ce and ce.Get() is False:
                continue
            path = str(p.GetPath())
            kind, item = owner(path)
            M = np.array(xc.GetLocalToWorldTransform(p), float).T
            tn = p.GetTypeName()
            allow, exact = 0.0, True
            if tn == "Cube":
                shape = box_shape(float(UsdGeom.Cube(p).GetSizeAttr().Get() or 2.0))
            elif tn == "Cylinder":
                cy = UsdGeom.Cylinder(p)
                r, h = float(cy.GetRadiusAttr().Get()), float(cy.GetHeightAttr().Get())
                shape = prism_shape(r, h, str(cy.GetAxisAttr().Get() or "Z"))
                sc = float(np.max(np.linalg.norm(M[:3, :3], axis=0)))
                allow = r * sc * (1 / math.cos(math.pi / PRISM_N) - 1 + 1 - math.cos(math.pi / 24)) * 1000.0
            else:   # any other shape: its bound stands in (verification only; a target pair on it is refused)
                self.unsupported[path] = tn
                rg = bbc.ComputeUntransformedBound(p).GetRange()
                if rg.IsEmpty():
                    continue
                shape, exact = range_shape(list(rg.GetMin()), list(rg.GetMax())), False
            root = None
            if kind == "props" and item in self.items:
                root = "/World/Props"
            elif kind == "era2" and item in self.items:
                root = "/World/Era2"
            L = np.linalg.inv(self.parent[root]) @ M if root else M   # item root at identity in this stage
            self.cols[path] = Collider(path, item, root, kind, shape, L, allow, exact)

    def _root_text(self, task: dict, task_dir: Path) -> str:
        import tasks.kit as K   # noqa: PLC0415
        from tasks.kit.stage import sublayers   # noqa: PLC0415
        from tools.overlapcheck import kit_params   # noqa: PLC0415
        setting = task_dir / K.SETTING
        stext = setting.read_text()
        lay0 = K.layout(task, "nominal", 0)
        subs = re.findall(r"@([^@]+)@", sublayers(task, setting, kit_params(task, "nominal", lay0, stext)))
        lay = task.get("layout") or {}
        names = set(lay.get("items") or {})
        for c in (lay.get("conditions") or {}).values():
            names |= set((c or {}).get("items") or {})
        self.items = names
        era2 = set()
        if task.get("particles") or task.get("deformables"):
            try:
                from tasks.kit.particles import era2_names   # noqa: PLC0415
                era2 = set(era2_names(task))
            except Exception:   # noqa: BLE001
                era2 = set()
        ov = ('            quatf xformOp:orient = (1, 0, 0, 0)\n            double3 xformOp:translate = (0, 0, 0)\n'
              '            uniform token[] xformOpOrder = ["xformOp:translate", "xformOp:orient"]\n')
        props = "".join(f'        over "{n}"\n        {{\n{ov}        }}\n' for n in sorted(names - era2))
        e2 = "".join(f'        over "{n}"\n        {{\n{ov}        }}\n' for n in sorted(names & era2))
        sl = ",\n".join(f"        @{s}@" for s in subs)
        return (f'#usda 1.0\n(\n    subLayers = [\n{sl}\n    ]\n)\n\nover "World"\n{{\n    over "Props"\n    {{\n{props}    }}\n'
                f'    over "Era2"\n    {{\n{e2}    }}\n}}\n')

    # -- posing
    def world(self, col: Collider, lay: dict):
        """(vertices, face normals, edge directions) in the stage frame under layout `lay`, or None if the item is absent."""
        np = _np()
        if col.root:
            it = (lay.get("items") or {}).get(col.item)
            if it is None or it.get("absent"):
                return None
            W = np.eye(4)
            W[:3, :3] = quat_R(it["orient"])
            W[:3, 3] = it["at"]
            M = self.parent[col.root] @ W @ col.L
        else:
            M = col.L
        A, t = M[:3, :3], M[:3, 3]
        v, fn, ed = col.shape
        V = v @ A.T + t
        N = fn @ np.linalg.inv(A)          # (A^-T n) as rows
        N /= np.linalg.norm(N, axis=1, keepdims=True)
        E = ed @ A.T
        E /= np.linalg.norm(E, axis=1, keepdims=True)
        return V, N, E


def sat_axes(ga, gb):
    np = _np()
    cr = np.cross(ga[2][:, None, :], gb[2][None, :, :]).reshape(-1, 3)
    nr = np.linalg.norm(cr, axis=1)
    cr = cr[nr > 1e-9] / nr[nr > 1e-9, None]
    return np.vstack([ga[1], gb[1], cr])


def sat_sep(ga, gb) -> tuple[float, object]:
    """Signed separation (m; < 0 = penetration depth) of two convex polytopes, and the axis (unit, from b toward a)."""
    np = _np()
    ax = sat_axes(ga, gb)
    pa, pb = ga[0] @ ax.T, gb[0] @ ax.T
    amin, amax, bmin, bmax = pa.min(0), pa.max(0), pb.min(0), pb.max(0)
    o1, o2 = amax - bmin, bmax - amin          # o1: push a toward -axis; o2: toward +axis
    o = np.minimum(o1, o2)
    i = int(np.argmin(o))
    return float(-o[i]), (ax[i] if o2[i] <= o1[i] else -ax[i])


def t_along(ga, gb, d, clear: float) -> float:
    """The smallest move t (m) of polytope a along unit d leaving a separating axis with gap >= clear (closed form per
    axis); -inf when the pair already clears by `clear`."""
    np = _np()
    ax = sat_axes(ga, gb)
    pa, pb = ga[0] @ ax.T, gb[0] @ ax.T
    amin, amax, bmin, bmax = pa.min(0), pa.max(0), pb.min(0), pb.max(0)
    gap = np.maximum(bmin - amax, amin - bmax)
    if float(gap.max()) >= clear:
        return -math.inf
    s = ax @ np.asarray(d, float)
    t = np.full(len(ax), np.inf)
    pos, neg = s > 1e-9, s < -1e-9
    t[pos] = (bmax[pos] + clear - amin[pos]) / s[pos]
    t[neg] = (amax[neg] - bmin[neg] + clear) / (-s[neg])
    return float(t.min())


def aabb(g):
    return g[0].min(0), g[0].max(0)


# ------------------------------------------------------------------------------------------------ layouts
class _FracRandom:
    """random.Random stand-in for tasks.kit.layout: uniform(a, b) at a fraction f in [-1, 1] of each draw (plan(i))."""

    def __init__(self, plan):
        self.plan, self.i = plan, 0

    def uniform(self, a, b):
        f = self.plan(self.i)
        self.i += 1
        return float(a) + (float(b) - float(a)) * (f + 1.0) / 2.0


def layout_frac(task: dict, cond: str, plan) -> dict:
    import tasks.kit as K   # noqa: PLC0415

    class _M:
        def Random(self, *_a, **_k):   # noqa: N802
            return _FracRandom(plan)
    orig = K.random
    K.random = _M()
    try:
        return K.layout(task, cond, 0)
    finally:
        K.random = orig


def draws(task: dict, cond: str, yaw_items=()) -> list[tuple[str, dict]]:
    """overlapcheck's layouts (nominal + spread extremes, its labels) plus, for each item in yaw_items with a yaw jitter,
    the same plans with that item's yaw draw at YAW_SAMPLES points inside its range (labels '<plan>~yaw<f>')."""
    from tools.overlapcheck import extreme_layouts, jittered, layout_draw_order   # noqa: PLC0415
    out = list(extreme_layouts(task, cond))
    order = layout_draw_order(task, cond)
    jit = jittered(task, cond)
    yi = [order.index(n) * 3 + 2 for n in yaw_items if n in order and float(item_spec(task, cond, n).get("jitter_yaw_deg") or 0)]
    if not yi:
        return out
    seen = {json.dumps(l["items"], sort_keys=True) for _, l in out}
    nbits = math.ceil(math.log2(len(jit))) if len(jit) > 1 else 0
    fr = [-1 + 2 * k / (YAW_SAMPLES - 1) for k in range(YAW_SAMPLES)]
    for bit in [None, *range(nbits)]:
        for sx in (1, -1):
            for sy in (1, -1):
                for sw in (1, -1):
                    for f in fr:
                        def plan(i, sx=sx, sy=sy, sw=sw, bit=bit, f=f):
                            if order[i // 3] not in jit:
                                return 0.0
                            if i in yi:
                                return f
                            s = (sx, sy, sw)[i % 3]
                            if bit is not None and (jit.index(order[i // 3]) >> bit) & 1:
                                s = -s
                            return float(s)
                        lay = layout_frac(task, cond, plan)
                        key = json.dumps(lay["items"], sort_keys=True)
                        if key not in seen:
                            seen.add(key)
                            out.append((f"x{'+' if sx > 0 else '-'}y{'+' if sy > 0 else '-'}w{'+' if sw > 0 else '-'}"
                                        + ("" if bit is None else f"/split{bit}") + f"~yaw{f:+.3f}", lay))
    return out


def label_layout(task: dict, cond: str, label: str) -> dict | None:
    import tasks.kit as K   # noqa: PLC0415
    from tools.overlapcheck import extreme_layouts   # noqa: PLC0415
    if label.startswith("seed "):
        return K.layout(task, cond, int(label.split()[1]))
    for lab, lay in extreme_layouts(task, cond):
        if lab == label:
            return lay
    return None


def riders(task: dict, cond: str, name: str) -> set[str]:
    """`name` and every present item placed (transitively) relative to it in `cond`."""
    lay = task.get("layout") or {}
    names = set(lay.get("items") or {}) | set((((lay.get("conditions") or {}).get(cond) or {}).get("items") or {}))
    out, grow = {name}, True
    while grow:
        grow = False
        for n in names:
            if n not in out and item_spec(task, cond, n).get("rel") in out:
                out.add(n)
                grow = True
    return out


# ------------------------------------------------------------------------------------------------ one package
def _rz(deg: float):
    np = _np()
    c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
    return np.array([[c, -s, 0.0], [s, c, 0.0], [0.0, 0.0, 1.0]])


class Fixer:
    """Classify, fix and verify one package's hit pairs (see the module doc). `run()` -> the package record."""

    def __init__(self, task_dir: Path, result: dict | None, threshold_mm: float = THRESH_MM):
        self.dir = Path(task_dir)
        self.result = result
        self.thr = threshold_mm
        self._dc = {}
        self.rec = {"task": self.dir.name, "status": None, "code": None, "why": "", "pairs": [], "edits": [],
                    "verify": {}}

    # -- helpers
    def _draws(self, task, cond, yaw_items=()):
        key = (id(task), cond, tuple(sorted(yaw_items)))
        if key not in self._dc:
            self._dc[key] = (task, draws(task, cond, yaw_items=sorted(yaw_items)))
        return self._dc[key][1]

    def _g(self, path, lay):
        c = self.geo.cols.get(path)
        return None if c is None else self.geo.world(c, lay)

    def _pair_sep(self, a, b, lay):
        ga, gb = self._g(a, lay), self._g(b, lay)
        if ga is None or gb is None:
            return None
        return sat_sep(ga, gb)[0]

    def run(self, write: bool) -> dict:
        try:
            self._run(write)
        except Refuse as r:
            self.rec.update(status="refused", code=r.code, why=r.why)
        except Exception as ex:   # noqa: BLE001
            self.rec.update(status="refused", code="ERROR", why=f"{type(ex).__name__}: {str(ex)[:300]}")
        return self.rec

    def _run(self, write: bool) -> None:
        r = self.result
        if r is None:
            raise Refuse("NO_DETAIL", "no result for this package in the detail file")
        if not r.get("ok"):
            raise Refuse("SCAN_FAILED", "overlapcheck failed on this package")
        pairs = hit_pairs(r, self.thr)
        if not pairs:
            self.rec["status"] = "clean"
            return
        tj = self.dir / "task.json"
        text = tj.read_text()
        try:
            import tasks.kit as K   # noqa: PLC0415
            task = K.load(self.dir)
        except Exception as ex:   # noqa: BLE001
            raise Refuse("LOAD", f"task.json: {type(ex).__name__}") from None
        style = json_style(text, task)
        if style is None:
            raise Refuse("FORMAT", "task.json is not in a json.dumps style this tool can write back byte for byte")
        self.task0 = task
        # 1. classes (geometry-free part)
        prs, bad = [], []
        for p in pairs:
            cond, _, label = str(p.get("worst_at", "")).partition("|")
            e = {"a": p["a"], "b": p["b"], "kind": p.get("kind"), "measured_mm": float(p["worst_mm"]),
                 "normal_ab": [float(v) for v in p.get("normal") or (0.0, 0.0, 0.0)],
                 "worst_at": p.get("worst_at"), "cond": cond, "label": label, "class": "OTHER", "code": None}
            try:
                if cond not in task["conditions"]:
                    raise Refuse("LOAD", "worst condition not in task.json")
                side, mover, other, nm, okind = mover_of(task, cond, p)
                cls = classify_normal(nm[2], okind == "prop")
                if cls in ("BELOW", "OBLIQUE"):
                    raise Refuse(cls, f"normal z {nm[2]:+.2f} toward the moving side")
                e.update(side=side, mover=mover, other=other, normal=nm, other_kind=okind, cls=cls,
                         mover_kind=p.get("side_a") if side == "a" else p.get("side_b"))
                e["class"] = cls
                e["mcol"], e["ocol"] = (p["a"], p["b"]) if side == "a" else (p["b"], p["a"])
            except Refuse as rf:
                e["code"] = rf.code
                bad.append(rf)
            prs.append(e)
        self.rec["pairs"] = prs
        if bad:
            first = min(bad, key=lambda x: CODES.index(x.code))
            raise Refuse(first.code, first.why)
        # 2. geometry + cross-check
        try:
            self.geo = Geometry(task, self.dir)
        except Refuse:
            raise
        except Exception as ex:   # noqa: BLE001
            raise Refuse("LOAD", f"stage: {type(ex).__name__}: {str(ex)[:200]}") from None
        for e in prs:
            for c in (e["mcol"], e["ocol"]):
                if c in self.geo.unsupported:
                    raise Refuse("GEOM_SHAPE", f"a {self.geo.unsupported[c]} collider")
                if c not in self.geo.cols:
                    raise Refuse("GEOM_MISSING", "a reported collider is not in the composed layers")
        for e in prs:
            self._crosscheck(task, e)
        # 3. groups: (mover, the spec giving it "at") over every condition the pair hits in
        groups: dict[tuple, dict] = {}
        for e in prs:
            hit_conds = []
            for c in task["conditions"]:
                if not present(task, c, e["mover"]) or not self._other_present(task, c, e["other"]):
                    continue
                lays = self._draws(task, c)
                ws = [self._hit_sep(e, l) for _, l in lays]
                ws = [w for w in ws if w is not None]
                if ws and min(ws) * 1000 < -self.thr:
                    hit_conds.append(c)
            e["hit_conds"] = hit_conds
            if not hit_conds:
                raise Refuse("GEOM_MISMATCH", "the geometry finds no hit for a reported pair")
            for c in hit_conds:
                key = (e["mover"], at_source(task, c, e["mover"]))
                g = groups.setdefault(key, {"mover": e["mover"], "src": key[1], "pairs": []})
                if e not in g["pairs"]:
                    g["pairs"].append(e)
        # 4. fix group by group (in a deterministic order), each on the task as already edited
        cur = copy.deepcopy(task)
        movers = set()
        for key in sorted(groups, key=lambda k: (k[0], json.dumps(k[1]))):
            g = groups[key]
            prim = min(g["pairs"], key=lambda e: e["measured_mm"])
            g["class"] = prim["cls"]
            cur = self._fix_group(cur, g, prim)
            movers.add(g["mover"])
        # 5. verify the whole package
        self._verify(task, cur, movers, prs)
        self._range(task, cur, movers)
        self.rec["status"] = "fixed"
        new_text = dump_style(cur, style)
        if json.loads(new_text) != cur:
            raise Refuse("FORMAT", "write-back does not read back")
        if write:
            tmp = tj.with_name(tj.name + ".overlapfix.part")
            tmp.write_text(new_text)
            os.chmod(tmp, os.stat(tj).st_mode & 0o7777)
            tmp.replace(tj)
        self.rec["written"] = bool(write)

    def _other_present(self, task, cond, other):
        """The other side is there in `cond`: a static, a prop the layout does not place (it stays where the setting
        puts it), or a layout item present in that condition."""
        return (not other) or other not in self.geo.items or present(task, cond, other)

    def _hit_sep(self, e, lay):
        """What the re-check would read for the pair: the SAT separation, or, when the pair overlaps, the deeper of it and
        the separation along PhysX's reported normal."""
        s = self._pair_sep(e["mcol"], e["ocol"], lay)
        if s is None or s >= 0:
            return s
        sn = self._sep_n(e, lay)
        return s if sn is None else min(s, sn)

    # -- cross-check against the PhysX measurement
    def _sep_n(self, e, lay):
        """The pair's separation along PhysX's own reported normal (b toward a): min over a of a.n - max over b of b.n."""
        np = _np()
        ga, gb = self._g(e["a"], lay), self._g(e["b"], lay)
        if ga is None or gb is None:
            return None
        n = np.asarray(e["normal_ab"], float)
        n = n / (np.linalg.norm(n) or 1.0)
        return float((ga[0] @ n).min() - (gb[0] @ n).max())

    def _crosscheck(self, task, e):
        """The geometry must reproduce PhysX's depth along PhysX's own normal at the reported worst layout and at nominal
        per condition (PhysX picks the contact normal; a face axis may be preferred over a shallower edge-edge axis)."""
        lay = label_layout(task, e["cond"], e["label"])
        if lay is None:
            raise Refuse("GEOM_MISMATCH", "the reported layout label is not reproduced")
        tol = XCHK_ABS_MM + self.geo.cols[e["mcol"]].allow_mm + self.geo.cols[e["ocol"]].allow_mm
        s = self._sep_n(e, lay)
        if s is None:
            raise Refuse("GEOM_MISMATCH", "a reported item is absent in the reproduced layout")
        e["geo_mm"] = round(s * 1000, 4)
        e["geo_sat_mm"] = round(self._pair_sep(e["mcol"], e["ocol"], lay) * 1000, 4)
        m = e["measured_mm"]
        if abs(e["geo_mm"] - m) > tol + XCHK_REL * abs(m):
            raise Refuse("GEOM_MISMATCH", f"measured {m:+.3f} mm, geometry {e['geo_mm']:+.3f} mm")
        p = next(q for q in hit_pairs(self.result, self.thr) if q["a"] == e["a"] and q["b"] == e["b"])
        for c, mm in (p.get("nominal_mm") or {}).items():
            if c not in task["conditions"]:
                continue
            # the detail has no normal at nominal: PhysX's depth there is along the worst layout's normal, its
            # shallowest face axis or its shallowest axis (edge-edge included)
            lay = label_layout(task, c, "nominal")
            cand = [self._sep_n(e, lay), self._pair_sep(e["mcol"], e["ocol"], lay), self._face_sep(e, lay)]
            cand = [s for s in cand if s is not None]
            if not cand or min(abs(s * 1000 - mm) for s in cand) > tol + XCHK_REL * abs(mm):
                raise Refuse("GEOM_MISMATCH", f"nominal {c}: measured {mm:+.3f} mm, geometry "
                                              f"{', '.join(f'{s * 1000:+.3f}' for s in cand) or 'absent'} mm")

    def _face_sep(self, e, lay):
        """The separation over the two colliders' face normals only (no edge-edge axis)."""
        np = _np()
        ga, gb = self._g(e["a"], lay), self._g(e["b"], lay)
        if ga is None or gb is None:
            return None
        ax = np.vstack([ga[1], gb[1]])
        pa, pb = ga[0] @ ax.T, gb[0] @ ax.T
        return float(-np.minimum(pa.max(0) - pb.min(0), pb.max(0) - pa.min(0)).min())

    # -- the scope of a spec: the conditions it places the mover in
    def _scope(self, task, mover, src):
        return [c for c in task["conditions"] if present(task, c, mover) and at_source(task, c, mover) == src]

    def _frame_yaw(self, task, scope, mover):
        """The yaw (deg) of the frame the mover's "at" is written in: 0, or its `rel` base's nominal yaw (one value
        over the scope)."""
        ys = set()
        for c in scope:
            rel = item_spec(task, c, mover).get("rel")
            ys.add(round(float(item_spec(task, c, rel).get("yaw_deg") or 0.0), 6) if rel else 0.0)
            if rel and item_spec(task, c, rel).get("rel"):
                raise Refuse("REL_CHAIN", "the mover's base is itself relative")
        if len(ys) != 1:
            raise Refuse("REL_SCOPE", "the edited spec's frame differs between conditions")
        return ys.pop()

    def _move_T(self, task, g, scope, axis_world_fn):
        """max over scope conditions, draws and group pairs of the closed-form move (m) along the per-draw direction."""
        T = -math.inf
        for c in scope:
            for _, lay in self._draws(task, c, riders(task, c, g["mover"])):
                d = axis_world_fn(c, lay)
                for e in g["pairs"]:
                    if not self._other_present(task, c, e["other"]):
                        continue
                    ga, gb = self._g(e["mcol"], lay), self._g(e["ocol"], lay)
                    if ga is None or gb is None:
                        continue
                    T = max(T, t_along(ga, gb, d, CLEAR_MM / 1000.0))
        return T

    def _fix_group(self, task, g, prim):
        np = _np()
        mover, src = g["mover"], g["src"]
        cls = g["class"]
        scope = self._scope(task, mover, src)
        if not scope:
            raise Refuse("NO_LAYOUT_ITEM", "no condition places the mover with this spec")
        edit = {"class": cls, "mover": mover, "field": spec_field(src, mover), "pairs": [[e["a"], e["b"]] for e in g["pairs"]],
                "scope": scope}
        for e in g["pairs"]:
            e.setdefault("fixed_conds", [])
            e["fixed_conds"] = sorted(set(e["fixed_conds"]) | set(scope))
        if cls == "REL":
            task, edit = self._rel(task, g, prim, scope, edit)
            self.rec["edits"].append(edit)
            return task
        if cls == "REST":
            k, s = 2, 1.0
            fyaw = 0.0

            def dfn(c, lay):
                return np.array([0.0, 0.0, 1.0])
        else:   # WALL
            fyaw = self._frame_yaw(task, scope, mover)
            k, s = self._axis(prim["normal"], fyaw)

            def dfn(c, lay, k=k, s=s):
                rel = item_spec(task, c, mover).get("rel")
                yaw = float(lay["items"][rel]["yaw_deg"]) if rel else 0.0
                e_ = np.zeros(3)
                e_[k] = s
                return _rz(yaw) @ e_
        if any(e.get("mover_kind") == "jointed" for e in g["pairs"]):
            self._joint_axis(task, mover, np.array([0.0, 0.0, 1.0]) if cls == "REST" else _rz(fyaw) @ np.eye(3)[k])
        T = self._move_T(task, g, scope, dfn)
        self._check_T(T, g, cls, np.array([0.0, 0.0, 1.0]) if cls == "REST" else _rz(fyaw) @ np.eye(3)[k] * s)
        spec = spec_dict(task, src, mover)
        before = float(spec["at"][k])
        after = ceil_grid(before + T) if s > 0 else floor_grid(before - T)
        task = copy.deepcopy(task)
        spec = spec_dict(task, src, mover)
        spec["at"] = list(spec["at"])
        spec["at"][k] = after
        edit.update(field=edit["field"] + f".at[{k}]", before=before, after=after, move_mm=round((after - before) * 1000, 4),
                    exact_move_mm=round(T * 1000, 4), axis="xyz"[k], sign=int(s))
        self.rec["edits"].append(edit)
        return task

    def _joint_axis(self, task, mover, d):
        """A jointed part only moves along its own slide: task.json `articulated` names its body, a prismatic joint and
        a `dir` parallel (within 5 degrees) to the move."""
        np = _np()
        arts = task.get("articulated") or []
        if isinstance(arts, str):
            try:
                arts = ast.literal_eval(arts)
            except (ValueError, SyntaxError):
                arts = []
        for a in arts if isinstance(arts, list) else []:
            if isinstance(a, dict) and a.get("body") == mover:
                dv = np.asarray(a.get("dir") or (0, 0, 0), float)
                if a.get("type") == "prismatic" and np.linalg.norm(dv) > 0 and \
                        abs(float(dv @ d)) / float(np.linalg.norm(dv)) >= COS_JOINT:
                    return
                raise Refuse("JOINT_AXIS", "the jointed part's move is not along its prismatic joint")
        raise Refuse("JOINT_AXIS", "no task.json articulated entry for the jointed part")

    def _axis(self, n, fyaw):
        np = _np()
        nf = _rz(-fyaw) @ np.asarray(n, float)
        h = math.hypot(nf[0], nf[1])
        k = 0 if abs(nf[0]) >= abs(nf[1]) else 1
        if h < 1e-9 or abs(nf[k]) / h < COS_AXIS:
            raise Refuse("OBLIQUE", "the normal is not along an axis of the item's layout frame")
        return k, (1.0 if nf[k] > 0 else -1.0)

    def _check_T(self, T, g, cls, d_nom):
        np = _np()
        if T == math.inf:
            raise Refuse("NOT_CLEARED", "no move along the class direction clears the group")
        if T <= 0:
            raise Refuse("GEOM_MISMATCH", "the geometry needs no move for a reported hit")
        dm = 0.0
        for e in g["pairs"]:
            if e["cls"] != cls:
                continue
            cosv = abs(float(np.dot(np.asarray(e["normal"], float), d_nom)))
            dm = max(dm, abs(e["measured_mm"]) / max(cosv, 0.2))
        if T * 1000 > min(1.25 * dm + 2.0, MAX_MOVE_MM):
            raise Refuse("BIG_MOVE", f"move {T * 1000:.2f} mm for a measured {dm:.2f} mm")

    def _rel(self, task, g, prim, scope, edit):
        """REL: the mover placed relative to the other box at the authored nominal offset (its jitter kept); if a group
        pair still does not clear, the offset moves along the normal like a WALL."""
        np = _np()
        mover, src = g["mover"], g["src"]
        bases = {e["other"] for e in g["pairs"] if e["cls"] == "REL"}
        if len(bases) != 1 or not all(e["other"] in bases or e["cls"] != "REL" for e in g["pairs"]):
            raise Refuse("REL_AMBIGUOUS", "the moving box meets more than one box")
        base = bases.pop()
        if src[0] != "cond" or len(scope) != 1:
            raise Refuse("REL_SCOPE", "the moving box's spec is not one condition's own")
        c = scope[0]
        mi = spec_dict(task, src, mover)
        if mi.get("rel") == base:   # already relative: only the offset can move
            task2 = task
            edit.update(rel_made=False)
        else:
            if mi.get("rel"):
                raise Refuse("REL_CHAIN", "the moving box rides on a third item")
            bi = item_spec(task, c, base)
            if bi.get("rel") or not present(task, c, base):
                raise Refuse("REL_CHAIN", "the base box is itself relative or absent")
            lay = task.get("layout") or {}
            names = set(lay.get("items") or {}) | set((lay.get("conditions") or {}).get(c, {}).get("items") or {})
            if any(item_spec(task, c, n).get("rel") == mover for n in names):
                raise Refuse("REL_CHAIN", "something rides on the moving box")
            dyaw = float(bi.get("yaw_deg") or 0.0)
            ca, sa = math.cos(math.radians(-dyaw)), math.sin(math.radians(-dyaw))
            dx, dy = float(mi["at"][0]) - float(bi["at"][0]), float(mi["at"][1]) - float(bi["at"][1])
            loc = [round(ca * dx - sa * dy, 5), round(sa * dx + ca * dy, 5), mi["at"][2]]
            task2 = copy.deepcopy(task)
            m2 = spec_dict(task2, src, mover)
            before = copy.deepcopy(mi)
            m2["at"] = loc
            if dyaw:
                m2["yaw_deg"] = round(float(mi.get("yaw_deg") or 0.0) - dyaw, 3)
            m2["rel"] = base
            edit.update(rel_made=True, before=before, after=copy.deepcopy(m2), base=base)
        # does every group pair clear now?
        edit.update(shift_mm=0.0)
        ms = math.inf
        for c_ in scope:
            for _, lay in self._draws(task2, c_, riders(task2, c_, mover)):
                for e in g["pairs"]:
                    s_ = self._pair_sep(e["mcol"], e["ocol"], lay)
                    if s_ is not None:
                        ms = min(ms, s_)
        T = 0.0
        if ms < CLEAR_MM / 1000.0:
            fyaw = self._frame_yaw(task2, scope, mover)

            def dfn(c_, lay, k=None, s=None):
                yaw = float(lay["items"][base]["yaw_deg"])
                e_ = np.zeros(3)
                e_[k] = s
                return _rz(yaw) @ e_
            k, s = self._axis(prim["normal"], fyaw)
            T = self._move_T(task2, g, scope, lambda c_, lay: dfn(c_, lay, k, s))
        if T > 0:
            self._check_T(T, g, "REL", _rz(fyaw) @ np.eye(3)[k] * s)
            b = float(spec_dict(task2, src, mover)["at"][k])
            a = ceil_grid(b + T) if s > 0 else floor_grid(b - T)
            if task2 is task:
                edit.update(before=copy.deepcopy(mi))
            task2 = copy.deepcopy(task2)   # a new object: the draw cache is keyed by the task object
            m2 = spec_dict(task2, src, mover)
            m2["at"] = list(m2["at"])
            m2["at"][k] = a
            edit.update(after=copy.deepcopy(m2), shift_mm=round((a - b) * 1000, 4), shift_axis="xyz"[k])
        elif not edit.get("rel_made"):
            raise Refuse("GEOM_MISMATCH", "an already relative pair needs no move")
        edit["field"] = spec_field(src, mover)
        return task2, edit

    # -- whole-package verification on the edited task
    def _sweep(self, task, movers: set, conds):
        """{(mover collider, other collider): worst sep (m)} over every condition's draws (with the movers' yaw samples),
        AABB-culled at 2 mm; plus {cond: [(other, sep, axis z)] at nominal} for the support check. Movers include their
        riders."""
        np = _np()
        worst, support, ndraw = {}, {}, 0   # worst: {(cond, mover collider, other collider): sep}
        cols = list(self.geo.cols.values())
        for c in conds:
            mset = set()
            for m in movers:
                if present(task, c, m):
                    mset |= riders(task, c, m)
            if not mset:
                continue
            mc = [x for x in cols if x.root and x.item in mset]
            static = {x.path: self.geo.world(x, {}) for x in cols if not x.root}
            for label, lay in self._draws(task, c, mset):
                ndraw += 1
                og = {}
                for x in cols:   # every collider (two moved items meet each other too)
                    g = static[x.path] if not x.root else self.geo.world(x, lay)
                    if g is not None:
                        og[x.path] = (g, *aabb(g))
                if not og:
                    continue
                opaths = list(og)
                oitem = np.array([self.geo.cols[p].item if self.geo.cols[p].root else "" for p in opaths], dtype=object)
                lo = np.array([og[p][1] for p in opaths])
                hi = np.array([og[p][2] for p in opaths])
                for x in mc:
                    if x.path not in og:
                        continue
                    gm = og[x.path][0]
                    mlo, mhi = og[x.path][1], og[x.path][2]
                    near = np.all((lo <= mhi + 0.002) & (hi >= mlo - 0.002), axis=1) & (oitem != x.item)
                    for i in np.nonzero(near)[0]:
                        op = opaths[i]
                        sep, ax = sat_sep(gm, og[op][0])
                        key = (c, x.path, op)
                        if sep < worst.get(key, math.inf):
                            worst[key] = sep
                        if label == "nominal" and x.item in movers and sep <= SUPPORT_MM / 1000 and ax[2] >= COS_REST:
                            support.setdefault((c, x.item), []).append(op)
        return worst, support, ndraw

    def _verify(self, t0, t1, movers, prs):
        conds = list(t0["conditions"])
        w0, s0, _ = self._sweep(t0, movers, conds)
        w1, s1, n1 = self._sweep(t1, movers, conds)
        tmin, omin = math.inf, math.inf
        for e in prs:
            fc = set(e.get("fixed_conds") or [])
            ea = math.inf
            for c in conds:
                v = w1.get((c, e["mcol"], e["ocol"]), math.inf)
                ea = min(ea, v)
                if c in fc:
                    tmin = min(tmin, v)
                else:
                    omin = min(omin, v)
            e["after_mm"] = None if ea == math.inf else round(ea * 1000, 4)
        self.rec["verify"] = {"target_min_mm": None if tmin == math.inf else round(tmin * 1000, 4), "draws": n1,
                              "target_outside_scope_min_mm": None if omin == math.inf else round(omin * 1000, 4)}
        if tmin * 1000 < CLEAR_MM - ROUND_ALLOW_MM or omin * 1000 < -self.thr:
            raise Refuse("NOT_CLEARED", f"a target pair at {min(tmin, omin) * 1000:+.3f} mm after the fix")
        targets = {(e["mcol"], e["ocol"]) for e in prs}
        new = []
        for k, v in w1.items():
            if k[1:] in targets:
                continue
            b = w0.get(k, math.inf)
            if v * 1000 < -self.thr and v < b - 1e-6:
                new.append((k, v, b))
        self.rec["verify"]["new_overlaps"] = len(new)
        if new:
            k, v, b = min(new, key=lambda x: x[1])
            raise Refuse("NEW_OVERLAP", f"{k[1]} <-> {k[2]} in {k[0]}: {b * 1000 if b != math.inf else math.inf:+.3f} -> {v * 1000:+.3f} mm")
        lost = [k for k in s0 if not s1.get(k)]
        self.rec["verify"]["support_lost"] = len(lost)
        if lost:
            raise Refuse("LOST_SUPPORT", f"{lost[0][1]} in {lost[0][0]} rests on nothing after the fix")

    def _range(self, t0, t1, movers):
        regs = regions(t0.get("routine_cfg"))
        for c in t0["conditions"]:
            for m in movers:
                if not (present(t0, c, m) and present(t1, c, m)):
                    continue
                l0 = label_layout(t0, c, "nominal")["items"][m]["at"]
                l1 = label_layout(t1, c, "nominal")["items"][m]["at"]
                for cx, cy, hx, hy in regs:
                    if abs(l0[0] - cx) <= hx and abs(l0[1] - cy) <= hy and not (abs(l1[0] - cx) <= hx + 1e-9 and abs(l1[1] - cy) <= hy + 1e-9):
                        raise Refuse("RANGE", f"{m} in {c} leaves a routine region it was in")


# ------------------------------------------------------------------------------------------------ reports
def aggregate(recs: list[dict]) -> dict:
    """COUNTS ONLY over package records (fixed labels and integers; no id, path, part name or per-task number)."""
    a = {"packages": len(recs), "no_detail": 0, "scan_failed": 0, "clean": 0, "with_hit": 0, "fixed": 0, "refused": 0,
         "written": 0, "pairs": 0, "pairs_by_class": {k: 0 for k in CLASSES}, "edits_by_class": {k: 0 for k in CLASSES[:3]},
         "rel_made": 0, "rel_shifted": 0, "pairs_fixed": 0, "pairs_left": 0, "pairs_left_by_kind": {k: 0 for k in KINDS},
         "refused_by_code": {}, "pairs_refused_by_code": {}, "move_bands": {"< 0.5 mm": 0, "0.5-2 mm": 0, "2-10 mm": 0, ">= 10 mm": 0},
         "verify_target_min_ok": 0, "new_overlaps": 0, "packages_refused_with_hit": 0}
    rc, prc = Counter(), Counter()
    for r in recs:
        st = r.get("status")
        if r.get("code") == "NO_DETAIL":
            a["no_detail"] += 1
        if r.get("code") == "SCAN_FAILED":
            a["scan_failed"] += 1
        if st == "clean":
            a["clean"] += 1
            continue
        prs = r.get("pairs") or []
        if prs:
            a["with_hit"] += 1
        a["pairs"] += len(prs)
        for e in prs:
            a["pairs_by_class"][e.get("class") if e.get("class") in CLASSES else "OTHER"] += 1
        if st == "fixed":
            a["fixed"] += 1
            a["written"] += int(bool(r.get("written")))
            a["pairs_fixed"] += len(prs)
            a["verify_target_min_ok"] += 1
            for ed in r.get("edits") or []:
                a["edits_by_class"][ed["class"]] += 1
                if ed["class"] == "REL":
                    a["rel_made"] += int(bool(ed.get("rel_made")))
                    a["rel_shifted"] += int(bool(ed.get("shift_mm")))
                mv = abs(float(ed.get("move_mm") or ed.get("shift_mm") or 0.0))
                if ed["class"] != "REL" or ed.get("shift_mm"):
                    b = "< 0.5 mm" if mv < 0.5 else "0.5-2 mm" if mv < 2 else "2-10 mm" if mv < 10 else ">= 10 mm"
                    a["move_bands"][b] += 1
        else:
            a["refused"] += 1
            if prs:
                a["packages_refused_with_hit"] += 1
            rc[r.get("code") if r.get("code") in CODES else "ERROR"] += 1
            a["pairs_left"] += len(prs)
            for e in prs:
                k = e.get("kind") if e.get("kind") in KINDS else "prop-static"
                a["pairs_left_by_kind"][k] += 1
                if e.get("code"):
                    prc[e["code"] if e["code"] in CODES else "ERROR"] += 1
    a["refused_by_code"] = {k: rc[k] for k in CODES if rc[k]}
    a["pairs_refused_by_code"] = {k: prc[k] for k in CODES if prc[k]}
    return a


def aggregate_text(a: dict, dry: bool) -> str:
    L = ["overlapfix AGGREGATE (counts only)",
         f"  packages selected: {a['packages']}; without a detail record: {a['no_detail']}; scan failed in the detail: {a['scan_failed']}",
         f"  packages without a hit: {a['clean']}; with a hit: {a['with_hit']}",
         f"  packages fixed: {a['fixed']} (task.json written: {a['written']}{'; DRY RUN, nothing written' if dry else ''}); "
         f"refused (no edit): {a['refused']}",
         f"  hit pairs: {a['pairs']}; by class: " + ", ".join(f"{k} {a['pairs_by_class'][k]}" for k in CLASSES),
         f"  edits applied by class: " + ", ".join(f"{k} {a['edits_by_class'][k]}" for k in CLASSES[:3])
         + f" (REL made relative {a['rel_made']}, REL offset shifted {a['rel_shifted']})",
         "  moves applied (REST / WALL / shifted REL): " + ", ".join(f"{k} {v}" for k, v in a["move_bands"].items()),
         f"  pairs in fixed packages: {a['pairs_fixed']} (own-geometry re-check: every target pair >= +{CLEAR_MM - ROUND_ALLOW_MM:.3f} mm, "
         f"0 new overlaps, supports kept, in all {a['verify_target_min_ok']} fixed packages)",
         "  refused packages by reason: " + (", ".join(f"{k} {v}" for k, v in a["refused_by_code"].items()) or "none"),
         "  refused pairs by reason (pairs that are OTHER themselves): " + (", ".join(f"{k} {v}" for k, v in a["pairs_refused_by_code"].items()) or "none"),
         f"  EXPECTED from the re-check (overlapcheck --aggregate on these packages): packages with a hit "
         f"{a['packages_refused_with_hit']}, hit pairs {a['pairs_left']} (by kind: "
         + ", ".join(f"{k} {a['pairs_left_by_kind'][k]}" for k in KINDS) + ")"]
    return "\n".join(L)


def detail_text(r: dict) -> str:
    L = []
    st = r.get("status")
    if st == "clean":
        return f"{r['task']}: no hit"
    head = f"{r['task']}: {st.upper()}" + (f" {r['code']}: {r['why']}" if st == "refused" else "")
    L.append(head)
    for e in r.get("pairs") or []:
        L.append(f"  pair {e['a']} <-> {e['b']} ({e.get('kind')}): measured {e['measured_mm']:+.3f} mm at {e.get('worst_at')}"
                 + (f", geometry {e['geo_mm']:+.3f}" if e.get("geo_mm") is not None else "")
                 + f"; class {e.get('class')}" + (f" ({e['code']})" if e.get("code") else "")
                 + (f", moves {e['mover']}, normal toward it {[round(v, 3) for v in e['normal']]}" if e.get("mover") else "")
                 + (f"; hit in {', '.join(e.get('hit_conds') or [])}" if e.get("hit_conds") else "")
                 + (f"; after {e['after_mm']:+.3f} mm" if e.get("after_mm") is not None else ""))
    for ed in r.get("edits") or []:
        if ed["class"] == "REL":
            L.append(f"  edit REL {ed['field']}: {json.dumps(ed.get('before'))} -> {json.dumps(ed.get('after'))}"
                     + (f" (offset shifted {ed['shift_mm']:+.2f} mm along {ed.get('shift_axis')})" if ed.get("shift_mm") else ""))
        else:
            L.append(f"  edit {ed['class']} {ed['field']}: {ed['before']} -> {ed['after']} ({ed['move_mm']:+.2f} mm; exact "
                     f"{ed['exact_move_mm']:.3f} mm for +{CLEAR_MM} mm; conditions {', '.join(ed['scope'])})")
    v = r.get("verify") or {}
    if v and st == "fixed":
        L.append(f"  re-check (own geometry, {v.get('draws')} draws): targets min {v.get('target_min_mm'):+.3f} mm; new overlaps "
                 f"{v.get('new_overlaps')}; supports lost {v.get('support_lost')}")
    return "\n".join(L)


def write_private(path: Path, recs: list[dict]) -> None:
    fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    os.fchmod(fd, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump({"tool": "overlapfix", "packages": recs}, f, indent=1, default=str)


# ------------------------------------------------------------------------------------------------ main
_OUT = sys.stdout


def say(*a) -> None:
    print(*a, file=_OUT, flush=True)


def _silence() -> None:
    """USD prints lines naming files and prims on fd 1 / 2: both go to /dev/null; the tool prints on a saved stdout."""
    global _OUT
    sys.stdout.flush()
    sys.stderr.flush()
    _OUT = os.fdopen(os.dup(1), "w")
    null = os.open(os.devnull, os.O_WRONLY)
    os.dup2(null, 1)
    os.dup2(null, 2)


_SAFE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,40}$")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("packages", nargs="*", help="task package dirs (tasks/<TID>)")
    ap.add_argument("--pairs", required=True, help="overlapcheck's per-pair detail (--private-out JSON or --json-out lines)")
    ap.add_argument("--tasks-dir", default="", help="with --select: pick the packages from this tasks dir")
    ap.add_argument("--select", choices=("exposed", "others", "all"), default="")
    m = ap.add_mutually_exclusive_group(required=True)
    m.add_argument("--detail", action="store_true", help="per-package edits (EXPOSED packages only)")
    m.add_argument("--aggregate", action="store_true", help="counts only")
    ap.add_argument("--private-log", default="", help="per-package edits ONLY to this file (0600)")
    ap.add_argument("--dry-run", action="store_true", help="compute and report; write no task.json")
    ap.add_argument("--threshold-mm", type=float, default=THRESH_MM)
    a = ap.parse_args(argv)
    if a.aggregate:
        _silence()
    try:
        return _run(a)
    except Exception as ex:   # noqa: BLE001
        n = type(ex).__name__
        say(f"overlapfix: failed ({n if _SAFE.match(n) else 'other'})" + ("" if a.aggregate else f": {ex}"))
        return 3


def _run(a) -> int:
    pk = [Path(p) for p in a.packages]
    if a.select:
        from tools.overlapcheck import select   # noqa: PLC0415
        pk += select(Path(a.tasks_dir or REPO / "tasks"), a.select, REPO)
    if not pk:
        say("overlapfix: no packages")
        return 2
    if a.detail:
        from tools.overlapcheck import exam_named   # noqa: PLC0415
        named = exam_named(REPO)
        bad = [p for p in pk if p.name not in named]
        if bad:
            say(f"overlapfix: --detail is for exposed packages only: {len(bad)} selected package(s) no lineage exam names "
                f"(use --aggregate); nothing done")
            return 2
    detail = load_detail(Path(a.pairs))
    recs = []
    for d in pk:
        rec = Fixer(d, detail.get(d.name), a.threshold_mm).run(write=not a.dry_run)
        recs.append(rec)
        if a.detail:
            say(detail_text(rec))
    if a.private_log:
        write_private(Path(a.private_log), recs)
    say(aggregate_text(aggregate(recs), a.dry_run))
    if a.private_log:
        say("overlapfix: per-package edits written to the private log (0600)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
