"""The L12 lane rule "deep-contact FLAG vs INVALID" (exam key `deep_contact_audit: "v2"`; overseer 07:23Z Nov 29,
l12-world/L12-NOTES.md "L12 LANE RULE"; jh-l12-flagrule). v1 stays the report-only audit (stage/deepcontact.py); v2 is
v1 plus this rule, live from the first scored episode.

- FLAGGED (scored as usual): the episode's deep-contact audit reports any contact pair below FLAG_DEPTH_MM (-5 mm), or
  a one-step drop of more than FLAG_DROP_MM (3 mm) in a pair already in contact. The lab audit v3
  (physical-ai-lab world-l12-flagrule, robots/lab_autonomy/deep_contact.py) counts both halves uncapped and keeps each
  flag onset's evidence; on a v2 lab audit the depth half is exact (its deepest readings) and the drop half is read from
  its capped later-onset list only (stated in the row's `source`).
- INVALID (not scored; retried as the lanes retry any INVALID): only when a flagged pair is OUTCOME-DECIDING (OUTCOME
  below: a pair the task's success check reads, the part and its goal / support / mechanism) AND the part's pose jumps
  within +-WINDOW_S of the flagged step: THROWN (its speed above IN_RANGE_MPS, the fastest anything the robot moves
  reaches: l12-world/offsetfloor.md section 1, pad point 1.46 m/s; carried parts 0.68; plus what a fall from its
  recent height explains) or PASSED THROUGH (the pair still more than INSIDE_MM inside at the window's end, or its pose
  ends on the far side of a static box collider or more than INSIDE_MM inside it). Both, with the evidence, in the
  row; the reason is `deep_contact_jump: <pair>`.
- Every count is kept PER EXPERIMENTAL ARM (candidate / null, champion / seed: the round's arm files) and per night
  (primary; Hegemon 08:05Z), and by ROBOT SIDE (left / right / none: a hand link in the pair or a part held by that
  hand at the flag, else none) as the secondary column. EDGE-STRADDLE flags (the flagged pair's contact normal along a
  static box's top-face axis while the part's footprint crosses that face's edge; l12-world/thinbox.md) are counted
  with whether they touched an outcome pair; deep FIRST contacts on outcome pairs with their approach speed.

Without the key (or with "v1"): no row field, no INVALID, no file: every job exactly as before. Stdlib only.
"""
from __future__ import annotations

import json
import math
import re
from pathlib import Path

from . import deepcontact as DCA

VALUE = "v2"
ROW = "deep_flag"
FLAG_DEPTH_MM = -5.0
FLAG_DROP_MM = 3.0
DEEP_MM = -0.5                    # = the audit's first-deep line (deep first contacts)
WINDOW_S = 0.1
IN_RANGE_MPS = 1.46               # offsetfloor.md section 1: pad point max (TCP 1.31, carried part 0.68 m/s)
INSIDE_MM = 5.0
G = 9.81
EDGE_COS = math.cos(math.radians(30.0))
INVALID_PREFIX = "deep_contact_jump"
SHIFT_FILE = "deep_contact_flags.json"
ARM_SUFFIX = ".deep-flags.json"
NIGHT_FILE = "deep-flags-night{k}.json"
ROW_FLAGS = 10
REPO = Path(__file__).resolve().parents[1]

# OUTCOME-DECIDING pairs per success-check kind (tasks/kit/gt.py and the family modules): the check's fields that
# name its parts, and the partner classes that make a pair with one of those parts outcome-deciding:
#   setting = a static collider or a rigid body of the setting that is not a kit prop (support, goal, fixture,
#             mechanism); frame = the region's carrier prop (in_region `region.frame`); goal = another part named by
#             the task's checks (a lid on its body, an item on its tray); robot = a hand link (only where the check
#             reads the hand: released, tool_home)
OUTCOME = {
    "in_region": (("object",), ("setting", "frame", "goal")),
    "upright": (("object",), ("setting", "goal")),
    "at_rest": (("object",), ("setting", "goal")),
    "released": (("object",), ("setting", "goal", "robot")),
    "left_start": (("object",), ("setting", "goal")),
    "not_moved": (("object",), ("setting", "goal")),
    "not_lifted": (("object",), ("setting", "goal")),
    "joint": (("machine",), ("setting", "goal")),
    "face_up": (("object",), ("setting", "goal")),
    "inserted": (("object",), ("setting", "goal")),
    "in_slot": (("object",), ("setting", "goal")),
    "tool_home": (("object",), ("setting", "goal", "robot")),
    "hung": (("object",), ("setting", "goal")),
    "pieces_in": (("prefix",), ("setting", "goal")),
    "pieces_out": (("prefix", "objects"), ("setting", "goal")),
    # T783's judge (SET, tasks/T783/gt.py): the lock's machine.list affordances; its read bodies' carrier = the lock
    "shackle_open": (("machine",), ("setting", "goal", "frame")),
    "machine_on_bench": (("machine",), ("setting", "goal", "frame")),
}
NAME_FIELDS = ("object", "objects", "machine", "prefix", "cloth", "cable", "vessel", "surface", "rail", "slot")
UNKNOWN_PARTNERS = ("setting",)   # brief: an unknown kind -> every prop-setting pair of its goal props, said so
# OUTCOME PARTS = every body the verdict READS (jh-l12-outcomeparts; overseer 09:13Z Nov 29: a part the outcome is DEFINED
# THROUGH is an outcome part, a hinged sub-part the verdict does not read is not; l12-world/outcomeparts.md). Beyond the
# check's own name fields:
# - a `machine` (joint, shackle_open, machine_on_bench) is the body whose state machine.list reports: tasks.kit.articulated's
#   `articulated[id].body` (/World/Props/<body>; the id is never a path component), a pin-tumbler lock's bodies that carry
#   the affordances its judge reads (LOCK_READS: /World/Props/<lock>/<body>, the rest of the lock = their mechanism:
#   partner "frame"), else the id itself (a setting-side machine named by its prim);
# - an in_region `region.frame` carrier is read (its pose carries the region): an outcome part itself (setting / goal);
# - tasks.kit.multistep's ordered goals[].at predicates read their parts from the trace like checks;
# - `wiped` reads the wiper's contact patch on the surface: task.json wiping.wipers[].item;
# - a task judge's own fields: end_state roles, robot_touch parts (T785: the lid AND its flaps, and the body, read against
#   the robot's colliders), thread bottle / cap (T781; the hand on the cap under `crush`), item / shell (T784);
# - a check limited to `conditions` is read only in those (the episode's kit condition, when the spec names it).
LOCK_READS = {"shackle_open": ("shackle", "case"), "machine_on_bench": ("case",)}   # aff_toe / aff_toe_seat / aff_body
PART_PARTNERS = ("setting", "goal")
DERIVED_KINDS = ("region_frame", "end_state", "robot_touch", "thread", "thread_crush", "shell_item")   # spec rows, not checks
ROBOT_RX = re.compile(r"(^|/)(left_arm|right_arm)(/|$)|follower_[lr]_|(^|/)hand(/|$)|(^|/)link\d")


