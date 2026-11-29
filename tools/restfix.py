#!/usr/bin/env python3
"""restfix: the BLIND start-pose fixer for the no-robot rest check (lineage-12, jh-l12-restcheck; overseer 06:58Z Nov 29).

    python3 tools/restfix.py --packages <dir of T*/ packages> --detail <restcheck detail> (--aggregate | --show)
                             [--write] [--private-out FILE]

It reads tools/restcheck.py's per-body measurement of every (package, condition) (the 0600 file of
`restcheck_remote.py --private-out`, or --detail JSON lines) and, from that measurement alone, corrects a task's START
POSE in task.json `layout` (the item's `at`, `yaw_deg`, `rpy_deg`; nothing else: no physics, no setting layer; the one
text it touches is TIP_NOTE, appended to the `challenges` text of exactly the conditions whose item it set level (overseer
08:2xZ Nov 29: a neutral world description, counted)).
For sealed packages it never prints a task id, item, condition or path (--aggregate: fixed labels and counts only).

The rule (each body of each (package, condition) record; a body whose settle 0 -> 1 s is under 0.25 mm and that creeps
no more than 0.5 mm needs nothing):
- DROP (the body lands flat: rotation <= 0.1 deg, sideways <= 0.05 mm, on a support whose contact normal is vertical):
  the item is lowered by its drop to contact = the measured drop (pose at 1 s - pose at 0) minus the compliant sink into
  that support (its deepest separation, when negative), rounded to the task.json grid (0.1 mm); only for a drop to
  contact <= 1.05 mm (a start gap); a support that is itself a moving prop refuses.
- TIP (the body turns > 0.1 deg and comes to rest level: a body axis within 0.5 deg of vertical, at most 20 deg and
  20 mm from its start): the item's start becomes its settled pose: `at` = the pose at 1 s on the 0.1 mm grid, `yaw_deg`
  = its settled yaw (0.01 deg), `rpy_deg` removed (it is level). Not for an item placed relative to another (`rel`).
- REFUSED (the whole package is left untouched): an overlap at start (a partner deeper than -0.05 mm at the first step),
  a body that creeps (> 0.5 mm, 1 -> 10 s) or is awake at the end, a drop to contact > 1.05 mm, a sideways move, no
  vertical support, a moving support, a tip that does not end level or is larger than 20 deg / 20 mm, a body that is not
  a layout item (a part of an item, a jointed part, an Era-2 object), an edit that conditions sharing one task.json entry
  do not all ask for identically (or a sharing condition without a record), an unknown task.json style.
The edit goes into the task.json entry that gives the item its `at` in that condition (the condition's own item
override, else the base item), written in the file's own JSON style. --write writes; without it nothing is written.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
from collections import Counter  # noqa: F401
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

GRID_MM = 0.1
MIN_FIX_MM = 0.25
TOL_MM = 0.5
DROP_MAX_MM = 1.05
FLAT_DEG = 0.1
SIDEWAYS_MM = 0.05
LEVEL_DEG = 0.5
TIP_MAX_DEG = 20.0
TIP_MAX_MM = 20.0
OVERLAP_MM = -0.05
REASONS = ("OVERLAP_AT_START", "NOT_AT_REST", "NOT_A_LAYOUT_ITEM", "NO_POSES", "DROP_TOO_LARGE", "MOVES_SIDEWAYS",
           "NO_VERTICAL_SUPPORT", "SUPPORT_MOVES", "NOT_LEVEL", "TIP_TOO_LARGE", "REL_TIP", "CONFLICT", "NO_RECORD",
           "FORMAT", "NO_PACKAGE")


# ------------------------------------------------------------------------------------------------ helpers
def json_style(text: str, obj) -> dict | None:
    for kw in (dict(indent=1), dict(indent=1, ensure_ascii=False), dict(indent=2), dict(indent=2, ensure_ascii=False),
               dict(indent=4), dict(indent=4, ensure_ascii=False)):
        s = json.dumps(obj, **kw)
        if s + "\n" == text:
            return {**kw, "nl": True}
        if s == text:
            return {**kw, "nl": False}
    return None


def dump_style(obj, style: dict) -> str:
    return json.dumps(obj, **{k: v for k, v in style.items() if k != "nl"}) + ("\n" if style["nl"] else "")


def grid(v_m: float) -> float:
    """v (m) on the task.json grid (0.1 mm), half away from zero, from its 6-decimal reading (the detail's precision)."""
    d = Decimal(repr(round(float(v_m), 6))).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
    return float(d)


def R_wxyz(q):
    w, x, y, z = q
    return [[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
            [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
            [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]]


def level_yaw(q) -> float | None:
    """The yaw (deg) of a body whose own z axis is within LEVEL_DEG of world up; None if it is not level that way."""
    R = R_wxyz(q)
    if math.degrees(math.acos(max(-1.0, min(1.0, R[2][2])))) > LEVEL_DEG:
        return None
    return math.degrees(math.atan2(R[1][0], R[0][0]))


def spec_of(task: dict, cond: str, item: str):
    """(the task.json dict that gives `item` its "at" in `cond`, its key)."""
    lay = task.get("layout") or {}
    over = (((lay.get("conditions") or {}).get(cond) or {}).get("items") or {}).get(item) or {}
    if cond != "nominal" and "at" in over:
        return over, ("cond", cond, item)
    return (lay.get("items") or {}).get(item), ("base", item)


def present(task: dict, cond: str, item: str) -> bool:
    lay = task.get("layout") or {}
    base = (lay.get("items") or {}).get(item) or {}
    over = (((lay.get("conditions") or {}).get(cond) or {}).get("items") or {}).get(item) or {}
    return not {**base, **over}.get("absent")


def load_detail(path: Path) -> list[dict]:
    t = Path(path).read_text()
    try:
        d = json.loads(t)
        return list(d.get("results") or []) if isinstance(d, dict) else list(d)
    except json.JSONDecodeError:
        return [json.loads(x) for x in t.splitlines() if x.strip()]


# ------------------------------------------------------------------------------------------------ the rule
def decide(body: dict, rec_bodies: list[dict], task: dict, cond: str) -> tuple[str, dict | None]:
    """-> ("ok", None) nothing to do | ("edit", {kind, ...}) | ("refuse", {"why": REASON})."""
    if body["settle_mm"] < MIN_FIX_MM and body["creep_mm"] <= TOL_MM and body.get("asleep_end", True):
        return "ok", None
    if body["creep_mm"] > TOL_MM or not body.get("asleep_end"):
        return "refuse", {"why": "NOT_AT_REST"}
    parts = body.get("partners") or []
    if any(p.get("start_mm") is not None and p["start_mm"] < OVERLAP_MM for p in parts):
        return "refuse", {"why": "OVERLAP_AT_START"}
    path = body.get("path") or ""
    seg = path.split("/")
    if len(seg) != 4 or seg[1] != "World" or seg[2] != "Props" or body.get("kind") != "prop":
        return "refuse", {"why": "NOT_A_LAYOUT_ITEM"}
    item = seg[3]
    spec, _key = spec_of(task, cond, item)
    if not spec or "at" not in spec:
        return "refuse", {"why": "NOT_A_LAYOUT_ITEM"}
    p0, p1 = body.get("pose0"), body.get("pose_settled")
    if not p0 or not p1:
        return "refuse", {"why": "NO_POSES"}
    dx, dy, dz = (p1["at"][k] - p0["at"][k] for k in range(3))
    if body["settle_deg"] <= FLAT_DEG:
        if math.hypot(dx, dy) * 1e3 > SIDEWAYS_MM:
            return "refuse", {"why": "MOVES_SIDEWAYS"}
        sup = [p for p in parts if p.get("nz", 0) >= 0.9 and p.get("side") in ("static", "prop", "jointed", "kinematic")]
        if not sup or dz >= 0:
            return "refuse", {"why": "NO_VERTICAL_SUPPORT"}
        s = max(sup, key=lambda p: (p["steps"], -p["min_mm"]))
        if s.get("side") in ("prop", "jointed"):
            other = next((b for b in rec_bodies if s["other"] == b["path"] or s["other"].startswith(b["path"] + "/")), None)
            if other is None or other["settle_mm"] >= 0.05 or other["creep_mm"] > 0.05:
                return "refuse", {"why": "SUPPORT_MOVES"}
        drop_mm = -dz * 1e3 + min(0.0, float(s["min_mm"]))
        if drop_mm > DROP_MAX_MM:
            return "refuse", {"why": "DROP_TOO_LARGE"}
        move_m = grid(drop_mm / 1e3)
        if move_m <= 0:
            return "ok", None
        return "edit", {"kind": "drop", "item": item, "dz": -move_m}
    yaw = level_yaw(p1["wxyz"])
    if yaw is None:
        return "refuse", {"why": "NOT_LEVEL"}
    if body["settle_deg"] > TIP_MAX_DEG or body["settle_mm"] > TIP_MAX_MM:
        return "refuse", {"why": "TIP_TOO_LARGE"}
    if spec.get("rel"):
        return "refuse", {"why": "REL_TIP"}
    return "edit", {"kind": "tip", "item": item, "at": [grid(p1["at"][0]), grid(p1["at"][1]), grid(p1["at"][2])],
                    "yaw_deg": round(yaw, 2)}


def plan_package(task: dict, recs: dict[str, dict]) -> tuple[list[dict], list[str], int]:
    """-> (edits [{key, edit, rows}], refusal reasons, rows needing a fix). Every condition sharing a task.json entry
    must ask the same edit (or none, consistently)."""
    asks: dict = {}       # key -> {cond: edit or None}
    refusals: list[str] = []
    need = 0
    for cond in task.get("conditions") or []:
        r = recs.get(cond)
        if r is None or not r.get("ok"):
            refusals.append("NO_RECORD")
            continue
        for b in r.get("bodies") or []:
            verdict, e = decide(b, r["bodies"], task, cond)
            if verdict == "ok":
                continue
            need += 1
            if verdict == "refuse":
                refusals.append(e["why"])
                continue
            _spec, key = spec_of(task, cond, e["item"])
            asks.setdefault(key, {})[cond] = e
    edits = []
    for key, by_cond in asks.items():
        item = key[-1]
        if key[0] == "base":   # every condition inheriting the base "at" (item present) must ask the same edit
            share = [c for c in task.get("conditions") or [] if spec_of(task, c, item)[1] == key and present(task, c, item)]
        else:
            share = [key[1]]
        got = [json.dumps(by_cond.get(c), sort_keys=True) for c in share]
        if len(set(got)) != 1 or got[0] == "null":
            refusals.append("CONFLICT")
            continue
        edits.append({"key": list(key), "edit": by_cond[share[0]], "rows": share})
    return edits, refusals, need


TIP_NOTE = "(The item rests level where it settled, not tilted.)"   # overseer 08:2xZ Nov 29: neutral world text, no construction words


def note_tip_conditions(task: dict, conds: list[str]) -> tuple[int, int]:
    """Append TIP_NOTE to the `challenges` text of each condition in `conds` (once; idempotent).
    -> (texts noted, conditions with no challenge text)."""
    noted, without = 0, 0
    ch = [c for c in task.get("challenges") or [] if isinstance(c, dict)]
    for cond in conds:
        hits = [c for c in ch if c.get("condition") == cond and isinstance(c.get("what"), str)]
        if not hits:
            without += 1
            continue
        for c in hits:
            if not c["what"].rstrip().endswith(TIP_NOTE):
                c["what"] = c["what"].rstrip() + " " + TIP_NOTE
                noted += 1
    return noted, without


def apply_edits(task: dict, edits: list[dict]) -> tuple[int, int]:
    """Apply the start-pose edits; for a tip, note the conditions' text. -> (texts noted, tip conditions without text)."""
    noted = without = 0
    for e in edits:
        key, ed = e["key"], e["edit"]
        lay = task["layout"]
        d = lay["items"][key[1]] if key[0] == "base" else lay["conditions"][key[1]]["items"][key[2]]
        if ed["kind"] == "drop":
            d["at"] = [d["at"][0], d["at"][1], round(d["at"][2] + ed["dz"], 4)]
        else:
            d["at"] = list(ed["at"])
            d["yaw_deg"] = ed["yaw_deg"]
            d.pop("rpy_deg", None)
            n, w = note_tip_conditions(task, [c for c in e.get("rows") or [] if c != "nominal"])
            noted, without = noted + n, without + w
    return noted, without


# ------------------------------------------------------------------------------------------------ main
def run(packages: Path, detail: Path, write: bool) -> tuple[dict, list[dict]]:
    recs = load_detail(detail)
    by: dict = {}
    for r in recs:
        by.setdefault(str(r.get("task")), {})[r.get("condition") or "nominal"] = r
    agg = {"packages_with_records": 0, "packages_fixed": 0, "packages_refused": 0, "packages_unchanged": 0,
           "rows_needing_a_fix": 0, "start_poses_edited": 0, "drop_lowered": 0, "drop_by_0_5_mm": 0, "drop_by_1_0_mm": 0,
           "drop_by_other": 0, "tip_set_to_settled_level_pose": 0, "tip_condition_texts_noted": 0,
           "tip_conditions_without_text": 0, "refusals": {k: 0 for k in REASONS}, "written": bool(write)}
    log = []
    for tid, rs in sorted(by.items()):
        agg["packages_with_records"] += 1
        tj = Path(packages) / tid / "task.json"
        if not tj.exists():
            agg["refusals"]["NO_PACKAGE"] += 1
            agg["packages_refused"] += 1
            log.append({"task": tid, "result": "refused", "why": ["NO_PACKAGE"]})
            continue
        text = tj.read_text()
        task = json.loads(text)
        style = json_style(text, task)
        edits, refusals, need = plan_package(task, rs)
        agg["rows_needing_a_fix"] += need
        if style is None and edits:
            refusals.append("FORMAT")
        if refusals:
            for w in refusals:
                agg["refusals"][w] += 1
            agg["packages_refused"] += 1
            log.append({"task": tid, "result": "refused", "why": sorted(set(refusals)), "edits_not_written": edits})
            continue
        if not edits:
            agg["packages_unchanged"] += 1
            continue
        n_noted, n_without = apply_edits(task, edits)
        agg["tip_condition_texts_noted"] += n_noted
        agg["tip_conditions_without_text"] += n_without
        if write:
            tj.write_text(dump_style(task, style))
        agg["packages_fixed"] += 1
        for e in edits:
            agg["start_poses_edited"] += 1
            if e["edit"]["kind"] == "drop":
                agg["drop_lowered"] += 1
                mm = round(-e["edit"]["dz"] * 1e3, 1)
                agg["drop_by_0_5_mm" if mm == 0.5 else "drop_by_1_0_mm" if mm == 1.0 else "drop_by_other"] += 1
            else:
                agg["tip_set_to_settled_level_pose"] += 1
        log.append({"task": tid, "result": "fixed", "edits": edits})
    return agg, log


def aggregate_text(agg: dict) -> str:
    L = ["restfix AGGREGATE (counts only; task.json start poses only)",
         f"  packages with records: {int(agg['packages_with_records'])}",
         f"  packages fixed: {int(agg['packages_fixed'])} ({'written' if agg['written'] else 'NOT written: dry run'})",
         f"  packages refused (nothing written): {int(agg['packages_refused'])}",
         f"  packages unchanged: {int(agg['packages_unchanged'])}",
         f"  rows (condition, body) needing a fix: {int(agg['rows_needing_a_fix'])}",
         f"  start poses edited: {int(agg['start_poses_edited'])} (drop lowered {int(agg['drop_lowered'])}: by 0.5 mm "
         f"{int(agg['drop_by_0_5_mm'])}, by 1.0 mm {int(agg['drop_by_1_0_mm'])}, by another amount {int(agg['drop_by_other'])}; "
         f"tip set to its settled level pose {int(agg['tip_set_to_settled_level_pose'])})",
         f"  tip condition texts noted (the tip note appended): {int(agg['tip_condition_texts_noted'])}; tip conditions with no "
         f"challenge text: {int(agg['tip_conditions_without_text'])}",
         "  refusals by reason: " + ", ".join(f"{k} {int(v)}" for k, v in agg["refusals"].items())]
    return "\n".join(L)


def show_text(log: list[dict]) -> str:
    L = []
    for x in log:
        if x["result"] == "refused":
            L.append(f"{x['task']}: REFUSED {', '.join(x['why'])}")
            continue
        for e in x["edits"]:
            ed = e["edit"]
            what = (f"z {ed['dz'] * 1e3:+.1f} mm" if ed["kind"] == "drop" else f"at {ed['at']}, yaw {ed['yaw_deg']}, rpy removed")
            L.append(f"{x['task']}: layout.{'.'.join(e['key'][:1] + e['key'][1:])} ({', '.join(e['rows'])}): {what}")
    return "\n".join(L)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--packages", required=True, help="dir whose T*/ subdirs are task packages (edited in place with --write)")
    ap.add_argument("--detail", required=True, help="restcheck's per-body detail (restcheck_remote --private-out file, or JSON lines)")
    m = ap.add_mutually_exclusive_group(required=True)
    m.add_argument("--aggregate", action="store_true", help="counts only (sealed packages)")
    m.add_argument("--show", action="store_true", help="every edit and refusal with its task id (NON-sealed packages only)")
    ap.add_argument("--write", action="store_true", help="write the edited task.json files (default: dry run)")
    ap.add_argument("--private-out", default="", help="the edit list ONLY to this file (0600)")
    a = ap.parse_args(argv)
    try:
        agg, log = run(Path(a.packages), Path(a.detail), a.write)
    except Exception as ex:   # noqa: BLE001
        print(f"restfix: failed ({type(ex).__name__})" + ("" if a.aggregate else f": {ex}"))
        return 3
    if a.private_out:
        fd = os.open(a.private_out, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump({"tool": "restfix", "packages": log}, f, indent=1)
    if a.show:
        print(show_text(log))
    print(aggregate_text(agg))
    return 0


if __name__ == "__main__":
    sys.exit(main())
