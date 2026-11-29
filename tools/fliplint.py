"""tools/fliplint.py: does FlipOver's label read work on this package? (lineage 12, jh-l12-flipsplit; devbox build step)

FlipOver.label_dir (tasks/kit/inhand.py) reads which way a standing carton's label faces with the pole camera,
self-referenced: the side toward the camera, its typical (median) pixel against its own brightest (95th percentile)
pixels, split at `label_split(label_rgb, plain_rgb)` (the geometric midpoint between the label panel's largest
per-channel fraction of the board's light and the plain face's 1). No per-task constant; the read relies on three facts
about the carton, which this lint checks from the package's own authored data (task.json routine_cfg.flip and the
carton's visuals in isaac/setting.usda; nothing rendered, nothing measured, nothing secret):

  R1 colours  routine_cfg.flip has label_rgb and plain_rgb and label_split() is not None: the label panel returns at
              most half the board's light in every colour channel (inhand.LABEL_K_MAX).
  R2 print    the label face (the carton frame's +Z face, as the face_up ground truth reads it) carries light marks
              (decoded mean >= half the board's) over 8-45 % of each of label_dir's three height bands of its read
              window, for either end standing: so each band's brightest 5 % are lit print and its median the panel.
  R3 plain    dark marks (decoded mean < half the board's) on the -Z face cover <= 40 % of each band: the plain
              face's median stays its board.
  R4 colours' source  the label face's dominant mark is label_rgb and the carton's body plain_rgb (within a byte):
              the split is made from the carton's real colours.
  R5 own read the package's own python defines `label_dir` or reads `side_lum_split`: the kit's read would not be the
              one that runs.
  W1 stale    routine_cfg.flip still carries `side_lum_split`, the old per-task hand constant (ignored by the read).

A package is a flip task when its routine reads the label's direction on its mainline: routine.py builds make_flip_over /
make_flip_over_l10 (FlipOver / FlipOverL10). inhand3.TurnOver packages (make_turn_over) reach label_dir only after a
failed turn-over left the carton standing; they are reported apart and do not gate (label_dir returns None, "cannot
see", where R1 fails).

    <python with pxr> tools/fliplint.py <package dir>... [--json] [--counts]

--counts prints aggregates only (no task id, no colour, no geometry): flip tasks, covered by the rule without a
constant, refused per rule; turn-over tasks and how many are readable; stale constants. Exit 1 when any flip task is
refused.
"""
from __future__ import annotations

import json
import math
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from tasks.kit.colour import srgb_to_linear  # noqa: E402
from tasks.kit.inhand import label_split  # noqa: E402

FLIP_ROUTINES = re.compile(r"\b(make_flip_over|make_flip_over_l10|make_turn_over|FlipOver|FlipOverL10|TurnOver)\b")
TURN_OVER = re.compile(r"\b(make_turn_over|TurnOver)\b")
LOOK = re.compile(r"c_(\d{1,3})_(\d{1,3})_(\d{1,3})_(\d{1,3})")
PRINT_MIN, PRINT_MAX, PLAIN_DARK_MAX = 0.08, 0.45, 0.40   # per height band (a third of the window)
# label_dir's read window on the face toward the camera (inhand.py): lateral |y| < w/2 - 12 mm; from 25 mm above the
# support to 30 mm below the top end
WIN_LAT, WIN_LOW, WIN_HIGH = 0.012, 0.025, 0.03
GRID = 0.0005


def kind(pkg: Path) -> str | None:
    """'flip' (label_dir on the mainline: FlipOver / FlipOverL10), 'turnover' (inhand3.TurnOver: label_dir only after a
    failed turn-over left the carton standing), or None."""
    r = pkg / "routine.py"
    txt = r.read_text(errors="replace") if r.exists() else ""
    if not FLIP_ROUTINES.search(txt):
        return None
    return "turnover" if TURN_OVER.search(txt) else "flip"


def is_flip(pkg: Path) -> bool:
    return kind(pkg) is not None


def _lin_mean(rgb) -> float:
    return sum(srgb_to_linear(float(c) / 255.0) for c in rgb[:3]) / 3.0