def on(exam_or_job: dict | None) -> bool:
    """The rule is live only under `deep_contact_audit: "v2"` (DCA.key validates the value)."""
    return DCA.key(exam_or_job) == VALUE


def _num(v):
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) else None


def _parts(path: str) -> list[str]:
    return [p for p in str(path or "").split("/") if p]


def side_of(path: str) -> str | None:
    """left / right for a robot link path (full or short), else None."""
    p = "/" + str(path or "") + "/"
    if "/left_arm/" in p or "follower_l_" in p:
        return "left"
    if "/right_arm/" in p or "follower_r_" in p:
        return "right"
    return None


def is_robot(path: str) -> bool:
    return bool(ROBOT_RX.search(str(path or "")))


# ------------------------------------------------------------------------------------------------ outcome pairs
def _nm(v) -> str | None:
    return v if isinstance(v, str) and re.fullmatch(r"[A-Za-z0-9_]+", v) else None


def machine_parts(task: dict, mid: str, kind: str) -> tuple[set, set]:
    """(part names, carrier names) of the body a check's `machine` reads (OUTCOME PARTS note above)."""
    bodies = {a["body"] for a in task.get("articulated") or [] if isinstance(a, dict) and a.get("id") == mid and _nm(a.get("body"))}
    if bodies:
        return bodies | {mid}, set()
    pt = task.get("pin_tumbler")
    if isinstance(pt, dict) and _nm(pt.get("lock")) and pt.get("machine_id", pt["lock"]) == mid:
        lock = pt["lock"]
        sub = LOCK_READS.get(kind)
        return ({f"{lock}/{b}" for b in sub} if sub else {lock}), {lock}
    return {mid}, set()


def _judge_parts(task: dict, gc: dict) -> list:
    """[(kind, names, frames, partners)] a task judge reads through its own gt_cfg fields (OUTCOME PARTS note)."""
    out = []
    es = gc.get("end_state")   # a task's own judge (e.g. T785's) names its judged parts here: {role: prop name}
    if isinstance(es, dict):
        names = {v for v in es.values() if _nm(v)}
        if names:
            out.append(("end_state", names, set(), PART_PARTNERS))
    rt = gc.get("robot_touch")   # T785: no robot collider touching the lid or its flaps (lid_released), nor the body
    if isinstance(rt, dict):
        nm = ((task.get("latch_lid") or {}).get("names") or {}) if isinstance(task.get("latch_lid"), dict) else {}
        lid = rt.get("lid_parts") or [nm.get("lid"), nm.get("front"), nm.get("back")]
        body = rt.get("body_parts") or [nm.get("tub")]
        names = {v for v in list(lid) + list(body) if _nm(v)}
        if names:   # read ONLY against the robot's colliders (Hegemon 09:40Z Nov 29): the flaps' own position decides no
            # outcome, their robot contact does (lid_released); the lid and the body are parts through end_state / checks
            out.append(("robot_touch", names, set(), ("robot",)))
    th = gc.get("thread")   # T781 (tasks.kit.thread_gt): the cap in the bottle's frame; under `crush` the hand on the cap
    if isinstance(th, dict):
        names = {v for v in (th.get("bottle"), th.get("cap")) if _nm(v)}
        if names:
            out.append(("thread", names, set(), PART_PARTNERS))
        if th.get("crush") and _nm(th.get("cap")):
            out.append(("thread_crush", {th["cap"]}, set(), ("setting", "goal", "robot")))
    if _nm(gc.get("item")) and _nm(gc.get("shell")):   # T784: the item inside the shell
        out.append(("shell_item", {gc["item"], gc["shell"]}, set(), PART_PARTNERS))
    return out


def hinge_carriers(task: dict, goal: set, props: list) -> dict:
    """CARRIED PARTS (overseer 09:55Z Nov 29): {non-outcome layout item: outcome items its joint can carry}. A sub-part
    whose own contact decides nothing (a lid's flap, a cap's tether) is hinged to an outcome part: a deep reading on the
    sub-part whose impulse throws the outcome part is a pose jump OF THAT OUTCOME PART. Declared hinges only: T785-style
    latch_lid (front / back flaps -> the lid), T781-style tether (the ring and its strap links -> the cap and the bottle).
    A sub-body inside a prop (a prim under the item, e.g. a lock's plug) is carried by the item's own pose track (judge)."""
    out: dict = {}
    ll = task.get("latch_lid") if isinstance(task.get("latch_lid"), dict) else {}
    nm = ll.get("names") if isinstance(ll.get("names"), dict) else {}
    lid = nm.get("lid")
    if _nm(lid) and lid in goal:
        for k in ("front", "back"):
            if _nm(nm.get(k)) and nm[k] != lid:   # a flap may be read against the robot (robot_touch): still carried
                out.setdefault(nm[k], set()).add(lid)
    th = (task.get("gt_cfg") or {}).get("thread")
    if isinstance(task.get("tether"), dict) and isinstance(th, dict):
        par = {v for v in (th.get("cap"), th.get("bottle")) if _nm(v) and v in goal}
        for n in props:
            if (n == "tether_ring" or n.startswith("strap_")) and par:
                out.setdefault(n, set()).update(par)
    return {k: sorted(v) for k, v in out.items()}


