#!/usr/bin/env python3
"""outcomeparts: does the deep-contact rule's outcome table cover every body a task's VERDICT reads? (lineage-12,
jh-l12-outcomeparts; overseer 09:13Z Nov 29: a part the outcome is DEFINED THROUGH is an outcome part, a hinged sub-part
the verdict does not read is not; l12-world/outcomeparts.md).

    python3 tools/outcomeparts.py --packages <dir of T*/ packages> (--aggregate | --show) [--deepflag FILE] [--json FILE]

Per package (T*/task.json, plus its gt.py to name the judge module) it lists, from this file's own READS table (the
judge modules' declared reads: tasks/kit/gt.py and the family modules it calls, tasks.kit.multistep / fits / insertion,
tasks.kit.thread_gt, a T785-style end_state + robot_touch judge, T783's lock kinds, T784's item / shell), every body the
verdict reads and the partner classes that make a pair with it outcome-deciding (setting = a static / setting body,
goal = another read part, robot = a hand link where the check reads the hand, mechanism = a region's carrier or the rest
of a lock), and asks stage/deepflag.py (`outcome_spec` + `outcome_pair`, or the file given with --deepflag) about each
pair with a synthetic body path:
- GAP: a read body + partner that deepflag does NOT treat as outcome-deciding (counted by check kind and partner);
- OVER: a layout item the verdict does not read in a condition (or a lock body no read affordance sits on) that deepflag
  DOES treat as an outcome part against the setting;
- NOT MODELLED: a judge module or a check kind this table does not know (a human reads that package's judge).
--aggregate prints fixed labels and counts only: never a task id, a prop or check name, a condition or a path (sealed
packages). --show prints every package's gaps with its id (NON-sealed packages only). --json writes the per-package
detail (NON-sealed only). Stdlib only; reads task.json and gt.py, writes nothing else.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import re
import sys
from collections import Counter
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SETTING = "/World/Setting/op_setting_probe/collision_1"
ROBOT = "/World/Bench/left_arm/Geometry/l0/hand/follower_l_left_finger"
S, G, R, M = "setting", "goal", "robot", "mechanism"
OBJ = (S, G)
# check kind -> [(field, partners)]: the bodies its verdict reads (the kind table of l12-world/outcomeparts.md)
KIT_READS = {
    "in_region": [("object", OBJ + (M,))],          # + region.frame: the carrier (read: its pose carries the region)
    "upright": [("object", OBJ)], "at_rest": [("object", OBJ)], "left_start": [("object", OBJ)],
    "not_moved": [("object", OBJ)], "not_lifted": [("object", OBJ)], "face_up": [("object", OBJ)],
    "in_slot": [("object", OBJ)], "inserted": [("object", OBJ)], "hung": [("object", OBJ)],
    "released": [("object", OBJ + (R,))],           # the fingertips / gripper opening
    "tool_home": [("object", OBJ + (R,))],          # released at its grip point
    "joint": [("machine", OBJ)],                     # machine.list: the articulated body's joint coordinate
    "pieces_in": [("prefix", OBJ)], "pieces_out": [("prefix", OBJ), ("objects", OBJ)],
    "wiped": [("wipers", (S,))],                     # the wiper's contact patch on the surface (a setting prim)
    "mass_in_vessel": [("vessel", (S,))], "mass_delivered": [("vessel", (S,))],
    "cable_seated": [("cable", (S,))],
    "cloth_in_region": [("cloth", (S,))], "draped_off": [("cloth", (S,))], "hung_on": [("cloth", (S,))],
    "fold": [("cloth", (S,))], "spill_below": [],
    "shackle_open": [("lock:shackle", OBJ + (M,)), ("lock:case", OBJ + (M,))],   # T783: aff_toe, aff_toe_seat
    "machine_on_bench": [("lock:case", OBJ + (M,))],                             # T783: aff_body
}
KIT_JUDGES = ("tasks.kit.gt", "tasks.kit.multistep", "tasks.kit.fits", "tasks.kit.insertion")
OWN_JUDGES = ("tasks.kit.thread_gt",)
NAME = re.compile(r"[A-Za-z0-9_]+")


def load_deepflag(path: str | None):
    if not path:
        sys.path.insert(0, str(REPO))
        from stage import deepflag   # noqa: PLC0415
        return deepflag
    sys.path.insert(0, str(REPO))
    import stage   # noqa: F401,PLC0415 - the alternate file's `from . import deepcontact`
    spec = importlib.util.spec_from_file_location("stage._deepflag_alt", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def judge_module(pkg: Path, task: dict) -> str:
    """The module whose score() the package's referee is: a task gt.py that re-exports a kit module names that module."""
    gt = str(task.get("gt") or "")
    mod = gt.split(":")[0]
    if re.fullmatch(r"tasks\.T\d+\.gt", mod):
        try:
            txt = (pkg / "gt.py").read_text()
        except OSError:
            return mod
        m = re.search(r"^from (tasks\.kit\.\w+) import score\b", txt, re.M)
        if m and "def score" not in txt:
            return m.group(1)
        return "own"
    return mod or "none"


