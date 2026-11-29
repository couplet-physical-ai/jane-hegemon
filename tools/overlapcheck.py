#!/usr/bin/env python3
"""overlapcheck: colliders interpenetrating AT LOAD in a task package's episode scene (lineage-12 static-overlap check).

    python tools/overlapcheck.py <package dir>... --lab <lab tree> --work <dir> (--detail | --aggregate) [--private-out F]
    python tools/overlapcheck.py --tasks-dir <tasks> --select exposed|others|all ...    (packages chosen by exam names)

The rule (Hegemon 12:12Z Nov 28, diag/l12-set-cost.md "static-overlap check for every task scene"; overseer 21:14Z):
at the nominal layout AND at the layout spread's extremes, every pair of colliders (static and dynamic, props and
setting, jointed parts at their start state, the robot at its start pose) interpenetrating beyond the contact offset,
listed per task; a hit is a scene error, fixed from the setting.

How a scene is built: exactly as a lane builds it. For each condition of the task the episode stage is written by
tasks.kit.stage.write_stage (the task.json, the package's setting and realism layers, the lab tree's OpenYAM cell and
PhysicsScene, the condition's layout with the kit params a lane carries: the dressing key the task was built with,
colour "linear" when the setting carries the decoded-colour stamp); the dressing models are linked the lane's way
(tasks.kit.dressing.ensure; looks only). Layouts (tasks.kit.layout, the same function, its generator replaced by one
that returns the ends of each draw): the nominal one (no jitter) and the spread's extremes: every jittered item at a
corner of its own (x, y, yaw) range, all 8 sign patterns, plus the patterns where items are split into two groups moving
in opposite directions (one split per bit of the item's index, so every pair of items moves apart and towards each other
in at least one layout). Identical layouts are run once.

How a pair's depth is measured: PhysX's own narrow phase (omni.physx, the stage's own PhysicsScene: GPU dynamics, the
lane's rate), one simulate() call with gravity 0, every rigid body's velocity 0, startsAsleep off and a contact report
(threshold 0) on every body. The narrow phase runs on the poses at t = 0 before the solver moves anything, so the
reported separations are the load-time geometry (writing poses back to USD is off). Chosen over the scene-query API
because omni.physx exposes overlap tests without a depth; the contact report is PhysX's own depth with its own pair
filter. Two passes:
- A (per condition and layout): the lane's scene as built. Pairs PhysX never pairs are excluded by PhysX itself:
  shapes of one body, jointed bodies (UsdPhysics joints' collisionEnabled false), filtered pairs, collision groups,
  articulation parent/child links. Static-static pairs are never paired by PhysX, so they are pass B's.
- B (once per task, nominal condition and layout): every static collider is made a dynamic body for the check only:
  grouped per setting item (/World/Setting/<item>, /World/Props/dressing/<model>) as one compound (its own parts are
  welded, never a pair), the lab cell's statics one body each; triangle-mesh statics stay static (PhysX would hull them
  on a body). Only pairs of two originally static colliders of different items are read from pass B.
Pairs inside the lab cell (robot links and the cell's own statics, the same in every task) are counted apart as
cell-internal, never as a task's hit. Deformables and particle objects are not in the contact report (counted).

Thresholds: a pair is reported below -0.05 mm (--threshold-mm) and flagged below -0.2 mm (--flag-mm).
Pair kinds: static-static, prop-static, prop-prop, articulated-link (a robot link or a jointed part on either side).

Declared interferences (designed press fits, e.g. a compliant lid seal pressed into its band): an optional task.json
block `"declared_interference": [{"a": "lid/seal", "b": "tub/band", "a_glob": "*/lid*/seal*", "b_glob": "*/tub*/band*",
"depth_mm": 0.40, "pairs": 16, "source": "<why / source>"}]` (a_glob / b_glob over the composed stage's collider prim
paths when present, else a / b as globs; either order). A matching pair is not a scene error: it is reported as
"declared interference: measured -X (declared -0.40)" and FAILS only if any layout's |measured - declared| > 0.05 mm;
an entry nothing matches FAILS (the press fit is not there), and so does one whose matched pair count differs from
`pairs` when given. Undeclared pairs keep the scene-error lines.

Output modes:
- --detail (non-sealed packages only): per task, per pair: prim paths, kind, depth at the nominal layout per condition,
  the worst depth over the extremes and where, the contact normal and point (JSON lines with --json-out, and a text table).
- --aggregate (sealed packages): COUNTS ONLY on stdout: packages scanned / failed / with a hit / with a flag, hits by
  depth band and by pair kind, nominal vs extremes-only, cell-internal. No task id, prim path, title, label or text, and
  USD / Isaac output is silenced (it names prims and files); a failure prints its exception type only.
- --private-out FILE: the per-pair detail goes ONLY to FILE (mode 0600), stdout as --aggregate.
"""
from __future__ import annotations

import argparse
import fnmatch
import json
import math
import os
import re
import shutil
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

THRESH_MM = 0.05
FLAG_MM = 0.2
DECLARED_TOL_MM = 0.05   # a declared (designed) interference passes when |measured - declared| <= this
BANDS = ((0.05, 0.2), (0.2, 0.5), (0.5, 1.0), (1.0, 5.0), (5.0, math.inf))
KINDS = ("static-static", "prop-static", "prop-prop", "articulated-link")
STATICISH = ("static", "kinematic")


# ------------------------------------------------------------------------------------------------ layouts (stdlib)
class _EndsRandom:
    """Stands in for random.Random inside tasks.kit.layout: uniform(a, b) returns a or b by a fixed sign plan, so the
    layout is the lane's own function at the ends of its draws. layout() draws three per present item (x, y, yaw), in
    its own order."""

    def __init__(self, plan):
        self.plan = plan          # callable(draw index) -> +1 / -1
        self.i = 0

    def uniform(self, a, b):
        s = self.plan(self.i)
        self.i += 1
        return float(b) if s > 0 else float(a)


class _EndsModule:
    def __init__(self, plan):
        self._plan = plan

    def Random(self, *_a, **_k):   # noqa: N802 - mirrors random.Random
        return _EndsRandom(self._plan)


def _layout_with(task: dict, condition: str, plan) -> dict:
    import tasks.kit as K   # noqa: PLC0415
    orig = K.random
    K.random = _EndsModule(plan)
    try:
        return K.layout(task, condition, 0)
    finally:
        K.random = orig


def _items(task: dict, condition: str) -> dict:
    import tasks.kit as K   # noqa: PLC0415
    lay = task.get("layout") or {}
    cond = (lay.get("conditions") or {}).get(condition) or {}
    return K._merge(lay.get("items") or {}, cond.get("items") or {})


def layout_draw_order(task: dict, condition: str) -> list[str]:
    """The present items in tasks.kit.layout's draw order (items riding on another come after it)."""
    items = _items(task, condition)
    order = sorted(items, key=lambda n: (1 if items[n].get("rel") else 0, n))
    return [n for n in order if not items[n].get("absent")]