def outcome_spec(task: dict | None, layout: dict | None = None, condition: str | None = None) -> dict:
    """{"checks": [(kind, names, frames, partners)], "goal": names, "props": layout names, "src", "notes"} from a kit
    task.json's gt_cfg (checks, goals[].checks and goals[].at, a task judge's own fields) with every body its verdict
    reads (OUTCOME PARTS note). No task.json: every prop-setting pair is outcome-deciding (said)."""
    props = sorted(n for n, it in ((layout or {}).get("items") or {}).items() if not (it or {}).get("absent"))
    out = {"checks": [], "goal": set(), "props": props, "notes": []}
    if not isinstance(task, dict):
        out["src"] = "no task.json: every prop-setting pair taken as outcome-deciding"
        out["notes"].append(out["src"])
        return out
    gc = task.get("gt_cfg") or {}
    checks = list(gc.get("checks") or [])
    for g in gc.get("goals") or []:
        if isinstance(g, dict):
            checks += list(g.get("checks") or [])
            if isinstance(g.get("at"), dict):   # the ordered predicate reads its parts from the trace
                checks.append(g["at"])
    wipers = {w["item"] for w in ((task.get("wiping") or {}).get("wipers") or []) if isinstance(w, dict) and _nm(w.get("item"))} \
        if isinstance(task.get("wiping"), dict) else set()
    unknown, carriers = set(), set()
    for c in checks:
        if not isinstance(c, dict):
            continue
        if condition and isinstance(c.get("conditions"), list) and condition not in c["conditions"]:
            continue   # the referee skips it in this condition (tasks.kit.gt)
        kind = str(c.get("kind") or "?")
        names: set = set()
        for f in NAME_FIELDS:
            v = c.get(f)
            for x in (v if isinstance(v, list) else [v]):
                if isinstance(x, str) and x and f != "machine":
                    names.add(x)
        frames = set()
        reg = c.get("region")
        if isinstance(reg, dict) and isinstance(reg.get("frame"), str):
            frames.add(reg["frame"])
            carriers.add(reg["frame"])
        if isinstance(c.get("machine"), str) and c["machine"]:
            ps, fr = machine_parts(task, c["machine"], kind)
            names |= ps
            frames |= fr
        if kind == "wiped":
            names |= wipers
        if kind in OUTCOME:
            partners = OUTCOME[kind][1]
        else:
            partners = UNKNOWN_PARTNERS
            unknown.add(kind)
        out["checks"].append((kind, names, frames, partners))
        out["goal"] |= names
    for f in sorted(carriers):   # a region's carrier is read: an outcome part with its own support
        out["checks"].append(("region_frame", {f}, set(), PART_PARTNERS))
        out["goal"].add(f)
    for ck in _judge_parts(task, gc):
        out["checks"].append(ck)
        out["goal"] |= ck[1]
    out["carriers"] = hinge_carriers(task, out["goal"], props)
    out["src"] = f"tasks/{task.get('id') or '?'}/task.json gt_cfg ({len(out['checks'])} checks)"
    if unknown:
        out["notes"].append(f"unknown check kind(s) {sorted(unknown)}: every prop-setting pair of their goal parts "
                            "taken as outcome-deciding")
    return out


def _named(path: str, name: str, prefix: bool = False) -> bool:
    if "/" in name:   # a sub-body of a prop: consecutive components (a lock's `padlock/shackle`)
        sub, ps = _parts(name), _parts(path)
        return any(ps[i:i + len(sub)] == sub for i in range(len(ps) - len(sub) + 1))
    for p in _parts(path):
        if p == name or (prefix and p.startswith(name)):
            return True
    return False


def _goal_hits(path: str, spec: dict) -> list:
    """The checks whose parts this body is: [(kind, frames, partners, the name)]."""
    hits = []
    for kind, names, frames, partners in spec.get("checks") or []:
        for n in names:
            if _named(path, n, prefix=(kind in ("pieces_in", "pieces_out"))):
                hits.append((kind, frames, partners, n))
                break
    return hits


def body_class(path: str, spec: dict, kind_hint: str | None = None, static: bool | None = None) -> str:
    """robot / prop / setting. A body under a `Props` prim or named as a layout item is a kit prop; everything else
    that is not a robot link is the setting (static colliders, the setting's articulated parts)."""
    if is_robot(path):
        return "robot"
    if static:
        return "setting"
    ps = _parts(path)
    if "Props" in ps or any(n in ps for n in spec.get("props") or []):
        return "prop"
    return "setting"


def outcome_pair(a: str, b: str, spec: dict, kind: str | None = None) -> tuple[bool, str]:
    """Is the pair (a, b) outcome-deciding under the task's checks? -> (yes, why). `kind` is the lab's pair kind
    (robot-prop / prop-prop / prop-setting: prop-setting means the non-prop side is static)."""
    if not spec.get("checks"):
        ca = body_class(a, spec, static=False)
        cb = body_class(b, spec, static=(kind == "prop-setting" and ca != "setting") or None)
        if {ca, cb} == {"prop", "setting"} or (kind == "prop-setting"):
            return True, spec.get("src") or "no checks: prop-setting pair"
        return False, "no checks: not a prop-setting pair"
    for x, y in ((a, b), (b, a)):
        hits = _goal_hits(x, spec)
        if not hits:
            continue
        cy = body_class(y, spec, static=True if (kind == "prop-setting" and not _goal_hits(y, spec)
                                                 and body_class(y, spec) != "prop") else None)
        for ck, frames, partners, name in hits:
            if "robot" in partners and cy == "robot":
                return True, f"{ck}: {name} with the hand"
            if cy == "robot":
                continue
            if "frame" in partners and any(_named(y, f) for f in frames):
                return True, f"{ck}: {name} with its region's carrier / its mechanism"
            if "goal" in partners and _goal_hits(y, spec):
                return True, f"{ck}: {name} with another judged part"
            if "setting" in partners and cy == "setting":
                return True, f"{ck}: {name} with the setting (support / goal / mechanism)"
    return False, "no success check reads this pair"


# ------------------------------------------------------------------------------------------------ the episode's tracks
def tracks(tr: dict) -> dict:
    """{prop: [(t, xyz or None, speed or None)]} from trace.json: the kit watch (`trace[].w` / `wv`, stage frame,
    10 Hz) and the lab contact trace's exec `props` (10 Hz). Empty when the episode has neither."""
    out: dict = {}
    for e in (tr or {}).get("trace") or []:
        t = _num(e.get("t"))
        if t is None:
            continue
        w, wv = e.get("w") or {}, e.get("wv") or {}
        for n in set(w) | set(wv):
            p = w.get(n)
            xyz = [float(v) for v in p[:3]] if isinstance(p, list) and len(p) >= 3 and all(_num(v) is not None for v in p[:3]) else None
            out.setdefault(n, []).append((t, xyz, _num(wv.get(n))))
    if not out:
        for e in (tr or {}).get("exec") or []:
            t = _num(e.get("t"))
            for n, p in ((e.get("props") or {}) if t is not None else {}).items():
                if isinstance(p, list) and len(p) >= 3 and all(_num(v) is not None for v in p[:3]):
                    out.setdefault(n, []).append((t, [float(v) for v in p[:3]], None))
    for n in out:
        out[n].sort(key=lambda x: x[0])
    return out