def visuals(pkg: Path, name: str) -> list[dict]:
    """The carton's visual boxes in its own frame: [{lo, hi (xyz), rgb}] in authoring order (later ones on top)."""
    from pxr import Gf, Usd, UsdGeom, UsdShade   # noqa: PLC0415

    st = Usd.Stage.OpenMasked(str(pkg / "isaac" / "setting.usda"), Usd.StagePopulationMask(["/World/Props"]),
                              Usd.Stage.LoadNone)   # the props only: the room's dressing is never composed
    root = next((p for p in st.Traverse() if p.GetName() == name and p.IsA(UsdGeom.Xform)), None)
    if root is None:
        return []
    cache = UsdGeom.XformCache()
    W = cache.GetLocalToWorldTransform(root).GetInverse()
    out = []
    for p in Usd.PrimRange(root):
        if not p.IsA(UsdGeom.Mesh) or not p.GetName().startswith("visual"):
            continue
        tg = UsdShade.MaterialBindingAPI(p).GetDirectBindingRel().GetTargets()   # the look's name carries its bytes
        m = LOOK.search(tg[0].name) if tg else None
        if m is None:
            continue
        M = cache.GetLocalToWorldTransform(p) * W   # mesh -> carton frame
        ext = UsdGeom.Mesh(p).GetExtentAttr().Get() or [Gf.Vec3f(-0.5), Gf.Vec3f(0.5)]
        cs = [M.Transform(Gf.Vec3d(x, y, z)) for x in (ext[0][0], ext[1][0]) for y in (ext[0][1], ext[1][1])
              for z in (ext[0][2], ext[1][2])]
        lo = [min(c[i] for c in cs) for i in range(3)]
        hi = [max(c[i] for c in cs) for i in range(3)]
        out.append({"lo": lo, "hi": hi, "rgb": [int(m.group(i)) for i in (1, 2, 3)], "name": p.GetName()})
    return out


def face_cells(vis, size, face: int) -> list[list]:
    """label_dir's read window on face +Z (face=1) / -Z (face=-1), for either standing end: per 0.5 mm cell, the rgb of
    the mark seen there (the one standing furthest out of the face), None where the board shows."""
    L, w, h = size
    marks = [v for v in vis if (v["hi"][2] if face > 0 else -v["lo"][2]) >= h / 2 - 1e-4
             and (v["hi"][2] - v["lo"][2]) < 0.25 * h]
    ny = int(round((w - 2 * WIN_LAT) / GRID))
    out = []
    for end in (-1, 1):   # the end it stands on: local -x or +x down
        x0, x1 = (-L / 2 + WIN_LOW, L / 2 - WIN_HIGH) if end < 0 else (-L / 2 + WIN_HIGH, L / 2 - WIN_LOW)
        nx = int(round((x1 - x0) / GRID))
        cells = []
        for i in range(nx):   # along the length: the height when it stands (row-major: thirds are contiguous)
            x = x0 + (i + 0.5) * GRID
            for j in range(ny):
                y = -w / 2 + WIN_LAT + (j + 0.5) * GRID
                top, out_most = None, -1.0
                for v in marks:   # the mark standing furthest out of the face is the one seen
                    o = v["hi"][2] if face > 0 else -v["lo"][2]
                    if v["lo"][0] <= x <= v["hi"][0] and v["lo"][1] <= y <= v["hi"][1] and o > out_most:
                        top, out_most = v, o
                cells.append(None if top is None else tuple(top["rgb"]))
        out.append(cells)
    return out


def cover(cells: list, keep) -> list[float]:
    return [sum(1 for c in cs if c is not None and keep(c)) / max(1, len(cs)) for cs in cells]


def thirds(cells: list) -> list:
    """Each end's window cut into label_dir's three height bands (inhand.face_contrast): 3 x ends cell lists."""
    out = []
    for cs in cells:
        k = len(cs) // 3
        out += [cs[:k], cs[k:2 * k], cs[2 * k:]] if k else [cs]
    return out