def jittered(task: dict, condition: str) -> list[str]:
    items = _items(task, condition)
    return [n for n in layout_draw_order(task, condition)
            if any(float(v) for v in (items[n].get("jitter_xy") or [0.0, 0.0])) or float(items[n].get("jitter_yaw_deg") or 0.0)]


def extreme_layouts(task: dict, condition: str) -> list[tuple[str, dict]]:
    """[(label, layout)]: "nominal" (no jitter: tasks.kit.layout with every draw at the middle of its range) first, then
    the spread's extremes (see the module doc), identical layouts once (the first label kept)."""
    order = layout_draw_order(task, condition)
    jit = jittered(task, condition)
    out: list[tuple[str, dict]] = []
    seen: set[str] = set()

    def add(label, lay):
        key = json.dumps(lay["items"], sort_keys=True)
        if key not in seen:
            seen.add(key)
            out.append((label, lay))

    # nominal: every draw at 0 (uniform(-j, j) with j's middle). _EndsRandom only returns ends, so draw zero directly.
    import tasks.kit as K   # noqa: PLC0415

    class _Mid:
        def uniform(self, a, b):
            return (float(a) + float(b)) / 2.0

    class _MidMod:
        def Random(self, *_a, **_k):   # noqa: N802
            return _Mid()
    orig = K.random
    K.random = _MidMod()
    try:
        add("nominal", K.layout(task, condition, 0))
    finally:
        K.random = orig
    if not jit:
        return out
    nbits = math.ceil(math.log2(len(jit))) if len(jit) > 1 else 0
    for bit in [None, *range(nbits)]:
        for sx in (1, -1):
            for sy in (1, -1):
                for sw in (1, -1):
                    def plan(i, sx=sx, sy=sy, sw=sw, bit=bit):
                        item = order[i // 3]
                        s = (sx, sy, sw)[i % 3]
                        if bit is not None and item in jit and (jit.index(item) >> bit) & 1:
                            s = -s
                        return s
                    lab = f"x{'+' if sx > 0 else '-'}y{'+' if sy > 0 else '-'}w{'+' if sw > 0 else '-'}" + \
                          ("" if bit is None else f"/split{bit}")
                    add(lab, _layout_with(task, condition, plan))
    return out


def kit_params(task: dict, condition: str, layout: dict, setting_text: str) -> dict:
    """The kit params a lane's episode carries for this condition (tasks.kit.base_episode + the compiler's exam keys):
    the dressing key the task's level runs under (its own realism key: tasks.kit.stage.sublayers refuses any other) and
    colour "linear" when the setting layer carries the decoded-colour stamp (lineage 12's world)."""
    import tasks.kit as K   # noqa: PLC0415
    from tasks.kit import colour   # noqa: PLC0415
    seed = K.seed_for(task, condition, "reg", 0)
    kit = {"tid": task["id"], "condition": condition, "profile": "reg", "seed": seed, "layout": layout,
           "scene_sha256": task.get("scene_sha256") or {}}
    lvl = int(task.get("dressing_level") or 1)
    if lvl >= 3:
        key = {3: "l3_key", 4: "l4_key", 5: "l5_key", 7: "l7_key", 8: "l8_key"}.get(lvl, "l6_key")
        kit["dressing"] = (task.get("realism") or {}).get(key)
    if colour.text_is_linear(setting_text):
        kit["colour"] = colour.MARK_VALUE
    return kit


# ------------------------------------------------------------------------------------------------ pairs (stdlib)
def owner(path: str) -> str:
    """The item a collider belongs to: the lab cell, a setting item, a dressing model, a prop, an era-2 object."""
    p = path.split("/")
    if len(p) > 2 and p[1] == "World":
        if p[2] == "Bench":
            return "cell"
        if p[2] == "Setting" and len(p) > 3:
            return "setting:" + p[3]
        if p[2] == "Props" and len(p) > 3:
            if p[3] == "dressing" and len(p) > 4:
                return "dressing:" + p[4]
            return "prop:" + p[3]
        if p[2] == "Era2" and len(p) > 3:
            return "era2:" + p[3]
    return "/".join(p[:3])


def kind_of(a: str, b: str) -> str:
    """Pair kind from the two sides' kinds (static | kinematic | prop | jointed | robot)."""
    s = {a, b}
    if "robot" in s or "jointed" in s:
        return "articulated-link"
    if a in STATICISH and b in STATICISH:
        return "static-static"
    if a == "prop" and b == "prop":
        return "prop-prop"
    return "prop-static"


def band(depth_mm: float) -> str:
    d = -depth_mm
    for lo, hi in BANDS:
        if lo <= d < hi:
            return f"{lo:g}-{hi:g} mm" if hi != math.inf else f">= {lo:g} mm"
    return "shallower"


def merge_pair(store: dict, key: tuple, rec: dict, where: str, cond: str, nominal: bool) -> None:
    """Fold one layout's contact of a pair into the task's pair record (worst depth and where; nominal depth per
    condition)."""
    cur = store.get(key)
    if cur is None:
        cur = store[key] = {"a": rec["a"], "b": rec["b"], "side_a": rec["side_a"], "side_b": rec["side_b"],
                            "kind": rec["kind"], "pass": rec["pass"], "worst_mm": rec["depth_mm"], "worst_at": where,
                            "normal": rec["normal"], "point": rec["point"], "nominal_mm": {}, "layouts_hit": 0,
                            "by_layout": {}}
    if rec["depth_mm"] < cur["worst_mm"]:
        cur.update(worst_mm=rec["depth_mm"], worst_at=where, normal=rec["normal"], point=rec["point"])
    if nominal:
        prev = cur["nominal_mm"].get(cond)
        cur["nominal_mm"][cond] = rec["depth_mm"] if prev is None else min(prev, rec["depth_mm"])
    cur["layouts_hit"] += 1
    prev = cur.setdefault("by_layout", {}).get(where)
    cur["by_layout"][where] = round(rec["depth_mm"] if prev is None else min(prev, rec["depth_mm"]), 4)


def finish(store: dict, threshold_mm: float) -> list[dict]:
    out = [dict(v) for v in store.values() if v["worst_mm"] < -threshold_mm]
    for v in out:
        v["worst_mm"] = round(v["worst_mm"], 4)
        v["nominal_mm"] = {c: round(d, 4) for c, d in sorted(v["nominal_mm"].items())}
    return sorted(out, key=lambda v: v["worst_mm"])


def declared_entries(task: dict) -> list[dict]:
    """task.json `declared_interference` (optional): a DESIGNED interference at load, the mechanism and not a scene
    error (e.g. a compliant lid seal pressed into its band: the real lip's compression):
        [{"a": "lid/seal", "b": "tub/band", "a_glob": "*/lid*/seal*", "b_glob": "*/tub*/band*", "depth_mm": 0.40,
          "pairs": 16, "source": "<why / source>"}]
    Matching is on a_glob / b_glob (fnmatch over the collider prim paths of the composed stage) when present, else on
    a / b as globs. depth_mm >= 0 (the measured separation is -depth_mm). `pairs` (optional, int >= 1): the matched
    pair count must equal it. Malformed -> ValueError (the package fails)."""
    out = []
    for i, e in enumerate(task.get("declared_interference") or []):
        if not isinstance(e, dict):
            raise ValueError(f"declared_interference[{i}]: not an object")
        ga, gb = e.get("a_glob", e.get("a")), e.get("b_glob", e.get("b"))
        n = e.get("pairs")
        if not isinstance(ga, str) or not ga or not isinstance(gb, str) or not gb \
                or isinstance(e.get("depth_mm"), bool) or not isinstance(e.get("depth_mm"), (int, float)) \
                or float(e["depth_mm"]) < 0 or not isinstance(e.get("source"), str) or not e["source"].strip() \
                or (n is not None and (isinstance(n, bool) or not isinstance(n, int) or n < 1)):
            raise ValueError(f"declared_interference[{i}]: want {{a_glob|a, b_glob|b, depth_mm >= 0, source, [pairs >= 1]}}")
        out.append({"a": ga, "b": gb, "depth_mm": float(e["depth_mm"]), "source": e["source"], "pairs": n})
    return out


def _declared_match(p: dict, e: dict) -> bool:
    a, b = p["a"], p["b"]
    m = fnmatch.fnmatchcase
    return (m(a, e["a"]) and m(b, e["b"])) or (m(a, e["b"]) and m(b, e["a"]))


def apply_declared(pairs: list[dict], declared: list[dict], tol_mm: float = DECLARED_TOL_MM) -> tuple[list, list, list]:
    """Split a package's reported pairs by its declared interferences. -> (undeclared pairs: scene errors as before,
    declared pairs: each with `declared` = {depth_mm, source, entry, measured_min_mm / measured_max_mm (over every
    layout's depth), dev_mm (the largest |measured - (-depth_mm)|), ok}, entry failures: [{entry, depth_mm, source,
    why, matched, pairs}] for an entry nothing measured (the designed press fit is not there) or whose matched pair
    count differs from its `pairs`). A declared pair FAILS when any layout's depth is off by more than tol_mm."""
    undeclared, matched, count = [], [], Counter()
    for p in pairs:
        idx = next((i for i, e in enumerate(declared) if _declared_match(p, e)), None)
        if idx is None:
            undeclared.append(p)
            continue
        e = declared[idx]
        count[idx] += 1
        meas = [float(v) for v in (p.get("by_layout") or {}).values()] or [float(p["worst_mm"])]
        dev = max(abs(v + e["depth_mm"]) for v in meas)
        matched.append({**p, "declared": {"depth_mm": e["depth_mm"], "source": e["source"], "entry": idx,
                                          "measured_min_mm": round(min(meas), 4), "measured_max_mm": round(max(meas), 4),
                                          "dev_mm": round(dev, 4), "ok": dev <= tol_mm + 1e-9}})
    bad = []
    for i, e in enumerate(declared):
        if not count[i]:
            bad.append({"entry": i, "depth_mm": e["depth_mm"], "source": e["source"], "why": "not measured",
                        "matched": 0, "pairs": e.get("pairs")})
        elif e.get("pairs") is not None and count[i] != e["pairs"]:
            bad.append({"entry": i, "depth_mm": e["depth_mm"], "source": e["source"], "why": "pair count",
                        "matched": count[i], "pairs": e["pairs"]})
    return undeclared, matched, bad


def aggregate(results: list[dict], threshold_mm: float = THRESH_MM, flag_mm: float = FLAG_MM) -> dict:
    """COUNTS ONLY from per-package results ({"ok", "pairs", "cell_internal", "not_covered", ...}); nothing in the
    returned dict is a name, an id or a path (fixed labels and integers)."""
    agg = {"packages_scanned": 0, "packages_failed": 0, "packages_with_hit": 0, "packages_with_flag": 0,
           "packages_with_static_static_hit": 0, "packages_with_robot_pair": 0, "hit_pairs": 0, "flagged_pairs": 0,
           "hits_by_band": {band(-(lo + 1e-9)): 0 for lo, _ in BANDS},
           "hits_by_kind": {k: 0 for k in KINDS}, "flags_by_kind": {k: 0 for k in KINDS},
           "hits_at_nominal": 0, "hits_at_extremes_only": 0,
           "cell_internal_pairs_max": 0, "packages_with_deformable_or_particle_objects_not_covered": 0,
           "failures_by_type": {}, "layouts_run": 0, "conditions_run": 0,
           "declared_pairs": 0, "declared_pass": 0, "declared_fail": 0, "declared_unmatched": 0,
           "packages_with_declared": 0, "packages_with_declared_fail": 0}
    fails = Counter()
    for r in results:
        if not r.get("ok"):
            agg["packages_failed"] += 1
            et = str(r.get("error_type") or "error")
            fails[et if _SAFE_TYPE.match(et) else "other"] += 1
            continue
        agg["packages_scanned"] += 1
        agg["layouts_run"] += int(r.get("layouts_run") or 0)
        agg["conditions_run"] += int(r.get("conditions_run") or 0)
        pairs = [p for p in r.get("pairs") or [] if p["worst_mm"] < -threshold_mm]
        if pairs:
            agg["packages_with_hit"] += 1
        if any(p["worst_mm"] < -flag_mm for p in pairs):
            agg["packages_with_flag"] += 1
        if any(p["kind"] == "static-static" for p in pairs):
            agg["packages_with_static_static_hit"] += 1
        if any("robot" in (p.get("side_a"), p.get("side_b")) for p in pairs):
            agg["packages_with_robot_pair"] += 1
        for p in pairs:
            agg["hit_pairs"] += 1
            b = band(p["worst_mm"])
            agg["hits_by_band"][b] = agg["hits_by_band"].get(b, 0) + 1   # "shallower": only with --threshold-mm < 0.05
            agg["hits_by_kind"][p["kind"]] += 1
            if p["worst_mm"] < -flag_mm:
                agg["flagged_pairs"] += 1
                agg["flags_by_kind"][p["kind"]] += 1
            if any(d < -threshold_mm for d in (p.get("nominal_mm") or {}).values()):
                agg["hits_at_nominal"] += 1
            else:
                agg["hits_at_extremes_only"] += 1
        dec, unm = r.get("declared") or [], r.get("declared_unmatched") or []
        if dec or unm:
            agg["packages_with_declared"] += 1
        bad = sum(1 for p in dec if not p["declared"]["ok"]) + len(unm)
        agg["declared_pairs"] += len(dec)
        agg["declared_pass"] += sum(1 for p in dec if p["declared"]["ok"])
        agg["declared_fail"] += sum(1 for p in dec if not p["declared"]["ok"])
        agg["declared_unmatched"] += len(unm)
        if bad:
            agg["packages_with_declared_fail"] += 1
        agg["cell_internal_pairs_max"] = max(agg["cell_internal_pairs_max"], len(r.get("cell_internal") or []))
        if (r.get("not_covered") or {}).get("deformable_or_particle", 0):
            agg["packages_with_deformable_or_particle_objects_not_covered"] += 1
    agg["failures_by_type"] = dict(sorted(fails.items()))
    return agg


_SAFE_TYPE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,40}$")