def _track_for(path: str, trk: dict) -> tuple[str | None, list]:
    ps = _parts(path)
    for n in reversed(ps):
        if n in trk:
            return n, trk[n]
    return None, []


def thrown(t: float, pts: list) -> dict | None:
    """The part's speed within +-WINDOW_S of t above the in-range speed: horizontal or upward speed between two
    samples whose interval meets the window, or a sampled PhysX speed beyond IN_RANGE_MPS plus a fall from the part's
    highest point in the second before. -> the evidence, or None."""
    lo, hi = t - WINDOW_S, t + WINDOW_S
    best = None
    for (t0, a, _), (t1, b, _) in zip(pts, pts[1:]):
        if a is None or b is None or t1 <= t0 or t1 < lo or t0 > hi:
            continue
        dt = t1 - t0
        vh = math.hypot(b[0] - a[0], b[1] - a[1]) / dt
        vup = (b[2] - a[2]) / dt
        for v, what in ((vh, "horizontal"), (vup, "upward")):
            if v > IN_RANGE_MPS and (best is None or v > best["mps"]):
                best = {"mps": round(v, 3), "what": f"{what} speed between samples t {t0:.3f}-{t1:.3f} s",
                        "limit_mps": IN_RANGE_MPS}
    for ti, p, v in pts:
        if v is None or ti < lo - 0.05 or ti > hi + 0.05:
            continue
        zs = [q[2] for tj, q, _ in pts if q is not None and ti - 1.0 <= tj <= ti]
        fall = math.sqrt(2 * G * max(0.0, max(zs) - p[2])) if zs and p is not None else 0.0
        if v > IN_RANGE_MPS + fall and (best is None or v > best["mps"]):
            best = {"mps": round(v, 3), "what": f"PhysX speed at t {ti:.3f} s (fall allowance {fall:.2f} m/s)",
                    "limit_mps": round(IN_RANGE_MPS + fall, 3)}
    return best


def _box_frame(box: dict, p: list) -> list | None:
    try:
        c, ax = box["center"], box["axes"]
        d = [p[i] - c[i] for i in range(3)]
        return [sum(d[j] * ax[i][j] for j in range(3)) for i in range(3)]
    except (KeyError, IndexError, TypeError):
        return None


def passed_through(t: float, ev: dict, pts: list, box: dict | None) -> dict | None:
    """The pair still more than INSIDE_MM inside at the window's end (lab), or the part's pose ending on the far side
    of the static box (along the box axis nearest the contact normal, inside the box's footprint on the other two) or
    more than INSIDE_MM inside it. -> the evidence, or None."""
    win = ev.get("win") if isinstance(ev.get("win"), dict) else {}
    end = _num(win.get("end_sep_mm"))
    if end is not None and end < -INSIDE_MM:
        return {"what": f"still {end:.2f} mm inside at the window's end (+{WINDOW_S:g} s)", "end_sep_mm": end}
    if not box or not pts:
        return None
    before = [p for ti, p, _ in pts if p is not None and ti <= t]
    after = [p for ti, p, _ in pts if p is not None and ti >= t + WINDOW_S]
    if not before or not after:
        return None
    u0, u1 = _box_frame(box, before[-1]), _box_frame(box, after[0])
    if u0 is None or u1 is None:
        return None
    half = box.get("half") or [0, 0, 0]
    n = ev.get("normal") or [0.0, 0.0, 1.0]
    k = max(range(3), key=lambda i: abs(sum(n[j] * box["axes"][i][j] for j in range(3))))
    o = [i for i in range(3) if i != k]
    inside_fp = all(abs(u1[i]) <= half[i] for i in o)
    if inside_fp and abs(u0[k]) >= half[k] and abs(u1[k]) >= half[k] and u0[k] * u1[k] < 0:
        return {"what": f"crossed the box along axis {k}: {u0[k]*1e3:.1f} -> {u1[k]*1e3:.1f} mm (half {half[k]*1e3:.1f})"}
    depth = min(half[i] - abs(u1[i]) for i in range(3))
    if depth > INSIDE_MM / 1e3:
        return {"what": f"ends {depth * 1e3:.1f} mm inside the box"}
    return None


def edge_straddle(ev: dict, box: dict | None, pts: list, half_local: list | None) -> bool | None:
    """The flagged pair's contact normal along the static box's top-face axis (within 30 deg) while the part's
    footprint crosses that face's edge (its centre within its bounding radius of the face's boundary in the face's
    plane, at the sample nearest the flag). None when the geometry or the part's position is not there."""
    n = ev.get("normal")
    if not box or not isinstance(n, list) or len(n) < 3:
        return None
    try:
        axes, half = box["axes"], box["half"]
    except (KeyError, TypeError):
        return None
    up = max(range(3), key=lambda i: abs(axes[i][2]))
    if abs(sum(n[j] * axes[up][j] for j in range(3))) < EDGE_COS:
        return False
    t = _num(ev.get("t"))
    near = [(abs(ti - t), p) for ti, p, _ in pts if p is not None and t is not None and abs(ti - t) <= 0.15]
    if not near:
        return None
    u = _box_frame(box, min(near, key=lambda x: x[0])[1])
    if u is None:
        return None
    r = math.sqrt(sum(h * h for h in (half_local or [0.0, 0.0, 0.0])))
    o = [i for i in range(3) if i != up]
    crosses = any(abs(abs(u[i]) - half[i]) < r for i in o) and all(abs(u[i]) < half[i] + r for i in o)
    return bool(crosses)