def lint(pkg: Path) -> dict:
    t = json.loads((pkg / "task.json").read_text())
    rc = t.get("routine_cfg") or {}
    fl = rc.get("flip") or {}
    rep = {"flip": is_flip(pkg), "kind": kind(pkg), "refused": [], "warn": []}
    if not rep["flip"]:
        return rep
    if "side_lum_split" in fl:
        rep["warn"].append("W1")
    if any(re.search(r"def label_dir\b|side_lum_split", f.read_text(errors="replace")) for f in pkg.glob("*.py")):
        rep["refused"].append("R5")
    lab, pla = fl.get("label_rgb"), fl.get("plain_rgb")
    split = label_split(lab, pla) if lab and pla else None
    rep["split"] = None if split is None else round(split, 4)
    if split is None:
        rep["refused"].append("R1")
    tg = rc.get("target") or {}
    size = [float(v) for v in tg.get("size") or ()]
    if len(size) != 3 or not pla:
        rep["refused"].append("R2")
        return rep
    vis = visuals(pkg, tg.get("name") or "")
    board = _lin_mean(pla)
    light = lambda rgb: _lin_mean(rgb) >= 0.5 * board   # noqa: E731
    dark = lambda rgb: _lin_mean(rgb) < 0.5 * board   # noqa: E731
    up, down = (face_cells(vis, size, 1), face_cells(vis, size, -1)) if vis else ([[]] * 2, [[]] * 2)
    pr, dk = cover(thirds(up), light), cover(thirds(down), dark)   # per height band, both standing ends
    rep["print"], rep["plain_dark"] = [round(min(pr), 3), round(max(pr), 3)], [round(min(dk), 3), round(max(dk), 3)]
    if not up[0] or not (min(pr) >= PRINT_MIN and max(pr) <= PRINT_MAX):
        rep["refused"].append("R2")
    if not down[0] or max(dk) > PLAIN_DARK_MAX:
        rep["refused"].append("R3")
    # R4: the colours the split is made from are the carton's own: the label face's dominant mark is label_rgb and the
    # carton's body (its largest visual) is plain_rgb (within a byte)
    near = lambda a, b: a is not None and b is not None and max(abs(int(x) - int(y)) for x, y in zip(a, b)) <= 1   # noqa: E731
    seen = {}
    for c in up[0]:
        if c is not None:
            seen[c] = seen.get(c, 0) + 1
    panel = max(seen, key=seen.get) if seen else None
    body = max(vis, key=lambda v: math.prod(v["hi"][i] - v["lo"][i] for i in range(3)))["rgb"] if vis else None
    if not (lab and near(panel, lab) and near(body, pla)):
        rep["refused"].append("R4")
    return rep


def main(argv=None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    counts, js = "--counts" in args, "--json" in args
    pkgs = [Path(a) for a in args if not a.startswith("--")]
    n = cov = tn = tcov = 0
    ref: dict[str, int] = {}
    stale = 0
    out = {}
    for p in pkgs:
        if not (p / "task.json").exists():
            continue
        try:
            r = lint(p)
        except Exception as e:  # noqa: BLE001 - an unreadable package is refused, never skipped
            r = {"flip": is_flip(p), "kind": kind(p), "refused": ["read"], "warn": [], "error": type(e).__name__}
        if not r["flip"]:
            continue
        stale += "W1" in r["warn"]
        out[p.name] = r
        if r["kind"] == "turnover":   # reported, not gating: its designed path never reads the label's direction
            tn += 1
            tcov += not r["refused"]
            continue
        n += 1
        cov += not r["refused"]
        for k in r["refused"]:
            ref[k] = ref.get(k, 0) + 1
    if counts:
        print(f"flip tasks {n} covered without a constant {cov} refused {n - cov} by rule {dict(sorted(ref.items()))}; "
              f"turn-over tasks {tn} (label read only after a failed turn-over) readable {tcov}; stale side_lum_split {stale}")
    elif js:
        print(json.dumps(out, indent=1))
    else:
        for k, r in out.items():
            print(f"{k} ({r['kind']}): {'OK' if not r['refused'] else 'REFUSED ' + ','.join(r['refused'])} split {r.get('split')} "
                  f"print {r.get('print')} plain_dark {r.get('plain_dark')} {' '.join(r['warn'])}")
    return 1 if n - cov else 0


if __name__ == "__main__":
    sys.exit(main())