def cond_items(task: dict, cond: str | None) -> set:
    lay = task.get("layout") or {}
    items = {k: dict(v or {}) for k, v in (lay.get("items") or {}).items()}
    for k, v in (((lay.get("conditions") or {}).get(cond) or {}).get("items") or {}).items() if cond else ():
        items.setdefault(k, {}).update(v or {})
    return {k for k, v in items.items() if not v.get("absent")}


def conditions(task: dict) -> list:
    cs = list(((task.get("layout") or {}).get("conditions") or {}).keys())
    for c in task.get("conditions") or []:
        n = c.get("name") if isinstance(c, dict) else c
        if isinstance(n, str) and n not in cs:
            cs.append(n)
    return cs or ["nominal"]


def _lock(task: dict, mid: str):
    pt = task.get("pin_tumbler")
    if isinstance(pt, dict) and isinstance(pt.get("lock"), str) and pt.get("machine_id", pt["lock"]) == mid:
        return pt["lock"]
    return None


def reads(task: dict, cond: str | None) -> tuple[list, list]:
    """([(kind, body name, partners, carrier names)], [unknown kinds]) the verdict reads in condition `cond` (None: all)."""
    gc = task.get("gt_cfg") or {}
    out, unknown = [], []
    checks = list(gc.get("checks") or [])
    for g in gc.get("goals") or []:
        if isinstance(g, dict):
            checks += list(g.get("checks") or []) + ([g["at"]] if isinstance(g.get("at"), dict) else [])
    wipers = [w.get("item") for w in ((task.get("wiping") or {}).get("wipers") or []) if isinstance(w, dict)]
    arts = {a.get("id"): a.get("body") for a in task.get("articulated") or [] if isinstance(a, dict)}
    for c in checks:
        if not isinstance(c, dict):
            continue
        if cond and isinstance(c.get("conditions"), list) and cond not in c["conditions"]:
            continue
        kind = str(c.get("kind") or "?")
        if kind not in KIT_READS:
            unknown.append(kind)
            continue
        reg = c.get("region") if isinstance(c.get("region"), dict) else {}
        frame = reg.get("frame") if isinstance(reg.get("frame"), str) else None
        for field, partners in KIT_READS[kind]:
            if field.startswith("lock:"):
                lk = _lock(task, str(c.get("machine")))
                if lk:
                    out.append((kind, f"{lk}/{field[5:]}", partners, [lk]))
                else:
                    unknown.append(kind)
                continue
            if field == "machine":
                mid = c.get("machine")
                lk = _lock(task, str(mid))
                vals = [arts[mid]] if mid in arts else ([lk] if lk else [mid])
            elif field == "wipers":
                vals = wipers
            elif field == "vessel":
                vals = [c.get("vessel") or reg.get("vessel")]
            else:
                v = c.get(field)
                vals = v if isinstance(v, list) else [v]
            for v in vals:
                if isinstance(v, str) and NAME.fullmatch(v):
                    if field == "prefix":
                        v = v + "op01"   # one piece of the prefix
                    out.append((kind, v, partners, [frame] if frame and M in partners else []))
        if frame and kind == "in_region":
            out.append(("region_frame", frame, OBJ, []))
    es = gc.get("end_state")
    if isinstance(es, dict):
        for v in es.values():
            if isinstance(v, str) and NAME.fullmatch(v):
                out.append(("end_state", v, OBJ, []))
    rt = gc.get("robot_touch")
    if isinstance(rt, dict):
        nm = (task.get("latch_lid") or {}).get("names") or {}
        for v in list(rt.get("lid_parts") or [nm.get("lid"), nm.get("front"), nm.get("back")]) + \
                list(rt.get("body_parts") or [nm.get("tub")]):
            if isinstance(v, str) and NAME.fullmatch(v):
                out.append(("robot_touch", v, (R,), []))   # read only against the robot (Hegemon 09:40Z)
    th = gc.get("thread")
    if isinstance(th, dict):
        for v in (th.get("bottle"), th.get("cap")):
            if isinstance(v, str) and NAME.fullmatch(v):
                out.append(("thread", v, OBJ + ((R,) if th.get("crush") and v == th.get("cap") else ()), []))
    if isinstance(gc.get("item"), str) and isinstance(gc.get("shell"), str):
        for v in (gc["item"], gc["shell"]):
            if NAME.fullmatch(v):
                out.append(("shell_item", v, OBJ, []))
    return out, unknown