# ------------------------------------------------------------------------------------------------ the episode
def _task_json(spec: dict | None) -> tuple[dict | None, dict]:
    kit = (((spec or {}).get("params") or {}).get("kit") or {}) if isinstance(spec, dict) else {}
    tid = kit.get("tid") if isinstance(kit, dict) else None
    layout = kit.get("layout") if isinstance(kit, dict) else None
    if not isinstance(tid, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", tid):
        return None, layout or {}
    try:
        return json.loads((REPO / "tasks" / tid / "task.json").read_text()), layout or {}
    except (OSError, ValueError):
        return None, layout or {}


def _events(a: dict, hz: float) -> tuple[list, str]:
    """The flag onsets from the audit: lab v3 `flag_events` (exact), else the v2 summary's deepest readings and its
    capped later-onset list (drop = prev - sep)."""
    if isinstance(a.get("flag_events"), list) or "flags" in a:
        evs = [dict(e) for e in a.get("flag_events") or [] if isinstance(e, dict)]
        return evs, "lab audit v3 (both halves, uncapped counts)"
    evs = []
    for e in a.get("later_events") or []:
        if isinstance(e, list) and len(e) >= 6 and _num(e[4]) is not None:
            sep, prev = _num(e[4]), _num(e[5])
            drop = (prev - sep) if prev is not None else None
            deep, fell = sep < FLAG_DEPTH_MM, drop is not None and drop > FLAG_DROP_MM
            if deep or fell:
                evs.append({"t": _num(e[0]), "step": e[1], "a": e[2], "b": e[3], "sep_mm": sep, "prev_sep_mm": prev,
                            "drop_mm": drop, "why": "+".join(w for w, x in (("depth", deep), ("drop", fell)) if x),
                            "first": False})
    for e in a.get("events") or []:
        if isinstance(e, list) and len(e) >= 5 and _num(e[4]) is not None and _num(e[4]) < FLAG_DEPTH_MM:
            evs.append({"t": _num(e[0]), "step": e[1], "a": e[2], "b": e[3], "sep_mm": _num(e[4]), "first": True,
                        "why": "depth", "implied_mps": round(-_num(e[4]) / 1e3 * hz, 3)})
    for k in ("deepest", "later_deepest"):   # the summary's deepest readings (exact for the depth half)
        v, p = _num(a.get(f"{k}_mm")), a.get(f"{k}_pair")
        if v is not None and v < FLAG_DEPTH_MM and isinstance(p, list) and len(p) == 2 and \
                not any({e["a"], e["b"]} == set(p) for e in evs):
            evs.append({"t": None, "a": p[0], "b": p[1], "sep_mm": v, "why": "depth", "first": k == "deepest"})
    return evs, "lab audit v2 (depth half exact; drop half from its first 50 later onsets only)"


def _hz(res: dict) -> float:
    """The physics rate the episode recorded (result.physx_scene timeStepsPerSecond, a string or a number), else 480."""
    ps = (res or {}).get("physx_scene")
    try:
        v = float(ps.get("physxScene:timeStepsPerSecond")) if isinstance(ps, dict) else None
    except (TypeError, ValueError):
        v = None
    return v if v and math.isfinite(v) and v > 0 else 480.0


GRIP_LOG = re.compile(r"\[t=([\d.]+)\] \w*grip\w* \{.*?'side': '(left|right)'.*?'torque': ([\d.eE+-]+)")


def gripper_cmd(a: dict | None, ep_dir: Path) -> dict | None:
    """The episode's COMMANDED gripper torque (Hegemon 08:15Z, overseer; report-only, never a clamp or a validity):
    the lab audit's `gripper_cmd` (every server tick's ArmCommand.gripper_torque per arm, lab world-l12-flagrule
    5bf591f+), else the routine's own grip log lines in episode.log (`grip {... 'torque': x}`: scripted routines only),
    else None (not logged)."""
    g = (a or {}).get("gripper_cmd") if isinstance((a or {}).get("gripper_cmd"), dict) else None
    if g:
        by = {str(sd): _num((v or {}).get("max_nm")) for sd, v in g.items() if isinstance(v, dict)}
        by = {sd: v for sd, v in by.items() if v is not None}
        if by:
            return {"source": "lab audit gripper_cmd (server ticks)", "max_nm": max(by.values()), "by_side": by,
                    "over_3": any(v > 3.0 for v in by.values()), "over_7": any(v > 7.0 for v in by.values())}
    try:
        txt = (Path(ep_dir) / "episode.log").read_text(errors="replace")[:20_000_000]
    except OSError:
        return None
    by: dict = {}
    for _, sd, tq in GRIP_LOG.findall(txt):
        v = _num(abs(float(tq))) if re.fullmatch(r"[\d.eE+-]+", tq) else None
        if v is not None:
            by[sd] = max(by.get(sd, 0.0), v)
    if not by:
        return None
    return {"source": "episode.log grip lines (scripted routine only)", "max_nm": max(by.values()), "by_side": by,
            "over_3": any(v > 3.0 for v in by.values()), "over_7": any(v > 7.0 for v in by.values())}


def judge(ep_dir: Path, res: dict | None, audit_row: dict | None, spec: dict | None = None,
          task: dict | None = None) -> dict:
    """One pulled episode under the rule: {"v", "source", "flagged", "n_flags", "flags": [...], "invalid": reason |
    None, "sides": {side: n}, "edge_straddle", "edge_straddle_outcome", "first_deep_outcome": [...], "notes"}."""
    d = Path(ep_dir)
    if res is None:
        try:
            res = json.loads((d / "result.json").read_text())
        except (OSError, ValueError):
            res = {}
    a = (res or {}).get(DCA.KEY) if isinstance((res or {}).get(DCA.KEY), dict) else None
    if not (a and a.get("on")):
        a = DCA._from_digest(d)   # the server log's last cumulative line (no flag evidence there)
    if spec is None:
        try:
            spec = json.loads((d / "spec.json").read_text())
        except (OSError, ValueError):
            spec = None
    out: dict = {"v": 1, "rule": "L12 deep-contact FLAG vs INVALID", "flag_depth_mm": FLAG_DEPTH_MM,
                 "flag_drop_mm": FLAG_DROP_MM, "flagged": False, "n_flags": 0, "flags": [], "invalid": None,
                 "sides": {}, "edge_straddle": 0, "edge_straddle_outcome": 0, "first_deep_outcome": [], "notes": []}
    gc = gripper_cmd(a, d)
    if gc:
        out["gripper_cmd"] = gc
    if not a:
        out["source"] = "missing: no audit in result.json nor in the server-log digest"
        out["notes"].append("no audit: the rule cannot run (not flagged, not invalid)")
        return out
    hz = _hz(res or {})
    tj, layout = _task_json(spec)
    kit = (((spec or {}).get("params") or {}).get("kit") or {}) if isinstance(spec, dict) else {}
    cond = kit.get("condition") if isinstance(kit, dict) and isinstance(kit.get("condition"), str) else None
    os_ = outcome_spec(task if task is not None else tj, layout, cond)
    out["outcome_src"] = os_["src"]
    out["notes"] += os_["notes"]
    try:
        tr = json.loads((d / "trace.json").read_text())
    except (OSError, ValueError):
        tr = {}
    trk = tracks(tr)
    out["pose_source"] = ("kit watch (trace w / wv, 10 Hz)" if any("w" in (e or {}) for e in tr.get("trace") or [])
                          else "contact trace props (exec, 10 Hz)" if trk else "none: the pose-jump test cannot run")
    stage_frame = out["pose_source"].startswith("kit watch")
    evs, src = _events(a, hz)
    out["source"] = src
    n_lab = a.get("flags")
    counted = int(n_lab) if isinstance(n_lab, int) and not isinstance(n_lab, bool) else len(evs)
    # the v3 counters (or the v2 deepest values) decide FLAGGED even past the kept evidence
    dm = min([v for v in (_num(a.get("min_sep_mm")), _num(a.get("deepest_mm")), _num(a.get("later_deepest_mm")))
              if v is not None] or [0.0])
    mx = _num(a.get("max_drop_mm")) or 0.0
    out["min_sep_mm"], out["max_drop_mm"] = dm, mx
    out["n_flags"] = counted
    out["flagged"] = bool(counted) or dm < FLAG_DEPTH_MM or mx > FLAG_DROP_MM
    if "flags" in a and len(evs) < counted:
        out["notes"].append(f"{counted - len(evs)} flag onset(s) past the lab's kept evidence: FLAGGED, not judged")
    for ev in evs:
        pa, pb = str(ev.get("a") or ""), str(ev.get("b") or "")
        od, why = outcome_pair(pa, pb, os_, ev.get("kind"))
        side = ev.get("robot_side") or side_of(pa) or side_of(pb)
        if not side:
            held = [s for body, ss in (ev.get("held_by") or {}).items() for s in ss]
            side = held[0] if len(set(held)) == 1 else ("both" if held else "none")
        boxes = ev.get("static_box") or {}
        box = next(iter(boxes.values()), None) if isinstance(boxes, dict) else None
        part = next((x for x in (pa, pb) if x not in (boxes or {}) and not is_robot(x)), pa)
        pname, pts = _track_for(part, trk)
        lh = (ev.get("local_half") or {}).get(part) if isinstance(ev.get("local_half"), dict) else None
        t = _num(ev.get("t"))
        jump = None
        # the static box (USD stage frame) meets positions only from the kit watch (the kit stage frame = the USD
        # stage: S_W = stage_from_world, the inverse of the lab's _world_T_stage); the contact trace's exec props are
        # in the bench world frame, so with them only the frame-free tests run (speeds, the window's end separation)
        sbox = box if stage_frame else None
        carried = None
        if od and t is not None and (pts or ev.get("win")):
            th = thrown(t, pts) if pts else None
            pt = passed_through(t, ev, pts, sbox)
            if th or pt:
                jump = {"thrown": th, "passed_through": pt}
        elif not od and t is not None:
            # CARRIED (overseer 09:55Z): the flagged sub-part's hinge partner that IS an outcome part, or the outcome
            # item it is a body of (its own track = the item's), thrown in the same window -> the outcome part jumped
            cands = list((os_.get("carriers") or {}).get(pname) or [])
            sub = pname is not None and _parts(part)[-1] != pname   # a body INSIDE the item (a lock's plug), not the item
            if sub and pts and pname not in cands and any(
                    g == pname or g.split("/")[0] == pname for g in os_.get("goal") or ()):
                cands.append(pname)
            for c in cands:
                cp = pts if c == pname else trk.get(c) or []
                th = thrown(t, cp) if cp else None
                if th:
                    carried, jump = c, {"thrown": th, "passed_through": None, "carried": c}
                    break
        es = edge_straddle(ev, sbox, pts, lh) if sbox is not None or box is None else None
        f = {"pair": f"{_short(pa)}|{_short(pb)}", "t": t, "kind": ev.get("kind"), "sep_mm": ev.get("sep_mm"),
             "prev_sep_mm": ev.get("prev_sep_mm"), "drop_mm": ev.get("drop_mm"), "why": ev.get("why"),
             "first": ev.get("first"), "outcome": od, "outcome_why": why, "side": side, "part": pname,
             "edge_straddle": es, "jump": jump, **({"carried": carried} if carried else {})}
        if not pts and od:
            f["pose_test"] = "no pose track for the part: not judged (FLAGGED only)"
        out["flags"].append(f)
        out["sides"][side] = out["sides"].get(side, 0) + 1
        if es:
            out["edge_straddle"] += 1
            out["edge_straddle_outcome"] += int(bool(od))
        if (od or carried) and jump and out["invalid"] is None:
            out["invalid"] = f"{INVALID_PREFIX}: {f['pair']}" + (f" (carried {carried})" if carried else "")
            out["invalid_evidence"] = {"t": t, "sep_mm": f["sep_mm"], "drop_mm": f["drop_mm"], **jump}
    if out["flagged"] and not evs:
        out["flags"].append({"pair": "|".join(map(str, a.get("min_sep_pair") or a.get("later_deepest_pair")
                                                  or a.get("deepest_pair") or ["?", "?"])),
                             "sep_mm": dm, "drop_mm": mx, "outcome": None, "side": "none",
                             "why": "summary only (no flag evidence)"})
        out["sides"]["none"] = out["sides"].get("none", 0) + 1
    out["flags"] = out["flags"][:ROW_FLAGS]
    # deep FIRST contacts on outcome pairs, with their approach speed (|sep| x rate, a lower bound; the watch's), of
    # the audit's listed first-deep events (the lab keeps the first 50); an overlap present at load (physics step <= 2,
    # an authored overlap, deepaudit.md class (c)) is counted apart, not as an approach
    fdo = []
    for e in a.get("events") or []:
        if not (isinstance(e, list) and len(e) >= 5 and _num(e[4]) is not None and _num(e[4]) < DEEP_MM):
            continue
        od, _ = outcome_pair(str(e[2]), str(e[3]), os_)
        if not od:
            continue
        if isinstance(e[1], int) and not isinstance(e[1], bool) and e[1] <= 2:
            out["first_deep_outcome_at_load"] = int(out.get("first_deep_outcome_at_load") or 0) + 1
            continue
        t = _num(e[0])
        part = next((x for x in (e[2], e[3]) if _track_for(str(x), trk)[0]), None)
        ws = None
        if part is not None and t is not None:
            sp = [(abs(ti - t), v) for ti, _, v in _track_for(str(part), trk)[1] if v is not None and ti <= t + 0.05]
            ws = min(sp)[1] if sp else None
        side = side_of(str(e[2])) or side_of(str(e[3])) or "none"
        fdo.append([t, f"{e[2]}|{e[3]}", _num(e[4]), round(-_num(e[4]) / 1e3 * hz, 3), ws, side])
    out["first_deep_outcome_n"] = len(fdo)
    out["first_deep_outcome"] = fdo[:20]
    return out


def _short(path: str) -> str:
    ps = _parts(path)
    return "/".join(ps[-2:]) if len(ps) >= 2 else str(path)


def compact(df: dict | None, attempt: int) -> dict | None:
    """One attempt's record for the cell's history (an INVALID attempt is retried; its row is replaced)."""
    if not isinstance(df, dict):
        return None
    return {"attempt": attempt, "flagged": bool(df.get("flagged")), "invalid": df.get("invalid"),
            "n_flags": int(df.get("n_flags") or 0), "sides": dict(df.get("sides") or {}),
            "edge_straddle": int(df.get("edge_straddle") or 0),
            "edge_straddle_outcome": int(df.get("edge_straddle_outcome") or 0),
            "first_deep_outcome": list(df.get("first_deep_outcome") or [])[:10],
            "first_deep_outcome_n": int(df.get("first_deep_outcome_n") or len(df.get("first_deep_outcome") or [])),
            **({"gripper_cmd_max_nm": (df.get("gripper_cmd") or {}).get("max_nm"),
                "gripper_cmd_by_side": (df.get("gripper_cmd") or {}).get("by_side")} if df.get("gripper_cmd") else {})}


# ------------------------------------------------------------------------------------------------ summaries
def _blank() -> dict:
    return {"episodes": 0, "attempts": 0, "audited": 0, "flagged": 0, "invalid": 0, "invalid_final": 0,
            "edge_straddle": 0, "edge_straddle_outcome": 0, "first_deep_outcome": 0, "first_deep_outcome_mps_max": 0.0,
            "invalid_rows_any_reason": 0, "blowup_catch_up": 0, "blowup_catch_up_episodes": 0, "blowup_still_freezes": 0,
            "blowup_still_freeze_episodes": 0, "gripper_cmd_episodes": 0, "gripper_cmd_max_nm": 0.0, "gripper_cmd_over_3": 0,
            "gripper_cmd_over_7": 0}


POINTERS = ("catch_up_events", "still_freezes")   # blowupcheck v2 FLAGGED pointers (jh-l12-kickcheck, jh-l12-freezefix)


def _pointer(row: dict, key: str) -> dict:
    """{side: events} of a blow-up-scan pointer in the row (`blowup_check.m.<key>`: {side: {"events": n, ...}} on
    main 6be032ed; also a number per side, a list of events with `side`, or a bare number), read defensively:
    absent = {} (0)."""
    bc = (row or {}).get("blowup_check")
    m = (bc.get("m") or {}) if isinstance(bc, dict) else {}
    v = m.get(key) if isinstance(m, dict) else None
    out: dict = {}
    if isinstance(v, dict):
        for s_, n in v.items():
            if isinstance(n, dict):
                k = n.get("events")
                out[str(s_)] = int(k) if isinstance(k, (int, float)) and not isinstance(k, bool) else 1
            elif isinstance(n, list):
                out[str(s_)] = len(n)
            elif isinstance(n, (int, float)) and not isinstance(n, bool):
                out[str(s_)] = int(n)
    elif isinstance(v, list):
        for e in v:
            s_ = str((e or {}).get("side") or (e or {}).get("arm") or "none") if isinstance(e, dict) else "none"
            out[s_] = out.get(s_, 0) + 1
    elif isinstance(v, (int, float)) and not isinstance(v, bool):
        out["none"] = int(v)
    return {s_: n for s_, n in out.items() if n}


def _catch_up(row: dict) -> dict:
    return _pointer(row, "catch_up_events")


def _reason_key(reason: str) -> str:
    """An INVALID reason's class: `apparatus: <class>` keeps its class, every other reason its first part."""
    parts = str(reason or "invalid").split(": ")
    return (": ".join(parts[:2]) if parts[0] == "apparatus" and len(parts) > 1 else parts[0])[:80]


def summarize(rows: list[dict]) -> dict:
    """Counts over rows (episodes) and their attempts: totals and by robot side (secondary)."""
    tot, by_side = _blank(), {}
    first_list, grip_list = [], []
    inv_by: dict = {}

    def side(s):
        return by_side.setdefault(s or "none", _blank())

    for r in rows or []:
        if not isinstance(r, dict):
            continue
        tot["episodes"] += 1
        tot["invalid_rows_any_reason"] += int(not r.get("valid"))   # the arm's INVALID rows, every reason (beside)
        atts = [x for x in (r.get("deep_flag_attempts") or []) if isinstance(x, dict)]
        df = r.get(ROW) if isinstance(r.get(ROW), dict) else None
        if not atts and df is not None:
            atts = [compact(df, int(r.get("attempts") or 1))]
        for x in atts:
            tot["attempts"] += 1
            tot["audited"] += 1
            if x.get("flagged"):
                tot["flagged"] += 1
            if x.get("invalid"):
                tot["invalid"] += 1
            tot["edge_straddle"] += int(x.get("edge_straddle") or 0)
            tot["edge_straddle_outcome"] += int(x.get("edge_straddle_outcome") or 0)
            sides = x.get("sides") or {}
            for s, n in sides.items():
                b = side(s)
                b["flagged"] += 1 if n else 0
                if x.get("invalid"):
                    b["invalid"] += 1
            if not sides and x.get("flagged"):
                side("none")["flagged"] += 1
            fds = [fd for fd in x.get("first_deep_outcome") or [] if isinstance(fd, list)]
            n_fd = int(x.get("first_deep_outcome_n") or len(fds))
            tot["first_deep_outcome"] += n_fd
            for i, fd in enumerate(fds):
                sd = side(fd[5] if len(fd) > 5 else "none")
                sd["first_deep_outcome"] += 1 + (n_fd - len(fds) if i == len(fds) - 1 else 0)   # the unlisted on the last side
                v = _num(fd[3]) or 0.0
                tot["first_deep_outcome_mps_max"] = max(tot["first_deep_outcome_mps_max"], v)
                sd["first_deep_outcome_mps_max"] = max(sd["first_deep_outcome_mps_max"], v)
                first_list.append([r.get("cell_key"), *fd])
        if df is not None and df.get("invalid") and not r.get("valid"):
            tot["invalid_final"] += 1
        gc = (df or {}).get("gripper_cmd") if isinstance((df or {}).get("gripper_cmd"), dict) else None
        if gc and _num(gc.get("max_nm")) is not None:   # per episode (its scored attempt): report-only
            tot["gripper_cmd_episodes"] += 1
            tot["gripper_cmd_max_nm"] = max(tot["gripper_cmd_max_nm"], _num(gc["max_nm"]))
            tot["gripper_cmd_over_3"] += int(_num(gc["max_nm"]) > 3.0)
            tot["gripper_cmd_over_7"] += int(_num(gc["max_nm"]) > 7.0)
            grip_list.append([r.get("cell_key"), round(_num(gc["max_nm"]), 4), gc.get("by_side"), gc.get("source")])
            for sd, v in (gc.get("by_side") or {}).items():
                b = side(sd)
                if _num(v) is not None:
                    b["gripper_cmd_episodes"] += 1
                    b["gripper_cmd_max_nm"] = max(b["gripper_cmd_max_nm"], _num(v))
                    b["gripper_cmd_over_3"] += int(_num(v) > 3.0)
                    b["gripper_cmd_over_7"] += int(_num(v) > 7.0)
        if not r.get("valid"):   # every INVALID row by its reason's class (beside the deep-contact ones)
            rk = _reason_key(r.get("invalid_reason"))
            inv_by[rk] = inv_by.get(rk, 0) + 1
        for key, col in (("catch_up_events", "blowup_catch_up"), ("still_freezes", "blowup_still_freezes")):
            ptr = _pointer(r, key)   # blowupcheck v2's FLAGGED pointers, per robot side (report-only)
            if ptr:
                tot[f"{col}_episodes" if col == "blowup_catch_up" else "blowup_still_freeze_episodes"] += 1
            for s, n in ptr.items():
                tot[col] += n
                side(s)[col] += n
    return {"total": tot, "by_robot_side": dict(sorted(by_side.items())), "invalid_by_reason": dict(sorted(inv_by.items())),
            "first_deep_outcome": first_list[:200], "gripper_cmd_per_episode": grip_list}


def write_shift(sdir: Path, rows: list[dict]) -> Path:
    p = Path(sdir) / SHIFT_FILE
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps({"v": 1, "rule": "L12 deep-contact FLAG vs INVALID", **summarize(rows)}, indent=1))
    tmp.replace(p)
    return p