def aggregate_text(agg: dict, threshold_mm: float = THRESH_MM, flag_mm: float = FLAG_MM) -> str:
    """The aggregate as text: fixed labels and integers only (an exception type that is not a plain identifier is
    printed as 'other')."""
    L = [f"overlapcheck AGGREGATE (counts only; reported below -{threshold_mm:g} mm, flagged below -{flag_mm:g} mm)",
         f"  packages scanned: {agg['packages_scanned']}",
         f"  packages failed: {agg['packages_failed']}",
         f"  conditions run: {agg['conditions_run']}; layouts run (nominal + extremes): {agg['layouts_run']}",
         f"  packages with a hit: {agg['packages_with_hit']}",
         f"  packages with a flag: {agg['packages_with_flag']}",
         f"  packages with a static-static hit: {agg['packages_with_static_static_hit']}",
         f"  packages with a robot pair hit: {agg['packages_with_robot_pair']}",
         f"  hit pairs: {agg['hit_pairs']} (flagged {agg['flagged_pairs']}); at the nominal layout {agg['hits_at_nominal']}, "
         f"at the extremes only {agg['hits_at_extremes_only']}",
         "  hits by depth band:"]
    for k, v in agg["hits_by_band"].items():
        L.append(f"    {k}: {int(v)}")
    L.append("  hits by pair kind (flagged):")
    for k in KINDS:
        L.append(f"    {k}: {int(agg['hits_by_kind'][k])} ({int(agg['flags_by_kind'][k])})")
    L.append(f"  declared interferences (task.json declared_interference; not scene errors, not in the hits above): "
             f"pairs {int(agg.get('declared_pairs', 0))}, pass {int(agg.get('declared_pass', 0))}, FAIL "
             f"{int(agg.get('declared_fail', 0))} (|measured - declared| > {DECLARED_TOL_MM:g} mm), entries FAILED (not measured "
             f"or pair count != declared) {int(agg.get('declared_unmatched', 0))}; packages with a declared FAIL {int(agg.get('packages_with_declared_fail', 0))}")
    L.append(f"  cell-internal pairs (the lab cell's own, not a task's; max per package): {agg['cell_internal_pairs_max']}")
    L.append(f"  packages with deformable / particle objects (not in the contact report): "
             f"{agg['packages_with_deformable_or_particle_objects_not_covered']}")
    if agg["failures_by_type"]:
        L.append("  failures by exception type: " + ", ".join(
            f"{k if _SAFE_TYPE.match(k) else 'other'} {int(v)}" for k, v in agg["failures_by_type"].items()))
    return "\n".join(L)