def _spec(DF, task: dict, cond: str | None):
    try:
        return DF.outcome_spec(task, task.get("layout"), cond)
    except TypeError:   # an older deepflag without the condition argument
        return DF.outcome_spec(task, task.get("layout"))


def path_of(name: str) -> str:
    return f"/World/Props/{name}"


def check_package(DF, pkg: Path) -> dict:
    """{"module", "modelled", "gaps": Counter[(kind, partner)], "over": Counter[reason], "unknown_kinds": Counter,
    "detail": [...]} for one package."""
    task = json.loads((pkg / "task.json").read_text())
    mod = judge_module(pkg, task)
    gc = task.get("gt_cfg") or {}
    own_known = any(k in gc for k in ("end_state", "robot_touch", "thread", "shell")) or any(
        isinstance(c, dict) and c.get("kind") in ("shackle_open", "machine_on_bench") for c in gc.get("checks") or [])
    modelled = mod in KIT_JUDGES or mod in OWN_JUDGES or (mod == "own" and own_known)
    rep = {"module": mod, "modelled": modelled, "gaps": Counter(), "over": Counter(), "unknown_kinds": Counter(),
           "detail": [], "reads": 0}
    seen_gap = set()
    for cond in [None] + conditions(task):
        rd, unk = reads(task, cond)
        if cond is None:
            rep["unknown_kinds"].update(unk)
            rep["reads"] = len({b for _, b, _, _ in rd})
        spec = _spec(DF, task, cond)
        names = {b for _, b, _, _ in rd}
        if cond is None:
            for kind, body, partners, carriers in rd:
                p = path_of(body)
                for cls in partners:
                    if cls == S:
                        tests = [(SETTING, "prop-setting")]
                    elif cls == R:
                        tests = [(ROBOT, "robot-prop")]
                    elif cls == G:
                        tests = [(path_of(o), "prop-prop") for o in sorted(names) if o != body and not o.startswith(body + "/")
                                 and not body.startswith(o + "/")][:1]
                    else:
                        tests = [((path_of(c) if c != body.split("/")[0] else path_of(c + "/op_mechanism")), "prop-prop")
                                 for c in carriers]
                    for q, k in tests:
                        if not DF.outcome_pair(p, q, spec, k)[0]:
                            key = (kind, cls)
                            if (key, body) not in seen_gap:
                                seen_gap.add((key, body))
                                rep["gaps"][key] += 1
                                rep["detail"].append({"gap": kind, "partner": cls, "body": body, "with": q})
            continue
        # OVER: in this condition, a present layout item the verdict does not read, judged an outcome part vs the setting
        if task.get("layout") and (spec.get("checks") or gc):
            pre = {n[:-4] for n in names if n.endswith("op01")}
            for it in sorted(cond_items(task, cond)):
                if it in names or any(n.startswith(it + "/") for n in names) or any(it.startswith(x) for x in pre):
                    continue
                if DF.outcome_pair(path_of(it), SETTING, spec, "prop-setting")[0]:
                    why = "no checks: every prop-setting pair" if not spec.get("checks") else "unread item"
                    rep["over"][why] += 1
                    rep["detail"].append({"over": why, "body": it, "condition": cond})
        for lk in {c[0] for _, _, _, c in rd if c}:   # a lock's bodies no read affordance sits on
            if lk in (task.get("pin_tumbler") or {}).values() and DF.outcome_pair(path_of(lk + "/plug"), SETTING, spec,
                                                                                  "prop-setting")[0]:
                rep["over"]["lock body not read"] += 1
                rep["detail"].append({"over": "lock body not read", "body": lk + "/plug", "condition": cond})
                break
    return rep