def write_arm(run: Path, cand_id: str, name: str, tags: dict, rows: list[dict]) -> tuple[Path, Path]:
    """The arm's report beside its rows (rounds/<cand>/arms/<name>.deep-flags.json) and the night's report over every
    experimental arm of the run (deep-flags-night<k>.json at the run's root; k = the arm's night, 0 = the first)."""
    rd = Path(run) / "rounds" / cand_id / "arms"
    rd.mkdir(parents=True, exist_ok=True)
    k = int(tags.get("night") or 0) if isinstance(tags, dict) else 0
    rep = {"v": 1, "candidate": cand_id, "arm": name, "night": k, **summarize(rows)}
    p = rd / f"{name}{ARM_SUFFIX}"
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(rep, indent=1))
    tmp.replace(p)
    return p, write_night(Path(run), k)


def write_night(run: Path, k: int) -> Path:
    """Per night: per EXPERIMENTAL arm (the round's candidate: candidate / null, champion / seed), each phase arm
    under it, with the robot-side breakdown; plus the night's totals."""
    by_cand: dict = {}
    tot = _blank()
    for f in sorted(Path(run).glob(f"rounds/*/arms/*{ARM_SUFFIX}")):
        try:
            rep = json.loads(f.read_text())
        except (OSError, ValueError):
            continue
        if int(rep.get("night") or 0) != k:
            continue
        c = by_cand.setdefault(str(rep.get("candidate")), {"total": _blank(), "arms": {}, "by_robot_side": {},
                                                           "invalid_by_reason": {}})
        c["arms"][str(rep.get("arm"))] = rep.get("total")
        for x, v in (rep.get("total") or {}).items():
            if isinstance(v, (int, float)):
                op = max if "max" in x else (lambda p, q: p + q)
                c["total"][x] = op(c["total"].get(x, 0), v)
                tot[x] = op(tot.get(x, 0), v)
        for s, b in (rep.get("by_robot_side") or {}).items():
            cs = c["by_robot_side"].setdefault(s, _blank())
            for x, v in b.items():
                if isinstance(v, (int, float)):
                    cs[x] = max(cs.get(x, 0), v) if "max" in x else cs.get(x, 0) + v
        for rk, n in (rep.get("invalid_by_reason") or {}).items():
            c.setdefault("invalid_by_reason", {})[rk] = c.setdefault("invalid_by_reason", {}).get(rk, 0) + int(n or 0)
        c.setdefault("first_deep_outcome", []).extend(
            [str(rep.get("arm")), *e] for e in rep.get("first_deep_outcome") or [] if isinstance(e, list))
        c.setdefault("gripper_cmd_max_per_episode", []).extend(
            [str(rep.get("arm")), *e[:2]] for e in rep.get("gripper_cmd_per_episode") or [] if isinstance(e, list))
    p = Path(run) / NIGHT_FILE.format(k=k)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps({"v": 1, "rule": "L12 deep-contact FLAG vs INVALID", "night": k,
                               "by_experimental_arm": by_cand, "total": tot}, indent=1))
    tmp.replace(p)
    return p