def detail_text(results: list[dict], threshold_mm: float = THRESH_MM, flag_mm: float = FLAG_MM) -> str:
    L = []
    for r in results:
        if not r.get("ok"):
            L.append(f"{r.get('task')}: FAILED {r.get('error_type')}: {r.get('error', '')[:300]}")
            continue
        pairs = [p for p in r.get("pairs") or [] if p["worst_mm"] < -threshold_mm]
        L.append(f"{r['task']}: {len(pairs)} pair(s) below -{threshold_mm:g} mm ({sum(p['worst_mm'] < -flag_mm for p in pairs)} "
                 f"flagged); conditions {r.get('conditions_run')}, layouts {r.get('layouts_run')}; cell-internal "
                 f"{len(r.get('cell_internal') or [])}; {r.get('seconds', 0):.0f} s")
        for p in pairs:
            flag = "FLAG " if p["worst_mm"] < -flag_mm else "     "
            nom = ", ".join(f"{c} {d:+.3f}" for c, d in p["nominal_mm"].items()) or "none at nominal"
            L.append(f"  {flag}{p['worst_mm']:+.3f} mm  {p['kind']} ({p['side_a']}-{p['side_b']}, pass {p['pass']})  "
                     f"{p['a']}  <->  {p['b']}")
            L.append(f"         worst at {p['worst_at']}; nominal: {nom}; layouts hit {p['layouts_hit']}; normal "
                     f"{[round(x, 3) for x in p['normal']]}; point {[round(x, 4) for x in p['point']]}")
            seeds = {k: v for k, v in (p.get("by_layout") or {}).items() if "|seed " in k}
            if seeds:
                L.append("         at the asked seeds: " + ", ".join(f"{k} {v:+.3f}" for k, v in sorted(seeds.items())))
        for p in r.get("declared") or []:
            d = p["declared"]
            L.append(f"  declared interference: measured {d['measured_min_mm']:+.3f} .. {d['measured_max_mm']:+.3f} mm "
                     f"(declared -{d['depth_mm']:.2f}) {'PASS' if d['ok'] else 'FAIL'} (dev {d['dev_mm']:.3f} mm)  {p['a']}  <->  "
                     f"{p['b']}  (in {p.get('layouts_hit')} of {r.get('layouts_run')} layouts)  [{d['source'][:80]}]")
        for u in r.get("declared_unmatched") or []:
            what = ("NOT MEASURED" if u.get("why", "not measured") == "not measured"
                    else f"PAIR COUNT {u.get('matched')} (declared {u.get('pairs')})")
            L.append(f"  declared interference #{u['entry']} (-{u['depth_mm']:.2f} mm) {what}: FAIL  [{u['source'][:80]}]")
    return "\n".join(L)