def run(pkgs: Path, DF) -> tuple[dict, list]:
    agg = {"packages": 0, "unreadable": 0, "with_gap": 0, "with_over": 0, "not_modelled": 0, "reads": 0,
           "gaps": Counter(), "over": Counter(), "unknown_kinds": Counter(), "modules": Counter()}
    log = []
    for d in sorted(p for p in pkgs.iterdir() if p.is_dir() and (p / "task.json").exists()):
        agg["packages"] += 1
        try:
            r = check_package(DF, d)
        except Exception as e:  # noqa: BLE001 - counted; the id only in the non-sealed log
            agg["unreadable"] += 1
            log.append({"task": d.name, "error": f"{type(e).__name__}: {e}"})
            continue
        agg["reads"] += r["reads"]
        agg["with_gap"] += int(bool(r["gaps"]))
        agg["with_over"] += int(bool(r["over"]))
        agg["not_modelled"] += int(not r["modelled"] or bool(r["unknown_kinds"]))
        agg["gaps"].update(r["gaps"])
        agg["over"].update(r["over"])
        agg["unknown_kinds"].update({"(a kind outside the table)": sum(r["unknown_kinds"].values())} if r["unknown_kinds"] else {})
        agg["modules"].update({r["module"] if r["module"] in KIT_JUDGES + OWN_JUDGES else "a task's own judge": 1})
        log.append({"task": d.name, "module": r["module"], "modelled": r["modelled"], "reads": r["reads"],
                    "gaps": [f"{k}/{p}" for (k, p) in r["gaps"]], "unknown_kinds": dict(r["unknown_kinds"]),
                    "over": dict(r["over"]), "detail": r["detail"]})
    return agg, log


def aggregate_text(agg: dict, src: str) -> str:
    """Fixed labels and counts only (kinds and partner classes are the table's own words, never a task's)."""
    L = [f"outcomeparts AGGREGATE (counts only; deepflag: {src})",
         f"  packages: {agg['packages']} (unreadable {agg['unreadable']}); bodies the verdicts read: {agg['reads']}",
         f"  judge modules: " + ", ".join(f"{k} {v}" for k, v in sorted(agg["modules"].items())),
         f"  packages with a GAP (a read body + partner deepflag does not count as outcome-deciding): {agg['with_gap']}",
         "  gaps by check kind / partner: " + (", ".join(f"{k}/{p} {n}" for (k, p), n in sorted(agg["gaps"].items())) or "none"),
         f"  packages OVER-including (an unread body counted as an outcome part): {agg['with_over']}",
         "  over by reason: " + (", ".join(f"{k} {n}" for k, n in sorted(agg["over"].items())) or "none"),
         f"  packages NOT MODELLED (a judge or a check kind outside this table: read by hand): {agg['not_modelled']}"]
    return "\n".join(L)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--packages", required=True, help="dir whose T*/ subdirs are task packages (read only)")
    m = ap.add_mutually_exclusive_group(required=True)
    m.add_argument("--aggregate", action="store_true", help="counts only (sealed packages)")
    m.add_argument("--show", action="store_true", help="every package's gaps with its id (NON-sealed packages only)")
    ap.add_argument("--deepflag", default="", help="another stage/deepflag.py to ask (default: this checkout's)")
    ap.add_argument("--json", default="", help="per-package detail to this file (NON-sealed packages only)")
    a = ap.parse_args(argv)
    if a.aggregate and a.json:
        print("outcomeparts: --json is for non-sealed packages (use --show)")
        return 2
    try:
        DF = load_deepflag(a.deepflag or None)
        agg, log = run(Path(a.packages), DF)
    except Exception as ex:   # noqa: BLE001
        print(f"outcomeparts: failed ({type(ex).__name__})" + ("" if a.aggregate else f": {ex}"))
        return 3
    src = "alternate file" if a.deepflag else "this checkout"
    if a.show:
        for x in log:
            if x.get("error") or x["gaps"] or x["over"] or not x["modelled"] or x["unknown_kinds"]:
                print(f"{x['task']}: {json.dumps({k: v for k, v in x.items() if k not in ('task', 'detail')})}")
    if a.json:
        Path(a.json).write_text(json.dumps(log, indent=1))
    print(aggregate_text(agg, src))
    return 0


if __name__ == "__main__":
    sys.exit(main())