def write_private(path: Path, results: list[dict]) -> None:
    """The per-pair detail to `path` only, mode 0600 (created or truncated), never echoed."""
    path = Path(path)
    fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    os.fchmod(fd, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump({"tool": "overlapcheck", "results": results}, f)


# ------------------------------------------------------------------------------------------------ selection (stdlib)
def exam_named(repo: Path) -> set[str]:
    """Every task id any lineage exam on this checkout names (scripts/lineages.py exam_task_ids)."""
    sys.path.insert(0, str(repo))
    from scripts.lineages import exam_task_ids   # noqa: PLC0415
    ids: set[str] = set()
    for f in sorted((Path(repo) / "pack" / "exams").glob("lineage-*.json")):
        ids |= exam_task_ids(json.loads(f.read_text()))
    return ids


def select(tasks_dir: Path, which: str, repo: Path) -> list[Path]:
    import tasks.kit as K   # noqa: PLC0415
    dirs = K.task_dirs(Path(tasks_dir))
    if which == "all":
        return dirs
    named = exam_named(repo)
    return [d for d in dirs if (d.name in named) == (which == "exposed")]


# ------------------------------------------------------------------------------------------------ Isaac side
class Scanner:
    """One Isaac process scanning packages (box side, the lanes' python)."""

    def __init__(self, lab: Path, work: Path, quiet: bool, log=print):
        self.lab, self.work, self.log = Path(lab), Path(work), log
        from isaacsim import SimulationApp   # noqa: PLC0415
        lvl = "fatal" if quiet else "error"
        self.app = SimulationApp({"headless": True, "extra_args": [f"--/log/fileLogLevel={lvl}", f"--/log/outputStreamLevel={lvl}"]})
        import carb   # noqa: PLC0415
        import omni.physx   # noqa: PLC0415
        st = carb.settings.get_settings()
        st.set("/physics/updateToUsd", False)              # the check never writes a pose back
        st.set("/physics/updateVelocitiesToUsd", False)
        self.simi = omni.physx.get_physx_simulation_interface()

    def close(self):
        try:
            self.app.close()
        except Exception:   # noqa: BLE001
            pass

    # -- stage index
    def _index(self, stage):
        from pxr import Usd, UsdPhysics   # noqa: PLC0415
        bodies, kin, art_roots, jointed, colliders = {}, set(), [], set(), {}
        meshy = set()
        for p in Usd.PrimRange.Stage(stage, Usd.TraverseInstanceProxies(Usd.PrimDefaultPredicate)):
            path = str(p.GetPath())
            if p.HasAPI(UsdPhysics.RigidBodyAPI):
                en = p.GetAttribute("physics:rigidBodyEnabled")
                if not (en and en.Get() is False):
                    bodies[path] = p
                    k = p.GetAttribute("physics:kinematicEnabled")
                    if k and k.Get():
                        kin.add(path)
            if p.HasAPI(UsdPhysics.ArticulationRootAPI):
                art_roots.append(path)
            if p.IsA(UsdPhysics.Joint) and not path.startswith("/World/Bench"):
                j = UsdPhysics.Joint(p)
                for rel in (j.GetBody0Rel(), j.GetBody1Rel()):
                    for t in rel.GetTargets():
                        jointed.add(str(t))
            if p.HasAPI(UsdPhysics.CollisionAPI):
                ce = p.GetAttribute("physics:collisionEnabled")
                if ce and ce.Get() is False:
                    continue
                colliders[path] = p
                if p.GetTypeName() == "Mesh":
                    a = p.GetAttribute("physics:approximation")
                    apx = str(a.Get()) if a and a.Get() else "none"
                    if apx in ("none", "meshSimplification"):
                        meshy.add(path)
        body_of = {}
        for c in colliders:
            q = c
            while q and q != "/":
                if q in bodies:
                    break
                q = q.rsplit("/", 1)[0] or "/"
            body_of[c] = q if q in bodies else None

        def under(path, roots):
            return any(path == r or path.startswith(r + "/") for r in roots)
        robot = {b for b in bodies if b.startswith("/World/Bench/") and under(b, art_roots)} | \
                {b for b in bodies if b.startswith("/World/Bench/")}
        jointed_bodies = set()
        for t in jointed:   # a joint's target may be a body or a prim inside one
            q = t
            while q and q != "/":
                if q in bodies:
                    jointed_bodies.add(q)
                    break
                q = q.rsplit("/", 1)[0] or "/"

        def side(c):
            b = body_of.get(c)
            if b is None:
                return "static"
            if b in robot:
                return "robot"
            if b in kin:
                return "kinematic"
            if b in jointed_bodies:
                return "jointed"
            return "prop"
        return {"bodies": bodies, "colliders": colliders, "body_of": body_of, "side": side, "meshy": meshy,
                "art_roots": art_roots}

    def _prepare(self, stage, idx):
        """Check-only edits in the session layer: gravity 0, velocities 0, awake, a contact report on every body."""
        from pxr import Usd, UsdPhysics   # noqa: PLC0415
        self.dt = 1.0 / 480.0
        with Usd.EditContext(stage, stage.GetSessionLayer()):
            for p in stage.Traverse():
                if p.IsA(UsdPhysics.Scene):
                    UsdPhysics.Scene(p).CreateGravityMagnitudeAttr().Set(0.0)
                    self.dt = 1.0 / float(p.GetAttribute("physxScene:timeStepsPerSecond").Get() or 60)
            for side in ("left", "right"):   # the lane server's arm control variant (gravity on: anvil_teleop)
                arm = stage.GetPrimAtPath(f"/World/Bench/{side}_arm")
                if arm and arm.GetVariantSets().HasVariantSet("control"):
                    arm.GetVariantSets().GetVariantSet("control").SetVariantSelection("anvil_teleop")
            self.reported = 0
            for path, p in idx["bodies"].items():
                q = stage.GetPrimAtPath(path)
                if q.IsInstanceProxy():
                    continue
                self._report(q)
                self.reported += 1

    def _report(self, q):
        from pxr import Gf, PhysxSchema, Sdf, UsdPhysics   # noqa: PLC0415
        rb = UsdPhysics.RigidBodyAPI(q) if q.HasAPI(UsdPhysics.RigidBodyAPI) else UsdPhysics.RigidBodyAPI.Apply(q)
        rb.CreateVelocityAttr().Set(Gf.Vec3f(0, 0, 0))
        rb.CreateAngularVelocityAttr().Set(Gf.Vec3f(0, 0, 0))
        PhysxSchema.PhysxRigidBodyAPI.Apply(q).CreateSleepThresholdAttr().Set(0.0)
        q.CreateAttribute("physxRigidBody:startsAsleep", Sdf.ValueTypeNames.Bool).Set(False)
        PhysxSchema.PhysxContactReportAPI.Apply(q).CreateThresholdAttr().Set(0.0)

    def _set_layout(self, stage, lay):
        from pxr import Gf, Usd   # noqa: PLC0415
        with Usd.EditContext(stage, stage.GetSessionLayer()):
            for name, it in (lay.get("items") or {}).items():
                if it.get("absent"):
                    continue
                for root in ("/World/Props/", "/World/Era2/"):
                    q = stage.GetPrimAtPath(root + name)
                    if q and q.IsValid() and q.GetAttribute("xformOp:translate"):
                        x, y, z = it["at"]
                        w, a, b, c = it["orient"]
                        q.GetAttribute("xformOp:translate").Set(Gf.Vec3d(x, y, z))
                        q.GetAttribute("xformOp:orient").Set(Gf.Quatf(w, a, b, c))

    def _step(self, stage_id):
        from pxr import PhysicsSchemaTools as PST   # noqa: PLC0415
        self.simi.attach_stage(stage_id)
        try:
            self.simi.simulate(self.dt, 0.0)
            self.simi.fetch_results()
            hs, data = self.simi.get_contact_report()
            out = []
            for h in hs:
                a, b = str(PST.intToSdfPath(h.collider0)), str(PST.intToSdfPath(h.collider1))
                best = None
                for i in range(h.contact_data_offset, h.contact_data_offset + h.num_contact_data):
                    d = data[i]
                    if best is None or d.separation < best.separation:
                        best = d
                if best is not None:
                    out.append((a, b, float(best.separation) * 1000.0, [float(v) for v in best.normal],
                                [float(v) for v in best.position]))
            return out
        finally:
            self.simi.detach_stage()

    def _static_pass(self, stage, idx):
        """Pass B edits: every static collider (not a triangle mesh) into a dynamic body, grouped per item."""
        from pxr import Usd, UsdPhysics   # noqa: PLC0415
        groups = {}
        for c in idx["colliders"]:
            if idx["body_of"][c] is not None or c in idx["meshy"]:
                continue
            o = owner(c)
            root = None
            if o.startswith("setting:"):
                root = "/World/Setting/" + o[len("setting:"):]
            elif o.startswith("dressing:"):
                root = "/World/Props/dressing/" + o[len("dressing:"):]
            if root is None or not (c == root or c.startswith(root + "/")):
                root = c
            groups.setdefault(root, []).append(c)
        bodies = list(idx["bodies"])
        for root in list(groups):
            nested = any(b == root or b.startswith(root + "/") for b in bodies) or \
                     any(r == root or r.startswith(root + "/") for r in idx["art_roots"]) or \
                     any(m.startswith(root + "/") for m in idx["meshy"])
            if nested and root not in groups[root]:
                for c in groups.pop(root):
                    groups[c] = [c]
        skipped = 0
        with Usd.EditContext(stage, stage.GetSessionLayer()):
            for root in groups:
                q = stage.GetPrimAtPath(root)
                if q and q.IsValid() and q.IsInstanceProxy():   # an instanced static: de-instance it (check only)
                    r_ = q
                    while r_ and r_.IsValid() and not r_.IsInstance():
                        r_ = r_.GetParent()
                    if r_ and r_.IsValid():
                        r_.SetInstanceable(False)
                    q = stage.GetPrimAtPath(root)
                if not q or not q.IsValid() or q.IsInstanceProxy():
                    skipped += 1
                    continue
                self._report(q)
                UsdPhysics.RigidBodyAPI(q).CreateKinematicEnabledAttr().Set(False)
            for b in idx["bodies"]:   # kinematic bodies too (PhysX pairs no kinematic-static / kinematic pair)
                q = stage.GetPrimAtPath(b)
                k = q.GetAttribute("physics:kinematicEnabled")
                if k and k.Get() and not q.IsInstanceProxy():
                    k.Set(False)
        self.static_skipped = skipped
        return len(groups)

    def scan(self, task_dir: Path, threshold_mm: float, extra_seeds=()) -> dict:
        import tasks.kit as K   # noqa: PLC0415
        from pxr import Usd, UsdUtils   # noqa: PLC0415
        from tasks.kit import dressing   # noqa: PLC0415
        from tasks.kit.stage import write_stage   # noqa: PLC0415
        t0 = time.time()
        task_dir = Path(task_dir)
        res = {"task": task_dir.name, "ok": False, "pairs": [], "cell_internal": [], "not_covered": {}, "layouts_run": 0,
               "conditions_run": 0}
        try:
            t = K.load(task_dir)
            decl = declared_entries(t)   # malformed: the package fails before any Isaac work
            dressing.ensure(task_dir)
            setting_text = (task_dir / K.SETTING).read_text()
            store, cell = {}, {}
            res["not_covered"]["deformable_or_particle"] = int(bool(t.get("particles") or t.get("deformables")))
            out_dir = self.work / "stages" / t["id"]
            for ci, cond in enumerate(t["conditions"]):
                lays = extreme_layouts(t, cond)
                for s in extra_seeds:   # a lane's own draw at that seed (e.g. a recorded episode's)
                    lays.append((f"seed {int(s)}", K.layout(t, cond, int(s))))
                kit = kit_params(t, cond, lays[0][1], setting_text)
                sp = write_stage(t, task_dir, kit, out_dir, self.lab)
                stage = Usd.Stage.Open(str(sp))
                cache = UsdUtils.StageCache.Get()
                sid = cache.Insert(stage).ToLongInt()
                try:
                    idx = self._index(stage)
                    self._prepare(stage, idx)
                    res["conditions_run"] += 1
                    for label, lay in lays:
                        self._set_layout(stage, lay)
                        res["layouts_run"] += 1
                        for a, b, dmm, n, pt in self._step(sid):
                            if dmm >= -threshold_mm:
                                continue
                            sa, sb = idx["side"](a), idx["side"](b)
                            rec = {"a": a, "b": b, "side_a": sa, "side_b": sb, "kind": kind_of(sa, sb), "pass": "A",
                                   "depth_mm": dmm, "normal": n, "point": pt}
                            key = tuple(sorted((a, b)))
                            tgt = cell if owner(a) == "cell" and owner(b) == "cell" else store
                            merge_pair(tgt, key, rec, f"{cond}|{label}", cond, label == "nominal")
                    if ci == 0:   # pass B: static-static, once (props and conditions do not move a static)
                        self._set_layout(stage, lays[0][1])
                        n_groups = self._static_pass(stage, idx)
                        res["static_groups"] = n_groups
                        res["static_groups_skipped"] = self.static_skipped
                        for a, b, dmm, n, pt in self._step(sid):
                            if dmm >= -threshold_mm:
                                continue
                            sa, sb = idx["side"](a), idx["side"](b)
                            if sa not in STATICISH or sb not in STATICISH:
                                continue
                            if owner(a) == owner(b):
                                continue   # one item's own welded parts (or the cell's): never a pair
                            rec = {"a": a, "b": b, "side_a": sa, "side_b": sb, "kind": "static-static", "pass": "B",
                                   "depth_mm": dmm, "normal": n, "point": pt}
                            merge_pair(store, tuple(sorted((a, b))), rec, f"{cond}|nominal", cond, True)
                    res["colliders"] = len(idx["colliders"])
                    res["static_mesh_colliders"] = len(idx["meshy"])
                finally:
                    cache.Erase(Usd.StageCache.Id.FromLongInt(sid))
                    del stage
            res["pairs"], res["declared"], res["declared_unmatched"] = apply_declared(finish(store, threshold_mm), decl)
            res["cell_internal"] = finish(cell, threshold_mm)
            res["ok"] = True
        except Exception as ex:   # noqa: BLE001
            res["error_type"] = type(ex).__name__
            res["error"] = str(ex)[:500]
        res["seconds"] = round(time.time() - t0, 1)
        return res


# ------------------------------------------------------------------------------------------------ controls
def controls(sc: "Scanner", task_dir: Path) -> list[dict]:
    """Positive and exclusion controls on a real lane stage (the package's nominal condition and layout), with check-only
    cubes added in the session layer at known depths: static-static (pass B), prop-prop, prop-static, a prop through
    the robot's right hand (robot pair), and two pairs PhysX must NOT report: a filtered pair (UsdPhysics
    FilteredPairsAPI) and two bodies joined by a joint (collisionEnabled false, the UsdPhysics default).
    -> [{name, expect, got_mm, sides, ok}]."""
    import tasks.kit as K   # noqa: PLC0415
    from pxr import Gf, Usd, UsdGeom, UsdPhysics, UsdUtils   # noqa: PLC0415
    from tasks.kit import dressing   # noqa: PLC0415
    from tasks.kit.stage import write_stage   # noqa: PLC0415
    t = K.load(task_dir)
    dressing.ensure(task_dir)
    lays = extreme_layouts(t, "nominal")
    kit = kit_params(t, "nominal", lays[0][1], (task_dir / K.SETTING).read_text())
    sp = write_stage(t, task_dir, kit, sc.work / "controls", sc.lab)
    stage = Usd.Stage.Open(str(sp))
    X0, Y0, Z0 = 0.0, 3.0, 2.0     # an empty spot above the floor, away from the setting (checked: nothing else there)

    def cube(path, at, size, body=None):
        c = UsdGeom.Cube.Define(stage, path)
        c.CreateSizeAttr(1.0)
        x = UsdGeom.Xformable(c)
        x.AddTranslateOp().Set(Gf.Vec3d(*at))
        x.AddScaleOp().Set(Gf.Vec3f(*size))
        UsdPhysics.CollisionAPI.Apply(c.GetPrim())
        if body:
            UsdPhysics.RigidBodyAPI.Apply(c.GetPrim())
        return c.GetPrim()
    with Usd.EditContext(stage, stage.GetSessionLayer()):
        UsdGeom.Xform.Define(stage, "/World/Setting/ctl_ss_a")
        UsdGeom.Xform.Define(stage, "/World/Setting/ctl_ss_b")
        cube("/World/Setting/ctl_ss_a/c", (X0, Y0, Z0), (0.1, 0.1, 0.1))
        cube("/World/Setting/ctl_ss_b/c", (X0 + 0.0997, Y0, Z0), (0.1, 0.1, 0.1))                      # -0.30 mm
        cube("/World/Props/ctl_pp_a", (X0, Y0 + 0.3, Z0), (0.1, 0.1, 0.1), body=True)
        cube("/World/Props/ctl_pp_b", (X0 + 0.0998, Y0 + 0.3, Z0), (0.1, 0.1, 0.1), body=True)          # -0.20 mm
        UsdGeom.Xform.Define(stage, "/World/Setting/ctl_ps")
        cube("/World/Setting/ctl_ps/c", (X0, Y0 + 0.6, Z0), (0.1, 0.1, 0.1))
        cube("/World/Props/ctl_ps_p", (X0 + 0.0995, Y0 + 0.6, Z0), (0.1, 0.1, 0.1), body=True)          # -0.50 mm
        fa = cube("/World/Props/ctl_f_a", (X0, Y0 + 0.9, Z0), (0.1, 0.1, 0.1), body=True)
        fb = cube("/World/Props/ctl_f_b", (X0 + 0.099, Y0 + 0.9, Z0), (0.1, 0.1, 0.1), body=True)      # -1 mm, filtered
        UsdPhysics.FilteredPairsAPI.Apply(fa).CreateFilteredPairsRel().SetTargets([fb.GetPath()])
        cube("/World/Props/ctl_j_a", (X0, Y0 + 1.2, Z0), (0.1, 0.1, 0.1), body=True)
        cube("/World/Props/ctl_j_b", (X0 + 0.099, Y0 + 1.2, Z0), (0.1, 0.1, 0.1), body=True)          # -1 mm, jointed
        j = UsdPhysics.FixedJoint.Define(stage, "/World/Props/ctl_j_a/joint")
        j.CreateBody0Rel().SetTargets(["/World/Props/ctl_j_a"])
        j.CreateBody1Rel().SetTargets(["/World/Props/ctl_j_b"])
        j.CreateLocalPos0Attr().Set(Gf.Vec3f(0.0495, 0, 0))
        j.CreateLocalPos1Attr().Set(Gf.Vec3f(-0.0495, 0, 0))
    # a prop through the robot's right hand: a 30 mm cube centred on the hand link's origin
    idx0 = sc._index(stage)
    hand = sorted(b for b in idx0["bodies"] if b.startswith("/World/Bench/right_arm") and re.search(r"(^|_)(hand|link_?6)$", b.rsplit("/", 1)[-1]))
    lhand = sorted(b for b in idx0["bodies"] if b.startswith("/World/Bench/left_arm") and re.search(r"(^|_)(hand|link_?6)$", b.rsplit("/", 1)[-1]))
    if hand:
        hp = UsdGeom.Xformable(stage.GetPrimAtPath(hand[0])).ComputeLocalToWorldTransform(0).ExtractTranslation()
        with Usd.EditContext(stage, stage.GetSessionLayer()):
            cube("/World/Props/ctl_robot", (hp[0], hp[1], hp[2]), (0.03, 0.03, 0.03), body=True)
    if lhand:   # a STATIC cube through the left hand: robot link vs setting at load (the setting side carries no report)
        lp = UsdGeom.Xformable(stage.GetPrimAtPath(lhand[0])).ComputeLocalToWorldTransform(0).ExtractTranslation()
        with Usd.EditContext(stage, stage.GetSessionLayer()):
            UsdGeom.Xform.Define(stage, "/World/Setting/ctl_rs")
            cube("/World/Setting/ctl_rs/c", (lp[0], lp[1], lp[2]), (0.03, 0.03, 0.03))
    cache = UsdUtils.StageCache.Get()
    sid = cache.Insert(stage).ToLongInt()
    got: dict = {}
    try:
        idx = sc._index(stage)
        sc._prepare(stage, idx)
        for a, b, dmm, n, pt in sc._step(sid):
            k = tuple(sorted((a, b)))
            got[k] = (min(dmm, got[k][0]) if k in got else dmm, idx["side"](a), idx["side"](b), "A")
        sc._static_pass(stage, idx)
        for a, b, dmm, n, pt in sc._step(sid):
            if idx["side"](a) in STATICISH and idx["side"](b) in STATICISH and owner(a) != owner(b):
                k = tuple(sorted((a, b)))
                got[k] = (dmm, idx["side"](a), idx["side"](b), "B")
    finally:
        cache.Erase(Usd.StageCache.Id.FromLongInt(sid))

    def find(sub_a, sub_b):
        for (a, b), v in got.items():
            if (sub_a in a and sub_b in b) or (sub_a in b and sub_b in a):
                return v
        return None
    out = []
    for name, sa, sb, exp in (("static-static (pass B)", "ctl_ss_a", "ctl_ss_b", -0.30), ("prop-prop", "ctl_pp_a", "ctl_pp_b", -0.20),
                              ("prop-static", "ctl_ps/", "ctl_ps_p", -0.50), ("filtered pair (must be absent)", "ctl_f_a", "ctl_f_b", None),
                              ("jointed pair (must be absent)", "ctl_j_a", "ctl_j_b", None)):
        v = find(sa, sb)
        ok = (v is None) if exp is None else (v is not None and abs(v[0] - exp) < 0.01)
        out.append({"name": name, "expect_mm": exp, "got_mm": None if v is None else round(v[0], 4),
                    "sides": None if v is None else f"{v[1]}-{v[2]} pass {v[3]}", "ok": ok})
    rs = [(k, v) for k, v in got.items() if any("ctl_rs" in s for s in k) and "robot" in (v[1], v[2])]
    out.append({"name": "static cube through the left hand (robot link vs setting, depth not calibrated)", "expect_mm": "< 0",
                "got_mm": round(min(v[0] for _, v in rs), 4) if rs else None,
                "sides": f"{len(rs)} robot-link pair(s); bodies with a report {sc.reported} of {len(idx['bodies'])}",
                "ok": bool(rs)})
    rv = [(k, v) for k, v in got.items() if any("ctl_robot" in s for s in k) and "robot" in (v[1], v[2])]
    out.append({"name": "prop through the right hand (robot pair, depth not calibrated)", "expect_mm": "< 0",
                "got_mm": round(min(v[0] for _, v in rv), 4) if rv else None,
                "sides": f"{len(rv)} robot-link pair(s)" if rv else ("no hand link found" if not hand else None),
                "ok": bool(rv) and kind_of(rv[0][1][1], rv[0][1][2]) == "articulated-link"})
    expected = ("ctl_ss_", "ctl_pp_", "ctl_ps", "ctl_robot")
    stray = [k for k, v in got.items() if any("ctl_" in s for s in k) and v[0] < -THRESH_MM
             and not (sum(any(e in s for e in expected) for s in k) == 2 or ("ctl_robot" in " ".join(k))
                      or ("ctl_rs" in " ".join(k)))]
    out.append({"name": "control cubes touching anything else (must be none)", "expect_mm": "-", "got_mm": len(stray),
                "sides": "; ".join(" <-> ".join(k) for k in stray[:3]), "ok": not stray})
    other = [(k, round(v[0], 3)) for k, v in got.items() if not any("ctl_" in s for s in k) and v[0] < -THRESH_MM]
    out.append({"name": "pairs not added by the controls (the package's own, pass A + B)", "expect_mm": "-",
                "got_mm": len(other), "sides": "", "ok": True})
    return out


# ------------------------------------------------------------------------------------------------ main
_OUT = sys.stdout


def say(*a) -> None:
    print(*a, file=_OUT, flush=True)


def _silence(log: str = os.devnull) -> None:
    """USD and Isaac write to fd 1 / 2 lines that name prims and files: both go to `log` (/dev/null in the aggregate
    and private modes; a log file under --work in --detail) and the tool prints on a saved copy of stdout."""
    global _OUT
    sys.stdout.flush()
    sys.stderr.flush()
    _OUT = os.fdopen(os.dup(1), "w")
    null = os.open(log, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    os.dup2(null, 1)
    os.dup2(null, 2)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("packages", nargs="*", help="task package dirs (tasks/<TID>)")
    ap.add_argument("--list", default="", help="a file of package dirs, one per line (added to the positional ones)")
    ap.add_argument("--tasks-dir", default="", help="with --select: pick the packages from this tasks dir")
    ap.add_argument("--select", choices=("exposed", "others", "all"), default="",
                    help="exposed = every package any lineage exam in this checkout names; others = every other one")
    ap.add_argument("--lab", required=True, help="the lab tree (scenes/stage PhysicsScene + robots/openyam_cell.usda)")
    ap.add_argument("--work", required=True, help="scratch dir for the episode stages")
    m = ap.add_mutually_exclusive_group(required=True)
    m.add_argument("--detail", action="store_true", help="per-pair detail (NON-sealed packages only)")
    m.add_argument("--aggregate", action="store_true", help="counts only (sealed packages)")
    ap.add_argument("--private-out", default="", help="the per-pair detail ONLY to this file (0600); stdout as --aggregate")
    ap.add_argument("--json-out", default="", help="--detail: per-package JSON lines to this file")
    ap.add_argument("--threshold-mm", type=float, default=THRESH_MM)
    ap.add_argument("--flag-mm", type=float, default=FLAG_MM)
    ap.add_argument("--keep-stages", action="store_true", help="--detail: keep the written stages under --work")
    ap.add_argument("--controls", action="store_true",
                    help="--detail: positive / exclusion controls on the first package's nominal lane stage (check-only cubes)")
    ap.add_argument("--extra-seed", type=int, action="append", default=[],
                    help="also run the lane's own layout draw at this seed, every condition (repeatable)")
    a = ap.parse_args(argv)
    counts_only = a.aggregate or bool(a.private_out)
    if a.private_out and a.detail:
        ap.error("--private-out prints aggregates only: use it with --aggregate")
    if counts_only:
        _silence()
    else:
        Path(a.work).mkdir(parents=True, exist_ok=True)
        _silence(str(Path(a.work) / "isaac.log"))
    try:
        return _run(a, counts_only)
    except Exception as ex:   # noqa: BLE001
        say(f"overlapcheck: failed ({type(ex).__name__ if _SAFE_TYPE.match(type(ex).__name__) else 'other'})"
            + ("" if counts_only else f": {ex}"))
        return 3


def _run(a, counts_only: bool) -> int:
    pk = [Path(p) for p in a.packages]
    if a.list:
        pk += [Path(x.strip()) for x in Path(a.list).read_text().splitlines() if x.strip()]
    if a.select:
        pk += select(Path(a.tasks_dir or REPO / "tasks"), a.select, REPO)
    if not pk:
        say("overlapcheck: no packages")
        return 2
    work = Path(a.work)
    work.mkdir(parents=True, exist_ok=True)
    run_dir = Path(tempfile.mkdtemp(prefix="ovl-", dir=str(work))) if counts_only else work
    sc = Scanner(Path(a.lab), run_dir, quiet=counts_only)
    results = []
    jf = open(a.json_out, "a") if (a.json_out and not counts_only) else None
    t0 = time.time()
    if a.controls and not counts_only:
        for c in controls(sc, pk[0]):
            say(f"control {'PASS' if c['ok'] else 'FAIL'}: {c['name']}: expect {c['expect_mm']} mm, got {c['got_mm']} "
                f"({c['sides']})")
        sc.close()
        return 0
    try:
        for i, d in enumerate(pk, 1):
            r = sc.scan(d, a.threshold_mm, a.extra_seed)
            results.append(r)
            if counts_only:
                say(f"overlapcheck: scanned {i} of {len(pk)} ({time.time() - t0:.0f} s)")
            else:
                say(detail_text([r], a.threshold_mm, a.flag_mm))
                if jf:
                    jf.write(json.dumps(r) + "\n")
                    jf.flush()
    finally:
        if jf:
            jf.close()
        if a.private_out:
            write_private(Path(a.private_out), results)
        if counts_only:
            shutil.rmtree(run_dir, ignore_errors=True)
        elif not a.keep_stages:
            shutil.rmtree(run_dir / "stages", ignore_errors=True)
        agg = aggregate(results, a.threshold_mm, a.flag_mm)
        say(aggregate_text(agg, a.threshold_mm, a.flag_mm))
        if a.private_out:
            say("overlapcheck: per-pair detail written to the private file (0600)")
        _OUT.flush()
        sc.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
